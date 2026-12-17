"""Markdown tests: parsing, the formatting commands, and Markdown in a note's items.

Builds real note windows; CI runs them with QT_QPA_PLATFORM=offscreen.
"""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QFont, QTextCharFormat  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QTextEdit  # noqa: E402

from desktopnote import code_highlight, markdown, md_edit, motion  # noqa: E402
from desktopnote.items import CODE_GAP, CODE_PAD  # noqa: E402
from desktopnote.models import Item, Note  # noqa: E402
from desktopnote.note_window import NoteWindow  # noqa: E402
from desktopnote.theme import CODE_COLORS, DARK, LIGHT  # noqa: E402

_app = QApplication.instance() or QApplication(sys.argv)
_app.setQuitOnLastWindowClosed(False)


def styled(line: str, full: bool = True) -> list[tuple[str, str]]:
    """Returns (text, role) for each span of a line."""
    spans = markdown.line_spans(line, full).spans
    return [(line[s.start:s.end], s.role) for s in spans]


class ParseTest(unittest.TestCase):
    """Marks and styled runs are found where they stand in the text."""

    def test_inline_styles(self):
        self.assertEqual(styled("**b** *i* ~~s~~ `c`"), [
            ("**", "mark"), ("b", "bold"), ("**", "mark"), ("*", "mark"), ("i", "italic"), ("*", "mark"),
            ("~~", "mark"), ("s", "strike"), ("~~", "mark"), ("`", "mark"), ("c", "code"), ("`", "mark")])

    def test_italic_after_bold_and_triple_marks(self):
        self.assertIn(("coffee", "italic"), styled("the **old town**, then *coffee*"))
        self.assertEqual({r for t, r in styled("***both***") if t == "both"}, {"bold", "italic"})

    def test_a_closing_mark_may_follow_a_space(self):
        self.assertIn(("Hello ", "bold"), styled("**Hello **"))
        self.assertEqual(styled("a ** b"), [], "an opening mark must not be followed by a space")

    def test_plain_text_stays_plain(self):
        for line in ("snake_case_name", "a * b * c", "**unclosed", "#nope", "price: 5 * 3"):
            self.assertEqual(styled(line), [], line)

    def test_code_and_link_targets_hold_no_styles(self):
        self.assertEqual(styled("`**x**`"), [("`", "mark"), ("**x**", "code"), ("`", "mark")])
        self.assertIn(("**", "mark"), styled("[a **b**](https://x.y/__z__)"))
        self.assertNotIn(("z", "bold"), styled("[a](https://x.y/__z__)"))

    def test_block_syntax_only_when_full(self):
        self.assertEqual(styled("# Head")[:2], [("# ", "mark"), ("Head", "h1")])
        self.assertEqual(styled("- item")[0], ("- ", "bullet"))
        self.assertEqual(styled("  12. twelve")[0], ("12. ", "bullet"))
        self.assertEqual(styled("> said")[:2], [("> ", "mark"), ("said", "quote")])
        self.assertEqual(styled("# Head", full=False), [])
        self.assertEqual(styled("- item", full=False), [])

    def test_fenced_code(self):
        lines = ["```", "**not bold**", "```", "**bold**"]
        fence, roles = 0, []
        for line in lines:
            spans, fence, *_ = markdown.line_spans(line, fence=fence)
            roles.append([s.role for s in spans])
        self.assertEqual(roles, [["mark"], ["fence"], ["mark"], ["mark", "bold", "mark"]])

    def boxed(self, text):
        """Returns what shows of each line while reading, with "|" before lines in a code box."""
        fence, shown = 0, []
        for line in text.split("\n"):
            parsed = markdown.line_spans(line, fence=fence)
            fence = parsed.fence
            hidden = {i for s in parsed.spans if s.role == "mark" for i in range(s.start, s.end)}
            shown.append("|" * parsed.boxed + "".join(ch for i, ch in enumerate(line) if i not in hidden))
        return shown

    def test_code_beside_a_fence_shows(self):
        for text, shown in {
            "```npm install```\nafter": ["|npm install", "after"],
            "```print(1)\nx\n```\nafter": ["|print(1)", "|x", "|", "after"],
            "```npm install\n```\nafter": ["|npm install", "|", "after"],
            "```\nx\nprint(1)```\nafter": ["|", "|x", "|print(1)", "after"],
            "```\nx\n``` and more": ["|", "|x", "and more"],
            "Run: ```\nx\n```\nafter": ["Run: ", "|x", "|", "after"],
            "- ```js\nx\n```\nafter": ["- ", "|x", "|", "after"],
        }.items():
            self.assertEqual(self.boxed(text), shown, text)

    def test_only_a_language_hides_with_its_fence(self):
        for info in ("", "python", " c++", "objective-c", "{r}"):
            self.assertTrue(markdown.line_spans("```" + info).bare, info)
        for code in ("print(1)", "npm install", "x = 1", "./run.sh"):
            self.assertFalse(markdown.line_spans("```" + code).bare, code)

    def test_a_longer_fence_holds_shorter_ones(self):
        self.assertEqual(self.boxed("````\n```\nx\n```\n````\nafter"), ["|", "|```", "|x", "|```", "|", "after"])

    def test_code_in_a_sentence_stays_inline(self):
        self.assertEqual(self.boxed("Run ```npm i``` now\nafter"), ["Run npm i now", "after"])
        self.assertEqual(self.boxed("```a``` or ```b```\nafter"), ["a or b", "after"])
        self.assertEqual(styled("```", full=False), [], "backticks alone are no inline code")

    def test_plain_drops_marks_for_labels(self):
        self.assertEqual(markdown.plain("# Title\n- **buy** [milk](https://x.y)"), "Title\nbuy milk")
        note = Note(items=[Item(text="## **Shopping**")])
        self.assertEqual(note.label(), "Shopping")

    def test_links_open_only_web_addresses(self):
        line = "see [docs](https://a.b/c), https://x.y/z. [f](file:///c:/x) `https://q.r`"
        self.assertEqual(markdown.link_at(line, 5), "https://a.b/c")
        self.assertEqual(markdown.link_at(line, 30), "https://x.y/z", "the full stop is not part of it")
        self.assertIsNone(markdown.link_at(line, line.index("[f]") + 1), "a file link is ignored")
        self.assertIsNone(markdown.link_at(line, line.index("q.r")), "code is not a link")

    def test_list_continuation(self):
        self.assertEqual(markdown.list_prefix("  - x"), "  - ")
        self.assertEqual(markdown.list_prefix("9) y"), "10) ")
        self.assertIsNone(markdown.list_prefix("plain"))


