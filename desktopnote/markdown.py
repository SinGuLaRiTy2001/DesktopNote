"""Markdown in item text: where its marks and styled runs are, line by line.

Items store plain Markdown. The editor styles it in place (see md_edit.py), so every position in
the text stays the same and search, selection and undo work on the text as typed.

Text items take the full syntax: headings (#, ##, ###), bullet and numbered lists, quotes (>),
fenced code (```), images (``![text](path)`` alone on a line), and the inline styles. To-dos and
reminders take the inline styles only: **bold**, *italic*, ~~strike~~, `code`,
[links](https://...) and bare web addresses.
"""
from __future__ import annotations

import re
from typing import NamedTuple

FENCE = "```"


class Span(NamedTuple):
    """A run of a line with one role.

    Attributes:
        start: Index of the run's first character in the line.
        end: Index after its last character.
        role: "mark" (syntax to show faint), "bold", "italic", "strike", "code", "link",
            "h1", "h2", "h3", "quote", "bullet" (a list's marker) or "fence" (fenced code).
            An image's line is all "mark": the picture shows in its place.
    """

    start: int
    end: int
    role: str


class Line(NamedTuple):
    """A parsed line.

    Attributes:
        spans: Its marks and styled runs.
        fence: The backticks of the fence still open after it, or 0.
        boxed: Whether it belongs in a code block's box: fenced code, or its fences.
        bare: Whether it is a fence without code.
    """

    spans: list[Span]
    fence: int = 0
    boxed: bool = False
    bare: bool = False


_HEADING = re.compile(r"(#{1,3}) +")
_QUOTE = re.compile(r"> ?")
_BULLET = re.compile(r"( *)([-*+]) +")
_NUMBER = re.compile(r"( *)(\d{1,9})([.)]) +")

_IMAGE = re.compile(r"\s*!\[[^\]\n]*\]\(([^)\s]+)\)\s*")
_CODE = re.compile(r"(?<!`)(`+)(?!`)(.+?)(?<!`)\1(?!`)")
_TICKS = re.compile(FENCE + "`*")
# What may follow an opening fence unseen: a language ("python", "c++") or R's "{r}".
_LANGUAGE = re.compile(r"\s*(?:\w[\w+#.:/-]*|\{\.?\w+\})?\s*")
_MARKER = re.compile(r" *(?:[-*+]|\d{1,9}[.)]|>) *")
_LINK = re.compile(r"\[([^\]\n]+)\]\(([^)\s]+)\)")
_URL = re.compile(r"https?://[^\s<>()\[\]]+[^\s<>()\[\].,;:!?'\"]")
# A closing mark may follow a space ("**Hello **"); an opening one must not, so "a ** b" stays plain.
_BOTH = re.compile(r"(\*\*\*|___)(?=\S)(.+?)\1")
_STRONG = re.compile(r"(\*\*|__)(?=\S)(.+?)\1")
_STRIKE = re.compile(r"(~~)(?=\S)(.+?)\1")
# Underscores mark italics only at word edges, so snake_case stays plain.
_EMPHASIS = re.compile(r"(\*)(?=[^\s*])(.+?)(?<=[^\s*])\*|(?<!\w)(_)(?=[^\s_])(.+?)(?<=[^\s_])_(?!\w)")


def inline_spans(line: str, offset: int = 0) -> list[Span]:
    """Returns the inline styles of a line: code, links, bold, strike and italic, with their marks.

    Code and link text is not parsed further. Styles may nest (bold inside a link, italic inside
    bold), so spans can overlap.

    Args:
        line: The text to parse.
        offset: Added to every position, for a line parsed after a block marker.
    """
    spans: list[Span] = []
    taken = [False] * len(line)  # Characters inside code or link targets: no styles inside.

    def free(start: int, end: int) -> bool:
        return not any(taken[start:end])

    def take(start: int, end: int) -> None:
        taken[start:end] = [True] * (end - start)

    for m in _CODE.finditer(line):
        ticks = len(m.group(1))
        spans += [Span(m.start(), m.start() + ticks, "mark"), Span(m.start() + ticks, m.end() - ticks, "code"),
                  Span(m.end() - ticks, m.end(), "mark")]
        take(m.start(), m.end())
    for m in _LINK.finditer(line):
        if not free(m.start(), m.end()):
            continue
        spans += [Span(m.start(), m.start() + 1, "mark"), Span(m.start(1), m.end(1), "link"),
                  Span(m.end(1), m.end(), "mark")]
        take(m.end(1), m.end())  # The text between [ and ] may still carry styles.
    for m in _URL.finditer(line):
        if free(m.start(), m.end()):
            spans.append(Span(m.start(), m.end(), "link"))
            take(m.start(), m.end())
    marks = [False] * len(line)  # Characters already used as a style's marks.
    for pattern, role in ((_BOTH, "bold italic"), (_STRONG, "bold"), (_STRIKE, "strike"), (_EMPHASIS, "italic")):
        width = {"bold italic": 3, "italic": 1}.get(role, 2)
        pos = 0
        while m := pattern.search(line, pos):
            inner_start, inner_end = m.start() + width, m.end() - width
            if not free(m.start(), m.end()) or any(marks[m.start():inner_start] + marks[inner_end:m.end()]):
                pos = m.start() + 1  # Inside code or a link target, or its marks belong to another style.
                continue
            pos = m.end()
            marks[m.start():inner_start] = marks[inner_end:m.end()] = [True] * width
            spans += [Span(m.start(), inner_start, "mark"), Span(inner_end, m.end(), "mark")]
            spans += [Span(inner_start, inner_end, part) for part in role.split()]
    if offset:
        spans = [Span(s.start + offset, s.end + offset, s.role) for s in spans]
    return sorted(spans)


