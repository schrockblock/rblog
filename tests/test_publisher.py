"""Scenario tests for the public pages: a real Store, a real Blog and a real
Publisher writing into a temporary pages folder, with a fake clock. The
assertions are on the files a visitor's page server would serve."""

import os
import stat
import time
from types import SimpleNamespace

import pytest

from conftest import AUTHOR, FakeClock
from rns_blog.core import Blog
from rns_blog.errors import FileConflict, PublishFailed
from rns_blog.publisher import Publisher
from rns_blog.render import format_date, prefillable
from rns_blog.store import Store

DELAY = 90
HOME = ":/page/index.mu"


def make_publisher(store, out_dir, clock, **overrides):
    options = dict(
        title="My blog",
        home_link=HOME,
        cache_seconds=300,
        listing_delay=DELAY,
        blog_dir="blog",
        clock=clock,
    )
    options.update(overrides)
    return Publisher(store, out_dir, **options)


@pytest.fixture
def env(tmp_path):
    store = Store(":memory:")
    clock = FakeClock()
    out = tmp_path / "pages" / "blog"
    publisher = make_publisher(store, out, clock)
    blog = Blog(store, [AUTHOR], clock=clock, output=publisher)
    yield SimpleNamespace(
        store=store, clock=clock, out=out, publisher=publisher, blog=blog, root=tmp_path
    )
    store.close()


def publish(env, title="Hello World", body="one\ntwo"):
    post = env.blog.create_draft(AUTHOR, title, body)
    return env.blog.publish(AUTHOR, post.id, post.revision)


def read(env, name):
    return (env.out / name).read_text(encoding="utf-8")


def index(env):
    return read(env, "index.mu")


def post_link(title, slug):
    return f"`[{title}`:/page/blog/{slug}.mu]"


def names(env):
    return sorted(p.name for p in env.out.iterdir())


def block_index_write(env):
    """Make the next index write fail: a directory sits where the
    publisher's temporary index file must go."""
    (env.out / ".index.mu.tmp").mkdir(parents=True)


def all_file_bytes(root):
    return {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}


# --- the post file -----------------------------------------------------------


def test_publish_writes_post_file_immediately(env):
    publish(env, "Hello World", "first line\nsecond line")

    lines = read(env, "hello-world.mu").split("\n")
    assert "first line" in lines
    assert "second line" in lines


def test_post_page_shows_title_date_body_and_back_link(env):
    publish(env, "Hello World", "one\ntwo")

    assert read(env, "hello-world.mu") == (
        "#!c=300\n"
        ">Hello World\n"
        "2027-01-15\n"
        "\n"
        "one\n"
        "two\n"
        "``\n"
        "<\n"
        "-\n"
        "`[All posts`:/page/blog/index.mu]\n"
    )


def test_files_are_world_readable_and_not_executable(env):
    publish(env)

    for name in ("hello-world.mu", "index.mu"):
        mode = stat.S_IMODE((env.out / name).stat().st_mode)
        assert mode == 0o644, (name, oct(mode))


def test_edit_of_published_post_rewrites_file(env):
    post = publish(env, "Hello World", "old words")

    env.blog.replace_body(AUTHOR, post.id, post.revision, "new words")

    text = read(env, "hello-world.mu")
    assert "new words" in text.split("\n")
    assert "old words" not in text


def test_title_with_line_leading_markers_stays_one_plain_heading(env):
    # Stored titles have no backticks or brackets, but may start with any
    # character micron treats specially at the start of a line.
    cases = {
        ">Danger": ">\\>Danger",
        ">>Two": ">\\>>Two",
        "-dash": ">-dash",
        "#hash": ">#hash",
        "<less": "><less",
        "\\back\\slash": ">\\\\back\\\\slash",
    }
    for title, heading in cases.items():
        post = publish(env, title, "body")
        lines = read(env, f"{post.slug}.mu").split("\n")
        assert lines[1] == heading, title
        # The only line that starts a heading is the title line.
        assert [line for line in lines if line.startswith(">")] == [heading]


