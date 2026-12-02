"""The member token in the macOS Keychain, through the built-in `/usr/bin/security` ([020.7], member-agent §13.1).

Item: generic password, service `SERVICE` (`paddock`), account = the API origin's host (`account_for`).

The token never appears in any process's arguments (Codex P0-9). Writing uses `security -i` (interactive mode) and
sends the one `add-generic-password ... -w <token>` command on its standard input, so the only argv is
`/usr/bin/security -i` (checked on macOS 27.2 by MBR-09's `ps -o args` recording). Reading uses
`find-generic-password -w`, which prints the password on the pipe to this process. Because the command line is
parsed by `security`, the token, account and keychain path are checked against strict patterns first: nothing
else can ride along on that line.

`KEYCHAIN_ENV` names a keychain file to use instead of the default (login) keychain; tests point it at a
throw-away keychain. The file must exist: `security` silently falls back to the default keychain for a path that
does not exist (seen on macOS 27.2), so a missing file is refused here.

Errors are `KeychainError` with a code only; `security`'s own output is never shown (it can name the keychain path,
never the password, but nothing here passes it on).
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from urllib.parse import urlsplit

__all__ = [
    "KEYCHAIN_ENV",
    "SECURITY",
    "SERVICE",
    "TOKEN_PATTERN",
    "KeychainError",
    "account_for",
    "delete",
    "read",
    "store",
    "valid_token",
]

SECURITY = "/usr/bin/security"
SERVICE = "paddock"
KEYCHAIN_ENV = "PADDOCK_KEYCHAIN_FILE"
TOKEN_PATTERN = re.compile(r"pdt_[A-Za-z0-9_\-]{43}")
"""`pdt_` + `secrets.token_urlsafe(32)` (security-data §12.5)."""

_ACCOUNT = re.compile(r"[a-z0-9.\-]+(:[0-9]{1,5})?")
_KEYCHAIN_PATH = re.compile(r"/[^\"\n\r\\]+")
_NOT_FOUND = 44  # errSecItemNotFound as `security`'s exit status


class KeychainError(Exception):
    """A Keychain failure, as a code (`unsupported_platform`, `keychain_missing`, `keychain_failed`, ...)."""


def valid_token(token: str) -> bool:
    return TOKEN_PATTERN.fullmatch(token) is not None


def account_for(origin: str) -> str:
    """The account of an origin: its host, with the port when one is given (`api.example.com`, `localhost:8000`)."""
    parts = urlsplit(origin)
    host = (parts.hostname or "").lower()
    account = f"{host}:{parts.port}" if parts.port else host
    if parts.scheme not in ("https", "http") or not _ACCOUNT.fullmatch(account) or parts.username or parts.password:
        raise KeychainError("invalid_origin")
    return account


def _keychain_args() -> list[str]:
    path = os.environ.get(KEYCHAIN_ENV)
    if not path:
        return []
    if not _KEYCHAIN_PATH.fullmatch(path) or not os.path.isfile(path):
        raise KeychainError("keychain_missing")
    return [path]


def _security(args: list[str], *, stdin: str | None = None) -> subprocess.CompletedProcess[str]:
    if sys.platform != "darwin":
        raise KeychainError("unsupported_platform")
    try:
        return subprocess.run([SECURITY, *args], input=stdin, capture_output=True, text=True, timeout=30, check=False)
    except (OSError, subprocess.SubprocessError):
        raise KeychainError("keychain_failed") from None


def store(origin: str, token: str) -> None:
    """Add or replace (`-U`) the item. The token goes on `security -i`'s standard input, never in an argument."""
    if not valid_token(token):
        raise KeychainError("invalid_token")
    account = account_for(origin)
    keychain = "".join(f' "{p}"' for p in _keychain_args())
    line = f"add-generic-password -U -a {account} -s {SERVICE} -w {token}{keychain}\n"
    done = _security(["-i"], stdin=line)
    # In interactive mode a failed command prints `<command>: returned <status>`; the exit status alone can be 0.
    if done.returncode != 0 or "returned" in done.stdout + done.stderr:
        raise KeychainError("keychain_failed")


def read(origin: str) -> str | None:
    """The stored token, or `None` when there is no item (or the stored value is not a token)."""
    done = _security(["find-generic-password", "-s", SERVICE, "-a", account_for(origin), "-w", *_keychain_args()])
    if done.returncode == _NOT_FOUND:
        return None
    if done.returncode != 0:
        raise KeychainError("keychain_failed")
    token = done.stdout.strip()
    return token if valid_token(token) else None


def delete(origin: str) -> bool:
    """Delete the item; `False` when there was none."""
    done = _security(["delete-generic-password", "-s", SERVICE, "-a", account_for(origin), *_keychain_args()])
    if done.returncode == _NOT_FOUND:
        return False
    if done.returncode != 0:
        raise KeychainError("keychain_failed")
    return True
