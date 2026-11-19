"""Measure both real workers and persistence with generated PNGs and a temporary SQLite database."""

import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from io import BytesIO
from math import ceil
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter, sleep

from fastapi.testclient import TestClient
from PIL import Image

from backend.app.main import create_app
from tests.test_capture import CONSENT, FIXTURE, upload


def synthetic_cases():
    empty = Image.new("RGB", (640, 480), "#b9cdc0")
    single, double = empty.copy(), empty.copy()
    with Image.open(FIXTURE) as face:
        single.paste(face, (192, 112))
        double.paste(face, (55, 111))
        double.paste(face, (338, 111))
    for label, image in (("one_face", single), ("no_face", empty), ("multiple_faces", double)):
        buffer = BytesIO()
        image.save(buffer, format="PNG")
        yield label, buffer.getvalue()


def measure(client, session_id, png):
    start = perf_counter()
    response = upload(client, session_id, png, width=640, height=480, capture_ms=None,
                      headers={"X-Captured-At": datetime.now(timezone.utc).isoformat()})
    response.raise_for_status()
    result = response.json()
    result["request_ms"] = (perf_counter() - start) * 1000
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--interval-ms", type=int, choices=(1500, 2000), default=2000)
    seconds = parser.parse_args().interval_ms / 1000
    cases = dict(synthetic_cases())
    with TemporaryDirectory() as folder:
        with TestClient(create_app(Path(folder) / "synthetic.sqlite3")) as client:
            session = client.post("/api/sessions", json=CONSENT)
            session.raise_for_status()
            session_id = session.json()["id"]
            checks = {name: measure(client, session_id, png) for name, png in cases.items()}
            for name, check in checks.items():
                expected = "ok" if name == "one_face" else name
                assert len(check["predictions"]) == 2, check
                assert all(item["status"] == expected for item in check["predictions"]), check
            started = perf_counter()
            offered = 12
            skipped = 0
            with ThreadPoolExecutor(max_workers=1) as sampler:
                accepted = []
                for i in range(offered):
                    sleep(max(0, started + seconds * i - perf_counter()))
                    if accepted and not accepted[-1].done():
                        skipped += 1
                        continue
                    accepted.append(sampler.submit(measure, client, session_id, cases["one_face"]))
                paced = [future.result() for future in accepted]
            elapsed = perf_counter() - started
            assert all(sample["status"] == "complete" and len(sample["predictions"]) == 2 for sample in paced)
            sorted_ms = sorted(sample["request_ms"] for sample in paced)
            with ThreadPoolExecutor(max_workers=6) as burst_pool:
                futures = [burst_pool.submit(measure, client, session_id, cases["one_face"]) for _ in range(6)]
                burst = [future.result() for future in futures]
            assert any(sample["status"] == "complete" for sample in burst), burst
            assert all(sample["status"] in ("complete", "dropped_busy") for sample in burst), burst
            payload = {
                "input": "Synthetic compositions, 640 × 480 PNG, in-process ASGI, real CPU subprocesses",
                "cases": checks,
                "paced": {
                    "offered_interval_ms": seconds * 1000, "offered": offered, "skipped_client": skipped,
                    "elapsed_s": elapsed, "complete": len(paced),
                    "dropped": 0, "request_median_ms": median(sorted_ms),
                    "request_p95_ms": sorted_ms[ceil(len(sorted_ms) * .95) - 1], "samples": paced,
                },
                "burst": {
                    "complete": sum(sample["status"] == "complete" for sample in burst),
                    "dropped": sum(sample["status"] == "dropped_busy" for sample in burst),
                    "samples": burst,
                },
            }
    print(json.dumps(payload, indent=2, ensure_ascii=True, allow_nan=False))


if __name__ == "__main__":
    main()
