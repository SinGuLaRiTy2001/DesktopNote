"""Line limit tests: a long item shows its first lines in a note, fading out, until opened.

Builds real note windows; CI runs them with QT_QPA_PLATFORM=offscreen.
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from desktopnote import motion  # noqa: E402
from desktopnote.items import MAX_LINES  # noqa: E402
from desktopnote.models import Item, Note  # noqa: E402
from desktopnote.note_window import TEAR_OUT, NoteWindow  # noqa: E402
from desktopnote.theme import LIGHT  # noqa: E402

_app = QApplication.instance() or QApplication(sys.argv)
_app.setQuitOnLastWindowClosed(False)

LONG = "\n".join(f"Line {i}" for i in range(1, 13))
WRAPPED = "word " * 120


class LineLimitTest(unittest.TestCase):
    """Cutting long items off, opening them, and showing them in full while edited."""

    def setUp(self):
        items = [Item(text=LONG), Item(text="Short"), Item(text=WRAPPED), Item(text="```\n" + LONG + "\n```")]
        self.note = Note(x=400, y=200, w=280, h=600, items=items)
        self.win = NoteWindow(self.note, LIGHT, 60, 1.0)
        self.win.notes_source = lambda: [self.note]
        self.win.show()
        self.win.activateWindow()
        QTest.qWait(50)

    def tearDown(self):
        self.win.close_panels()
        self.win.close()
        self.win.deleteLater()
        QTest.qWait(10)

    def settle(self):
        QTest.qWait(motion.ITEM_IN_MS + 80)

    def line_height(self, row):
        return row.editor.fontMetrics().lineSpacing()

    def test_a_long_item_shows_its_first_lines(self):
        long, short, wrapped, code = self.win.rows
        self.assertTrue(long.editor.clamped)
        self.assertFalse(short.editor.clamped)
        for row in (long, wrapped):
            with self.subTest(text=row.item.text[:10]):
                self.assertAlmostEqual(row.editor.height(), MAX_LINES * self.line_height(row), delta=8)
        self.assertTrue(wrapped.editor.clamped, "wrapped lines count as shown")
        self.assertTrue(code.editor.clamped, "hidden fences are room, not lines")

    def test_an_item_of_exactly_the_limit_shows_in_full(self):
        self.win.rows[1].editor.setPlainText("\n".join("x" * MAX_LINES))
        self.assertFalse(self.win.rows[1].editor.clamped)

    def test_a_click_opens_the_item_and_a_click_elsewhere_closes_it(self):
        long, short = self.win.rows[:2]
        cut = long.height()
        QTest.mouseClick(long.editor.viewport(), Qt.LeftButton, pos=QPoint(20, 10))
        self.settle()
        self.assertTrue(long.editor.expanded)
        self.assertFalse(long.editor.clamped)
        self.assertGreater(long.height(), cut + 5 * self.line_height(long))
        QTest.mouseClick(short.editor.viewport(), Qt.LeftButton, pos=QPoint(10, 8))
        self.settle()
        self.assertFalse(long.editor.expanded)
        self.assertEqual(long.height(), cut)

    def test_opening_and_closing_ease_the_row_height(self):
        long, short = self.win.rows[:2]
        cut = long.height()
        QTest.mouseClick(long.editor.viewport(), Qt.LeftButton, pos=QPoint(20, 10))
        QTest.qWait(motion.ITEM_IN_MS // 3)
        self.assertLess(cut, long.height())
        self.assertLess(long.height(), long.editor.height(), "still growing towards the full text")
        self.settle()
        full = long.height()
        QTest.mouseClick(short.editor.viewport(), Qt.LeftButton, pos=QPoint(10, 8))
        QTest.qWait(motion.ITEM_IN_MS // 3)
        self.assertLess(cut, long.height())
        self.assertLess(long.height(), full, "shrinking back")

    def test_a_click_that_selects_text_does_not_open_the_item(self):
        long = self.win.rows[0]
        viewport = long.editor.viewport()
        QTest.mousePress(viewport, Qt.LeftButton, pos=QPoint(5, 10))
        QTest.mouseMove(viewport, QPoint(60, 30))
        QTest.mouseRelease(viewport, Qt.LeftButton, pos=QPoint(60, 30))
        self.assertFalse(long.editor.expanded)

    def test_editing_shows_items_in_full(self):
        self.win.set_editing(True)
        self.settle()
        self.assertFalse(any(row.editor.clamped for row in self.win.rows))
        self.win.set_editing(False)
        self.settle()
        self.assertTrue(self.win.rows[0].editor.clamped)

    def test_a_search_match_in_the_hidden_part_opens_the_item(self):
        self.win.open_search()
        QTest.keyClicks(self.win.search_bar.field, "Line 11")
        self.settle()
        self.assertTrue(self.win.rows[0].editor.expanded)
        self.win.close_search()
        self.settle()
        self.assertFalse(self.win.rows[0].editor.expanded)

    def test_a_search_match_in_view_leaves_the_item_cut_off(self):
        self.win.open_search()
        QTest.keyClicks(self.win.search_bar.field, "Line 2")
        self.settle()
        self.assertFalse(self.win.rows[0].editor.expanded)

    def test_a_cut_off_item_does_not_scroll_its_text(self):
        editor = self.win.rows[0].editor
        editor.verticalScrollBar().setValue(40)
        self.assertEqual(editor.verticalScrollBar().value(), 0)

    def test_a_panel_shows_the_whole_item(self):
        win, row = self.win, self.win.rows[0]
        grab = row.mapToGlobal(QPoint(10, 5))
        win._drag_started(row, grab)
        win._drag_moved(QPoint(win.x() - TEAR_OUT - 10, grab.y()))
        win._drag_moved(grab + QPoint(-200, 40))
        win._drag_finished()
        QTest.qWait(50)
        self.assertFalse(win.panels[row.item.id].rows[0].editor.clamped)


if __name__ == "__main__":
    unittest.main()
