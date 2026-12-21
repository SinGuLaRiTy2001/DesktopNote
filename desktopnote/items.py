"""A note's content: the auto-growing text editor, the title field and the item rows."""
from __future__ import annotations

import math
from datetime import datetime
from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import (
    QEasingCurve,
    QEvent,
    QMimeData,
    QPoint,
    QPointF,
    QRectF,
    QSize,
    QSizeF,
    Qt,
    QTimer,
    QUrl,
    Signal,
)
from PySide6.QtGui import (
    QAbstractTextDocumentLayout,
    QColor,
    QCursor,
    QDesktopServices,
    QFont,
    QFontMetrics,
    QFontMetricsF,
    QIcon,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPalette,
    QPen,
    QPixmap,
    QTextBlock,
    QTextBlockFormat,
    QTextCursor,
    QTextDocument,
    QTextFormat,
    QTextOption,
)
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLayout,
    QSizePolicy,
    QSpacerItem,
    QStyle,
    QStyleOptionToolButton,
    QStylePainter,
    QTextEdit,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from . import icons, images, markdown, md_edit, motion, rich_text, win_effects
from .compat import override
from .dates import format_due, humanize_delta, reminder_state
from .i18n import tr
from .image_view import ImageView, image_menu
from .models import Item
from .theme import BODY_PT, CONTROL_RADIUS, DUE_PT, FIELD_RADIUS, LIFTED_ALPHA, TITLE_PT, Theme, css_color

DOC_MARGIN = 2  # Px between an item editor's edge and its text.
CODE_PAD = 8  # Px from a code box's sides to its code: about the room a hidden fence leaves above and below.
CODE_GAP = 12  # Px between a code box or a picture and the text above or below it.
MAX_LINES = 10  # Lines an item shows in a note while it is not edited, unless expanded.
FADE_LINES = 1.2  # The cut-off text fades out over this many lines.



@lru_cache(maxsize=32)
def _digit_middle(family: str, point_size: float, dpr: float) -> float:
    """Returns how far the middle of the digits is above their baseline, in device pixels.

    Measured from a rendered "0", because hinting makes font metrics drift.
    """
    font = QFont(family)
    font.setPointSizeF(point_size)
    fm = QFontMetricsF(font)
    w, h = math.ceil(fm.horizontalAdvance("0") + 4), math.ceil(fm.height()) + 2
    img = QImage(round(w * dpr), round(h * dpr), QImage.Format_ARGB32_Premultiplied)
    img.setDevicePixelRatio(dpr)
    img.fill(Qt.transparent)
    baseline = round(fm.ascent() * dpr)
    p = QPainter(img)
    p.setFont(font)
    p.setPen(Qt.black)
    p.drawText(QPointF(2, baseline / dpr), "0")
    p.end()
    rows = [y for y in range(img.height()) if any(img.pixelColor(x, y).alpha() > 96 for x in range(img.width()))]
    return baseline - (rows[0] + rows[-1] + 1) / 2 if rows else 0.0


