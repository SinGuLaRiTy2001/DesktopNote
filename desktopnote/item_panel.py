"""An item of a note, open in a glass panel of its own."""
from __future__ import annotations

import math
from dataclasses import replace

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QTextEdit, QToolButton, QVBoxLayout, QWidget

from . import icons, md_edit, motion
from .compat import override
from .controls import bar_button
from .history import ItemState, State
from .i18n import tr
from .items import ItemRow
from .models import Item, Note
from .note_window import MIN_SIZE, NoteWindow
from .theme import BAR_CONTROL, Theme

# The formatting buttons: icon, tooltip key and command. Lists, code blocks and images are for text items only.
FORMATS = (
    ("bold", "format.bold", lambda edit: md_edit.toggle_inline(edit, "**")),
    ("italic", "format.italic", lambda edit: md_edit.toggle_inline(edit, "*")),
    ("strike", "format.strike", lambda edit: md_edit.toggle_inline(edit, "~~")),
    ("list", "format.list", lambda edit: md_edit.toggle_prefix(edit, "bullet")),
    ("code", "format.code", md_edit.toggle_code_block),
    ("image", "format.image", md_edit.choose_images),
    ("link", "format.link", md_edit.insert_link),
)
BLOCK_FORMATS = ("list", "code", "image")


class _EndMark(QWidget):
    """A short grey hairline under the item, marking where its text ends.

    Attributes:
        theme: The theme it takes its colour from: the drag pill's, fainter.
    """

    WIDTH, THICKNESS, ABOVE, BELOW = 32, 0.6, 12, 6  # The hairline, and the room above and below it.
    STRENGTH = 0.8  # Of the drag pill's opacity at rest.

    def __init__(self, theme: Theme, parent: QWidget):
        super().__init__(parent)
        self.theme = theme
        self.setFixedHeight(math.ceil(self.ABOVE + self.THICKNESS + self.BELOW))

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        color = QColor(self.theme.pill_shade)
        color.setAlphaF(self.theme.pill_alpha[0] * self.STRENGTH)
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        radius = self.THICKNESS / 2
        p.drawRoundedRect(QRectF((self.width() - self.WIDTH) / 2, self.ABOVE, self.WIDTH, self.THICKNESS),
                          radius, radius)


