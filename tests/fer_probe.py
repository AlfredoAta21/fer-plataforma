"""Run both workers against a shared, non-personal fixture from the repository root."""

import json
import os
import subprocess
from datetime import datetime, timezone
from pathlib import Path

from backend.app.services.frames import SharedFrame

ROOT = Path(__file__).resolve().parents[1]
IMAGE = ROOT / "tests" / "fixtures" / "synthetic-face.png"
MODEL_DIR = ROOT / "data" / "models"


def main() -> int:
    frame = SharedFrame.load(
        IMAGE, frame_id=SharedFrame.new_id(), captured_at=datetime.now(timezone.utc).isoformat()
    )
    frame_args = [
        str(IMAGE), "--frame-id", frame.frame_id, "--captured-at", frame.captured_at,
        "--sha256", frame.sha256,
    ]
    workers = {
        "pyfeat": ["--weights-dir", str(MODEL_DIR)],
        "emotiefflib": ["--weights", str(MODEL_DIR / "mbf_va_mtl.onnx"), "--synthetic-precropped"],
    }
    records = []
    for tool, options in workers.items():
        try:
            result = subprocess.run(
                [str(ROOT / f".venv-{tool}" / "Scripts" / "python.exe"), "-m",
                 f"backend.workers.{tool}.adapter", *frame_args, *options],
                cwd=ROOT, env={**os.environ, "HF_HUB_OFFLINE": "1"},
                capture_output=True, check=True, timeout=240,
            )
            record = json.loads(result.stdout)
            if record["status"] != "error" and (
                record.get("sha256"), record.get("frame_id"), record.get("timestamp")
            ) != (frame.sha256, frame.frame_id, frame.captured_at):
                raise ValueError("El worker no confirmó la identidad del fotograma")
        except (OSError, subprocess.SubprocessError, ValueError, KeyError) as exc:
            detail = exc.stderr.decode(errors="replace").strip() if isinstance(
                exc, subprocess.CalledProcessError
            ) and exc.stderr else str(exc)
            record = {"tool": tool, "status": "error", "detail": detail}
        records.append(record)

    print(json.dumps({"fixture": "tests/fixtures/synthetic-face.png", "workers": records}, indent=2))
    return int(any(record["status"] == "error" for record in records))


if __name__ == "__main__":
    raise SystemExit(main())
