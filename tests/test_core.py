import pytest

from conftest import AUTHOR, OTHER_AUTHOR, STRANGER, FakeClock
from rns_blog.core import Blog, clean_title, make_slug, normalise_author, split_lines
from rns_blog.errors import (
    FileConflict,
    Invalid,
    NotAuthorised,
    NotFound,
    PublishFailed,
    StaleRevision,
)
from rns_blog.store import Store


class RecordingOutput:
    """Records every call. Slugs in `blocked` cannot be written; when
    `fail_with` is set, post_changed raises it; when `fail_remove_with` is
    set, post_removed raises it. `block_all` makes every slug unwritable."""

    def __init__(self):
        self.calls = []
        self.blocked = set()
        self.block_all = False
        self.fail_with = None
        self.fail_remove_with = None

    def can_write(self, slug):
        return not self.block_all and slug not in self.blocked

    def post_changed(self, post):
        self.calls.append(("changed", post))
        if self.fail_with is not None:
            raise self.fail_with

    def post_removed(self, slug):
        self.calls.append(("removed", slug))
        if self.fail_remove_with is not None:
            raise self.fail_remove_with


@pytest.fixture
def store():
    s = Store(":memory:")
    yield s
    s.close()


@pytest.fixture
def clock():
    return FakeClock()


@pytest.fixture
def output():
    return RecordingOutput()


@pytest.fixture
def blog(store, clock, output):
    return Blog(store, [AUTHOR, OTHER_AUTHOR], clock=clock, output=output)


def published_post(blog, title="Hello World", body="one\ntwo\nthree"):
    post = blog.create_draft(AUTHOR, title, body)
    return blog.publish(AUTHOR, post.id, post.revision)


# --- authorisation -------------------------------------------------------

# Each entry runs one Blog method against a published post with body
# "one\ntwo\nthree".
OPERATIONS = {
    "create_draft": lambda b, who, p: b.create_draft(who, "T", "x"),
    "set_title": lambda b, who, p: b.set_title(who, p.id, p.revision, "New"),
    "replace_body": lambda b, who, p: b.replace_body(who, p.id, p.revision, "new"),
    "append_body": lambda b, who, p: b.append_body(who, p.id, p.revision, "four"),
    "edit_line": lambda b, who, p: b.edit_line(who, p.id, p.revision, 1, "uno"),
    "insert_line": lambda b, who, p: b.insert_line(who, p.id, p.revision, 0, "zero"),
    "delete_line": lambda b, who, p: b.delete_line(who, p.id, p.revision, 1),
    "publish": lambda b, who, p: b.publish(who, p.id, p.revision),
    "unpublish": lambda b, who, p: b.unpublish(who, p.id, p.revision),
    "delete": lambda b, who, p: b.delete(who, p.id, p.revision),
    "get": lambda b, who, p: b.get(who, p.id),
    "get_line": lambda b, who, p: b.get_line(who, p.id, p.revision, 1),
    "check_insert_point": lambda b, who, p: b.check_insert_point(who, p.id, p.revision, 0),
    "list_posts": lambda b, who, p: b.list_posts(who, "published"),
}

CHANGING = [
    "set_title",
    "replace_body",
    "append_body",
    "edit_line",
    "insert_line",
    "delete_line",
    "publish",
    "unpublish",
    "delete",
]


@pytest.mark.parametrize("name", sorted(OPERATIONS))
def test_only_authors_may_call(name, blog, store, output):
    op = OPERATIONS[name]
    post = published_post(blog)
    output.calls.clear()

    for outsider in (STRANGER, None):
        with pytest.raises(NotAuthorised):
            op(blog, outsider, post)
        assert store.get_post(post.id) == post
        assert store.list_posts("draft") == []
        assert output.calls == []

    op(blog, OTHER_AUTHOR, post)  # an author is let through


def test_is_author(blog):
    assert blog.is_author(AUTHOR)
    assert blog.is_author(OTHER_AUTHOR)
    assert not blog.is_author(STRANGER)
    assert not blog.is_author(None)
    assert not blog.is_author("not a hash")


