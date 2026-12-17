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

skip_as_root = pytest.mark.skipif(os.geteuid() == 0, reason="root can write anywhere")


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


def cache_header(env):
    return index(env).split("\n")[0]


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


def test_index_is_not_cached_while_a_post_waits(env):
    """Otherwise a visitor who looks during the delay keeps a list without
    the post for `cache_seconds` after it is listed."""
    publish(env, "Old", "x")
    env.clock.advance(DELAY)
    env.publisher.tick()
    assert cache_header(env) == "#!c=300"

    publish(env, "New", "x")
    assert cache_header(env) == "#!c=0"
    assert post_link("Old", "old") in index(env)

    env.clock.advance(DELAY - 1)
    env.publisher.tick()
    assert cache_header(env) == "#!c=0"

    env.clock.advance(1)
    env.publisher.tick()
    assert cache_header(env) == "#!c=300"
    assert post_link("New", "new") in index(env)


def test_index_is_cached_again_when_the_waiting_post_is_unpublished(env):
    post = publish(env)
    assert cache_header(env) == "#!c=0"

    env.blog.unpublish(AUTHOR, post.id, post.revision)

    assert cache_header(env) == "#!c=300"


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


# The clock family. The dimension is the device clock at the moment the
# index is written, measured from the post's first_published_at. A router
# with no real-time clock restarts with an older time; an NTP fix moves it
# forward. A post is withheld only while 0 <= now - first_published_at <
# listing_delay.

CLOCK_POINTS = [
    ("30-days-behind", -30 * 86_400, True),
    ("1s-behind", -1, True),
    ("at-publish", 0, False),
    ("inside-delay", DELAY - 1, False),
    ("at-delay", DELAY, True),
    ("1-day-ahead", 86_400, True),
]


@pytest.mark.parametrize("offset, listed", [(o, l) for _, o, l in CLOCK_POINTS],
                         ids=[name for name, _, _ in CLOCK_POINTS])
def test_listing_after_restart_with_clock_at(env, offset, listed):
    post = publish(env)
    published = post.first_published_at

    env.clock.now = published + offset
    make_publisher(env.store, env.out, env.clock).rebuild()

    assert (post_link("Hello World", "hello-world") in index(env)) is listed
    assert cache_header(env) == ("#!c=300" if listed else "#!c=0")


@pytest.mark.parametrize("offset, listed", [(o, l) for _, o, l in CLOCK_POINTS],
                         ids=[name for name, _, _ in CLOCK_POINTS])
