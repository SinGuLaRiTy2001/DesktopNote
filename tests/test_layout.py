"""Layout tests: a note's bottom bar fits its texts and keeps its controls evenly inset.

Builds real note windows; CI runs them with QT_QPA_PLATFORM=offscreen.
"""
import os
import sys
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtGui import QImage, QPainter, QRegion  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QAbstractButton, QApplication, QLabel, QWidget  # noqa: E402

from desktopnote import i18n, win_effects  # noqa: E402
from desktopnote.items import AutoTextEdit, ItemRow, LeadButton  # noqa: E402
from desktopnote.models import Item, Note  # noqa: E402
from desktopnote.note_window import NoteWindow  # noqa: E402
from desktopnote.theme import BAR_BOTTOM, BAR_CONTROL, BAR_INSET, BAR_RADIUS, DARK, LIGHT, TEXT_SCALES  # noqa: E402

_app = QApplication.instance() or QApplication(sys.argv)
_app.setQuitOnLastWindowClosed(False)


class NarrowNoteTextTest(unittest.TestCase):
    """At its minimum width, a note shows every text of its bottom bars without cutting it."""

    def tearDown(self):
        i18n.set_language(i18n.DEFAULT_LANGUAGE)

    def test_bottom_bars_fit_at_minimum_width(self):
        for language in i18n.LANGUAGES:
            for scale in TEXT_SCALES:
                for theme in (LIGHT, DARK):
                    with self.subTest(language=language, scale=scale, dark=theme.dark):
                        self.assert_bottom_bars_fit(language, scale, theme)

    def assert_bottom_bars_fit(self, language, scale, theme):
        i18n.set_language(language)
        win = NoteWindow(Note(w=100, items=[Item(type="todo", text="x")]), theme, 60, scale)
        try:
            win.retranslate()
            win.show()
            win.resize(win.minimumWidth(), win.height())  # As narrow as the note can be.
            for page in range(win.bottom.count()):
                win.bottom.setCurrentIndex(page)
                win.bottom.widget(page).layout().activate()
                _app.processEvents()
                for widget in win.bottom.widget(page).findChildren(QWidget):
                    if isinstance(widget, (QLabel, QAbstractButton)) and widget.isVisibleTo(win) and widget.text():
                        self.assertGreaterEqual(widget.width(), widget.sizeHint().width(),
                                                f"{widget.text()!r} is cut off at width {win.width()}")
        finally:
            win.close()
            win.deleteLater()


class BottomBarTest(unittest.TestCase):
    """Every control of the bottom bar keeps the same distances to the separator and the window's edges."""

    def test_controls_keep_the_insets_and_radius(self):
        win = NoteWindow(Note(w=300, h=240, items=[Item(text="x")]), LIGHT, 60, 1.0)
        try:
            win.show()
            _app.processEvents()
            sep = win.sep.mapTo(win, QPoint(0, 0)).y() + win.sep.height()
            self.assertEqual((win.sep.mapTo(win, QPoint(0, 0)).x(), win.width() - win.sep.width()),
                             (BAR_INSET, 2 * BAR_INSET), "the separator shares the bar's insets")
            for page in range(win.bottom.count()):
                win.bottom.setCurrentIndex(page)
                win.bottom.widget(page).show()
                win.bottom.widget(page).layout().activate()
                _app.processEvents()
                for button in win.bottom.widget(page).findChildren(QAbstractButton):
                    if not button.isVisibleTo(win) or button.parent() is win.undo_bar:
                        continue
                    with self.subTest(page=page, button=button.objectName() or button.toolTip()):
                        top = button.mapTo(win, QPoint(0, 0)).y()
                        self.assertEqual((top - sep, win.height() - top - button.height()), (BAR_INSET, BAR_BOTTOM))
                        self.assertEqual(button.height(), BAR_CONTROL)
                        if button.property("hoverFx") is not False:
                            self.assertEqual(button.property("hoverRadius"), BAR_RADIUS)
                right = max(b.mapTo(win, QPoint(b.width(), 0)).x() for b in
                            win.bottom.widget(page).findChildren(QAbstractButton) if b.isVisibleTo(win))
                self.assertEqual(win.width() - right, BAR_INSET, f"page {page}: the last control's right edge")
        finally:
            win.close()
            win.deleteLater()


class ItemLeadTest(unittest.TestCase):
    """A to-do's or reminder's icon sits in a circle evenly inset in its row's highlight."""

    def test_the_lead_is_a_circle_inset_evenly(self):
        for scale in TEXT_SCALES:
            items = [Item(type="todo", text="One line"), Item(type="todo", text="Wraps " * 30)]
            win = NoteWindow(Note(w=260, items=items), LIGHT, 60, scale)
            try:
                win.show()
                _app.processEvents()
                for row, one_line in zip(win.rows, (True, False)):
                    with self.subTest(scale=scale, one_line=one_line):
                        lead = row.lead.geometry()
                        self.assertEqual(lead.width(), lead.height())
                        self.assertEqual(row.lead.property("hoverRadius"), lead.width() / 2)
                        self.assertEqual((lead.x(), lead.y()), (ItemRow.LEAD_INSET, ItemRow.LEAD_INSET))
                        leftover = lead.width() - row.lead.iconSize().width()
                        self.assertEqual(leftover % 2, 0, "the icon on whole pixels")
                        if one_line:
                            self.assertEqual(row.height() - lead.bottom() - 1, ItemRow.LEAD_INSET)
            finally:
                win.close()
                win.deleteLater()