def test_unknown_post_is_not_found(blog):
    with pytest.raises(NotFound):
        blog.get(AUTHOR, 999)
    with pytest.raises(NotFound):
        blog.set_title(AUTHOR, 999, 1, "x")


# --- revisions -----------------------------------------------------------


@pytest.mark.parametrize("name", CHANGING)
def test_stale_revision_is_refused_and_writes_nothing(name, blog, store, output):
    seen = published_post(blog)
    current = blog.set_title(AUTHOR, seen.id, seen.revision, "Changed meanwhile")
    output.calls.clear()

    with pytest.raises(StaleRevision):
        OPERATIONS[name](blog, AUTHOR, seen)

    assert store.get_post(seen.id) == current
    assert output.calls == []


# --- text normalisation --------------------------------------------------


def test_crlf_and_trailing_newline_are_normalised(blog):
    post = blog.create_draft(AUTHOR, "T", "a\r\nb\r\n")
    assert post.body == "a\nb"
    post = blog.replace_body(AUTHOR, post.id, post.revision, "c\rd\r\n\n")
    assert post.body == "c\nd"


def test_title_loses_backticks_brackets_and_line_breaks():
    assert clean_title("  A `big`\r\n[day] > out\rnow\n ") == "A big (day) > out now"


def test_create_draft_and_set_title_clean_the_title(blog):
    post = blog.create_draft(AUTHOR, "`x`\n[y]", "")
    assert post.title == "x (y)"
    post = blog.set_title(AUTHOR, post.id, post.revision, " a\r\nb` ")
    assert post.title == "a b"


DECOMPOSED = "café"  # e + COMBINING ACUTE ACCENT
COMPOSED = "café"

# Every way text enters a post, given decomposed input. Each returns the
# stored post and the part of it that holds the text.
TEXT_INPUTS = {
    "create-title": lambda b, p: b.create_draft(AUTHOR, DECOMPOSED, "x").title,
    "create-body": lambda b, p: b.create_draft(AUTHOR, "T", DECOMPOSED).body,
    "set-title": lambda b, p: b.set_title(AUTHOR, p.id, p.revision, DECOMPOSED).title,
    "replace-body": lambda b, p: b.replace_body(AUTHOR, p.id, p.revision, DECOMPOSED).body,
    "append": lambda b, p: b.append_body(AUTHOR, p.id, p.revision, DECOMPOSED).body,
    "edit-line": lambda b, p: b.edit_line(AUTHOR, p.id, p.revision, 1, DECOMPOSED).body,
    "insert-line": lambda b, p: b.insert_line(AUTHOR, p.id, p.revision, 0, DECOMPOSED).body,
}


@pytest.mark.parametrize("op", TEXT_INPUTS.values(), ids=TEXT_INPUTS.keys())
def test_text_is_stored_in_nfc(blog, op):
    post = blog.create_draft(AUTHOR, "T", "one")

    stored = op(blog, post)

    assert COMPOSED in stored
    assert "́" not in stored


def test_normalise_author_accepts_brackets_and_uppercase():
    assert normalise_author("<" + "AB" * 16 + ">") == "ab" * 16
    assert normalise_author(" AB:" * 16) == "ab" * 16
    with pytest.raises(Invalid):
        normalise_author("ab" * 15)
    with pytest.raises(Invalid):
        normalise_author("zz" * 16)


def test_author_list_accepts_brackets_and_uppercase(store, clock):
    blog = Blog(store, ["<" + "AB" * 16 + ">"], clock=clock)
    assert blog.is_author("ab" * 16)
    assert blog.is_author("<" + "Ab" * 16 + ">")
    assert blog.create_draft("<" + "AB" * 16 + ">", "T", "").author == "ab" * 16


def test_split_lines():
    assert split_lines("") == []
    assert split_lines("a") == ["a"]
    assert split_lines("a\n\nb") == ["a", "", "b"]


# --- line operations -----------------------------------------------------


@pytest.fixture
def draft(blog):
    return blog.create_draft(AUTHOR, "T", "one\ntwo\nthree")


def test_edit_first_and_last_line(blog, draft):
    post = blog.edit_line(AUTHOR, draft.id, draft.revision, 1, "uno")
    assert post.body == "uno\ntwo\nthree"
    post = blog.edit_line(AUTHOR, post.id, post.revision, 3, "tres")
    assert post.body == "uno\ntwo\ntres"


