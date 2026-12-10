"""Finding text in notes, without any UI.

Matching ignores case. A note's title and each of its items are searched separately.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .models import Note

TITLE = -1  # Match.item for a match in the note's title.


@dataclass(frozen=True)
class Match:
    """One place where the query was found.

    Attributes:
        note_id: The note's id.
        item: Index of the item in the note, or TITLE.
        start: Start of the match in that text.
        end: End of the match in that text.
    """

    note_id: str
    item: int
    start: int
    end: int


def find(text: str, query: str) -> list[tuple[int, int]]:
    """Returns the (start, end) of every match of query in text, ignoring case and not overlapping."""
    if not query:
        return []
    return [m.span() for m in re.finditer(re.escape(query), text, re.IGNORECASE)]


def search_note(note: Note, query: str, title: bool = True) -> list[Match]:
    """Returns the matches in note, top to bottom; title=False leaves its title out."""
    texts = ([(TITLE, note.title)] if title else []) + list(enumerate(item.text for item in note.items))
    return [Match(note.id, index, start, end) for index, text in texts for start, end in find(text, query)]


def search_notes(notes: list[Note], query: str) -> list[Match]:
    """Returns the matches in every note, note by note."""
    return [match for note in notes for match in search_note(note, query)]


def snippet(text: str, start: int, end: int, width: int = 40) -> tuple[str, str, str]:
    """Returns the text around a match as (before, match, after), about width characters in all.

    Runs of whitespace become single spaces; a shortened end gets an ellipsis. The text before
    the match keeps at least a third of the room when it is long enough.
    """
    found = text[start:end]
    before = " ".join(text[:start].split()) + (" " if start and text[start - 1].isspace() else "")
    after = (" " if end < len(text) and text[end].isspace() else "") + " ".join(text[end:].split())
    before, after = before.lstrip(), after.rstrip()
    room = max(0, width - len(found))
    keep = max(room // 3, room - len(after))
    if len(before) > keep:
        before = "…" + before[len(before) - keep + 1:] if keep else ""
    keep = room - len(before)
    if len(after) > keep:
        after = after[:max(0, keep - 1)] + "…"
    return before, found, after
