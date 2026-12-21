"""Title tests: a long title wraps and its height eases; scrolled rows show through a frosted header.

Builds real note windows; CI runs them with QT_QPA_PLATFORM=offscreen.
"""
import os
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtCore import QMimeData, Qt  # noqa: E402
from PySide6.QtGui import QImage  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from desktopnote import motion  # noqa: E402
from desktopnote.models import Item, Note  # noqa: E402
from desktopnote.note_window import NoteWindow  # noqa: E402
from desktopnote.theme import LIGHT  # noqa: E402

_app = QApplication.instance() or QApplication(sys.argv)
_app.setQuitOnLastWindowClosed(False)

LONG = "Weekend trip to the lake: the full packing list"


class TitleTest(unittest.TestCase):
    """The title wraps onto more lines, eases to its new height and stays one paragraph."""

    def setUp(self):
        items = [Item(type="todo", text=f"Item {i}") for i in range(20)]
        self.win = NoteWindow(Note(w=240, h=280, title="Trip", items=items), LIGHT, 60, 1.0)
        self.win.show()
        self.win.set_editing(True)
        self.title = self.win.title_edit
        self.wait_until(lambda: self.win._mode_tween.progress >= 1 and self.title.height() == self.title._height_target)

    def tearDown(self):
        self.win.close()
        self.win.deleteLater()

    def wait_until(self, done) -> None:
        """Runs the event loop until done() is true, for at most 10 s: animations take longer on a busy machine."""
        deadline = time.monotonic() + 10
        while not done() and time.monotonic() < deadline:
            QTest.qWait(20)

    def test_a_long_title_wraps_and_eases_taller(self):
        one_line = self.title.height()
        self.title.setPlainText(LONG)
        self.assertLess(self.title.height(), one_line * 1.8, "it grows over time, not at once")
        self.wait_until(lambda: self.title.height() > one_line * 1.5)
        self.assertGreater(self.title.height(), one_line * 1.5)
        self.assertEqual(self.win.note.title, LONG)

    def test_it_shrinks_back(self):
        one_line = self.title.height()
        self.title.setPlainText(LONG)
        self.wait_until(lambda: self.title.height() > one_line * 1.5)
        self.title.setPlainText("Trip")
        self.wait_until(lambda: self.title.height() == one_line)
        self.assertEqual(self.title.height(), one_line)

    def test_enter_goes_on_to_the_items_without_a_new_line(self):
        self.title.setFocus()
        for modifiers in (Qt.NoModifier, Qt.ShiftModifier):
            QTest.keyClick(self.title, Qt.Key_Return, modifiers)
            self.assertNotIn("\n", self.title.toPlainText())
            self.title.setFocus()

    def test_pasting_keeps_one_line(self):
        self.title.setFocus()
        self.title.move_to_end()
        data = QMimeData()
        data.setText("Two\nlines")
        self.title.insertFromMimeData(data)
        self.assertEqual(self.title.toPlainText(), "TripTwo lines")


class HeaderGlassTest(unittest.TestCase):
    """Rows scrolled up out of view show blurred behind the title; unscrolled, the header is clear."""

    def setUp(self):
        items = [Item(type="todo", text=f"Item {i}") for i in range(20)]
        self.win = NoteWindow(Note(w=260, h=280, title="Trip", items=items), LIGHT, 60, 1.0)
        self.win.show()
        QTest.qWait(100)
        self.glass = self.win.header_glass

    def tearDown(self):
        self.win.close()
        self.win.deleteLater()

    def painted(self) -> int:
        image = self.glass.grab().toImage().convertToFormat(QImage.Format_ARGB32)
        return sum(1 for y in range(image.height()) for x in range(image.width())
                   if image.pixelColor(x, y).alpha() > 0)

    def test_it_covers_the_area_above_the_rows(self):
        self.assertEqual(self.glass.geometry().bottom() + 1, self.win.scroll.y())

    def test_clear_until_scrolled(self):
        self.assertEqual(self.painted(), 0)
        self.win.scroll.verticalScrollBar().setValue(60)
        self.assertGreater(self.painted(), 0)

    def test_it_follows_the_title_height(self):
        self.win.set_editing(True)
        self.win.title_edit.setPlainText(LONG)
        QTest.qWait(motion.ITEM_IN_MS + motion.MODE_MS + 100)
        self.assertEqual(self.glass.geometry().bottom() + 1, self.win.scroll.y())


if __name__ == "__main__":
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    unittest.main()
