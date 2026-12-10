"""Keyboard tests: Tab moves between items, Ctrl+Enter adds one, Ctrl+E switches editing.

Builds real note windows; CI runs them with QT_QPA_PLATFORM=offscreen.
"""
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from desktopnote.models import Item, Note  # noqa: E402
from desktopnote.note_window import NoteWindow  # noqa: E402
from desktopnote.theme import LIGHT  # noqa: E402

_app = QApplication.instance() or QApplication(sys.argv)
_app.setQuitOnLastWindowClosed(False)


class KeyboardTest(unittest.TestCase):
    """Shortcuts move the focus and add items without touching the text."""

    def setUp(self):
        items = [Item(type="text", text="Alpha"), Item(type="todo", text="Beta")]
        self.win = NoteWindow(Note(w=280, h=240, title="Title", items=items), LIGHT, 60, 1.0)
        self.win.show()
        self.win.activateWindow()
        QTest.qWait(50)

    def tearDown(self):
        self.win.close()
        self.win.deleteLater()

    def editor(self, i):
        return self.win.rows[i].editor

    def test_tab_moves_to_the_next_item_and_back(self):
        self.win.set_editing(True)
        self.win.rows[0].focus_editor()
        QTest.keyClick(self.editor(0), Qt.Key_Tab)
        self.assertTrue(self.editor(1).hasFocus())
        self.assertEqual(self.editor(1).textCursor().position(), 0, "the caret starts at the beginning")
        QTest.keyClick(self.editor(1), Qt.Key_Backtab, Qt.ShiftModifier)
        self.assertTrue(self.editor(0).hasFocus())
        QTest.keyClick(self.editor(0), Qt.Key_Backtab, Qt.ShiftModifier)
        self.assertTrue(self.win.title_edit.hasFocus())
        QTest.keyClick(self.win.title_edit, Qt.Key_Tab)
        self.assertTrue(self.editor(0).hasFocus())
        self.assertEqual([r.item.text for r in self.win.rows], ["Alpha", "Beta"], "no text changed")

    def test_tab_on_the_last_item_adds_one_unless_it_is_empty(self):
        self.win.set_editing(True)
        self.win.rows[1].focus_editor()
        QTest.keyClick(self.editor(1), Qt.Key_Tab)
        self.assertEqual(len(self.win.rows), 3)
        self.assertEqual(self.win.rows[2].item.type, "todo", "a to-do continues a to-do")
        self.assertTrue(self.editor(2).hasFocus())
        QTest.keyClick(self.editor(2), Qt.Key_Tab)
        self.assertEqual(len(self.win.rows), 3, "no second empty item")

    def test_ctrl_enter_adds_an_item_below(self):
        self.win.set_editing(True)
        self.win.rows[0].focus_editor()
        QTest.keyClick(self.editor(0), Qt.Key_Return, Qt.ControlModifier)
        self.assertEqual([r.item.text for r in self.win.rows], ["Alpha", "", "Beta"], "no line break typed")
        self.assertTrue(self.editor(1).hasFocus())

    def test_ctrl_e_switches_editing(self):
        QTest.keyClick(self.win, Qt.Key_E, Qt.ControlModifier)
        self.assertTrue(self.win.editing)
        self.assertTrue(any(r.editor.hasFocus() for r in self.win.rows), "an item takes the focus")
        QTest.keyClick(self.win.focusWidget(), Qt.Key_E, Qt.ControlModifier)
        self.assertFalse(self.win.editing)

    def test_switching_on_an_empty_note_adds_an_item(self):
        empty = NoteWindow(Note(w=280, h=240), LIGHT, 60, 1.0)
        empty.show()
        QTest.qWait(50)
        try:
            empty.toggle_editing()
            self.assertEqual(len(empty.rows), 1)
            self.assertTrue(empty.rows[0].editor.hasFocus())
        finally:
            empty.close()
            empty.deleteLater()


if __name__ == "__main__":
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    unittest.main()
