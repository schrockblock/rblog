"""The author screens: request handlers that read the request data, call the
core and render micron. No rules of their own; every rule is in `core.Blog`.

Link variables: `id` post id, `r` revision, `a` action, `n` line number,
`m` mode, `c` a counter that differs on every link rendered, so that no
client serves an author link from its cache. Fields: `title`, `body`, `text`.
"""

from __future__ import annotations

import itertools
import math
import re

from . import render
from .core import Blog, split_lines
from .errors import BlogError, Invalid, NotAuthorised, NotFound, StaleRevision
from .render import format_date, heading, link, text
from .store import Post

PATHS = [
    "/page/index.mu",
    "/page/new.mu",
    "/page/post.mu",
    "/page/edit.mu",
    "/page/line.mu",
    "/page/delete.mu",
]

INDEX, NEW, POST, EDIT, LINE, DELETE = (":" + path for path in PATHS)

CACHE_HEADER = "#!c=0"
UNTITLED = "(untitled)"
TITLE_WIDTH = 40
BODY_SIZE = "40x12"
APPEND_SIZE = "40x6"
LINE_WIDTH = 60
LINE_ROWS_MIN, LINE_ROWS_MAX = 3, 12
CHARS_PER_ROW = 36  # about what a phone shows of a 60-wide box
INSERT_SIZE = "60x6"
BLANK_LINE = "(blank)"
EMPTY_BODY = "The body is empty."
LINE_RETYPE = "This line contains > and cannot be pre-filled. Retype it below."
LINE_NOTE = [
    "Long text wraps in this box but is still one line of the post.",
    "Pressing Return starts a new line, and you then edit each line on its own.",
    "This is because a NomadNet page cannot fill in a box with several lines.",
]
TITLE_RETYPE = "This title contains > and cannot be pre-filled. Retype it below."
EDIT_ACTIONS = ("title", "append", "replace", "delline")
LINE_MODES = ("edit", "insert")
EDITING_PATHS = ("/page/edit.mu", "/page/line.mu")

NOT_RECOGNISED = [
    "This blog is managed here. You are not recognised as one of its authors.",
    "",
    "To be recognised, NomadNet must identify you when it connects to this address:",
    "1. While connected here, press Ctrl+S to save this address as a node.",
    "2. Open Network, then Saved Nodes, select this node and choose Info.",
    '3. Tick "Identify when connecting" and choose Save.',
    "4. Disconnect, then reconnect to this address.",
    "",
    "To become an author, ask the blog's owner to add your identity hash to the "
    "authors list in config.toml. This page shows the hash once your client "
    "identifies itself.",
]

STALE_ADDITION = "Nothing was changed; this is how the post is now."


class _BadLink(Invalid):
    """A link variable is missing or unusable. Answered with the dashboard."""


def _int(variables: dict[str, str], key: str, what: str) -> int:
    value = variables.get(key)
    if value is None:
        raise _BadLink(f"this link is missing the {what}")
    if not re.fullmatch(r"[0-9]{1,18}", value):
        raise _BadLink(f"this link has a bad {what}")
    return int(value)


def _field(fields: dict[str, str], name: str) -> str:
    value = fields.get(name)
    if value is None:
        raise _BadLink(f"this link does not send the {name} field")
    return value


def _sentence(message: str) -> str:
    message = message.strip()
    if not message:
        return "Something went wrong."
    message = message[0].upper() + message[1:]
    return message if message[-1] in ".!?" else message + "."


def _published(listed_in: float) -> str:
    """What to say after publishing a post that is listed in that many seconds."""
    if listed_in <= 0:
        return "Published."
    return (
        f"Published. It joins the blog's home page in about {math.ceil(listed_in)} "
        "seconds. If it is missing after that, reload the page."
    )


