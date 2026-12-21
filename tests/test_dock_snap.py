"""Dock tests: which edge a note let go hides at, and the glass of a docked note.

Builds real note windows; CI runs them with QT_QPA_PLATFORM=offscreen.
"""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtCore import QPoint, QRect  # noqa: E402
from PySide6.QtGui import QColor, QPainter, QPixmap  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from desktopnote import docking, motion  # noqa: E402
from desktopnote.models import Note  # noqa: E402
from desktopnote.note_window import NoteWindow  # noqa: E402
from desktopnote.snapping import Stick  # noqa: E402
from desktopnote.theme import LIGHT  # noqa: E402

_app = QApplication.instance() or QApplication(sys.argv)
_app.setQuitOnLastWindowClosed(False)


class HideEdgeTest(unittest.TestCase):
    """NoteWindow._hide_edge: the edge letting go of a dragged note hides it in."""

    def setUp(self):
        self.win = NoteWindow(Note(w=280, h=220), LIGHT, 60, 1.0)
        self.docked = NoteWindow(Note(w=280, h=220), LIGHT, 60, 1.0)
        self.addCleanup(self.win.deleteLater)
        self.addCleanup(self.docked.deleteLater)

    def test_free_drag_hides_nowhere(self):
        self.assertEqual(self.win._hide_edge(), "")

    def test_snapped_to_a_docked_note_hides_at_its_edge(self):
        for edge in ("left", "right", "top"):
            with self.subTest(edge=edge):
                self.docked.dock.edge = edge
                self.win._snap_target = self.docked
                self.assertEqual(self.win._hide_edge(), edge)

    def test_snapped_to_a_note_that_is_not_docked_hides_nowhere(self):
        self.docked.dock.edge = ""
        self.win._snap_target = self.docked
        self.assertEqual(self.win._hide_edge(), "")

    def test_esc_cancels_hiding(self):
        self.docked.dock.edge = "right"
        self.win._snap_target = self.docked
        self.win._snap_move.cancelled = True
        self.assertEqual(self.win._hide_edge(), "")

    def test_a_push_into_an_edge_wins(self):
        self.docked.dock.edge = "right"
        self.win._snap_target = self.docked
        push = Stick("left", (0, 0, 100, 100), (0, 0, 100, 100))
        with mock.patch.object(self.win._snap_move, "pushed", return_value=push):
            self.assertEqual(self.win._hide_edge(), "left")


class DockWhileEditingTest(unittest.TestCase):
    """A note let go at an edge docks; while it is being edited, it stays out."""

    def setUp(self):
        self.win = NoteWindow(Note(x=200, y=200, w=280, h=220), LIGHT, 60, 1.0)
        self.win.show()
        QTest.qWait(50)
        self.addCleanup(self.win.deleteLater)
        self.addCleanup(self.win.close)

    def test_docks_and_slides_in(self):
        self.win.dock.drag_finished(True, [], "right")
        self.assertEqual(self.win.dock.edge, "right")
        self.assertFalse(self.win.dock.shown)

    def test_stays_out_while_editing(self):
        self.win.set_editing(True)
        self.win.dock.drag_finished(True, [], "right")
        self.assertEqual(self.win.dock.edge, "right")
        self.assertTrue(self.win.dock.shown)
        self.assertFalse(self.win.dock.is_hidden())


class DockedGlassTest(unittest.TestCase):
    """A docked note shows what is behind it: a snapshot in place on the screen, or live glass."""

    def setUp(self):
        cursor = mock.patch.object(docking, "QCursor").start()  # Far from the note.
        cursor.pos.return_value = QPoint(-9999, -9999)
        self.addCleanup(mock.patch.stopall)
        self.snapshot = mock.patch.object(motion, "acrylic_stand_in", side_effect=self.halves).start()
        self.win = NoteWindow(Note(x=200, y=200, w=280, h=220), LIGHT, 60, 1.0)
        self.win.show()
        self.addCleanup(self.win.deleteLater)
        self.addCleanup(self.win.close)
        self.win.dock.drag_finished(True, [], "right")
        QTest.qWait(docking.SLIDE_IN_MS + docking.FADE_MS + 200)

    @staticmethod
    def halves(rect, *_):
        """Returns a snapshot of a desktop that is red in the left half of rect and blue in the right."""
        pm = QPixmap(rect.size())
        pm.fill(QColor("red"))
        p = QPainter(pm)
        p.fillRect(QRect(rect.width() // 2, 0, rect.width(), rect.height()), QColor("blue"))
        p.end()
        return pm

    def test_the_backdrop_stays_in_place_while_the_note_slides(self):
        self.assertTrue(self.win.solid)
        self.win.dock._frost(self.win.dock._revealed())
        for depth in (0, 60, 120):
            self.win.dock._set_depth(depth)
            img = self.win.grab().toImage()
            y = img.height() - 30
            left, right = img.pixelColor(130, y), img.pixelColor(150, y)
            self.assertGreater(left.red(), left.blue(), f"red left of the middle, {depth} px in")
            self.assertGreater(right.blue(), right.red(), f"blue right of the middle, {depth} px in")

    def test_slid_out_it_is_live_glass_until_it_hides(self):
        self.win.dock.reveal(hold=True)
        self.assertTrue(self.win.solid, "a snapshot while it slides")
        QTest.qWait(docking.SLIDE_MS + motion.HANDOVER_MS + 300)
        self.assertFalse(self.win.solid)
        self.assertEqual(self.win._backdrop_alpha, 0.0, "the snapshot has faded out")
        self.win.dock.hide()
        self.assertTrue(self.win.solid)

    def test_a_hidden_note_renews_its_snapshot(self):
        self.snapshot.reset_mock()
        with mock.patch.object(docking, "FRESH_MS", 100):
            QTest.qWait(600)
        self.assertGreaterEqual(self.snapshot.call_count, 2)


if __name__ == "__main__":
    unittest.main()