def test_edit_line_with_several_lines_splices_them_in(blog, draft):
    post = blog.edit_line(AUTHOR, draft.id, draft.revision, 2, "a\r\nb\n")
    assert post.body == "one\na\nb\nthree"


def test_edit_line_out_of_range_is_invalid(blog, store, draft):
    for line_no in (0, 4, -1):
        with pytest.raises(Invalid):
            blog.edit_line(AUTHOR, draft.id, draft.revision, line_no, "x")
    assert store.get_post(draft.id) == draft


def test_insert_at_top_and_after_last_line(blog, draft):
    post = blog.insert_line(AUTHOR, draft.id, draft.revision, 0, "zero")
    assert post.body == "zero\none\ntwo\nthree"
    post = blog.insert_line(AUTHOR, post.id, post.revision, 4, "four")
    assert post.body == "zero\none\ntwo\nthree\nfour"


def test_insert_several_lines(blog, draft):
    post = blog.insert_line(AUTHOR, draft.id, draft.revision, 1, "a\nb")
    assert post.body == "one\na\nb\ntwo\nthree"


def test_insert_out_of_range_is_invalid(blog, store, draft):
    for after in (-1, 4):
        with pytest.raises(Invalid):
            blog.insert_line(AUTHOR, draft.id, draft.revision, after, "x")
    assert store.get_post(draft.id) == draft


def test_delete_first_and_last_line(blog, draft):
    post = blog.delete_line(AUTHOR, draft.id, draft.revision, 1)
    assert post.body == "two\nthree"
    post = blog.delete_line(AUTHOR, post.id, post.revision, 2)
    assert post.body == "two"


def test_delete_line_out_of_range_is_invalid(blog, store, draft):
    for line_no in (0, 4):
        with pytest.raises(Invalid):
            blog.delete_line(AUTHOR, draft.id, draft.revision, line_no)
    assert store.get_post(draft.id) == draft


def test_get_line_returns_the_line_and_checks_revision_and_range(blog, store, draft):
    assert blog.get_line(AUTHOR, draft.id, draft.revision, 1) == (draft, "one")
    assert blog.get_line(AUTHOR, draft.id, draft.revision, 3) == (draft, "three")
    for line_no in (0, 4, -1):
        with pytest.raises(Invalid, match=f"there is no line {line_no}"):
            blog.get_line(AUTHOR, draft.id, draft.revision, line_no)
    current = blog.set_title(AUTHOR, draft.id, draft.revision, "Changed")
    with pytest.raises(StaleRevision):
        blog.get_line(AUTHOR, draft.id, draft.revision, 1)
    with pytest.raises(NotFound):
        blog.get_line(AUTHOR, 999, 1, 1)
    assert store.get_post(draft.id) == current


def test_check_insert_point_checks_revision_and_range(blog, store, draft):
    assert blog.check_insert_point(AUTHOR, draft.id, draft.revision, 0) == draft
    assert blog.check_insert_point(AUTHOR, draft.id, draft.revision, 3) == draft
    for after in (-1, 4):
        with pytest.raises(Invalid, match=f"cannot insert after line {after}"):
            blog.check_insert_point(AUTHOR, draft.id, draft.revision, after)
    current = blog.set_title(AUTHOR, draft.id, draft.revision, "Changed")
    with pytest.raises(StaleRevision):
        blog.check_insert_point(AUTHOR, draft.id, draft.revision, 0)
    with pytest.raises(NotFound):
        blog.check_insert_point(AUTHOR, 999, 1, 0)
    assert store.get_post(draft.id) == current


def test_append_adds_lines_after_the_last(blog, draft):
    post = blog.append_body(AUTHOR, draft.id, draft.revision, "four\r\nfive\n")
    assert post.body == "one\ntwo\nthree\nfour\nfive"


