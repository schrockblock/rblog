"""Scenario tests for the author screens: the real Store, Blog, Publisher and
AuthorPages together (see the `world` fixture in conftest.py for what is
faked and what is not modelled). Tests navigate with `world.follow`, so the
links the screens render are the links being tested. The scenario matrix is
docs/scenario-matrix.md."""

import re
import types
import warnings

import pytest

from conftest import (
    AUTHOR,
    BLOG_TITLE,
    LISTING_DELAY,
    OTHER_AUTHOR,
    STRANGER,
    MicronLinks,
    request_for,
)
from rns_blog import render
from rns_blog.pages import PATHS

INDEX = "/page/index.mu"
NEW = "/page/new.mu"
POST = "/page/post.mu"
EDIT = "/page/edit.mu"
LINE = "/page/line.mu"
DELETE = "/page/delete.mu"

LINE_RETYPE = "This line contains > and cannot be pre-filled. Retype it below."
TITLE_RETYPE = "This title contains > and cannot be pre-filled. Retype it below."
LINE_NOTE = [
    "Long text wraps in this box but is still one line of the post.",
    "Pressing Return starts a new line, and you then edit each line on its own.",
    "This is because a NomadNet page cannot fill in a box with several lines.",
]
NOTHING_CHANGED = "Nothing was changed; this is how the post is now."

# Task 5's actions, Task 6's, and one nobody uses.
ACTIONS = [
    None, "create", "publish", "unpublish", "confirm",
    "title", "append", "replace", "delline", "save", "bogus",
]

CHANGED = "The post changed since you last saw it."


# --- helpers -------------------------------------------------------------------


def top(page):
    """The first line a person sees: the line after the cache header."""
    return page.split("\n")[1]


def state(world):
    """Everything a person could observe changing: every post and every
    file in the pages folder."""
    posts = world.store.list_posts("draft") + world.store.list_posts("published")
    return sorted(posts, key=lambda p: p.id), world.files()


def edit_screen(world, title="Hello World", body="first line\nsecond line"):
    """Create a draft through the new-post screen; return the response, which
    is the edit screen."""
    form = world.get(NEW, c=0)
    return world.follow(form, "Save draft", fields={"title": title, "body": body})


def create(world, title="Hello World", body="first line\nsecond line"):
    """Create a draft through the new-post screen; return its post view,
    reached by the edit screen's View link."""
    return world.follow(edit_screen(world, title, body), "View")


def only_post(world):
    posts = world.store.list_posts("draft") + world.store.list_posts("published")
    assert len(posts) == 1, posts
    return posts[0]


def publish(world, title="Hello World", body="first line\nsecond line"):
    view = create(world, title, body)
    return world.follow(view, "Publish")


def post_file(world, slug="hello-world"):
    return world.files().get(f"blog/{slug}.mu")


# --- not recognised ----------------------------------------------------------------


@pytest.fixture
def two_posts(world):
    """A published post and a draft, made through the core."""
    pub = world.blog.create_draft(AUTHOR, "Public Title", "public body")
    pub = world.blog.publish(AUTHOR, pub.id, pub.revision)
    draft = world.blog.create_draft(AUTHOR, "Draft Title", "draft body")
    return pub, draft


@pytest.mark.parametrize("who", [STRANGER, None], ids=["stranger", "anonymous"])
@pytest.mark.parametrize("action", ACTIONS, ids=lambda a: a or "no-action")
@pytest.mark.parametrize("path", PATHS)
@pytest.mark.parametrize("target", ["draft", "published"])
def test_stranger_and_anonymous_get_not_recognised_on_every_path_and_action(
    world, two_posts, path, action, who, target
):
    pub, draft = two_posts
    post = pub if target == "published" else draft
    before = state(world)
    variables = {"id": post.id, "r": post.revision, "n": 1, "m": "edit", "c": 1}
    if action:
        variables["a"] = action

    page = world.post(
        path, who, fields={"title": "Typed Title", "body": "typed body", "text": "typed text"},
        **variables,
    )

    assert page.startswith("#!c=0\n")
    assert "not recognised" in page
    assert "Identify when connecting" in page
    for secret in ("Public Title", "public body", "Draft Title", "draft body",
                   "Typed Title", "typed body", "typed text"):
        assert secret not in page
    assert "`[" not in page
    assert world.links(page) == []
    assert state(world) == before


def test_not_recognised_shows_presented_hash(world):
    stranger_page = world.get(INDEX, STRANGER, c=1)
    anonymous_page = world.get(INDEX, None, c=1)

    assert STRANGER in stranger_page
    assert "No identity was presented." not in stranger_page
    assert "No identity was presented." in anonymous_page
    assert STRANGER not in anonymous_page
    assert "managed here" in stranger_page
    assert "managed here" in anonymous_page


def test_not_recognised_says_how_to_turn_on_identify(world):
    page = world.get(INDEX, None)

    # The real steps, docs/verified-constraints.md item 3.
    for step in ("Ctrl+S", "Saved Nodes", "Info", '"Identify when connecting"', "reconnect"):
        assert step in page, step
    assert "config.toml" in page


# --- the dashboard ----------------------------------------------------------------


def dashboard_rows(page):
    """Each listed post as (section, line), in page order."""
    rows, section = [], None
    for line in page.split("\n"):
        if line.startswith(">>"):
            section = line[2:]
        elif section and re.match(r"\d{4}-\d{2}-\d{2} ", line):
            rows.append((section, line))
    return rows


def test_dashboard_lists_drafts_then_published(world):
    older = world.blog.create_draft(AUTHOR, "Older Draft", "x")
    world.clock.advance(60)
    first = world.blog.create_draft(AUTHOR, "First Published", "x")
    world.blog.publish(AUTHOR, first.id, first.revision)
    world.clock.advance(60)
    second = world.blog.create_draft(AUTHOR, "Second Published", "x")
    world.blog.publish(AUTHOR, second.id, second.revision)
    world.clock.advance(60)
    world.blog.create_draft(AUTHOR, "Newer Draft", "x")

    page = world.get(INDEX, c=0)

    assert [(s, line.split(" ", 1)[1]) for s, line in dashboard_rows(page)] == [
        ("Drafts", "Newer Draft"),
        ("Drafts", "Older Draft"),
        ("Published", "Second Published"),
        ("Published", "First Published"),
    ]
    labels = [link.label for link in world.links(page)]
    assert labels == [
        "New post",
        "View", "Edit", "Publish", "Delete",
        "View", "Edit", "Publish", "Delete",
        "View", "Edit", "Unpublish", "Delete",
        "View", "Edit", "Unpublish", "Delete",
    ]
    view_links = [link for link in world.links(page) if link.label == "View"]
    assert view_links[1].link_fields[0] == f"id={older.id}"


def test_dashboard_with_no_posts_says_so(world):
    page = world.get(INDEX, c=0)

    assert "No drafts." in page
    assert "Nothing published yet." in page
    assert [link.label for link in world.links(page)] == ["New post"]


def test_untitled_draft_is_listed_as_untitled(world):
    world.blog.create_draft(AUTHOR, "", "words")

    page = world.get(INDEX, c=0)

    assert [line for _, line in dashboard_rows(page)] == ["2027-01-15 (untitled)"]


