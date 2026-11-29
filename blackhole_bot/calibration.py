"""First-run calibration: find where the panels, readouts and buttons are for this window size.

One OCR pass over the window finds fixed labels (the UPGRADES and FEED SOURCES panel headings, ACCRETION
ENERGY, CURVATURE, BEST AE BUY, the MAX buy-mode button, the tabs). The game's text stays nearly the same
size as the window changes while its panels get narrower, so:

- the scale (size of text and controls) comes from the widths of those labels;
- panel edges come from the panels' border lines, and scrollbars, their arrows and their tracks from their
  pixels, never from fixed distances.

Small windows show one side panel at a time ("compact"). Then calibration opens each panel with the game's
own buttons at the bottom of the screen, measures it, and leaves the Upgrades panel open.
"""
import re
import time

import numpy as np

from . import layout
from .layout import Layout
from .logger import log
from .parsing import norm

# Label widths in reference pixels (measured on a 2560 x 1528 window), used to work out the text scale.
REF_LABEL_WIDTHS = {"upgrades": 53.2, "feedsources": 71.1, "accretionenergy": 92.2, "curvature": 58.1,
                    "bestaebuy": 57.0}
SCROLLBAR_INSET = 4.3   # scrollbar column -> panel border line, reference pixels


def calibrate_and_save(win, ocr):
    """Calibrate from fresh captures (opening panels if needed) and save. Returns True on success."""
    lay = calibrate(win, ocr)
    if lay is None:
        return False
    layout.save(lay)
    log(f"Calibrated the screen layout for {lay.width}x{lay.height} (text scale {lay.scale:.2f}"
        f"{', one side panel at a time' if lay.compact else ''}); saved to layout.json")
    return True


def calibrate(win, ocr):
    """Work out the Layout for the window's current size. Returns None if the main screen isn't showing
    (e.g. Curvature Research or a collapse screen is open), so it can be tried again later."""
    img = win.capture()
    if img is None:
        return None
    shot = _Shot(img, ocr)
    W, H = img.size
    up_toggle, feed_toggle = shot.toggle("upgrades"), shot.toggle("feedsources")
    right = shot if shot.right_heading() else None
    left = shot if shot.left_heading() else None
    compact = right is None or left is None
    if compact:
        # One side panel at a time: open whichever is missing with its button at the bottom.
        if left is None and feed_toggle:
            left = _Shot(_click_and_capture(win, feed_toggle), ocr)
            left = left if left.left_heading() else None
        if left is not None:
            # The bottom buttons move as the middle card changes height: use the newest capture.
            up_toggle, feed_toggle = left.toggle("upgrades") or up_toggle, left.toggle("feedsources") or feed_toggle
        if up_toggle:
            right = _Shot(_click_and_capture(win, up_toggle), ocr)   # also leaves Upgrades open
            right = right if right.right_heading() else None
    if right is None or left is None:
        log("Calibration: the main screen isn't fully visible (another screen may be open); will try again")
        return None
    try:
        return _measure(right, left, compact, up_toggle, feed_toggle)
    except _Missing as e:
        log(f"Calibration: couldn't find {e}; will try again")
        return None


class _Missing(Exception):
    pass


class _Shot:
    """One capture and its OCR boxes."""

    def __init__(self, img, ocr):
        self.img = img
        self.W, self.H = img.size
        self.boxes = ocr.read(img) if img is not None else []

    def find(self, key, where=lambda b: True, prefix=False):
        hits = [b for b in self.boxes if (norm(b.text).startswith(key) if prefix else norm(b.text) == key)
                and where(b)]
        return min(hits, key=lambda b: b.cy) if hits else None   # panel headings are the topmost copy

    def right_heading(self):
        return self.find("upgrades", lambda b: b.cx > self.W / 2 and b.cy < self.H * 0.4)

    def left_heading(self):
        return self.find("feedsources", lambda b: b.cx < self.W / 3 and b.cy < self.H * 0.4)

    def toggle(self, key):
        """The panel buttons at the bottom of the screen. FEED SOURCES can wrap onto two lines."""
        b = self.find(key, lambda b: b.cy > self.H * 0.75 and self.W * 0.2 < b.cx < self.W * 0.8)
        if b is None and key == "feedsources":
            b = self.find("feed", lambda b: b.cy > self.H * 0.75 and self.W * 0.2 < b.cx < self.W * 0.8)
        return (b.cx, b.cy) if b else None


