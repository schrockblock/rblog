#!/usr/bin/env python3
"""Turn Markdown into micron, the markup NomadNet pages use.

    python3 tools/md2micron.py post.md            # writes post.mu beside it
    python3 tools/md2micron.py post.md -o out.mu
    python3 tools/md2micron.py post.md --stdout

The post's title is taken from the front matter (`title:`), else from a
first-line `# Heading`, else from the file name. It is not repeated in the
body, because rns-blog puts the title at the top of the page itself. The
output's first line is `# title: <title>`, a micron comment that
`push_drafts.py` reads and removes.

What is converted: headings, paragraphs, bold, italic, inline code, fenced
code blocks, bullet and numbered lists (nested, with task boxes), block
quotes, horizontal rules, tables (shown as aligned plain text), links and
images. Web links become `label (address)` in plain text, because a NomadNet
browser cannot open them; links to NomadNet pages (`:/page/...` or
`<hash>:/page/...`) become real links. An image becomes `[image: alt]`.
Raw HTML is left as text.

Needs only the Python standard library.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

# How inline code is marked: a foreground colour that reads on dark and
# light themes. Change these two to restyle it (for example "`!" and "`!"
# for bold).
CODE_OPEN = "`F0a8"
CODE_CLOSE = "`f"

BULLET = "•"
QUOTE_PREFIX = "| "
LITERAL = "`="
DIVIDER = "-"
TITLE_PREFIX = "# title: "

# rns-blog shows the post title as a level-1 heading, so headings inside the
# body start one level down. Micron has three levels.
HEADING_MARKS = {1: ">>", 2: ">>", 3: ">>>", 4: ">>>", 5: ">>>", 6: ">>>"}

_PUNCT = re.escape("""!"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~""")
_ESCAPE = re.compile(r"\\([" + _PUNCT + "])")
_CODE = re.compile(r"(`+)(.+?)\1(?!`)", re.S)
_IMAGE = re.compile(r"!\[([^\]]*)\]\(\s*<?([^)\s>]*)>?(?:\s+[\"'][^\"']*[\"'])?\s*\)")
_LINK = re.compile(
    r"\[((?:[^\[\]]|\[[^\]]*\])*)\]\(\s*<?([^)\s>]*)>?(?:\s+[\"'][^\"']*[\"'])?\s*\)"
)
_AUTOLINK = re.compile(r"<((?:https?://|mailto:)[^>\s]+)>")
_BOTH = re.compile(r"(\*\*\*|___)(?=\S)(.+?)(?<=\S)\1")
_STRONG = re.compile(r"(\*\*|__)(?=\S)(.+?)(?<=\S)\1")
_EM_STAR = re.compile(r"\*(?=[^\s*])(.+?)(?<=[^\s*])\*(?!\*)")
_EM_UNDER = re.compile(r"_(?=[^\s_])(.+?)(?<=[^\s_])_(?![A-Za-z0-9_])")
_STRIKE = re.compile(r"~~(?=\S)(.+?)(?<=\S)~~")
_NOMAD_URL = re.compile(r"^(?:[0-9a-fA-F]{32})?:/(?:page|file)/")

_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
_ATX = re.compile(r"^ {0,3}(#{1,6})(?:\s+(.*?))?(?:\s+#+)?\s*$")
_SETEXT = re.compile(r"^ {0,3}(=+|-+)\s*$")
_RULE = re.compile(r"^ {0,3}([-*_])(?:\s*\1){2,}\s*$")
_QUOTE = re.compile(r"^ {0,3}>\s?(.*)$")
_ITEM = re.compile(r"^(\s*)([-*+]|\d+[.)])\s+(.*)$")
_TASK = re.compile(r"^\[([ xX])\]\s+(.*)$")
_TABLE_RULE = re.compile(r"^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$")
_BREAK = re.compile(r"<br\s*/?>", re.I)
_COMMENT = re.compile(r"<!--.*?-->", re.S)
_FRONT_TITLE = re.compile(r"^title\s*:\s*(.*)$", re.I)


def esc(text: str) -> str:
    """Text as micron shows it literally."""
    return text.replace("\\", "\\\\").replace("`", "\\`")


def plain(markdown: str) -> str:
    """Markdown inline text with its markers removed."""
    text = _IMAGE.sub(lambda m: m.group(1), markdown)
    text = _LINK.sub(lambda m: m.group(1), text)
    text = re.sub(r"\*\*\*|___|\*\*|__|~~|\*|`", "", text)
    text = re.sub(r"(?<![A-Za-z0-9])_|_(?![A-Za-z0-9])", "", text)
    return _ESCAPE.sub(lambda m: m.group(1), text).strip()


