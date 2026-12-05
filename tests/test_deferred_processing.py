import base64
import json
import subprocess
import sys
from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlmodel import Session, select

from backend.app.database.deferred_processing import prepare_processing_schema, processing_lock
from backend.app.database.sqlite import open_database
from backend.app.deferred import create_deferred_app
from backend.app.models import Frame, Prediction
from backend.app.models.deferred import DeferredFrame
from backend.app.models.deferred_processing import ProcessingAttempt, ProcessingInput, ProcessingResult, ProcessingRun
from backend.app.services.deferred_processing import create_run, execute_run, latest_results, summary, verify_capture
from backend.app.services.processing_inputs import LABELS, hash_file
from tests.test_deferred_capture import finish, sample, start


PROVENANCE = {"fingerprint": "synthetic-test", "tools": {}}


def capture_fixture(tmp_path, *, source="synthetic", closed=True):
    path, images = tmp_path / "capture.sqlite3", tmp_path / "images"
    fixture = BytesIO()
    Image.new("RGB", (640, 480), (90, 120, 140)).save(fixture, "PNG")
    png = fixture.getvalue()
    frames = {}
    with TestClient(create_deferred_app(path, images)) as client:
        session = start(client, source=source)
        for sequence in (3, 1):
            address, body = sample(session, png, sequence=sequence)
            response = client.put(address, **body)
            assert response.status_code == 200, response.text
            frame = response.json()
            frames[sequence] = frame
        if closed:
            assert finish(client, session, opportunities=3, stored=2).status_code == 200
    return path, images, session, frames, png


class WorkerTrace:
    def __init__(self):
        self.events = []
        self.active = None
        self.action = None

    def factory(self, tool):
        trace = self

        class FakeWorker:
            alive = True

            def prepare(self):
                assert trace.active is None
                trace.active = tool
                trace.events.append((tool, "prepare"))
                return {"status": "ready", "setup_ms": 1, "warmup_ms": 2}

            def predict(self, frame, packet):
                decoded = json.loads(packet)
                trace.events.append((tool, frame.frame_id))
                assert trace.active == tool
                assert base64.b64decode(decoded["original"]) == frame.original
                assert (decoded["frame_id"], decoded["sha256"], decoded["captured_at"]) == (
                    frame.frame_id, frame.sha256, frame.captured_at,
                )
                if trace.action is not None:
                    decision = trace.action(tool, frame)
                    if decision == "interrupt":
                        raise KeyboardInterrupt
                    if decision == "wrong_identity":
                        return {"status": "ok", "frame_id": "unknown", "sha256": frame.sha256}
                return {"status": "ok", "frame_id": frame.frame_id, "captured_at": frame.captured_at,
                        "sha256": frame.sha256, "face_count": 1, "regions": [{"box": [1, 2, 3, 4], "crop": None}],
                        "predicted_emotion": LABELS[tool][0], "original_scores": dict.fromkeys(LABELS[tool], 0.5),
                        "inference_ms": 3, "input_transforms": ["Transformación sintética"], "decode_ms": 0.5}

            def close(self):
                assert trace.active == tool
                trace.active = None
                trace.events.append((tool, "close"))

        return FakeWorker()