def test_draft_date_on_dashboard_is_last_updated(world):
    draft = world.blog.create_draft(AUTHOR, "Draft", "x")
    world.clock.advance(86_400 * 2)
    world.blog.replace_body(AUTHOR, draft.id, draft.revision, "y")

    page = world.get(INDEX, c=0)

    assert [line for _, line in dashboard_rows(page)] == ["2027-01-17 Draft"]


def test_published_date_on_dashboard_is_first_published(world):
    a = world.blog.create_draft(AUTHOR, "Alpha", "x")
    a = world.blog.publish(AUTHOR, a.id, a.revision)
    world.clock.advance(86_400)
    b = world.blog.create_draft(AUTHOR, "Beta", "x")
    world.blog.publish(AUTHOR, b.id, b.revision)
    world.clock.advance(86_400)
    # Editing, unpublishing and republishing Alpha must not move it.
    a = world.blog.replace_body(AUTHOR, a.id, a.revision, "edited")
    a = world.blog.unpublish(AUTHOR, a.id, a.revision)
    world.blog.publish(AUTHOR, a.id, a.revision)

    page = world.get(INDEX, c=0)

    assert [line for _, line in dashboard_rows(page)] == [
        "2027-01-16 Beta",
        "2027-01-15 Alpha",
    ]


# --- new post --------------------------------------------------------------------


def test_new_post_form_has_title_and_multirow_body(world):
    dashboard = world.get(INDEX, c=0)
    form = world.follow(dashboard, "New post")

    fields = {(f.name, f.width, f.rows, f.value) for f in MicronLinks.parse(form).fields}
    assert fields == {("title", 40, 1, ""), ("body", 40, 12, "")}
    assert world.store.list_posts("draft") == []


def test_new_post_flow_creates_draft_and_no_public_file(world):
    dashboard = world.get(INDEX, c=0)
    form = world.follow(dashboard, "New post")

    page = world.follow(form, "Save draft", fields={"title": "Hello World", "body": "some words"})

    post = only_post(world)
    assert (post.status, post.title, post.body) == ("draft", "Hello World", "some words")
    assert "Draft saved." in top(page)
    assert "Hello World" in page
    assert "some words" in page.split("\n")
    assert world.files() == {}
    dashboard = world.get(INDEX, c=0)
    assert [line for _, line in dashboard_rows(dashboard)] == ["2027-01-15 Hello World"]


def test_multiline_body_keeps_line_breaks(world):
    create(world, "Lines", "one\ntwo\n\nfour")

    assert only_post(world).body == "one\ntwo\n\nfour"


def test_create_without_fields_makes_an_empty_untitled_draft(world):
    page = world.get(NEW, a="create", c=0)

    post = only_post(world)
    assert (post.title, post.body, post.status) == ("", "", "draft")
    assert "Draft saved." in top(page)
    assert "(untitled)" in page


# --- post view -------------------------------------------------------------------


def test_post_view_shows_status_title_and_body(world):
    world.blog.create_draft(AUTHOR, "Hello World", "first line\n`!bold`! line")
    dashboard = world.get(INDEX, c=0)

    page = world.follow(dashboard, "View")

    lines = page.split("\n")
    assert "Status: draft" in lines
    assert ">Hello World" in lines
    # The body as it will render: emitted as micron, not escaped and not in
    # a literal block.
    assert "first line" in lines
    assert "`!bold`! line" in lines
    assert "`=" not in lines
    assert [link.label for link in world.links(page)] == [
        "Edit", "Publish", "Delete", "Dashboard",
    ]


@pytest.mark.parametrize(
    "body",
    ["`=\nan open literal block", "`t\nan|open|table"],
    ids=["literal", "table"],
)
def test_post_view_closes_open_blocks_so_links_survive(world, body):
    world.blog.create_draft(AUTHOR, "Hello World", body)
    view = world.follow(world.get(INDEX, c=0), "View")

    assert [link.label for link in world.links(view)] == [
        "Edit", "Publish", "Delete", "Dashboard",
    ]
    page = world.follow(view, "Publish")
    assert "Published." in top(page)
    assert only_post(world).status == "published"


# --- publish and unpublish ------------------------------------------------------------


def test_publish_from_post_view_writes_file(world):
    view = create(world, "Hello World", "first line\nsecond line")
    assert world.files() == {}

    page = world.follow(view, "Publish")

    assert "Published." in top(page)
    assert "Status: published" in page.split("\n")
    assert only_post(world).status == "published"
    files = world.files()
    assert set(files) == {"blog/hello-world.mu", "blog/index.mu"}
    assert "second line" in files["blog/hello-world.mu"].split("\n")
    # The list links to the post only after the listing delay.
    assert "hello-world.mu" not in files["blog/index.mu"]
    assert [link.label for link in world.links(page)] == [
        "Edit", "Unpublish", "Delete", "Dashboard",
    ]


def waiting_notice(seconds):
    return (
        f"Published. It joins the blog's home page in about {seconds} seconds. "
        "If it is missing after that, reload the page."
    )


def test_publish_says_when_the_post_joins_the_home_page(world):
    page = publish(world)

    assert waiting_notice(LISTING_DELAY) in top(page)


def test_republish_inside_the_delay_says_the_time_that_is_left(world):
    page = publish(world)
    world.clock.advance(29.5)
    page = world.follow(page, "Unpublish")

    page = world.follow(page, "Publish")

    assert waiting_notice(61) in top(page)  # 60.5 s left, rounded up


def test_republish_of_a_listed_post_gives_no_wait(world):
    page = publish(world)
    world.clock.advance(LISTING_DELAY)
    world.publisher.tick()
    page = world.follow(page, "Unpublish")

    page = world.follow(page, "Publish")

    assert top(page) == "`!Published.``"
    assert "hello-world.mu" in world.files()["blog/index.mu"]


def test_publish_from_dashboard_shows_post_view(world):
    world.blog.create_draft(AUTHOR, "Hello World", "words")
    dashboard = world.get(INDEX, c=0)

    page = world.follow(dashboard, "Publish")

    assert "Published." in top(page)
    assert "Status: published" in page.split("\n")
    assert post_file(world) is not None


def test_unpublish_from_post_view_removes_file(world):
    view = publish(world, "Hello World", "the body")
    world.clock.advance(LISTING_DELAY)
    world.publisher.tick()
    assert "hello-world.mu" in world.files()["blog/index.mu"]

    page = world.follow(view, "Unpublish")

    assert "Unpublished." in top(page)
    assert "Status: draft" in page.split("\n")
    assert only_post(world).status == "draft"
    files = world.files()
    assert set(files) == {"blog/index.mu"}
    assert "hello-world.mu" not in files["blog/index.mu"]
    assert "the body" not in files["blog/index.mu"]


def test_unpublish_of_a_draft_shows_reason_and_changes_nothing(world):
    create(world)
    post = only_post(world)
    before = state(world)

    page = world.get(POST, id=post.id, r=post.revision, a="unpublish", c=0)

    assert "The post is not published." in top(page)
    assert "Status: draft" in page.split("\n")
    assert state(world) == before


