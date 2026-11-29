"""
Auto-buyer for "How To Grow A Black Hole" (Windows).

What it does, several times a second:
  1. Captures the game window (works while the window is behind other windows,
     as long as it is not minimised).
  2. OCRs only the small "BEST AE BUY" box. The game only fills it when you
     can afford the item, so anything showing there is bought immediately.
  3. Unlocks the next feed source (left panel "Unlock for N") as soon as it is
     affordable, since a new source is worth more than a single upgrade level.
  4. Finds that exact row in the Upgrades list
     (scrolling the list / switching the Feed Sources / Black Hole tab if needed)
     and clicks its cost button once, in 1x buy mode.
  5. Whenever your Curvature goes up (e.g. after a collapse), opens Curvature
     Research, goes through every section and buys each item whose cost is
     less than or equal to the Curvature you have; anything dearer is skipped.
  6. When the collapse animation shows a skip prompt, holds the left mouse
     button to skip it. (The game collapses by itself; --collapse also makes
     the bot hold the Collapse button.)

It only reads pixels and sends mouse messages to the game window. It never
touches the game's files or memory. "LEVEL ALL" is never clicked.

Hotkeys (work from any window):  F8 = pause / resume,  F10 = quit.
Also: a file named STOP in this folder makes it quit; when started with run_bot.bat, saving a new
version of this script makes the running bot restart itself with it. Log: bot.log

Run it from VS Code (F5, see README.md) or from a terminal:
    python blackhole_bot.py                # run it (background clicks)
    python blackhole_bot.py --foreground   # if background clicks are ignored
    python blackhole_bot.py --debug        # also saves annotated captures to ./debug
    python blackhole_bot.py --no-unlock    # never unlock feed sources
    python blackhole_bot.py --no-research  # never spend Curvature
"""
import argparse
import ctypes
import os
import re
import sys
import time
from ctypes import wintypes
from dataclasses import dataclass

import numpy as np
from PIL import Image, ImageDraw, ImageGrab

import win32api
import win32con
import win32gui
import win32ui
from rapidocr_onnxruntime import RapidOCR

# Coordinates must be real pixels, not DPI-scaled ones.
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass

EXE_KEYWORD = "grow a black hole"
PANEL_X0 = 0.76        # right-hand Upgrades panel starts at this fraction of the width
TOP_BAR = (0.40, 0.00, 0.86, 0.14)   # region holding "ACCRETION ENERGY" and "CURVATURE" (fractions)
SCROLL_SETTLE = 0.3   # seconds to wait for the list's smooth scroll to finish
MAX_SCROLL_STEPS = 12  # per tab, per sweep

# --------------------------------------------------------------------------- #
# Number parsing  ("8.53K", "2.05K", "166", "3.4e5", "1.2M")
# --------------------------------------------------------------------------- #
SUFFIXES = {"": 1, "K": 1e3, "M": 1e6, "B": 1e9, "T": 1e12, "QA": 1e15, "QI": 1e18,
            "SX": 1e21, "SP": 1e24, "OC": 1e27, "NO": 1e30, "DC": 1e33}
_NUM = r"(\d+(?:\.\d+)?)(?:[eE]\+?(\d+))?\s*(K|M|B|T|QA|QI|SX|SP|OC|NO|DC)?"
NUM_RE = re.compile(_NUM, re.IGNORECASE)


def strict_amount(text):
    """Parse a box whose whole text is one amount (an icon glyph in front is ignored)."""
    if not text:
        return None
    t = text.replace(",", "").strip()
    t = re.sub(r"^[^\d]+", "", t)  # drop lightning icon / junk prefix
    m = NUM_RE.fullmatch(t)
    if not m:
        return None
    val = float(m.group(1))
    if m.group(2):
        val *= 10 ** int(m.group(2))
    return val * SUFFIXES[(m.group(3) or "").upper()]


def norm(text):
    return re.sub(r"[^a-z]", "", (text or "").lower())


HERE = os.path.dirname(os.path.abspath(__file__))
LOG_FILE = os.path.join(HERE, "bot.log")
STOP_FILE = os.path.join(HERE, "STOP")
SCRIPT_MTIME = os.path.getmtime(os.path.abspath(__file__))
AUTO_RESTART = os.environ.get("BLACKHOLE_BOT_AUTORESTART") == "1"   # set by run_bot.bat


def log(msg):
    line = time.strftime("[%H:%M:%S] ") + msg
    print(line, flush=True)
    try:
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass


STATE_FILE = os.path.join(HERE, "state.json")


