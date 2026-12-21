"""Keeps notes out of the way of a full-screen app, such as a game or a video.

While an app fills a monitor, the notes, panels and pictures that stay on top there go behind it,
and those hidden at an edge ignore the cursor. They come back once the app is closed or minimised,
or another window on that monitor is in use; using another monitor does not bring them back.
"""
from __future__ import annotations

from PySide6.QtCore import QObject, Qt, QTimer
from PySide6.QtWidgets import QApplication

from . import win_effects
from .snapping import Rect, overlap

CHECK_MS = 500  # Apps can turn full-screen without coming to the front, so this is polled.
# Window classes of the desktop, and of Start and search: they can fill a monitor.
SHELL = {"Progman", "WorkerW", "Windows.UI.Core.CoreWindow"}
# Window classes of the task switcher, in use only until a window is chosen.
SWITCHER = {"XamlExplorerHostIslandWindow", "MultitaskingViewFrame", "ForegroundStaging"}

_behind: set[int] = set()  # Handles of the windows put behind a full-screen app.


def is_behind(hwnd: int) -> bool:
    """Returns whether a window of this app is kept behind a full-screen app."""
    return hwnd in _behind


class FullscreenWatch(QObject):
    """Puts this app's topmost windows behind full-screen apps, and back on top afterwards."""

    def __init__(self, parent: QObject | None = None):
        """Sets up the watch; start() begins it."""
        super().__init__(parent)
        self._apps: dict[Rect, int] = {}  # The full-screen app on each monitor that has one.
        self._timer = QTimer(self)
        self._timer.setInterval(CHECK_MS)
        self._timer.timeout.connect(self.check)

    def start(self) -> None:
        """Starts checking for full-screen apps."""
        self._timer.start()

    def check(self) -> None:
        """Looks for full-screen apps now and moves this app's windows accordingly."""
        monitors = [full for full, _work in win_effects.monitors()]
        own = {int(w.winId()) for w in QApplication.topLevelWidgets()
               if w.isVisible() and w.windowType() == Qt.Tool}
        self._find_apps(monitors, own)
        _behind.intersection_update(own)
        if not self._apps and not _behind:
            return
        placed = {app: win_effects.windows_behind(app) for app in self._apps.values()}
        lower, lift = [], []
        for hwnd in own:
            app = self._apps.get(_monitor_of(hwnd, monitors))
            if app and win_effects.is_topmost(hwnd):
                _behind.add(hwnd)
                if hwnd not in placed[app]:
                    lower.append((hwnd, app))
            elif not app and hwnd in _behind:
                lift.append(hwnd)
        # From the back to the front, so the windows keep their order.
        for hwnd, app in sorted(lower, key=lambda pair: _windows_below(pair[0])):
            win_effects.place_below(hwnd, app)
        for hwnd in sorted(lift, key=_windows_below):
            win_effects.set_topmost(hwnd, True)
            _behind.discard(hwnd)

    def _find_apps(self, monitors: list[Rect], own: set[int]) -> None:
        """Updates the full-screen app on each monitor.

        Args:
            monitors: The monitors' rects.
            own: Handles of this app's windows, which never count as full-screen.
        """
        self._apps = {monitor: app for monitor, app in self._apps.items()
                      if monitor in monitors and win_effects.fills(app, monitor)}
        used = win_effects.foreground_window()
        name = win_effects.window_class(used) if used else ""
        if not used or name in SWITCHER:
            return
        self._apps.pop(_monitor_of(used, monitors), None)
        if name not in SHELL and used not in own:
            self._apps.update({monitor: used for monitor in monitors if win_effects.fills(used, monitor)})


def _monitor_of(hwnd: int, monitors: list[Rect]) -> Rect | None:
    """Returns the monitor that shows most of a window, or None if none shows any."""
    rect = win_effects.window_rect(hwnd)
    best = max(monitors, key=lambda monitor: overlap(rect, monitor), default=None) if rect else None
    return best if best and overlap(rect, best) > 0 else None


def _windows_below(hwnd: int) -> int:
    """Returns how many windows are behind a window: more for one nearer the front."""
    return len(win_effects.windows_behind(hwnd))
