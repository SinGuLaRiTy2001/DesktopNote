"""Application controller: owns the store, note windows, tray icon and timers."""
from __future__ import annotations

import json
import logging
import sys
from ctypes import wintypes
from dataclasses import replace
from datetime import datetime
from logging.handlers import RotatingFileHandler
from typing import Callable

from PySide6.QtCore import QAbstractNativeEventFilter, QElapsedTimer, QEventLoop, QLocale, QRect, Qt, QTimer, QUrl
from PySide6.QtGui import QCursor, QDesktopServices, QFont, QGuiApplication
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication, QMenu, QMessageBox, QSystemTrayIcon, QWidgetAction

from . import __version__, commands, i18n, icons, images, motion, win_effects
from .about import AboutWindow
from .controls import SegmentedControl, TextSizeSlider
from .dates import default_due, reminder_state
from .fullscreen import FullscreenWatch
from .i18n import tr
from .instance import COMMAND_PREFIX, SERVER_NAME, claim
from .menus import GlassMenu, glass_menu
from .models import Item, Note
from .note_window import NoteWindow
from .popups import GlassToolTip
from .storage import Store, data_dir
from .theme import DARK, FONT_FAMILIES, LIGHT, WINDOW_RADIUS, Theme, menu_qss, nearest_text_scale, tag_color
from .updates import UpdateFlow, confirm_started, ready_to_start

log = logging.getLogger(__name__)

SAVE_DELAY_MS = 400
LOCK_RETRY_MS = 100  # At startup, how often the data folder's lock is tried.
LOCK_WAIT_MS = 10_000  # At startup, how long to wait for the lock before asking what to do.
SAVE_RETRY_MS = 5_000  # After a failed save.
SAVE_WARN_AFTER = 3  # Failed saves in a row before the tray says so.
LABEL_CHARS = 32  # Tray-list entries are cut to this many characters.
LOG_FILE = "desktopnote.log"  # In the data folder; only warnings and errors are written.
LOG_BYTES = 256 * 1024  # The log is rotated at this size, keeping one older file.
RESCUE_DELAY_MS = 500  # After a display change, before notes are brought back on screen.
HANDLE_W, HANDLE_H = 120, 20  # The drag handle at the top centre of a note (controls.Grabber).
REQUEST_MS = 2_000  # How long a connection to the local server may take to send its message.
TOAST_CHECK_MS = 10_000  # After this, a notification that failed is shown as a tray message.

# Windows messages and power-broadcast events handled by _SystemEventFilter.
WM_QUERYENDSESSION = 0x0011
WM_ENDSESSION = 0x0016
WM_POWERBROADCAST = 0x0218
PBT_APMSUSPEND = 0x0004
PBT_APMRESUMEAUTOMATIC = 0x0012
PBT_APMRESUMESUSPEND = 0x0007


class _SystemEventFilter(QAbstractNativeEventFilter):
    """Flushes notes to disk before shutdown or sleep and refreshes the app after resume."""

    def __init__(self, app: "DesktopNoteApp"):
        super().__init__()
        self.app = app

    def nativeEventFilter(self, event_type, message):
        """Watches session-end and power messages; never consumes them."""
        if event_type in (b"windows_generic_MSG", "windows_generic_MSG"):
            msg = wintypes.MSG.from_address(int(message))
            if msg.message in (WM_QUERYENDSESSION, WM_ENDSESSION):
                self.app.save_now()
            elif msg.message == WM_POWERBROADCAST:
                if msg.wParam == PBT_APMSUSPEND:
                    self.app.save_now()
                elif msg.wParam in (PBT_APMRESUMEAUTOMATIC, PBT_APMRESUMESUSPEND):
                    QTimer.singleShot(1500, self.app.after_resume)
        return False, 0