def load_state():
    try:
        import json
        with open(STATE_FILE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_state(**values):
    try:
        import json
        state = load_state()
        state.update(values)
        with open(STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(state, f)
    except OSError:
        pass


def check_control():
    """STOP file -> quit; script file changed on disk -> restart with the new version (run_bot.bat only)."""
    global SCRIPT_MTIME
    if os.path.exists(STOP_FILE):
        try:
            os.remove(STOP_FILE)
        except OSError:
            pass
        log("STOP file found, quitting.")
        sys.exit(0)
    try:
        mtime = os.path.getmtime(os.path.abspath(__file__))
    except OSError:
        return
    if mtime == SCRIPT_MTIME:
        return
    if AUTO_RESTART:
        log("Script was updated, restarting with the new version...")
        time.sleep(1.0)   # let the file finish writing
        sys.exit(3)       # run_bot.bat sees exit code 3 and starts the new version
    SCRIPT_MTIME = mtime
    log("Script was updated on disk: restart the bot to use the new version.")


# --------------------------------------------------------------------------- #
# OCR
# --------------------------------------------------------------------------- #
@dataclass
class Box:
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


class Reader:
    def __init__(self):
        self.ocr = RapidOCR()

    def read(self, img, offset=(0, 0)):
        """OCR a PIL image; returned boxes are in the coordinates of the full window."""
        scale = 2 if img.width < 600 else 1   # upscale small text for accuracy
        if scale != 1:
            img = img.resize((img.width * scale, img.height * scale), Image.LANCZOS)
        arr = np.asarray(img.convert("RGB"))
        # The game's labels are faint, so accept lower-confidence detections than the default 0.5.
        result, _ = self.ocr(arr, text_score=0.3, box_thresh=0.3)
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
        rec = getattr(self.ocr, "text_recognizer", None)
        if rec is not None:
            try:
                res, _ = rec([np.ascontiguousarray(np.asarray(img)[:, :, ::-1])])
                if res:
                    return str(res[0][0]).strip()
            except Exception:
                pass
        return " ".join(b.text for b in self.read(img))


# --------------------------------------------------------------------------- #
# Game window: capture + input
# --------------------------------------------------------------------------- #
def exe_path(hwnd):
    pid = wintypes.DWORD()
    ctypes.windll.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    h = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid.value)  # QUERY_LIMITED_INFORMATION
    if not h:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(1024)
        if ctypes.windll.kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            return buf.value.lower()
        return ""
    finally:
        ctypes.windll.kernel32.CloseHandle(h)


class GameWindow:
    def __init__(self, background=True):
        self.hwnd = self._find()
        self.background = background
        self.target = self._input_target() if background else self.hwnd
        self.wheel_target = None   # None = top-level window
        w, h = self.client_size()
        log(f"Found game window ({w}x{h}), input mode: {'background' if background else 'foreground'}, "
            f"input target class: {win32gui.GetClassName(self.target)}, main class: {win32gui.GetClassName(self.hwnd)}")

    @staticmethod
    def _find():
        found = []

        def cb(h, _):
            if win32gui.IsWindowVisible(h) and EXE_KEYWORD in os.path.basename(exe_path(h)):
                l, t, r, b = win32gui.GetClientRect(h)
                found.append(((r - l) * (b - t), h))
            return True

        win32gui.EnumWindows(cb, None)
        if not found:
            sys.exit("Game window not found. Start How To Grow A Black Hole first.")
        return max(found)[1]   # biggest window of the game process

    def _input_target(self):
        """Chromium/Electron games take mouse input on an inner render window."""
        kids = []

        def cb(h, _):
            if win32gui.GetClassName(h) == "Chrome_RenderWidgetHostHWND":
                kids.append(h)
            return True

        try:
            win32gui.EnumChildWindows(self.hwnd, cb, None)
        except Exception:
            pass
        return kids[0] if kids else self.hwnd

    def client_size(self):
        l, t, r, b = win32gui.GetClientRect(self.hwnd)
        return r - l, b - t

    def capture(self):
        if win32gui.IsIconic(self.hwnd):
            return None   # minimised: the game is not drawing anything
        w, h = self.client_size()
        if w < 200 or h < 200:
            return None
        hwnd_dc = win32gui.GetDC(self.hwnd)
        src = win32ui.CreateDCFromHandle(hwnd_dc)
        mem = src.CreateCompatibleDC()
        bmp = win32ui.CreateBitmap()
        bmp.CreateCompatibleBitmap(src, w, h)
        mem.SelectObject(bmp)
        ok = ctypes.windll.user32.PrintWindow(self.hwnd, mem.GetSafeHdc(), 3)  # CLIENTONLY|RENDERFULLCONTENT
        info = bmp.GetInfo()
        img = Image.frombuffer("RGB", (info["bmWidth"], info["bmHeight"]),
                               bmp.GetBitmapBits(True), "raw", "BGRX", 0, 1)
        win32gui.DeleteObject(bmp.GetHandle())
        mem.DeleteDC()
        src.DeleteDC()
        win32gui.ReleaseDC(self.hwnd, hwnd_dc)
        if not ok or np.asarray(img).mean() < 1.0:
            # Some renderers return a black frame; fall back to the screen (window must be visible).
            x, y = win32gui.ClientToScreen(self.hwnd, (0, 0))
            img = ImageGrab.grab(bbox=(x, y, x + w, y + h), all_screens=True)
        return img

    def _points(self, x, y):
        sx, sy = win32gui.ClientToScreen(self.hwnd, (int(x), int(y)))
        tx, ty = win32gui.ScreenToClient(self.target, (sx, sy))
        return sx, sy, tx, ty

    def click(self, x, y):
        sx, sy, tx, ty = self._points(x, y)
        if self.background:
            lp = win32api.MAKELONG(tx & 0xFFFF, ty & 0xFFFF)
            win32gui.PostMessage(self.target, win32con.WM_MOUSEMOVE, 0, lp)
            time.sleep(0.03)
            win32gui.PostMessage(self.target, win32con.WM_LBUTTONDOWN, win32con.MK_LBUTTON, lp)
            time.sleep(0.04)
            win32gui.PostMessage(self.target, win32con.WM_LBUTTONUP, 0, lp)
        else:
            old = win32api.GetCursorPos()
            win32api.SetCursorPos((sx, sy))
            time.sleep(0.03)
            win32api.mouse_event(win32con.MOUSEEVENTF_LEFTDOWN, 0, 0)
            time.sleep(0.04)
            win32api.mouse_event(win32con.MOUSEEVENTF_LEFTUP, 0, 0)
            time.sleep(0.03)
            win32api.SetCursorPos(old)

    def mouse_down(self, x, y):
        sx, sy, tx, ty = self._points(x, y)
        if self.background:
            lp = win32api.MAKELONG(tx & 0xFFFF, ty & 0xFFFF)
            win32gui.PostMessage(self.target, win32con.WM_MOUSEMOVE, 0, lp)
            time.sleep(0.03)
            win32gui.PostMessage(self.target, win32con.WM_LBUTTONDOWN, win32con.MK_LBUTTON, lp)
        else:
            self._saved_cursor = win32api.GetCursorPos()
            win32api.SetCursorPos((sx, sy))
            time.sleep(0.03)
            win32api.mouse_event(win32con.MOUSEEVENTF_LEFTDOWN, 0, 0)

    def mouse_up(self, x, y):
        sx, sy, tx, ty = self._points(x, y)
        if self.background:
            lp = win32api.MAKELONG(tx & 0xFFFF, ty & 0xFFFF)
            win32gui.PostMessage(self.target, win32con.WM_LBUTTONUP, 0, lp)
        else:
            win32api.mouse_event(win32con.MOUSEEVENTF_LEFTUP, 0, 0)
            time.sleep(0.03)
            win32api.SetCursorPos(getattr(self, "_saved_cursor", (sx, sy)))

    def scroll(self, x, y, notches):
        """notches > 0 scrolls down, < 0 scrolls up."""
        sx, sy, tx, ty = self._points(x, y)
        step = -120 if notches > 0 else 120
        if self.background:
            win32gui.PostMessage(self.target, win32con.WM_MOUSEMOVE, 0,
                                 win32api.MAKELONG(tx & 0xFFFF, ty & 0xFFFF))
            wheel_to = self.wheel_target or self.hwnd
            for _ in range(abs(notches)):
                wp = (step & 0xFFFF) << 16
                lp = win32api.MAKELONG(sx & 0xFFFF, sy & 0xFFFF)
                win32gui.PostMessage(wheel_to, win32con.WM_MOUSEWHEEL, wp, lp)
                time.sleep(0.05)
        else:
            old = win32api.GetCursorPos()
            win32api.SetCursorPos((sx, sy))
            for _ in range(abs(notches)):
                win32api.mouse_event(win32con.MOUSEEVENTF_WHEEL, 0, 0, step, 0)
                time.sleep(0.02)
            win32api.SetCursorPos(old)


# --------------------------------------------------------------------------- #
# Reading the UI
# --------------------------------------------------------------------------- #
@dataclass
class Recommendation:
    source: str
    stat: str
    cost: float

    def __str__(self):
        return f"{self.source} / {self.stat} ({self.cost:,.0f} AE)"


@dataclass
class Panel:
    boxes: list
    list_top: float
    list_bottom: float
    list_left: float
    panel_x0: float
    width: float
    img: object = None


def read_panel(reader, img):
    W, H = img.size
    x0 = int(W * PANEL_X0)
    boxes = reader.read(img.crop((x0, 0, W, H)), offset=(x0, 0))
    # list sits between the "1x 3x 5x MAX" row and "RUN MODIFIERS"
    mx = [b for b in boxes if norm(b.text) == "max"]
    rm = [b for b in boxes if norm(b.text).startswith("runmod")]
    top = max(b.y1 for b in mx) + 4 if mx else H * 0.34
    bottom = min(b.y0 for b in rm) - 4 if rm else H * 0.79
    return Panel(boxes, top, bottom, x0, x0, W - x0, img)


def read_top_bar(reader, img):
    """Return (accretion_energy, curvature) from the resource bar; either may be None."""
    W, H = img.size
    l, t, r, b = TOP_BAR
    region = (int(W * l), int(H * t), int(W * r), int(H * b))
    boxes = reader.read(img.crop(region), offset=region[:2])

    s = W / 1389.0

    def value_under(key):
        anchor = next((b for b in boxes if key in norm(b.text)), None)
        if not anchor:
            return None
        # value sits just under the label, after a small icon
        crop = img.crop((int(anchor.x0 + 15 * s), int(anchor.y1 + 2 * s),
                         int(anchor.x0 + 105 * s), int(anchor.y1 + 26 * s)))
        text = reader.read_value(crop)
        text = re.sub(r"^[oO](?=$|[.\dKMB])", "0", text.replace(" ", ""))
        val = strict_amount(text)
        if val is None:   # fall back to whatever the detector found there
            vals = [b for b in boxes if b.y0 > anchor.y0 + 3 and b.y0 < anchor.y1 + H * 0.05
                    and anchor.x0 - 40 < b.x0 < anchor.x0 + 60 * s
                    and "/s" not in b.text and strict_amount(b.text) is not None]
            val = strict_amount(min(vals, key=lambda b: b.x0).text) if vals else None
        return val

    return value_under("accretion"), value_under("curvature")


def read_ae(reader, img):
    return read_top_bar(reader, img)[0]


BEST_BUY_Y0 = 0.72   # the Best AE Buy box lives in the bottom part of the right panel


def read_best_buy_fast(reader, img):
    """OCR only the small bottom-right area that holds the Best AE Buy box."""
    W, H = img.size
    region = (int(W * PANEL_X0), int(H * BEST_BUY_Y0), W, H)
    boxes = reader.read(img.crop(region), offset=region[:2])
    return read_best_buy(boxes, H, region[0], W - region[0])


def read_best_buy(boxes, H, panel_x0, width):
    research = next((b for b in boxes if norm(b.text) == "research"), None)
    anchor = next((b for b in boxes if "bestae" in norm(b.text)), None) or research
    if not anchor:
        return None
    right_limit = research.x0 - 5 if research else panel_x0 + width * 0.5
    below = sorted((b for b in boxes
                    if b.y0 > anchor.y1 - 2 and b.y0 < anchor.y1 + H * 0.12 and b.x0 < right_limit),
                   key=lambda b: b.y0)
    words = [b.text for b in below if re.search(r"[A-Za-z]{2,}", b.text) and strict_amount(b.text) is None
             and not re.search(r"\bready\b|^open$", b.text, re.IGNORECASE)]
    costs = [strict_amount(b.text) for b in below if strict_amount(b.text) is not None]
    if len(words) < 2 or not costs:
        return None
    return Recommendation(words[0], words[1], costs[0])


GROUP_MARKERS = ("levelall", "particulate", "feedstock", "blackholeupgrades", "orbitaldebris")
FEED_ORDER = ["dust", "sand", "gravel", "pebbles", "metalslugs", "scrapbundles", "cargocapsules",
              "meteoroids", "smallasteroids", "metallicasteroids", "carbonaceousasteroids"]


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


def locate_row(panel, rec):
    """Returns ('found', (x, y)), ('down', None) when the row is below the visible part, or ('missing', None).

    Feed-source picks read "<source> / <stat>" (e.g. Gravel / Rate); Black Hole picks read
    "<upgrade> / <group>" (e.g. Capture Radius / Accretion), so both orders are tried.
    """
    inside = [b for b in panel.boxes if panel.list_top <= b.cy <= panel.list_bottom]
    # 1) The game marks the recommended row with a gold bar: trust that over OCR'd names.
    gold = find_gold_rows(panel.img, label_column_x(panel), panel.list_top, panel.list_bottom)
    if len(gold) == 1:
        status, pos = _cost_on_row(panel, inside, gold[0], 30.0 * panel.width / 334.0)
        if status == "found":
            return status, pos
    # 2) Otherwise match the names exactly.
    labels = merged_labels(inside)
    fallback = "missing"
    for group_name, row_name in ((rec.source, rec.stat), (rec.stat, rec.source)):
        for head in (b for b in labels if norm(b.text) == norm(group_name)):
            nexts = sorted(b.cy for b in inside
                           if any(m in norm(b.text) for m in GROUP_MARKERS) and b.cy > head.cy + 8)
            limit = nexts[0] if nexts else panel.list_bottom
            rows = [b for b in labels if head.cy + 4 < b.cy < limit and norm(b.text) == norm(row_name)]
            if rows:
                status, pos = _cost_on_row(panel, inside, rows[0].cy, rows[0].y1 - rows[0].y0)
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
                    status, pos = _cost_on_row(panel, inside, rows[-1].cy, rows[-1].y1 - rows[-1].y0)
                    if status == "found":
                        return status, pos
                else:
                    return "up", None
    return fallback, None


def _cost_on_row(panel, inside, row_cy, row_h=10.0):
    """Cost button on a row. Its price sits slightly above the row centre with the 'Lv 2' line under it,
    so take the topmost number in the row band."""
    tol = max(14.0, row_h * 1.4)
    right_side = panel.panel_x0 + panel.width * 0.70
    costs = [b for b in inside if b.x0 > right_side and abs(b.cy - row_cy) < tol
             and "/" not in b.text and strict_amount(b.text) is not None and "levelall" not in norm(b.text)]
    if not costs:
        return "down", None   # cost cut off at the bottom edge
    cost = min(costs, key=lambda b: b.cy)
    return "found", (cost.cx, cost.cy)


def find_gold_rows(img, label_x, top, bottom):
    """Y centres of the game's gold 'recommended' bar(s) in the upgrade list.

    The bar is a narrow vertical stripe just left of the row labels. Flying light streaks are
    horizontal, so rows where the gold is wide are ignored."""
    if img is None or label_x is None:
        return []
    W, H = img.size
    s = W / 1389.0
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


def label_column_x(panel):
    xs = [b.x0 for b in panel.boxes
          if panel.list_top <= b.cy <= panel.list_bottom and re.search(r"[A-Za-z]{3,}", b.text)
          and b.x0 < panel.panel_x0 + panel.width * 0.4]
    return min(xs) if xs else None


LEFT_PANEL_X1 = 0.23   # left "Feed Sources" panel ends here (fraction of width)


def read_unlock(reader, img):
    """Find a visible 'Unlock for N' button in the left Feed Sources panel -> (cost, (x, y), boxes)."""
    W, H = img.size
    region = (0, int(H * 0.12), int(W * LEFT_PANEL_X1), int(H * 0.97))
    boxes = reader.read(img.crop(region), offset=region[:2])
    for b in boxes:
        m = re.search(r"unlock\s*for\s*(.+)$", b.text, re.IGNORECASE)
        if m:
            cost = strict_amount(m.group(1))
            if cost is not None:
                return cost, (b.cx, b.cy), boxes
    return None, None, boxes


def signature(panel):
    """Text + rough position of solid labels in the list (ignores junk OCR'd from light streaks)."""
    parts = []
    for b in panel.boxes:
        if panel.list_top <= b.cy <= panel.list_bottom and len(norm(b.text)) >= 4:
            parts.append(f"{norm(b.text)}@{int(b.cy // 8)}")
    return "|".join(sorted(parts))


def find_box(panel, pattern, above_list=True):
    rx = re.compile(pattern, re.IGNORECASE)
    for b in panel.boxes:
        if rx.fullmatch(b.text.strip()) and (not above_list or b.cy < panel.list_top):
            return b
    return None


def save_debug(img, panel, rec, target, tag):
    os.makedirs(os.path.join(HERE, "debug"), exist_ok=True)
    im = img.copy()
    d = ImageDraw.Draw(im)
    for b in panel.boxes:
        d.rectangle((b.x0, b.y0, b.x1, b.y1), outline=(0, 255, 0))
    d.line((panel.list_left, panel.list_top, im.width, panel.list_top), fill=(0, 128, 255), width=2)
    d.line((panel.list_left, panel.list_bottom, im.width, panel.list_bottom), fill=(0, 128, 255), width=2)
    if target:
        x, y = target
        d.ellipse((x - 10, y - 10, x + 10, y + 10), outline=(255, 0, 0), width=3)
    d.text((10, 10), f"{tag}: {rec}", fill=(255, 255, 0))
    im.save(os.path.join(HERE, "debug", time.strftime("%H%M%S_") + tag + ".png"))


# --------------------------------------------------------------------------- #
# Bot
# --------------------------------------------------------------------------- #
COLLAPSE_BUTTON = re.compile(r"^(collapse(now)?|initiatecollapse|triggercollapse|manualcollapse|"
                             r"collapseblackhole|collapsec|collapsespace)$")


def read_center(reader, img, scale=0.5):
    """OCR the middle of the screen (between the two side panels), at reduced resolution for speed."""
    W, H = img.size
    region = (int(W * 0.22), int(H * 0.08), int(W * 0.77), int(H * 0.98))
    crop = img.crop(region)
    if scale != 1 and crop.width * scale >= 600:
        crop = crop.resize((int(crop.width * scale), int(crop.height * scale)))
    else:
        scale = 1
    boxes = reader.read(crop)
    return [Box(b.text, b.x0 / scale + region[0], b.y0 / scale + region[1],
                b.x1 / scale + region[0], b.y1 / scale + region[1]) for b in boxes]


# --------------------------------------------------------------------------- #
# Curvature Research
# --------------------------------------------------------------------------- #
RESEARCH_SECTIONS = ["All", "Array Architecture", "Horizon Physics", "Collapse Engineering", "Operations"]
RESEARCH_MAP_X1 = 0.75     # the details panel covers the map to the right of this
RESEARCH_COST_RE = re.compile(r"^[^\d]*(\d+(?:\.\d+)?\s*[KkMm]?)\s*curvature$", re.IGNORECASE)
RESEARCH_BUY_RE = re.compile(r"^(purchase|buy).*?for\s*[^\d]*(\d+(?:\.\d+)?\s*[KkMm]?)", re.IGNORECASE)
TAB_ALIASES = {"all": ("all", "ali", "al1", "aii")}


def read_research_screen(reader, img):
    """OCR the research overlay. Returns dict with header, available, tabs, nodes, buy button."""
    W, H = img.size
    boxes = reader.read(img)
    info = {"open": False, "available": None, "tabs": {}, "nodes": [], "buy": None, "header": None}
    header = next((b for b in boxes if norm(b.text) == "curvatureresearch" and b.cy < H * 0.12), None)
    if not header:
        return info
    info["open"], info["header"] = True, header
    avail = next((b for b in boxes if "availabletospend" in norm(b.text)), None)
    if avail and not re.search(r"\d", avail.text):
        # the number left of the label is often a single digit the detector misses: read it directly
        s = W / 1389.0
        text = reader.read_value(img.crop((int(avail.x0 - 24 * s), int(avail.y0 - 3 * s),
                                           int(avail.x0 - 2 * s), int(avail.y1 + 3 * s))))
        val = strict_amount(re.sub(r"^[oO]$", "0", text.replace(" ", "")))
        if val is not None:
            info["available"] = val
    if avail and info["available"] is None:
        inline = re.match(r"^[^\d]*(\d+(?:\.\d+)?\s*[KkMm]?)\s*available", avail.text, re.IGNORECASE)
        if inline:
            info["available"] = strict_amount(inline.group(1))
        else:
            left = [b for b in boxes if b.x1 <= avail.x0 + 4 and abs(b.cy - avail.cy) < 12
                    and strict_amount(b.text) is not None]
            if left:
                info["available"] = strict_amount(max(left, key=lambda b: b.x1).text)
    for b in boxes:
        if b.cy < H * 0.22:
            for name in RESEARCH_SECTIONS:
                if norm(b.text) in TAB_ALIASES.get(norm(name), (norm(name),)):
                    info["tabs"][name] = b
    for b in boxes:
        if b.cy < H * 0.18 or b.x1 > W * RESEARCH_MAP_X1:
            continue
        m = RESEARCH_COST_RE.match(b.text.strip())
        if m:
            cost = strict_amount(m.group(1))
            # The curvature icon in front of the number is often read as an extra '8'; re-read
            # starting just after the icon. (The details panel re-checks the real price anyway.)
            s = W / 1389.0
            again = reader.read_value(img.crop((int(b.x0 + 13 * s), int(b.y0 - 2 * s),
                                                int(b.x1 + 2 * s), int(b.y1 + 2 * s))))
            m2 = re.match(r"^[^\d]*(\d+(?:\.\d+)?\s*[KkMm]?)", again.replace(" ", ""))
            if m2 and strict_amount(m2.group(1)) is not None:
                cost = strict_amount(m2.group(1))
            info["nodes"].append((cost, b))
    info["ready"] = any(b.x0 > W * RESEARCH_MAP_X1 and norm(b.text) == "ready" and b.cy < H * 0.3 for b in boxes)
    info["need"] = any(b.x0 > W * RESEARCH_MAP_X1 and norm(b.text).startswith("need") and b.cy < H * 0.3
                       for b in boxes)
    for b in boxes:
        if b.x0 > W * RESEARCH_MAP_X1 and re.match(r"^(buy|purchase)", norm(b.text)):
            # The button only says Buy/Purchase when you can afford it ("N short" otherwise).
            price = None
            m = RESEARCH_BUY_RE.match(b.text.strip())
            if m:
                price = strict_amount(m.group(2))
            else:   # price may be split into its own box, or missed: read the whole button line
                s = W / 1389.0
                line = reader.read_value(img.crop((int(b.x0), int(b.y0 - 3 * s),
                                                   int(min(W, b.x1 + 80 * s)), int(b.y1 + 3 * s))))
                m = RESEARCH_BUY_RE.match(line.strip())
                if m:
                    price = strict_amount(m.group(2))
            info["buy"] = (price, b)
            break
    return info


class Bot:
    def __init__(self, args):
        self.args = args
        self.win = GameWindow(background=not args.foreground)
        self.reader = Reader()
        self.tab_order = ["feed sources", "black hole"]
        self.bought = 0
        self.last_left_scroll = 0.0
        self.left_sig = None
        self.last_unlock_check = 0.0
        self.research_leftover = load_state().get("research_leftover", -1.0)   # Curvature left after last visit
        self.last_research = 0.0
        self.last_frame = (None, None)   # (img, panel) of the last list read
        self.layout = None               # (label_x, list_top, list_bottom, cost_x) learned from the first OCR
        self.last_control = 0.0
        self.seen_collapse_text = set()
        self.collapse_fails = 0
        self.collapse_backoff_until = 0.0
        self.quick_buys = 0
        self.last_quick_log = 0.0
        self.no_rec_since = None
        self.last_prompt_check = 0.0
        self.search_aborted = False

    def snapshot(self):
        img = self.win.capture()
        if img is None:
            return None, None
        panel = read_panel(self.reader, img)
        self.last_frame = (img, panel)
        return img, panel

    def ensure_1x(self, panel):
        b = find_box(panel, r"1\s*[x×X]")
        if b:
            self.win.click(b.cx, b.cy)
            time.sleep(0.15)

    def click_tab(self, panel, name):
        b = next((b for b in panel.boxes if norm(b.text) == norm(name) and b.cy < panel.list_top), None)
        if b:
            self.win.click(b.cx, b.cy)
            time.sleep(SCROLL_SETTLE)
            return True
        return False

    def scroll_to_top(self, panel):
        """Scroll up in small steps until the list stops moving (one big burst gets dropped)."""
        mid_x = panel.list_left + panel.width / 2
        mid_y = (panel.list_top + panel.list_bottom) / 2
        last = signature(panel)
        for i in range(15):
            self.win.scroll(mid_x, mid_y, -8)
            time.sleep(SCROLL_SETTLE)
            img, panel = self.snapshot()
            if panel is None:
                return None
            sig = signature(panel)
            if sig == last:
                return panel
            last = sig
        return panel

    def sweep(self, rec, panel):
        """Scroll the current tab from the top down looking for the row."""
        mid_x = panel.list_left + panel.width / 2
        mid_y = (panel.list_top + panel.list_bottom) / 2
        top_panel = self.scroll_to_top(panel)
        if top_panel is not None:
            status, pos = locate_row(top_panel, rec)
            if status == "found":
                return pos
            if top_panel.img is not None:
                self.dump_sweep("top", top_panel.img, top_panel)
        last = None
        for step in range(MAX_SCROLL_STEPS):
            img, panel = self.snapshot()
            if panel is None:
                return None
            status, pos = locate_row(panel, rec)
            if status == "found":
                return pos
            if self.pick_changed(panel, rec):
                self.search_aborted = True
                return None
            self.dump_sweep(step, img, panel)
            sig = signature(panel)
            if sig == last:
                log(f"Sweep: list did not move after scrolling ({len(sig)} chars of text)")
                return None         # reached the bottom (or scrolling is not getting through)
            if last is not None:
                log("Sweep: list moved")
            last = sig
            if status == "up":
                self.win.scroll(mid_x, mid_y, -1)
                time.sleep(SCROLL_SETTLE)
                img, panel = self.snapshot()
                if panel is not None:
                    status, pos = locate_row(panel, rec)
                    if status == "found":
                        return pos
            self.win.scroll(mid_x, mid_y, 1 if status in ("down", "up") else 2)
            time.sleep(SCROLL_SETTLE)
        return None

    def pick_changed(self, panel, rec):
        """The game's own AUTO-BUY may buy the pick while we search: stop when the box changes."""
        if panel is None or panel.img is None:
            return False
        W, H = panel.img.size
        cur = read_best_buy(panel.boxes, H, panel.panel_x0, panel.width)
        if cur is None:
            return True
        return (norm(cur.source), norm(cur.stat)) != (norm(rec.source), norm(rec.stat))

    def dump_sweep(self, step, img, panel):
        """Keep the frames of the latest failed search step (right panel only) for troubleshooting."""
        try:
            d = os.path.join(HERE, "debug")
            os.makedirs(d, exist_ok=True)
            img.crop((int(panel.panel_x0), 0, img.width, img.height)).save(os.path.join(d, f"sweep_{step}.png"))
            lx = label_column_x(panel)
            gold = find_gold_rows(img, lx, panel.list_top, panel.list_bottom)
            with open(os.path.join(d, f"sweep_{step}.txt"), "w", encoding="utf-8") as f:
                f.write(f"list {panel.list_top:.0f}-{panel.list_bottom:.0f} label_x {lx} gold {gold}\n")
                for b in sorted(panel.boxes, key=lambda b: b.cy):
                    f.write(f"{b.text!r} x0={b.x0:.0f} cy={b.cy:.0f}\n")
        except Exception:
            pass

    def find_target(self, rec, panel):
        """Return click position of the recommended row, scrolling / switching tabs only if needed."""
        status, pos = locate_row(panel, rec)
        if status == "found":
            return pos                       # fast path: already on screen, no extra capture
        if status == "down":                 # its group is visible, row is just below
            self.win.scroll(panel.list_left + panel.width / 2,
                            (panel.list_top + panel.list_bottom) / 2, 1)
            time.sleep(SCROLL_SETTLE)
            img, panel = self.snapshot()
            if panel is None:
                return None
            status, pos = locate_row(panel, rec)
            if status == "found":
                return pos
        # Feed-source picks are always Mass / Rate / Yield; everything else lives on the Black Hole tab.
        if norm(rec.stat) in ("mass", "rate", "yield") or norm(rec.source) in ("mass", "rate", "yield"):
            self.tab_order = ["feed sources", "black hole"]
        else:
            self.tab_order = ["black hole", "feed sources"]
        self.search_aborted = False
        cur = panel
        for tab in self.tab_order:
            if self.search_aborted:
                return None
            if cur is None:
                img, cur = self.snapshot()
            if cur is None or not self.click_tab(cur, tab):
                cur = None
                continue
            cur = None
            img, panel = self.snapshot()
            if panel is None:
                return None
            status, pos = locate_row(panel, rec)
            if status != "found":
                pos = self.sweep(rec, panel)
            if pos:
                return pos
        return None

    def buy(self, rec, panel):
        pos = self.find_target(rec, panel)
        if not pos and self.search_aborted:
            return False   # the pick changed while searching (e.g. the game's AUTO-BUY got it)
        if not pos:
            log(f"Could not find {rec} in the upgrade list")
            img, p2 = self.snapshot()
            if img is not None:   # keep a picture of the failure for troubleshooting
                os.makedirs(os.path.join(HERE, "debug"), exist_ok=True)
                small = img.resize((img.width // 2, img.height // 2))
                small.save(os.path.join(HERE, "debug", "not_found_%d.png" % (int(time.time()) % 5)))
            return False
        img, cur = self.last_frame
        if cur is not None:
            lx = label_column_x(cur)
            if lx is not None:   # remember the list geometry for the pixel-only fast path
                self.layout = (lx, cur.list_top, cur.list_bottom, pos[0])
        if self.args.debug:
            img, p2 = self.snapshot()
            if p2:
                save_debug(img, p2, rec, pos, "buy")
        self.win.click(*pos)
        self.bought += 1
        log(f"Bought {rec}  (#{self.bought})")
        return True

    def research_snapshot(self):
        img = self.win.capture()
        if img is None:
            return None, {"open": False}
        return img, read_research_screen(self.reader, img)

    def do_research(self, curv_seen=0.0):
        """Open Curvature Research and buy every item whose cost <= Curvature available."""
        img, panel = self.snapshot()
        if panel is None:
            return
        opener = next((b for b in panel.boxes if norm(b.text) == "curvatureresearch"), None) \
            or next((b for b in panel.boxes if norm(b.text) == "open" and b.cy > img.height * 0.8), None)
        if not opener:
            log("Research: could not find the Curvature Research button")
            self.research_leftover = curv_seen
            return
        self.win.click(opener.cx, opener.cy)
        time.sleep(1.5)
        img, info = self.research_snapshot()
        if not info["open"]:
            log("Research: screen did not open")
            self.research_leftover = curv_seen   # don't retry until Curvature changes
            return
        spent_any = False
        try:
            available = info["available"] if info["available"] is not None else curv_seen
            log(f"Research: {available:g} Curvature available")
            for section in RESEARCH_SECTIONS:
                if available is not None and available <= 0:
                    break
                tried = set()
                for _ in range(10):     # keep buying in this section while something fits
                    img, info = self.research_snapshot()
                    tab = info["tabs"].get(section)
                    if not tab:
                        break
                    self.win.click(tab.cx, tab.cy)
                    time.sleep(1.6)     # map pans/zooms to the section
                    img, info = self.research_snapshot()
                    if info.get("available") is not None:
                        available = info["available"]
                    fits = sorted(((c, b) for c, b in info["nodes"]
                                   if c is not None and c <= available
                                   and (round(b.cx / 20), round(b.cy / 20)) not in tried),
                                  key=lambda t: t[0])
                    if not fits:
                        break
                    cost, node = fits[0]
                    tried.add((round(node.cx / 20), round(node.cy / 20)))
                    self.win.click(node.cx, node.cy)
                    time.sleep(1.4)     # details panel opens, map recentres
                    img, info = self.research_snapshot()
                    # Long descriptions push the button below the bottom edge: scroll the details panel.
                    for _ in range(4):
                        if info.get("buy") or info.get("need") or img is None:
                            break
                        self.win.scroll(img.width * 0.87, img.height * 0.65, 6)
                        time.sleep(0.6)
                        img, info = self.research_snapshot()
                    if not info.get("buy"):
                        log(f"Research: no buy button on a {cost:g}-Curvature item"
                            f"{' (needs more Curvature)' if info.get('need') else ''}, trying the next one")
                        if img is not None:
                            os.makedirs(os.path.join(HERE, "debug"), exist_ok=True)
                            img.resize((img.width // 2, img.height // 2)).save(
                                os.path.join(HERE, "debug", "research_no_button.png"))
                        continue
                    price, btn = info["buy"]
                    if price is not None and price > available:
                        log(f"Research: item costs {price:g}, only {available:g} available, skipping it")
                        continue
                    self.win.click(btn.cx, btn.cy)
                    paid = price if price is not None else cost
                    available -= paid
                    spent_any = True
                    log(f"Research: bought an item for {paid:g} Curvature ({available:g} left)")
                    time.sleep(1.0)
        finally:
            self.close_research()
        self.research_leftover = available if available is not None else curv_seen
        save_state(research_leftover=self.research_leftover)
        if not spent_any:
            log("Research: nothing affordable right now")

    def close_research(self):
        for _ in range(3):
            img, info = self.research_snapshot()
            if not info.get("open"):
                return
            W = img.width
            self.win.click(W - 34 * W / 1389.0, info["header"].cy + 2)   # the X in the top-right corner
            time.sleep(1.0)
        log("Research: could not close the research screen")

    def try_collapse(self, img):
        """Click the Collapse button as soon as it appears, then hold the mouse to skip the animation."""
        boxes = read_center(self.reader, img)
        btn = next((b for b in boxes if COLLAPSE_BUTTON.match(norm(b.text))), None)
        if not btn:
            # Log any other 'collapse' wording once, so the button text can be confirmed.
            for b in boxes:
                t = norm(b.text)
                if "collapse" in t and t not in self.seen_collapse_text:
                    self.seen_collapse_text.add(t)
                    log(f"Saw text mentioning collapse (not clicked): '{b.text}'")
                    d = os.path.join(HERE, "debug")
                    os.makedirs(d, exist_ok=True)
                    img.resize((img.width // 2, img.height // 2)).save(os.path.join(d, f"collapse_text_{len(self.seen_collapse_text)}.png"))
            return False
        d = os.path.join(HERE, "debug")
        os.makedirs(d, exist_ok=True)
        img.resize((img.width // 2, img.height // 2)).save(os.path.join(d, "collapse_button.png"))
        if time.time() < self.collapse_backoff_until:
            return False
        # The button reacts to a press-and-hold, not a quick click.
        log(f"Collapsing (holding '{btn.text}')")
        self.win.mouse_down(btn.cx, btn.cy)
        time.sleep(1.2)
        mid = self.win.capture()
        if mid is not None:
            mid.resize((mid.width // 2, mid.height // 2)).save(os.path.join(d, "collapse_holding.png"))
        time.sleep(1.5)
        self.win.mouse_up(btn.cx, btn.cy)
        time.sleep(1.0)
        after = self.win.capture()
        if after is not None:
            after.resize((after.width // 2, after.height // 2)).save(os.path.join(d, "collapse_after.png"))
            still = any(COLLAPSE_BUTTON.match(norm(b.text)) for b in read_center(self.reader, after))
            if still:
                self.collapse_fails += 1
                log(f"Collapse button still there after holding it (try {self.collapse_fails})")
                if self.collapse_fails >= 3:
                    self.collapse_backoff_until = time.time() + 120
                    self.collapse_fails = 0
                    log("Collapse: giving up for 2 minutes")
                return False
        self.collapse_fails = 0
        self.skip_animation()
        self.layout = None   # the list may look different after a collapse
        return True

    def try_skip_prompt(self, img):
        """Collapse screens: hold the mouse on a 'skip' prompt, press CONTINUE on 'Collapse complete'."""
        boxes = read_center(self.reader, img)
        words = [norm(b.text) for b in boxes]
        joined = " ".join(words)
        if any(k in joined for k in ("anywhere", "tocontinue", "continue")) and "skip" not in joined:
            d = os.path.join(HERE, "debug")
            os.makedirs(d, exist_ok=True)
            img.resize((img.width // 2, img.height // 2)).save(os.path.join(d, "continue_prompt.png"))
            W, H = img.size
            # Click the CONTINUE button itself (the middle of the window is the dialog body).
            btn = next((b for b in boxes if norm(b.text) == "continue"), None) \
                or next((b for b in boxes if "continue" in norm(b.text)), None)
            x, y = (btn.cx, btn.cy) if btn else (W / 2, H / 2)
            log(f"Continue prompt showing: clicking {'CONTINUE' if btn else 'the middle of the screen'}")
            self.win.click(x, y)
            time.sleep(0.8)
            self.layout = None
            return True
        if not any("skip" in w for w in words):
            return False
        d = os.path.join(HERE, "debug")
        os.makedirs(d, exist_ok=True)
        img.resize((img.width // 2, img.height // 2)).save(os.path.join(d, "skip_prompt.png"))
        log("Skip prompt showing: holding left click")
        self.skip_animation()
        self.layout = None
        return True

    def skip_animation(self):
        """Hold the left mouse button in the middle of the window until the skip prompt is gone."""
        W, H = self.win.client_size()
        x, y = W / 2, H / 2
        for attempt in range(5):
            self.win.mouse_down(x, y)
            time.sleep(3.0)
            self.win.mouse_up(x, y)
            time.sleep(1.0)
            img = self.win.capture()
            if img is None:
                continue
            words = " ".join(norm(b.text) for b in read_center(self.reader, img))
            if "skip" not in words and "hold" not in words:
                log("Collapse animation skipped")
                return
        log("Hold-to-skip prompt still showing after 5 tries")

    def try_unlock(self, img, ae):
        """Unlock the next feed source as soon as it is affordable (new sources beat small upgrades)."""
        cost, pos, boxes = read_unlock(self.reader, img)
        if cost is None:
            # The next locked source may be further down the left list: peek every ~20 s.
            if time.time() - self.last_left_scroll > 20:
                self.last_left_scroll = time.time()
                W, H = img.size
                x, y = W * LEFT_PANEL_X1 / 2, H * 0.6
                sig = "|".join(b.text for b in boxes)
                self.win.scroll(x, y, -30 if sig == self.left_sig else 4)
                self.left_sig = sig
            return False
        if ae is None or ae < cost:
            return False
        self.win.click(*pos)
        log(f"Unlocked next feed source for {cost:,.0f} AE")
        return True

    def scroll_self_test(self, panel):
        """Find a window that accepts wheel scrolling: try the top-level window, then the render window."""
        if not self.win.background:
            return
        mid_x = panel.list_left + panel.width / 2
        mid_y = (panel.list_top + panel.list_bottom) / 2
        for name, target in (("top-level", None), ("render", self.win.target)):
            self.win.wheel_target = target
            before = signature(panel)
            self.win.scroll(mid_x, mid_y, 3)
            time.sleep(SCROLL_SETTLE)
            _, p1 = self.snapshot()
            self.win.scroll(mid_x, mid_y, -3)
            time.sleep(SCROLL_SETTLE)
            _, p2 = self.snapshot()
            down = p1 is not None and signature(p1) != before
            up = p1 is not None and p2 is not None and signature(p2) != signature(p1)
            log(f"Scroll test via {name} window: down={'ok' if down else 'no'} up={'ok' if up else 'no'}")
            if down or up:
                return
            panel = p2 or panel
        self.win.wheel_target = None
        log("Scroll test: list did not move either way (it may be too short to scroll on this tab)")

    def run(self):
        log("Running. F8 = pause/resume, F10 = quit.")
        img, panel = self.snapshot()
        if panel:
            self.ensure_1x(panel)
            self.scroll_self_test(panel)
        paused = False
        last_rec = None
        while True:
            if win32api.GetAsyncKeyState(win32con.VK_F10) & 1:
                log("Quit.")
                return
            if win32api.GetAsyncKeyState(win32con.VK_F8) & 1:
                paused = not paused
                log("Paused." if paused else "Resumed.")
            if time.time() - self.last_control > 2:
                self.last_control = time.time()
                check_control()
            if paused:
                time.sleep(0.1)
                continue

            img = self.win.capture()
            if img is None:
                time.sleep(0.5)   # minimised
                continue

            # Rare things (research, skip prompt, unlocks) are only checked every few seconds.
            if time.time() - self.last_unlock_check > self.args.unlock_every:
                self.last_unlock_check = time.time()
                ae, curv = read_top_bar(self.reader, img)
                # Visit research when Curvature has gone up since the last visit (e.g. after a collapse).
                if not self.args.no_research and curv is not None and curv > 0 and curv > self.research_leftover:
                    self.do_research(curv)
                    continue
                if self.try_skip_prompt(img):
                    continue
                if self.args.collapse and self.try_collapse(img):
                    continue
                if not self.args.no_unlock and self.try_unlock(img, ae):
                    time.sleep(0.1)
                    continue

            # Fastest path: the game marks its Best AE Buy with a gold bar in the list. If it is on
            # screen, click that row's price straight from the pixels: no text reading at all.
            if self.layout:
                lx, top, bottom, cost_x = self.layout
                gold = find_gold_rows(img, lx, top, bottom)
                if len(gold) == 1:
                    y = gold[0] - 6 * img.width / 1389.0
                    self.win.click(cost_x, y)
                    self.bought += 1
                    self.quick_buys += 1
                    if time.time() - self.last_quick_log > 10:
                        log(f"Quick-bought {self.quick_buys} highlighted upgrades (total {self.bought})")
                        self.quick_buys, self.last_quick_log = 0, time.time()
                    time.sleep(self.args.after_buy)
                    continue

            # Highlight not on screen: read the Best AE Buy box to know what to look for.
            rec = read_best_buy_fast(self.reader, img)
            if rec is None:
                # Nothing to buy for a while: maybe a collapse screen is waiting for input.
                if self.no_rec_since is None:
                    self.no_rec_since = time.time()
                elif time.time() - self.no_rec_since > 3 and time.time() - self.last_prompt_check > 3:
                    self.last_prompt_check = time.time()
                    self.try_skip_prompt(img)
                time.sleep(self.args.interval)
                continue
            self.no_rec_since = None
            if str(rec) != str(last_rec):
                log(f"Best AE buy: {rec}")
                last_rec = rec

            panel = read_panel(self.reader, img)
            self.last_frame = (img, panel)
            if self.buy(rec, panel):
                time.sleep(self.args.after_buy)
            else:
                time.sleep(self.args.interval)


def main():
    p = argparse.ArgumentParser(description="Auto-buy the game's Best AE Buy recommendation.")
    p.add_argument("--foreground", action="store_true",
                   help="use real mouse clicks (cursor is restored after each click); game must be visible")
    p.add_argument("--interval", type=float, default=0.1,
                   help="seconds between checks when nothing is showing (default 0.1)")
    p.add_argument("--after-buy", type=float, default=0.08,
                   help="pause after a purchase so the game can refresh its pick (default 0.08)")
    p.add_argument("--unlock-every", type=float, default=5.0,
                   help="seconds between skip-prompt / research / unlock checks (default 5)")
    p.add_argument("--no-unlock", action="store_true", help="do not auto-unlock new feed sources")
    p.add_argument("--no-research", action="store_true", help="do not auto-buy Curvature Research")
    p.add_argument("--collapse", action="store_true",
                   help="also hold the Collapse button (off by default: the game collapses by itself)")
    p.add_argument("--debug", action="store_true", help="save annotated screenshots to ./debug")
    args = p.parse_args()
    log("Bot starting")
    if sys.prefix != sys.base_prefix:
        log(f"Python {sys.version.split()[0]}, virtual environment: {sys.prefix}")
    else:
        log(f"Warning: not running in a virtual environment ({sys.executable}). See README.md.")
    try:
        Bot(args).run()
    except SystemExit:
        raise
    except Exception:
        import traceback
        log("CRASH:\n" + traceback.format_exc())
        raise


if __name__ == "__main__":
    main()
