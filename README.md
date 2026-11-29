# Black Hole Bot

An auto-buyer for the Windows game **How To Grow A Black Hole**. It reads the game window with OCR and clicks for you:

- Buys whatever the game shows in its **BEST AE BUY** box (always in 1x mode; **LEVEL ALL** is never clicked).
- Unlocks the next feed source as soon as you can afford it.
- After a collapse, spends Curvature in **Curvature Research** on every item you can afford.
- Gets through the collapse screens: holds the mouse on the skip prompt and presses **CONTINUE**.

It only reads pixels from the game window and sends mouse messages to it. It never touches the game's files or memory.
By default the clicks are sent in the background, so the game can sit behind other windows (it just can't be minimised).

## Requirements

- Windows 10 or 11
- Python 3.10 or newer ([python.org](https://www.python.org/downloads/), or Miniconda/Anaconda)
- [Visual Studio Code](https://code.visualstudio.com/) with the **Python** extension (VS Code offers to install it when you open the folder)

## Running it from VS Code

1. Open this folder in VS Code (**File → Open Folder…**).
2. Start the game.
3. Open the **Run and Debug** view (`Ctrl+Shift+D`), choose a configuration and press **F5**.
   `Ctrl+F5` runs it without the debugger attached.

On the first launch VS Code creates a virtual environment in `.venv` and installs the packages from `requirements.txt`. This can take a minute. Later launches skip that step unless `requirements.txt` has changed.

| Configuration | What it does |
| --- | --- |
| **Bot: run** | Runs the bot with background clicks. |
| **Bot: run (foreground clicks)** | Uses real mouse clicks. Try this if the game ignores background clicks. The game has to be visible. |
| **Bot: run + debug screenshots** | Also saves annotated screenshots of each purchase to `debug/`. |
| **Bot: custom arguments** | Asks you for the command-line options (see below). |

The output appears in VS Code's terminal and is also written to `bot.log`.

To rebuild the environment, run **Terminal → Run Task… → Reinstall Python packages**.

## Controls

| Key / file | Effect |
| --- | --- |
| `F8` | Pause / resume (works from any window) |
| `F10` | Quit (works from any window, so it also quits the bot if you press it to *step over* in the VS Code debugger) |
| a file named `STOP` in this folder | Bot quits |

## Command-line options

```
--foreground     use real mouse clicks (the cursor goes back where it was after each click)
--debug          save annotated screenshots to ./debug
--no-unlock      never unlock feed sources
--no-research    never spend Curvature
--collapse       also hold the Collapse button (off by default: the game collapses by itself)
--interval S     seconds between checks when nothing is showing (default 0.1)
--after-buy S    pause after a purchase (default 0.08)
--unlock-every S seconds between skip-prompt / research / unlock checks (default 5)
```

## How it works

Everything is in [`blackhole_bot.py`](blackhole_bot.py). The bot has no access to the game's internal data. It works out what's on screen the way a person would: by looking at it.

### 1. Seeing the game

- **Finding the window.** At startup it lists every visible window and picks the largest one owned by a process whose `.exe` name contains "grow a black hole".
- **Capturing it.** Each pass of the loop takes a screenshot of the window with the Windows `PrintWindow` call, which also works when other windows cover the game. If that returns a black frame (some renderers do), it grabs the screen area instead, which needs the game to be visible. A minimised game draws nothing, so the bot waits.
- **Reading text.** Text is read with [RapidOCR](https://github.com/RapidAI/RapidOCR), an OCR engine that runs offline on the CPU. To keep it fast, the bot only reads the part of the screen it needs: the right-hand Upgrades panel, the left Feed Sources panel, the top resource bar, or the middle of the screen. Small crops are enlarged 2x first, which makes the game's thin font easier to read.
- **Reading numbers.** Prices such as `8.53K`, `1.2M`, `3.4e5` or `2 Qa` are converted to plain numbers. The suffixes go up to `Dc` (10^33).
- **Any window size.** Screen areas are given as fractions of the window size. Pixel offsets were measured on a 1389-pixel-wide window and are scaled to the real width, so the bot works at any resolution. It also tells Windows it handles display scaling itself, so coordinates are real pixels.

### 2. The main loop

The loop runs many times a second. Each pass:

1. Checks the `F8` / `F10` hotkeys. Every 2 seconds it also looks for a `STOP` file and checks whether the script was edited.
2. Takes a screenshot.
3. Every 5 seconds (`--unlock-every`), does the less frequent checks, in this order:
   - reads Accretion Energy (AE) and Curvature from the top bar;
   - **research**, if Curvature has gone up since the last research visit;
   - **collapse screens**, if a skip or continue prompt is showing;
   - **collapse button**, only with `--collapse`;
   - **unlocking a feed source**, if one is affordable.
4. **Fast path:** buys the highlighted upgrade straight from the pixels (below).
5. **Slow path:** reads the Best AE Buy box, finds that row in the list and clicks it.

### 3. Buying the Best AE Buy

The game picks the best-value upgrade itself and shows it in the **BEST AE BUY** box, but only when you can afford it. So the bot doesn't need to work out values: if the box shows something, it buys it.

**Slow path.** This is used the first time, and whenever the fast path can't see the highlight:

1. **Read the box.** The bot reads the bottom-right corner of the Upgrades panel. It takes the first two words under the "BEST AE BUY" heading as the item's name, and the number as its cost. For example, it reads `Gravel / Rate (2,050 AE)` or `Capture Radius / Accretion (134 AE)`.
2. **Find the row.** It reads the whole Upgrades panel. The list runs from just under the `1x 3x 5x MAX` buttons to just above `RUN MODIFIERS`. It looks for the row in three ways, in this order:
   1. **The gold bar.** The game marks its recommended row with a thin vertical gold bar. The bot looks for gold-coloured pixels in a narrow strip left of the row labels, at least 26 px tall. Wide gold areas are ignored, because those are the game's flying light streaks. If exactly one bar is found, that's the row.
   2. **Names.** It finds the group heading (such as `Gravel`) and then the row name (such as `Rate`) below it, before the next heading. Black Hole upgrades are named the other way round (upgrade first, then group), so both orders are tried. Names that wrap onto two lines, such as "CAPTURE / RADIUS", are joined first.
   3. **Heading off the top.** If the group's heading has scrolled out of view, the bot uses the known order of feed sources (Dust, Sand, Gravel, Pebbles, …) to work out which group the rows at the top of the list belong to.
3. **Scroll or switch tabs if needed.** If the row isn't visible, it scrolls down one notch and looks again. If that fails, it searches the tabs. It tries **Feed Sources** first for `Mass` / `Rate` / `Yield` items and **Black Hole** first for everything else. On each tab it scrolls to the top, then works down in small steps (at most 12). It stops when the list stops moving or when the Best AE Buy box changes, for example because the game's own AUTO-BUY bought the item first. If the row still can't be found, it saves a screenshot to `debug/not_found_N.png`.
4. **Click.** It clicks the price button on that row. At startup it selects the `1x` buy mode, so each click buys one level.

**Fast path.** After the first successful purchase, the bot remembers where the list is and where the price buttons are. On later passes it only looks for the gold bar in the screenshot. If exactly one is visible, it clicks the price at that height straight away, without any OCR. That's the reason it can buy several upgrades a second. After a collapse it forgets the layout and learns it again.

### 4. Unlocking feed sources

A new feed source is worth more than one upgrade level, so unlocking comes first. The bot reads the left Feed Sources panel for an `Unlock for N` button. If your AE is at least `N`, it clicks it. If no unlock button is visible, the next locked source may be further down the list. So every 20 seconds it scrolls the left panel down a little, or back to the top if the panel didn't change.

### 5. Curvature Research

Research is checked when the Curvature in the top bar is higher than what was left after the last visit. That value is saved in `state.json`, so it survives restarts. On each visit the bot:

1. Clicks **Curvature Research** and reads "N available to spend". If that number is a single digit, which the OCR often misses, it re-reads just that spot.
2. Goes through each section tab: All, Array Architecture, Horizon Physics, Collapse Engineering, Operations. On each tab it reads the cost labels on the map (`N Curvature`) and clicks the cheapest item it can afford and hasn't tried yet.
3. Reads the details panel. The **Purchase for N** button only appears when you can afford the item. If the description is long, the button can be below the edge, so the bot scrolls the panel down. It checks the real price on the button before clicking, and skips items that cost more than you have.
4. Repeats while something still fits (up to 10 buys per section), then closes the screen with the X in the top-right corner and saves the Curvature left over.

### 6. Collapse screens

The game collapses by itself, and the bot gets through the screens that follow:

- **"Hold to skip".** It holds the left mouse button in the middle of the window for 3 seconds, then checks again. It tries up to 5 times.
- **"Collapse complete" / "Click to continue".** It clicks the **CONTINUE** button, or the middle of the screen if it can't find the button.

These prompts are checked every 5 seconds, and also after the Best AE Buy box has been empty for 3 seconds, since an empty box often means a collapse screen is waiting.
With `--collapse`, the bot also holds the **Collapse** button itself (the button needs a press-and-hold, not a click). If the button is still there after 3 tries, it waits 2 minutes before trying again.

### 7. Clicking without taking over your mouse

The game is built on Chromium (Electron), which takes mouse input on an inner window of class `Chrome_RenderWidgetHostHWND`.

- **Background mode (default).** The bot posts mouse messages (`WM_MOUSEMOVE`, `WM_LBUTTONDOWN`, `WM_LBUTTONUP`) straight to that inner window. Your real cursor doesn't move, and the game doesn't need to be in front. Scroll-wheel messages are sent the same way. At startup the bot scrolls the list down and up to test which window accepts them.
- **Foreground mode (`--foreground`).** The bot moves the real cursor, clicks, and puts the cursor back where it was. Use this if the game ignores background clicks.

### 8. Restarting after edits

When the bot is started with `run_bot.bat`, saving a change to `blackhole_bot.py` makes it exit with code 3, and the batch file starts the new version. When it's started from VS Code, it only logs that the file changed. Restart it with F5.

### Code map

| Part of `blackhole_bot.py` | What it does |
| --- | --- |
| `strict_amount`, `SUFFIXES` | Turns OCR text like `8.53K` into numbers |
| `Reader` | OCR wrapper: enlarges small crops, returns text boxes in window coordinates |
| `GameWindow` | Finds the game, takes screenshots, sends clicks, holds and scrolls |
| `read_best_buy_fast`, `read_best_buy` | Reads the BEST AE BUY box |
| `read_panel`, `locate_row`, `find_gold_rows` | Reads the Upgrades list and finds the recommended row |
| `read_top_bar` | Reads Accretion Energy and Curvature |
| `read_unlock` | Finds the "Unlock for N" button |
| `read_research_screen` | Reads the Curvature Research screen: available Curvature, tabs, item costs, buy button |
| `Bot.run` | The main loop |
| `Bot.buy`, `Bot.find_target`, `Bot.sweep` | Buying, with scrolling and tab switching |
| `Bot.do_research` | Spends Curvature |
| `Bot.try_skip_prompt`, `Bot.skip_animation`, `Bot.try_collapse` | Collapse screens |
| `check_control` | `STOP` file and restart after edits |

## Running it without VS Code

Double-click `run_bot.bat`. It uses the same `.venv` as VS Code and creates it if needed. You can also pass options: `run_bot.bat --foreground`.

### Setting up the virtual environment by hand

The bot always runs from the virtual environment in `.venv`. When it starts, it logs which one it's using, and it warns if it isn't in one.
VS Code and `run_bot.bat` create the environment for you. To do it yourself in PowerShell:

```powershell
py -3 -m venv .venv                  # or: python -m venv .venv
.\.venv\Scripts\Activate.ps1         # if scripts are blocked: Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
pip install -r requirements.txt
python blackhole_bot.py
```

Run `deactivate` to leave the environment. To start from scratch, delete the `.venv` folder and run the steps again.

## Files the bot creates

These are listed in `.gitignore`, so they stay out of the repository:

- `bot.log`: the run log
- `state.json`: how much Curvature was left after the last research visit
- `debug/`: screenshots from failed searches, collapse screens and `--debug`

## Disclaimer

This is an unofficial development by me and isn't affiliated with the game's developers. Use it at your own risk, it is just purely an automation project for fun.

## License

Released under the [MIT License](LICENSE).
