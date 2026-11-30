import time
from dataclasses import dataclass

import numpy as np

from .. import debug
from .. import layout
from ..config import MAX_SCROLL_STEPS, SCROLL_SETTLE
from ..logger import log
from ..parsing import norm
from ..screens import find_gold_rows

VERIFY_DELAY = 0.3      # longest wait for a clicked row to redraw (it usually starts within ~0.1 s)
BURST_MAX = 5           # most clicks on one row in a burst (kept small: no need to hammer the button)
BURST_RATIO = 1.0       # one click per this many times the item's cost in AE (late in a run AE piles up
                        # faster than one level per pick spends it; clicks it can't afford do nothing)
BURST_GAP = 0.05        # seconds between the clicks of a burst
BLOCK_AFTER = 3         # clicks in a row that buy nothing before the bot pauses on that row
BLOCK_SECONDS = 3.0     # how long it waits before trying that row again (often it just needs more AE)
# Ways to scroll the upgrade list, tried in this order until one moves it. Dragging the scrollbar thumb
# goes any distance in one move and the list doesn't animate; the wheel is often ignored by the game.
SCROLL_METHODS = ("drag", "wheel-top", "wheel-render", "scrollbar")
NOTCH_PX = 87.0         # list pixels one wheel notch scrolls, in reference pixels (first guess; learned while running)
MAX_BURST = 8           # notches sent at once (the game drops bigger bursts)
TAB_SWITCH = 0.1        # seconds for the list to show another tab (measured ~70 ms)


@dataclass
class ListLayout:
    """Where the upgrade list and its price buttons are, learned from the first successful OCR buy."""
    label_x: float
    top: float
    bottom: float
    cost_x: float


