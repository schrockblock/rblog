"""Reading and checking the config file."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from rns_blog.config import (
    DEFAULT_CONFIG_DIR,
    Config,
    check_runnable,
    load_config,
    write_default_config,
)
from rns_blog.errors import ConfigError, FileConflict
from rns_blog.publisher import Publisher
from rns_blog.store import Store

AUTHOR = "a" * 32


def write(config_dir: Path, text: str) -> None:
    config_dir.mkdir(parents=True, exist_ok=True)
    (config_dir / "config.toml").write_text(text, encoding="utf-8")


def load(tmp_path: Path, text: str) -> Config:
    write(tmp_path, text)
    return load_config(tmp_path)


def error_for(tmp_path: Path, text: str) -> str:
    with pytest.raises(ConfigError) as caught:
        load(tmp_path, text)
    return str(caught.value)


# --- loading -----------------------------------------------------------------


def test_defaults_match_spec(tmp_path):
    config = load(tmp_path, "")
    assert config.title == "My blog"
    assert config.authors == ()
    assert config.pages_dir == Path("~/.nomadnetwork/storage/pages").expanduser()
    assert config.blog_dir == "blog"
    assert config.home_link == ":/page/index.mu"
    assert config.cache_seconds == 300
    assert config.listing_delay == 90
    assert config.config_dir == tmp_path
    assert config.out_dir == config.pages_dir / "blog"
    assert config.db_path == tmp_path / "blog.db"
    assert config.identity_path == tmp_path / "identity"
    assert not hasattr(config, "announce")


def test_default_config_dir_is_dot_rns_blog():
    assert DEFAULT_CONFIG_DIR == Path("~/.rns-blog")


def test_values_are_read(tmp_path):
    config = load(
        tmp_path,
        f"""
