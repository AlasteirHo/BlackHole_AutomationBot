import time

from .. import debug
from ..logger import log
from ..parsing import norm
from ..screens import COLLAPSE_BUTTON


class CollapseHandler:
    """Gets through the collapse screens, and (with --collapse) presses the Collapse button itself."""

    def __init__(self, win, center):
        self.win = win
        self.center = center
        self.seen_collapse_text = set()
        self.collapse_fails = 0
        self.collapse_backoff_until = 0.0

    def try_skip_prompt(self, img):
        """Hold the mouse on a 'skip' prompt, press CONTINUE on 'Collapse complete'. Returns True if it acted."""
        boxes = self.center.read(img)
        words = [norm(b.text) for b in boxes]
        joined = " ".join(words)
        if any(k in joined for k in ("anywhere", "tocontinue", "continue")) and "skip" not in joined:
            debug.save_half(img, "continue_prompt.png")
            W, H = img.size
            # Click the CONTINUE button itself (the middle of the window is the dialog body).
            btn = next((b for b in boxes if norm(b.text) == "continue"), None) \
                or next((b for b in boxes if "continue" in norm(b.text)), None)
            x, y = (btn.cx, btn.cy) if btn else (W / 2, H / 2)
            log(f"Continue prompt showing: clicking {'CONTINUE' if btn else 'the middle of the screen'}")
            self.win.click(x, y)
            time.sleep(0.8)
            return True
        if not any("skip" in w for w in words):
            return False
        debug.save_half(img, "skip_prompt.png")
        log("Skip prompt showing: holding left click")
        self.skip_animation()
        return True

    def try_collapse(self, img):
        """Click the Collapse button as soon as it appears, then skip the animation. Returns True on success."""
        boxes = self.center.read(img)
        btn = next((b for b in boxes if COLLAPSE_BUTTON.match(norm(b.text))), None)
        if not btn:
            # Log any other 'collapse' wording once, so the button text can be confirmed.
            for b in boxes:
                t = norm(b.text)
                if "collapse" in t and t not in self.seen_collapse_text:
                    self.seen_collapse_text.add(t)
                    log(f"Saw text mentioning collapse (not clicked): '{b.text}'")
                    debug.save_half(img, f"collapse_text_{len(self.seen_collapse_text)}.png")
            return False
        debug.save_half(img, "collapse_button.png")
        if time.time() < self.collapse_backoff_until:
            return False
        log(f"Collapsing (clicking '{btn.text}')")
        self.win.click(btn.cx, btn.cy)
        time.sleep(1.5)
        after = self.win.capture()
        if after is not None:
            debug.save_half(after, "collapse_after.png")
            still = any(COLLAPSE_BUTTON.match(norm(b.text)) for b in self.center.read(after))
            if still:
                self.collapse_fails += 1
                log(f"Collapse button still there after clicking it (try {self.collapse_fails})")
                if self.collapse_fails >= 3:
                    self.collapse_backoff_until = time.time() + 120
                    self.collapse_fails = 0
                    log("Collapse: giving up for 2 minutes")
                return False
        self.collapse_fails = 0
        self.skip_animation()
        return True

    def skip_animation(self):
        """Hold the left mouse button in the middle of the window until the skip prompt is gone."""
        W, H = self.win.client_size()
        x, y = W / 2, H / 2
        for _ in range(5):
            self.win.mouse_down(x, y)
            time.sleep(3.0)
            self.win.mouse_up(x, y)
            time.sleep(1.0)
            img = self.win.capture()
            if img is None:
                continue
            words = " ".join(norm(b.text) for b in self.center.read(img))
            if "skip" not in words and "hold" not in words:
                log("Collapse animation skipped")
                return
        log("Hold-to-skip prompt still showing after 5 tries")