class UpgradeBuyer:
    """Buys the game's Best AE Buy: finds its row in the Upgrades list and clicks the price once (1x mode).

    Every click is checked: a purchase only counts when the row's price / level changes. If the game
    won't sell the recommended upgrade, the bot stops clicking it for a while instead of buying something
    else, because it always follows the game's recommendation.
    """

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
        self.scroll_method = SCROLL_METHODS[0]
        self.fail_key, self.fails = None, 0          # row that was clicked without effect, and how often
        self.blocked_key, self.blocked_until = None, 0.0
        self.warned_key = None
        self.places = {}          # (source, stat) -> (tab, list offset) where that row was last found
        self.headings = {}        # label -> (tab, list offset that brings it to the top of the list)
        self.current_tab = None   # tab the bot last clicked (None = unknown)
        self.notch_px = {}        # scroll method -> how far the thumb moves per notch, learned from scrolls
        self.mode_set = False     # 1x buy mode selected (retried if the panel was hidden at startup)
        self.ae = None            # latest AE read from the top bar (set by the bot every few seconds)
        self.cost = None          # cost of the current recommendation
        self.last_levels = 1      # levels bought by the last successful click / burst
        self.hopped = None        # recommendation the bot last jumped to without reading the list
        self.test_failed_at = 0.0  # when a scroll test last found that nothing moves the list

    # -- setup ---------------------------------------------------------------- #
    def prepare(self):
        """Select 1x buy mode and find a way to scroll the list."""
        img, panel = self.snapshot()
        if panel:
            self._ensure_1x(panel)
            self._choose_scroll_method(panel)

    def forget_layout(self):
        """The list may look different after a collapse: learn it again on the next OCR buy."""
        self.layout = None
        self.places.clear()
        self.headings.clear()
        self.notch_px.clear()
        self.mode_set = False     # select 1x again in case the collapse reset it
        # Back to dragging the thumb: a scroll test on the short list at the start of a run can wrongly
        # rule it out. If it really doesn't work, the first scroll that doesn't move switches again.
        self.scroll_method = SCROLL_METHODS[0]

    def snapshot(self):
        img = self.win.capture()
        if img is None:
            return None, None
        panel = self.upgrades.read(img)
        self.last_frame = (img, panel)
        self._note_headings(panel)
        return img, panel

    def _note_headings(self, panel):
        """Remember where every label in this read sits in the scrolled list, so a row in a group the bot
        has seen (e.g. 'Gravel', 'Accretion') can be scrolled to directly. Costs no extra OCR."""
        thumb = panel.thumb() if panel is not None and self.current_tab else None
        if thumb is None:
            return
        now = self._offset(panel, thumb)
        s = layout.scale(panel.img)
        for b in panel.boxes:
            name = norm(b.text)
            if panel.list_top <= b.cy <= panel.list_bottom and len(name) >= 4 and name.isalpha() \
                    and name not in ("mass", "rate", "yield", "levelall"):
                # list offset that puts this label just below the top edge of the list
                self.headings[name] = (self.current_tab, now + b.cy - panel.list_top - 20 * s)

    # -- buying --------------------------------------------------------------- #
    def quick_buy(self, img):
        """Fastest path: if the game's gold highlight bar is on screen, click that row's price straight
        from the pixels. Returns True if it handled this frame (bought, tried, or is waiting)."""
        if not self.layout:
            return False
        lay = self.layout
        gold = find_gold_rows(img, lay.label_x, lay.top, lay.bottom)
        if len(gold) != 1:
            return False
        y = gold[0] - 6 * layout.scale(img)
        result = self._click_and_verify(img, lay.cost_x, y, "The highlighted upgrade", self.cost)
        if result == "bought":
            self.quick_buys += self.last_levels
            if time.time() - self.last_quick_log > 10:
                ae = f", AE ~{self.ae:,.0f}" if self.ae is not None else ""
                log(f"Quick-bought {self.quick_buys} highlighted upgrades (total {self.bought}{ae})")
                self.quick_buys, self.last_quick_log = 0, time.time()
        elif result == "waiting":
            time.sleep(0.5)
        return True

    def buy(self, rec, img):
        """Find the recommended row (scrolling / switching tabs if needed) and click its price.
        Returns True only if the purchase went through, None if it only moved the list to the row."""
        if str(rec) != str(self.last_rec):
            log(f"Best AE buy: {rec}")
            self.last_rec = rec
        self.cost = rec.cost
        if self._hop(rec):
            return None    # the row is on screen now: the next frame's quick buy clicks it
        panel = self.upgrades.read(img)
        self.last_frame = (img, panel)
        self._note_headings(panel)
        if not self.mode_set:
            self._ensure_1x(panel)
        pos = self._find_target(rec, panel)
        if not pos and self.search_aborted:
            return False   # the pick changed while searching (e.g. the game's AUTO-BUY got it)
        if not pos:
            log(f"Could not find {rec} in the upgrade list")
            img, _ = self.snapshot()
            if img is not None:   # keep a picture of the failure for troubleshooting
                debug.save_half(img, "not_found_%d.png" % (int(time.time()) % 5))
            return False
        frame, cur = self.last_frame
        if cur is not None:
            lx = cur.label_column_x()
            if lx is not None:   # remember the list geometry for the pixel-only fast path
                self.layout = ListLayout(lx, cur.list_top, cur.list_bottom, pos[0])
        if self.save_debug:
            frame, p2 = self.snapshot()
            if p2:
                debug.save_annotated(frame, p2, rec, pos, "buy")
        result = self._click_and_verify(frame, pos[0], pos[1], str(rec), rec.cost)
        if result == "bought":
            extra = f", {self.last_levels} levels" if self.last_levels > 1 else ""
            log(f"Bought {rec}  (#{self.bought}{extra})")
            return True
        if result == "waiting":
            time.sleep(0.5)
        return False

    def _hop(self, rec):
        """Go straight to where this row was last seen: a tab click and one thumb drag, no OCR. The game's
        gold highlight then marks the row and quick_buy clicks it from the pixels. Tried once per
        recommendation; if the row isn't there, the next frame searches with OCR as usual.
        Returns True if it went there (switched tab and/or scrolled)."""
        place = self._place_of(rec)
        panel = self.last_frame[1]
        if not place or panel is None or self.layout is None or self.hopped == str(rec):
            return False
        self.hopped = str(rec)
        tab, offset = place
        switched = tab != self.current_tab
        if switched and not self._click_tab(panel, tab):
            return False
        return self._jump(panel, None, read=False, offset=offset) or switched

    def _row_changed(self, img, x, y):
        """A capture taken once the clicked row has redrawn (its pixels change ~70-110 ms after a purchase),
        or after VERIFY_DELAY if nothing changed. The OCR afterwards decides whether it bought."""
        s = layout.scale(img)
        box = (int(x - 50 * s), int(y - 12 * s), int(min(img.width, x + 55 * s)), int(y + 26 * s))
        before = np.asarray(img.crop(box), dtype=np.int16)
        deadline = time.time() + VERIFY_DELAY
        while True:
            time.sleep(0.02)
            shot = self.win.capture()
            if shot is None or shot.size != img.size or time.time() > deadline:
                return shot
            if np.abs(np.asarray(shot.crop(box), dtype=np.int16) - before).mean() > 2.0:
                return shot

    def _clicks_for(self, cost):
        """How many times to click: once normally, more when AE has piled up far beyond the cost.
        Clicks the game can't afford do nothing, so a misread AE only wastes a fraction of a second."""
        if not self.ae or not cost or cost <= 0:
            return 1
        return max(1, min(BURST_MAX, int(self.ae / (cost * BURST_RATIO))))

    def _click_and_verify(self, img, x, y, label, cost=None):
        """Click a price button (several times in a burst when AE has piled up) and check the game took it.
        Returns 'bought', 'failed' (clicked, nothing changed) or 'waiting' (paused on this row)."""
        before, lv_before, row_price = self.upgrades.read_row(img, x, y)
        cost = row_price or cost
        key = (round(x / 10), round(y / 10), before)
        if key == self.blocked_key and time.time() < self.blocked_until:
            return "waiting"
        clicks = self._clicks_for(cost)
        for i in range(clicks):
            if i:
                time.sleep(BURST_GAP)
            self.win.click(x, y)
        after_img = self._row_changed(img, x, y)
        after, lv_after, _ = self.upgrades.read_row(after_img, x, y) if after_img is not None else (before, None, None)
        if after != before:
            levels = 1
            if lv_before is not None and lv_after is not None and 0 < lv_after - lv_before <= clicks:
                levels = lv_after - lv_before
            self.last_levels = levels
            self.bought += levels
            if self.ae and cost:
                self.ae = max(0.0, self.ae - cost * levels)   # rough until the next top-bar read
            self.fail_key, self.fails = None, 0
            return "bought"
        self.fails = self.fails + 1 if key == self.fail_key else 1
        self.fail_key = key
        if self.fails >= BLOCK_AFTER:
            self.blocked_key, self.blocked_until = key, time.time() + BLOCK_SECONDS
            self.fails = 0
            if key != self.warned_key:
                self.warned_key = key
                log(f"{label} did not buy after {BLOCK_AFTER} clicks (not enough AE yet, or the game won't sell it now). "
                    f"Trying again every {BLOCK_SECONDS:.0f} s until it buys or the recommendation changes.")
        return "failed"

    # -- finding the row ------------------------------------------------------ #
    def _find_target(self, rec, panel):
        """Return click position of the recommended row, scrolling / switching tabs only if needed."""
        key = (norm(rec.source), norm(rec.stat))
        pos = self._find_on_tab(rec, panel)
        if pos:
            self._remember(key)
            return pos
        # Seen this row before, or at least its group heading: go straight there.
        place = self._place_of(rec)
        if place:
            pos = self._go_to_place(rec, place, panel)
            if pos:
                self._remember(key)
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
            if tab == self.current_tab and cur is not None:
                tab_panel = cur                  # already on this tab: no need to click it again
            else:
                if cur is None:
                    img, cur = self.snapshot()
                if cur is None or not self._click_tab(cur, tab):
                    cur = None
                    continue
                img, tab_panel = self.snapshot()
                if tab_panel is None:
                    return None
            cur = None
            status, pos = tab_panel.locate(rec)
            if status != "found":
                pos = self._sweep(rec, tab_panel)
            if pos:
                self._remember(key)
                return pos
        return None

    def _find_on_tab(self, rec, panel):
        """The row on the current screen, or one notch below it."""
        status, pos = panel.locate(rec)
        if status == "found":
            return pos                       # fast path: already on screen, no extra capture
        if status in ("down", "up"):         # its group is visible, the row is just past the edge
            self._scroll(panel, 1 if status == "down" else -1)
            self._settle(panel)
            img, panel = self.snapshot()
            if panel is None:
                return None
            status, pos = panel.locate(rec)
            if status == "found":
                return pos
        return None

    def _place_of(self, rec):
        """(tab, thumb top) where this row was last found, or where its group heading is at the top."""
        key = (norm(rec.source), norm(rec.stat))
        return self.places.get(key) or next(
            (self.headings[k] for k in key if k in self.headings and k not in ("mass", "rate", "yield")), None)

    def _go_to_place(self, rec, place, panel):
        """Switch to the tab and scroll to where this row was found last time."""
        tab, offset = place
        if tab != self.current_tab and not self._click_tab(panel, tab):
            return None
        p = self._jump(panel, None, offset=offset)
        if p is None:
            return None
        return self._find_on_tab(rec, p)

    def _remember(self, key):
        """Note the tab and scroll position of the list read where the row was just found."""
        panel = self.last_frame[1]
        thumb = panel.thumb() if panel is not None else None
        if self.current_tab is not None and thumb is not None:
            self.places[key] = (self.current_tab, self._offset(panel, thumb))

    def _sweep(self, rec, panel):
        """Scroll the current tab from the top down looking for the row."""
        top_panel = self._scroll_to_top(panel)
        if top_panel is not None:
            status, pos = top_panel.locate(rec)
            if status == "found":
                return pos
            if top_panel.img is not None:
                debug.save_sweep("top", top_panel.img, top_panel)
        last = None
        retested = False
        for step in range(MAX_SCROLL_STEPS):
            if step == 0 and top_panel is not None:
                img, panel = top_panel.img, top_panel     # just read at the top: no need to read again
                status = None
            else:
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
            if status is None:
                status, _ = panel.locate(rec)
            sig = self._position(panel)
            if sig == last:
                # Either the bottom of the list, or this way of scrolling isn't getting through.
                # The scrollbar tells which: only re-test the ways of scrolling if it isn't at the bottom.
                thumb = panel.thumb()
                at_bottom = thumb is not None and panel.at_end(thumb, down=True)
                if not retested and not at_bottom:
                    retested = True
                    method = self.scroll_method
                    self._choose_scroll_method(panel)
                    if self.scroll_method != method:
                        log(f"Sweep: scrolling with '{method}' did nothing, switched to '{self.scroll_method}'")
                        last = None
                        continue
                log("Sweep: reached the end of the list without finding it")
                return None
            last = sig
            if status == "up":
                self._scroll(panel, -1)
                self._settle(panel)
                img, panel = self.snapshot()
                if panel is not None:
                    status, pos = panel.locate(rec)
                    if status == "found":
                        return pos
            step = 1 if status == "up" else 2
            thumb = panel.thumb()
            if self.scroll_method == "drag" and thumb is not None:
                # a drag can move any distance: three quarters of a screen per read, not ~1/8
                step = 0.75 * (thumb[1] - thumb[0]) / self._per_notch(panel, thumb)
            self._scroll(panel, step)
            self._settle(panel)
        return None

    def _scroll_to_top(self, panel):
        """Scroll up until the list stops moving. Watches the scrollbar thumb (pixels only) when there is
        one, otherwise compares OCR reads."""
        p = self._jump(panel, -10_000)
        if p is not None:
            return p
        last = panel.signature()
        for _ in range(15):
            self._scroll(panel, -8)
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
        if cur is None or not cur.same_item(rec):
            log(f"Stopped looking for {rec}: the Best AE Buy box "
                f"{'could not be read' if cur is None else 'now shows ' + str(cur)}")
            return True
        return False

    # -- scrolling ------------------------------------------------------------ #
    def _scroll(self, panel, notches, cur=None):
        """Scroll the upgrade list; notches > 0 scrolls down. `cur`: the thumb now, if just read."""
        if self.scroll_method == "drag":
            cur = cur or self._thumb_now(panel)
            if cur is not None:
                mid = (cur[0] + cur[1]) / 2
                lay = layout.get(*self.win.client_size())
                t0, t1 = panel.track(lay)
                # no further than just past either end of the track (the game stops the thumb there)
                d = notches * self._per_notch(panel, cur)
                d = max(t0 - cur[0] - 20 * lay.scale, min(t1 - cur[1] + 20 * lay.scale, d))
                self.win.drag(lay.right_scroll_x, mid, mid + d)
        elif self.scroll_method == "scrollbar":
            x, y = panel.scroll_arrow(down=notches > 0)
            for _ in range(abs(notches) * 3):
                self.win.click(x, y)
        else:
            self.win.wheel_via = "top" if self.scroll_method == "wheel-top" else "render"
            self.win.scroll(*panel.list_middle, notches)

    def _thumb_now(self, panel):
        """Scrollbar thumb (top, bottom) in a fresh capture, or None."""
        img = self.win.capture()
        return panel.thumb(img) if img is not None else None

    def _settle(self, panel):
        """Wait for the list's smooth scroll to finish: until the scrollbar thumb is still in two captures
        in a row (usually ~0.15 s). Without a scrollbar, waits the fixed SCROLL_SETTLE.
        Returns the thumb's final (top, bottom), or None."""
        if self.scroll_method == "drag":
            time.sleep(0.03)   # a drag doesn't animate: the list is in place as soon as the drag ends
            return self._thumb_now(panel)
        time.sleep(0.08)
        deadline = time.time() + SCROLL_SETTLE + 0.3
        last = None
        while time.time() < deadline:
            t = self._thumb_now(panel)
            if t is None:
                time.sleep(max(0.0, SCROLL_SETTLE - 0.08))
                return None
            if t == last:
                return t
            last = t
            time.sleep(0.03)
        return last

    def _jump(self, panel, target, read=True, offset=None):
        """Scroll until the thumb's top is at `target` (or as far as the list goes), watching only pixels,
        then read the list once. Returns the new Panel, or None if the list has no readable scrollbar.
        `offset` instead of `target`: scroll the list to that many list pixels from its top (see _offset).
        With read=False, returns whether it scrolled at all."""
        cur = self._thumb_now(panel)
        if cur is None:
            return None
        if offset is not None:
            target = self._thumb_at(panel, cur, offset)
        switched = scrolled = retried = False
        for _ in range(10):
            per = self._per_notch(panel, cur)
            if self.scroll_method == "drag":
                if abs(target - cur[0]) < 2:
                    break
                n = (target - cur[0]) / per    # exact: a drag can move any distance, not whole notches
            else:
                n = round((target - cur[0]) / per)
                if n == 0:
                    break
                n = max(-MAX_BURST, min(MAX_BURST, n))
            self._scroll(panel, n, cur)
            scrolled = True
            new = self._settle(panel)
            if new is None:
                return None
            moved = new[0] - cur[0]
            if moved == 0:
                if panel.at_end(cur, down=n > 0) or switched:
                    break                      # end of the list
                if self.scroll_method == "drag" and not retried:
                    retried = True             # right after a tab click the game can miss the first drag
                    time.sleep(0.1)
                    continue
                # The game ignored the scroll (wheel messages are dropped while you use the game):
                # find a way that works and carry on.
                switched = True
                method = self.scroll_method
                self._choose_scroll_method(panel)
                if self.scroll_method == method:
                    break
                log(f"Scrolling with '{method}' stopped working, switched to '{self.scroll_method}'")
                cur = self._thumb_now(panel) or cur
                continue
            if 0.5 < abs(moved) / (abs(n) * per) < 1.5 and not panel.at_end(new, down=n > 0):
                self.notch_px[self.scroll_method] = abs(moved) / abs(n)   # a full move, not cut short
            cur = new
            if panel.at_end(new, down=n > 0) and (target - new[0]) * n > 0:
                break   # reached the end of the list: it can't go further that way (saves a scroll)
        if not read:
            return scrolled
        _, p = self.snapshot()
        return p

    @staticmethod
    def _offset(panel, thumb):
        """How far the list is scrolled, in list pixels from its top. Unlike the thumb's position this stays
        right as the list gets longer (new feed sources add rows, and the thumb gets shorter)."""
        visible = max(1.0, panel.list_bottom - panel.list_top)
        return (thumb[0] - panel.track()[0]) * visible / max(1.0, thumb[1] - thumb[0])

    @staticmethod
    def _thumb_at(panel, thumb, offset):
        """Where the thumb's top goes for the list to be scrolled `offset` list pixels (thumb: the thumb now)."""
        visible = max(1.0, panel.list_bottom - panel.list_top)
        return panel.track()[0] + offset * (thumb[1] - thumb[0]) / visible

    def _per_notch(self, panel, cur):
        """How far the thumb moves per scroll "notch". Wheel: (list pixels scrolled) x (thumb length /
        visible list height). Scrollbar arrows move it further per "notch" (3 clicks). Learned as the bot runs."""
        s = layout.scale(panel.img) if panel.img is not None else 1.0
        guess = NOTCH_PX * s * (cur[1] - cur[0]) / max(1.0, panel.list_bottom - panel.list_top)
        return self.notch_px.get(self.scroll_method) or guess

    def _position(self, panel):
        """How far the list is scrolled: the thumb position when there is a scrollbar, else the OCR text."""
        thumb = panel.thumb()
        return thumb if thumb is not None else panel.signature()

    def _choose_scroll_method(self, panel):
        """Try each way of scrolling (wheel to the top-level window, wheel to the input window, clicking
        the scrollbar arrows) and keep the first one that moves the list."""
        if not self.win.background:
            return
        if panel.thumb() is None:
            log("Scroll test skipped: the list has no scrollbar right now")
            return
        if time.time() - self.test_failed_at < 5:
            return   # nothing moved the list moments ago (~3 s per test): don't test again yet
        for method in SCROLL_METHODS:
            self.scroll_method = method
            before = self._thumb_now(panel)
            self._scroll(panel, 3)
            mid = self._settle(panel)
            self._scroll(panel, -3)
            end = self._settle(panel)
            down = None not in (before, mid) and mid != before
            up = None not in (mid, end) and end != mid
            log(f"Scroll test ({method}): down={'ok' if down else 'no'} up={'ok' if up else 'no'}")
            if down or up:
                return
        self.scroll_method = SCROLL_METHODS[0]
        self.test_failed_at = time.time()
        log("Scroll test: the list did not move with any method (it may be too short to scroll, or covered)")

    # -- small helpers -------------------------------------------------------- #
    def _click_tab(self, panel, name):
        # The calibrated position works even when a tooltip covers the label.
        img = panel.img if panel.img is not None else self.last_frame[0]
        lay = layout.for_img(img) if img is not None else None
        spot = (lay.feed_tab if name == "feed sources" else lay.black_hole_tab) if lay else None
        if spot:
            self.win.click(*spot)
            time.sleep(TAB_SWITCH)
            self.current_tab = name
            return True
        b = panel.find_tab(name)
        if not b:
            # A hover tooltip can cover the tab buttons: wait for it to go and read the panel again.
            time.sleep(0.4)
            _, fresh = self.snapshot()
            b = fresh.find_tab(name) if fresh is not None else None
        if b:
            self.win.click(b.cx, b.cy)
            time.sleep(TAB_SWITCH)
            self.current_tab = name
            return True
        return False

    def _ensure_1x(self, panel):
        """Select the 1x buy mode. OCR often misses the small '1×' label, so when it isn't read the
        button is found one step left of '3x' (the buttons are evenly spaced: 1x 3x 5x MAX)."""
        b = panel.find_box(r"[1lI]\s*[x×X]")
        spot = layout.for_img(panel.img).mode_1x if panel.img is not None else None
        if spot:
            x, y = spot                       # calibrated
        elif b:
            x, y = b.cx, b.cy
        else:
            b3, b5 = panel.find_box(r"3\s*[x×X]"), panel.find_box(r"5\s*[x×X]")
            if not (b3 and b5):
                if not getattr(self, "_mode_warned", False):
                    self._mode_warned = True
                    log("Could not find the buy-mode buttons yet (another screen may be open); will retry")
                return
            x, y = b3.cx - (b5.cx - b3.cx), b3.cy
        self.win.click(x, y)
        time.sleep(0.15)
        self.mode_set = True
        log(f"Selected 1x buy mode (clicked at {x:.0f},{y:.0f})")
