from datetime import datetime, timezone
from io import BytesIO
from time import perf_counter
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, HTTPException, Request, Response
from PIL import Image, UnidentifiedImageError
from pydantic import UUID4
from sqlalchemy import update
from sqlalchemy.dialects.sqlite import insert
from sqlmodel import Session, select
from starlette.concurrency import run_in_threadpool

from backend.app.models import (
    Frame, Participant, Prediction, Presentation, StudyInvitation, StudySession, WorkerPreparation, utc_now,
)
from backend.app.schemas.capture import (
    FrameRead, PredictionRead, RegistrationCreate, RegistrationRead, SessionCreate, SessionFinish,
    SessionRead, WorkerReadiness,
)
from backend.app.services.frames import SharedFrame
from backend.app.services.inference import TOOLS
from backend.app.services.registration import PARTICIPANT_CODE, enrolled_participant, next_participant_code

router = APIRouter(prefix="/api/sessions")
MAX_PNG_BYTES = 4 * 1024 * 1024
MAX_PIXELS = 1920 * 1080
TIMINGS = ("detection_ms", "classification_ms", "decode_ms", "worker_ms", "setup_ms", "execution_ms", "ipc_ms")


def session_read(study: StudySession) -> SessionRead:
    return SessionRead(id=study.id, started_at=study.started_at, ended_at=study.ended_at)


def registration_read(study: StudySession, code: str) -> RegistrationRead:
    return RegistrationRead(**session_read(study).model_dump(), code=code, age=study.age, gender=study.gender)


@router.post("", status_code=201)
def create_session(payload: SessionCreate, request: Request) -> SessionRead:
    if not payload.consent:
        raise HTTPException(422, "Se requiere consentimiento explícito para iniciar la sesión.")
    registration_id = str(payload.registration_id) if payload.registration_id else None
    with Session(request.app.state.engine) as db:
        db.connection().exec_driver_sql("BEGIN IMMEDIATE")
        if registration_id:
            previous = db.exec(select(StudySession).where(StudySession.registration_id == registration_id)).one_or_none()
            if previous is not None:
                participant = db.get(Participant, previous.participant_id)
                if participant.code != payload.code or previous.consent_version != payload.consent_version:
                    raise HTTPException(409, "Este intento ya registró una sesión con datos distintos. Recupera la sesión guardada.")
                return session_read(previous)
            if db.get(StudyInvitation, registration_id) is not None:
                raise HTTPException(409, "Este identificador corresponde a una invitación del estudio.")
        if payload.consent_version == "piloto-2026-11-28":
            raise HTTPException(422, "Usa el formulario actualizado para registrar un participante del estudio.")
        if PARTICIPANT_CODE.fullmatch(payload.code) or enrolled_participant(db, payload.code) is not None:
            raise HTTPException(422, "Usa un código técnico como TEST-001. Este código está reservado al estudio.")
        db.execute(insert(Participant).values(code=payload.code).on_conflict_do_nothing(index_elements=["code"]))
        participant_id = db.exec(select(Participant.id).where(Participant.code == payload.code)).one()
        now = utc_now()
        study = StudySession(participant_id=participant_id, started_at=now,
                             consented_at=now, consent_version=payload.consent_version, registration_id=registration_id)
        db.add(study)
        db.flush()
        result = session_read(study)
        db.commit()
    return result


@router.post("/registration", status_code=201)
def register_participant(payload: RegistrationCreate, request: Request, response: Response) -> RegistrationRead:
    if not payload.consent:
        raise HTTPException(422, "Se requiere consentimiento explícito para iniciar la sesión.")
    response.headers["Cache-Control"] = "no-store"
    registration_id = str(payload.registration_id)
    with Session(request.app.state.engine) as db:
        db.connection().exec_driver_sql("BEGIN IMMEDIATE")
        previous = db.exec(select(StudySession).where(StudySession.registration_id == registration_id)).one_or_none()
        if previous is not None:
            if (previous.age, previous.gender, previous.consent_version) != (payload.age, payload.gender, payload.consent_version):
                raise HTTPException(409, "Este intento ya registró una sesión con otras respuestas. Recupera la sesión guardada.")
            return registration_read(previous, db.get(Participant, previous.participant_id).code)

        invitation = db.get(StudyInvitation, registration_id)
        if invitation is None:
            participant = Participant(code=next_participant_code(db))
            db.add(participant)
            db.flush()
        else:
            participant = db.get(Participant, invitation.participant_id)
            db.delete(invitation)
        now = utc_now()
        study = StudySession(participant_id=participant.id, started_at=now, consented_at=now,
                             consent_version=payload.consent_version, registration_id=registration_id,
                             age=payload.age, gender=payload.gender)
        db.add(study)
        db.flush()
        result = registration_read(study, participant.code)
        db.commit()
    return result


