"""The right-hand Upgrades panel: the BEST AE BUY box and the list of upgrade rows."""
import re
from dataclasses import dataclass
from difflib import SequenceMatcher

import numpy as np

from .. import layout
from ..ocr import Box
from ..parsing import norm, strict_amount

GROUP_MARKERS = ("levelall", "particulate", "feedstock", "blackholeupgrades", "orbitaldebris")
FEED_ORDER = ["dust", "sand", "gravel", "pebbles", "metalslugs", "scrapbundles", "cargocapsules",
              "meteoroids", "smallasteroids", "metallicasteroids", "carbonaceousasteroids"]


@dataclass
class Recommendation:
    """What the BEST AE BUY box is showing."""
    source: str
    stat: str
    cost: float

    def __str__(self):
        return f"{self.source} / {self.stat} ({self.cost:,.0f} AE)"

    def same_item(self, other):
        """Same upgrade, allowing for small OCR spelling slips ("OverchargeToleran" / "Overcharge Tolarans")."""
        return same_name(self.source, other.source) and same_name(self.stat, other.stat)

    @property
    def is_feed_source(self):
        """Feed-source picks are always Mass / Rate / Yield; everything else lives on the Black Hole tab."""
        return norm(self.stat) in ("mass", "rate", "yield") or norm(self.source) in ("mass", "rate", "yield")


