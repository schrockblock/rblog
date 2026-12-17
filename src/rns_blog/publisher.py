"""Keeps the public `.mu` files in the page server's folder in step with the
published posts. Touches only files it has recorded writing, in the folder
it recorded writing them to."""

from __future__ import annotations

import os
import time
from collections.abc import Callable
from pathlib import Path

from .core import is_listed, listing_changes_at
from .errors import FileConflict, PublishFailed
from .render import render_public_index, render_public_post
from .store import Post, Store

INDEX = "index.mu"
FILE_MODE = 0o644  # readable by the page server, never executable
FOLDER_MODE = 0o755  # the blog folder, readable by the page server


def _file_name(slug: str) -> str:
    return f"{slug}.mu"


class Publisher:
    """Writes into `out_dir`. The store records which files it wrote and in
    which folder. When the configured folder differs from the recorded one
    (`pages_dir` or `blog_dir` changed), nothing in the new folder is ours:
    the first write takes the recorded files out of the old folder, forgets
    them, and records the new folder."""

    def __init__(
        self,
        store: Store,
        out_dir: Path,
        *,
        title: str,
        home_link: str,
        cache_seconds: int,
        listing_delay: int,
        blog_dir: str,
        clock: Callable[[], float] = time.time,
    ):
        self._store = store
        self._out = Path(out_dir)
        self._title = title
        self._home_link = home_link
        self._cache_seconds = cache_seconds
        self._listing_delay = listing_delay
        self._blog_dir = blog_dir
        self._clock = clock
        # What the index on disk lists, and when the listing next changes.
        # `_checked_at` None means the index must be looked at on the next
        # tick (never written, or the last write failed).
        self._listed_at_last_write: frozenset[int] | None = None
        self._checked_at: float | None = None
        self._next_change: float | None = None

    # --- Output ----------------------------------------------------------

    def can_write(self, slug: str) -> bool:
        return self._ours_or_free(_file_name(slug))

    def post_changed(self, post: Post) -> None:
        """Write a published post's page, then the index. If the index
        cannot be written, the post's page is put back as it was."""
        if post.status != "published" or not post.slug:
            raise ValueError(f"post {post.id} is not published")
        self._claim_folder()
        name = _file_name(post.slug)
        previous = self._read_own(name)
        self._write(name, render_public_post(post, self._cache_seconds, self._blog_dir))
        try:
            self._write_index()
        except Exception as exc:
            self._put_back(name, previous, exc)
            raise

    def post_removed(self, slug: str) -> None:
        """Delete a post's page if it is ours, then rewrite the index. If the
        index cannot be written, the page is put back."""
        self._claim_folder()
        name = _file_name(slug)
        previous = self._read_own(name)
        self._delete_own(name)
        try:
            self._write_index()
        except Exception as exc:
            self._put_back(name, previous, exc)
            raise

    def listed_in(self, post: Post) -> float:
        """Seconds until a published post joins the index, 0 if it is on it."""
        now = self._clock()
        if is_listed(post.first_published_at, now, self._listing_delay):
            return 0
        return post.first_published_at + self._listing_delay - now

    # --- maintenance -----------------------------------------------------

    def rebuild(self) -> None:
        """Write every published post and the index, and delete recorded
        files that no longer belong to a published post. If the folder
        changed, first take rns-blog's files out of the old one. Refuses,
        changing nothing, if a file rns-blog did not write is in the way."""
        self.check_folder()
        self._claim_folder()
        published = self._store.list_posts("published")
        for post in published:
            self._write(
                _file_name(post.slug),
                render_public_post(post, self._cache_seconds, self._blog_dir),
            )
        self._write_index()
        keep = {INDEX, *(_file_name(post.slug) for post in published)}
        for name in self._store.recorded_files() - keep:
            self._delete_own(name)

    def tick(self) -> bool:
        """Rewrite the index if a post's listing changed since the last
        write. Reads no posts until a change is due, or the clock moved
        back. Returns True if it wrote."""
        now = self._clock()
        if not self._index_may_be_stale(now):
            return False
        listed, waiting, next_change = self._listing(now)
        if frozenset(post.id for post in listed) == self._listed_at_last_write:
            self._checked_at, self._next_change = now, next_change
            return False
        self._write_index_of(listed, waiting, now, next_change)
        return True

    def check_folder(self) -> None:
        """Raise FileConflict if a file rns-blog did not write is where the
        index or a published post's page must go. Changes nothing."""
        if not self._ours_or_free(INDEX):
            raise FileConflict(
                f"{self._out / INDEX} exists and was not written by rns-blog; "
                "move it or choose another blog_dir"
            )
        for post in self._store.list_posts("published"):
            name = _file_name(post.slug)
            if not self._ours_or_free(name):
                raise FileConflict(
                    f"{self._out / name} exists and was not written by rns-blog; "
                    f"it is where the published post {post.title!r} must go; "
                    "move it or choose another blog_dir"
                )

    # --- listing ---------------------------------------------------------

    def _index_may_be_stale(self, now: float) -> bool:
        if self._listed_at_last_write is None or self._checked_at is None:
            return True
        if now < self._checked_at:
            return True  # the clock moved back
        return self._next_change is not None and now >= self._next_change

    def _listing(self, now: float) -> tuple[list[Post], bool, float | None]:
        """The posts the index lists at `now`, newest first; whether another
        published post is waiting to join them; and the next time that set
        changes."""
        delay = self._listing_delay
        published = self._store.list_posts("published")
        listed = [p for p in published if is_listed(p.first_published_at, now, delay)]
        listed.sort(key=lambda post: (post.first_published_at, post.id), reverse=True)
        changes = [
            at
            for p in published
            if (at := listing_changes_at(p.first_published_at, now, delay)) is not None
        ]
        return listed, len(listed) < len(published), min(changes, default=None)

    def _write_index(self) -> None:
        now = self._clock()
        listed, waiting, next_change = self._listing(now)
        self._write_index_of(listed, waiting, now, next_change)

    def _write_index_of(
        self, listed: list[Post], waiting: bool, now: float, next_change: float | None
    ) -> None:
        self._checked_at = None  # stays so if the write fails
        # A copy cached while a post waits would hide it after it is listed.
        cache_seconds = 0 if waiting else self._cache_seconds
        self._write(
            INDEX,
            render_public_index(
                self._title, self._home_link, cache_seconds, listed, self._blog_dir
            ),
        )
        self._listed_at_last_write = frozenset(post.id for post in listed)
        self._checked_at, self._next_change = now, next_change

    # --- the folder ------------------------------------------------------

    def _folder_key(self) -> str:
        """The output folder as recorded: absolute, links resolved, so the
        same folder reached by another path is the same folder."""
        return str(self._out.resolve())

    def _folder_is_recorded(self) -> bool:
        recorded = self._store.output_folder()
        return recorded is None or recorded == self._folder_key()

    def _claim_folder(self) -> None:
        """Make the configured folder the recorded one. If another folder is
        recorded, delete the recorded files from it (only those, and only if
        it still exists) and forget them. A database with no folder recorded
        (new, or from before folders were recorded) adopts this one and
        keeps its records."""
        key = self._folder_key()
        recorded = self._store.output_folder()
        if recorded == key:
            return
        if recorded is None:
            self._store.set_output_folder(key)
            return
        old = Path(recorded)
        for name in sorted(self._store.recorded_files()):
            try:
                os.unlink(old / name)
            except FileNotFoundError:
                pass
            except OSError as exc:
                raise PublishFailed(
                    f"the blog folder moved from {old} to {self._out}, and "
                    f"{old / name} could not be removed ({exc.strerror or exc}); "
                    "remove it by hand, then start again"
                ) from exc
            self._store.forget_file(name)
        self._store.move_output(key)

    # --- files -----------------------------------------------------------

    def _recorded(self) -> set[str]:
        """Files we wrote in the configured folder. If another folder is
        recorded, none of the files here are ours."""
        if not self._folder_is_recorded():
            return set()
        return self._store.recorded_files()

    def _ours_or_free(self, name: str) -> bool:
        return not os.path.lexists(self._out / name) or name in self._recorded()

    def _read_own(self, name: str) -> bytes | None:
        """The current content of a file we wrote, or None."""
        path = self._out / name
        if name not in self._recorded() or not os.path.lexists(path):
            return None
        return path.read_bytes()

    def _make_folder(self) -> None:
        if self._out.is_dir():
            return
        self._out.mkdir(parents=True, exist_ok=True)
        os.chmod(self._out, FOLDER_MODE)  # whatever the umask

    def _write(self, name: str, content: str | bytes) -> None:
        """Write `name` by way of a hidden temporary file and a rename, so
        the page server never sees half a file. Refuses to replace a file
        that is not ours."""
        self._claim_folder()
        if not self._ours_or_free(name):
            raise FileConflict(
                f"{self._out / name} exists and was not written by rns-blog"
            )
        data = content.encode("utf-8") if isinstance(content, str) else content
        self._make_folder()
        final = self._out / name
        tmp = self._out / f".{name}.tmp"
        was_recorded = name in self._store.recorded_files()
        created_tmp = False
        try:
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, FILE_MODE)
            created_tmp = True
            with os.fdopen(fd, "wb") as handle:
                os.fchmod(handle.fileno(), FILE_MODE)
                handle.write(data)
            self._store.record_file(name)
            os.replace(tmp, final)
        except BaseException:
            if created_tmp:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
            if not was_recorded and not os.path.lexists(final):
                self._store.forget_file(name)
            raise

    def _delete_own(self, name: str) -> None:
        self._claim_folder()
        if name not in self._store.recorded_files():
            return
        try:
            os.unlink(self._out / name)
        except FileNotFoundError:
            pass
        self._store.forget_file(name)

    def _put_back(self, name: str, previous: bytes | None, cause: Exception) -> None:
        """Return `name` to its content before a failed change: delete it if
        it did not exist, otherwise rewrite the old bytes."""
        try:
            if previous is None:
                self._delete_own(name)
            else:
                self._write(name, previous)
        except Exception as exc:
            cause.add_note(f"and {name} could not be put back: {exc}")
