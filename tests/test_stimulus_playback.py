from datetime import datetime, timezone
from hashlib import sha256
from io import BytesIO
import json
from uuid import uuid4

from fastapi.testclient import TestClient
from PIL import Image
from sqlmodel import Session, select

from backend.app.main import create_app
from backend.app.models import Participant, Presentation, Stimulus, StudySession
from backend.app.models.deferred import DeferredCapture, DeferredFrame
from backend.app.models.stimulus_playback import PLAYBACK_CONSENT, StimulusPlayback
from backend.app.services.deferred_processing import verify_capture

BASE = "/api/stimulus-playback"


class WithoutWorkers:
    def prepare(self):
        raise AssertionError("El piloto no prepara workers")

    def infer(self, *args):
        raise AssertionError("El piloto no ejecuta inferencias")

    def close(self):
        pass


def pilot_environment(root, monkeypatch, duration=3.02):
    stimuli = root / "materials"
    path = stimuli / "videoclips" / "Pruebas" / "prueba.mp4"
    path.parent.mkdir(parents=True)
    content = b"fixture solo para verificar rutas y HTTP Range"
    path.write_bytes(content)
    (stimuli / "catalogo_estimulos.json").write_text(json.dumps({"version": 1, "estimulos": [{
        "id": "pilot-demo", "titulo": "Título reservado", "ruta_relativa": "videoclips/Pruebas/prueba.mp4",
        "formato": "MP4", "estado_seleccion": "candidato", "sha256": sha256(content).hexdigest(),
        "tamano_bytes": len(content), "duracion_segundos": duration, "emocion_objetivo": "miedo",
    }]}), encoding="utf-8")
    images = root / "images"
    monkeypatch.setenv("FER_STIMULUS_ROOT", str(stimuli))
    monkeypatch.setenv("FER_STIMULUS_ID", "pilot-demo")
    monkeypatch.setenv("FER_STIMULUS_CAPTURE_ROOT", str(images))
    return images, content


def registration(client):
    token = str(uuid4())
    response = client.post("/api/sessions/registration", json={
        "age": 24, "consent": True, "consent_version": "piloto-2026-11-28-r2", "registration_id": token,
    })
    assert response.status_code == 201, response.text
    return f"{BASE}/sessions/{response.json()['id']}", {"X-Registration-Id": token}, response.json()["id"]


def png_packet(sequence, presentation_id, media_ms):
    buffer = BytesIO()
    Image.new("RGB", (16, 12), ((sequence * 30) % 256, 30, 200)).save(buffer, format="PNG")
    png = buffer.getvalue()
    headers = {"Content-Type": "image/png", "X-Frame-SHA256": sha256(png).hexdigest(),
               "X-Captured-At": datetime.now(timezone.utc).isoformat(), "X-Frame-Width": "16", "X-Frame-Height": "12",
               "X-Sequence": str(sequence), "X-Presentation-Id": str(presentation_id), "X-Stimulus-Ms": str(media_ms)}
    return str(uuid4()), png, headers


