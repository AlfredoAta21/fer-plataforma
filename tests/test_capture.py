from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
import sqlite3
from threading import Event, Lock
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlmodel import Session, select

from backend.app.main import create_app
from backend.app.models import Frame, Participant, Prediction, StudySession, WorkerPreparation

FIXTURE = Path(__file__).parent / "fixtures" / "synthetic-face.png"
CONSENT = {"code": "TEST-01", "consent": True, "consent_version": "piloto-2026-11-16"}


def upload(client, session_id, image, width=256, height=256, *, frame_id=None, headers=None, capture_ms="4.5"):
    return client.put(f"/api/sessions/{session_id}/frames/{frame_id or uuid4()}", content=image, headers={
        "Content-Type": "image/png", "X-Frame-Sha256": sha256(image).hexdigest(),
        "X-Captured-At": "2026-11-16T18:00:00-06:00", "X-Frame-Width": str(width),
        "X-Frame-Height": str(height),
        **({"X-Capture-Ms": capture_ms} if capture_ms is not None else {}), **(headers or {}),
    })


class StubCoordinator:
    def __init__(self):
        self.slot = Lock()
        self.frames = []

    def predict(self, frame):
        self.frames.append(frame)
        return [
            {"tool": "Py-Feat", "status": "ok", "face_count": 1, "predicted_emotion": "Happy",
             "original_scores": {"Happy": 0.6, "Neutral": 0.4}, "detection_ms": 20.1,
             "regions": [{"box": [30.0, 40.0, 80.0, 100.0], "crop": [10.0, 30.0, 120.0, 120.0], "score": .95}]},
            {"tool": "EmotiEffLib", "status": "error", "detail": "El worker terminó sin responder"},
        ]

    def close(self):
        pass

    def prepare(self):
        return [
            {"tool": "Py-Feat", "status": "ready", "setup_ms": 22.0, "warmup_ms": 9.0},
            {"tool": "EmotiEffLib", "status": "error", "detail": "Faltan pesos locales"},
        ]

    def snapshot(self):
        return [{"tool": name, "status": "uninitialized"} for name in ("Py-Feat", "EmotiEffLib")]


def test_worker_preparation_requires_active_session_and_does_not_create_frames(tmp_path):
    coordinator = StubCoordinator()
    app = create_app(tmp_path / "prepare.sqlite3", lambda: coordinator)
    with TestClient(app) as client:
        assert client.post("/api/sessions/123/prepare").status_code == 404
        response = client.post("/api/sessions", json={**CONSENT, "consent_version": "piloto-2026-11-16-r2"})
        assert response.status_code == 201
        session = response.json()["id"]
        endpoint = f"/api/sessions/{session}/prepare"
        readiness = client.post(endpoint)
        assert readiness.status_code == 200
        assert [(item["tool"], item["status"]) for item in readiness.json()] == [
            ("Py-Feat", "ready"), ("EmotiEffLib", "error"),
        ]
        assert readiness.json()[1]["detail"] == "Faltan pesos locales"
        with coordinator.slot:
            assert client.post(endpoint).status_code == 409
        client.post(f"/api/sessions/{session}/finish", json={"skipped_samples": 0, "unconfirmed_samples": 0})
        assert client.post(endpoint).status_code == 409
        with Session(app.state.engine) as db:
            assert not db.exec(select(Frame)).all()
            assert not db.exec(select(Prediction)).all()
            saved = db.exec(select(WorkerPreparation).where(WorkerPreparation.session_id == session)).all()
            assert len(saved) == 2 and saved[0].warmup_ms == 9.0 and saved[0].setup_ms == 22.0


def test_capture_requires_consent_and_persists_paired_results(tmp_path):
    coordinator = StubCoordinator()
    app = create_app(tmp_path / "trial.sqlite3", lambda: coordinator)
    with TestClient(app) as client:
        assert client.post("/api/sessions", json={**CONSENT, "consent": False}).status_code == 422
        assert client.post("/api/sessions", json={**CONSENT, "consent": 1}).status_code == 422
        response = client.post("/api/sessions", json={**CONSENT, "code": "test-01"})
        assert response.status_code == 201, response.text
        session_id = response.json()["id"]
        assert client.post("/api/sessions", json=CONSENT).status_code == 201

        png = FIXTURE.read_bytes()
        assert upload(client, session_id, png, headers={"X-Frame-Sha256": "0" * 64}).status_code == 422
        assert upload(client, session_id, png, width=128).status_code == 422
        assert upload(client, session_id, b"fake PNG").status_code == 422
        assert upload(client, session_id, png, headers={"X-Presentation-Id": "99"}).status_code == 422
        frame_id = str(uuid4())
        response = upload(client, session_id, png, frame_id=frame_id, headers={"X-Sample-Interval-Ms": "2000"})
        assert response.status_code == 200, response.text
        result = response.json()
        assert result["frame_id"] == frame_id and result["status"] == "error"
        assert result["presentation_id"] is None and result["capture_ms"] == 4.5
        assert result["sample_interval_ms"] == 2000
        assert result["sha256"] == sha256(png).hexdigest()
        assert datetime.fromisoformat(result["captured_at"]).tzinfo is timezone.utc
        assert coordinator.frames[0].original == png
        assert result["predictions"][0]["original_scores"] == {"Happy": 0.6, "Neutral": 0.4}
        assert result["predictions"][0]["regions"][0]["box"] == [30., 40., 80., 100.]
        assert result["predictions"][1]["error_detail"] == "El worker terminó sin responder"
        assert client.get(f"/api/sessions/{session_id}/frames/{frame_id}").status_code == 200
        assert upload(client, session_id, png, frame_id=frame_id, headers={"X-Sample-Interval-Ms": "2000"}).status_code == 200
        assert upload(client, session_id, png, frame_id=frame_id, headers={"X-Sample-Interval-Ms": "1000"}).status_code == 409
        assert upload(client, session_id + 1, png, frame_id=frame_id).status_code == 409
        assert len(coordinator.frames) == 1
        closure = client.post(f"/api/sessions/{session_id}/finish", json={
            "skipped_samples": 3, "unconfirmed_samples": 1, "selected_samples": 2,
            "sent_samples": 2, "received_samples": 1, "complete_pairs": 0,
        })
        assert closure.status_code == 200 and closure.json()["ended_at"]
        assert upload(client, session_id, png).status_code == 409
        with Session(app.state.engine) as db:
            assert [entry.code for entry in db.exec(select(Participant))] == [CONSENT["code"]]
            study = db.get(StudySession, session_id)
            assert study.consented_at and study.consent_version == CONSENT["consent_version"]
            assert (study.skipped_samples, study.unconfirmed_samples) == (3, 1)
            assert (study.selected_samples, study.received_samples, study.complete_pairs) == (2, 1, 0)
            assert study.sent_samples == 2
            assert db.get(Frame, frame_id).width == 256
            assert [row.frame_id for row in db.exec(select(Prediction))] == [frame_id, frame_id]


