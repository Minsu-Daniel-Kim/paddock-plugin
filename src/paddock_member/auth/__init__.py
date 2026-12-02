"""Member login, consent and the Keychain token (member-agent §13.1; M4-11).

The rest of the client uses only these three (M4-12):
- `register(subparsers, origin=None)`: adds `login` and `logout` (each sets `func(args) -> int`).
- `read_token(origin) -> str | None`: the token for that API origin from the Keychain, read right before a request.
- `accepted_notice_version() -> int | None`: the data notice version the member accepted (`consent.json`).

Standard library only; no network.
"""

from __future__ import annotations

from paddock_member.auth import keychain
from paddock_member.auth.consent import accepted_notice_version
from paddock_member.auth.login import register

__all__ = ["accepted_notice_version", "read_token", "register"]


def read_token(origin: str) -> str | None:
    """The stored token for `origin`, or `None` (not logged in, or the Keychain could not be read)."""
    try:
        return keychain.read(origin)
    except keychain.KeychainError:
        return None
