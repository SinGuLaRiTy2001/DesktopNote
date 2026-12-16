"""Menu tests: a widget row in a glass menu gets its Enter; entering the menu leaves rows highlighting.

Builds a real menu; CI runs it with QT_QPA_PLATFORM=offscreen.
"""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtCore import QEvent, QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QEnterEvent, QMouseEvent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QWidget, QWidgetAction  # noqa: E402

from desktopnote import icons, motion  # noqa: E402
from desktopnote.controls import SegmentedControl  # noqa: E402
from desktopnote.menus import glass_menu  # noqa: E402
from desktopnote.theme import LIGHT  # noqa: E402

_app = QApplication.instance() or QApplication(sys.argv)
_app.setQuitOnLastWindowClosed(False)


class WidgetRowEnterTest(unittest.TestCase):
    """A widget row that the pointer reaches from just above its top edge."""

    def setUp(self):
        self.owner = QWidget()
        self.menu = glass_menu(LIGHT, self.owner)
        self.menu.addAction("Above")
        self.menu.addSeparator()
        self.row = SegmentedControl(LIGHT, [("en", "English"), ("zh", "中文")], "en")
        action = QWidgetAction(self.menu)
        action.setDefaultWidget(self.row)
        self.menu.addAction(action)
        self.menu.popup(QPoint(300, 300))
        QTest.qWait(motion.POP_IN_MS + 50)

    def tearDown(self):
        self.menu.close()
        self.owner.deleteLater()
        QTest.qWait(motion.POP_OUT_MS + 50)

    def move(self, window_y: float, exact_y: float) -> None:
        """Sends the menu's window a move as Qt on Windows does at 125 %.

        Args:
            window_y: The window position, which Qt rounds to whole logical pixels.
            exact_y: Where the pointer is, in menu coordinates, as its global position says.
        """
        exact = QPointF(60, exact_y)
        move = QMouseEvent(QEvent.MouseMove, QPointF(60, window_y), QPointF(60, window_y),
                           QPointF(self.menu.mapToGlobal(exact)), Qt.NoButton, Qt.NoButton, Qt.NoModifier)
        QApplication.sendEvent(self.menu.windowHandle(), move)

    def test_the_menu_is_the_active_popup(self):
        self.assertIs(QApplication.activePopupWidget(), self.menu, "the case the workaround is for")

    def test_a_row_reached_from_just_above_gets_its_enter(self):
        top = self.row.y()
        self.move(top - 5, top - 5)
        self.move(top, top - 0.4)  # Rounded onto the row, still above it.
        self.assertFalse(self.row.underMouse())
        self.move(top, top + 0.4)
        self.assertTrue(self.row.underMouse(), "the Enter that shows the row's hand cursor")

    def test_entering_the_menu_still_highlights_its_rows(self):
        above = self.menu.actions()[0]
        y = self.menu.actionGeometry(above).center().y()
        point = QPointF(60, y)
        QApplication.sendEvent(self.menu.windowHandle(),
                               QEnterEvent(point, point, QPointF(self.menu.mapToGlobal(point))))
        self.move(y, y)
        self.assertIs(self.menu._lit, above, "the pointer came in from outside, not from a widget row")

    def test_a_move_on_whole_pixels_is_left_alone(self):
        top = self.row.y()
        self.move(top - 5, top - 5)
        self.move(top + 10, top + 10)
        self.assertTrue(self.row.underMouse())


class HighlightTest(unittest.TestCase):
    """The row highlight beside separators."""

    def test_the_highlight_meets_the_separators_at_every_scale(self):
        owner = QWidget()
        menu = glass_menu(LIGHT, owner)
        for _ in range(4):
            menu.addAction("Row")
            menu.addSeparator()
        menu.addAction("Row")
        menu.resize(menu.sizeHint())
        actions = menu.actions()
        for dpr in (1.0, 1.25, 1.5, 1.75, 2.0):
            with mock.patch.object(menu, "devicePixelRatioF", return_value=dpr):
                for i in range(1, len(actions), 2):
                    with self.subTest(dpr=dpr, separator=i):
                        top, bottom = menu._separator_line(actions[i])
                        self.assertAlmostEqual(menu._highlight_rect(actions[i - 1]).bottom(), top)
                        self.assertAlmostEqual(menu._highlight_rect(actions[i + 1]).top(), bottom)
        owner.deleteLater()


class ProgressRingTest(unittest.TestCase):
    """A row's progress ring: how much of it is dark."""

    def dark(self, share: float | None) -> int:
        """Returns the number of pixels in the done colour at the right edge of a row."""
        owner = QWidget()
        menu = glass_menu(LIGHT, owner)
        menu.set_progress(menu.addAction("Note"), share)
        menu.resize(menu.sizeHint())
        image = menu.grab().toImage()
        done = QColor(LIGHT.secondary).lightness()
        left = round((menu.width() - 30) * image.devicePixelRatio())
        found = sum(abs(image.pixelColor(x, y).lightness() - done) < 12 and image.pixelColor(x, y).alpha() > 200
                    for x in range(left, image.width()) for y in range(image.height()))
        owner.deleteLater()
        return found

    def test_the_ring_fills_and_closes_only_when_all_is_done(self):
        none, empty, first, half, nearly, full = (self.dark(s) for s in (None, 0.0, 0.01, 0.5, 0.999, 1.0))
        self.assertEqual((none, empty), (0, 0))
        self.assertTrue(0 < first < half < nearly < full, (first, half, nearly, full))

    def test_the_ring_mirrors_the_tag_dot(self):
        owner = QWidget()
        menu = glass_menu(LIGHT, owner)
        action = menu.addAction("Note")
        action.setIcon(icons.dot("#000000", LIGHT.tertiary))
        menu.set_progress(action, 1.0)
        menu.resize(menu.sizeHint())
        image = menu.grab().toImage()
        dpr, width = image.devicePixelRatio(), image.width()
        panel = image.pixelColor(width // 2, round(4 * dpr)).lightness()

        def ink(x0: int, x1: int) -> tuple[int, int, int, int]:
            """Returns the left, right, top and bottom of what is drawn between two columns."""
            found = [(x, y) for x in range(x0, x1) for y in range(round(4 * dpr), image.height() - round(4 * dpr))
                     if panel - image.pixelColor(x, y).lightness() > 60]
            xs, ys = zip(*found)
            return min(xs), max(xs), min(ys), max(ys)

        dot = ink(round(4 * dpr), round(30 * dpr))
        ring = ink(width - round(31 * dpr), width - round(4 * dpr))
        self.assertAlmostEqual((dot[2] + dot[3]) / 2, (ring[2] + ring[3]) / 2, delta=0.5, msg="level")
        self.assertAlmostEqual(dot[0], width - 1 - ring[1], delta=1, msg="as far from its edge")
        owner.deleteLater()


if __name__ == "__main__":
    unittest.main()
