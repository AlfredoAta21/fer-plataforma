import errno
import os
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from hashlib import sha256
from io import BytesIO
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import inspect
from sqlalchemy.exc import OperationalError
from sqlmodel import Session, select

from backend.app.deferred import create_deferred_app
from backend.app.main import create_app
from backend.app.models import Frame, Participant, Prediction, Presentation, Stimulus, StudySession, WorkerPreparation, utc_now
from backend.app.models.deferred import DeferredCapture, DeferredFrame
from backend.app.services import deferred_storage as storage

SESSIONS = "/api/deferred/sessions"
AUDIT = "/api/deferred/audit"


@pytest.fixture
def png():
    output = BytesIO()
    Image.new("RGB", (640, 480), (95, 134, 177)).save(output, format="PNG")
    return output.getvalue()


@pytest.fixture
def setup(tmp_path):
    return create_deferred_app(tmp_path / "deferred.sqlite3", tmp_path / "images"), tmp_path / "images"


def start(client, *, source=None):
    body = {"consent": True}
    if source is not None:
        body["source"] = source
    response = client.post(SESSIONS, json=body)
    assert response.status_code == 201, response.text
    assert response.json()["source"] == (source or "synthetic")
    return response.json()["session_id"]


def sample(session_id, png, sequence=1, *, start_at=None):
    return f"{SESSIONS}/{session_id}/frames/{uuid4()}", {
        "content": png,
        "headers": {"Content-Type": "image/png", "X-Frame-Sha256": sha256(png).hexdigest(),
                    "X-Captured-At": (start_at or utc_now()).isoformat(), "X-Frame-Width": "640",
                    "X-Frame-Height": "480", "X-Sequence": str(sequence)},
    }


def finish(client, session_id, *, opportunities=1, stored=1):
    payload = {"opportunities": opportunities, "selected": stored, "sent": stored, "confirmed": stored,
               "skipped": opportunities - stored, "errors": 0}
    return client.post(f"{SESSIONS}/{session_id}/finish", json=payload)


@pytest.mark.parametrize("source", [None, "webcam"])
def test_deferred_saves_original_and_never_creates_predictions(setup, png, monkeypatch, source):
    from backend.app.services.inference import Coordinator

    def unexpected(*args, **kwargs):
        raise AssertionError("El diagnóstico no utiliza el coordinador FER")

    for name in ("__init__", "prepare", "predict"):
        monkeypatch.setattr(Coordinator, name, unexpected)
    app, root = setup
    with TestClient(app) as client:
        assert client.post(SESSIONS, json={"consent": False, "source": source or "synthetic"}).status_code == 422
        assert client.post(SESSIONS, json={"consent": True, "source": "otro"}).status_code == 422
        assert client.get("/").headers["Permissions-Policy"] == "camera=(self), microphone=()"
        assert client.get("/api/workers").status_code == 404
        session_id = start(client, source=source)
        captured_at = utc_now()
        first_path, first_body = sample(session_id, png, start_at=captured_at)
        first = client.put(first_path, **first_body)
        assert first.status_code == 200, first.text
        item = first.json()
        assert item["frame_id"] == first_path.split("/")[-1]
        assert item["source"] == (source or "synthetic")
        assert item["session_id"] == session_id and item["presentation_id"] is None and item["stimulus_ms"] is None
        assert item["sha256"] == sha256(png).hexdigest()
        assert item["size_bytes"] == len(png) and (item["width"], item["height"]) == (640, 480)
        assert item["relative_path"].endswith(f"/sin-presentacion/{item['frame_id']}.png")
        assert item["captured_at"].endswith("Z") and item["sample_interval_ms"] == 1000
        assert item["observed_interval_ms"] is None
        assert item["storage_status"] == "stored" and item["processing_status"] == "pending"
        assert (root / item["relative_path"]).read_bytes() == png
        assert client.get(first_path).json() == item
        assert client.put(first_path, **first_body).json() == item

        later, payload = sample(session_id, png, sequence=3, start_at=captured_at + timedelta(seconds=2))
        payload["headers"]["X-Observed-Interval-Ms"] = "2000"
        assert client.put(later, **payload).json()["observed_interval_ms"] == 2000
        with Session(app.state.engine) as db:
            record = db.get(DeferredCapture, session_id)
            study = db.get(StudySession, session_id)
            assert record.source == item["source"] and study.consented_at is not None
            if source == "webcam":
                assert "webcam" in study.consent_version
                assert db.get(Participant, study.participant_id).code.startswith("CAM-DEFERRED-")
            rows = db.exec(select(DeferredFrame).order_by(DeferredFrame.sequence)).all()
            assert [row.sequence for row in rows] == [1, 3]
            assert not db.exec(select(Presentation)).all()
            assert not db.exec(select(Frame)).all()
            assert not db.exec(select(Prediction)).all()
            assert not db.exec(select(WorkerPreparation)).all()
        result = finish(client, session_id, opportunities=3, stored=2)
        assert result.status_code == 200
        assert result.json()["source"] == item["source"]
        assert result.json()["gaps_through_last_sequence"] == 1
        assert result.json()["client_counts"]["skipped"] == 1 and result.json()["ended_at"]
        assert finish(client, session_id, opportunities=3, stored=2).json() == result.json()
        assert finish(client, session_id, opportunities=4, stored=2).status_code == 409
        next_path, next_body = sample(session_id, png, sequence=4)
        assert client.put(next_path, **next_body).status_code == 409


