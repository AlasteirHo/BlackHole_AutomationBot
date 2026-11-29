"""Where things are on screen, for one window size.

layout.json is personal (every screen is different), so it is kept out of the repository (.gitignore).

The game's panels don't all scale the same way when the window changes shape, so fixed fractions of the
window only fit the size they were measured at. On the first run at a window size the bot finds the real
positions (see calibration.py) and saves them to layout.json; later runs at that size load them. Until a
size has been calibrated, `Layout.default` gives the old fractions, measured on a 2560 x 1528 window.

Everything here is in window pixels. `scale` is the size of the game's text and controls: how many window
pixels one pixel of the reference layout (2560 x 1528 shown as REF_WIDTH wide) takes up. It is used for small
offsets around text and buttons. It is not the window width over REF_WIDTH: when the window gets smaller the
game keeps its text nearly the same size and makes the panels narrower instead (and, below some size, shows
only one side panel at a time).
"""
import json
import os
from dataclasses import asdict, dataclass

from .config import REF_WIDTH, ROOT_DIR

LAYOUT_FILE = os.path.join(ROOT_DIR, "layout.json")


@dataclass
class Layout:
    width: int
    height: int
    scale: float
    right_x0: float            # left edge of the Upgrades panel (it runs to the right edge of the window)
    right_scroll_x: float      # the upgrade list's scrollbar column
    # The list's top and bottom move (a long Best AE Buy name wraps onto two lines in a narrow panel and
    # pushes the bottom up), so its scrollbar is stored relative to them, in pixels:
    right_arrow_dy: tuple      # (up arrow below the list top, down arrow above the list bottom)
    right_track_dy: tuple      # (track top below the list top, track bottom above the list bottom)
    best_buy_y0: float         # top of the area holding the BEST AE BUY box
    left_x1: float             # right edge of the Feed Sources panel
    left_scroll_x: float       # its scrollbar column
    left_arrow_up_y: float     # its scrollbar arrows
    left_arrow_down_y: float
    left_track: tuple
    left_y0: float             # top / bottom of the area read for "Unlock for N"
    left_y1: float
    top_bar: tuple             # (x0, y0, x1, y1) around ACCRETION ENERGY and CURVATURE
    ae_x1: float               # right edge of the ACCRETION ENERGY part of the top bar
    center: tuple              # (x0, y0, x1, y1) between the panels, where collapse prompts appear
    park: tuple                # (x, y) empty spot where the background mouse rests
    # Click targets, found during calibration (None until then: the bot finds them by their text instead).
    feed_tab: tuple = None     # (x, y) of the "Feed Sources" tab in the Upgrades panel
    black_hole_tab: tuple = None
    mode_1x: tuple = None      # (x, y) of the 1x buy-mode button
    research_button: tuple = None   # (x, y) of "Curvature Research"
    # Small windows: the game shows only one side panel at a time and switches with two buttons at the
    # bottom (FEED SOURCES "A", UPGRADES "D").
    compact: bool = False
    upgrades_toggle: tuple = None
    feed_toggle: tuple = None
    calibrated: bool = False

    @classmethod
    def default(cls, W, H):
        """The fractions measured on a 2560 x 1528 window, used until this size is calibrated."""
        return cls(width=W, height=H, scale=W / REF_WIDTH,
                   right_x0=W * 0.76, right_scroll_x=W * 0.76 + W * 0.24 * 0.943,
                   right_arrow_dy=(H * 0.0203, H * 0.015), right_track_dy=(H * 0.0241, H * 0.0187),
                   best_buy_y0=H * 0.72,
                   left_x1=W * 0.23, left_scroll_x=W * 0.218,
                   left_arrow_up_y=H * 0.195, left_arrow_down_y=H * 0.977, left_track=(H * 0.198, H * 0.974),
                   left_y0=H * 0.12, left_y1=H * 0.97,
                   top_bar=(W * 0.40, 0.0, W * 0.86, H * 0.14), ae_x1=W * 0.63,
                   center=(W * 0.22, H * 0.08, W * 0.77, H * 0.98), park=(W * 0.86, H * 0.075))

    def region(self, name):
        """A (x0, y0, x1, y1) tuple as ints, ready for Image.crop."""
        return tuple(int(v) for v in getattr(self, name))


_layouts = {}   # (width, height) -> Layout


def get(width, height):
    """The layout for this window size: the calibrated one if there is one, else the defaults."""
    lay = _layouts.get((int(width), int(height)))
    return lay if lay is not None else Layout.default(int(width), int(height))


def for_img(img):
    return get(*img.size)


def scale(img):
    """Window pixels per reference pixel, for small offsets measured on the reference layout."""
    return for_img(img).scale


def is_calibrated(width, height):
    lay = _layouts.get((int(width), int(height)))
    return lay is not None and lay.calibrated


def load():
    """Read every calibrated window size from layout.json (if it exists)."""
    try:
        with open(LAYOUT_FILE, encoding="utf-8") as f:
            for d in json.load(f):
                for k, v in d.items():
                    if isinstance(v, list):
                        d[k] = tuple(v)
                lay = Layout(**d)
                _layouts[(lay.width, lay.height)] = lay
    except (OSError, ValueError, TypeError, KeyError):
        pass


def save(lay):
    """Use this layout from now on and keep it in layout.json (written only when a size is calibrated)."""
    _layouts[(lay.width, lay.height)] = lay
    data = [asdict(v) for v in _layouts.values() if v.calibrated]
    with open(LAYOUT_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)


def forget(width, height):
    """Drop a saved layout (for --recalibrate)."""
    _layouts.pop((int(width), int(height)), None)
