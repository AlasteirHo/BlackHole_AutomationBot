"""The Curvature Research overlay."""
import re
from dataclasses import dataclass, field
from typing import Optional

from .. import layout
from ..ocr import Box
from ..parsing import norm, strict_amount

RESEARCH_SECTIONS = ["All", "Array Architecture", "Horizon Physics", "Collapse Engineering", "Operations"]
RESEARCH_MAP_X1 = 0.75     # the details panel covers the map to the right of this
RESEARCH_COST_RE = re.compile(r"^[^\d]*(\d+(?:\.\d+)?\s*[KkMm]?)\s*curvature$", re.IGNORECASE)
RESEARCH_BUY_RE = re.compile(r"^(purchase|buy).*?for\s*[^\d]*(\d+(?:\.\d+)?\s*[KkMm]?)", re.IGNORECASE)
TAB_ALIASES = {"all": ("all", "ali", "al1", "aii")}


@dataclass
class ResearchView:
    """What one read of the research overlay found."""
    open: bool = False
    available: Optional[float] = None          # Curvature available to spend
    tabs: dict = field(default_factory=dict)   # section name -> Box
    nodes: list = field(default_factory=list)  # (cost, Box) for each item on the map
    buy: Optional[tuple] = None                # (price, Box) of the details panel's buy button
    header: Optional[Box] = None
    ready: bool = False
    need: bool = False                         # details panel says more Curvature is needed


class ResearchScreen:
    def __init__(self, ocr):
        self.ocr = ocr

    def read(self, img):
        W, H = img.size
        s = layout.scale(img)
        boxes = self.ocr.read(img)
        view = ResearchView()
        header = next((b for b in boxes if norm(b.text) == "curvatureresearch" and b.cy < H * 0.12), None)
        if not header:
            return view
        view.open, view.header = True, header
        view.available = self._available(img, boxes)
        for b in boxes:
            if b.cy < H * 0.22:
                for name in RESEARCH_SECTIONS:
                    if norm(b.text) in TAB_ALIASES.get(norm(name), (norm(name),)):
                        view.tabs[name] = b
        for b in boxes:
            if b.cy < H * 0.18 or b.x1 > W * RESEARCH_MAP_X1:
                continue
            m = RESEARCH_COST_RE.match(b.text.strip())
            if m:
                cost = strict_amount(m.group(1))
                # The curvature icon in front of the number is often read as an extra '8'; re-read
                # starting just after the icon. (The details panel re-checks the real price anyway.)
                again = self.ocr.read_value(img.crop((int(b.x0 + 13 * s), int(b.y0 - 2 * s),
                                                      int(b.x1 + 2 * s), int(b.y1 + 2 * s))))
                m2 = re.match(r"^[^\d]*(\d+(?:\.\d+)?\s*[KkMm]?)", again.replace(" ", ""))
                if m2 and strict_amount(m2.group(1)) is not None:
                    cost = strict_amount(m2.group(1))
                view.nodes.append((cost, b))
        view.ready = any(b.x0 > W * RESEARCH_MAP_X1 and norm(b.text) == "ready" and b.cy < H * 0.3 for b in boxes)
        view.need = any(b.x0 > W * RESEARCH_MAP_X1 and norm(b.text).startswith("need") and b.cy < H * 0.3
                        for b in boxes)
        view.buy = self._buy_button(img, boxes)
        return view

    def _available(self, img, boxes):
        W = img.width
        s = layout.scale(img)
        avail = next((b for b in boxes if "availabletospend" in norm(b.text)), None)
        if not avail:
            return None
        inline = re.match(r"^[^\d]*(\d+(?:\.\d+)?\s*[KkMm]?)\s*available", avail.text, re.IGNORECASE)
        if inline:
            return strict_amount(inline.group(1))
        # A number the detector found just left of the label. This must come before the direct read
        # below: that one used to crop only one digit wide and read "28" as "2".
        left = [b for b in boxes if b.x1 <= avail.x0 + 4 and avail.x0 - b.x1 < 40 * s
                and abs(b.cy - avail.cy) < 12 * s and strict_amount(b.text) is not None]
        if left:
            return strict_amount(max(left, key=lambda b: b.x1).text)
        # The detector often misses a lone single digit: read that digit's strip left of the label directly.
        text = self.ocr.read_value(img.crop((int(avail.x0 - 24 * s), int(avail.y0 - 3 * s),
                                             int(avail.x0 - 2 * s), int(avail.y1 + 3 * s))))
        return strict_amount(re.sub(r"^[oO]$", "0", text.replace(" ", "")))

    def _buy_button(self, img, boxes):
        W = img.width
        for b in boxes:
            if b.x0 > W * RESEARCH_MAP_X1 and re.match(r"^(buy|purchase)", norm(b.text)):
                # The button only says Buy/Purchase when you can afford it ("N short" otherwise).
                price = None
                m = RESEARCH_BUY_RE.match(b.text.strip())
                if m:
                    price = strict_amount(m.group(2))
                else:   # price may be split into its own box, or missed: read the whole button line
                    s = layout.scale(img)
                    line = self.ocr.read_value(img.crop((int(b.x0), int(b.y0 - 3 * s),
                                                         int(min(W, b.x1 + 80 * s)), int(b.y1 + 3 * s))))
                    m = RESEARCH_BUY_RE.match(line.strip())
                    if m:
                        price = strict_amount(m.group(2))
                return price, b
        return None
