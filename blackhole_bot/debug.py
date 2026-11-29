"""Troubleshooting pictures saved to the debug/ folder.

Nothing is written unless the bot runs with --debug (enable() is called then), so a normal run does
not keep writing images to the disk."""
import os
import time

from PIL import ImageDraw

from .config import DEBUG_DIR

ENABLED = False


def enable():
    global ENABLED
    ENABLED = True


def save_half(img, name):
    """Save a half-size copy of a capture as debug/<name>."""
    if not ENABLED:
        return
    os.makedirs(DEBUG_DIR, exist_ok=True)
    img.resize((img.width // 2, img.height // 2)).save(os.path.join(DEBUG_DIR, name))


def save_annotated(img, panel, rec, target, tag):
    """Full capture with every OCR box, the list bounds and the click target drawn on it (--debug)."""
    if not ENABLED:
        return
    os.makedirs(DEBUG_DIR, exist_ok=True)
    im = img.copy()
    d = ImageDraw.Draw(im)
    for b in panel.boxes:
        d.rectangle((b.x0, b.y0, b.x1, b.y1), outline=(0, 255, 0))
    d.line((panel.list_left, panel.list_top, im.width, panel.list_top), fill=(0, 128, 255), width=2)
    d.line((panel.list_left, panel.list_bottom, im.width, panel.list_bottom), fill=(0, 128, 255), width=2)
    if target:
        x, y = target
        d.ellipse((x - 10, y - 10, x + 10, y + 10), outline=(255, 0, 0), width=3)
    d.text((10, 10), f"{tag}: {rec}", fill=(255, 255, 0))
    im.save(os.path.join(DEBUG_DIR, time.strftime("%H%M%S_") + tag + ".png"))


def save_sweep(step, img, panel):
    """Keep the frames of the latest failed search step (right panel only) for troubleshooting."""
    if not ENABLED:
        return
    try:
        os.makedirs(DEBUG_DIR, exist_ok=True)
        img.crop((int(panel.panel_x0), 0, img.width, img.height)).save(os.path.join(DEBUG_DIR, f"sweep_{step}.png"))
        lx = panel.label_column_x()
        gold = panel.gold_rows()
        with open(os.path.join(DEBUG_DIR, f"sweep_{step}.txt"), "w", encoding="utf-8") as f:
            f.write(f"list {panel.list_top:.0f}-{panel.list_bottom:.0f} label_x {lx} gold {gold}\n")
            for b in sorted(panel.boxes, key=lambda b: b.cy):
                f.write(f"{b.text!r} x0={b.x0:.0f} cy={b.cy:.0f}\n")
    except Exception:
        pass
