"""Undo and redo for one note, without any UI.

The history holds snapshots of a note's content: its title and its items with their text, kind,
done state and due time, in order. Typing in one place (an item, or the title) joins the step
before it until the typing pauses for MERGE_S seconds. Items without text are left out.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, replace

from .models import Item, Note

LIMIT = 200  # Steps kept per note.
MERGE_S = 1.0  # A pause in typing longer than this starts a new step.


@dataclass(frozen=True)
class ItemState:
    """An item as the history keeps it."""

    id: str
    type: str
    text: str
    done: bool
    due: str | None

    @classmethod
    def of(cls, item: Item) -> ItemState:
        """Returns the state of item."""
        return cls(item.id, item.type, item.text, item.done, item.due)

    def apply_to(self, item: Item | None) -> Item:
        """Gives item this state's fields and returns it, or returns a new item if item is None."""
        if item is None:
            return Item(type=self.type, text=self.text, done=self.done, due=self.due, id=self.id)
        item.type, item.text, item.done, item.due = self.type, self.text, self.done, self.due
        return item


@dataclass(frozen=True)
class State:
    """A note's content at one point in its history."""

    title: str
    items: tuple[ItemState, ...]

    @classmethod
    def of(cls, note: Note) -> State:
        """Returns the state of note, leaving out empty items."""
        return cls(note.title, tuple(ItemState.of(item) for item in note.items if item.text.strip()))


def typed_in(before: State, after: State) -> str | None:
    """Returns where the text changed between two states if that is all that changed: an item id or "title"."""
    if before.title != after.title:
        return "title" if before.items == after.items else None
    if [item.id for item in before.items] != [item.id for item in after.items]:
        return None
    changed = [b for a, b in zip(before.items, after.items) if a != b]
    if len(changed) != 1:
        return None
    old = next(a for a in before.items if a.id == changed[0].id)
    return changed[0].id if replace(old, text=changed[0].text) == changed[0] else None


class History:
    """A note's undo history: a list of states and the position of the current one.

    Each state carries a tag saying what led to it: where typing happened, "delete" for a deleted
    item, or "" for anything else.
    """

    def __init__(self, state: State, clock=time.monotonic):
        """Starts the history at one state.

        Args:
            state: The state to start from.
            clock: Returns the time in seconds; typing within a pause joins one step.
        """
        self._states: list[tuple[State, str]] = [(state, "")]
        self._at = 0
        self._clock = clock
        self._last = clock()

    @property
    def current(self) -> State:
        """The state at the current point in the history."""
        return self._states[self._at][0]

    def tag(self) -> str:
        """Returns the tag of the current state."""
        return self._states[self._at][1]

    def record(self, state: State, tag: str = "") -> bool:
        """Adds state as the newest step, or joins it to typing just before; returns whether anything changed.

        Typing joins when it happens in the same place as the current step's, without a pause.
        A new step drops the steps that were undone.
        """
        if state == self.current:
            return False
        now = self._clock()
        typed = typed_in(self.current, state)
        joins = (not tag and typed is not None and self._at > 0 and self.tag() == "type:" + typed
                 and now - self._last <= MERGE_S)
        self._last = now
        if typed is not None and not tag:
            tag = "type:" + typed
        if joins:
            self._states[self._at] = (state, tag)
            return True
        del self._states[self._at + 1:]
        self._states.append((state, tag))
        if len(self._states) > LIMIT + 1:
            del self._states[0]
        self._at = len(self._states) - 1
        return True

    def reset(self, state: State) -> None:
        """Takes state as the current one without a step, e.g. after a change made outside the note."""
        self._states[self._at] = (state, self.tag())

    def can_undo(self) -> bool:
        """Returns whether there is a step to undo."""
        return self._at > 0

    def can_redo(self) -> bool:
        """Returns whether there is an undone step to redo."""
        return self._at < len(self._states) - 1

    def undo(self) -> State | None:
        """Steps back and returns the state to show, or None at the oldest."""
        if not self.can_undo():
            return None
        self._at -= 1
        self._last = float("-inf")  # Typing after an undo starts a new step.
        return self.current

    def redo(self) -> State | None:
        """Steps forward again and returns the state to show, or None at the newest."""
        if not self.can_redo():
            return None
        self._at += 1
        self._last = float("-inf")
        return self.current

    def next_undo_tag(self) -> str:
        """Returns the tag of the step that undo would take back, or "" if there is none."""
        return self.tag() if self.can_undo() else ""
