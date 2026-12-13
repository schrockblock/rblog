"""The daemon: the request handler on its own, then the real `rns-blog run`
command over a real RNS link.

The handler tests call `make_handler` directly with stub pages. The `rns`
tests start a real `rnsd` with the harness, run the daemon as a separate
process through the installed `rns-blog` command, and talk to it with the
harness's request client, which asks for pages as the NomadNet browser does.
Assertions are on the micron returned and on the files in the pages folder.

What these tests do not model:
- the NomadNet browser itself, its cache and its field parser (the request
  client sends the `data` dict NomadNet would send, built with the
  `MicronLinks` model in conftest);
- NomadNet's rescan of the pages folder;
- a second Reticulum instance between author and daemon (verified-constraints
  item 9 covers that topology with the echo node);
- preparing an address at the real stamp value (25, tens of seconds here,
  minutes on a router): the preparation test runs on an instance configured
  with `[stamps] destination_cost/destination_value = 8`; the daemon's code
  path is the same;
- the 6-hour announce interval: the announce test shortens it through
  tests/servers/tuned_daemon.py;
- RNS versions without destination stamps, except through
  `address_needs_preparing` with stub objects.
"""

from __future__ import annotations

import re
import signal
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

import pytest
import RNS

from conftest import MicronLinks, request_for
from rns_harness import (
    BIN_DIR,
    STAMPED_NODE_HASH,
    STAMPED_NODE_IDENTITY,
    TESTS_DIR,
    RequestFailed,
    RnsEnv,
    free_port,
    install_stamped_node,
    request,
    run_command,
    start_shared_instance,
)
from rns_blog import daemon as blog_daemon
from rns_blog.config import build_publisher, instance_lock, load_config
from rns_blog.core import Blog
from rns_blog.daemon import BlogServer, address_needs_preparing, make_handler
from rns_blog.errors import ConfigError
from rns_blog.store import Store

RNS_BLOG = BIN_DIR / "rns-blog"
TUNED_DAEMON = TESTS_DIR / "servers" / "tuned_daemon.py"
ANNOUNCE_WATCHER = TESTS_DIR / "servers" / "announce_watcher.py"

BLOG_TITLE = "Test blog"
DAEMON_START_TIMEOUT = 30.0
REQUEST_TIMEOUT = 30.0
STOP_TIMEOUT = 10.0

rns_slow = [pytest.mark.rns, pytest.mark.slow]


# --- the handler, without RNS --------------------------------------------------


class RecordingPages:
    def __init__(self, page: str = "#!c=0\n>A page\n"):
        self.page = page
        self.calls: list[tuple[str, object, object]] = []

    def handle(self, path, data, who):
        self.calls.append((path, data, who))
        return self.page


class RaisingPages:
    def __init__(self, exc: BaseException):
        self.exc = exc

    def handle(self, path, data, who):
        raise self.exc


def call(handler, path="/page/index.mu", data=None, identity=None):
    return handler(path, data, b"request-id", b"link-id", identity, time.time())


def test_handler_passes_hash_as_lower_hex():
    pages = RecordingPages()
    identity = RNS.Identity()

    response = call(make_handler(pages), identity=identity)

    assert response == b"#!c=0\n>A page\n"
    [(path, _, who)] = pages.calls
    assert path == "/page/index.mu"
    assert who == identity.hash.hex()
    assert re.fullmatch(r"[0-9a-f]{32}", who)


def test_handler_passes_none_for_anonymous():
    pages = RecordingPages()

    response = call(make_handler(pages), identity=None)

    assert response == b"#!c=0\n>A page\n"
    assert pages.calls == [("/page/index.mu", None, None)]


@pytest.mark.parametrize("data", [b"raw bytes", "text", ["var_a", "x"], 7])
def test_handler_ignores_non_dict_data(data):
    pages = RecordingPages()

    call(make_handler(pages), data=data)

    assert pages.calls == [("/page/index.mu", None, None)]


def test_handler_passes_dict_data_through():
    pages = RecordingPages()
    data = {"var_id": "3", "field_body": "hello"}

    call(make_handler(pages), data=data)

    assert pages.calls == [("/page/index.mu", data, None)]


