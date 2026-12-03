"""Member login, consent and the Keychain token.

The rest of the client uses only these three:
- `register(subparsers, origin=None)`: adds `login`, `logout`, `whoami` and `devices` (each sets
  `func(args) -> int`).
- `read_token(origin) -> str | None`: the token for that API origin from the Keychain, read right before a request.
- `accepted_notice_version() -> int | None`: the data notice version the member accepted (`consent.json`).

Standard library only; requests go through `paddock_member.api`.
"""

from __future__ import annotations

from paddock_member.auth import keychain
from paddock_member.auth.consent import accepted_notice_version

__all__ = ["accepted_notice_version", "read_token", "register"]


def register(subparsers, origin=None) -> None:  # noqa: ANN001  argparse's private subparsers type
    from paddock_member.auth import account, login

    login.register(subparsers, origin=origin)
    account.register(subparsers)


def read_token(origin: str) -> str | None:
    """The stored token for `origin`, or `None` (not logged in, or the Keychain could not be read)."""
    try:
        return keychain.read(origin)
    except keychain.KeychainError:
        return None
