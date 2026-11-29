"""The left-hand Feed Sources panel."""
import re

from .. import layout
from ..parsing import strict_amount
from .upgrades import find_scroll_thumb

NEED_TEXT = re.compile(r"need\s*[\d,.]+\s*[kmb]?\s*more", re.IGNORECASE)
LOCKED_TEXT = re.compile(r"unlock the previous|^locked$", re.IGNORECASE)


class FeedSourcesPanel:
    def __init__(self, ocr):
        self.ocr = ocr

    def find_unlock(self, img):
        """Find a visible 'Unlock for N' button -> (cost, (x, y), boxes); cost and position are None if absent."""
        lay = layout.for_img(img)
        region = (0, int(lay.left_y0), int(lay.left_x1), int(lay.left_y1))
        boxes = self.ocr.read(img.crop(region), offset=region[:2])
        for b in boxes:
            m = re.search(r"unlock\s*for\s*(.+)$", b.text, re.IGNORECASE)
            if m:
                cost = strict_amount(m.group(1))
                if cost is not None:
                    return cost, (b.cx, b.cy), boxes
        return None, None, boxes

    @staticmethod
    def needs_more(boxes, button_pos):
        """True if the game shows 'Need N more energy' just above this unlock button (not affordable yet)."""
        return any(NEED_TEXT.search(b.text) and 0 < button_pos[1] - b.cy < 120 for b in boxes)

    @staticmethod
    def locked_visible(boxes):
        """True if a locked source ('LOCKED' / 'Unlock the previous feed source first') is on screen, which
        means the next one to unlock is further up the list."""
        return any(LOCKED_TEXT.search(b.text.strip()) for b in boxes)

    @staticmethod
    def scroll_arrow(img, down):
        lay = layout.for_img(img)
        return lay.left_scroll_x, (lay.left_arrow_down_y if down else lay.left_arrow_up_y)

    @staticmethod
    def middle(img):
        """A point in the middle of the panel, for wheel scrolling."""
        lay = layout.for_img(img)
        return lay.left_x1 / 2, (lay.left_y0 + lay.left_y1) / 2

    @staticmethod
    def thumb(img):
        """(top, bottom) of the panel's scrollbar thumb, or None if the list doesn't scroll."""
        lay = layout.for_img(img)
        s = lay.scale
        # find_scroll_thumb expects the list edges: the arrows sit 17 / 12.5 px inside them.
        return find_scroll_thumb(img, lay.left_scroll_x, lay.left_arrow_up_y - 17 * s,
                                 lay.left_arrow_down_y + 12.5 * s)