def test_handler_answers_error_page_when_pages_raise():
    handler = make_handler(RaisingPages(RuntimeError("boom")))

    response = call(handler, identity=RNS.Identity())

    assert isinstance(response, bytes)
    page = response.decode("utf-8")
    assert page.startswith("#!c=0\n")
    assert "went wrong" in page
    assert "boom" not in page


def test_handler_answers_error_page_when_pages_return_nothing():
    pages = RecordingPages(page=None)

    response = call(make_handler(pages))

    assert response.decode("utf-8").startswith("#!c=0\n")
    assert "went wrong" in response.decode("utf-8")


def test_handler_does_not_swallow_keyboard_interrupt():
    handler = make_handler(RaisingPages(KeyboardInterrupt()))

    with pytest.raises(KeyboardInterrupt):
        call(handler)


# --- one request or tick at a time --------------------------------------------
#
# RNS calls request handlers on its own threads and Publisher has no lock. A
# stub that blocks inside the first call shows whether a second call can get
# in while the first is still running.

INSIDE_WAIT = 1.0  # how long the first caller waits for a second to get in


class Overlap:
    """Records how many calls are inside at once. The first call to enter
    waits up to INSIDE_WAIT for another to join it, then leaves."""

    def __init__(self):
        self._mutex = threading.Lock()
        self.inside = 0
        self.most_inside = 0
        self.first_inside = threading.Event()
        self.second_arrived = threading.Event()

    def enter_and_leave(self):
        with self._mutex:
            self.inside += 1
            self.most_inside = max(self.most_inside, self.inside)
            first = not self.first_inside.is_set()
            self.first_inside.set()
            if not first:
                self.second_arrived.set()
        if first:
            self.second_arrived.wait(INSIDE_WAIT)
        with self._mutex:
            self.inside -= 1


class OverlapPages:
    def __init__(self, overlap: Overlap):
        self.overlap = overlap

    def handle(self, path, data, who):
        self.overlap.enter_and_leave()
        return "#!c=0\nok\n"


class OverlapPublisher:
    def __init__(self, overlap: Overlap):
        self.overlap = overlap
        self.ticks = 0

    def tick(self):
        self.ticks += 1
        self.overlap.enter_and_leave()
        return False


def run_both(first, second) -> None:
    """Start `first`, wait until it is inside, then run `second` alongside."""
    errors = []

    def run(fn):
        try:
            fn()
        except BaseException as exc:  # reported below
            errors.append(exc)

    a = threading.Thread(target=run, args=(first,))
    a.start()
    b = None
    try:
        b = threading.Thread(target=run, args=(second,))
        b.start()
    finally:
        a.join(INSIDE_WAIT * 5)
        if b is not None:
            b.join(INSIDE_WAIT * 5)
    assert not errors, errors
    assert not a.is_alive() and not (b and b.is_alive())


def test_requests_are_answered_one_at_a_time():
    overlap = Overlap()
    server = BlogServer(OverlapPages(overlap), OverlapPublisher(overlap))

    def first():
        call(server.handler)

    def second():
        overlap.first_inside.wait(INSIDE_WAIT)
        call(server.handler)

    run_both(first, second)

    assert overlap.most_inside == 1


def test_publisher_tick_waits_for_a_request_in_progress():
    overlap = Overlap()
    publisher = OverlapPublisher(overlap)
    server = BlogServer(OverlapPages(overlap), publisher)

    def first():
        call(server.handler)

    def second():
        overlap.first_inside.wait(INSIDE_WAIT)
        server.tick()

    run_both(first, second)

    assert publisher.ticks == 1
    assert overlap.most_inside == 1


# --- shutdown --------------------------------------------------------------------


class ClosableStore:
    def __init__(self):
        self.closed = False

    def close(self):
        self.closed = True


class CountingPublisher:
    def __init__(self):
        self.ticks = 0

    def tick(self):
        self.ticks += 1
        return False


def test_request_after_close_gets_the_error_page_and_touches_nothing():
    pages = RecordingPages()
    publisher = CountingPublisher()
    server = BlogServer(pages, publisher)
    store = ClosableStore()

    server.close(store)
    response = call(server.handler, identity=RNS.Identity())

    assert store.closed
    assert response.decode("utf-8").startswith("#!c=0\n")
    assert "went wrong" in response.decode("utf-8")
    assert pages.calls == []
    assert server.tick() is False
    assert publisher.ticks == 0