def test_empty_body_has_no_lines_and_accepts_insert_at_zero(blog, store):
    post = blog.create_draft(AUTHOR, "T", "")
    assert split_lines(post.body) == []
    with pytest.raises(Invalid):
        blog.edit_line(AUTHOR, post.id, post.revision, 1, "x")
    with pytest.raises(Invalid):
        blog.insert_line(AUTHOR, post.id, post.revision, 1, "x")
    assert store.get_post(post.id) == post
    post = blog.insert_line(AUTHOR, post.id, post.revision, 0, "first")
    assert post.body == "first"
    post = blog.append_body(
        AUTHOR, blog.create_draft(AUTHOR, "T", "").id, 1, "only"
    )
    assert post.body == "only"


# --- publishing ----------------------------------------------------------


def test_publish_requires_title(blog, store, output):
    post = blog.create_draft(AUTHOR, " `\n ", "body")
    with pytest.raises(Invalid):
        blog.publish(AUTHOR, post.id, post.revision)
    assert store.get_post(post.id) == post
    assert output.calls == []


def test_publish_sets_slug_and_dates_once(blog, clock, output):
    post = blog.create_draft(AUTHOR, "Hello World", "body")
    clock.advance(60)
    published = blog.publish(AUTHOR, post.id, post.revision)
    assert published.status == "published"
    assert published.slug == "hello-world"
    assert published.first_published_at == clock.now
    assert published.published_at == clock.now
    assert output.calls == [("changed", published)]


def test_republish_keeps_slug_and_first_published(blog, clock):
    first = published_post(blog)
    clock.advance(60)
    draft = blog.unpublish(AUTHOR, first.id, first.revision)
    draft = blog.set_title(AUTHOR, draft.id, draft.revision, "Another Title")
    clock.advance(60)
    again = blog.publish(AUTHOR, draft.id, draft.revision)
    assert again.slug == "hello-world"
    assert again.first_published_at == first.first_published_at
    assert again.published_at == clock.now


def test_republish_onto_foreign_file_raises_file_conflict(blog, store, output):
    first = published_post(blog)
    draft = blog.unpublish(AUTHOR, first.id, first.revision)
    output.blocked.add("hello-world")
    output.calls.clear()
    with pytest.raises(FileConflict):
        blog.publish(AUTHOR, draft.id, draft.revision)
    assert store.get_post(draft.id) == draft
    assert output.calls == []


def test_unpublish_keeps_slug_and_calls_post_removed(blog, output):
    post = published_post(blog)
    output.calls.clear()
    draft = blog.unpublish(AUTHOR, post.id, post.revision)
    assert draft.status == "draft"
    assert draft.slug == "hello-world"
    assert output.calls == [("removed", "hello-world")]


def test_edit_of_published_post_calls_post_changed(blog, output):
    post = published_post(blog)
    output.calls.clear()
    edited = blog.edit_line(AUTHOR, post.id, post.revision, 2, "TWO")
    assert edited.body == "one\nTWO\nthree"
    assert output.calls == [("changed", edited)]


def test_edit_of_draft_never_calls_output(blog, output, draft):
    post = blog.set_title(AUTHOR, draft.id, draft.revision, "New")
    post = blog.replace_body(AUTHOR, post.id, post.revision, "a\nb")
    post = blog.append_body(AUTHOR, post.id, post.revision, "c")
    post = blog.edit_line(AUTHOR, post.id, post.revision, 1, "A")
    post = blog.insert_line(AUTHOR, post.id, post.revision, 0, "top")
    post = blog.delete_line(AUTHOR, post.id, post.revision, 1)
    assert post.body == "A\nb\nc"
    blog.delete(AUTHOR, post.id, post.revision)
    assert output.calls == []


def test_delete_of_published_calls_post_removed(blog, store, output):
    post = published_post(blog)
    output.calls.clear()
    assert blog.delete(AUTHOR, post.id, post.revision) is None
    assert store.get_post(post.id) is None
    assert output.calls == [("removed", "hello-world")]


def test_failed_write_leaves_post_as_draft(blog, store, output):
    post = blog.create_draft(AUTHOR, "Hello World", "body")
    output.fail_with = OSError("disk full")
    with pytest.raises(PublishFailed, match="disk full"):
        blog.publish(AUTHOR, post.id, post.revision)
    assert store.get_post(post.id) == post
    assert not store.slug_in_use("hello-world")