def _link(label: str, url: str) -> str:
    label_text = plain(label)
    if _NOMAD_URL.match(url):
        # A micron link ends at the first "]" and splits on backticks.
        safe = label_text.replace("`", "").replace("[", "(").replace("]", ")")
        return "`_`[" + (safe or url) + "`" + url.replace("`", "") + "]`_"
    if not url:
        return inline(label)
    shown = url[7:] if url.startswith("mailto:") else url
    if label_text in (url, shown) or not label_text:
        return esc(shown)
    return inline(label) + " (" + esc(shown) + ")"


def inline(text: str) -> str:
    """One run of Markdown inline text as micron. Every style it opens it
    also closes, so nothing leaks into the next line."""
    out = []
    i = 0
    while i < len(text):
        c = text[i]
        m = None
        piece = None
        if c == "\\":
            m = _ESCAPE.match(text, i)
            if m:
                piece = esc(m.group(1))
        elif c == "`":
            m = _CODE.match(text, i)
            if m:
                code = m.group(2).replace("\n", " ")
                if len(code) > 2 and code[0] == " " and code[-1] == " ":
                    code = code[1:-1]
                piece = CODE_OPEN + esc(code) + CODE_CLOSE
        elif c == "!":
            m = _IMAGE.match(text, i)
            if m:
                piece = esc("[image: " + (m.group(1) or m.group(2)) + "]")
        elif c == "[":
            m = _LINK.match(text, i)
            if m:
                piece = _link(m.group(1), m.group(2))
        elif c == "<":
            m = _AUTOLINK.match(text, i)
            if m:
                url = m.group(1)
                piece = esc(url[7:] if url.startswith("mailto:") else url)
        elif c == "~":
            m = _STRIKE.match(text, i)
            if m:
                piece = inline(m.group(1))
        elif c in "*_":
            inside_word = c == "_" and i > 0 and text[i - 1].isalnum()
            if not inside_word:
                m = _BOTH.match(text, i)
                if m:
                    piece = "`!`*" + inline(m.group(2)) + "`*`!"
                else:
                    m = _STRONG.match(text, i)
                    if m:
                        piece = "`!" + inline(m.group(2)) + "`!"
                    else:
                        m = (_EM_STAR if c == "*" else _EM_UNDER).match(text, i)
                        if m:
                            piece = "`*" + inline(m.group(1)) + "`*"
        if m and piece is not None:
            out.append(piece)
            i = m.end()
        else:
            out.append(esc(c))
            i += 1
    return "".join(out)


def guard(line: str) -> str:
    """Stop a text line being read as a heading, a depth reset, a comment or
    a divider, which micron decides by the first character."""
    return "\\" + line if line[:1] in (">", "<", "#", "-") else line


def _heading(level: int, text: str) -> str:
    body = inline(text)
    # A heading line that contains backtick-< is not treated as a heading.
    body = body.replace("\\`", "'")
    if body.startswith(">"):
        body = "\\" + body
    return HEADING_MARKS[level] + body


def _paragraph(lines: list[str]) -> list[str]:
    """Join soft-wrapped lines; keep hard breaks (two trailing spaces, a
    trailing backslash, or <br>)."""
    pieces = []
    current = []
    for line in lines:
        hard = line.endswith("  ") or line.endswith("\\")
        text = line.rstrip()
        if text.endswith("\\"):
            text = text[:-1]
        parts = _BREAK.split(text)
        for part in parts[:-1]:
            current.append(part.strip())
            pieces.append(" ".join(p for p in current if p))
            current = []
        current.append(parts[-1].strip())
        if hard:
            pieces.append(" ".join(p for p in current if p))
            current = []
    if current:
        pieces.append(" ".join(p for p in current if p))
    return [guard(inline(piece)) for piece in pieces if piece]


def _code_block(lines: list[str]) -> list[str]:
    shown = [("\\" + line if line == LITERAL else line) for line in lines]
    return [LITERAL, *shown, LITERAL]


def _cells(row: str) -> list[str]:
    row = row.strip()
    if row.startswith("|"):
        row = row[1:]
    if row.endswith("|") and not row.endswith("\\|"):
        row = row[:-1]
    return [plain(cell.replace("\\|", "|")) for cell in re.split(r"(?<!\\)\|", row)]