class CodeTest(unittest.TestCase):
    """Fenced code is coloured by a light tokenizer for the language named after the fence."""

    def kinds(self, lines, lang):
        state, out = code_highlight.PLAIN, []
        lang = code_highlight.language_id(lang)
        for line in lines:
            found, state = code_highlight.tokens(line, lang, state)
            out.append([(line[a:b], kind) for a, b, kind in found])
        return out

    def test_python(self):
        lines = ['def add(a: int) -> None:', '    """Adds,', '    twice."""', '    return f(a, 1.5)  # sum']
        self.assertEqual(self.kinds(lines, "py"), [
            [("def", "keyword"), ("add", "function"), ("int", "type"), ("None", "constant")],
            [('"""Adds,', "string")],
            [('    twice."""', "string")],
            [("return", "keyword"), ("f", "function"), ("1.5", "number"), ("# sum", "comment")],
        ])

    def test_block_comments_run_over_lines(self):
        self.assertEqual(self.kinds(["let a = 'x'; /* one", "two */ true"], "ts"), [
            [("let", "keyword"), ("'x'", "string"), ("/* one", "comment")],
            [("two */", "comment"), ("true", "constant")],
        ])

    def test_json_keys_differ_from_values(self):
        self.assertEqual(self.kinds(['{"a": "b", "n": 2}'], "json"),
                         [[('"a"', "constant"), ('"b"', "string"), ('"n"', "constant"), ("2", "number")]])

    def test_languages(self):
        self.assertEqual(code_highlight.language_id("Java  extra"), code_highlight.language_id("c"))
        for unknown in ("", "brainfork"):
            self.assertEqual(code_highlight.language_id(unknown), 0)
            self.assertEqual(code_highlight.tokens("if x: return 1", 0), ([], code_highlight.PLAIN))


