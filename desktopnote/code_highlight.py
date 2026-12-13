"""Syntax colouring for fenced code in items, without any UI.

A light tokenizer for common languages, named after the opening fence (```python). It finds
comments, strings, numbers, keywords, constants, types and function names, one line at a time,
carrying block comments and multi-line strings over to the next line. Code without a known
language is left plain.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

# Token kinds, coloured by theme.CODE_COLORS.
COMMENT, STRING, NUMBER, KEYWORD, CONSTANT, TYPE, FUNCTION = (
    "comment", "string", "number", "keyword", "constant", "type", "function")

# Line states carried to the next line.
PLAIN, IN_COMMENT, IN_TRIPLE_DOUBLE, IN_TRIPLE_SINGLE = range(4)
STATES = 4


@dataclass(frozen=True)
class Language:
    """How one language is tokenized.

    Attributes:
        keywords: Words coloured as keywords.
        constants: Words coloured as constants (true, null, ...).
        types: Words coloured as types and built-ins.
        line_comment: What starts a comment that runs to the end of the line, or "".
        block_comment: The marks around a block comment, or None.
        triple_strings: Whether ''' and \"\"\" strings run over several lines (Python).
        definers: Keywords after which a name is a definition, coloured as a function.
    """

    keywords: frozenset[str]
    constants: frozenset[str] = frozenset()
    types: frozenset[str] = frozenset()
    line_comment: str = ""
    block_comment: tuple[str, str] | None = None
    triple_strings: bool = False
    definers: frozenset[str] = frozenset()


def _words(text: str) -> frozenset[str]:
    return frozenset(text.split())


_C_COMMENTS = {"line_comment": "//", "block_comment": ("/*", "*/")}
_LANGUAGES = {
    "python": Language(
        _words("and as assert async await break class continue def del elif else except finally for from global "
               "if import in is lambda match case nonlocal not or pass raise return try while with yield"),
        _words("True False None self cls"),
        _words("int float str bool list dict set tuple bytes object type len print range open super isinstance "
               "Exception ValueError TypeError KeyError"),
        line_comment="#", triple_strings=True, definers=_words("def class")),
    "javascript": Language(
        _words("async await break case catch class const continue debugger default delete do else export extends "
               "finally for from function if import in instanceof let new of return static switch throw try "
               "typeof var void while with yield interface type enum implements as"),
        _words("true false null undefined this NaN Infinity"),
        _words("Array Object String Number Boolean Promise Map Set Date Math JSON console window document "
               "string number boolean any void never unknown"),
        definers=_words("function class interface type enum"), **_C_COMMENTS),
    "c": Language(
        _words("auto break case catch class const constexpr continue default delete do else enum explicit export "
               "extern final for friend goto if inline namespace new noexcept operator override private protected "
               "public return sizeof static struct switch template this throw try typedef typename union using "
               "virtual volatile while import package interface extends implements abstract synchronized "
               "throws instanceof func fn let mut impl trait pub mod use match loop where go defer select chan "
               "range var val fun when object is in as yield async await readonly sealed record"),
        _words("true false null nullptr NULL nil None this self"),
        _words("void int long short char float double bool unsigned signed size_t string String Integer Boolean "
               "Object List Map Vec Option Result Some Ok Err i8 i16 i32 i64 u8 u16 u32 u64 f32 f64 usize isize "
               "str byte rune error uint int64 int32 auto"),
        definers=_words("class struct enum interface fn func fun trait impl record"), **_C_COMMENTS),
    "json": Language(frozenset(), _words("true false null")),
    "bash": Language(
        _words("if then else elif fi for while until do done case esac in function return local export "
               "echo cd source alias set unset exit"),
        _words("true false"), line_comment="#", definers=_words("function")),
    "powershell": Language(
        _words("if else elseif foreach for while do switch function return param begin process end try catch "
               "finally throw break continue"),
        _words("$true $false $null"), line_comment="#", definers=_words("function")),
    "sql": Language(
        _words("select from where and or not insert into values update set delete create table drop alter "
               "index view join inner left right outer on group by order having limit offset as distinct union "
               "all case when then else end primary key foreign references default is in like between exists "
               "SELECT FROM WHERE AND OR NOT INSERT INTO VALUES UPDATE SET DELETE CREATE TABLE DROP ALTER INDEX "
               "VIEW JOIN INNER LEFT RIGHT OUTER ON GROUP BY ORDER HAVING LIMIT OFFSET AS DISTINCT UNION ALL "
               "CASE WHEN THEN ELSE END PRIMARY KEY FOREIGN REFERENCES DEFAULT IS IN LIKE BETWEEN EXISTS"),
        _words("true false null TRUE FALSE NULL"),
        _words("int integer text varchar char date timestamp boolean real float numeric serial "
               "INT INTEGER TEXT VARCHAR CHAR DATE TIMESTAMP BOOLEAN REAL FLOAT NUMERIC SERIAL"),
        line_comment="--", block_comment=("/*", "*/")),
}
_ALIASES = {
    "py": "python", "python3": "python",
    "js": "javascript", "jsx": "javascript", "ts": "javascript", "tsx": "javascript", "typescript": "javascript",
    "cpp": "c", "c++": "c", "h": "c", "hpp": "c", "cs": "c", "csharp": "c", "c#": "c", "java": "c",
    "kotlin": "c", "kt": "c", "go": "c", "golang": "c", "rust": "c", "rs": "c", "swift": "c", "dart": "c",
    "sh": "bash", "shell": "bash", "zsh": "bash", "ps1": "powershell", "pwsh": "powershell",
}
_NAMES = tuple(_LANGUAGES)  # Language ids are 1 + the index here; 0 is none.

_NUMBER = re.compile(r"\b(?:0[xX][0-9a-fA-F_]+|\d[\d_]*(?:\.\d+)?(?:[eE][+-]?\d+)?)\b")
_WORD = re.compile(r"\$?[A-Za-z_][\w]*")
_STRING = {q: re.compile(q + r"(?:\\.|[^\\" + q + r"])*(?:" + q + r"|$)") for q in ("\"", "'", "`")}


def language_id(fence_info: str) -> int:
    """Returns the id of the language named after an opening fence, or 0 if it is unknown."""
    name = fence_info.strip().split(maxsplit=1)[0].lower() if fence_info.strip() else ""
    name = _ALIASES.get(name, name)
    return _NAMES.index(name) + 1 if name in _LANGUAGES else 0


def tokens(line: str, lang: int, state: int = PLAIN) -> tuple[list[tuple[int, int, str]], int]:
    """Returns the coloured tokens of one line of code, and the state the next line starts in.

    Args:
        line: The line's text.
        lang: The language id (see language_id); 0 gives no tokens.
        state: The state the line starts in, as returned for the line before.

    Returns:
        (start, end, kind) for each token, in order, and the next line's state.
    """
    if not lang:
        return [], PLAIN
    spec = _LANGUAGES[_NAMES[lang - 1]]
    out: list[tuple[int, int, str]] = []
    i, n = 0, len(line)
    if state != PLAIN:
        end_mark = {IN_COMMENT: spec.block_comment[1] if spec.block_comment else "",
                    IN_TRIPLE_DOUBLE: '"""', IN_TRIPLE_SINGLE: "'''"}[state]
        end = line.find(end_mark) if end_mark else -1
        if end < 0:
            out.append((0, n, COMMENT if state == IN_COMMENT else STRING))
            return out, state
        i = end + len(end_mark)
        out.append((0, i, COMMENT if state == IN_COMMENT else STRING))
    define = False  # The word before was a definer.
    while i < n:
        ch = line[i]
        if spec.line_comment and line.startswith(spec.line_comment, i):
            out.append((i, n, COMMENT))
            break
        if spec.block_comment and line.startswith(spec.block_comment[0], i):
            end = line.find(spec.block_comment[1], i + len(spec.block_comment[0]))
            if end < 0:
                out.append((i, n, COMMENT))
                return out, IN_COMMENT
            out.append((i, end + len(spec.block_comment[1]), COMMENT))
            i = end + len(spec.block_comment[1])
            continue
        if spec.triple_strings and line.startswith(('"""', "'''"), i):
            mark = line[i:i + 3]
            end = line.find(mark, i + 3)
            if end < 0:
                out.append((i, n, STRING))
                return out, IN_TRIPLE_DOUBLE if mark == '"""' else IN_TRIPLE_SINGLE
            out.append((i, end + 3, STRING))
            i = end + 3
            continue
        if ch in _STRING:
            m = _STRING[ch].match(line, i)
            end = m.end()
            is_key = not spec.keywords and line[end:].lstrip().startswith(":")  # A JSON key.
            out.append((i, end, CONSTANT if is_key else STRING))
            i = end
            continue
        if ch.isdigit():
            m = _NUMBER.match(line, i)
            if m:
                out.append((i, m.end(), NUMBER))
                i = m.end()
                continue
        m = _WORD.match(line, i)
        if m and (i == 0 or not (line[i - 1].isalnum() or line[i - 1] == "_")):
            word, end = m.group(), m.end()
            kind = None
            if word in spec.keywords:
                kind = KEYWORD
            elif word in spec.constants:
                kind = CONSTANT
            elif define or line[end:].lstrip().startswith("("):
                kind = FUNCTION
            elif word in spec.types:
                kind = TYPE
            if kind:
                out.append((i, end, kind))
            define = word in spec.definers
            i = end
            continue
        if ch == "@" and spec.triple_strings:  # A Python decorator.
            m = _WORD.match(line, i + 1)
            if m:
                out.append((i, m.end(), FUNCTION))
                i = m.end()
                continue
        if not ch.isspace():
            define = False
        i += 1
    return out, PLAIN