# --- Text editor -------------------------------------------------------------
class AutoTextEdit(QTextEdit):
    """Plain-text editor that grows to fit its content and never scrolls itself.

    With enable_markdown(), it styles Markdown in place (see md_edit.py), showing the marks only
    while the text is edited and focused. It takes Ctrl+B, Ctrl+I,
    Ctrl+Shift+X and Ctrl+K for bold, italic, strike and links, continues lists on Enter, and
    opens a link on a click (with Ctrl held while editing). In text items, an image line shows
    its picture below it, as wide as a code box, and pasted or dropped pictures become images.

    Signals:
        textEdited: Emitted with the full plain text whenever the text changes.
        returnPressed: Emitted on Enter (without Shift) when ``submit_on_enter`` is set.
        insertPressed: Emitted on Ctrl+Enter.
        tabPressed: Emitted on Tab (True) or Shift+Tab (False).
        backspaceOnEmpty: Emitted when Backspace is pressed in an empty editor.
        escapePressed: Emitted when Escape is pressed.
        editRequested: Emitted on a double click while read-only.
        menuRequested: Emitted with the editor and the global position on a right-click.
        focusLost: Emitted when the focus leaves for another widget or window, not for a menu.
        imageClicked: Emitted with an image's path on a click on its picture (with Ctrl held
            while editing).
        imageMenuRequested: Emitted with an image's path and the global position on a
            right-click on its picture.

    Attributes:
        max_lines: Lines shown while read-only, unless expanded; 0 shows all (see set_max_lines).
        expanded: Whether the text shows in full despite max_lines.
        clamped: Whether the text is cut off, at max_lines or while unfolding, and fades out.
    """

    textEdited = Signal(str)
    returnPressed = Signal()
    insertPressed = Signal()
    tabPressed = Signal(bool)
    backspaceOnEmpty = Signal()
    escapePressed = Signal()
    editRequested = Signal()
    menuRequested = Signal(object, QPoint)
    focusLost = Signal()
    imageClicked = Signal(str)
    imageMenuRequested = Signal(str, QPoint)

    @override
    def contextMenuEvent(self, e):
        image = self.image_at(e.pos())
        if image:
            self.imageMenuRequested.emit(image, e.globalPos())
        else:
            self.menuRequested.emit(self, e.globalPos())

    def __init__(self, text: str = "", placeholder: str = "", submit_on_enter: bool = False, parent=None):
        """Builds the editor.

        Args:
            text: The plain text to start with.
            placeholder: The text shown while it is empty.
            submit_on_enter: Whether Enter emits returnPressed instead of starting a new line.
            parent: The widget it sits in.
        """
        super().__init__(parent)
        self.submit_on_enter = submit_on_enter
        self.max_lines = 0
        self.expanded = False
        self.clamped = False
        self._cap: int | None = None  # Height the text is cut off at while it unfolds or folds.
        self._unfold: motion.Tween | None = None
        self.setAcceptRichText(False)
        self.setFrameShape(QFrame.NoFrame)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setLineWrapMode(QTextEdit.WidgetWidth)
        self.setWordWrapMode(QTextOption.WrapAtWordBoundaryOrAnywhere)
        self.setTabChangesFocus(True)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setMinimumWidth(40)
        self.document().setDocumentMargin(DOC_MARGIN)
        self.setUndoRedoEnabled(False)  # Undo is the note's (history.py).
        self.setPlaceholderText(placeholder)
        self.setPlainText(text)
        self.document().documentLayout().documentSizeChanged.connect(self._fit_height)
        self.textChanged.connect(lambda: self.textEdited.emit(self.toPlainText()))
        self.verticalScrollBar().valueChanged.connect(self._hold_top)
        self._struck = 0.0  # How much of the strike line is drawn, 0..1 along the text.
        self._strike_tween: motion.Tween | None = None
        self._markdown: md_edit.MarkdownHighlighter | None = None
        self._link_press: str | None = None  # The link a left press landed on.
        self._image_press: str | None = None  # The image a left press landed on.
        self._laid_width = 0.0  # The picture width the image lines were laid out for.
        self._press_at: int | None = None  # Where a click that revealed the marks landed in the text.
        self._fit_height()

    def enable_markdown(self, full: bool) -> None:
        """Styles Markdown in the text: all of it, or only the inline styles if not ``full``."""
        self._markdown = md_edit.MarkdownHighlighter(self.document(), full)
        self._markdown.blocksChanged.connect(self._lay_out_blocks)
        self.textChanged.connect(self._lay_out_blocks)  # Text added before or after a block needs room.

    def _lay_out_blocks(self) -> None:
        """Insets fenced code in its box, makes room for pictures, and keeps room around both.

        Lines outside code and images carry no block format at all: Qt's Enter on an empty line
        with one clears the format instead of starting a new line.
        """
        doc = self.document()
        cursor = QTextCursor(doc)
        quiet = self.blockSignals(True)  # The text is unchanged: no edit to report.
        self._laid_width = width = self.image_width()
        full = self._markdown is not None and self._markdown.full
        boxes = md_edit.code_boxes(doc) if full else []
        box = boxes.pop(0) if boxes else None
        block = doc.begin()
        while block.isValid():
            boxed = box is not None and box[0].blockNumber() <= block.blockNumber()
            source = markdown.image_source(block.text()) if full and not boxed else None
            picture = (images.height_for(source, width) or 0.0) if source else 0.0
            opens = bool(source) or boxed and block == box[0]
            closes = bool(source) or boxed and block == box[1]
            above = self._code_pad(block) if boxed and opens else 0
            if not block.previous().isValid():
                top = above
            below = self._code_pad(block) if boxed and closes else picture
            wanted = {
                QTextFormat.BlockLeftMargin: CODE_PAD if boxed else 0,
                QTextFormat.BlockRightMargin: CODE_PAD if boxed else 0,
                QTextFormat.BlockTopMargin: above + (CODE_GAP if opens and block.previous().isValid() else 0),
                QTextFormat.BlockBottomMargin: below + (CODE_GAP if closes and block.next().isValid() else 0),
                md_edit.IMAGE_SOURCE: source,
            }
            fmt = QTextBlockFormat(block.blockFormat())
            for prop, value in wanted.items():
                if isinstance(value, str):
                    fmt.setProperty(prop, value)
                elif value:
                    fmt.setProperty(prop, float(value))
                else:
                    fmt.clearProperty(prop)
            if fmt != block.blockFormat():
                cursor.setPosition(block.position())
                cursor.setBlockFormat(fmt)
            if boxed and closes:
                box = boxes.pop(0) if boxes else None
            block = block.next()
        # Qt leaves out the first line's top margin and the last one's bottom margin, so a box or a
        # picture there takes the document's.
        root = doc.rootFrame()
        frame = root.frameFormat()
        if (frame.topMargin(), frame.bottomMargin()) != (DOC_MARGIN + top, DOC_MARGIN + below):
            frame.setTopMargin(DOC_MARGIN + top)
            frame.setBottomMargin(DOC_MARGIN + below)
            root.setFrameFormat(frame)
        self.blockSignals(quiet)

    @staticmethod
    def _code_pad(edge: QTextBlock) -> int:
        """Returns the room between a code box's top or bottom and the line there: a bare fence is room itself."""
        return 0 if md_edit.is_bare_fence(edge) else CODE_PAD

    def _new_code_line(self) -> bool:
        """Starts a new line inside fenced code, keeping its inset; True if the caret is in code.

        Qt's own Enter would clear an empty code line's inset instead, which comes straight back,
        so the key would seem to do nothing.
        """
        if not self.textCursor().blockFormat().hasProperty(QTextFormat.BlockLeftMargin):
            return False
        self._new_line()
        return True

    def _new_line(self) -> None:
        """Starts a new line at the caret, replacing any selection."""
        cursor = self.textCursor()
        cursor.beginEditBlock()
        cursor.removeSelectedText()
        cursor.insertBlock()
        cursor.endEditBlock()
        self.setTextCursor(cursor)
        self.ensureCursorVisible()

    def _reveal_marks(self) -> None:
        """Shows the Markdown marks while the text is edited and focused, else hides them."""
        if self._markdown is not None:
            self._markdown.set_revealed(self.hasFocus() and not self.isReadOnly(),
                                        animate=self.isVisible() and win_effects.animation_effects_on())

    @override
    def focusInEvent(self, e):
        if (self._markdown is not None and not self._markdown.revealed and not self.isReadOnly()
                and e.reason() == Qt.MouseFocusReason):
            # Revealing moves the text, so the click keeps the place it landed on before.
            self._press_at = self.cursorForPosition(self.viewport().mapFromGlobal(QCursor.pos())).position()
        super().focusInEvent(e)
        self._reveal_marks()

    @override
    def focusOutEvent(self, e):
        super().focusOutEvent(e)
        self._reveal_marks()
        if e.reason() != Qt.PopupFocusReason:
            self.focusLost.emit()

    def set_markdown_colors(self, mark: QColor, quote: QColor, dark: bool = False) -> None:
        """Sets the colour of Markdown marks and of quoted text, and whether code takes dark colours."""
        if self._markdown is not None:
            self._markdown.set_colors(mark, quote, dark)

    def link_at(self, pos: QPoint) -> str | None:
        """Returns the web address of the link under viewport position ``pos``, or None."""
        if self._markdown is None:
            return None
        cursor = self.cursorForPosition(pos)
        block = cursor.block()
        rect = self.cursorRect(cursor)
        if abs(rect.center().y() - pos.y()) > rect.height():  # Below the last line.
            return None
        return markdown.link_at(block.text(), cursor.position() - block.position())

    def _link_ready(self, e) -> bool:
        """Returns whether a click now opens links: always while read-only, else with Ctrl."""
        return self.isReadOnly() or bool(e.modifiers() & Qt.ControlModifier)

    @override
    def sizeHint(self) -> QSize:
        return QSize(120, self.height())

    STRIKE_MS = 420
    STRIKE_EASING = QEasingCurve(QEasingCurve.InOutCubic)

    def set_struck(self, struck: bool, animate: bool = False) -> None:
        """Strikes the text through or clears it.

        Animated, the line runs from the first line's start to the last character, or back.
        """
        target = 1.0 if struck else 0.0
        if self._strike_tween is not None:
            self._strike_tween.stop()
            self._strike_tween = None
        if self._struck == target:
            return
        if not (animate and self.isVisible() and win_effects.animation_effects_on()):
            self._struck = target
            self.viewport().update()
            return
        self._strike_tween = motion.ease_attr(self, "_struck", target, self.STRIKE_MS, self.viewport().update,
                                              easing=self.STRIKE_EASING)

    def _strike_segments(self) -> list[tuple[float, float, float]]:
        """Returns (x, y, length) of the strike line on each visual line with text, in viewport pixels."""
        doc = self.document()
        layout = doc.documentLayout()
        rise = QFontMetricsF(self.font()).strikeOutPos()
        segments = []
        block = doc.begin()
        while block.isValid():
            origin = layout.blockBoundingRect(block).topLeft()
            text_layout = block.layout()
            for i in range(text_layout.lineCount()):
                line = text_layout.lineAt(i)
                width = line.naturalTextWidth()
                if width > 0:
                    x = origin.x() + line.naturalTextRect().x()
                    y = origin.y() + line.y() + line.ascent() - rise
                    segments.append((x, y, width))
            block = block.next()
        return segments

    def code_blocks(self) -> list[tuple[float, float]]:
        """Returns the top and bottom of each fenced code block, fences included, in editor pixels."""
        if self._markdown is None:
            return []
        rect = self.document().documentLayout().blockBoundingRect  # The line only, without the room around it.
        return [(rect(first).top() - self._code_pad(first), rect(last).bottom() + self._code_pad(last))
                for first, last in md_edit.code_boxes(self.document())]

    def image_width(self) -> float:
        """Returns the width pictures show at, a code box's: from the text to as far from the row's right edge."""
        parent = self.parentWidget()
        if parent is None:
            return max(1.0, self.viewport().width() - 2.0 * DOC_MARGIN)
        return max(1.0, parent.width() - 2.0 * (self.x() + DOC_MARGIN))

    def image_boxes(self) -> list[tuple[str, QRectF]]:
        """Returns the path and place, in editor pixels, of each picture that can be shown."""
        if self._markdown is None:
            return []
        doc = self.document()
        layout = doc.documentLayout()
        width = self.image_width()
        boxes = []
        block = doc.begin()
        while block.isValid():
            fmt = block.blockFormat()
            source = fmt.stringProperty(md_edit.IMAGE_SOURCE)
            height = images.height_for(source, width) if source else None
            if height:  # The picture fills the block's bottom margin, from right below the line.
                boxes.append((source, QRectF(DOC_MARGIN, layout.blockBoundingRect(block).bottom(), width, height)))
            block = block.next()
        return boxes

    def image_at(self, pos: QPoint) -> str | None:
        """Returns the path of the picture under viewport position ``pos``, or None."""
        return next((source for source, box in self.image_boxes() if box.contains(QPointF(pos))), None)

    @override
    def paintEvent(self, e):
        if self.clamped:
            self._paint_faded()
        else:
            super().paintEvent(e)
        if self._struck <= 0.0:
            return
        segments = self._strike_segments()
        left = self._struck * sum(length for _, _, length in segments)
        p = QPainter(self.viewport())
        p.setRenderHint(QPainter.Antialiasing)
        width = max(1.0, QFontMetricsF(self.font()).lineWidth())
        p.setPen(QPen(self.palette().color(QPalette.Text), width, Qt.SolidLine, Qt.FlatCap))
        for x, y, length in segments:
            if left <= 0.0:
                break
            drawn = min(length, left)
            p.drawLine(QPointF(x, y), QPointF(x + drawn, y))
            left -= drawn
        p.end()

    def set_max_lines(self, lines: int) -> None:
        """Sets how many lines show while read-only and not expanded; 0 shows all."""
        self.max_lines = lines
        self._fit_height()

    def set_expanded(self, expanded: bool) -> None:
        """Shows the text in full despite max_lines, or cuts it off again."""
        self.expanded = expanded
        self._fit_height()

    def _limit(self) -> int | None:
        """Returns the height that shows max_lines lines, or None if the text shows in full."""
        if not self.max_lines or self.expanded or not self.isReadOnly():
            return None
        doc = self.document()
        layout = doc.documentLayout()
        line_h = self.fontMetrics().lineSpacing()
        count = 0
        block = doc.begin()
        while block.isValid():
            top = layout.blockBoundingRect(block).top()
            lines = block.layout()
            for i in range(lines.lineCount()):
                line = lines.lineAt(i)
                if line.height() >= line_h / 2:  # Hidden fence lines are room, not lines.
                    count += 1
                if count == self.max_lines:
                    bottom = top + line.y() + line.height()
                    if doc.size().height() - doc.documentMargin() - bottom < line_h / 2:
                        return None  # Nothing but room is left below.
                    return math.ceil(bottom + doc.documentMargin()) + 2
            fmt = block.blockFormat()
            source = fmt.stringProperty(md_edit.IMAGE_SOURCE)
            picture = images.height_for(source, self.image_width()) if source else None
            if picture:  # A picture counts as the lines it is tall, and may be cut off itself.
                if count + picture / line_h >= self.max_lines:
                    bottom = layout.blockBoundingRect(block).bottom() + (self.max_lines - count) * line_h
                    if doc.size().height() - doc.documentMargin() - bottom < line_h / 2:
                        return None
                    return math.ceil(bottom + doc.documentMargin()) + 2
                count += picture / line_h
            block = block.next()
        return None

    def _fit_height(self, *_):
        """Sets a fixed height that fits the document, at least one line tall, cut off at max_lines."""
        doc_h = self.document().size().height()
        line_h = self.fontMetrics().lineSpacing() + 2 * self.document().documentMargin()
        h = math.ceil(max(doc_h, line_h)) + 2
        limit = self._limit() if self._cap is None else self._cap
        self.clamped = limit is not None and limit < h
        if self.clamped:
            h = limit
        if h != self.height():
            self.setFixedHeight(h)
        if self.clamped:
            self.verticalScrollBar().setValue(0)

    def unfold_from(self, start: int) -> None:
        """Eases the text's bottom edge from height start to where it now belongs.

        Call it after a change that shows more or less of the text (expanded, max_lines, read-only).
        The cut-off text keeps fading out at the moving edge.

        Args:
            start: The editor's height before the change.
        """
        if self._unfold is not None:
            self._unfold.stop()
            self._unfold = None
        self._cap = None
        self._fit_height()
        end = self.height()
        if start == end or not self.isVisible():
            return

        def step(v: float) -> None:
            self._cap = round(start + (end - start) * v)
            self._fit_height()
            self.viewport().update()

        def done() -> None:
            self._cap = None
            self._unfold = None
            self._fit_height()
            self.viewport().update()

        self._unfold = motion.Tween(self, motion.UNFOLD_MS, step, done, easing=motion.UNFOLD_EASING)
        self._unfold.start()

    def fade_span(self) -> float:
        """Returns how far above its bottom edge cut-off text starts to fade out, in px."""
        return self.fontMetrics().lineSpacing() * FADE_LINES

    def _paint_faded(self) -> None:
        """Paints the text fading out towards the bottom edge, every line where unfaded text has it."""
        # Drawn straight onto the viewport, as unfaded text is: an image in between rounds lines
        # and glyphs to other pixels, and they jump when the item unfolds. The fade goes in strips
        # one device pixel tall, each a little more transparent.
        view = self.viewport()
        context = QAbstractTextDocumentLayout.PaintContext()
        context.palette = self.palette()
        marks = []
        for extra in self.extraSelections():
            mark = QAbstractTextDocumentLayout.Selection()
            mark.cursor, mark.format = extra.cursor, extra.format
            marks.append(mark)
        if self.textCursor().hasSelection():
            mark = QAbstractTextDocumentLayout.Selection()
            mark.cursor = self.textCursor()
            mark.format.setBackground(self.palette().highlight())
            mark.format.setForeground(self.palette().highlightedText())
            marks.append(mark)
        context.selections = marks
        layout = self.document().documentLayout()
        p = QPainter(view)

        def draw(top: float, bottom: float, opacity: float) -> None:
            clip = QRectF(0, top, view.width(), bottom - top)
            context.clip = clip
            p.setClipRect(clip)
            p.setOpacity(opacity)
            layout.draw(p, context)

        # Strip edges on the window's device pixels, which is where the text's lines snap to.
        dpr = view.devicePixelRatioF()
        origin = view.mapTo(view.window(), QPoint(0, 0)).y() * dpr
        height, span = view.height(), self.fade_span()
        first = math.floor(origin + max(0.0, height - span) * dpr)
        draw(0.0, (first - origin) / dpr, 1.0)
        for row in range(first, math.ceil(origin + height * dpr)):
            top, bottom = (row - origin) / dpr, (row + 1 - origin) / dpr
            opacity = min(1.0, (height - (top + bottom) / 2) / span)
            if opacity > 0.0:
                draw(top, bottom, opacity)
        p.end()

    def _hold_top(self, value: int) -> None:
        """Keeps cut-off text at its start: a click or a selection must not scroll it."""
        if value and self.clamped:
            self.verticalScrollBar().setValue(0)

    @override
    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self._markdown is not None and self.image_width() != self._laid_width:
            self._lay_out_blocks()  # Pictures keep the new width.
        self._fit_height()

    @override
    def changeEvent(self, e):
        super().changeEvent(e)
        if e.type() == QEvent.FontChange:
            # The placeholder is drawn with the viewport's font, and with a style sheet on this
            # editor (its text colour) the viewport stops inheriting fonts and would keep its
            # first size forever, so the new font is handed over explicitly.
            self.viewport().setFont(self.font())
            if self._markdown is not None:
                self._markdown.restyle()  # Headings and code are sized from the font.
            self._fit_height()

    def setReadOnly(self, ro: bool) -> None:
        """Switches read-only mode, keeping text selectable and links clickable while read-only."""
        super().setReadOnly(ro)
        self.viewport().setCursor(self._rest_cursor())
        self._reveal_marks()
        self._fit_height()
        if ro:
            self.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.LinksAccessibleByMouse)

    @override
    def wheelEvent(self, e):
        e.ignore()  # The note's scroll area handles scrolling.

    @override
    def mouseDoubleClickEvent(self, e):
        if self.isReadOnly():
            self.editRequested.emit()
        super().mouseDoubleClickEvent(e)

    @override
    def mousePressEvent(self, e):
        link = self.link_at(e.position().toPoint()) if e.button() == Qt.LeftButton else None
        self._link_press = link if link and self._link_ready(e) else None
        image = self.image_at(e.position().toPoint()) if e.button() == Qt.LeftButton else None
        self._image_press = image if image and self._link_ready(e) else None
        super().mousePressEvent(e)
        at, self._press_at = self._press_at, None
        if at is not None and e.button() == Qt.LeftButton and not e.modifiers() & Qt.ShiftModifier:
            cursor = self.textCursor()
            cursor.setPosition(at)
            self.setTextCursor(cursor)

    @override
    def mouseMoveEvent(self, e):
        super().mouseMoveEvent(e)
        if not e.buttons():
            at = e.position().toPoint()
            ready = self._link_ready(e)
            if ready and self.image_at(at) is not None:
                self.viewport().setCursor(icons.zoom_cursor())  # A click shows the picture larger.
            elif ready and self.link_at(at) is not None:
                self.viewport().setCursor(Qt.PointingHandCursor)
            else:
                self.viewport().setCursor(self._rest_cursor())

    @override
    def mouseReleaseEvent(self, e):
        super().mouseReleaseEvent(e)
        link, self._link_press = self._link_press, None
        if (link and e.button() == Qt.LeftButton and not self.textCursor().hasSelection()
                and self.link_at(e.position().toPoint()) == link):
            QDesktopServices.openUrl(QUrl(link))
        image, self._image_press = self._image_press, None
        if image and e.button() == Qt.LeftButton and self.image_at(e.position().toPoint()) == image:
            self.imageClicked.emit(image)

    def _pictures_in(self, source: QMimeData) -> list[str | QImage]:
        """Returns the picture files, or else the picture, that pasted or dropped data carries.

        Text wins over a picture of it: Word, for one, copies both.
        """
        if self._markdown is None or not self._markdown.full:
            return []
        files = [url.toLocalFile() for url in source.urls()
                 if url.isLocalFile() and Path(url.toLocalFile()).suffix.lower() in images.SUFFIXES]
        if files:
            return files
        if source.hasImage() and not source.text().strip():
            return [source.imageData()]
        return []

    @override
    def createMimeDataFromSelection(self):
        cursor = self.textCursor()
        return rich_text.mime_data(*self.copied(cursor.selectionStart(), cursor.selectionEnd()))

    def copied(self, start: int, end: int) -> tuple[str, str, str]:
        """Returns what a copy of the text from start to end holds.

        Args:
            start: Where the copied text starts.
            end: Where it ends.

        Returns:
            The plain text as it shows, with Markdown marks only while the note is edited; the HTML
            for other apps, or "" for a title; and the Markdown for notes.
        """
        text = self.toPlainText()
        raw = text[start:end]
        if self._markdown is None:
            return raw, "", raw
        full = self._markdown.full
        own = rich_text.part(text, start, end, full)
        html = rich_text.to_html(own, full)
        if not self.isReadOnly():
            return raw, html, raw
        first, last = self.textCursor(), self.textCursor()
        first.setPosition(start)
        last.setPosition(end)
        in_code = full and md_edit.open_fence(first) and md_edit.open_fence(last) and markdown.FENCE not in raw
        return rich_text.visible(text, start, end, full), html, raw if in_code else own

    @override
    def canInsertFromMimeData(self, source):
        return bool(self._pictures_in(source)) or source.hasHtml() or super().canInsertFromMimeData(source)

    def paste_plain(self) -> None:
        """Pastes the clipboard's text without its formatting."""
        self.insertPlainText(QApplication.clipboard().text())
        self.ensureCursorVisible()

    @override
    def insertFromMimeData(self, source):
        pictures = self._pictures_in(source)
        if not pictures:
            full = self._markdown is not None and self._markdown.full
            in_code = full and md_edit.open_fence(self.textCursor())
            formatted = rich_text.markdown_from(source, full) if self._markdown is not None and not in_code else None
            if formatted is None:
                super().insertFromMimeData(source)
            else:
                md_edit.insert_markdown(self, formatted)
            return
        stored = [images.store_file(p) if isinstance(p, str) else images.store_image(QImage(p)) for p in pictures]
        md_edit.insert_images(self, [path for path in stored if path])

    def _rest_cursor(self) -> Qt.CursorShape:
        return Qt.ArrowCursor if self.isReadOnly() else Qt.IBeamCursor

    def event(self, e):
        """Reports Tab and Shift+Tab while editing instead of moving the focus."""
        if (e.type() == QEvent.KeyPress and e.key() in (Qt.Key_Tab, Qt.Key_Backtab) and not self.isReadOnly()
                and not e.modifiers() & (Qt.ControlModifier | Qt.AltModifier)):
            self.tabPressed.emit(e.key() == Qt.Key_Tab and not e.modifiers() & Qt.ShiftModifier)
            return True
        return super().event(e)

    @override
    def keyPressEvent(self, e):
        key = e.key()
        if key in (Qt.Key_Return, Qt.Key_Enter) and e.modifiers() & Qt.ControlModifier:
            self.insertPressed.emit()
            return
        if key in (Qt.Key_Return, Qt.Key_Enter) and self.submit_on_enter and not (e.modifiers() & Qt.ShiftModifier):
            self.returnPressed.emit()
            return
        if key == Qt.Key_Backspace and not self.toPlainText():
            self.backspaceOnEmpty.emit()
            return
        if key == Qt.Key_Escape:
            self.escapePressed.emit()
            return
        if self._markdown is not None and not self.isReadOnly() and self._markdown_key(e):
            return
        super().keyPressEvent(e)

    def _markdown_key(self, e) -> bool:
        """Runs a Markdown shortcut, or continues a list on Enter; True if the key was used."""
        mods = e.modifiers() & (Qt.ControlModifier | Qt.ShiftModifier | Qt.AltModifier)
        commands = {
            (Qt.Key_B, Qt.ControlModifier): lambda: md_edit.toggle_inline(self, "**"),
            (Qt.Key_I, Qt.ControlModifier): lambda: md_edit.toggle_inline(self, "*"),
            (Qt.Key_X, Qt.ControlModifier | Qt.ShiftModifier): lambda: md_edit.toggle_inline(self, "~~"),
            (Qt.Key_K, Qt.ControlModifier): lambda: md_edit.insert_link(self),
            (Qt.Key_V, Qt.ControlModifier | Qt.ShiftModifier): self.paste_plain,
        }
        command = commands.get((e.key(), mods))
        if command is not None:
            command()
            return True
        if e.key() in (Qt.Key_Return, Qt.Key_Enter) and not mods and self._markdown.full:
            return md_edit.continue_list(self) or self._new_code_line()
        if e.key() in (Qt.Key_Return, Qt.Key_Enter) and mods == Qt.ShiftModifier:
            self._new_line()  # Qt's own puts a break inside the line, which hides fences and marks after it.
            return True
        return False