class CommandTest(unittest.TestCase):
    """The formatting commands add and remove marks around the selection."""

    def setUp(self):
        self.edit = QTextEdit()
        self.edit.setAcceptRichText(False)

    def tearDown(self):
        self.edit.deleteLater()

    def set(self, text, start, end=None):
        self.edit.setPlainText(text)
        cursor = self.edit.textCursor()
        cursor.setPosition(start)
        if end is not None:
            cursor.setPosition(end, cursor.MoveMode.KeepAnchor)
        self.edit.setTextCursor(cursor)

    def text(self):
        return self.edit.toPlainText()

    def test_toggle_inline_wraps_and_unwraps(self):
        self.set("make this bold", 5, 9)
        md_edit.toggle_inline(self.edit, "**")
        self.assertEqual(self.text(), "make **this** bold")
        self.assertEqual(self.edit.textCursor().selectedText(), "this", "the word stays selected")
        md_edit.toggle_inline(self.edit, "**")
        self.assertEqual(self.text(), "make this bold")
        self.set("**this**", 0, 8)
        md_edit.toggle_inline(self.edit, "**")
        self.assertEqual(self.text(), "this", "a selection with its marks is unwrapped")

    def test_toggle_inline_without_selection_puts_the_caret_between(self):
        self.set("ab", 1)
        md_edit.toggle_inline(self.edit, "*")
        self.assertEqual(self.text(), "a**b")
        self.assertEqual(self.edit.textCursor().position(), 2)

    def test_toggle_prefix(self):
        self.set("one\ntwo", 0, 7)
        md_edit.toggle_prefix(self.edit, "number")
        self.assertEqual(self.text(), "1. one\n2. two")
        md_edit.toggle_prefix(self.edit, "bullet")
        self.assertEqual(self.text(), "- one\n- two", "another list style replaces the marker")
        md_edit.toggle_prefix(self.edit, "bullet")
        self.assertEqual(self.text(), "one\ntwo", "the same style again removes it")

    def test_toggle_prefix_keeps_the_caret_in_the_text(self):
        self.set("title", 3)
        md_edit.toggle_prefix(self.edit, "h2")
        self.assertEqual(self.text(), "## title")
        self.assertEqual(self.edit.textCursor().position(), 6)

    def test_insert_link(self):
        self.set("read this", 5, 9)
        md_edit.insert_link(self.edit)
        self.assertEqual(self.text(), "read [this](https://)")
        self.assertEqual(self.edit.textCursor().selectedText(), "https://", "the address is ready to type over")
        self.set("https://x.y", 0, 11)
        md_edit.insert_link(self.edit)
        self.assertEqual(self.text(), "[](https://x.y)")

    def test_toggle_code_block(self):
        md_edit.MarkdownHighlighter(self.edit.document(), True)  # Tells code lines from the rest.
        self.set("Intro\nx = 1\ny = 2\nOutro", 7, 13)
        md_edit.toggle_code_block(self.edit)
        self.assertEqual(self.text(), "Intro\n```\nx = 1\ny = 2\n```\nOutro")
        self.assertEqual(self.edit.textCursor().selectedText(), " = 1\u2029y", "the selection keeps its text")
        md_edit.toggle_code_block(self.edit)
        self.assertEqual(self.text(), "Intro\nx = 1\ny = 2\nOutro", "inside a block: the fences come off")
        self.set("Intro\n", 6)
        md_edit.toggle_code_block(self.edit)
        self.assertEqual(self.text(), "Intro\n```\n\n```")
        self.assertEqual(self.edit.textCursor().position(), 10, "the caret waits inside the empty block")

    def test_continue_list(self):
        self.set("- milk", 6)
        self.assertTrue(md_edit.continue_list(self.edit))
        self.assertEqual(self.text(), "- milk\n- ")
        self.assertTrue(md_edit.continue_list(self.edit), "Enter on an empty marker ends the list")
        self.assertEqual(self.text(), "- milk\n")
        self.set("plain", 5)
        self.assertFalse(md_edit.continue_list(self.edit))


