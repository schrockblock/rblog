"""tools/md2micron.py: what a Markdown post becomes."""

import importlib.util
import sys
from pathlib import Path

import pytest

TOOLS = Path(__file__).resolve().parent.parent / "tools"


def load_tool(name):
    spec = importlib.util.spec_from_file_location(name, TOOLS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


md2micron = load_tool("md2micron")


def body(markdown):
    return md2micron.convert(markdown)[1]


@pytest.mark.parametrize(
    "markdown, micron",
    [
        # inline styles, each closed on the same line
        ("some **bold** text", "some `!bold`! text"),
        ("some __bold__ text", "some `!bold`! text"),
        ("some *italic* text", "some `*italic`* text"),
        ("some _italic_ text", "some `*italic`* text"),
        ("***both***", "`!`*both`*`!"),
        ("**bold with *italic* inside**", "`!bold with `*italic`* inside`!"),
        ("run `ls -la` now", "run `F0a8ls -la`f now"),
        ("~~gone~~ kept", "gone kept"),
        # things that look like markers but are not
        ("area is 2 * 3 * 4", "area is 2 * 3 * 4"),
        ("a snake_case_name here", "a snake_case_name here"),
        (r"a \*literal\* star", "a *literal* star"),
        # characters micron treats specially are escaped
        (r"a back\\slash", "a back\\\\slash"),
        ("code with tick: `` a`b ``", "code with tick: `F0a8a\\`b`f"),
        # a first character micron would act on
        ("-5 degrees", "\\-5 degrees"),
        ("<3 this", "\\<3 this"),
        (r"\# not a heading", "\\# not a heading"),
        # links and images
        ("see [the docs](https://example.org/a)", "see the docs (https://example.org/a)"),
        ("see [https://example.org](https://example.org)", "see https://example.org"),
        ("see <https://example.org>", "see https://example.org"),
        ("write <mailto:me@example.org>", "write me@example.org"),
        ("go [home](:/page/index.mu)", "go `_`[home`:/page/index.mu]`_"),
        (
            "go [there](0123456789abcdef0123456789abcdef:/page/a.mu)",
            "go `_`[there`0123456789abcdef0123456789abcdef:/page/a.mu]`_",
        ),
        ("go [a [b] `c`](:/page/x.mu)", "go `_`[a (b) c`:/page/x.mu]`_"),
        ("![a cat](cat.png) sits", "[image: a cat] sits"),
        # paragraphs: soft wraps join, hard breaks stay
        ("one\ntwo\n\nthree", "one two\n\nthree"),
        ("one  \ntwo", "one\ntwo"),
        ("one\\\ntwo", "one\ntwo"),
        ("one<br>two", "one\ntwo"),
        # headings sit under the post title, so they start at level 2
        ("intro\n\n## Part\n\ntext", "intro\n\n>>Part\ntext"),
        ("intro\n\n### Sub\n\ntext", "intro\n\n>>>Sub\ntext"),
        ("intro\n\n###### Deep", "intro\n\n>>>Deep"),
        ("intro\n\n# Second top", "intro\n\n>>Second top"),
        ("intro\n\nPart\n----\n\ntext", "intro\n\n>>Part\ntext"),
        ("intro\n\n## > quoted", "intro\n\n>>\\> quoted"),
        ("intro\n\n## Closed ##", "intro\n\n>>Closed"),
        # rules, quotes, lists
        ("a\n\n---\n\nb", "a\n\n-\n\nb"),
        ("a\n\n* * *\n\nb", "a\n\n-\n\nb"),
        ("> said\n> softly\n>\n> twice", "| `*said softly`*\n|\n| `*twice`*"),
        ("- one\n- two", "  • one\n  • two"),
        ("* one\n+ two", "  • one\n  • two"),
        ("1. one\n2) two", "  1. one\n  2. two"),
        ("- one\n  - inner\n- two", "  • one\n    • inner\n  • two"),
        ("- one\n  wraps\n- two", "  • one wraps\n  • two"),
        ("- one\n\n- two\n\nafter", "  • one\n  • two\n\nafter"),
        ("- [ ] todo\n- [x] done", "  ☐ todo\n  ☑ done"),
        ("- a\n- b\n\n1. one\n2. two", "  • a\n  • b\n\n  1. one\n  2. two"),
        ("- **bold** item", "  • `!bold`! item"),
        # code blocks are shown exactly as written
        ("```python\nx = `a` * 2\n# not a comment\n```", "`=\nx = `a` * 2\n# not a comment\n`="),
        ("~~~\n**raw**\n~~~", "`=\n**raw**\n`="),
        ("```\n`=\n```", "`=\n\\`=\n`="),
        ("```\nnever closed", "`=\nnever closed\n`="),
        # tables become aligned text
        (
            "| Name | Qty |\n|---|---:|\n| **Tea** | 2 |\n| Coffee | 10 |",
            "`=\nName    Qty\n------  ---\nTea     2\nCoffee  10\n`=",
        ),
        # comments vanish, except inside code
        ("a <!-- hidden --> b", "a  b"),
        ("```\n<!-- kept -->\n```", "`=\n<!-- kept -->\n`="),
    ],
)
def test_body(markdown, micron):
    assert body(markdown) == micron


@pytest.mark.parametrize(
    "markdown, fallback, title, micron",
    [
        ("# My *first* post\n\nHello.", "x", "My first post", "Hello."),
        ("My post\n=======\n\nHello.", "x", "My post", "Hello."),
        ("---\ntitle: \"From matter\"\ndate: 2026-01-01\n---\n\nHello.", "x", "From matter", "Hello."),
        # front matter wins, and the leading heading is still not repeated
        ("---\ntitle: Matter\n---\n# Heading\n\nHello.", "x", "Matter", "Hello."),
        ("Hello.\n\n# Later heading", "Fallback", "Fallback", "Hello.\n\n>>Later heading"),
        ("", "Fallback", "Fallback", ""),
    ],
)
def test_title(markdown, fallback, title, micron):
    assert md2micron.convert(markdown, fallback) == (title, micron)


@pytest.mark.parametrize(
    "name, title",
    [
        ("2026-12-01-hello-world.md", "Hello world"),
        ("my_first_post.md", "My first post"),
    ],
)
def test_title_from_file_name(name, title):
    assert md2micron.title_from_name(Path(name)) == title


def test_file_starts_with_title_comment(tmp_path):
    source = tmp_path / "2026-12-01-a-post.md"
    source.write_text("# Real  title\n\nSome **text**.\n", encoding="utf-8")
    assert md2micron.main([str(source)]) == 0
    written = (tmp_path / "2026-12-01-a-post.mu").read_text(encoding="utf-8")
    assert written == "# title: Real title\nSome `!text`!.\n"


def test_title_option_and_output_file(tmp_path):
    source = tmp_path / "a.md"
    source.write_text("# Old\n\nText.\n", encoding="utf-8")
    target = tmp_path / "out" / "b.mu"
    target.parent.mkdir()
    assert md2micron.main([str(source), "--title", "New", "-o", str(target)]) == 0
    assert target.read_text(encoding="utf-8") == "# title: New\nText.\n"
    assert not (tmp_path / "a.mu").exists()


def test_missing_file_is_one_line_and_exit_1(tmp_path, capsys):
    assert md2micron.main([str(tmp_path / "nope.md")]) == 1
    err = capsys.readouterr().err
    assert err.startswith("md2micron: ") and err.count("\n") == 1


def test_styles_never_leak_into_the_next_line():
    """Micron styles are toggles that carry across lines; an unmatched marker
    must stay text."""
    text = body("an *unclosed star\n\nand **unclosed bold\n\n`unclosed code")
    assert text == "an *unclosed star\n\nand **unclosed bold\n\n\\`unclosed code"
