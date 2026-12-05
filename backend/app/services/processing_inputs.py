import hashlib
import json
import platform
import subprocess
import sys
from datetime import timezone
from io import BytesIO
from pathlib import Path
from time import perf_counter

from PIL import Image

from backend.app.models.deferred import DeferredFrame
from backend.app.models.deferred_processing import ProcessingInput
from backend.app.services.deferred_storage import MAX_PNG_BYTES, ROOT, checked_frame_path
from backend.app.services.frames import SharedFrame
from backend.app.services.inference import TOOLS
from backend.workers.emotiefflib.adapter import LIVE_TRANSFORMS, MODEL_SHA256, YUNET_FILENAME, YUNET_SHA256
from backend.workers.pyfeat.adapter import MODEL_HASHES, TRANSFORMS

PACKAGES = {"pyfeat": ("py-feat", "torch", "torchvision"),
            "emotiefflib": ("emotiefflib", "onnxruntime", "opencv-python")}
VERSIONS = {"pyfeat": "2.1.5", "emotiefflib": "1.1.1"}
WEIGHTS = {"pyfeat": MODEL_HASHES,
           "emotiefflib": {"mbf_va_mtl.onnx": MODEL_SHA256, YUNET_FILENAME: YUNET_SHA256}}
LABELS = {"pyfeat": ["Neutral", "Happy", "Sad", "Surprise", "Fear", "Disgust", "Anger"],
          "emotiefflib": ["Anger", "Contempt", "Disgust", "Fear", "Happiness", "Neutral", "Sadness", "Surprise"]}


def digest_json(value) -> str:
    message = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(message.encode("ascii")).hexdigest()


def hash_file(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def installed_provenance() -> dict:
    code_paths = sorted((ROOT / "backend/workers").rglob("*.py"))
    code_paths += [ROOT / filename for filename in (
        "backend/app/process_deferred.py", "backend/app/models/deferred_processing.py",
        "backend/app/database/deferred_processing.py", "backend/app/services/frames.py",
        "backend/app/services/inference.py", "backend/app/services/deferred_storage.py",
        "backend/app/services/processing_inputs.py", "backend/app/services/deferred_processing.py",
    )]
    source_hashes = {path.relative_to(ROOT).as_posix(): hash_file(path) for path in code_paths}
    try:
        commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True,
                                         stderr=subprocess.DEVNULL, timeout=10).strip()
    except (OSError, subprocess.SubprocessError):
        commit = None
    tools = {}
    for key, (label, model) in TOOLS.items():
        interpreter = ROOT / f".venv-{key}" / "Scripts/python.exe"
        version_check = (
            "import importlib.metadata as m, json, platform, sys; "
            "print(json.dumps({'python': platform.python_version(), "
            "'packages': {d.metadata['Name'].lower(): d.version for d in m.distributions() if d.metadata['Name']}}))"
        )
        try:
            versions = json.loads(subprocess.check_output([str(interpreter), "-c", version_check], cwd=ROOT,
                                                          text=True, timeout=20))
        except (OSError, subprocess.SubprocessError, ValueError) as exc:
            raise ValueError(f"No se pudo verificar el entorno local de {label}.") from exc
        packages = versions.pop("packages")
        if packages.get(PACKAGES[key][0]) != VERSIONS[key] or any(name not in packages for name in PACKAGES[key]):
            raise ValueError(f"El entorno local de {label} no coincide con las versiones requeridas.")
        verified_weights = {}
        for filename, expected in WEIGHTS[key].items():
            try:
                found = hash_file(ROOT / "data/models" / filename)
            except OSError as exc:
                raise ValueError(f"No están disponibles los pesos locales {filename}.") from exc
            if found != expected:
                raise ValueError(f"SHA-256 diferente al esperado para {filename}.")
            verified_weights[filename] = found
        tools[key] = {"library": label, "library_version": VERSIONS[key], "model": model, "device": "CPU",
                      "python": versions["python"], "packages": {name: packages[name] for name in PACKAGES[key]},
                      "environment_sha256": digest_json(packages), "weights_sha256": verified_weights,
                      "score_type": "softmax" if key == "pyfeat" else "logits", "labels": LABELS[key],
                      "input_transforms": TRANSFORMS if key == "pyfeat" else LIVE_TRANSFORMS}
    configuration = {"tools": tools, "source_sha256": digest_json(source_hashes),
                     "environment": {"os": platform.system(), "release": platform.release(),
                                     "architecture": platform.machine(), "python": platform.python_version(),
                                     "backend_dependencies": digest_json(_backend_packages())},
                     "order": list(TOOLS), "packet_identity": ["frame_id", "captured_at", "sha256"],
                     "backend_implementation": sys.implementation.name}
    return {**configuration, "fingerprint": digest_json(configuration), "git_commit": commit}


