import base64
import json
from collections import Counter
from math import ceil, isfinite
from pathlib import Path
from statistics import median
from time import perf_counter

from sqlalchemy import and_, func, inspect
from sqlmodel import Session, select

from backend.app.models import StudySession, utc_now
from backend.app.models.deferred import DeferredCapture, DeferredFrame
from backend.app.models.deferred_processing import ProcessingAttempt, ProcessingInput, ProcessingResult, ProcessingRun
from backend.app.models.stimulus_playback import PLAYBACK_CONSENT, StimulusPlayback
from backend.app.services.inference import TOOLS, Worker
from backend.app.services.processing_inputs import LABELS, InputProblem, input_metadata, load_input, manifest_digest

STATES = ("ok", "no_face", "multiple_faces", "error")
WORKER_TIMINGS = ("decode_ms", "detection_ms", "classification_ms", "inference_ms", "execution_ms", "worker_ms", "ipc_ms")


class SequentialWorker(Worker):
    opened = False

    def open(self) -> None:
        if self.opened:
            raise RuntimeError("El worker se detuvo. Reanuda la ejecución para volver a preparar el modelo.")
        super().open()
        self.opened = True

    @property
    def alive(self) -> bool:
        return self.process is not None and self.process.poll() is None


def list_sessions(db: Session) -> list[dict]:
    rows = db.exec(select(DeferredCapture, func.count(DeferredFrame.id)).outerjoin(
        DeferredFrame, DeferredFrame.session_id == DeferredCapture.session_id,
    ).group_by(DeferredCapture.session_id).order_by(DeferredCapture.session_id))
    return [{"session_id": run.session_id, "source": run.source, "status": run.status, "stored": count}
            for run, count in rows]


def capture_context(db: Session, session_id: int) -> tuple[DeferredCapture, StudySession, list[DeferredFrame]]:
    capture = db.get(DeferredCapture, session_id)
    study = db.get(StudySession, session_id)
    if capture is None or study is None:
        raise ValueError("La sesión de captura no existe.")
    if capture.status != "finished" or not study.ended_at:
        raise ValueError("El procesamiento requiere una sesión finalizada.")
    version = "diagnostico-diferido-webcam-2026-12-04" if capture.source == "webcam" else "diagnostico-diferido-2026-12-04"
    playback = db.get(StimulusPlayback, session_id) if inspect(db.connection()).has_table("stimulus_playback") else None
    authorized = (playback.consented_at and playback.consent_version == PLAYBACK_CONSENT and capture.source == "webcam"
                  if playback is not None else study.consent_version == version)
    if capture.source not in ("synthetic", "webcam") or not study.consented_at or not authorized:
        raise ValueError("La sesión no cuenta con el consentimiento técnico correspondiente a su fuente.")
    frames = list(db.exec(select(DeferredFrame).where(
        DeferredFrame.session_id == session_id, DeferredFrame.storage_status == "stored",
    ).order_by(DeferredFrame.sequence)))
    if not frames:
        raise ValueError("La sesión finalizada no contiene fotogramas almacenados.")
    if playback is not None and any(frame.presentation_id != playback.presentation_id or frame.stimulus_ms is None
                                    for frame in frames):
        raise ValueError("Hay fotogramas sin asociación con la presentación audiovisual.")
    return capture, study, frames


def require_authorization(source: str, authorized: bool) -> None:
    if source == "webcam" and not authorized:
        raise ValueError("Para procesar tu sesión técnica de webcam, autorízala explícitamente con --authorize-webcam.")


def verify_capture(db: Session, root: Path, session_id: int) -> dict:
    capture, study, frames = capture_context(db, session_id)
    findings = []
    inputs = [ProcessingInput(run_id=0, **input_metadata(frame)) for frame in frames]
    for frame, item in zip(frames, inputs, strict=True):
        try:
            load_input(root, frame, item, study.participant_id, session_id, {})
        except InputProblem as exc:
            findings.append({"sequence": item.sequence, "error": str(exc)})
    return {"session_id": session_id, "source": capture.source, "status": capture.status, "stored": len(inputs),
            "valid": len(inputs) - len(findings), "first_sequence": inputs[0].sequence,
            "last_sequence": inputs[-1].sequence, "sequence_gaps": inputs[-1].sequence - len(inputs),
            "bytes_total": sum(item.size_bytes for item in inputs), "errors": findings}


