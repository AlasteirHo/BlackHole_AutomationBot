"""First-run calibration: find where the panels, readouts and buttons are for this window size.

One OCR pass over the whole window finds fixed labels (the UPGRADES and FEED SOURCES panel headings,
ACCRETION ENERGY, CURVATURE, BEST AE BUY, the MAX buy-mode button, the tabs). The UI scale comes from the
distance between two labels inside the Upgrades panel, which doesn't depend on the window's shape. The two
scrollbars are then found from their pixels. Offsets below are in reference pixels (a REF_WIDTH-wide window),
measured on a 2560 x 1528 window, and are multiplied by the scale.
"""
import re

import numpy as np

from . import layout
from .layout import Layout
from .logger import log
from .parsing import norm

# Measured in reference pixels on the reference layout.
UPGRADES_TO_MAX = 251.8        # UPGRADES heading left edge -> MAX button right edge
PANEL_PAD = 36.0               # Upgrades panel left edge -> UPGRADES heading
RIGHT_SCROLL_DX = 278.3        # UPGRADES heading -> list scrollbar column
LEFT_SCROLL_DX = 278.9         # FEED SOURCES heading -> its scrollbar column
LEFT_EDGE_PAD = 16.8           # left scrollbar -> right edge of the Feed Sources panel


def calibrate(img, ocr):
    """Work out the Layout for this capture's size. Returns None if the main screen isn't showing
    (e.g. Curvature Research or a collapse screen is open), so it can be tried again later."""
    W, H = img.size
    boxes = ocr.read(img)

    def find(key, where=lambda b: True):
        hits = [b for b in boxes if norm(b.text) == key and where(b)]
        return min(hits, key=lambda b: b.cy) if hits else None   # panel headings are the topmost copy

    upg = find("upgrades", lambda b: b.cx > W / 2)
    feed = find("feedsources", lambda b: b.cx < W / 3)
    acc = find("accretionenergy")
    curv = find("curvature", lambda b: b.cy < H * 0.25)
    best = find("bestaebuy", lambda b: b.cx > W / 2)
    mx = find("max", lambda b: b.cx > W / 2)
    missing = [n for n, b in (("UPGRADES", upg), ("FEED SOURCES", feed), ("ACCRETION ENERGY", acc),
                              ("CURVATURE", curv), ("BEST AE BUY", best), ("MAX", mx)) if b is None]
    if missing:
        log(f"Calibration: main screen not fully visible (missing {', '.join(missing)}); will try again")
        return None

    s = (mx.x1 - upg.x0) / UPGRADES_TO_MAX
    right_x0 = upg.x0 - PANEL_PAD * s
    right_scroll_x = _scrollbar_column(img, upg.x0 + RIGHT_SCROLL_DX * s, mx.y1, best.y0, s)
    left_scroll_x = _scrollbar_column(img, feed.x0 + LEFT_SCROLL_DX * s, feed.y1, H, s)
    up_y, down_y = _arrows(img, left_scroll_x, feed.y1, H, s)
    left_x1 = left_scroll_x + LEFT_EDGE_PAD * s
    top_y1 = acc.y1 + 55 * s

    feed_tab = find("feedsources", lambda b: b.cx > W / 2 and b.cy < mx.cy)
    bh_tab = find("blackhole", lambda b: b.cx > W / 2 and b.cy < mx.cy)
    research = find("curvatureresearch", lambda b: b.cx > W / 2 and b.cy < mx.cy)
    mode_1x = _one_x(boxes, mx)

    lay = Layout(
        width=W, height=H, scale=s,
        right_x0=right_x0, right_scroll_x=right_scroll_x, best_buy_y0=best.y0 - 20 * s,
        left_x1=left_x1, left_scroll_x=left_scroll_x, left_arrow_up_y=up_y, left_arrow_down_y=down_y,
        left_y0=feed.y0 - 15 * s, left_y1=H - 25 * s,
        top_bar=(acc.x0 - 30 * s, 0.0, curv.x0 + 150 * s, top_y1), ae_x1=curv.x0 - 20 * s,
        center=(left_x1 - 14 * s, acc.y1 + 6 * s, right_x0 + 14 * s, H - 16 * s),
        park=(upg.x1 + 60 * s, upg.cy),
        feed_tab=(feed_tab.cx, feed_tab.cy) if feed_tab else None,
        black_hole_tab=(bh_tab.cx, bh_tab.cy) if bh_tab else None,
        mode_1x=mode_1x,
        research_button=(research.cx, research.cy) if research else None,
        calibrated=True)
    problem = _check(lay)
    if problem:
        log(f"Calibration: result looks wrong ({problem}); keeping the defaults for now")
        return None
    return lay


