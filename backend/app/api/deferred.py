import errno
import sqlite3
from datetime import datetime, timezone
from io import BytesIO
from time import perf_counter
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Header, HTTPException, Request
from PIL import Image
from sqlalchemy import func
from sqlalchemy.exc import OperationalError
from sqlmodel import Session, select
from starlette.concurrency import run_in_threadpool

from backend.app.models import Participant, Presentation, StudySession, utc_now
from backend.app.models.deferred import DeferredCapture, DeferredFrame
from backend.app.models.stimulus_playback import StimulusPlayback
from backend.app.schemas.deferred import CaptureCounts, DeferredCaptureRead, DeferredFrameRead, DiagnosticConsent
from backend.app.services import deferred_storage as storage
from backend.app.services.frames import SharedFrame

router = APIRouter(prefix="/api/deferred")


def capture_read(db: Session, run: DeferredCapture, study: StudySession) -> DeferredCaptureRead:
    stored, last_sequence, bytes_total = db.exec(select(
        func.count(DeferredFrame.id), func.coalesce(func.max(DeferredFrame.sequence), 0),
        func.coalesce(func.sum(DeferredFrame.size_bytes), 0),
    ).where(DeferredFrame.session_id == study.id)).one()
    return DeferredCaptureRead(session_id=study.id, source=run.source, status=run.status, started_at=study.started_at,
                               ended_at=study.ended_at, stored=stored, last_sequence=last_sequence,
                               gaps_through_last_sequence=last_sequence - stored, bytes_total=bytes_total,
                               client_counts=run.client_counts)


def require_capture(db: Session, session_id: int) -> tuple[DeferredCapture, StudySession]:
    run = db.get(DeferredCapture, session_id)
    if run is None:
        raise HTTPException(404, "No existe esa sesión de diagnóstico.")
    return run, db.get(StudySession, session_id)


def frame_read(frame: DeferredFrame, run: DeferredCapture) -> DeferredFrameRead:
    return DeferredFrameRead(frame_id=frame.id, source=run.source, **frame.model_dump(exclude={"id"}))


@router.post("/sessions", status_code=201)
def start_session(payload: DiagnosticConsent, request: Request) -> DeferredCaptureRead:
    if not payload.consent:
        raise HTTPException(422, "Confirma el almacenamiento local de imágenes para esta prueba.")
    with Session(request.app.state.engine) as db:
        code_prefix = "CAM" if payload.source == "webcam" else "SYNTH"
        participant = Participant(code=f"{code_prefix}-DEFERRED-{uuid4()}")
        db.add(participant)
        db.flush()
        now = utc_now()
        consent_version = "diagnostico-diferido-2026-12-04"
        if payload.source == "webcam":
            consent_version = "diagnostico-diferido-webcam-2026-12-04"
        study = StudySession(participant_id=participant.id, started_at=now, consented_at=now,
                             consent_version=consent_version)
        db.add(study)
        db.flush()
        run = DeferredCapture(session_id=study.id, source=payload.source)
        db.add(run)
        db.flush()
        result = capture_read(db, run, study)
        db.commit()
        return result


@router.get("/sessions/{session_id}")
def get_session(session_id: int, request: Request) -> DeferredCaptureRead:
    with Session(request.app.state.engine) as db:
        return capture_read(db, *require_capture(db, session_id))


@router.post("/sessions/{session_id}/finish")
def finish_session(session_id: int, counts: CaptureCounts, request: Request) -> DeferredCaptureRead:
    with Session(request.app.state.engine) as db:
        db.connection().exec_driver_sql("BEGIN IMMEDIATE")
        run, study = require_capture(db, session_id)
        result = capture_read(db, run, study)
        final_counts = counts.model_dump(mode="json", exclude_none=True)
        if run.status != "open":
            if run.client_counts is not None and run.client_counts != final_counts:
                raise HTTPException(409, "La sesión ya se cerró con otros contadores.")
            return result
        if not counts.confirmed <= result.stored <= counts.sent or result.last_sequence > counts.opportunities:
            raise HTTPException(409, "Los contadores no corresponden a los fotogramas guardados.")
        run.client_counts = final_counts
        run.status = "finished"
        study.ended_at = utc_now()
        finished = capture_read(db, run, study)
        db.commit()
        return finished


