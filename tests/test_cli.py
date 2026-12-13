"""The `rns-blog` command, driven through main() the way the shell does."""

from __future__ import annotations

import re
import stat
import sys
import types
from pathlib import Path

import pytest

import rns_blog
from rns_blog.cli import main
from rns_blog.config import build_publisher, instance_lock, load_config, write_default_config
from rns_blog.core import Blog
from rns_blog.store import Store

AUTHOR = "a" * 32


@pytest.fixture
def cfg(tmp_path) -> Path:
    return tmp_path / "cfg"


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch) -> Path:
    """No test may touch the real home directory."""
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    return home


def run(capsys, *argv: str) -> tuple[int, str, str]:
    code = main(list(argv))
    out, err = capsys.readouterr()
    return code, out, err


def init(capsys, cfg: Path) -> str:
    code, out, _ = run(capsys, "--config", str(cfg), "init")
    assert code == 0
    return out


def address_of(capsys, cfg: Path) -> str:
    code, out, _ = run(capsys, "--config", str(cfg), "address")
    assert code == 0
    return out.strip()


def set_config(cfg: Path, pages: Path) -> None:
    (cfg / "config.toml").write_text(
        f'authors = ["{AUTHOR}"]\npages_dir = "{pages}"\n', encoding="utf-8"
    )


def publish_a_post(cfg: Path) -> None:
    config = load_config(cfg)
    store = Store(config.db_path)
    try:
        blog = Blog(store, config.authors, output=build_publisher(config, store))
        draft = blog.create_draft(AUTHOR, "Hello", "first line")
        blog.publish(AUTHOR, draft.id, draft.revision)
    finally:
        store.close()


# --- init and address --------------------------------------------------------


def test_init_creates_files_and_prints_address(cfg, capsys):
    out = init(capsys, cfg)
    assert (cfg / "config.toml").is_file()
    assert (cfg / "identity").is_file()
    assert (cfg / "blog.db").is_file()
    printed = re.findall(r"\b[0-9a-f]{32}\b", out)
    assert len(printed) == 1
    assert printed[0] == address_of(capsys, cfg)
    assert re.fullmatch(r"[0-9a-f]{32}", address_of(capsys, cfg))
    assert "authors" in out  # next steps
    assert str(cfg / "config.toml") in out


def test_address_is_the_nomadnet_node_hash_of_the_identity(cfg, capsys):
    import RNS

    init(capsys, cfg)
    identity = RNS.Identity.from_file(str(cfg / "identity"))
    expected = RNS.Destination.hash(identity, "nomadnetwork", "node").hex()
    assert address_of(capsys, cfg) == expected
    assert expected != identity.hash.hex()


def test_init_twice_keeps_identity_and_config(cfg, capsys):
    first = init(capsys, cfg)
    identity = (cfg / "identity").read_bytes()
    (cfg / "config.toml").write_text('title = "edited"\n', encoding="utf-8")
    second = init(capsys, cfg)
    assert (cfg / "identity").read_bytes() == identity
    assert (cfg / "config.toml").read_text(encoding="utf-8") == 'title = "edited"\n'
    assert re.findall(r"\b[0-9a-f]{32}\b", first) == re.findall(r"\b[0-9a-f]{32}\b", second)


def test_init_makes_the_identity_private(cfg, capsys):
    init(capsys, cfg)
    assert stat.S_IMODE((cfg / "identity").stat().st_mode) == 0o600
    assert stat.S_IMODE(cfg.stat().st_mode) == 0o700


def test_init_uses_dot_rns_blog_in_home_by_default(home, capsys):
    code, out, _ = run(capsys, "init")
    assert code == 0
    assert (home / ".rns-blog" / "identity").is_file()
    assert (home / ".rns-blog" / "config.toml").is_file()
    assert str(home / ".rns-blog") in out


def test_init_does_not_start_reticulum(cfg, capsys, home):
    init(capsys, cfg)
    assert not (home / ".reticulum").exists()


def test_address_without_init_is_an_error(cfg, capsys):
    write_default_config(cfg)
    code, out, err = run(capsys, "--config", str(cfg), "address")
    assert code == 1
    assert out == ""
    assert err.startswith("rns-blog: ")
    assert "identity" in err


# --- rebuild -----------------------------------------------------------------


def test_rebuild_regenerates_deleted_files(cfg, tmp_path, capsys):
    init(capsys, cfg)
    pages = tmp_path / "pages"
    pages.mkdir()
    set_config(cfg, pages)
    publish_a_post(cfg)
    files = sorted(p.name for p in (pages / "blog").iterdir())
    assert files == ["hello.mu", "index.mu"]
    before = {p.name: p.read_text(encoding="utf-8") for p in (pages / "blog").iterdir()}
    for p in (pages / "blog").iterdir():
        p.unlink()
    code, out, err = run(capsys, "--config", str(cfg), "rebuild")
    assert code == 0, err
    assert "1 post" in out
    after = {p.name: p.read_text(encoding="utf-8") for p in (pages / "blog").iterdir()}
    assert after == before