def _click_and_capture(win, spot):
    win.click(*spot)
    time.sleep(1.0)   # the panel slides in
    return win.capture()


def _measure(right, left, compact, up_toggle, feed_toggle):
    img = right.img
    W, H = img.size
    upg = right.right_heading()
    acc = right.find("accretionenergy")
    curv = right.find("curvature", lambda b: b.cy < H * 0.25)
    best = right.find("bestaebuy", lambda b: b.cx > W / 2)
    mx = right.find("max", lambda b: b.cx > W / 2)
    rm = right.find("runmodifiers", lambda b: b.cx > W / 2)
    feed = left.left_heading()
    for name, b in (("ACCRETION ENERGY", acc), ("CURVATURE", curv), ("BEST AE BUY", best), ("MAX", mx),
                    ("RUN MODIFIERS", rm)):
        if b is None:
            raise _Missing(name)

    widths = [(b.x1 - b.x0) / REF_LABEL_WIDTHS[k]
              for k, b in (("upgrades", upg), ("feedsources", feed), ("accretionenergy", acc),
                           ("curvature", curv), ("bestaebuy", best))]
    s = float(np.median(widths))

    # Upgrades panel: its border lines, then the scrollbar just inside the right one.
    r_borders = _border_columns(img, int(mx.y1), int(best.y0))
    right_x0 = max((x for x in r_borders if W / 2 < x < upg.x0), default=upg.x0 - 10 * s)
    right_x1 = min((x for x in r_borders if x > mx.x1), default=W - 2)
    right_scroll_x = _scrollbar_column(img, right_x1, mx.y1, best.y0, s)
    r_up, r_down, r_track = _arrows(img, right_scroll_x, mx.y1, best.y0, s)

    # Feed Sources panel, from its own capture in compact mode.
    limg = left.img
    l_borders = _border_columns(limg, int(feed.y1 + 10 * s), int(H - 30 * s))
    left_x1 = min((x for x in l_borders if feed.x1 + 40 * s < x < W / 2), default=feed.x0 + 300 * s)
    left_scroll_x = _scrollbar_column(limg, left_x1, feed.y1, H, s)
    l_up, l_down, l_track = _arrows(limg, left_scroll_x, feed.y1, H, s)

    feed_tab = right.find("feedsou", lambda b: b.cx > W / 2 and b.cy < mx.cy, prefix=True)
    bh_tab = right.find("blackho", lambda b: b.cx > W / 2 and b.cy < mx.cy, prefix=True)
    research = right.find("curvatureresearch", lambda b: b.cx > W / 2 and b.cy < mx.cy)

    lay = Layout(
        width=W, height=H, scale=s,
        right_x0=right_x0, right_scroll_x=right_scroll_x,
        # relative to the list edges, worked out as UpgradePanel.read does (MAX row / RUN MODIFIERS)
        right_arrow_dy=(r_up - (mx.y1 + 4), (rm.y0 - 4) - r_down),
        right_track_dy=(r_track[0] - (mx.y1 + 4), (rm.y0 - 4) - r_track[1]),
        best_buy_y0=best.y0 - 20 * s,
        left_x1=left_x1, left_scroll_x=left_scroll_x, left_arrow_up_y=l_up, left_arrow_down_y=l_down,
        left_track=l_track, left_y0=feed.y0 - 15 * s, left_y1=min(H, l_down + 5 * s),
        top_bar=(acc.x0 - 30 * s, 0.0, curv.x0 + 150 * s, acc.y1 + 55 * s), ae_x1=curv.x0 - 20 * s,
        center=(0.0 if compact else left_x1, acc.y1 + 6 * s, right_x0, H - 16 * s),
        park=(upg.x1 + 40 * s, upg.cy),
        feed_tab=(feed_tab.cx, feed_tab.cy) if feed_tab else None,
        black_hole_tab=(bh_tab.cx, bh_tab.cy) if bh_tab else None,
        mode_1x=_one_x(right.boxes, mx),
        research_button=(research.cx, research.cy) if research else None,
        compact=compact, upgrades_toggle=up_toggle, feed_toggle=feed_toggle,
        calibrated=True)
    problem = _check(lay)
    if problem:
        raise _Missing(f"a sensible {problem}")
    return lay


def _lit(a):
    """Dim blue-grey pixels: panel borders, scrollbar thumbs and arrows (bright blue level bars excluded)."""
    return (a[..., 2] > 40) & (a[..., 2] > a[..., 0] + 15) & (a[..., 2] < 130)


