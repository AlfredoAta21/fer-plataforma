import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from types import SimpleNamespace

from backend.app.services.frames import SharedFrame
from backend.app.services.inference import Worker


def test_worker_recovers_after_process_exits(monkeypatch):
    frame = SharedFrame.from_bytes(b"synthetic", frame_id="frame", captured_at="2026-11-16T12:00:00+00:00")
    packet = json.dumps({"frame_id": frame.frame_id, "sha256": frame.sha256, "captured_at": frame.captured_at}) + "\n"
    scripts = iter((
        "input()",
        "import json; packet = json.loads(input()); "
        "print(json.dumps(dict(packet, tool='pyfeat', status='no_face', face_count=0)))",
    ))
    popen = subprocess.Popen

    def start_process(_args, **kwargs):
        return popen([sys.executable, "-u", "-c", next(scripts)], **kwargs)

    monkeypatch.setattr(subprocess, "Popen", start_process)
    worker = Worker("pyfeat")
    try:
        failed = worker.predict(frame, packet)
        assert failed["status"] == "error" and worker.process is None
        assert worker.snapshot()["status"] == "error"
        recovered = worker.predict(frame, packet)
        assert recovered["status"] == "no_face" and recovered["frame_id"] == frame.frame_id
    finally:
        worker.close()


def test_worker_exposes_loading_and_separate_warmup_timings(monkeypatch):
    worker = Worker("pyfeat")
    assert worker.snapshot()["status"] == "uninitialized"
    entered, finish = Event(), Event()

    def exchange(packet):
        assert json.loads(packet)["operation"] == "prepare"
        entered.set()
        finish.wait(5)
        return {"operation": "prepare", "status": "ready", "setup_ms": 20.0, "warmup_ms": 5.0}

    monkeypatch.setattr(worker, "exchange", exchange)
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(worker.prepare)
        try:
            assert entered.wait(5)
            assert worker.snapshot()["status"] == "loading"
            worker.process = SimpleNamespace(poll=lambda: None)
        finally:
            finish.set()
        result = pending.result()
    assert (result["setup_ms"], result["warmup_ms"]) == (20., 5.)
    assert worker.snapshot()["status"] == "ready"
    worker.process = None
    assert worker.snapshot()["status"] == "error"