def test_publish_without_title_shows_reason_and_stays_draft(world):
    view = create(world, "", "a body but no title")
    before = state(world)

    page = world.follow(view, "Publish")

    assert "A post needs a title before it can be published." in top(page)
    assert "Status: draft" in page.split("\n")
    assert only_post(world).status == "draft"
    assert state(world) == before


def test_publish_blocked_by_foreign_index_shows_reason_and_stays_draft(world):
    world.out_dir.mkdir(parents=True)
    (world.out_dir / "index.mu").write_text("the node's own blog index\n")
    view = create(world)

    page = world.follow(view, "Publish")

    assert "was not written by rns-blog" in top(page)
    assert "Status: draft" in page.split("\n")
    assert only_post(world).status == "draft"
    assert world.files() == {"blog/index.mu": "the node's own blog index\n"}


def test_stale_publish_link_shows_changed_message_and_does_nothing(world):
    view = create(world, "Hello World", "words")
    post = only_post(world)
    # Another author changes the post after this view was rendered.
    world.blog.set_title(AUTHOR, post.id, post.revision, "Changed Title")
    before = state(world)

    page = world.follow(view, "Publish")

    assert CHANGED in top(page)
    assert "Status: draft" in page.split("\n")
    assert ">Changed Title" in page.split("\n")
    assert state(world) == before
    assert world.files() == {}


@pytest.mark.parametrize("action", ["unpublish", "delete"])
def test_stale_unpublish_and_delete_links_show_changed_message_and_do_nothing(world, action):
    view = publish(world, "Hello World", "words")
    post = only_post(world)
    if action == "unpublish":
        link_page, label = view, "Unpublish"
    else:
        link_page, label = world.follow(view, "Delete"), "Yes, delete it"
    world.blog.replace_body(AUTHOR, post.id, post.revision, "changed words")
    before = state(world)

    page = world.follow(link_page, label)

    assert CHANGED in top(page)
    assert "Status: published" in page.split("\n")
    assert "changed words" in page.split("\n")
    assert state(world) == before


# --- delete ----------------------------------------------------------------------


def test_delete_asks_first_then_deletes(world):
    view = create(world, "Hello World", "words")
    post = only_post(world)

    confirm = world.follow(view, "Delete")

    assert world.store.get_post(post.id) == post
    assert "Delete" in confirm and "Hello World" in confirm
    assert "cannot be undone" in confirm
    assert [link.label for link in world.links(confirm)] == ["Yes, delete it", "No, keep it"]
    kept = world.follow(confirm, "No, keep it")
    assert world.store.get_post(post.id) == post
    assert ">Hello World" in kept.split("\n")

    page = world.follow(confirm, "Yes, delete it")

    assert "Deleted." in top(page)
    assert world.store.get_post(post.id) is None
    assert "Hello World" not in page
    assert "No drafts." in page


def test_delete_link_from_an_old_screen_warns_and_confirms_what_is_shown(world):
    view = create(world, "Hello World", "words")
    post = only_post(world)
    world.blog.set_title(AUTHOR, post.id, post.revision, "Changed Title")

    confirm = world.follow(view, "Delete")

    assert CHANGED in top(confirm)
    assert "Changed Title" in confirm
    assert world.store.get_post(post.id) is not None
    page = world.follow(confirm, "Yes, delete it")
    assert "Deleted." in top(page)
    assert world.store.get_post(post.id) is None


def test_delete_of_published_post_removes_its_file(world):
    view = publish(world, "Hello World", "words")
    world.clock.advance(LISTING_DELAY)
    world.publisher.tick()
    assert post_file(world) is not None

    confirm = world.follow(view, "Delete")
    assert post_file(world) is not None
    assert "public page" in confirm

    page = world.follow(confirm, "Yes, delete it")

    assert "Deleted." in top(page)
    files = world.files()
    assert set(files) == {"blog/index.mu"}
    assert "hello-world" not in files["blog/index.mu"]


# --- the edit screen and the line screen -----------------------------------------------


def field_list(page):
    """The page's text fields as NomadNet finds them: (name, width, rows,
    pre-filled value)."""
    return [(f.name, f.width, f.rows, f.value) for f in MicronLinks.parse(page).fields]


def literal_blocks(page):
    """The text of each literal block, line by line, as NomadNet shows it."""
    blocks, current = [], None
    for line in page.split("\n"):
        if line == render.LITERAL:
            if current is None:
                current = []
            else:
                blocks.append(current)
                current = None
        elif current is not None:
            current.append(render.LITERAL if line == "\\" + render.LITERAL else line)
    return blocks


def numbered_lines(page):
    """The body as the edit screen shows it: [(number, text)], read from each
    "Line N" followed by a one-line literal block, or by "(blank)"."""
    lines = page.split("\n")
    shown = []
    for i, line in enumerate(lines):
        match = re.fullmatch(r"Line (\d+)", line)
        if not match:
            continue
        if lines[i + 1] == "(blank)":
            shown.append((int(match.group(1)), ""))
            continue
        assert lines[i + 1] == render.LITERAL and lines[i + 3] == render.LITERAL, lines[i : i + 4]
        text = lines[i + 2]
        shown.append((int(match.group(1)), render.LITERAL if text == "\\" + render.LITERAL else text))
    return shown


def labels(world, page):
    return [link.label for link in world.links(page)]


def save_line(world, edit, label, typed, nth=None):
    """Open the line screen by `label` and save `typed` from it."""
    line_screen = world.follow(edit, label, nth=nth)
    return world.follow(line_screen, "Save", fields={"text": typed})


def test_create_answers_with_the_edit_screen(world):
    page = edit_screen(world, "Hello World", "first line\nsecond line")

    assert "Draft saved." in top(page)
    assert numbered_lines(page) == [(1, "first line"), (2, "second line")]
    assert field_list(page)[0] == ("title", 40, 1, "Hello World")


def test_edit_screen_lists_lines_with_numbers(world):
    body = "\n".join([
        "first",
        "`!bold`! and `[a link`:/page/x.mu`k=1]",
        "",
        "-not a divider",
        "`=",
        "`<20|sneaky`a field>",
        "#not a comment",
    ])

    page = edit_screen(world, "Hello World", body)

    # Every line, numbered, exactly as typed: no markup takes effect.
    assert numbered_lines(page) == [
        (1, "first"),
        (2, "`!bold`! and `[a link`:/page/x.mu`k=1]"),
        (3, ""),
        (4, "-not a divider"),
        (5, "`="),
        (6, "`<20|sneaky`a field>"),
        (7, "#not a comment"),
    ]
    # No link or field comes from the body.
    assert labels(world, page) == [
        "Save title",
        "Insert at top",
        *["Edit", "Delete", "Insert after"] * 7,
        "Append",
        "Replace whole body",
        "View",
        "Dashboard",
    ]
    assert field_list(page) == [
        ("title", 40, 1, "Hello World"),
        ("text", 40, 6, ""),
        ("body", 40, 12, ""),
    ]


def test_title_field_is_prefilled_and_saves(world):
    page = edit_screen(world, "Hello World")
    assert field_list(page)[0] == ("title", 40, 1, "Hello World")
    assert TITLE_RETYPE not in page

    page = world.follow(page, "Save title", fields={"title": "New Title"})

    assert "Title saved." in top(page)
    assert only_post(world).title == "New Title"
    assert field_list(page)[0] == ("title", 40, 1, "New Title")