def test_deferred_migrates_historical_source_without_rewriting_existing_png(tmp_path, png):
    database = tmp_path / "deferred.sqlite3"
    root = tmp_path / "images"
    app = create_deferred_app(database, root)
    with TestClient(app) as client:
        session_id = start(client)
        path, body = sample(session_id, png)
        previous = client.put(path, **body).json()
        assert finish(client, session_id).status_code == 200
    with sqlite3.connect(database) as db:
        db.execute("ALTER TABLE deferred_capture DROP COLUMN source")

    file = root / previous["relative_path"]
    modified_at = file.stat().st_mtime_ns
    for _ in range(2):
        with TestClient(app) as client:
            assert client.get(path).json() == previous
            assert client.get(f"{SESSIONS}/{session_id}").json()["source"] == "synthetic"
            assert file.stat().st_mtime_ns == modified_at and file.read_bytes() == png
    with TestClient(app) as client:
        webcam_id = start(client, source="webcam")
        assert client.get(f"{SESSIONS}/{webcam_id}").json()["source"] == "webcam"
    with sqlite3.connect(database) as db:
        assert db.execute("SELECT source FROM deferred_capture ORDER BY session_id").fetchall() == [("synthetic",), ("webcam",)]
        assert not db.execute("PRAGMA foreign_key_check").fetchall()


def test_deferred_checks_hash_png_time_and_dimensions_before_storage(setup, png):
    app, _ = setup
    with TestClient(app) as client:
        session_id = start(client)
        path, body = sample(session_id, png)
        for header, value, expected in [("X-Frame-Sha256", "a" * 64, 422), ("X-Frame-Width", "639", 422),
                                        ("X-Frame-Width", "641", 422), ("X-Sequence", "0", 422),
                                        ("X-Captured-At", "2026-12-04T12:00:00", 422),
                                        ("Content-Type", "image/jpeg", 415)]:
            headers = {**body["headers"], header: value}
            assert client.put(path, content=png, headers=headers).status_code == expected
        for invalid in (png[:-6], b"missing_png"):
            headers = {**body["headers"], "X-Frame-Sha256": sha256(invalid).hexdigest()}
            assert client.put(path, content=invalid, headers=headers).status_code == 422
        assert client.put(path, content=b"x" * (storage.MAX_PNG_BYTES + 1), headers=body["headers"]).status_code == 413
        assert client.get(AUDIT).json()["records"] == 0


