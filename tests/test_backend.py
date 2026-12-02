from fastapi.testclient import TestClient
from sqlalchemy import inspect, text
from sqlalchemy.exc import OperationalError

from backend.app.main import create_app


def test_health_and_database_schema(tmp_path):
    database = tmp_path / "study.sqlite3"
    app = create_app(database)
    with TestClient(app) as client:
        response = client.get("/api/health")
        assert response.status_code == 200
        assert response.json() == {"status": "ok", "database": "ok"}
        engine = app.state.engine
        assert set(inspect(engine).get_table_names()) == {
            "participant", "study_session", "stimulus", "presentation", "frame",
            "prediction", "selfreport", "workerpreparation", "participant_code_sequence", "study_invitation",
        }
        with engine.connect() as connection:
            assert connection.execute(text("PRAGMA foreign_keys")).scalar_one() == 1

    assert database.is_file()


def test_health_reports_sqlite_failure(tmp_path, monkeypatch):
    app = create_app(tmp_path / "study.sqlite3")
    with TestClient(app) as client:
        def fail_to_connect():
            raise OperationalError("connect", None, RuntimeError("test failure"))

        monkeypatch.setattr(app.state.engine, "connect", fail_to_connect)
        response = client.get("/api/health")

    assert response.status_code == 503
    assert response.json() == {"detail": "Base de datos no disponible."}