def test_title_with_gt_is_not_prefilled(world):
    page = edit_screen(world, "Less > more")

    assert field_list(page)[0] == ("title", 40, 1, "")
    assert "Current title: Less > more" in page.split("\n")
    assert TITLE_RETYPE in page.split("\n")
    page = world.follow(page, "Save title", fields={"title": "Less > most"})
    assert "Title saved." in top(page)
    assert only_post(world).title == "Less > most"
    assert "Current title: Less > most" in page.split("\n")


def assert_line_is_prefilled(world, body, nth, line):
    edit = edit_screen(world, "Hello World", body)

    page = world.follow(edit, "Edit", nth=nth)

    assert field_list(page) == [("text", 60, 3, line)]
    assert LINE_RETYPE not in page
    assert literal_blocks(page) == []
    assert f"Line {nth} of Hello World" in page
    return page


def test_plain_line_is_prefilled(world):
    assert_line_is_prefilled(world, "first\nplain words here\nlast", 2, "plain words here")


def test_line_with_backtick_is_prefilled(world):
    assert_line_is_prefilled(world, "first\nsome `!bold`! words", 2, "some `!bold`! words")


def test_line_with_pipe_is_prefilled(world):
    assert_line_is_prefilled(world, "a | b | c\nlast", 1, "a | b | c")


def test_blank_line_is_prefilled_empty(world):
    assert_line_is_prefilled(world, "first\n\nlast", 2, "")


def test_line_with_gt_is_not_prefilled(world):
    edit = edit_screen(world, "Hello World", "first\n>A heading\nlast")

    page = world.follow(edit, "Edit", nth=2)

    assert literal_blocks(page) == [[">A heading"]]
    assert LINE_RETYPE in page.split("\n")
    assert field_list(page) == [("text", 60, 3, "")]
    page = world.follow(page, "Save", fields={"text": ">A new heading"})
    assert "Line 2 saved." in top(page)
    assert only_post(world).body == "first\n>A new heading\nlast"


# The box has a spare row beyond what the line needs at 36 characters a row,
# which is about what a phone shows, and stays between 3 and 12 rows.
BOX_ROWS = [(1, 3), (72, 3), (73, 4), (360, 11), (361, 12), (396, 12), (397, 12), (5000, 12)]


@pytest.mark.parametrize(("length", "rows"), BOX_ROWS)
def test_line_box_grows_with_the_line(world, length, rows):
    line = "x" * length
    edit = edit_screen(world, "Hello World", f"first\n{line}")

    page = world.follow(edit, "Edit", nth=2)

    assert field_list(page) == [("text", 60, rows, line)]


def test_retype_box_grows_with_the_line_being_retyped(world):
    edit = edit_screen(world, "Hello World", "first\n>" + "x" * 72)

    page = world.follow(edit, "Edit", nth=2)

    assert field_list(page) == [("text", 60, 4, "")]


@pytest.mark.parametrize(
    ("label", "nth"),
    [("Edit", 1), ("Edit", 2), ("Insert at top", 1), ("Insert after", 1)],
    ids=["prefilled", "retype", "insert-at-top", "insert-after"],
)
def test_line_box_explains_wrapping_and_return_above_the_box(world, label, nth):
    edit = edit_screen(world, "Hello World", "plain words\n>A heading")

    lines = world.follow(edit, label, nth=nth).split("\n")

    box = next(i for i, line in enumerate(lines) if line.startswith("`<"))
    assert lines[box - len(LINE_NOTE) : box] == LINE_NOTE


def test_prefilled_line_saved_unchanged_is_byte_identical(world, nomadnet_parser):
    line = "Some `!bold`! | `[a link`:/page/x.mu`k=v|j=2] \\ `*it`*\tand `Ff00red`f end "
    body = f"first\n{line}\nlast"
    edit = edit_screen(world, "Hello World", body)
    page = world.follow(edit, "Edit", nth=2)
    assert field_list(page) == [("text", 60, 4, line)]
    # The real NomadNet parser pre-fills the same value.
    assert nomadnet_parser(page, {})[1] == [("text", line)]

    page = world.follow(page, "Save")

    assert "Line 2 saved." in top(page)
    assert only_post(world).body == body


DECOMPOSED_CAFE = "café au lait"  # e followed by U+0301 COMBINING ACUTE ACCENT


def test_prefilled_line_with_decomposed_accent_keeps_it(world):
    """The author types a decomposed accent. The core stores it composed
    (NFC), so NomadNet's strip_modifiers, which drops combining marks from
    the page, has no mark to drop when the line is pre-filled."""
    strip_modifiers = import_nomadnet().strip_modifiers
    body = f"first\n{DECOMPOSED_CAFE}"
    edit = edit_screen(world, "Hello World", body)
    page = strip_modifiers(world.follow(edit, "Edit", nth=2)) + "\n"

    world.follow(page, "Save")

    assert only_post(world).body == "first\ncafé au lait"


def test_prefilled_title_with_decomposed_accent_keeps_it(world):
    strip_modifiers = import_nomadnet().strip_modifiers
    edit = strip_modifiers(edit_screen(world, DECOMPOSED_CAFE, "body")) + "\n"

    world.follow(edit, "Save title")

    assert only_post(world).title == "café au lait"


# Characters that strip_modifiers drops and NFC cannot save, because they
# have no composed form or are not marks at all. Each is lost when a line
# or title holding it is pre-filled and saved unchanged.
STRIPPED = {
    "mark-with-no-composed-form": "q̃",  # q + COMBINING TILDE
    "soft-hyphen": "hy­phen",  # U+00AD, a format character (Cf)
    "zero-width-joiner": "\U0001F469‍\U0001F4BB",  # woman + ZWJ + laptop
    "variation-selector": "❤️",  # heart + VARIATION SELECTOR-16
    "emoji-modifier": "\U0001F44D\U0001F3FD",  # thumbs up + skin tone
}


@pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason="known issue: NomadNet's strip_modifiers drops these characters from the "
    "whole page before parsing, so a pre-filled line loses them; NFC cannot help "
    "(docs/known-gaps.md 2.1)",
)
@pytest.mark.parametrize("text", STRIPPED.values(), ids=STRIPPED.keys())
def test_prefilled_line_loses_characters_nomadnet_strips_known_issue(world, text):
    strip_modifiers = import_nomadnet().strip_modifiers
    body = f"first\nsay {text} here"
    edit = edit_screen(world, "Hello World", body)
    page = strip_modifiers(world.follow(edit, "Edit", nth=2)) + "\n"

    world.follow(page, "Save")

    assert only_post(world).body == body


@pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason="known issue: as for lines, a pre-filled title loses what strip_modifiers "
    "drops (docs/known-gaps.md 2.1)",
)
@pytest.mark.parametrize("text", STRIPPED.values(), ids=STRIPPED.keys())
def test_prefilled_title_loses_characters_nomadnet_strips_known_issue(world, text):
    strip_modifiers = import_nomadnet().strip_modifiers
    title = f"Say {text} here"
    edit = strip_modifiers(edit_screen(world, title, "body")) + "\n"

    world.follow(edit, "Save title")

    assert only_post(world).title == title


