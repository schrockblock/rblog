"""The blog's rules. Every operation takes the caller's identity hash and
plain values, and returns plain values or raises a typed error. Nothing here
knows about micron, RNS or files; page output goes through `Output`."""

from __future__ import annotations

import re
import time
import unicodedata
from collections.abc import Callable, Iterable
from typing import Protocol

from .errors import (
    FileConflict,
    Invalid,
    NotAuthorised,
    NotFound,
    PublishFailed,
    StaleRevision,
)
from .store import Post, Store

SLUG_MAX = 60
SLUG_SUFFIX_MAX = 50  # give up after "<slug>-50"
STATUSES = ("draft", "published")


class Output(Protocol):
    def can_write(self, slug: str) -> bool: ...
    def post_changed(self, post: Post) -> None: ...  # may raise
    def post_removed(self, slug: str) -> None: ...
    def listed_in(self, post: Post) -> float: ...


_HEX32 = re.compile(r"[0-9a-f]{32}")


def normalise_author(text: str) -> str:
    """Return a 32-character lowercase hex identity hash, accepting the
    `<...>`, `:` and spaces people paste around it."""
    cleaned = re.sub(r"[<>:\s]", "", text).lower()
    if not _HEX32.fullmatch(cleaned):
        raise Invalid(f"not an identity hash: {text!r}")
    return cleaned


def is_listed(first_published_at: float, now: float, listing_delay: float) -> bool:
    """Whether a published post belongs on the public index at `now`.

    A post is withheld only while `0 <= now - first_published_at <
    listing_delay`, so the index never links to a page the page server has
    not picked up yet. A clock behind the publish time (a device with no
    real-time clock, restarted with an older time) lists the post: its page
    was written long ago, and withholding it would empty the index."""
    return not 0 <= now - first_published_at < listing_delay


def listing_changes_at(
    first_published_at: float, now: float, listing_delay: float
) -> float | None:
    """The next time after `now` at which `is_listed` changes for this post,
    or None if it never will while the clock runs forward."""
    if now < first_published_at:
        return first_published_at
    if now < first_published_at + listing_delay:
        return first_published_at + listing_delay
    return None


