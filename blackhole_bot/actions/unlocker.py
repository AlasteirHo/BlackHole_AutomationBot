import time

from ..logger import log
from ..screens import LEFT_PANEL_X1


class FeedUnlocker:
    """Unlocks the next feed source as soon as it is affordable (new sources beat small upgrades)."""

    def __init__(self, win, feed_sources):
        self.win = win
        self.feed_sources = feed_sources
        self.last_left_scroll = 0.0
        self.left_sig = None

    def try_unlock(self, img, ae):
        """Returns True if it clicked an unlock button."""
        cost, pos, boxes = self.feed_sources.find_unlock(img)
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
