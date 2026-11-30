# Black Hole Bot

An auto-buyer for the Windows game [**How To Grow a Black Hole**](https://store.steampowered.com/app/4562150/How_To_Grow_a_Black_Hole/). It reads the game window with OCR and clicks for you:

- Buys whatever the game shows in its **BEST AE BUY** box (always in 1x mode; **LEVEL ALL** is never clicked).
- Unlocks the next feed source as soon as you can afford it.
- After a collapse, spends Curvature in **Curvature Research** on every item you can afford.
- Gets through the collapse screens: holds the mouse on the skip prompt and presses **CONTINUE**.

It only reads pixels from the game window and sends mouse messages to it. It never touches the game's files or memory.
By default the clicks are sent in the background, so the game can sit behind other windows (it just can't be minimised).

## Requirements

- [How To Grow a Black Hole](https://store.steampowered.com/app/4562150/How_To_Grow_a_Black_Hole/) on Steam, installed and running
- Windows 10 or 11
- Python 3.10 or newer ([python.org](https://www.python.org/downloads/), or Miniconda/Anaconda)
- [Visual Studio Code](https://code.visualstudio.com/) with the **Python** extension (VS Code offers to install it when you open the folder)

## Setup (once)

1. Open this folder in VS Code (**File → Open Folder…**).
2. Open a terminal in VS Code (**Terminal → New Terminal**, or `` Ctrl+` ``).
3. Create the virtual environment by pasting this into the terminal and pressing Enter:

   ```powershell
   python -m venv .venv
   ```

   If Windows says Python wasn't found, use `py -m venv .venv` instead, or the full path to your Python (for Miniconda: `& "$env:USERPROFILE\miniconda3\python.exe" -m venv .venv`).

4. Install the packages from `requirements.txt` into it by pasting this and pressing Enter:

   ```powershell
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt
   ```

   This can take a minute. Run the same command again whenever `requirements.txt` changes.

Steps 3 and 4 install everything into the `.venv` folder in the project, not into your main Python. The bot always runs from there.
When it starts, it logs which virtual environment it's using, and it warns if it isn't in one.
To start from scratch, delete the `.venv` folder and repeat steps 3 and 4.

## Running it

1. Start the game.
2. In VS Code, open the **Run and Debug** view (`Ctrl+Shift+D`), choose a configuration and press **F5**.
   `Ctrl+F5` runs it without the debugger attached.

| Configuration | What it does |
| --- | --- |
| **Bot: run** | Runs the bot with background clicks. |
| **Bot: run (foreground clicks)** | Uses real mouse clicks. Try this if the game ignores background clicks. The game has to be visible. |
| **Bot: run + debug screenshots** | Also saves annotated screenshots of each purchase to `debug/`. |
| **Bot: custom arguments** | Asks you for the command-line options (see below). |

The output appears in VS Code's terminal and is also written to `bot.log`.
You can also start it from the terminal: `.\.venv\Scripts\python.exe -m blackhole_bot`.

## Controls

| Key / file | Effect |
| --- | --- |
| `F8` | Pause / resume (works from any window) |
| `F10` | Quit (works from any window, so it also quits the bot if you press it to *step over* in the VS Code debugger) |
| a file named `STOP` in the project folder | Bot quits |

## Command-line options

```
--foreground     use real mouse clicks (the cursor goes back where it was after each click)
--debug          save troubleshooting screenshots to ./debug (nothing is saved without it)
--recalibrate    find the screen layout again instead of using the saved layout.json
--no-unlock      never unlock feed sources
--no-research    never spend Curvature
--collapse       also click the Collapse button (off by default: the game collapses by itself)
--interval S     seconds between checks when nothing is showing (default 0.1)
--after-buy S    pause after a purchase (default 0.08)
--unlock-every S seconds between skip-prompt / research / unlock checks (default 5)
```

## Project layout

The code is a Python package, `blackhole_bot/`, split by responsibility.
Classes in `screens/` only *read*: each turns one part of a screenshot into plain data.
Classes in `actions/` *act*: each does one job by reading screens and clicking.
`Bot` builds them all and runs the main loop that decides what happens next.

```
blackhole_bot/
├── __main__.py        entry point for `python -m blackhole_bot`
├── cli.py             command-line options, startup, crash logging
├── bot.py             Bot: builds the readers and actions, runs the main loop
├── config.py          file paths and tuning constants
├── controls.py        Controls: F8 / F10 hotkeys and the STOP file
├── window.py          GameWindow: finds the game, takes screenshots, clicks, holds, scrolls
├── ocr.py             OcrReader + Box: text recognition, results in window coordinates
├── parsing.py         turns OCR text like "8.53K" into numbers
├── state.py           StateStore: values kept between runs (state.json)
├── layout.py          Layout: where panels, readouts and buttons are for one window size (layout.json)
├── calibration.py     finds that layout on the first run at a window size
├── logger.py          log(): console + bot.log
├── debug.py           troubleshooting pictures in debug/
├── screens/           readers (no clicking)
│   ├── upgrades.py      UpgradePanel → Panel (upgrade list) and Recommendation (BEST AE BUY box)
│   ├── top_bar.py       TopBar: Accretion Energy and Curvature
│   ├── feed_sources.py  FeedSourcesPanel: the "Unlock for N" button
│   ├── research.py      ResearchScreen → ResearchView (Curvature Research overlay)
│   └── center.py        CenterScreen: collapse prompts and the Collapse button
└── actions/           one class per job
    ├── buyer.py         UpgradeBuyer: buys the Best AE Buy
    ├── unlocker.py      FeedUnlocker: unlocks feed sources
    ├── researcher.py    Researcher: spends Curvature
    └── collapse.py      CollapseHandler: collapse screens and the Collapse button
```

Each class gets what it needs through its constructor. For example, `UpgradeBuyer` is given a `GameWindow` and an `UpgradePanel`. So any part can be swapped or tested on its own, such as feeding a saved screenshot to a screen reader.

## How it works

The bot has no access to the game's internal data. It works out what's on screen the way a person would: by looking at it.

### 1. Seeing the game

- **Finding the window** (`GameWindow`). At startup it lists every visible window and picks the largest one owned by a process whose `.exe` name contains "grow a black hole".
- **Capturing it.** Each pass of the loop takes a screenshot of the window with the Windows `PrintWindow` call, which also works when other windows cover the game. If that returns a black frame (some renderers do), it grabs the screen area instead, which needs the game to be visible. A minimised game draws nothing, so the bot waits.
- **Reading text** (`OcrReader`). Text is read with [RapidOCR](https://github.com/RapidAI/RapidOCR), an OCR engine that runs offline on the CPU. To keep it fast, each screen reader only reads its own part of the screen: the right-hand Upgrades panel, the left Feed Sources panel, the top resource bar, or the middle of the screen. Small crops are enlarged 2x first, which makes the game's thin font easier to read.
- **Reading numbers** (`parsing.py`). Prices such as `8.53K`, `1.2M`, `3.4e5` or `2 Qa` are converted to plain numbers. The suffixes go up to `Dc` (10^33).
- **Any window size.** Screen areas are given as fractions of the window size. Pixel offsets were measured on a 1389-pixel-wide window and are scaled to the real width, so the bot works at any resolution. It also tells Windows it handles display scaling itself, so coordinates are real pixels.

### 2. The main loop (`Bot.run`)

The loop runs many times a second. Each pass:

1. Checks the `F8` / `F10` hotkeys. Every 2 seconds it also looks for a `STOP` file.
2. Takes a screenshot.
3. Every 5 seconds (`--unlock-every`), or every second while your AE covers the last unlock price it saw, does the less frequent checks, in this order:
   - reads Accretion Energy (AE) and Curvature from the top bar;
   - **unlocking a feed source**, if one is affordable;
   - **research**, if Curvature has gone up since the last research visit and something probably fits (see below);
   - **collapse screens**, if a skip or continue prompt is showing (only looked for while the Best AE Buy box is empty);
   - **collapse button**, only with `--collapse`.
4. **Fast path:** buys the highlighted upgrade straight from the pixels (below).
5. **Slow path:** reads the Best AE Buy box, finds that row in the list and clicks it.

### 3. Buying the Best AE Buy (`UpgradeBuyer`)

The game picks the best-value upgrade itself and shows it in the **BEST AE BUY** box, but only when you can afford it. So the bot doesn't need to work out values: if the box shows something, it buys it.

**Slow path.** This is used the first time, and whenever the fast path can't see the highlight:

1. **Read the box.** The bot reads the bottom-right corner of the Upgrades panel. It takes the first two words under the "BEST AE BUY" heading as the item's name, and the number as its cost. For example, it reads `Gravel / Rate (2,050 AE)` or `Capture Radius / Accretion (134 AE)`.
2. **Find the row** (`Panel.locate`). It reads the whole Upgrades panel. The list runs from just under the `1x 3x 5x MAX` buttons to just above `RUN MODIFIERS`. It looks for the row in three ways, in this order:
   1. **The gold bar.** The game marks its recommended row with a thin vertical gold bar. The bot looks for gold-coloured pixels in a narrow strip left of the row labels, at least 26 px tall. Wide gold areas are ignored, because those are the game's flying light streaks. If exactly one bar is found, that's the row.
   2. **Names.** It finds the group heading (such as `Gravel`) and then the row name (such as `Rate`) below it, before the next heading. Black Hole upgrades are named the other way round (upgrade first, then group), so both orders are tried. Names that wrap onto two lines, such as "CAPTURE / RADIUS", are joined first.
   3. **Heading off the top.** If the group's heading has scrolled out of view, the bot uses the known order of feed sources (Dust, Sand, Gravel, Pebbles, …) to work out which group the rows at the top of the list belong to.
3. **Scroll or switch tabs if needed.** If the row isn't visible but its group is, it scrolls one notch towards it and looks again. If the bot has seen the row, or its group heading (such as `Gravel` or `Accretion`), since the last collapse, it switches to that tab and scrolls straight back to that spot (see **Scrollbar** below). Otherwise it searches the tabs. It tries **Feed Sources** first for `Mass` / `Rate` / `Yield` items and **Black Hole** first for everything else. On each tab it scrolls to the top, then works down in small steps (at most 12). It stops when the list stops moving or when the Best AE Buy box changes, for example because the game's own AUTO-BUY bought the item first. Small spelling slips in the text reader ("OverchargeToleran" against "Overcharge Tolarans") still count as the same item. If the row still can't be found, it logs that (and with `--debug` saves a screenshot to `debug/not_found_N.png`).
4. **Click and check.** It clicks the price button on that row. At startup it selects the `1x` buy mode, so each click buys one level. (The text reader usually can't read the small `1×` label, so the bot clicks one button to the left of `3x`.) If the buttons aren't visible at startup, for example because another screen is open, it tries again on the next read of the panel, and again after each collapse. It then re-reads that row's price and level as soon as the row's pixels change (usually within 0.1 seconds, at most 0.3). The purchase only counts, and is only logged as `Bought …`, if they changed.

**When the game won't sell it.** The bot always follows the game's recommendation and never buys something else instead. Sometimes the game recommends an upgrade that a click can't buy right now, for example one that has reached the end of its tier. Most often it's simply an upgrade you can't afford yet. After 3 clicks that change nothing, the bot logs it once and stops clicking that row. It tries again every 3 seconds, and carries on as soon as the purchase goes through or the recommendation changes.

**Scrolling.** There are four ways to scroll the list: dragging the scrollbar thumb, a mouse-wheel message to the game's main window, a mouse-wheel message to its inner input window, or clicks on the list's scrollbar arrows. Dragging comes first: it moves the list any distance in one go and the list doesn't animate, so the bot can carry on straight away. At startup the bot tries each in turn and keeps the first one that moves the list. The game sometimes ignores wheel messages, for example while you're using it, so whenever a scroll doesn't move the list, and the scrollbar shows the list isn't already at its end, the bot tests them again and switches. If a test finds that nothing moves the list (for a while after a collapse the game can ignore every method), it waits 5 seconds before testing again. When it has to search a tab for a row it hasn't seen yet, each drag moves about three quarters of a screen before the next read.

**Scrollbar.** The position of the list's scrollbar thumb shows how far the list is scrolled, and the bot can read it from the pixels without OCR. It uses the thumb to:
- tell when a smooth scroll has finished (the thumb stops moving, usually after about 0.15 seconds) instead of always waiting a fixed time;
- tell when the list has reached its top or bottom;
- go straight back to a row: it remembers how far down the list each row and group heading was last seen (a distance rather than a thumb position, so it stays right as new feed sources make the list longer and the thumb shorter), scrolls there in one go, and reads the panel only once it arrives.

**Tooltips.** After each background click or scroll, the bot moves its (invisible) mouse to an empty spot beside the `UPGRADES` heading. Otherwise the game shows the tooltip of whatever the mouse was last over, and that tooltip can cover the tab buttons.

**Buying several levels at once.** When AE has piled up far beyond the item's price, the bot clicks the price
button a few times in a row (one click for every multiple of the price you have, at most 5 clicks, 0.05 seconds apart)
instead of once. It reads the row's level before and after, so it knows exactly how many levels it bought.
Clicks you can't afford do nothing in the game. The price comes from the row itself, because the lightning
icon in the BEST AE BUY box is often read as a leading "4". AE is re-read from the top bar every 2 seconds.

**Fast path.** After the first successful purchase, the bot remembers where the list is and where the price buttons are (`ListLayout`). On later passes it only looks for the gold bar in the screenshot. If exactly one is visible, it clicks the price at that height straight away, without reading the whole panel, and checks the row's price and level as above. That's the reason it can buy several upgrades a second. When the recommended row isn't on screen but the bot has seen it (or its group heading) before, it switches tab and drags the list straight there without reading the panel, and the next screenshot's gold bar shows the row, so the fast path buys it. Only if the row isn't there does it fall back to the slow path. After a collapse it forgets the layout and the remembered row positions, and learns them again.

### 4. Unlocking feed sources (`FeedUnlocker`)

A new feed source is worth more than one upgrade level, so unlocking comes first. The bot reads the left Feed Sources panel for an `Unlock for N` button. If your AE is at least `N`, and the panel doesn't say "Need N more energy" above the button (that text wins over a misread AE in the top bar), it clicks it. It then checks twice that the button has gone, starting 0.8 seconds after the click, because the button takes a moment to disappear. If it's still there (with `--debug` it also saves `debug/unlock_failed.png`), the bot logs that the unlock didn't go through and waits 10 seconds before trying again. Reading the panel takes a moment, so while your AE is below the last unlock price seen, the bot only looks every 30 seconds; once AE reaches it, it checks every second, and after an unlock it goes straight on to the next one if you can afford it. If no unlock button is visible, the next source to unlock has scrolled out of view. On each check (every 5 seconds) the bot scrolls the left panel a few notches towards it: up if locked sources (`LOCKED`, "Unlock the previous feed source first") are showing, because the button sits above them, otherwise down. If the wheel doesn't move the panel, it clicks the panel's scrollbar arrows instead.

### 5. Curvature Research (`Researcher`)

Research is checked when the Curvature in the top bar is higher than what was left after the last visit. That value is saved in `state.json`, so it survives restarts. A visit that buys nothing takes 15-30 seconds away from buying upgrades, so the bot only goes when the game's counter next to the Best AE Buy box shows research as ready ("RESEARCH 2 ready"), or Curvature has reached the cheapest item it saw on the last visit. The counter alone isn't enough: it leaves out the repeatable items, so it can say "0 ready" when one of those fits. On each visit the bot:

1. Clicks **Curvature Research** (unless it's already open, for example because the bot was stopped mid-visit) and reads "N available to spend". It uses the number the text reader finds next to that label. Only if there is none, which happens with a lone single digit, it re-reads just that spot.
2. Goes through each section tab: All, Array Architecture, Horizon Physics, Collapse Engineering, Operations. On each tab it reads the cost labels on the map (`N Curvature`) and clicks the cheapest item it can afford and hasn't tried yet.
3. Reads the details panel. The **Purchase for N** button only appears when you can afford the item. If the description is long, the button can be below the edge, so the bot scrolls the panel down. It checks the real price on the button before clicking, and skips items that cost more than you have.
4. Repeats while something still fits (up to 10 buys per section). It notes the cheapest item in each section (saved in `state.json`) and skips a section while Curvature is below that. After each click it waits only until the screen stops moving (about half a second) instead of a fixed time. Then it closes the screen with the X in the top-right corner and saves the Curvature left over. If it bought nothing, it saves the top bar's value instead when that's higher. That way a misread can't send it straight back in a loop (a misread "28" as "2" once made it reopen Research every few seconds and stop buying upgrades).

If the bot starts while the research screen is open, the top bar is hidden. In that case it finishes the visit, which closes the screen.

### 6. Collapse screens (`CollapseHandler`)

The game collapses by itself, and the bot gets through the screens that follow:

- **"Hold to skip".** It holds the left mouse button in the middle of the window for 3 seconds, then checks again. It tries up to 5 times.
- **"Collapse complete" / "Click to continue".** It clicks the **CONTINUE** button, or the middle of the screen if it can't find the button.

These prompts are looked for while the Best AE Buy box is empty (every 5 seconds, and after it has been empty for 3 seconds), since an empty box often means a collapse screen is waiting.
With `--collapse`, the bot also clicks the **Collapse** button itself as soon as it appears, then skips the animation. If the button is still there after 3 tries, it waits 2 minutes before trying again.

### 7. Clicking without taking over your mouse (`GameWindow`)

The game is built on Chromium (Electron), which takes mouse input on an inner window of class `Chrome_RenderWidgetHostHWND`.

- **Background mode (default).** The bot posts mouse messages (`WM_MOUSEMOVE`, `WM_LBUTTONDOWN`, `WM_LBUTTONUP`) straight to that inner window. Your real cursor doesn't move, and the game doesn't need to be in front. The game sometimes creates the inner window only after it has started, so the bot looks it up again before each click, and uses the main window while there isn't one. Scrolling is covered under "Buying the Best AE Buy" above.
- **Foreground mode (`--foreground`).** The bot moves the real cursor, clicks, and puts the cursor back where it was. Use this if the game ignores background clicks.

## Screen layout (any window size)

When the window gets smaller, the game keeps its text nearly the same size and makes the side panels narrower,
so fixed positions only fit one window size. The first time the bot runs at a window size, it reads the whole
window once and finds:

- the **UPGRADES** and **FEED SOURCES** panel headings, **ACCRETION ENERGY**, **CURVATURE**, **BEST AE BUY**,
  **RUN MODIFIERS** and the **MAX** button. The text scale comes from the widths of these labels, and every
  region the bot reads is placed from them;
- the panels' border lines, both scrollbars and their arrows, from their pixels. The upgrade list's scrollbar
  is stored relative to the list's top and bottom, because a long Best AE Buy name can wrap onto two lines
  and push the bottom up;
- the buttons it clicks: the **Feed Sources** / **Black Hole** tabs, **1x** and **Curvature Research**.

The result is saved to `layout.json`, one entry per window size, and loaded on later runs. It's specific to
your screen, so it's kept out of the repository. The bot finds the layout again by itself if the window size
changes. If the main screen isn't showing at that moment (for example Curvature Research is open), it keeps the
old defaults and tries again every 10 seconds. To force a fresh layout, run with `--recalibrate` or delete `layout.json`.

**Small windows.** Below a certain size the game shows only one side panel at a time and switches between them
with the **FEED SOURCES (A)** and **UPGRADES (D)** buttons at the bottom of the screen. Calibration notices this,
opens each panel to measure it, and leaves Upgrades open. While running, the bot keeps the Upgrades panel open.
It switches to Feed Sources to unlock a source when your AE reaches the last unlock price it saw, or every
30 seconds to look, and never more than once every 10 seconds. Then it switches back. The two buttons move up
and down as the middle card changes size, so the bot reads where they are each time. In a narrow panel the
level bars cover most of the row names ("MA" for MASS), so the bot relies on the game's gold highlight to find
the recommended row, and on the group headings to know which way to scroll.

## Files the bot creates

These are listed in `.gitignore`, so they stay out of the repository:

- `bot.log`: the run log
- `state.json`: how much Curvature was left after the last research visit, and the cheapest item seen in each research section
- `layout.json`: the screen layout found for your window size(s), see **Screen layout** below
- `debug/`: troubleshooting screenshots, only written with `--debug` (to avoid needless disk writes)

## Disclaimer

This is an unofficial development by me and isn't affiliated with the game's developers. Use it at your own risk, it is just purely an automation project for fun.

## License

Released under the [MIT License](LICENSE).
