"""Keeps the public `.mu` files in the page server's folder in step with the
published posts. Touches only files it has recorded writing."""

from __future__ import annotations

import os
import time
from collections.abc import Callable
from pathlib import Path

from .errors import FileConflict
from .render import render_public_index, render_public_post
from .store import Post, Store

INDEX = "index.mu"
FILE_MODE = 0o644  # readable by the page server, never executable


def _file_name(slug: str) -> str:
    return f"{slug}.mu"


class Publisher:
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
        self._listed_at_last_write: frozenset[int] | None = None

    # --- Output ----------------------------------------------------------

    def can_write(self, slug: str) -> bool:
        return self._ours_or_free(_file_name(slug))

    def post_changed(self, post: Post) -> None:
        """Write a published post's page, then the index. If the index
        cannot be written, the post's page is put back as it was."""
        if post.status != "published" or not post.slug:
            raise ValueError(f"post {post.id} is not published")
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
        name = _file_name(slug)
        previous = self._read_own(name)
        self._delete_own(name)
        try:
            self._write_index()
        except Exception as exc:
            self._put_back(name, previous, exc)
            raise

    # --- maintenance -----------------------------------------------------

    def rebuild(self) -> None:
        """Write every published post and the index, and delete recorded
        files that no longer belong to a published post."""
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
        """Rewrite the index if a post's listing delay has run out since the
        last write. Returns True if it wrote."""
        if self._listed_ids() == self._listed_at_last_write:
            return False
        self._write_index()
        return True

    def check_folder(self) -> None:
        if not self._ours_or_free(INDEX):
            raise FileConflict(
                f"{self._out / INDEX} exists and was not written by rns-blog; "
                "move it or choose another blog_dir"
            )

    # --- listing ---------------------------------------------------------

    def _listed(self) -> list[Post]:
        now = self._clock()
        listed = [
            post
            for post in self._store.list_posts("published")
            if post.first_published_at + self._listing_delay <= now
        ]
        listed.sort(key=lambda post: (post.first_published_at, post.id), reverse=True)
        return listed

    def _listed_ids(self) -> frozenset[int]:
        return frozenset(post.id for post in self._listed())

    def _write_index(self) -> None:
        listed = self._listed()
        self._write(
            INDEX,
            render_public_index(
                self._title, self._home_link, self._cache_seconds, listed, self._blog_dir
            ),
        )
        self._listed_at_last_write = frozenset(post.id for post in listed)

    # --- files -----------------------------------------------------------

    def _ours_or_free(self, name: str) -> bool:
        return not os.path.lexists(self._out / name) or name in self._store.recorded_files()

    def _read_own(self, name: str) -> bytes | None:
        """The current content of a file we wrote, or None."""
        path = self._out / name
        if name not in self._store.recorded_files() or not os.path.lexists(path):
            return None
        return path.read_bytes()

    def _write(self, name: str, content: str | bytes) -> None:
        """Write `name` by way of a hidden temporary file and a rename, so
        the page server never sees half a file. Refuses to replace a file
        that is not ours."""
        if not self._ours_or_free(name):
            raise FileConflict(
                f"{self._out / name} exists and was not written by rns-blog"
            )
        data = content.encode("utf-8") if isinstance(content, str) else content
        self._out.mkdir(parents=True, exist_ok=True)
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
