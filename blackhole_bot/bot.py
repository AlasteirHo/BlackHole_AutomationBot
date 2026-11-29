import time

from .actions import CollapseHandler, FeedUnlocker, Researcher, UpgradeBuyer
from .controls import Controls
from .logger import log
from .ocr import OcrReader
from .screens import CenterScreen, FeedSourcesPanel, ResearchScreen, TopBar, UpgradePanel
from .state import StateStore
from .window import GameWindow


class Bot:
    """Builds the screen readers and actions, then runs the main loop that decides what to do next."""

    def __init__(self, args):
        self.args = args
        self.win = GameWindow(background=not args.foreground)
        ocr = OcrReader()
        self.upgrades = UpgradePanel(ocr)
        self.top_bar = TopBar(ocr)
        self.controls = Controls()
        self.buyer = UpgradeBuyer(self.win, self.upgrades, save_debug=args.debug)
        self.unlocker = FeedUnlocker(self.win, FeedSourcesPanel(ocr))
        self.researcher = Researcher(self.win, self.upgrades, ResearchScreen(ocr), StateStore())
        self.collapse = CollapseHandler(self.win, CenterScreen(ocr))
        self.last_rare_check = 0.0
        self.no_rec_since = None
        self.last_prompt_check = 0.0

    def run(self):
        log("Running. F8 = pause/resume, F10 = quit.")
        self.buyer.prepare()
        while self.controls.poll():
            if self.controls.paused:
                time.sleep(0.1)
                continue

            img = self.win.capture()
            if img is None:
                time.sleep(0.5)   # minimised
                continue

            # Rare things (research, skip prompt, unlocks) are only checked every few seconds.
            if time.time() - self.last_rare_check > self.args.unlock_every:
                self.last_rare_check = time.time()
                if self._rare_checks(img):
                    continue

            if self.buyer.quick_buy(img):
                time.sleep(self.args.after_buy)
                continue

            # Highlight not on screen: read the Best AE Buy box to know what to look for.
            rec = self.upgrades.read_best_buy(img)
            if rec is None:
                self._check_waiting_prompt(img)
                time.sleep(self.args.interval)
                continue
            self.no_rec_since = None
            if self.buyer.buy(rec, img):
                time.sleep(self.args.after_buy)
            else:
                time.sleep(self.args.interval)

    def _rare_checks(self, img):
        """Research, collapse screens and unlocks. Returns True if one of them acted."""
        ae, curv = self.top_bar.read(img)
        if not self.args.no_research and self.researcher.wants_visit(curv):
            self.researcher.visit(curv)
            return True
        if ae is None and curv is None and self.researcher.is_open(img):
            # The top bar is hidden because Curvature Research was left open (e.g. the bot was stopped
            # mid-visit): finish the visit, which closes it again.
            self.researcher.visit(0.0)
            return True
        if self._handle_prompt(img):
            return True
        if self.args.collapse and self.collapse.try_collapse(img):
            self.buyer.forget_layout()
            return True
        if not self.args.no_unlock and self.unlocker.try_unlock(img, ae):
            time.sleep(0.1)
            return True
        return False

    def _handle_prompt(self, img):
        if self.collapse.try_skip_prompt(img):
            self.buyer.forget_layout()   # the list may look different after a collapse
            return True
        return False

    def _check_waiting_prompt(self, img):
        """Nothing to buy for a while: maybe a collapse screen is waiting for input."""
        if self.no_rec_since is None:
            self.no_rec_since = time.time()
        elif time.time() - self.no_rec_since > 3 and time.time() - self.last_prompt_check > 3:
            self.last_prompt_check = time.time()
            self._handle_prompt(img)
