"""Shared test helpers: a fake clock, fixed identity hashes, and the `world`
harness the scenario tests drive the author screens through.

The `world` harness runs the real Store, Blog, Publisher and AuthorPages
together. It fakes only the edges: the clock, the pages folder (a temporary
directory) and the RNS link (handlers are called directly with the `data`
dict NomadNet would send and the identity hash as a string).

What it does not model:
- NomadNet's rescan of the pages folder and the client's page cache;
- `nomadnet.util.strip_modifiers`, applied by the browser to the whole page
  before parsing (drops combining marks and control characters);
- micron tables (lines inside a table are skipped, so a link inside one is not
  found), partials, images, checkboxes and radio buttons.

`MicronLinks` follows `MicronParser.parse_line` and `make_output` and
`Browser.handle_link` / `retrieve_url` from NomadNet 1.5.2 (see
docs/verified-constraints.md, items 6 and 7); test_author_screens checks it
against the installed NomadNet when that is available.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import pytest

AUTHOR = "a" * 32
OTHER_AUTHOR = "b" * 32
STRANGER = "c" * 32

BLOG_TITLE = "My blog"
LISTING_DELAY = 90


class FakeClock:
    """A clock the test moves by hand. Call it to read the time."""

    def __init__(self, now: float = 1_800_000_000.0):
        self.now = now

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


# --- a model of how NomadNet reads links and fields out of a page ------------


@dataclass
class Link:
    label: str
    target: str  # the URL part, e.g. ":/page/post.mu"
    link_fields: list[str] | None  # None when the link has no fields part


@dataclass
class Field:
    name: str
    value: str  # the pre-filled text
    width: int
    rows: int


@dataclass
class MicronLinks:
    """The links and text fields NomadNet's parser finds in a page."""

    links: list[Link] = field(default_factory=list)
    fields: list[Field] = field(default_factory=list)

    @classmethod
    def parse(cls, page: str) -> "MicronLinks":
        found = cls()
        state = {"literal": False, "table": False}
        for line in page.split("\n"):
            if line:
                found._parse_line(line, state)
        return found

    def _parse_line(self, line: str, state: dict) -> None:
        # MicronParser.parse_line
        if line == "`=":
            state["literal"] = not state["literal"]
            return
        if state["literal"]:
            return
        first = line[0]
        if (line.startswith("`+") or line.startswith("`-")) and line[2:3] == ">":
            line = line[2:]
            first = line[0]
        if first == ">" and "`<" in line:
            line = line.lstrip(">")
            first = line[0]
        pre_escape = False
        if first == "\\":
            line = line[1:]
            pre_escape = True
        elif first == "#":
            return
        if line.startswith("`t"):
            state["table"] = not state["table"]
            return
        if state["table"]:
            return  # not modelled
        if line.startswith("`{") or line.startswith("`("):
            return  # partials and images: not modelled
        if first == "<":
            if line[1:]:
                self._parse_line(line[1:], state)
            return
        if first == ">":
            depth = len(line) - len(line.lstrip(">"))
            if line[depth:]:
                self._scan(line[depth:], False)
            return
        if first == "-":
            return
        self._scan(line, pre_escape)

    def _scan(self, line: str, escape: bool) -> None:
        # MicronParser.make_output, outside a literal block
        mode = "text"
        skip = 0
        for i, c in enumerate(line):
            if skip > 0:
                skip -= 1
                continue
            if mode == "formatting":
                if c in "FB":
                    if len(line) >= i + 4:
                        skip = 7 if line[i + 1] == "T" and len(line) >= i + 8 else 3
                elif c == ":":
                    end = i + 1
                    while end < len(line) and (line[end].isalnum() or line[end] in "_-"):
                        end += 1
                    skip = max(end - i - 1, 0)
                elif c == "<":
                    skip = self._field(line, i)
                elif c == "[":
                    skip = self._link(line, i)
                mode = "text"
            elif c == "\\":
                escape = not escape
            elif c == "`":
                if escape:
                    escape = False
                else:
                    mode = "formatting"
            else:
                escape = False

    def _field(self, line: str, i: int) -> int:
        backtick = line.find("`", i + 1)
        if backtick == -1:
            return 0
        header = line[i + 1 : backtick]
        width, rows, kind, name = 24, 1, "field", header
        if "|" in header:
            parts = header.split("|")
            flags, name = parts[0], parts[1]
            if "^" in flags or "?" in flags:
                kind = "choice"  # radio or checkbox: not modelled
            flags = flags.replace("!", "")
            if flags:
                w, _, r = flags.partition("x")
                try:
                    width = min(int(w), 256)
                except ValueError:
                    pass
                if r:
                    try:
                        rows = max(1, min(int(r), 256))
                    except ValueError:
                        pass
        end = line.find(">", backtick)
        if end == -1:
            return 0
        if kind == "field":
            self.fields.append(Field(name, line[backtick + 1 : end], width, rows))
        return end - i

    def _link(self, line: str, i: int) -> int:
        end = line[i:].find("]")
        if end == -1:
            return 0
        parts = line[i + 1 : i + end].split("`")
        if len(parts) == 1:
            label, url, fields = "", parts[0], ""
        elif len(parts) == 2:
            label, url, fields = parts[0], parts[1], ""
        elif len(parts) == 3:
            label, url, fields = parts
        else:
            label, url, fields = "", "", ""
        if url:
            self.links.append(
                Link(label or url, url, fields.split("|") if fields else None)
            )
        return end