# --- Title -------------------------------------------------------------------
class TitleEdit(AutoTextEdit):
    """The note's optional title: one paragraph that wraps; read-only and unfocusable outside edit mode.

    Its height eases to fit the text as lines are added or removed.

    Signals:
        submitted: Emitted on Enter, Tab, or Down on the last line, to continue into the items.
    """

    submitted = Signal()

    def __init__(self, text: str = "", parent=None):
        """Builds the title editor.

        Args:
            text: The title to start with.
            parent: The widget it sits in.
        """
        super().__init__(text, submit_on_enter=True, parent=parent)
        self.setObjectName("title")
        self._height_tween: motion.Tween | None = None
        self.returnPressed.connect(self.submitted)
        self.tabPressed.connect(lambda forward: forward and self.submitted.emit())
        self.set_text_scale(1.0)

    def set_text_scale(self, scale: float) -> None:
        """Sets the title font to the demi-bold title size multiplied by ``scale``."""
        font = QFont(self.font())
        font.setPointSizeF(TITLE_PT * scale)
        font.setWeight(QFont.DemiBold)
        self.setFont(font)

    def setReadOnly(self, ro: bool) -> None:
        """Switches read-only mode; a read-only title takes no focus and clears its selection."""
        super().setReadOnly(ro)
        self.setFocusPolicy(Qt.NoFocus if ro else Qt.StrongFocus)
        if ro:
            cursor = self.textCursor()
            cursor.clearSelection()
            self.setTextCursor(cursor)

    def move_to_end(self) -> None:
        """Puts the caret after the last character."""
        self.moveCursor(QTextCursor.End)

    @override
    def contextMenuEvent(self, e):
        if not self.isReadOnly():
            super().contextMenuEvent(e)

    def keyPressEvent(self, e):
        """Continues into the items on Shift+Enter, and on Down from the last line."""
        if e.key() in (Qt.Key_Return, Qt.Key_Enter) and not e.modifiers() & Qt.ControlModifier:
            self.submitted.emit()
            return
        if e.key() == Qt.Key_Down and not self.textCursor().movePosition(QTextCursor.Down):
            self.submitted.emit()
            return
        super().keyPressEvent(e)

    def insertFromMimeData(self, source):
        """Pastes text as one line."""
        self.insertPlainText(" ".join(source.text().split()))

    def _fit_height(self, *_):
        """Eases the height to fit the text and the padding, once the note is on screen."""
        doc_h = self.document().size().height()
        line_h = self.fontMetrics().lineSpacing() + 2 * self.document().documentMargin()
        h = math.ceil(max(doc_h, line_h)) + self.height() - self.viewport().height()
        tween = getattr(self, "_height_tween", None)
        target = getattr(self, "_height_target", self.height())
        if h == target:
            return
        self._height_target = h
        if tween is not None:
            tween.stop()
        if not self.window().isVisible():
            self.setFixedHeight(h)
            return
        start = self.height()

        def step(v: float) -> None:
            self.setFixedHeight(round(start + (h - start) * v))

        self._height_tween = motion.Tween(self, motion.ITEM_IN_MS, step)
        self._height_tween.start()


