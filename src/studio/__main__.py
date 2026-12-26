"""Launch the studio server or hash an operator password."""

from __future__ import annotations

import argparse
import getpass
import sys

from src.config import get_settings
from src.studio.app import create_app
from src.studio.auth import assert_bind_allowed, hash_password, resolve_auth_material


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m src.studio", description="BablerMedia studio")
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("serve", help="Start the local studio UI")
    hash_cmd = sub.add_parser("hash-password", help="Print a scrypt hash for STUDIO_PASSWORD_HASH")
    hash_cmd.add_argument("--password", help="Password to hash; omit to prompt")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    command = args.command or "serve"
    if command == "hash-password":
        password = args.password or getpass.getpass("Studio password: ")
        print(hash_password(password))
        return 0
    settings = get_settings()
    try:
        resolve_auth_material(settings)
        assert_bind_allowed(settings)
    except RuntimeError as exc:
        print(exc, file=sys.stderr)
        return 1
    import uvicorn

    uvicorn.run(
        create_app(settings),
        host=settings.studio_host,
        port=settings.studio_port,
        log_level="info",
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
