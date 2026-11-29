from dataclasses import dataclass

import numpy as np
from PIL import Image
from rapidocr_onnxruntime import RapidOCR


@dataclass
class Box:
    """One piece of text found on screen, in window coordinates."""
    text: str
    x0: float
    y0: float
    x1: float
    y1: float

    @property
    def cx(self):
        return (self.x0 + self.x1) / 2

    @property
    def cy(self):
        return (self.y0 + self.y1) / 2


class OcrReader:
    """Wraps RapidOCR: enlarges small crops and returns Boxes in full-window coordinates."""

    def __init__(self):
        self.ocr = RapidOCR()

    def read(self, img, offset=(0, 0)):
        """OCR a PIL image; returned boxes are in the coordinates of the full window."""
        scale = 2 if img.width < 600 else 1   # upscale small text for accuracy
        if scale != 1:
            img = img.resize((img.width * scale, img.height * scale), Image.LANCZOS)
        arr = np.asarray(img.convert("RGB"))
        # The game's labels are faint, so accept lower-confidence detections than the default 0.5.
        # use_cls=False skips the text-rotation check: the game never shows rotated text (~10% faster).
        result, _ = self.ocr(arr, use_cls=False, text_score=0.3, box_thresh=0.3)
        boxes = []
        for pts, text, _score in result or []:
            xs = [p[0] for p in pts]
            ys = [p[1] for p in pts]
            boxes.append(Box(text.strip(),
                             min(xs) / scale + offset[0], min(ys) / scale + offset[1],
                             max(xs) / scale + offset[0], max(ys) / scale + offset[1]))
        return boxes

    def read_value(self, img):
        """Recognise one short line (e.g. a lone '2') without the detector, which misses single digits."""
        img = img.convert("RGB")
        img = img.resize((max(1, img.width * 3), max(1, img.height * 3)), Image.LANCZOS)
        # The recogniser alone (no detector): ~7 ms. It is called text_rec in current RapidOCR versions;
        # looking only for text_recognizer made every call fall back to the slow detector path (~400 ms).
        rec = getattr(self.ocr, "text_rec", None) or getattr(self.ocr, "text_recognizer", None)
        if rec is not None:
            try:
                res, _ = rec([np.ascontiguousarray(np.asarray(img)[:, :, ::-1])])
                if res:
                    return str(res[0][0]).strip()
            except Exception:
                pass
        return " ".join(b.text for b in self.read(img))
