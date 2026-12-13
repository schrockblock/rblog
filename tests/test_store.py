import sqlite3
import threading

import pytest

from rns_blog.errors import BlogError
from rns_blog.store import Post, Store

AUTHOR = "a" * 32


@pytest.fixture
def store():
    s = Store(":memory:")
    yield s
    s.close()


def test_insert_then_get_round_trips(store):
    post = store.insert_post("Title", "line one\nline two", AUTHOR, 100.0)
    assert post.revision == 1
    assert post.status == "draft"
    assert post.slug is None
    assert post.title == "Title"
    assert post.body == "line one\nline two"
    assert post.author == AUTHOR
    assert post.created_at == 100.0
    assert post.updated_at == 100.0
    assert post.first_published_at is None
    assert post.published_at is None
    assert store.get_post(post.id) == post
    assert store.get_post(post.id + 99) is None


def test_update_with_current_revision_bumps_revision(store):
    post = store.insert_post("Title", "body", AUTHOR, 100.0)
    updated = store.update_post(post.id, 1, 200.0, title="New", body="x\ny")
    assert updated is not None
    assert updated.revision == 2
    assert updated.title == "New"
    assert updated.body == "x\ny"
    assert updated.updated_at == 200.0
    assert updated.created_at == 100.0
    assert store.get_post(post.id) == updated


def test_update_with_stale_revision_returns_none_and_changes_nothing(store):
    post = store.insert_post("Title", "body", AUTHOR, 100.0)
    store.update_post(post.id, 1, 200.0, title="Second")
    before = store.get_post(post.id)
    assert store.update_post(post.id, 1, 300.0, title="Stale") is None
    assert store.get_post(post.id) == before


def test_update_rejects_unknown_columns(store):
    post = store.insert_post("Title", "body", AUTHOR, 100.0)
    with pytest.raises(ValueError):
        store.update_post(post.id, 1, 200.0, **{"title = 'x', author": "y"})
    with pytest.raises(ValueError):
        store.update_post(post.id, 1, 200.0, revision=50)
    assert store.get_post(post.id) == post


def test_restore_puts_back_every_field(store):
    original = store.insert_post("Title", "body", AUTHOR, 100.0)
    published = store.update_post(
        original.id,
        1,
        150.0,
        status="published",
        slug="title",
        first_published_at=150.0,
        published_at=150.0,
    )
    snapshot = store.get_post(published.id)
    store.update_post(
        snapshot.id,
        snapshot.revision,
        250.0,
        title="Other",
        body="other",
        status="draft",
        slug="other",
        first_published_at=None,
        published_at=None,
    )
    assert store.get_post(snapshot.id) != snapshot
    store.restore_post(snapshot)
    assert store.get_post(snapshot.id) == snapshot


def test_restore_re_creates_a_deleted_post(store):
    post = store.insert_post("Title", "body", AUTHOR, 100.0)
    published = store.update_post(post.id, 1, 150.0, status="published",
                                  slug="title", first_published_at=150.0,
                                  published_at=150.0)
    store.delete_post(post.id)
    store.restore_post(published)
    assert store.get_post(post.id) == published
    assert store.slug_in_use("title")


def test_restore_into_slug_clash_raises_and_keeps_other_post(store):
    post = store.insert_post("Title", "body", AUTHOR, 100.0)
    snapshot = store.update_post(post.id, 1, 150.0, slug="title")
    moved = store.update_post(post.id, 2, 160.0, slug="moved")
    other = store.insert_post("Other", "other", AUTHOR, 170.0)
    other = store.update_post(other.id, 1, 180.0, slug="title")
    with pytest.raises(sqlite3.IntegrityError):
        store.restore_post(snapshot)
    assert store.get_post(other.id) == other
    assert store.get_post(post.id) == moved


def test_list_orders_published_by_first_published_and_drafts_by_updated(store):
    a = store.insert_post("A", "", AUTHOR, 10.0)
    b = store.insert_post("B", "", AUTHOR, 20.0)
    c = store.insert_post("C", "", AUTHOR, 30.0)
    d = store.insert_post("D", "", AUTHOR, 40.0)
    # Publish a, then c, then b; republish a later (published_at moves,
    # first_published_at does not).
    store.update_post(a.id, 1, 500.0, status="published", slug="a",
                      first_published_at=100.0, published_at=100.0)
    store.update_post(c.id, 1, 501.0, status="published", slug="c",
                      first_published_at=300.0, published_at=300.0)
    store.update_post(b.id, 1, 502.0, status="published", slug="b",
                      first_published_at=200.0, published_at=200.0)
    store.update_post(a.id, 2, 503.0, published_at=900.0)
    assert [p.title for p in store.list_posts("published")] == ["C", "B", "A"]
    assert [p.title for p in store.list_posts("draft")] == ["D"]

    # Drafts: most recently updated first.
    e = store.insert_post("E", "", AUTHOR, 5.0)
    store.update_post(e.id, 1, 1000.0, body="touched")
    store.update_post(d.id, 1, 700.0, body="touched")
    assert [p.title for p in store.list_posts("draft")] == ["E", "D"]