def test_processing_fixed_order_identity_and_independent_runs(tmp_path):
    path, images, session, frames, png = capture_fixture(tmp_path)
    engine = open_database(path)
    trace = WorkerTrace()
    prepare_processing_schema(engine)
    run_id = create_run(engine, session, PROVENANCE)
    outcome = execute_run(engine, images, run_id, PROVENANCE, worker_factory=trace.factory)
    ids = [frames[sequence]["frame_id"] for sequence in (1, 3)]
    assert trace.events == [(tool, entry) for tool in ("pyfeat", "emotiefflib") for entry in ["prepare", *ids, "close"]]
    assert outcome["verified_input_pairs"] == outcome["usable_emotion_pairs"] == 2
    assert outcome["status"] == "completed" and outcome["attempts"] == 4
    second_id = create_run(engine, session, PROVENANCE)
    second = execute_run(engine, images, second_id, PROVENANCE, worker_factory=trace.factory)
    assert second["manifest_sha256"] == outcome["manifest_sha256"] and second_id != run_id
    with Session(engine) as db:
        assert [row.sequence for row in db.exec(select(ProcessingInput).where(ProcessingInput.run_id == run_id)
                                                       .order_by(ProcessingInput.sequence))] == [1, 3]
        outcomes = latest_results(db, run_id)
        assert all(result.timings["persistence_ms"] >= 0 and result.confirmed_sha256 for result in outcomes.values())
        assert "Contempt" in outcomes[ids[0], "emotiefflib"].original_scores
        assert db.get(DeferredFrame, ids[0]).processing_status == "pending"
        assert not db.exec(select(Frame)).all() and not db.exec(select(Prediction)).all()
    assert all((images / frame["relative_path"]).read_bytes() == png for frame in frames.values())


def test_processing_resume_does_not_repeat_confirmed_tasks_and_preserves_fingerprint(tmp_path):
    path, images, session, frames, _ = capture_fixture(tmp_path)
    engine = open_database(path)
    trace = WorkerTrace()
    first, second = (frames[1]["frame_id"], frames[3]["frame_id"])
    trace.action = lambda tool, frame: "interrupt" if tool == "pyfeat" and frame.frame_id == second else None
    prepare_processing_schema(engine)
    run_id = create_run(engine, session, PROVENANCE)
    with pytest.raises(KeyboardInterrupt):
        execute_run(engine, images, run_id, PROVENANCE, worker_factory=trace.factory)
    with Session(engine) as db:
        state = summary(db, run_id)
        assert state["status"] == "interrupted"
        assert state["tools"]["pyfeat"]["terminal"] == 1 and state["tools"]["emotiefflib"]["terminal"] == 0
    with pytest.raises(ValueError, match="código, el entorno o los pesos"):
        execute_run(engine, images, run_id, {"fingerprint": "different"}, worker_factory=trace.factory)
    trace.action = None
    trace.events.clear()
    state = execute_run(engine, images, run_id, PROVENANCE, worker_factory=trace.factory)
    assert state["attempts"] == 4 and state["status"] == "completed"
    assert ("pyfeat", first) not in trace.events and ("pyfeat", second) in trace.events


def test_processing_retry_retains_previous_errors_and_resumes_only_the_selected_retry(tmp_path):
    path, images, session, frames, png = capture_fixture(tmp_path)
    engine = open_database(path)
    trace = WorkerTrace()
    missing_id = frames[1]["frame_id"]
    file = images / frames[1]["relative_path"]
    file.unlink()
    prepare_processing_schema(engine)
    run_id = create_run(engine, session, PROVENANCE)
    first = execute_run(engine, images, run_id, PROVENANCE, worker_factory=trace.factory)
    assert first["status"] == "completed_with_errors" and first["terminal_pairs"] == 2
    assert first["verified_input_pairs"] == 1 and first["usable_emotion_pairs"] == 1
    assert all((tool, missing_id) not in trace.events for tool in ("pyfeat", "emotiefflib"))
    assert not file.exists()
    file.write_bytes(png)
    trace.action = lambda tool, frame: "interrupt" if tool == "emotiefflib" else None
    with pytest.raises(KeyboardInterrupt):
        execute_run(engine, images, run_id, PROVENANCE, retry_errors=True, worker_factory=trace.factory)
    trace.action = None
    trace.events.clear()
    restored = execute_run(engine, images, run_id, PROVENANCE, worker_factory=trace.factory)
    assert trace.events == [("emotiefflib", "prepare"), ("emotiefflib", missing_id), ("emotiefflib", "close")]
    assert restored["status"] == "completed" and restored["attempts"] == 6 and restored["verified_input_pairs"] == 2
    with Session(engine) as db:
        for tool in ("pyfeat", "emotiefflib"):
            attempt = db.get(ProcessingAttempt, (run_id, missing_id, tool, 1))
            assert attempt.status == "error" and attempt.error_kind == "integrity" and attempt.original_scores is None
            assert db.get(ProcessingResult, (run_id, missing_id, tool)).latest_attempt == 2


