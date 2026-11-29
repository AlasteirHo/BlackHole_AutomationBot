import argparse
import sys
import traceback

from .logger import log
from .window import enable_dpi_awareness


def parse_args(argv=None):
    p = argparse.ArgumentParser(prog="python -m blackhole_bot",
                                description="Auto-buy the game's Best AE Buy recommendation.")
    p.add_argument("--foreground", action="store_true",
                   help="use real mouse clicks (cursor is restored after each click); game must be visible")
    p.add_argument("--interval", type=float, default=0.1,
                   help="seconds between checks when nothing is showing (default 0.1)")
    p.add_argument("--after-buy", type=float, default=0.08,
                   help="pause after a purchase so the game can refresh its pick (default 0.08)")
    p.add_argument("--unlock-every", type=float, default=5.0,
                   help="seconds between skip-prompt / research / unlock checks (default 5)")
    p.add_argument("--no-unlock", action="store_true", help="do not auto-unlock new feed sources")
    p.add_argument("--no-research", action="store_true", help="do not auto-buy Curvature Research")
    p.add_argument("--collapse", action="store_true",
                   help="also click the Collapse button (off by default: the game collapses by itself)")
    p.add_argument("--recalibrate", action="store_true",
                   help="find the screen layout again instead of using the one saved in layout.json")
    p.add_argument("--debug", action="store_true", help="save troubleshooting screenshots to ./debug (off by default to spare the disk)")
    return p.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    if args.debug:
        from . import debug
        debug.enable()   # only then are troubleshooting images written to debug/
    enable_dpi_awareness()
    from .bot import Bot   # imported after DPI awareness is set, before any window is touched

    log("Bot starting")
    if sys.prefix != sys.base_prefix:
        log(f"Python {sys.version.split()[0]}, virtual environment: {sys.prefix}")
    else:
        log(f"Warning: not running in a virtual environment ({sys.executable}). See README.md.")
    try:
        Bot(args).run()
    except SystemExit:
        raise
    except Exception:
        log("CRASH:\n" + traceback.format_exc())
        raise
