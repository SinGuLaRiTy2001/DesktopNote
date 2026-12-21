"""Formatted text on the clipboard: notes' Markdown as HTML for other apps, and their HTML as Markdown.

A copied part of an item's text comes as it shows (visible) and as Markdown of its own (part).
Only what markdown.py can show is converted: bold, italic, strikethrough, code, links, headings,
lists, quotes and code blocks. Pictures, colours, fonts and table borders are left out.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from html import escape
from html.parser import HTMLParser
from itertools import groupby
from typing import Iterator, NamedTuple

from PySide6.QtCore import QMimeData

from . import markdown
from .compat import override

# --- Clipboard -----------------------------------------------------------------
FROM_NOTE = "application/x-desktopnote"  # Holds the Markdown of text copied from a note.


def mime_data(text: str, html: str = "", source: str | None = None) -> QMimeData:
    """Returns clipboard data for text copied from a note.

    Args:
        text: The text other apps get as plain text.
        html: The same text as HTML, or "" to offer none.
        source: The Markdown a note gets, if it is not text.
    """
    data = QMimeData()
    data.setText(text)
    data.setData(FROM_NOTE, (text if source is None else source).encode())
    if html:
        data.setHtml(html)
    return data


def markdown_from(source: QMimeData, full: bool) -> str | None:
    """Returns the formatted text in clipboard data as Markdown, or None to paste its plain text as it is.

    Args:
        source: The data pasted or dropped.
        full: Whether the text goes into a text item (see from_html).
    """
    if source.hasFormat(FROM_NOTE):
        text = bytes(source.data(FROM_NOTE).data()).decode()
        as_shown = text != source.text()  # Copied without its marks.
        if full:
            return text if as_shown else None
        if as_shown:  # A to-do cannot show block marks, so only the inline styles are kept.
            text = from_html(source.html(), full) or source.text()
        return _TASK_LINE.sub("", text)
    return from_html(source.html(), full) if source.hasHtml() else None


# --- Parts of Markdown ---------------------------------------------------------
def _touched(text: str, start: int, end: int, full: bool) -> Iterator[tuple[str, int, int, int, markdown.Line]]:
    """Yields (line, first, last, fence, parsed) for the lines a part of the text reaches.

    first and last are where the part starts and ends in the line, and fence is the fence open before it.
    """
    base = fence = 0
    for line in text.split("\n"):
        if base > end:
            return
        parsed = markdown.line_spans(line, full, fence)
        if base + len(line) >= start:
            yield line, max(0, start - base), min(len(line), end - base), fence, parsed
        base, fence = base + len(line) + 1, parsed.fence


def _marks(line: str, spans: list[markdown.Span]) -> list[bool]:
    """Returns for each character of a line whether it is part of a mark."""
    marks = [False] * len(line)
    for span in spans:
        if span.role == "mark":
            marks[span.start:span.end] = [True] * (span.end - span.start)
    return marks


def visible(text: str, start: int, end: int, full: bool = True) -> str:
    """Returns a part of Markdown as it shows while it is not edited: without marks, fences and pictures.

    Args:
        text: The whole Markdown.
        start: Where the part starts.
        end: Where it ends.
        full: Whether block syntax applies (see markdown.line_spans).
    """
    lines = []
    for line, first, last, fence, parsed in _touched(text, start, end, full):
        if parsed.bare or full and not fence and markdown.image_source(line):
            continue
        marks = _marks(line, parsed.spans)
        lines.append("".join(line[i] for i in range(first, last) if not marks[i]))
    return "\n".join(lines)


def part(text: str, start: int, end: int, full: bool = True) -> str:
    """Returns a part of Markdown as Markdown of its own, with the marks of styles and fences it cuts.

    Args:
        text: The whole Markdown.
        start: Where the part starts.
        end: Where it ends.
        full: Whether block syntax applies (see markdown.line_spans).
    """
    lines, inside = [], None
    for line, first, last, fence, parsed in _touched(text, start, end, full):
        # Nothing of the line is selected; hidden marks before the position still bring it along.
        if first == last and line and (parsed.bare or not any(_marks(line, parsed.spans)[:first])):
            if not parsed.bare:
                lines.append("")
            continue
        inside = fence if inside is None else inside
        lines.append(_part_of_line(line, first, last, parsed, full))
    if inside:
        lines.insert(0, "`" * inside)
    fence = 0
    for line in lines:
        fence = markdown.line_spans(line, full, fence).fence
    return "\n".join(lines + ["`" * fence] if fence else lines)


def _part_of_line(line: str, first: int, last: int, parsed: markdown.Line, full: bool) -> str:
    """Returns a line from first to last, with the marks of the styles this cuts; marks at its ends come along."""
    marks = _marks(line, parsed.spans)
    first = 0 if all(marks[:first]) else first
    last = len(line) if all(marks[last:]) else last
    if first == 0 and last == len(line):
        return line
    if parsed.boxed:
        return "".join(line[i] for i in range(first, last) if not marks[i])
    block = markdown.block_length(line) if full and first == 0 else 0
    runs = []
    for i in range(max(first, block), last):
        if not marks[i]:
            styles = frozenset(s.role for s in parsed.spans if s.start <= i < s.end) & _TAGS.keys()
            link = any(s.role == "link" and s.start <= i < s.end for s in parsed.spans)
            runs.append(_Run(line[i], styles, (markdown.link_at(line, i) or "") if link else ""))
    joined = [_Run("".join(run.text for run in group), *key)
              for key, group in groupby(runs, key=lambda run: (run.styles, run.link))]
    return line[:min(block, last)] + _inline_markdown(joined)


# --- Markdown to HTML ----------------------------------------------------------
_TAGS = {"code": "code", "bold": "b", "italic": "i", "strike": "s"}
_TASK = re.compile(r"\[([ xX])\] ")
_TASK_LINE = re.compile(r"^(?:- \[[ x]\]|[☐☑]) ", re.M)


def to_html(text: str, full: bool = True) -> str:
    """Returns Markdown as HTML, its marks turned into formatting.

    Args:
        text: The Markdown.
        full: Whether block syntax applies (see markdown.line_spans).
    """
    out: list[str] = []
    lists: list[tuple[int, str]] = []  # The indent and tag of each open list, outermost first.
    code: list[str] | None = None  # The lines of the open code block.
    fence = 0

    def close_lists(indent: int = -1) -> None:
        while lists and lists[-1][0] > indent:
            out.append(f"</li></{lists.pop()[1]}>")

    def close_code() -> None:
        nonlocal code
        if code is not None:
            body = escape("\n".join(code))
            out.append(f'<pre style="font-family: Consolas, monospace"><code>{body}</code></pre>')
        code = None

    for line in text.split("\n"):
        was_open = fence > 0
        spans, fence, boxed, bare = markdown.line_spans(line, full, fence)
        if boxed:
            if not was_open:
                close_code()
            if code is None:
                close_lists()
                code = []
            if not bare:
                code += ["".join(line[s.start:s.end] for s in spans if s.role == "fence")]
            if not fence:
                close_code()
            continue
        close_code()
        if full and markdown.image_source(line):
            continue
        marker = markdown.marker_length(line) if full else 0
        if marker:
            indent = len(line) - len(line.lstrip(" "))
            number = re.match(r" *(\d+)", line)
            tag = "ol" if number else "ul"
            close_lists(indent)
            if lists and lists[-1] != (indent, tag) and lists[-1][0] == indent:
                out.append(f"</li></{lists.pop()[1]}>")
            if lists and lists[-1][0] == indent:
                out.append("</li>")
            else:
                lists.append((indent, tag))
                out.append(f'<ol start="{number[1]}">' if number else "<ul>")
            task = _TASK.match(line, marker)
            box = ("☐ " if task[1] == " " else "☑ ") if task else ""
            out.append("<li>" + box + _inline_html(line, spans, task.end() if task else marker))
            continue
        close_lists()
        roles = {s.role for s in spans}
        heading = next((r for r in ("h1", "h2", "h3") if r in roles), None)
        body = _inline_html(line, spans) or "<br>"
        if heading:
            out.append(f"<{heading}>{body}</{heading}>")
        elif "quote" in roles:
            out.append(f"<blockquote>{body}</blockquote>")
        else:
            out.append(f'<p style="margin: 0">{body}</p>')
    close_code()
    close_lists()
    return "".join(out)


def _inline_html(line: str, spans: list[markdown.Span], start: int = 0) -> str:
    """Returns a line from start on as HTML, without its marks."""
    roles: list[set[str]] = [set() for _ in line]
    for span in spans:
        for i in range(span.start, span.end):
            roles[i].add(span.role)
    runs = groupby((i for i in range(start, len(line)) if "mark" not in roles[i]),
                   key=lambda i: (markdown.link_at(line, i) if "link" in roles[i] else None,
                                  [role for role in _TAGS if role in roles[i]]))
    out = []
    for (link, styles), places in runs:
        piece = escape("".join(line[i] for i in places))
        for role in styles:
            piece = f"<{_TAGS[role]}>{piece}</{_TAGS[role]}>"
        out.append(f'<a href="{escape(link)}">{piece}</a>' if link else piece)
    return "".join(out)


# --- HTML to Markdown ----------------------------------------------------------
_VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
_SKIPPED = {"script", "style", "title", "noscript", "template", "button", "svg", "select", "textarea", "xml"}
_BLOCKS = {"address", "article", "aside", "blockquote", "body", "dd", "div", "dl", "dt", "fieldset", "figure",
           "figcaption", "footer", "form", "h1", "h2", "h3", "h4", "h5", "h6", "header", "html", "li", "main", "nav",
           "ol", "p", "pre", "section", "table", "tr", "ul"}
_STYLE_TAGS = {"b": "bold", "strong": "bold", "i": "italic", "em": "italic", "s": "strike", "strike": "strike",
               "del": "strike", "code": "code", "tt": "code", "kbd": "code", "samp": "code"}
_ITALIC = "\x01"  # Stands for an italic mark until its neighbours are known.
_ADDRESS = re.compile(r"(?:https?://|mailto:)\S+", re.I)


class _Run(NamedTuple):
    """Text with one set of inline styles (roles of markdown.Span) and perhaps a link."""

    text: str
    styles: frozenset[str]
    link: str


@dataclass(frozen=True)
class _State:
    """What an open element's content inherits.

    Attributes:
        styles: The inline styles.
        link: The web address it links to, or "".
        prefix: The block mark its line starts with ("# ", "> "), without list markers.
        spaces: The white-space style: "pre" and its variants keep spaces and line breaks.
        hidden: Whether it does not show.
        listed: Whether it is in a list or a table, where paragraphs have no room between them.
        numbering: Whether it is the marker Word writes out before a list line.
    """

    styles: frozenset[str] = frozenset()
    link: str = ""
    prefix: str = ""
    spaces: str = "normal"
    hidden: bool = False
    listed: bool = False
    numbering: bool = False


class _Reader(HTMLParser):
    """Turns HTML into Markdown lines (see from_html)."""

    def __init__(self, full: bool):
        super().__init__(convert_charrefs=True)
        self.full = full
        self.lines: list[str] = []
        self.formatted = False  # Whether the lines hold any Markdown.
        self.code_only = True  # Whether everything so far is preformatted text not marked as code.
        self._stack: list[tuple[str, _State]] = []
        self._state = _State()
        self._lists: list[list] = []  # Each open list's tag and next number.
        self._runs: list[_Run] = []
        self._marker = ""  # The list marker the next line starts with.
        self._gap = False  # Whether an empty line goes before the next line.
        self._break = False  # Whether the next text starts a new line.
        self._pre: list[str] | None = None  # The text of the open code block.
        self._pre_depth = 0
        self._pre_tagged = False  # Whether the open code block holds a code element.
        self._language = ""

    @override
    def handle_starttag(self, tag, attrs):
        attributes = {name: value or "" for name, value in attrs}
        if self._pre is not None:
            self._pre_tagged |= tag == "code"
            self._language = self._language or _language(attributes)
            if tag == "br":
                self._pre.append("\n")
        elif tag == "br":
            self._new_line()
        elif tag == "input" and attributes.get("type") == "checkbox" and self._marker:
            self._marker += "[x] " if "checked" in attributes else "[ ] "
        if tag in _VOID:
            return
        if tag in ("p", "li"):  # Their end tags may be left out.
            self._close_open(tag)
        state = self._inherit(tag, attributes)
        if self._pre is None and not state.hidden:
            self._start_block(tag, attributes)
        self._stack.append((tag, self._state))
        self._state = state

    @override
    def handle_endtag(self, tag):
        if not any(name == tag for name, _ in self._stack):
            return
        while True:
            name, state = self._stack.pop()
            self._end_block(name)
            self._state = state
            if name == tag:
                return

    @override
    def handle_data(self, data):
        if self._state.numbering and (number := re.match(r"\s*(\d+)[.)]", data)):
            self._marker = self._marker[:-2] + number[1] + ". "
        if self._state.hidden:
            return
        if self._pre is not None:
            self._pre.append(data)
            return
        data = data.replace("\xa0", " ")
        if self._state.spaces.startswith("pre"):
            first, *rest = data.split("\n")
            self._add(first)
            for line in rest:
                self._new_line()
                self._add(line)
        else:
            self._add(re.sub(r"\s+", " ", data))

    def finish(self) -> str:
        """Returns the Markdown read, after the last of the HTML."""
        self.close()
        while self._stack:
            self._end_block(self._stack.pop()[0])
        self._flush()
        return "\n".join(self.lines).strip("\n")

    def _close_open(self, tag: str) -> None:
        """Closes an open p or li that a new one ends, up to the list or cell around it."""
        for name, _ in reversed(self._stack):
            if name == tag:
                self.handle_endtag(tag)
                return
            if name in ("ul", "ol", "td", "th", "blockquote", "div") or (tag == "p" and name == "li"):
                return

    def _inherit(self, tag: str, attributes: dict[str, str]) -> _State:
        """Returns the state of an element's content."""
        state = self._state
        css = {name.strip().lower(): value.strip().lower() for name, _, value in
               (rule.partition(":") for rule in attributes.get("style", "").split(";"))}
        styles = set(state.styles)
        spaces = css.get("white-space", "pre" if tag == "pre" else state.spaces)
        if tag in _STYLE_TAGS and (spaces != "pre" or _STYLE_TAGS[tag] == "code"):
            styles.add(_STYLE_TAGS[tag])
        if spaces != "pre":  # Code editors colour preformatted text: their bold is no emphasis.
            weight = css.get("font-weight", "")
            if weight:
                bold = int(weight) >= 600 if weight.isdigit() else weight.startswith("bold")
                (styles.add if bold else styles.discard)("bold")
            if "font-style" in css:
                (styles.discard if css["font-style"] == "normal" else styles.add)("italic")
            if "line-through" in css.get("text-decoration", "") + css.get("text-decoration-line", ""):
                styles.add("strike")
        prefix = state.prefix
        if re.fullmatch("h[1-6]", tag):
            prefix = "#" * min(3, int(tag[1])) + " "
        elif tag == "blockquote":
            prefix = "> "
        href = attributes.get("href", "").strip()
        link = href if tag == "a" and _ADDRESS.fullmatch(href) else state.link
        numbering = state.numbering or (css.get("mso-list") == "ignore" and self._marker.endswith("- "))
        hidden = state.hidden or numbering or tag in _SKIPPED or css.get("display") == "none"
        listed = state.listed or tag in ("li", "td", "th")
        return _State(frozenset(styles), link, prefix, spaces, hidden, listed, numbering)

    def _start_block(self, tag: str, attributes: dict[str, str]) -> None:
        """Starts the line, list or code block an element opens."""
        if tag in ("td", "th"):
            if self._runs:  # Cells of a row share a line.
                self._break = False
                self._runs.append(_Run("\t", frozenset(), ""))
            return
        if tag not in _BLOCKS:
            return
        if tag in ("p", "div") and self._in_cell():
            self._break = bool(self._runs) and self._runs[-1].text != "\t"
            return
        self._flush()
        style = attributes.get("style", "").replace(" ", "").lower()
        if tag in ("ul", "ol"):
            start = attributes.get("start", "")
            self._lists.append([tag, int(start) if start.isdigit() else 1])
        elif tag == "li":
            kind = self._lists[-1] if self._lists else ["ul", 1]
            self._marker = "  " * max(0, len(self._lists) - 1) + ("- " if kind[0] == "ul" else f"{kind[1]}. ")
            kind[1] += 1
        elif tag == "p" and (word := re.search(r"mso-list:l\d+level(\d+)", style)):
            self._marker = "  " * (int(word[1]) - 1) + "- "
        elif tag == "pre" and self.full:
            self._pre, self._pre_depth, self._pre_tagged = [], len(self._stack), False
            self._language = _language(attributes)
        if tag == "p" and not self._state.listed and not re.search(r"margin(-bottom)?:0", style) \
                and not attributes.get("class", "").startswith("Mso"):
            self._gap = True

    def _end_block(self, tag: str) -> None:
        """Ends the line, list or code block an element opened; call it once it is off the stack."""
        if self._pre is not None:
            if len(self._stack) == self._pre_depth:
                self._end_code()
            return
        if tag not in _BLOCKS or self._state.hidden:
            return
        if tag in ("p", "div") and self._in_cell():
            self._break = True  # Unless the cell ends here.
            return
        if tag == "p" and not self._runs and not self._marker:
            self._gap = True  # An empty paragraph is an empty line.
        self._flush()
        if tag == "li" or (tag == "p" and not self._state.listed):
            self._marker = ""
        if tag in ("ul", "ol") and self._lists:
            self._lists.pop()

    def _in_cell(self) -> bool:
        return any(name in ("td", "th") for name, _ in self._stack)

    def _end_code(self) -> None:
        """Writes the code block just read."""
        text = "".join(self._pre or []).replace("\xa0", " ").strip("\n")
        self._pre = None
        if not text.strip():
            return
        self._space()
        longest = max((len(run) for run in re.findall("`+", text)), default=0)
        fence = "`" * max(len(markdown.FENCE), longest + 1)
        self.lines += [fence + self._language, *text.split("\n"), fence]
        self.formatted = True
        self.code_only &= not self._pre_tagged and len(self.lines) == text.count("\n") + 3

    def _add(self, text: str) -> None:
        """Adds text to the line."""
        if self._break and text.strip():
            self._new_line()
        if text and (text.strip() or self._runs):
            self._runs.append(_Run(text, self._state.styles, self._state.link))

    def _new_line(self) -> None:
        """Ends the line inside an element, an empty one included."""
        self._break = False
        if self._runs:
            self._flush()
        elif self.lines:
            self._gap = True

    def _space(self) -> None:
        """Puts the empty line before the next line if one is due; headings and code have room of their own."""
        last = self.lines[-1] if self.full and self.lines else ""
        if self._gap and last and not last.startswith(("# ", "## ", "### ", markdown.FENCE)):
            self.lines.append("")
        self._gap = False

    def _flush(self) -> None:
        """Writes the line."""
        runs, self._runs, self._break = self._runs, [], False
        heading = self._state.prefix.startswith("#")
        line = _inline_markdown([r._replace(styles=r.styles - {"bold"}) for r in runs] if heading else runs)
        if not line.strip():
            return
        self._space()
        prefix = (self._state.prefix if self.full else "") + self._marker
        plain = "".join(run.text for run in runs).strip()
        self.formatted |= bool(prefix) or line != plain
        self.code_only = False
        self.lines.append(prefix + line)
        self._marker = ""