class DesktopNoteApp:
    """Owns the note store, one NoteWindow per note, the tray icon and its menu, and the timers.

    Saving is debounced (SAVE_DELAY_MS) and forced on quit, session end and sleep. Reminders are
    checked every 20 seconds.

    Attributes:
        qapp: The running QApplication.
        store: Notes and settings, loaded from disk while holding the data folder's lock.
        windows: Open note windows by note id.
        about: The last About window opened, or None; see _about_open().
        theme: The current Theme (light or dark).
        save_timer: Single-shot timer behind schedule_save.
        reminder_timer: Periodic timer that runs check_reminders.
        fullscreen_watch: Keeps notes behind full-screen apps.
        tray: The system tray icon.
        tray_menu: The tray icon's context menu, rebuilt each time it opens.
    """

    NEW_NOTE_W, NEW_NOTE_H = commands.NEW_NOTE_W, commands.NEW_NOTE_H

    def __init__(self, qapp: QApplication, store: Store | None = None):
        """Initialises the app on loaded notes.

        Args:
            qapp: The running QApplication.
            store: The notes, loaded with open_store(); without it they are loaded here, waiting up
                to storage.LOCK_WAIT_S for the data folder's lock.

        Raises:
            storage.DataFolderBusy: If no store is given and the lock stays taken.
        """
        self.qapp = qapp
        if store is None:
            store = Store()
            with store.locked():
                store.load()
        self.store = store
        images.clean(store.path.parent)  # Before anything is edited: undo starts empty.
        settings = self.store.settings
        settings.text_scale = nearest_text_scale(settings.text_scale)  # The steps may have changed since it was saved.
        if settings.first_run:
            settings.language = "zh" if QLocale.system().language() == QLocale.Language.Chinese else "en"
        self.windows: dict[str, NoteWindow] = {}
        self.about: AboutWindow | None = None
        i18n.set_language(self.store.settings.language)
        self._apply_color_scheme()
        self.theme = self._detect_theme()
        GlassToolTip.install(qapp, self.theme)

        self._wanted_scale: float | None = None
        self._scale_timer = QTimer(singleShot=True, interval=0)
        self._scale_timer.timeout.connect(self._apply_wanted_scale)

        self.save_timer = QTimer(singleShot=True)
        self.save_timer.timeout.connect(self.save_now)
        self._save_failures = 0

        self.reminder_timer = QTimer(interval=20_000)
        self.reminder_timer.timeout.connect(self.check_reminders)

        self.fullscreen_watch = FullscreenWatch(qapp)

        self.updates = UpdateFlow(__version__, data_dir())  # Shown in the About window.
        self.updates.quit_requested.connect(self.quit)  # The update installs once the app has quit.

        self._native_filter = _SystemEventFilter(self)
        qapp.installNativeEventFilter(self._native_filter)
        qapp.aboutToQuit.connect(self.save_now)
        qapp.commitDataRequest.connect(lambda _manager: self.save_now())
        qapp.styleHints().colorSchemeChanged.connect(self._scheme_changed)
        self._fading = False
        # True while this class calls setColorScheme itself; its caller rethemes, so the
        # resulting colorSchemeChanged signal is ignored.
        self._setting_scheme = False
        # Monitors plugged in or out, or a change of resolution, scaling or work area: notes are
        # brought back on screen and docked notes follow their edge once the layout has settled.
        self._rescue_timer = QTimer(singleShot=True, interval=RESCUE_DELAY_MS)
        self._rescue_timer.timeout.connect(self._rescue_all)
        qapp.screenAdded.connect(self._watch_screen)
        qapp.screenRemoved.connect(lambda _screen: self._rescue_timer.start())
        for screen in qapp.screens():
            self._watch_screen(screen, rescue=False)

        self._init_tray()

    # --- Start ---------------------------------------------------------------

    def start(self) -> None:
        """Opens a window for every note and starts the reminder checks.

        On the first run it also registers autostart and adds a welcome note when there are no
        notes yet. It then reports data files that could not be read, and confirms to an update
        that this version has started.
        """
        settings = self.store.settings
        if settings.first_run:
            settings.first_run = False
            try:
                win_effects.set_autostart(settings.autostart)
            except OSError as exc:
                log.warning("autostart: %s", exc)
            if not self.store.notes:
                self.store.notes.append(self._welcome_note())
            self.save_now()
        elif settings.autostart and win_effects.autostart_entry() != win_effects.autostart_command():
            # Keeps the Run entry pointing at the current install, e.g. after the folder moved.
            try:
                win_effects.set_autostart(True)
            except OSError as exc:
                log.warning("autostart: %s", exc)
        # One ghost per note plus the tray menus, so theme cross-fades start at once.
        motion.Ghost.prewarm(len(self.store.notes) + 3)
        for note in self.store.notes:
            self._open_window(note)
        self.check_reminders()
        self.reminder_timer.start()
        self.fullscreen_watch.start()
        self._report_unreadable()
        confirm_started()  # Lets a running update finish.

    def _report_unreadable(self) -> None:
        """Tells the user, from the tray, about data files that could not be read."""
        names = ", ".join(path.name for path in self.store.set_aside)
        if self.store.from_backup:
            self._tray_message("DesktopNote", tr("data.restored", names=names))
        elif names:
            self._tray_message("DesktopNote", tr("data.unreadable", names=names))

    def _welcome_note(self) -> Note:
        """Builds the note shown on the first run, near the top right of the primary screen."""
        screen = QGuiApplication.primaryScreen().availableGeometry()
        note = Note(x=screen.right() - 360, y=screen.top() + 80, w=310, h=360, tint="lemon")
        note.items = [
            Item(type="text", text=tr("welcome.1")),
            Item(type="todo", text=tr("welcome.2")),
            Item(type="todo", text=tr("welcome.3"), done=False),
            Item(type="reminder", text=tr("welcome.4"), due=default_due().isoformat(timespec="minutes")),
        ]
        return note

    # --- Windows -------------------------------------------------------------

    def _open_window(self, note: Note) -> NoteWindow:
        """Creates, connects and shows the window of a note."""
        self._ensure_on_screen(note)
        settings = self.store.settings
        win = NoteWindow(note, self.theme, settings.due_soon_minutes, settings.text_scale)
        win.setWindowIcon(icons.app_icon())
        win.changed.connect(self.schedule_save)
        win.newNoteRequested.connect(lambda source: self.new_note(near=source))
        win.deleteRequested.connect(self.delete_note)
        win.searchJump.connect(self._open_match)
        win.notes_source = lambda: self.store.notes
        win.keep_on_screen = self._ensure_on_screen
        self.windows[note.id] = win
        win.dock.restore()
        win.show_animated()
        win.open_panels()
        return win

    @staticmethod
    def _ensure_on_screen(note: Note) -> None:
        """Moves a note whose drag handle cannot be reached back on screen.

        The handle can be reached when at least half of it lies on some screen's available area.
        Otherwise the note moves inside the screen that shows most of it, or is centred on the
        primary screen if no screen shows any of it; it is shrunk to fit if needed.
        """
        handle = QRect(note.x + (note.w - HANDLE_W) // 2, note.y, HANDLE_W, HANDLE_H)
        screens = QGuiApplication.screens()
        if any(_area_of(screen.availableGeometry().intersected(handle)) * 2 >= _area_of(handle)
               for screen in screens):
            return
        rect = QRect(note.x, note.y, note.w, note.h)
        best = max(screens, key=lambda screen: _area_of(screen.availableGeometry().intersected(rect)), default=None)
        if best is not None and _area_of(best.availableGeometry().intersected(rect)) > 0:
            _clamp(note, best.availableGeometry())
            return
        area = QGuiApplication.primaryScreen().availableGeometry()
        note.w = min(note.w, area.width())
        note.h = min(note.h, area.height())
        note.x = area.center().x() - note.w // 2
        note.y = area.center().y() - note.h // 2

    def new_note(self, near: NoteWindow | None = None) -> NoteWindow:
        """Creates a note with an empty text row, opens it and focuses it.

        Args:
            near: A window to cascade from. A note docked at a screen edge opens it beside itself
                instead, where it is not covered. Without it, the note is centred on the screen
                under the cursor, offset so that successive notes do not stack exactly.

        Every new note starts the same: default size, no tag, no title.

        Returns:
            The new note's window.
        """
        note = Note(w=self.NEW_NOTE_W, h=self.NEW_NOTE_H)
        if near is not None:
            src = near.note  # Where it shows, even while hidden at an edge.
            note.x, note.y = src.x + 32, src.y + 32
            _clamp(note, near.screen().availableGeometry())
            beside = near.dock.place_beside(note.w, note.h)
            if beside is not None:
                note.x, note.y = beside.x(), beside.y()
        else:
            self._centre(note)
        self.store.notes.append(note)
        win = self._open_window(note)
        win.bring_to_front()
        win.activateWindow()
        win.add_item("text")
        self.schedule_save()
        return win

    def _centre(self, note: Note) -> None:
        """Centres a new note on the screen under the cursor, offset from earlier new notes."""
        area = (QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()).availableGeometry()
        note.x = area.center().x() - note.w // 2 + 24 * (len(self.windows) % 6)
        note.y = area.center().y() - note.h // 2 + 24 * (len(self.windows) % 6)

    def handle_command(self, request: dict) -> dict:
        """Carries out a command-line request (see cli.py) on the open notes and saves.

        A new note opens like one made from the tray, an added item expands into its note, a
        changed item updates in its window, and a deleted item fades out of it.

        Args:
            request: The request, as commands.run() takes it.

        Returns:
            The JSON-ready result.
        """
        try:
            result, change = commands.run(request, self.store.notes)
        except commands.CommandError as exc:
            return {"ok": False, "error": str(exc)}
        if change is None:
            return result
        if change.new_note:
            self._centre(change.note)
            self._open_window(change.note)
        elif (win := self.windows.get(change.note.id)) is not None:
            if change.action == "add":
                win.show_new_item(change.item)
            elif change.action == "edit":
                win.refresh_item(change.item)
            elif change.action == "delete":
                win.forget_item(change.item)
        self.save_now()
        self.check_reminders()
        return result

    def delete_note(self, win: NoteWindow) -> None:
        """Removes a note, fades its window out and saves at once."""
        self.windows.pop(win.note.id, None)
        self.store.notes = [n for n in self.store.notes if n.id != win.note.id]
        win.close_panels()
        motion.Ghost.from_screen(win, WINDOW_RADIUS)
        win.close()
        win.deleteLater()
        self.save_now()

    def _rescue(self, win: NoteWindow) -> None:
        """Brings a note on a monitor that has gone (or off a changed layout) back on screen."""
        if win.dock.validate():
            return
        note = win.note
        before = (note.x, note.y, note.w, note.h)
        self._ensure_on_screen(note)
        if (note.x, note.y, note.w, note.h) != before:
            win.setGeometry(note.x, note.y, note.w, note.h)

    def _rescue_all(self, *_) -> None:
        """Brings every note back on screen; see _rescue."""
        for win in self.windows.values():
            self._rescue(win)

    def _watch_screen(self, screen, rescue: bool = True) -> None:
        """Brings the notes back on screen (see _rescue_all) after every change to a screen.

        Args:
            screen: The QScreen to watch.
            rescue: Whether to bring them back now as well, for a screen that was just added.
        """
        for signal in (screen.geometryChanged, screen.availableGeometryChanged, screen.logicalDotsPerInchChanged):
            signal.connect(lambda *_: self._rescue_timer.start())
        if rescue:
            self._rescue_timer.start()

    def show_all(self) -> None:
        """Brings every note to the front, or creates one when there are none.

        Notes hidden at an edge slide out for a while.
        """
        if not self.windows:
            self.new_note()
            return
        for win in self.windows.values():
            self._rescue(win)
            if win.dock.edge:
                win.dock.reveal(hold=True)
            else:
                win.bring_to_front()
            for panel in win.panels.values():
                if panel.dock.edge:
                    panel.dock.reveal(hold=True)
                else:
                    panel.bring_to_front()

    def focus_note(self, note_id: str) -> None:
        """Brings one note to the front, activates it and flashes it."""
        win = self.windows.get(note_id)
        if win is None:
            return
        self._rescue(win)
        if win.dock.edge:
            win.dock.reveal(hold=True)
        else:
            win.bring_to_front()
        win.activateWindow()
        win.flash()

    def _open_match(self, note_id: str, query: str, match) -> None:
        """Brings the note of a match found from another note to the front, on that match.

        A match in an item open in its own panel opens there.
        """
        win = self.windows.get(note_id)
        item = win.note.items[match.item] if win is not None and 0 <= match.item < len(win.note.items) else None
        if item is not None and item.id in win.panels:
            panel = win.panels[item.id]
            win.raise_panel(item)
            panel.open_search(query, replace(match, note_id=item.id, item=0))
            return
        self.focus_note(note_id)
        if win is not None:
            win.open_search(query, match)

    def retheme(self) -> None:
        """Re-detects the theme and applies it to the notes, tooltips and tray menu."""
        self.theme = self._detect_theme()
        GlassToolTip.theme = self.theme
        for win in self.windows.values():
            win.apply_theme(self.theme)
        if self._about_open():
            self.about.apply_theme(self.theme)
        self._refresh_tray_menu()

    def set_theme_mode(self, mode: str) -> None:
        """Sets the theme setting ("auto", "light" or "dark") and applies it."""
        self.store.settings.theme = mode
        self._apply_color_scheme()
        self.retheme()
        self.schedule_save()

    def set_language(self, code: str) -> None:
        """Sets the interface language and retranslates every note."""
        self.store.settings.language = code
        i18n.set_language(code)
        for win in self.windows.values():
            win.retranslate()
        self.schedule_save()

    def set_text_scale(self, scale: float) -> None:
        """Sets the text size step and applies it to every note."""
        self.store.settings.text_scale = scale
        for win in self.windows.values():
            win.set_text_scale(scale)
        self.schedule_save()

    def request_text_scale(self, scale: float) -> None:
        """Queues a text size from the slider, coalescing rapid requests.

        Clicks can come faster than all notes re-lay out, so only the latest request is applied
        (once the queued input has been handled), never a backlog of stale sizes.
        """
        self._wanted_scale = scale
        if not self._scale_timer.isActive():
            self._scale_timer.start()

    def _apply_wanted_scale(self) -> None:
        if self._wanted_scale is not None and self._wanted_scale != self.store.settings.text_scale:
            self.set_text_scale(self._wanted_scale)
        self._wanted_scale = None

    def _apply_color_scheme(self) -> None:
        """Forces Qt's own palette to the chosen mode too, which affects stock widgets."""
        hints = QGuiApplication.styleHints()
        mode = self.store.settings.theme
        self._setting_scheme = True
        try:
            if mode == "light":
                hints.setColorScheme(Qt.ColorScheme.Light)
            elif mode == "dark":
                hints.setColorScheme(Qt.ColorScheme.Dark)
            else:
                hints.unsetColorScheme()
        finally:
            self._setting_scheme = False

    def _scheme_changed(self, _scheme) -> None:
        """Cross-fades into the new appearance when Windows switches light/dark (theme "auto")."""
        if not self._setting_scheme:
            self._crossfade(self.retheme)

    def after_resume(self) -> None:
        """Restores the notes' glass and checks reminders after the computer wakes up."""
        for win in self.windows.values():
            win.apply_theme(self.theme)  # Re-applies the acrylic, which can drop after sleep.
        self.check_reminders()

    def _detect_theme(self) -> Theme:
        """Returns the theme for the setting, following Qt's or else Windows' scheme for "auto"."""
        mode = self.store.settings.theme
        if mode in ("light", "dark"):
            return DARK if mode == "dark" else LIGHT
        scheme = QGuiApplication.styleHints().colorScheme()
        if scheme == Qt.ColorScheme.Dark:
            return DARK
        if scheme == Qt.ColorScheme.Light:
            return LIGHT
        return DARK if win_effects.system_uses_dark_theme() else LIGHT

    # --- Persistence ---------------------------------------------------------

    def schedule_save(self) -> None:
        """Saves after SAVE_DELAY_MS, restarting the delay on every call."""
        self.save_timer.start(SAVE_DELAY_MS)

    def save_now(self) -> None:
        """Saves immediately, cancelling any pending delayed save.

        A failed save is logged and retried after SAVE_RETRY_MS; after SAVE_WARN_AFTER failures in
        a row, a tray message says so.
        """
        self.save_timer.stop()
        try:
            self.store.save()
        except OSError as exc:
            log.error("Saving failed: %s", exc)
            self._save_failures += 1
            if self._save_failures == SAVE_WARN_AFTER:
                self._tray_message("DesktopNote", tr("data.save_failed", error=exc))
            self.save_timer.start(SAVE_RETRY_MS)
        else:
            self._save_failures = 0

    # --- Reminders -----------------------------------------------------------

    def check_reminders(self) -> None:
        """Refreshes reminder states and notifies once for each newly overdue reminder."""
        now = datetime.now()
        soon_minutes = self.store.settings.due_soon_minutes
        fired = False
        for win in self.windows.values():
            win.refresh_reminders(now)
            for item in win.note.items:
                if (item.type == "reminder" and not item.notified
                        and reminder_state(item, soon_minutes, now) == "overdue"):
                    item.notified = True
                    fired = True
                    heading = win.note.title.strip() or tr("reminder.heading")
                    text = item.text or tr("reminder.fallback")
                    self._notify(heading, text)
        if fired:
            self.schedule_save()

    def _notify(self, heading: str, text: str) -> None:
        """Shows a Windows notification, or a tray message if the notification fails."""
        proc = win_effects.show_toast(heading, text)
        if proc is None:
            self._tray_message(heading, text)
            return

        def check() -> None:
            if proc.poll() not in (None, 0):  # Exited with an error: no notification was shown.
                self._tray_message(heading, text)

        QTimer.singleShot(TOAST_CHECK_MS, check)

    def _tray_message(self, heading: str, text: str) -> None:
        """Shows a message from the tray icon."""
        self.tray.showMessage(heading, text, icons.app_icon(), 8000)

    # --- Tray ----------------------------------------------------------------

    def _init_tray(self) -> None:
        self.tray = QSystemTrayIcon(icons.app_icon())
        self.tray.setToolTip(f"DesktopNote {__version__}")
        self.tray_menu = glass_menu(self.theme, None)
        self.tray_menu.aboutToShow.connect(self._populate_tray_menu)
        self._populate_tray_menu()
        self.tray.setContextMenu(self.tray_menu)
        self.tray.activated.connect(self._tray_activated)
        self.tray.show()

    def _populate_tray_menu(self) -> None:
        """Rebuilds the tray menu; this runs on every open because the note list changes.

        Settings toggles keep the menu open and refresh it in place: switches, language and
        theme update live.
        """
        menu, settings = self.tray_menu, self.store.settings
        if self._about_open():  # The menu can switch the language, which About does not follow.
            self.about.dismiss()
        for sub in menu.findChildren(QMenu, options=Qt.FindDirectChildrenOnly):
            sub.deleteLater()
        menu.clear()
        # Entries: (action or submenu, icon name or None, text(), switch state() or None).
        self._tray_items: list[tuple] = []

        def add(target, icon_name, text, slot, keep_open=False, switch=None):
            action = target.addAction(text(), slot)
            action.setProperty("keepOpen", keep_open)
            self._tray_items.append((action, icon_name, text, switch))
            return action

        def widget_row(target, widget):
            row = QWidgetAction(target)
            row.setDefaultWidget(widget)
            target.addAction(row)

        add(menu, "plus", lambda: tr("tray.new"), self.new_note)
        add(menu, "note", lambda: tr("tray.show_all"), self.show_all)
        menu.addSeparator()

        # Every note by tag dot, name and how much of it is done: picking one brings it to the front.
        if self.store.notes:
            for note in self.store.notes:
                name = note.label() or tr("tray.untitled")
                if len(name) > LABEL_CHARS:
                    name = name[:LABEL_CHARS - 1].rstrip() + "…"
                action = add(menu, None, lambda n=note, short=name: short if n.label() else tr("tray.untitled"),
                             lambda _=False, note_id=note.id: self.focus_note(note_id))
                action.setData(note.tint)
                menu.set_progress(action, note.progress())
            menu.addSeparator()

        sub = glass_menu(self.theme, menu)
        self._tray_items.append((sub, "settings", lambda: tr("tray.settings"), None))
        # Settings controls, all applied live with the menu staying open: segmented theme,
        # text size slider, segmented language, and a switch for Start at Login.
        self._tray_theme = SegmentedControl(self.theme, self._theme_options(), settings.theme)
        self._tray_theme.changed.connect(lambda mode: self._tray_setting(self.set_theme_mode, mode, fade=True))
        widget_row(sub, self._tray_theme)
        sub.addSeparator()
        self._tray_slider = TextSizeSlider(self.theme, settings.text_scale)
        self._tray_slider.changed.connect(self.request_text_scale)
        widget_row(sub, self._tray_slider)
        sub.addSeparator()
        self._tray_lang = SegmentedControl(self.theme, list(i18n.LANGUAGES.items()), i18n.language())
        self._tray_lang.changed.connect(lambda code: self._tray_setting(self.set_language, code, fade=True))
        widget_row(sub, self._tray_lang)
        sub.addSeparator()
        add(sub, "power", lambda: tr("settings.autostart"),
            lambda: self._tray_setting(self._toggle_autostart), keep_open=True,
            switch=win_effects.is_autostart_enabled)
        add(sub, "folder", lambda: tr("settings.data_folder"),
            lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(data_dir()))))
        menu.addMenu(sub)

        menu.addSeparator()
        add(menu, "info", lambda: tr("tray.about"), self.show_about)
        add(menu, "quit", lambda: tr("tray.quit"), self.quit)
        self._refresh_tray_menu()

    @staticmethod
    def _theme_options() -> list[tuple[str, str]]:
        """Returns the (mode, label) pairs of the theme segmented control."""
        return [("auto", tr("settings.theme_auto_short")), ("light", tr("settings.theme_light")),
                ("dark", tr("settings.theme_dark"))]

    def _tray_setting(self, apply, *args, fade: bool = False) -> None:
        """Applies a setting from the tray menu, then refreshes the menu, optionally cross-faded."""
        def run() -> None:
            apply(*args)
            self._refresh_tray_menu()

        if fade:
            self._crossfade(run)
        else:
            run()

    def _crossfade(self, apply) -> None:
        """Runs apply while every visible note and open menu cross-fades (theme and language)."""
        if self._fading:  # For example, the colour-scheme signal fired by this app's own switch.
            apply()
            return
        self._fading = True
        targets = [(w, WINDOW_RADIUS) for win in self.windows.values() for w in (win, *win.panels.values())]
        targets += [(menu, GlassMenu.RADIUS) for menu in (self.tray_menu, *self.tray_menu.findChildren(QMenu))]

        def run() -> None:
            try:
                apply()
            finally:
                self._fading = False

        motion.crossfade(targets, run)

    def _refresh_tray_menu(self) -> None:
        """Updates texts, switches, icons and colours of the (possibly open) tray menu."""
        qss = menu_qss(self.theme)
        self.tray_menu.setStyleSheet(qss)
        for control in (self._tray_theme, self._tray_slider, self._tray_lang):
            control.theme = self.theme
            control.update()
        self._tray_theme.set_options(self._theme_options())
        self._tray_theme.set_current(self.store.settings.theme)
        self._tray_lang.set_current(i18n.language())
        for menu in (self.tray_menu, *self.tray_menu.findChildren(QMenu)):
            menu.theme = self.theme
        for target, icon_name, text, switch in self._tray_items:
            if isinstance(target, QMenu):
                target.setStyleSheet(qss)
                target.setTitle(text())
            else:
                target.setText(text().replace("&", "&&"))
                if switch is not None:
                    target.parent().set_switch(target, switch())
            if icon_name is not None:
                target.setIcon(icons.menu_icon(icon_name, self.theme.text))
            else:  # A note entry: its icon is the tag dot.
                target.setIcon(icons.dot(tag_color(target.data()), self.theme.tertiary))
        for menu in (self.tray_menu, *self.tray_menu.findChildren(QMenu)):
            if menu.isVisible():
                menu.adjustSize()  # A new language can change the width.
                menu.update()  # Switches are painted by the menu itself.

    def show_about(self) -> None:
        """Opens the About window, or brings the open one to the front."""
        if self._about_open():
            self.about.raise_()
            self.about.activateWindow()
        else:
            self.about = AboutWindow(self.theme, self.updates)
            self.about.popup()

    def _about_open(self) -> bool:
        """Returns whether the About window is open and not already fading out."""
        return self.about is not None and not self.about.closing

    def _toggle_autostart(self) -> None:
        enabled = not win_effects.is_autostart_enabled()
        self.store.settings.autostart = enabled

        try:
            win_effects.set_autostart(enabled)
        except OSError as exc:
            log.warning("autostart: %s", exc)
        self.schedule_save()

    def _tray_activated(self, reason) -> None:
        """Shows all notes on a click or double-click of the tray icon."""
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            self.show_all()

    def quit(self) -> None:
        """Saves, removes the tray icon and quits the application."""
        self.save_now()
        self.tray.hide()
        self.qapp.quit()


