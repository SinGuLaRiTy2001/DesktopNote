# Architecture

DesktopNote is a Python application built on PySide6 (Qt for Python), with Windows-specific
integration through the Win32 and DWM APIs.

```mermaid
flowchart LR
    subgraph GUI["DesktopNote process"]
        UI["Note windows and tray menu"]
        Controller["Application controller"]
        Server["Local server"]
        Updater["Updater"]
    end
    CLI["desktopnote-cli"]
    Commands["Notes model and commands"]
    Storage[("Storage: notes.json, backups, lock")]
    Windows["Windows integration: glass, notifications, autostart"]
    Releases["GitHub Releases"]
    Script["Journaled update script"]

    UI <--> Controller
    Controller --> Commands
    Controller --> Storage
    Server --> Controller
    CLI -- "local IPC, app running" --> Server
    CLI -- "locked file access, app not running" --> Storage
    CLI --> Commands
    UI --> Windows
    Controller --> Windows
    Updater -- "HTTPS, on request" --> Releases
    Updater --> Script
    Script -- "installs or rolls back the update, then restarts" --> GUI
```

- **Desktop application.** Owns the note windows, with their editing, undo history and find, the
  tray menu and reminders. Only one instance runs per user; a second launch brings the notes to the
  front.
- **Model and storage.** Notes are saved as JSON, with backups.
- **Command line.** `desktopnote-cli` shares the app's note commands. While the app runs, it sends
  them to the app, so changes show at once; otherwise it changes the data file directly.
- **Updates.** The updater checks GitHub for a newer release, verifies the download and installs it.
  An interrupted update is rolled back.
- **Windows integration.** Glass effects, keep-on-top, notifications and autostart are Windows-only.

## Modules

| Area | Modules |
| --- | --- |
| Start-up and control | `__main__.py`, `app.py`, `instance.py` |
| Notes on screen | `note_window.py`, `item_panel.py`, `items.py`, `image_view.py`, `glass.py`, `motion.py` |
| Editing | `history.py`, `selection.py`, `reorder.py`, `markdown.py`, `md_edit.py`, `rich_text.py`, `code_highlight.py`, `images.py` |
| Finding | `search.py`, `search_ui.py` |
| Placing notes | `snapping.py`, `docking.py`, `fullscreen.py` |
| Menus, popups and controls | `menus.py`, `popups.py`, `controls.py`, `about.py` |
| Look and text | `theme.py`, `icons.py`, `i18n.py`, `dates.py` |
| Data | `models.py`, `storage.py`, `commands.py`, `cli.py` |
| Updates | `updates.py` |
| Windows and Python versions | `win_effects.py`, `compat.py` |

Each module's docstring says what it holds. The reasons behind the larger design choices are in
[decisions/](decisions/).
