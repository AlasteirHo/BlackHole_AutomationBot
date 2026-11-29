import time

from .config import LOG_FILE


def log(msg):
    """Print a timestamped line and append it to bot.log."""
    line = time.strftime("[%H:%M:%S] ") + msg
    print(line, flush=True)
    try:
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass
