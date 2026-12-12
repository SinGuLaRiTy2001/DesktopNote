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

from desktopnote import motion  # noqa: E402
from desktopnote.models import Item, Note  # noqa: E402
from desktopnote.note_window import NoteWindow  # noqa: E402
from desktopnote.search import TITLE, Match, find, search_note, search_notes, snippet  # noqa: E402
from desktopnote.theme import LIGHT, WINDOW_BORDER  # noqa: E402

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
        bar = self.win.search_bar
        self.assertTrue(bar.btn_prev.isEnabled() and bar.btn_next.isEnabled(), "the arrows stay live")
        bar.btn_next.click()
        bar.btn_prev.click()
        self.assertEqual(bar.count.text(), "0")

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
        results = self.win.results
        QTest.qWait(400)
        self.assertTrue(results.is_open() and results.isVisible() and results.height() > 0)
        self.assertEqual((results.x(), results.parentWidget().width() - results.width()),
                         (WINDOW_BORDER, 2 * WINDOW_BORDER), "the window's border shows beside the area")
        shadow = results.shadow
        self.assertTrue(shadow.isVisible() and shadow.testAttribute(Qt.WA_TransparentForMouseEvents))
        self.assertEqual((shadow.geometry().bottom() + 1, shadow.width()), (results.y(), results.width()),
                         "the shadow lies along the area's top edge")
        self.assertEqual([entry[1] for entry in results.entries if entry[0] == "note"], ["Tea", "Shopping"],
                         "each note's name once, above its matches")
        self.assertEqual([entry[1] for entry in results.entries if entry[0] == "match"], [0, 1, 2, 3, 4])
        self.assertIs(QApplication.focusWidget() or self.win.focusWidget(), self.win.search_bar.field,
                      "typing stays in the field")
        self.win._open_result(4)
        self.assertEqual(self.jumps, [(self.other.id, "tea", Match(self.other.id, 0, 4, 7))])
        self.assertFalse(results.is_open())
        QTest.mouseMove(results.rows, results.rows.rect().center())
        self.assertFalse(results.is_open(), "the pointer over the closing area does not reopen it")
        QTest.qWait(400)
        self.assertFalse(results.isVisible(), "the area eases shut")
        self.assertFalse(results.shadow.isVisible())

    def test_the_count_keeps_its_place_while_stepping(self):
        field = self.find("tea")
        self.win.search_bar.set_count(0, 12)
        places = set()
        for current in (0, 8, 9, 11):
            self.win.search_bar.set_count(current, 12)
            count = self.win.search_bar.count
            places.add((count.geometry().getRect(), field.textMargins().right()))
        self.assertEqual(len(places), 1, f"the count and the typed text stay put: {places}")
        self.assertTrue(self.win.search_bar.count.alignment() & Qt.AlignRight)

    def test_the_bar_slides_in_and_out(self):
        self.win.open_search()
        bar, toolbar = self.win.search_bar, self.win.bottom.widget(0)
        self.assertEqual(bar.y(), self.win.bottom.height(), "it starts below the bar")
        QTest.qWait(NoteWindow.BAR_SLIDE_MS + 100)
        self.assertEqual((bar.y(), toolbar.isVisible()), (0, False))
        self.win.close_search()
        self.assertEqual(toolbar.y(), -self.win.bottom.height(), "the toolbar comes back from above")
        QTest.qWait(NoteWindow.BAR_SLIDE_MS + 100)
        self.assertEqual((toolbar.y(), bar.isVisible()), (0, False))

    def test_the_scope_switch_morphs(self):
        self.find("tea")
        button = self.win.search_bar.btn_scope
        QTest.mouseClick(button, Qt.LeftButton)
        QTest.qWait(motion.MODE_MS // 2)
        self.assertTrue(0.0 < button._level < 1.0, "between one card and the stack")
        QTest.qWait(motion.MODE_MS)
        self.assertEqual(button._level, 1.0)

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
