"""Real CPU workers, synthetic PNGs, temporary database and bounded paired sampling."""

import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from hashlib import sha256
from io import BytesIO
from math import ceil
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from threading import Event, Thread
from time import perf_counter, sleep

import psutil
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw
from sqlmodel import Session, select

from backend.app.main import create_app
from backend.app.models import Frame, Prediction
from tests.test_capture import CONSENT, FIXTURE, upload

INTERVALS = (500, 1000, 1500, 2000, 3000)


def cases():
    with Image.open(FIXTURE) as source:
        face = source.convert("RGB")
    blank = Image.new("RGB", (640, 480), "#b9cdc0")
    variants = {"no_face": blank.copy()}
    for name, position in (("one_face", (192, 112)), ("left", (8, 112)), ("right", (375, 112)),
                           ("edge_clipped", (-60, 112))):
        image = blank.copy()
        image.paste(face, position)
        variants[name] = image
    multiple = blank.copy()
    multiple.paste(face, (55, 111))
    multiple.paste(face, (338, 111))
    variants["multiple_faces"] = multiple
    for angle in (-20, 20):
        image = blank.copy()
        image.paste(face.rotate(angle, resample=Image.Resampling.BILINEAR, fillcolor="#b9cdc0"), (192, 112))
        variants[f"roll_{angle}"] = image
    compressed = blank.copy()
    compressed.paste(face.resize((160, 256)), (240, 112))
    variants["horizontal_compression"] = compressed
    occluded = variants["one_face"].copy()
    ImageDraw.Draw(occluded).rectangle((256, 260, 380, 320), fill="#3b5264")
    variants["mouth_occluded"] = occluded
    hidden_eye = variants["one_face"].copy()
    ImageDraw.Draw(hidden_eye).rectangle((265, 205, 307, 242), fill="#3b5264")
    variants["eye_occluded"] = hidden_eye
    output = {}
    for name, image in variants.items():
        buffer = BytesIO()
        image.save(buffer, format="PNG")
        output[name] = buffer.getvalue()
    return output


class Resources:
    def __init__(self):
        self.done = Event()
        self.samples = []
        root = psutil.Process()
        self.processes = [root, *root.children(recursive=True)]
        for process in self.processes:
            process.cpu_percent()
        psutil.cpu_percent()
        self.thread = Thread(target=self.collect, daemon=True)

    def collect(self):
        while not self.done.wait(1):
            cpu, rss = 0.0, 0
            for process in self.processes:
                try:
                    cpu += process.cpu_percent() / psutil.cpu_count()
                    rss += process.memory_info().rss
                except psutil.NoSuchProcess:
                    continue
            self.samples.append({"at_utc": datetime.now(timezone.utc).isoformat(),
                                 "process_cpu_percent_machine": cpu, "process_rss_mib": rss / 2**20,
                                 "system_cpu_percent": psutil.cpu_percent()})

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *_args):
        self.done.set()
        self.thread.join()

    def summary(self):
        metrics = {}
        for key in ("process_cpu_percent_machine", "process_rss_mib", "system_cpu_percent"):
            # psutil's first system reading in this thread has no interval baseline.
            samples = self.samples[1:] if key == "system_cpu_percent" else self.samples
            metrics[key] = {"median": median(s[key] for s in samples), "peak": max(s[key] for s in samples),
                            "first": samples[0][key], "last": samples[-1][key]}
        return metrics


def measure(client, session_id, png, interval_ms):
    started = perf_counter()
    response = upload(client, session_id, png, width=640, height=480, capture_ms=None,
                      headers={"X-Captured-At": datetime.now(timezone.utc).isoformat(),
                               "X-Sample-Interval-Ms": str(interval_ms), "X-Require-Ready": "true"})
    response.raise_for_status()
    record = response.json()
    record["request_ms"] = (perf_counter() - started) * 1000
    assert record["sha256"] == sha256(png).hexdigest()
    return record