def line_spans(line: str, full: bool = True, fence: int = 0) -> Line:
    """Returns the spans of one line, and how it stands to fenced code.

    Nothing but a language name is taken as part of a fence: code or text on the same line shows.

    Args:
        line: The line, without its line break.
        full: Whether block syntax (headings, lists, quotes, fences) applies; else inline only.
        fence: The backticks of the fence open before the line, or 0.
    """
    if not full:
        return Line(inline_spans(line))
    ticks = [m for m in _TICKS.finditer(line) if len(m.group()) >= fence]
    first = ticks[0] if ticks else None
    before, after = (line[:first.start()], line[first.end():]) if first else (line, "")
    if fence:
        if len(ticks) == 1 and not after.strip():  # Closes here, perhaps after the last of the code.
            return _code_line(line, 0, first.start(), 0)
        if len(ticks) == 1 and not before.strip() and after[0].isspace():  # Text after the closing fence.
            start = len(line) - len(after.lstrip())
            return Line([Span(0, start, "mark")] + inline_spans(line[start:], start))
        return _code_line(line, 0, len(line), fence)
    if first and not before.strip():
        width = len(first.group())
        if len(ticks) == 1:
            start = len(line) if _LANGUAGE.fullmatch(after) else first.end()
            return _code_line(line, start, len(line), width)
        if len(ticks) == 2 and len(ticks[1].group()) == width and not line[ticks[1].end():].strip():
            return _code_line(line, first.end(), ticks[1].start(), 0)  # All on one line.
    elif len(ticks) == 1 and (not after.strip() or _MARKER.fullmatch(before) and _LANGUAGE.fullmatch(after)):
        spans = line_spans(before).spans + [Span(first.start(), len(line), "mark")]
        return Line(spans, len(first.group()))  # The code starts on the next line.
    if image_source(line):
        return Line([Span(0, len(line), "mark")])
    if m := _HEADING.match(line):
        role = "h" + str(len(m.group(1)))
        spans = [Span(0, m.end(), "mark")]
        if m.end() < len(line):
            spans.append(Span(m.end(), len(line), role))
        return Line(spans + inline_spans(line[m.end():], m.end()))
    if m := _QUOTE.match(line):
        spans = [Span(0, m.end(), "mark")]
        if m.end() < len(line):
            spans.append(Span(m.end(), len(line), "quote"))
        return Line(spans + inline_spans(line[m.end():], m.end()))
    if m := _BULLET.match(line) or _NUMBER.match(line):
        marker = len(m.group(1))
        return Line([Span(marker, m.end(), "bullet")] + inline_spans(line[m.end():], m.end()))
    return Line(inline_spans(line))


def _code_line(line: str, start: int, end: int, fence: int) -> Line:
    """Returns a line in a code box with its code from start to end and marks around it."""
    if not line[start:end].strip() and (start > 0 or end < len(line)):
        return Line([Span(0, len(line), "mark")], fence, boxed=True, bare=True)
    spans = [Span(0, start, "mark"), Span(start, end, "fence"), Span(end, len(line), "mark")]
    return Line([s for s in spans if s.start < s.end], fence, boxed=True)


def list_prefix(line: str) -> str | None:
    """Returns the marker that continues a list line on the next line, or None.

    A bullet repeats ("- "), a number counts up ("2. "), with the same indent.
    """
    if m := _BULLET.match(line):
        return m.group(0)
    if m := _NUMBER.match(line):
        return f"{m.group(1)}{int(m.group(2)) + 1}{m.group(3)} "
    return None


def marker_length(line: str) -> int:
    """Returns the length of the list marker that starts a line, or 0."""
    m = _BULLET.match(line) or _NUMBER.match(line)
    return m.end() if m else 0


def block_length(line: str) -> int:
    """Returns the length of the heading, quote or list marker that starts a line, or 0."""
    m = _HEADING.match(line) or _QUOTE.match(line)
    return m.end() if m else marker_length(line)


def plain(text: str) -> str:
    """Returns the text with its Markdown marks removed, for labels such as the tray menu's."""
    lines, fence = [], 0
    for line in text.splitlines():
        spans, fence, *_ = line_spans(line, fence=fence)
        keep = [True] * len(line)
        for s in spans:
            if s.role in ("mark", "bullet"):  # A link's target is part of its marks.
                keep[s.start:s.end] = [False] * (s.end - s.start)
        lines.append("".join(ch for ch, k in zip(line, keep) if k))
    return "\n".join(lines)


def image_source(line: str) -> str | None:
    """Returns the path of the image a line shows, if the line is an image alone, or None."""
    m = _IMAGE.fullmatch(line)
    return m.group(1) if m else None


def link_at(line: str, column: int) -> str | None:
    """Returns the web address of the link at a column of a line, or None.

    Only http, https and mailto addresses count, so a note never opens a file or another program.
    An image's line holds no link.
    """
    if image_source(line):
        return None
    taken = [s for s in _CODE.finditer(line)]
    in_code = lambda m: any(c.start() <= m.start() < c.end() for c in taken)  # noqa: E731
    for m in _LINK.finditer(line):
        if m.start() <= column < m.end() and not in_code(m):
            target = m.group(2)
            return target if re.match(r"(https?://|mailto:)", target, re.I) else None
    for m in _URL.finditer(line):
        if m.start() <= column < m.end() and not in_code(m):
            return m.group(0)
    return None
