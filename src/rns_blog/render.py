"""Micron for the public pages, and small micron helpers the author pages
share. Syntax follows docs/verified-constraints.md, section 7."""

from __future__ import annotations

import time

from .core import split_lines
from .store import Post

LITERAL = "`="  # a line that is exactly this opens or closes a literal block
TABLE = "`t"  # a line starting with this opens or closes a table
RESET = "``"  # resets bold, italic, underline, colours and alignment
DEPTH_RESET = "<"  # ends heading indentation
DIVIDER = "-"
NO_POSTS = "No posts yet."
INDEX_LABEL = "All posts"
HOME_LABEL = "Home"


def format_date(ts: float) -> str:
    return time.strftime("%Y-%m-%d", time.gmtime(ts))


def prefillable(line: str) -> bool:
    """Whether a value survives being pre-filled into a text field: the
    first `>` ends the field and a line break ends the line."""
    return not any(c in line for c in (">", "\n", "\r"))


def literal_block(text: str) -> str:
    """Micron that shows `text` exactly as written."""
    lines = [("\\" + line if line == LITERAL else line) for line in split_lines(text)]
    return "\n".join([LITERAL, *lines, LITERAL])


def link(
    label: str,
    path: str,
    variables: dict[str, str] | None = None,
    fields: str | None = None,
) -> str:
    """A link. The label must not contain a backtick or `]`; variable
    values must not contain `=`, `|`, `]` or a backtick."""
    spec = []
    if fields:
        spec.append(fields)
    if variables:
        spec.extend(f"{key}={value}" for key, value in variables.items())
    tail = "`" + "|".join(spec) if spec else ""
    return f"`[{label}`{path}{tail}]"


def text(value: str) -> str:
    """Plain text for micron's text mode: backslashes and backticks are
    escaped, line breaks become spaces."""
    value = " ".join(value.splitlines())
    return value.replace("\\", "\\\\").replace("`", "\\`")


def heading(value: str) -> str:
    """A level-1 heading. Leading `>` in the value would raise the heading
    level, so it is escaped."""
    body = text(value.strip())
    if body.startswith(">"):
        body = "\\" + body
    return ">" + body


def page_path(blog_dir: str, name: str) -> str:
    folder = blog_dir.strip("/")
    return f":/page/{folder}/{name}" if folder else f":/page/{name}"


def _cache_header(cache_seconds: int) -> str:
    return f"#!c={int(cache_seconds)}"


def _open_blocks(lines: list[str]) -> tuple[bool, bool]:
    """Whether a literal block and a table are still open after `lines`,
    following the order of checks in NomadNet's parse_line."""
    literal = table = False
    for line in lines:
        if line == LITERAL:
            literal = not literal
            continue
        if literal:
            continue
        if line.startswith(">") and "`<" in line:
            line = line.lstrip(">")
        if line.startswith("\\"):
            line = line[1:]
        if line.startswith(TABLE):
            table = not table
    return literal, table


def close_blocks(lines: list[str]) -> list[str]:
    """Lines to put after an author's micron so that nothing it left open (a
    literal block, a table, formatting, heading indentation) swallows what
    follows."""
    literal_open, table_open = _open_blocks(lines)
    closing = []
    if literal_open:
        closing.append(LITERAL)
    if table_open:
        closing.append(TABLE)
    return closing + [RESET, DEPTH_RESET]


def _page(lines: list[str]) -> str:
    return "\n".join(lines) + "\n"


def render_public_index(
    title: str, home_link: str, cache_seconds: int, posts: list[Post], blog_dir: str
) -> str:
    lines = [_cache_header(cache_seconds), heading(title)]
    if home_link:
        lines.append(link(HOME_LABEL, home_link))
    lines.append("")
    if posts:
        for post in posts:
            date = format_date(post.first_published_at)
            target = page_path(blog_dir, f"{post.slug}.mu")
            lines.append(f"{date} {link(post.title, target)}")
    else:
        lines.append(NO_POSTS)
    return _page(lines)


def render_public_post(post: Post, cache_seconds: int, blog_dir: str) -> str:
    body = split_lines(post.body)
    lines = [
        _cache_header(cache_seconds),
        heading(post.title),
        format_date(post.first_published_at),
        "",
        *body,
        *close_blocks(body),
        DIVIDER,
        link(INDEX_LABEL, page_path(blog_dir, "index.mu")),
    ]
    return _page(lines)
