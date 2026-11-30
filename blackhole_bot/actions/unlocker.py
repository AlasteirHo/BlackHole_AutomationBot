import time

from .. import debug
from ..logger import log

RETRY_SECONDS = 10.0   # wait this long before clicking an unlock that didn't go through again
PEEK_NOTCHES = 4       # how far to scroll the left panel when looking for the unlock button
SCROLL_SETTLE = 0.35   # seconds for the panel's smooth scroll to finish


class FeedUnlocker:
    """Unlocks the next feed source as soon as it is affordable (new sources beat small upgrades)."""

    def __init__(self, win, feed_sources):
        self.win = win
        self.feed_sources = feed_sources
        self.failed_cost, self.retry_at = None, 0.0
        self.last_img = None   # last capture taken while checking an unlock
        self.seen_cost = None  # price on the last 'Unlock for N' button seen (the bot checks early once AE reaches it)
        self.next_cost = None  # price read while checking a click went through

    def ready(self, ae):
        """Worth checking now: AE has reached the last unlock price seen and nothing says to wait."""
        return (self.seen_cost is not None and ae is not None and ae >= self.seen_cost
                and not (self.seen_cost == self.failed_cost and time.time() < self.retry_at))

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
        self.seen_cost = cost
        if ae is None or ae < cost:
            return False
        if self.feed_sources.needs_more(boxes, pos):
            # The panel's "Need N more energy" wins over a misread AE in the top bar. Don't hurry back.
            self.failed_cost, self.retry_at = cost, time.time() + RETRY_SECONDS
            return False
        if cost == self.failed_cost and time.time() < self.retry_at:
            return False
        self.win.click(*pos)
        # The button takes a moment to go after a successful click, so only look once it has had time to.
        # Then check twice: a single read can miss the button and look like success.
        if self._still_there(cost, pos, 0.8) or self._still_there(cost, pos, 0.5):
            if self.last_img is not None:
                debug.save_half(self.last_img, "unlock_failed.png")
            if cost != self.failed_cost:
                log(f"Clicked 'Unlock for {cost:,.0f}' but it did not unlock; trying again in "
                    f"{RETRY_SECONDS:.0f} s")
            self.failed_cost, self.retry_at = cost, time.time() + RETRY_SECONDS
            return False
        self.failed_cost = None
        # The next source's button appears in its place: its price lets the bot come back for it quickly.
        self.seen_cost = self.next_cost if self.next_cost != cost else None
        log(f"Unlocked next feed source for {cost:,.0f} AE")
        return True

    def _still_there(self, cost, pos, wait):
        """After `wait` seconds, is the same 'Unlock for <cost>' button still in the same place?"""
        time.sleep(wait)
        img = self.last_img = self.win.capture()
        if img is None:
            return False
        cost2, pos2, _ = self.feed_sources.find_unlock(img)
        self.next_cost = cost2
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
        self.win.scroll(*fs.middle(img), PEEK_NOTCHES if down else -PEEK_NOTCHES)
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