def create_run(engine, session_id: int, provenance: dict, *, authorized: bool = False) -> int:
    with Session(engine) as db:
        capture, _, frames = capture_context(db, session_id)
        require_authorization(capture.source, authorized)
        inputs = [ProcessingInput(run_id=0, **input_metadata(frame)) for frame in frames]
        run = ProcessingRun(session_id=session_id, source=capture.source,
                            manifest_sha256=manifest_digest(inputs), provenance=provenance)
        db.add(run)
        db.flush()
        run_id = run.id
        for item in inputs:
            item.run_id = run_id
        db.add_all(inputs)
        db.commit()
        return run_id


def get_run(db: Session, run_id: int) -> ProcessingRun:
    run = db.get(ProcessingRun, run_id)
    if run is None:
        raise ValueError("La ejecución indicada no existe.")
    return run


def manifest(db: Session, run: ProcessingRun) -> list[ProcessingInput]:
    rows = list(db.exec(select(ProcessingInput).where(ProcessingInput.run_id == run.id).order_by(ProcessingInput.sequence)))
    if not rows or manifest_digest(rows) != run.manifest_sha256:
        raise ValueError("El manifiesto de esta ejecución cambió o no está completo.")
    return rows


def latest_results(db: Session, run_id: int) -> dict[tuple[str, str], ProcessingAttempt]:
    rows = db.exec(select(ProcessingAttempt).join(ProcessingResult, and_(
        ProcessingResult.run_id == ProcessingAttempt.run_id,
        ProcessingResult.frame_id == ProcessingAttempt.frame_id,
        ProcessingResult.tool == ProcessingAttempt.tool,
        ProcessingResult.latest_attempt == ProcessingAttempt.attempt,
    )).where(ProcessingResult.run_id == run_id))
    return {(row.frame_id, row.tool): row for row in rows}


def statistics(samples: list[float]) -> dict | None:
    if not samples:
        return None
    samples = sorted(samples)
    return {"count": len(samples), "min": samples[0], "median": median(samples),
            "mean": sum(samples) / len(samples), "p95": samples[ceil(len(samples) * .95) - 1], "max": samples[-1]}


def summary(db: Session, run_id: int) -> dict:
    run = get_run(db, run_id)
    inputs = manifest(db, run)
    latest = latest_results(db, run_id)
    tools = {}
    for tool, (label, _) in TOOLS.items():
        results = [row for (_, key), row in latest.items() if key == tool]
        counts = Counter(row.status for row in results)
        stages = [stage for stage in run.stages if stage["tool"] == tool]
        elapsed = sum(stage.get("elapsed_ms") or 0 for stage in stages)
        timing_keys = ("read_ms", "validation_ms", *WORKER_TIMINGS, "persistence_ms", "total_ms")
        measurements = {key: statistics([row.timings[key] for row in results if row.timings.get(key) is not None])
                        for key in timing_keys}
        processed = sum(counts[state] for state in STATES if state != "error")
        tools[tool] = {"library": label, "selected": len(inputs), "terminal": len(results), "processed": processed,
                       "pending": len(inputs) - len(results), **{state: counts[state] for state in STATES},
                       "confirmed_inputs": sum(row.confirmed_sha256 is not None for row in results),
                       "initialization_ms": sum(stage.get("setup_ms") or 0 for stage in stages),
                       "warmup_ms": sum(stage.get("warmup_ms") or 0 for stage in stages), "elapsed_ms": elapsed,
                       "frames_per_second": processed * 1000 / elapsed if elapsed else None, "timings": measurements,
                       "stage_runs": stages}
    pairs = [[latest.get((item.frame_id, tool)) for tool in TOOLS] for item in inputs]
    terminal_pairs = [pair for pair in pairs if all(row is not None for row in pair)]
    verified_pairs = sum(all(row.confirmed_sha256 == item.sha256 and row.confirmed_captured_at == item.captured_at
                             for row in pair) for item, pair in zip(inputs, pairs, strict=True)
                         if all(row is not None for row in pair))
    attempts = db.exec(select(func.count()).select_from(ProcessingAttempt).where(ProcessingAttempt.run_id == run_id)).one()
    return {"run_id": run_id, "session_id": run.session_id, "source": run.source, "status": run.status,
            "manifest_sha256": run.manifest_sha256, "selected": len(inputs), "terminal_pairs": len(terminal_pairs),
            "successful_detection_pairs": sum(all(row.status != "error" for row in pair) for pair in terminal_pairs),
            "usable_emotion_pairs": sum(all(row.status == "ok" for row in pair) for pair in terminal_pairs),
            "verified_input_pairs": verified_pairs, "attempts": attempts, "elapsed_ms": run.elapsed_ms,
            "last_error": run.last_error, "provenance": run.provenance, "tools": tools}


