"""Markdown in an item editor: in-place styling, and the commands that add or remove marks."""
from __future__ import annotations

import re

from PySide6.QtCore import QEasingCurve, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetricsF,
    QSyntaxHighlighter,
    QTextBlock,
    QTextCharFormat,
    QTextCursor,
    QTextDocument,
    QTextFormat,
)
from PySide6.QtWidgets import QFileDialog, QTextEdit

from . import code_highlight, images, markdown, motion
from .compat import override
from .i18n import tr
from .theme import CODE_COLORS, CODE_FAMILIES

HEADING_SCALE = {"h1": 1.35, "h2": 1.18, "h3": 1.0}  # Heading sizes over the body text; all are bold.
CODE_SCALE = 0.94  # Monospace looks larger than the body font at the same size.
# Block state of a line, 0 for plain text: the backticks of the fence open after it, up to
# TICKS, the BOXED and BARE flags of markdown.Line, and from CODE up the language id times
# code_highlight.STATES + the code's own state.
TICKS, BOXED, BARE, CODE = 15, 16, 32, 64
HIDDEN_PT = 0.1  # Hidden marks: this small, they take no width and leave the line height as it is.
FENCE_ROOM = 0.4  # Hidden fence lines keep this share of the body size: room above and below code.
ITALIC_ROOM = 0.18  # Space after an italic run, in widths of an "n", so its slant clears what follows.
IMAGE_SOURCE = QTextFormat.UserProperty + 1  # Block format property: the path of the image a line shows.