def request_for(page: str, link: Link, typed: dict[str, str]) -> tuple[str, dict | None]:
    """The path and request data NomadNet sends when `link` on `page` is
    followed after the user typed `typed` into the page's fields.

    Browser.handle_link: entries with `=` are link variables (kept only if
    they split into exactly two parts), others name fields, `*` means every
    field. Browser.retrieve_url: `:<path>` is the current node."""
    data = None
    if link.link_fields is not None:
        data = {}
        everything = "*" in link.link_fields
        for entry in link.link_fields:
            if "=" in entry:
                parts = entry.split("=")
                if len(parts) == 2:
                    data["var_" + parts[0]] = parts[1]
        for f in MicronLinks.parse(page).fields:
            if everything or f.name in link.link_fields:
                data["field_" + f.name] = typed.get(f.name, f.value)
    target = link.target
    if "`" in target:
        raise AssertionError(f"not modelled: backtick in link target {target!r}")
    parts = target.split(":")
    if len(parts) != 2 or parts[0] != "":
        raise AssertionError(f"link leaves this node: {target!r}")
    path = parts[1] or "/page/index.mu"
    return path, data


# --- the world -----------------------------------------------------------------


class World:
    def __init__(self, tmp_path: Path):
        from rns_blog.core import Blog
        from rns_blog.pages import AuthorPages
        from rns_blog.publisher import Publisher
        from rns_blog.store import Store

        self.clock = FakeClock()
        self.store = Store(tmp_path / "blog.db")
        self.pages_dir = tmp_path / "pages"
        self.out_dir = self.pages_dir / "blog"
        self.publisher = Publisher(
            self.store,
            self.out_dir,
            title=BLOG_TITLE,
            home_link=":/page/index.mu",
            cache_seconds=300,
            listing_delay=LISTING_DELAY,
            blog_dir="blog",
            clock=self.clock,
        )
        self.blog = Blog(
            self.store, [AUTHOR, OTHER_AUTHOR], clock=self.clock, output=self.publisher
        )
        self.pages = AuthorPages(self.blog, BLOG_TITLE)

    def close(self) -> None:
        self.store.close()

    def get(self, path: str, who: str | None = AUTHOR, **variables) -> str:
        data = {f"var_{k}": str(v) for k, v in variables.items()} or None
        return self.pages.handle(path, data, who)

    def post(self, path: str, who: str | None = AUTHOR, *, fields: dict, **variables) -> str:
        data = {f"var_{k}": str(v) for k, v in variables.items()}
        data.update({f"field_{k}": v for k, v in fields.items()})
        return self.pages.handle(path, data, who)

    def files(self) -> dict[str, str]:
        """Every file under the pages folder, hidden ones included, by path
        relative to the pages folder."""
        if not self.pages_dir.exists():
            return {}
        return {
            p.relative_to(self.pages_dir).as_posix(): p.read_text(encoding="utf-8")
            for p in sorted(self.pages_dir.rglob("*"))
            if p.is_file()
        }

    def links(self, page: str) -> list[Link]:
        return MicronLinks.parse(page).links

    def link(self, page: str, label: str, nth: int | None = None) -> Link:
        """The link labelled `label`. With `nth`, the nth such link (from 1)
        in page order, for screens that repeat a label, such as one Edit
        link per line; without it, there must be exactly one."""
        matches = [link for link in self.links(page) if link.label == label]
        labels = [link.label for link in self.links(page)]
        if nth is not None:
            if not 1 <= nth <= len(matches):
                raise AssertionError(
                    f"no link number {nth} labelled {label!r}, found {len(matches)}; "
                    f"links on the page: {labels}"
                )
            return matches[nth - 1]
        if len(matches) != 1:
            raise AssertionError(
                f"expected one link labelled {label!r}, found {len(matches)}; "
                f"links on the page: {labels}"
            )
        return matches[0]

    def follow(
        self,
        page: str,
        label: str,
        who: str | None = AUTHOR,
        fields: dict | None = None,
        nth: int | None = None,
    ) -> str:
        typed = dict(fields or {})
        link = self.link(page, label, nth)
        names = {f.name for f in MicronLinks.parse(page).fields}
        unknown = set(typed) - names
        if unknown:
            raise AssertionError(f"typed into fields the page does not have: {unknown}")
        path, data = request_for(page, link, typed)
        sent = {k[len("field_"):] for k in (data or {}) if k.startswith("field_")}
        if set(typed) - sent:
            raise AssertionError(
                f"link {label!r} does not submit the typed fields {set(typed) - sent}"
            )
        return self.pages.handle(path, data, who)


@pytest.fixture
def world(tmp_path):
    w = World(tmp_path)
    yield w
    w.close()
