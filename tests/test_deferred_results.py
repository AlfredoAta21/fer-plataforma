from uuid import UUID

import pytest
from fastapi.testclient import TestClient

from backend.app.deferred import create_deferred_app
from backend.app.services.inference import Coordinator, Worker
from tests.deferred_results_fixture import seed_results

API = "/api/deferred/results"


def local_client(app):
    return TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000))


@pytest.fixture(scope="module")
def database_with_results(tmp_path_factory):
    folder = tmp_path_factory.mktemp("read-only-results")
    database = folder / "fixtures.sqlite3"
    images = folder / "images"
    app = seed_results(database, images)
    return app, database, images


def get(client, route, **params):
    response = client.get(API + route, params=params)
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    return response.json()


def test_results_catalog_summary_and_no_execution(database_with_results):
    app, _, _ = database_with_results
    with local_client(app) as client:
        items = get(client, "/sessions")
        assert [(item["session_id"], item["stored"], item["run_count"]) for item in items] == [(2, 0, 0), (1, 59, 2)]
        assert items[0]["processing_status"] is None and items[1]["processing_status"] == "completed"
        assert get(client, "/sessions/2/runs") == []
        assert [item["run_id"] for item in get(client, "/sessions/1/runs")] == [2, 1]
        header = get(client, "/runs/1/summary")
        assert {key: header[key] for key in ("opportunities", "stored", "skipped", "gaps", "omitted_sequences")} == {
            "opportunities": 60, "stored": 59, "skipped": 1, "gaps": 1, "omitted_sequences": [56],
        }
        assert header["terminal_pairs"] == 58 and header["processed_pairs"] == 57
        assert header["terminal_results"] == 117
        assert header["usable_predictions"] == 112 and header["usable_pairs"] == 54 and header["errors"] == 1
        assert "Contempt" in header["labels"]["emotiefflib"] and "Disgust" not in header["labels"]["pyfeat"]


def test_results_pagination_sequence_and_relative_time(database_with_results):
    app, _, _ = database_with_results
    with local_client(app) as client:
        for size in (10, 25, 50):
            first = get(client, "/runs/1/frames", page_size=size)
            assert first["total"] == 59 and len(first["frames"]) == size
            assert first["frames"][0]["relative_ms"] == 0
            assert first["frames"][1]["relative_ms"] == 1000
            assert first["frames"][2]["relative_ms"] == 2500 and first["frames"][2]["time_origin"] == "presentation"
        last = get(client, "/runs/1/frames", page=2, page_size=50)
        assert [row["sequence"] for row in last["frames"]] == [51, 52, 53, 54, 55, 57, 58, 59, 60]
        assert not get(client, "/runs/1/frames", sequence=56)["frames"]
        assert get(client, "/runs/1/frames", sequence=57)["frames"][0]["relative_ms"] == 56000
        assert client.get(API + "/runs/1/frames", params={"page_size": 11}).status_code == 422


def test_results_agreement_modes_emotional_and_state_filters(database_with_results):
    app, _, _ = database_with_results
    with local_client(app) as client:
        literal = get(client, "/runs/1/frames", agreement="match")
        assert [row["sequence"] for row in literal["frames"]] == [3]
        provisional = get(client, "/runs/1/frames", mode="homologated", agreement="match")
        assert provisional["total"] == 53 and provisional["frames"][1]["tools"]["emotiefflib"]["emotion"] == "Sadness"
        contempt = get(client, "/runs/1/frames", mode="homologated", agreement="difference", emotiefflib="Contempt")
        assert [row["sequence"] for row in contempt["frames"]] == [4]
        result = get(client, "/runs/1/frames", pyfeat="Happy", emotiefflib="Happiness")
        assert result["total"] == 51
        assert {row["sequence"] for row in get(client, "/runs/1/frames", status="no_face")["frames"]} == {5, 7}
        assert get(client, "/runs/1/frames", status="multiple_faces")["frames"][0]["sequence"] == 6
        assert get(client, "/runs/1/frames", status="error")["frames"][0]["sequence"] == 7
        assert get(client, "/runs/1/frames", status="pending")["frames"][0]["sequence"] == 8
        assert [row["sequence"] for row in get(client, "/runs/1/frames", agreement="not_comparable")["frames"]] == [5, 6, 7, 8, 9]


