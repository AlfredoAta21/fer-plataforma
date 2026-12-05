from hashlib import sha256
import json
from uuid import uuid4

from fastapi.testclient import TestClient

from backend.app import main, process_deferred
from backend.app.database.deferred_processing import prepare_processing_schema
from backend.app.database.sqlite import open_database
from backend.app.deferred import create_deferred_app
from backend.app.services.deferred_processing import create_run
from tests.test_deferred_capture import finish, sample, start
from tests.test_deferred_processing import PROVENANCE, WorkerTrace
from tests.test_stimulus_playback import WithoutWorkers, pilot_environment, png_packet, registration

API = "/api/deferred/results"
LOCAL = {"client": ("127.0.0.1", 5000), "base_url": "http://127.0.0.1"}


def test_default_store_creates_an_empty_database_and_local_results(tmp_path, monkeypatch):
    path = tmp_path / "Estudio-FER-Datos" / "plataforma.sqlite3"
    monkeypatch.setattr(main, "DEFAULT_DB", path)
    monkeypatch.delenv("FER_DB_PATH", raising=False)
    monkeypatch.delenv("FER_STIMULUS_ID", raising=False)
    with TestClient(main.create_app(coordinator_factory=WithoutWorkers), **LOCAL) as client:
        assert path.is_file()
        assert (path.parent / "imagenes").is_dir()
        assert (path.parent / "resultados").is_dir()
        assert "Plataforma experimental" in client.get("/resultados").text
        assert client.get("/resultados/recursos/resultados.js").status_code == 200
        assert client.get(f"{API}/sessions").json() == []
        assert client.get(f"{API}/runs/1/summary").status_code == 404


def test_capture_cli_and_results_share_only_the_experimental_database(tmp_path, monkeypatch, capsys):
    images, _ = pilot_environment(tmp_path, monkeypatch)
    path = tmp_path / "plataforma.sqlite3"
    diagnostic_path = tmp_path / "diagnostico.sqlite3"
    diagnostic_images = tmp_path / "diagnostico-imagenes"
    trace = WorkerTrace()
    execute = process_deferred.execute_run
    monkeypatch.setattr(process_deferred, "installed_provenance", lambda: PROVENANCE)
    monkeypatch.setattr(process_deferred, "execute_run",
                        lambda *args, **options: execute(*args, **options, worker_factory=trace.factory))

    def cli(*arguments):
        argv = ["process_deferred", "--database", str(path), "--images", str(images), "--json", *arguments]
        monkeypatch.setattr("sys.argv", argv)
        assert process_deferred.main() == 0
        return json.loads(capsys.readouterr().out)

    with (TestClient(create_deferred_app(diagnostic_path, diagnostic_images), **LOCAL) as diagnostic,
          TestClient(main.create_app(path, WithoutWorkers), **LOCAL) as platform):
        url, auth, capture_id = registration(platform)
        video = platform.get(url, headers=auth).json()
        begun = platform.post(url + "/start", headers=auth, json={
            "consent": True, "attempt_id": str(uuid4()), "video_id": video["video_id"],
        })
        presentation_id = begun.json()["presentation_id"]
        frame_id, png, headers = png_packet(1, presentation_id, 1012)
        saved = platform.put(f"{url}/frames/{frame_id}", headers={**auth, **headers}, content=png)
        assert saved.status_code == 200
        counts = {"opportunities": 3, "selected": 1, "skipped": 2, "sent": 1, "confirmed": 1, "errors": 0,
                  "omissions": [{"sequence": i, "reason": "no_video"} for i in (2, 3)], "failures": []}
        result = platform.post(url + "/finish", headers=auth, json={"completed": True, "ended_ms": 3020, "counts": counts})
        assert result.json() == {"status": "finished"}
        assert platform.get(f"{API}/sessions/{capture_id}/runs").json() == []
        assert cli("verify", str(capture_id))["valid"] == 1

        diagnostic_id = start(diagnostic)
        for sequence in (1, 3):
            address, body = sample(diagnostic_id, png, sequence=sequence)
            for dimension in ("X-Frame-Width", "X-Frame-Height"):
                body["headers"][dimension] = headers[dimension]
            assert diagnostic.put(address, **body).status_code == 200
        assert finish(diagnostic, diagnostic_id, opportunities=3, stored=2).status_code == 200
        engine = open_database(diagnostic_path)
        try:
            prepare_processing_schema(engine)
            diagnostic_run = create_run(engine, diagnostic_id, PROVENANCE)
        finally:
            engine.dispose()

        execution = cli("start", str(capture_id), "--authorize-webcam")
        run_id = execution["run_id"]
        assert execution["status"] == "completed" and execution["verified_input_pairs"] == 1
        assert cli("status", str(run_id))["usable_emotion_pairs"] == 1
        assert (diagnostic_id, diagnostic_run) == (capture_id, run_id) == (1, 1)
        before = sha256(path.read_bytes()).hexdigest()
        platform_report = platform.get(f"{API}/runs/{run_id}/summary").json()
        diagnostic_report = diagnostic.get(f"{API}/runs/{run_id}/summary").json()
        assert platform_report["stored"] == platform_report["usable_pairs"] == 1
        assert diagnostic_report["stored"] == 2 and diagnostic_report["usable_pairs"] == 0
        detail = platform.get(f"{API}/runs/{run_id}/frames/{frame_id}").json()
        assert detail["time_origin"] == "presentation" and detail["relative_ms"] == 1012
        assert detail["integrity"] == "verified"
        assert diagnostic.get(f"{API}/runs/{run_id}/frames/{frame_id}").status_code == 404
        assert "Diagnóstico de captura" in diagnostic.get("/resultados").text
        assert sha256(path.read_bytes()).hexdigest() == before