def test_listing_when_clock_steps_while_running(env, offset, listed):
    post = publish(env)
    env.clock.advance(DELAY // 2)
    env.publisher.tick()  # withheld so far

    env.clock.now = post.first_published_at + offset
    env.publisher.tick()

    assert (post_link("Hello World", "hello-world") in index(env)) is listed
    assert cache_header(env) == ("#!c=300" if listed else "#!c=0")


def test_listed_post_stays_listed_when_clock_steps_back_while_running(env):
    post = published_and_listed(env)
    assert post_link("Hello World", "hello-world") in index(env)

    env.clock.now = post.first_published_at - 30 * 86_400
    env.publisher.tick()

    assert post_link("Hello World", "hello-world") in index(env)


class CountingStore:
    """A real Store that counts list_posts calls: the work a tick does."""

    def __init__(self, store):
        self._store = store
        self.list_calls = 0

    def list_posts(self, status):
        self.list_calls += 1
        return self._store.list_posts(status)

    def __getattr__(self, name):
        return getattr(self._store, name)


def test_tick_reads_no_posts_until_a_listing_is_due(env):
    counting = CountingStore(env.store)
    publisher = make_publisher(counting, env.out, env.clock)
    blog = Blog(counting, [AUTHOR], clock=env.clock, output=publisher)
    for title in ("One", "Two", "Three"):
        draft = blog.create_draft(AUTHOR, title, "body")
        blog.publish(AUTHOR, draft.id, draft.revision)
        env.clock.advance(10)
    counting.list_calls = 0

    for _ in range(DELAY):
        env.clock.advance(1)
        publisher.tick()

    # One read when the first delay runs out, one for the second, one for
    # the third: never a read on the other seconds.
    assert post_link("Three", "three") in index(env)
    assert counting.list_calls == 3


def test_tick_retries_after_a_failed_index_write(env):
    publish(env)
    block_index_write(env)
    env.clock.advance(DELAY)
    with pytest.raises(OSError):
        env.publisher.tick()

    (env.out / ".index.mu.tmp").rmdir()
    env.clock.advance(1)

    assert env.publisher.tick() is True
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
    env.clock.advance(DELAY)
    env.publisher.tick()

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


@pytest.fixture
def strict_umask():
    previous = os.umask(0o077)
    yield
    os.umask(previous)


def test_created_blog_folder_is_readable_by_the_page_server_whatever_the_umask(env, strict_umask):
    (env.root / "pages").mkdir()

    publish(env)

    assert stat.S_IMODE(env.out.stat().st_mode) == 0o755


def test_existing_blog_folder_keeps_its_mode(env):
    env.out.mkdir(parents=True)
    env.out.chmod(0o750)

    publish(env)

    assert stat.S_IMODE(env.out.stat().st_mode) == 0o750


# --- the output folder changes between runs -----------------------------------
#
# The dimension: which config value moved the output folder (`blog_dir` or
# `pages_dir`), against what is on each side: the old folder with published
# pages in it, or gone; the new folder empty, holding foreign files, a
# foreign `index.mu`, or a foreign file at a published post's address. Plus
# the same folder (no change, and the same folder by another path). A
# restart is a new Publisher on the same store.


FOLDER_CHANGES = ["blog_dir", "pages_dir"]


def moved_publisher(env, change, **overrides):
    """A publisher, as after a restart, whose config changed `change`."""
    if change == "blog_dir":
        out = env.root / "pages" / "notes"
        overrides.setdefault("blog_dir", "notes")
    else:
        out = env.root / "other-pages" / "blog"
    return make_publisher(env.store, out, env.clock, **overrides), out


def published_and_listed(env, title="Hello World", body="one\ntwo"):
    post = publish(env, title, body)
    env.clock.advance(DELAY)
    env.publisher.tick()
    return post


def plant(folder, files):
    folder.mkdir(parents=True, exist_ok=True)
    for name, data in files.items():
        (folder / name).write_bytes(data)


def folder_bytes(folder):
    return {p.name: p.read_bytes() for p in folder.iterdir()} if folder.exists() else {}


@pytest.mark.parametrize("change", FOLDER_CHANGES)
def test_changed_folder_moves_pages_and_leaves_foreign_files_alone(env, change):
    post = published_and_listed(env)
    plant(env.out, {"notes.txt": b"the owner's notes\n"})
    publisher, new = moved_publisher(env, change)
    foreign = {"about.mu": b"about me\n", "second-post.mu": b"someone else's second post\n"}
    plant(new, foreign)

    publisher.check_folder()
    publisher.rebuild()

    # The old address no longer serves the post; only the foreign file is left.
    assert folder_bytes(env.out) == {"notes.txt": b"the owner's notes\n"}
    assert sorted(folder_bytes(new)) == sorted([*foreign, "hello-world.mu", "index.mu"])
    for name, data in foreign.items():
        assert (new / name).read_bytes() == data, name
    assert "`[Hello World`" in (new / "index.mu").read_text(encoding="utf-8")

    # Afterwards the new folder is the one rns-blog owns.
    blog = Blog(env.store, [AUTHOR], clock=env.clock, output=publisher)
    second = blog.create_draft(AUTHOR, "Second Post", "s")
    second = blog.publish(AUTHOR, second.id, second.revision)
    assert second.slug == "second-post-2"
    blog.unpublish(AUTHOR, post.id, post.revision)
    assert sorted(folder_bytes(new)) == sorted([*foreign, "second-post-2.mu", "index.mu"])
    for name, data in foreign.items():
        assert (new / name).read_bytes() == data, name
    assert folder_bytes(env.out) == {"notes.txt": b"the owner's notes\n"}
    assert env.store.recorded_files() == {"index.mu", "second-post-2.mu"}


@pytest.mark.parametrize("change", FOLDER_CHANGES)
def test_changed_folder_with_foreign_index_refuses_and_changes_nothing(env, change):
    published_and_listed(env)
    old = folder_bytes(env.out)
    recorded = env.store.recorded_files()
    publisher, new = moved_publisher(env, change)
    plant(new, {"index.mu": b"the node's own index\n"})

    with pytest.raises(FileConflict) as caught:
        publisher.check_folder()
    assert str(new / "index.mu") in str(caught.value)
    with pytest.raises(FileConflict):
        publisher.rebuild()

    assert folder_bytes(new) == {"index.mu": b"the node's own index\n"}
    assert folder_bytes(env.out) == old
    assert env.store.recorded_files() == recorded


@pytest.mark.parametrize("change", FOLDER_CHANGES)
def test_changed_folder_with_foreign_file_at_published_address_refuses(env, change):
    published_and_listed(env)
    old = folder_bytes(env.out)
    publisher, new = moved_publisher(env, change)
    plant(new, {"hello-world.mu": b"someone else's hello\n"})

    with pytest.raises(FileConflict) as caught:
        publisher.check_folder()
    assert str(new / "hello-world.mu") in str(caught.value)
    with pytest.raises(FileConflict):
        publisher.rebuild()

    assert folder_bytes(new) == {"hello-world.mu": b"someone else's hello\n"}
    assert folder_bytes(env.out) == old


@pytest.mark.parametrize("change", FOLDER_CHANGES)
def test_changed_folder_when_old_folder_is_gone(env, change):
    published_and_listed(env)
    for p in env.out.iterdir():
        p.unlink()
    env.out.rmdir()
    publisher, new = moved_publisher(env, change)

    publisher.check_folder()
    publisher.rebuild()

    assert not env.out.exists()
    assert sorted(folder_bytes(new)) == ["hello-world.mu", "index.mu"]
    assert env.store.recorded_files() == {"hello-world.mu", "index.mu"}


@skip_as_root
def test_changed_folder_when_old_page_cannot_be_removed_says_so_and_retries(env):
    published_and_listed(env)
    publisher, new = moved_publisher(env, "pages_dir")
    env.out.chmod(0o555)
    try:
        with pytest.raises(PublishFailed) as caught:
            publisher.rebuild()
        assert str(env.out) in str(caught.value)
        assert sorted(folder_bytes(env.out)) == ["hello-world.mu", "index.mu"]
    finally:
        env.out.chmod(0o755)

    publisher.rebuild()

    assert folder_bytes(env.out) == {}
    assert sorted(folder_bytes(new)) == ["hello-world.mu", "index.mu"]


def test_unchanged_folder_rebuild_keeps_everything(env):
    published_and_listed(env)
    plant(env.out, {"about.mu": b"about me\n"})
    before = folder_bytes(env.out)
    recorded = env.store.recorded_files()

    restarted = make_publisher(env.store, env.out, env.clock)
    restarted.check_folder()
    restarted.rebuild()

    assert folder_bytes(env.out) == before
    assert env.store.recorded_files() == recorded

    # Not even for a moment: a rebuild that fails part-way through leaves
    # every page it had not reached yet in place.
    block_index_write(env)
    with pytest.raises(OSError):
        make_publisher(env.store, env.out, env.clock).rebuild()
    (env.out / ".index.mu.tmp").rmdir()
    assert folder_bytes(env.out) == before


def test_database_from_before_folders_were_recorded_keeps_its_files(tmp_path):
    """A version 1 database recorded file names only. Its files are taken to
    be in the folder configured now, so rns-blog's own index is not foreign."""
    import sqlite3

    db = tmp_path / "blog.db"
    out = tmp_path / "pages" / "blog"
    clock = FakeClock()
    first = Store(db)
    publisher = make_publisher(first, out, clock)
    blog = Blog(first, [AUTHOR], clock=clock, output=publisher)
    draft = blog.create_draft(AUTHOR, "Hello World", "one")
    blog.publish(AUTHOR, draft.id, draft.revision)
    first.close()
    # Turn it back into what the first release wrote.
    conn = sqlite3.connect(str(db))
    conn.execute("DELETE FROM meta WHERE key != 'schema_version'")
    conn.execute("UPDATE meta SET value = '1' WHERE key = 'schema_version'")
    conn.commit()
    conn.close()
    before = folder_bytes(out)

    store = Store(db)
    try:
        restarted = make_publisher(store, out, clock)
        restarted.check_folder()
        restarted.rebuild()
        assert folder_bytes(out) == before
        assert store.recorded_files() == {"hello-world.mu", "index.mu"}
        assert store.output_folder() == str(out.resolve())
    finally:
        store.close()


def test_same_folder_by_another_path_is_not_a_change(env):
    published_and_listed(env)
    before = folder_bytes(env.out)
    alias = env.root / "pages-link"
    alias.symlink_to(env.root / "pages")

    restarted = make_publisher(env.store, alias / "blog", env.clock)
    restarted.check_folder()
    restarted.rebuild()

    assert folder_bytes(env.out) == before
    # Treated as the same folder, so nothing is ever taken down: a rebuild
    # that fails part-way leaves every page in place.
    block_index_write(env)
    with pytest.raises(OSError):
        make_publisher(env.store, alias / "blog", env.clock).rebuild()
    (env.out / ".index.mu.tmp").rmdir()
    assert folder_bytes(env.out) == before


# --- failures leave the folder as it was --------------------------------------


@pytest.fixture
def read_only_out(env):
    env.out.mkdir(parents=True)
    env.out.chmod(0o555)
    yield env.out
    env.out.chmod(0o755)


@skip_as_root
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