@pytest.fixture
def rns_log(monkeypatch):
    lines = []
    monkeypatch.setattr(RNS, "log", lambda message, level=RNS.LOG_NOTICE, *a, **k: lines.append((level, message)))
    return lines


def test_failed_teardown_is_logged(monkeypatch, rns_log):
    def broken_exit_handler():
        raise RuntimeError("socket already gone")

    monkeypatch.setattr(RNS.Reticulum, "exit_handler", staticmethod(broken_exit_handler))
    monkeypatch.setattr(RNS, "exit_called", False, raising=False)

    blog_daemon._stop_reticulum()

    errors = [m for level, m in rns_log if level == RNS.LOG_ERROR]
    assert len(errors) == 1
    assert "Reticulum" in errors[0] and "socket already gone" in errors[0]


def test_missing_exit_called_is_warned(monkeypatch, rns_log):
    monkeypatch.setattr(RNS.Reticulum, "exit_handler", staticmethod(lambda: None))
    monkeypatch.delattr(RNS, "exit_called", raising=False)

    blog_daemon._stop_reticulum()

    warnings_logged = [m for level, m in rns_log if level == RNS.LOG_WARNING]
    assert len(warnings_logged) == 1
    assert "exit_called" in warnings_logged[0]


def make_runnable_config(tmp_path: Path) -> Path:
    author = RNS.Identity()
    identity = tmp_path / "daemon-identity"
    RNS.Identity().to_file(str(identity))
    config_dir, _ = write_blog_config(tmp_path, author, identity_file=identity)
    return config_dir


def test_store_is_closed_before_reticulum_is_taken_down(tmp_path, monkeypatch):
    config_dir = make_runnable_config(tmp_path)
    order = []
    real_close = BlogServer.close
    monkeypatch.setattr(blog_daemon, "_start_reticulum", lambda rnsconfig: order.append("start"))
    monkeypatch.setattr(blog_daemon, "_serve", lambda *args: order.append("serve") or 0)
    monkeypatch.setattr(blog_daemon, "_stop_reticulum", lambda: order.append("stop"))
    monkeypatch.setattr(BlogServer, "close", lambda self, store: order.append("close") or real_close(self, store))

    assert blog_daemon.run(config_dir) == 0

    assert order == ["start", "serve", "close", "stop"]


# --- the index timer ---------------------------------------------------------------


