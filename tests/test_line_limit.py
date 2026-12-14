"""Line limit tests: a long item shows its first lines in a note, fading out, until opened.

Builds real note windows; CI runs them with QT_QPA_PLATFORM=offscreen.
"""
import math
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtCore import QEvent, QObject, QPoint, QRect, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from desktopnote import motion  # noqa: E402
from desktopnote.items import MAX_LINES  # noqa: E402
from desktopnote.models import Item, Note  # noqa: E402
from desktopnote.note_window import TEAR_OUT, NoteWindow  # noqa: E402
from desktopnote.theme import LIGHT  # noqa: E402

_app = QApplication.instance() or QApplication(sys.argv)
_app.setQuitOnLastWindowClosed(False)

LONG = "\n".join(f"Line {i}" for i in range(1, 25))
WRAPPED = "word " * 120


class _Moves(QObject):
    """Calls back on every move of the widget it filters."""

    def __init__(self, moved):
        super().__init__()
        self.moved = moved

    def eventFilter(self, obj, ev):
        if ev.type() == QEvent.Move:
            self.moved()
        return False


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
        QTest.qWait(max(motion.ITEM_IN_MS, motion.UNFOLD_MS) + 80)

    def line_height(self, row):
        return row.editor.fontMetrics().lineSpacing()

    def line_bottoms(self, row):
        """Returns the bottom of each line of the row's text, in editor pixels, as laid out."""
        doc = row.editor.document()
        bottoms, block = [], doc.begin()
        while block.isValid():
            top = doc.documentLayout().blockBoundingRect(block).top()
            lines = block.layout()
            bottoms += [top + lines.lineAt(i).y() + lines.lineAt(i).height() for i in range(lines.lineCount())]
            block = block.next()
        return bottoms

    def test_a_long_item_shows_its_first_lines(self):
        long, short, wrapped, code = self.win.rows
        self.assertTrue(long.editor.clamped)
        self.assertFalse(short.editor.clamped)
        for row in (long, wrapped):
            with self.subTest(text=row.item.text[:10]):
                shown = self.line_bottoms(row)[MAX_LINES - 1]
                self.assertGreaterEqual(row.editor.height(), shown, "the last line shown is whole")
                self.assertLess(row.editor.height(), shown + self.line_height(row), "and the next one is cut")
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

    def test_opening_and_closing_unfold_the_text_in_place(self):
        long, short = self.win.rows[:2]
        cut, text_cut = long.height(), long.editor.height()
        QTest.mouseClick(long.editor.viewport(), Qt.LeftButton, pos=QPoint(20, 10))
        QTest.qWait(motion.UNFOLD_MS // 2)
        # Applies the layouts still pending from the last animation step, as Qt does before it
        # paints: the editor's height reaches the row, then the note's content, one level a pass.
        for _level in range(4):
            QApplication.sendPostedEvents(None, QEvent.LayoutRequest)
        self.assertLess(text_cut, long.editor.height())
        self.assertTrue(long.editor.clamped, "the text fades out at the moving edge")
        self.assertEqual(long.height() - long.editor.height(), cut - text_cut, "the row follows the text")
        self.settle()
        text_full = long.editor.height()
        self.assertFalse(long.editor.clamped)
        QTest.mouseClick(short.editor.viewport(), Qt.LeftButton, pos=QPoint(10, 8))
        QTest.qWait(motion.UNFOLD_MS // 6)
        self.assertGreater(long.editor.height(), (text_cut + text_full) / 2, "folds, not cut off first")
        self.settle()
        self.assertEqual(long.editor.height(), text_cut)

    def test_the_text_stays_in_place_while_it_folds(self):
        long = self.win.rows[0]
        long.set_expanded(True)
        self.settle()
        top = long.editor.y()
        tops = {top}
        watch = _Moves(lambda: tops.add(long.editor.y()))
        long.editor.installEventFilter(watch)
        long.set_expanded(False)
        self.settle()
        long.editor.removeEventFilter(watch)
        self.assertEqual(tops, {top}, "the text shrinks a frame before its row and must not drop")

    def test_folded_text_looks_the_same_as_unfolded_above_its_fade(self):
        # Only fractional display scaling shows a difference: run it on a 125 % screen with
        # QT_QPA_PLATFORM=windows. Offscreen, at 100 %, it passes either way.
        long = self.win.rows[0]
        view = long.editor.viewport()
        top = view.mapTo(self.win, QPoint(0, 0))
        above = QRect(top.x(), top.y(), view.width(), view.height() - math.ceil(long.editor.fade_span()))

        def shot():
            full = self.win.grab().toImage()  # The whole window, so the text keeps its pixel grid.
            scale = full.devicePixelRatio()
            return full.copy(QRect(round(above.x() * scale), round(above.y() * scale),
                                   round(above.width() * scale), round(above.height() * scale)))

        folded = shot()
        long.set_expanded(True)
        self.settle()
        self.assertEqual(folded, shot(), "folding must not move or redraw the lines that stay")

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