# --- the index ---------------------------------------------------------------


def test_index_page_shows_title_home_link_and_posts(env):
    publish(env, "Hello World", "x")
    env.clock.advance(DELAY)
    env.publisher.tick()

    assert index(env) == (
        "#!c=300\n"
        ">My blog\n"
        "`[Home`:/page/index.mu]\n"
        "\n"
        "2027-01-15 `[Hello World`:/page/blog/hello-world.mu]\n"
    )


def test_new_post_not_on_index_before_delay(env):
    publish(env)
    env.clock.advance(DELAY - 1)

    assert env.publisher.tick() is False
    assert post_link("Hello World", "hello-world") not in index(env)
    assert "No posts yet." in index(env)


def test_new_post_on_index_at_delay(env):
    publish(env)
    env.clock.advance(DELAY)

    assert env.publisher.tick() is True
    assert post_link("Hello World", "hello-world") in index(env)


def test_tick_returns_false_when_nothing_crossed(env):
    publish(env)
    env.clock.advance(10)
    assert env.publisher.tick() is False

    env.clock.advance(DELAY)
    assert env.publisher.tick() is True
    assert env.publisher.tick() is False


def test_listing_delay_survives_restart(env):
    publish(env)
    env.clock.advance(30)

    restarted = make_publisher(env.store, env.out, env.clock)
    restarted.rebuild()
    assert post_link("Hello World", "hello-world") not in index(env)

    env.clock.advance(DELAY - 30)
    assert restarted.tick() is True
    assert post_link("Hello World", "hello-world") in index(env)


def test_republish_is_listed_without_delay(env):
    post = publish(env)
    env.clock.advance(DELAY)
    env.publisher.tick()
    post = env.blog.unpublish(AUTHOR, post.id, post.revision)
    env.clock.advance(86_400 * 3)

    env.blog.publish(AUTHOR, post.id, post.revision)

    assert f"2027-01-15 {post_link('Hello World', 'hello-world')}" in index(env)


def test_unpublish_deletes_file_and_delists_at_once(env):
    post = publish(env)
    env.clock.advance(DELAY)
    env.publisher.tick()

    env.blog.unpublish(AUTHOR, post.id, post.revision)

    assert not (env.out / "hello-world.mu").exists()
    assert post_link("Hello World", "hello-world") not in index(env)
    assert "No posts yet." in index(env)


def test_delete_deletes_file_and_delists_at_once(env):
    post = publish(env)
    env.clock.advance(DELAY)
    env.publisher.tick()

    env.blog.delete(AUTHOR, post.id, post.revision)

    assert names(env) == ["index.mu"]
    assert "No posts yet." in index(env)


def test_index_orders_newest_first_and_unaffected_by_edits(env):
    older = publish(env, "Older", "a")
    env.clock.advance(86_400)
    publish(env, "Newer", "b")
    env.clock.advance(DELAY)
    env.publisher.tick()
    env.clock.advance(86_400)

    older = env.blog.replace_body(AUTHOR, older.id, older.revision, "edited")
    older = env.blog.unpublish(AUTHOR, older.id, older.revision)
    env.blog.publish(AUTHOR, older.id, older.revision)

    listing = index(env).split("\n")[4:]
    assert listing[:2] == [
        f"2027-01-16 {post_link('Newer', 'newer')}",
        f"2027-01-15 {post_link('Older', 'older')}",
    ]


def test_home_link_omitted_when_empty(env):
    publish(env)
    assert "`[Home`:/page/index.mu]" in index(env).split("\n")

    bare = make_publisher(env.store, env.out, env.clock, home_link="")
    bare.rebuild()

    assert ":/page/index.mu" not in index(env)
    assert "Home" not in index(env)


def test_pages_start_with_cache_header(env):
    publish(env, "Hello World", "#!c=0\nbody")

    for name in ("hello-world.mu", "index.mu"):
        assert read(env, name).startswith("#!c=300\n"), name


# --- what the body cannot break ----------------------------------------------


