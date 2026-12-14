"""A single floating glass note window."""
from __future__ import annotations

import html
import math
from ctypes import wintypes
from datetime import datetime
from typing import TYPE_CHECKING

from PySide6.QtCore import QEasingCurve, QEvent, QPoint, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QCursor,
    QFont,
    QKeySequence,
    QLinearGradient,
    QPainter,
    QPen,
    QPixmap,
    QRegion,
    QShortcut,
    QTextCursor,
)
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QScrollArea,
    QStackedWidget,
    QTextEdit,
    QToolButton,
    QVBoxLayout,
    QWidget,
    QWidgetAction,
)

from . import icons, motion, win_effects
from .compat import override
from .controls import Grabber, OverlayScrollBar, TagPicker, bar_button
from .dates import default_due
from .docking import EdgeDock
from .glass import GlassWindow
from .history import History, State
from .i18n import tr
from .items import FADE_LINES, ItemRow, TitleEdit
from .menus import glass_menu
from .models import Item, Note, now_iso
from .popups import ColorPopup, DateTimePopup
from .reorder import RowReorder
from .search import TITLE, Match, search_note, search_notes, snippet
from .search_ui import SearchBar, SearchResults
from .selection import SpanSelection
from .snapping import SnapMove
from .theme import (
    BAR_BOTTOM,
    BAR_CONTROL,
    BAR_INSET,
    BAR_RADIUS,
    BODY_PT,
    WINDOW_BORDER,
    WINDOW_RADIUS,
    Theme,
    css_color,
    glow_color,
    note_qss,
    tag_color,
)

if TYPE_CHECKING:
    from .item_panel import ItemPanel

EDGE = 7  # Width in px of the resize-sensitive border.
CORNER = 16  # Larger grab zone at the corners.
MIN_SIZE = QSize(200, 150)  # Wider where the delete confirmation needs it.
GLOW_HEIGHT = 44  # The tag colour fades out before the first row, so text contrast holds.
GLOW_MS = 260  # Cross-fade when the tag changes.
FLASH_MS = 900  # Pulse when a note is picked from the tray list.
TEAR_OUT = 24  # Px beyond the note's edge at which a dragged item leaves for a panel of its own.


class _HeaderGlass(QWidget):
    """Frosted glass behind a note's top bar and title: rows scrolled up out of view show through it, blurred.

    It covers the area above the scroll area. While the note is scrolled, the rows just above the
    view are drawn here, blurred.
    """

    BLUR = 14  # Blur radius in px.
    OPACITY = 0.4  # How strongly the blurred rows show.

    def __init__(self, note: NoteWindow):
        super().__init__(note.body)
        self.note = note
        self.setAttribute(Qt.WA_TransparentForMouseEvents)

    def place(self) -> None:
        """Covers the body from its top to the scroll area, behind the top bar and the title."""
        self.setGeometry(0, 0, self.note.body.width(), self.note.scroll.y())
        self.lower()
        self.update()

    def paintEvent(self, _):
        note = self.note
        value = note.scroll.verticalScrollBar().value()
        if value <= 0 or self.height() <= 0:
            return
        scroll, content = note.scroll, note.content
        pad = 2 * self.BLUR  # Margin rendered around the area and cut off after blurring.
        height = self.height() + pad
        dpr = self.devicePixelRatioF()
        pm = QPixmap(round(scroll.width() * dpr), round((height + pad) * dpr))
        pm.setDevicePixelRatio(dpr)
        pm.fill(Qt.transparent)
        top = value - self.height() - pad  # The content's y at the pixmap's top.
        source = QRect(0, max(0, top), content.width(), value + pad - max(0, top))
        content.render(pm, QPoint(0, source.y() - top), QRegion(source), QWidget.DrawChildren)
        p = QPainter(self)
        p.setOpacity(self.OPACITY)
        p.drawPixmap(QPoint(scroll.x(), -pad), motion.blur(pm, self.BLUR))


class _ModeSlot(QWidget):
    """The pencil and Done in one place: the pencil's background stretches into Done's.

    The slot paints one shared hover background, translucent like any button hover (so the
    buttons opt out of HoverFx). As the mode switches, that background stretches leftwards from
    the pencil's width to Done's while its right edge stays put, the pencil fades out, and Done
    slides in from the right while it fades in; switching back plays the same in reverse.

    The slot is as wide as the wider of the two and both stay right-aligned in it, so neither is
    ever cut off and the toolbar's other buttons never move. The one fading out stops taking
    clicks halfway through.
    """

    RADIUS = BAR_RADIUS  # As the bottom bar's other buttons.
    PENCIL_END, DONE_START = 0.4, 0.35  # Share of the morph by which the pencil is gone / Done starts.
    DONE_SLIDE = 10  # Px Done slides in from the right while it fades in.

    def __init__(self, edit_btn: QToolButton, done_btn: QToolButton, parent: QWidget):
        super().__init__(parent)
        self._edit, self._done = edit_btn, done_btn
        self._fx = []
        for button in (edit_btn, done_btn):
            button.setParent(self)
            button.setProperty("hoverFx", False)  # The slot paints the hover for both.
            button.installEventFilter(self)
            fx = motion.ShiftFade(button)
            button.setGraphicsEffect(fx)
            self._fx.append(fx)
        self._level = 0.0
        self._hover = 0.0
        self._hover_on = False
        self._hover_tween: motion.Tween | None = None
        self.set_level(0.0)

    @staticmethod
    def _size(button: QToolButton) -> QSize:
        """Returns the size the button takes: its size hint within its own size limits."""
        return button.sizeHint().expandedTo(button.minimumSize()).boundedTo(button.maximumSize())

    def set_level(self, level: float) -> None:
        """Shows the pencil at 0, Done at 1, and the morph from one to the other in between."""
        self._level = level
        edit, done = self._size(self._edit), self._size(self._done)
        self.setFixedSize(max(edit.width(), done.width()), max(edit.height(), done.height()))
        out = QEasingCurve(QEasingCurve.OutCubic)
        pencil = 1.0 - out.valueForProgress(min(1.0, level / self.PENCIL_END))
        done_in = out.valueForProgress(min(1.0, max(0.0, (level - self.DONE_START) / (1.0 - self.DONE_START))))
        self._fx[0].set(pencil)
        self._fx[1].set(done_in, dx=self.DONE_SLIDE * (1.0 - done_in))
        self._edit.setVisible(level < 1.0)
        self._done.setVisible(level > 0.0)
        self._edit.setAttribute(Qt.WA_TransparentForMouseEvents, level >= 0.5)
        self._done.setAttribute(Qt.WA_TransparentForMouseEvents, level < 0.5)
        self._place()
        self.update()

    def _place(self) -> None:
        """Right-aligns both buttons in the slot, vertically centred."""
        for button in (self._edit, self._done):
            size = self._size(button)
            button.setGeometry(self.width() - size.width(), (self.height() - size.height()) // 2,
                               size.width(), size.height())

    def _background(self) -> QRectF:
        """Returns the shared background at the current level: the pencil's, stretched to Done's."""
        edit, done = QRectF(self._edit.geometry()), QRectF(self._done.geometry())
        t = self._level
        left = edit.left() + (done.left() - edit.left()) * t
        top = edit.top() + (done.top() - edit.top()) * t
        bottom = edit.bottom() + (done.bottom() - edit.bottom()) * t
        return QRectF(left, top, self.width() - left, bottom - top)

    def eventFilter(self, obj, ev):
        """Eases the shared hover in while the pointer is over either button."""
        if ev.type() in (QEvent.Enter, QEvent.Leave):
            on = self._edit.underMouse() or self._done.underMouse()
            if ev.type() == QEvent.Enter:
                on = True
            if on != self._hover_on:
                self._hover_on = on
                self._ease_hover(1.0 if on else 0.0)
        return False

    def _ease_hover(self, target: float) -> None:
        if self._hover_tween is not None:
            self._hover_tween.stop()
        duration = motion.HoverFx.IN_MS if target > self._hover else motion.HoverFx.OUT_MS
        self._hover_tween = motion.ease_attr(self, "_hover", target, duration)

    def paintEvent(self, _):
        """Paints the shared hover background behind the buttons."""
        if self._hover <= 0.0:
            return
        color = QColor(motion.HoverFx.color)
        color.setAlphaF(color.alphaF() * self._hover)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        p.drawRoundedRect(self._background(), self.RADIUS, self.RADIUS)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._place()