title = "Field notes"
authors = ["{AUTHOR}"]
pages_dir = "{tmp_path / 'pages'}"
blog_dir = "notes"
home_link = ""
cache_seconds = 0
listing_delay = 5
""",
    )
    assert config.title == "Field notes"
    assert config.authors == (AUTHOR,)
    assert config.pages_dir == tmp_path / "pages"
    assert config.blog_dir == "notes"
    assert config.home_link == ""
    assert config.cache_seconds == 0
    assert config.listing_delay == 5
    assert config.out_dir == tmp_path / "pages" / "notes"


def test_tilde_expanded(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    config = load(tmp_path, 'pages_dir = "~/somewhere"')
    assert config.pages_dir == tmp_path / "home" / "somewhere"


def test_authors_normalised(tmp_path):
    config = load(
        tmp_path,
        'authors = ["<AAAAAAAA:aaaaaaaa aaaaaaaa aaaaaaaa>", "' + "B" * 32 + '"]',
    )
    assert config.authors == ("a" * 32, "b" * 32)


def test_missing_file_names_the_file(tmp_path):
    with pytest.raises(ConfigError) as caught:
        load_config(tmp_path)
    assert str(tmp_path / "config.toml") in str(caught.value)


def test_invalid_toml(tmp_path):
    message = error_for(tmp_path, "title = = broken")
    assert "config.toml" in message


@pytest.mark.parametrize(
    "line, key",
    [
        ("title = 5", "title"),
        ('authors = "abc"', "authors"),
        ("authors = [1]", "authors"),
        ("pages_dir = 3", "pages_dir"),
        ("blog_dir = 3", "blog_dir"),
        ("home_link = true", "home_link"),
        ('cache_seconds = "300"', "cache_seconds"),
        ("cache_seconds = true", "cache_seconds"),
        ("listing_delay = 1.5", "listing_delay"),
    ],
)
def test_wrong_type_names_the_key(tmp_path, line, key):
    assert key in error_for(tmp_path, line)


@pytest.mark.parametrize("value", ["", "a/b", "a\\b", ".hidden", "..", "."])
def test_bad_blog_dir_names_the_key(tmp_path, value):
    assert "blog_dir" in error_for(tmp_path, f'blog_dir = "{value}"'.replace("\\", "\\\\"))


@pytest.mark.parametrize(
    "value",
    ["my blog", "blög", "a:b", "a*b", "tab\\there", "a;b", "~blog", "a\\nb"],
)
def test_blog_dir_outside_the_plain_name_set_names_the_key(tmp_path, value):
    assert "blog_dir" in error_for(tmp_path, f'blog_dir = "{value}"')


@pytest.mark.parametrize("value", ["my-blog", "my_blog", "Blog.2026", "notes-2"])
def test_plain_blog_dir_is_accepted(tmp_path, value):
    assert load(tmp_path, f'blog_dir = "{value}"').blog_dir == value


@pytest.mark.parametrize(
    "value",
    [":/page/`index.mu", ":/page/in]dex.mu", ":/page/index.mu\\n", ":/page/index.mu\\r"],
    ids=["backtick", "bracket", "newline", "return"],
)
def test_home_link_that_would_break_the_link_names_the_key(tmp_path, value):
    assert "home_link" in error_for(tmp_path, f'home_link = "{value}"')


@pytest.mark.parametrize(
    "value", ["", "   ", "two\\nlines", "two\\rlines"],
    ids=["empty", "blank", "newline", "return"],
)
def test_bad_title_names_the_key(tmp_path, value):
    assert "title" in error_for(tmp_path, f'title = "{value}"')


def test_relative_pages_dir_names_the_key(tmp_path):
    message = error_for(tmp_path, 'pages_dir = "pages"')
    assert "pages_dir" in message
    assert "absolute" in message


def test_duplicate_authors_are_removed_in_order(tmp_path):
    config = load(
        tmp_path,
        f'authors = ["{"b" * 32}", "{AUTHOR}", "<{"B" * 32}>", "{AUTHOR}"]',
    )
    assert config.authors == ("b" * 32, AUTHOR)


@pytest.mark.parametrize("key", ["cache_seconds", "listing_delay"])
def test_negative_number_names_the_key(tmp_path, key):
    assert key in error_for(tmp_path, f"{key} = -1")


def test_bad_author_names_the_key(tmp_path):
    message = error_for(tmp_path, 'authors = ["aaaa"]')
    assert "authors" in message
    assert "aaaa" in message


@pytest.mark.parametrize("key", ["announce", "titel"])
def test_unknown_key_names_the_key(tmp_path, key):
    assert key in error_for(tmp_path, f"{key} = true")


def test_empty_authors_load(tmp_path):
    assert load(tmp_path, "authors = []").authors == ()


# --- the file init writes ----------------------------------------------------


def test_default_config_loads_with_defaults(tmp_path):
    path = write_default_config(tmp_path / "cfg")
    assert path == tmp_path / "cfg" / "config.toml"
    text = path.read_text(encoding="utf-8")
    for key in (
        "title",
        "authors",
        "pages_dir",
        "blog_dir",
        "home_link",
        "cache_seconds",
        "listing_delay",
    ):
        assert key in text
    assert "announce =" not in text
    config = load_config(tmp_path / "cfg")
    assert config.authors == ()
    assert config.cache_seconds == 300
    assert config.listing_delay == 90


def test_write_default_config_refuses_to_overwrite(tmp_path):
    write(tmp_path, 'title = "mine"')
    with pytest.raises(ConfigError) as caught:
        write_default_config(tmp_path)
    assert "config.toml" in str(caught.value)
    assert 'title = "mine"' in (tmp_path / "config.toml").read_text(encoding="utf-8")


# --- check_runnable ----------------------------------------------------------


def runnable(tmp_path: Path, **overrides) -> Config:
    pages = tmp_path / "pages"
    pages.mkdir(exist_ok=True)
    values = dict(
        config_dir=tmp_path / "cfg",
        title="T",
        authors=(AUTHOR,),
        pages_dir=pages,
        blog_dir="blog",
        home_link="",
        cache_seconds=300,
        listing_delay=90,
    )
    values.update(overrides)
    (tmp_path / "cfg").mkdir(exist_ok=True)
    return Config(**values)


def test_check_runnable_accepts_a_good_config(tmp_path):
    check_runnable(runnable(tmp_path))


def test_check_runnable_rejects_empty_authors(tmp_path):
    with pytest.raises(ConfigError) as caught:
        check_runnable(runnable(tmp_path, authors=()))
    assert "authors" in str(caught.value)


def test_check_runnable_rejects_missing_pages_dir(tmp_path):
    with pytest.raises(ConfigError) as caught:
        check_runnable(runnable(tmp_path, pages_dir=tmp_path / "nowhere"))
    assert "pages_dir" in str(caught.value)


def test_check_runnable_rejects_pages_dir_that_is_a_file(tmp_path):
    a_file = tmp_path / "file"
    a_file.write_text("x")
    with pytest.raises(ConfigError) as caught:
        check_runnable(runnable(tmp_path, pages_dir=a_file))
    assert "pages_dir" in str(caught.value)


@pytest.mark.skipif(os.geteuid() == 0, reason="root can write anywhere")
def test_check_runnable_rejects_unwritable_pages_dir(tmp_path):
    config = runnable(tmp_path)
    config.pages_dir.chmod(0o500)
    try:
        with pytest.raises(ConfigError) as caught:
            check_runnable(config)
    finally:
        config.pages_dir.chmod(0o700)
    assert "pages_dir" in str(caught.value)


def test_check_runnable_rejects_foreign_index(tmp_path):
    config = runnable(tmp_path)
    config.out_dir.mkdir()
    (config.out_dir / "index.mu").write_text("someone else's page")
    with pytest.raises(FileConflict) as caught:
        check_runnable(config)
    assert "index.mu" in str(caught.value)
    assert "blog_dir" in str(caught.value)


def test_check_runnable_accepts_index_it_wrote(tmp_path):
    config = runnable(tmp_path)
    store = Store(config.db_path)
    try:
        from rns_blog.config import build_publisher

        build_publisher(config, store).rebuild()
    finally:
        store.close()
    check_runnable(config)


def test_build_publisher_uses_the_config(tmp_path):
    from rns_blog.config import build_publisher

    config = runnable(tmp_path, title="Field notes", cache_seconds=7, home_link="")
    store = Store(config.db_path)
    try:
        publisher = build_publisher(config, store)
        assert isinstance(publisher, Publisher)
        publisher.rebuild()
    finally:
        store.close()
    index = (config.out_dir / "index.mu").read_text(encoding="utf-8")
    assert index.startswith("#!c=7\n")
    assert "Field notes" in index
