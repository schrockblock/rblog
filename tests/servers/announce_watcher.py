"""Listen for `nomadnetwork.node` announces, as a NomadNet client does.

Attaches to a running shared instance and registers an announce handler with
NomadNet's aspect filter. Prints `ready` once listening, then one line per
announce heard: `<destination hash hex> <announce packet hash hex> <app data hex>`
(app data `-` when there is none). RNS logs go to stderr.
"""

import argparse
import os
import sys
import threading

import RNS


def log_to_stderr(message):
    print(message, file=sys.stderr, flush=True)


class Watcher:
    aspect_filter = "nomadnetwork.node"  # nomadnet/Directory.py

    def received_announce(self, destination_hash, announced_identity, app_data, announce_packet_hash):
        data = app_data.hex() if app_data else "-"
        print(f"{destination_hash.hex()} {announce_packet_hash.hex()} {data}", flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--rnsconfig", default=os.environ.get("RNS_BLOG_TEST_RNSCONFIG"))
    args = parser.parse_args()

    RNS.Reticulum(
        configdir=args.rnsconfig,
        loglevel=RNS.LOG_PATHING,
        logdest=log_to_stderr,
        require_shared_instance=True,
    )
    RNS.Transport.register_announce_handler(Watcher())
    print("ready", flush=True)
    threading.Event().wait()


if __name__ == "__main__":
    main()