class NoteMarkdownTest(unittest.TestCase):
    """Items style their Markdown in place and take the formatting shortcuts."""

    def setUp(self):
        items = [Item(type="text", text="# Head\n**bold**"), Item(type="todo", text="# not a heading")]
        self.win = NoteWindow(Note(w=300, h=260, items=items), LIGHT, 60, 1.0)
        self.win.show()
        QTest.qWait(50)

    def tearDown(self):
        self.win.close()
        self.win.deleteLater()

    def char_format(self, row, position):
        block = row.editor.document().findBlock(position)
        formats = block.layout().formats()
        for fmt in formats:
            if fmt.start <= position - block.position() < fmt.start + fmt.length:
                return QTextCharFormat(fmt.format)
        return None

    def test_text_items_style_blocks_and_to_dos_only_inline(self):
        text_row, todo_row = self.win.rows
        heading = self.char_format(text_row, 3)
        self.assertGreater(heading.fontPointSize(), text_row.editor.font().pointSizeF())
        self.assertEqual(self.char_format(text_row, 9).fontWeight(), QFont.Bold)
        self.assertIsNone(self.char_format(todo_row, 3), "a to-do takes no headings")
        self.assertEqual(text_row.item.text, "# Head\n**bold**", "styling leaves the text as typed")

    def mark_width(self, row, start, end):
        cursor = row.editor.textCursor()
        cursor.setPosition(start)
        left = row.editor.cursorRect(cursor).x()
        cursor.setPosition(end)
        return row.editor.cursorRect(cursor).x() - left

    def test_marks_show_only_while_the_item_is_edited(self):
        row = self.win.rows[0]  # "# Head\n**bold**"
        self.assertEqual(self.mark_width(row, 7, 9), 0, "read: the marks take no room")
        self.win.set_editing(True)
        row.focus_editor()
        QTest.qWait(motion.REVEAL_MS + 100)
        self.assertGreater(self.mark_width(row, 7, 9), 0, "edited: the marks show")
        self.win.rows[1].focus_editor()
        QTest.qWait(motion.REVEAL_MS + 100)
        self.assertEqual(self.mark_width(row, 7, 9), 0, "another item edited: hidden again")
        self.assertEqual(row.item.text, "# Head\n**bold**")

    def test_italic_leaves_room_after_its_slant(self):
        row = self.win.rows[0]
        row.editor.setPlainText("*ab*")
        self.assertGreater(self.char_format(row, 2).fontLetterSpacing(), 0, "the last italic letter")
        self.assertEqual(self.char_format(row, 1).fontLetterSpacing(), 0)

    def test_code_takes_the_theme_colours(self):
        row = self.win.rows[0]
        row.editor.setPlainText("```python\nreturn 1\n```\n```\nreturn 1\n```")
        self.assertEqual(self.char_format(row, 10).foreground().color().name(), CODE_COLORS[False]["keyword"])
        self.win.apply_theme(DARK)
        self.assertEqual(self.char_format(row, 10).foreground().color().name(), CODE_COLORS[True]["keyword"])
        self.assertEqual(self.char_format(row, 27).foreground().style(), Qt.NoBrush, "no language, no colour")
        self.win.apply_theme(LIGHT)

    def test_code_blocks_span_their_fences(self):
        row = self.win.rows[0]
        row.editor.setPlainText("Intro\n```\nreturn 1\n```\nOutro\n```\nopen")
        layout = row.editor.document().documentLayout()
        block = row.editor.document().findBlockByNumber
        rect = lambda n: layout.blockBoundingRect(block(n))  # noqa: E731
        expected = [(rect(1).top(), rect(3).bottom()), (rect(5).top(), rect(6).bottom() + CODE_PAD)]
        self.assertEqual(row.editor.code_blocks(), expected, "the second fence is still open at the end")
        self.assertEqual(rect(1).top() - rect(0).bottom(), CODE_GAP, "room above a box")
        self.assertEqual(rect(4).top() - rect(3).bottom(), CODE_GAP, "and below it")
        row.editor.setPlainText("```\na\n```\n```\nb\n```")
        self.assertEqual(len(row.editor.code_blocks()), 2, "blocks right below each other keep their own boxes")
        row.editor.setPlainText("No code")
        self.assertEqual(row.editor.code_blocks(), [])

    def test_a_one_line_block_has_room_in_its_box(self):
        row = self.win.rows[0]
        for text in ("```return 1```", "Intro\n```return 1```\nOutro"):
            row.editor.setPlainText(text)
            QTest.qWait(20)
            doc = row.editor.document()
            line = doc.documentLayout().blockBoundingRect(doc.findBlockByNumber(text.count("\n") // 2))
            self.assertEqual(row.editor.code_blocks(), [(line.top() - CODE_PAD, line.bottom() + CODE_PAD)])
            self.assertGreaterEqual(line.top() - CODE_PAD, 0, "the box is not cut off at the top")
            self.assertLessEqual(line.bottom() + CODE_PAD, row.editor.height(), "nor at the bottom")

    def test_hidden_fences_keep_room_around_code(self):
        row = self.win.rows[0]
        row.editor.setPlainText("```\nreturn 1\n```")
        fence = self.char_format(row, 1)
        base = row.editor.document().defaultFont().pointSizeF()
        self.assertAlmostEqual(fence.fontPointSize(), base * md_edit.FENCE_ROOM, places=2)
        self.assertEqual(fence.foreground().color().alpha(), 0)

    def test_marks_grow_in_and_shrink_away(self):
        row = self.win.rows[0]
        row.editor.setPlainText("```\nreturn 1\n```\n**bold**")
        highlighter = row.editor._markdown
        base = row.editor.document().defaultFont().pointSizeF()
        sizes, alphas = [], []
        for reveal in (0.0, 0.5, 1.0):
            highlighter.reveal = reveal
            highlighter.restyle()
            sizes.append(self.char_format(row, 1).fontPointSize() or base)
            alphas.append(self.char_format(row, 18).foreground().color().alpha())
        self.assertLess(sizes[0], sizes[1])
        self.assertLess(sizes[1], sizes[2], "a fence grows to its full size")
        self.assertLess(alphas[0], alphas[1])
        self.assertLess(alphas[1], alphas[2], "a mark fades in")

    def test_code_lines_are_inset_in_their_box(self):
        row = self.win.rows[0]
        row.editor.setPlainText("Intro\n```\nreturn 1\n```\nOutro")
        QTest.qWait(20)
        doc = row.editor.document()
        margins = [doc.findBlockByNumber(n).blockFormat().leftMargin() for n in range(5)]
        self.assertEqual(margins, [0, CODE_PAD, CODE_PAD, CODE_PAD, 0])
        self.assertEqual(row.item.text, "Intro\n```\nreturn 1\n```\nOutro", "insetting leaves the text as it is")

    def test_heading_follows_the_text_size(self):
        row = self.win.rows[0]
        before = self.char_format(row, 3).fontPointSize()
        self.win.set_text_scale(1.3)
        self.assertAlmostEqual(self.char_format(row, 3).fontPointSize(), before * 1.3, places=1)

    def test_shortcuts_change_the_item_text(self):
        self.win.set_editing(True)
        row = self.win.rows[1]
        row.focus_editor()
        cursor = row.editor.textCursor()
        cursor.setPosition(2)
        cursor.setPosition(5, cursor.MoveMode.KeepAnchor)
        row.editor.setTextCursor(cursor)
        QTest.keyClick(row.editor, Qt.Key_B, Qt.ControlModifier)
        self.assertEqual(row.item.text, "# **not** a heading")

    def test_enter_continues_a_list_only_in_text_items(self):
        self.win.set_editing(True)
        row = self.win.rows[0]
        row.editor.setPlainText("- one")
        row.focus_editor()
        QTest.keyClick(row.editor, Qt.Key_Return)
        self.assertEqual(row.item.text, "- one\n- ")
        todo = self.win.rows[1]
        todo.focus_editor()
        QTest.keyClick(todo.editor, Qt.Key_Return)
        self.assertEqual(len(self.win.rows), 3, "Enter in a to-do still adds an item")

    def test_enter_adds_lines_in_and_after_code(self):
        self.win.set_editing(True)
        row = self.win.rows[0]
        row.editor.setPlainText("```\ncode\n```")
        row.focus_editor()
        cursor = row.editor.textCursor()
        cursor.setPosition(len("```\ncode"))
        row.editor.setTextCursor(cursor)
        for _ in range(2):
            QTest.keyClick(row.editor, Qt.Key_Return)
        self.assertEqual(row.item.text, "```\ncode\n\n\n```", "empty lines go on at the end of the code")
        cursor.movePosition(cursor.MoveOperation.End)
        row.editor.setTextCursor(cursor)
        for _ in range(2):
            QTest.keyClick(row.editor, Qt.Key_Return)
        self.assertEqual(row.item.text, "```\ncode\n\n\n```\n\n", "one Enter, one line after the block too")

    def test_shift_enter_starts_a_line_of_its_own(self):
        self.win.set_editing(True)
        row = self.win.rows[0]
        row.editor.setPlainText("")
        row.focus_editor()
        for part in ("```", "code", "```"):
            QTest.keyClicks(row.editor, part)
            QTest.keyClick(row.editor, Qt.Key_Return, Qt.ShiftModifier)
        self.assertEqual(row.item.text, "```\ncode\n```\n")
        self.assertEqual(len(row.editor.code_blocks()), 1, "the fences are found at once, not after a restart")

    def test_rows_sit_centred_in_the_note(self):
        for row in self.win.rows:
            left = row.mapTo(self.win, row.rect().topLeft()).x()
            self.assertEqual(left, self.win.width() - left - row.width(), "the hover box keeps as far from both sides")

    def test_click_opens_a_link_while_reading(self):
        row = self.win.rows[0]
        row.editor.setPlainText("go to https://example.com now")
        QTest.qWait(20)
        cursor = row.editor.textCursor()
        cursor.setPosition(10)
        pos = row.editor.cursorRect(cursor).center()
        with mock.patch("desktopnote.items.QDesktopServices.openUrl") as open_url:
            QTest.mouseClick(row.editor.viewport(), Qt.LeftButton, pos=pos)
        open_url.assert_called_once()
        self.assertEqual(open_url.call_args[0][0].toString(), "https://example.com")


if __name__ == "__main__":
    unittest.main()