def run_sampling(client, session_id, png, interval_ms, seconds):
    interval = interval_ms / 1000
    opportunities = ceil(seconds / interval)
    skipped = 0
    started = perf_counter()
    with Resources() as resources, ThreadPoolExecutor(max_workers=1) as sampler:
        sent = []
        for index in range(opportunities):
            sleep(max(0, started + index * interval - perf_counter()))
            if sent and not sent[-1].done():
                skipped += 1
                continue
            sent.append(sampler.submit(measure, client, session_id, png, interval_ms))
        results = [call.result() for call in sent]
        sleep(max(0, started + seconds - perf_counter()))
    latencies = sorted(result["request_ms"] for result in results)
    successful = [result for result in results if result["status"] == "complete" and len(result["predictions"]) == 2]
    errors = [result for result in results if result["status"] == "error"]
    for sample in results:
        assert len(sample["predictions"]) == 2
        assert all(len(prediction["regions"]) == prediction["face_count"] for prediction in sample["predictions"])
    return {
        "interval_ms": interval_ms, "scheduled_s": seconds, "elapsed_s": perf_counter() - started,
        "opportunities": opportunities, "sent": len(sent), "received": len(results),
        "complete_pairs": len(successful), "error_pairs": len(errors), "omitted": skipped,
        "latency_median_ms": median(latencies), "latency_p95_ms": latencies[ceil(.95 * len(latencies)) - 1],
        "resources": resources.summary(), "resource_samples": resources.samples, "frames": results,
    }


def write_report(path, report):
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_suffix(".tmp")
    partial.write_text(json.dumps(report, ensure_ascii=True, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    partial.replace(path)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=Path("data/captura-benchmark.json"))
    parser.add_argument("--brief-seconds", type=int, default=12)
    parser.add_argument("--sustained-seconds", type=int, default=60)
    args = parser.parse_args()
    report = {"date_utc": datetime.now(timezone.utc).isoformat(),
              "method": "640x480 generated PNG; actual CPU workers; local ASGI+SQLite; one in-flight pair",
              "logical_cpus": psutil.cpu_count(), "ram_mib": psutil.virtual_memory().total / 2**20,
              "system_cpu_first_reading_excluded": True,
              "runs": []}
    fixtures = cases()
    with TemporaryDirectory() as folder:
        app = create_app(Path(folder) / "benchmark.sqlite3")
        with TestClient(app) as client:
            creation = client.post("/api/sessions", json=CONSENT)
            creation.raise_for_status()
            session_id = creation.json()["id"]
            readiness = client.post(f"/api/sessions/{session_id}/prepare")
            readiness.raise_for_status()
            report["initialization"] = readiness.json()
            assert all(worker["status"] == "ready" and worker["warmup_ms"] > 0 for worker in readiness.json())
            report["detection_cases"] = {}
            for name, png in fixtures.items():
                report["detection_cases"][name] = measure(client, session_id, png, 2000)
            for name, expected in (("no_face", "no_face"), ("one_face", "ok"), ("multiple_faces", "multiple_faces")):
                assert all(p["status"] == expected for p in report["detection_cases"][name]["predictions"])
            for mode, seconds in (("brief", args.brief_seconds), ("sustained", args.sustained_seconds)):
                for interval in INTERVALS:
                    result = run_sampling(client, session_id, fixtures["one_face"], interval, seconds)
                    report["runs"].append({"mode": mode, **result})
                    write_report(args.output, report)
                    print(json.dumps({"mode": mode, "interval_ms": interval, "sent": result["sent"],
                                      "pairs": result["complete_pairs"], "omitted": result["omitted"],
                                      "p95_ms": round(result["latency_p95_ms"], 2)}), flush=True)
            with Session(app.state.engine) as db:
                for run in report["runs"]:
                    for result in run["frames"]:
                        stored = db.get(Frame, result["frame_id"])
                        assert stored.sha256 == result["sha256"] and stored.session_id == session_id
                        predictions = db.exec(select(Prediction).where(Prediction.frame_id == stored.id)).all()
                        assert len(predictions) == 2 and all(p.regions is not None for p in predictions)
            report["persisted_pairing_verified"] = True
            skipped = sum(run["omitted"] for run in report["runs"])
            sent = sum(run["sent"] for run in report["runs"])
            client.post(f"/api/sessions/{session_id}/finish",
                        json={"skipped_samples": skipped, "unconfirmed_samples": 0,
                              "selected_samples": sent, "sent_samples": sent, "received_samples": sent,
                              "complete_pairs": sum(run["complete_pairs"] for run in report["runs"])}).raise_for_status()
    write_report(args.output, report)


if __name__ == "__main__":
    main()
