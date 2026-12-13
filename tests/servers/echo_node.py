"""Throwaway page server used to confirm RNS behaviour the design relies on.

Attaches to a running shared instance, creates a `nomadnetwork.node`
destination and serves one page, `/page/index.mu`. The page is two lines:
the hash hex of the identity the link presented (or `none`), and the length
of `data["field_body"]` (0 when absent).

The first line on stdout is the destination hash hex. RNS logs go to stderr.
"""

import argparse
import os
import sys
import threading

import RNS

APP_NAME = "nomadnetwork"
ASPECTS = ("node",)
PAGE_PATH = "/page/index.mu"


def log_to_stderr(message):
    print(message, file=sys.stderr, flush=True)


def handle_page(path, data, request_id, link_id, remote_identity, requested_at):
    seen = remote_identity.hash.hex() if remote_identity is not None else "none"
    body = data.get("field_body", "") if isinstance(data, dict) else ""
    return f"{seen}\n{len(body)}".encode("utf-8")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--rnsconfig", default=os.environ.get("RNS_BLOG_TEST_RNSCONFIG"))
    parser.add_argument("--identity", help="identity file to load; a new identity is made if omitted")
    parser.add_argument("--announce", action="store_true", help="announce the destination once")
    args = parser.parse_args()

    RNS.Reticulum(
        configdir=args.rnsconfig,
        loglevel=RNS.LOG_PATHING,
        logdest=log_to_stderr,
        require_shared_instance=True,
    )

    if args.identity:
        identity = RNS.Identity.from_file(args.identity)
    else:
        identity = RNS.Identity()

    destination = RNS.Destination(identity, RNS.Destination.IN, RNS.Destination.SINGLE, APP_NAME, *ASPECTS)
    destination.register_request_handler(PAGE_PATH, response_generator=handle_page, allow=RNS.Destination.ALLOW_ALL)

    print(destination.hash.hex(), flush=True)

    if args.announce:
        destination.announce()

    # Serve until the harness terminates the process.
    threading.Event().wait()


if __name__ == "__main__":
    main()
