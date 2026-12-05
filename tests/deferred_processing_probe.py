"""Run the production CLI with real CPU workers and temporary synthetic captures."""

import argparse
import json
import subprocess
import sys
from collections import defaultdict
from datetime import timedelta
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
from time import perf_counter
from uuid import uuid4

import psutil
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from backend.app.database.deferred_processing import open_readonly
from backend.app.deferred import create_deferred_app
from backend.app.models import Frame, Prediction, utc_now
from backend.app.models.deferred import DeferredFrame
from backend.app.models.deferred_processing import ProcessingInput, ProcessingRun
from backend.app.services.deferred_processing import latest_results, statistics
from backend.app.services.deferred_storage import ROOT
from backend.app.services.processing_inputs import hash_file, manifest_digest
from tests.capture_benchmark import cases

VARIANTS = ("one_face", "no_face", "multiple_faces", "left", "right")
EXPECTED = dict(zip(VARIANTS, ("ok", "no_face", "multiple_faces", "ok", "ok"), strict=True))


def store_fixture(database: Path, images: Path, count: int, with_faults: bool):
    variants = cases()
    expected = {}
    originals = {}
    with TestClient(create_deferred_app(database, images)) as client:
        created = client.post("/api/deferred/sessions", json={"consent": True, "source": "synthetic"})
        created.raise_for_status()
        session_id = created.json()["session_id"]
        base = f"/api/deferred/sessions/{session_id}"
        timestamp = utc_now()
        for position in range(1, count + 1):
            label = VARIANTS[(position - 1) % len(VARIANTS)]
            png = variants[label]
            frame_id = str(uuid4())
            fingerprint = sha256(png).hexdigest()
            record = client.put(f"{base}/frames/{frame_id}", content=png, headers={
                "Content-Type": "image/png", "X-Frame-Sha256": fingerprint, "X-Sequence": str(position),
                "X-Captured-At": (timestamp + timedelta(seconds=position - 1)).isoformat(),
                "X-Frame-Width": "640", "X-Frame-Height": "480",
            })
            record.raise_for_status()
            path = images / record.json()["relative_path"]
            expected[frame_id] = ("error" if with_faults and position in (count - 1, count) else EXPECTED[label])
            if with_faults and position == count - 1:
                path.unlink()
                originals[path] = None
            elif with_faults and position == count:
                changed = bytes([png[0] ^ 1]) + png[1:]
                path.write_bytes(changed)
                originals[path] = sha256(changed).hexdigest()
            else:
                originals[path] = fingerprint
        client.post(f"{base}/finish", json={"opportunities": count, "selected": count, "sent": count,
                    "confirmed": count, "skipped": 0, "errors": 0}).raise_for_status()
    return session_id, expected, originals


def measure(command: list[str]) -> tuple[dict, dict]:
    proc = subprocess.Popen(command, stdout=subprocess.PIPE, text=True, cwd=ROOT)
    root = psutil.Process(proc.pid)
    done = Event()
    samples = defaultdict(list)

    def collect():
        previous = {}
        last = perf_counter()
        logical = psutil.cpu_count() or 1
        while not done.wait(1):
            now = perf_counter()
            points = defaultdict(lambda: {"rss_mib": 0.0, "cpu_machine_pct": 0.0, "cpu_sampled": False})
            current = {}
            try:
                children = root.children(recursive=True)
            except psutil.NoSuchProcess:
                break
            for child in children:
                try:
                    args = child.cmdline()
                    if "backend.workers.serve" not in args:
                        continue
                    tool = args[args.index("backend.workers.serve") + 1]
                    times = child.cpu_times()
                    current[child.pid] = times.user + times.system
                    points[tool]["rss_mib"] += child.memory_info().rss / (1024 ** 2)
                    if child.pid in previous:
                        points[tool]["cpu_machine_pct"] += 100 * (current[child.pid] - previous[child.pid]) / ((now - last) * logical)
                        points[tool]["cpu_sampled"] = True
                except (psutil.Error, IndexError):
                    continue
            for tool, point in points.items():
                samples[tool].append(point)
            previous, last = current, now

    thread = Thread(target=collect, daemon=True)
    thread.start()
    try:
        output, _ = proc.communicate()
        if proc.returncode:
            raise subprocess.CalledProcessError(proc.returncode, command)
    finally:
        done.set()
        thread.join()
    summaries = {key: {"rss_mib": statistics([point["rss_mib"] for point in points]),
                       "cpu_machine_pct": statistics([point["cpu_machine_pct"] for point in points if point["cpu_sampled"]])}
                 for key, points in samples.items()}
    return json.loads(output), summaries


