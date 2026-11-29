"""Number parsing  ("8.53K", "2.05K", "166", "3.4e5", "1.2M") and text normalising."""
import re

SUFFIXES = {"": 1, "K": 1e3, "M": 1e6, "B": 1e9, "T": 1e12, "QA": 1e15, "QI": 1e18,
            "SX": 1e21, "SP": 1e24, "OC": 1e27, "NO": 1e30, "DC": 1e33}
_NUM = r"(\d+(?:\.\d+)?)(?:[eE]\+?(\d+))?\s*(K|M|B|T|QA|QI|SX|SP|OC|NO|DC)?"
NUM_RE = re.compile(_NUM, re.IGNORECASE)


def strict_amount(text):
    """Parse a box whose whole text is one amount (an icon glyph in front is ignored)."""
    if not text:
        return None
    t = text.replace(",", "").strip()
    t = re.sub(r"^[^\d]+", "", t)  # drop lightning icon / junk prefix
    m = NUM_RE.fullmatch(t)
    if not m:
        return None
    val = float(m.group(1))
    if m.group(2):
        val *= 10 ** int(m.group(2))
    return val * SUFFIXES[(m.group(3) or "").upper()]


def norm(text):
    return re.sub(r"[^a-z]", "", (text or "").lower())
