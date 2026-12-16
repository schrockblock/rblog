#!/usr/bin/env python3
"""Add micron files to a blog as drafts. Runs on the machine the blog is on;
`push_drafts.py` copies it there and runs it.

    python3 import_draft.py --config /data/rns-blog post.mu [more.mu ...]

Each file's first line may be `# title: <title>` (as `md2micron.py` writes
it); otherwise the title comes from the file name. If a draft with the same
title exists, its text is replaced, so pushing a post again updates it.
Published posts are never changed: a file whose title matches one becomes a
new draft.

It goes through rns-blog's own rules (`Blog`), and only ever touches drafts,
which have no page files, so it is safe while the daemon is running.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

from rns_blog.config import load_config
from rns_blog.core import Blog, clean_title
from rns_blog.errors import BlogError
from rns_blog.store import Store

TITLE_PREFIX = "# title: "


def read_post(path: Path) -> tuple[str, str]:
    """Return (title, body) of a micron file."""
    text = path.read_text(encoding="utf-8").replace("\r\n", "\n").replace("\r", "\n")
    first, _, rest = text.partition("\n")
    if first.startswith(TITLE_PREFIX):
        return first[len(TITLE_PREFIX) :].strip(), rest
    words = re.sub(r"^\d{4}-\d{2}-\d{2}[-_ ]", "", path.stem)
    return re.sub(r"[-_]+", " ", words).strip().capitalize(), text


def import_file(blog: Blog, author: str, path: Path) -> str:
    """Create or update the draft for one file; return a line saying which."""
    title, body = read_post(path)
    title = clean_title(title)
    for draft in blog.list_posts(author, "draft"):
        if draft.title == title:
            after = blog.replace_body(author, draft.id, draft.revision, body)
            return f"updated draft {after.id}: {after.title}"
    post = blog.create_draft(author, title, body)
    return f"new draft {post.id}: {post.title}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Add micron files to rns-blog as drafts.")
    parser.add_argument("--config", metavar="DIR", default="~/.rns-blog", help="rns-blog config directory")
    parser.add_argument("--author", help="identity hash to record as the author (default: the first in the config)")
    parser.add_argument("files", nargs="+", type=Path)
    args = parser.parse_args(argv)

    try:
        config = load_config(Path(args.config).expanduser())
        if not config.authors:
            raise BlogError("the config has no authors")
        author = args.author or config.authors[0]
        if not config.db_path.exists():
            raise BlogError(f"no database at {config.db_path}; run `rns-blog init` first")
        store = Store(config.db_path)
        try:
            blog = Blog(store, config.authors)
            for path in args.files:
                print(import_file(blog, author, path))
        finally:
            store.close()
    except (BlogError, OSError, UnicodeDecodeError) as exc:
        print(f"import_draft: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
