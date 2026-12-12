"""Scroll tests: a note with more items than fit scrolls smoothly, bounces at its ends and follows the caret.

Builds real note windows; CI runs them with QT_QPA_PLATFORM=offscreen.
"""
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtCore import QElapsedTimer, QEvent, QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QWheelEvent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from desktopnote import motion, win_effects  # noqa: E402
from desktopnote.controls import OverlayScrollBar  # noqa: E402
from desktopnote.models import Item, Note  # noqa: E402
from desktopnote.note_window import NoteWindow  # noqa: E402
from desktopnote.theme import LIGHT  # noqa: E402

_app = QApplication.instance() or QApplication(sys.argv)
_app.setQuitOnLastWindowClosed(False)


def _wheel(widget, notches: int) -> None:
    """Sends a mouse-wheel event of ``notches`` notches (negative = down) to ``widget``."""
    pos = QPointF(widget.width() / 2, widget.height() / 2)
    event = QWheelEvent(pos, widget.mapToGlobal(pos), QPoint(), QPoint(0, 120 * notches),
                        Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)
    QApplication.sendEvent(widget, event)


class SmoothScrollTest(unittest.TestCase):
    """The wheel, the track and new rows glide the content; dragging the handle does not."""

    def setUp(self):
        self._effects = win_effects.animation_effects_on
        win_effects.animation_effects_on = lambda: True  # CI runners turn animation effects off.
        items = [Item(type="todo", text=f"Item {i}") for i in range(30)]
        self.win = NoteWindow(Note(w=260, h=260, items=items), LIGHT, 60, 1.0)
        self.win.show()
        QTest.qWait(50)
        self.bar = self.win.scroll.verticalScrollBar()
        self.assertGreater(self.bar.maximum(), 0, "the note should be able to scroll")

    def tearDown(self):
        win_effects.animation_effects_on = self._effects
        self.win.close()
        self.win.deleteLater()

    def record(self, ms: int) -> list[int]:
        """Returns the scroll value sampled every few milliseconds for ``ms`` milliseconds."""
        values, clock = [], QElapsedTimer()
        clock.start()
        while clock.elapsed() < ms:
            QTest.qWait(4)
            values.append(self.bar.value())
        return values

    def assert_glides(self, values: list[int], target: int) -> None:
        """Checks that ``values`` move monotonically to ``target`` in several steps."""
        self.assertEqual(values[-1], target)
        self.assertGreater(len(set(values)), 3, f"jumped instead of gliding: {values}")
        steps = [b - a for a, b in zip(values, values[1:])]
        self.assertTrue(all(s >= 0 for s in steps) or all(s <= 0 for s in steps), values)

    def test_wheel_glides(self):
        _wheel(self.win.scroll.viewport(), -1)
        self.assertLess(self.bar.value(), 60, "the first frame should not be the destination")
        self.assert_glides(self.record(OverlayScrollBar.SCROLL_MS + 150), 60)

    def test_quick_notches_add_up(self):
        for _ in range(3):
            _wheel(self.win.scroll.viewport(), -1)
            QTest.qWait(30)
        self.assert_glides(self.record(OverlayScrollBar.SCROLL_MS + 150), 180)

    def test_wheel_stops_at_the_ends(self):
        _wheel(self.win.scroll.viewport(), 3)
        self.assertEqual(self.record(OverlayScrollBar.SCROLL_MS + 100)[-1], 0)
        for _ in range(100):
            _wheel(self.win.scroll.viewport(), -1)
        self.assertEqual(self.record(OverlayScrollBar.SCROLL_MS + 100)[-1], self.bar.maximum())

    def test_track_click_glides_one_page(self):
        indicator = self.win.scroll_indicator
        indicator.flash()
        QTest.qWait(OverlayScrollBar.FADE_IN_MS + 50)
        below_handle = QPoint(indicator.width() // 2, indicator.height() - 4)
        QTest.mouseClick(indicator, Qt.LeftButton, Qt.NoModifier, below_handle)
        self.assert_glides(self.record(OverlayScrollBar.SCROLL_MS + 150), self.bar.pageStep())

    def test_setting_the_value_stops_a_glide(self):
        _wheel(self.win.scroll.viewport(), -3)
        QTest.qWait(40)
        self.bar.setValue(5)  # As when dragging the handle.
        self.assertEqual(self.record(OverlayScrollBar.SCROLL_MS + 100)[-1], 5)

    def test_new_row_at_the_end_glides_into_view(self):
        row = self.win.add_item("todo")
        values = self.record(OverlayScrollBar.SCROLL_MS + 200)
        self.assert_glides(values, self.bar.maximum())
        bottom = row.mapTo(self.win.scroll.viewport(), QPoint(0, row.height())).y()
        self.assertLessEqual(bottom, self.win.scroll.viewport().height())

    def test_scrolling_rechecks_hover(self):
        checked = []
        original = motion.HoverFx.recheck
        motion.HoverFx.recheck = staticmethod(checked.append)
        try:
            _wheel(self.win.scroll.viewport(), -1)
            self.record(OverlayScrollBar.SCROLL_MS + 100)
        finally:
            motion.HoverFx.recheck = staticmethod(original)
        self.assertIn(self.win, checked, "rows moved under a still cursor must update their hover")
        self.assertLess(len(checked), 30, "rechecks are coalesced")

    def content_shifts(self, ms: int) -> list[int]:
        """Returns how far the content sits from its scroll position, sampled for ``ms`` milliseconds."""
        indicator, shifts, clock = self.win.scroll_indicator, [], QElapsedTimer()
        clock.start()
        while clock.elapsed() < ms:
            QTest.qWait(4)
            shifts.append(indicator.drawn_top() + self.bar.value())
        return shifts

    def test_scrolling_past_the_top_bounces(self):
        _wheel(self.win.scroll.viewport(), 2)
        shifts = self.content_shifts(OverlayScrollBar.BOUNCE_MS + 100)
        self.assertGreater(max(shifts), 0, "the content moves down, away from the top")
        self.assertLessEqual(max(shifts), OverlayScrollBar.BOUNCE_PX)
        self.assertEqual(shifts[-1], 0, "and settles back")

    def test_the_bounce_moves_one_image_smoothly(self):
        _wheel(self.win.scroll.viewport(), 2)
        QTest.qWait(40)
        self.assertLess(self.win.content.y(), -10_000, "the live rows wait out of view")
        QApplication.sendEvent(self.win.scroll, QEvent(QEvent.LayoutRequest))  # The area re-places its content.
        self.assertLess(self.win.content.y(), -10_000, "and are not drawn under the bouncing view")
        shifts = self.content_shifts(OverlayScrollBar.BOUNCE_MS + 100)
        self.assertTrue(any(shift != round(shift) for shift in shifts), "the image moves by fractions of a pixel")
        self.assertEqual(self.win.content.y(), -self.bar.value(), "the live rows are back in place")

    def test_scrolling_past_the_end_bounces_up(self):
        self.bar.setValue(self.bar.maximum())
        _wheel(self.win.scroll.viewport(), -2)
        shifts = self.content_shifts(OverlayScrollBar.BOUNCE_MS + 100)
        self.assertLess(min(shifts), 0)
        self.assertEqual(shifts[-1], 0)
        self.assertEqual(self.bar.value(), self.bar.maximum())

    def test_scrolling_on_at_the_top_holds_without_shaking(self):
        shifts, clock = [], QElapsedTimer()
        clock.start()
        while clock.elapsed() < 500:
            _wheel(self.win.scroll.viewport(), 1)
            QTest.qWait(15)
            if clock.elapsed() > 200:
                shifts.append(self.win.scroll_indicator.drawn_top() + self.bar.value())
        self.assertGreater(min(shifts), 0)
        self.assertLessEqual(max(shifts) - min(shifts), 1, "the content holds still while the wheel goes on")
        settled = self.content_shifts(OverlayScrollBar.BOUNCE_MS + 100)
        self.assertEqual(settled[-1], 0, "and returns once the wheel rests")

    def test_no_bounce_without_animation_effects(self):
        win_effects.animation_effects_on = lambda: False
        _wheel(self.win.scroll.viewport(), 2)
        shifts = self.content_shifts(OverlayScrollBar.BOUNCE_MS)
        self.assertEqual(set(shifts), {0})

    def test_hover_stays_on_its_row_while_bouncing(self):
        self.win.set_editing(True)
        QTest.qWait(motion.MODE_MS + 100)
        first, second = self.win.rows[0], self.win.rows[1]
        QApplication.sendEvent(first, QEvent(QEvent.Enter))
        _wheel(self.win.scroll.viewport(), 2)
        QTest.qWait(30)
        self.assertTrue(self.win.scroll_indicator.bouncing())
        QApplication.sendEvent(first, QEvent(QEvent.Leave))
        QApplication.sendEvent(second, QEvent(QEvent.Enter))
        QTest.qWait(OverlayScrollBar.BOUNCE_MS // 3)
        self.assertGreater(first._hover, 0.9, "the row under the cursor keeps its highlight")
        self.assertEqual(second._hover, 0.0, "a row passing under the cursor is not highlighted")
        QTest.qWait(OverlayScrollBar.BOUNCE_MS)
        self.assertFalse(first.underMouse())
        self.assertLess(first._hover, 0.1, "once settled, the highlight follows the cursor")

    def test_typing_keeps_the_caret_in_view(self):
        self.win.set_editing(True)
        QTest.qWait(motion.MODE_MS + 100)  # The title folds in, shortening the view.
        row = self.win.rows[-1]
        self.bar.setValue(0)
        row.focus_editor()
        for _ in range(6):
            QTest.keyClick(row.editor, Qt.Key_Return, Qt.ShiftModifier)
        QTest.keyClicks(row.editor, "end")
        self.record(OverlayScrollBar.SCROLL_MS + 150)
        caret = row.editor.cursorRect()
        bottom = row.editor.viewport().mapTo(self.win.scroll.viewport(), caret.bottomLeft()).y()
        self.assertLessEqual(bottom, self.win.scroll.viewport().height())
        self.assertGreaterEqual(bottom - caret.height(), 0)


if __name__ == "__main__":
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    unittest.main()