def test_deferred_retries_concurrently_and_protects_sequence_and_id(setup, png):
    app, root = setup
    with TestClient(app) as client:
        session_id = start(client)
        path, body = sample(session_id, png)
        with ThreadPoolExecutor(max_workers=4) as executor:
            responses = list(executor.map(lambda _: client.put(path, **body), range(4)))
        assert all(resp.status_code == 200 for resp in responses)
        assert all(resp.json() == responses[0].json() for resp in responses)
        assert client.get(path).json() == responses[0].json()
        other, other_body = sample(session_id, png)
        assert client.put(other, **other_body).status_code == 409
        assert client.put(path, content=png, headers={**body["headers"], "X-Sequence": "2"}).status_code == 409
        second_session = start(client)
        foreign_path = f"{SESSIONS}/{second_session}/frames/{path.split('/')[-1]}"
        assert client.get(foreign_path).status_code == 404
        assert client.put(foreign_path, **body).status_code == 409
        assert list(root.rglob("*.png")) == [root / responses[0].json()["relative_path"]]


def test_deferred_links_only_real_test_presentations_and_computes_relative_time(setup, png):
    app, _ = setup
    with TestClient(app) as client:
        session = start(client)
        other_session = start(client)
        started = utc_now()
        with Session(app.state.engine) as db:
            stimulus = Stimulus(code="SYNTH-01", title="Prueba relativa", local_path="synthetic-placeholder")
            db.add(stimulus)
            db.flush()
            presentation = Presentation(session_id=session, stimulus_id=stimulus.id, sequence=1, started_at=started)
            db.add(presentation)
            db.commit()
            presentation_id = str(presentation.id)
        for session_id, stamp in [(other_session, started), (session, started - timedelta(seconds=1))]:
            path, body = sample(session_id, png, start_at=stamp)
            body["headers"]["X-Presentation-Id"] = presentation_id
            assert client.put(path, **body).status_code == 422
        path, body = sample(session, png, start_at=started + timedelta(milliseconds=1250))
        body["headers"]["X-Presentation-Id"] = presentation_id
        response = client.put(path, **body)
        assert response.status_code == 200, response.text
        assert response.json()["stimulus_ms"] == 1250
        assert f"/presentacion-{presentation_id}/" in response.json()["relative_path"]


@pytest.mark.parametrize("failure,expected", [(errno.ENOSPC, 507), (errno.EACCES, 500)])
def test_deferred_rolls_back_on_failed_write_and_cleans_temporary_files(setup, png, monkeypatch, failure, expected):
    app, root = setup
    with TestClient(app) as client:
        session_id = start(client)
        path, body = sample(session_id, png)

        def fail_write(*args):
            raise OSError(failure, "Fallo sintético de escritura")

        with monkeypatch.context() as patch:
            patch.setattr(storage.os, "fsync", fail_write)
            assert client.put(path, **body).status_code == expected
        assert client.get(path).status_code == 404
        assert list(root.rglob("*.tmp")) == [] and list(root.rglob("*.png")) == []
        assert client.put(path, **body).status_code == 200


def test_deferred_recovers_after_commit_failure_and_audits_missing_corrupt_and_temporary(setup, png, monkeypatch):
    app, root = setup
    with TestClient(app) as client:
        session_id = start(client)
        path, body = sample(session_id, png)

        def fail_commit(db):
            raise OperationalError("commit", None, sqlite3.OperationalError("Interrupción sintética"))

        with monkeypatch.context() as patch:
            patch.setattr(Session, "commit", fail_commit)
            assert client.put(path, **body).status_code == 503
        orphan = client.get(AUDIT).json()["orphans"]
        assert len(orphan) == 1 and (root / orphan[0]).read_bytes() == png
        assert client.get(path).status_code == 404
        recovered = client.put(path, **body).json()
        assert recovered["relative_path"] == orphan[0]
        assert client.get(AUDIT).json()["orphans"] == []
        original = root / recovered["relative_path"]
        partial = original.parent / ".interrumpido.tmp"
        partial.write_bytes(png[:8])
        original.unlink()
        audit = client.get(AUDIT).json()
        assert audit["missing"] == [recovered["relative_path"]] and len(audit["temporary"]) == 1
        assert client.get(path).status_code == 409
        assert client.put(path, **body).json() == recovered
        original.write_bytes(png[:-1])
        assert client.get(AUDIT).json()["corrupt"] == [recovered["relative_path"]]
        assert client.put(path, **body).status_code == 409
        assert original.read_bytes() == png[:-1]


