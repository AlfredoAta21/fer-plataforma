"""One local process, one model instance; JSON lines over private stdio pipes."""

import argparse
import base64
import json
import sys
from contextlib import redirect_stdout
from dataclasses import asdict
from pathlib import Path
from time import perf_counter

from backend.app.services.frames import SharedFrame
from backend.workers.contract import PredictionResult


def configuration(tool: str, weights: Path):
    if tool == "pyfeat":
        from backend.workers.pyfeat.adapter import TRANSFORMS, load_detector, prepare_frame

        return lambda: (load_detector(weights),), prepare_frame, TRANSFORMS

    from backend.workers.emotiefflib.adapter import (
        LIVE_TRANSFORMS, YUNET_FILENAME, load_recognizer, load_yunet, prepare_frame,
    )

    return (
        lambda: (load_recognizer(weights / "mbf_va_mtl.onnx"), load_yunet(weights / YUNET_FILENAME)),
        prepare_frame,
        LIVE_TRANSFORMS,
    )


def serve(tool: str, weights: Path) -> None:
    protocol = sys.stdout
    models = None
    initialization = {}
    with redirect_stdout(sys.stderr):
        for line in sys.stdin:
            received = perf_counter()
            reply = {"tool": tool}
            try:
                request = json.loads(line)
                preparing = request.get("operation") == "prepare"
                if preparing:
                    reply["operation"] = "prepare"
                else:
                    frame = SharedFrame.from_bytes(
                        base64.b64decode(request["original"], validate=True),
                        frame_id=request["frame_id"], captured_at=request["captured_at"],
                        expected_sha256=request["sha256"],
                    )
                    reply.update(frame_id=frame.frame_id, sha256=frame.sha256, captured_at=frame.captured_at)
                if models is None:
                    started = perf_counter()
                    initialize, prepare_frame, transforms = configuration(tool, weights)
                    candidate = initialize()
                    setup_ms = (perf_counter() - started) * 1000
                    from backend.workers.warmup import warmup
                    started = perf_counter()
                    warmup(tool, candidate)
                    initialization = {"setup_ms": setup_ms, "warmup_ms": (perf_counter() - started) * 1000}
                    models = candidate
                reply["input_transforms"] = transforms
                if preparing:
                    reply.update(initialization)
                outcome = {"status": "ready"} if preparing else asdict(prepare_frame(frame, *models)())
            except Exception as exc:
                outcome = asdict(PredictionResult("error", detail=f"{type(exc).__name__}: {exc}"[:500]))
            reply.update(outcome)
            reply["execution_ms"] = (perf_counter() - received) * 1000
            print(json.dumps(reply, ensure_ascii=True, allow_nan=False), file=protocol, flush=True)
            # Discard each request before waiting for the next frame.
            line = request = frame = candidate = None


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("tool", choices=("pyfeat", "emotiefflib"))
    parser.add_argument("weights", type=Path)
    args = parser.parse_args()
    serve(args.tool, args.weights)
