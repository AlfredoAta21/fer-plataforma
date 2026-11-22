from hashlib import file_digest
from io import BytesIO
from math import isfinite
from pathlib import Path
from time import perf_counter
from unittest.mock import patch

from backend.app.services.frames import SharedFrame
from backend.workers.contract import PredictionResult, WeightsUnavailable, run_worker, worker_parser

MODEL_HASHES = {
    "face_multitask_v28.safetensors": "e8bf7fe0a1a3d0612dc01213a3151d0a2fe40b4784881aab94000c4bb287992e",
    "retinaface_r34.safetensors": "f339890a869284bb39dc16ed6f52acc21d74a73d6e419088697e46ee0b54eaf2",
}
TRANSFORMS = [
    "Decodificar el archivo original a RGB uint8 y entregar el tensor CHW a Detectorv2.",
    "RetinaFace localiza el rostro; Detectorv2 aplica un recorte cuadrado de 256 × 256 con padding.",
    "El modelo aplica su preprocesamiento interno a 224 × 224. Identidad desactivada.",
]


def load_detector(model_dir: Path):
    multitask = model_dir / "face_multitask_v28.safetensors"
    retinaface = model_dir / "retinaface_r34.safetensors"
    if not multitask.is_file() or not retinaface.is_file():
        raise WeightsUnavailable("Pendiente: faltan los pesos locales de Detectorv2 y RetinaFace")
    for weights in (multitask, retinaface):
        with weights.open("rb") as checkpoint:
            digest = file_digest(checkpoint, "sha256").hexdigest()
        if digest != MODEL_HASHES[weights.name]:
            raise ValueError(f"El SHA-256 de {weights.name} no coincide con la revisión documentada")

    from feat import Detectorv2, utils

    # RetinaFace 2.1.5 has no local-path argument when created by Detectorv2.
    with patch.object(utils, "hf_hub_download_with_fallback", return_value=str(retinaface)):
        return Detectorv2(device="cpu", identity_model=None, multitask_weights=str(multitask))


def prepare_frame(frame: SharedFrame, detector):
    from PIL import Image
    from torchvision.transforms.functional import pil_to_tensor

    decode_start = perf_counter()
    with Image.open(BytesIO(frame.original)) as image:
        rgb = pil_to_tensor(image.convert("RGB")).unsqueeze(0)
    decode_ms = (perf_counter() - decode_start) * 1000

    def predict() -> PredictionResult:
        stages = {}
        regions = []

        def timed(name, operation):
            def measure(*args, **kwargs):
                started = perf_counter()
                result = operation(*args, **kwargs)
                stages[name] = (perf_counter() - started) * 1000
                if name == "detection_ms":
                    for box, crop, score in zip(
                        result[0]["boxes"].cpu().tolist(), result[0]["new_boxes"].cpu().tolist(),
                        result[0]["scores"].cpu().tolist(), strict=True,
                    ):
                        if all(isfinite(value) for value in box):
                            regions.append({
                                "box": [box[0], box[1], box[2] - box[0], box[3] - box[1]],
                                "crop": [crop[0], crop[1], crop[2] - crop[0], crop[3] - crop[1]],
                                "score": float(score),
                            })
                return result
            return measure

        start = perf_counter()
        with (
            patch.object(detector, "detect_faces", timed("detection_ms", detector.detect_faces)),
            patch.object(detector, "forward", timed("classification_ms", detector.forward)),
        ):
            faces = detector.detect(rgb, data_type="tensor", progress_bar=False)
        elapsed = (perf_counter() - start) * 1000
        detected = faces["FaceRectX"].notna()
        count = int(detected.sum())
        if count != 1:
            return PredictionResult(
                "no_face" if count == 0 else "multiple_faces", face_count=count,
                inference_ms=elapsed, decode_ms=decode_ms, regions=regions, **stages,
            )
        scores = {label: float(score) for label, score in faces.emotions.loc[detected].iloc[0].items()}
        if not scores or not all(isfinite(score) for score in scores.values()):
            raise ValueError("Py-Feat no devolvió un vector válido de puntuaciones")
        return PredictionResult(
            "ok", face_count=count, predicted_emotion=max(scores, key=scores.__getitem__),
            original_scores=scores, inference_ms=elapsed, decode_ms=decode_ms, regions=regions, **stages,
        )

    return predict


def prepare(frame: SharedFrame, model_dir: Path):
    return prepare_frame(frame, load_detector(model_dir))


if __name__ == "__main__":
    parser = worker_parser()
    parser.add_argument("--weights-dir", type=Path, required=True)
    args = parser.parse_args()
    run_worker(
        args,
        tool="Py-Feat",
        model="Detectorv2 / face_multitask_v28 / PyTorch CPU",
        transforms=TRANSFORMS,
        prepare=lambda frame: prepare(frame, args.weights_dir),
    )
