"""Selection tests: selecting across items, and deleting, replacing, copying and undoing it.

Builds real note windows; CI runs them with QT_QPA_PLATFORM=offscreen.
"""
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtCore import QEvent, QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QMouseEvent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from desktopnote.models import Item, Note  # noqa: E402
from desktopnote.note_window import NoteWindow  # noqa: E402
from desktopnote.theme import LIGHT  # noqa: E402

_app = QApplication.instance() or QApplication(sys.argv)
_app.setQuitOnLastWindowClosed(False)


class SpanSelectionTest(unittest.TestCase):
    """A selection runs on across items; deleting it joins the first and last items, as in one text."""

    def setUp(self):
        items = [Item(type="text", text="Alpha one"), Item(type="todo", text="Beta"), Item(type="text", text="Gamma")]
        self.win = NoteWindow(Note(w=300, h=300, items=items), LIGHT, 60, 1.0)
        self.win.show()
        self.win.activateWindow()
        self.win.set_editing(True)
        QTest.qWait(300)

    def tearDown(self):
        self.win.close()
        self.win.deleteLater()

    def texts(self):
        return [r.item.text for r in self.win.rows]

    def select_by_keys(self, start: int, downs: int, lefts: int = 0):
        """Places the caret at start in the first item and extends with Shift+Down, then Shift+Left."""
        editor = self.win.rows[0].editor
        self.win.rows[0].focus_editor()
        cursor = editor.textCursor()
        cursor.setPosition(start)
        editor.setTextCursor(cursor)
        for key, count in ((Qt.Key_Down, downs), (Qt.Key_Left, lefts)):
            for _ in range(count):
                QTest.keyClick(editor, key, Qt.ShiftModifier)
        return editor

    def drag(self, from_row: int, from_x: int, to_row: int, to_x: int):
        """Presses in one item, moves with the button held into another, and releases."""
        viewport = self.win.rows[from_row].editor.viewport()
        start = QPoint(from_x, 8)
        target = self.win.rows[to_row].editor.viewport()
        end_global = target.mapToGlobal(QPoint(to_x, 8))
        QTest.mousePress(viewport, Qt.LeftButton, Qt.NoModifier, start)
        for kind, buttons in ((QEvent.MouseMove, Qt.LeftButton), (QEvent.MouseButtonRelease, Qt.NoButton)):
            local = QPointF(viewport.mapFromGlobal(end_global))
            QApplication.sendEvent(viewport, QMouseEvent(kind, local, QPointF(end_global), Qt.LeftButton,
                                                         buttons, Qt.NoModifier))

    def test_shift_arrows_select_on_into_the_next_items(self):
        self.select_by_keys(6, downs=2, lefts=2)
        self.assertTrue(self.win.span.active())
        self.assertEqual(self.win.span.text(), "one\nBeta\nGa")
        for row, part in zip(self.win.rows, ("one", "Beta", "Ga")):
            self.assertEqual(row.editor.textCursor().selectedText(), part, "each item shows its part")

    def test_a_drag_selects_across_items(self):
        self.drag(0, 2, 1, 200)
        self.assertTrue(self.win.span.active())
        self.assertTrue(self.win.span.text().endswith("\nBeta"), self.win.span.text())

    def test_delete_joins_the_first_and_last_items(self):
        editor = self.select_by_keys(6, downs=2, lefts=2)
        QTest.keyClick(editor, Qt.Key_Delete)
        self.assertEqual(self.texts(), ["Alpha mma"])
        self.assertEqual([item.text for item in self.win.note.items], ["Alpha mma"])
        self.assertFalse(self.win.span.active())
        self.assertEqual(editor.textCursor().position(), 6, "the caret stays where the selection began")
        QTest.keyClick(editor, Qt.Key_Z, Qt.ControlModifier)
        self.assertEqual(self.texts(), ["Alpha one", "Beta", "Gamma"], "one undo brings it all back")
        self.assertEqual([r.item.type for r in self.win.rows], ["text", "todo", "text"])

    def test_typing_replaces_the_selection_in_the_first_item(self):
        editor = self.select_by_keys(6, downs=1)
        QTest.keyClicks(editor, "X")
        self.assertEqual(self.texts(), ["Alpha X", "Gamma"])

    def test_copy_takes_one_line_per_item(self):
        editor = self.select_by_keys(0, downs=1)
        QTest.keyClick(editor, Qt.Key_C, Qt.ControlModifier)
        self.assertEqual(QApplication.clipboard().text().replace("- [ ] ", ""), self.win.span.text())
        self.assertEqual(self.texts(), ["Alpha one", "Beta", "Gamma"])

    def test_moving_to_another_item_drops_the_old_selection(self):
        first = self.win.rows[0].editor
        self.win.rows[0].focus_editor()
        first.selectAll()
        self.win.rows[2].focus_editor()
        self.assertFalse(first.textCursor().hasSelection())

    def test_an_arrow_key_ends_the_selection(self):
        editor = self.select_by_keys(6, downs=1)
        QTest.keyClick(editor, Qt.Key_Right)
        self.assertFalse(self.win.span.active())
        self.assertFalse(any(r.editor.textCursor().hasSelection() for r in self.win.rows[:1]))


if __name__ == "__main__":
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    unittest.main()