def _table(rows: list[str]) -> list[str]:
    """A table as aligned plain text inside a literal block."""
    table = [_cells(row) for i, row in enumerate(rows) if i != 1]
    columns = max(len(row) for row in table)
    table = [row + [""] * (columns - len(row)) for row in table]
    widths = [max(len(row[c]) for row in table) for c in range(columns)]
    lines = []
    for index, row in enumerate(table):
        lines.append("  ".join(cell.ljust(widths[c]) for c, cell in enumerate(row)).rstrip())
        if index == 0:
            lines.append("  ".join("-" * width for width in widths))
    return _code_block(lines)


def _quote(lines: list[str]) -> list[str]:
    out = []
    paragraph: list[str] = []

    def flush():
        for piece in _paragraph(paragraph):
            text = piece[1:] if piece.startswith("\\") and piece[1:2] in "><#-" else piece
            out.append(QUOTE_PREFIX + "`*" + text + "`*")
        paragraph.clear()

    for line in lines:
        if line.strip():
            paragraph.append(line)
        else:
            flush()
            if out and out[-1] != QUOTE_PREFIX.rstrip():
                out.append(QUOTE_PREFIX.rstrip())
    flush()
    while out and out[-1] == QUOTE_PREFIX.rstrip():
        out.pop()
    return out


def _list(items: list[tuple[int, str, str]]) -> list[str]:
    indents = sorted({indent for indent, _, _ in items})
    out = []
    top_kind = None
    for indent, marker, text in items:
        level = indents.index(indent)
        bullet = marker in "-*+"
        if level == 0:
            # A numbered list straight after a bullet list (or the reverse)
            # is a second list: set it apart.
            if top_kind is not None and top_kind != bullet:
                out.append("")
            top_kind = bullet
        mark = BULLET if bullet else marker.replace(")", ".")
        task = _TASK.match(text)
        if task:
            mark = "☑" if task.group(1) in "xX" else "☐"
            text = task.group(2)
        out.append("  " * (level + 1) + mark + " " + inline(text))
    return out


def _is_table_start(lines: list[str], i: int) -> bool:
    return (
        "|" in lines[i]
        and i + 1 < len(lines)
        and "|" in lines[i + 1]
        and bool(_TABLE_RULE.match(lines[i + 1]))
    )


def _starts_block(lines: list[str], i: int) -> bool:
    line = lines[i]
    return bool(
        _FENCE.match(line)
        or _ATX.match(line)
        or _RULE.match(line)
        or _QUOTE.match(line)
        or _ITEM.match(line)
        or _is_table_start(lines, i)
    )


def _front_matter(lines: list[str]) -> tuple[str, list[str]]:
    """Remove a leading `---` ... `---` block; return its title, if any."""
    if not lines or lines[0].strip() != "---":
        return "", lines
    for end in range(1, len(lines)):
        if lines[end].strip() in ("---", "..."):
            title = ""
            for line in lines[1:end]:
                m = _FRONT_TITLE.match(line)
                if m:
                    title = m.group(1).strip().strip("\"'")
            return title, lines[end + 1 :]
    return "", lines