@dataclass
class Panel:
    """One OCR read of the Upgrades panel."""
    boxes: list
    list_top: float
    list_bottom: float
    list_left: float
    panel_x0: float
    width: float
    img: object = None

    @property
    def list_middle(self):
        return self.list_left + self.width / 2, (self.list_top + self.list_bottom) / 2

    def scroll_arrow(self, down):
        """Centre of the list scrollbar's down (or up) arrow, in the thin strip right of the rows."""
        lay = self._layout()
        up_dy, down_dy = lay.right_arrow_dy
        return lay.right_scroll_x, (self.list_bottom - down_dy if down else self.list_top + up_dy)

    def track(self, lay=None):
        """(top, bottom) of the scrollbar track, from this read's list edges."""
        lay = lay or self._layout()
        return self.list_top + lay.right_track_dy[0], self.list_bottom - lay.right_track_dy[1]

    def thumb(self, img=None):
        """(top, bottom) of the list scrollbar's thumb in `img` (default: this read's image), or None."""
        img = img if img is not None else self.img
        if img is None:
            return None
        lay = layout.for_img(img)
        return find_scroll_thumb(img, lay.right_scroll_x, self.track(lay))

    def at_end(self, thumb, down):
        """True if the thumb sits against the bottom (or top) of its track: the list can't scroll further."""
        lay = self._layout()
        t0, t1 = self.track(lay)
        tol = 6 * lay.scale   # the thumb stops a few pixels short of the arrows
        return thumb[1] >= t1 - tol if down else thumb[0] <= t0 + tol

    def _layout(self):
        if self.img is not None:
            return layout.for_img(self.img)
        return layout.get(self.panel_x0 + self.width, self.list_bottom)   # no image: defaults

    def signature(self):
        """Text + rough position of solid labels in the list (ignores junk OCR'd from light streaks)."""
        parts = []
        for b in self.boxes:
            if self.list_top <= b.cy <= self.list_bottom and len(norm(b.text)) >= 4:
                parts.append(f"{norm(b.text)}@{int(b.cy // 8)}")
        return "|".join(sorted(parts))

    def find_box(self, pattern, above_list=True):
        rx = re.compile(pattern, re.IGNORECASE)
        for b in self.boxes:
            if rx.fullmatch(b.text.strip()) and (not above_list or b.cy < self.list_top):
                return b
        return None

    def find_tab(self, name):
        """The tab button. Narrow panels cut the label short ("Feed Sou..."), so a prefix is enough."""
        want = norm(name)
        return next((b for b in self.boxes if b.cy < self.list_top and len(norm(b.text)) >= 6
                     and want.startswith(norm(b.text))), None)

    def label_column_x(self):
        xs = [b.x0 for b in self.boxes
              if self.list_top <= b.cy <= self.list_bottom and re.search(r"[A-Za-z]{3,}", b.text)
              and b.x0 < self.panel_x0 + self.width * 0.4]
        return min(xs) if xs else None

    def gold_rows(self):
        return find_gold_rows(self.img, self.label_column_x(), self.list_top, self.list_bottom)

    def best_buy(self):
        if self.img is None:
            return None
        return read_best_buy(self.boxes, self.img.height, self.panel_x0, self.width, self.img)

    def locate(self, rec):
        """Returns ('found', (x, y)), ('down', None) when the row is below the visible part,
        ('up', None) when it is just above, or ('missing', None).

        Feed-source picks read "<source> / <stat>" (e.g. Gravel / Rate); Black Hole picks read
        "<upgrade> / <group>" (e.g. Capture Radius / Accretion), so both orders are tried.
        """
        inside = [b for b in self.boxes if self.list_top <= b.cy <= self.list_bottom]
        # 1) The game marks the recommended row with a gold bar: trust that over OCR'd names.
        gold = self.gold_rows()
        if len(gold) == 1:
            status, pos = self._cost_on_row(inside, gold[0], 30.0 * self.width / 334.0)
            if status == "found":
                return status, pos
        # 2) Otherwise match the names exactly.
        labels = merged_labels(inside)
        fallback = "missing"
        for group_name, row_name in ((rec.source, rec.stat), (rec.stat, rec.source)):
            for head in (b for b in labels if same_name(b.text, group_name)):
                nexts = sorted(b.cy for b in inside
                               if any(m in norm(b.text) for m in GROUP_MARKERS) and b.cy > head.cy + 8)
                limit = nexts[0] if nexts else self.list_bottom
                rows = [b for b in labels if head.cy + 4 < b.cy < limit and same_name(b.text, row_name)]
                if rows:
                    status, pos = self._cost_on_row(inside, rows[0].cy, rows[0].y1 - rows[0].y0)
                    if status == "found":
                        return status, pos
                    fallback = "down"
                elif not nexts:
                    fallback = "down"   # group runs past the bottom edge
        # 3) The group's heading may have scrolled off the top: rows above the first visible heading
        #    belong to the feed source that comes before it.
        grp, stat = norm(rec.source), norm(rec.stat)
        if grp in FEED_ORDER:
            heads = sorted((b for b in labels if norm(b.text) in FEED_ORDER), key=lambda b: b.cy)
            if heads:
                first = heads[0]
                idx = FEED_ORDER.index(norm(first.text))
                if idx > 0 and FEED_ORDER[idx - 1] == grp:
                    rows = [b for b in labels if b.cy < first.cy - 20 and norm(b.text) == stat]
                    if rows:
                        status, pos = self._cost_on_row(inside, rows[-1].cy, rows[-1].y1 - rows[-1].y0)
                        if status == "found":
                            return status, pos
                    else:
                        return "up", None
        return fallback, None

    def _cost_on_row(self, inside, row_cy, row_h=10.0):
        """Cost button on a row. Its price sits slightly above the row centre with the 'Lv 2' line under it,
        so take the topmost number in the row band."""
        tol = max(14.0, row_h * 1.4)
        right_side = self.panel_x0 + self.width * 0.50
        costs = [b for b in inside if b.x0 > right_side and abs(b.cy - row_cy) < tol
                 and "/" not in b.text and strict_amount(b.text) is not None and "levelall" not in norm(b.text)]
        if not costs:
            return "down", None   # cost cut off at the bottom edge
        # Prices are right-aligned at the far right; in a narrow panel the level bars' tick numbers ("9")
        # sit just left of them, so keep only the right-most column of numbers.
        right_edge = max(b.x1 for b in costs)
        costs = [b for b in costs if b.x1 > right_edge - 15 * layout.scale(self.img)] if self.img else costs
        cost = min(costs, key=lambda b: b.cy)
        return "found", (cost.cx, cost.cy)


