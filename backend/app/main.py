import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from sqlalchemy import update
from sqlmodel import SQLModel

from backend.app.api.capture import router as capture_router
from backend.app.api.deferred_results import router as experimental_results_router
from backend.app.api.health import router as health_router
from backend.app.api.stimulus_playback import router as stimulus_router
from backend.app.database.sqlite import create_tables, open_database
from backend.app.models import Frame, Prediction, StudySession, utc_now
from backend.app.models.deferred import DeferredCapture, DeferredFrame
from backend.app.models.stimulus_playback import StimulusPlayback
from backend.app.services.deferred_storage import external_path
from backend.app.services.inference import Coordinator
from backend.app.services.stimulus_catalog import load_pilot

DEFAULT_DB = Path.home() / "Downloads" / "Estudio-FER-Datos" / "plataforma.sqlite3"
DIAGNOSTIC_DB = Path(__file__).resolve().parents[3] / "Estudio-FER-Diferido" / "captura.sqlite3"


def create_app(db_path: Path | None = None, coordinator_factory=Coordinator) -> FastAPI:
    path = db_path if db_path is not None else Path(os.getenv("FER_DB_PATH", DEFAULT_DB))

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        database = path.resolve()
        if database == DIAGNOSTIC_DB.resolve():
            raise RuntimeError("Usa una base de la plataforma separada del diagnóstico de captura.")
        default_storage = database == DEFAULT_DB.resolve()
        if default_storage:
            storage = external_path(database.parent)
            for folder in ("imagenes", "resultados"):
                (storage / folder).mkdir(parents=True, exist_ok=True)
        stimulus_id = os.getenv("FER_STIMULUS_ID")
        selected = None
        if stimulus_id:
            stimulus_root = os.getenv("FER_STIMULUS_ROOT")
            capture_root = os.getenv("FER_STIMULUS_CAPTURE_ROOT") or (database.parent / "imagenes" if default_storage else None)
            if not stimulus_root or not capture_root:
                raise RuntimeError("Configura FER_STIMULUS_ROOT y FER_STIMULUS_CAPTURE_ROOT para el piloto.")
            database = external_path(path)
            directory = external_path(Path(capture_root))
            materials = external_path(Path(stimulus_root))
            if (database.is_relative_to(directory) or database.is_relative_to(materials)
                    or directory.is_relative_to(materials) or materials.is_relative_to(directory)):
                raise RuntimeError("Separa la base, el almacén de PNG y los estímulos.")
            selected = load_pilot(materials, stimulus_id)
        engine = open_database(path)
        coordinator = coordinator_factory()
        try:
            create_tables(engine)
            SQLModel.metadata.create_all(engine, tables=[DeferredCapture.__table__, DeferredFrame.__table__,
                                                        StimulusPlayback.__table__])
            application.state.pilot_stimulus = selected
            if selected is not None:
                application.state.storage_root = directory
                directory.mkdir(parents=True, exist_ok=True)
                with engine.begin() as connection:
                    connection.exec_driver_sql("BEGIN IMMEDIATE")
                    active = DeferredCapture.__table__.select().with_only_columns(DeferredCapture.session_id).where(
                        DeferredCapture.status == "open", DeferredCapture.session_id.in_(
                            StimulusPlayback.__table__.select().with_only_columns(StimulusPlayback.session_id)),
                    )
                    connection.execute(update(StudySession).where(StudySession.id.in_(active),
                                                                 StudySession.ended_at.is_(None)).values(ended_at=utc_now()))
                    connection.execute(update(DeferredCapture).where(DeferredCapture.session_id.in_(active))
                                       .values(status="interrupted"))
            with engine.begin() as connection:
                interrupted = Frame.__table__.select().with_only_columns(Frame.id).where(Frame.status == "processing")
                connection.execute(update(Prediction).where(Prediction.frame_id.in_(interrupted),
                                                             Prediction.status == "pending")
                                   .values(status="error", processed_at=utc_now(),
                                           error_detail="El servicio se interrumpió durante el procesamiento"))
                connection.execute(update(Frame).where(Frame.status == "processing").values(status="error"))
            application.state.engine = engine
            application.state.coordinator = coordinator
            application.state.results_database = database
            yield
        finally:
            coordinator.close()
            engine.dispose()

    application = FastAPI(title="Plataforma experimental FER", version="0.2.0", lifespan=lifespan)
    application.state.experimental_results = True
    application.include_router(health_router)
    application.include_router(capture_router)
    application.include_router(stimulus_router)
    application.include_router(experimental_results_router)
    return application


app = create_app()