def _area_of(rect: QRect) -> int:
    """Returns the area of rect, 0 if it is empty."""
    return max(0, rect.width()) * max(0, rect.height())


def _clamp(note: Note, area: QRect) -> None:
    """Moves a note inside area, shrinking it to fit if needed."""
    note.w, note.h = min(note.w, area.width()), min(note.h, area.height())
    note.x = max(area.left(), min(note.x, area.right() + 1 - note.w))
    note.y = max(area.top(), min(note.y, area.bottom() + 1 - note.h))


# --- Single instance ---------------------------------------------------------


def _setup_logging() -> None:
    """Logs warnings and errors to LOG_FILE, and everything to the console if there is one.

    A windowed app has no console, so unhandled exceptions, which Qt prints and survives, are
    logged as well.
    """
    handlers: list[logging.Handler] = []
    try:
        to_file = RotatingFileHandler(data_dir() / LOG_FILE, maxBytes=LOG_BYTES, backupCount=1,
                                      encoding="utf-8", delay=True)  # Created on the first message.
        to_file.setLevel(logging.WARNING)
        handlers.append(to_file)
    except OSError:
        pass
    if sys.stderr is not None:
        handlers.append(logging.StreamHandler())
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s",
                        handlers=handlers)

    def log_unhandled(kind, value, tb) -> None:
        logging.getLogger("desktopnote").error("Unhandled exception", exc_info=(kind, value, tb))

    sys.excepthook = log_unhandled


