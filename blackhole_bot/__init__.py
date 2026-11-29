"""
Auto-buyer for "How To Grow A Black Hole" (Windows).

What it does, several times a second:
  1. Captures the game window (works while the window is behind other windows,
     as long as it is not minimised).
  2. OCRs only the small "BEST AE BUY" box. The game only fills it when you
     can afford the item, so anything showing there is bought immediately.
  3. Unlocks the next feed source (left panel "Unlock for N") as soon as it is
     affordable, since a new source is worth more than a single upgrade level.
  4. Finds that exact row in the Upgrades list
     (scrolling the list / switching the Feed Sources / Black Hole tab if needed)
     and clicks its cost button once, in 1x buy mode.
  5. Whenever your Curvature goes up (e.g. after a collapse), opens Curvature
     Research, goes through every section and buys each item whose cost is
     less than or equal to the Curvature you have; anything dearer is skipped.
  6. When the collapse animation shows a skip prompt, holds the left mouse
     button to skip it. (The game collapses by itself; --collapse also makes
     the bot click the Collapse button.)

It only reads pixels and sends mouse messages to the game window. It never
touches the game's files or memory. "LEVEL ALL" is never clicked.

Hotkeys (work from any window):  F8 = pause / resume,  F10 = quit.
Also: a file named STOP in the project folder makes it quit. Log: bot.log

Run it from VS Code (F5, see README.md) or from a terminal:
    python -m blackhole_bot                # run it (background clicks)
    python -m blackhole_bot --foreground   # if background clicks are ignored
    python -m blackhole_bot --debug        # also saves annotated captures to ./debug
    python -m blackhole_bot --no-unlock    # never unlock feed sources
    python -m blackhole_bot --no-research  # never spend Curvature

Package layout:
    screens/   read one part of the game's screen into plain data (no clicking)
    actions/   one class per job: buying upgrades, unlocking, research, collapse screens
    bot.py     the main loop that ties them together
"""