def _language(attributes: dict[str, str]) -> str:
    """Returns the language a code element's class names ("language-python"), or ""."""
    found = re.search(r"(?:^|\s)lang(?:uage)?-([\w+#-]+)", attributes.get("class", ""))
    return found[1] if found else ""


def _inline_markdown(runs: list[_Run]) -> str:
    """Returns runs of text as one line of Markdown that markdown.inline_spans reads back alike.

    Links hold styles rather than the other way round, and code takes no other style: the parser
    reads neither inside out.
    """
    tidy: list[_Run] = []
    for run in runs:
        styles = frozenset({"code"}) if "code" in run.styles and not run.link else run.styles - {"code"}
        tidy.append(run._replace(styles=styles))
    out = []
    for link, group in groupby(tidy, key=lambda run: run.link):
        text = _styled(list(group), "code", "bold", "strike", "italic")
        label = text.strip()
        if not link or not label or re.search(r"[\[\]]", label):
            out.append(text)
            continue
        address = link.replace("(", "%28").replace(")", "%29")
        shown = label if label in (link, link.rstrip("/")) and label.startswith("http") else f"[{label}]({address})"
        out.append(text.replace(label, shown, 1))
    line = re.sub(" {2,}", " ", "".join(out)).strip(" ")
    return re.sub(f"{_ITALIC}(.+?){_ITALIC}", _italic_mark, line)