def test_deferred_marks_interrupted_runs_when_server_restarts(setup, png):
    app, _ = setup
    with TestClient(app) as client:
        session_id = start(client)
        path, body = sample(session_id, png)
        original = client.put(path, **body).json()
        assert client.get(AUDIT).json()["open_sessions"] == [session_id]
    with TestClient(app) as client:
        assert client.get(AUDIT).json()["interrupted_sessions"] == [session_id]
        state = client.get(f"{SESSIONS}/{session_id}").json()
        assert state["status"] == "interrupted" and state["ended_at"] and state["stored"] == 1
        assert state["client_counts"] is None
        assert client.get(path).json() == original
        assert client.put(path, **body).json() == original
        new_path, new_body = sample(session_id, png, sequence=2)
        assert client.put(new_path, **new_body).status_code == 409


def test_deferred_rejects_path_escapes_and_unsafe_database_locations(setup, png, tmp_path):
    app, root = setup
    for unsafe in ("/file.png", "../file.png", "folder/../../file.png", "C:/file.png", "folder\\file.png", "folder/NUL"):
        with pytest.raises(ValueError):
            storage.confined_file(root, unsafe)
    with pytest.raises(ValueError):
        storage.external_path(storage.ROOT / "data")
    outside = tmp_path / "forbidden.png"
    outside.write_bytes(png)
    with TestClient(app) as client:
        session_id = start(client)
        path, body = sample(session_id, png)
        saved = client.put(path, **body).json()
        with Session(app.state.engine) as db:
            row = db.get(DeferredFrame, saved["frame_id"])
            row.relative_path = "../forbidden.png"
            db.commit()
        assert client.get(path).status_code == 409
        assert client.put(path, **body).status_code == 409
        assert client.get(AUDIT).json()["unsafe"] == ["../forbidden.png"]
    assert outside.read_bytes() == png


def test_deferred_never_writes_or_audits_through_a_directory_link(setup, png, tmp_path):
    app, root = setup
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "synthetic.png").write_bytes(png)
    with TestClient(app) as client:
        session_id = start(client)
        link = root / "participante-1"
        if os.name == "nt":
            from _winapi import CreateJunction
            CreateJunction(str(outside), str(link))
        else:
            link.symlink_to(outside, target_is_directory=True)
        path, body = sample(session_id, png)
        assert client.put(path, **body).status_code == 409
        assert client.get(AUDIT).json()["unsafe"] == ["participante-1"]
        assert [entry.name for entry in outside.iterdir()] == ["synthetic.png"]


def test_deferred_diagnostic_refuses_existing_database_from_the_study(tmp_path):
    path = tmp_path / "historical.sqlite3"
    historical = create_app(path)
    with TestClient(historical) as client:
        saved = client.post("/api/sessions", json={"code": "TEST-HISTORY", "consent": True,
                            "consent_version": "piloto-2026-11-16-r2"}).json()
        schema = inspect(historical.state.engine).get_table_names()
    with pytest.raises(RuntimeError, match="base nueva"):
        with TestClient(create_deferred_app(path, tmp_path / "images")):
            pass
    with TestClient(historical):
        assert inspect(historical.state.engine).get_table_names() == schema
        assert "deferred_capture" not in schema
        with Session(historical.state.engine) as db:
            assert db.get(StudySession, saved["id"]).consent_version == "piloto-2026-11-16-r2"
