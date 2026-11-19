import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from sqlalchemy import update

from backend.app.api.capture import router as capture_router
from backend.app.api.health import router as health_router
from backend.app.database.sqlite import create_tables, open_database
from backend.app.models import Frame, Prediction, utc_now
from backend.app.services.inference import Coordinator

DEFAULT_DB = Path(__file__).resolve().parents[2] / "data" / "study.sqlite3"


def create_app(db_path: Path | None = None, coordinator_factory=Coordinator) -> FastAPI:
    path = db_path if db_path is not None else Path(os.getenv("FER_DB_PATH", DEFAULT_DB))

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        engine = open_database(path)
        coordinator = coordinator_factory()
        try:
            create_tables(engine)
            with engine.begin() as connection:
                interrupted = Frame.__table__.select().with_only_columns(Frame.id).where(Frame.status == "processing")
                connection.execute(update(Prediction).where(Prediction.frame_id.in_(interrupted),
                                                             Prediction.status == "pending")
                                   .values(status="error", processed_at=utc_now(),
                                           error_detail="El servicio se interrumpió durante el procesamiento"))
                connection.execute(update(Frame).where(Frame.status == "processing").values(status="error"))
            application.state.engine = engine
            application.state.coordinator = coordinator
            yield
        finally:
            coordinator.close()
            engine.dispose()

    application = FastAPI(title="Plataforma experimental FER", version="0.2.0", lifespan=lifespan)
    application.include_router(health_router)
    application.include_router(capture_router)
    return application


app = create_app()
