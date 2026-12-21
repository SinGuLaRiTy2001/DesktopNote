"""Formatted copy and paste tests: Markdown to HTML and back, and through the items of a note.

Run offscreen, the tests use a clipboard of their own. Each runs against a temporary data folder.
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("DESKTOPNOTE_HOME", tempfile.mkdtemp())

from PySide6.QtCore import QMimeData, Qt  # noqa: E402
from PySide6.QtGui import QTextCursor  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from desktopnote.models import Item, Note  # noqa: E402
from desktopnote.note_window import NoteWindow  # noqa: E402
from desktopnote.rich_text import from_html, part, to_html, visible  # noqa: E402
from desktopnote.theme import LIGHT  # noqa: E402

_app = QApplication.instance() or QApplication(sys.argv)
_app.setQuitOnLastWindowClosed(False)


class ToHtmlTest(unittest.TestCase):
    """Markdown turns into the formatting it stands for."""

    def test_inline_styles(self):
        html = to_html("**b** *i* ~~s~~ `c<d` [l](https://x.y)")
        for piece in ("<b>b</b>", "<i>i</i>", "<s>s</s>", "<code>c&lt;d</code>", '<a href="https://x.y">l</a>'):
            self.assertIn(piece, html)
        self.assertNotIn("*", html)

    def test_blocks(self):
        self.assertEqual(to_html("# T\n> q"), "<h1>T</h1><blockquote>q</blockquote>")
        self.assertEqual(to_html("- a\n  - b\n- [x] c"), "<ul><li>a<ul><li>b</li></ul></li><li>☑ c</li></ul>")
        self.assertEqual(to_html("3. a\n4. b"), '<ol start="3"><li>a</li><li>b</li></ol>')
        self.assertIn("<code>a\n  # b</code></pre>", to_html("```py\na\n  # b\n```"))
        self.assertIn("Run: </p><pre", to_html("Run: ```\nx\n```"))
        self.assertEqual(to_html("```\na\n```\n```\nb\n```").count("<pre"), 2)

    def test_to_dos_take_inline_styles_only(self):
        self.assertIn("># <b>x</b>", to_html("# **x**", full=False))


class FromHtmlTest(unittest.TestCase):
    """Formatting from other apps turns into Markdown."""

    def check(self, cases):
        for html, text in cases.items():
            self.assertEqual(from_html(html), text, html)

    def test_web_pages(self):
        self.check({
            "<h1>T</h1><p><strong>b</strong> and <a href='https://x.y/(z)'>l</a></p>":
                "# T\n**b** and [l](https://x.y/%28z%29)",
            "<p>a</p><p><em>b</em></p>": "a\n\n*b*",
            "<ul><li><p>a</p><ul><li>b</li></ul></li><li>c</li></ul>": "- a\n  - b\n- c",
            "<ol start=3><li>a<li>b</ol>": "3. a\n4. b",
            "<blockquote><p>q</p></blockquote>": "> q",
            "<p>x</p><pre><code class='language-js'>a\n  b</code></pre><p>y</p>": "x\n```js\na\n  b\n```\ny",
            "<ul><li><input type=checkbox checked> a</li></ul>": "- [x] a",
            "<table><tr><td><p>a</p></td><td><b>b</b></td></tr></table>": "a\t**b**",
        })

    def test_word_and_google_docs(self):
        word = ("<p class=MsoListParagraph style='mso-list:l0 level{0} lfo1'><![if !supportLists]>"
                "<span style='mso-list:Ignore'>{1}<span>&nbsp; </span></span><![endif]>{2}<o:p></o:p></p>")
        self.check({
            word.format(1, "1.", "a") + word.format(2, "·", "b"): "1. a\n  - b",
            "<p class=MsoNormal><b>He</b><b>llo </b>x</p><p class=MsoNormal>y</p>": "**Hello** x\ny",
            "<b style='font-weight:normal'><p style='margin-bottom:0pt'><span style='font-weight:700'>a</span></p></b>":
                "**a**",
        })

    def test_marks_stay_readable(self):
        self.check({
            "<b>a</b><i>b</i>": "**a**_b_",
            "<b>a <i>b</i></b>": "**a _b_**",
            "<a href='https://x.y'><code>c</code></a>": "[c](https://x.y)",
            "<a href='javascript:x()'>l</a> <b>b</b>": "l **b**",
            "<pre><code>a ``` b</code></pre>": "````\na ``` b\n````",
        })

    def test_text_without_formatting_stays_as_it_is(self):
        self.check({
            "<p>plain</p>": None,
            "<div style='white-space: pre'><span style='font-weight: bold'>def</span> f()</div>": None,
            "<pre>val <b>x</b></pre>": None,
        })

    def test_to_dos_take_inline_styles_only(self):
        self.assertEqual(from_html("<h1>T</h1><p><b>b</b></p>", full=False), "T\n**b**")


class PartTest(unittest.TestCase):
    """A part of an item's text, as it shows and as Markdown of its own."""

    def check(self, text, selected, shown, own, full=True):
        """Checks the part of text between the two | in selected."""
        start = selected.index("|")
        end = selected.index("|", start + 1) - 1
        self.assertEqual(selected.replace("|", ""), text)
        self.assertEqual((visible(text, start, end, full), part(text, start, end, full)), (shown, own), selected)

    def test_marks_are_left_out_of_what_shows(self):
        text = "# T\n**b** [l](https://x.y) `c`\n- a\n> q\n![](p.png)\n```py\n# x\n```\nend"
        self.check(text, f"|{text}|", "T\nb l c\n- a\nq\n# x\nend", text)
        self.check("# **x**", "|# **x**|", "# x", "# **x**", full=False)
        self.check("2 * 3 * 4", "|2 * 3 * 4|", "2 * 3 * 4", "2 * 3 * 4")

    def test_cut_styles_get_their_marks_back(self):
        self.check("a **bold** c", "a **b|ol|d** c", "ol", "**ol**")
        self.check("**bold** c", "**|bold|** c", "bold", "**bold**")
        self.check("[link](https://x.y)", "[li|nk](https://x.y)|", "nk", "[nk](https://x.y)")
        self.check("# Title here", "# |Title| here", "Title", "# Title")
        self.check("# Title here", "# Title |here|", "here", "here")

    def test_cut_code_blocks_get_their_fences_back(self):
        text = "a\n```\nb\nc\n```\nd"
        self.check(text, "|a\n```\nb|\nc\n```\nd", "a\nb", "a\n```\nb\n```")
        self.check(text, "a\n```\nb\n|c\n```\nd|", "c\nd", "```\nc\n```\nd")