def read_best_buy(boxes, H, panel_x0, width, img=None):
    """Parse the BEST AE BUY box out of OCR boxes: the first two words under the heading and the cost."""
    # The RESEARCH heading beside the box marks its right edge. The panel's description text can also
    # end in a lone "research." line near the top, so only a RESEARCH on the heading's row counts.
    researches = [b for b in boxes if norm(b.text) == "research"]
    anchor = next((b for b in boxes if "bestae" in norm(b.text)), None)
    if anchor:
        tol = max(12.0, anchor.y1 - anchor.y0)
        research = next((b for b in researches if abs(b.cy - anchor.cy) < tol), None)
    else:
        research = max(researches, key=lambda b: b.cy, default=None)   # the heading is the lowest one
        anchor = research
    if not anchor:
        return None
    right_limit = research.x0 - 5 if research else panel_x0 + width * 0.5
    below = sorted((b for b in boxes
                    if b.y0 > anchor.y1 - 2 and b.y0 < anchor.y1 + H * 0.12 and b.x0 < right_limit),
                   key=lambda b: b.y0)
    words = [b.text for b in below if re.search(r"[A-Za-z]{2,}", b.text) and strict_amount(b.text) is None
             and not re.search(r"\bready\b|^open$", b.text, re.IGNORECASE)]
    costs = [c for c in (_box_cost(b.text) for b in below) if c is not None]
    if len(words) < 2 or not costs:
        return None
    if img is not None and len(words) > 2:
        # A narrow box wraps a two-word name onto two lines. The name is drawn in white, the group under
        # it in grey: split the words by brightness instead of taking the first two.
        word_boxes = [b for b in below if b.text in words]
        light = [_brightness(img, b) for b in word_boxes]
        cut = max(light) * 0.8
        name = " ".join(b.text for b, v in zip(word_boxes, light) if v >= cut)
        group = " ".join(b.text for b, v in zip(word_boxes, light) if v < cut)
        if name and group:
            return Recommendation(name, group, costs[0])
    return Recommendation(words[0], words[1], costs[0])


def _box_cost(text):
    """The cost under the Best AE Buy name. The lightning icon in front is sometimes read as a separate
    character ("4 968"): drop it."""
    value = strict_amount(text)
    if value is None:
        m = re.fullmatch(r"\s*\S\s+(\S+)\s*", text)
        value = strict_amount(m.group(1)) if m else None
    return value


def research_ready(boxes):
    """The RESEARCH box's "N ready": how many research items the Curvature you have can buy, or None if
    it isn't on screen. OCR gives "0 ready" as one box, or the number as its own box just left of it."""
    for b in boxes:
        m = re.fullmatch(r"\s*(\d+)\s*ready\s*", b.text, re.IGNORECASE)
        if m:
            return int(m.group(1))
        if norm(b.text) == "ready":
            h = b.y1 - b.y0
            n = next((a for a in boxes if re.fullmatch(r"\d+", a.text.strip())
                      and abs(a.cy - b.cy) < h * 0.6 and 0 <= b.x0 - a.x1 < h * 3), None)
            if n:
                return int(n.text.strip())
    return None


def _brightness(img, b):
    """How bright a word's text is: the mean of its brightest pixels."""
    a = np.asarray(img.crop((int(b.x0), int(b.y0), int(b.x1) + 1, int(b.y1) + 1)).convert("L")).ravel()
    a = np.sort(a)
    return float(a[int(len(a) * 0.85):].mean()) if len(a) else 0.0


def same_name(a, b):
    """Same label, allowing for OCR slips and labels partly hidden by the level bars in a narrow panel
    ("COMPRES FACTOR" for "Compression Factor")."""
    return SequenceMatcher(None, norm(a), norm(b)).ratio() >= 0.8


def merged_labels(boxes):
    """Row labels can wrap over two lines ("CAPTURE" / "RADIUS"); join stacked boxes."""
    words = sorted((b for b in boxes if re.search(r"[A-Za-z]", b.text) and strict_amount(b.text) is None),
                   key=lambda b: (b.y0, b.x0))
    out = list(words)
    for i, a in enumerate(words):
        for b in words[i + 1:]:
            h = a.y1 - a.y0
            if abs(b.x0 - a.x0) < 8 and 0 <= b.y0 - a.y1 < h * 0.9:
                out.append(Box(a.text + " " + b.text, min(a.x0, b.x0), a.y0, max(a.x1, b.x1), b.y1))
                break
    return out