@router.get("/sessions/{session_id}/frames/{frame_id}")
def get_frame(session_id: int, frame_id: UUID, request: Request) -> DeferredFrameRead:
    with Session(request.app.state.engine) as db:
        frame = db.get(DeferredFrame, str(frame_id))
        if frame is None or frame.session_id != session_id:
            raise HTTPException(404, "El fotograma aún no tiene un registro confirmado.")
        try:
            run, study = require_capture(db, session_id)
            path = storage.checked_frame_path(request.app.state.storage_root, frame, study.participant_id)
            if storage.file_status(path, frame.size_bytes, frame.sha256) != "valid":
                raise HTTPException(409, "El registro existe, pero su archivo requiere una auditoría de integridad.")
        except (ValueError, RuntimeError, OSError) as exc:
            raise HTTPException(409, "La ruta del registro requiere una auditoría de integridad.") from exc
        return frame_read(frame, run)


def record_frame(request: Request, frame: DeferredFrame, original: SharedFrame, *,
                 registration_id: UUID | None = None) -> DeferredFrameRead:
    try:
        with Session(request.app.state.engine) as db:
            db.connection().exec_driver_sql("BEGIN IMMEDIATE")
            run, study = require_capture(db, frame.session_id)
            if registration_id is not None:
                playback = db.get(StimulusPlayback, study.id)
                if study.registration_id != str(registration_id) or playback is None:
                    raise HTTPException(404, "Presentación no encontrada.")
                if frame.presentation_id != playback.presentation_id:
                    raise HTTPException(422, "El fotograma no corresponde a la presentación.")
                if (frame.stimulus_ms is None or not frame.sequence * 1000 <= frame.stimulus_ms < (frame.sequence + 1) * 1000
                        or frame.stimulus_ms > playback.duration_ms + 250):
                    raise HTTPException(422, "El tiempo del fotograma no corresponde a la oportunidad de captura.")
            previous = db.get(DeferredFrame, frame.id)
            if previous is not None:
                immutable = ("session_id", "presentation_id", "sequence", "captured_at", "sha256", "width", "height",
                             "observed_interval_ms")
                if (any(getattr(previous, key) != getattr(frame, key) for key in immutable)
                        or registration_id is not None and previous.stimulus_ms != frame.stimulus_ms):
                    raise HTTPException(409, "El identificador ya corresponde a otro fotograma.")
                storage.checked_frame_path(request.app.state.storage_root, previous, study.participant_id)
                storage.store_original(request.app.state.storage_root, previous.relative_path, original.original, frame.sha256)
                return frame_read(previous, run)
            if run.status != "open" or study.ended_at or not study.consented_at:
                raise HTTPException(409, "La sesión de diagnóstico está cerrada o interrumpida.")
            duplicate_sequence = db.exec(select(DeferredFrame.id).where(
                DeferredFrame.session_id == frame.session_id, DeferredFrame.sequence == frame.sequence,
            )).first()
            if duplicate_sequence is not None:
                raise HTTPException(409, "La oportunidad de captura ya tiene un fotograma.")
            if frame.presentation_id is not None:
                presentation = db.get(Presentation, frame.presentation_id)
                if presentation is None or presentation.session_id != frame.session_id:
                    raise HTTPException(422, "La presentación no pertenece a esta sesión.")
                if registration_id is None:
                    frame.stimulus_ms = (frame.captured_at - presentation.started_at).total_seconds() * 1000
                    if frame.stimulus_ms < 0:
                        raise HTTPException(422, "La captura precede al inicio de la presentación.")
            frame.relative_path = storage.frame_path(study.participant_id, frame.session_id, frame.presentation_id, frame.id)
            db.add(frame)
            db.flush()
            started = perf_counter()
            storage.store_original(request.app.state.storage_root, frame.relative_path, original.original, frame.sha256)
            frame.storage_ms = (perf_counter() - started) * 1000
            result = frame_read(frame, run)
            db.commit()
            return result
    except FileExistsError as exc:
        raise HTTPException(409, "El archivo existente requiere una auditoría y se conservó intacto.") from exc
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(409, "La ruta del fotograma no cumple las reglas del almacén.") from exc
    except OSError as exc:
        full = exc.errno in (errno.ENOSPC, getattr(errno, "EDQUOT", -1)) or getattr(exc, "winerror", None) in (39, 112)
        status = 507 if full else 500
        raise HTTPException(status, "Espacio insuficiente." if full else "Falló la escritura del PNG.") from exc
    except OperationalError as exc:
        full = getattr(exc.orig, "sqlite_errorcode", None) == sqlite3.SQLITE_FULL
        raise HTTPException(507 if full else 503, "SQLite no pudo confirmar el registro.") from exc


