"""Run real Reticulum processes for tests, isolated from the user's own setup.

Every instance gets its own config directory, its own instance name, free
TCP ports for the shared instance, and its own HOME, so nothing here reads or
writes `~/.reticulum` or `~/.nomadnetwork`.

Every process started through `run_command` is tracked on its `RnsEnv` and
ended by `RnsEnv.stop()`, which the fixtures call even when a test fails.
"""

from __future__ import annotations

import json
import os
import queue
import shutil
import socket
import subprocess
import sys
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import RNS

TESTS_DIR = Path(__file__).resolve().parent
REQUEST_CLIENT = TESTS_DIR / "clients" / "request_client.py"
BIN_DIR = Path(sys.executable).parent
RNSD = BIN_DIR / "rnsd"
RNSTATUS = BIN_DIR / "rnstatus"

# An identity whose `nomadnetwork.node` destination already has a destination
# stamp. RNS 1.6 will not answer a path request or announce until the
# destination has a stamp worth 25, which takes seconds to minutes of CPU, so
# tests install this one instead of paying that on every run.
STAMPED_NODE_DIR = TESTS_DIR / "fixtures" / "stamped-node"
STAMPED_NODE_IDENTITY = STAMPED_NODE_DIR / "identity"
STAMPED_NODE_HASH = bytes.fromhex("4ab48ab123cc7fc2c1eeccd804cd5bd7")

RNSCONFIG_ENV = "RNS_BLOG_TEST_RNSCONFIG"
STARTUP_TIMEOUT = 20.0
STOP_TIMEOUT = 5.0

REQUEST_EXIT_STAGES = {
    2: "no path",
    3: "no link",
    4: "request failed",
    5: "not a nomadnetwork.node destination",
}


class HarnessError(RuntimeError):
    pass


class RequestFailed(HarnessError):
    def __init__(self, stage: str, log: str):
        super().__init__(f"request failed at stage: {stage}\n--- client log ---\n{log}")
        self.stage = stage
        self.log = log


@dataclass
class RnsEnv:
    """A running rnsd shared instance and everything started against it."""

    name: str
    root: Path
    config_dir: Path
    home: Path
    instance_name: str
    shared_instance_port: int
    instance_control_port: int
    listen_port: int | None = None
    processes: list[subprocess.Popen] = field(default_factory=list)
    _log_files: list = field(default_factory=list)

    @property
    def log_dir(self) -> Path:
        return self.root / "logs"

    @property
    def work_dir(self) -> Path:
        return self.root / "work"

    def environ(self) -> dict[str, str]:
        """Environment for a child process attached to this instance."""
        env = {
            "PATH": os.environ.get("PATH", ""),
            "HOME": str(self.home),
            "PYTHONSAFEPATH": "1",
            "PYTHONUNBUFFERED": "1",
            RNSCONFIG_ENV: str(self.config_dir),
        }
        for key in ("LANG", "LC_ALL", "TMPDIR", "SYSTEMROOT"):
            if key in os.environ:
                env[key] = os.environ[key]
        return env

    def stop(self) -> None:
        """End every process started against this instance, newest first."""
        for process in reversed(self.processes):
            if process.poll() is None:
                process.terminate()
        for process in reversed(self.processes):
            try:
                process.wait(timeout=STOP_TIMEOUT)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=STOP_TIMEOUT)
            for stream in (process.stdout, process.stderr, process.stdin):
                if stream is not None:
                    stream.close()
        self.processes.clear()
        for fh in self._log_files:
            fh.close()
        self._log_files.clear()

    def read_log(self, name: str) -> str:
        path = self.log_dir / f"{name}.log"
        return path.read_text(errors="replace") if path.exists() else ""


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def port_open(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.2)
        return sock.connect_ex(("127.0.0.1", port)) == 0


def wait_until(condition: Callable[[], bool], timeout: float, what: str,
               process: subprocess.Popen | None = None, log: Callable[[], str] | None = None) -> None:
    """Poll `condition` until it holds; fail early if `process` exits."""
    deadline = time.monotonic() + timeout
    while True:
        if condition():
            return
        if process is not None and process.poll() is not None:
            detail = log() if log else ""
            raise HarnessError(f"process exited ({process.returncode}) while waiting for {what}\n{detail}")
        if time.monotonic() > deadline:
            detail = log() if log else ""
            raise HarnessError(f"timed out after {timeout}s waiting for {what}\n{detail}")
        time.sleep(0.05)


