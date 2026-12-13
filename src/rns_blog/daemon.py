"""The daemon: loads the config and identity, attaches to the running
Reticulum shared instance, serves the author screens at the
`nomadnetwork.node` destination, announces it, and runs the publisher's
timer until SIGINT or SIGTERM."""

from __future__ import annotations

import signal
import sys
import threading
import time
import traceback
from collections.abc import Callable
from pathlib import Path

import RNS

from .config import Config, build_publisher, check_runnable, instance_lock, load_config
from .core import Blog
from .errors import ConfigError
from .pages import PATHS, AuthorPages
from .publisher import Publisher
from .store import Store

APP_NAME = "nomadnetwork"
ASPECTS = ("node",)

# A destination that has never announced cannot be reached on first contact
# from another Reticulum instance (docs/verified-constraints.md, item 9), so
# the daemon announces at startup and then at this interval, in seconds.
ANNOUNCE_INTERVAL = 6 * 60 * 60
TICK_INTERVAL = 1.0  # seconds between publisher ticks
INDEX_RETRY_INTERVAL = 60.0  # seconds between tries while the index cannot be written

ERROR_PAGE = (
    "#!c=0\n"
    ">Something went wrong\n"
    "The blog could not answer this request. The error is in the daemon's log.\n"
)

Handler = Callable[[str, object, bytes, bytes, object, float], bytes]


def _say(message: str) -> None:
    """A line for the person running the daemon, or a service log."""
    print(message, flush=True)


def make_handler(
    pages: AuthorPages,
    lock: threading.Lock | None = None,
    closed: Callable[[], bool] | None = None,
) -> Handler:
    """An RNS request handler for `pages`. It answers every request with
    bytes, never None, and never raises an Exception: a failure is logged
    and answered with an error page. Calls to `pages.handle` hold `lock`.
    Once `closed()` is true, every request gets the error page without
    reaching `pages`."""
    lock = lock if lock is not None else threading.Lock()

    def handler(path, data, request_id, link_id, remote_identity, requested_at) -> bytes:
        try:
            who = remote_identity.hash.hex() if remote_identity is not None else None
            request_data = data if isinstance(data, dict) else None
            with lock:
                if closed is not None and closed():
                    return ERROR_PAGE.encode("utf-8")
                page = pages.handle(path, request_data, who)
            return page.encode("utf-8")
        except Exception:
            RNS.log(
                f"rns-blog: could not answer a request for {path!r}:\n{traceback.format_exc()}",
                RNS.LOG_ERROR,
            )
            return ERROR_PAGE.encode("utf-8")

    return handler


class BlogServer:
    """Runs every page request and every publisher tick one at a time.

    One lock, `self.lock`, serialises every call into `Blog` and
    `Publisher`: RNS calls request handlers on its own threads, and neither
    the core, the store's callers nor the publisher hold a lock of their
    own across an operation. Any request handler added later (an API under
    `/api/`, for example) must take this same lock around its calls into
    `Blog`, or be built with `make_handler(..., self.lock, ...)`.

    After `close`, requests get the error page and ticks do nothing."""

    def __init__(self, pages: AuthorPages, publisher: Publisher):
        self.lock = threading.Lock()
        self._closed = False
        self._publisher = publisher
        self.handler = make_handler(pages, self.lock, lambda: self._closed)

    def tick(self) -> bool:
        with self.lock:
            if self._closed:
                return False
            return self._publisher.tick()

    def close(self, store: Store) -> None:
        """Close `store` once no request or tick is using it. Later requests
        get the error page."""
        with self.lock:
            self._closed = True
            store.close()


class _IndexTimer:
    """Calls `tick` (which rewrites the index when a listing delay runs out)
    each time `run` is called. While it fails, it logs the first failure
    with its traceback, then tries again only every INDEX_RETRY_INTERVAL
    seconds without logging, and logs once when it works again."""

    def __init__(self, tick: Callable[[], object], clock: Callable[[], float] = time.monotonic,
                 log: Callable[[str, int], None] | None = None):
        self._tick = tick
        self._clock = clock
        self._log = log if log is not None else RNS.log
        self._failing = False
        self._next_try = float("-inf")

    def run(self) -> None:
        now = self._clock()
        if now < self._next_try:
            return
        try:
            self._tick()
        except Exception:
            self._next_try = now + INDEX_RETRY_INTERVAL
            if not self._failing:
                self._failing = True
                self._log(
                    f"rns-blog: could not update the index; trying again every "
                    f"{INDEX_RETRY_INTERVAL:g} s:\n{traceback.format_exc()}",
                    RNS.LOG_ERROR,
                )
            return
        if self._failing:
            self._failing = False
            self._next_try = float("-inf")
            self._log("rns-blog: the index is being updated again", RNS.LOG_NOTICE)


