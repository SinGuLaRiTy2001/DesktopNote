# DesktopNote

English | [简体中文](README.zh-CN.md)

![Platform](https://img.shields.io/badge/platform-Windows%2010%20%7C%2011-lightgrey)
![Python](https://img.shields.io/badge/python-3.10%2B-lightgrey)
![Version](https://img.shields.io/badge/dynamic/toml?url=https%3A%2F%2Fraw.githubusercontent.com%2FSinGuLaRiTy2001%2FDesktopNote%2Fmain%2Fpyproject.toml&query=%24.project.version&label=version&color=lightgrey)
[![CI](https://github.com/SinGuLaRiTy2001/DesktopNote/actions/workflows/ci.yml/badge.svg)](https://github.com/SinGuLaRiTy2001/DesktopNote/actions/workflows/ci.yml)
[![License](https://img.shields.io/badge/license-MIT-lightgrey)](LICENSE)

DesktopNote is a lightweight sticky-notes app for the Windows desktop. Its frosted-glass notes hold
free text, to-dos and reminders, blend into any wallpaper in light or dark mode, and stay exactly
where you put them — on any monitor, or tucked away at a screen edge until you need them.

It is meant for the small things you want in sight while you work: a shopping list, the next three
tasks, a call at 3 pm. Notes save themselves, reminders notify you when they are due, and a command
line lets scripts and AI agents add to your notes too.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/screenshot-dark.png">
  <img src="docs/screenshot-light.png" width="860" alt="DesktopNote notes with to-dos, reminders, Markdown, code and an item open in its own panel">
</picture>

## Features

### Notes and productivity

- Three kinds of items in a note: free text, to-dos you tick off, and reminders with a date and time.
- Reminders turn orange when they are due within the hour and show a Windows notification when due.
- Optional note titles, and items you reorder by click-and-hold, then drag.
- Undo and redo for every change in a note, keyboard shortcuts, and text selection across items.
- Markdown in items: headings, lists, links and code blocks with syntax colouring.
- Copy and paste that keeps formatting between notes and other apps.
- Pictures in notes, pasted or dropped in, and shown larger with a click.
- Drag an item out of its note to open it in a panel of its own.
- Find text in a note or in all notes.
- Colour tags, from a set of preset colours or any custom colour, so notes are easy to tell apart.
- Keep on Top for notes that should stay above other windows; full-screen games and videos still
  cover them.

### Desktop experience

- Frosted-glass notes that follow Windows' light or dark mode, or a theme you choose.
- Snap to align: a note dragged close to another snaps next to it with edges aligned, and sticks to
  monitor edges.
- Edge docking: push a note, panel or enlarged picture into the left, right or top edge of any
  monitor to tuck it away, or snap it to a tucked-away note; it slides out when the cursor reaches it.
- Mixed-DPI multi-monitor support: move notes between monitors with different Windows display
  scaling, and they keep their size.
- A system tray menu to create notes, bring them all to the front, jump to a note by name, see
  how much of each is done, and change settings.
- Smooth, eased animations, English and Simplified Chinese, and five text sizes.

### Automation and reliability

- A command line, `desktopnote-cli`, that reads and changes notes and prints JSON — for scripts and
  AI agents.
- Automatic saving as you type, with a backup of the previous version and a daily copy for the last
  week.
- Update checks on request and one-click installation; an interrupted update is rolled back.

## Installation

You need 64-bit Windows 10 or 11. The full glass look needs Windows 11 22H2 or later; earlier
versions use a simpler blur.

1. Download `DesktopNote-<version>-win64.zip` from
   [Releases](https://github.com/SinGuLaRiTy2001/DesktopNote/releases).
2. Extract it anywhere, for example to `%LOCALAPPDATA%\Programs\`, and run
   `DesktopNote\DesktopNote.exe`. Nothing needs to be installed.
3. If Windows warns about an app from an unknown publisher, choose **More info** → **Run anyway**.

To remove DesktopNote, turn off **Start at Login**, quit, and delete its folder. Your notes stay in
the data folder (see [Data and privacy](#data-and-privacy)).

## Quick start

DesktopNote runs in the system tray and starts with Windows. On first start, a welcome note walks
you through the basics.

- **Make a note:** choose **New Note** in the tray menu or in a note's **⋯** menu. Drag the bar at
  the top to move it, and an edge or corner to resize it.
- **Edit:** double-click a note, or click the pencil at the bottom right. Add text, to-dos and
  reminders with the buttons at the bottom, then click **Done** or press `Esc`.
- **Delete an item:** while editing, hold its **×** until the ring closes. `Ctrl+Z` brings it back.
- **Arrange:** hold an item, then drag it to a new place, or out of the note to open it in a panel
  of its own.
- **Find:** press `Ctrl+F`. The button next to the arrows searches all notes.
- **Tuck a note away:** push it into the left, right or top edge of a monitor until it turns
  see-through, then let go. Move the cursor onto the strip that is left to show it.
- **Colour tags and settings:** a note's **⋯** menu holds its colour tag and Keep on Top. Right-click
  the tray icon for the list of notes and **Settings**.

### Keyboard shortcuts

| Keys | Action |
| --- | --- |
| `Ctrl+E` | Start or finish editing |
| `Tab`, `Shift+Tab` | Go to the next or previous item; `Tab` on the last item adds one |
| `Ctrl+Enter` | Add an item below |
| `Ctrl+Z`, `Ctrl+Y` | Undo and redo any change in the note |
| `Ctrl+F` | Find; `Enter` and `Shift+Enter` go to the next and previous match |
| `Ctrl+B`, `Ctrl+I`, `Ctrl+Shift+X`, `Ctrl+K` | Bold, italic, strikethrough, link |
| `Ctrl+Shift+V` | Paste without formatting |
| `Esc` | Finish editing, or close the find bar |

## Command line

`desktopnote-cli.exe` sits next to `DesktopNote.exe`. Scripts and AI agents can use it to read your
notes and to add, change, tick or delete items.

```text
desktopnote-cli notes                                            # every note: id, title, counts
desktopnote-cli show Work                                        # one note and its items, with ids
desktopnote-cli add todo "Reply to Anna" --note Work             # into "Work", made if missing
desktopnote-cli add reminder "Dentist" --due "2026-11-05 09:00"  # into "Inbox"
desktopnote-cli edit <item id> --text "Reply by Friday" --done   # also --due, --no-due, --undone
desktopnote-cli delete <item id>                                 # delete one item
```

Each command prints JSON, and `desktopnote-cli --help` lists them all. While DesktopNote runs, your
changes appear at once.

## Data and privacy

Your notes and settings are in `%APPDATA%\DesktopNote\notes.json` (**Settings** → **Open Data
Folder**), saved as you type. DesktopNote keeps the previous version as `notes.json.bak` and one
copy a day for the last week in `backups\`. To go back to one, quit DesktopNote and copy it over
`notes.json`; to move your notes to another computer, copy the folder.

A notes file that can't be read is never overwritten: DesktopNote keeps it, restores your notes from
the backup and tells you in the tray.

DesktopNote doesn't upload or sync your notes. It goes online only when you click **Check for
Updates**, to ask GitHub for the latest release and download it. Scripts and AI agents that you let
use the command line handle your notes in their own way.

## Getting help

Report a bug or ask a question in [GitHub Issues](https://github.com/SinGuLaRiTy2001/DesktopNote/issues).
Please include the version shown in **About DesktopNote**. Warnings and errors are logged to
`desktopnote.log` in the data folder.

## Development

You need Python 3.10 or later on Windows. Work happens on `dev`; `main` holds the latest release, so
base your changes and pull requests on `dev`.

```powershell
git clone -b dev https://github.com/SinGuLaRiTy2001/DesktopNote.git
cd DesktopNote
py -3 -m venv .venv
.\.venv\Scripts\pip install -e ".[dev]"          # PySide6, and ruff for linting
.\.venv\Scripts\pythonw DesktopNote.pyw         # run the app
.\.venv\Scripts\python -m desktopnote.cli list  # run the command line
```

Run the tests and the linters as CI does:

```powershell
$env:QT_QPA_PLATFORM = "offscreen"              # optional: no windows on screen
.\.venv\Scripts\python -m unittest discover tests
.\.venv\Scripts\ruff check .                  # code and docstrings
npx markdownlint-cli2                           # Markdown style; needs Node.js
```

| Path | Purpose |
| --- | --- |
| [`desktopnote/`](desktopnote/) | The app, its command line and its updater |
| [`tests/`](tests/) | Automated tests |
| [`tools/`](tools/README.md) | On-screen checks for alignment, text size, contrast and startup time |
| [`scripts/`](scripts/) | Release build and CI test run |
| [`docs/`](docs/) | [Architecture](docs/ARCHITECTURE.md), [design decisions](docs/decisions/), [release procedure](docs/RELEASING.md) |
| [`CLAUDE.md`](CLAUDE.md) | Product requirements and the rules for code, docs and commits |
| `DesktopNote.pyw`, `DesktopNoteCLI.py` | Launchers for the app and the command line |

The changes in each version are in [CHANGELOG.md](CHANGELOG.md).

## Licence

[MIT](LICENSE). The Windows release bundles Qt, PySide6 and Python; see
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
