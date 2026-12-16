"""tools/import_draft.py and the local half of tools/push_drafts.py: a file
becomes a draft the author can open; a published post is never touched."""

import pytest

from rns_blog.cli import main as cli_main
from rns_blog.core import Blog
from rns_blog.store import Store
from conftest import AUTHOR, OTHER_AUTHOR
from test_md2micron import load_tool

import_draft = load_tool("import_draft")
push_drafts = load_tool("push_drafts")


@pytest.fixture
def site(tmp_path):
    """A config directory as `rns-blog init` leaves it, with two authors."""
    config_dir = tmp_path / "config"
    pages = tmp_path / "pages"
    pages.mkdir()
    assert cli_main(["--config", str(config_dir), "init"]) == 0
    config = config_dir / "config.toml"
    text = config.read_text(encoding="utf-8")
    text = text.replace("authors = []", f'authors = ["{AUTHOR}", "{OTHER_AUTHOR}"]')
    text = text.replace('pages_dir = "~/.nomadnetwork/storage/pages"', f'pages_dir = "{pages}"')
    config.write_text(text, encoding="utf-8")
    return config_dir


def posts(config_dir, status="draft"):
    store = Store(config_dir / "blog.db")
    try:
        return Blog(store, [AUTHOR]).list_posts(AUTHOR, status)
    finally:
        store.close()


def write(tmp_path, name, text):
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


def test_file_becomes_a_draft_with_its_title_line_removed(site, tmp_path, capsys):
    path = write(tmp_path, "a.mu", "# title: Hello there\nFirst line.\n\n>>Part\nMore.\n")
    assert import_draft.main(["--config", str(site), str(path)]) == 0
    (post,) = posts(site)
    assert (post.title, post.body, post.status) == ("Hello there", "First line.\n\n>>Part\nMore.", "draft")
    assert post.author == AUTHOR
    assert capsys.readouterr().out == f"new draft {post.id}: Hello there\n"


def test_title_comes_from_the_file_name_without_a_title_line(site, tmp_path):
    path = write(tmp_path, "2026-12-01-my-trip.mu", "# just a comment\nText.\n")
    assert import_draft.main(["--config", str(site), str(path)]) == 0
    (post,) = posts(site)
    assert (post.title, post.body) == ("My trip", "# just a comment\nText.")


def test_pushing_again_replaces_the_draft_with_the_same_title(site, tmp_path, capsys):
    path = write(tmp_path, "a.mu", "# title: Same\nOld text.\n")
    other = write(tmp_path, "b.mu", "# title: Different\nOther.\n")
    assert import_draft.main(["--config", str(site), str(path), str(other)]) == 0
    path.write_text("# title: Same\nNew text.\n", encoding="utf-8")
    capsys.readouterr()
    assert import_draft.main(["--config", str(site), str(path)]) == 0
    drafts = {post.title: post.body for post in posts(site)}
    assert drafts == {"Same": "New text.", "Different": "Other."}
    assert capsys.readouterr().out.startswith("updated draft ")


def test_a_published_post_is_left_alone_and_a_new_draft_is_made(site, tmp_path):
    path = write(tmp_path, "a.mu", "# title: Live\nPublished text.\n")
    assert import_draft.main(["--config", str(site), str(path)]) == 0
    store = Store(site / "blog.db")
    blog = Blog(store, [AUTHOR])
    (draft,) = blog.list_posts(AUTHOR, "draft")
    blog.publish(AUTHOR, draft.id, draft.revision)
    store.close()

    path.write_text("# title: Live\nReworked text.\n", encoding="utf-8")
    assert import_draft.main(["--config", str(site), str(path)]) == 0
    (published,) = posts(site, "published")
    (new_draft,) = posts(site)
    assert published.body == "Published text."
    assert (new_draft.title, new_draft.body) == ("Live", "Reworked text.")


def test_author_option_is_recorded_and_must_be_an_author(site, tmp_path, capsys):
    path = write(tmp_path, "a.mu", "# title: Mine\nText.\n")
    assert import_draft.main(["--config", str(site), "--author", OTHER_AUTHOR, str(path)]) == 0
    (post,) = posts(site)
    assert post.author == OTHER_AUTHOR

    stranger = "f" * 32
    capsys.readouterr()
    assert import_draft.main(["--config", str(site), "--author", stranger, str(path)]) == 1
    assert capsys.readouterr().err == "import_draft: you are not an author of this blog\n"
    assert len(posts(site)) == 1


def test_missing_file_or_config_is_one_line_and_exit_1(site, tmp_path, capsys):
    assert import_draft.main(["--config", str(site), str(tmp_path / "nope.mu")]) == 1
    assert import_draft.main(["--config", str(tmp_path / "no-config"), str(tmp_path / "nope.mu")]) == 1
    err = capsys.readouterr().err.splitlines()
    assert len(err) == 2 and all(line.startswith("import_draft: ") for line in err)
    assert posts(site) == []


def test_prepare_converts_markdown_and_names_micron(tmp_path):
    work = tmp_path / "work"
    work.mkdir()
    markdown = write(tmp_path, "one.md", "# One\n\nSome **text**.\n")
    titled = write(tmp_path, "two.mu", "# title: Two\nBody.\n")
    bare = write(tmp_path, "three-things.mu", "Body.\n")
    same_stem = write(tmp_path, "one.mu", "# title: Other one\nBody.\n")

    prepared = push_drafts.prepare([markdown, titled, bare, same_stem], work, None)

    assert [p.name for p in prepared] == ["001-one.mu", "002-two.mu", "003-three-things.mu", "004-one.mu"]
    assert [p.read_text(encoding="utf-8") for p in prepared] == [
        "# title: One\nSome `!text`!.\n",
        "# title: Two\nBody.\n",
        "# title: Three things\nBody.\n",
        "# title: Other one\nBody.\n",
    ]


def test_prepare_title_option_overrides(tmp_path):
    work = tmp_path / "work"
    work.mkdir()
    markdown = write(tmp_path, "one.md", "# One\n\nText.\n")
    titled = write(tmp_path, "two.mu", "# title: Two\nBody.\n")
    assert push_drafts.prepare([markdown], work, "New")[0].read_text(encoding="utf-8") == "# title: New\nText.\n"
    assert push_drafts.prepare([titled], work, "New")[0].read_text(encoding="utf-8") == "# title: New\nBody.\n"