class MarkdownHighlighter(QSyntaxHighlighter):
    """Styles Markdown where it stands; the marks stay in the text.

    Revealed (while the item is edited), the marks show in a fainter colour; otherwise they are
    hidden, taking no room, and only the styled text shows. List markers always show.

    Signals:
        blocksChanged: Emitted, once the styling has settled, when lines have started or
            stopped being fenced code (fences included) or images, or show another image.

    Attributes:
        full: Whether block syntax applies (text items) or only inline styles (to-dos, reminders).
        revealed: Whether the marks show, or are on their way to showing.
        reveal: How far the marks show, from 0 (hidden) to 1 (shown); in between while they grow
            in or shrink away.
    """

    blocksChanged = Signal()

    def __init__(self, document: QTextDocument, full: bool):
        """Styles the Markdown in a document.

        Args:
            document: The document to style.
            full: Whether block syntax applies (text items) or only inline styles (to-dos, reminders).
        """
        super().__init__(document)
        self.full = full
        self.revealed = False
        self.reveal = 0.0
        self._reveal_tween: motion.Tween | None = None
        self._block_check_queued = False
        self._mark = QColor()
        self._quote = QColor()
        self._dark = False
        self._formats: dict[frozenset, QTextCharFormat] = {}

    def set_colors(self, mark: QColor, quote: QColor, dark: bool = False) -> None:
        """Sets the colours of marks, quoted text and code, and restyles the text.

        Args:
            mark: The colour of revealed marks and list markers.
            quote: The colour of quoted text.
            dark: Whether code takes the dark theme's colours.
        """
        self._mark, self._quote, self._dark = QColor(mark), QColor(quote), dark
        self.restyle()

    def set_revealed(self, revealed: bool, animate: bool = False) -> None:
        """Shows or hides the marks.

        Animated, the marks grow in or shrink away, and the text around them moves with them.
        """
        self.revealed = revealed
        target = 1.0 if revealed else 0.0
        if self._reveal_tween is not None:
            self._reveal_tween.stop()
            self._reveal_tween = None
        if self.reveal == target:
            return
        if not animate:
            self.reveal = target
            self.restyle()
            return
        self._reveal_tween = motion.ease_attr(self, "reveal", target, motion.REVEAL_MS, self.restyle,
                                              easing=QEasingCurve(motion.REVEAL_EASING))

    def restyle(self) -> None:
        """Restyles all text, after a change of colours or of the editor's font."""
        self._formats.clear()
        self.rehighlight()

    @override
    def highlightBlock(self, text: str) -> None:
        before = max(0, self.previousBlockState())
        spans, fence, boxed, bare = markdown.line_spans(text, self.full, before & TICKS)
        lang, code_state = divmod(before // CODE, code_highlight.STATES)
        if not before & TICKS:  # An opening fence names the language.
            lang, code_state = code_highlight.language_id(text.rpartition(markdown.FENCE)[2]) if fence else 0, 0
        roles: list[set[str]] = [set() for _ in text]
        for code in (span for span in spans if span.role == "fence"):
            found, code_state = code_highlight.tokens(text[code.start:code.end], lang, code_state)
            for start, end, kind in found:
                for i in range(code.start + start, code.start + end):
                    roles[i].add("code:" + kind)
        if bare:
            for role in roles:
                role.add("fence line")
        state = min(fence, TICKS) | boxed * BOXED | bare * BARE
        self.setCurrentBlockState(state + (lang * code_highlight.STATES + code_state) * CODE if fence else state)
        image = (markdown.image_source(text) if self.full and not before & TICKS else None) or ""
        fmt = self.currentBlock().blockFormat()
        if ((boxed != (fmt.leftMargin() > 0) or image != fmt.stringProperty(IMAGE_SOURCE))
                and not self._block_check_queued):
            # Block formats cannot change while a block is styled: the editor lays them out afterwards.
            self._block_check_queued = True
            QTimer.singleShot(0, self, self._report_blocks)
        if not spans:
            return
        for span in spans:
            for i in range(span.start, span.end):
                roles[i].add(span.role)
            if span.role == "italic":
                roles[span.end - 1].add("italic end")
        start = 0
        for i in range(1, len(text) + 1):
            if i == len(text) or roles[i] != roles[start]:
                if roles[start]:
                    self.setFormat(start, i - start, self._format(frozenset(roles[start])))
                start = i

    def _report_blocks(self) -> None:
        self._block_check_queued = False
        self.blocksChanged.emit()

    def _format(self, roles: frozenset) -> QTextCharFormat:
        """Returns the character format of a run with the given roles, as far revealed as the marks are."""
        fmt = self._formats.get(roles)
        if fmt is None:
            if self.reveal <= 0.0 or self.reveal >= 1.0:
                fmt = self._styled(roles, self.reveal >= 1.0)
            else:
                fmt = _between(self._styled(roles, False), self._styled(roles, True), self.reveal,
                               self.document().defaultFont().pointSizeF())
            self._formats[roles] = fmt
        return fmt

    def _styled(self, roles: frozenset, revealed: bool) -> QTextCharFormat:
        """Returns the character format of a run with the given roles, with the marks shown or hidden."""
        fmt = QTextCharFormat()
        base = self.document().defaultFont().pointSizeF()
        heading = next((r for r in roles if r in HEADING_SCALE), None)
        if heading:
            fmt.setFontPointSize(base * HEADING_SCALE[heading])
            fmt.setFontWeight(QFont.DemiBold)
        if "bold" in roles:
            fmt.setFontWeight(QFont.Bold)
        if "italic" in roles:
            fmt.setFontItalic(True)
        if "italic end" in roles:
            font = QFont(self.document().defaultFont())
            fmt.setFontLetterSpacingType(QFont.AbsoluteSpacing)
            fmt.setFontLetterSpacing(QFontMetricsF(font).horizontalAdvance("n") * ITALIC_ROOM)
        if "strike" in roles:
            fmt.setFontStrikeOut(True)
        if "link" in roles:
            fmt.setFontUnderline(True)
        if roles & {"code", "fence"}:
            fmt.setFontFamilies(CODE_FAMILIES)
            fmt.setFontPointSize(base * CODE_SCALE)
        if "quote" in roles:
            fmt.setForeground(self._quote)
        token = next((r[len("code:"):] for r in roles if r.startswith("code:")), None)
        if token:
            fmt.setForeground(QColor(CODE_COLORS[self._dark][token]))
        if "bullet" in roles or ("mark" in roles and revealed):
            fmt.setForeground(self._mark)
        elif "fence line" in roles:
            fmt.setFontPointSize(base * FENCE_ROOM)
            fmt.setForeground(QColor(0, 0, 0, 0))
        elif "mark" in roles:
            fmt.setFontPointSize(HIDDEN_PT)
            fmt.setFontLetterSpacing(0)
            fmt.setForeground(QColor(0, 0, 0, 0))
        return fmt


def code_boxes(document: QTextDocument) -> list[tuple[QTextBlock, QTextBlock]]:
    """Returns the first and last line of each code block's box, fences included."""
    boxes: list[tuple[QTextBlock, QTextBlock]] = []
    first: QTextBlock | None = None  # The first line of the box the line before is in, if its fence is open.
    block = document.begin()
    while block.isValid():
        state = max(0, block.userState())
        if state & BOXED:
            if first is None:
                first = block
                boxes.append((block, block))
            else:
                boxes[-1] = (first, block)
        if not (state & BOXED and state & TICKS):
            first = None
        block = block.next()
    return boxes


def is_bare_fence(block: QTextBlock) -> bool:
    """Returns whether a line is a fence without code, which is only room while its marks are hidden."""
    return bool(max(0, block.userState()) & BARE)


def _between(hidden: QTextCharFormat, shown: QTextCharFormat, t: float, base: float) -> QTextCharFormat:
    """Returns a format t of the way (0 to 1) from hidden to shown: size, colour and spacing in between."""
    fmt = QTextCharFormat(shown)
    a, b = hidden.fontPointSize() or base, shown.fontPointSize() or base
    if a != b:
        fmt.setFontPointSize(a + (b - a) * t)
    if hidden.hasProperty(QTextFormat.ForegroundBrush) and shown.hasProperty(QTextFormat.ForegroundBrush):
        start, end = hidden.foreground().color(), shown.foreground().color()
        if start != end:
            if start.alpha() == 0:  # Fades in in its own colour, not from black.
                start = QColor(end)
                start.setAlpha(0)
            mixed = [x + (y - x) * t for x, y in zip(start.getRgbF(), end.getRgbF())]
            fmt.setForeground(QColor.fromRgbF(*mixed))
    a, b = hidden.fontLetterSpacing(), shown.fontLetterSpacing()
    if a != b:
        fmt.setFontLetterSpacingType(QFont.AbsoluteSpacing)
        fmt.setFontLetterSpacing(a + (b - a) * t)
    return fmt


# --- Commands ----------------------------------------------------------------
LINE_PREFIXES = {"bullet": "- ", "number": "1. ", "quote": "> ", "h1": "# ", "h2": "## ", "h3": "### "}
_BLOCK_PREFIX = re.compile(r"(#{1,3} +|> ?| *[-*+] +| *\d{1,9}[.)] +)")


def toggle_inline(edit: QTextEdit, mark: str) -> None:
    """Wraps the selection in ``mark`` (e.g. "**"), or unwraps it if it already is.

    Without a selection, inserts a pair of marks with the caret between them.
    """
    cursor = edit.textCursor()
    doc_text = edit.toPlainText()
    start, end = cursor.selectionStart(), cursor.selectionEnd()
    n = len(mark)
    cursor.beginEditBlock()
    if start == end:
        cursor.insertText(mark + mark)
        cursor.setPosition(start + n)
    elif doc_text[start - n:start] == mark and doc_text[end:end + n] == mark:  # Marks just outside.
        _replace(cursor, end, end + n, "")
        _replace(cursor, start - n, start, "")
        _select(cursor, start - n, end - n)
    elif end - start >= 2 * n and doc_text[start:start + n] == mark and doc_text[end - n:end] == mark:
        _replace(cursor, end - n, end, "")
        _replace(cursor, start, start + n, "")
        _select(cursor, start, end - 2 * n)
    else:
        _replace(cursor, end, end, mark)
        _replace(cursor, start, start, mark)
        _select(cursor, start + n, end + n)
    cursor.endEditBlock()
    edit.setTextCursor(cursor)


def toggle_prefix(edit: QTextEdit, kind: str) -> None:
    """Gives the selected lines a block style (a key of LINE_PREFIXES), or takes it off.

    If every selected line already has that style, it is removed; otherwise each line's current
    block mark is replaced. Numbered lines count up from 1. The caret keeps its place in the text.
    """
    cursor = edit.textCursor()
    doc = edit.document()
    first = doc.findBlock(cursor.selectionStart()).blockNumber()
    last = doc.findBlock(cursor.selectionEnd()).blockNumber()
    caret_line = doc.findBlock(cursor.position())
    caret_col = cursor.position() - caret_line.position()
    caret_line = caret_line.blockNumber()
    prefix = LINE_PREFIXES[kind]

    def current(n: int) -> str:
        m = _BLOCK_PREFIX.match(doc.findBlockByNumber(n).text())
        return m.group(0) if m else ""

    def has(mark: str) -> bool:
        return mark.strip()[:-1].isdigit() if kind == "number" else mark.strip() == prefix.strip()

    remove = all(has(current(n)) for n in range(first, last + 1))
    cursor.beginEditBlock()
    for n in range(first, last + 1):
        old = current(n)
        new = "" if remove else (f"{n - first + 1}. " if kind == "number" else prefix)
        at = doc.findBlockByNumber(n).position()
        _replace(cursor, at, at + len(old), new)
        if n == caret_line:
            caret_col = len(new) if caret_col < len(old) else caret_col + len(new) - len(old)
    cursor.endEditBlock()
    if first == last:
        cursor.setPosition(doc.findBlockByNumber(caret_line).position() + caret_col)
    else:
        end = doc.findBlockByNumber(last)
        _select(cursor, doc.findBlockByNumber(first).position(), end.position() + len(end.text()))
    edit.setTextCursor(cursor)


def insert_link(edit: QTextEdit) -> None:
    """Turns the selection into a link with the address selected, or inserts an empty link.

    A selection that is itself a web address becomes the link's address.
    """
    cursor = edit.textCursor()
    text = cursor.selectedText()
    start = cursor.selectionStart()
    cursor.beginEditBlock()
    if re.fullmatch(r"(https?://|mailto:)\S+", text, re.I):
        cursor.insertText(f"[]({text})")
        cursor.setPosition(start + 1)
    elif text:
        cursor.insertText(f"[{text}](https://)")
        _select(cursor, start + len(text) + 3, start + len(text) + 11)
    else:
        cursor.insertText("[](https://)")
        cursor.setPosition(start + 1)
    cursor.endEditBlock()
    edit.setTextCursor(cursor)


def toggle_code_block(edit: QTextEdit) -> None:
    """Puts the selected lines in a fenced code block, or takes the fences off if they have them.

    Without a selection, the caret's line goes in the block; on an empty line, the caret ends up
    inside a new empty block. The selection keeps its place in the text.
    """
    cursor = edit.textCursor()
    doc = edit.document()
    start, end = cursor.selectionStart(), cursor.selectionEnd()
    first, last = doc.findBlock(start), doc.findBlock(end)
    above, below = first.previous(), last.next()
    fenced = any(box == (above, below) for box in code_boxes(doc)) and is_bare_fence(above) and is_bare_fence(below)
    cursor.beginEditBlock()
    if fenced:
        shift = -(len(above.text()) + 1)
        _replace(cursor, below.position() - 1, below.position() + len(below.text()), "")
        _replace(cursor, above.position(), above.position() - shift, "")
    else:
        shift = len(markdown.FENCE) + 1
        line_end = last.position() + len(last.text())
        _replace(cursor, line_end, line_end, "\n" + markdown.FENCE)
        _replace(cursor, first.position(), first.position(), markdown.FENCE + "\n")
    cursor.endEditBlock()
    _select(cursor, start + shift, end + shift)
    edit.setTextCursor(cursor)


def insert_images(edit: QTextEdit, sources: list[str]) -> None:
    """Puts images at the caret, replacing any selection, each on a line of its own.

    Args:
        edit: The editor.
        sources: The images' paths, as images.store_image or images.store_file return them.
    """
    if not sources:
        return
    cursor = edit.textCursor()
    cursor.beginEditBlock()
    cursor.removeSelectedText()
    if not cursor.atBlockStart():
        cursor.insertBlock()
    cursor.insertText("\n".join(f"![]({source})" for source in sources))
    if not cursor.atBlockEnd():  # Text after the caret moves to a line of its own.
        cursor.insertBlock()
        cursor.movePosition(QTextCursor.PreviousCharacter)
    cursor.endEditBlock()
    edit.setTextCursor(cursor)


def insert_markdown(edit: QTextEdit, text: str) -> None:
    """Puts Markdown at the caret, replacing any selection, so that its block marks still count.

    Text that starts with a block mark goes on a line of its own, unless it is a single line: that
    joins the caret's line without the mark.
    """
    cursor = edit.textCursor()
    cursor.beginEditBlock()
    cursor.removeSelectedText()
    line, column = cursor.block().text(), cursor.positionInBlock()
    lines = text.split("\n")
    mark = _BLOCK_PREFIX.match(text)
    if line[:column].strip() and (mark or text.startswith(markdown.FENCE)):
        if mark and (len(lines) == 1 or markdown.marker_length(line) == column):
            text = text[mark.end():]
        else:
            text = "\n" + text
    if line[column:].strip() and lines[-1].startswith(markdown.FENCE):
        text += "\n"
    cursor.insertText(text)
    cursor.endEditBlock()
    edit.setTextCursor(cursor)
    edit.ensureCursorVisible()


def open_fence(cursor: QTextCursor) -> int:
    """Returns the backticks of the fence whose code a position is in, or 0 outside fenced code."""
    block = cursor.block()
    before = max(0, block.previous().userState()) & TICKS if block.previous().isValid() else 0
    state = max(0, block.userState())
    if before or not state & BOXED or state & BARE:
        return before if state & BOXED else 0
    ticks = re.match(r"\s*(`+)", block.text())
    return len(ticks[1]) if cursor.positionInBlock() >= ticks.end() else 0


def choose_images(edit: QTextEdit) -> None:
    """Asks for picture files and puts them at the caret (see insert_images)."""
    patterns = " ".join("*" + suffix for suffix in images.SUFFIXES)
    files, _ = QFileDialog.getOpenFileNames(edit.window(), tr("image.choose"), "",
                                            f"{tr('image.files')} ({patterns})")
    edit.setFocus()
    insert_images(edit, [source for source in map(images.store_file, files) if source])


def continue_list(edit: QTextEdit) -> bool:
    """Handles Enter on a list line: the next line gets the next marker; True if handled.

    Enter on a line that holds only its marker ends the list instead, clearing the marker.
    """
    cursor = edit.textCursor()
    if cursor.hasSelection():
        return False
    block = cursor.block()
    line = block.text()
    prefix = markdown.list_prefix(line)
    if prefix is None or cursor.position() - block.position() < markdown.marker_length(line):
        return False
    if not line[markdown.marker_length(line):].strip():
        _replace(cursor, block.position(), block.position() + len(line), "")
        edit.setTextCursor(cursor)
        return True
    cursor.insertText("\n" + prefix)
    edit.setTextCursor(cursor)
    return True


def _replace(cursor: QTextCursor, start: int, end: int, text: str) -> None:
    """Replaces the characters from ``start`` to ``end`` with ``text``."""
    cursor.setPosition(start)
    cursor.setPosition(end, QTextCursor.KeepAnchor)
    cursor.insertText(text)


def _select(cursor: QTextCursor, start: int, end: int) -> None:
    """Selects from ``start`` to ``end``."""
    cursor.setPosition(start)
    cursor.setPosition(end, QTextCursor.KeepAnchor)
