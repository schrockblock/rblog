"""The config file, and the checks that say whether the daemon can run."""

from __future__ import annotations

import fcntl
import os
import re
import tomllib
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from .core import normalise_author
from .errors import BlogError, ConfigError
from .publisher import Publisher
from .store import Store

DEFAULT_CONFIG_DIR = Path("~/.rns-blog")
CONFIG_NAME = "config.toml"
LOCK_NAME = "lock"

_BLOG_DIR = re.compile(r"[A-Za-z0-9._-]+")

DEFAULT_TITLE = "My blog"
DEFAULT_PAGES_DIR = "~/.nomadnetwork/storage/pages"
DEFAULT_BLOG_DIR = "blog"
DEFAULT_HOME_LINK = ":/page/index.mu"
DEFAULT_CACHE_SECONDS = 300
DEFAULT_LISTING_DELAY = 90

_KEYS = {
    "title",
    "authors",
    "pages_dir",
    "blog_dir",
    "home_link",
    "cache_seconds",
    "listing_delay",
}

DEFAULT_CONFIG_TEXT = f"""\
# rns-blog configuration.

# The blog's name. Shown on the public index and used as the announce name.
title = "{DEFAULT_TITLE}"

# Identity hashes of the people allowed to write. Add yours before running,
# for example: authors = ["0123456789abcdef0123456789abcdef"]
# Pasting <...> or colon-separated hashes is fine.
authors = []

# The page server's pages folder. NomadNet uses ~/.nomadnetwork/storage/pages.
# It must exist and be writable.
pages_dir = "{DEFAULT_PAGES_DIR}"

# The folder inside pages_dir that rns-blog writes to. A plain name of
# letters, digits, ".", "-" and "_", not starting with a dot. Changing it,
# or pages_dir, after publishing moves the blog: at the next start rns-blog
# removes its own pages from the old folder and writes them to the new one.
blog_dir = "{DEFAULT_BLOG_DIR}"

# Where the "back" link on the public index points. Empty to leave it out.
home_link = "{DEFAULT_HOME_LINK}"

# How long, in seconds, a visitor's browser may cache a public page.
cache_seconds = {DEFAULT_CACHE_SECONDS}

# Seconds between publishing a post and listing it on the index. It covers
# the page server's rescan of its pages folder (page_refresh_interval).
listing_delay = {DEFAULT_LISTING_DELAY}
"""


@dataclass(frozen=True)
class Config:
    config_dir: Path
    title: str
    authors: tuple[str, ...]
    pages_dir: Path
    blog_dir: str
    home_link: str
    cache_seconds: int
    listing_delay: int

    @property
    def out_dir(self) -> Path:
        return self.pages_dir / self.blog_dir

    @property
    def db_path(self) -> Path:
        return self.config_dir / "blog.db"

    @property
    def identity_path(self) -> Path:
        return self.config_dir / "identity"


def config_path(config_dir: Path) -> Path:
    return Path(config_dir).expanduser() / CONFIG_NAME


def _text(raw: dict, key: str, default: str) -> str:
    value = raw.get(key, default)
    if not isinstance(value, str):
        raise ConfigError(f"{key} must be text, not {type(value).__name__}")
    return value


def _seconds(raw: dict, key: str, default: int) -> int:
    value = raw.get(key, default)
    if isinstance(value, bool) or not isinstance(value, int):
        raise ConfigError(f"{key} must be a whole number of seconds")
    if value < 0:
        raise ConfigError(f"{key} must not be negative, got {value}")
    return value