# --- Item rows ---------------------------------------------------------------
class HoldDeleteButton(QToolButton):
    """An item's delete button: held for HOLD_MS, a ring closes around it and the item goes.

    The ring grows at an even pace with the hold. Letting go, moving off the button or cancel()
    before it closes eases the ring back.

    The ×, the ring and the hover circle (HoverFx, the button's full size) share the button's
    centre; the ring sits midway between the ×'s disc and the hover circle's edge.

    Attributes:
        theme: The theme used for drawing.
        progress: How far the ring has closed, 0..1.
        glyph: Size of the × in px; it is drawn on a 24 px grid, like the icons in icons.py.
        opacity: Opacity of the × and the ring, 0..1.

    Signals:
        held: Emitted once the ring has closed.
    """

    HOLD_MS = 1200
    RETURN_MS = 180
    RING_WIDTH = 1.5

    held = Signal()

    def __init__(self, theme: Theme, parent=None):
        """Builds the button.

        Args:
            theme: The theme the cross and the ring take their colours from.
            parent: The widget it sits in.
        """
        super().__init__(parent)
        self.theme = theme
        self.progress = 0.0
        self.glyph = 15
        self.opacity = 1.0
        self._tween: motion.Tween | None = None

    def _run(self, target: float, duration: int, easing, on_done=None) -> None:
        """Moves the ring from where it is to target over duration milliseconds."""
        if self._tween is not None:
            self._tween.stop()
        self._tween = motion.ease_attr(self, "progress", target, max(1, duration), on_done=on_done, easing=easing)

    def cancel(self) -> None:
        """Lets the ring ease back without deleting."""
        if self._tween is not None:
            self._tween.stop()
        if self.progress > 0.0:
            self._run(0.0, self.RETURN_MS, motion.EASE_OUT)

    @override
    def mousePressEvent(self, e):
        super().mousePressEvent(e)
        if e.button() == Qt.LeftButton:
            self._run(1.0, round(self.HOLD_MS * (1.0 - self.progress)), QEasingCurve.Linear, self.held.emit)

    @override
    def mouseMoveEvent(self, e):
        super().mouseMoveEvent(e)
        if not self.hitButton(e.position().toPoint()):
            self.cancel()

    @override
    def mouseReleaseEvent(self, e):
        super().mouseReleaseEvent(e)
        if self.progress < 1.0:
            self.cancel()

    @override
    def mouseDoubleClickEvent(self, e):
        self.mousePressEvent(e)  # The second press of a double click holds like the first.

    @override
    def hideEvent(self, e):
        super().hideEvent(e)
        if self._tween is not None:
            self._tween.stop()
        self.progress = 0.0

    def paintEvent(self, _):
        """Paints the × and, while held, the ring around it, all on the button's centre."""
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setOpacity(self.opacity)
        centre = QRectF(self.rect()).center()
        unit = self.glyph / 24  # The icon grid: a disc of radius 9, a cross 6 wide, strokes 2 thick.
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(self.theme.tertiary))
        p.drawEllipse(centre, 9 * unit, 9 * unit)
        p.setPen(QPen(QColor("#fff"), 2 * unit, Qt.SolidLine, Qt.RoundCap))
        arm = 3 * unit
        p.drawLine(centre + QPointF(-arm, -arm), centre + QPointF(arm, arm))
        p.drawLine(centre + QPointF(arm, -arm), centre + QPointF(-arm, arm))
        if self.progress <= 0.0:
            return
        radius = (9 * unit + min(self.width(), self.height()) / 2) / 2
        p.setPen(QPen(QColor(self.theme.red), self.RING_WIDTH, Qt.SolidLine, Qt.RoundCap))
        p.setBrush(Qt.NoBrush)
        p.drawArc(QRectF(centre.x() - radius, centre.y() - radius, 2 * radius, 2 * radius), 90 * 16,
                  -round(self.progress * 360 * 16))


class LeadButton(QToolButton):
    """The icon left of a to-do's or reminder's text, which ticks the item off.

    Ticking pops a grey disc in where the icon was and draws the tick on it; unticking erases the
    tick, lets the disc go and pops the icon back. Without a hover circle (solo), the icon darkens
    under the pointer instead.

    Attributes:
        solo: Whether the icon darkens on hover in place of the hover circle.
    """

    TOGGLE_MS = 460
    DARKEN = 140  # QColor.darker() factor of a solo icon at full hover.
    POP = QEasingCurve(QEasingCurve.OutBack)  # The incoming icon or disc overshoots a little.
    # The tick on the disc, on the icons' 24-unit grid, as in the "checkbox_on" icon.
    DISC = (12.0, 12.0, 9.3)
    TICK = ((7.8, 12.3), (10.6, 15.1), (16.2, 9.3))
    TICK_WIDTH = 2.2

    def __init__(self, parent: QWidget):
        """Builds the button.

        Args:
            parent: The widget it sits in.
        """
        super().__init__(parent)
        self.solo = False
        self._icon: tuple | None = None  # (name, colour, size, dy).
        self._old: tuple | None = None  # The icon being replaced, while the switch plays.
        self._t = 1.0
        self._tween: motion.Tween | None = None

    def set_solo(self, solo: bool) -> None:
        """Turns the hover circle off (solo: the icon darkens instead) or back on."""
        if solo != self.solo:
            self.solo = solo
            self.setProperty("hoverFill", not solo)
            self.update()

    def show_icon(self, name: str, color: str, size: int, dy: float, animate: bool) -> None:
        """Shows icon name in color at size px, dy px lower; plays the tick switch when animate is set."""
        new = (name, color, size, dy)
        if new == self._icon:
            return
        old, self._icon = self._icon, new
        if self._tween is not None:
            self._tween.stop()
        ticking = old is not None and "checkbox_on" in (old[0], name) and old[0] != name
        if animate and ticking and self.isVisible() and win_effects.animation_effects_on():
            self._old, self._t = old, 0.0

            def step(v: float) -> None:
                self._t = v
                self.update()

            def done() -> None:
                self._old = None
                self.update()

            self._tween = motion.Tween(self, self.TOGGLE_MS, step, done, easing=QEasingCurve.Linear)
            self._tween.start()
        else:
            self._old, self._t = None, 1.0
        self.update()

    @staticmethod
    def _phase(t: float, start: float, end: float) -> float:
        return min(1.0, max(0.0, (t - start) / (end - start)))

    @override
    def paintEvent(self, e):
        if not self.solo:
            super().paintEvent(e)  # The pressed background from the style sheet; the icon is drawn here.
        if self._icon is None:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        centre = QPointF(self.width() / 2, self.height() / 2)
        if self._old is None:
            self._draw_icon(p, self._icon, centre, 1.0, 1.0)
            return
        t, in_cubic = self._t, QEasingCurve(QEasingCurve.InCubic)
        if self._icon[0] == "checkbox_on":  # Ticking: the icon goes, the disc pops in, the tick draws.
            gone = in_cubic.valueForProgress(self._phase(t, 0.0, 0.4))
            self._draw_icon(p, self._old, centre, 1.0 - 0.35 * gone, 1.0 - gone)
            disc = self._phase(t, 0.2, 0.75)
            tick = QEasingCurve(QEasingCurve.OutCubic).valueForProgress(self._phase(t, 0.45, 1.0))
            pop = 0.4 + 0.6 * self.POP.valueForProgress(disc)
            self._draw_tick(p, self._icon, centre, pop, min(1.0, 3 * disc), tick)
        else:  # Unticking: the tick erases, the disc goes, the icon pops back.
            tick = 1.0 - in_cubic.valueForProgress(self._phase(t, 0.0, 0.35))
            gone = in_cubic.valueForProgress(self._phase(t, 0.15, 0.55))
            self._draw_tick(p, self._old, centre, 1.0 - 0.4 * gone, 1.0 - gone, tick)
            back = self._phase(t, 0.4, 1.0)
            self._draw_icon(p, self._icon, centre, 0.6 + 0.4 * self.POP.valueForProgress(back), min(1.0, 2 * back))

    def _draw_icon(self, p: QPainter, icon: tuple, centre: QPointF, scale: float, opacity: float) -> None:
        """Draws icon scaled about centre, as vectors so it centres exactly at any display scaling.

        A solo icon darkens with the hover.
        """
        name, color, size, dy = icon
        layers = [(color, 1.0)]
        hover = getattr(self, "_hover_level", 0.0) if self.solo else 0.0
        if hover > 0.0:
            layers.append((QColor(color).darker(self.DARKEN).name(), hover))
        for shade, alpha in layers:
            p.save()
            p.translate(centre)
            p.scale(scale, scale)
            p.setOpacity(opacity * alpha)
            icons.renderer(name, shade).render(p, QRectF(-size / 2, -size / 2 + dy, size, size))
            p.restore()

    def _draw_tick(self, p: QPainter, icon: tuple, centre: QPointF, scale: float, opacity: float,
                   drawn: float) -> None:
        """Draws the disc in the icon's colour scaled about centre, with drawn (0..1) of the tick on it."""
        _, color, size, _ = icon
        cx, cy, r = self.DISC
        p.save()
        p.translate(centre)
        p.scale(scale * size / 24, scale * size / 24)
        p.translate(-cx, -cy)
        p.setOpacity(opacity)
        p.setPen(Qt.NoPen)
        p.setBrush(css_color(color))
        p.drawEllipse(QPointF(cx, cy), r, r)
        if drawn > 0.0:
            pen = QPen(QColor("#fff"), self.TICK_WIDTH, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)
            (ax, ay), (bx, by), (ex, ey) = self.TICK
            first, second = math.hypot(bx - ax, by - ay), math.hypot(ex - bx, ey - by)
            length = drawn * (first + second)
            path = QPainterPath(QPointF(ax, ay))
            if length <= first:
                f = length / first
                path.lineTo(ax + (bx - ax) * f, ay + (by - ay) * f)
            else:
                f = (length - first) / second
                path.lineTo(bx, by)
                path.lineTo(bx + (ex - bx) * f, by + (ey - by) * f)
            p.drawPath(path)
        p.restore()