def test_edit_first_line(world):
    edit = edit_screen(world, body="one\ntwo\nthree")

    page = save_line(world, edit, "Edit", "uno", nth=1)

    assert "Line 1 saved." in top(page)
    assert only_post(world).body == "uno\ntwo\nthree"
    assert numbered_lines(page) == [(1, "uno"), (2, "two"), (3, "three")]


def test_edit_last_line(world):
    edit = edit_screen(world, body="one\ntwo\nthree")

    page = save_line(world, edit, "Edit", "tres", nth=3)

    assert "Line 3 saved." in top(page)
    assert only_post(world).body == "one\ntwo\ntres"


def test_edit_only_line(world):
    edit = edit_screen(world, body="only")

    page = save_line(world, edit, "Edit", "solo", nth=1)

    assert "Line 1 saved." in top(page)
    assert only_post(world).body == "solo"
    assert numbered_lines(page) == [(1, "solo")]


def test_edit_with_multiline_text_splices_lines(world):
    edit = edit_screen(world, body="one\ntwo\nthree")

    page = save_line(world, edit, "Edit", "dos\ndos y medio", nth=2)

    assert only_post(world).body == "one\ndos\ndos y medio\nthree"
    assert numbered_lines(page) == [(1, "one"), (2, "dos"), (3, "dos y medio"), (4, "three")]


def test_blank_save_keeps_line_as_blank(world):
    edit = edit_screen(world, body="one\ntwo\nthree")

    page = save_line(world, edit, "Edit", "", nth=2)

    assert "Line 2 saved." in top(page)
    assert only_post(world).body == "one\n\nthree"
    assert numbered_lines(page) == [(1, "one"), (2, ""), (3, "three")]


def test_insert_at_top(world):
    edit = edit_screen(world, body="one\ntwo\nthree")
    line_screen = world.follow(edit, "Insert at top")
    assert field_list(line_screen) == [("text", 60, 6, "")]

    page = world.follow(line_screen, "Save", fields={"text": "zero"})

    assert "Inserted at the top." in top(page)
    assert only_post(world).body == "zero\none\ntwo\nthree"


def test_insert_after_last(world):
    edit = edit_screen(world, body="one\ntwo\nthree")

    page = save_line(world, edit, "Insert after", "four", nth=3)

    assert "Inserted after line 3." in top(page)
    assert only_post(world).body == "one\ntwo\nthree\nfour"


def test_line_screen_in_insert_mode_has_an_empty_field(world):
    edit = edit_screen(world, body="one\ntwo\nthree")
    line_screen = world.follow(edit, "Insert after", nth=2)

    assert field_list(line_screen) == [("text", 60, 6, "")]
    assert LINE_RETYPE not in line_screen
    page = world.follow(line_screen, "Save", fields={"text": "a\nb"})
    assert "Inserted after line 2." in top(page)
    assert only_post(world).body == "one\ntwo\na\nb\nthree"


def test_insert_into_empty_body(world):
    edit = edit_screen(world, body="")
    assert numbered_lines(edit) == []
    assert "The body is empty." in edit.split("\n")
    assert not {"Edit", "Delete", "Insert after"} & set(labels(world, edit))

    page = save_line(world, edit, "Insert at top", "first")

    assert only_post(world).body == "first"
    assert numbered_lines(page) == [(1, "first")]


def test_blank_insert_adds_one_blank_line(world):
    edit = edit_screen(world, body="one\ntwo")

    page = save_line(world, edit, "Insert after", "", nth=1)

    assert only_post(world).body == "one\n\ntwo"
    assert numbered_lines(page) == [(1, "one"), (2, ""), (3, "two")]


def test_delete_first_line(world):
    edit = edit_screen(world, body="one\ntwo\nthree")

    page = world.follow(edit, "Delete", nth=1)

    assert "Line 1 deleted." in top(page)
    assert only_post(world).body == "two\nthree"
    assert numbered_lines(page) == [(1, "two"), (2, "three")]


def test_delete_last_line(world):
    edit = edit_screen(world, body="one\ntwo\nthree")

    page = world.follow(edit, "Delete", nth=3)

    assert "Line 3 deleted." in top(page)
    assert only_post(world).body == "one\ntwo"


def test_delete_only_line(world):
    edit = edit_screen(world, body="only")

    page = world.follow(edit, "Delete", nth=1)

    assert only_post(world).body == ""
    assert "The body is empty." in page.split("\n")


def test_append_adds_lines_at_end(world):
    edit = edit_screen(world, body="one\ntwo")

    page = world.follow(edit, "Append", fields={"text": "three\nfour"})

    assert "Appended." in top(page)
    assert only_post(world).body == "one\ntwo\nthree\nfour"
    assert numbered_lines(page)[-1] == (4, "four")


def test_replace_swaps_whole_body(world):
    edit = edit_screen(world, body="one\ntwo")

    page = world.follow(edit, "Replace whole body", fields={"body": "new\nbody\nhere"})

    assert "Body replaced." in top(page)
    assert only_post(world).body == "new\nbody\nhere"
    assert numbered_lines(page) == [(1, "new"), (2, "body"), (3, "here")]


# Each operation from the edit screen of a post titled "Hello World" with body
# "first line\nsecond line": (do it, title after, body after, message).
EDIT_OPERATIONS = {
    "title": (
        lambda w, e: w.follow(e, "Save title", fields={"title": "Changed Title"}),
        "Changed Title", "first line\nsecond line", "Title saved.",
    ),
    "replace": (
        lambda w, e: w.follow(e, "Replace whole body", fields={"body": "replaced body"}),
        "Hello World", "replaced body", "Body replaced.",
    ),
    "append": (
        lambda w, e: w.follow(e, "Append", fields={"text": "appended line"}),
        "Hello World", "first line\nsecond line\nappended line", "Appended.",
    ),
    "edit": (
        lambda w, e: save_line(w, e, "Edit", "edited line", nth=1),
        "Hello World", "edited line\nsecond line", "Line 1 saved.",
    ),
    "insert": (
        lambda w, e: save_line(w, e, "Insert at top", "inserted line"),
        "Hello World", "inserted line\nfirst line\nsecond line", "Inserted at the top.",
    ),
    "delete": (
        lambda w, e: w.follow(e, "Delete", nth=1),
        "Hello World", "second line", "Line 1 deleted.",
    ),
}


@pytest.mark.parametrize("op", EDIT_OPERATIONS)
def test_line_edit_on_published_post_updates_public_file(world, op):
    do, title, body, message = EDIT_OPERATIONS[op]
    view = publish(world, "Hello World", "first line\nsecond line")
    edit = world.follow(view, "Edit")
    before = post_file(world)

    page = do(world, edit)

    assert message in top(page)
    assert "Save title" in labels(world, page)  # the edit screen
    post = only_post(world)
    assert (post.status, post.title, post.body) == ("published", title, body)
    # The public page now shows the stored post, and it changed.
    assert post_file(world) == render.render_public_post(post, 300, "blog")
    assert post_file(world) != before
    assert set(world.files()) == {"blog/hello-world.mu", "blog/index.mu"}


