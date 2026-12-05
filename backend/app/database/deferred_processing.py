import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import create_engine, inspect, update
from sqlmodel import SQLModel

from backend.app.models import utc_now
from backend.app.models.deferred_processing import ProcessingAttempt, ProcessingInput, ProcessingResult, ProcessingRun

PROCESSING_TABLES = [model.__table__ for model in (ProcessingRun, ProcessingInput, ProcessingResult, ProcessingAttempt)]


def open_readonly(path: Path):
    def connect():
        db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
        db.execute("PRAGMA query_only=ON")
        return db

    return create_engine("sqlite://", creator=connect)


def require_capture_schema(engine) -> None:
    schema = inspect(engine)
    if not {"deferred_capture", "deferred_frame", "study_session"} <= set(schema.get_table_names()):
        raise ValueError("La base SQLite no corresponde al diagnóstico de captura diferida.")
    if "source" not in {column["name"] for column in schema.get_columns("deferred_capture")}:
        raise ValueError("Actualiza primero el esquema con el diagnóstico de captura diferida.")


def prepare_processing_schema(engine) -> None:
    require_capture_schema(engine)
    with engine.begin() as connection:
        connection.exec_driver_sql("BEGIN IMMEDIATE")
        SQLModel.metadata.create_all(connection, tables=PROCESSING_TABLES)
        connection.execute(update(ProcessingRun).where(ProcessingRun.status == "running").values(
            status="interrupted", ended_at=utc_now(), last_error="El proceso anterior terminó sin confirmar el cierre.",
        ))


def lock_path(database: Path) -> Path:
    return database.with_name(database.name + ".processing.lock")


@contextmanager
def processing_lock(database: Path, *, probe: bool = False):
    # Keep the lock file in place so all processes lock the same inode.
    with lock_path(database).open("r+b" if probe else "a+b") as handle:
        handle.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise BlockingIOError("Ya hay un procesamiento activo para esta base SQLite.") from exc
        yield


def processing_active(database: Path) -> bool:
    try:
        with processing_lock(database, probe=True):
            return False
    except FileNotFoundError:
        return False
    except BlockingIOError:
        return True
