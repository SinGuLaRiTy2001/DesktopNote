"""Item delete tests: holding × deletes an item, and the undo bar brings it back.

Builds real note windows; CI runs them with QT_QPA_PLATFORM=offscreen.
"""
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from desktopnote.items import HoldDeleteButton  # noqa: E402
from desktopnote.models import Item, Note  # noqa: E402
from desktopnote.note_window import NoteWindow  # noqa: E402
from desktopnote.theme import LIGHT  # noqa: E402

_app = QApplication.instance() or QApplication(sys.argv)
_app.setQuitOnLastWindowClosed(False)

HOLD = HoldDeleteButton.HOLD_MS


class ItemDeleteTest(unittest.TestCase):
    """Holding × for HOLD_MS deletes; letting go early does not; Undo restores in place."""

    def setUp(self):
        items = [Item(type="todo", text="A"), Item(type="todo", text="B"), Item(type="text", text="C")]
        self.win = NoteWindow(Note(w=280, h=260, items=items), LIGHT, 60, 1.0)
        self.win.show()
        self.win.set_editing(True)
        QTest.qWait(300)
        self.row = self.win.rows[0]
        self.row._hover = 1.0  # As if the pointer were over it.
        self.row._sync_delete()
        self.deleted = []
        self.row.deleteRequested.connect(self.deleted.append)

    def tearDown(self):
        self.win.close()
        self.win.deleteLater()

    def texts(self):
        return [item.text for item in self.win.note.items]

    def hold(self, row, ms):
        button = row.del_btn
        QTest.mousePress(button, Qt.LeftButton, Qt.NoModifier, QPoint(11, 11))
        QTest.qWait(ms)
        return button

    def test_a_click_does_not_delete(self):
        QTest.mouseClick(self.row.del_btn, Qt.LeftButton)
        QTest.qWait(HOLD + 150)
        self.assertEqual(self.deleted, [])
        self.assertEqual(self.row.del_btn.progress, 0.0)

    def test_the_ring_follows_the_hold(self):
        button = self.hold(self.row, HOLD // 2)
        self.assertGreater(button.progress, 0.3)
        self.assertLess(button.progress, 0.7)
        QTest.mouseRelease(button, Qt.LeftButton, Qt.NoModifier, QPoint(11, 11))
        QTest.qWait(HoldDeleteButton.RETURN_MS + 100)
        self.assertEqual(button.progress, 0.0, "it eases back")
        self.assertEqual(self.deleted, [])

    def test_holding_deletes(self):
        self.hold(self.row, HOLD + 150)
        self.assertEqual(self.deleted, [self.row])
        self.assertEqual(self.texts(), ["B", "C"])

    def test_a_deleted_item_fades_under_the_rows_below(self):
        x, height = self.row.x(), self.row.height()
        self.hold(self.row, HOLD + 140)
        self.assertLess(self.row.graphicsEffect().opacity(), 1.0, "it fades")
        self.assertLess(self.row.maximumHeight(), height, "the rows below move up over it")
        self.assertEqual(self.row.x(), x, "it does not slide sideways")

    def test_an_item_deleted_from_outside_fades_too(self):
        item = self.row.item
        self.win.note.items.remove(item)  # As the command line's delete does.
        self.win.forget_item(item)
        self.assertNotIn(self.row, self.win.rows)
        QTest.qWait(140)
        self.assertLess(self.row.graphicsEffect().opacity(), 1.0, "it fades like a deletion by hand")

    def test_undo_restores_the_latest_deletion_in_place(self):
        self.hold(self.row, HOLD + 150)
        self.hold(self.win.rows[1], HOLD + 150)
        self.assertEqual(self.texts(), ["B"])
        self.assertTrue(self.win.undo_bar.isVisible())
        QTest.mouseClick(self.win.btn_undo, Qt.LeftButton)
        self.assertEqual(self.texts(), ["B", "C"])
        QTest.mouseClick(self.win.btn_undo, Qt.LeftButton)
        self.assertEqual(self.texts(), ["A", "B", "C"])
        QTest.qWait(400)
        self.assertFalse(self.win.undo_bar.isVisible(), "it goes once nothing is left to undo")

    def test_ctrl_z_undoes_while_the_bar_shows(self):
        self.win.rows[1].focus_editor()
        self.hold(self.row, HOLD + 150)
        QTest.keyClick(QApplication.focusWidget() or self.win, Qt.Key_Z, Qt.ControlModifier)
        self.assertEqual(self.texts(), ["A", "B", "C"])

    def test_the_bar_goes_after_a_while(self):
        self.win._undo_timer.setInterval(200)
        self.hold(self.row, HOLD + 150)
        QTest.qWait(200 + 300)
        self.assertFalse(self.win.undo_bar.isVisible())
        self.win.undo()
        self.assertEqual(self.texts(), ["A", "B", "C"], "Ctrl+Z still brings it back")

    def test_leaving_edit_mode_drops_the_bar(self):
        self.hold(self.row, HOLD + 150)
        self.win.set_editing(False)
        QTest.qWait(300)
        self.assertFalse(self.win.undo_bar.isVisible())


if __name__ == "__main__":
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    unittest.main()