def calibrate_and_save(win, ocr):
    """Calibrate from a fresh capture and save it. Returns True on success."""
    img = win.capture()
    if img is None:
        return False
    lay = calibrate(img, ocr)
    if lay is None:
        return False
    layout.save(lay)
    log(f"Calibrated the screen layout for {lay.width}x{lay.height} (UI scale {lay.scale:.2f}); "
        f"saved to layout.json")
    return True


def _blue_grey(a):
    """Scrollbar thumbs and arrows: dim blue-grey pixels."""
    return (a[..., 2] > 40) & (a[..., 2] > a[..., 0] + 15)


def _scrollbar_column(img, x_guess, y0, y1, s):
    """The x of the scrollbar near x_guess: the column with the most blue-grey pixels. Falls back to the
    guess when there's no scrollbar (a list that fits on screen)."""
    W = img.width
    xa, xb = int(max(0, x_guess - 12 * s)), int(min(W, x_guess + 12 * s))
    ya, yb = int(y0), int(y1)
    if xb <= xa or yb <= ya:
        return x_guess
    a = np.asarray(img.crop((xa, ya, xb, yb)).convert("RGB")).astype(int)
    counts = _blue_grey(a).sum(axis=0)
    # The panel's border line is the same colour but runs the whole height; the scrollbar column is
    # mostly dark track around the thumb. Ignore columns that are lit almost all the way down.
    counts[counts > 0.9 * (yb - ya)] = 0
    if counts.max() < 20 * s:
        return x_guess
    best = np.flatnonzero(counts >= counts.max() * 0.8)
    return xa + float(best.mean())


def _arrows(img, x, y0, y1, s):
    """Centres of a scrollbar's up and down arrows: the first and last short blue-grey runs in its column.
    Falls back to the reference positions."""
    H = img.height
    up_guess, down_guess = y0 + 33 * s, H - 19 * s
    a = np.asarray(img.crop((int(x - 1.5 * s), int(y0), int(x + 1.5 * s) + 1, int(y1))).convert("RGB")).astype(int)
    on = list(_blue_grey(a.mean(axis=1, keepdims=True)).ravel()) + [False]
    runs, start = [], None
    for i, v in enumerate(on):
        if v and start is None:
            start = i
        elif not v and start is not None:
            runs.append((start, i))
            start = None
    short = [(y0 + (r0 + r1) / 2) for r0, r1 in runs if r1 - r0 < 8 * s]
    # The arrows sit at the two ends of the track: only accept runs near where they should be.
    def nearest(guess):
        near = [y for y in short if abs(y - guess) < 25 * s]
        return min(near, key=lambda y: abs(y - guess)) if near else guess
    return nearest(up_guess), nearest(down_guess)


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
        return f"UI scale {lay.scale:.2f}"
    if not (W * 0.4 < lay.right_x0 < W * 0.95):
        return "Upgrades panel position"
    if not (0 < lay.left_x1 < lay.right_x0):
        return "Feed Sources panel position"
    if not (lay.top_bar[2] <= W and lay.top_bar[3] < H * 0.4):
        return "top bar position"
    if not (H * 0.4 < lay.best_buy_y0 < H):
        return "Best AE Buy position"
    return None
