"""The resource bar at the top: Accretion Energy and Curvature."""
import re

from ..config import REF_WIDTH
from ..parsing import norm, strict_amount

TOP_BAR = (0.40, 0.00, 0.86, 0.14)   # region holding "ACCRETION ENERGY" and "CURVATURE" (fractions)


class TopBar:
    def __init__(self, ocr):
        self.ocr = ocr

    def read(self, img):
        """Return (accretion_energy, curvature); either may be None."""
        W, H = img.size
        l, t, r, b = TOP_BAR
        region = (int(W * l), int(H * t), int(W * r), int(H * b))
        boxes = self.ocr.read(img.crop(region), offset=region[:2])
        return self._value_under(img, boxes, "accretion"), self._value_under(img, boxes, "curvature")

    def _value_under(self, img, boxes, key):
        W, H = img.size
        s = W / REF_WIDTH
        anchor = next((b for b in boxes if key in norm(b.text)), None)
        if not anchor:
            return None
        # value sits just under the label, after a small icon
        crop = img.crop((int(anchor.x0 + 15 * s), int(anchor.y1 + 2 * s),
                         int(anchor.x0 + 105 * s), int(anchor.y1 + 26 * s)))
        text = self.ocr.read_value(crop)
        text = re.sub(r"^[oO](?=$|[.\dKMB])", "0", text.replace(" ", ""))
        val = strict_amount(text)
        if val is None:   # fall back to whatever the detector found there
            vals = [b for b in boxes if b.y0 > anchor.y0 + 3 and b.y0 < anchor.y1 + H * 0.05
                    and anchor.x0 - 40 < b.x0 < anchor.x0 + 60 * s
                    and "/s" not in b.text and strict_amount(b.text) is not None]
            val = strict_amount(min(vals, key=lambda b: b.x0).text) if vals else None
        return val
