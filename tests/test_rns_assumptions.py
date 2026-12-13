"""Confirm the RNS behaviour the design relies on, against real processes.

Each test starts a real `rnsd` shared instance, a real page server attached
to it (`servers/echo_node.py`) and a real client in its own process that
requests a page the way the NomadNet browser does. Nothing is faked.
"""

from pathlib import Path

import pytest
import RNS

from rns_harness import (STAMPED_NODE_HASH, install_stamped_node, request, run_server,
                         start_shared_instance)

pytestmark = pytest.mark.rns

ECHO_NODE = Path(__file__).resolve().parent / "servers" / "echo_node.py"
PAGE = "/page/index.mu"


def start_echo_node(env):
    """Start the echo node, not announcing, with an already-stamped identity."""
    identity_file = install_stamped_node(env)
    server = run_server(env, ECHO_NODE, "--identity", str(identity_file))
    assert server.destination_hash == STAMPED_NODE_HASH
    return server


@pytest.fixture
def start_instance(tmp_path):
    started = []

    def start(**kwargs):
        env = start_shared_instance(tmp_path, **kwargs)
        started.append(env)
        return env

    yield start
    for env in reversed(started):
        env.stop()


@pytest.fixture
def rns_env(start_instance):
    return start_instance()


def response_lines(response: bytes) -> list[str]:
    return response.decode("utf-8").split("\n")


def test_non_announcing_destination_is_reachable(rns_env):
    server = start_echo_node(rns_env)

    response = request(rns_env, server.destination_hash, PAGE, None, None)

    assert response == b"none\n0"


# The real topology: the blog daemon is a local client of the router's rnsd,
# and the author's client reaches it through another instance over a link
# between the two.


@pytest.mark.xfail(strict=True, reason=(
    "Known issue, RNS 1.6.2: the router forwards the first path request to its "
    "local clients, but drops the path response because it had no path entry "
    "when the request arrived (Transport.py path_request, pending_local_path_requests). "
    "See docs/verified-constraints.md."))
def test_non_announcing_destination_answers_first_path_request_from_another_instance(start_instance):
    router = start_instance(name="router", listen=True)
    author_side = start_instance(name="author-side", connect_to=router)
    server = start_echo_node(router)

    response = request(author_side, server.destination_hash, PAGE, None, None)

    assert response == b"none\n0"


@pytest.mark.slow  # waits out RNS's 45 s path request gate: about 52 s
def test_non_announcing_destination_answers_retried_path_request_from_another_instance(start_instance):
    # A retry inside RNS's 45 s path request gate (Transport.PATH_REQUEST_GATE_TIMEOUT)
    # is batched into the first and never leaves the author's instance, so
    # the retry is sent after it.
    router = start_instance(name="router", listen=True)
    author_side = start_instance(name="author-side", connect_to=router)
    server = start_echo_node(router)

    response = request(author_side, server.destination_hash, PAGE, None, None,
                       timeout=70, path_requests=2, path_retry_after=50)

    assert response == b"none\n0"


def test_announced_destination_answers_first_request_from_another_instance(start_instance):
    router = start_instance(name="router", listen=True)
    author_side = start_instance(name="author-side", connect_to=router)
    identity_file = install_stamped_node(router)
    server = run_server(router, ECHO_NODE, "--identity", str(identity_file), "--announce")

    response = request(author_side, server.destination_hash, PAGE, None, None)

    assert response == b"none\n0"


def test_identity_is_seen_by_handler(rns_env):
    server = start_echo_node(rns_env)
    author = RNS.Identity()

    response = request(rns_env, server.destination_hash, PAGE, None, author)

    assert response_lines(response)[0] == author.hash.hex()


def test_anonymous_request_has_no_identity(rns_env):
    server = start_echo_node(rns_env)

    response = request(rns_env, server.destination_hash, PAGE, {"field_body": "hello"}, None)

    assert response_lines(response) == ["none", "5"]


def test_large_field_arrives_intact(rns_env):
    server = start_echo_node(rns_env)

    response = request(rns_env, server.destination_hash, PAGE, {"field_body": "x" * 20000}, None)

    assert response_lines(response)[-1] == "20000"


def test_destination_hash_is_computable_without_reticulum(rns_env):
    # This test process never starts Reticulum; `rns-blog init` and
    # `rns-blog address` need the address without attaching to an instance.
    assert RNS.Reticulum.get_instance() is None
    identity = RNS.Identity()
    identity_file = rns_env.work_dir / "node-identity"
    identity.to_file(str(identity_file))

    expected = RNS.Destination.hash(identity, "nomadnetwork", "node")
    server = run_server(rns_env, ECHO_NODE, "--identity", str(identity_file))

    assert server.destination_hash == expected
    assert RNS.Reticulum.get_instance() is None
