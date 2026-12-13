"""One-shot page request, as the NomadNet browser makes it.

Attaches to a running shared instance, requests a path to the destination if
none is known, opens a link to `nomadnetwork.node`, identifies if an identity
file is given, sends one request and writes the response bytes to --out.

Exit codes name the stage that failed, so a test can say what went wrong.
"""

import argparse
import json
import os
import sys
import threading
import time

import RNS

APP_NAME = "nomadnetwork"
ASPECTS = ("node",)

EXIT_OK = 0
EXIT_NO_PATH = 2
EXIT_NO_LINK = 3
EXIT_REQUEST_FAILED = 4
EXIT_BAD_DESTINATION = 5


def log_to_stderr(message):
    print(message, file=sys.stderr, flush=True)


def fail(code, message):
    log_to_stderr(f"request_client: {message}")
    RNS.exit(code)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--rnsconfig", default=os.environ.get("RNS_BLOG_TEST_RNSCONFIG"))
    parser.add_argument("--dest", required=True, help="destination hash hex")
    parser.add_argument("--path", required=True)
    parser.add_argument("--data-file", help="JSON file holding the request data dict")
    parser.add_argument("--identity-file", help="identity to identify with after the link is up")
    parser.add_argument("--out", required=True, help="file the response bytes are written to")
    parser.add_argument("--timeout", type=float, default=15.0)
    parser.add_argument("--path-requests", type=int, default=1)
    parser.add_argument("--path-retry-after", type=float, default=5.0)
    args = parser.parse_args()

    deadline = time.monotonic() + args.timeout

    RNS.Reticulum(
        configdir=args.rnsconfig,
        loglevel=RNS.LOG_PATHING,
        logdest=log_to_stderr,
        require_shared_instance=True,
    )

    dest_hash = bytes.fromhex(args.dest)
    data = None
    if args.data_file:
        with open(args.data_file, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    identity = RNS.Identity.from_file(args.identity_file) if args.identity_file else None

    # The NomadNet browser sends one path request and waits; --path-requests
    # above 1 sends another every --path-retry-after seconds while waiting.
    if not RNS.Transport.has_path(dest_hash):
        RNS.Transport.request_path(dest_hash)
        sent = 1
        next_retry = time.monotonic() + args.path_retry_after
        while not RNS.Transport.has_path(dest_hash):
            now = time.monotonic()
            if now > deadline:
                fail(EXIT_NO_PATH, f"no path to {args.dest} within {args.timeout}s after {sent} path request(s)")
            if sent < args.path_requests and now >= next_retry:
                RNS.Transport.request_path(dest_hash)
                sent += 1
                next_retry = now + args.path_retry_after
            time.sleep(0.05)

    server_identity = RNS.Identity.recall(dest_hash)
    destination = RNS.Destination(server_identity, RNS.Destination.OUT, RNS.Destination.SINGLE, APP_NAME, *ASPECTS)
    if destination.hash != dest_hash:
        fail(EXIT_BAD_DESTINATION, f"{args.dest} is not a {APP_NAME}.{'.'.join(ASPECTS)} destination")

    established = threading.Event()
    closed = threading.Event()
    link = RNS.Link(
        destination,
        established_callback=lambda _link: established.set(),
        closed_callback=lambda _link: closed.set(),
    )
    while not established.is_set():
        if closed.is_set() or time.monotonic() > deadline:
            fail(EXIT_NO_LINK, f"link to {args.dest} was not established")
        time.sleep(0.05)

    if identity is not None:
        link.identify(identity)

    done = threading.Event()
    outcome = {}

    def on_response(receipt):
        outcome["response"] = receipt.response
        done.set()

    def on_failed(receipt):
        done.set()

    remaining = max(1.0, deadline - time.monotonic())
    receipt = link.request(args.path, data=data, response_callback=on_response,
                           failed_callback=on_failed, timeout=remaining)
    if not receipt:
        fail(EXIT_REQUEST_FAILED, "request could not be sent")

    done.wait(remaining + 1.0)
    response = outcome.get("response")
    if response is None:
        fail(EXIT_REQUEST_FAILED, f"no response to {args.path}")
    if hasattr(response, "read"):
        response = response.read()

    with open(args.out, "wb") as fh:
        fh.write(response)

    link.teardown()
    RNS.exit(EXIT_OK)


if __name__ == "__main__":
    main()