Answer = Callable[[bool], None]  # Takes whether to keep waiting for the data folder.


def open_store(wait_ms: int = LOCK_WAIT_MS, ask: Callable[[str, Answer], Callable[[], None]] | None = None,
               error: Callable[[str], None] | None = None) -> Store | None:
    """Loads the notes once the data folder's lock is free, without blocking the event loop.

    The lock is tried every LOCK_RETRY_MS. After wait_ms without it, the user is asked whether to
    keep waiting or quit; the lock is still tried meanwhile, and the question is withdrawn as soon
    as it is free. Nothing is read or written without the lock.

    Args:
        wait_ms: How long to wait before asking.
        ask: Called with the data folder and an answer callback, which takes True to keep waiting
            and False to quit; returns a function that withdraws the question. Defaults to a
            Retry/Quit dialog.
        error: Shows why the data folder cannot be opened; defaults to a dialog.

    Returns:
        The loaded store, or None if the user quit or the data folder cannot be opened.
    """
    i18n.set_language("zh" if QLocale.system().language() == QLocale.Language.Chinese else "en")
    store, outcome, question = Store(), {}, {}
    loop, clock = QEventLoop(), QElapsedTimer()
    timer = QTimer(interval=LOCK_RETRY_MS)
    folder = str(store.path.parent)

    def finish(result: Store | None) -> None:
        if "withdraw" in question:
            question.pop("withdraw")()
        outcome["store"] = result
        timer.stop()
        loop.quit()

    def answer(keep_waiting: bool) -> None:
        question.clear()
        if keep_waiting:
            clock.restart()
        else:
            log.error("The data folder %s stayed in use; DesktopNote did not start", folder)
            finish(None)

    def attempt() -> None:
        try:
            if store.try_load():
                finish(store)
                return
        except OSError as exc:
            log.error("Opening the data folder failed: %s", exc)
            (error or _show_error)(tr("startup.error", folder=folder, error=exc))
            finish(None)
            return
        if clock.elapsed() >= wait_ms and not question:
            question["withdraw"] = (ask or _ask_retry)(folder, answer)

    timer.timeout.connect(attempt)
    clock.start()
    attempt()
    if "store" not in outcome:
        timer.start()
        loop.exec()
    return outcome["store"]