def footer_after_body(env, body):
    publish(env, "Hello World", body)
    lines = read(env, "hello-world.mu").rstrip("\n").split("\n")
    body_lines = body.split("\n")
    start = lines.index(body_lines[0], 4)
    assert lines[start : start + len(body_lines)] == body_lines
    return lines[start + len(body_lines) :]


def test_open_literal_block_does_not_swallow_footer(env):
    footer = footer_after_body(env, "`=\n`!this stays literal")

    assert footer == ["`=", "``", "<", "-", "`[All posts`:/page/blog/index.mu]"]


def test_closed_literal_block_gets_no_extra_close(env):
    footer = footer_after_body(env, "`=\nliteral\n`=\nplain")

    assert footer == ["``", "<", "-", "`[All posts`:/page/blog/index.mu]"]


def test_open_bold_does_not_swallow_footer(env):
    footer = footer_after_body(env, "`!bold that never ends")

    assert footer == ["``", "<", "-", "`[All posts`:/page/blog/index.mu]"]


def test_open_table_does_not_swallow_footer(env):
    footer = footer_after_body(env, "`t\na|b")

    assert footer == ["`t", "``", "<", "-", "`[All posts`:/page/blog/index.mu]"]


# --- drafts never reach the pages folder -------------------------------------


def test_draft_text_never_reaches_pages_folder(env):
    secrets = ["Secret Draft Title", "secret draft body", "secret edited body",
               "Retracted Title", "retracted body"]
    draft = env.blog.create_draft(AUTHOR, "Secret Draft Title", "secret draft body")
    draft = env.blog.replace_body(AUTHOR, draft.id, draft.revision, "secret edited body")
    retracted = publish(env, "Retracted Title", "retracted body")
    env.blog.unpublish(AUTHOR, retracted.id, retracted.revision)
    publish(env, "Public Post", "public body")
    env.clock.advance(DELAY)
    env.publisher.tick()
    env.publisher.rebuild()

    files = all_file_bytes(env.root)
    assert files, "nothing was published at all"
    for path, data in files.items():
        for secret in secrets:
            assert secret.encode() not in data, (path, secret)


# --- files that are not ours -------------------------------------------------


def test_foreign_file_at_slug_is_not_overwritten(env):
    env.out.mkdir(parents=True)
    foreign = env.out / "hello-world.mu"
    foreign.write_bytes(b"someone else's page\n")

    post = publish(env, "Hello World", "mine")

    assert post.slug == "hello-world-2"
    assert foreign.read_bytes() == b"someone else's page\n"
    assert "mine" in read(env, "hello-world-2.mu").split("\n")


def test_foreign_index_refused(env):
    env.out.mkdir(parents=True)
    foreign = env.out / "index.mu"
    foreign.write_bytes(b"the node's own blog index\n")

    with pytest.raises(FileConflict):
        env.publisher.check_folder()
    draft = env.blog.create_draft(AUTHOR, "Hello World", "body")
    with pytest.raises(PublishFailed):
        env.blog.publish(AUTHOR, draft.id, draft.revision)

    assert foreign.read_bytes() == b"the node's own blog index\n"
    assert names(env) == ["index.mu"]
    assert env.store.get_post(draft.id).status == "draft"


def test_check_folder_accepts_own_index(env):
    env.publisher.check_folder()  # nothing there yet
    publish(env)
    assert (env.out / "index.mu").is_file()

    env.publisher.check_folder()


def test_rebuild_leaves_foreign_files_alone(env):
    env.out.mkdir(parents=True)
    foreign = {
        "about.mu": b"about me\n",
        "notes.txt": b"notes\n",
        ".hidden.mu": b"hidden\n",
    }
    for name, data in foreign.items():
        (env.out / name).write_bytes(data)
    publish(env)

    env.publisher.rebuild()

    for name, data in foreign.items():
        assert (env.out / name).read_bytes() == data, name
    assert names(env) == sorted([*foreign, "hello-world.mu", "index.mu"])


