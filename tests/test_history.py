"""Undo tests: one history per note, covering typing, items, ticks and order, with redo.

Builds real note windows; CI runs them with QT_QPA_PLATFORM=offscreen.
"""
import os
import sys
import unittest
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from desktopnote import history  # noqa: E402
from desktopnote.history import History, State  # noqa: E402
from desktopnote.models import Item, Note  # noqa: E402
from desktopnote.note_window import NoteWindow  # noqa: E402
from desktopnote.theme import LIGHT  # noqa: E402

_app = QApplication.instance() or QApplication(sys.argv)
_app.setQuitOnLastWindowClosed(False)


class Clock:
    """A clock the test moves by hand."""

    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


class EngineTest(unittest.TestCase):
    """Typing joins until a pause; other changes are steps; new steps drop undone ones."""

    def setUp(self):
        self.note = Note(title="T", items=[Item(text="a"), Item(type="todo", text="b")])
        self.clock = Clock()
        self.history = History(State.of(self.note), self.clock)

    def type_into(self, index, text, after=0.2):
        self.clock.now += after
        self.note.items[index].text = text
        self.history.record(State.of(self.note))

    def test_typing_joins_until_a_pause(self):
        for text in ("ab", "abc", "abcd"):
            self.type_into(0, text)
        self.type_into(0, "abcde", after=history.MERGE_S + 0.5)
        self.assertEqual(self.history.undo().items[0].text, "abcd")
        self.assertEqual(self.history.undo().items[0].text, "a")
        self.assertIsNone(self.history.undo())

    def test_typing_elsewhere_is_a_new_step(self):
        self.type_into(0, "ab")
        self.type_into(1, "bc")
        self.assertEqual([i.text for i in self.history.undo().items], ["ab", "b"])

    def test_a_tick_is_a_step_of_its_own(self):
        self.type_into(1, "bc")
        self.note.items[1].done = True
        self.history.record(State.of(self.note))
        self.assertFalse(self.history.undo().items[1].done)
        self.assertEqual(self.history.current.items[1].text, "bc")

    def test_redo_and_a_new_step_after_undo(self):
        self.type_into(0, "ab")
        self.history.undo()
        self.assertEqual(self.history.redo().items[0].text, "ab")
        self.history.undo()
        self.type_into(1, "bx")
        self.assertFalse(self.history.can_redo())

    def test_empty_items_are_not_steps(self):
        self.note.items.append(Item(text=""))
        self.assertFalse(self.history.record(State.of(self.note)))

    def test_it_keeps_the_limit(self):
        for i in range(history.LIMIT + 50):
            self.type_into(0, f"a{i}", after=history.MERGE_S + 1)
        steps = 0
        while self.history.undo() is not None:
            steps += 1
        self.assertEqual(steps, history.LIMIT)


class NoteUndoTest(unittest.TestCase):
    """Ctrl+Z and Ctrl+Y in a note go through every kind of change, across items."""

    def setUp(self):
        items = [Item(text="Alpha"), Item(type="todo", text="Beta"), Item(text="Gamma")]
        self.win = NoteWindow(Note(w=300, h=300, items=items), LIGHT, 60, 1.0)
        self.win.show()
        self.win.activateWindow()
        self.win.set_editing(True)
        QTest.qWait(300)

    def tearDown(self):
        self.win.close()
        self.win.deleteLater()

    def texts(self):
        return [(r.item.type, r.item.text, r.item.done) for r in self.win.rows]

    def settle(self):
        QTest.qWait(30)  # Changes are recorded once the event loop runs.

    def key(self, key, modifiers=Qt.ControlModifier):
        QTest.keyClick(self.win.focusWidget() or self.win, key, modifiers)
        self.settle()

    def test_undoing_a_due_time_notifies_it_again(self):
        row = self.win.add_item("reminder")
        QTest.keyClicks(row.editor, "Call")
        self.settle()
        row.set_due(datetime(2030, 1, 1, 9, 0))
        self.settle()
        row.set_due(datetime(2020, 1, 1, 9, 0))
        self.settle()
        row.item.notified = True  # Its notification was shown.
        self.key(Qt.Key_Z)
        self.assertEqual(row.item.due, "2030-01-01T09:00")
        self.assertFalse(row.item.notified)

    def test_many_kinds_of_change_undo_in_turn_and_redo(self):
        start = self.texts()
        self.win.rows[0].focus_editor()
        QTest.keyClicks(self.win.rows[0].editor, " one")
        self.settle()
        self.win.rows[1]._toggle_done()
        self.settle()
        self.win._move_row(self.win.rows[2], self.win.rows[0])
        self.settle()
        self.win._delete_row(self.win.rows[1])
        self.settle()
        self.win.history._last = float("-inf")  # A pause before the next typing.
        self.win.rows[1].focus_editor()
        QTest.keyClicks(self.win.rows[1].editor, "!")
        self.settle()
        done = self.texts()
        for _ in range(5):
            self.key(Qt.Key_Z)
        self.assertEqual(self.texts(), start)
        for _ in range(5):
            self.key(Qt.Key_Y)
        self.assertEqual(self.texts(), done)

    def test_undo_puts_the_caret_after_the_change(self):
        editor = self.win.rows[2].editor
        self.win.rows[2].focus_editor()
        QTest.keyClicks(editor, " ray")
        self.settle()
        self.key(Qt.Key_Z)
        self.assertEqual(self.win.rows[2].item.text, "Gamma")
        self.assertIs(self.win.focusWidget(), editor)
        self.assertEqual(editor.textCursor().position(), 5)

    def test_a_new_item_and_its_text_go_in_one_undo(self):
        self.win.rows[2].focus_editor()
        QTest.keyClick(self.win.rows[2].editor, Qt.Key_Return, Qt.ControlModifier)
        QTest.keyClicks(self.win.focusWidget(), "Delta")
        self.settle()
        self.assertEqual(len(self.win.rows), 4)
        self.key(Qt.Key_Z)
        self.assertEqual([t for _, t, _ in self.texts()], ["Alpha", "Beta", "Gamma"])

    def test_the_title_is_undone_too(self):
        self.win.title_edit.setFocus()
        QTest.keyClicks(self.win.title_edit, "Plan")
        self.settle()
        self.key(Qt.Key_Z)
        self.assertEqual(self.win.note.title, "")
        self.key(Qt.Key_Z, Qt.ControlModifier | Qt.ShiftModifier)
        self.assertEqual(self.win.note.title, "Plan")

    def test_a_change_from_outside_is_not_undone(self):
        item = self.win.note.items[0]
        item.text = "Changed by the command line"
        self.win.refresh_item(item)
        self.settle()
        self.assertFalse(self.win.history.can_undo())


if __name__ == "__main__":
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    unittest.main()