class DueButton(QToolButton):
    """A reminder's due time: the calendar icon and the date, centred on each other.

    Qt places the icon and the text separately and rounds each to pixels, so at 125 % and 150 %
    they can end up more than a pixel apart, differently in each row. Here both are drawn from
    one baseline on a whole device pixel.

    Attributes:
        color: Colour of the icon and the text.
        icon_px: Edge length of the icon in logical pixels.
        PAD_LEFT: Px left of the icon's cell, the left padding in note_qss.
        PAD_BOTTOM: Px below the cell of the icon and the text, the bottom padding in note_qss.
        GAP: Px that the icon's cell is wider than the icon, half on each side.
    """

    PAD_LEFT, PAD_BOTTOM, GAP = 6, 2, 4
    _ICON_MIDDLE = 11.75 / 24  # The middle of the calendar's ink, as a share of the icon's height.

    def __init__(self, parent: QWidget):
        """Builds a button without a date.

        Args:
            parent: The row it belongs to.
        """
        super().__init__(parent)
        self.color = "#000000"
        self.icon_px = 12

    @override
    def paintEvent(self, _):
        p = QStylePainter(self)
        option = QStyleOptionToolButton()
        self.initStyleOption(option)
        option.text, option.icon = "", QIcon()
        p.drawComplexControl(QStyle.CC_ToolButton, option)  # The pressed background.

        font = self.font()
        fm = QFontMetrics(font)
        at = p.deviceTransform()
        dpr, origin = at.m22(), at.dy()
        # Device pixels from here: the text where Qt centres it, then the icon on the digits.
        top = (self.height() - self.PAD_BOTTOM - fm.height() + 1) // 2
        baseline = round(origin + (top + fm.ascent()) * dpr)
        middle = baseline - _digit_middle(font.family(), font.pointSizeF(), dpr)
        icon_top = round(middle - self._ICON_MIDDLE * self.icon_px * dpr)

        p.setFont(font)
        p.setPen(css_color(self.color))
        left = self.PAD_LEFT + self.icon_px + self.GAP
        p.drawText(QPointF(left, (baseline - origin) / dpr), self.text())
        p.setRenderHint(QPainter.Antialiasing)
        icons.renderer("calendar", self.color).render(
            p, QRectF(self.PAD_LEFT + self.GAP / 2, (icon_top - origin) / dpr, self.icon_px, self.icon_px))


class _LiftShadow(QWidget):
    """The soft shadow under a lifted row, drawn behind it in the row's parent.

    A graphics effect would draw the row itself through an off-screen image placed on whole
    device pixels, which at fractional display scaling moves some of its text lines by a pixel.

    Attributes:
        alpha: Opacity of the shadow colour, 0..1.
    """

    def __init__(self, row: "ItemRow"):
        super().__init__(row.parentWidget())
        self._row = row
        self.alpha = 0.0
        self._pm: QPixmap | None = None
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        row.destroyed.connect(self.deleteLater)
        self.follow()
        self.show()

    def follow(self) -> None:
        """Places the shadow around the row, offset down, and just behind it."""
        blur, dy = self._row.SHADOW_BLUR, self._row.SHADOW_DY
        rect = self._row.geometry().adjusted(-blur, dy - blur, blur, dy + blur)
        if rect.size() != self.size():
            self._pm = None
        self.setGeometry(rect)
        self.stackUnder(self._row)

    def set_alpha(self, alpha: float) -> None:
        """Sets the shadow's opacity and repaints it."""
        if alpha != self.alpha:
            self.alpha = alpha
            self.update()

    def paintEvent(self, _):
        if self.alpha <= 0.0:
            return
        dpr = self.devicePixelRatioF()
        if self._pm is None or self._pm.devicePixelRatio() != dpr:
            blur = self._row.SHADOW_BLUR
            pm = QPixmap(round(self.width() * dpr), round(self.height() * dpr))
            pm.setDevicePixelRatio(dpr)
            pm.fill(Qt.transparent)
            shape = QPainter(pm)
            shape.setRenderHint(QPainter.Antialiasing)
            shape.setPen(Qt.NoPen)
            shape.setBrush(Qt.black)
            radius = self._row.RADIUS
            shape.drawRoundedRect(QRectF(self.rect()).adjusted(blur, blur, -blur, -blur), radius, radius)
            shape.end()
            self._pm = motion.blur(pm, blur)
        p = QPainter(self)
        p.setOpacity(self.alpha)
        p.drawPixmap(0, 0, self._pm)


class _LinkLine(QWidget):
    """An item's first line, in the note, while the item is open in its own panel.

    The line sits where the editor's first line would, so the row keeps its look; presses go
    through to the row.
    """

    def __init__(self, row: "ItemRow"):
        super().__init__(row)
        self._row = row
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def sizeHint(self) -> QSize:
        return QSize(40, self._row.line_height)

    def paintEvent(self, _):
        row = self._row
        item = row.item
        text = next((line.strip() for line in markdown.plain(item.text).splitlines() if line.strip()), "")
        dim = not text or (item.done and item.type != "text")
        font = row.editor.font()
        metrics = QFontMetricsF(font)
        p = QPainter(self)
        p.setFont(font)
        p.setPen(css_color(row.theme.tertiary if dim else row.theme.text))
        shown = metrics.elidedText(text or tr("item." + item.type), Qt.ElideRight, self.width() - 2 * DOC_MARGIN)
        p.drawText(QPointF(DOC_MARGIN, DOC_MARGIN + metrics.ascent()), shown)