def _ask_retry(folder: str, answer: Answer) -> Callable[[], None]:
    """Shows a Retry/Quit dialog without waiting for it; see open_store's ask."""
    box = QMessageBox(QMessageBox.Warning, "DesktopNote", tr("startup.busy", folder=folder),
                      QMessageBox.Retry | QMessageBox.Cancel)
    box.button(QMessageBox.Cancel).setText(tr("tray.quit"))
    box.buttonClicked.connect(lambda button: answer(box.standardButton(button) == QMessageBox.Retry))
    box.show()

    def withdraw() -> None:
        box.buttonClicked.disconnect()
        box.close()

    return withdraw


def _show_error(text: str) -> None:
    """Shows why DesktopNote cannot start."""
    QMessageBox(QMessageBox.Critical, "DesktopNote", text, QMessageBox.Ok).exec()


def answer(conn: QLocalSocket, handle_command: Callable[[dict], dict], show: Callable[[], None]) -> None:
    """Answers a connection to the instance's local server once its message has arrived.

    A command-line request (cli.py: COMMAND_PREFIX, a JSON object, newline) gets a JSON reply
    line; any other message, or none, comes from a second launch and shows the notes. The reply
    is sent as soon as the request is complete; a connection that has not sent a complete message
    within REQUEST_MS is closed.

    Args:
        conn: The connected QLocalSocket.
        handle_command: Called with a request dict; returns the reply dict.
        show: Called for a second launch.
    """
    data = bytearray()
    timer = QTimer(conn, singleShot=True, interval=REQUEST_MS)

    def close() -> None:
        timer.stop()
        for signal in (conn.readyRead, conn.disconnected, timer.timeout):
            signal.disconnect()
        if conn.state() == QLocalSocket.UnconnectedState:
            conn.deleteLater()
        else:
            conn.disconnected.connect(conn.deleteLater)
            conn.disconnectFromServer()  # Once the reply has been written.

    def received() -> None:
        data.extend(bytes(conn.readAll()))
        if COMMAND_PREFIX.startswith(bytes(data)):  # Too short to tell yet.
            return
        if not data.startswith(COMMAND_PREFIX):
            show()
            close()
        elif data.endswith(b"\n"):
            conn.write(json.dumps(_reply(bytes(data[len(COMMAND_PREFIX):]), handle_command),
                                  ensure_ascii=False).encode("utf-8") + b"\n")
            close()

    def ended() -> None:  # Disconnected, or REQUEST_MS passed, without a complete message.
        if not data:
            show()
        close()

    conn.readyRead.connect(received)
    conn.disconnected.connect(ended)
    timer.timeout.connect(ended)
    timer.start()
    if conn.bytesAvailable():
        received()