class _Stop:
    """The signal handler, and the flag the main loop checks. A plain
    attribute: a handler that takes a lock, as `threading.Event.set` does,
    can deadlock against the main thread holding that lock in
    `Event.wait`."""

    def __init__(self):
        self.requested = False

    def __call__(self, signum, frame) -> None:
        self.requested = True


def address_needs_preparing(destination, transport=None) -> bool:
    """True if this RNS stamps destinations (RNS 1.6 and later) and the
    destination has no stamp yet. Detected by feature, so an RNS without
    stamps needs no preparation."""
    transport = transport if transport is not None else RNS.Transport
    if not getattr(transport, "STAMP_DESTINATIONS", False):
        return False
    return getattr(destination, "stamp", None) is None


class _AddressPreparation:
    """Makes the destination's one-time stamp on a background thread, so the
    main loop keeps handling signals while it runs."""

    def __init__(self, destination):
        self.done = threading.Event()
        self.ok = False
        self._destination = destination
        threading.Thread(target=self._run, name="rns-blog-stamp", daemon=True).start()

    def _run(self) -> None:
        try:
            # Generates and stores the stamp without sending anything
            # (docs/verified-constraints.md, item 12).
            self._destination.announce(send=False)
            self.ok = getattr(self._destination, "stamp", None) is not None
        except Exception:
            RNS.log(f"rns-blog: could not prepare the address:\n{traceback.format_exc()}", RNS.LOG_ERROR)
        finally:
            self.done.set()

    @staticmethod
    def cancel() -> None:
        cancel_all_work = getattr(getattr(RNS, "Stamps", None), "cancel_all_work", None)
        if cancel_all_work is not None:
            try:
                cancel_all_work()
            except Exception:
                RNS.log(
                    f"rns-blog: could not cancel preparing the address:\n{traceback.format_exc()}",
                    RNS.LOG_WARNING,
                )


def _load_identity(config: Config):
    path = config.identity_path
    if not path.is_file():
        raise ConfigError(f"no identity at {path}; run `rns-blog init`")
    identity = RNS.Identity.from_file(str(path))
    if identity is None:
        raise ConfigError(f"{path} is not a valid identity file")
    return identity


def _start_reticulum(rnsconfig: str | None) -> None:
    try:
        RNS.Reticulum(configdir=rnsconfig, require_shared_instance=True)
    except SystemError:
        raise ConfigError(
            "no Reticulum shared instance is running; start rnsd (or NomadNet) first"
        ) from None


def _stop_reticulum() -> None:
    """Deregister from the shared instance, detach and stop RNS's jobs, as
    `RNS.exit()` does, without ending the process.

    Detaching the shared-instance connection makes RNS's reader thread call
    `RNS.exit()` (LocalInterface.teardown), which would end the process with
    code 0 from that thread, racing the code `run` returns. `RNS.exit()`
    does nothing once `RNS.exit_called` is set, so it is set first; if this
    RNS has no such attribute, that is logged. The exit handler also points
    stdout and stderr at /dev/null; they are put back, then any failure is
    logged, so the command can still report it."""
    stdout, stderr = sys.stdout, sys.stderr
    has_exit_flag = hasattr(RNS, "exit_called")
    if has_exit_flag:
        RNS.exit_called = True
    failure = None
    try:
        RNS.Reticulum.exit_handler()
    except Exception:
        failure = traceback.format_exc()
    finally:
        sys.stdout, sys.stderr = stdout, stderr
    if not has_exit_flag:
        RNS.log(
            "rns-blog: this RNS has no RNS.exit_called, so detaching may end the "
            "process from an RNS thread before rns-blog has finished stopping",
            RNS.LOG_WARNING,
        )
    if failure is not None:
        RNS.log(f"rns-blog: detaching from Reticulum failed:\n{failure}", RNS.LOG_ERROR)