@router.get("/registration")
def get_registration(registration_id: Annotated[UUID4, Header(alias="X-Registration-Id")],
                     request: Request, response: Response) -> RegistrationRead:
    response.headers["Cache-Control"] = "no-store"
    with Session(request.app.state.engine) as db:
        row = db.exec(select(StudySession, Participant.code).join(Participant)
                      .where(StudySession.registration_id == str(registration_id))).one_or_none()
        if row is None:
            raise HTTPException(404, "Todavía no hay una sesión registrada.", headers={"Cache-Control": "no-store"})
        study, code = row
        return registration_read(study, code)


@router.post("/{session_id}/finish")
def finish_session(session_id: int, payload: SessionFinish, request: Request) -> SessionRead:
    with Session(request.app.state.engine) as db:
        db.execute(update(StudySession).where(StudySession.id == session_id, StudySession.ended_at.is_(None))
                   .values(ended_at=utc_now(), **payload.model_dump(exclude_none=True)))
        study = db.get(StudySession, session_id)
        if study is None:
            raise HTTPException(404, "Sesión no encontrada.")
        result = session_read(study)
        db.commit()
    return result


@router.post("/{session_id}/prepare", response_model=list[WorkerReadiness])
def prepare_workers(session_id: int, request: Request) -> list[dict]:
    coordinator = request.app.state.coordinator
    if not coordinator.slot.acquire(blocking=False):
        raise HTTPException(409, "Las herramientas están ocupadas. Intenta de nuevo.")
    try:
        with Session(request.app.state.engine) as db:
            study = db.get(StudySession, session_id)
            if study is None:
                raise HTTPException(404, "Sesión no encontrada.")
            if study.ended_at or not study.consented_at or not study.consent_version:
                raise HTTPException(409, "La sesión debe estar activa y contar con consentimiento.")
        results = coordinator.prepare()
        with Session(request.app.state.engine) as db:
            for result in results:
                db.add(WorkerPreparation(session_id=session_id, tool=result["tool"], status=result["status"],
                                         setup_ms=result.get("setup_ms"), warmup_ms=result.get("warmup_ms"),
                                         detail=result.get("detail")))
            db.commit()
        return results
    finally:
        coordinator.slot.release()


def frame_read(db: Session, frame: Frame) -> FrameRead:
    predictions = db.exec(select(Prediction).where(Prediction.frame_id == frame.id)
                          .order_by(Prediction.id)).all()
    return FrameRead(
        frame_id=frame.id, session_id=frame.session_id, presentation_id=frame.presentation_id,
        captured_at=frame.captured_at, sha256=frame.sha256, width=frame.width, height=frame.height,
        status=frame.status, capture_ms=frame.capture_ms, receive_ms=frame.receive_ms,
        sample_interval_ms=frame.sample_interval_ms,
        predictions=[PredictionRead.model_validate(item, from_attributes=True) for item in predictions],
    )


@router.get("/{session_id}/frames/{frame_id}")
def get_frame(session_id: int, frame_id: UUID, request: Request) -> FrameRead:
    with Session(request.app.state.engine) as db:
        frame = db.get(Frame, str(frame_id))
        if frame is None or frame.session_id != session_id:
            raise HTTPException(404, "Fotograma no encontrado.")
        return frame_read(db, frame)


