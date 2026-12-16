"""Menu tests: a widget row in a glass menu gets its Enter; entering the menu leaves rows highlighting.

Builds a real menu; CI runs it with QT_QPA_PLATFORM=offscreen.
"""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtCore import QEvent, QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QEnterEvent, QMouseEvent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QWidget, QWidgetAction  # noqa: E402

from desktopnote import motion  # noqa: E402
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


if __name__ == "__main__":
    unittest.main()
