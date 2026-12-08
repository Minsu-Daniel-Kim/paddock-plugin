"""Member login, consent and the Keychain token.

The rest of the client uses only these three:
- `register(subparsers, origin=None)`: adds `login`, `logout`, `whoami` and `devices` (each sets
  `func(args) -> int`).
- `read_token(origin) -> str | None`: the token for that API origin from the Keychain, read right before a request.
- `accepted_notice_version() -> int | None`: the data notice version of the sign-in record (`consent.json`), `None`
  before the first completed sign-in on this Mac.
- `delete_tokens(origin) -> bool`: after the account was deleted (`paddock account delete`), remove this Mac's
  Keychain items for that origin (the member token and a login's poll token).

and, for the first `paddock setup` (one question for the setup, with the data notice lines):
- `notice_lines() -> str`, `notice_digest() -> str`: the notice lines shown before the sign-in and their digest;
- `start_login(args, *, again, wait) -> int`: the browser sign-in (`device.start`; completing it is the member's OK to
  the notice), waiting up to `wait` seconds; `continue_login(*, again, wait) -> int` keeps waiting (`device.resume`).
  Both return 0 (logged in), `device.EXIT_PENDING` (3, still waiting) or another code (failed).

Standard library only; requests go through `paddock_member.api`.
"""

from __future__ import annotations

from paddock_member.auth import keychain
from paddock_member.auth.consent import accepted_notice_version

__all__ = ["EXIT_PENDING", "accepted_notice_version", "continue_login", "delete_tokens", "notice_digest",
           "notice_lines", "read_token", "register", "start_login"]

EXIT_PENDING = 3
"""`device.EXIT_PENDING`: the sign-in is still waiting (repeated here so callers need not import `device`)."""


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


def delete_tokens(origin: str) -> bool:
    """Remove the member token and the poll token items for `origin` from the Keychain. True when neither is left
    (removed or never there); False when the Keychain could not be changed."""
    ok = True
    for remove in (keychain.delete, keychain.delete_poll_token):
        try:
            remove(origin)
        except keychain.KeychainError:
            ok = False
    return ok


def notice_lines() -> str:
    from paddock_member.auth.login import notice_lines as lines

    return lines()


def notice_digest() -> str:
    from paddock_member.auth.notice import NOTICE_DIGEST

    return NOTICE_DIGEST


def start_login(args, *, again: str, wait: float) -> int:  # noqa: ANN001  argparse namespace
    """Start the browser sign-in and wait up to `wait` seconds (the first `paddock setup`, after the member's yes)."""
    import sys

    from paddock_member import api as api_mod
    from paddock_member.auth import device
    from paddock_member.inbox.commands import source_agent

    try:
        api = api_mod.Api()
    except api_mod.ApiError as e:
        print(f"paddock setup: the server address cannot be used ({e.kind}). Nothing was sent.", file=sys.stderr)
        return 1
    return device.start(api, wait=wait, source_agent=source_agent(), again=again, ask_handle=False)


def continue_login(*, again: str, wait: float) -> int:
    """Keep waiting for the login the first setup started."""
    import sys

    from paddock_member import api as api_mod
    from paddock_member.auth import device
    from paddock_member.inbox.commands import source_agent

    try:
        api = api_mod.Api()
    except api_mod.ApiError as e:
        print(f"paddock setup: the server address cannot be used ({e.kind}).", file=sys.stderr)
        return 1
    return device.resume(api, wait=wait, source_agent=source_agent(), again=again, ask_handle=False)
