"""Warm up with generated pixels. No camera input or persisted predictions."""

def warmup(tool: str, models) -> None:
    import numpy as np

    pixels = np.full((480, 640, 3), 127, dtype=np.uint8)
    if tool == "pyfeat":
        import torch

        tensor = torch.from_numpy(pixels).permute(2, 0, 1).unsqueeze(0)
        for _ in range(2):
            models[0].detect(tensor, data_type="tensor", progress_bar=False)
    else:
        import cv2

        recognizer, detector = models
        detector.setInputSize((640, 480))
        for _ in range(2):
            detector.detect(cv2.cvtColor(pixels, cv2.COLOR_RGB2BGR))
            recognizer.predict_emotions(pixels[128:352, 208:432], logits=True)