@router.put("/sessions/{session_id}/frames/{frame_id}")
async def upload_frame(
    session_id: int, frame_id: UUID, request: Request,
    x_frame_sha256: Annotated[str, Header(pattern=r"^[0-9a-f]{64}$")],
    x_captured_at: Annotated[datetime, Header()],
    x_frame_width: Annotated[int, Header(gt=0, le=640)],
    x_frame_height: Annotated[int, Header(gt=0, le=480)],
    x_sequence: Annotated[int, Header(gt=0, le=2_147_483_647)],
    x_observed_interval_ms: Annotated[float | None, Header(ge=0, le=86_400_000)] = None,
    x_presentation_id: Annotated[int | None, Header(gt=0)] = None,
) -> DeferredFrameRead:
    frame, original = await read_png(request, session_id, frame_id, x_frame_sha256, x_captured_at,
                                     x_frame_width, x_frame_height, x_sequence, x_observed_interval_ms, x_presentation_id)
    return await run_in_threadpool(record_frame, request, frame, original)


async def read_png(request: Request, session_id: int, frame_id: UUID, x_frame_sha256: str, x_captured_at: datetime,
                   x_frame_width: int, x_frame_height: int, x_sequence: int, x_observed_interval_ms: float | None,
                   x_presentation_id: int | None) -> tuple[DeferredFrame, SharedFrame]:
    if request.headers.get("content-type") != "image/png":
        raise HTTPException(415, "Envía el PNG original como image/png.")
    if x_captured_at.utcoffset() is None:
        raise HTTPException(422, "La fecha de captura debe incluir zona horaria.")
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > storage.MAX_PNG_BYTES:
            raise HTTPException(413, "El PNG excede 2 MiB.")
        body.extend(chunk)
    timestamp = x_captured_at.astimezone(timezone.utc)
    try:
        original = SharedFrame.from_bytes(bytes(body), frame_id=str(frame_id), captured_at=timestamp.isoformat(),
                                          expected_sha256=x_frame_sha256)
        if not original.original.endswith(b"\x00\x00\x00\x00IEND\xaeB`\x82"):
            raise ValueError("El PNG está incompleto.")
        with Image.open(BytesIO(original.original), formats=["PNG"]) as png:
            if png.size != (x_frame_width, x_frame_height) or getattr(png, "n_frames", 1) != 1:
                raise ValueError("El tamaño o número de fotogramas del PNG es incorrecto.")
            png.verify()
        with Image.open(BytesIO(original.original), formats=["PNG"]) as png:
            png.load()
    except (ValueError, OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise HTTPException(422, "Los bytes, SHA-256 o dimensiones del PNG son inválidos.") from exc
    frame = DeferredFrame(id=str(frame_id), session_id=session_id, presentation_id=x_presentation_id,
                          sequence=x_sequence, captured_at=timestamp, sha256=original.sha256,
                          width=x_frame_width, height=x_frame_height, observed_interval_ms=x_observed_interval_ms,
                          size_bytes=len(original.original), storage_ms=0)
    return frame, original


@router.get("/audit")
def audit(request: Request) -> dict:
    with Session(request.app.state.engine) as db:
        return storage.audit_storage(db, request.app.state.storage_root)