class NoteWindow(GlassWindow):
    """A single floating glass note: a title, a scrollable list of item rows and a toolbar.

    The window is frameless and paints its own rounded glass over the system acrylic (or a blur
    fallback), with an optional tag-colour glow along the top. It resizes from its edges, moves by
    its grabber (snapping next to nearby notes and monitor edges, hiding at an edge), and switches
    between viewing and editing mode.

    Dragging an item out of the note opens it in a panel of its own (item_panel.ItemPanel); the
    note keeps the item, shown as a link to the panel, until the panel is merged back.

    Signals:
        changed: Content or geometry changed and should be persisted.
        newNoteRequested: A new note was requested from this note's menu; carries this window.
        searchJump: A match in another note was chosen: (note id, query, Match).
        deleteRequested: Deleting this note was requested (and confirmed if it has content);
            carries this window.
        pinnedChanged: The note started or stopped staying on top; carries whether it does.

    Attributes:
        note: The note model shown and edited by the window.
        theme: The current theme.
        soon_minutes: How long before a reminder's due time it counts as due soon.
        text_scale: Scale factor applied to the note's text.
        editing: Whether the note is in editing mode.
        rows: The item rows, in note order (excluding rows still collapsing away).
        panels: The open item panels, by item id.
        keep_on_screen: Moves a note's geometry back on screen where needed; set by the app.
    """

    MODE_STAGGER = 0.2  # Share of the switch by which the second of three add buttons follows the first.
    MODE_RISE = 6  # Px the add buttons rise into place as they fade in.
    UNDO_MS = 5000  # How long the undo bar shows after an item is deleted.
    BAR_SLIDE_MS = 340  # Switching the bottom bar's toolbar, find bar and delete confirmation.
    RESULTS_MIN, RESULTS_SHARE = 90, 0.5  # The results area's tallest: this share of the note, or this.
    KEEPS_EMPTY = False  # Whether leaving editing mode keeps empty items.

    changed = Signal()
    newNoteRequested = Signal(object)
    deleteRequested = Signal(object)
    searchJump = Signal(str, str, object)
    pinnedChanged = Signal(bool)

    def __init__(self, note: Note, theme: Theme, soon_minutes: int, text_scale: float = 1.0):
        """Builds the window of a note, not shown yet.

        Args:
            note: The note to show; edits change it in place.
            theme: The theme to draw in.
            soon_minutes: Lead time, in minutes, at which a reminder counts as "soon".
            text_scale: The text size, one of theme.TEXT_SCALES.
        """
        super().__init__(theme)
        self.text_scale = text_scale
        self.note = note
        self.soon_minutes = soon_minutes
        self.editing = False
        self.rows: list[ItemRow] = []
        self.panels: dict[str, ItemPanel] = {}
        self.keep_on_screen = lambda note: None
        self._tear: ItemPanel | None = None  # A panel just torn off, following the pointer.
        self._tear_grab = QPoint()  # The pointer's offset from that panel's top left.
        self._drag_grab = QPoint()  # The pointer's offset from the dragged row's top left.
        self._snap_move = SnapMove(self)  # Snap to align while dragged.
        self.dock = EdgeDock(self)
        self._moved = False  # Whether the current move or resize moved the window.
        self._snap_target: NoteWindow | None = None  # The note this one is snapped to.
        self._cursor_watch = QTimer(self)  # Runs while a resize cursor is shown.
        self._cursor_watch.setInterval(40)
        self._cursor_watch.timeout.connect(self._check_resize_cursor)
        self._glow = self._glow_target()  # Tag colour washed over the top of the glass.
        self._glow_tween: motion.Tween | None = None
        self._flash = 0.0  # Tray-list highlight, 0..1.
        self._flash_tween: motion.Tween | None = None
        self._mode = 0.0  # 0 viewing .. 1 editing, at an even pace; each part eases on its own.
        self._undo_level = 0.0  # 0 add buttons .. 1 undo bar, eased.
        self._undo_tween: motion.Tween | None = None
        self.history = History(State.of(note))
        self._applying = False  # True while undo or redo puts a state in place.
        self._step_tag = ""  # Tag for the step being recorded ("delete" after a deletion).
        self._record = QTimer(self, singleShot=True, interval=0)  # Changes in one go make one step.
        self._record.timeout.connect(self._record_step)
        self._undo_timer = QTimer(self, singleShot=True, interval=self.UNDO_MS)
        self._undo_timer.timeout.connect(lambda: self._show_undo(False))
        self._mode_from = self._mode_to = 0.0  # The mode level a switch runs from and to.
        self._hint_mix = 0.0  # How far the empty-note hint shows its editing text, 0..1.
        self._hint_mix_from = 0.0  # _hint_mix where the switch started.
        self._mode_tween: motion.Tween | None = None

        self.setWindowTitle("DesktopNote")
        self.setMouseTracking(True)
        self.setMinimumSize(MIN_SIZE)
        self.setWindowFlags(self._window_flags())

        self.body = QWidget(self)  # Holds everything; slides within the window (see set_content_shift).
        self.body.setMouseTracking(True)
        outer = QVBoxLayout(self.body)  # The bottom bar spans the window; everything above has margins.
        outer.setContentsMargins(0, 2, 0, 0)
        outer.setSpacing(0)
        root = QVBoxLayout()
        root.setContentsMargins(EDGE, 0, EDGE - 2, 0)
        root.setSpacing(0)
        outer.addLayout(root, 1)

        self._build_top_bar(root)
        self._build_title(root)
        self._build_content(root)
        self._build_results(outer)
        self._build_bottom(outer)

        for item in note.items:
            self._add_row(item)
        QShortcut(QKeySequence("Ctrl+E"), self, self.toggle_editing)
        QShortcut(QKeySequence.Undo, self, self.undo)
        QShortcut(QKeySequence.Redo, self, self.redo)
        QShortcut(QKeySequence.Find, self, self.open_search)

        self.apply_theme(theme)
        self.setGeometry(note.x, note.y, note.w, note.h)
        self.set_editing(False)
        self.retranslate()
        motion.HoverFx.attach(self)

    # --- UI ------------------------------------------------------------------
    def _build_top_bar(self, root: QVBoxLayout) -> None:
        """Builds the top bar: the drag handle, centred on the window, and the pin mark."""
        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        self.pin_mark = QLabel(self)
        self.pin_mark.setFixedSize(18, 18)
        policy = self.pin_mark.sizePolicy()
        policy.setRetainSizeWhenHidden(True)  # Unpinned notes must not shift the grabber.
        self.pin_mark.setSizePolicy(policy)
        self._pin_fx = motion.ShiftFade(self.pin_mark)
        self.pin_mark.setGraphicsEffect(self._pin_fx)
        self._pin_shown = self.note.pinned
        self._pin_tween: motion.Tween | None = None
        self._pin_fx.set(1.0 if self.note.pinned else 0.0)
        self.pin_mark.setVisible(self.note.pinned)
        self.grabber = Grabber(self.theme, self)
        # The pin takes 18 px on the right and this spacing 16 px on the left: with root margins of
        # 7 px left and 5 px right, this centres the grabber on the window, not the content area.
        top.addSpacing(16)
        top.addStretch(1)
        top.addWidget(self.grabber)
        top.addStretch(1)
        top.addWidget(self.pin_mark)
        root.addLayout(top)

    def _build_title(self, root: QVBoxLayout) -> None:
        """Builds the optional title: always offered while editing, otherwise shown only when filled in."""
        self.title_edit = TitleEdit(self.note.title, self)
        self.title_edit.set_text_scale(self.text_scale)
        self.title_edit.textEdited.connect(self._on_title)
        self.title_edit.submitted.connect(self._title_submitted)
        self.title_edit.escapePressed.connect(lambda: self.set_editing(False))
        self.title_edit.editRequested.connect(lambda: self._edit_title())
        self.title_edit.menuRequested.connect(self._show_edit_menu)
        self.title_box = QWidget(self)  # Folds in and out; the title inside eases its own height.
        title_lay = QVBoxLayout(self.title_box)
        title_lay.setContentsMargins(0, 0, 0, 0)
        title_lay.addWidget(self.title_edit)
        root.addWidget(self.title_box)

    def _build_content(self, root: QVBoxLayout) -> None:
        """Builds the scrollable rows with their empty-note hint, scroll bar, reordering and selection."""
        self.scroll = QScrollArea(self)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        # Replaced by an OverlayScrollBar, which takes no width.
        self.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.content = QWidget()
        self.content_lay = QVBoxLayout(self.content)
        # Rows carry 4 px side and 2 px vertical padding of their own (room for the hover
        # highlight); these margins plus that padding keep the text in its established position.
        # The window's layout leaves 2 px less on the right (EDGE - 2): 2 px more here centre the rows.
        self.content_lay.setContentsMargins(2, 1, 4, 7)
        self.content_lay.setSpacing(0)
        # The empty-note hint: a text for each mode in the same place, cross-faded as it switches.
        self.hint = QWidget(self.content)
        hint_lay = QGridLayout(self.hint)
        hint_lay.setContentsMargins(0, 0, 0, 0)
        self.placeholder = QLabel(self.hint)  # Viewing mode.
        self.placeholder_edit = QLabel(self.hint)
        self._hint_fx = []
        for label in (self.placeholder, self.placeholder_edit):
            label.setContentsMargins(4, 1, 4, 1)
            label.setObjectName("placeholder")
            label.setTextFormat(Qt.RichText)  # The viewing hint embeds the toolbar's pencil icon.
            label.setAlignment(Qt.AlignHCenter | Qt.AlignTop)
            label.setWordWrap(True)
            hint_lay.addWidget(label, 0, 0, Qt.AlignTop)
            fx = motion.ShiftFade(label)
            label.setGraphicsEffect(fx)
            self._hint_fx.append(fx)
        self._hint_fx[1].set(0.0)
        self._scale_hint()
        self.content_lay.addWidget(self.hint)
        self.content_lay.addStretch(1)
        self.scroll.setWidget(self.content)
        root.addWidget(self.scroll, 1)
        self.scroll_indicator = OverlayScrollBar(self.scroll, self.theme)
        # Rows keep their highlight while the content bounces, then follow the cursor.
        self.scroll_indicator.settled.connect(lambda: [row.sync_hover() for row in self.rows])
        self.header_glass = _HeaderGlass(self)
        self.scroll.installEventFilter(self)
        self.scroll.verticalScrollBar().valueChanged.connect(self.header_glass.update)
        self.reorder = RowReorder(self.scroll, self.content_lay, self.scroll_indicator)
        self.reorder.moved.connect(self._move_row)
        self.span = SpanSelection(lambda: self.rows, self._remove_row, self)
        # Rows moving under a still cursor (scrolling, rows added or removed) update hover.
        self._hover_check = QTimer(self, singleShot=True, interval=0)
        self._hover_check.timeout.connect(lambda: motion.HoverFx.recheck(self))
        self.scroll.verticalScrollBar().valueChanged.connect(self._hover_check.start)
        self.content.installEventFilter(self)
        self._caret_check = QTimer(self, singleShot=True, interval=0)  # Once the rows have their new heights.
        self._caret_check.timeout.connect(self._follow_caret)
        self.title_edit.installEventFilter(self)

    def _build_results(self, outer: QVBoxLayout) -> None:
        """Builds the all-notes search results, which rise from the separator, and the separator."""
        self.results = SearchResults(self.theme, self)
        self.results.hovered.connect(lambda index: self._go_to(index))
        self.results.chosen.connect(self._open_result)
        self.sep = QFrame(self)
        self.sep.setObjectName("separator")
        area = QVBoxLayout()  # The window's border stays in view beside the results.
        area.setContentsMargins(WINDOW_BORDER, 0, WINDOW_BORDER, 0)
        area.addWidget(self.results)
        outer.addLayout(area)
        ends = QVBoxLayout()  # The separator shares the bottom bar's insets.
        ends.setContentsMargins(BAR_INSET, 0, BAR_INSET, 0)
        ends.addWidget(self.sep)
        outer.addLayout(ends)

    def _build_bottom(self, outer: QVBoxLayout) -> None:
        """Builds the bottom bar: the toolbar, the delete confirmation or the find bar."""
        self.bottom = QStackedWidget(self)
        self.bottom.setObjectName("bottomBar")
        self.bottom.setFixedHeight(BAR_INSET + BAR_CONTROL + BAR_BOTTOM)
        self._bar_tween: motion.Tween | None = None
        self.bottom.addWidget(self._build_toolbar())
        self.bottom.addWidget(self._build_confirm())
        self.search_bar = SearchBar(self)
        self.search_bar.queryChanged.connect(lambda _text: self._search(keep=False))
        self.search_bar.stepped.connect(self._step_match)
        self.search_bar.scopeChanged.connect(lambda _all: self._search(keep=False))
        self.search_bar.closed.connect(self.close_search)
        field = self.search_bar.field
        field.setContextMenuPolicy(Qt.CustomContextMenu)
        field.customContextMenuRequested.connect(lambda pos: self._show_edit_menu(field, field.mapToGlobal(pos)))
        self.bottom.addWidget(self.search_bar)
        outer.addWidget(self.bottom)
        self.notes_source = lambda: [self.note]  # All notes, for searching them; set by the app.
        self._matches: list[Match] = []
        self._match = 0  # The current match.
        self._match_opened: ItemRow | None = None  # A row expanded to show the current match.
        self._research = QTimer(self, singleShot=True, interval=0)  # Text changed while searching.
        self._research.timeout.connect(lambda: self._search(keep=True))

    def retranslate(self) -> None:
        """Applies all texts again in the current language."""
        for button, key in ((self.btn_text, "note.add_text"), (self.btn_todo, "note.add_todo"),
                            (self.btn_reminder, "note.add_reminder"), (self.btn_edit, "note.edit"),
                            (self.btn_more, "note.more")):
            button.setToolTip(tr(key))
        self.btn_done.setText(tr("note.done"))
        self.mode_slot.set_level(self._mode)  # Done's width depends on the language.
        self.undo_label.setText(tr("item.deleted"))
        self.search_bar.retranslate()
        self.btn_undo.setText(tr("item.undo"))
        self._place_undo()
        self.confirm_label.setText(tr("note.confirm_delete"))
        self.btn_cancel.setText(tr("note.cancel"))
        self.btn_confirm_delete.setText(tr("note.delete"))
        self.title_edit.setPlaceholderText(tr("note.title"))
        self.grabber.setToolTip(tr("note.drag"))
        self._fit_minimum_width()
        self._update_placeholder()
        for row in self.rows:
            row.retranslate()
        for panel in self.panels.values():
            panel.retranslate()

    def _update_placeholder(self) -> None:
        """Sets the empty-note hints of both modes, embedding the pencil icon in the viewing one."""
        self.placeholder_edit.setText(html.escape(tr("note.placeholder_edit")))
        icon_scale = 1 + (self.text_scale - 1) * ItemRow.ICON_FOLLOW  # Grows with the hint's text.
        # Lifted onto the middle of the hint's text.
        pencil = icons.inline_img("pencil", self.theme.secondary, round(15 * icon_scale), lift=2.0,
                                  dpr=self.devicePixelRatioF())
        self.placeholder.setText(html.escape(tr("note.placeholder_view")).replace("{icon}", pencil))

    @staticmethod
    def _bar_text_button(button: QToolButton) -> QToolButton:
        """Gives a text button of the bottom bar the bar's height and corners."""
        button.setFixedHeight(BAR_CONTROL)
        button.setProperty("hoverRadius", BAR_RADIUS)
        button.setCursor(Qt.PointingHandCursor)
        return button

    def _build_toolbar(self) -> QWidget:
        bar = QWidget(self)
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(BAR_INSET, BAR_INSET, BAR_INSET, BAR_BOTTOM)
        lay.setSpacing(2)
        self.btn_text = bar_button(QToolButton(self), lambda: self.add_item("text"))
        self.btn_todo = bar_button(QToolButton(self), lambda: self.add_item("todo"))
        self.btn_reminder = bar_button(QToolButton(self), lambda: self.add_item("reminder"))
        self.btn_edit = bar_button(QToolButton(self), lambda: self.set_editing(True))
        self.btn_done = self._bar_text_button(QToolButton(self))
        self.btn_done.setObjectName("doneButton")
        self.btn_done.clicked.connect(lambda: self.set_editing(False))
        self.btn_more = bar_button(QToolButton(self), self._show_menu)
        self._add_fx = []
        self._add_buttons = [self.btn_text, self.btn_todo, self.btn_reminder]  # Shown while editing.
        for w in self._add_buttons:
            lay.addWidget(w)
            fx = motion.ShiftFade(w)  # They rise into place as they fade in.
            w.setGraphicsEffect(fx)
            self._add_fx.append(fx)
        lay.addStretch(1)
        self.mode_slot = _ModeSlot(self.btn_edit, self.btn_done, bar)
        lay.addWidget(self.mode_slot)
        lay.addWidget(self.btn_more)
        # "Deleted · Undo" after an item is deleted, in the add buttons' place.
        self.undo_bar = QWidget(bar)
        undo_lay = QHBoxLayout(self.undo_bar)
        undo_lay.setContentsMargins(0, 0, 0, 0)
        undo_lay.setSpacing(2)
        self.undo_label = QLabel(self.undo_bar)
        self.undo_label.setObjectName("undoLabel")
        self.undo_label.setContentsMargins(9, 0, 0, 0)  # The text starts where the confirm label's does.
        self.btn_undo = self._bar_text_button(QToolButton(self.undo_bar))
        self.btn_undo.setObjectName("undoButton")
        self.btn_undo.clicked.connect(self.undo)
        undo_lay.addWidget(self.undo_label)
        undo_lay.addWidget(self.btn_undo)
        self._undo_fx = motion.ShiftFade(self.undo_bar)
        self.undo_bar.setGraphicsEffect(self._undo_fx)
        self.undo_bar.hide()
        return bar

    def _fit_minimum_width(self) -> None:
        """Keeps the note at least as wide as its delete confirmation and its undo bar in this language."""
        bar = self.bottom.widget(1).layout()
        margins = bar.contentsMargins()
        needed = (margins.left() + margins.right() + 2 * bar.spacing()
                  + sum(w.sizeHint().width() for w in (self.confirm_label, self.btn_cancel, self.btn_confirm_delete)))
        tools = self.bottom.widget(0).layout()
        undo = (tools.contentsMargins().left() + tools.contentsMargins().right()
                + 3 * tools.spacing() + self.undo_bar.sizeHint().width() + self.mode_slot.width()
                + self.btn_more.width())
        width = max(MIN_SIZE.width(), needed, undo)
        self.setMinimumWidth(width)
        if self.note.w < width and self.dock.edge:  # The dock owns a docked note's geometry.
            self.note.w = width
            self.dock.validate()

    def _build_confirm(self) -> QWidget:
        bar = QWidget(self)
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(BAR_INSET, BAR_INSET, BAR_INSET, BAR_BOTTOM)
        lay.setSpacing(2)
        self.confirm_label = QLabel(bar)
        self.confirm_label.setContentsMargins(9, 0, 0, 0)  # The text starts 15 px from the window's edge.
        self.btn_cancel = self._bar_text_button(QToolButton(bar))
        self.btn_cancel.setObjectName("confirmCancel")
        self.btn_cancel.clicked.connect(lambda: self._switch_bar(self.bottom.widget(0)))
        self.btn_confirm_delete = self._bar_text_button(QToolButton(bar))
        self.btn_confirm_delete.setObjectName("confirmDelete")
        self.btn_confirm_delete.clicked.connect(lambda: self.deleteRequested.emit(self))
        lay.addWidget(self.confirm_label)
        lay.addStretch(1)
        lay.addWidget(self.btn_cancel)
        lay.addWidget(self.btn_confirm_delete)
        return bar

    def apply_theme(self, theme: Theme) -> None:
        """Restyles the note, its rows and its glass for theme."""
        self.theme = theme
        self.grabber.theme = theme
        self.scroll_indicator.theme = theme
        self._glow = self._glow_target()
        self._sync_top_bar()
        self.setStyleSheet(note_qss(theme))
        motion.HoverFx.color = css_color(theme.hover)
        icon_color = theme.secondary
        # Nudged up so their ink is centred in the button: these drawings sit low in their grid.
        self.btn_text.setIcon(icons.icon("text", icon_color, dy=-0.5))
        self.btn_todo.setIcon(icons.icon("checklist", icon_color, dy=-0.5))
        self.btn_reminder.setIcon(icons.icon("bell", icon_color, dy=-1.0))
        self.btn_edit.setIcon(icons.icon("pencil", icon_color))
        self.btn_more.setIcon(icons.icon("ellipsis", icon_color))
        self.search_bar.apply_theme(theme)
        self.results.theme = theme
        self._update_placeholder()  # The inline icon is tinted with the theme.
        for row in self.rows:
            row.apply_theme(theme)
        self._apply_glass()
        self.update()
        for panel in self.panels.values():
            panel.apply_theme(theme)

    def _window_flags(self) -> Qt.WindowFlags:
        """Returns the window flags for the backdrop in use and the note's pinned state."""
        flags = self.glass_flags()
        if self.note.pinned:
            flags |= Qt.WindowStaysOnTopHint
        return flags

    # --- Items ---------------------------------------------------------------
    def _add_row(self, item: Item, index: int | None = None) -> ItemRow:
        """Creates and wires up a row for item and inserts it at index (default: the end)."""
        row = ItemRow(item, self.theme, self.soon_minutes, self.content)
        row.set_text_scale(self.text_scale)
        row.changed.connect(self._touch)
        row.deleteRequested.connect(self._delete_row)
        row.newItemAfter.connect(self._new_after)
        row.insertBelow.connect(self._insert_below)
        row.editor.menuRequested.connect(self._show_edit_menu)
        self.span.watch(row)
        row.editor.cursorPositionChanged.connect(self._caret_check.start)
        row.editor.installEventFilter(self)
        row.hover_held = self.scroll_indicator.bouncing
        row.tabbed.connect(self._tab_from)
        row.focusPrevious.connect(self._backspace_row)
        row.editRequested.connect(lambda: self.set_editing(True))
        row.finishEditing.connect(lambda: self.set_editing(False))
        row.dueClicked.connect(self._pick_due)
        row.dragStarted.connect(self._drag_started)
        row.dragMoved.connect(self._drag_moved)
        row.dragFinished.connect(self._drag_finished)
        row.linkClicked.connect(lambda r: self.raise_panel(r.item))
        row.holdStarted.connect(lambda _row: self.reorder.prepare())
        if index is None:
            index = len(self.rows)
        # Anchors on the neighbouring row rather than on index, because rows still collapsing
        # away stay in the layout for a moment. The layout ends with a stretch.
        if index < len(self.rows):
            pos = self.content_lay.indexOf(self.rows[index])
        else:
            pos = self.content_lay.count() - 1
        self.rows.insert(index, row)
        self.content_lay.insertWidget(pos, row)
        row.set_editing(self.editing)
        self.hint.setVisible(False)
        return row

    def add_item(self, kind: str, index: int | None = None) -> ItemRow:
        """Adds a new item and focuses its row, switching to editing mode first if needed.

        Args:
            kind: The item type: "text", "todo" or "reminder". Reminders get a default due time.
            index: Position in the note; defaults to the end.

        Returns:
            The new row, which expands into view.
        """
        if not self.editing:
            self.set_editing(True)
        item = Item(type=kind)
        if kind == "reminder":
            item.due = default_due().isoformat(timespec="minutes")
        if index is None:
            index = len(self.rows)
        self.note.items.insert(index, item)
        row = self._add_row(item, index)
        row.focus_editor()
        motion.expand_in(row, on_done=lambda: self.scroll_indicator.ensure_visible(row))
        # Glide towards the row's full height while it expands; the view follows it down.
        QTimer.singleShot(0, row, lambda: self.scroll_indicator.ensure_visible(row, row.sizeHint().height()))
        self._touch()
        return row

    def show_new_item(self, item: Item) -> None:
        """Shows an item that was just added to the end of the note, expanding it into view."""
        row = self._add_row(item)
        motion.expand_in(row)
        QTimer.singleShot(0, row, lambda: self.scroll_indicator.ensure_visible(row, row.sizeHint().height()))
        self.history.reset(State.of(self.note))

    def refresh_item(self, item: Item) -> None:
        """Shows the current text, due time and done state of an item changed from outside."""
        for row in self.rows:
            if row.item is item:
                if row.editor.toPlainText() != item.text:
                    row.editor.setPlainText(item.text)
                row.refresh()
        self._record.stop()
        self.history.reset(State.of(self.note))
        if item.id in self.panels:
            self.panels[item.id].sync_item()

    def forget_item(self, item: Item) -> None:
        """Fades out the row of an item that was deleted from outside (already gone from the note)."""
        for row in self.rows:
            if row.item is item:
                self.rows.remove(row)
                self._drop_panel(item)
                motion.fade_out(row)  # Deletes the widget when done.
                self.hint.setVisible(not self.rows)
                self.history.reset(State.of(self.note))
                return

    def _remove_row(self, row: ItemRow, deleted: bool = False) -> int:
        """Removes row and its item, animating the widget away; returns its former index.

        Args:
            row: The row to remove.
            deleted: Whether it was deleted on purpose: it fades while the rows below cover it.
                Otherwise (an emptied row) it collapses quickly.
        """
        idx = self.rows.index(row)
        self.rows.pop(idx)
        self.note.items.remove(row.item)
        self._drop_panel(row.item)
        if deleted:
            motion.fade_out(row)  # Deletes the widget when done.
        else:
            motion.collapse_out(row)
        self.hint.setVisible(not self.rows)
        self._touch()
        return idx

    def _move_row(self, row: ItemRow, before: ItemRow | None) -> None:
        """Moves ``row`` (and its item) in front of ``before``, or to the end, as dropped.

        Rows removed since the drag began are skipped; a removed ``before`` means the end.
        """
        if row not in self.rows:
            return
        self.rows.remove(row)
        self.rows.insert(self.rows.index(before) if before in self.rows else len(self.rows), row)
        self.note.items = [r.item for r in self.rows]
        first = min(self.content_lay.indexOf(r) for r in self.rows)
        for r in self.rows:
            self.content_lay.removeWidget(r)
        for i, r in enumerate(self.rows):
            self.content_lay.insertWidget(first + i, r)
        self._touch()

    def _delete_row(self, row: ItemRow) -> None:
        """Deletes row's item and offers to undo it."""
        self._step_tag = "delete"
        self._remove_row(row, deleted=True)

    # --- Item panels ---------------------------------------------------------
    def _drag_started(self, row: ItemRow, pointer: QPoint) -> None:
        """Starts dragging row with the pointer at global pointer."""
        self._drag_grab = pointer - row.mapToGlobal(QPoint(0, 0))
        self.reorder.start(self.rows, row, pointer)

    def _drag_moved(self, pointer: QPoint) -> None:
        """Moves the dragged row, or a panel just torn off; tears the row off outside the note."""
        if self._tear is not None:
            self._tear.setGeometry(QRect(pointer - self._tear_grab, self._tear.size()))
            return
        row = self.reorder.dragged()
        outside = not self.geometry().adjusted(-TEAR_OUT, -TEAR_OUT, TEAR_OUT, TEAR_OUT).contains(pointer)
        if row is not None and outside and not row.linked and not self.KEEPS_EMPTY:
            self._tear_off(row, pointer)
        else:
            self.reorder.move(pointer)

    def _drag_finished(self) -> None:
        """Drops the dragged row, or leaves a torn-off panel where it is."""
        if self._tear is not None:
            self._tear.activateWindow()
            self._tear = None
            return
        self.reorder.finish()

    def _tear_off(self, row: ItemRow, pointer: QPoint) -> None:
        """Opens row's item in a panel under the pointer, which it follows until the release.

        The panel takes the note's width and the item's height, and holds the item where the
        pointer held the row; the row settles back into its place as a link.
        """
        grab, height = self._drag_grab, row.height()
        self.reorder.finish()
        row.item.panel = [0, 0, self.width(), self.height()]
        panel = self._open_panel(row.item)
        margins = panel.content_lay.contentsMargins()
        panel.body.layout().setGeometry(panel.rect())  # Laid out now: it is not shown yet.
        chrome = panel.height() - panel.scroll.height() + margins.top() + margins.bottom()
        tallest = max(self.height(), 2 * MIN_SIZE.height())
        panel.resize(self.width(), max(MIN_SIZE.height(), min(chrome + height, tallest)))
        panel.body.layout().setGeometry(panel.rect())
        at = pointer - grab - panel.scroll.mapTo(panel, QPoint(margins.left(), margins.top()))
        panel.setGeometry(QRect(at, panel.size()))
        self._tear, self._tear_grab = panel, pointer - at
        row.set_linked(True)
        panel.show_animated()
        panel.bring_to_front()
        self.changed.emit()

    def open_panels(self) -> None:
        """Opens the panels of the items that were open in one, where they were."""
        for row in self.rows:
            if row.item.panel is not None and row.item.id not in self.panels:
                panel = self._open_panel(row.item)
                self.keep_on_screen(panel.note)
                panel.setGeometry(panel.note.x, panel.note.y, panel.note.w, panel.note.h)
                row.set_linked(True, animate=False)
                panel.dock.restore()  # Hidden at its edge again, if it was.
                panel.show_animated()

    def _open_panel(self, item: Item) -> ItemPanel:
        """Creates the panel of item, not shown yet, at the geometry in item.panel."""
        from .item_panel import ItemPanel  # Imported here: an item panel is a kind of note window.

        panel = ItemPanel(self, item)
        panel.setWindowIcon(self.windowIcon())
        panel.changed.connect(self._panel_changed)
        panel.mergeRequested.connect(self.merge_panel)
        panel.searchJump.connect(self.searchJump)
        self.panels[item.id] = panel
        return panel

    def raise_panel(self, item: Item) -> None:
        """Brings the panel of item to the front, back on screen if needed, and flashes it."""
        panel = self.panels.get(item.id)
        if panel is None:
            return
        if panel.dock.edge:
            panel.dock.reveal(hold=True)  # Hidden at an edge: it slides out.
        else:
            note = panel.note
            before = (note.x, note.y, note.w, note.h)
            self.keep_on_screen(note)
            if (note.x, note.y, note.w, note.h) != before:
                panel.setGeometry(note.x, note.y, note.w, note.h)
            panel.bring_to_front()
        panel.activateWindow()
        panel.flash()

    def merge_panel(self, panel: ItemPanel) -> None:
        """Closes an item's panel and shows the item in the note again."""
        panel.item.panel, panel.item.panel_dock = None, ""
        self._drop_panel(panel.item)
        for row in self.rows:
            if row.item is panel.item:
                row.set_linked(False)
        self.changed.emit()

    def close_panels(self) -> None:
        """Closes every panel of the note, e.g. as the note is deleted; the items keep their place."""
        for item_id in list(self.panels):
            panel = self.panels.pop(item_id)
            self._close_panel(panel)

    def _drop_panel(self, item: Item) -> None:
        """Closes the panel of item, if it has one."""
        panel = self.panels.pop(item.id, None)
        if panel is not None:
            self._close_panel(panel)

    def _close_panel(self, panel: ItemPanel) -> None:
        """Fades a panel out and deletes it."""
        if self._tear is panel:
            self._tear = None
        if panel.isVisible():
            motion.Ghost.from_screen(panel, WINDOW_RADIUS)
        panel.close()
        panel.deleteLater()

    def _sync_panels(self) -> None:
        """Shows changes made in the note (a tick, an undo) in the items' panels."""
        for panel in self.panels.values():
            panel.sync_item()

    def _panel_changed(self) -> None:
        """Takes in a change made in a panel: the link shows it and it is saved."""
        self.note.updated = now_iso()
        for row in self.rows:
            if row.linked:
                if row.editor.toPlainText() != row.item.text:
                    row.editor.setPlainText(row.item.text)
                row.refresh()
        self.history.reset(State.of(self.note))
        self.changed.emit()

    # --- Undo ----------------------------------------------------------------
    def _record_step(self) -> None:
        """Records the note's content as a step; the undo bar shows only right after a deletion."""
        tag, self._step_tag = self._step_tag, ""
        if not self.history.record(State.of(self.note), tag):
            return
        if tag == "delete":
            self._show_undo(True)
        elif self._undo_timer.isActive():
            self._show_undo(False)

    def undo(self) -> None:
        """Takes back the latest step: typing, an added, deleted or moved item, a tick or a due time."""
        self._record_step()  # A change still waiting to be recorded comes first.
        self._go_to_state(self.history.undo())
        if self._undo_timer.isActive() and self.history.next_undo_tag() != "delete":
            self._show_undo(False)

    def redo(self) -> None:
        """Does the latest undone step again."""
        if self._undo_timer.isActive():
            self._show_undo(False)
        self._go_to_state(self.history.redo())

    def _go_to_state(self, state: State | None) -> None:
        """Shows the note as in state: its title, and its items' text, kinds, ticks, due times and order.

        Rows are kept where their items stay, removed or added where they go or come back, and
        the caret goes to where the text changed.
        """
        if state is None:
            return
        before = State.of(self.note)
        self._applying = True
        wanted = {s.id: s for s in state.items}
        for row in list(self.rows):
            s = wanted.get(row.item.id)
            if s is None or s.type != row.item.type:  # Gone; or a new kind, which needs a new row.
                self.rows.remove(row)
                self._drop_panel(row.item)
                motion.collapse_out(row)
        for index, s in enumerate(state.items):
            row = next((r for r in self.rows if r.item.id == s.id), None)
            if row is None:
                row = self._add_row(s.apply_to(None), min(index, len(self.rows)))
                motion.expand_in(row)
                continue
            if s.due != row.item.due:
                row.item.notified = False  # A restored time is notified again, as when set in the app.
            s.apply_to(row.item)
            if row.editor.toPlainText() != s.text:
                row.editor.setPlainText(s.text)
            row.refresh()
        order = [s.id for s in state.items]
        if [r.item.id for r in self.rows] != order:
            self.rows.sort(key=lambda r: order.index(r.item.id))
            first = min(self.content_lay.indexOf(r) for r in self.rows)
            for r in self.rows:
                self.content_lay.removeWidget(r)
            for i, r in enumerate(self.rows):
                self.content_lay.insertWidget(first + i, r)
        self.note.items = [r.item for r in self.rows]
        if self.title_edit.toPlainText() != state.title:
            self.title_edit.setPlainText(state.title)
            motion.fold(self.title_box, self._shows_title(self.editing, state.title), motion.MODE_MS)
        self.note.title = state.title
        self.hint.setVisible(not self.rows)
        self._applying = False
        self.note.updated = now_iso()
        self._sync_panels()
        self.changed.emit()
        self._show_change(before, state)

    def _show_change(self, before: State, after: State) -> None:
        """Puts the caret after the text that changed between two states, and scrolls it into view."""
        if not self.editing:
            return
        if before.title != after.title:
            editor, old, new = self.title_edit, before.title, after.title
        else:
            old_items = {s.id: s for s in before.items}
            changed = next((s for s in after.items if old_items.get(s.id) != s), None)
            if changed is None:
                return
            row = next(r for r in self.rows if r.item.id == changed.id)
            editor, new = row.editor, changed.text
            old = old_items[changed.id].text if changed.id in old_items else ""
        same_end = 0
        while same_end < min(len(old), len(new)) and old[len(old) - 1 - same_end] == new[len(new) - 1 - same_end]:
            same_end += 1
        editor.setFocus()
        cursor = editor.textCursor()
        cursor.setPosition(len(new) - same_end)
        editor.setTextCursor(cursor)
        self._caret_check.start()

    def _show_undo(self, show: bool) -> None:
        """Eases the undo bar in over the add buttons, or out."""
        if show:
            self._undo_timer.start()
        else:
            self._undo_timer.stop()
        if self._undo_tween is not None:
            self._undo_tween.stop()
        start, target = self._undo_level, 1.0 if show else 0.0

        def step(v: float) -> None:
            self._undo_level = start + (target - start) * v
            self._undo_fx.set(self._undo_level, dy=self.MODE_RISE * (1.0 - self._undo_level))
            self.undo_bar.setVisible(self._undo_level > 0.0)
            self._set_mode(self._mode)

        self._place_undo()
        self.undo_bar.raise_()
        if not self.isVisible():
            step(1.0)
            return
        self._undo_tween = motion.Tween(self, motion.POP_IN_MS if show else motion.POP_OUT_MS, step)
        self._undo_tween.start()

    def _place_undo(self) -> None:
        """Places the undo bar over the add buttons, vertically centred on them."""
        hint = self.undo_bar.sizeHint()
        anchor = self.btn_text.geometry()
        self.undo_bar.setGeometry(anchor.x(), anchor.center().y() - hint.height() // 2, hint.width(), hint.height())

    def _new_after(self, row: ItemRow) -> None:
        """Handles Enter in row: continues the list, or ends it on an empty row."""
        idx = self.rows.index(row)
        if not row.item.text.strip():
            # Enter on an empty to-do ends the list.
            self._remove_row(row)
            self.add_item("text", idx)
            return
        self.add_item(self._next_kind(row), idx + 1)

    @staticmethod
    def _next_kind(row: ItemRow) -> str:
        """Returns the kind of item that continues after row: a to-do after a to-do, else text."""
        return "todo" if row.item.type == "todo" else "text"

    def _follow_caret(self) -> None:
        """Scrolls the caret of the item being typed in into view."""
        editor = self.focusWidget()
        if not self.editing or not any(editor is row.editor for row in self.rows):
            return
        caret = editor.cursorRect()
        top = editor.viewport().mapTo(self.content, caret.topLeft()).y()
        self.scroll_indicator.ensure_span(top, caret.height())

    def _insert_below(self, row: ItemRow) -> None:
        """Adds an item below row on Ctrl+Enter."""
        self.add_item(self._next_kind(row), self.rows.index(row) + 1)

    def _tab_from(self, row: ItemRow, forward: bool) -> None:
        """Moves to the next item (Tab) or the previous one (Shift+Tab).

        Tab on the last item adds one unless it is empty; Shift+Tab on the first goes to the title.
        """
        idx = self.rows.index(row) + (1 if forward else -1)
        while 0 <= idx < len(self.rows) and self.rows[idx].linked:
            idx += 1 if forward else -1
        if 0 <= idx < len(self.rows):
            self.rows[idx].focus_editor(at_end=not forward)
            self.scroll_indicator.ensure_visible(self.rows[idx])
        elif forward and row.item.text.strip():
            self.add_item(self._next_kind(row))
        elif not forward:
            self.title_edit.setFocus()
            self.title_edit.move_to_end()

    def toggle_editing(self) -> None:
        """Switches editing on or off from the keyboard (Ctrl+E).

        Editing starts in the item that has the focus, else the one under the cursor, else the
        first one; an empty note gets a text item.
        """
        if self.editing:
            self.set_editing(False)
            return
        focused = next((row for row in self.rows if row.editor.hasFocus()), None)
        under = next((row for row in self.rows if row.underMouse()), None)
        self.set_editing(True)
        if focused is not None:
            focused.editor.setFocus()
        elif under is not None or self.rows:
            (under or self.rows[0]).focus_editor()
        else:
            self.add_item("text")

    def _backspace_row(self, row: ItemRow) -> None:
        """Removes an emptied row on Backspace and focuses the row before it."""
        idx = self._remove_row(row)
        if self.rows:
            self.rows[max(0, idx - 1)].focus_editor()

    def _pick_due(self, row: ItemRow) -> None:
        """Opens the date and time picker below row's due button."""
        popup = DateTimePopup(self.theme, row.item.due_dt, self)
        popup.chosen.connect(row.set_due)
        btn = row.due_btn
        popup.popup_at(btn.mapToGlobal(QPoint(0, btn.height())))

    def _on_title(self, text: str) -> None:
        self.note.title = text
        self._touch()

    def _title_submitted(self) -> None:
        """Moves on from the title to the first row, creating one if the note is empty."""
        if self.rows:
            self.rows[0].focus_editor()
        else:
            self.add_item("text")

    @staticmethod
    def _shows_title(editing: bool, title: str) -> bool:
        """Returns whether the title shows: always while editing, else only when filled in."""
        return editing or bool(title.strip())

    def _edit_title(self) -> None:
        self.set_editing(True)
        self.title_edit.setFocus()

    def set_editing(self, editing: bool) -> None:
        """Switches between editing and viewing mode.

        Leaving editing mode removes empty rows and folds the title away if it is blank.
        """
        self.editing = editing
        self.span.clear()
        if not editing:
            self._show_undo(False)
        self.reorder.finish(animate=False)  # A held row drops at once, before empty rows go.
        if not editing and not self.KEEPS_EMPTY:
            for row in [row for row in self.rows if not row.item.text.strip() and not row.linked]:
                self._remove_row(row)
        for row in self.rows:
            row.set_editing(editing)
        self.title_edit.setReadOnly(not editing)
        motion.fold(self.title_box, self._shows_title(editing, self.note.title), motion.MODE_MS)
        self.hint.setVisible(not self.rows)
        self._ease_mode(1.0 if editing else 0.0)
        if not editing and self.focusWidget():
            self.focusWidget().clearFocus()

    def _ease_mode(self, target: float) -> None:
        """Eases the toolbar and the empty-note hint to editing (1) or viewing (0) mode.

        The pencil's background stretches into Done's, the add buttons rise and fade in one after
        another from the left (and leave in reverse), and the hint cross-fades into the other
        mode's text, in step with the title folding in or out. The switch runs at an even pace and
        each part eases on its own. It is instant while the window is not on screen yet.
        """
        if self._mode_tween is not None:
            self._mode_tween.stop()
        start = self._mode
        self._mode_from, self._mode_to, self._hint_mix_from = start, target, self._hint_mix

        def step(v: float) -> None:
            self._set_mode(start + (target - start) * v)

        if not self.isVisible():
            step(1.0)
            return
        self._mode_tween = motion.Tween(self, motion.MODE_MS, step, easing=QEasingCurve.Linear)
        self._mode_tween.start()

    def _set_mode(self, level: float) -> None:
        """Lays out the mode transition at ``level``, 0 (viewing) to 1 (editing), in even time.

        Each part eases on its own: the pencil's background stretches into Done's (InOutCubic,
        with the pencil and Done easing out within it, see _ModeSlot), each add button eases out
        over its own, overlapping share of the switch, and the hint cross-fades over the whole
        switch (OutCubic, as the title folds), the outgoing text faster.
        """
        self._mode = level
        cross, rise = QEasingCurve(QEasingCurve.InOutCubic), QEasingCurve(QEasingCurve.OutCubic)
        self.mode_slot.set_level(cross.valueForProgress(level))
        share = 1.0 - 2 * self.MODE_STAGGER  # Each add button's part of the switch.
        # Spread so the last button finishes with the switch, however many there are.
        stagger = 2 * self.MODE_STAGGER / max(1, len(self._add_buttons) - 1)
        for i, (button, fx) in enumerate(zip(self._add_buttons, self._add_fx)):
            # From the left when entering; the reverse when leaving, as the level runs back.
            local = min(1.0, max(0.0, (level - i * stagger) / share))
            v = rise.valueForProgress(local)
            fx.set(v * (1.0 - self._undo_level), dy=self.MODE_RISE * (1.0 - v))
            button.setVisible(level > 0.0 and self._undo_level < 1.0)
        span = self._mode_to - self._mode_from
        done = 1.0 if not span else max(0.0, min(1.0, (level - self._mode_from) / span))
        mix = self._hint_mix_from + (self._mode_to - self._hint_mix_from) * rise.valueForProgress(done)
        self._hint_mix = mix
        if self._mode_to:  # The outgoing text fades faster than the new one comes in.
            view, edit = (1.0 - mix) ** 2, mix
        else:
            view, edit = 1.0 - mix, mix ** 2
        self._hint_fx[0].set(view)
        self._hint_fx[1].set(edit)

    def refresh_reminders(self, now: datetime | None = None) -> None:
        """Updates the due state of every reminder row relative to now (default: current time)."""
        for row in self.rows:
            if row.item.type == "reminder":
                row.refresh(now)
        for panel in self.panels.values():
            panel.refresh_reminders(now)

    def _touch(self) -> None:
        """Stamps the note as updated, emits changed and records the change for undo."""
        if self._applying:
            return
        self.note.updated = now_iso()
        self._sync_panels()
        self.changed.emit()
        self._record.start()
        if self.searching():
            self._research.start()

    # --- Bottom bar ----------------------------------------------------------
    def _switch_bar(self, page: QWidget) -> None:
        """Shows page in the bottom bar: it rises in from below while the page before leaves upwards.

        Going back to the toolbar plays it the other way. It is instant while the note is off screen.
        """
        old = self.bottom.currentWidget()
        if page is old:
            return
        if self._bar_tween is not None:
            self._bar_tween.stop()
        for w in (self.bottom.widget(i) for i in range(self.bottom.count())):
            w.move(0, 0)
        self.bottom.setCurrentWidget(page)
        if not self.isVisible():
            return
        old.show()
        QApplication.sendPostedEvents(None, QEvent.LayoutRequest)  # Laid out now, not after the first step.
        height = self.bottom.height()
        sign = -1 if page is self.bottom.widget(0) else 1  # Back to the toolbar: from above.
        curve = QEasingCurve(QEasingCurve.InOutQuart)

        def step(v: float) -> None:
            shift = round(height * (1.0 - curve.valueForProgress(v)))
            page.move(0, sign * shift)
            old.move(0, sign * (shift - height))

        def done() -> None:
            old.hide()
            old.move(0, 0)
            page.move(0, 0)

        self._bar_tween = motion.Tween(self, self.BAR_SLIDE_MS, step, done, easing=QEasingCurve.Linear)
        self._bar_tween.start()  # Applies step(0) at once.

    # --- Search --------------------------------------------------------------
    def searching(self) -> bool:
        """Returns whether the find bar is open."""
        return self.bottom.currentWidget() is self.search_bar

    def open_search(self, query: str | None = None, match: Match | None = None) -> None:
        """Opens the find bar, optionally with query and on match, and focuses its field.

        A match in this note searches this note; without one the scope is kept.
        """
        bar = self.search_bar
        if match is not None:
            bar.set_scope(False)
        if query is not None and query != bar.field.text():
            bar.field.blockSignals(True)
            bar.field.setText(query)
            bar.field.blockSignals(False)
        self._search(keep=False)
        if match is not None and match in self._matches:
            self._go_to(self._matches.index(match))
        self._switch_bar(bar)  # Once its content is set: a later layout would undo the slide's first step.
        bar.field.setFocus()
        bar.field.selectAll()

    def close_search(self) -> None:
        """Closes the find bar and its highlights."""
        self._matches = []
        opened, self._match_opened = self._match_opened, None
        if opened is not None and opened in self.rows and not opened.editor.hasFocus():
            opened.set_expanded(False)
        self._highlight()
        self._hide_results()
        self._switch_bar(self.bottom.widget(0))

    def _search(self, keep: bool) -> None:
        """Finds the query again; keep stays on the current match where it can."""
        query = self.search_bar.field.text()
        current = self._matches[self._match] if keep and self._matches else None
        if self.search_bar.all_notes:
            self._matches = search_notes(self.notes_source(), query)
        else:
            self._matches = search_note(self.note, query, title=False)
        self._match = self._matches.index(current) if current in self._matches else 0
        self._go_to(self._match, scroll=not keep)

    def _step_match(self, step: int) -> None:
        """Goes to the next (step 1) or previous (-1) match, round from the last to the first."""
        if self._matches:
            self._go_to((self._match + step) % len(self._matches))

    def _go_to(self, index: int, scroll: bool = True) -> None:
        """Makes match index the current one: counts, highlights and shows it."""
        self._match = index
        self.search_bar.set_count(index, len(self._matches))
        self._highlight()
        if self.search_bar.all_notes:
            self._show_results()
            return
        self._hide_results()
        if scroll and self._matches:
            match = self._matches[index]
            row = self.rows[match.item]
            editor = row.editor
            self._open_for_match(row, match)
            cursor = editor.textCursor()
            cursor.setPosition(match.start)
            caret = editor.cursorRect(cursor)
            top = editor.viewport().mapTo(self.content, caret.topLeft()).y()
            self.scroll_indicator.ensure_span(top, caret.height())

    def _open_for_match(self, row: ItemRow, match: Match) -> None:
        """Expands row if match is in its cut-off part; the row opened for the last match closes."""
        opened = self._match_opened
        if opened is not None and opened is not row and opened in self.rows and not opened.editor.hasFocus():
            opened.set_expanded(False)
        self._match_opened = None
        if row.editor.clamped:
            cursor = row.editor.textCursor()
            cursor.setPosition(match.end)
            fade = row.editor.fontMetrics().lineSpacing() * FADE_LINES
            if row.editor.cursorRect(cursor).bottom() > row.editor.height() - fade:
                row.set_expanded(True)
                self._match_opened = row

    def _highlight(self) -> None:
        """Marks this note's matches in its items, the current one darker."""
        current = self._matches[self._match] if self._matches else None
        found: dict[int, list[Match]] = {}
        for match in self._matches:
            if match.note_id == self.note.id and match.item != TITLE:
                found.setdefault(match.item, []).append(match)
        for index, row in enumerate(self.rows):
            marks = []
            for match in found.get(index, []):
                mark = QTextEdit.ExtraSelection()
                mark.cursor = row.editor.textCursor()
                mark.cursor.setPosition(match.start)
                mark.cursor.setPosition(match.end, QTextCursor.KeepAnchor)
                mark.format.setBackground(css_color(self.theme.selection if match == current else self.theme.match))
                marks.append(mark)
            row.editor.setExtraSelections(marks)

    def _result_entries(self) -> list[tuple]:
        """Returns the results area's rows: each note's name, then the text around its matches."""
        notes = {note.id: note for note in self.notes_source()}
        entries, last = [], None
        for index, match in enumerate(self._matches):
            note = notes[match.note_id]
            if match.note_id != last:
                entries.append(("note", note.label() or tr("search.untitled")))
                last = match.note_id
            text = note.title if match.item == TITLE else note.items[match.item].text
            entries.append(("match", index, snippet(text, match.start, match.end)))
        return entries

    def _show_results(self) -> None:
        """Shows the matches in all notes above the find bar, or closes the area without any."""
        if not self._matches:
            self._hide_results()
            return
        self.results.setFont(self.font())
        entries = self._result_entries()
        if self.results.is_open() and entries == self.results.entries:
            self.results.set_current(self._match)
        else:
            self.results.set_entries(entries, self._match)

    def _hide_results(self) -> None:
        self.results.close_area()

    def _open_result(self, index: int) -> None:
        """Goes to a match from the results list, in this note or another."""
        match = self._matches[index]
        query = self.search_bar.field.text()
        self._hide_results()
        if match.note_id == self.note.id:
            self.open_search(query, match)
        else:
            self.searchJump.emit(match.note_id, query, match)

    # --- Menu ----------------------------------------------------------------
    def _show_menu(self) -> None:
        """Opens the note menu (tag colours, new note, pin, delete) above the More button."""
        theme = self.theme
        menu = glass_menu(theme, self)
        menu.aboutToHide.connect(menu.deleteLater)
        tags = TagPicker(theme, self.note.tint)
        tags.picked.connect(
            lambda key: (menu.close(), self._pick_custom() if key == TagPicker.CUSTOM else self.set_tint(key)))
        row = QWidgetAction(menu)
        row.setDefaultWidget(tags)
        menu.addAction(row)
        menu.addSeparator()
        menu.addAction(icons.menu_icon("plus", theme.text), tr("menu.new"), lambda: self.newNoteRequested.emit(self))
        pin = menu.addAction(icons.menu_icon("pin", theme.text, theme.tertiary),
                             tr("menu.unpin" if self.note.pinned else "menu.pin"), self.toggle_pin)
        pin.setEnabled(not self.dock.edge)
        menu.addSeparator()
        delete = menu.addAction(icons.menu_icon("trash", theme.red), tr("menu.delete"), self.request_delete)
        delete.setData("danger")
        pos = self.btn_more.mapToGlobal(QPoint(self.btn_more.width(), 0))
        menu.adjustSize()
        menu.popup(QPoint(pos.x() - menu.sizeHint().width(), pos.y() - menu.sizeHint().height() - 4))

    def _show_edit_menu(self, editor: QTextEdit | QLineEdit, pos: QPoint) -> None:
        """Opens the text menu (cut, copy, paste, select all) for editor at pos.

        Read-only text offers copy and select all only. A selection across items is cut, copied
        or pasted over as a whole.
        """
        theme, writable = self.theme, not editor.isReadOnly()
        if isinstance(editor, QTextEdit):
            text, selected, can_paste = editor.toPlainText(), editor.textCursor().hasSelection(), editor.canPaste()
        else:
            text, selected, can_paste = editor.text(), editor.hasSelectedText(), bool(QApplication.clipboard().text())
        target = self.span if self.span.active() and editor is not self.title_edit else editor
        menu = glass_menu(theme, self)
        menu.aboutToHide.connect(menu.deleteLater)
        entries = [("cut", "edit.cut", target.cut, writable and selected),
                   ("copy", "edit.copy", target.copy, selected),
                   ("paste", "edit.paste", target.paste, writable and can_paste),
                   (None, None, None, None),
                   ("select_all", "edit.select_all", lambda: (self.span.clear(), editor.selectAll()), bool(text))]
        for icon, key, slot, enabled in entries:
            if icon is None:
                menu.addSeparator()
            elif writable or icon in ("copy", "select_all"):
                menu.addAction(icons.menu_icon(icon, theme.text, theme.tertiary), tr(key), slot).setEnabled(enabled)
        menu.popup(pos)

    def set_tint(self, tint: str) -> None:
        """Sets the note's tag colour (a tag key or a hex colour) and cross-fades the glow to it."""
        self.note.tint = tint
        self._fade_glow()
        self._sync_top_bar()
        for panel in self.panels.values():
            panel.set_tint(tint)
        self._touch()

    def _pick_custom(self) -> None:
        """Opens the colour picker: any colour, previewed live, kept on Done, reverted otherwise."""
        original = self.note.tint
        popup = ColorPopup(self.theme, tag_color(original) or "#9FCBEF", self)

        def preview(hex_: str) -> None:
            self.note.tint = hex_
            if self._glow_tween is not None:
                self._glow_tween.stop()
            self._glow = self._glow_target()  # Follows the drag directly.
            self._sync_top_bar()
            self.update()

        def revert() -> None:
            self.note.tint = original
            self._fade_glow()
            self._sync_top_bar()

        popup.preview.connect(preview)
        popup.chosen.connect(self.set_tint)
        popup.cancelled.connect(revert)
        btn = self.btn_more
        popup.popup_at(btn.mapToGlobal(QPoint(btn.width() - popup.sizeHint().width(), btn.height())))

    def _sync_top_bar(self) -> None:
        """Draws the pin mark a grey step stronger over a tag glow."""
        lifted = tag_color(self.note.tint) is not None
        self.grabber.update()
        self.pin_mark.setPixmap(icons.pixmap("pin", self.theme.secondary if lifted else self.theme.tertiary, 13))

    def _glow_target(self) -> QColor:
        """Returns the top-edge colour of the tag glow for the current tint.

        An untagged note gets the current colour made fully transparent, so a cross-fade to or
        from "none" only changes the alpha.
        """
        glow = glow_color(self.theme, tag_color(self.note.tint))
        if glow is None:
            clear = QColor(getattr(self, "_glow", QColor(0, 0, 0)))
            clear.setAlpha(0)
            return clear
        return QColor(glow)

    def _fade_glow(self) -> None:
        """Cross-fades the glow from its current colour to the target for the current tint."""
        if self._glow_tween is not None:
            self._glow_tween.stop()
        start, end = QColor(self._glow), self._glow_target()
        if start.alpha() == 0:  # Fading in from nothing: keeps the hue fixed.
            start = QColor(end.red(), end.green(), end.blue(), 0)

        def step(v: float) -> None:
            self._glow = QColor(*(round(x + (y - x) * v) for x, y in zip(start.getRgb(), end.getRgb())))
            self.update()

        self._glow_tween = motion.Tween(self, GLOW_MS, step)
        self._glow_tween.start()

    def flash(self) -> None:
        """Pulses the outline briefly, so a note raised from the tray list is easy to spot."""
        if self._flash_tween is not None:
            self._flash_tween.stop()

        def step(v: float) -> None:
            self._flash = math.sin(math.pi * v) ** 2  # Eases in and out.
            self.update()

        self._flash_tween = motion.Tween(self, FLASH_MS, step, easing=QEasingCurve.Linear)
        self._flash_tween.start()

    def set_text_scale(self, scale: float) -> None:
        """Scales the note's text (title, items, due dates, hint); icons and toolbar stay put."""
        self.text_scale = scale
        self.title_edit.set_text_scale(scale)
        for row in self.rows:
            row.set_text_scale(scale)
        self._scale_hint()
        self._update_placeholder()
        for panel in self.panels.values():
            panel.set_text_scale(scale)

    def _scale_hint(self) -> None:
        """Sizes the empty-note hint's font to the body size times the text scale."""
        font = QFont(self.placeholder.font())
        font.setPointSizeF(BODY_PT * self.text_scale)
        self.placeholder.setFont(font)
        self.placeholder_edit.setFont(font)

    def bring_to_front(self) -> None:
        """Shows the note above other apps' windows.

        Works from a tray click, when this app is not in the foreground. Pinned notes stay on top.
        """
        self.showNormal()
        self.raise_()
        win_effects.bring_to_front(int(self.winId()), self.note.pinned)

    def toggle_pin(self) -> None:
        """Toggles whether the note stays on top of other windows."""
        self.set_pinned(not self.note.pinned)
        for panel in self.panels.values():
            panel.set_pinned(self.note.pinned)
        self._touch()

    def set_pinned(self, pinned: bool) -> None:
        """Keeps the window on top of other windows, or not."""
        self.note.pinned = pinned
        self.overrideWindowFlags(self._window_flags())
        win_effects.set_topmost(int(self.winId()), pinned)
        self.update_pin_mark()
        self.pinnedChanged.emit(pinned)

    def update_pin_mark(self) -> None:
        """Fades the pin mark in or out: it shows while the note stays on top."""
        shown = self.note.pinned or bool(self.dock.edge)
        if shown == self._pin_shown:
            return
        self._pin_shown = shown
        if self._pin_tween is not None:
            self._pin_tween.stop()
        if not self.isVisible():
            self._pin_fx.set(1.0 if shown else 0.0)
            self.pin_mark.setVisible(shown)
            return
        start = self._pin_fx.opacity()
        self.pin_mark.setVisible(True)

        def step(v: float) -> None:
            self._pin_fx.set(start + ((1.0 if shown else 0.0) - start) * v)

        def done() -> None:
            self.pin_mark.setVisible(shown)

        self._pin_tween = motion.Tween(self, motion.POP_IN_MS, step, done)
        self._pin_tween.start()

    def request_delete(self) -> None:
        """Deletes an empty note at once; otherwise asks for confirmation in the bottom bar."""
        if self.note.is_empty():
            self.deleteRequested.emit(self)
        else:
            self._switch_bar(self.bottom.widget(1))

    # --- Window events -------------------------------------------------------
    def _hand_over(self) -> None:
        super()._hand_over()
        self.dock.settle()

    def paintEvent(self, _):
        """Paints the glass fill, tag glow, flash highlight and border within the outline."""
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        path = self.paint_glass(p)
        if self._glow.alpha():
            grad = QLinearGradient(0, 0, 0, GLOW_HEIGHT)
            for i in range(9):  # Quadratic falloff leaves no visible line where the wash ends.
                stop = i / 8
                color = QColor(self._glow)
                color.setAlphaF(self._glow.alphaF() * (1 - stop) ** 2)
                grad.setColorAt(stop, color)
            p.fillPath(path, grad)
        if self._flash:
            level = self._flash
            hi = QColor(self.theme.text)
            hi.setAlphaF(0.07 * level)
            p.fillPath(path, hi)
            hi.setAlphaF(0.55 * level)
            p.setPen(QPen(hi, 1.5))
            p.drawPath(path)
        p.setPen(QPen(css_color(self.theme.border), WINDOW_BORDER))
        p.drawPath(path)

    def _edges_at(self, pos: QPoint) -> Qt.Edge:
        """Returns the window edges a press at pos would resize; corners have a larger zone.

        Hidden notes do not resize, nor do docked notes on their screen-edge side.
        """
        if self.dock.is_hidden():
            return Qt.Edge(0)
        edges = self._edges_in_zone(pos)
        return edges & ~self._DOCK_SIDE.get(self.dock.edge, Qt.Edge(0))

    _DOCK_SIDE = {"left": Qt.LeftEdge, "right": Qt.RightEdge, "top": Qt.TopEdge}

    def _edges_in_zone(self, pos: QPoint) -> Qt.Edge:
        """Returns the edges whose resize zone pos lies in."""
        x, y, w, h = pos.x(), pos.y(), self.width(), self.height()
        near_l, near_r = x <= CORNER, x >= w - CORNER
        near_t, near_b = y <= CORNER, y >= h - CORNER
        edges = Qt.Edge(0)
        if x <= EDGE or (near_l and (near_t or near_b)):
            edges |= Qt.LeftEdge
        elif x >= w - EDGE or (near_r and (near_t or near_b)):
            edges |= Qt.RightEdge
        if y <= EDGE - 3 or (near_t and (near_l or near_r)):
            edges |= Qt.TopEdge
        elif y >= h - EDGE or (near_b and (near_l or near_r)):
            edges |= Qt.BottomEdge
        return edges

    _CURSORS = {
        Qt.LeftEdge: Qt.SizeHorCursor,
        Qt.RightEdge: Qt.SizeHorCursor,
        Qt.TopEdge: Qt.SizeVerCursor,
        Qt.BottomEdge: Qt.SizeVerCursor,
        Qt.LeftEdge | Qt.TopEdge: Qt.SizeFDiagCursor,
        Qt.RightEdge | Qt.BottomEdge: Qt.SizeFDiagCursor,
        Qt.RightEdge | Qt.TopEdge: Qt.SizeBDiagCursor,
        Qt.LeftEdge | Qt.BottomEdge: Qt.SizeBDiagCursor,
    }

    def mouseMoveEvent(self, e):
        """Shows a resize cursor over the edges and corners."""
        self._show_resize_cursor(e.position().toPoint())
        super().mouseMoveEvent(e)

    def enterEvent(self, e):
        """Shows a resize cursor if the cursor comes in over an edge or a corner."""
        self._show_resize_cursor(self.mapFromGlobal(QCursor.pos()))
        super().enterEvent(e)

    def _show_resize_cursor(self, pos: QPoint) -> None:
        """Sets the resize cursor for the edges at pos, or the default cursor away from them."""
        cursor = self._CURSORS.get(self._edges_at(pos))
        if cursor is None:
            self.unsetCursor()
            self._cursor_watch.stop()
        else:
            self.setCursor(cursor)
            self._cursor_watch.start()  # Unsets it once the cursor is off the edges.

    def _check_resize_cursor(self) -> None:
        """Drops the resize cursor once the cursor has left the edges."""
        pos = self.mapFromGlobal(QCursor.pos())
        if not self.rect().contains(pos) or not self._edges_at(pos):
            self.unsetCursor()
            self._cursor_watch.stop()

    def mousePressEvent(self, e):
        """Starts a system resize when the left button is pressed on an edge or corner."""
        if e.button() == Qt.LeftButton:
            edges = self._edges_at(e.position().toPoint())
            if edges and self.windowHandle():
                self.windowHandle().startSystemResize(edges)
                return
        super().mousePressEvent(e)

    def mouseDoubleClickEvent(self, e):
        """Enters editing mode, adding a first text row to an empty note."""
        if not self.editing:
            self.set_editing(True)
        if not self.rows:
            self.add_item("text")
        super().mouseDoubleClickEvent(e)

    @override
    def leaveEvent(self, e):
        self.unsetCursor()
        super().leaveEvent(e)

    def eventFilter(self, obj, ev):
        """Updates hover whenever the content's layout moves its rows; sends Ctrl+Z and Ctrl+Y to the note's history."""
        if obj is self.content and ev.type() in (QEvent.Resize, QEvent.LayoutRequest):
            self._hover_check.start()
            self.header_glass.update()
        elif obj is self.scroll and ev.type() in (QEvent.Move, QEvent.Resize):
            self.header_glass.place()
        elif ev.type() == QEvent.ShortcutOverride and (ev.matches(QKeySequence.Undo) or ev.matches(QKeySequence.Redo)):
            ev.ignore()  # The note's undo, not the editor's own.
            return True
        return super().eventFilter(obj, ev)

    @override
    def event(self, e):
        if e.type() == QEvent.DevicePixelRatioChange:  # Moved to a screen of another scaling.
            self._update_placeholder()
        return super().event(e)

    @override
    def moveEvent(self, e):
        super().moveEvent(e)
        self.dock.window_moved()
        self._sync_geometry()

    @override
    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.body.setGeometry(QRect(self.content_shift, self.size()))
        self._sync_geometry()
        self.results.max_height = max(self.RESULTS_MIN, round(self.height() * self.RESULTS_SHARE))

    def set_content_shift(self, shift: QPoint) -> None:
        """Draws the note moved by shift within its window, cut off at the window's edges.

        Widgets with a graphics effect are redrawn at their new place.
        """
        self.content_shift = QPoint(shift)
        self.body.move(shift)
        for widget in self.body.findChildren(QWidget):
            if widget.graphicsEffect() is not None:
                widget.update()
        self.update()

    def _sync_geometry(self) -> None:
        """Copies the window geometry into the note and emits changed if it differs.

        Skipped while docked: the dock keeps the slid-out position in the note.
        """
        if self.dock.edge:
            return
        geo = self.geometry()
        if (geo.x(), geo.y(), geo.width(), geo.height()) != (self.note.x, self.note.y, self.note.w, self.note.h):
            self.note.x, self.note.y, self.note.w, self.note.h = geo.x(), geo.y(), geo.width(), geo.height()
            self.changed.emit()

    def _other_notes(self) -> list["NoteWindow"]:
        """Returns the other notes to snap to."""
        return [win for win in QApplication.topLevelWidgets()
                if isinstance(win, NoteWindow) and win is not self and win.isVisible()]

    def _snap(self, rect: wintypes.RECT) -> None:
        """Snaps the drag rect proposed by WM_MOVING; a hidden note snapped to slides out."""
        from .image_view import snap_rects  # At call time: image_view's menu imports menus.

        notes = [(win, win.dock.snap_rect()) for win in self._other_notes()]
        notes = [(win, note_rect) for win, note_rect in notes if note_rect is not None]
        notes += [(None, picture) for picture in snap_rects()]
        self._snap_move.place(rect, [note_rect for _, note_rect in notes],
                              [win.dock.snap_alignment() if win else None for win, _ in notes])
        index = self._snap_move.snapped_to()
        self._show_snap_target(notes[index][0] if index is not None else None)
        self.dock.follow_drag(self._hide_edge(), self._snap_move.stuck())

    def _click_shows_other_window(self) -> bool:
        """Returns whether a click at the cursor brings another, already shown window to the front.

        That is a picture whose enlarged view is open, or an item shown in its own panel.
        """
        from .image_view import shown_view  # At call time: image_view's menu imports menus.

        pos = QCursor.pos()
        for row in self.rows:
            if row.linked and row.rect().contains(row.mapFromGlobal(pos)):
                panel = self.panels.get(row.item.id)
                return panel is not None and panel.isVisible()
            viewport = row.editor.viewport()
            at = viewport.mapFromGlobal(pos)
            source = row.editor.image_at(at) if viewport.rect().contains(at) else None
            if source:
                return shown_view(self, source) is not None
        return False

    def _hide_edge(self) -> str:
        """Returns the edge letting go hides the note in, or "".

        That is the edge the note is pushed into or, while it is snapped to a docked note, that
        note's edge; none once Esc has cancelled the drag.
        """
        pushed = self._snap_move.pushed()
        if pushed is not None:
            return pushed.edge
        if self._snap_target is not None and not self._snap_move.cancelled:
            return self._snap_target.dock.edge
        return ""

    def _show_snap_target(self, target: "NoteWindow | None") -> None:
        """Keeps the note snapped to slid out while it is the target."""
        if target is self._snap_target:
            return
        if self._snap_target is not None:
            self._snap_target.dock.hold_for_snap(False)
        self._snap_target = target
        if target is not None:
            target.dock.hold_for_snap(True)

    def nativeEvent(self, event_type, message):
        """Snaps the note while it is dragged and docks it when the drag ends.

        The messages behind the glass are left to GlassWindow.
        """
        exit_move = False
        if event_type == b"windows_generic_MSG" or event_type == "windows_generic_MSG":
            msg = wintypes.MSG.from_address(int(message))
            if msg.message == win_effects.WM_MOUSEACTIVATE and self._click_shows_other_window():
                # That window comes to the front; the note would first cover it, a flicker.
                return True, win_effects.MA_NOACTIVATE
            if msg.message == win_effects.WM_ENTERSIZEMOVE:
                self._moved = False
                self._snap_move.begin()
                self.dock.drag_started()
            if msg.message == win_effects.WM_MOVING:
                self._moved = True
                self._snap(wintypes.RECT.from_address(msg.lParam))
                return True, 1
            if msg.message == win_effects.WM_EXITSIZEMOVE:
                exit_move = True
                self._snap_move.stop()
                edge = self._hide_edge()
                self._show_snap_target(None)
                self.dock.drag_finished(self._moved, self._snap_move.stuck(), edge)
        result = super().nativeEvent(event_type, message)
        if exit_move:
            self._sync_geometry()
        return result