def test_processing_rejects_mismatched_worker_and_altered_original(tmp_path):
    path, images, session, frames, png = capture_fixture(tmp_path)
    engine = open_database(path)
    prepare_processing_schema(engine)
    run_id = create_run(engine, session, PROVENANCE)
    altered = images / frames[1]["relative_path"]
    changed = bytes([png[0] ^ 1]) + png[1:]
    altered.write_bytes(changed)
    trace = WorkerTrace()
    trace.action = lambda *_: "wrong_identity"
    outcome = execute_run(engine, images, run_id, PROVENANCE, worker_factory=trace.factory)
    assert outcome["usable_emotion_pairs"] == outcome["verified_input_pairs"] == 0
    with Session(engine) as db:
        assert {row.error_kind for row in latest_results(db, run_id).values()} == {"integrity", "worker_protocol"}
        assert verify_capture(db, images, session)["valid"] == 1
    assert altered.read_bytes() == changed


def test_processing_cli_webcam_authorization_read_only_audit_and_finish_requirement(tmp_path):
    path, images, session, _, _ = capture_fixture(tmp_path, source="webcam")
    command = [sys.executable, "-m", "backend.app.process_deferred", "--database", str(path), "--images", str(images), "--json"]
    digest = hash_file(path)
    info = json.loads(subprocess.check_output(command + ["list"], text=True))
    assert info == [{"session_id": session, "source": "webcam", "status": "finished", "stored": 2}]
    listed = json.loads(subprocess.check_output(command + ["frames", str(session)], text=True))
    assert listed["source"] == "webcam" and [frame["sequence"] for frame in listed["frames"]] == [1, 3]
    verify = json.loads(subprocess.check_output(command + ["verify", str(session)], text=True))
    assert verify["valid"] == 2 and verify["sequence_gaps"] == 1
    refusal = subprocess.run(command + ["start", str(session)], capture_output=True, text=True)
    assert refusal.returncode == 1 and "--authorize-webcam" in refusal.stderr
    assert hash_file(path) == digest
    other = tmp_path / "open"
    other.mkdir()
    other_path, _, open_session, _, _ = capture_fixture(other, closed=False)
    engine = open_database(other_path)
    prepare_processing_schema(engine)
    with pytest.raises(ValueError, match="sesión finalizada"):
        create_run(engine, open_session, PROVENANCE)


def test_processing_lock_and_recovery_of_unclean_exit(tmp_path):
    path, images, session, _, _ = capture_fixture(tmp_path)
    command = [sys.executable, "-m", "backend.app.process_deferred", "--database", str(path), "--images", str(images), "--json"]
    engine = open_database(path)
    prepare_processing_schema(engine)
    run_id = create_run(engine, session, PROVENANCE)
    with Session(engine) as db:
        db.get(ProcessingRun, run_id).status = "running"
        db.commit()
    with processing_lock(path):
        rejected = subprocess.run(command + ["resume", str(run_id)], capture_output=True, text=True)
        assert rejected.returncode == 1 and "Ya hay un procesamiento activo" in rejected.stderr
        running = json.loads(subprocess.check_output(command + ["status", str(run_id)], text=True))
        assert running["status"] == "running"
    stale = json.loads(subprocess.check_output(command + ["status", str(run_id)], text=True))
    assert stale["status"] == "interrupted"
    with Session(engine) as db:
        assert db.get(ProcessingRun, run_id).status == "running"
    with processing_lock(path):
        prepare_processing_schema(engine)
    with Session(engine) as db:
        assert db.get(ProcessingRun, run_id).status == "interrupted"
