from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import UUID4, BaseModel, Field, StrictBool
from sqlmodel import Session, select
from starlette.concurrency import run_in_threadpool

from backend.app.api.deferred import capture_read, read_png, record_frame
from backend.app.api.deferred_results import require_loopback
from backend.app.models import Presentation, Stimulus, StudySession, utc_now
from backend.app.models.deferred import DeferredCapture
from backend.app.models.stimulus_playback import PLAYBACK_CONSENT, StimulusPlayback
from backend.app.schemas.deferred import CaptureCounts

router = APIRouter(prefix="/api/stimulus-playback", dependencies=[Depends(require_loopback)])
Registration = Annotated[UUID4, Header(alias="X-Registration-Id")]


class PlaybackStart(BaseModel):
    consent: StrictBool
    attempt_id: UUID4
    video_id: UUID4


class PlaybackFinish(BaseModel):
    counts: CaptureCounts | None = None
    completed: StrictBool
    ended_ms: Annotated[float, Field(ge=1000, le=600_250)] | None = None


def pilot(request: Request):
    if request.app.state.pilot_stimulus is None:
        raise HTTPException(404, "El piloto de video no está habilitado.")
    return request.app.state.pilot_stimulus


def active_registration(db: Session, session_id: int, registration_id: UUID) -> StudySession:
    study = db.get(StudySession, session_id)
    if study is None or study.registration_id != str(registration_id) or not study.consented_at:
        raise HTTPException(404, "Sesión no encontrada.")
    return study


@router.get("/availability")
def availability(request: Request):
    return {"enabled": request.app.state.pilot_stimulus is not None}


@router.get("/sessions/{session_id}")
def playback_status(request: Request, session_id: int, registration_id: Registration):
    selected = pilot(request)
    with Session(request.app.state.engine) as db:
        study = active_registration(db, session_id, registration_id)
        run = db.get(DeferredCapture, session_id)
        return {"status": run.status if run else "closed" if study.ended_at else "ready", "video_id": selected.token}


@router.get("/media/{video_id}")
def media(request: Request, video_id: UUID):
    selected = pilot(request)
    if video_id != selected.token or selected.path.resolve() != selected.path or not selected.path.is_file():
        raise HTTPException(404, "Video no disponible.")
    return FileResponse(selected.path, media_type="video/mp4", headers={"Cache-Control": "no-store"})


@router.post("/sessions/{session_id}/start")
def start(request: Request, session_id: int, registration_id: Registration, payload: PlaybackStart):
    selected = pilot(request)
    if not payload.consent or payload.video_id != selected.token:
        raise HTTPException(422, "Confirma el almacenamiento para este video.")
    with Session(request.app.state.engine) as db:
        db.connection().exec_driver_sql("BEGIN IMMEDIATE")
        study = active_registration(db, session_id, registration_id)
        existing = db.get(DeferredCapture, session_id)
        if existing is not None:
            playback = db.get(StimulusPlayback, study.id)
            if (existing.status == "open" and not study.ended_at and playback is not None
                    and playback.attempt_id == str(payload.attempt_id)):
                return {"presentation_id": playback.presentation_id}
            raise HTTPException(409, "La sesión ya tiene una presentación. Confirma su cierre antes de continuar.")
        if study.ended_at:
            raise HTTPException(409, "La sesión ya se cerró.")
        stimulus = db.exec(select(Stimulus).where(Stimulus.code == selected.code)).one_or_none()
        if stimulus is None:
            stimulus = Stimulus(code=selected.code, title=selected.title, local_path=selected.relative_path)
            db.add(stimulus)
            db.flush()
        presentation = Presentation(session_id=study.id, stimulus_id=stimulus.id, sequence=1)
        db.add(presentation)
        db.add(DeferredCapture(session_id=study.id, source="webcam"))
        db.flush()
        playback = StimulusPlayback(session_id=study.id, presentation_id=presentation.id, attempt_id=str(payload.attempt_id),
                                    consented_at=utc_now(), consent_version=PLAYBACK_CONSENT,
                                    duration_ms=selected.duration_ms, stimulus_sha256=selected.sha256)
        db.add(playback)
        db.commit()
        return {"presentation_id": presentation.id}


@router.put("/sessions/{session_id}/frames/{frame_id}")
async def frame(
    request: Request, session_id: int, frame_id: UUID4, registration_id: Registration,
    x_frame_sha256: Annotated[str, Header(pattern=r"^[0-9a-f]{64}$")],
    x_captured_at: Annotated[datetime, Header()],
    x_frame_width: Annotated[int, Header(gt=0, le=640)],
    x_frame_height: Annotated[int, Header(gt=0, le=480)],
    x_sequence: Annotated[int, Header(gt=0, le=600)],
    x_presentation_id: Annotated[int, Header(gt=0)],
    x_stimulus_ms: Annotated[float, Header(ge=1000, le=600_250)],
    x_observed_interval_ms: Annotated[float | None, Header(ge=0, le=86_400_000)] = None,
):
    pilot(request)
    stored, original = await read_png(request, session_id, frame_id, x_frame_sha256, x_captured_at,
                                      x_frame_width, x_frame_height, x_sequence, x_observed_interval_ms, x_presentation_id)
    stored.stimulus_ms = x_stimulus_ms
    receipt = await run_in_threadpool(record_frame, request, stored, original, registration_id=registration_id)
    return {"frame_id": receipt.frame_id, "sha256": receipt.sha256}


@router.post("/sessions/{session_id}/finish")
def finish(request: Request, session_id: int, registration_id: Registration, payload: PlaybackFinish):
    pilot(request)
    with Session(request.app.state.engine) as db:
        db.connection().exec_driver_sql("BEGIN IMMEDIATE")
        study = active_registration(db, session_id, registration_id)
        run = db.get(DeferredCapture, session_id)
        playback = db.get(StimulusPlayback, session_id)
        if run is None or playback is None:
            raise HTTPException(404, "Presentación no encontrada.")
        if run.status != "open":
            return {"status": run.status}
        counts = payload.counts
        if counts is not None:
            current = capture_read(db, run, study)
            if (not counts.confirmed <= current.stored <= counts.sent
                    or not current.last_sequence <= counts.opportunities <= int((playback.duration_ms + 250) // 1000)):
                raise HTTPException(409, "No se pudieron conciliar los fotogramas de la presentación.")
            run.client_counts = counts.model_dump(mode="json", exclude_none=True)
        if payload.completed:
            ended_ms = payload.ended_ms
            if (ended_ms is None or abs(ended_ms - playback.duration_ms) > 250 or counts is None
                    or counts.opportunities != int(ended_ms // 1000) or counts.errors):
                raise HTTPException(422, "La reproducción todavía no se ha confirmado hasta el final.")
            playback.ended_ms = ended_ms
        run.status = "finished" if payload.completed else "interrupted"
        study.ended_at = study.ended_at or utc_now()
        db.commit()
        return {"status": run.status}
