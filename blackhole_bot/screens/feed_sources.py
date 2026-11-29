"""The left-hand Feed Sources panel."""
import re

from ..parsing import strict_amount

LEFT_PANEL_X1 = 0.23   # the panel ends at this fraction of the width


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
