#!/usr/bin/env python3
"""Send posts to the machine your blog runs on, as drafts.

    python3 tools/push_drafts.py --host root@192.0.2.1 --config /data/rns-blog post.md other.mu

Markdown files (`.md`, `.markdown`) are converted with `md2micron.py` first;
anything else is sent as micron, unchanged. Each file becomes a draft you can
read, edit and publish from the author screens. Pushing a file again
replaces the draft with the same title. Published posts are never touched.

The host and config directory can also come from the environment:

    export RNS_BLOG_HOST=root@192.0.2.1
    export RNS_BLOG_CONFIG=/data/rns-blog

It uses `ssh` and `scp`, so you need key access to the host. rns-blog must be
installed there. Nothing is left behind on the host but the drafts.
"""

from __future__ import annotations

import argparse
import os
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import md2micron  # noqa: E402

MARKDOWN = {".md", ".markdown"}


def prepare(files: list[Path], workdir: Path, title: str | None) -> list[Path]:
    """Write the micron for every input into `workdir`, with distinct names."""
    prepared = []
    for index, path in enumerate(files, start=1):
        target = workdir / f"{index:03d}-{path.stem}.mu"
        if path.suffix.lower() in MARKDOWN:
            target.write_text(md2micron.convert_file(path, title), encoding="utf-8")
        else:
            text = path.read_text(encoding="utf-8")
            if title:
                if text.startswith(md2micron.TITLE_PREFIX):
                    text = text.partition("\n")[2]
                text = md2micron.TITLE_PREFIX + title + "\n" + text
            elif not text.startswith(md2micron.TITLE_PREFIX):
                text = md2micron.TITLE_PREFIX + md2micron.title_from_name(path) + "\n" + text
            target.write_text(text, encoding="utf-8")
        prepared.append(target)
    return prepared


def run(command: list[str]) -> int:
    return subprocess.run(command).returncode


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Send posts to your blog as drafts.")
    parser.add_argument("files", nargs="+", type=Path, help="Markdown or micron files")
    parser.add_argument("--host", default=os.environ.get("RNS_BLOG_HOST"), help="ssh destination, e.g. root@192.0.2.1 (or set RNS_BLOG_HOST)")
    parser.add_argument("--config", default=os.environ.get("RNS_BLOG_CONFIG", "~/.rns-blog"), help="rns-blog config directory on the host (or set RNS_BLOG_CONFIG)")
    parser.add_argument("--author", help="identity hash to record as the author (default: the first in the host's config)")
    parser.add_argument("--title", help="use this title (one file only)")
    parser.add_argument("--python", default="python3", help="python on the host (default: python3)")
    args = parser.parse_args(argv)
    if not args.host:
        parser.error("give --host or set RNS_BLOG_HOST")
    if args.title and len(args.files) != 1:
        parser.error("--title takes exactly one file")

    remote_dir = f"/tmp/rns-blog-push-{os.getpid()}"
    with tempfile.TemporaryDirectory(prefix="rns-blog-push-") as tmp:
        try:
            prepared = prepare(args.files, Path(tmp), args.title)
        except (OSError, UnicodeDecodeError) as exc:
            print(f"push_drafts: {exc}", file=sys.stderr)
            return 1

        if run(["ssh", args.host, f"mkdir -m 700 {shlex.quote(remote_dir)}"]) != 0:
            print(f"push_drafts: could not reach {args.host}", file=sys.stderr)
            return 1
        try:
            # -O: the old scp protocol, which small ssh servers (dropbear) need.
            sources = [str(p) for p in prepared] + [str(HERE / "import_draft.py")]
            if run(["scp", "-O", "-q", *sources, f"{args.host}:{remote_dir}/"]) != 0:
                print("push_drafts: copying the files failed", file=sys.stderr)
                return 1
            remote = [args.python, f"{remote_dir}/import_draft.py", "--config", args.config]
            if args.author:
                remote += ["--author", args.author]
            remote += [f"{remote_dir}/{p.name}" for p in prepared]
            # A "~" in --config arrives quoted; the helper expands it itself.
            status = run(["ssh", args.host, " ".join(shlex.quote(part) for part in remote)])
        finally:
            run(["ssh", args.host, f"rm -r {shlex.quote(remote_dir)}"])
    if status != 0:
        print("push_drafts: the host reported an error; see above", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