@pytest.mark.parametrize("op", EDIT_OPERATIONS)
def test_line_edit_on_draft_writes_no_public_file(world, op):
    do, title, body, message = EDIT_OPERATIONS[op]
    edit = edit_screen(world, "Hello World", "first line\nsecond line")
    assert world.files() == {}

    page = do(world, edit)

    assert message in top(page)
    post = only_post(world)
    assert (post.status, post.title, post.body) == ("draft", title, body)
    assert world.files() == {}


def test_clearing_title_of_published_post_shows_reason_on_edit_screen(world):
    edit = world.follow(publish(world, "Hello World", "words"), "Edit")
    before = state(world)

    page = world.follow(edit, "Save title", fields={"title": ""})

    assert "A published post must keep a title." in top(page)
    assert field_list(page)[0] == ("title", 40, 1, "Hello World")
    assert state(world) == before


# A link taken from an edit screen (or a line screen reached from it) before
# another author changed the post.
STALE_LINKS = {
    "title": lambda w, e: w.follow(e, "Save title", fields={"title": "Mine"}),
    "replace": lambda w, e: w.follow(e, "Replace whole body", fields={"body": "mine"}),
    "append": lambda w, e: w.follow(e, "Append", fields={"text": "mine"}),
    "delete": lambda w, e: w.follow(e, "Delete", nth=1),
    "edit-link": lambda w, e: w.follow(e, "Edit", nth=1),
    "insert-link": lambda w, e: w.follow(e, "Insert after", nth=1),
    "edit-save": lambda w, line_screen: w.follow(line_screen, "Save", fields={"text": "mine"}),
    "insert-save": lambda w, line_screen: w.follow(line_screen, "Save", fields={"text": "mine"}),
}


@pytest.mark.parametrize("op", STALE_LINKS)
def test_stale_link_for_each_edit_operation_changes_nothing(world, op):
    screen = edit_screen(world, "Hello World", "first line\nsecond line")
    if op == "edit-save":
        screen = world.follow(screen, "Edit", nth=1)
    elif op == "insert-save":
        screen = world.follow(screen, "Insert after", nth=1)
    post = only_post(world)
    world.blog.set_title(OTHER_AUTHOR, post.id, post.revision, "Changed Title")
    before = state(world)

    page = STALE_LINKS[op](world, screen)

    assert CHANGED in top(page)
    assert NOTHING_CHANGED in top(page)
    assert state(world) == before
    # The edit screen, showing the post as it is now.
    assert field_list(page)[0] == ("title", 40, 1, "Changed Title")
    assert numbered_lines(page) == [(1, "first line"), (2, "second line")]


def test_stale_line_link_after_other_edit_changes_nothing(world):
    edit = edit_screen(world, body="one\ntwo\nthree")
    world.follow(edit, "Delete", nth=1)  # another link on the same screen
    before = state(world)
    assert only_post(world).body == "two\nthree"

    page = world.follow(edit, "Edit", nth=2)  # line 2 is now "three"

    assert CHANGED in top(page)
    assert numbered_lines(page) == [(1, "two"), (2, "three")]
    assert state(world) == before


def test_typing_into_one_form_is_not_sent_by_another_forms_link(world):
    edit = edit_screen(world, "Hello World", "first line\nsecond line")
    typed = {"title": "Typed Title", "text": "typed text", "body": "typed body"}
    forms = {"Save title": "title", "Append": "text", "Replace whole body": "body"}

    for link in world.links(edit):
        _, data = request_for(edit, link, typed)
        sent = {k for k in data if k.startswith("field_")}
        expected = {f"field_{forms[link.label]}"} if link.label in forms else set()
        assert sent == expected, link.label

    # Through the screen: a title typed but not saved stays unsaved.
    path, data = request_for(edit, world.link(edit, "Append"), typed)
    world.pages.handle(path, data, AUTHOR)
    post = only_post(world)
    assert post.title == "Hello World"
    assert post.body == "first line\nsecond line\ntyped text"


def test_edit_screen_links_carry_current_revision(world):
    def revisions(page):
        return {
            request_for(page, link, {})[1].get("var_r")
            for link in world.links(page)
            if link.label not in ("View", "Dashboard")
        }

    edit = edit_screen(world)
    first = only_post(world).revision
    assert revisions(edit) == {str(first)}

    page = world.follow(edit, "Save title", fields={"title": "New"})

    assert only_post(world).revision != first
    assert revisions(page) == {str(only_post(world).revision)}
    page = world.follow(page, "Delete", nth=1)  # the new links are not stale
    assert "Line 1 deleted." in top(page)
    line_screen = world.follow(page, "Edit", nth=1)
    assert revisions(line_screen) == {str(only_post(world).revision)}


# --- links that are missing things or carry rubbish ------------------------------------


GARBAGE = {
    "index-unknown-action": (INDEX, {"a": "bogus"}, "unknown action"),
    "post-no-id": (POST, {}, "missing the post id"),
    "post-bad-id": (POST, {"id": "x"}, "bad post id"),
    "post-unknown-id": (POST, {"id": "999"}, "no post 999"),
    "post-unknown-action": (POST, {"id": "{id}", "a": "bogus"}, "unknown action"),
    "publish-no-revision": (POST, {"id": "{id}", "a": "publish"}, "missing the revision"),
    "publish-bad-revision": (POST, {"id": "{id}", "r": "-", "a": "publish"}, "bad revision"),
    "publish-deleted-post": (POST, {"id": "{gone}", "r": "1", "a": "publish"}, "no post"),
    "unpublish-no-id": (POST, {"r": "1", "a": "unpublish"}, "missing the post id"),
    "delete-no-id": (DELETE, {}, "missing the post id"),
    "confirm-no-revision": (DELETE, {"id": "{id}", "a": "confirm"}, "missing the revision"),
    "confirm-deleted-post": (DELETE, {"id": "{gone}", "r": "1", "a": "confirm"}, "no post"),
}


@pytest.mark.parametrize("case", GARBAGE, ids=list(GARBAGE))
def test_missing_or_garbage_variables_show_a_message_and_change_nothing(world, case):
    path, variables, message = GARBAGE[case]
    publish(world, "Hello World", "words")
    post = only_post(world)
    gone = world.blog.create_draft(AUTHOR, "Gone", "x")
    world.blog.delete(AUTHOR, gone.id, gone.revision)
    variables = {k: v.format(id=post.id, gone=gone.id) for k, v in variables.items()}
    before = state(world)

    page = world.get(path, c=0, **variables)

    assert page.startswith("#!c=0\n")
    assert message in top(page).lower()
    assert "Traceback" not in page
    # The dashboard, with its links, so the author can carry on.
    assert "New post" in [link.label for link in world.links(page)]
    assert state(world) == before


def _edit_request(world, path, variables, fields):
    """Send a hand-made request for the published post `{id}` (revision
    `{r}`) or a deleted post `{gone}`. `variables=None` sends no data."""
    publish(world, "Hello World", "first line\nsecond line")
    post = only_post(world)
    gone = world.blog.create_draft(AUTHOR, "Gone", "x")
    world.blog.delete(AUTHOR, gone.id, gone.revision)
    before = state(world)
    if variables is None:
        data = None
    else:
        data = {
            f"var_{k}": v.format(id=post.id, r=post.revision, gone=gone.id)
            for k, v in {**variables, "c": "0"}.items()
        }
        data.update({f"field_{k}": v for k, v in fields.items()})
    return world.pages.handle(path, data, AUTHOR), before