class NoteClipboardTest(unittest.TestCase):
    """Items copy and paste formatted text."""

    def setUp(self):
        self.source = "# T\n**b**\n```\n# c\n```"
        items = [Item(type="text", text=self.source), Item(type="todo", text="milk", done=True),
                 Item(type="todo", text="tea")]
        self.win = NoteWindow(Note(w=300, h=360, items=items), LIGHT, 60, 1.0)
        self.win.show()
        self.win.set_editing(True)
        QTest.qWait(50)
        self.text, self.todo = self.win.rows[0].editor, self.win.rows[1].editor

    def tearDown(self):
        self.win.close()
        self.win.deleteLater()

    def put(self, html, text="plain"):
        data = QMimeData()
        data.setHtml(html)
        data.setText(text)
        QApplication.clipboard().setMimeData(data)

    def select(self, editor, start, end):
        cursor = editor.textCursor()
        cursor.setPosition(start)
        cursor.setPosition(end, QTextCursor.KeepAnchor)
        editor.setTextCursor(cursor)

    def test_a_copy_holds_both_markdown_and_formatting(self):
        self.text.selectAll()
        self.text.copy()
        data = QApplication.clipboard().mimeData()
        self.assertEqual(data.text(), self.source)
        self.assertIn("<h1>T</h1>", data.html())
        self.assertFalse(data.hasFormat("text/markdown"), "Qt's own would escape the marks")
        self.text.clear()
        self.text.paste()
        self.assertEqual(self.text.toPlainText(), self.source, "back in a note it is the same text")
        self.select(self.text, 0, 3)
        self.text.copy()
        self.text.setPlainText("see ")
        self.text.moveCursor(QTextCursor.End)
        self.text.paste()
        self.assertEqual(self.text.toPlainText(), "see # T", "copied with its marks, it keeps them")

    def test_outside_edit_mode_a_copy_is_what_shows(self):
        self.win.set_editing(False)
        self.text.selectAll()
        self.text.copy()
        data = QApplication.clipboard().mimeData()
        self.assertEqual(data.text(), "T\nb\n# c")
        self.assertIn("<b>b</b>", data.html())
        span = self.win.span
        span._anchor, span._head = (self.win.rows[0], 4), (self.win.rows[2], 3)
        span.copy()
        self.assertEqual(QApplication.clipboard().text(), "b\n# c\n☑ milk\n☐ tea")
        span.clear()
        self.win.set_editing(True)
        self.todo.clear()
        self.todo.paste()
        self.assertEqual(self.todo.toPlainText().splitlines()[0], "**b**")
        self.assertNotIn("☑", self.todo.toPlainText())
        self.text.clear()
        self.text.paste()
        self.assertEqual(self.text.toPlainText(), "**b**\n```\n# c\n```\n- [x] milk\n- [ ] tea")

    def test_part_of_a_code_block_copies_as_code(self):
        start = self.source.index("# c")
        self.select(self.text, start, start + 3)
        self.text.copy()
        self.assertIn("<code># c</code>", QApplication.clipboard().mimeData().html())

    def test_paste_converts_unless_plain_or_in_code(self):
        self.put("<h2>H</h2><ul><li><b>a</b></li></ul>", "H\na")
        self.text.clear()
        self.text.paste()
        self.assertEqual(self.text.toPlainText(), "## H\n- **a**")
        self.text.clear()
        self.text.setFocus()
        QTest.keyClick(self.text, Qt.Key_V, Qt.ControlModifier | Qt.ShiftModifier)
        self.assertEqual(self.text.toPlainText(), "H\na")
        self.text.setPlainText("```\n\n```")
        self.select(self.text, 4, 4)
        self.text.paste()
        self.assertEqual(self.text.toPlainText(), "```\nH\na\n```")

    def test_paste_keeps_block_marks_at_the_start_of_a_line(self):
        for before, html, after in (("- ", "<ul><li>a</li><li>b</li></ul>", "- a\n- b"),
                                    ("see ", "<h1>T</h1>", "see T"),
                                    ("see", "<ul><li>a</li><li>b</li></ul>", "see\n- a\n- b")):
            self.put(html)
            self.text.setPlainText(before)
            self.text.moveCursor(QTextCursor.End)
            self.text.paste()
            self.assertEqual(self.text.toPlainText(), after)

    def test_items_copied_together_keep_their_state(self):
        span = self.win.span
        span._anchor, span._head = (self.win.rows[0], 0), (self.win.rows[2], 3)
        span.copy()
        data = QApplication.clipboard().mimeData()
        self.assertEqual(data.text(), self.source + "\n- [x] milk\n- [ ] tea")
        self.assertIn("☑ milk", data.html())
        self.assertIn("☐ tea", data.html())
        span.clear()
        self.todo.clear()
        self.todo.paste()
        self.assertTrue(self.todo.toPlainText().endswith("\nmilk\ntea"), "a to-do needs no second box")

    def test_paste_over_items_converts_too(self):
        span = self.win.span
        self.put("<b>new</b>", "new")
        span._anchor, span._head = (self.win.rows[0], 0), (self.win.rows[2], 3)
        span.paste()
        self.assertEqual([row.item.text for row in self.win.rows], ["**new**"])


if __name__ == "__main__":
    unittest.main()