def test_playback_preserves_the_existing_study_and_the_pairable_input(tmp_path, monkeypatch):
    images, _ = pilot_environment(tmp_path, monkeypatch, duration=4.02)
    app = create_app(tmp_path / "study.sqlite3", WithoutWorkers)
    with TestClient(app, client=("127.0.0.1", 5000), base_url="http://127.0.0.1") as client:
        url, auth, session_id = registration(client)
        status = client.get(url, headers=auth)
        start = {"consent": False, "attempt_id": str(uuid4()), "video_id": status.json()["video_id"]}
        assert client.post(f"{url}/start", json=start, headers=auth).status_code == 422
        assert client.post(f"{url}/start", json={**start, "consent": True},
                           headers={"X-Registration-Id": str(uuid4())}).status_code == 404
        start["consent"] = True
        confirmed = client.post(f"{url}/start", json=start, headers=auth)
        assert confirmed.status_code == 200, confirmed.text
        presentation_id = confirmed.json()["presentation_id"]
        assert client.post(f"{url}/start", json=start, headers=auth).json() == confirmed.json()
        assert client.post(f"{url}/start", json={**start, "attempt_id": str(uuid4())}, headers=auth).status_code == 409
        submitted = {}
        for sequence, media_ms in [(1, 1012.5), (3, 3044.0)]:
            frame_id, png, headers = png_packet(sequence, presentation_id, media_ms)
            frame_url = f"{url}/frames/{frame_id}"
            assert client.put(frame_url, content=png, headers={**auth, **headers, "X-Presentation-Id": "999"}).status_code == 422
            assert client.put(frame_url, content=png, headers={**auth, **headers, "X-Stimulus-Ms": "2900"}).status_code == 422
            saved = client.put(frame_url, content=png, headers={**auth, **headers})
            assert saved.json() == {"frame_id": frame_id, "sha256": headers["X-Frame-SHA256"]}, saved.text
            assert client.put(frame_url, content=png, headers={**auth, **headers}).json() == saved.json()
            assert client.put(frame_url, content=png, headers={**auth, **headers, "X-Stimulus-Ms": str(media_ms + 1)}).status_code == 409
            submitted[frame_id] = (media_ms, png)
        finish = {"completed": True, "ended_ms": 3994, "counts": {
            "opportunities": 3, "selected": 2, "sent": 2, "confirmed": 2, "skipped": 1, "errors": 0,
            "omissions": [{"sequence": 2, "reason": "busy"}], "failures": [],
        }}
        assert client.post(f"{url}/finish", json=finish, headers=auth).json() == {"status": "finished"}
        assert client.post(f"{url}/finish", json=finish, headers=auth).json() == {"status": "finished"}
        late, png, headers = png_packet(2, presentation_id, 2180)
        assert client.put(f"{url}/frames/{late}", content=png, headers={**auth, **headers}).status_code == 409
        with Session(app.state.engine) as db:
            assert len(db.exec(select(Participant)).all()) == 1
            assert len(db.exec(select(StudySession)).all()) == 1
            run = db.get(DeferredCapture, session_id)
            assert run.client_counts["omissions"][0]["sequence"] == 2
            playback = db.get(StimulusPlayback, session_id)
            assert (playback.consent_version, playback.ended_ms) == (PLAYBACK_CONSENT, 3994)
            assert db.get(Stimulus, db.get(Presentation, presentation_id).stimulus_id).code == "pilot-demo"
            for frame in db.exec(select(DeferredFrame)).all():
                assert (frame.session_id, frame.presentation_id) == (session_id, presentation_id)
                media_ms, png = submitted[frame.id]
                assert frame.stimulus_ms == media_ms
                assert (images / frame.relative_path).read_bytes() == png
            assert verify_capture(db, images, session_id)["valid"] == 2


def test_video_is_opaque_and_range_requests_are_supported(tmp_path, monkeypatch):
    _, content = pilot_environment(tmp_path, monkeypatch)
    with TestClient(create_app(tmp_path / "study.sqlite3", WithoutWorkers),
                    client=("127.0.0.1", 5000), base_url="http://127.0.0.1") as client:
        url, auth, _ = registration(client)
        status = client.get(url, headers=auth)
        assert set(status.json()) == {"status", "video_id"}
        media = f"{BASE}/media/{status.json()['video_id']}"
        video = client.get(media, headers={"Range": "bytes=2-7"})
        assert video.status_code == 206
        assert video.content == content[2:8]
        assert video.headers["content-type"] == "video/mp4"
        assert "content-disposition" not in video.headers
        assert client.get(f"{BASE}/media/{uuid4()}").status_code == 404
        assert client.get(media, headers={"Host": "outside.invalid"}).status_code == 403


def test_restarting_marks_unclosed_playback_interrupted(tmp_path, monkeypatch):
    pilot_environment(tmp_path, monkeypatch)
    app = create_app(tmp_path / "study.sqlite3", WithoutWorkers)
    settings = {"client": ("127.0.0.1", 5000), "base_url": "http://127.0.0.1"}
    with TestClient(app, **settings) as client:
        url, auth, session_id = registration(client)
        status = client.get(url, headers=auth)
        assert client.post(f"{url}/start", headers=auth, json={
            "consent": True, "video_id": status.json()["video_id"], "attempt_id": str(uuid4()),
        }).status_code == 200
    with TestClient(app, **settings) as client:
        assert client.get(url, headers=auth).json()["status"] == "interrupted"
        with Session(app.state.engine) as db:
            assert db.get(StudySession, session_id).ended_at is not None
            assert db.get(DeferredCapture, session_id).client_counts is None


def test_catalogue_alone_does_not_activate_persistent_capture(tmp_path, monkeypatch):
    images, _ = pilot_environment(tmp_path, monkeypatch)
    monkeypatch.delenv("FER_STIMULUS_ID")
    with TestClient(create_app(tmp_path / "study.sqlite3", WithoutWorkers),
                    client=("127.0.0.1", 5000), base_url="http://127.0.0.1") as client:
        assert client.get(f"{BASE}/availability").json() == {"enabled": False}
        assert not images.exists()
