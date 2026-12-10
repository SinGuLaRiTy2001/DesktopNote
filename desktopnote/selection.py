"""Text selection across the items of a note.

Each item has its own editor, and Qt's selection ends at an editor's edge. A drag or Shift+arrow
key that leaves an item selects on into the next ones: each item between the two ends shows its
part of the selection. Deleting it works as in one text: what is left of the first item and of
the last item join in the first item, and the items between go. Typing or pasting replaces the
selection the same way. One Ctrl+Z right after brings it all back.
"""
from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

from PySide6.QtCore import QEvent, QObject, QPoint, Qt
from PySide6.QtGui import QKeySequence, QTextCursor
from PySide6.QtWidgets import QApplication, QWidget

if TYPE_CHECKING:
    from .items import ItemRow
    from .models import Item

_MOVES = {Qt.Key_Left, Qt.Key_Right, Qt.Key_Up, Qt.Key_Down, Qt.Key_Home, Qt.Key_End, Qt.Key_PageUp,
          Qt.Key_PageDown}


class SpanSelection(QObject):
    """Keeps a text selection that spans several items of one note.

    The selection runs from an anchor to a head, each an (item row, text position) pair. While it
    spans more than one item it is "active" and handles the keys of the note's editors itself.

    Attributes:
        rows: Returns the note's rows in order.
        remove: Removes a row and its item from the note.
        insert: Puts an item back into the note at an index and returns its new row.
    """

    def __init__(self, rows: Callable[[], list[ItemRow]], remove: Callable[[ItemRow], object],
                 insert: Callable[[Item, int], ItemRow], parent: QObject):
        super().__init__(parent)
        self.rows, self.remove, self.insert = rows, remove, insert
        self._anchor: tuple[ItemRow, int] | None = None
        self._head: tuple[ItemRow, int] | None = None
        self._dragging = False
        self._shown: set[ItemRow] = set()  # Rows whose editors show a part of the selection.
        # The last deletion: the first row, its text before and its revision after, and the
        # removed items with their indices.
        self._undo: tuple[ItemRow, str, int, list[tuple[Item, int]]] | None = None
        QApplication.instance().focusChanged.connect(self._focus_changed)

    # --- Setup ---------------------------------------------------------------
    def watch(self, row: ItemRow) -> None:
        """Starts handling the mouse and keys of row's editor."""
        row.editor.installEventFilter(self)
        row.editor.viewport().installEventFilter(self)

    def active(self) -> bool:
        """Returns whether the selection spans more than one item."""
        return self._anchor is not None and self._head is not None and self._anchor[0] is not self._head[0]

    def clear(self) -> None:
        """Drops a selection that spans items, leaving the caret at its head."""
        if not self.active():
            self._anchor = self._head = None
            return
        head_row, head_pos = self._head
        for row in list(self._shown):
            if row is not head_row:
                self._set(row, None)
        self._shown.clear()
        self._anchor = self._head = None
        if head_row in self.rows():
            self._set(head_row, (head_pos, head_pos))

    # --- Ranges --------------------------------------------------------------
    def _ordered(self) -> list[tuple[ItemRow, int, int]]:
        """Returns (row, start, end) for every item the selection covers, top to bottom."""
        rows = self.rows()
        (a_row, a_pos), (h_row, h_pos) = self._anchor, self._head
        if a_row not in rows or h_row not in rows:
            return []
        first, last = sorted(((rows.index(a_row), a_pos), (rows.index(h_row), h_pos)))
        parts = []
        for i in range(first[0], last[0] + 1):
            row = rows[i]
            start = first[1] if i == first[0] else 0
            end = last[1] if i == last[0] else len(row.editor.toPlainText())
            parts.append((row, start, end))
        return parts

    @staticmethod
    def _set(row: ItemRow, span: tuple[int, int] | None) -> None:
        """Selects span (start, end) in row's editor, or clears its selection."""
        cursor = row.editor.textCursor()
        if span is None:
            cursor.clearSelection()
        else:
            cursor.setPosition(span[0])
            cursor.setPosition(span[1], QTextCursor.KeepAnchor)
        row.editor.setTextCursor(cursor)

    def _show(self) -> None:
        """Shows each item's part of the selection, or hands a one-item selection back to Qt."""
        if not self.active():
            for row in list(self._shown):
                if row is not self._anchor[0]:
                    self._set(row, None)
            self._shown.clear()
            self._set(self._anchor[0], (self._anchor[1], self._head[1]))
            return
        parts = self._ordered()
        covered = {row for row, _, _ in parts}
        for row in self._shown - covered:
            self._set(row, None)
        for row, start, end in parts:
            self._set(row, (start, end))
        self._shown = covered

    # --- Actions -------------------------------------------------------------
    def text(self) -> str:
        """Returns the selected text, one line per item."""
        return "\n".join(row.editor.toPlainText()[start:end] for row, start, end in self._ordered())

    def copy(self) -> None:
        """Copies the selected text to the clipboard."""
        QApplication.clipboard().setText(self.text())

    def delete(self) -> ItemRow | None:
        """Deletes the selected text, joining what is left of the first and last items; returns the first row.

        The items between are removed, and the caret goes where the selection began.
        """
        parts = self._ordered()
        if not parts or any(row.editor.isReadOnly() for row, _, _ in parts):
            return None
        rows = self.rows()
        (first, start, _), (last, _, end) = parts[0], parts[-1]
        before = first.editor.toPlainText()
        tail = last.editor.toPlainText()[end:]
        gone = [(row.item, rows.index(row)) for row, _, _ in parts[1:]]
        self._shown.clear()
        self._anchor = self._head = None
        cursor = first.editor.textCursor()
        cursor.setPosition(start)
        cursor.movePosition(QTextCursor.End, QTextCursor.KeepAnchor)
        cursor.insertText(tail)
        for row, _, _ in parts[1:]:
            self.remove(row)
        self._undo = (first, before, first.editor.document().revision(), gone)
        first.editor.setFocus()
        self._set(first, (start, start))
        return first

    def cut(self) -> None:
        """Copies the selected text, then clears it."""
        self.copy()
        self.delete()

    def replace(self, text: str) -> None:
        """Deletes the selected text and types text in its place."""
        first = self.delete()
        if first is not None and text:
            first.editor.insertPlainText(text)

    def paste(self) -> None:
        """Replaces the selected text with the clipboard's text."""
        self.replace(QApplication.clipboard().text())

    def _restore(self) -> bool:
        """Undoes the last deletion if its first item is unchanged since; returns whether it did."""
        undo, self._undo = self._undo, None
        if undo is None:
            return False
        first, before, revision, gone = undo
        if first not in self.rows() or first.editor.document().revision() != revision:
            return False
        cursor = QTextCursor(first.editor.document())
        cursor.select(QTextCursor.Document)
        cursor.insertText(before)
        for item, index in gone:
            self.insert(item, index)
        return True

    # --- Events --------------------------------------------------------------
    def _row_of(self, widget: QWidget) -> ItemRow | None:
        """Returns the row whose editor (or its viewport) is widget."""
        for row in self.rows():
            if widget is row.editor or widget is row.editor.viewport():
                return row
        return None

    def _at(self, pos: QPoint) -> tuple[ItemRow, int] | None:
        """Returns the item and text position under the global point pos.

        Above the first item it is the first item's start, below the last the last item's end.
        """
        rows = self.rows()
        if not rows:
            return None
        for row in rows:
            local = row.editor.viewport().mapFromGlobal(pos)
            top, bottom = row.mapToGlobal(QPoint(0, 0)).y(), row.mapToGlobal(QPoint(0, row.height())).y()
            if pos.y() < top and row is rows[0]:
                return row, 0
            if top <= pos.y() < bottom:
                return row, row.editor.cursorForPosition(local).position()
        return rows[-1], len(rows[-1].editor.toPlainText())

    def _focus_changed(self, old: QWidget | None, new: QWidget | None) -> None:
        """Clears the selection left behind in an item when another item takes the focus."""
        if old is None or new is None:
            return
        left, came = self._row_of(old), self._row_of(new)
        if left is None or came is None or left is came:
            return
        if self.active() and left in self._shown and came in self._shown:
            return
        self.clear()
        self._set(left, None)

    def eventFilter(self, obj, ev):
        kind = ev.type()
        if kind in (QEvent.MouseButtonPress, QEvent.MouseMove, QEvent.MouseButtonRelease):
            return self._mouse(obj, ev)
        if kind == QEvent.KeyPress:
            return self._key(obj, ev)
        if kind == QEvent.ShortcutOverride and self.active() and (ev.matches(QKeySequence.Copy)
                                                                 or ev.matches(QKeySequence.Cut)
                                                                 or ev.matches(QKeySequence.Paste)):
            ev.accept()  # Keeps the editor's own copy, cut and paste from running on its part.
            return True
        return False

    def _mouse(self, obj, ev) -> bool:
        row = self._row_of(obj)
        if row is None or getattr(row, "dragging", False):
            return False
        pos = ev.globalPosition().toPoint()
        kind = ev.type()
        if kind == QEvent.MouseButtonPress:
            if ev.button() == Qt.RightButton and self.active():
                return False  # Opens the text menu on the selection.
            if ev.button() == Qt.LeftButton:
                self.clear()
                self._anchor = (row, row.editor.cursorForPosition(row.editor.viewport().mapFromGlobal(pos)).position())
                self._head = self._anchor
                self._dragging = True
            return False
        if kind == QEvent.MouseButtonRelease:
            self._dragging = False
            return False
        if not self._dragging or not ev.buttons() & Qt.LeftButton or self._anchor is None:
            return False
        head = self._at(pos)
        if head is None:
            return False
        was_active = self.active()
        self._head = head
        if self.active() or was_active:
            self._show()
            return self.active()
        return False

    def _key(self, obj, ev) -> bool:
        row = self._row_of(obj)
        if row is None:
            return False
        key, mods = ev.key(), ev.modifiers()
        if ev.matches(QKeySequence.Undo) and self._undo is not None:
            return self._restore()
        if mods & Qt.ShiftModifier and not mods & (Qt.ControlModifier | Qt.AltModifier) and key in self._ARROWS:
            return self._extend(row, key)
        if not self.active():
            return False
        if key in (Qt.Key_Backspace, Qt.Key_Delete):
            self.delete()
        elif ev.matches(QKeySequence.Copy):
            self.copy()
        elif ev.matches(QKeySequence.Cut):
            self.cut()
        elif ev.matches(QKeySequence.Paste):
            self.paste()
        elif key == Qt.Key_Escape or key in _MOVES:
            self.clear()
            return key in _MOVES
        elif ev.text() and ev.text().isprintable() and not mods & (Qt.ControlModifier | Qt.AltModifier):
            self.replace(ev.text())
        else:
            return False
        return True

    _ARROWS = {Qt.Key_Up: QTextCursor.Up, Qt.Key_Down: QTextCursor.Down,
               Qt.Key_Left: QTextCursor.Left, Qt.Key_Right: QTextCursor.Right}

    def _extend(self, row: ItemRow, key: int) -> bool:
        """Moves the head with Shift+arrow; crossing an item's edge selects on into the next item.

        Within one item Qt's own selection handles the key.
        """
        rows = self.rows()
        if not self.active():
            cursor = row.editor.textCursor()
            if QTextCursor(cursor).movePosition(self._ARROWS[key]):
                return False
            self._anchor, self._head = (row, cursor.anchor()), (row, cursor.position())
        head_row, head_pos = self._head
        line = head_row.editor.textCursor()  # Up and Down follow the wrapped lines on screen.
        line.setPosition(head_pos)
        column = head_pos - line.block().position()
        index = rows.index(head_row)
        if line.movePosition(self._ARROWS[key]):
            self._head = (head_row, line.position())
        elif key in (Qt.Key_Down, Qt.Key_Right) and index + 1 < len(rows):
            nxt = rows[index + 1]
            first_line = len(nxt.editor.document().firstBlock().text())
            self._head = (nxt, min(column, first_line) if key == Qt.Key_Down else 0)
        elif key in (Qt.Key_Up, Qt.Key_Left) and index > 0:
            prev = rows[index - 1]
            end = len(prev.editor.toPlainText())
            if key == Qt.Key_Up:
                end = min(end, prev.editor.document().lastBlock().position() + column)
            self._head = (prev, end)
        else:
            return self.active()
        self._show()
        return True