ID_R = {"id": "{id}", "r": "{r}"}

EDIT_GARBAGE = {
    "edit-no-data": (EDIT, None, {}, "missing the post id"),
    "line-no-data": (LINE, None, {}, "missing the post id"),
    "edit-no-id": (EDIT, {"r": "{r}", "a": "delline", "n": "1"}, {}, "missing the post id"),
    "edit-bad-id": (EDIT, {"id": "x"}, {}, "bad post id"),
    "edit-deleted-post": (EDIT, {"id": "{gone}"}, {}, "no post"),
    "edit-unknown-action": (EDIT, {**ID_R, "a": "bogus"}, {}, "unknown action"),
    "title-no-revision": (EDIT, {"id": "{id}", "a": "title"}, {"title": "X"}, "missing the revision"),
    "title-no-field": (EDIT, {**ID_R, "a": "title"}, {}, "title field"),
    "append-no-field": (EDIT, {**ID_R, "a": "append"}, {}, "text field"),
    "replace-no-field": (EDIT, {**ID_R, "a": "replace"}, {}, "body field"),
    "delline-no-n": (EDIT, {**ID_R, "a": "delline"}, {}, "missing the line number"),
    "delline-bad-n": (EDIT, {**ID_R, "a": "delline", "n": "-1"}, {}, "bad line number"),
    "delline-no-revision": (EDIT, {"id": "{id}", "a": "delline", "n": "1"}, {}, "missing the revision"),
    "delline-deleted-post": (EDIT, {"id": "{gone}", "r": "1", "a": "delline", "n": "1"}, {}, "no post"),
    "line-no-revision": (LINE, {"id": "{id}", "m": "edit", "n": "1"}, {}, "missing the revision"),
    "line-no-mode": (LINE, {**ID_R, "n": "1"}, {}, "missing the mode"),
    "line-unknown-mode": (LINE, {**ID_R, "m": "bogus", "n": "1"}, {}, "unknown mode"),
    "line-no-n": (LINE, {**ID_R, "m": "edit"}, {}, "missing the line number"),
    "line-bad-n": (LINE, {**ID_R, "m": "edit", "n": "-1"}, {}, "bad line number"),
    "line-deleted-post": (LINE, {"id": "{gone}", "r": "1", "m": "edit", "n": "1"}, {}, "no post"),
    "save-no-field": (LINE, {**ID_R, "m": "edit", "n": "1", "a": "save"}, {}, "text field"),
    "save-no-revision": (
        LINE, {"id": "{id}", "m": "edit", "n": "1", "a": "save"}, {"text": "x"}, "missing the revision",
    ),
    "save-unknown-action": (LINE, {**ID_R, "m": "edit", "n": "1", "a": "bogus"}, {"text": "x"}, "unknown action"),
    "save-deleted-post": (
        LINE, {"id": "{gone}", "r": "1", "m": "edit", "n": "1", "a": "save"}, {"text": "x"}, "no post",
    ),
    "save-insert-bad-n": (LINE, {**ID_R, "m": "insert", "n": "x", "a": "save"}, {"text": "x"}, "bad line number"),
}


@pytest.mark.parametrize("case", EDIT_GARBAGE, ids=list(EDIT_GARBAGE))
def test_garbage_variables_return_dashboard_with_message(world, case):
    path, variables, fields, message = EDIT_GARBAGE[case]

    page, before = _edit_request(world, path, variables, fields)

    assert page.startswith("#!c=0\n")
    assert message in top(page).lower()
    assert "Traceback" not in page
    page_labels = labels(world, page)
    assert "New post" in page_labels  # the dashboard
    assert "Save title" not in page_labels
    assert state(world) == before


OUT_OF_RANGE = {
    "line-edit-99": (LINE, {**ID_R, "m": "edit", "n": "99"}, {}, "There is no line 99."),
    "line-insert-99": (LINE, {**ID_R, "m": "insert", "n": "99"}, {}, "Cannot insert after line 99."),
    "save-edit-99": (LINE, {**ID_R, "m": "edit", "n": "99", "a": "save"}, {"text": "x"}, "There is no line 99."),
    "save-insert-99": (
        LINE, {**ID_R, "m": "insert", "n": "99", "a": "save"}, {"text": "x"}, "Cannot insert after line 99.",
    ),
    "delline-99": (EDIT, {**ID_R, "a": "delline", "n": "99"}, {}, "There is no line 99."),
}


@pytest.mark.parametrize("case", OUT_OF_RANGE, ids=list(OUT_OF_RANGE))
def test_line_number_out_of_range_answers_edit_screen_with_message(world, case):
    path, variables, fields, message = OUT_OF_RANGE[case]

    page, before = _edit_request(world, path, variables, fields)

    assert page.startswith("#!c=0\n")
    assert message in top(page)
    # The edit screen of the post, so the author can pick a real line.
    assert numbered_lines(page) == [(1, "first line"), (2, "second line")]
    assert state(world) == before


# --- rules for every page -----------------------------------------------------------


def every_screen(world):
    """One of each screen, reached by following links."""
    pages = []
    dashboard = world.get(INDEX, c=0)
    form = world.follow(dashboard, "New post")
    edit = world.follow(
        form, "Save draft", fields={"title": "One", "body": "x\nquote > here\n"}
    )
    view = world.follow(edit, "View")
    published = world.follow(view, "Publish")
    confirm = world.follow(published, "Delete")
    pages += [dashboard, form, edit, view, published, confirm]
    pages.append(world.follow(published, "Dashboard"))
    pages.append(world.follow(view, "Publish"))  # a stale link: an error screen
    edit = world.follow(published, "Edit")
    pages.append(edit)
    pages.append(world.follow(edit, "Edit", nth=1))  # a pre-filled line
    pages.append(world.follow(edit, "Edit", nth=2))  # a line with `>`
    pages.append(world.follow(edit, "Insert at top"))
    pages.append(world.follow(edit, "Delete", nth=1))
    pages.append(world.follow(edit, "Edit", nth=2))  # stale: the edit screen with a message
    pages.append(world.get(INDEX, None))
    pages.append(world.get(INDEX, STRANGER))
    return pages


def test_every_page_starts_with_cache_zero(world):
    for page in every_screen(world):
        assert page.startswith("#!c=0\n"), page[:40]


def test_every_link_has_counter_and_counters_differ(world):
    counters = []
    for page in every_screen(world):
        for link in world.links(page):
            path, data = request_for(page, link, {})
            assert data is not None and "var_c" in data, (link.label, link.target)
            counters.append(data["var_c"])
    assert len(counters) > 10
    assert all(c.isdigit() for c in counters)
    assert len(set(counters)) == len(counters)


