"""Run the real `rns-blog` command with the announce interval shortened.

    tuned_daemon.py --announce-interval SECONDS -- <rns-blog arguments>

`--announce-interval` replaces `rns_blog.daemon.ANNOUNCE_INTERVAL` (6 hours)
so a test can see the second announce. Everything after `--` goes to
`rns_blog.cli.main` unchanged.
"""

import argparse
import sys

from rns_blog import cli, daemon


def main() -> int:
    argv = sys.argv[1:]
    if "--" not in argv:
        raise SystemExit("usage: tuned_daemon.py --announce-interval SECONDS -- <rns-blog arguments>")
    split = argv.index("--")
    parser = argparse.ArgumentParser()
    parser.add_argument("--announce-interval", type=float, required=True)
    args = parser.parse_args(argv[:split])
    daemon.ANNOUNCE_INTERVAL = args.announce_interval
    return cli.main(argv[split + 1:])


if __name__ == "__main__":
    sys.exit(main())
