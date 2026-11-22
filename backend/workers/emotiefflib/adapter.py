from hashlib import sha256
from io import BytesIO
from math import ceil, floor, isfinite
from pathlib import Path
from time import perf_counter
from unittest.mock import patch

from backend.app.services.frames import SharedFrame
from backend.workers.contract import PredictionResult, WeightsUnavailable, run_worker, worker_parser

MODEL_NAME = "mbf_va_mtl"
MODEL_SHA256 = "0323ace52ea6dbe9aa4a909d20933f7b8629c3fb41249e338f4316abf2a4828c"
YUNET_FILENAME = "face_detection_yunet_2023mar.onnx"
YUNET_SHA256 = "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4"
TRANSFORMS = [
    "Decodificar PNG a RGB uint8; la imagen de prueba es un recorte facial sintético predefinido.",
    "Redimensionar a 112 × 112 con OpenCV; dividir por 255 y normalizar con media y DE 0.5.",
    "Convertir HWC a NCHW float32 para ONNX; conservar los logits originales de las ocho clases.",
]
LIVE_TRANSFORMS = [
    "Decodificar PNG a RGB uint8; convertir a BGR solo para YuNet 2023mar (OpenCV CPU).",
    "YuNet a tamaño original: umbral 0.70, NMS 0.30, topK 5000; se exige un solo rostro.",
    "Recorte RGB cuadrado 1.2×, centrado, con relleno negro en los bordes y sin alineación.",
    *TRANSFORMS[1:],
]


def load_recognizer(model_path: Path):
    if not model_path.is_file():
        raise WeightsUnavailable("Faltan los pesos ONNX locales de EmotiEffLib")
    if sha256(model_path.read_bytes()).hexdigest() != MODEL_SHA256:
        raise ValueError("El SHA-256 de los pesos ONNX no coincide con la versión documentada")

    from emotiefflib import facial_analysis

    # Upstream 1.1.1 accepts a model name only and can download on cache miss.
    # Override the resolver during construction in this dedicated process.
    with patch.object(facial_analysis, "get_model_path_onnx", return_value=str(model_path)):
        return facial_analysis.EmotiEffLibRecognizer(engine="onnx", model_name=MODEL_NAME)


def load_yunet(path: Path):
    if not path.is_file():
        raise WeightsUnavailable("Faltan los pesos ONNX locales de YuNet")
    if sha256(path.read_bytes()).hexdigest() != YUNET_SHA256:
        raise ValueError("El SHA-256 de YuNet no coincide con la revisión documentada")
    import cv2

    return cv2.FaceDetectorYN.create(str(path), "", (320, 320), 0.70, 0.30, 5000)


def prepare_frame(frame: SharedFrame, recognizer, detector=None):
    import cv2
    import numpy as np
    from PIL import Image

    decode_start = perf_counter()
    with Image.open(BytesIO(frame.original)) as image:
        rgb = np.array(image.convert("RGB"))
    decode_ms = (perf_counter() - decode_start) * 1000

    def predict() -> PredictionResult:
        start = perf_counter()
        crop = rgb
        count = None
        detection_ms = None
        regions = []
        if detector is not None:
            height, width = rgb.shape[:2]
            detector.setInputSize((width, height))
            _, faces = detector.detect(cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR))
            count = len(faces) if faces is not None else 0
            detection_ms = (perf_counter() - start) * 1000
            if faces is not None:
                regions = [{"box": list(map(float, face[:4])), "crop": None, "score": float(face[14])}
                           for face in faces]
            if count != 1:
                return PredictionResult(
                    "no_face" if count == 0 else "multiple_faces", face_count=count,
                    inference_ms=detection_ms, detection_ms=detection_ms, decode_ms=decode_ms, regions=regions,
                )
            x, y, box_width, box_height = map(float, faces[0, :4])
            side = ceil(max(box_width, box_height) * 1.2)
            left = floor(x + (box_width - side) / 2)
            top = floor(y + (box_height - side) / 2)
            regions[0]["crop"] = [left, top, side, side]
            crop = np.asarray(Image.fromarray(rgb).crop((left, top, left + side, top + side)))

        classification_start = perf_counter()
        labels, raw_scores = recognizer.predict_emotions(crop, logits=True)
        end = perf_counter()
        scores = {
            label: float(raw_scores[0, index])
            for index, label in recognizer.idx_to_emotion_class.items()
        }
        if not all(isfinite(score) for score in scores.values()):
            raise ValueError("EmotiEffLib devolvió una puntuación no finita")
        return PredictionResult(
            "ok", face_count=count, predicted_emotion=labels[0], original_scores=scores,
            inference_ms=(end - start) * 1000, detection_ms=detection_ms,
            classification_ms=(end - classification_start) * 1000, decode_ms=decode_ms, regions=regions,
        )

    return predict


def prepare(frame: SharedFrame, model_path: Path, precropped: bool):
    recognizer = load_recognizer(model_path)
    detector = None if precropped else load_yunet(model_path.with_name(YUNET_FILENAME))
    return prepare_frame(frame, recognizer, detector)


if __name__ == "__main__":
    parser = worker_parser()
    parser.add_argument("--weights", type=Path, required=True)
    parser.add_argument("--synthetic-precropped", action="store_true")
    args = parser.parse_args()
    run_worker(
        args,
        tool="EmotiEffLib",
        model=f"{MODEL_NAME} / ONNX Runtime CPU",
        transforms=TRANSFORMS if args.synthetic_precropped else LIVE_TRANSFORMS,
        prepare=lambda frame: prepare(frame, args.weights, args.synthetic_precropped),
    )