def run_command(env: RnsEnv, argv: list[str], *, log_name: str | None = None,
                stdout=None, stdin=subprocess.DEVNULL) -> subprocess.Popen:
    """Start `argv` with the environment pointing at `env`'s instance.

    Output goes to `<root>/logs/<log_name>.log` unless `stdout` is given
    (for example `subprocess.PIPE`), in which case only stderr goes there.
    The process is tracked and ended by `env.stop()`.
    """
    env.log_dir.mkdir(parents=True, exist_ok=True)
    log_name = log_name or f"{Path(argv[0]).stem}-{uuid.uuid4().hex[:6]}"
    log_fh = open(env.log_dir / f"{log_name}.log", "wb")
    env._log_files.append(log_fh)
    process = subprocess.Popen(
        [str(arg) for arg in argv],
        env=env.environ(),
        cwd=env.root,
        stdin=stdin,
        stdout=stdout if stdout is not None else log_fh,
        stderr=log_fh,
    )
    env.processes.append(process)
    return process


def _write_config(env: RnsEnv, connect_to: RnsEnv | None, stamp_cost: float | None = None) -> None:
    stamps = []
    if stamp_cost is not None:
        stamps = [
            "[stamps]",
            f"  destination_cost = {stamp_cost}",
            f"  destination_value = {stamp_cost}",
            "",
        ]
    lines = [
        "[reticulum]",
        "  enable_transport = No",
        "  share_instance = Yes",
        f"  instance_name = {env.instance_name}",
        "  shared_instance_type = tcp",
        f"  shared_instance_port = {env.shared_instance_port}",
        f"  instance_control_port = {env.instance_control_port}",
        "  panic_on_interface_error = No",
        "",
        "[logging]",
        "  loglevel = 7",
        "",
        *stamps,
        "[interfaces]",
    ]
    if env.listen_port is not None:
        lines += [
            "  [[Test listener]]",
            "    type = TCPServerInterface",
            "    enabled = yes",
            "    listen_ip = 127.0.0.1",
            f"    listen_port = {env.listen_port}",
        ]
    if connect_to is not None:
        lines += [
            "  [[Test uplink]]",
            "    type = TCPClientInterface",
            "    enabled = yes",
            "    target_host = 127.0.0.1",
            f"    target_port = {connect_to.listen_port}",
        ]
    env.config_dir.mkdir(parents=True, exist_ok=True)
    (env.config_dir / "config").write_text("\n".join(lines) + "\n")


def _interface_up(env: RnsEnv, name_fragment: str) -> bool:
    result = subprocess.run(
        [str(RNSTATUS), "--config", str(env.config_dir), "-j"],
        env=env.environ(), cwd=env.root, capture_output=True, timeout=10,
    )
    if result.returncode != 0:
        return False
    try:
        status = json.loads(result.stdout)
    except ValueError:
        return False
    for interface in status.get("interfaces", []):
        if name_fragment in str(interface.get("name", "")) and interface.get("status"):
            return True
    return False


def start_shared_instance(tmp_path: Path, *, name: str = "rns", listen: bool = False,
                          connect_to: RnsEnv | None = None,
                          stamp_cost: float | None = None) -> RnsEnv:
    """Write a config and start `rnsd` on it; return once it accepts clients.

    With no keywords the instance has no interfaces. `listen=True` adds a
    TCP server interface another instance can join; `connect_to=other` joins
    `other` (which must have been started with `listen=True`).
    `stamp_cost` sets RNS's `[stamps] destination_cost` and
    `destination_value` for every process on this instance, so a new
    destination's stamp takes a fraction of a second instead of tens.
    """
    if connect_to is not None and connect_to.listen_port is None:
        raise HarnessError("connect_to needs an instance started with listen=True")

    root = Path(tmp_path) / name
    env = RnsEnv(
        name=name,
        root=root,
        config_dir=root / "rnsconfig",
        home=root / "home",
        instance_name=f"rnsblogtest-{uuid.uuid4().hex[:12]}",
        shared_instance_port=free_port(),
        instance_control_port=free_port(),
        listen_port=free_port() if listen else None,
    )
    env.home.mkdir(parents=True, exist_ok=True)
    env.work_dir.mkdir(parents=True, exist_ok=True)
    _write_config(env, connect_to, stamp_cost)

    process = run_command(env, [RNSD, "--config", env.config_dir], log_name="rnsd")
    log = lambda: env.read_log("rnsd")
    try:
        wait_until(lambda: port_open(env.shared_instance_port), STARTUP_TIMEOUT,
                   f"rnsd shared instance port on {name}", process, log)
        if env.listen_port is not None:
            wait_until(lambda: port_open(env.listen_port), STARTUP_TIMEOUT,
                       f"rnsd listener on {name}", process, log)
        if connect_to is not None:
            wait_until(lambda: _interface_up(env, "Test uplink"), STARTUP_TIMEOUT,
                       f"uplink from {name} to {connect_to.name}", process, log)
    except BaseException:
        env.stop()
        raise
    return env