def _italic_mark(m: re.Match) -> str:
    """Returns italic text with its marks: underscores beside a bold mark, where "***" would mean both.

    Underscores do not work inside a word, so there the text stays unmarked.
    """
    around = m.string[max(0, m.start() - 1):m.start()] + m.string[m.end():m.end() + 1]
    mark = "*" if "*" not in around else "" if re.search(r"\w", around) else "_"
    return mark + m[1] + mark


def _styled(runs: list[_Run], role: str = "", *rest: str) -> str:
    """Returns runs with the marks of the styles named, the first outermost; italic's are _ITALIC."""
    if not role:
        return "".join(run.text for run in runs)
    out = []
    for on, group in groupby(runs, key=lambda run: role in run.styles):
        text = _styled(list(group), *rest)
        core = text.strip()
        if not on or not core:
            out.append(text)
            continue
        mark = {"bold": "**", "strike": "~~", "italic": _ITALIC}.get(role)
        if mark is None:  # Code: more backticks than it holds in a row.
            mark = "`" * (max((len(run) for run in re.findall("`+", core)), default=0) + 1)
        out.append(text.replace(core, mark + core + mark, 1))
    return "".join(out)


def from_html(html: str, full: bool = True) -> str | None:
    """Returns HTML as Markdown, or None if it holds no formatting a note can show.

    None also stands for text copied from a code editor, whose colours are no formatting: paste the
    plain text that comes with the HTML instead.

    Args:
        html: The HTML another app put on the clipboard.
        full: Whether headings, quotes and code blocks become Markdown too, as text items take them;
            else lists keep their markers and only the inline styles are converted.
    """
    reader = _Reader(full)
    reader.feed(html)
    text = reader.finish()
    return text if reader.formatted and not (reader.code_only and text) else None
