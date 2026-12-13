"""Scenario tests for the author screens: the real Store, Blog, Publisher and
AuthorPages together (see the `world` fixture in conftest.py for what is
faked and what is not modelled). Tests navigate with `world.follow`, so the
links the screens render are the links being tested. The scenario matrix is
docs/scenario-matrix.md."""

import re
import types

import pytest

from conftest import AUTHOR, BLOG_TITLE, LISTING_DELAY, STRANGER, MicronLinks, request_for
from rns_blog import render
from rns_blog.pages import PATHS

INDEX = "/page/index.mu"
NEW = "/page/new.mu"
POST = "/page/post.mu"
DELETE = "/page/delete.mu"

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


def create(world, title="Hello World", body="first line\nsecond line"):
    """Create a draft through the new-post screen; return the response."""
    form = world.get(NEW, c=0)
    return world.follow(form, "Save draft", fields={"title": title, "body": body})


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


# --- rules for every page -----------------------------------------------------------


def every_screen(world):
    """One of each screen, reached by following links."""
    pages = []
    dashboard = world.get(INDEX, c=0)
    form = world.follow(dashboard, "New post")
    view = world.follow(form, "Save draft", fields={"title": "One", "body": "x"})
    published = world.follow(view, "Publish")
    confirm = world.follow(published, "Delete")
    pages += [dashboard, form, view, published, confirm]
    pages.append(world.follow(published, "Dashboard"))
    pages.append(world.follow(view, "Publish"))  # a stale link: an error screen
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
    view = publish(world, "Hello World", "words")
    draft_view = create(world, "A Draft", "draft words")
    before = state(world)

    world.get(INDEX, c=0)
    world.follow(world.get(INDEX, c=0), "New post")
    world.get(POST, id=only_draft_id(world), c=0)
    world.follow(view, "Delete")
    world.follow(draft_view, "Delete")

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


@pytest.fixture
def nomadnet_parser(monkeypatch):
    """The installed NomadNet's micron parser and Browser.handle_link, with
    only the app singleton stubbed (as in Task 1's probe)."""
    urwid = pytest.importorskip("urwid")
    nomadnet = pytest.importorskip("nomadnet")
    from nomadnet.ui import TextUI
    from nomadnet.ui.textui import MicronParser
    from nomadnet.ui.textui.Browser import Browser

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