def record_frame(request: Request, frame: Frame, original: SharedFrame) -> FrameRead:
    engine = request.app.state.engine
    coordinator = request.app.state.coordinator
    admitted = coordinator.slot.acquire(blocking=False)
    persistence_start = perf_counter()
    try:
        with Session(engine, expire_on_commit=False) as db:
            db.connection().exec_driver_sql("BEGIN IMMEDIATE")
            previous = db.get(Frame, frame.id)
            if previous is not None:
                fields = ("session_id", "presentation_id", "sha256", "captured_at", "width", "height", "sample_interval_ms")
                if any(getattr(previous, field) != getattr(frame, field) for field in fields):
                    raise HTTPException(409, "El identificador ya corresponde a otro fotograma.")
                return frame_read(db, previous)
            study = db.get(StudySession, frame.session_id)
            if study is None:
                raise HTTPException(404, "Sesión no encontrada.")
            if study.ended_at or not study.consented_at or not study.consent_version:
                raise HTTPException(409, "La sesión debe estar activa y contar con consentimiento.")
            if frame.presentation_id is not None:
                presentation = db.get(Presentation, frame.presentation_id)
                if presentation is None or presentation.session_id != frame.session_id:
                    raise HTTPException(422, "La presentación no pertenece a esta sesión.")
            frame.status = "processing" if admitted else "dropped_busy"
            db.add(frame)
            db.flush()
            if admitted:
                for tool, model in TOOLS.values():
                    db.add(Prediction(frame_id=frame.id, tool=tool, model=model))
            db.commit()
        reserve_ms = (perf_counter() - persistence_start) * 1000
        if not admitted:
            return get_frame(frame.session_id, UUID(frame.id), request).model_copy(
                update={"persistence_ms": reserve_ms},
            )

        try:
            results = {item["tool"]: item for item in coordinator.predict(original)}
        except Exception:
            results = {}
        persistence_start = perf_counter()
        with Session(engine) as db:
            stored = db.get(Frame, original.frame_id)
            predictions = db.exec(select(Prediction).where(Prediction.frame_id == original.frame_id)).all()
            stored.status = "complete"
            for prediction in predictions:
                result = results.get(prediction.tool, {"status": "error", "detail": "Sin respuesta del coordinador"})
                prediction.status = result["status"]
                prediction.face_count = result.get("face_count")
                prediction.inference_ms = result.get("inference_ms")
                prediction.input_transforms = result.get("input_transforms", [])
                prediction.error_detail = result.get("detail")
                prediction.processed_at = utc_now()
                prediction.timings = {name: result[name] for name in TIMINGS if result.get(name) is not None}
                prediction.regions = result.get("regions")
                if prediction.status == "ok":
                    prediction.predicted_emotion = result.get("predicted_emotion")
                    prediction.original_scores = result.get("original_scores")
                if prediction.status == "error":
                    stored.status = "error"
            result = frame_read(db, stored)
            db.commit()
        result.persistence_ms = reserve_ms + (perf_counter() - persistence_start) * 1000
        return result
    finally:
        if admitted:
            coordinator.slot.release()


@router.put("/{session_id}/frames/{frame_id}")
async def upload_frame(
    session_id: int, frame_id: UUID, request: Request,
    x_frame_sha256: Annotated[str, Header(pattern=r"^[0-9a-f]{64}$")],
    x_captured_at: Annotated[datetime, Header()],
    x_frame_width: Annotated[int, Header(gt=0, le=1920)],
    x_frame_height: Annotated[int, Header(gt=0, le=1080)],
    x_capture_ms: Annotated[float | None, Header(ge=0, le=60_000)] = None,
    x_presentation_id: Annotated[int | None, Header(gt=0)] = None,
    x_sample_interval_ms: Annotated[int | None, Header(ge=500, le=10_000)] = None,
    x_require_ready: Annotated[bool, Header()] = False,
) -> FrameRead:
    if x_require_ready and any(item["status"] not in ("ready", "processing") for item in request.app.state.coordinator.snapshot()):
        raise HTTPException(409, "Prepara y calienta ambos modelos antes de capturar.")
    if request.headers.get("content-type") != "image/png":
        raise HTTPException(415, "Envía el fotograma como image/png.")
    if x_captured_at.utcoffset() is None:
        raise HTTPException(422, "El timestamp debe incluir zona horaria.")
    start = perf_counter()
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > MAX_PNG_BYTES:
            raise HTTPException(413, "El fotograma excede 4 MiB.")
        body.extend(chunk)
    timestamp = x_captured_at.astimezone(timezone.utc)
    try:
        original = SharedFrame.from_bytes(bytes(body), frame_id=str(frame_id), captured_at=timestamp.isoformat(),
                                          expected_sha256=x_frame_sha256)
        body.clear()
        with Image.open(BytesIO(original.original), formats=["PNG"]) as image:
            if image.size != (x_frame_width, x_frame_height) or image.width * image.height > MAX_PIXELS:
                raise ValueError("Las dimensiones declaradas no coinciden con el PNG")
            if getattr(image, "n_frames", 1) != 1:
                raise ValueError("Se requiere un único fotograma PNG")
            image.verify()
    except (ValueError, OSError, SyntaxError, UnidentifiedImageError, Image.DecompressionBombError) as exc:
        raise HTTPException(422, f"Fotograma inválido: {exc}") from exc
    frame = Frame(
        id=str(frame_id), session_id=session_id, presentation_id=x_presentation_id,
        captured_at=timestamp, sha256=original.sha256,
        width=x_frame_width, height=x_frame_height, capture_ms=x_capture_ms,
        receive_ms=(perf_counter() - start) * 1000,
        sample_interval_ms=x_sample_interval_ms,
    )
    return await run_in_threadpool(record_frame, request, frame, original)