def test_failed_write_of_edit_leaves_post_unchanged(blog, store, output):
    post = published_post(blog)
    output.fail_with = OSError("disk full")
    with pytest.raises(PublishFailed, match="disk full"):
        blog.replace_body(AUTHOR, post.id, post.revision, "new body")
    assert store.get_post(post.id) == post


def test_failed_removal_on_unpublish_leaves_post_published(blog, store, output):
    post = published_post(blog)
    output.fail_remove_with = OSError("read-only folder")
    with pytest.raises(PublishFailed, match="read-only folder"):
        blog.unpublish(AUTHOR, post.id, post.revision)
    assert store.get_post(post.id) == post


def test_failed_removal_on_delete_keeps_the_post(blog, store, output):
    post = published_post(blog)
    output.fail_remove_with = OSError("read-only folder")
    with pytest.raises(PublishFailed, match="read-only folder"):
        blog.delete(AUTHOR, post.id, post.revision)
    assert store.get_post(post.id) == post


def test_published_post_cannot_lose_its_title(blog, store, output):
    post = published_post(blog)
    output.calls.clear()
    with pytest.raises(Invalid):
        blog.set_title(AUTHOR, post.id, post.revision, " `\r\n` ")
    assert store.get_post(post.id) == post
    assert output.calls == []


def test_draft_may_have_an_empty_title(blog, draft):
    assert blog.set_title(AUTHOR, draft.id, draft.revision, "``").title == ""


# --- slugs ---------------------------------------------------------------


def test_slug_search_gives_up_after_suffix_50(blog, store, output):
    post = blog.create_draft(AUTHOR, "Hello World", "body")
    output.block_all = True
    with pytest.raises(FileConflict, match="hello-world-50"):
        blog.publish(AUTHOR, post.id, post.revision)
    assert store.get_post(post.id) == post
    assert output.calls == []


def test_slug_suffix_50_is_still_tried(blog, output):
    output.blocked.update({"hello-world"} | {f"hello-world-{n}" for n in range(2, 50)})
    assert published_post(blog).slug == "hello-world-50"


def test_same_title_twice_gets_a_suffix(blog):
    assert published_post(blog).slug == "hello-world"
    assert published_post(blog).slug == "hello-world-2"
    assert published_post(blog).slug == "hello-world-3"


def test_unpublished_post_keeps_its_slug_reserved(blog):
    first = published_post(blog)
    blog.unpublish(AUTHOR, first.id, first.revision)
    assert published_post(blog).slug == "hello-world-2"


def test_blocked_file_moves_slug_to_next_suffix(blog, output):
    output.blocked.update({"hello-world", "hello-world-2"})
    assert published_post(blog).slug == "hello-world-3"


def test_slug_of_punctuation_only_title_is_post(blog):
    assert make_slug("!!!") == "post"
    assert published_post(blog, title="!!!").slug == "post"


def test_slug_of_non_ascii_title_is_plain_ascii():
    slug = make_slug("Ünïcödé")
    assert slug
    assert set(slug) <= set("abcdefghijklmnopqrstuvwxyz0123456789-")
    assert not slug.startswith("-")
    assert not slug.endswith("-")


def test_slug_index_is_renamed(blog):
    assert make_slug("Index") == "index-post"
    assert published_post(blog, title="Index").slug == "index-post"


def test_slug_rules():
    assert make_slug("  Hello,  World!  ") == "hello-world"
    assert make_slug("a" * 59 + " b") == "a" * 59
    assert make_slug("x" * 70) == "x" * 60
    assert make_slug("Post 42") == "post-42"


# --- reading -------------------------------------------------------------


def test_list_posts_by_status(blog):
    a = blog.create_draft(AUTHOR, "A", "")
    b = published_post(blog, title="B")
    assert [p.id for p in blog.list_posts(AUTHOR, "draft")] == [a.id]
    assert [p.id for p in blog.list_posts(AUTHOR, "published")] == [b.id]
    with pytest.raises(Invalid):
        blog.list_posts(AUTHOR, "other")


def test_blog_without_output_publishes(store, clock):
    blog = Blog(store, [AUTHOR], clock=clock)
    post = published_post(blog)
    assert post.slug == "hello-world"
    assert blog.get(AUTHOR, post.id) == post