def find_gold_rows(img, label_x, top, bottom):
    """Y centres of the game's gold 'recommended' bar(s) in the upgrade list.

    The bar is a narrow vertical stripe just left of the row labels. Flying light streaks are
    horizontal, so rows where the gold is wide are ignored."""
    if img is None or label_x is None:
        return []
    W, H = img.size
    s = layout.scale(img)
    x0, x1 = int(max(0, label_x - 26 * s)), int(label_x - 2 * s)
    y0, y1 = int(max(0, top)), int(min(H, bottom))
    if x1 <= x0 or y1 <= y0:
        return []
    a = np.asarray(img.crop((x0, y0, x1, y1)).convert("RGB")).astype(int)
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    gold = (r > 100) & (g > 70) & (r >= g) & (g > b) & (r - b > 45)
    per_row = gold.sum(axis=1)
    hit = (per_row >= 1) & (per_row <= max(6, int(6 * s)))
    rows, start = [], None
    for i, h in enumerate(list(hit) + [False]):
        if h and start is None:
            start = i
        elif not h and start is not None:
            if i - start >= 26 * s:
                rows.append(y0 + (start + i) / 2.0)
            start = None
    return rows


def find_scroll_thumb(img, x, track):
    """The list scrollbar's thumb: the longest blue-grey run in the scrollbar column between its two
    arrows. Its position tells how far the list is scrolled, from pixels only (no OCR).
    `track` is the (top, bottom) of the track between the arrows, from the layout.
    Returns (top, bottom) in window coordinates, or None when the list has no scrollbar."""
    if img is None:
        return None
    s = layout.scale(img)
    y0, y1 = int(track[0]), int(track[1])
    x0, x1 = int(x - 1.5 * s), int(x + 1.5 * s) + 1
    if y1 - y0 < 20 or x1 <= x0 or x1 > img.width:
        return None
    a = np.asarray(img.crop((x0, y0, x1, y1)).convert("RGB")).astype(int).mean(axis=1)
    on = list((a[:, 2] > 40) & (a[:, 2] > a[:, 0] + 15)) + [False]
    best, start = None, None
    for i, v in enumerate(on):
        if v and start is None:
            start = i
        elif not v and start is not None:
            if best is None or i - start > best[1] - best[0]:
                best = (start, i)
            start = None
    if best is None or best[1] - best[0] < 8 * s:   # long lists in small windows have short thumbs
        return None
    return y0 + best[0], y0 + best[1]


class UpgradePanel:
    """Reads the right-hand Upgrades panel."""

    def __init__(self, ocr):
        self.ocr = ocr
        self.research_ready = None   # "N ready" beside the Best AE Buy box (research items you can afford)

    def read(self, img):
        W, H = img.size
        x0 = int(layout.for_img(img).right_x0)
        boxes = self.ocr.read(img.crop((x0, 0, W, H)), offset=(x0, 0))
        # list sits between the "1x 3x 5x MAX" row and "RUN MODIFIERS"
        mx = [b for b in boxes if norm(b.text) == "max"]
        rm = [b for b in boxes if norm(b.text).startswith("runmod")]
        top = max(b.y1 for b in mx) + 4 if mx else H * 0.34
        bottom = min(b.y0 for b in rm) - 4 if rm else H * 0.79
        return Panel(boxes, top, bottom, x0, x0, W - x0, img)

    def read_row(self, img, x, y):
        """Read the price and 'Lv N - T1' line around a price button, used to check a purchase went through.
        Returns (digits, level, price): all the digits (both numbers change when a purchase goes through;
        only digits, since the separator dot is read inconsistently), the level N and the price, each None
        if unreadable. The row's price reads more reliably than the Best AE Buy box, whose lightning icon
        is often read as a leading "4"."""
        s = layout.scale(img)
        box = (int(x - 50 * s), int(y - 12 * s), int(min(img.width, x + 55 * s)), int(y + 26 * s))
        boxes = sorted(self.ocr.read(img.crop(box)), key=lambda b: b.cy)
        text = " ".join(b.text for b in boxes)
        m = re.search(r"L[vV]\s*(\d+)", text)
        price = next((strict_amount(b.text) for b in boxes if strict_amount(b.text) is not None), None)
        return re.sub(r"\D", "", text), (int(m.group(1)) if m else None), price

    def read_best_buy(self, img):
        """OCR only the small bottom-right area that holds the Best AE Buy box."""
        W, H = img.size
        lay = layout.for_img(img)
        region = (int(lay.right_x0), int(lay.best_buy_y0), W, H)
        boxes = self.ocr.read(img.crop(region), offset=region[:2])
        self.research_ready = research_ready(boxes)
        return read_best_buy(boxes, H, region[0], W - region[0], img)
