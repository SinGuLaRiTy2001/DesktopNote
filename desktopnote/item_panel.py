"""An item of a note, open in a glass panel of its own."""
from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QToolButton, QWidget

from . import icons
from .controls import bar_button
from .history import State
from .i18n import tr
from .items import ItemRow
from .models import Item, Note
from .note_window import MIN_SIZE, NoteWindow


class ItemPanel(NoteWindow):
    """A window showing one item of a note, opened by dragging the item out of the note.

    It looks and works like its note, tag colour, scrolling, search, editing and undo included,
    but has no title and only two buttons: Edit and Merge Back. The item stays in the note, which
    shows it as a link to the panel. The panel's geometry is kept in Item.panel.

    Signals:
        mergeRequested: Merging the item back into its note was requested; carries this panel.

    Attributes:
        owner: The note window the item belongs to.
        item: The item shown.
    """

    KEEPS_EMPTY = True

    mergeRequested = Signal(object)

    def __init__(self, owner: NoteWindow, item: Item):
        self.owner, self.item = owner, item
        x, y, w, h = item.panel
        note = Note(x=x, y=y, w=w, h=h, tint=owner.note.tint, pinned=owner.note.pinned, items=[item], id=item.id)
        super().__init__(note, owner.theme, owner.soon_minutes, owner.text_scale)
        self.notes_source = lambda: self.owner.notes_source()

    # --- UI ------------------------------------------------------------------
    def _build_toolbar(self) -> QWidget:
        """Builds the note's toolbar with Edit and Merge Back as its only buttons."""
        bar = super()._build_toolbar()
        for button in (*self._add_buttons, self.btn_more):
            button.hide()
        self._add_buttons, self._add_fx = [], []
        self.btn_merge = bar_button(QToolButton(self), lambda: self.mergeRequested.emit(self))
        bar.layout().addWidget(self.btn_merge)
        return bar

    def _fit_minimum_width(self) -> None:
        self.setMinimumWidth(MIN_SIZE.width())

    def retranslate(self) -> None:
        super().retranslate()
        self.btn_merge.setToolTip(tr("panel.merge"))

    def apply_theme(self, theme) -> None:
        super().apply_theme(theme)
        self.btn_merge.setIcon(icons.icon("panel_merge", theme.secondary))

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
        return row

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
    def _hide_edge(self) -> str:
        return ""  # Panels do not hide at screen edges.

    def _sync_geometry(self) -> None:
        super()._sync_geometry()
        note = self.note
        self.item.panel = [note.x, note.y, note.w, note.h]