class SteppingClock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def test_index_timer_logs_a_failure_once_and_retries_at_an_interval():
    clock = SteppingClock()
    logged = []
    calls = []
    failing = [True]

    def tick():
        calls.append(clock.now)
        if failing[0]:
            raise OSError("disk full")
        return False

    timer = blog_daemon._IndexTimer(tick, clock=clock, log=lambda m, level: logged.append((level, m)))
    for _ in range(301):
        timer.run()
        clock.now += 1

    # Guard: one try at the start and one per retry interval, not one a second.
    interval = blog_daemon.INDEX_RETRY_INTERVAL
    assert calls == [1000.0 + n * interval for n in range(int(300 // interval) + 1)]
    assert len(logged) == 1
    assert logged[0][0] == RNS.LOG_ERROR and "disk full" in logged[0][1]

    failing[0] = False
    clock.now = calls[-1] + interval
    timer.run()
    timer.run()
    clock.now += 1
    timer.run()

    # Healthy again: every run ticks.
    assert len(calls) == int(300 // interval) + 1 + 3
    assert len(logged) == 2 and "again" in logged[1][1]


def test_index_timer_ticks_every_time_while_healthy():
    clock = SteppingClock()
    calls = []
    timer = blog_daemon._IndexTimer(lambda: calls.append(clock.now), clock=clock, log=lambda m, level: None)
    for _ in range(5):
        timer.run()
        clock.now += 1

    assert len(calls) == 5


# --- one daemon per config directory --------------------------------------------------


def test_run_refuses_while_another_holds_the_config_dir(tmp_path, monkeypatch):
    config_dir = make_runnable_config(tmp_path)
    started = []
    monkeypatch.setattr(blog_daemon, "_start_reticulum", lambda rnsconfig: started.append(1))
    monkeypatch.setattr(blog_daemon, "_serve", lambda *args: 0)
    monkeypatch.setattr(blog_daemon, "_stop_reticulum", lambda: None)

    with instance_lock(load_config(config_dir)):
        with pytest.raises(ConfigError) as caught:
            blog_daemon.run(config_dir)
    assert "another rns-blog" in str(caught.value)
    assert started == []

    assert blog_daemon.run(config_dir) == 0  # released
    assert started == [1]


# --- RNS with and without destination stamps -----------------------------------


def test_address_needs_preparing_only_when_rns_stamps_and_there_is_no_stamp():
    stamping = SimpleNamespace(STAMP_DESTINATIONS=True)
    not_stamping = SimpleNamespace(STAMP_DESTINATIONS=False)
    older_rns = SimpleNamespace()  # no stamp support at all

    assert address_needs_preparing(SimpleNamespace(stamp=None), stamping) is True
    assert address_needs_preparing(SimpleNamespace(stamp=b"s"), stamping) is False
    assert address_needs_preparing(SimpleNamespace(stamp=None), not_stamping) is False
    assert address_needs_preparing(SimpleNamespace(), older_rns) is False


# --- the real daemon over a real link -------------------------------------------


class Output:
    """Collects a process's stdout lines on a helper thread, so the pipe never
    fills up, and lets a test wait for a line."""

    def __init__(self, process: subprocess.Popen):
        self.process = process
        self.lines: list[str] = []
        self.times: list[float] = []  # time.monotonic() when each line arrived
        self._changed = threading.Condition()
        self._closed = False
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self) -> None:
        for raw in iter(self.process.stdout.readline, b""):
            with self._changed:
                self.times.append(time.monotonic())
                self.lines.append(raw.decode("utf-8", "replace").rstrip("\n"))
                self._changed.notify_all()
        with self._changed:
            self._closed = True
            self._changed.notify_all()

    def _found(self, pattern: str, after: float | None) -> list[re.Match]:
        return [
            m
            for t, line in zip(self.times, self.lines)
            if after is None or t >= after
            if (m := re.search(pattern, line))
        ]

    def matches(self, pattern: str, after: float | None = None) -> list[re.Match]:
        with self._changed:
            return self._found(pattern, after)

    def arrival(self, pattern: str) -> float:
        """When the first line matching `pattern` arrived."""
        with self._changed:
            return next(t for t, line in zip(self.times, self.lines) if re.search(pattern, line))

    def wait_for(self, pattern: str, timeout: float, count: int = 1,
                 after: float | None = None) -> list[re.Match]:
        """Wait for `count` lines matching `pattern` that arrived at or after
        `after` (a time.monotonic() value; any time if None)."""
        deadline = time.monotonic() + timeout
        with self._changed:
            while True:
                found = self._found(pattern, after)
                if len(found) >= count:
                    return found
                remaining = deadline - time.monotonic()
                if self._closed or remaining <= 0:
                    shown = "\n".join(self.lines[-40:])
                    raise AssertionError(
                        f"waited for {count} line(s) matching {pattern!r}, saw {len(found)}; "
                        f"process exit code {self.process.poll()}; last output:\n{shown}"
                    )
                self._changed.wait(min(remaining, 0.2))


@dataclass
class Daemon:
    env: RnsEnv
    config_dir: Path
    pages_dir: Path
    author: RNS.Identity
    process: subprocess.Popen
    output: Output
    address: bytes

    @property
    def out_dir(self) -> Path:
        return self.pages_dir / "blog"

    def get(self, path: str, data: dict | None = None, identity="author") -> bytes:
        who = self.author if identity == "author" else identity
        try:
            return request(self.env, self.address, path, data, who, timeout=REQUEST_TIMEOUT)
        except RequestFailed as exc:
            exc.add_note("--- daemon output ---\n" + "\n".join(self.output.lines[-60:]))
            raise

    def follow(self, page: bytes, label: str, typed: dict | None = None) -> bytes:
        """Follow the link labelled `label` on `page`, as the author, after
        typing `typed` into the page's fields."""
        text = page.decode("utf-8")
        links = [link for link in MicronLinks.parse(text).links if link.label == label]
        labels = [link.label for link in MicronLinks.parse(text).links]
        assert len(links) == 1, f"expected one {label!r} link, found {labels}"
        path, data = request_for(text, links[0], typed or {})
        return self.get(path, data)


def write_blog_config(root: Path, author: RNS.Identity, *, listing_delay: int = 90,
                      identity_file: Path = STAMPED_NODE_IDENTITY) -> tuple[Path, Path]:
    config_dir = root / "blog-config"
    pages_dir = root / "pages"
    config_dir.mkdir(parents=True)
    pages_dir.mkdir(parents=True)
    (config_dir / "config.toml").write_text(
        f'title = "{BLOG_TITLE}"\n'
        f'authors = ["{author.hash.hex()}"]\n'
        f'pages_dir = "{pages_dir}"\n'
        f"listing_delay = {listing_delay}\n",
        encoding="utf-8",
    )
    (config_dir / "identity").write_bytes(Path(identity_file).read_bytes())
    return config_dir, pages_dir


def start_daemon(env: RnsEnv, *, listing_delay: int = 90, identity_file: Path | None = None,
                 tuned: list[str] | None = None) -> Daemon:
    """Start `rns-blog run` against `env` and wait until its address is
    reachable. Uses the pre-stamped identity unless `identity_file` is given.
    `tuned` runs the command through tests/servers/tuned_daemon.py with those
    options instead of the installed console script."""
    if identity_file is None:
        identity_file = install_stamped_node(env)
    author = RNS.Identity()
    config_dir, pages_dir = write_blog_config(
        env.root, author, listing_delay=listing_delay, identity_file=identity_file
    )
    command = ["--config", config_dir, "run", "--rnsconfig", env.config_dir]
    if tuned is None:
        argv = [RNS_BLOG, *command]
    else:
        argv = [sys.executable, TUNED_DAEMON, *tuned, "--", *command]
    process = run_command(env, argv, log_name="daemon", stdout=subprocess.PIPE)
    output = Output(process)
    [match] = output.wait_for(r"^Author address: ([0-9a-f]{32})$", DAEMON_START_TIMEOUT)
    address = bytes.fromhex(match.group(1))
    output.wait_for(r"^Address reachable: " + address.hex() + "$", DAEMON_START_TIMEOUT)
    return Daemon(env, config_dir, pages_dir, author, process, output, address)


@pytest.fixture
def rns_env(tmp_path):
    env = start_shared_instance(tmp_path)
    yield env
    env.stop()


@pytest.fixture
def daemon(rns_env):
    return start_daemon(rns_env)


def numbered_body(length: int) -> str:
    """A multi-line micron body of exactly `length` characters, every line
    different, none starting with a micron control character."""
    lines, size, n = [], 0, 1
    while size < length:
        line = f"Line {n:05d} of the long post, with some words to fill it."
        lines.append(line)
        size += len(line) + 1
        n += 1
    body = "\n".join(lines)[:length]
    return body[:-1] + "." if body[-1].isspace() else body


def wait_for_file_text(path: Path, wanted: str, timeout: float) -> float:
    """Seconds until `path` contains `wanted`; fails after `timeout`."""
    start = time.monotonic()
    while time.monotonic() - start < timeout:
        if path.exists() and wanted in path.read_text(encoding="utf-8"):
            return time.monotonic() - start
        time.sleep(0.1)
    raise AssertionError(f"{path} did not contain {wanted!r} within {timeout}s")


@pytest.mark.rns
@pytest.mark.slow
def test_author_gets_dashboard_over_a_real_link(daemon):
    assert daemon.address == RNS.Destination.hash(
        RNS.Identity.from_file(str(STAMPED_NODE_IDENTITY)), "nomadnetwork", "node"
    )

    page = daemon.get("/page/index.mu", {"var_c": "1"}).decode("utf-8")

    assert page.startswith("#!c=0\n")
    assert ">>Drafts" in page and ">>Published" in page
    assert "New post" in [link.label for link in MicronLinks.parse(page).links]
    assert "not recognised" not in page


@pytest.mark.rns
@pytest.mark.slow
def test_anonymous_gets_not_recognised_over_a_real_link(daemon):
    page = daemon.get("/page/index.mu", {"var_c": "1"}, identity=None).decode("utf-8")

    assert page.startswith("#!c=0\n")
    assert "You are not recognised as one of its authors." in page
    assert "No identity was presented." in page
    assert ">>Drafts" not in page


@pytest.mark.rns
@pytest.mark.slow
def test_post_created_and_published_over_a_real_link_appears_in_pages_folder(daemon):
    body = numbered_body(20_000)
    assert len(body) == 20_000 and body.count("\n") > 300

    new_form = daemon.get("/page/new.mu", {"var_c": "1"})
    edit = daemon.follow(new_form, "Save draft", {"title": "A long post", "body": body})
    assert "Draft saved." in edit.decode("utf-8")
    view = daemon.follow(edit, "View")
    published = daemon.follow(view, "Publish")

    assert "Published." in published.decode("utf-8")
    post_file = daemon.out_dir / "a-long-post.mu"
    assert body in post_file.read_text(encoding="utf-8")


@pytest.mark.rns
@pytest.mark.slow
def test_new_post_reaches_index_after_listing_delay(rns_env):
    daemon = start_daemon(rns_env, listing_delay=2)
    index = daemon.out_dir / "index.mu"
    assert index.exists()  # written by the rebuild at startup

    new_form = daemon.get("/page/new.mu", {"var_c": "1"})
    edit = daemon.follow(new_form, "Save draft", {"title": "Delayed post", "body": "Hello."})
    view = daemon.follow(edit, "View")
    published_at = time.monotonic()
    published = daemon.follow(view, "Publish")
    answered_after = time.monotonic() - published_at

    assert "Published." in published.decode("utf-8")
    assert (daemon.out_dir / "delayed-post.mu").exists()
    assert answered_after < 2, "the check below needs the publish answered inside the delay"
    assert "Delayed post" not in index.read_text(encoding="utf-8")
    wait_for_file_text(index, "Delayed post", timeout=5)


@pytest.mark.rns
@pytest.mark.slow
@pytest.mark.parametrize("signum", [signal.SIGTERM, signal.SIGINT], ids=["SIGTERM", "SIGINT"])
def test_sigterm_exits_zero(daemon, signum):
    daemon.get("/page/index.mu", {"var_c": "1"})  # it is serving

    daemon.process.send_signal(signum)

    assert daemon.process.wait(timeout=STOP_TIMEOUT) == 0
    log = daemon.env.read_log("daemon")
    assert "Traceback" not in log, log


@pytest.mark.rns
@pytest.mark.slow
def test_rebuild_and_second_run_refuse_while_the_daemon_runs(daemon):
    index = daemon.out_dir / "index.mu"
    before = index.read_bytes()
    home = daemon.env.root / "home"
    home.mkdir(exist_ok=True)

    for command in (["rebuild"], ["run", "--rnsconfig", str(daemon.env.config_dir)]):
        result = subprocess.run(
            [RNS_BLOG, "--config", daemon.config_dir, *command],
            env={"PATH": "/usr/bin:/bin", "HOME": str(home), "PYTHONSAFEPATH": "1"},
            capture_output=True, timeout=30,
        )
        stderr = result.stderr.decode("utf-8")
        assert result.returncode == 1, (command, stderr)
        assert stderr.startswith("rns-blog: ") and stderr.count("\n") == 1, stderr
        assert "another rns-blog" in stderr

    assert index.read_bytes() == before
    assert daemon.process.poll() is None
    page = daemon.get("/page/index.mu", {"var_c": "1"}).decode("utf-8")
    assert ">>Drafts" in page


@pytest.mark.rns
@pytest.mark.slow
def test_announces_at_start_and_again_after_the_interval(rns_env):
    interval = 3.0
    watcher = run_command(rns_env, [sys.executable, ANNOUNCE_WATCHER, "--rnsconfig", rns_env.config_dir],
                          log_name="watcher", stdout=subprocess.PIPE)
    heard = Output(watcher)
    heard.wait_for(r"^ready$", DAEMON_START_TIMEOUT)

    daemon = start_daemon(rns_env, tuned=["--announce-interval", str(interval)])
    reachable = daemon.output.arrival(r"^Address reachable: ")
    pattern = rf"^{daemon.address.hex()} ([0-9a-f]+) (\S+)$"
    heard.wait_for(pattern, timeout=interval)  # the announce at startup
    # The next one, sent a whole interval after the first.
    heard.wait_for(pattern, timeout=interval * 3, after=reachable + interval - 0.5)
    elapsed = time.monotonic() - reachable

    announces = heard.matches(pattern)
    # NomadNet lists a node by its announce app data, decoded as UTF-8. RNS
    # also sends a path response of its own when the destination registers;
    # it must carry the title too.
    assert {m.group(2) for m in announces} == {BLOG_TITLE.encode("utf-8").hex()}
    assert len({m.group(1) for m in announces}) == len(announces)
    # Guard: no more than RNS's own path response, one at start, and one per interval.
    assert len(announces) <= 2 + int(elapsed / interval)


@pytest.mark.rns
@pytest.mark.slow
def test_new_address_is_prepared_then_reachable(tmp_path):
    # Every process on this instance asks for, and accepts, stamps worth 8
    # instead of 25, so preparing takes well under a second, not a minute.
    env = start_shared_instance(tmp_path, stamp_cost=8)
    try:
        prepared_then_reachable(env)
    finally:
        env.stop()


def prepared_then_reachable(rns_env):
    fresh = RNS.Identity()
    identity_file = rns_env.work_dir / "fresh-identity"
    fresh.to_file(str(identity_file))
    expected = RNS.Destination.hash(fresh, "nomadnetwork", "node")
    stamp_file = rns_env.config_dir / "storage" / "stamps" / f"{expected.hex()}.dstamp"
    assert not stamp_file.exists()

    daemon = start_daemon(rns_env, identity_file=identity_file)

    lines = daemon.output.lines
    preparing = [i for i, line in enumerate(lines) if line.startswith("Preparing the address")]
    reachable = [i for i, line in enumerate(lines) if line.startswith("Address reachable: ")]
    assert daemon.address == expected
    assert len(preparing) == 1 and len(reachable) == 1
    assert preparing[0] < reachable[0]
    assert "may take minutes" in lines[preparing[0]]
    assert stamp_file.exists()
    page = daemon.get("/page/index.mu", {"var_c": "1"}).decode("utf-8")
    assert ">>Drafts" in page


@pytest.mark.rns
@pytest.mark.slow
def test_sigterm_while_preparing_the_address_exits_zero_at_once(tmp_path):
    # A stamp worth 32 takes over an hour of expected work here, so the
    # signal certainly arrives while the proof of work is running.
    env = start_shared_instance(tmp_path, stamp_cost=32)
    try:
        sigterm_while_preparing(env)
    finally:
        env.stop()


def sigterm_while_preparing(rns_env):
    identity_file = rns_env.work_dir / "fresh-identity"
    RNS.Identity().to_file(str(identity_file))
    config_dir, _ = write_blog_config(rns_env.root, RNS.Identity(), identity_file=identity_file)
    process = run_command(rns_env, [RNS_BLOG, "--config", config_dir, "run", "--rnsconfig", rns_env.config_dir],
                          log_name="daemon", stdout=subprocess.PIPE)
    output = Output(process)
    output.wait_for(r"^Preparing the address", DAEMON_START_TIMEOUT)
    time.sleep(1)  # well into the proof of work

    signalled = time.monotonic()
    process.send_signal(signal.SIGTERM)

    assert process.wait(timeout=STOP_TIMEOUT) == 0
    assert time.monotonic() - signalled < 3
    assert not output.matches(r"^Address reachable: ")


@pytest.mark.rns
@pytest.mark.slow
def test_pre_stamped_address_is_reachable_without_preparing(daemon):
    assert daemon.address == STAMPED_NODE_HASH
    assert not [line for line in daemon.output.lines if line.startswith("Preparing the address")]


# --- startup failure, through the real command ----------------------------------


def test_startup_failure_prints_one_line_and_starts_nothing(tmp_path):
    """A file rns-blog did not write sits where a published post must go.
    `rebuild` at startup refuses it; the command says so on one line, exits 1
    and never starts Reticulum."""
    home = tmp_path / "home"
    home.mkdir()
    author = RNS.Identity()
    config_dir, pages_dir = write_blog_config(tmp_path, author)
    store = Store(config_dir / "blog.db")
    try:
        post = store.insert_post("Hello", "first line", author.hash.hex(), 1_800_000_000.0)
        store.update_post(post.id, post.revision, 1_800_000_000.0, status="published",
                          slug="hello", first_published_at=1_800_000_000.0,
                          published_at=1_800_000_000.0)
    finally:
        store.close()
    foreign = pages_dir / "blog" / "hello.mu"
    foreign.parent.mkdir()
    foreign.write_text("someone else's page\n", encoding="utf-8")
    rnsconfig = isolated_rnsconfig(tmp_path)

    result = run_refused(config_dir, rnsconfig, home, tmp_path)

    stderr = result.stderr.decode("utf-8")
    assert "hello.mu" in stderr
    assert foreign.read_text(encoding="utf-8") == "someone else's page\n"
    assert not (pages_dir / "blog" / "index.mu").exists()
    assert not (rnsconfig / "storage").exists()
    assert not (home / ".reticulum").exists()


def isolated_rnsconfig(tmp_path: Path) -> Path:
    """A Reticulum config with its own ports and no interfaces: if Reticulum
    did start, it would touch nothing real."""
    rnsconfig = tmp_path / "rnsconfig"
    rnsconfig.mkdir()
    (rnsconfig / "config").write_text(
        "[reticulum]\n  share_instance = Yes\n"
        f"  instance_name = rnsblogtest-fail-{free_port()}\n"
        "  shared_instance_type = tcp\n"
        f"  shared_instance_port = {free_port()}\n"
        f"  instance_control_port = {free_port()}\n"
        "[interfaces]\n",
        encoding="utf-8",
    )
    return rnsconfig


def run_refused(config_dir: Path, rnsconfig: Path, home: Path, cwd: Path):
    """Run `rns-blog run`, which must refuse on one line, exit 1 and print
    nothing on stdout."""
    result = subprocess.run(
        [RNS_BLOG, "--config", config_dir, "run", "--rnsconfig", rnsconfig],
        env={"PATH": "/usr/bin:/bin", "HOME": str(home), "PYTHONSAFEPATH": "1"},
        cwd=cwd, capture_output=True, timeout=30,
    )
    stderr = result.stderr.decode("utf-8")
    assert result.returncode == 1, stderr
    assert stderr.startswith("rns-blog: ") and stderr.count("\n") == 1, stderr
    assert "Traceback" not in stderr
    assert result.stdout == b""
    return result


def test_moved_blog_dir_with_foreign_index_refuses_to_start(tmp_path):
    """release-check.md 6.2: after publishing, blog_dir is pointed at a new
    folder holding a hand-made index.mu. The daemon refuses to start, names
    the file, and changes nothing in either folder."""
    home = tmp_path / "home"
    home.mkdir()
    author = RNS.Identity()
    config_dir, pages_dir = write_blog_config(tmp_path, author)
    config = load_config(config_dir)
    store = Store(config.db_path)
    try:
        blog = Blog(store, config.authors, output=build_publisher(config, store))
        draft = blog.create_draft(author.hash.hex(), "Hello", "first line")
        blog.publish(author.hash.hex(), draft.id, draft.revision)
    finally:
        store.close()
    old = pages_dir / "blog"
    old_files = {p.name: p.read_bytes() for p in old.iterdir()}
    with open(config_dir / "config.toml", "a", encoding="utf-8") as handle:
        handle.write('blog_dir = "notes"\n')
    new_index = pages_dir / "notes" / "index.mu"
    new_index.parent.mkdir()
    new_index.write_bytes(b"the node's own index\n")
    rnsconfig = isolated_rnsconfig(tmp_path)

    result = run_refused(config_dir, rnsconfig, home, tmp_path)

    assert str(new_index) in result.stderr.decode("utf-8")
    assert new_index.read_bytes() == b"the node's own index\n"
    assert {p.name: p.read_bytes() for p in old.iterdir()} == old_files
    assert not (rnsconfig / "storage").exists()