def test_results_detail_current_attempt_scores_and_run_isolation(database_with_results):
    app, _, _ = database_with_results
    with local_client(app) as client:
        first = get(client, f"/runs/1/frames/{UUID(int=1)}", mode="homologated")
        assert first["agreement"] == "match" and first["integrity"] == "verified"
        assert first["tools"]["pyfeat"]["emotion"] == "Happy"
        assert first["tools"]["pyfeat"]["scores"] == {"Happy": .8, "Fear": .2}
        assert first["tools"]["pyfeat"]["score_type"] == "softmax"
        assert first["tools"]["emotiefflib"]["scores"] == {"Happiness": 3.25, "Fear": -.75}
        assert first["tools"]["emotiefflib"]["score_type"] == "logits"
        assert first["tools"]["emotiefflib"]["selected_score"] == 3.25
        assert first["tools"]["pyfeat"]["regions"][0]["crop"] == [7, 18, 80, 80]
        assert first["tools"]["pyfeat"]["library_version"] == "2.1.5"
        assert first["tools"]["pyfeat"]["identity_confirmed"] is True
        assert get(client, f"/runs/1/frames/{UUID(int=7)}")["integrity"] == "integrity_error"
        second = get(client, f"/runs/2/frames/{UUID(int=1)}")
        assert second["tools"]["pyfeat"]["emotion"] == "Fear"
        assert get(client, "/runs/2/frames")["total"] == 1
        assert client.get(API + f"/runs/2/frames/{UUID(int=3)}").status_code == 404
        assert client.get(API + "/runs/400/summary").status_code == 404
        perf = get(client, "/runs/1/performance")
        assert perf["pyfeat"]["stage_ms"] == 59500 and perf["pyfeat"]["errors"] == 1
        assert perf["pyfeat"]["inference_ms"]["min"] == 801
        assert perf["emotiefflib"]["usable"] == 58 and perf["emotiefflib"]["inference_ms"]["max"] == 80
        assert get(client, "/runs/2/performance")["pyfeat"]["stage_ms"] is None


def test_results_readonly_no_workers_no_image_routes_and_loopback(database_with_results, monkeypatch):
    app, database, images = database_with_results

    def forbidden(*args, **kwargs):
        raise AssertionError("La consulta ejecutó un worker")

    for owner, name in ((Worker, "__init__"), (Worker, "prepare"), (Worker, "predict"), (Coordinator, "__init__")):
        monkeypatch.setattr(owner, name, forbidden)
    before = database.read_bytes()
    with local_client(app) as client:
        page = client.get("/resultados")
        assert page.status_code == 200
        assert page.headers["permissions-policy"] == "camera=(), microphone=()"
        assert client.get("/resultados/recursos/logo-fer.svg").status_code == 200
        assert client.get("/resultados/recursos/Inter-400.ttf").status_code == 200
        assert client.get("/resultados/recursos/Inter-500.ttf").status_code == 404
        assert client.get("/resultados/recursos/foto.png").status_code == 404
        assert client.get("/resultados", headers={"Host": "ejemplo.invalid"}).status_code == 403
        assert client.post(API + "/sessions", json={}).status_code == 405
        get(client, "/runs/1/summary")
        get(client, "/runs/1/frames")
        get(client, f"/runs/1/frames/{UUID(int=1)}")
        get(client, "/runs/1/performance")
    with TestClient(app, base_url="http://127.0.0.1", client=("10.0.0.1", 50000)) as remote:
        assert remote.get(API + "/sessions").status_code == 403
    assert database.read_bytes() == before
    assert not list(images.rglob("*.png"))


def test_results_fresh_db_without_processing_tables(tmp_path):
    app = create_deferred_app(tmp_path / "empty.sqlite3", tmp_path / "images")
    with local_client(app) as client:
        assert get(client, "/sessions") == []
        session = client.post("/api/deferred/sessions", json={"consent": True}).json()["session_id"]
        before = (tmp_path / "empty.sqlite3").read_bytes()
        assert get(client, "/sessions")[0]["run_count"] == 0
        assert get(client, f"/sessions/{session}/runs") == []
        assert client.get(API + "/runs/1/summary").status_code == 404
        assert (tmp_path / "empty.sqlite3").read_bytes() == before
