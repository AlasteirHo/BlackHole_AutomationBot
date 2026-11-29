import os
import time

import win32api
import win32con

from .config import STOP_FILE
from .logger import log


class Controls:
    """F8 = pause / resume and F10 = quit (from any window), plus the STOP file."""

    def __init__(self, stop_file=STOP_FILE):
        self.stop_file = stop_file
        self.paused = False
        self.last_stop_check = 0.0

    def poll(self):
        """Handle hotkeys and the STOP file. Returns False when the bot should quit."""
        if win32api.GetAsyncKeyState(win32con.VK_F10) & 1:
            log("Quit.")
            return False
        if win32api.GetAsyncKeyState(win32con.VK_F8) & 1:
            self.paused = not self.paused
            log("Paused." if self.paused else "Resumed.")
        if time.time() - self.last_stop_check > 2:
            self.last_stop_check = time.time()
            if self._stop_requested():
                return False
        return True

    def _stop_requested(self):
        if not os.path.exists(self.stop_file):
            return False
        try:
            os.remove(self.stop_file)
        except OSError:
            pass
        log("STOP file found, quitting.")
        return True