def _announce(destination, app_data: bytes) -> None:
    try:
        destination.announce(app_data=app_data)
    except Exception:
        RNS.log(f"rns-blog: announce failed:\n{traceback.format_exc()}", RNS.LOG_ERROR)


def run(config_dir: Path, rnsconfig: str | None = None) -> int:
    """Run the daemon in the foreground until SIGINT or SIGTERM; return 0.

    Startup problems (bad config, another rns-blog using the config
    directory, unwritable pages folder, a file rns-blog did not write where
    it must write) raise BlogError before Reticulum is started."""
    stop = _Stop()
    previous = {sig: signal.getsignal(sig) for sig in (signal.SIGINT, signal.SIGTERM)}

    def install_signal_handlers() -> None:
        for sig in previous:
            signal.signal(sig, stop)

    install_signal_handlers()
    try:
        config = load_config(config_dir)
        with instance_lock(config):
            check_runnable(config)
            identity = _load_identity(config)
            store = Store(config.db_path)
            server = None
            reticulum_started = False
            try:
                publisher = build_publisher(config, store)
                blog = Blog(store, config.authors, output=publisher)
                server = BlogServer(AuthorPages(blog, config.title), publisher)
                publisher.rebuild()
                if stop.requested:
                    return 0
                _start_reticulum(rnsconfig)
                reticulum_started = True
                # Reticulum installs SIGINT and SIGTERM handlers that end the
                # process at once; put ours back so the loop stops cleanly. A
                # signal in the moment between the two still ends the process
                # through RNS, which is safe: every store write is committed.
                install_signal_handlers()
                return _serve(config, identity, server, stop)
            finally:
                # The store first: a request RNS delivers while it is being
                # taken down gets the error page instead of a closed store.
                if server is not None:
                    server.close(store)
                else:
                    store.close()
                if reticulum_started:
                    _stop_reticulum()
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)


def _serve(config: Config, identity, server: BlogServer, stop: _Stop) -> int:
    """Serve until a stop is requested. Reticulum is running; `run` takes
    it down afterwards."""
    preparation = None
    try:
        destination = RNS.Destination(
            identity, RNS.Destination.IN, RNS.Destination.SINGLE, APP_NAME, *ASPECTS
        )
        # NomadNet lists a node by its announce app data, read as UTF-8.
        # Setting it as the default puts it on every announce, including the
        # path response RNS sends on its own a moment after a destination is
        # registered on a shared instance (Transport.register_destination).
        app_data = config.title.encode("utf-8")
        if hasattr(destination, "set_default_app_data"):
            destination.set_default_app_data(app_data)
        for path in PATHS:
            destination.register_request_handler(
                path, response_generator=server.handler, allow=RNS.Destination.ALLOW_ALL
            )
        address = destination.hash.hex()
        _say(f"Author address: {address}")

        if address_needs_preparing(destination):
            _say(
                "Preparing the address (a one-time proof of work); this may take "
                "minutes on a slow device. It cannot be reached until this finishes."
            )
            preparation = _AddressPreparation(destination)

        index_timer = _IndexTimer(server.tick)
        next_announce = None
        while not stop.requested:
            if next_announce is None and (preparation is None or preparation.done.is_set()):
                if preparation is None or preparation.ok:
                    _say(f"Address reachable: {address}")
                else:
                    _say(
                        "Could not prepare the address; it will be tried again now "
                        "and then every 6 hours, with each announce."
                    )
                next_announce = time.monotonic()
            if next_announce is not None and time.monotonic() >= next_announce:
                _announce(destination, app_data)
                next_announce = time.monotonic() + ANNOUNCE_INTERVAL
            index_timer.run()
            # A signal interrupts the sleep, runs the handler, and the sleep
            # then finishes: the loop sees the stop within TICK_INTERVAL.
            time.sleep(TICK_INTERVAL)
        _say("Stopping.")
        return 0
    finally:
        if preparation is not None and not preparation.done.is_set():
            preparation.cancel()