def _normalise_text(text: str) -> str:
    """Line breaks as `\\n`, and Unicode in NFC: a letter typed as a base
    letter plus combining marks is stored composed where a composed form
    exists. The NomadNet browser drops combining marks from a page before
    showing it, so a composed letter survives being pre-filled into a field
    and a decomposed one does not."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    return unicodedata.normalize("NFC", text)


def clean_title(text: str) -> str:
    """Make a title safe to pre-fill and to use as a link label."""
    text = _normalise_text(text).replace("\n", " ")
    text = text.replace("`", "").replace("[", "(").replace("]", ")")
    return text.strip()


def split_lines(body: str) -> list[str]:
    return body.split("\n") if body else []


def _text_lines(text: str) -> list[str]:
    """Lines of incoming multi-line text. "" is one empty line."""
    return _normalise_text(text).rstrip("\n").split("\n")


def make_slug(title: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
    slug = slug[:SLUG_MAX].strip("-")
    if not slug:
        return "post"
    if slug == "index":
        return "index-post"
    return slug


class Blog:
    def __init__(
        self,
        store: Store,
        authors: Iterable[str],
        clock: Callable[[], float] = time.time,
        output: Output | None = None,
    ):
        self._store = store
        self._authors = frozenset(normalise_author(a) for a in authors)
        self._clock = clock
        self._output = output

    # --- checks ----------------------------------------------------------

    def is_author(self, who: str | None) -> bool:
        if who is None:
            return False
        try:
            return normalise_author(who) in self._authors
        except Invalid:
            return False

    def _require_author(self, who: str | None) -> str:
        if not self.is_author(who):
            raise NotAuthorised("you are not an author of this blog")
        return normalise_author(who)

    def _current(self, who, post_id: int, revision: int) -> Post:
        self._require_author(who)
        post = self._store.get_post(post_id)
        if post is None:
            raise NotFound(f"no post {post_id}")
        if post.revision != revision:
            raise StaleRevision("the post changed since you last saw it")
        return post

    # --- writing ---------------------------------------------------------

    def _update(self, before: Post, **fields) -> Post:
        after = self._store.update_post(
            before.id, before.revision, self._clock(), **fields
        )
        if after is None:
            raise StaleRevision("the post changed since you last saw it")
        if after.status == "published" and self._output is not None:
            try:
                self._output.post_changed(after)
            except Exception as exc:
                self._store.restore_post(before)
                raise PublishFailed(str(exc)) from exc
        return after

    def create_draft(self, who, title: str, body: str) -> Post:
        author = self._require_author(who)
        return self._store.insert_post(
            clean_title(title),
            _normalise_text(body).rstrip("\n"),
            author,
            self._clock(),
        )

    def set_title(self, who, post_id: int, revision: int, title: str) -> Post:
        post = self._current(who, post_id, revision)
        cleaned = clean_title(title)
        if not cleaned and post.status == "published":
            raise Invalid("a published post must keep a title")
        return self._update(post, title=cleaned)

    def replace_body(self, who, post_id: int, revision: int, body: str) -> Post:
        post = self._current(who, post_id, revision)
        return self._update(post, body=_normalise_text(body).rstrip("\n"))

    def append_body(self, who, post_id: int, revision: int, text: str) -> Post:
        post = self._current(who, post_id, revision)
        lines = split_lines(post.body) + _text_lines(text)
        return self._update(post, body="\n".join(lines))

    @staticmethod
    def _check_line(lines: list[str], line_no: int) -> None:
        if not 1 <= line_no <= len(lines):
            raise Invalid(f"there is no line {line_no}")

    @staticmethod
    def _check_insert(lines: list[str], after_line: int) -> None:
        if not 0 <= after_line <= len(lines):
            raise Invalid(f"cannot insert after line {after_line}")

    def edit_line(
        self, who, post_id: int, revision: int, line_no: int, text: str
    ) -> Post:
        post = self._current(who, post_id, revision)
        lines = split_lines(post.body)
        self._check_line(lines, line_no)
        lines[line_no - 1 : line_no] = _text_lines(text)
        return self._update(post, body="\n".join(lines))

    def insert_line(
        self, who, post_id: int, revision: int, after_line: int, text: str
    ) -> Post:
        post = self._current(who, post_id, revision)
        lines = split_lines(post.body)
        self._check_insert(lines, after_line)
        lines[after_line:after_line] = _text_lines(text)
        return self._update(post, body="\n".join(lines))

    def delete_line(self, who, post_id: int, revision: int, line_no: int) -> Post:
        post = self._current(who, post_id, revision)
        lines = split_lines(post.body)
        self._check_line(lines, line_no)
        del lines[line_no - 1]
        return self._update(post, body="\n".join(lines))

    # --- publishing ------------------------------------------------------

    def _can_write(self, slug: str) -> bool:
        return self._output is None or self._output.can_write(slug)

    def _new_slug(self, title: str) -> str:
        base = make_slug(title)
        slug, n = base, 1
        while self._store.slug_in_use(slug) or not self._can_write(slug):
            n += 1
            if n > SLUG_SUFFIX_MAX:
                raise FileConflict(
                    f"no free address: '{base}' to '{base}-{SLUG_SUFFIX_MAX}' "
                    "are all taken or blocked by files this blog did not write"
                )
            slug = f"{base}-{n}"
        return slug

    def publish(self, who, post_id: int, revision: int) -> Post:
        post = self._current(who, post_id, revision)
        if not post.title:
            raise Invalid("a post needs a title before it can be published")
        now = self._clock()
        if post.slug is None:
            slug = self._new_slug(post.title)
            first_published_at = now
        else:
            slug = post.slug
            if not self._can_write(slug):
                raise FileConflict(
                    f"a file this blog did not write is in the way of {slug!r}"
                )
            first_published_at = post.first_published_at
            if first_published_at is None:
                first_published_at = now
        return self._update(
            post,
            status="published",
            slug=slug,
            first_published_at=first_published_at,
            published_at=now,
        )

    def unpublish(self, who, post_id: int, revision: int) -> Post:
        post = self._current(who, post_id, revision)
        if post.status != "published":
            raise Invalid("the post is not published")
        after = self._update(post, status="draft")
        self._remove_page(post)
        return after

    def delete(self, who, post_id: int, revision: int) -> None:
        post = self._current(who, post_id, revision)
        self._store.delete_post(post.id)
        if post.status == "published":
            self._remove_page(post)

    def _remove_page(self, before: Post) -> None:
        """Take a post's page down. If that fails, put the row back as it
        was, so the store keeps agreeing with the pages folder."""
        if self._output is None:
            return
        try:
            self._output.post_removed(before.slug)
        except Exception as exc:
            self._store.restore_post(before)
            raise PublishFailed(str(exc)) from exc

    # --- reading ---------------------------------------------------------

    def get(self, who, post_id: int) -> Post:
        self._require_author(who)
        post = self._store.get_post(post_id)
        if post is None:
            raise NotFound(f"no post {post_id}")
        return post

    def get_line(
        self, who, post_id: int, revision: int, line_no: int
    ) -> tuple[Post, str]:
        """The post and its line `line_no`, checked as `edit_line` would
        check them, so a screen can offer the edit before it is made."""
        post = self._current(who, post_id, revision)
        lines = split_lines(post.body)
        self._check_line(lines, line_no)
        return post, lines[line_no - 1]

    def check_insert_point(
        self, who, post_id: int, revision: int, after_line: int
    ) -> Post:
        """The post, checked as `insert_line` would check it."""
        post = self._current(who, post_id, revision)
        self._check_insert(split_lines(post.body), after_line)
        return post

    def listed_in(self, post: Post) -> float:
        """Seconds until a published post joins the public index; 0 if it is
        there already."""
        return self._output.listed_in(post) if self._output is not None else 0

    def list_posts(self, who, status: str) -> list[Post]:
        self._require_author(who)
        if status not in STATUSES:
            raise Invalid(f"unknown status {status!r}")
        return self._store.list_posts(status)