def _border_columns(img, y0, y1):
    """x of every vertical line lit over (nearly) the whole height y0..y1: the panels' border lines."""
    if y1 - y0 < 50:
        return []
    a = np.asarray(img.crop((0, y0, img.width, y1)).convert("RGB")).astype(int)
    # Border lines can be dim (about RGB 22,27,40 on a large window) but stay clearly bluer and brighter
    # than the near-black background (about 6,6,16).
    line = (a[..., 2] > 30) & (a[..., 2] > a[..., 0] + 8) & (a[..., 2] < 130)
    counts = line.sum(axis=0)
    xs = np.flatnonzero(counts >= 0.85 * (y1 - y0))   # the black hole's glow can hide a few rows
    groups, last = [], None   # a border can be 2 px wide: one x per line
    for x in xs:
        if last is None or x - last > 2:
            groups.append([x])
        else:
            groups[-1].append(x)
        last = x
    return [float(np.mean(g)) for g in groups]


def _scrollbar_column(img, border_x, y0, y1, s):
    """The scrollbar column just inside a panel's right border: the most-lit column there that isn't the
    border itself. Falls back to the usual inset if the list fits (no thumb to see)."""
    xa, xb = int(border_x - 12 * s), int(border_x - 1)
    ya, yb = int(y0), int(y1)
    guess = border_x - SCROLLBAR_INSET * s
    if xb <= xa or yb <= ya:
        return guess
    a = np.asarray(img.crop((xa, ya, xb, yb)).convert("RGB")).astype(int)
    counts = _lit(a).sum(axis=0)
    counts[counts > 0.9 * (yb - ya)] = 0
    if counts.max() < 10 * s:
        return guess
    best = np.flatnonzero(counts >= counts.max() * 0.8)
    return xa + float(best.mean())


def _arrows(img, x, y0, y1, s):
    """The scrollbar's up and down arrows (first and last short lit runs in its column, ignoring 1-pixel
    separator lines) and the track between them: (up_y, down_y, (track_top, track_bottom))."""
    a = np.asarray(img.crop((int(x - 1.5 * s), int(y0), int(x + 1.5 * s) + 1, int(y1))).convert("RGB")).astype(int)
    on = list(_lit(a.mean(axis=1, keepdims=True)).ravel()) + [False]
    runs, start = [], None
    for i, v in enumerate(on):
        if v and start is None:
            start = i
        elif not v and start is not None:
            runs.append((y0 + start, y0 + i))
            start = None
    arrows = [r for r in runs if 2.5 * s <= r[1] - r[0] <= 8 * s]
    if len(arrows) >= 2:
        (u0, u1), (d0, d1) = arrows[0], arrows[-1]
        return (u0 + u1) / 2, (d0 + d1) / 2, (u1 + 1.0, d0 - 1.0)
    # No scrollbar visible (the list fits): reasonable guesses at the ends.
    return y0 + 15 * s, y1 - 15 * s, (y0 + 20 * s, y1 - 20 * s)


def _one_x(boxes, mx):
    """The 1x button: read directly, or one step left of 3x (the buttons are evenly spaced)."""
    row = [b for b in boxes if abs(b.cy - mx.cy) < (mx.y1 - mx.y0)]
    one = next((b for b in row if re.fullmatch(r"[1lI]\s*[x×X]", b.text.strip())), None)
    if one:
        return one.cx, one.cy
    b3 = next((b for b in row if re.fullmatch(r"3\s*[x×X]", b.text.strip())), None)
    b5 = next((b for b in row if re.fullmatch(r"5\s*[x×X]", b.text.strip())), None)
    if b3 and b5:
        return b3.cx - (b5.cx - b3.cx), b3.cy
    return None


def _check(lay):
    """Sanity checks; returns a description of the first problem, or None."""
    W, H = lay.width, lay.height
    if not 0.3 < lay.scale < 6:
        return f"text scale ({lay.scale:.2f})"
    if not (W * 0.4 < lay.right_x0 < W * 0.95):
        return "Upgrades panel position"
    if not (0 < lay.left_x1 < W * 0.6):
        return "Feed Sources panel position"
    if not (min(lay.right_track_dy) >= 0 and lay.left_track[0] < lay.left_track[1]):
        return "scrollbar track"
    if not (H * 0.4 < lay.best_buy_y0 < H):
        return "Best AE Buy position"
    return None
