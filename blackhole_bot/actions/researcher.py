import time

from .. import debug
from .. import layout
from ..logger import log
from ..parsing import norm
from ..screens import RESEARCH_SECTIONS, ResearchView


class Researcher:
    """Spends Curvature in Curvature Research on every item that fits, whenever Curvature goes up."""

    def __init__(self, win, upgrades, research_screen, state):
        self.win = win
        self.upgrades = upgrades
        self.research_screen = research_screen
        self.state = state
        self.leftover = state.get("research_leftover", -1.0)   # Curvature left after the last visit

    def wants_visit(self, curvature):
        """Visit research when Curvature has gone up since the last visit (e.g. after a collapse)."""
        return curvature is not None and curvature > 0 and curvature > self.leftover

    def is_open(self, img):
        """True if the Curvature Research screen is showing."""
        return self.research_screen.read(img).open

    def visit(self, curv_seen=0.0):
        """Open Curvature Research and buy every item whose cost <= Curvature available."""
        img, view = self._snapshot()
        if img is None:
            return
        if not view.open:   # not already open (it can be, e.g. after the bot was stopped mid-visit)
            panel = self.upgrades.read(img)
            opener = next((b for b in panel.boxes if norm(b.text) == "curvatureresearch"), None) \
                or next((b for b in panel.boxes if norm(b.text) == "open" and b.cy > img.height * 0.8), None)
            spot = layout.for_img(img).research_button
            if spot and not opener:
                opener = type("Spot", (), {"cx": spot[0], "cy": spot[1]})   # calibrated position
            if not opener:
                log("Research: could not find the Curvature Research button")
                self.leftover = curv_seen
                return
            self.win.click(opener.cx, opener.cy)
            time.sleep(1.5)
            img, view = self._snapshot()
        if not view.open:
            log("Research: screen did not open")
            self.leftover = curv_seen   # don't retry until Curvature changes
            return
        spent_any = False
        try:
            available = view.available if view.available is not None else curv_seen
            log(f"Research: {available:g} Curvature available")
            for section in RESEARCH_SECTIONS:
                if available is not None and available <= 0:
                    break
                available, bought = self._buy_in_section(section, available)
                spent_any = spent_any or bought
        finally:
            self._close()
        self.leftover = available if available is not None else curv_seen
        if not spent_any:
            # Nothing bought: don't come back until the top bar shows more than it does now. Without this,
            # a misread on the research screen (e.g. "28" read as "2") made the bot reopen it every few
            # seconds and stop buying upgrades altogether.
            self.leftover = max(self.leftover, curv_seen or 0.0)
        self.state.save(research_leftover=self.leftover)
        if not spent_any:
            log("Research: nothing affordable right now")

    def _buy_in_section(self, section, available):
        """Keep buying in one section while something fits. Returns (curvature left, bought anything)."""
        tried = set()
        bought = False
        for _ in range(10):
            img, view = self._snapshot()
            tab = view.tabs.get(section)
            if not tab:
                break
            self.win.click(tab.cx, tab.cy)
            time.sleep(1.6)     # map pans/zooms to the section
            img, view = self._snapshot()
            if view.available is not None:
                available = view.available
            fits = sorted(((c, b) for c, b in view.nodes
                           if c is not None and c <= available
                           and (round(b.cx / 20), round(b.cy / 20)) not in tried),
                          key=lambda t: t[0])
            if not fits:
                break
            cost, node = fits[0]
            tried.add((round(node.cx / 20), round(node.cy / 20)))
            self.win.click(node.cx, node.cy)
            time.sleep(1.4)     # details panel opens, map recentres
            img, view = self._snapshot()
            # Long descriptions push the button below the bottom edge: scroll the details panel.
            for _ in range(4):
                if view.buy or view.need or img is None:
                    break
                self.win.scroll(img.width * 0.87, img.height * 0.65, 6)
                time.sleep(0.6)
                img, view = self._snapshot()
            if not view.buy:
                log(f"Research: no buy button on a {cost:g}-Curvature item"
                    f"{' (needs more Curvature)' if view.need else ''}, trying the next one")
                if img is not None:
                    debug.save_half(img, "research_no_button.png")
                continue
            price, btn = view.buy
            if price is not None and price > available:
                log(f"Research: item costs {price:g}, only {available:g} available, skipping it")
                continue
            self.win.click(btn.cx, btn.cy)
            paid = price if price is not None else cost
            available -= paid
            bought = True
            log(f"Research: bought an item for {paid:g} Curvature ({available:g} left)")
            time.sleep(1.0)
        return available, bought

    def _snapshot(self):
        img = self.win.capture()
        if img is None:
            return None, ResearchView()
        return img, self.research_screen.read(img)

    def _close(self):
        for _ in range(3):
            img, view = self._snapshot()
            if not view.open:
                return
            W = img.width
            self.win.click(W - 34 * layout.scale(img), view.header.cy + 2)   # the X in the top-right corner
            time.sleep(1.0)
        log("Research: could not close the research screen")
