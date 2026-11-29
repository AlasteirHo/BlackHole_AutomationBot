import time

from . import layout
from .actions import CollapseHandler, FeedUnlocker, Researcher, UpgradeBuyer
from .calibration import calibrate_and_save
from .controls import Controls
from .logger import log
from .parsing import norm
from .ocr import OcrReader
from .screens import CenterScreen, FeedSourcesPanel, ResearchScreen, TopBar, UpgradePanel
from .state import StateStore
from .window import GameWindow

AE_READ_EVERY = 2.0   # seconds between AE reads for the buyer's burst size
CALIBRATE_RETRY = 10.0   # seconds between calibration attempts while the main screen isn't showing
# Compact layout (small windows show one side panel at a time):
FEED_LOOK_EVERY = 30.0   # switch to Feed Sources this often to look for an unlock button
FEED_MIN_GAP = 10.0      # ...and never more often than this, even when AE reaches the unlock price
PANEL_SWITCH = 1.0       # seconds for a side panel to slide in


class Bot:
    """Builds the screen readers and actions, then runs the main loop that decides what to do next."""

    def __init__(self, args):
        self.args = args
        self.win = GameWindow(background=not args.foreground)
        layout.load()   # positions found on earlier runs, per window size (layout.json)
        if getattr(args, "recalibrate", False):
            layout.forget(*self.win.client_size())
        ocr = OcrReader()
        self.ocr = ocr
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
        self.last_ae_read = 0.0
        self.last_calibration_try = 0.0
        self.last_feed_visit = 0.0
        self.last_upgrades_reopen = 0.0

    def run(self):
        log("Running. F8 = pause/resume, F10 = quit.")
        self._check_layout(force=True)
        self.buyer.prepare()
        while self.controls.poll():
            if self.controls.paused:
                time.sleep(0.1)
                continue

            img = self.win.capture()
            if img is None:
                time.sleep(0.5)   # minimised
                continue
            if not layout.is_calibrated(*img.size) and self._check_layout():
                self.buyer.forget_layout()   # list positions learned at the old size are no use now
                continue

            # Rare things (research, skip prompt, unlocks) are only checked every few seconds.
            if time.time() - self.last_rare_check > self.args.unlock_every:
                self.last_rare_check = time.time()
                if self._rare_checks(img):
                    continue

            # Keep the buyer's idea of AE fresh: it decides how many times to click from it.
            if time.time() - self.last_ae_read > AE_READ_EVERY:
                self.last_ae_read = time.time()
                ae = self.top_bar.read_ae(img)
                if ae is not None:
                    self.buyer.ae = ae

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

    def _check_layout(self, force=False):
        """Make sure the current window size has a calibrated layout: on the first run, after the window
        is resized, or with --recalibrate. Needs the main screen, so retries every few seconds until it
        shows. Returns True if it calibrated just now."""
        w, h = self.win.client_size()
        if layout.is_calibrated(w, h):
            return False
        if not force and time.time() - self.last_calibration_try < CALIBRATE_RETRY:
            return False
        self.last_calibration_try = time.time()
        log(f"Finding the screen layout for {w}x{h} (first run at this window size)")
        return calibrate_and_save(self.win, self.ocr)

    def _rare_checks(self, img):
        """Research, collapse screens and unlocks. Returns True if one of them acted."""
        ae, curv = self.top_bar.read(img)
        if ae is not None:
            self.buyer.ae = ae   # lets the buyer click several times when AE has piled up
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
        if not self.args.no_unlock and self._try_unlock(img, ae):
            time.sleep(0.1)
            return True
        return False

    def _try_unlock(self, img, ae):
        """Look for an affordable feed-source unlock. In the compact layout the Feed Sources panel is hidden
        behind the Upgrades panel, so switch to it only when it's worth it, then switch back."""
        lay = layout.for_img(img)
        if not lay.compact:
            return self.unlocker.try_unlock(img, ae)
        if not (lay.feed_toggle and lay.upgrades_toggle):
            return False
        since = time.time() - self.last_feed_visit
        seen = self.unlocker.seen_cost
        affordable = seen is not None and ae is not None and ae >= seen
        if since < FEED_MIN_GAP or not (affordable or since > FEED_LOOK_EVERY):
            return False
        self.last_feed_visit = time.time()
        self.win.click(*self._toggle(img, "feedsources"))
        time.sleep(PANEL_SWITCH)
        shot = self.win.capture()
        try:
            return shot is not None and self.unlocker.try_unlock(shot, ae)
        finally:
            back = self.win.capture()   # back to buying upgrades
            self.win.click(*self._toggle(back if back is not None else img, "upgrades"))
            time.sleep(PANEL_SWITCH)

    def _toggle(self, img, key):
        """Where the bottom-of-screen panel button is right now. It moves when the middle card changes height
        (e.g. when a collapse is near), so read it each time; the calibrated spot is only a fallback."""
        W, H = img.size
        region = (int(W * 0.2), int(H * 0.6), int(W * 0.8), H)
        for b in self.ocr.read(img.crop(region), offset=region[:2]):
            name = norm(b.text)
            if name == key or (key == "feedsources" and name in ("feed", "feedsources")):
                return b.cx, b.cy
        lay = layout.for_img(img)
        return lay.upgrades_toggle if key == "upgrades" else lay.feed_toggle

    def _reopen_upgrades(self, img):
        """Compact layout: if the Upgrades panel got closed (e.g. you switched panels), open it again."""
        lay = layout.for_img(img)
        if not (lay.compact and lay.upgrades_toggle) or time.time() - self.last_upgrades_reopen < 5:
            return False
        panel = self.upgrades.read(img)
        if any(norm(b.text) == "upgrades" and b.cy < img.height * 0.4 for b in panel.boxes):
            return False   # it's open; something else is hiding the Best AE Buy box
        self.last_upgrades_reopen = time.time()
        log("The Upgrades panel is closed: opening it")
        self.win.click(*self._toggle(img, "upgrades"))
        time.sleep(PANEL_SWITCH)
        return True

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
            if not self._handle_prompt(img):
                self._reopen_upgrades(img)