def convert(markdown: str, fallback_title: str = "") -> tuple[str, str]:
    """Return (title, micron body)."""
    text = markdown.replace("\r\n", "\n").replace("\r", "\n").expandtabs(4)
    front_title, lines = _front_matter(text.split("\n"))
    # Comments are removed outside code only: mask fences first.
    lines = _strip_comments(lines)

    blocks: list[tuple[str, list[str]]] = []
    heading_title = ""
    i = 0
    while i < len(lines):
        line = lines[i]
        if not line.strip():
            i += 1
            continue

        fence = _FENCE.match(line)
        if fence:
            mark = fence.group(1)
            indent = len(line) - len(line.lstrip(" "))
            body = []
            i += 1
            while i < len(lines):
                closing = lines[i].strip()
                if closing.startswith(mark[0] * len(mark)) and set(closing) == {mark[0]}:
                    i += 1
                    break
                body.append(lines[i][indent:] if lines[i][:indent].strip() == "" else lines[i])
                i += 1
            blocks.append(("code", _code_block(body)))
            continue

        atx = _ATX.match(line)
        setext = (
            not atx
            and i + 1 < len(lines)
            and _SETEXT.match(lines[i + 1])
            and not _starts_block(lines, i)
        )
        if atx or setext:
            if atx:
                level, heading_text = len(atx.group(1)), (atx.group(2) or "").strip()
                i += 1
            else:
                level = 1 if lines[i + 1].strip().startswith("=") else 2
                heading_text = line.strip()
                i += 2
            if level == 1 and not blocks and not heading_title:
                heading_title = plain(heading_text)
            elif heading_text:
                blocks.append(("heading", [_heading(level, heading_text)]))
            continue

        if _RULE.match(line):
            blocks.append(("rule", [DIVIDER]))
            i += 1
            continue

        if _is_table_start(lines, i):
            rows = []
            while i < len(lines) and "|" in lines[i] and lines[i].strip():
                rows.append(lines[i])
                i += 1
            blocks.append(("table", _table(rows)))
            continue

        if _QUOTE.match(line):
            quoted = []
            while i < len(lines) and _QUOTE.match(lines[i]):
                quoted.append(_QUOTE.match(lines[i]).group(1))
                i += 1
            blocks.append(("quote", _quote(quoted)))
            continue

        if _ITEM.match(line):
            items: list[tuple[int, str, str]] = []
            while i < len(lines):
                item = _ITEM.match(lines[i])
                if item and not _RULE.match(lines[i]):
                    items.append((len(item.group(1)), item.group(2), item.group(3).strip()))
                    i += 1
                elif not lines[i].strip():
                    # A blank line ends the list unless an item or an
                    # indented continuation follows.
                    following = i + 1
                    while following < len(lines) and not lines[following].strip():
                        following += 1
                    if following < len(lines) and (
                        (_ITEM.match(lines[following]) and not _RULE.match(lines[following]))
                        or lines[following].startswith("  ")
                    ):
                        i = following
                    else:
                        break
                elif lines[i].startswith(" ") or not _starts_block(lines, i):
                    indent, marker, text = items[-1]
                    items[-1] = (indent, marker, (text + " " + lines[i].strip()).strip())
                    i += 1
                else:
                    break
            blocks.append(("list", _list(items)))
            continue

        paragraph = [line]
        i += 1
        while i < len(lines) and lines[i].strip() and not _starts_block(lines, i):
            paragraph.append(lines[i])
            i += 1
        blocks.append(("text", _paragraph(paragraph)))

    out: list[str] = []
    previous = ""
    for kind, block_lines in blocks:
        if not block_lines:
            continue
        if out and previous != "heading":
            out.append("")
        out.extend(block_lines)
        previous = kind

    title = front_title or heading_title or fallback_title
    return title, "\n".join(out)


def _strip_comments(lines: list[str]) -> list[str]:
    """Remove HTML comments from everything that is not a fenced code block."""
    out: list[str] = []
    chunk: list[str] = []
    mark = None

    def flush():
        if chunk:
            out.extend(_COMMENT.sub("", "\n".join(chunk)).split("\n"))
            chunk.clear()

    for line in lines:
        fence = _FENCE.match(line)
        if mark is None and fence:
            flush()
            mark = fence.group(1)
            out.append(line)
        elif mark is not None:
            out.append(line)
            closing = line.strip()
            if closing.startswith(mark[0] * len(mark)) and set(closing) == {mark[0]}:
                mark = None
        else:
            chunk.append(line)
    flush()
    return out


def title_from_name(path: Path) -> str:
    words = re.sub(r"^\d{4}-\d{2}-\d{2}[-_ ]", "", path.stem)
    return re.sub(r"[-_]+", " ", words).strip().capitalize()


def to_file_text(title: str, body: str) -> str:
    """The `.mu` file: a title comment, then the body."""
    return TITLE_PREFIX + " ".join(title.split()) + "\n" + body + "\n"


def convert_file(path: Path, title: str | None = None) -> str:
    found, body = convert(path.read_text(encoding="utf-8"), title_from_name(path))
    return to_file_text(title or found, body)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Turn Markdown files into micron (.mu).")
    parser.add_argument("files", nargs="+", type=Path, help="Markdown files")
    parser.add_argument("-o", "--output", type=Path, help="output file (one input only)")
    parser.add_argument("--stdout", action="store_true", help="print instead of writing files")
    parser.add_argument("--title", help="use this title (one input only)")
    args = parser.parse_args(argv)
    if (args.output or args.title) and len(args.files) != 1:
        parser.error("--output and --title take exactly one input file")

    for path in args.files:
        try:
            text = convert_file(path, args.title)
        except (OSError, UnicodeDecodeError) as exc:
            print(f"md2micron: {path}: {exc}", file=sys.stderr)
            return 1
        if args.stdout:
            sys.stdout.write(text)
            continue
        target = args.output or path.with_suffix(".mu")
        target.write_text(text, encoding="utf-8")
        print(f"{path} -> {target}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