def _reply(request: bytes, handle_command: Callable[[dict], dict]) -> dict:
    """Returns the reply to a command-line request, given as JSON bytes; never raises."""
    try:
        parsed = json.loads(request)
    except ValueError:
        parsed = None
    if not isinstance(parsed, dict):
        return {"ok": False, "error": "unreadable request"}
    try:
        return handle_command(parsed)
    except Exception as exc:  # Any error becomes an error reply.
        log.exception("Command failed: %r", parsed)
        return {"ok": False, "error": f"the command failed: {exc}"}


def main() -> int:
    """Runs DesktopNote, or wakes the instance that is already running.

    Returns:
        The process exit code.
    """
    if not claim(SERVER_NAME):  # Before any window code: a second launch hands over quickly.
        return 0
    _setup_logging()
    if not ready_to_start():  # An update is being installed, or one cut short is being undone.
        return 0
    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    qapp = QApplication(sys.argv)
    qapp.setApplicationName("DesktopNote")
    qapp.setQuitOnLastWindowClosed(False)
    qapp.setWindowIcon(icons.app_icon())
    # The name and icon Windows shows on the app's notifications.
    icon_file = data_dir() / "DesktopNote.ico"
    try:
        icon_file.write_bytes(icons.app_ico())
        win_effects.register_app_id(str(icon_file))
    except OSError as exc:
        log.warning("app id: %s", exc)
    # Menus get the app's own eased transitions (motion.py) instead of Qt's linear ones.
    qapp.setEffectEnabled(Qt.UI_AnimateMenu, False)
    qapp.setEffectEnabled(Qt.UI_FadeMenu, False)
    font = QFont()
    font.setFamilies(FONT_FAMILIES)
    font.setPointSizeF(10)
    qapp.setFont(font)

    store = open_store()  # Before the server and any window: without the notes, nothing starts.
    if store is None:
        return 1

    QLocalServer.removeServer(SERVER_NAME)
    server = QLocalServer()
    if not server.listen(SERVER_NAME):
        log.error("The command line and second launches cannot reach this instance: %s", server.errorString())

    app = DesktopNoteApp(qapp, store)

    server.newConnection.connect(lambda: answer(server.nextPendingConnection(), app.handle_command, app.show_all))
    app.start()
    return qapp.exec()