class ItemPanel(NoteWindow):
    """A window showing one item of a note, opened by dragging the item out of the note.

    It looks and works like its note, tag colour, staying on top, scrolling, search, editing and
    undo included, but has no title and only two buttons: Edit and Merge Back. While editing,
    Markdown formatting buttons rise in where the note has its add buttons. The item stays in the
    note, which shows it as a link to the panel. The panel's geometry is kept in Item.panel.

    Signals:
        mergeRequested: Merging the item back into its note was requested; carries this panel.

    Attributes:
        owner: The note window the item belongs to.
        item: The item shown.
    """

    KEEPS_EMPTY = True

    mergeRequested = Signal(object)

    def __init__(self, owner: NoteWindow, item: Item):
        """Builds the panel of an item, not shown yet.

        Args:
            owner: The note the item belongs to.
            item: The item, shared with the note; ``item.panel`` holds the panel's geometry.
        """
        self.owner, self.item = owner, item
        x, y, w, h = item.panel
        note = Note(x=x, y=y, w=w, h=h, tint=owner.note.tint, pinned=owner.note.pinned, items=[item], id=item.id,
                    dock=item.panel_dock)
        super().__init__(note, owner.theme, owner.soon_minutes, owner.text_scale)
        self.notes_source = lambda: self.owner.notes_source()

    # --- UI ------------------------------------------------------------------
    def _build_content(self, root: QVBoxLayout) -> None:
        """Builds the note's content, with a mark under the item where its text ends."""
        super()._build_content(root)
        self.end_mark = _EndMark(self.theme, self.content)
        self.content_lay.insertWidget(self.content_lay.count() - 1, self.end_mark)  # Before the stretch.
        self.scroll.verticalScrollBar().rangeChanged.connect(self._follow_end)

    def _build_toolbar(self) -> QWidget:
        """Builds the note's toolbar with Edit and Merge Back as its only buttons."""
        bar = super()._build_toolbar()
        for button in (*self._add_buttons, self.btn_more):
            button.hide()
        self._add_buttons, self._add_fx = [], []
        self._formats: list[tuple[QToolButton, str, str]] = []  # Button, icon and tooltip key.
        lay = bar.layout()
        for index, (icon, key, command) in enumerate(FORMATS):
            button = bar_button(QToolButton(self), lambda _=False, command=command: self._format(command))
            button.setFocusPolicy(Qt.NoFocus)  # The text keeps its focus and selection.
            button.hide()
            lay.insertWidget(index, button)
            self._formats.append((button, icon, key))
            if icon in BLOCK_FORMATS and self.item.type != "text":
                continue  # To-dos and reminders take inline styles only.
            fx = motion.ShiftFade(button)
            button.setGraphicsEffect(fx)
            self._add_buttons.append(button)
            self._add_fx.append(fx)
        self.btn_merge = bar_button(QToolButton(self), lambda: self.mergeRequested.emit(self))
        lay.addWidget(self.btn_merge)
        return bar

    def _fit_minimum_width(self) -> None:
        """Keeps the panel wide enough for its formatting buttons, Done and Merge Back."""
        lay = self.bottom.widget(0).layout()
        margins = lay.contentsMargins()
        count = len(self._add_buttons) + 2
        needed = (margins.left() + margins.right() + count * lay.spacing() + len(self._add_buttons) * BAR_CONTROL
                  + self.mode_slot.width() + BAR_CONTROL)
        self.setMinimumWidth(max(MIN_SIZE.width(), needed))

    @override
    def retranslate(self) -> None:
        super().retranslate()
        self.btn_merge.setToolTip(tr("panel.merge"))
        for button, _icon, key in self._formats:
            button.setToolTip(tr(key))

    @override
    def apply_theme(self, theme) -> None:
        super().apply_theme(theme)
        self.end_mark.theme = theme
        self.end_mark.update()
        self.btn_merge.setIcon(icons.icon("panel_merge", theme.secondary))
        for button, icon, _key in self._formats:
            button.setIcon(icons.icon(icon, theme.secondary))

    @staticmethod
    def _shows_title(editing: bool, title: str) -> bool:
        return False

    def set_tint(self, tint: str) -> None:
        """Takes on the note's new tag colour."""
        self.note.tint = tint
        self._fade_glow()
        self._sync_top_bar()

    # --- Item ----------------------------------------------------------------
    def _add_row(self, item: Item, index: int | None = None) -> ItemRow:
        row = super()._add_row(item, index)
        row.highlight = row.liftable = row.deletable = False  # Alone in the panel, it needs no box.
        row.editor.set_max_lines(0)  # The panel shows the whole item.
        row.editor.submit_on_enter = False  # Enter starts a new line: there is no next item to start.
        self.content_lay.removeWidget(self.end_mark)
        self.content_lay.insertWidget(self.content_lay.count() - 1, self.end_mark)  # Under the row.
        return row

    def _follow_end(self, _minimum: int, maximum: int) -> None:
        """Keeps the end in view while the last line is typed in: the end mark shows under it."""
        editor = self.focusWidget()
        if (self.editing and self.rows and editor is self.rows[0].editor
                and editor.textCursor().block() == editor.document().lastBlock()):
            self.scroll_indicator.scroll_to(maximum)

    def _go_to_state(self, state: State | None) -> None:
        """Shows the item as in state; a state without it (its text was empty) empties it."""
        if state is not None and not state.items:
            state = replace(state, items=(replace(ItemState.of(self.item), text=""),))
        super()._go_to_state(state)

    def _format(self, command) -> None:
        """Runs a formatting command on the item's text, at the end of it if it has no focus."""
        if not self.rows:
            return
        row = self.rows[0]
        editor: QTextEdit = row.editor
        if not editor.hasFocus():
            row.focus_editor()
        command(editor)

    def sync_item(self) -> None:
        """Shows a change made to the item in its note."""
        for row in self.rows:
            if row.editor.toPlainText() != row.item.text:
                row.editor.setPlainText(row.item.text)
            row.refresh()
        state = State.of(self.note)
        if state != self.history.current:
            self.history.reset(state)

    # The one item stays alone: no new items, and no moving on to others.
    def _new_after(self, row: ItemRow) -> None:
        pass

    def _insert_below(self, row: ItemRow) -> None:
        pass

    def _backspace_row(self, row: ItemRow) -> None:
        pass

    def _tab_from(self, row: ItemRow, forward: bool) -> None:
        pass

    def _show_undo(self, show: bool) -> None:
        pass  # Nothing is deleted here.

    # --- Window --------------------------------------------------------------
    def _sync_geometry(self) -> None:
        super()._sync_geometry()
        note = self.note
        self.item.panel = [note.x, note.y, note.w, note.h]
        self.item.panel_dock = note.dock
