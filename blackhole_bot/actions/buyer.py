import time
from dataclasses import dataclass

from .. import debug
from ..config import MAX_SCROLL_STEPS, REF_WIDTH, SCROLL_SETTLE
from ..logger import log
from ..screens import find_gold_rows


@dataclass
class ListLayout:
    """Where the upgrade list and its price buttons are, learned from the first successful OCR buy."""
    label_x: float
    top: float
    bottom: float
    cost_x: float


class UpgradeBuyer:
    """Buys the game's Best AE Buy: finds its row in the Upgrades list and clicks the price once (1x mode)."""

    def __init__(self, win, upgrades, save_debug=False):
        self.win = win
        self.upgrades = upgrades
        self.save_debug = save_debug
        self.tab_order = ["feed sources", "black hole"]
        self.bought = 0
        self.last_frame = (None, None)   # (img, panel) of the last list read
        self.layout = None               # ListLayout for the pixel-only fast path
        self.quick_buys = 0
        self.last_quick_log = 0.0
        self.search_aborted = False
        self.last_rec = None

    # -- setup ---------------------------------------------------------------- #
    def prepare(self):
        """Select 1x buy mode and find out which window accepts wheel scrolling."""
        img, panel = self.snapshot()
        if panel:
            self._ensure_1x(panel)
            self._scroll_self_test(panel)

    def forget_layout(self):
        """The list may look different after a collapse: learn it again on the next OCR buy."""
        self.layout = None

    def snapshot(self):
        img = self.win.capture()
        if img is None:
            return None, None
        panel = self.upgrades.read(img)
        self.last_frame = (img, panel)
        return img, panel

    # -- buying --------------------------------------------------------------- #
    def quick_buy(self, img):
        """Fastest path: if the game's gold highlight bar is on screen, click that row's price straight
        from the pixels, with no text reading at all. Returns True if it clicked."""
        if not self.layout:
            return False
        lay = self.layout
        gold = find_gold_rows(img, lay.label_x, lay.top, lay.bottom)
        if len(gold) != 1:
            return False
        y = gold[0] - 6 * img.width / REF_WIDTH
        self.win.click(lay.cost_x, y)
        self.bought += 1
        self.quick_buys += 1
        if time.time() - self.last_quick_log > 10:
            log(f"Quick-bought {self.quick_buys} highlighted upgrades (total {self.bought})")
            self.quick_buys, self.last_quick_log = 0, time.time()
        return True

    def buy(self, rec, img):
        """Find the recommended row (scrolling / switching tabs if needed) and click its price."""
        if str(rec) != str(self.last_rec):
            log(f"Best AE buy: {rec}")
            self.last_rec = rec
        panel = self.upgrades.read(img)
        self.last_frame = (img, panel)
        pos = self._find_target(rec, panel)
        if not pos and self.search_aborted:
            return False   # the pick changed while searching (e.g. the game's AUTO-BUY got it)
        if not pos:
            log(f"Could not find {rec} in the upgrade list")
            img, _ = self.snapshot()
            if img is not None:   # keep a picture of the failure for troubleshooting
                debug.save_half(img, "not_found_%d.png" % (int(time.time()) % 5))
            return False
        _, cur = self.last_frame
        if cur is not None:
            lx = cur.label_column_x()
            if lx is not None:   # remember the list geometry for the pixel-only fast path
                self.layout = ListLayout(lx, cur.list_top, cur.list_bottom, pos[0])
        if self.save_debug:
            img, p2 = self.snapshot()
            if p2:
                debug.save_annotated(img, p2, rec, pos, "buy")
        self.win.click(*pos)
        self.bought += 1
        log(f"Bought {rec}  (#{self.bought})")
        return True

    # -- finding the row ------------------------------------------------------ #
    def _find_target(self, rec, panel):
        """Return click position of the recommended row, scrolling / switching tabs only if needed."""
        status, pos = panel.locate(rec)
        if status == "found":
            return pos                       # fast path: already on screen, no extra capture
        if status == "down":                 # its group is visible, row is just below
            self.win.scroll(*panel.list_middle, 1)
            time.sleep(SCROLL_SETTLE)
            img, panel = self.snapshot()
            if panel is None:
                return None
            status, pos = panel.locate(rec)
            if status == "found":
                return pos
        if rec.is_feed_source:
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
            if cur is None or not self._click_tab(cur, tab):
                cur = None
                continue
            cur = None
            img, panel = self.snapshot()
            if panel is None:
                return None
            status, pos = panel.locate(rec)
            if status != "found":
                pos = self._sweep(rec, panel)
            if pos:
                return pos
        return None

    def _sweep(self, rec, panel):
        """Scroll the current tab from the top down looking for the row."""
        mid_x, mid_y = panel.list_middle
        top_panel = self._scroll_to_top(panel)
        if top_panel is not None:
            status, pos = top_panel.locate(rec)
            if status == "found":
                return pos
            if top_panel.img is not None:
                debug.save_sweep("top", top_panel.img, top_panel)
        last = None
        for step in range(MAX_SCROLL_STEPS):
            img, panel = self.snapshot()
            if panel is None:
                return None
            status, pos = panel.locate(rec)
            if status == "found":
                return pos
            if self._pick_changed(panel, rec):
                self.search_aborted = True
                return None
            debug.save_sweep(step, img, panel)
            sig = panel.signature()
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
                    status, pos = panel.locate(rec)
                    if status == "found":
                        return pos
            self.win.scroll(mid_x, mid_y, 1 if status in ("down", "up") else 2)
            time.sleep(SCROLL_SETTLE)
        return None

    def _scroll_to_top(self, panel):
        """Scroll up in small steps until the list stops moving (one big burst gets dropped)."""
        mid_x, mid_y = panel.list_middle
        last = panel.signature()
        for _ in range(15):
            self.win.scroll(mid_x, mid_y, -8)
            time.sleep(SCROLL_SETTLE)
            img, panel = self.snapshot()
            if panel is None:
                return None
            sig = panel.signature()
            if sig == last:
                return panel
            last = sig
        return panel

    def _pick_changed(self, panel, rec):
        """The game's own AUTO-BUY may buy the pick while we search: stop when the box changes."""
        if panel is None or panel.img is None:
            return False
        cur = panel.best_buy()
        if cur is None:
            return True
        return not cur.same_item(rec)

    def _click_tab(self, panel, name):
        b = panel.find_tab(name)
        if b:
            self.win.click(b.cx, b.cy)
            time.sleep(SCROLL_SETTLE)
            return True
        return False

    def _ensure_1x(self, panel):
        b = panel.find_box(r"1\s*[x×X]")
        if b:
            self.win.click(b.cx, b.cy)
            time.sleep(0.15)

    def _scroll_self_test(self, panel):
        """Find a window that accepts wheel scrolling: try the top-level window, then the render window."""
        if not self.win.background:
            return
        mid_x, mid_y = panel.list_middle
        for name, target in (("top-level", None), ("render", self.win.target)):
            self.win.wheel_target = target
            before = panel.signature()
            self.win.scroll(mid_x, mid_y, 3)
            time.sleep(SCROLL_SETTLE)
            _, p1 = self.snapshot()
            self.win.scroll(mid_x, mid_y, -3)
            time.sleep(SCROLL_SETTLE)
            _, p2 = self.snapshot()
            down = p1 is not None and p1.signature() != before
            up = p1 is not None and p2 is not None and p2.signature() != p1.signature()
            log(f"Scroll test via {name} window: down={'ok' if down else 'no'} up={'ok' if up else 'no'}")
            if down or up:
                return
            panel = p2 or panel
        self.win.wheel_target = None
        log("Scroll test: list did not move either way (it may be too short to scroll on this tab)")