def _line_rows(line: str) -> int:
    """Rows for the box that edits `line`: what it needs on a phone and one
    to spare. A client scrolls or grows the box when that is not enough."""
    needed = -(-len(line) // CHARS_PER_ROW) + 1
    return max(LINE_ROWS_MIN, min(needed, LINE_ROWS_MAX))


def _insert_point(after_line: int) -> str:
    return "at the top" if after_line == 0 else f"after line {after_line}"


def _strings(data: object, prefix: str) -> dict[str, str]:
    if not isinstance(data, dict):
        return {}
    return {
        key[len(prefix):]: value if isinstance(value, str) else str(value)
        for key, value in data.items()
        if isinstance(key, str) and key.startswith(prefix)
    }


class AuthorPages:
    def __init__(self, blog: Blog, title: str):
        self._blog = blog
        self._title = title
        self._counter = itertools.count(1)

    # --- entry point -------------------------------------------------------

    def handle(self, path: str, data: dict | None, who: str | None) -> str:
        if not self._blog.is_author(who):
            return self._not_recognised(who)
        variables = _strings(data, "var_")
        fields = _strings(data, "field_")
        try:
            return self._route(path, variables, fields, who)
        except BlogError as exc:
            return self._recover(exc, path, variables, who)

    def _route(self, path: str, v: dict, f: dict, who: str) -> str:
        action = v.get("a")
        if path == "/page/index.mu":
            if action is not None:
                raise _BadLink("this link has an unknown action")
            return self._dashboard(who)
        if path == "/page/new.mu":
            if action is None:
                return self._new_form()
            if action == "create":
                post = self._blog.create_draft(who, f.get("title", ""), f.get("body", ""))
                return self._after_create(post)
            raise _BadLink("this link has an unknown action")
        if path == "/page/post.mu":
            post_id = _int(v, "id", "post id")
            if action is None:
                return self._post_view(self._blog.get(who, post_id))
            if action not in ("publish", "unpublish"):
                raise _BadLink("this link has an unknown action")
            revision = _int(v, "r", "revision")
            if action == "publish":
                post = self._blog.publish(who, post_id, revision)
                return self._post_view(post, _published(self._blog.listed_in(post)))
            post = self._blog.unpublish(who, post_id, revision)
            return self._post_view(post, "Unpublished. Its public page has been removed.")
        if path == "/page/delete.mu":
            post_id = _int(v, "id", "post id")
            if action is None:
                return self._confirm_delete(self._blog.get(who, post_id), v)
            if action != "confirm":
                raise _BadLink("this link has an unknown action")
            revision = _int(v, "r", "revision")
            self._blog.delete(who, post_id, revision)
            return self._dashboard(who, "Deleted.")
        if path == "/page/edit.mu":
            return self._route_edit(v, f, who)
        if path == "/page/line.mu":
            return self._route_line(v, f, who)
        raise _BadLink("there is no such page")

    def _route_edit(self, v: dict, f: dict, who: str) -> str:
        action = v.get("a")
        post_id = _int(v, "id", "post id")
        if action is None:
            return self._edit_screen(self._blog.get(who, post_id))
        if action not in EDIT_ACTIONS:
            raise _BadLink("this link has an unknown action")
        revision = _int(v, "r", "revision")
        if action == "title":
            post = self._blog.set_title(who, post_id, revision, _field(f, "title"))
            return self._edit_screen(post, "Title saved.")
        if action == "append":
            post = self._blog.append_body(who, post_id, revision, _field(f, "text"))
            return self._edit_screen(post, "Appended.")
        if action == "replace":
            post = self._blog.replace_body(who, post_id, revision, _field(f, "body"))
            return self._edit_screen(post, "Body replaced.")
        line_no = _int(v, "n", "line number")
        post = self._blog.delete_line(who, post_id, revision, line_no)
        return self._edit_screen(post, f"Line {line_no} deleted.")

    def _route_line(self, v: dict, f: dict, who: str) -> str:
        action = v.get("a")
        post_id = _int(v, "id", "post id")
        mode = v.get("m")
        if mode is None:
            raise _BadLink("this link is missing the mode")
        if mode not in LINE_MODES:
            raise _BadLink("this link has an unknown mode")
        if action not in (None, "save"):
            raise _BadLink("this link has an unknown action")
        revision = _int(v, "r", "revision")
        line_no = _int(v, "n", "line number")
        if action is None:
            if mode == "edit":
                post, line = self._blog.get_line(who, post_id, revision, line_no)
                return self._line_edit_screen(post, line_no, line)
            post = self._blog.check_insert_point(who, post_id, revision, line_no)
            return self._line_insert_screen(post, line_no)
        text_value = _field(f, "text")
        if mode == "edit":
            post = self._blog.edit_line(who, post_id, revision, line_no, text_value)
            return self._edit_screen(post, f"Line {line_no} saved.")
        post = self._blog.insert_line(who, post_id, revision, line_no, text_value)
        return self._edit_screen(post, f"Inserted {_insert_point(line_no)}.")

    def _recover(self, exc: BlogError, path: str, v: dict, who: str) -> str:
        """The screen to show after an error: the post as it is now if the
        error was about a post that exists (its edit screen while editing,
        otherwise its post view), otherwise the dashboard."""
        message = _sentence(str(exc))
        if isinstance(exc, NotAuthorised):
            return self._not_recognised(who)
        if isinstance(exc, StaleRevision):
            message = f"{message} {STALE_ADDITION}"
        if not isinstance(exc, (_BadLink, NotFound)):
            try:
                post = self._blog.get(who, _int(v, "id", "post id"))
            except BlogError:
                pass
            else:
                if path in EDITING_PATHS:
                    return self._edit_screen(post, message)
                return self._post_view(post, message)
        try:
            return self._dashboard(who, message)
        except BlogError:
            return self._page([text(message)], message=None)

    # --- pieces --------------------------------------------------------------

    def _link(self, label: str, target: str, fields: str | None = None, **variables) -> str:
        variables = {key: str(value) for key, value in variables.items()}
        variables["c"] = str(next(self._counter))
        return link(label, target, variables, fields)

    def _page(self, lines: list[str], message: str | None = None) -> str:
        top = [CACHE_HEADER]
        if message:
            top.append(f"`!{text(message)}{render.RESET}")
        top.append(heading(self._title))
        return "\n".join(top + lines) + "\n"

    @staticmethod
    def _label(post: Post) -> str:
        return text(post.title) if post.title else UNTITLED

    def _actions(self, post: Post, *, view: bool) -> str:
        links = []
        if view:
            links.append(self._link("View", POST, id=post.id))
        links.append(self._link("Edit", EDIT, id=post.id))
        if post.status == "published":
            links.append(self._link("Unpublish", POST, id=post.id, r=post.revision, a="unpublish"))
        else:
            links.append(self._link("Publish", POST, id=post.id, r=post.revision, a="publish"))
        links.append(self._link("Delete", DELETE, id=post.id, r=post.revision))
        return "  ".join(links)

    # --- screens -------------------------------------------------------------

    def _not_recognised(self, who: str | None) -> str:
        if who is None:
            presented = ["No identity was presented."]
        else:
            presented = ["You presented the identity hash", f"`!{text(str(who))}{render.RESET}"]
        lines = [NOT_RECOGNISED[0], "", *presented, *NOT_RECOGNISED[1:]]
        return self._page(lines)

    def _dashboard(self, who: str, message: str | None = None) -> str:
        drafts = self._blog.list_posts(who, "draft")
        published = self._blog.list_posts(who, "published")
        lines = [self._link("New post", NEW), ""]
        lines.append(">>Drafts")
        for post in drafts:
            lines.append(f"{format_date(post.updated_at)} {self._label(post)}")
            lines.append("  " + self._actions(post, view=True))
        if not drafts:
            lines.append("No drafts.")
        lines += [render.DEPTH_RESET, ">>Published"]
        for post in published:
            lines.append(f"{format_date(post.first_published_at)} {self._label(post)}")
            lines.append("  " + self._actions(post, view=True))
        if not published:
            lines.append("Nothing published yet.")
        lines.append(render.DEPTH_RESET)
        return self._page(lines, message)

    def _new_form(self) -> str:
        lines = [
            ">>New post",
            "Title",
            f"`<{TITLE_WIDTH}|title`>",
            "Body (micron)",
            f"`<{BODY_SIZE}|body`>",
            "",
            self._link("Save draft", NEW, "title|body", a="create")
            + "  "
            + self._link("Dashboard", INDEX),
        ]
        return self._page(lines)

    def _after_create(self, post: Post) -> str:
        return self._edit_screen(post, "Draft saved.")

    def _edit_screen(self, post: Post, message: str | None = None) -> str:
        """The title in a field, then the body line by line. Body lines are
        shown only inside literal blocks: a raw line could hold a field or a
        link. Each form's link sends only its own field, never `*`."""
        ids = {"id": post.id, "r": post.revision}
        lines = [f">>Edit {self._label(post)}", "Title"]
        if render.prefillable(post.title):
            lines.append(f"`<{TITLE_WIDTH}|title`{post.title}>")
        else:
            lines += [f"Current title: {text(post.title)}", TITLE_RETYPE, f"`<{TITLE_WIDTH}|title`>"]
        lines += [
            self._link("Save title", EDIT, "title", a="title", **ids),
            "",
            self._link("Insert at top", LINE, m="insert", n=0, **ids),
        ]
        body = split_lines(post.body)
        for n, line in enumerate(body, 1):
            lines += [
                f"Line {n}",
                render.literal_block(line) if line else BLANK_LINE,
                "  ".join([
                    self._link("Edit", LINE, m="edit", n=n, **ids),
                    self._link("Delete", EDIT, a="delline", n=n, **ids),
                    self._link("Insert after", LINE, m="insert", n=n, **ids),
                ]),
            ]
        if not body:
            lines.append(EMPTY_BODY)
        lines += [
            "",
            "Append lines at the end",
            f"`<{APPEND_SIZE}|text`>",
            self._link("Append", EDIT, "text", a="append", **ids),
            "",
            "Replace the whole body",
            f"`<{BODY_SIZE}|body`>",
            self._link("Replace whole body", EDIT, "body", a="replace", **ids),
            render.DEPTH_RESET,
            "",
            self._link("View", POST, id=post.id) + "  " + self._link("Dashboard", INDEX),
        ]
        return self._page(lines, message)

    def _line_links(self, post: Post, mode: str, line_no: int) -> str:
        ids = {"id": post.id, "r": post.revision}
        return (
            self._link("Save", LINE, "text", m=mode, n=line_no, a="save", **ids)
            + "  "
            + self._link("Cancel", EDIT, **ids)
        )

    def _line_edit_screen(self, post: Post, line_no: int, line: str) -> str:
        lines = [f">>Line {line_no} of {self._label(post)}"]
        size = f"{LINE_WIDTH}x{_line_rows(line)}"
        if render.prefillable(line):
            lines += [*LINE_NOTE, f"`<{size}|text`{line}>"]
        else:
            lines += [
                "As written:",
                render.literal_block(line),
                LINE_RETYPE,
                *LINE_NOTE,
                f"`<{size}|text`>",
            ]
        lines += [render.DEPTH_RESET, "", self._line_links(post, "edit", line_no)]
        return self._page(lines)

    def _line_insert_screen(self, post: Post, after_line: int) -> str:
        lines = [
            f">>Insert {_insert_point(after_line)} of {self._label(post)}",
            *LINE_NOTE,
            f"`<{INSERT_SIZE}|text`>",
            render.DEPTH_RESET,
            "",
            self._line_links(post, "insert", after_line),
        ]
        return self._page(lines)

    def _post_view(self, post: Post, message: str | None = None) -> str:
        if post.status == "published":
            status = ["Status: published", f"First published {format_date(post.first_published_at)}"]
        else:
            status = ["Status: draft", f"Last changed {format_date(post.updated_at)}"]
        body = split_lines(post.body)
        lines = [
            *status,
            render.DIVIDER,
            heading(post.title) if post.title else ">" + UNTITLED,
            "",
            *body,
            *render.close_blocks(body),
            render.DIVIDER,
            self._actions(post, view=False) + "  " + self._link("Dashboard", INDEX),
        ]
        return self._page(lines, message)

    def _confirm_delete(self, post: Post, v: dict) -> str:
        message = None
        if v.get("r") != str(post.revision):
            message = "The post changed since you last saw it. Check it before deleting."
        lines = [f"Delete {self._label(post)}? This cannot be undone."]
        if post.status == "published":
            lines.append("Its public page is removed too.")
        lines += [
            "",
            self._link("Yes, delete it", DELETE, id=post.id, r=post.revision, a="confirm")
            + "  "
            + self._link("No, keep it", POST, id=post.id),
        ]
        return self._page(lines, message)
