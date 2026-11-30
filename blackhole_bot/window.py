import ctypes
import os
import sys
import time
from ctypes import wintypes

import numpy as np
from PIL import Image, ImageGrab

import win32api
import win32con
import win32gui
import win32ui

from . import layout
from .config import EXE_KEYWORD
from .logger import log



def enable_dpi_awareness():
    """Coordinates must be real pixels, not DPI-scaled ones. Call before touching any window."""
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def _exe_path(hwnd):
    pid = wintypes.DWORD()
    ctypes.windll.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    h = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid.value)  # QUERY_LIMITED_INFORMATION
    if not h:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(1024)
        if ctypes.windll.kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            return buf.value.lower()
        return ""
    finally:
        ctypes.windll.kernel32.CloseHandle(h)


class GameWindow:
    """The game's window: screenshots, clicks, mouse holds and scrolling.

    In background mode input is posted as window messages, so the real cursor never moves.
    In foreground mode the real cursor is used and put back afterwards.
    """

    def __init__(self, background=True):
        self.hwnd = self._find()
        self.background = background
        self.wheel_via = "top"   # which window gets wheel messages: "top" (top-level) or "render" (input window)
        self._last_target = None
        target = self.target
        w, h = self.client_size()
        log(f"Found game window ({w}x{h}), input mode: {'background' if background else 'foreground'}, "
            f"input target class: {win32gui.GetClassName(target)}, main class: {win32gui.GetClassName(self.hwnd)}")

    @property
    def target(self):
        """Window that gets background clicks. Looked up every time: the game can create its inner
        input window after the bot has started."""
        if not self.background:
            return self.hwnd
        t = self._input_target()
        if self._last_target is not None and t != self._last_target:
            log(f"Game input window changed: now sending clicks to {win32gui.GetClassName(t)}")
        self._last_target = t
        return t

    @staticmethod
    def _find():
        found = []

        def cb(h, _):
            if win32gui.IsWindowVisible(h) and EXE_KEYWORD in os.path.basename(_exe_path(h)):
                l, t, r, b = win32gui.GetClientRect(h)
                found.append(((r - l) * (b - t), h))
            return True

        win32gui.EnumWindows(cb, None)
        if not found:
            sys.exit("Game window not found. Start How To Grow A Black Hole first.")
        return max(found)[1]   # biggest window of the game process

    def _input_target(self):
        """Chromium/Electron games take mouse input on an inner render window."""
        kids = []

        def cb(h, _):
            if win32gui.GetClassName(h) == "Chrome_RenderWidgetHostHWND":
                kids.append(h)
            return True

        try:
            win32gui.EnumChildWindows(self.hwnd, cb, None)
        except Exception:
            pass
        return kids[0] if kids else self.hwnd

    def client_size(self):
        l, t, r, b = win32gui.GetClientRect(self.hwnd)
        return r - l, b - t

    def capture(self):
        if win32gui.IsIconic(self.hwnd):
            return None   # minimised: the game is not drawing anything
        w, h = self.client_size()
        if w < 200 or h < 200:
            return None
        hwnd_dc = win32gui.GetDC(self.hwnd)
        src = win32ui.CreateDCFromHandle(hwnd_dc)
        mem = src.CreateCompatibleDC()
        bmp = win32ui.CreateBitmap()
        bmp.CreateCompatibleBitmap(src, w, h)
        mem.SelectObject(bmp)
        ok = ctypes.windll.user32.PrintWindow(self.hwnd, mem.GetSafeHdc(), 3)  # CLIENTONLY|RENDERFULLCONTENT
        info = bmp.GetInfo()
        img = Image.frombuffer("RGB", (info["bmWidth"], info["bmHeight"]),
                               bmp.GetBitmapBits(True), "raw", "BGRX", 0, 1)
        win32gui.DeleteObject(bmp.GetHandle())
        mem.DeleteDC()
        src.DeleteDC()
        win32gui.ReleaseDC(self.hwnd, hwnd_dc)
        if not ok or np.asarray(img).mean() < 1.0:
            # Some renderers return a black frame; fall back to the screen (window must be visible).
            x, y = win32gui.ClientToScreen(self.hwnd, (0, 0))
            img = ImageGrab.grab(bbox=(x, y, x + w, y + h), all_screens=True)
        return img

    def _points(self, x, y):
        target = self.target
        sx, sy = win32gui.ClientToScreen(self.hwnd, (int(x), int(y)))
        tx, ty = win32gui.ScreenToClient(target, (sx, sy))
        return target, sx, sy, tx, ty

    def click(self, x, y):
        target, sx, sy, tx, ty = self._points(x, y)
        if self.background:
            lp = win32api.MAKELONG(tx & 0xFFFF, ty & 0xFFFF)
            win32gui.PostMessage(target, win32con.WM_MOUSEMOVE, 0, lp)
            time.sleep(0.01)
            win32gui.PostMessage(target, win32con.WM_LBUTTONDOWN, win32con.MK_LBUTTON, lp)
            time.sleep(0.02)
            win32gui.PostMessage(target, win32con.WM_LBUTTONUP, 0, lp)
            self._park(target)
        else:
            old = win32api.GetCursorPos()
            win32api.SetCursorPos((sx, sy))
            time.sleep(0.03)
            win32api.mouse_event(win32con.MOUSEEVENTF_LEFTDOWN, 0, 0)
            time.sleep(0.04)
            win32api.mouse_event(win32con.MOUSEEVENTF_LEFTUP, 0, 0)
            time.sleep(0.03)
            win32api.SetCursorPos(old)

    def mouse_down(self, x, y):
        target, sx, sy, tx, ty = self._points(x, y)
        if self.background:
            lp = win32api.MAKELONG(tx & 0xFFFF, ty & 0xFFFF)
            win32gui.PostMessage(target, win32con.WM_MOUSEMOVE, 0, lp)
            time.sleep(0.03)
            win32gui.PostMessage(target, win32con.WM_LBUTTONDOWN, win32con.MK_LBUTTON, lp)
        else:
            self._saved_cursor = win32api.GetCursorPos()
            win32api.SetCursorPos((sx, sy))
            time.sleep(0.03)
            win32api.mouse_event(win32con.MOUSEEVENTF_LEFTDOWN, 0, 0)

    def mouse_up(self, x, y):
        target, sx, sy, tx, ty = self._points(x, y)
        if self.background:
            lp = win32api.MAKELONG(tx & 0xFFFF, ty & 0xFFFF)
            win32gui.PostMessage(target, win32con.WM_LBUTTONUP, 0, lp)
            self._park(target)
        else:
            win32api.mouse_event(win32con.MOUSEEVENTF_LEFTUP, 0, 0)
            time.sleep(0.03)
            win32api.SetCursorPos(getattr(self, "_saved_cursor", (sx, sy)))

    def drag(self, x, y_from, y_to, steps=3):
        """Press at (x, y_from), move straight to (x, y_to) and release (e.g. a scrollbar thumb)."""
        target, sx, sy, tx, ty = self._points(x, y_from)
        if self.background:
            def lp(y):
                return win32api.MAKELONG(tx & 0xFFFF, self._points(x, y)[4] & 0xFFFF)
            win32gui.PostMessage(target, win32con.WM_MOUSEMOVE, 0, lp(y_from))
            time.sleep(0.02)
            win32gui.PostMessage(target, win32con.WM_LBUTTONDOWN, win32con.MK_LBUTTON, lp(y_from))
            time.sleep(0.02)
            for i in range(1, steps + 1):
                win32gui.PostMessage(target, win32con.WM_MOUSEMOVE, win32con.MK_LBUTTON,
                                     lp(y_from + (y_to - y_from) * i / steps))
                time.sleep(0.01)
            win32gui.PostMessage(target, win32con.WM_LBUTTONUP, 0, lp(y_to))
            self._park(target)
        else:
            old = win32api.GetCursorPos()
            win32api.SetCursorPos((sx, sy))
            time.sleep(0.03)
            win32api.mouse_event(win32con.MOUSEEVENTF_LEFTDOWN, 0, 0)
            for i in range(1, steps + 1):
                time.sleep(0.01)
                win32api.SetCursorPos((sx, int(sy + (y_to - y_from) * i / steps)))
            time.sleep(0.02)
            win32api.mouse_event(win32con.MOUSEEVENTF_LEFTUP, 0, 0)
            time.sleep(0.03)
            win32api.SetCursorPos(old)

    def _park(self, target):
        """Move the background mouse to an empty spot (beside the Upgrades heading). Otherwise the game
        thinks the pointer is still resting on whatever was last clicked or scrolled, and shows its
        tooltip, which can cover the tab buttons."""
        w, h = self.client_size()
        _, _, _, tx, ty = self._points(*layout.get(w, h).park)
        win32gui.PostMessage(target, win32con.WM_MOUSEMOVE, 0, win32api.MAKELONG(tx & 0xFFFF, ty & 0xFFFF))

    def scroll(self, x, y, notches):
        """notches > 0 scrolls down, < 0 scrolls up."""
        target, sx, sy, tx, ty = self._points(x, y)
        step = -120 if notches > 0 else 120
        if self.background:
            win32gui.PostMessage(target, win32con.WM_MOUSEMOVE, 0,
                                 win32api.MAKELONG(tx & 0xFFFF, ty & 0xFFFF))
            wheel_to = self.hwnd if self.wheel_via == "top" else target
            for _ in range(abs(notches)):
                wp = (step & 0xFFFF) << 16
                lp = win32api.MAKELONG(sx & 0xFFFF, sy & 0xFFFF)
                win32gui.PostMessage(wheel_to, win32con.WM_MOUSEWHEEL, wp, lp)
                time.sleep(0.05)
            self._park(target)
        else:
            old = win32api.GetCursorPos()
            win32api.SetCursorPos((sx, sy))
            for _ in range(abs(notches)):
                win32api.mouse_event(win32con.MOUSEEVENTF_WHEEL, 0, 0, step, 0)
                time.sleep(0.02)
            win32api.SetCursorPos(old)
