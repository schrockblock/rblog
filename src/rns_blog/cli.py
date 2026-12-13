"""The `rns-blog` command."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from .config import (
    DEFAULT_CONFIG_DIR,
    Config,
    author_address,
    build_publisher,
    check_runnable,
    config_path,
    instance_lock,
    load_config,
    write_default_config,
)
from .errors import BlogError, ConfigError
from .store import Store


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="rns-blog",
        description="A small blog for a Reticulum node, written from a NomadNet client.",
    )
    parser.add_argument(
        "--config",
        metavar="DIR",
        default=str(DEFAULT_CONFIG_DIR),
        help="config directory (default: %(default)s)",
    )
    sub = parser.add_subparsers(dest="command", metavar="COMMAND")
    sub.add_parser("init", help="create the config directory, config, identity and database")
    sub.add_parser("rebuild", help="regenerate the published files from the database")
    sub.add_parser("address", help="print the address of the author screens")
    run = sub.add_parser("run", help="run the daemon in the foreground")
    run.add_argument(
        "--rnsconfig", metavar="DIR", default=None, help="Reticulum config directory"
    )
    return parser


def _create_identity(path: Path) -> None:
    import RNS

    # Create the file private first: to_file opens an existing file without
    # changing its mode, so the key is never readable by anyone else.
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    os.close(fd)
    try:
        if not RNS.Identity().to_file(str(path)):
            raise ConfigError(f"could not save the identity to {path}")
    except BaseException:
        path.unlink(missing_ok=True)
        raise


def _init(config_dir: Path) -> int:
    created = not config_dir.exists()
    config_dir.mkdir(parents=True, exist_ok=True)
    if created:
        config_dir.chmod(0o700)
    path = config_path(config_dir)
    if not path.exists():
        write_default_config(config_dir)
    config = load_config(config_dir)
    if not config.identity_path.exists():
        _create_identity(config.identity_path)
    Store(config.db_path).close()
    address = author_address(config)
    print(f"Config directory: {config_dir}")
    print(f"Author address:   {address}")
    print()
    print("Next steps:")
    print(f"  1. Edit {path} and add your identity hash to authors.")
    print("  2. In your page server's config, set page_refresh_interval = 1 under [node].")
    print("  3. Start the blog with `rns-blog run`, then open the address above in NomadNet.")
    return 0


def _rebuild(config: Config) -> int:
    with instance_lock(config):
        check_runnable(config)
        store = Store(config.db_path)
        try:
            build_publisher(config, store).rebuild()
            count = len(store.list_posts("published"))
        finally:
            store.close()
    print(f"Wrote {count} post{'' if count == 1 else 's'} and the index to {config.out_dir}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    if args.command is None:
        parser.print_help()
        return 2
    config_dir = Path(args.config).expanduser()
    try:
        if args.command == "init":
            return _init(config_dir)
        if args.command == "run":
            from . import daemon  # Task 8; imported late so the other commands work without it

            # The daemon loads and checks the config itself.
            return daemon.run(config_dir, args.rnsconfig) or 0
        config = load_config(config_dir)
        if args.command == "address":
            print(author_address(config))
            return 0
        # argparse accepts no other command, so this is "rebuild".
        return _rebuild(config)
    except (BlogError, OSError) as exc:
        print(f"rns-blog: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
