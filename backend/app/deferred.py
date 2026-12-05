import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from sqlalchemy import inspect, update
from sqlmodel import SQLModel

from backend.app.api.deferred import router
from backend.app.api.deferred_results import router as results_router
from backend.app.database.sqlite import create_tables, open_database
from backend.app.models import StudySession, utc_now
from backend.app.models.deferred import DeferredCapture, DeferredFrame
from backend.app.services.deferred_storage import external_path

PAGE = Path(__file__).with_name("diagnostics")


def create_deferred_app(db_path: Path | None = None, storage_root: Path | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(application: FastAPI):
        database = db_path or os.getenv("FER_DEFERRED_DB_PATH")
        directory = storage_root or os.getenv("FER_DEFERRED_ROOT")
        if not database or not directory:
            raise RuntimeError("Configura FER_DEFERRED_DB_PATH y FER_DEFERRED_ROOT para el diagnóstico local.")
        database, directory = external_path(Path(database)), external_path(Path(directory))
        if database.is_relative_to(directory):
            raise RuntimeError("Ubica SQLite aparte del directorio de imágenes.")
        existing = database.exists()
        engine = open_database(database)
        try:
            if existing and not inspect(engine).has_table("deferred_capture"):
                raise RuntimeError("El diagnóstico requiere una base nueva o una base diferida de pruebas existente.")
            directory.mkdir(parents=True, exist_ok=True)
            create_tables(engine)
            SQLModel.metadata.create_all(engine, tables=[DeferredCapture.__table__, DeferredFrame.__table__])
            with engine.begin() as connection:
                connection.exec_driver_sql("BEGIN IMMEDIATE")
                if "source" not in {column["name"] for column in inspect(connection).get_columns("deferred_capture")}:
                    connection.exec_driver_sql(
                        "ALTER TABLE deferred_capture ADD COLUMN source VARCHAR(9) NOT NULL DEFAULT 'synthetic' "
                        "CHECK (source IN ('synthetic', 'webcam'))"
                    )
                interrupted = DeferredCapture.__table__.select().with_only_columns(DeferredCapture.session_id).where(
                    DeferredCapture.status == "open",
                )
                connection.execute(update(StudySession).where(StudySession.id.in_(interrupted),
                                                             StudySession.ended_at.is_(None)).values(ended_at=utc_now()))
                connection.execute(update(DeferredCapture).where(DeferredCapture.status == "open").values(status="interrupted"))
            application.state.engine = engine
            application.state.storage_root = directory
            application.state.results_database = database
            yield
        finally:
            engine.dispose()

    app = FastAPI(title="Diagnóstico local de captura diferida FER", lifespan=lifespan)
    app.include_router(router)
    app.include_router(results_router)

    @app.get("/", include_in_schema=False)
    def page():
        return FileResponse(PAGE / "deferred.html", headers={
            "Cache-Control": "no-store", "Permissions-Policy": "camera=(self), microphone=()",
        })

    @app.get("/diagnostico-diferido.js", include_in_schema=False)
    def script():
        return FileResponse(PAGE / "deferred.js", media_type="text/javascript", headers={"Cache-Control": "no-store"})

    return app


app = create_deferred_app()


if __name__ == "__main__":
    import uvicorn

    folder = Path(__file__).resolve().parents[3] / "Estudio-FER-Diferido"
    images = folder / "imagenes"
    print(f"Carpeta de imágenes: {images}", flush=True)
    uvicorn.run(create_deferred_app(folder / "captura.sqlite3", images), host="127.0.0.1", port=8030)