def run_trial(count: int, with_faults: bool) -> dict:
    with TemporaryDirectory(prefix="fer-batch-synthetic-") as folder:
        database = Path(folder) / "capture.sqlite3"
        images = Path(folder) / "images"
        session_id, expected, originals = store_fixture(database, images, count, with_faults)
        command = [sys.executable, "-m", "backend.app.process_deferred", "--database", str(database),
                   "--images", str(images), "--json"]
        listed = subprocess.check_output(command + ["list"], cwd=ROOT, text=True)
        assert json.loads(listed)[0]["stored"] == count
        audit = subprocess.run(command + ["verify", str(session_id)], cwd=ROOT, capture_output=True, text=True)
        assert audit.returncode == (2 if with_faults else 0), audit.stderr
        result, resources = measure(command + ["start", str(session_id)])
        assert result["status"] == ("completed_with_errors" if with_faults else "completed")
        assert result["selected"] == result["terminal_pairs"] == count
        assert result["verified_input_pairs"] == count - (2 if with_faults else 0)
        assert result["attempts"] == count * 2
        engine = open_readonly(database)
        try:
            with Session(engine) as db:
                run = db.get(ProcessingRun, result["run_id"])
                inputs = list(db.exec(select(ProcessingInput).order_by(ProcessingInput.sequence)))
                assert manifest_digest(inputs) == run.manifest_sha256
                assert [item.sequence for item in inputs] == list(range(1, count + 1))
                latest = latest_results(db, run.id)
                for item in inputs:
                    stored = db.get(DeferredFrame, item.frame_id)
                    assert stored.sha256 == item.sha256 and stored.processing_status == "pending"
                    for tool in result["tools"]:
                        outcome = latest[item.frame_id, tool]
                        assert outcome.status == expected[item.frame_id], (tool, item.sequence, outcome.status)
                        if outcome.status == "error":
                            assert outcome.error_kind == "integrity" and outcome.confirmed_sha256 is None
                        else:
                            assert outcome.confirmed_sha256 == item.sha256
                            assert outcome.confirmed_captured_at == item.captured_at
                        if outcome.status == "multiple_faces":
                            assert outcome.face_count == 2 and len(outcome.regions) == 2
                        if outcome.status != "ok":
                            assert outcome.original_scores is None and outcome.predicted_emotion is None
                        elif tool == "emotiefflib":
                            assert "Contempt" in outcome.original_scores
                assert not db.exec(select(Frame)).all() and not db.exec(select(Prediction)).all()
                assert db.connection().exec_driver_sql("PRAGMA integrity_check").scalar_one() == "ok"
                assert not db.connection().exec_driver_sql("PRAGMA foreign_key_check").fetchall()
            for path, fingerprint in originals.items():
                assert (hash_file(path) if path.exists() else None) == fingerprint
        finally:
            engine.dispose()
        result.pop("session_id")
        result["resources"] = resources
        result["audit"] = {"png_valid_before": json.loads(audit.stdout)["valid"], "verified_originals_unchanged": True,
                           "sqlite_integrity": "ok", "foreign_key_violations": 0, "immediate_frames": 0,
                           "immediate_predictions": 0, "synthetic_cases": list(VARIANTS), "faults_injected": with_faults}
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sizes", nargs="+", type=int, choices=(7, 60, 300), default=[7, 60, 300])
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    payload = {"method": "PNG sintéticos en SQLite temporal, un worker CPU a la vez", "started_at_utc": utc_now().isoformat(),
               "resource_sampling": "Procesos de cada worker cada 1 s. RSS sumado. CPU normalizada por núcleos lógicos.",
               "logical_cpus": psutil.cpu_count(), "system_ram_mib": psutil.virtual_memory().total / 2**20, "trials": []}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    for size in args.sizes:
        payload["trials"].append(run_trial(size, with_faults=size == 7))
        args.output.write_text(json.dumps(payload, indent=2, ensure_ascii=True, allow_nan=False) + "\n", encoding="utf-8")
        print(f"Validación sintética finalizada · {size} fotogramas", flush=True)


if __name__ == "__main__":
    main()