def test_unprepared_technical_capture_is_rejected_before_accepting_an_image(tmp_path):
    app = create_app(tmp_path / "unprepared.sqlite3", StubCoordinator)
    with TestClient(app) as client:
        session_id = client.post("/api/sessions", json=CONSENT).json()["id"]
        readiness = client.get("/api/workers").json()
        assert all(item["status"] == "uninitialized" for item in readiness)
        response = upload(client, session_id, FIXTURE.read_bytes(), headers={"X-Require-Ready": "true"})
        assert response.status_code == 409
        with Session(app.state.engine) as db:
            assert not db.exec(select(Frame)).all()


def test_busy_admission_records_one_drop_for_both_workers(tmp_path):
    entered, release = Event(), Event()

    class BlockingCoordinator(StubCoordinator):
        def predict(self, frame):
            entered.set()
            release.wait(5)
            return super().predict(frame)

    coordinator = BlockingCoordinator()
    app = create_app(tmp_path / "trial.sqlite3", lambda: coordinator)
    with TestClient(app) as client, ThreadPoolExecutor(max_workers=1) as service:
        session_id = client.post("/api/sessions", json=CONSENT).json()["id"]
        png = FIXTURE.read_bytes()
        in_progress = service.submit(upload, client, session_id, png)
        try:
            assert entered.wait(5)
            response = upload(client, session_id, png)
            assert response.status_code == 200, response.text
            dropped = response.json()
            assert dropped["status"] == "dropped_busy" and dropped["predictions"] == []
            assert client.get(f"/api/sessions/{session_id}/frames/{dropped['frame_id']}").json()["status"] == "dropped_busy"
        finally:
            release.set()
        assert in_progress.result().status_code == 200
        assert len(coordinator.frames) == 1


def test_migrates_stage_one_frame_with_predictions(tmp_path):
    path = tmp_path / "stage-one.sqlite3"
    frame_id = str(uuid4())
    with sqlite3.connect(path) as legacy:
        legacy.executescript("""
            CREATE TABLE participant (id INTEGER PRIMARY KEY, code VARCHAR, created_at DATETIME);
            CREATE TABLE study_session (id INTEGER PRIMARY KEY, participant_id INTEGER REFERENCES participant(id),
                started_at DATETIME, consented_at DATETIME, ended_at DATETIME);
            CREATE TABLE stimulus (id INTEGER PRIMARY KEY, code VARCHAR, title VARCHAR, local_path VARCHAR);
            CREATE TABLE presentation (id INTEGER PRIMARY KEY, session_id INTEGER REFERENCES study_session(id),
                stimulus_id INTEGER REFERENCES stimulus(id), sequence INTEGER, started_at DATETIME);
            CREATE TABLE frame (id VARCHAR PRIMARY KEY, presentation_id INTEGER NOT NULL REFERENCES presentation(id),
                captured_at DATETIME NOT NULL, sha256 VARCHAR NOT NULL);
            CREATE TABLE prediction (id INTEGER PRIMARY KEY, frame_id VARCHAR REFERENCES frame(id),
                tool VARCHAR, model VARCHAR, status VARCHAR, predicted_emotion VARCHAR, original_scores JSON,
                inference_ms FLOAT, face_count INTEGER, input_transforms JSON, processed_at DATETIME);
            INSERT INTO participant VALUES (1, 'LEGACY', '2026-11-16 12:00:00');
            INSERT INTO study_session VALUES (1, 1, '2026-11-16 12:00:00', NULL, NULL);
            INSERT INTO stimulus VALUES (1, 'SYNTHETIC', 'Estímulo de prueba', 'synthetic.mp4');
            INSERT INTO presentation VALUES (1, 1, 1, 1, '2026-11-16 12:00:00');
        """)
        legacy.execute("INSERT INTO frame VALUES (?, 1, '2026-11-16 12:00:00', ?)", (frame_id, "b" * 64))
        legacy.execute("INSERT INTO prediction VALUES (1, ?, 'Py-Feat', 'm', 'ok', 'Happy',"
                       " '{\"Happy\":1.0}', 1.5, 1, '[]', '2026-11-16 12:00:00')", (frame_id,))
    legacy.close()

    app = create_app(path, StubCoordinator)
    for _ in range(2):
        with TestClient(app) as client:
            restored = client.get(f"/api/sessions/1/frames/{frame_id}").json()
            assert restored["session_id"] == restored["presentation_id"] == 1
            assert restored["width"] is None and restored["predictions"][0]["original_scores"] == {"Happy": 1.0}