def result_payload(worker, original, tool: str, timings: dict) -> dict:
    packet = json.dumps({"frame_id": original.frame_id, "captured_at": original.captured_at,
                         "sha256": original.sha256, "original": base64.b64encode(original.original).decode("ascii")}) + "\n"
    result = worker.predict(original, packet)
    timings.update({key: result[key] for key in WORKER_TIMINGS if result.get(key) is not None})
    if (result.get("frame_id"), result.get("captured_at"), result.get("sha256")) != (
            original.frame_id, original.captured_at, original.sha256):
        return {"status": "error", "error_kind": "worker_protocol",
                "error_detail": result.get("detail") or "El worker no confirmó UUID, timestamp y SHA-256."}
    outcome = {"confirmed_sha256": original.sha256, "confirmed_captured_at": original.captured_at,
               "input_transforms": result.get("input_transforms")}
    status = result.get("status")
    if status == "error":
        return {**outcome, "status": "error", "error_kind": "worker", "error_detail": result.get("detail")}
    count = result.get("face_count")
    if type(count) is int and ((status == "no_face" and count == 0) or (status == "multiple_faces" and count > 1)):
        return {**outcome, "status": status, "face_count": count, "regions": result.get("regions")}
    scores = result.get("original_scores")
    emotion = result.get("predicted_emotion")
    if (status == "ok" and type(count) is int and count == 1 and isinstance(scores, dict)
            and set(scores) == set(LABELS[tool]) and isinstance(emotion, str) and emotion in scores
            and all(type(value) in (int, float) and isfinite(value) for value in scores.values())):
        return {**outcome, "status": status, "face_count": count, "regions": result.get("regions"),
                "predicted_emotion": emotion, "original_scores": scores}
    return {**outcome, "status": "error", "error_kind": "worker_protocol", "error_detail": "Salida del worker inválida."}


def persist_attempt(engine, item: ProcessingInput, tool: str, payload: dict, timings: dict, frame_started: float) -> None:
    start = perf_counter()
    with Session(engine) as db:
        head = db.get(ProcessingResult, (item.run_id, item.frame_id, tool))
        number = 1 if head is None else head.latest_attempt + 1
        if head is None:
            head = ProcessingResult(run_id=item.run_id, frame_id=item.frame_id, tool=tool, latest_attempt=number)
            db.add(head)
            db.flush()
        else:
            head.latest_attempt = number
        attempt = ProcessingAttempt(run_id=item.run_id, frame_id=item.frame_id, tool=tool, attempt=number,
                                    timings=timings.copy(), **payload)
        db.add(attempt)
        db.commit()
        timings["persistence_ms"] = (perf_counter() - start) * 1000
        timings["total_ms"] = (perf_counter() - frame_started) * 1000
        attempt.timings = timings.copy()
        db.commit()


def update_stage(engine, run_id: int, stage: dict, index: int | None = None) -> int:
    with Session(engine) as db:
        run = get_run(db, run_id)
        stages = list(run.stages)
        if index is None:
            index = len(stages)
            stages.append(stage.copy())
        else:
            stages[index] = stage.copy()
        run.stages = stages
        db.commit()
        return index