def test_rebuild_removes_stale_recorded_files(env):
    kept = publish(env, "Kept", "k")
    gone = publish(env, "Gone", "g")
    # As if the daemon stopped after the row changed but before the page
    # was taken down.
    env.store.update_post(gone.id, gone.revision, env.clock(), status="draft")

    env.publisher.rebuild()

    assert names(env) == sorted([f"{kept.slug}.mu", "index.mu"])
    assert f"{gone.slug}.mu" not in env.store.recorded_files()


def test_no_temp_file_left_behind(env):
    post = publish(env)
    post = env.blog.replace_body(AUTHOR, post.id, post.revision, "changed")
    publish(env, "Second", "s")
    env.clock.advance(DELAY)
    env.publisher.tick()
    env.publisher.rebuild()
    env.blog.unpublish(AUTHOR, post.id, post.revision)

    assert names(env) == ["index.mu", "second.mu"]
    assert env.store.recorded_files() == {"index.mu", "second.mu"}


def test_out_dir_created_if_missing(env):
    assert not env.out.exists()

    publish(env)

    assert (env.out / "hello-world.mu").is_file()
    assert (env.out / "index.mu").is_file()


# --- failures leave the folder as it was --------------------------------------


@pytest.fixture
def read_only_out(env):
    env.out.mkdir(parents=True)
    env.out.chmod(0o555)
    yield env.out
    env.out.chmod(0o755)


def test_unwritable_folder_leaves_post_draft(env, read_only_out):
    draft = env.blog.create_draft(AUTHOR, "Hello World", "body")

    with pytest.raises(PublishFailed):
        env.blog.publish(AUTHOR, draft.id, draft.revision)

    assert env.store.get_post(draft.id).status == "draft"
    assert names(env) == []
    assert env.store.recorded_files() == set()


def test_failed_first_publish_removes_the_new_post_file(env):
    publish(env, "Already Here", "a")
    block_index_write(env)
    draft = env.blog.create_draft(AUTHOR, "Draft Title", "draft words")

    with pytest.raises(PublishFailed):
        env.blog.publish(AUTHOR, draft.id, draft.revision)

    assert env.store.get_post(draft.id).status == "draft"
    assert not (env.out / "draft-title.mu").exists()
    assert "draft-title.mu" not in env.store.recorded_files()
    for path, data in all_file_bytes(env.root).items():
        assert b"Draft Title" not in data, path
        assert b"draft words" not in data, path


def test_failed_edit_restores_the_previous_post_file(env):
    post = publish(env, "Hello World", "published words")
    before = read(env, "hello-world.mu")
    block_index_write(env)

    with pytest.raises(PublishFailed):
        env.blog.replace_body(AUTHOR, post.id, post.revision, "unsaved words")

    assert env.store.get_post(post.id).body == "published words"
    assert read(env, "hello-world.mu") == before
    for path, data in all_file_bytes(env.root).items():
        assert b"unsaved words" not in data, path


def test_failed_unpublish_keeps_the_page(env):
    post = publish(env, "Hello World", "published words")
    before = read(env, "hello-world.mu")
    block_index_write(env)

    with pytest.raises(PublishFailed):
        env.blog.unpublish(AUTHOR, post.id, post.revision)

    assert env.store.get_post(post.id).status == "published"
    assert read(env, "hello-world.mu") == before
    assert "hello-world.mu" in env.store.recorded_files()


# --- render helpers ----------------------------------------------------------


def test_prefillable():
    assert prefillable("a plain line") is True
    assert prefillable("with `!bold`! backticks") is True
    assert prefillable("a | pipe") is True
    assert prefillable("a > sign") is False
    assert prefillable("two\nlines") is False
    assert prefillable("carriage\rreturn") is False


@pytest.fixture
def tokyo(monkeypatch):
    monkeypatch.setenv("TZ", "Asia/Tokyo")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


def test_format_date_is_utc(tokyo):
    # 23:59:59 UTC on 14 January is already the 15th in Tokyo.
    assert format_date(1_800_000_000 - 8 * 3600 - 1) == "2027-01-14"
    assert format_date(1_800_000_000) == "2027-01-15"