def _backend_packages() -> dict:
    from importlib.metadata import distributions

    return {dist.metadata["Name"].lower(): dist.version for dist in distributions() if dist.metadata["Name"]}


def input_metadata(frame: DeferredFrame) -> dict:
    timestamp = frame.captured_at
    if timestamp.tzinfo is None:
        timestamp = timestamp.replace(tzinfo=timezone.utc)
    return {"frame_id": frame.id, "sequence": frame.sequence, "captured_at": timestamp.astimezone(timezone.utc).isoformat(),
            "sha256": frame.sha256, "relative_path": frame.relative_path, "width": frame.width,
            "height": frame.height, "size_bytes": frame.size_bytes}


def manifest_digest(inputs: list[ProcessingInput]) -> str:
    return digest_json([item.model_dump(exclude={"run_id"}) for item in inputs])


class InputProblem(Exception):
    pass


def load_input(root: Path, frame: DeferredFrame | None, item: ProcessingInput, participant_id: int,
               session_id: int, timings: dict) -> SharedFrame:
    started = perf_counter()
    try:
        if (frame is None or frame.session_id != session_id or frame.storage_status != "stored"
                or input_metadata(frame) != item.model_dump(exclude={"run_id"})):
            raise InputProblem("Los metadatos del fotograma difieren del manifiesto.")
        try:
            path = checked_frame_path(root, frame, participant_id)
        except (ValueError, OSError, RuntimeError) as exc:
            raise InputProblem("La ruta del PNG no pertenece al almacén autorizado.") from exc
        started_read = perf_counter()
        try:
            with path.open("rb") as stream:
                png = stream.read(MAX_PNG_BYTES + 1)
        except FileNotFoundError as exc:
            raise InputProblem("Falta el PNG en el almacén.") from exc
        except OSError as exc:
            raise InputProblem("No se pudo leer el PNG del almacén.") from exc
        finally:
            timings["read_ms"] = (perf_counter() - started_read) * 1000
        if len(png) != item.size_bytes or len(png) > MAX_PNG_BYTES:
            raise InputProblem("El tamaño del PNG difiere del registro o supera el límite.")
        try:
            original = SharedFrame.from_bytes(png, frame_id=item.frame_id, captured_at=item.captured_at,
                                              expected_sha256=item.sha256)
        except ValueError as exc:
            raise InputProblem("SHA-256 o fecha de captura inválidos.") from exc
        try:
            if not png.endswith(b"\x00\x00\x00\x00IEND\xaeB`\x82"):
                raise ValueError
            with Image.open(BytesIO(png), formats=["PNG"]) as image:
                if image.size != (item.width, item.height) or not (1 <= item.width <= 640 and 1 <= item.height <= 480):
                    raise ValueError
                if getattr(image, "n_frames", 1) != 1:
                    raise ValueError
                image.verify()
        except (ValueError, OSError, SyntaxError, Image.DecompressionBombError) as exc:
            raise InputProblem("El formato PNG o las dimensiones son inválidos.") from exc
        return original
    finally:
        timings["validation_ms"] = (perf_counter() - started) * 1000 - timings.get("read_ms", 0)
