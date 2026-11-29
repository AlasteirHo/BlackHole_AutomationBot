"""Paths and tuning constants shared by the whole bot."""
import os

PACKAGE_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT_DIR = os.path.dirname(PACKAGE_DIR)   # runtime files live in the project folder
LOG_FILE = os.path.join(ROOT_DIR, "bot.log")
STATE_FILE = os.path.join(ROOT_DIR, "state.json")
STOP_FILE = os.path.join(ROOT_DIR, "STOP")
DEBUG_DIR = os.path.join(ROOT_DIR, "debug")

EXE_KEYWORD = "grow a black hole"
REF_WIDTH = 1389.0     # window width the pixel offsets in screens/ were measured at
SCROLL_SETTLE = 0.3    # seconds to wait for the list's smooth scroll to finish
MAX_SCROLL_STEPS = 12  # per tab, per sweep
