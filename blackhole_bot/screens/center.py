"""The middle of the screen, where collapse prompts and the Collapse button appear."""
import re

from ..ocr import Box

COLLAPSE_BUTTON = re.compile(r"^(collapse(now)?|initiatecollapse|triggercollapse|manualcollapse|"
                             r"collapseblackhole|collapsec|collapsespace)$")


class CenterScreen:
    def __init__(self, ocr):
        self.ocr = ocr

    def read(self, img, scale=0.5):
        """OCR the middle of the screen (between the two side panels), at reduced resolution for speed."""
        W, H = img.size
        region = (int(W * 0.22), int(H * 0.08), int(W * 0.77), int(H * 0.98))
        crop = img.crop(region)
        if scale != 1 and crop.width * scale >= 600:
            crop = crop.resize((int(crop.width * scale), int(crop.height * scale)))
        else:
            scale = 1
        boxes = self.ocr.read(crop)
        return [Box(b.text, b.x0 / scale + region[0], b.y0 / scale + region[1],
                    b.x1 / scale + region[0], b.y1 / scale + region[1]) for b in boxes]
