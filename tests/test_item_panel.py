"""Item panel tests: an item dragged out of its note opens in a panel of its own.

Builds real note windows; CI runs them with QT_QPA_PLATFORM=offscreen.
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from desktopnote.history import State  # noqa: E402
from desktopnote.item_panel import ItemPanel  # noqa: E402
from desktopnote.models import Item, Note  # noqa: E402
from desktopnote.note_window import TEAR_OUT, NoteWindow  # noqa: E402
from desktopnote.theme import LIGHT  # noqa: E402

_app = QApplication.instance() or QApplication(sys.argv)
_app.setQuitOnLastWindowClosed(False)


class ItemPanelTest(unittest.TestCase):
    """Tearing an item off, editing it in its panel, and merging it back."""

    def setUp(self):
        items = [Item(text="A"), Item(type="todo", text="**Buy** milk\nand bread"), Item(text="C")]
        self.note = Note(x=400, y=200, w=280, h=320, tint="sky", items=items)
        self.win = NoteWindow(self.note, LIGHT, 60, 1.0)
        self.win.notes_source = lambda: [self.note]
        self.win.show()
        QTest.qWait(50)

    def tearDown(self):
        self.win.close_panels()
        self.win.close()
        self.win.deleteLater()
        QTest.qWait(10)

    def tear(self, index=1, to=QPoint(-200, 40)):
        """Drags row index out of the note by to, past TEAR_OUT, and drops it; returns the panel."""
        win = self.win
        row = win.rows[index]
        grab = row.mapToGlobal(QPoint(10, 5))
        win._drag_started(row, grab)
        win._drag_moved(QPoint(win.x() - TEAR_OUT - 10, grab.y()))
        win._drag_moved(grab + to)
        win._drag_finished()
        QTest.qWait(50)
        return win.panels[row.item.id]

    def test_dragging_past_the_edge_opens_the_item_in_a_panel(self):
        row = self.win.rows[1]
        panel = self.tear()
        self.assertIsInstance(panel, ItemPanel)
        self.assertTrue(row.linked)
        self.assertEqual([r.item for r in panel.rows], [row.item])
        self.assertEqual(self.note.items[1], row.item, "the item stays in its note")
        self.assertEqual(row.item.panel, list(panel.geometry().getRect()))
        self.assertEqual(panel.note.tint, "sky")
        self.assertFalse(panel.title_box.isVisible())

    def test_the_panel_holds_the_item_where_the_pointer_held_the_row(self):
        row = self.win.rows[1]
        grab = row.mapToGlobal(QPoint(10, 5))
        panel = self.tear()
        held = panel.rows[0].mapToGlobal(QPoint(10, 5))
        self.assertLessEqual((held - (grab + QPoint(-200, 40))).manhattanLength(), 2)

    def test_a_drag_inside_the_note_only_reorders(self):
        win = self.win
        row = win.rows[0]
        grab = row.mapToGlobal(QPoint(10, 5))
        win._drag_started(row, grab)
        win._drag_moved(QPoint(win.x() - TEAR_OUT + 5, grab.y()))
        win._drag_finished()
        QTest.qWait(400)
        self.assertEqual(win.panels, {})
        self.assertFalse(row.linked)

    def test_edits_in_the_panel_reach_the_note(self):
        panel = self.tear()
        steps = self.win.history.can_undo()
        panel.set_editing(True)
        panel.rows[0].editor.setPlainText("Oat milk")
        QTest.qWait(10)
        self.assertEqual(self.note.items[1].text, "Oat milk")
        self.assertEqual(self.win.rows[1].editor.toPlainText(), "Oat milk")
        self.assertEqual(self.win.history.current, State.of(self.note))
        self.assertEqual(self.win.history.can_undo(), steps, "the note gets no undo step for it")
        panel.undo()
        self.assertEqual(self.note.items[1].text, "**Buy** milk\nand bread")

    def test_a_tick_in_the_note_shows_in_the_panel(self):
        panel = self.tear()
        self.win.rows[1].lead.click()
        self.assertTrue(panel.rows[0].item.done)
        self.assertEqual(panel.history.current, State.of(panel.note))

    def test_the_panel_row_has_no_hover_box(self):
        panel = self.tear()
        row = panel.rows[0]
        row._hover = 1.0
        image = row.grab().toImage()
        self.assertFalse(row.highlight)
        corner = image.pixelColor(2, image.height() - 2)
        self.assertEqual(corner.alpha(), 0, "nothing painted behind the text")

    def test_an_end_mark_sits_under_the_item(self):
        panel = self.tear()
        QTest.qWait(50)
        row = panel.rows[0]
        self.assertEqual(panel.end_mark.geometry().top(), row.geometry().bottom() + 1)

    def test_typing_on_the_last_line_keeps_the_end_in_view(self):
        panel = self.tear(index=2)
        panel.resize(panel.width(), 160)
        panel.activateWindow()
        panel.set_editing(True)
        row = panel.rows[0]
        row.focus_editor()
        QTest.qWait(50)
        bar = panel.scroll.verticalScrollBar()
        for _ in range(12):
            QTest.keyClick(row.editor, Qt.Key_Return)
            QTest.qWait(panel.scroll_indicator.SCROLL_MS + 60)
        self.assertGreater(bar.maximum(), 0)
        self.assertEqual(bar.value(), bar.maximum(), "the end mark shows under the new line")

    def test_undo_past_an_empty_item_keeps_the_same_item(self):
        panel = self.tear(index=2)
        item = panel.item
        panel.set_editing(True)
        editor = panel.rows[0].editor
        editor.setPlainText("")
        panel._record_step()
        editor.setPlainText("New")
        panel._record_step()
        panel.undo()
        panel.undo()
        self.assertIs(panel.rows[0].item, item)
        self.assertEqual(self.note.items[2].text, "C")
        self.assertEqual(self.win.rows[2].item.text, "C")

    def test_the_panel_keeps_its_one_item(self):
        panel = self.tear()
        panel.set_editing(True)
        row = panel.rows[0]
        row.focus_editor()
        QTest.keyClick(row.editor, Qt.Key_Return)
        QTest.keyClick(row.editor, Qt.Key_Tab)
        self.assertEqual(len(panel.rows), 1)
        row.editor.setPlainText("")
        panel.set_editing(False)
        self.assertEqual(len(panel.rows), 1, "an emptied item stays")
        self.assertFalse(row.del_btn.isVisible())
        self.assertFalse(any(b.isVisible() for b in (panel.btn_text, panel.btn_todo, panel.btn_more)))

    def test_enter_starts_a_new_line_in_a_to_do(self):
        panel = self.tear()
        panel.set_editing(True)
        row = panel.rows[0]
        row.focus_editor()
        cursor = row.editor.textCursor()
        cursor.movePosition(cursor.MoveOperation.End)
        row.editor.setTextCursor(cursor)
        QTest.keyClick(row.editor, Qt.Key_Return)
        self.assertEqual(row.item.text, "**Buy** milk\nand bread\n")
        self.assertEqual(len(panel.rows), 1)

    def test_merging_back_closes_the_panel_and_shows_the_item(self):
        row = self.win.rows[1]
        panel = self.tear()
        panel.btn_merge.click()
        self.assertEqual(self.win.panels, {})
        self.assertFalse(row.linked)
        self.assertIsNone(row.item.panel)
        self.assertTrue(row.editor.isVisibleTo(row))

    def test_clicking_the_link_raises_the_panel(self):
        row = self.win.rows[1]
        panel = self.tear()
        flashed = []
        panel.flash = lambda: flashed.append(True)
        QTest.mouseClick(row, Qt.LeftButton, Qt.NoModifier, QPoint(row.width() // 2, row.height() // 2))
        self.assertEqual(flashed, [True])

    def test_panels_reopen_where_they_were(self):
        self.note.items[2].panel = [700, 300, 320, 200]
        self.win.open_panels()
        panel = self.win.panels[self.note.items[2].id]
        self.assertEqual(panel.geometry().getRect(), (700, 300, 320, 200))
        self.assertTrue(self.win.rows[2].linked)

    def test_a_panel_remembers_the_edge_it_hides_at(self):
        panel = self.tear()
        item = self.win.rows[1].item
        panel.note.dock = "right"  # As the dock sets it when the panel is let go in an edge.
        panel._sync_geometry()
        self.assertEqual(item.panel_dock, "right")
        self.win.merge_panel(panel)
        self.assertEqual((item.panel, item.panel_dock), (None, ""), "back in its note, nothing is hidden")

    def test_the_panel_follows_the_note(self):
        panel = self.tear()
        self.win.set_tint("mint")
        self.win.toggle_pin()
        self.win.set_text_scale(1.3)
        self.assertEqual(panel.note.tint, "mint")
        self.assertEqual(panel.note.pinned, self.note.pinned)
        self.assertEqual(panel.text_scale, 1.3)

    def test_removing_the_item_closes_its_panel(self):
        self.tear()
        self.win._remove_row(self.win.rows[1])
        self.assertEqual(self.win.panels, {})

    def test_a_link_is_skipped_by_tab_and_kept_when_empty(self):
        win = self.win
        panel = self.tear()
        panel.rows[0].editor.setPlainText("")
        win.activateWindow()
        QTest.qWait(20)
        win.set_editing(True)
        win.rows[0].focus_editor()
        QTest.keyClick(win.rows[0].editor, Qt.Key_Tab)
        self.assertTrue(win.rows[2].editor.hasFocus())
        win.set_editing(False)
        self.assertIn(panel.item, self.note.items)

    def test_formatting_buttons_show_while_editing(self):
        panel = self.tear()
        buttons = {icon: button for button, icon, _key in panel._formats}
        self.assertFalse(any(b.isVisible() for b in buttons.values()))
        panel.set_editing(True)
        QTest.qWait(400)
        shown = [icon for icon, b in buttons.items() if b.isVisible()]
        self.assertEqual(shown, ["bold", "italic", "strike", "link"], "a to-do takes inline styles only")
        text_panel = self.tear(index=2)
        text_panel.set_editing(True)
        QTest.qWait(400)
        self.assertTrue(all(b.isVisible() for b, _icon, _key in text_panel._formats))
        for fx in text_panel._add_fx:
            self.assertEqual((fx._opacity, fx.dy), (1.0, 0.0), "every button has finished rising")
        self.assertGreaterEqual(text_panel.minimumWidth(), text_panel.bottom.widget(0).sizeHint().width())

    def test_a_formatting_button_styles_the_selection(self):
        panel = self.tear(index=2)
        panel.set_editing(True)
        editor = panel.rows[0].editor
        panel.activateWindow()
        QTest.qWait(20)
        editor.setFocus()
        cursor = editor.textCursor()
        cursor.setPosition(0)
        cursor.setPosition(1, cursor.MoveMode.KeepAnchor)
        editor.setTextCursor(cursor)
        bold = next(b for b, icon, _key in panel._formats if icon == "bold")
        bold.click()
        self.assertEqual(self.note.items[2].text, "**C**")
        self.assertTrue(editor.hasFocus())
        self.assertEqual(bold.focusPolicy(), Qt.NoFocus)
        listed = next(b for b, icon, _key in panel._formats if icon == "list")
        listed.click()
        self.assertEqual(self.note.items[2].text, "- **C**")
        code = next(b for b, icon, _key in panel._formats if icon == "code")
        code.click()
        self.assertEqual(self.note.items[2].text, "```\n- **C**\n```")
        code.click()
        self.assertEqual(self.note.items[2].text, "- **C**", "a second click takes the fences off")


class PanelDataTest(unittest.TestCase):
    """The panel geometry is saved with its item."""

    def test_round_trip(self):
        item = Item(text="x", panel=[1, 2, 300, 200], panel_dock="left")
        again = Item.from_dict(item.to_dict())
        self.assertEqual((again.panel, again.panel_dock), ([1, 2, 300, 200], "left"))

    def test_an_invalid_geometry_is_dropped(self):
        for value in ([1, 2, 3], [1, 2, 3, "4"], [1, 2, 3, 4.5], "1,2,3,4"):
            with self.subTest(value=value), self.assertLogs("desktopnote.models", "WARNING"):
                self.assertIsNone(Item.from_dict({"text": "x", "panel": value}).panel)


if __name__ == "__main__":
    unittest.main()