@pytest.mark.parametrize("change", ["blog_dir", "pages_dir"])
def test_rebuild_after_the_folder_changed(cfg, tmp_path, capsys, change):
    """The config's folder changes after a post was published. A hand-made
    index.mu in the new folder stops `rebuild`, which changes nothing. Once
    it is moved away, `rebuild` takes the post out of the old folder and
    writes it to the new one."""
    init(capsys, cfg)
    pages = tmp_path / "pages"
    pages.mkdir()
    set_config(cfg, pages)
    publish_a_post(cfg)
    old = pages / "blog"
    old_files = {p.name: p.read_bytes() for p in old.iterdir()}
    if change == "blog_dir":
        new_pages, new = pages, pages / "notes"
        extra = 'blog_dir = "notes"\n'
    else:
        new_pages, new = tmp_path / "other-pages", tmp_path / "other-pages" / "blog"
        extra = ""
    new.mkdir(parents=True)
    set_config(cfg, new_pages)
    with open(cfg / "config.toml", "a", encoding="utf-8") as handle:
        handle.write(extra)
    (new / "index.mu").write_bytes(b"the node's own index\n")

    code, out, err = run(capsys, "--config", str(cfg), "rebuild")

    assert code == 1
    assert err.startswith("rns-blog: ") and err.count("\n") == 1, err
    assert str(new / "index.mu") in err
    assert (new / "index.mu").read_bytes() == b"the node's own index\n"
    assert {p.name: p.read_bytes() for p in old.iterdir()} == old_files

    (new / "index.mu").rename(tmp_path / "moved-index.mu")
    code, out, err = run(capsys, "--config", str(cfg), "rebuild")

    assert code == 0, err
    assert sorted(p.name for p in new.iterdir()) == ["hello.mu", "index.mu"]
    assert list(old.iterdir()) == []


def test_rebuild_refuses_while_another_rns_blog_uses_the_config_dir(cfg, tmp_path, capsys):
    init(capsys, cfg)
    pages = tmp_path / "pages"
    pages.mkdir()
    set_config(cfg, pages)

    with instance_lock(load_config(cfg)):
        code, out, err = run(capsys, "--config", str(cfg), "rebuild")

    assert code == 1
    assert err.startswith("rns-blog: ") and err.count("\n") == 1, err
    assert "another rns-blog" in err
    assert not (pages / "blog").exists()

    code, out, err = run(capsys, "--config", str(cfg), "rebuild")
    assert code == 0, err
    assert (pages / "blog" / "index.mu").is_file()


def test_rebuild_refuses_when_not_runnable(cfg, capsys):
    init(capsys, cfg)  # authors is empty
    code, out, err = run(capsys, "--config", str(cfg), "rebuild")
    assert code == 1
    assert "authors" in err


# --- errors and help ---------------------------------------------------------


def test_errors_exit_1_without_traceback(cfg, capsys):
    code, out, err = run(capsys, "--config", str(cfg), "rebuild")
    assert code == 1
    assert out == ""
    assert err.startswith("rns-blog: ")
    assert "config.toml" in err
    assert "Traceback" not in err
    assert err.count("\n") == 1


def test_no_subcommand_prints_help_and_returns_2(capsys):
    code, out, err = run(capsys)
    assert code == 2
    assert "init" in out and "rebuild" in out and "address" in out and "run" in out


def test_os_errors_exit_1_without_traceback(tmp_path, capsys):
    blocker = tmp_path / "blocker"
    blocker.write_text("a file, not a folder")
    code, out, err = run(capsys, "--config", str(blocker / "cfg"), "init")
    assert code == 1
    assert out == ""
    assert err.startswith("rns-blog: ")
    assert "Traceback" not in err
    assert err.count("\n") == 1


# --- run ---------------------------------------------------------------------


def fake_daemon(monkeypatch, result):
    calls = []

    def fake_run(config_dir, rnsconfig=None):
        calls.append((config_dir, rnsconfig))
        return result

    fake = types.SimpleNamespace(run=fake_run)
    monkeypatch.setitem(sys.modules, "rns_blog.daemon", fake)
    # Once the real module has been imported (by test_daemon), `from . import
    # daemon` finds it as an attribute of the package, so replace that too.
    monkeypatch.setattr(rns_blog, "daemon", fake, raising=False)
    return calls


def test_run_hands_the_config_dir_and_rnsconfig_to_the_daemon(cfg, tmp_path, capsys, monkeypatch):
    calls = fake_daemon(monkeypatch, 0)
    code, _, err = run(capsys, "--config", str(cfg), "run", "--rnsconfig", str(tmp_path / "rns"))
    assert code == 0, err
    assert calls == [(cfg, str(tmp_path / "rns"))]
    assert isinstance(calls[0][0], Path)


def test_run_without_rnsconfig_passes_none(cfg, capsys, monkeypatch):
    calls = fake_daemon(monkeypatch, 0)
    run(capsys, "--config", str(cfg), "run")
    assert calls == [(cfg, None)]


def test_run_expands_tilde_in_the_config_dir(home, capsys, monkeypatch):
    calls = fake_daemon(monkeypatch, 0)
    run(capsys, "run")
    assert calls == [(home / ".rns-blog", None)]


@pytest.mark.parametrize("result, expected", [(None, 0), (0, 0), (3, 3)])
def test_run_returns_the_daemons_result(cfg, capsys, monkeypatch, result, expected):
    fake_daemon(monkeypatch, result)
    code, _, _ = run(capsys, "--config", str(cfg), "run")
    assert code == expected


def test_run_leaves_config_checks_to_the_daemon(cfg, capsys, monkeypatch):
    # No config file exists; the CLI must not complain before the daemon is called.
    calls = fake_daemon(monkeypatch, 0)
    code, _, err = run(capsys, "--config", str(cfg), "run")
    assert code == 0, err
    assert len(calls) == 1

