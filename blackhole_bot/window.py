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
        self.target = self._input_target() if background else self.hwnd
        self.wheel_target = None   # None = top-level window
        w, h = self.client_size()
        log(f"Found game window ({w}x{h}), input mode: {'background' if background else 'foreground'}, "
            f"input target class: {win32gui.GetClassName(self.target)}, main class: {win32gui.GetClassName(self.hwnd)}")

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
        sx, sy = win32gui.ClientToScreen(self.hwnd, (int(x), int(y)))
        tx, ty = win32gui.ScreenToClient(self.target, (sx, sy))
        return sx, sy, tx, ty

    def click(self, x, y):
        sx, sy, tx, ty = self._points(x, y)
        if self.background:
            lp = win32api.MAKELONG(tx & 0xFFFF, ty & 0xFFFF)
            win32gui.PostMessage(self.target, win32con.WM_MOUSEMOVE, 0, lp)
            time.sleep(0.03)
            win32gui.PostMessage(self.target, win32con.WM_LBUTTONDOWN, win32con.MK_LBUTTON, lp)
            time.sleep(0.04)
            win32gui.PostMessage(self.target, win32con.WM_LBUTTONUP, 0, lp)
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
        sx, sy, tx, ty = self._points(x, y)
        if self.background:
            lp = win32api.MAKELONG(tx & 0xFFFF, ty & 0xFFFF)
            win32gui.PostMessage(self.target, win32con.WM_MOUSEMOVE, 0, lp)
            time.sleep(0.03)
            win32gui.PostMessage(self.target, win32con.WM_LBUTTONDOWN, win32con.MK_LBUTTON, lp)
        else:
            self._saved_cursor = win32api.GetCursorPos()
            win32api.SetCursorPos((sx, sy))
            time.sleep(0.03)
            win32api.mouse_event(win32con.MOUSEEVENTF_LEFTDOWN, 0, 0)

    def mouse_up(self, x, y):
        sx, sy, tx, ty = self._points(x, y)
        if self.background:
            lp = win32api.MAKELONG(tx & 0xFFFF, ty & 0xFFFF)
            win32gui.PostMessage(self.target, win32con.WM_LBUTTONUP, 0, lp)
        else:
            win32api.mouse_event(win32con.MOUSEEVENTF_LEFTUP, 0, 0)
            time.sleep(0.03)
            win32api.SetCursorPos(getattr(self, "_saved_cursor", (sx, sy)))

    def scroll(self, x, y, notches):
        """notches > 0 scrolls down, < 0 scrolls up."""
        sx, sy, tx, ty = self._points(x, y)
        step = -120 if notches > 0 else 120
        if self.background:
            win32gui.PostMessage(self.target, win32con.WM_MOUSEMOVE, 0,
                                 win32api.MAKELONG(tx & 0xFFFF, ty & 0xFFFF))
            wheel_to = self.wheel_target or self.hwnd
            for _ in range(abs(notches)):
                wp = (step & 0xFFFF) << 16
                lp = win32api.MAKELONG(sx & 0xFFFF, sy & 0xFFFF)
                win32gui.PostMessage(wheel_to, win32con.WM_MOUSEWHEEL, wp, lp)
                time.sleep(0.05)
        else:
            old = win32api.GetCursorPos()
            win32api.SetCursorPos((sx, sy))
            for _ in range(abs(notches)):
                win32api.mouse_event(win32con.MOUSEEVENTF_WHEEL, 0, 0, step, 0)
                time.sleep(0.02)
            win32api.SetCursorPos(old)
