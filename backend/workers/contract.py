import argparse
import json
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from math import ceil
from pathlib import Path
from statistics import median
from time import perf_counter
from typing import Literal

from backend.app.services.frames import SharedFrame

Status = Literal["pending", "ok", "no_face", "multiple_faces", "error"]


@dataclass(frozen=True)
class PredictionResult:
    status: Status
    face_count: int | None = None
    predicted_emotion: str | None = None
    original_scores: dict[str, float] | None = None
    inference_ms: float | None = None
    detail: str | None = None
    detection_ms: float | None = None
    classification_ms: float | None = None
    decode_ms: float | None = None
    regions: list[dict] = field(default_factory=list)


class WeightsUnavailable(Exception):
    pass


def worker_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser()
    parser.add_argument("image", type=Path)
    parser.add_argument("--frame-id", required=True)
    parser.add_argument("--captured-at", required=True)
    parser.add_argument("--sha256", required=True)
    return parser


def run_worker(
    args: argparse.Namespace,
    *,
    tool: str,
    model: str,
    transforms: list[str],
    prepare: Callable[[SharedFrame], Callable[[], PredictionResult]],
) -> None:
    report = {"tool": tool, "model": model, "input_transforms": transforms}
    try:
        frame = SharedFrame.load(
            args.image,
            frame_id=args.frame_id,
            captured_at=args.captured_at,
            expected_sha256=args.sha256,
        )
        report.update(frame_id=frame.frame_id, timestamp=frame.captured_at, sha256=frame.sha256)
        start = perf_counter()
        predict = prepare(frame)
        report["setup_ms"] = (perf_counter() - start) * 1000
        first = predict()
        for _ in range(4):
            predict()
        samples = []
        for _ in range(30):
            elapsed = predict().inference_ms
            if elapsed is None:
                raise ValueError("La prueba requiere un tiempo de inferencia por ejecución")
            samples.append(elapsed)
        ordered = sorted(samples)
        report["benchmark_ms"] = {
            "samples": samples,
            "median": median(ordered),
            "p95": ordered[ceil(0.95 * len(ordered)) - 1],
        }
        result = first
    except WeightsUnavailable as exc:
        result = PredictionResult("pending", detail=str(exc))
    except Exception as exc:
        result = PredictionResult("error", detail=f"{type(exc).__name__}: {exc}")
    report.update(asdict(result))
    print(json.dumps(report, ensure_ascii=True, allow_nan=False))