def load_config(config_dir: Path) -> Config:
    config_dir = Path(config_dir).expanduser()
    path = config_dir / CONFIG_NAME
    try:
        with open(path, "rb") as handle:
            raw = tomllib.load(handle)
    except FileNotFoundError:
        raise ConfigError(
            f"no config file at {path}; run `rns-blog init` to create one"
        ) from None
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"{path} is not valid TOML: {exc}") from None
    except OSError as exc:
        raise ConfigError(f"cannot read {path}: {exc.strerror or exc}") from None

    unknown = sorted(set(raw) - _KEYS)
    if unknown:
        raise ConfigError(
            f"unknown key {unknown[0]!r} in {path}; the keys are: "
            + ", ".join(sorted(_KEYS))
        )

    title = _text(raw, "title", DEFAULT_TITLE)
    if not title.strip() or "\n" in title or "\r" in title:
        raise ConfigError(f"title must be one line of text, not empty; got {title!r}")

    pages_text = _text(raw, "pages_dir", DEFAULT_PAGES_DIR)
    pages_dir = Path(pages_text).expanduser()
    if not pages_dir.is_absolute():
        raise ConfigError(
            f"pages_dir must be an absolute path (it may start with ~); got {pages_text!r}"
        )

    # The link label and target end at a backtick or `]`, and micron is
    # read one line at a time.
    home_link = _text(raw, "home_link", DEFAULT_HOME_LINK)
    if any(c in home_link for c in "`]\n\r"):
        raise ConfigError(
            f"home_link must not contain a backtick, ] or a line break; got {home_link!r}"
        )

    blog_dir = _text(raw, "blog_dir", DEFAULT_BLOG_DIR)
    if not _BLOG_DIR.fullmatch(blog_dir) or blog_dir.startswith("."):
        raise ConfigError(
            "blog_dir must be a plain folder name of letters, digits, '.', '-' "
            f"and '_', not starting with a dot; got {blog_dir!r}"
        )

    cache_seconds = _seconds(raw, "cache_seconds", DEFAULT_CACHE_SECONDS)
    listing_delay = _seconds(raw, "listing_delay", DEFAULT_LISTING_DELAY)

    authors_raw = raw.get("authors", [])
    if not isinstance(authors_raw, list) or not all(
        isinstance(a, str) for a in authors_raw
    ):
        raise ConfigError("authors must be a list of identity hashes in quotes")
    authors = []
    for entry in authors_raw:
        try:
            author = normalise_author(entry)
        except BlogError:
            raise ConfigError(
                f"authors: {entry!r} is not an identity hash (32 hex characters)"
            ) from None
        if author not in authors:
            authors.append(author)

    return Config(
        config_dir=config_dir,
        title=title,
        authors=tuple(authors),
        pages_dir=pages_dir,
        blog_dir=blog_dir,
        home_link=home_link,
        cache_seconds=cache_seconds,
        listing_delay=listing_delay,
    )


def write_default_config(config_dir: Path) -> Path:
    config_dir = Path(config_dir).expanduser()
    path = config_dir / CONFIG_NAME
    config_dir.mkdir(parents=True, exist_ok=True)
    try:
        with open(path, "x", encoding="utf-8") as handle:
            handle.write(DEFAULT_CONFIG_TEXT)
    except FileExistsError:
        raise ConfigError(f"{path} already exists; not overwriting it") from None
    return path


def build_publisher(config: Config, store: Store) -> Publisher:
    return Publisher(
        store,
        config.out_dir,
        title=config.title,
        home_link=config.home_link,
        cache_seconds=config.cache_seconds,
        listing_delay=config.listing_delay,
        blog_dir=config.blog_dir,
    )


def check_runnable(config: Config) -> None:
    """Raise ConfigError (or FileConflict) if the daemon could not publish."""
    if not config.authors:
        raise ConfigError(
            f"authors is empty; add your identity hash to {config_path(config.config_dir)}"
        )
    pages = config.pages_dir
    if not pages.is_dir():
        raise ConfigError(f"pages_dir {pages} does not exist or is not a folder")
    if not os.access(pages, os.W_OK | os.X_OK):
        raise ConfigError(f"pages_dir {pages} is not writable")
    store = Store(config.db_path)
    try:
        build_publisher(config, store).check_folder()
    finally:
        store.close()


@contextmanager
def instance_lock(config: Config):
    """Hold an advisory lock on a file in the config directory for as long
    as the block runs, so one `run` or `rebuild` at a time uses a config
    directory. Raises ConfigError at once if another holds it. The lock goes
    with the process, so a daemon that is killed leaves nothing to clean
    up."""
    path = config.config_dir / LOCK_NAME
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ConfigError(
                f"another rns-blog (a running daemon or a rebuild) is using "
                f"{config.config_dir}; stop it first"
            ) from None
        yield
    finally:
        os.close(fd)


def author_address(config: Config) -> str:
    """The author-screen address: the hash of the `nomadnetwork.node`
    destination for the daemon's identity. Needs no running Reticulum."""
    import RNS

    path = config.identity_path
    if not path.is_file():
        raise ConfigError(f"no identity at {path}; run `rns-blog init`")
    identity = RNS.Identity.from_file(str(path))
    if identity is None:
        raise ConfigError(f"{path} is not a valid identity file")
    return RNS.Destination.hash(identity, "nomadnetwork", "node").hex()