def install_stamped_node(env: RnsEnv) -> Path:
    """Put the pre-stamped test node's stamp into `env`'s storage.

    Returns the identity file to start a node with. Its destination hash is
    `STAMPED_NODE_HASH`.
    """
    stamps_dir = env.config_dir / "storage" / "stamps"
    stamps_dir.mkdir(parents=True, exist_ok=True)
    stamp_name = f"{STAMPED_NODE_HASH.hex()}.dstamp"
    shutil.copyfile(STAMPED_NODE_DIR / stamp_name, stamps_dir / stamp_name)
    return STAMPED_NODE_IDENTITY


def run_server(env: RnsEnv, script: Path, *args: str) -> subprocess.Popen:
    """Run a Python server script attached to `env`.

    The script must print its destination hash hex as its first stdout line.
    Returns the process with `.destination_hash` (bytes) set.
    """
    log_name = f"{Path(script).stem}-{uuid.uuid4().hex[:6]}"
    process = run_command(env, [sys.executable, script, "--rnsconfig", env.config_dir, *args],
                          log_name=log_name, stdout=subprocess.PIPE)
    log = lambda: env.read_log(log_name)

    # readline() blocks, so read on a helper thread and wait with a timeout.
    lines: queue.Queue[bytes] = queue.Queue()
    threading.Thread(target=lambda: lines.put(process.stdout.readline()), daemon=True).start()
    try:
        first_line = lines.get(timeout=STARTUP_TIMEOUT).decode("utf-8").strip()
    except queue.Empty:
        raise HarnessError(f"{script} printed nothing within {STARTUP_TIMEOUT}s\n{log()}") from None
    if len(first_line) != RNS.Reticulum.TRUNCATED_HASHLENGTH // 8 * 2:
        raise HarnessError(f"{script} did not print a destination hash first, got {first_line!r}\n{log()}")
    process.destination_hash = bytes.fromhex(first_line)
    return process


def request(env: RnsEnv, dest_hash: bytes, path: str, data: dict | None,
            identity: RNS.Identity | None, timeout: float = 15, path_requests: int = 1,
            path_retry_after: float = 5) -> bytes:
    """Make one page request as a NomadNet browser would, from a new client.

    Like the browser it sends one path request; `path_requests` above 1 sends
    another every `path_retry_after` seconds while no path is known, like a
    user retrying.
    Runs in its own process because a process can attach to only one
    Reticulum instance. Raises `RequestFailed` naming the stage that failed.
    """
    token = uuid.uuid4().hex[:8]
    out_file = env.work_dir / f"response-{token}.bin"
    argv = [sys.executable, REQUEST_CLIENT, "--rnsconfig", env.config_dir,
            "--dest", dest_hash.hex(), "--path", path, "--out", out_file,
            "--timeout", str(timeout), "--path-requests", str(path_requests),
            "--path-retry-after", str(path_retry_after)]
    if data is not None:
        data_file = env.work_dir / f"data-{token}.json"
        data_file.write_text(json.dumps(data), encoding="utf-8")
        argv += ["--data-file", data_file]
    if identity is not None:
        identity_file = env.work_dir / f"identity-{token}"
        identity.to_file(str(identity_file))
        argv += ["--identity-file", identity_file]

    log_name = f"request-{token}"
    process = run_command(env, argv, log_name=log_name)
    try:
        returncode = process.wait(timeout=timeout + 15)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()
        raise RequestFailed("client hung", env.read_log(log_name))
    if returncode != 0:
        stage = REQUEST_EXIT_STAGES.get(returncode, f"exit code {returncode}")
        raise RequestFailed(stage, env.read_log(log_name))
    return out_file.read_bytes()
