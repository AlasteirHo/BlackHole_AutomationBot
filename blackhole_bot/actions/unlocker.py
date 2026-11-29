import time

from ..logger import log
from ..screens import LEFT_PANEL_X1

RETRY_SECONDS = 10.0   # wait this long before clicking an unlock that didn't go through again
PEEK_NOTCHES = 4       # how far to scroll the left panel when looking for the unlock button
SCROLL_SETTLE = 0.35   # seconds for the panel's smooth scroll to finish


class FeedUnlocker:
    """Unlocks the next feed source as soon as it is affordable (new sources beat small upgrades)."""

    def __init__(self, win, feed_sources):
        self.win = win
        self.feed_sources = feed_sources
        self.failed_cost, self.retry_at = None, 0.0

    def try_unlock(self, img, ae):
        """Returns True if it unlocked a feed source (checked on screen afterwards)."""
        cost, pos, boxes = self.feed_sources.find_unlock(img)
        if cost is None:
            # The next source to unlock has scrolled out of view: scroll towards it and look again.
            img = self._peek(img, boxes)
            if img is None:
                return False
            cost, pos, boxes = self.feed_sources.find_unlock(img)
            if cost is None:
                return False
        if ae is None or ae < cost:
            return False
        if cost == self.failed_cost and time.time() < self.retry_at:
            return False
        self.win.click(*pos)
        if self._still_there(cost, pos, 0.4) or self._still_there(cost, pos, 0.6):
            # Checked twice: a single read straight after the click can miss the button and look like
            # success, which then got logged as an unlock that never happened.
            if cost != self.failed_cost:
                log(f"Clicked 'Unlock for {cost:,.0f}' but it did not unlock; trying again in "
                    f"{RETRY_SECONDS:.0f} s")
            self.failed_cost, self.retry_at = cost, time.time() + RETRY_SECONDS
            return False
        self.failed_cost = None
        log(f"Unlocked next feed source for {cost:,.0f} AE")
        return True

    def _still_there(self, cost, pos, wait):
        """After `wait` seconds, is the same 'Unlock for <cost>' button still in the same place?"""
        time.sleep(wait)
        img = self.win.capture()
        if img is None:
            return False
        cost2, pos2, _ = self.feed_sources.find_unlock(img)
        return cost2 == cost and pos2 is not None and abs(pos2[1] - pos[1]) < 15

    def _peek(self, img, boxes):
        """Scroll the left list one step towards the next locked source: up if locked sources are showing
        (the button is above them), otherwise down. Uses the wheel, or the scrollbar arrows if the game
        ignores the wheel. Returns a fresh capture, or None if the list didn't move."""
        fs = self.feed_sources
        before = fs.thumb(img)
        if before is None:
            return None                    # the list fits on screen: nothing to scroll
        down = not fs.locked_visible(boxes)
        W, H = img.size
        self.win.scroll(W * LEFT_PANEL_X1 / 2, H * 0.6, PEEK_NOTCHES if down else -PEEK_NOTCHES)
        time.sleep(SCROLL_SETTLE)
        after = self.win.capture()
        if after is None:
            return None
        moved = fs.thumb(after)
        if moved == before:
            for _ in range(PEEK_NOTCHES * 3):  # the wheel was ignored: click the arrow instead
                self.win.click(*fs.scroll_arrow(after, down))
            time.sleep(SCROLL_SETTLE)
            after = self.win.capture()
            if after is None or fs.thumb(after) == before:
                return None                # already at that end of the list
        return after
