"""The left-hand Feed Sources panel."""
import re

from ..config import REF_WIDTH
from ..parsing import strict_amount
from .upgrades import find_scroll_thumb

LEFT_PANEL_X1 = 0.23     # the panel ends at this fraction of the width
SCROLLBAR_X = 0.218      # the panel's scrollbar, as a fraction of the width
ARROW_UP_Y, ARROW_DOWN_Y = 0.195, 0.977   # its up / down arrows, as fractions of the height
LOCKED_TEXT = re.compile(r"unlock the previous|^locked$", re.IGNORECASE)


class FeedSourcesPanel:
    def __init__(self, ocr):
        self.ocr = ocr

    def find_unlock(self, img):
        """Find a visible 'Unlock for N' button -> (cost, (x, y), boxes); cost and position are None if absent."""
        W, H = img.size
        region = (0, int(H * 0.12), int(W * LEFT_PANEL_X1), int(H * 0.97))
        boxes = self.ocr.read(img.crop(region), offset=region[:2])
        for b in boxes:
            m = re.search(r"unlock\s*for\s*(.+)$", b.text, re.IGNORECASE)
            if m:
                cost = strict_amount(m.group(1))
                if cost is not None:
                    return cost, (b.cx, b.cy), boxes
        return None, None, boxes

    @staticmethod
    def locked_visible(boxes):
        """True if a locked source ('LOCKED' / 'Unlock the previous feed source first') is on screen, which
        means the next one to unlock is further up the list."""
        return any(LOCKED_TEXT.search(b.text.strip()) for b in boxes)

    @staticmethod
    def scroll_arrow(img, down):
        W, H = img.size
        return W * SCROLLBAR_X, H * (ARROW_DOWN_Y if down else ARROW_UP_Y)

    @staticmethod
    def thumb(img):
        """(top, bottom) of the panel's scrollbar thumb, or None if the list doesn't scroll."""
        W, H = img.size
        s = W / REF_WIDTH
        # find_scroll_thumb expects the list edges: the arrows sit 17 / 12.5 px inside them.
        return find_scroll_thumb(img, W * SCROLLBAR_X, H * ARROW_UP_Y - 17 * s, H * ARROW_DOWN_Y + 12.5 * s)