def test_viewing_screens_changes_nothing(world):
    view = publish(world, "Hello World", "words\nmore words")
    draft_view = create(world, "A Draft", "draft words\nmore draft words")
    before = state(world)

    world.get(INDEX, c=0)
    world.follow(world.get(INDEX, c=0), "New post")
    world.get(POST, id=only_draft_id(world), c=0)
    world.follow(view, "Delete")
    world.follow(draft_view, "Delete")
    for post_view in (view, draft_view):
        edit = world.follow(post_view, "Edit")
        world.follow(edit, "Edit", nth=1)
        world.follow(edit, "Insert at top")
        world.follow(edit, "Insert after", nth=1)
        world.follow(edit, "View")

    assert state(world) == before


def only_draft_id(world):
    (draft,) = world.store.list_posts("draft")
    return draft.id


# --- render helpers the screens use ----------------------------------------------------


def test_literal_block_shows_marker_line_and_hides_links():
    text = "plain\n`=\n`[Hidden`:/page/x.mu`a=1]\n#not a comment"

    block = render.literal_block(text)

    assert block == "`=\nplain\n\\`=\n`[Hidden`:/page/x.mu`a=1]\n#not a comment\n`="
    page = "#!c=0\n" + block + "\n`[After`:/page/y.mu`c=1]\n"
    assert [link.label for link in MicronLinks.parse(page).links] == ["After"]


def test_link_with_variables_and_star_round_trips_through_follow():
    page = "\n".join([
        "#!c=0",
        "`<40|title`Pre-filled>",
        "`<40x4|body`>",
        render.link("Save", ":/page/edit.mu", {"id": "3", "r": "7", "a": "title", "c": "12"}, "*"),
        render.link("Only title", ":/page/edit.mu", {"id": "3"}, "title"),
    ])
    links = MicronLinks.parse(page).links

    path, data = request_for(page, links[0], {"body": "typed\nlines"})
    assert path == "/page/edit.mu"
    assert data == {
        "var_id": "3", "var_r": "7", "var_a": "title", "var_c": "12",
        "field_title": "Pre-filled", "field_body": "typed\nlines",
    }
    path, data = request_for(page, links[1], {"body": "ignored"})
    assert data == {"var_id": "3", "field_title": "Pre-filled"}


def test_link_without_variables_or_fields_sends_no_data():
    page = "#!c=0\n" + render.link("Plain", ":/page/index.mu") + "\n"

    (link,) = MicronLinks.parse(page).links

    assert request_for(page, link, {}) == ("/page/index.mu", None)


# --- the harness against the real NomadNet --------------------------------------------


def import_nomadnet():
    """NomadNet's modules. Its own imports touch `urwid.raw_display`, which
    newer urwid marks deprecated; that warning is NomadNet's, so it is
    hidden here and only here."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        import nomadnet
        import urwid
        from nomadnet.ui import TextUI
        from nomadnet.ui.textui import MicronParser
        from nomadnet.ui.textui.Browser import Browser
        from nomadnet.util import strip_modifiers
    return types.SimpleNamespace(
        nomadnet=nomadnet, urwid=urwid, TextUI=TextUI, MicronParser=MicronParser,
        Browser=Browser, strip_modifiers=strip_modifiers,
    )


@pytest.fixture
def nomadnet_parser(monkeypatch):
    """The installed NomadNet's micron parser and Browser.handle_link, with
    only the app singleton stubbed (as in Task 1's probe). NomadNet is in the
    `dev` extra; a missing install is an error, not a skip."""
    nn = import_nomadnet()
    nomadnet, urwid, TextUI = nn.nomadnet, nn.urwid, nn.TextUI
    MicronParser, Browser = nn.MicronParser, nn.Browser

    app = types.SimpleNamespace(
        config={"textui": {"theme": TextUI.THEME_DARK}},
        ui=types.SimpleNamespace(
            screen=urwid.raw_display.Screen(), colormode=256, glyphs={}
        ),
    )
    monkeypatch.setattr(
        nomadnet.NomadNetworkApp, "get_shared_instance", staticmethod(lambda: app)
    )

    def walk(widget, out):
        if isinstance(widget, (list, tuple)):
            for w in widget:
                walk(w, out)
        elif hasattr(widget, "contents"):
            walk(widget.contents, out)
        elif hasattr(widget, "original_widget"):
            walk(widget.original_widget, out)
        else:
            out.append(widget)
        return out

    class FakeBrowser:
        status = Browser.DISCONECTED

        def __init__(self, page):
            self.frame = types.SimpleNamespace(contents={}, options=lambda: None)
            self.attr_maps = MicronParser.markup_to_attrmaps(page, url_delegate=self)
            self.retrieved = None

        def retrieve_url(self, url, request_data=None):
            self.retrieved = (url, request_data)

    def parse(page, typed):
        """[(label, target, link_fields, request data)] and the fields as
        (name, pre-filled text)."""
        browser = FakeBrowser(page)
        widgets = walk(browser.attr_maps, [])
        fields = [w for w in widgets if isinstance(w, MicronParser.MicronField)]
        prefilled = [(f.field_name, f.edit_text) for f in fields]
        for f in fields:
            if f.field_name in typed:
                f.set_edit_text(typed[f.field_name])
        links = []
        for w in widgets:
            if isinstance(w, urwid.Text):
                text, runs = w.get_text()
                pos = 0
                for attr, length in runs:
                    if isinstance(attr, MicronParser.LinkSpec):
                        Browser.handle_link(browser, attr.link_target, attr.link_fields)
                        url, data = browser.retrieved
                        links.append(
                            (text[pos : pos + length], attr.link_target, attr.link_fields, data)
                        )
                    pos += length
        return links, prefilled

    return parse


def test_follow_parses_pages_as_nomadnet_does(world, nomadnet_parser):
    tricky = "`=\n`[In literal`:/page/x.mu`a=1]\n\\`=\nstill literal\n`=\n`!open bold"
    tricky_post = world.blog.create_draft(AUTHOR, "Tricky", tricky)
    pages = every_screen(world)
    pages.append(world.get(POST, id=tricky_post.id, c=0))
    pages.append("\n".join([
        "#!c=0",
        "`<40|title`Pre-filled>",
        "`<40x4|body`>",
        "\\`[Escaped`:/page/no.mu]",
        ">Heading `[In heading`:/page/h.mu`h=1]",
        "<`[After depth reset`:/page/d.mu`d=1]",
        "- `[In divider`:/page/v.mu]",
        "# `[In comment`:/page/m.mu]",
        "text `Ff00`[Coloured`:/page/f.mu`*|f=1] and `[Bad`:/page/b.mu`a=b=c|ok=1]",
        render.link("Save", ":/page/edit.mu", {"id": "3", "c": "1"}, "*"),
        render.literal_block("`=\n`[Hidden`:/page/h.mu]"),
        "`[Last`:/page/l.mu`title|z=9]",
    ]))
    typed = {"title": "Typed", "body": "two\nlines"}
    checked_links = 0

    for page in pages:
        real_links, real_fields = nomadnet_parser(page, typed)
        mine = MicronLinks.parse(page)

        assert [(f.name, f.value) for f in mine.fields] == real_fields
        assert [
            (link.label, link.target, link.link_fields, request_for(page, link, typed)[1])
            for link in mine.links
        ] == real_links
        checked_links += len(real_links)

    assert checked_links > 20
