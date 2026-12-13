"""The find bar at the bottom of a note, and the matches in all notes rising above it."""
from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QEvent, QPoint, QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QLineEdit, QScrollArea, QToolButton, QWidget

from . import icons, motion
from .compat import override
from .controls import OverlayScrollBar, bar_button
from .i18n import tr
from .theme import BAR_BOTTOM, BAR_CONTROL, BAR_INSET, Theme, css_color


def _lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


class ScopeButton(QToolButton):
    """The scope switch: one note card, or a stack of cards for all notes.

    Switching to all notes duplicates the card: the front card shrinks down and to the right while
    a copy stays behind it at the top left; switching back plays it in reverse. The cards are
    drawn on the icons' 24-unit grid, matching the "note" icon at level 0 and "notes" at level 1.

    Attributes:
        color: The cards' colour (CSS).
    """

    STROKE = 1.8  # As the SVG icons' lines.
    # (x, y, width, height, radius) of the front card, and its lines, for one note and for all.
    ONE = (4.0, 3.5, 16.0, 17.0, 3.5)
    ALL = (7.0, 6.5, 13.0, 14.0, 3.0)
    ONE_LINES = ((8.0, 9.0, 16.0), (8.0, 13.0, 16.0), (8.0, 17.0, 13.0))  # (x1, y, x2)
    ALL_LINES = ((10.5, 11.5, 16.5), (10.5, 15.5, 14.5), (10.5, 15.5, 10.5))  # The third shrinks away.
    BACK_END = 15.5  # Where the back card's two visible edges end, for all notes.
    BACK_RADIUS = 2.5
    BACK_FADE = 0.6  # Share of the switch over which the back card fades in.

    def __init__(self, parent: QWidget):
        """Builds the button, set to this note.

        Args:
            parent: The widget it sits in.
        """
        super().__init__(parent)
        self.color = "#000"
        self._level = 0.0
        self._tween: motion.Tween | None = None

    def set_all_notes(self, all_notes: bool, animate: bool = True) -> None:
        """Shows one card or the stack, eased when animate is set and the button is on screen."""
        target = 1.0 if all_notes else 0.0
        if self._tween is not None:
            self._tween.stop()
        if not animate or not self.isVisible():
            self._level = target
            self.update()
            return
        start = self._level
        curve = QEasingCurve(QEasingCurve.InOutCubic)

        def step(v: float) -> None:
            self._level = start + (target - start) * curve.valueForProgress(v)
            self.update()

        self._tween = motion.Tween(self, motion.MODE_MS, step, easing=QEasingCurve.Linear)
        self._tween.start()

    @override
    def paintEvent(self, e):
        super().paintEvent(e)
        t = self._level
        size = icons.ICON_SIZE.width()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.translate((self.width() - size) / 2, (self.height() - size) / 2)
        p.scale(size / 24, size / 24)
        pen = QPen(css_color(self.color), self.STROKE)
        pen.setCapStyle(Qt.RoundCap)
        pen.setJoinStyle(Qt.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        x, y, w, h, r = (_lerp(a, b, t) for a, b in zip(self.ONE, self.ALL))
        p.drawRoundedRect(QRectF(x, y, w, h), r, r)
        color = css_color(self.color)
        for i, ((ax1, ay, ax2), (bx1, by, bx2)) in enumerate(zip(self.ONE_LINES, self.ALL_LINES)):
            x1, line_y, x2 = _lerp(ax1, bx1, t), _lerp(ay, by, t), _lerp(ax2, bx2, t)
            if x2 - x1 > 0.05:
                faded = QColor(color)
                if i == 2:  # Fades as it merges into the second line.
                    faded.setAlphaF(color.alphaF() * (1.0 - t) ** 2)
                pen.setColor(faded)
                p.setPen(pen)
                p.drawLine(QPointF(x1, line_y), QPointF(x2, line_y))
        if t > 0.0:  # The card behind: its left and top edges, emerging as the front card moves away.
            bx, by, br = self.ONE[0], self.ONE[1], _lerp(self.ONE[4], self.BACK_RADIUS, t)
            bottom = _lerp(self.ONE[1] + self.ONE[3] - self.ONE[4], self.BACK_END, t)
            right = _lerp(self.ONE[0] + self.ONE[2] - self.ONE[4], self.BACK_END, t)
            back = QPainterPath(QPointF(bx, bottom))
            back.lineTo(bx, by + br)
            back.arcTo(QRectF(bx, by, 2 * br, 2 * br), 180, -90)
            back.lineTo(right, by)
            faded = QColor(color)
            faded.setAlphaF(color.alphaF() * min(1.0, t / self.BACK_FADE) ** 2)  # Gentle over the front card's edges.
            pen.setColor(faded)
            p.setPen(pen)
            p.drawPath(back)


class SearchBar(QWidget):
    """A find field with the match count inside it, Previous and Next, the scope switch and Close.

    Enter and Shift+Enter (or Down and Up) step through the matches; Esc closes.

    Attributes:
        field: The text field.
        count: The match count, right-aligned at the field's right end.
        all_notes: Whether the search covers all notes rather than this one.

    Signals:
        queryChanged: Emitted with the text when it changes.
        stepped: Emitted with +1 or -1 to go to the next or previous match.
        scopeChanged: Emitted with all_notes when the scope switch is clicked.
        closed: Emitted when Close or Esc is pressed.
    """

    queryChanged = Signal(str)
    stepped = Signal(int)
    scopeChanged = Signal(bool)
    closed = Signal()

    COUNT_GAP = 6  # Between the typed text and the count, and right of the count.

    def __init__(self, parent: QWidget):
        """Builds the bar, empty.

        Args:
            parent: The widget it sits in.
        """
        super().__init__(parent)
        self.all_notes = False
        lay = QHBoxLayout(self)
        lay.setContentsMargins(BAR_INSET, BAR_INSET, BAR_INSET, BAR_BOTTOM)
        lay.setSpacing(2)
        self.glass = QLabel(self)  # The magnifier, where the toolbar's first icon button is.
        self.glass.setFixedSize(BAR_CONTROL, BAR_CONTROL)
        self.glass.setAlignment(Qt.AlignCenter)
        self.glass.installEventFilter(self)
        self.field = QLineEdit(self)
        self.field.setObjectName("search")
        self.field.setFixedHeight(BAR_CONTROL)
        self.field.textChanged.connect(self.queryChanged)
        self.field.installEventFilter(self)
        self.count = QLabel(self.field)
        self.count.setObjectName("placeholder")
        self.count.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.count.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.btn_prev = bar_button(QToolButton(self), lambda: self.stepped.emit(-1))
        self.btn_next = bar_button(QToolButton(self), lambda: self.stepped.emit(1))
        self.btn_scope = bar_button(ScopeButton(self), self._toggle_scope)
        self.btn_close = bar_button(QToolButton(self), self.closed.emit)
        lay.addWidget(self.glass)
        lay.addWidget(self.field, 1)
        for button in (self.btn_prev, self.btn_next, self.btn_scope, self.btn_close):
            lay.addWidget(button)

    def apply_theme(self, theme: Theme) -> None:
        """Draws the icons in theme's colours."""
        color = theme.secondary
        self.glass.setPixmap(icons.pixmap("search", color, icons.ICON_SIZE.width()))
        for button, name in ((self.btn_prev, "chevron_up"), (self.btn_next, "chevron_down"),
                             (self.btn_close, "xmark")):
            button.setIcon(icons.icon(name, color))
        self.btn_scope.color = color
        self.btn_scope.update()

    def retranslate(self) -> None:
        """Applies all texts again in the current language."""
        self.field.setPlaceholderText(tr("search.placeholder"))
        self.btn_prev.setToolTip(tr("search.previous"))
        self.btn_next.setToolTip(tr("search.next"))
        self.btn_close.setToolTip(tr("search.close"))
        self.btn_scope.setToolTip(tr("search.all_notes" if self.all_notes else "search.this_note"))

    def set_scope(self, all_notes: bool, animate: bool = False) -> None:
        """Shows the search as covering all notes or this one."""
        self.all_notes = all_notes
        self.btn_scope.set_all_notes(all_notes, animate)
        self.retranslate()

    def _toggle_scope(self) -> None:
        self.set_scope(not self.all_notes, animate=True)
        self.scopeChanged.emit(self.all_notes)

    def set_count(self, current: int, total: int) -> None:
        """Shows "current/total" (current counted from 0), "0" without matches, nothing without text.

        The count keeps the width of the widest count for this total, so stepping moves nothing.
        """
        if not self.field.text():
            text, widest = "", ""
        elif not total:
            text = widest = "0"
        else:
            text, widest = f"{current + 1}/{total}", f"{total}/{total}"
        self.count.setText(text)
        width = round(self.count.fontMetrics().horizontalAdvance(widest)) + 2 if widest else 0
        self.count.resize(width, self.field.height())
        self.field.setTextMargins(0, 0, width + 2 * self.COUNT_GAP if width else 0, 0)
        self._place_count()

    def _place_count(self) -> None:
        self.count.resize(self.count.width(), self.field.height())
        self.count.move(self.field.width() - self.count.width() - self.COUNT_GAP, 0)

    def eventFilter(self, obj, ev):
        """Steps with Enter, Shift+Enter, Down and Up, closes with Esc, and keeps the count in place."""
        if obj is self.glass and ev.type() == QEvent.MouseButtonPress:
            self.field.setFocus()
        elif obj is self.field:
            if ev.type() == QEvent.Resize:
                self._place_count()
            elif ev.type() == QEvent.KeyPress:
                key = ev.key()
                if key in (Qt.Key_Return, Qt.Key_Enter):
                    self.stepped.emit(-1 if ev.modifiers() & Qt.ShiftModifier else 1)
                    return True
                if key in (Qt.Key_Down, Qt.Key_Up):
                    self.stepped.emit(1 if key == Qt.Key_Down else -1)
                    return True
                if key == Qt.Key_Escape:
                    self.closed.emit()
                    return True
        return super().eventFilter(obj, ev)


class _ResultRows(QWidget):
    """The rows of the results area: each note's name, then its matches.

    Attributes:
        theme: The colours.
        entries: The rows: ("note", name) for a note's name, ("match", index, (before, match, after))
            for a match.
        current: Index of the current match.
        active: Whether the pointer picks rows; off while the area eases shut.

    Signals:
        hovered: Emitted with a match's index when the pointer moves onto it.
        chosen: Emitted with a match's index when it is clicked.
    """

    hovered = Signal(int)
    chosen = Signal(int)

    PAD_X, PAD_Y = 12, 5  # Text padding in a match's row.
    NOTE_PAD_Y = 4  # Padding above and below a note's name.

    def __init__(self, theme: Theme, parent: QWidget):
        super().__init__(parent)
        self.theme = theme
        self.entries: list[tuple] = []
        self.current = 0
        self.active = True
        self.setMouseTracking(True)
        self.setCursor(Qt.PointingHandCursor)

    def fonts(self) -> tuple[QFont, QFont, QFont]:
        """Returns the fonts of a note's name, a match's text and the matched text."""
        name = QFont(self.font())
        name.setPointSizeF(self.font().pointSizeF() * 0.85)
        bold = QFont(self.font())
        bold.setWeight(QFont.DemiBold)
        return name, self.font(), bold

    def heights(self) -> tuple[int, int]:
        """Returns the heights of a note's name row and of a match's row."""
        name, text, _ = self.fonts()
        return (round(QFontMetricsF(name).height()) + 2 * self.NOTE_PAD_Y,
                round(QFontMetricsF(text).height()) + 2 * self.PAD_Y)

    def layout_rows(self) -> list[tuple[int, int]]:
        """Returns the (top, height) of every entry."""
        note_h, match_h = self.heights()
        rows, top = [], 0
        for entry in self.entries:
            height = note_h if entry[0] == "note" else match_h
            rows.append((top, height))
            top += height
        return rows

    def content_height(self) -> int:
        """Returns the height of all rows."""
        rows = self.layout_rows()
        return rows[-1][0] + rows[-1][1] if rows else 0

    def span_of(self, index: int) -> tuple[int, int] | None:
        """Returns the (top, height) of match index, with its note's name when that is right above it."""
        rows = self.layout_rows()
        for i, entry in enumerate(self.entries):
            if entry[0] == "match" and entry[1] == index:
                top, height = rows[i]
                if i > 0 and self.entries[i - 1][0] == "note":
                    return rows[i - 1][0], top + height - rows[i - 1][0]
                return top, height
        return None

    def _match_at(self, y: float) -> int | None:
        if not self.active:
            return None
        for entry, (top, height) in zip(self.entries, self.layout_rows()):
            if entry[0] == "match" and top <= y < top + height:
                return entry[1]
        return None

    def mouseMoveEvent(self, e):
        index = self._match_at(e.position().y())
        if index is not None and index != self.current:
            self.current = index
            self.update()
            self.hovered.emit(index)

    def mouseReleaseEvent(self, e):
        index = self._match_at(e.position().y())
        if e.button() == Qt.LeftButton and index is not None:
            self.chosen.emit(index)

    def paintEvent(self, e):
        name_font, text_font, bold_font = self.fonts()
        width = self.width() - 2 * self.PAD_X
        visible = e.rect()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        for entry, (top, height) in zip(self.entries, self.layout_rows()):
            if top + height < visible.top() or top > visible.bottom():
                continue
            if entry[0] == "note":
                p.fillRect(QRectF(0, top, self.width(), height), css_color(self.theme.well_header))
                metrics = QFontMetricsF(name_font)
                p.setFont(name_font)
                p.setPen(css_color(self.theme.secondary))
                p.drawText(QRectF(self.PAD_X, top, width, height), Qt.AlignLeft | Qt.AlignVCenter,
                           metrics.elidedText(entry[1], Qt.ElideRight, width))
                continue
            _, index, (before, found, after) = entry
            if index == self.current:
                p.fillRect(QRectF(0, top, self.width(), height), css_color(self.theme.well_hover))
            x = float(self.PAD_X)
            p.setPen(css_color(self.theme.text))
            for part, font in ((before, text_font), (found, bold_font), (after, text_font)):
                metrics = QFontMetricsF(font)
                room = self.PAD_X + width - x
                if room <= 0:
                    break
                part = metrics.elidedText(part, Qt.ElideRight, room)
                p.setFont(font)
                p.drawText(QRectF(x, top, room, height), Qt.AlignLeft | Qt.AlignVCenter, part)
                x += metrics.horizontalAdvance(part)


class _Shadow(QWidget):
    """The shadow the results area casts upward over the note's content; lets the pointer through."""

    def __init__(self, area: SearchResults):
        super().__init__(area.parentWidget())
        self.area = area
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.hide()

    def place(self) -> None:
        """Lays the shadow along the area's top edge, above the content, while the area shows."""
        area = self.area
        if not area.isVisible():
            self.hide()
            return
        if self.parentWidget() is not area.parentWidget():  # Moves with the area into the note's body.
            self.setParent(area.parentWidget())
        top = area.mapTo(self.parentWidget(), QPoint(0, 0))
        self.setGeometry(top.x(), top.y() - area.SHADOW, area.width(), area.SHADOW)
        self.raise_()
        self.show()

    def paintEvent(self, _):
        color = css_color(self.area.theme.well_shadow)
        grad = QLinearGradient(0, self.height(), 0, 0)
        for i in range(5):  # Quadratic falloff leaves no visible line where the shadow ends.
            stop = i / 4
            shade = QColor(color)
            shade.setAlphaF(color.alphaF() * (1 - stop) ** 2)
            grad.setColorAt(stop, shade)
        QPainter(self).fillRect(self.rect(), grad)


class SearchResults(QScrollArea):
    """The matches in all notes, in an area that rises from the separator above the find bar.

    Matches are grouped under their note's name, on a deeper shade. The current match is highlighted
    edge to edge and follows the pointer at once, as in the menus. The area scrolls, bounces and shows its
    scroll indicator as a note's items do; stepping to a match out of view glides it in. The area
    eases its height as it opens, closes and changes its rows.

    Attributes:
        rows: The rows widget.
        indicator: The scroll indicator, which also scrolls and bounces the rows.
        max_height: The tallest the area grows, in px.

    Signals:
        hovered: Emitted with a match's index when the pointer moves onto it.
        chosen: Emitted with a match's index when it is clicked.
    """

    hovered = Signal(int)
    chosen = Signal(int)

    SHADOW = 8  # Height of the shadow cast over the content above.

    def __init__(self, theme: Theme, parent: QWidget):
        """Builds the area, closed.

        Args:
            theme: The theme to draw in.
            parent: The widget it sits in.
        """
        super().__init__(parent)
        self.setFrameShape(QFrame.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setWidgetResizable(True)
        self.viewport().setAutoFillBackground(False)
        self.rows = _ResultRows(theme, self)
        self.rows.hovered.connect(self.hovered)
        self.rows.chosen.connect(self.chosen)
        self.setWidget(self.rows)
        self.indicator = OverlayScrollBar(self, theme)
        self.shadow = _Shadow(self)
        self.max_height = 160
        self._height = 0.0
        self._open = False
        self._height_tween: motion.Tween | None = None
        self.setFixedHeight(0)
        self.hide()

    @property
    def theme(self) -> Theme:
        """The theme the rows, scroll bar and shadow are drawn in."""
        return self.rows.theme

    @theme.setter
    def theme(self, theme: Theme) -> None:
        self.rows.theme = self.indicator.theme = theme
        self.viewport().update()
        self.shadow.update()

    @property
    def entries(self) -> list[tuple]:
        """The rows shown, as set by set_entries()."""
        return self.rows.entries

    @property
    def current(self) -> int:
        """The index of the current match."""
        return self.rows.current

    def setFont(self, font: QFont) -> None:
        """Sets the rows' font."""
        self.rows.setFont(font)

    def set_entries(self, entries: list[tuple], current: int) -> None:
        """Shows entries (see _ResultRows) with match current highlighted, and opens."""
        self.rows.entries = entries
        self.rows.current = current
        self.rows.active = True
        self.rows.setMinimumHeight(self.rows.content_height())
        self.rows.resize(self.viewport().width(), self.rows.content_height())  # The scroll range follows now.
        self.rows.update()
        self._open = True
        self._ease_height()
        span = self.rows.span_of(current)
        if span is not None:  # In view at once, at the height the area opens to.
            top, height = span
            value = self.verticalScrollBar().value()
            view = self._target_height()
            if top < value or top + height > value + view:
                value = top + height - view if top + height > value + view else top
            self.verticalScrollBar().setValue(max(0, value))

    def close_area(self) -> None:
        """Eases the area shut; the pointer no longer picks rows."""
        if self._open:
            self._open = False
            self.rows.active = False
            self._ease_height()

    def is_open(self) -> bool:
        """Returns whether the area is open or opening."""
        return self._open

    def set_current(self, index: int) -> None:
        """Highlights match index and glides it into view."""
        self.rows.current = index
        self.rows.update()
        span = self.rows.span_of(index)
        if span is not None:
            self.indicator.ensure_span(*span)

    def _target_height(self) -> int:
        return min(self.max_height, self.rows.content_height()) if self._open else 0

    def _ease_height(self) -> None:
        """Eases the area's height to its rows' (up to max_height), or to 0 when closed."""
        target = self._target_height()
        if self._height_tween is not None:
            self._height_tween.stop()
        if target > 0:
            self.show()
        start = self._height
        if not self.window().isVisible():
            self._set_height(target)
            return
        opening = target > start
        duration = motion.POP_IN_MS + 60 if opening else motion.POP_OUT_MS + 40
        easing = QEasingCurve.OutCubic if opening else QEasingCurve.InOutCubic
        self._height_tween = motion.ease(self, start, target, duration, self._set_height, easing=easing)

    def _set_height(self, height: float) -> None:
        self._height = height
        self.setFixedHeight(round(height))
        self.setVisible(round(height) > 0)
        self.shadow.place()

    @override
    def moveEvent(self, e):
        super().moveEvent(e)
        self.shadow.place()

    @override
    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.shadow.place()

    @override
    def hideEvent(self, e):
        super().hideEvent(e)
        self.shadow.hide()

    def paintEvent(self, _):
        """Shades the area, also where the rows bounce away."""
        QPainter(self.viewport()).fillRect(self.viewport().rect(), css_color(self.theme.well))

    @override
    def sizeHint(self) -> QSize:
        return QSize(200, round(self._height))