class ItemRow(QWidget):
    """One content item (text, todo or reminder) inside a note.

    Hovering eases in a soft rounded highlight; in edit mode the delete button fades in and out
    with it. Holding the delete button deletes the item (see HoldDeleteButton).

    While the item is open in its own panel, the row is a link to it: its first line and the
    panel icon (set_linked). A long item shows its first MAX_LINES lines while not edited; a click
    shows the rest until the focus moves on (set_expanded).

    A press on the text or background held still for HOLD_MS lifts the row, in either mode, and
    emits the drag signals; the note then moves it (see reorder.RowReorder). From HINT_MS on, a
    translucent tint fills in as the hold builds up, so the row shows it is about to move; moving
    or releasing sooner lets it fade back, and moving selects text as usual. Lifted, the row is a
    pane of frosted glass: the note hands it a blurred view of what lies beneath (set_backdrop).

    Attributes:
        item: The model item shown by this row.
        theme: The current theme.
        soon_minutes: Lead time, in minutes, at which a reminder counts as "soon".
        editing: Whether the row is in edit mode.
        lead: The checkbox/state button for todos and reminders, or None for text items.
        editor: The item's text editor.
        due_btn: The due-time button for reminders, or None for other types.
        del_btn: The delete button, shown only while editing and hovered.
        hover_held: Returns whether the highlight stays as it is while rows move under the cursor.
        highlight: Whether the row shows the hover highlight.
        liftable: Whether a held press lifts the row for a drag.
        deletable: Whether the delete button shows while editing.
        linked: Whether the row is a link to the item's own panel.
        line_height: The height of one line of the editor.

    Signals:
        changed: Emitted when the item's text, done state or due time changes.
        deleteRequested: Emitted with the row when its delete button has been held.
        newItemAfter: Emitted with the row when Enter asks for a new item after it.
        insertBelow: Emitted with the row on Ctrl+Enter.
        tabbed: Emitted with the row and True on Tab, False on Shift+Tab.
        focusPrevious: Emitted with the row when Backspace is pressed in its empty editor.
        editRequested: Emitted when a double click asks to enter edit mode.
        finishEditing: Emitted when Escape asks to leave edit mode.
        dueClicked: Emitted with the row when its due-time button is clicked.
        dragStarted: Emitted with the row and the global pointer position once a press has been
            held long enough.
        dragMoved: Emitted with the global pointer position while the row is dragged.
        dragFinished: Emitted when the dragged row is released.
        holdStarted: Emitted with the row when a press has been held long enough to show the
            build-up, before anything has changed on screen.
        linkClicked: Emitted with the row when it is clicked while it is a link.
    """

    PAD_X = 4  # Room for the highlight left and right of the content.
    PAD_BOTTOM = 1  # Below the text; the top padding centres a one-line row's capitals in the row.
    LEAD_INSET = 3  # From the lead's circle (and a reminder's date box) to the highlight's edges.
    HOLD_MS = 500  # A press held still this long starts a drag (the usual long-press time).
    HINT_MS = 150  # The hold shows from here on, so plain clicks never flicker.
    HINT_LIFT = 0.6  # Lift level the hold builds up to; reaching 1 means the row moves.
    RISE_MS, SETTLE_MS = 220, 260  # Lifting for a drag, and settling back after the drop.
    SHADOW_BLUR, SHADOW_DY = 14, 2  # The shadow's softness and offset; its strength grows as the row rises.
    SHADOW_ALPHA = {False: 0.07, True: 0.17}  # By theme.dark: light glass needs a fainter one.
    DEL_ICON = 15  # The ×'s icon size.
    LINK_ICON = 16  # The panel icon of a link; even, so it sits on whole pixels in the ×'s place.
    RADIUS = CONTROL_RADIUS
    HOVER_STRENGTH = 0.6  # Fraction of theme.hover: softer than a button, whose hover stacks on top.

    changed = Signal()
    deleteRequested = Signal(object)
    newItemAfter = Signal(object)
    insertBelow = Signal(object)
    tabbed = Signal(object, bool)
    focusPrevious = Signal(object)
    editRequested = Signal()
    finishEditing = Signal()
    dueClicked = Signal(object)
    dragStarted = Signal(object, QPoint)
    dragMoved = Signal(QPoint)
    dragFinished = Signal()
    holdStarted = Signal(object)
    linkClicked = Signal(object)

    def __init__(self, item: Item, theme: Theme, soon_minutes: int, parent=None):
        """Builds the row of an item.

        Args:
            item: The item to show.
            theme: The theme to draw in.
            soon_minutes: Lead time, in minutes, at which a reminder counts as "soon".
            parent: The widget it sits in.
        """
        super().__init__(parent)
        self.item = item
        self.theme = theme
        self.soon_minutes = soon_minutes
        self.editing = False

        self._icon_px = self.ICON
        self._due_icon_px = self.DUE_ICON
        self._animate_lead = False
        self._hover = 0.0  # Highlight level, eased.
        self._hover_goal = 0.0
        self._hover_tween: motion.Tween | None = None
        self.hover_held = lambda: False
        self._edit_level = 0.0  # 0..1, eased with edit mode; scales the delete button.
        self._edit_tween: motion.Tween | None = None
        self._lift = 0.0  # Hold build-up (to HINT_LIFT) and drag (1), eased: the lifted look.
        self._lift_tween: motion.Tween | None = None
        self._press: QPoint | None = None  # Global position of a press that may become a drag.
        self._dragging = False
        self._hold = QTimer(self, singleShot=True, interval=self.HOLD_MS)
        self._hold.timeout.connect(self._start_drag)
        self._hint = QTimer(self, singleShot=True, interval=self.HINT_MS)
        self._hint.timeout.connect(self._show_hold)
        self._shadow: _LiftShadow | None = None  # Only while lifted for a drag.
        self._backdrop: QPixmap | None = None  # Frosted view of what lies beneath, while lifted.
        self.highlight = True
        self.liftable = True
        self.deletable = True
        self.linked = False
        self.line_height = 0
        self._click: QPoint | None = None  # Global position of the last left press, to tell clicks.

        row = QHBoxLayout(self)
        row.setSpacing(4)
        self._row_layout = row

        self.lead: QToolButton | None = None
        if item.type in ("todo", "reminder"):
            # A circle placed by set_text_scale; the layout keeps its room.
            self.lead = LeadButton(self)
            self.lead.setCursor(Qt.PointingHandCursor)
            self.lead.clicked.connect(self._toggle_done)
            self._lead_slot = QSpacerItem(0, 0, QSizePolicy.Fixed, QSizePolicy.Fixed)
            row.addItem(self._lead_slot)

        col = QVBoxLayout()
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)
        self.editor = AutoTextEdit(item.text, "", submit_on_enter=item.type != "text", parent=self)
        self.editor.enable_markdown(full=item.type == "text")
        self.editor.set_max_lines(MAX_LINES)
        self.editor.focusLost.connect(lambda: self.set_expanded(False))
        # The row paints the code blocks' boxes behind the editor.
        self.editor.document().contentsChanged.connect(self.update)
        self.editor.document().documentLayout().documentSizeChanged.connect(self.update)
        self.editor.textEdited.connect(self._on_text)
        self.editor.returnPressed.connect(lambda: self.newItemAfter.emit(self))
        self.editor.insertPressed.connect(lambda: self.insertBelow.emit(self))
        self.editor.tabPressed.connect(lambda forward: self.tabbed.emit(self, forward))
        self.editor.backspaceOnEmpty.connect(lambda: self.focusPrevious.emit(self))
        self.editor.editRequested.connect(self.editRequested)
        self.editor.escapePressed.connect(self.finishEditing)
        self.editor.imageClicked.connect(lambda source: ImageView(self.theme, source, self.window()).show_on(self))
        self.editor.imageMenuRequested.connect(
            lambda source, pos: image_menu(self.theme, source, self.window()).popup(pos))
        self.editor.viewport().installEventFilter(self)  # A press on the text may become a drag.
        col.addWidget(self.editor)
        self.link = _LinkLine(self)
        self.link.hide()
        col.addWidget(self.link)

        self.due_btn: DueButton | None = None
        if item.type == "reminder":
            self.due_btn = DueButton(self)
            self.due_btn.setObjectName("dueButton")
            self.due_btn.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
            self.due_btn.setIconSize(QSize(12, 12))
            self.due_btn.setCursor(Qt.PointingHandCursor)
            self.due_btn.setProperty("hoverRadius", FIELD_RADIUS)  # The radius of its box in note_qss.
            self.due_btn.clicked.connect(lambda: self.dueClicked.emit(self))
            col.addWidget(self.due_btn, 0, Qt.AlignLeft)
        # Keeps the text at the top while the row is briefly taller than it: a folding item's text
        # shrinks a frame before its row does, and would otherwise drop to the middle and back.
        col.addStretch(1)
        row.addLayout(col, 1)

        self.del_btn = HoldDeleteButton(theme, self)
        self.del_btn.setFixedSize(22, 22)
        self.del_btn.glyph = self.DEL_ICON
        self.del_btn.setCursor(Qt.PointingHandCursor)
        self.del_btn.setProperty("hoverRadius", 11)
        self.del_btn.setStyleSheet(
            "QToolButton{padding:0;border-radius:11px;} QToolButton:hover{background:transparent;}")
        self.del_btn.held.connect(self._held)
        # The layout keeps the button's room; the button is placed in it by _place_delete.
        self._del_slot = QSpacerItem(self.del_btn.width(), 0, QSizePolicy.Fixed, QSizePolicy.Fixed)
        row.addItem(self._del_slot)
        self._del_dy = 0  # How far the button sits below the slot's top, following the text size.
        self.del_btn.opacity = 0.0  # Fades with the row highlight.
        self._deleted = False
        self.del_btn.setVisible(False)

        self.set_text_scale(1.0)
        self.apply_theme(theme)
        self.set_editing(False)
        self.retranslate()
        motion.HoverFx.attach(self)

    # --- State ---------------------------------------------------------------
    def retranslate(self) -> None:
        """Updates the placeholder, tooltips and due label for the current language."""
        self.editor.setPlaceholderText(tr("item." + self.item.type))
        self.del_btn.setToolTip(tr("item.delete"))
        self.setToolTip(tr("item.show_panel") if self.linked else "")
        self.refresh()

    def apply_theme(self, theme: Theme) -> None:
        """Switches the row to ``theme`` and redraws its icons."""
        self.theme = theme
        self.del_btn.theme = theme
        self.del_btn.update()
        self.editor.set_markdown_colors(css_color(theme.secondary), css_color(theme.secondary), theme.dark)
        self.refresh()

    def set_editing(self, editing: bool) -> None:
        """Enters or leaves edit mode, easing the delete button's visibility and the row's height."""
        self.editing = editing
        start, text_start = self.height(), self.editor.height()
        self.editor.setReadOnly(not editing)  # Edited text shows in full.
        self.editor.unfold_from(text_start)
        self._ease_to_fit(start)
        if not editing:
            self.del_btn.cancel()
        # Eased so that a row already under the cursor fades its delete button in or out.
        if self._edit_tween is not None:
            self._edit_tween.stop()
        start, end = self._edit_level, 1.0 if editing else 0.0

        def step(v: float) -> None:
            self._edit_level = start + (end - start) * v
            self._sync_delete()

        self._edit_tween = motion.Tween(self, motion.HoverFx.IN_MS if editing else motion.HoverFx.OUT_MS, step)
        self._edit_tween.start()

    def set_expanded(self, expanded: bool) -> None:
        """Shows the text in full, or cut off at MAX_LINES again, unfolding it in place."""
        if expanded != self.editor.expanded:
            start = self.editor.height()
            self.editor.set_expanded(expanded)
            self.editor.unfold_from(start)

    def _ease_to_fit(self, start: int) -> None:
        """Eases the row from height start to its natural height, if it is on screen and changes."""
        # Layouts cache their size hints until their next pass; without this the row keeps its
        # old natural height here, skips the ease and then jumps.
        for layout in (self.layout(), *self.layout().findChildren(QLayout)):
            layout.invalidate()
        if self.isVisible() and self.sizeHint().height() != start:
            motion.ease_height(self, start)

    def set_lifted(self, lifted: bool) -> None:
        """Eases the dragged look in or out: a frosted, raised pane and a soft shadow."""
        if lifted and self._shadow is None and self.parentWidget() is not None:
            self._shadow = _LiftShadow(self)
            self._sync_shadow()
        self._ease("_lift", 1.0 if lifted else 0.0, self.RISE_MS if lifted else self.SETTLE_MS)

    def set_linked(self, linked: bool, animate: bool = True) -> None:
        """Shows the row as a link to the item's own panel, or as the item again.

        A link shows the first line of the text and the panel icon; the lead stays, the due time
        and the editor go. The row eases to its new height.
        """
        if linked == self.linked:
            return
        self.linked = linked
        start = self.height()
        if linked:
            self.editor.clearFocus()
        self.editor.setVisible(not linked)
        self.editor.setFocusPolicy(Qt.NoFocus if linked else Qt.StrongFocus)
        if self.due_btn is not None:
            self.due_btn.setVisible(not linked)
        self.link.setVisible(linked)
        self._rest_row_cursor()
        self.retranslate()
        self._sync_delete()
        self.update()
        if animate and self.isVisible():
            motion.ease_height(self, start)

    def _rest_row_cursor(self) -> None:
        """Shows the pointing hand over a link, else the default cursor."""
        if self.linked:
            self.setCursor(Qt.PointingHandCursor)
        else:
            self.unsetCursor()

    def set_backdrop(self, pm: QPixmap | None) -> None:
        """Sets the blurred view of what lies beneath the row, shown while it is lifted."""
        self._backdrop = pm
        self.update()

    def _rise(self) -> float:
        """Returns how far the row has risen: 0 up to the hold's build-up, 1 when lifted."""
        return max(0.0, (self._lift - self.HINT_LIFT) / (1.0 - self.HINT_LIFT))

    def _sync_shadow(self) -> None:
        """Fades the shadow in with the lift beyond the hold's build-up; drops it once gone.

        Its size and offset stay fixed, so the row's text keeps its pixels while the row rises.
        """
        if self._shadow is None:
            return
        level = self._rise()
        if (level <= 0.0 and not self._dragging) or self._deleted:
            self._shadow.deleteLater()
            self._shadow = None
            self._backdrop = None
            return
        self._shadow.set_alpha(self.SHADOW_ALPHA[self.theme.dark] * level)

    def _held(self) -> None:
        """Asks for the item to be deleted once its delete button has been held."""
        self._deleted = True
        self.deleteRequested.emit(self)

    def _sync_delete(self) -> None:
        """Shows the delete button only while editing, at the highlight's opacity.

        It fades out as the row lifts for a drag.
        """
        if self._deleted:  # It fades with the row.
            return
        level = self._visible_level() if self.deletable and not self.linked else 0.0
        self.del_btn.opacity = level
        self.del_btn.setVisible(level > 0.0)
        self.del_btn.update()

    def _place_delete(self) -> None:
        """Puts the delete button in its slot, its centre on the first line's capitals."""
        slot = self._del_slot.geometry()
        self.del_btn.move(slot.x(), max(0, slot.y() + self._del_dy))

    @override
    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._place_delete()
        if self._shadow is not None:
            self._shadow.follow()

    @override
    def moveEvent(self, e):
        super().moveEvent(e)
        if self._shadow is not None:
            self._shadow.follow()

    def _visible_level(self) -> float:
        """Returns how visible the × is: hover, edit, not lifted."""
        return self._hover * self._edit_level * (1.0 - self._lift)

    ICON = 19  # The lead's icon at scale 1.0.
    DUE_ICON = 12
    DUE_CHROME = 19  # Due label: 6 px left padding + Qt's icon/text spacing and margins (measured).
    ICON_FOLLOW = 0.6  # Icons grow with the text, a little less than it.

    def set_text_scale(self, scale: float) -> None:
        """Scales the text by ``scale`` and the icons by a damped factor (``ICON_FOLLOW``).

        The padding puts a one-line row's capitals on the row's middle, and the lead's circle
        fills the row less LEAD_INSET all round, so the icon centres on the first line. Its size
        is nudged to keep an even leftover inside its button so it never sits on a half pixel.
        """
        font = QFont(self.editor.font())
        base = QFont(font)
        base.setPointSizeF(BODY_PT)
        font.setPointSizeF(BODY_PT * scale)
        self.editor.setFont(font)
        k = 1 + (scale - 1) * self.ICON_FOLLOW
        mid = lambda fm: fm.ascent() - fm.capHeight() / 2  # noqa: E731
        # The × centres on the first line's capitals.
        self._del_dy = round(mid(QFontMetricsF(font)) - mid(QFontMetricsF(base)))
        self._place_delete()
        self._icon_px = round(self.ICON * k)
        self._due_icon_px = 2 * math.ceil(round(self.DUE_ICON * k) / 2)  # Up to an even size, to stay legible.
        if self.due_btn is not None:
            due = QFont(self.due_btn.font())
            due.setPointSizeF(DUE_PT * scale)
            self.due_btn.setFont(due)
            self.due_btn.setIconSize(QSize(self._due_icon_px, self._due_icon_px))
        top, height = self._padding(font)
        self.line_height = height - top - self.PAD_BOTTOM
        self.link.updateGeometry()
        left = self.PAD_X if self.lead is None else self.LEAD_INSET
        bottom = self.PAD_BOTTOM if self.due_btn is None else self.LEAD_INSET  # The date's box keeps clear too.
        self._row_layout.setContentsMargins(left, top, self.PAD_X, bottom)
        if self.lead is not None:
            size = height - 2 * self.LEAD_INSET
            if (size - self._icon_px) % 2:  # An odd leftover would put the icon on a half pixel.
                self._icon_px += 1
            self._lead_slot.changeSize(size, 0, QSizePolicy.Fixed, QSizePolicy.Fixed)
            self._row_layout.invalidate()
            self.lead.setGeometry(self.LEAD_INSET, self.LEAD_INSET, size, size)
            self.lead.setIconSize(QSize(self._icon_px, self._icon_px))
            self._round_lead(size / 2)
            self.refresh()

    def _padding(self, font: QFont) -> tuple[int, int]:
        """Returns the top padding that centres a one-line row's capitals, and that row's height."""
        doc = QTextDocument()
        doc.setDefaultFont(font)
        doc.setDocumentMargin(DOC_MARGIN)
        doc.setPlainText("H")
        metrics = QFontMetricsF(font)
        line = math.ceil(max(doc.size().height(), metrics.lineSpacing() + 2 * DOC_MARGIN)) + 2  # As AutoTextEdit.
        caps = DOC_MARGIN + metrics.ascent() - metrics.capHeight() / 2  # The capitals' middle in the editor.
        top = max(self.PAD_BOTTOM, round(line + self.PAD_BOTTOM - 2 * caps))
        return top, top + line + self.PAD_BOTTOM

    def _round_lead(self, radius: float) -> None:
        """Gives the lead button's hover and pressed backgrounds the same corner radius.

        Style sheets take whole pixels only, so the pressed background rounds the radius down.
        """
        self.lead.setProperty("hoverRadius", radius)
        self.lead.setStyleSheet(f"QToolButton{{padding:0;border-radius:{math.floor(radius)}px;}}")

    def focus_editor(self, at_end: bool = True) -> None:
        """Focuses the editor, moving the cursor to the end of the text, or else to its start.

        A link has no editor to focus.
        """
        if self.linked:
            return
        self.editor.setFocus()
        cursor = self.editor.textCursor()
        cursor.movePosition(cursor.MoveOperation.End if at_end else cursor.MoveOperation.Start)
        self.editor.setTextCursor(cursor)

    def refresh(self, now: datetime | None = None) -> None:
        """Updates icons, strike-through and the due label for the current state.

        Args:
            now: The reference time for the reminder state; defaults to the current time.
        """
        theme = self.theme
        item = self.item
        dim = item.done and item.type != "text"
        self.editor.set_struck(dim, self._animate_lead)
        self.link.update()
        if bool(self.editor.property("dim")) != dim:  # Restyled from note_qss, only on change.
            self.editor.setProperty("dim", dim)
            self.editor.style().unpolish(self.editor)
            self.editor.style().polish(self.editor)

        if item.type == "todo":
            # Done todos are grey, like done reminders.
            name, color = ("checkbox_on", theme.tertiary) if item.done else ("checkbox_off", theme.secondary)
            self.lead.show_icon(name, color, self._icon_px, 0.0, self._animate_lead)
            self.lead.setToolTip(tr("item.mark_undone" if item.done else "item.mark_done"))
        elif item.type == "reminder":
            state = reminder_state(item, self.soon_minutes, now)
            name, color = {
                "done": ("checkbox_on", theme.tertiary),
                "none": ("bell", theme.secondary),
                "normal": ("bell", theme.secondary),
                "soon": ("clock", theme.orange),
                "overdue": ("warning", theme.red),
            }[state]
            self.lead.set_solo(state == "overdue")  # The warning darkens under the pointer, in no circle.
            self.lead.show_icon(name, color, self._icon_px, self._lead_dy(name), self._animate_lead)
            self.lead.setToolTip(tr("item.mark_undone" if item.done else "item.mark_done"))
            self._refresh_due(state, now)

    def _lead_dy(self, name: str) -> float:
        """Returns how far to move a lead icon down so its ink centres where the to-do circle's does."""
        _, top, _, bottom = icons.ink_box(name, self._icon_px)
        _, c_top, _, c_bottom = icons.ink_box("checkbox_off", self._icon_px)
        return round(((c_top + c_bottom) - (top + bottom)) / 2 * 2) / 2  # To half pixels.

    def _refresh_due(self, state: str, now: datetime | None) -> None:
        """Updates the due button's label, tooltip, icon, state colour and width."""
        theme, item = self.theme, self.item
        due = item.due_dt
        now = now or datetime.now()
        if due is None:
            label, tip = tr("item.add_time"), ""
        else:
            label = format_due(due, now)
            if state == "soon":
                label += tr("item.due_in", delta=humanize_delta(due - now))
            elif state == "overdue":
                label += tr("item.overdue")
            tip = due.strftime("%Y-%m-%d %H:%M")
        color = {"soon": theme.orange, "overdue": theme.red}.get(state, theme.secondary)
        self.due_btn.setText(label)
        self.due_btn.setToolTip(tip)
        self.due_btn.color, self.due_btn.icon_px = color, self._due_icon_px
        if self.due_btn.property("state") != state:  # Re-polish for the state colour only on change.
            self.due_btn.setProperty("state", state)
            self.due_btn.style().unpolish(self.due_btn)
            self.due_btn.style().polish(self.due_btn)
        # Qt's own size hint leaves 2-3 px extra on the right at larger text sizes; this width
        # centres the icon and date in the hover box (equal gaps on both sides, measured).
        fm = QFontMetricsF(self.due_btn.font())
        self.due_btn.setFixedWidth(self._due_icon_px + math.ceil(fm.horizontalAdvance(label)) + self.DUE_CHROME)

    # --- Events --------------------------------------------------------------
    def _on_text(self, text: str) -> None:
        if text != self.item.text:
            self.item.text = text
            self.changed.emit()

    def _toggle_done(self) -> None:
        self.item.done = not self.item.done
        self._animate_lead = True  # A click plays the tick switch; other changes show at once.
        self.refresh()
        self._animate_lead = False
        self.changed.emit()

    def set_due(self, dt: datetime | None) -> None:
        """Sets or clears the due time, re-arms the notification and emits ``changed``."""
        self.item.due = dt.isoformat(timespec="minutes") if dt else None
        self.item.notified = False
        self.refresh()
        self.changed.emit()

    def _ease(self, attr: str, target: float, duration: int, easing=motion.EASE_OUT) -> None:
        """Eases the level ``attr`` ("_hover" or "_lift") to ``target``."""
        tween = getattr(self, attr + "_tween")
        if tween is not None:
            tween.stop()

        def changed() -> None:
            self._sync_delete()
            self._sync_shadow()
            self.update()

        setattr(self, attr + "_tween", motion.ease_attr(self, attr, target, duration, changed, easing=easing))

    def _hover_to(self, goal: float) -> None:
        """Eases the highlight in (goal 1.0) or out (0.0), unless it is already heading there."""
        if goal != self._hover_goal:
            self._hover_goal = goal
            self._ease("_hover", goal, motion.HoverFx.IN_MS if goal else motion.HoverFx.OUT_MS)

    def sync_hover(self) -> None:
        """Shows the highlight if the cursor is over the row, and hides it otherwise."""
        self._hover_to(1.0 if self.underMouse() else 0.0)

    @override
    def enterEvent(self, e):
        if not self.hover_held():
            self._hover_to(1.0)
        super().enterEvent(e)

    @override
    def leaveEvent(self, e):
        if not self.hover_held():
            self._hover_to(0.0)
        super().leaveEvent(e)

    # --- Hold and drag -------------------------------------------------------
    @property
    def dragging(self) -> bool:
        """Whether the row is being dragged to a new place."""
        return self._dragging

    def _pressed(self, e) -> None:
        """Arms the hold, and its build-up, on a left press (in either mode)."""
        if e.button() == Qt.LeftButton:
            self._click = e.globalPosition().toPoint()
        if e.button() == Qt.LeftButton and self.liftable:
            self._press = e.globalPosition().toPoint()
            self._hold.start()
            self._hint.start()

    def _moved(self, e) -> bool:
        """Drags the row, or cancels a pending hold once the pointer moves; True if consumed."""
        if self._dragging:
            self.dragMoved.emit(e.globalPosition().toPoint())
            return True
        if self._press is not None:
            if (e.globalPosition().toPoint() - self._press).manhattanLength() > QApplication.startDragDistance():
                self._cancel_hold()  # Moving early selects text instead.
        return False

    def _show_hold(self) -> None:
        """Starts the hold's build-up, once the press has lasted HINT_MS."""
        self.holdStarted.emit(self)
        self._ease("_lift", self.HINT_LIFT, self.HOLD_MS - self.HINT_MS, QEasingCurve.InOutQuad)

    def _cancel_hold(self) -> None:
        """Forgets a pending hold and lets its build-up fade back."""
        self._hold.stop()
        self._hint.stop()
        self._press = None
        if self._lift > 0.0 and not self._dragging:
            self._ease("_lift", 0.0, self.SETTLE_MS)

    def _released(self, e) -> bool:
        """Drops a dragged row or forgets a pending hold; True if consumed."""
        if e.button() != Qt.LeftButton:
            return False
        click, self._click = self._click, None
        if not self._dragging:
            self._cancel_hold()
            near = click is not None and ((e.globalPosition().toPoint() - click).manhattanLength()
                                          <= QApplication.startDragDistance())
            if near and self.linked and self.rect().contains(e.position().toPoint()):
                self.linkClicked.emit(self)
            elif near and self.editor.clamped and not self.editing:
                at = self.editor.viewport().mapFromGlobal(e.globalPosition().toPoint())
                if self.editor.link_at(at) is None and self.editor.image_at(at) is None:  # They open instead.
                    self.set_expanded(True)
            return False
        self._press = None
        self._dragging = False
        self._rest_row_cursor()
        self.editor.viewport().setCursor(Qt.IBeamCursor if self.editing else Qt.ArrowCursor)
        self.dragFinished.emit()
        return True

    def _start_drag(self) -> None:
        """Starts the drag once a press has been held still for HOLD_MS."""
        if self._press is None:
            return
        self._dragging = True
        self.del_btn.cancel()
        # Drops any selection the press began; the caret stays where the press was.
        self.editor.setTextCursor(self.editor.cursorForPosition(self.editor.viewport().mapFromGlobal(self._press)))
        self.setCursor(Qt.ClosedHandCursor)
        self.editor.viewport().setCursor(Qt.ClosedHandCursor)
        self.dragStarted.emit(self, QCursor.pos())

    def eventFilter(self, obj, ev):
        """Watches presses on the text, which keeps its own mouse handling unless dragged."""
        kind = ev.type()
        if kind == QEvent.MouseButtonPress:
            self._pressed(ev)
        elif kind == QEvent.MouseMove:
            return self._moved(ev)
        elif kind == QEvent.MouseButtonRelease:
            return self._released(ev)
        return False

    @override
    def mousePressEvent(self, e):
        self._pressed(e)
        super().mousePressEvent(e)

    @override
    def mouseMoveEvent(self, e):
        if not self._moved(e):
            super().mouseMoveEvent(e)

    @override
    def mouseReleaseEvent(self, e):
        if not self._released(e):
            super().mouseReleaseEvent(e)

    def paintEvent(self, _):
        """Paints the hover highlight, or the frosted pane while the row is held or dragged.

        Fenced code gets a shaded box behind it, and images their pictures. A link gets the
        panel icon in the delete button's place.
        """
        code = [] if self.linked else self.editor.code_blocks()
        pictures = [] if self.linked else self.editor.image_boxes()
        if self._hover <= 0.0 and self._lift <= 0.0 and not self.linked and not code and not pictures:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        rect = QRectF(self.rect())
        if self._lift > 0.0:
            path = QPainterPath()
            path.addRoundedRect(rect, self.RADIUS, self.RADIUS)
            rise = self._rise()
            if self._backdrop is not None and rise > 0.0:
                # Frosted glass: rows gliding underneath show only as soft shapes, not as text.
                p.save()
                p.setClipPath(path)
                p.setOpacity(rise)
                p.drawPixmap(rect.toRect(), self._backdrop)
                p.restore()
            tint = QColor(self.theme.lifted_color())
            tint.setAlphaF(LIFTED_ALPHA * self._lift)
            p.fillPath(path, tint)
        # The highlight gives way to the frosted pane as the row lifts.
        strength = self.HOVER_STRENGTH * self._hover * (1.0 - self._lift) * self.highlight
        if strength > 0.0:
            color = css_color(self.theme.hover)
            color.setAlphaF(color.alphaF() * strength)
            p.setBrush(color)
            p.drawRoundedRect(rect, self.RADIUS, self.RADIUS)
        if code:
            fill = css_color(self.theme.code_fill)
            # The box lines up with the text of the other items and keeps as far from both sides.
            left = self.editor.x() + DOC_MARGIN
            box = QRectF(left, self.editor.y(), self.width() - 2 * left, self.editor.height())
            if self.editor.clamped:  # The box fades out with the text.
                fade = QLinearGradient(0, box.bottom() - self.editor.fade_span(), 0, box.bottom())
                fade.setColorAt(0.0, fill)
                fade.setColorAt(1.0, Qt.transparent)
                p.setBrush(fade)
                p.setClipRect(box)
            else:
                p.setBrush(fill)
            for top, bottom in code:
                p.drawRoundedRect(QRectF(box.left(), box.top() + top, box.width(), bottom - top),
                                  FIELD_RADIUS, FIELD_RADIUS)
            p.setClipping(False)
        if pictures:
            self._paint_pictures(p, pictures)
        if self.linked:
            size = self.LINK_ICON
            centre = QRectF(self.del_btn.geometry()).center()
            p.drawPixmap(QPointF(centre.x() - size / 2, centre.y() - size / 2),
                         icons.pixmap("panel_open", self.theme.secondary, size))

    def _paint_pictures(self, p: QPainter, pictures: list[tuple[str, QRectF]]) -> None:
        """Paints the pictures of the item's images, cut off and faded out with the text."""
        dpr = self.devicePixelRatioF()
        shown = QRectF(0, self.editor.y(), self.width(), self.editor.height())  # Cut off with the text.
        layer = None
        if self.editor.clamped:  # Painted on a layer first, which then fades out like the text.
            layer = QImage((QSizeF(self.size()) * dpr).toSize(), QImage.Format_ARGB32_Premultiplied)
            layer.setDevicePixelRatio(dpr)
            layer.fill(Qt.transparent)
            target = QPainter(layer)
            target.setRenderHint(QPainter.Antialiasing)
        else:
            target = p
            target.save()
        target.setClipRect(shown)
        for source, box in pictures:
            box = box.translated(QPointF(self.editor.pos()))
            # On whole device pixels, so the scaled picture is drawn 1:1 and stays sharp.
            left, top = round(box.left() * dpr), round(box.top() * dpr)
            right, bottom = round(box.right() * dpr), round(box.bottom() * dpr)
            pixmap = images.pixmap(source, right - left, bottom - top)
            if pixmap is None or right <= left or bottom <= top:
                continue
            pixmap.setDevicePixelRatio(dpr)
            snapped = QRectF(left / dpr, top / dpr, (right - left) / dpr, (bottom - top) / dpr)
            path = QPainterPath()
            path.addRoundedRect(snapped, FIELD_RADIUS, FIELD_RADIUS)
            target.save()
            target.setClipPath(path, Qt.IntersectClip)
            target.drawPixmap(snapped.topLeft(), pixmap)
            target.restore()
        if layer is None:
            target.restore()
            return
        fade = QLinearGradient(0, shown.bottom() - self.editor.fade_span(), 0, shown.bottom())
        fade.setColorAt(0.0, Qt.black)
        fade.setColorAt(1.0, Qt.transparent)
        target.setClipping(False)
        target.setCompositionMode(QPainter.CompositionMode_DestinationIn)
        target.fillRect(QRectF(0, 0, self.width(), self.height()), fade)
        target.end()
        p.drawImage(QPointF(0, 0), layer)
