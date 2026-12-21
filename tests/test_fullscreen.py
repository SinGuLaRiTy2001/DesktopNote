"""Full-screen tests: which of the app's windows go behind a full-screen app, and when they return.

The other app's windows and the monitors are simulated; no real window is moved.
"""
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

from desktopnote import fullscreen, win_effects  # noqa: E402

_app = QApplication.instance() or QApplication(sys.argv)
_app.setQuitOnLastWindowClosed(False)

LEFT, RIGHT = (0, 0, 1920, 1080), (1920, 0, 3840, 1080)  # Two monitors.
GAME, EDITOR = 9_000_001, 9_000_002  # Handles of other apps' windows.


class FullscreenWatchTest(unittest.TestCase):
    """A topmost window goes behind an app that fills its monitor, until that monitor is used otherwise."""

    def setUp(self):
        self.notes = [QWidget(None, Qt.Tool) for _ in range(2)]
        for note in self.notes:
            note.show()
            self.addCleanup(note.deleteLater)
            self.addCleanup(note.close)
        self.left, self.right = (int(note.winId()) for note in self.notes)
        self.rects = {self.left: (100, 100, 400, 400), self.right: (2000, 100, 2300, 400),
                      GAME: LEFT, EDITOR: (200, 200, 900, 900)}
        self.order = [self.left, self.right, GAME, EDITOR]  # Front to back.
        self.topmost = {self.left, self.right}
        self.names, self.used, self.shown = {}, GAME, {GAME, EDITOR}
        for name, fake in {
            "monitors": lambda: [(LEFT, LEFT), (RIGHT, RIGHT)],
            "foreground_window": lambda: self.used,
            "window_class": lambda hwnd: self.names.get(hwnd, "App"),
            "window_rect": self.rects.get,
            "fills": lambda hwnd, monitor: hwnd in self.shown and self.rects[hwnd] == monitor,
            "is_topmost": lambda hwnd: hwnd in self.topmost,
            "windows_behind": lambda hwnd: self.order[self.order.index(hwnd) + 1:],
            "place_below": self.place_below,
            "set_topmost": lambda hwnd, on: self.topmost.add(hwnd),
        }.items():
            patch = mock.patch.object(win_effects, name, fake)
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(fullscreen._behind.clear)
        self.watch = fullscreen.FullscreenWatch()

    def place_below(self, hwnd, above):
        self.topmost.discard(hwnd)
        self.order.remove(hwnd)
        self.order.insert(self.order.index(above) + 1, hwnd)

    def assert_behind(self, *hwnds):
        self.watch.check()
        self.assertEqual({hwnd for hwnd in (self.left, self.right) if fullscreen.is_behind(hwnd)}, set(hwnds))
        self.assertEqual(self.topmost, {self.left, self.right} - set(hwnds))

    def test_only_notes_on_its_monitor_go_behind_a_full_screen_app(self):
        self.assert_behind(self.left)
        self.assertIn(self.left, self.order[self.order.index(GAME):])

    def test_an_app_that_does_not_fill_the_monitor_changes_nothing(self):
        self.used = EDITOR
        self.assert_behind()

    def test_the_desktop_is_no_full_screen_app(self):
        self.names[GAME] = "WorkerW"
        self.assert_behind()

    def test_notes_return_when_the_app_closes(self):
        self.assert_behind(self.left)
        self.shown.discard(GAME)
        self.used = 0
        self.assert_behind()

    def test_notes_return_when_another_window_there_is_used(self):
        self.assert_behind(self.left)
        self.used = EDITOR
        self.assert_behind()

    def test_using_the_other_monitor_or_the_task_switcher_keeps_them_behind(self):
        self.assert_behind(self.left)
        self.used, self.rects[EDITOR] = EDITOR, (2000, 200, 2900, 900)
        self.assert_behind(self.left)
        self.rects[EDITOR], self.names[EDITOR] = LEFT, "XamlExplorerHostIslandWindow"
        self.assert_behind(self.left)

    def test_notes_keep_their_order(self):
        self.rects[self.right] = (500, 100, 800, 400)
        self.assert_behind(self.left, self.right)
        self.assertLess(self.order.index(self.left), self.order.index(self.right))


if __name__ == "__main__":
    unittest.main()