def process_stage(engine, root: Path, run_id: int, session_id: int, participant_id: int, tool: str,
                  work: list[ProcessingInput], worker_factory, progress) -> None:
    started = perf_counter()
    stage = {"tool": tool, "started_at": utc_now().isoformat(), "attempted": 0, "status": "running"}
    index = update_stage(engine, run_id, stage)
    worker = worker_factory(tool)
    try:
        ready = worker.prepare()
        stage.update(setup_ms=ready.get("setup_ms"), warmup_ms=ready.get("warmup_ms"))
        update_stage(engine, run_id, stage, index)
        if ready.get("status") != "ready":
            raise RuntimeError(f"{TOOLS[tool][0]} no pudo preparar el modelo. {ready.get('detail') or ''}".strip())
        for position, item in enumerate(work, 1):
            frame_started = perf_counter()
            timings = {}
            with Session(engine) as db:
                frame = db.get(DeferredFrame, item.frame_id)
                try:
                    original = load_input(root, frame, item, participant_id, session_id, timings)
                except InputProblem as exc:
                    original = None
                    failure = str(exc)
            if original is None:
                payload = {"status": "error", "error_kind": "integrity", "error_detail": failure}
            else:
                payload = result_payload(worker, original, tool, timings)
            persist_attempt(engine, item, tool, payload, timings, frame_started)
            stage["attempted"] += 1
            if position in (1, len(work)) or position % 25 == 0:
                with Session(engine) as db:
                    progress(summary(db, run_id)["tools"][tool])
            if not worker.alive:
                raise RuntimeError(f"{TOOLS[tool][0]} perdió la conexión con su worker.")
        stage["status"] = "completed"
    finally:
        try:
            worker.close()
        finally:
            if stage["status"] != "completed":
                stage["status"] = "interrupted"
            stage.update(ended_at=utc_now().isoformat(), elapsed_ms=(perf_counter() - started) * 1000)
            update_stage(engine, run_id, stage, index)


def execute_run(engine, root: Path, run_id: int, provenance: dict, *, authorized: bool = False,
                retry_errors: bool = False, worker_factory=SequentialWorker, progress=lambda _counts: None) -> dict:
    with Session(engine, expire_on_commit=False) as db:
        run = get_run(db, run_id)
        require_authorization(run.source, authorized)
        if provenance["fingerprint"] != run.provenance["fingerprint"]:
            raise ValueError("Cambió el código, el entorno o los pesos. Crea otra ejecución para conservar la trazabilidad.")
        capture, study, _ = capture_context(db, run.session_id)
        if capture.source != run.source:
            raise ValueError("La fuente de captura difiere del manifiesto original.")
        inputs = manifest(db, run)
        latest = latest_results(db, run_id)
        if retry_errors:
            if run.status != "completed_with_errors":
                raise ValueError("Reintentar errores requiere una ejecución completada con errores. Reanuda una interrupción primero.")
            run.retry_plan = [{"frame_id": frame_id, "tool": tool, "attempt": row.attempt}
                              for (frame_id, tool), row in latest.items() if row.status == "error"]
        elif run.status not in ("pending", "interrupted"):
            raise ValueError("La ejecución ya terminó. Consulta su estado o reintenta sus errores explícitamente.")
        planned = None if run.retry_plan is None else {(item["frame_id"], item["tool"]): item["attempt"]
                                                       for item in run.retry_plan}
        run.status = "running"
        run.started_at = run.started_at or utc_now()
        run.ended_at = run.last_error = None
        db.commit()

    started = perf_counter()
    failure = None
    try:
        for tool in TOOLS:
            if planned is None:
                work = [item for item in inputs if (item.frame_id, tool) not in latest]
            else:
                work = [item for item in inputs if (item.frame_id, tool) in planned
                        and latest[item.frame_id, tool].attempt == planned[item.frame_id, tool]]
            if work:
                process_stage(engine, root, run_id, run.session_id, study.participant_id, tool, work, worker_factory, progress)
    except KeyboardInterrupt:
        failure = "Interrumpida desde la terminal."
        raise
    except Exception as exc:
        failure = str(exc)[:500]
        raise
    finally:
        with Session(engine) as db:
            persisted = get_run(db, run_id)
            persisted.elapsed_ms += (perf_counter() - started) * 1000
            persisted.ended_at = utc_now()
            persisted.last_error = failure
            if failure:
                persisted.status = "interrupted"
            else:
                current = latest_results(db, run_id)
                persisted.status = "completed_with_errors" if any(row.status == "error" for row in current.values()) else "completed"
                persisted.retry_plan = None
            db.commit()
    with Session(engine) as db:
        return summary(db, run_id)
