"""SQLite store. Owns the schema and nothing else."""

from __future__ import annotations

import sqlite3
import threading
from dataclasses import dataclass
from pathlib import Path

from .errors import DatabaseError

# Version 1 recorded the names of the files the publisher wrote. Version 2
# also records the folder they are in (meta key `output_folder`), so a
# change of folder is noticed. A version 1 database is migrated in place;
# its folder is unknown until the publisher adopts the configured one.
SCHEMA_VERSION = 2
_KNOWN_VERSIONS = ("1", "2")

_COLUMNS = (
    "id, title, body, status, slug, revision, author, created_at, "
    "updated_at, first_published_at, published_at"
)

# Columns update_post may set. Anything else is rejected before SQL is built.
_UPDATABLE = frozenset(
    {"title", "body", "status", "slug", "first_published_at", "published_at"}
)

_META = """
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
)
"""

_TABLES = (
    """
CREATE TABLE IF NOT EXISTS posts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    body TEXT NOT NULL,
    status TEXT NOT NULL,
    slug TEXT UNIQUE,
    revision INTEGER NOT NULL,
    author TEXT NOT NULL,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    first_published_at REAL,
    published_at REAL
)
""",
    """
CREATE TABLE IF NOT EXISTS files (
    name TEXT PRIMARY KEY
)
""",
)

_OUTPUT_FOLDER = "output_folder"


@dataclass(frozen=True)
class Post:
    id: int
    title: str
    body: str  # "\n"-separated; "" means no lines
    status: str  # "draft" | "published"
    slug: str | None
    revision: int
    author: str  # 32 lowercase hex chars
    created_at: float
    updated_at: float
    first_published_at: float | None
    published_at: float | None


class Store:
    def __init__(self, path: str | Path):
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(str(path), check_same_thread=False)
        try:
            with self._lock, self._conn:
                self._open(path)
        except BaseException:
            self._conn.close()
            raise

    def _open(self, path) -> None:
        """Create a new database, migrate a version 1 one, or refuse one
        this code does not know, before writing anything to it."""
        self._conn.execute(_META)
        row = self._conn.execute(
            "SELECT value FROM meta WHERE key = 'schema_version'"
        ).fetchone()
        version = row[0] if row else None
        if version is not None and version not in _KNOWN_VERSIONS:
            raise DatabaseError(
                f"{path} has database version {version}, which this rns-blog does "
                f"not know (it reads versions {' and '.join(_KNOWN_VERSIONS)}); "
                "use the rns-blog that wrote it"
            )
        for table in _TABLES:
            self._conn.execute(table)
        self._conn.execute(
            "INSERT OR REPLACE INTO meta (key, value) VALUES ('schema_version', ?)",
            (str(SCHEMA_VERSION),),
        )

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def _get(self, post_id: int) -> Post | None:
        row = self._conn.execute(
            f"SELECT {_COLUMNS} FROM posts WHERE id = ?", (post_id,)
        ).fetchone()
        return Post(*row) if row else None

    def insert_post(self, title: str, body: str, author: str, now: float) -> Post:
        with self._lock, self._conn:
            cur = self._conn.execute(
                "INSERT INTO posts (title, body, status, slug, revision, author, "
                "created_at, updated_at) VALUES (?, ?, 'draft', NULL, 1, ?, ?, ?)",
                (title, body, author, now, now),
            )
            post = self._get(cur.lastrowid)
        assert post is not None
        return post

    def get_post(self, post_id: int) -> Post | None:
        with self._lock:
            return self._get(post_id)

    def update_post(
        self, post_id: int, expected_revision: int, now: float, **fields
    ) -> Post | None:
        unknown = set(fields) - _UPDATABLE
        if unknown:
            raise ValueError(f"cannot update column(s): {sorted(unknown)}")
        assignments = "".join(f"{name} = ?, " for name in fields)
        with self._lock, self._conn:
            cur = self._conn.execute(
                f"UPDATE posts SET {assignments}revision = revision + 1, "
                "updated_at = ? WHERE id = ? AND revision = ?",
                (*fields.values(), now, post_id, expected_revision),
            )
            if cur.rowcount == 0:
                return None
            return self._get(post_id)

    def restore_post(self, post: Post) -> None:
        """Put a post back exactly as it was, re-creating it if deleted.

        Upserts on id only, so a slug now held by another post raises
        sqlite3.IntegrityError instead of deleting that post."""
        with self._lock, self._conn:
            self._conn.execute(
                f"INSERT INTO posts ({_COLUMNS}) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(id) DO UPDATE SET "
                "title = excluded.title, body = excluded.body, "
                "status = excluded.status, slug = excluded.slug, "
                "revision = excluded.revision, author = excluded.author, "
                "created_at = excluded.created_at, "
                "updated_at = excluded.updated_at, "
                "first_published_at = excluded.first_published_at, "
                "published_at = excluded.published_at",
                (
                    post.id,
                    post.title,
                    post.body,
                    post.status,
                    post.slug,
                    post.revision,
                    post.author,
                    post.created_at,
                    post.updated_at,
                    post.first_published_at,
                    post.published_at,
                ),
            )

    def delete_post(self, post_id: int) -> None:
        with self._lock, self._conn:
            self._conn.execute("DELETE FROM posts WHERE id = ?", (post_id,))

    def list_posts(self, status: str) -> list[Post]:
        if status == "published":
            order = "first_published_at DESC, id DESC"
        else:
            order = "updated_at DESC, id DESC"
        with self._lock:
            rows = self._conn.execute(
                f"SELECT {_COLUMNS} FROM posts WHERE status = ? ORDER BY {order}",
                (status,),
            ).fetchall()
        return [Post(*row) for row in rows]

    def slug_in_use(self, slug: str) -> bool:
        with self._lock:
            row = self._conn.execute(
                "SELECT 1 FROM posts WHERE slug = ?", (slug,)
            ).fetchone()
        return row is not None

    def record_file(self, name: str) -> None:
        with self._lock, self._conn:
            self._conn.execute("INSERT OR IGNORE INTO files (name) VALUES (?)", (name,))

    def forget_file(self, name: str) -> None:
        with self._lock, self._conn:
            self._conn.execute("DELETE FROM files WHERE name = ?", (name,))

    def recorded_files(self) -> set[str]:
        with self._lock:
            rows = self._conn.execute("SELECT name FROM files").fetchall()
        return {r[0] for r in rows}

    def output_folder(self) -> str | None:
        """The folder the recorded files are in, or None if not recorded
        yet (a new database, or one migrated from version 1)."""
        with self._lock:
            row = self._conn.execute(
                "SELECT value FROM meta WHERE key = ?", (_OUTPUT_FOLDER,)
            ).fetchone()
        return row[0] if row else None

    def set_output_folder(self, folder: str) -> None:
        """Record the folder, keeping the recorded files."""
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)",
                (_OUTPUT_FOLDER, folder),
            )

    def move_output(self, folder: str) -> None:
        """Record a new folder and forget every recorded file, at once."""
        with self._lock, self._conn:
            self._conn.execute("DELETE FROM files")
            self._conn.execute(
                "INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)",
                (_OUTPUT_FOLDER, folder),
            )