def test_delete_removes_post(store):
    post = store.insert_post("Title", "body", AUTHOR, 100.0)
    other = store.insert_post("Other", "body", AUTHOR, 101.0)
    store.delete_post(post.id)
    assert store.get_post(post.id) is None
    assert store.get_post(other.id) == other
    assert [p.id for p in store.list_posts("draft")] == [other.id]


def test_slug_in_use(store):
    post = store.insert_post("Title", "body", AUTHOR, 100.0)
    assert not store.slug_in_use("title")
    store.update_post(post.id, 1, 200.0, slug="title")
    assert store.slug_in_use("title")
    assert not store.slug_in_use("other")


def test_recorded_files_round_trip(store):
    assert store.recorded_files() == set()
    store.record_file("a.mu")
    store.record_file("b.mu")
    store.record_file("a.mu")
    assert store.recorded_files() == {"a.mu", "b.mu"}
    store.forget_file("a.mu")
    assert store.recorded_files() == {"b.mu"}
    store.forget_file("missing.mu")
    assert store.recorded_files() == {"b.mu"}


def test_data_survives_reopen(tmp_path):
    path = tmp_path / "blog.db"
    first = Store(path)
    post = first.insert_post("Title", "a\nb", AUTHOR, 100.0)
    first.update_post(post.id, 1, 200.0, slug="title")
    first.record_file("title.mu")
    expected = first.get_post(post.id)
    first.close()

    second = Store(path)
    try:
        assert second.get_post(post.id) == expected
        assert second.recorded_files() == {"title.mu"}
        assert second.slug_in_use("title")
    finally:
        second.close()


def schema_version(path):
    conn = sqlite3.connect(str(path))
    try:
        return conn.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()[0]
    finally:
        conn.close()


def test_new_database_is_version_2_with_no_output_folder(tmp_path):
    path = tmp_path / "blog.db"
    Store(path).close()

    assert schema_version(path) == "2"
    store = Store(path)
    try:
        assert store.output_folder() is None
    finally:
        store.close()


def test_output_folder_round_trips_and_moving_forgets_files(tmp_path):
    path = tmp_path / "blog.db"
    store = Store(path)
    store.set_output_folder("/srv/pages/blog")
    store.record_file("a.mu")
    store.close()

    store = Store(path)
    try:
        assert store.output_folder() == "/srv/pages/blog"
        assert store.recorded_files() == {"a.mu"}
        store.move_output("/srv/pages/notes")
        assert store.output_folder() == "/srv/pages/notes"
        assert store.recorded_files() == set()
    finally:
        store.close()


# The schema of the first release: file names with no folder.
VERSION_1 = """
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE posts (
    id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, body TEXT NOT NULL,
    status TEXT NOT NULL, slug TEXT UNIQUE, revision INTEGER NOT NULL,
    author TEXT NOT NULL, created_at REAL NOT NULL, updated_at REAL NOT NULL,
    first_published_at REAL, published_at REAL
);
CREATE TABLE files (name TEXT PRIMARY KEY);
INSERT INTO meta (key, value) VALUES ('schema_version', '1');
INSERT INTO posts VALUES (1, 'Hello', 'one', 'published', 'hello', 3, '{author}',
                          100.0, 200.0, 150.0, 150.0);
INSERT INTO files (name) VALUES ('hello.mu'), ('index.mu');
"""


def make_database(path, script):
    conn = sqlite3.connect(str(path))
    try:
        conn.executescript(script)
        conn.commit()
    finally:
        conn.close()


def test_version_1_database_is_migrated_in_place(tmp_path):
    path = tmp_path / "blog.db"
    make_database(path, VERSION_1.format(author=AUTHOR))

    store = Store(path)
    try:
        post = store.get_post(1)
        assert (post.title, post.status, post.slug, post.revision) == ("Hello", "published", "hello", 3)
        assert store.recorded_files() == {"hello.mu", "index.mu"}
        # The folder the old files were written to was never recorded.
        assert store.output_folder() is None
    finally:
        store.close()
    assert schema_version(path) == "2"


@pytest.mark.parametrize("version", ["3", "99", "banana"])
def test_unknown_database_version_is_refused_and_left_alone(tmp_path, version):
    path = tmp_path / "blog.db"
    make_database(path, VERSION_1.format(author=AUTHOR).replace(
        "('schema_version', '1')", f"('schema_version', '{version}')"))

    with pytest.raises(BlogError) as caught:
        Store(path)

    message = str(caught.value)
    assert str(path) in message
    assert version in message
    assert schema_version(path) == version


def test_concurrent_updates_only_one_wins(store):
    post = store.insert_post("Title", "body", AUTHOR, 100.0)
    barrier = threading.Barrier(2)
    results = []

    def worker(title):
        barrier.wait()
        results.append(store.update_post(post.id, 1, 200.0, title=title))

    threads = [threading.Thread(target=worker, args=(t,)) for t in ("one", "two")]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    winners = [r for r in results if r is not None]
    assert len(results) == 2
    assert len(winners) == 1
    assert store.get_post(post.id).revision == 2
    assert store.get_post(post.id).title == winners[0].title


def test_post_is_frozen():
    post = Post(1, "t", "", "draft", None, 1, AUTHOR, 1.0, 1.0, None, None)
    with pytest.raises(Exception):
        post.title = "x"
