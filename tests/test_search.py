"""Search tests: the engine, and the find bar in this note and across all notes.

Builds real note windows; CI runs them with QT_QPA_PLATFORM=offscreen.
"""
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from desktopnote.models import Item, Note  # noqa: E402
from desktopnote.note_window import NoteWindow  # noqa: E402
from desktopnote.search import TITLE, Match, find, search_note, search_notes, snippet  # noqa: E402
from desktopnote.theme import LIGHT  # noqa: E402

_app = QApplication.instance() or QApplication(sys.argv)
_app.setQuitOnLastWindowClosed(False)


class EngineTest(unittest.TestCase):
    """Matching ignores case, stays within one text and treats the query literally."""

    def test_find_ignores_case_and_does_not_overlap(self):
        self.assertEqual(find("Milk, milk, MILK", "milk"), [(0, 4), (6, 10), (12, 16)])
        self.assertEqual(find("aaaa", "aa"), [(0, 2), (2, 4)])
        self.assertEqual(find("a.b axb", "a.b"), [(0, 3)])
        self.assertEqual(find("anything", ""), [])

    def test_search_note_covers_title_then_items(self):
        note = Note(title="Milk run", items=[Item(text="no"), Item(text="buy milk")])
        found = search_note(note, "milk")
        self.assertEqual([(m.item, m.start) for m in found], [(TITLE, 0), (1, 4)])
        self.assertEqual([m.item for m in search_note(note, "milk", title=False)], [1])

    def test_search_notes_goes_note_by_note(self):
        a, b = Note(items=[Item(text="tea")]), Note(items=[Item(text="Tea and tea")])
        self.assertEqual([m.note_id for m in search_notes([a, b], "tea")], [a.id, b.id, b.id])

    def test_snippet_shortens_around_the_match(self):
        text = "Buy milk and bread from the corner shop before it closes tonight at nine"
        before, found, after = snippet(text, *find(text, "corner")[0], width=30)
        self.assertEqual(found, "corner")
        self.assertTrue(before.startswith("…") and after.endswith("…"))
        self.assertLessEqual(len(before + found + after), 30)
        self.assertEqual(snippet("a\n\n milk", 4, 8), ("a ", "milk", ""))


class FindBarTest(unittest.TestCase):
    """Ctrl+F opens the find bar; it counts, steps through and highlights matches."""

    def setUp(self):
        items = [Item(text="Tea first"), Item(type="todo", text="coffee"), Item(text="green tea, black tea")]
        self.note = Note(w=300, h=260, title="Tea", items=items)
        self.other = Note(title="Shopping", items=[Item(text="buy tea")])
        self.win = NoteWindow(self.note, LIGHT, 60, 1.0)
        self.win.notes_source = lambda: [self.note, self.other]
        self.win.show()
        self.win.activateWindow()
        QTest.qWait(100)
        self.jumps = []
        self.win.searchJump.connect(lambda *args: self.jumps.append(args))

    def tearDown(self):
        self.win.close_search()
        self.win.close()
        self.win.deleteLater()

    def find(self, text):
        self.win.open_search()
        QTest.keyClicks(self.win.search_bar.field, text)
        return self.win.search_bar.field

    def marks(self):
        return [len(row.editor.extraSelections()) for row in self.win.rows]

    def test_ctrl_f_opens_the_bar(self):
        QTest.keyClick(self.win, Qt.Key_F, Qt.ControlModifier)
        self.assertTrue(self.win.searching())
        self.assertIs(QApplication.focusWidget() or self.win.focusWidget(), self.win.search_bar.field)

    def test_it_counts_and_highlights_this_notes_items(self):
        self.find("tea")
        self.assertEqual(self.win.search_bar.count.text(), "1/3", "the title is not counted here")
        self.assertEqual(self.marks(), [1, 0, 2])

    def test_enter_steps_and_wraps(self):
        field = self.find("tea")
        QTest.keyClick(field, Qt.Key_Return)
        self.assertEqual(self.win.search_bar.count.text(), "2/3")
        QTest.keyClick(field, Qt.Key_Return, Qt.ShiftModifier)
        QTest.keyClick(field, Qt.Key_Return, Qt.ShiftModifier)
        self.assertEqual(self.win.search_bar.count.text(), "3/3")

    def test_no_match_shows_zero(self):
        self.find("cocoa")
        self.assertEqual(self.win.search_bar.count.text(), "0")
        self.assertFalse(self.win.search_bar.btn_next.isEnabled())

    def test_editing_text_updates_the_matches(self):
        self.find("tea")
        self.win.rows[1].editor.setPlainText("coffee or tea")
        QTest.qWait(50)
        self.assertEqual(self.win.search_bar.count.text().split("/")[1], "4")

    def test_esc_closes_and_clears_the_highlights(self):
        field = self.find("tea")
        QTest.keyClick(field, Qt.Key_Escape)
        self.assertFalse(self.win.searching())
        self.assertEqual(self.marks(), [0, 0, 0])

    def test_all_notes_lists_matches_and_opens_another_note(self):
        self.find("tea")
        QTest.mouseClick(self.win.search_bar.btn_scope, Qt.LeftButton)
        self.assertEqual(self.win.search_bar.count.text(), "1/5", "titles count across notes")
        results = self.win._results
        self.assertTrue(results.isVisible())
        self.assertEqual([name for name, _ in results.list.rows][-1], "Shopping")
        self.assertIs(QApplication.focusWidget() or self.win.focusWidget(), self.win.search_bar.field,
                      "typing stays in the field")
        self.win._open_result(4)
        self.assertEqual(self.jumps, [(self.other.id, "tea", Match(self.other.id, 0, 4, 7))])
        self.assertFalse(results.isVisible())

    def test_a_match_in_this_note_goes_back_to_this_note(self):
        self.find("tea")
        self.win.search_bar.set_scope(True)
        self.win._search(keep=False)
        self.win._open_result(2)  # "green tea": item 2.
        self.assertFalse(self.win.search_bar.all_notes)
        self.assertEqual(self.win.search_bar.count.text(), "2/3")
        self.assertEqual(self.jumps, [])


if __name__ == "__main__":
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    unittest.main()
