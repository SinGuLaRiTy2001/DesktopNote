"""The find bar at the bottom of a note, and the list of matches in all notes above it."""
from __future__ import annotations

from PySide6.QtCore import QEvent, QPoint, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QFont, QFontMetricsF, QPainter
from PySide6.QtWidgets import QHBoxLayout, QLabel, QLineEdit, QToolButton, QWidget

from . import icons
from .i18n import tr
from .popups import GlassPopup
from .theme import Theme, css_color


class SearchBar(QWidget):
    """A find field with the match count inside it, Previous and Next, the scope switch and Close.

    Enter and Shift+Enter (or Down and Up) step through the matches; Esc closes.

    Attributes:
        field: The text field.
        count: The match count, shown at the field's right end.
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

    COUNT_GAP = 6  # Between the typed text and the count.

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.all_notes = False
        lay = QHBoxLayout(self)
        lay.setContentsMargins(2, 4, 2, 2)  # As the toolbar's.
        lay.setSpacing(2)
        self.field = QLineEdit(self)
        self.field.setObjectName("search")
        self.field.textChanged.connect(self.queryChanged)
        self.field.installEventFilter(self)
        self.count = QLabel(self.field)
        self.count.setObjectName("placeholder")
        self.count.setAttribute(Qt.WA_TransparentForMouseEvents)
        self._icon = self.field.addAction(icons.icon("search", "#000"), QLineEdit.LeadingPosition)
        self.btn_prev = self._button(lambda: self.stepped.emit(-1))
        self.btn_next = self._button(lambda: self.stepped.emit(1))
        self.btn_scope = self._button(self._toggle_scope)
        self.btn_close = self._button(self.closed.emit)
        lay.addWidget(self.field, 1)
        for button in (self.btn_prev, self.btn_next, self.btn_scope, self.btn_close):
            lay.addWidget(button)

    def _button(self, slot) -> QToolButton:
        """Returns an icon button like the toolbar's that calls slot when clicked."""
        button = QToolButton(self)
        button.setIconSize(icons.ICON_SIZE)
        button.setFixedSize(30, 30)
        button.setCursor(Qt.PointingHandCursor)
        button.clicked.connect(slot)
        return button

    def apply_theme(self, theme: Theme) -> None:
        """Draws the icons in theme's colours."""
        self._theme = theme
        color = theme.secondary
        self._icon.setIcon(icons.icon("search", color))
        for button, name in ((self.btn_prev, "chevron_up"), (self.btn_next, "chevron_down"),
                             (self.btn_close, "xmark")):
            button.setIcon(icons.icon(name, color))
        self.btn_scope.setIcon(icons.icon("notes" if self.all_notes else "note", color))

    def retranslate(self) -> None:
        """Applies all texts again in the current language."""
        self.field.setPlaceholderText(tr("search.placeholder"))
        self.btn_prev.setToolTip(tr("search.previous"))
        self.btn_next.setToolTip(tr("search.next"))
        self.btn_close.setToolTip(tr("search.close"))
        self.btn_scope.setToolTip(tr("search.all_notes" if self.all_notes else "search.this_note"))

    def set_scope(self, all_notes: bool) -> None:
        """Shows the search as covering all notes or this one."""
        self.all_notes = all_notes
        if hasattr(self, "_theme"):
            self.apply_theme(self._theme)
        self.retranslate()

    def _toggle_scope(self) -> None:
        self.set_scope(not self.all_notes)
        self.scopeChanged.emit(self.all_notes)

    def set_count(self, current: int, total: int) -> None:
        """Shows "current/total" (current counted from 0), "0" without matches, nothing without text."""
        if not self.field.text():
            text = ""
        elif not total:
            text = "0"
        else:
            text = f"{current + 1}/{total}"
        self.count.setText(text)
        self.count.adjustSize()
        width = self.count.width() + self.COUNT_GAP if text else 0
        self.field.setTextMargins(0, 0, width, 0)
        self._place_count()
        for button in (self.btn_prev, self.btn_next):
            button.setEnabled(total > 1)

    def _place_count(self) -> None:
        field = self.field
        self.count.move(field.width() - self.count.width() - self.COUNT_GAP,
                        (field.height() - self.count.height()) // 2)

    def eventFilter(self, obj, ev):
        """Steps with Enter, Shift+Enter, Down and Up, closes with Esc, and keeps the count in place."""
        if obj is self.field:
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


class _ResultList(QWidget):
    """The rows of SearchResults: each the note's name over the text around the match.

    The current row is highlighted edge to edge in grey and follows the pointer at once, as in
    the menus.

    Signals:
        hovered: Emitted with a row's index when the pointer moves onto it.
        chosen: Emitted with a row's index when it is clicked.
    """

    hovered = Signal(int)
    chosen = Signal(int)

    PAD_X, PAD_Y, LINE_GAP = 14, 6, 1
    MAX_ROWS = 5

    def __init__(self, theme: Theme, parent: QWidget):
        super().__init__(parent)
        self.theme = theme
        self.rows: list[tuple[str, tuple[str, str, str]]] = []
        self.current = 0
        self.first = 0  # The first row shown.
        self.setMouseTracking(True)
        self.setCursor(Qt.PointingHandCursor)

    def _fonts(self) -> tuple[QFont, QFont, QFont]:
        """Returns the fonts of the note's name, the text and the matched text."""
        name = QFont(self.font())
        name.setPointSizeF(self.font().pointSizeF() * 0.85)
        bold = QFont(self.font())
        bold.setWeight(QFont.DemiBold)
        return name, self.font(), bold

    def row_height(self) -> int:
        name, text, _ = self._fonts()
        return round(QFontMetricsF(name).height() + self.LINE_GAP + QFontMetricsF(text).height() + 2 * self.PAD_Y)

    def sizeHint(self) -> QSize:
        return QSize(200, self.row_height() * max(1, min(self.MAX_ROWS, len(self.rows))))

    def set_rows(self, rows: list[tuple[str, tuple[str, str, str]]], current: int) -> None:
        """Shows rows of (note name, (before, match, after)) with row current highlighted."""
        self.rows = rows
        self.set_current(current)
        self.updateGeometry()

    def set_current(self, index: int) -> None:
        """Highlights row index, scrolling it into the shown rows."""
        self.current = index
        shown = min(self.MAX_ROWS, len(self.rows))
        if index < self.first:
            self.first = index
        elif index >= self.first + shown:
            self.first = index - shown + 1
        self.first = max(0, min(self.first, len(self.rows) - shown))
        self.update()

    def _index_at(self, pos: QPoint) -> int | None:
        index = self.first + pos.y() // self.row_height()
        return index if 0 <= index < len(self.rows) else None

    def mouseMoveEvent(self, e):
        index = self._index_at(e.position().toPoint())
        if index is not None and index != self.current:
            self.set_current(index)
            self.hovered.emit(index)

    def mouseReleaseEvent(self, e):
        index = self._index_at(e.position().toPoint())
        if e.button() == Qt.LeftButton and index is not None:
            self.chosen.emit(index)

    def wheelEvent(self, e):
        shown = min(self.MAX_ROWS, len(self.rows))
        self.first = max(0, min(self.first - (1 if e.angleDelta().y() > 0 else -1), len(self.rows) - shown))
        self.update()

    def paintEvent(self, _):
        name_font, text_font, bold_font = self._fonts()
        name_h = QFontMetricsF(name_font).height()
        row_h = self.row_height()
        width = self.width() - 2 * self.PAD_X
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        for slot, index in enumerate(range(self.first, min(len(self.rows), self.first + self.MAX_ROWS))):
            name, (before, found, after) = self.rows[index]
            top = slot * row_h
            if index == self.current:
                p.fillRect(QRectF(0, top, self.width(), row_h), css_color(self.theme.menu_hover))
            p.setFont(name_font)
            p.setPen(css_color(self.theme.secondary))
            name = QFontMetricsF(name_font).elidedText(name, Qt.ElideRight, width)
            p.drawText(QRectF(self.PAD_X, top + self.PAD_Y, width, name_h), Qt.AlignLeft | Qt.AlignVCenter, name)
            x, y = float(self.PAD_X), top + self.PAD_Y + name_h + self.LINE_GAP
            p.setPen(css_color(self.theme.text))
            for part, font in ((before, text_font), (found, bold_font), (after, text_font)):
                metrics = QFontMetricsF(font)
                room = self.PAD_X + width - x
                if room <= 0:
                    break
                part = metrics.elidedText(part, Qt.ElideRight, room)
                p.setFont(font)
                p.drawText(QRectF(x, y, room, metrics.height()), Qt.AlignLeft | Qt.AlignVCenter, part)
                x += metrics.horizontalAdvance(part)


class SearchResults(GlassPopup):
    """The matches in all notes, in a glass list above a note's find bar.

    It never takes the focus.

    Attributes:
        list: The rows.
    """

    def __init__(self, theme: Theme, parent: QWidget):
        super().__init__(theme, parent, Qt.Tool | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_DeleteOnClose, False)
        lay = QHBoxLayout(self.panel)
        lay.setContentsMargins(0, 6, 0, 6)  # Rows reach the panel's sides, as in the menus.
        self.list = _ResultList(theme, self.panel)
        lay.addWidget(self.list)

    def show_above(self, anchor: QWidget, gap: int = 4) -> None:
        """Shows the list as wide as anchor, its bottom gap pixels above anchor's top."""
        self.setFixedWidth(anchor.width())
        self.adjustSize()
        top_left = anchor.mapToGlobal(QPoint(0, 0))
        self.move(top_left.x(), top_left.y() - self.height() - gap)
        if not self.isVisible():
            self.show()
