"""Member login, consent and the Keychain token.

The rest of the client uses only these three:
- `register(subparsers, origin=None)`: adds `login`, `logout`, `whoami` and `devices` (each sets
  `func(args) -> int`).
- `read_token(origin) -> str | None`: the token for that API origin from the Keychain, read right before a request.
- `accepted_notice_version() -> int | None`: the data notice version the member accepted (`consent.json`).
- `delete_tokens(origin) -> bool`: after the account was deleted (`paddock account delete`), remove this Mac's
  Keychain items for that origin (the member token and a login's poll token).

and, for the first `paddock setup` (one question for the notice and the setup):
- `notice_summary() -> str`, `notice_digest() -> str`: the data notice summary and the digest of summary + full;
- `login_with_words(words, args, *, again, wait) -> int`: the notice consent with the member's words, then the login
  (`device.start`), waiting up to `wait` seconds; `continue_login(*, again, wait) -> int` keeps waiting
  (`device.resume`). Both return 0 (logged in), `device.EXIT_PENDING` (3, still waiting) or another code (failed).

Standard library only; requests go through `paddock_member.api`.
"""

from __future__ import annotations

from paddock_member.auth import keychain
from paddock_member.auth.consent import accepted_notice_version

__all__ = ["EXIT_PENDING", "accepted_notice_version", "continue_login", "delete_tokens", "login_with_words",
           "notice_digest", "notice_summary", "read_token", "register"]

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


def notice_summary() -> str:
    from paddock_member.auth.notice import NOTICE_SUMMARY

    return NOTICE_SUMMARY


def notice_digest() -> str:
    from paddock_member.auth.notice import NOTICE_DIGEST

    return NOTICE_DIGEST


def login_with_words(words: str, args, *, again: str, wait: float) -> int:  # noqa: ANN001  argparse namespace
    """The member accepted the notice in their own words (checked and redacted as `paddock login --said` does): start
    the login and wait up to `wait` seconds. No request when the words are refused."""
    import sys

    from paddock_member import api as api_mod
    from paddock_member.auth import device, login
    from paddock_member.inbox.commands import source_agent

    consent, why = login.words_consent(words, device.NOTICE_DIGEST, args, prefix="paddock setup")
    if consent is None:
        print(why, file=sys.stderr)
        return 2
    try:
        api = api_mod.Api()
    except api_mod.ApiError as e:
        print(f"paddock setup: the server address cannot be used ({e.kind}). Nothing was sent.", file=sys.stderr)
        return 1
    return device.start(api, consent, wait=wait, source_agent=source_agent(), again=again, ask_handle=False)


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
