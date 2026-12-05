from pathlib import Path

from sqlalchemy import URL, Engine, event, inspect
from sqlmodel import SQLModel, create_engine

from backend.app import models  # noqa: F401 - register the table definitions


def open_database(path: Path) -> Engine:
    path.parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(
        URL.create("sqlite", database=str(path)),
        connect_args={"check_same_thread": False},
    )

    @event.listens_for(engine, "connect")
    def enable_foreign_keys(connection, _record) -> None:
        with connection:
            connection.execute("PRAGMA foreign_keys=ON")

    return engine


def create_tables(engine: Engine) -> None:
    SQLModel.metadata.create_all(engine, tables=[table for table in SQLModel.metadata.sorted_tables
                                                if not table.info.get("deferred_diagnostic")])
    migrate_capture_schema(engine)
    with engine.begin() as connection:
        connection.exec_driver_sql("BEGIN IMMEDIATE")
        columns = {column["name"] for column in inspect(connection).get_columns("study_session")}
        for name, definition in {"registration_id": "VARCHAR(36)", "age": "INTEGER", "gender": "VARCHAR"}.items():
            if name not in columns:
                connection.exec_driver_sql(f"ALTER TABLE study_session ADD COLUMN {name} {definition}")
        connection.exec_driver_sql(
            "CREATE UNIQUE INDEX IF NOT EXISTS ix_study_session_registration_id ON study_session (registration_id)"
        )


def migrate_capture_schema(engine: Engine) -> None:
    with engine.connect() as connection:
        columns = {
            table: {column["name"] for column in inspect(connection).get_columns(table)}
            for table in ("frame", "study_session", "prediction")
        }
        additions = {
            "study_session": {"consent_version": "VARCHAR", "skipped_samples": "INTEGER NOT NULL DEFAULT 0",
                              "unconfirmed_samples": "INTEGER NOT NULL DEFAULT 0",
                              "selected_samples": "INTEGER", "sent_samples": "INTEGER",
                              "received_samples": "INTEGER", "complete_pairs": "INTEGER"},
            "prediction": {"error_detail": "VARCHAR", "timings": "JSON", "regions": "JSON"},
            "frame": {"sample_interval_ms": "INTEGER"},
        }
        legacy = "session_id" not in columns["frame"]
        if not legacy and all(fields.keys() <= columns[table] for table, fields in additions.items()):
            return
        connection.commit()
        connection.exec_driver_sql("PRAGMA foreign_keys=OFF")
        connection.commit()
        try:
            connection.exec_driver_sql("BEGIN IMMEDIATE")
            if legacy:
                connection.exec_driver_sql("""
                    CREATE TABLE frame_capture (
                        id VARCHAR(36) PRIMARY KEY NOT NULL,
                        session_id INTEGER NOT NULL REFERENCES study_session(id),
                        presentation_id INTEGER REFERENCES presentation(id),
                        captured_at DATETIME NOT NULL,
                        sha256 VARCHAR(64) NOT NULL CHECK(length(sha256) = 64),
                        width INTEGER, height INTEGER, capture_ms FLOAT, receive_ms FLOAT,
                        status VARCHAR NOT NULL CHECK(status IN ('processing', 'complete', 'error', 'dropped_busy'))
                    )
                """)
                connection.exec_driver_sql("""
                    INSERT INTO frame_capture (id, session_id, presentation_id, captured_at, sha256, status)
                    SELECT frame.id, presentation.session_id, frame.presentation_id, frame.captured_at,
                           frame.sha256, 'complete'
                    FROM frame LEFT JOIN presentation ON presentation.id = frame.presentation_id
                """)
                connection.exec_driver_sql("DROP TABLE frame")
                connection.exec_driver_sql("ALTER TABLE frame_capture RENAME TO frame")
                connection.exec_driver_sql("CREATE INDEX ix_frame_session_id ON frame (session_id)")
                connection.exec_driver_sql("CREATE INDEX ix_frame_presentation_id ON frame (presentation_id)")
            for table, fields in additions.items():
                for name, type_sql in fields.items():
                    if name not in columns[table]:
                        connection.exec_driver_sql(f"ALTER TABLE {table} ADD COLUMN {name} {type_sql}")
            if connection.exec_driver_sql("PRAGMA foreign_key_check").first() is not None:
                raise RuntimeError("La migración encontró referencias SQLite inválidas")
            connection.commit()
        except BaseException:
            connection.rollback()
            raise
        finally:
            connection.exec_driver_sql("PRAGMA foreign_keys=ON")
            connection.commit()