class LeadSwitchTest(unittest.TestCase):
    """Clicking a lead plays the tick switch; an overdue reminder's warning darkens instead of a circle."""

    def test_a_click_plays_the_switch_and_ends_on_the_new_icon(self):
        win = NoteWindow(Note(items=[Item(type="todo", text="One")]), LIGHT, 60, 1.0)
        try:
            win.show()
            _app.processEvents()
            lead = win.rows[0].lead
            with mock.patch.object(win_effects, "animation_effects_on", return_value=True):
                lead.click()
            self.assertIsNotNone(lead._old, "the old icon stays while the switch plays")
            QTest.qWait(LeadButton.TOGGLE_MS + 150)
            self.assertIsNone(lead._old)
            self.assertEqual(lead._icon[0], "checkbox_on")
        finally:
            win.close()
            win.deleteLater()

    def test_ticking_strikes_a_reminder_through_with_a_sweep(self):
        due = (datetime.now() + timedelta(days=1)).strftime("%Y-%m-%dT%H:%M")
        win = NoteWindow(Note(items=[Item(type="reminder", text="Call", due=due)]), LIGHT, 60, 1.0)
        try:
            win.show()
            _app.processEvents()
            row = win.rows[0]
            with mock.patch.object(win_effects, "animation_effects_on", return_value=True):
                row.lead.click()
            self.assertLess(row.editor._struck, 1.0, "the line sweeps in")
            QTest.qWait(AutoTextEdit.STRIKE_MS + 150)
            self.assertEqual(row.editor._struck, 1.0)
            with mock.patch.object(win_effects, "animation_effects_on", return_value=False):
                row.lead.click()
            self.assertEqual(row.editor._struck, 0.0, "without animation effects it clears at once")
        finally:
            win.close()
            win.deleteLater()

    def test_the_warning_has_no_hover_circle(self):
        due = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M")
        win = NoteWindow(Note(items=[Item(type="reminder", text="Late", due=due)]), LIGHT, 60, 1.0)
        try:
            lead = win.rows[0].lead
            self.assertTrue(lead.solo)
            self.assertIs(lead.property("hoverFill"), False)
            self.assertTrue(hasattr(lead, "_hover_level"), "the hover still eases, to darken the icon")
        finally:
            win.close()
            win.deleteLater()


class DueTimeTest(unittest.TestCase):
    """The calendar icon beside a reminder's date."""

    def test_the_icon_is_whole_and_level_with_the_digits(self):
        for text_scale in TEXT_SCALES:
            item = Item(type="reminder", text="x", due="2030-01-01T09:00")
            win = NoteWindow(Note(items=[item]), LIGHT, 60, text_scale)
            button = win.rows[0].due_btn
            button.setText("0000")
            for dpr in (1.0, 1.25, 1.5, 2.0):
                for shift in (0.0, 0.25, 0.5, 0.75):  # Rows start at fractions of a device pixel.
                    with self.subTest(text_scale=text_scale, dpr=dpr, shift=shift):
                        icon, digits = self.ink(button, dpr, shift)
                        whole = button.icon_px * dpr * 19.3 / 24  # The ink is 19.3 of the 24 units high.
                        self.assertAlmostEqual(icon[1] - icon[0], whole, delta=2, msg="whole")
                        self.assertAlmostEqual(sum(icon) / 2, sum(digits) / 2, delta=1, msg="level")
            win.close()
            win.deleteLater()

    @staticmethod
    def ink(button, dpr: float, shift: float) -> list[tuple[int, int]]:
        """Returns the top and bottom of the icon and of the digits, in device pixels, painted at dpr."""
        width, height = round(button.width() * dpr), round(button.height() * dpr) + 2
        image = QImage(width, height, QImage.Format_ARGB32_Premultiplied)
        image.fill(Qt.transparent)
        painter = QPainter(image)
        painter.translate(0, shift)
        painter.scale(dpr, dpr)
        button.render(painter, QPoint(), QRegion(), QWidget.RenderFlag(0))
        painter.end()
        split = round((button.PAD_LEFT + button.GAP / 2 + button.icon_px) * dpr)
        spans = []
        for columns in (range(split), range(split, image.width())):
            rows = [y for y in range(image.height()) if any(image.pixelColor(x, y).alpha() > 60 for x in columns)]
            spans.append((rows[0], rows[-1] + 1))
        return spans


if __name__ == "__main__":
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    unittest.main()
