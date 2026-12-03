"""The member token (and, during a login, the login's poll token) in the macOS Keychain, through the built-in
`/usr/bin/security`.

Items: generic passwords, account = the API origin's host (`account_for`):
- service `SERVICE` (`paddock`): the member token `pdt_...` (`store`, `read`, `delete`);
- service `LOGIN_SERVICE` (`paddock-login`): the poll token `plt_...` of a login in progress, kept from right after
  `login/start` until the login ends, so `paddock login --continue` can resume it (`store_poll_token`,
  `read_poll_token`, `delete_poll_token`). It is a credential while it lives.

The token never appears in any process's arguments. Writing uses `security -i` (interactive mode) and
sends the one `add-generic-password ... -w <token>` command on its standard input, so the only argv is
`/usr/bin/security -i` (checked on macOS 27.2 with a `ps -o args` recording). Reading uses
`find-generic-password -w`, which prints the password on the pipe to this process. Because the command line is
parsed by `security`, the token, account and keychain path are checked against strict patterns first: nothing
else can ride along on that line.

`KEYCHAIN_ENV` names a keychain file to use instead of the default (login) keychain, in a development build only
(`paddock_member.api.BUILD != "release"`); tests point it at a throw-away keychain. A release build refuses to work
while it is set (`keychain_env_not_allowed`) rather than use either keychain: no environment variable moves the
member's token. The file must exist: `security` silently falls back to the default keychain for a path that does not
exist (seen on macOS 27.2), so a missing file is refused here.

Every `security` child is tracked while it runs, so a caller with a hard deadline (the inbox hook, `inbox/live.py`)
can end it with `stop_running()` instead of leaving it behind when the hook exits.

Errors are `KeychainError` with a code only; `security`'s own output is never shown (it can name the keychain path,
never the password, but nothing here passes it on).
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import threading
from urllib.parse import urlsplit

__all__ = [
    "KEYCHAIN_ENV",
    "LOGIN_SERVICE",
    "POLL_TOKEN_PATTERN",
    "SECURITY",
    "SERVICE",
    "TOKEN_PATTERN",
    "KeychainError",
    "account_for",
    "delete",
    "delete_poll_token",
    "read",
    "read_poll_token",
    "stop_running",
    "store",
    "store_poll_token",
    "valid_poll_token",
    "valid_token",
]

SECURITY = "/usr/bin/security"
SERVICE = "paddock"
LOGIN_SERVICE = "paddock-login"
KEYCHAIN_ENV = "PADDOCK_KEYCHAIN_FILE"
TOKEN_PATTERN = re.compile(r"pdt_[A-Za-z0-9_\-]{43}")
"""`pdt_` + `secrets.token_urlsafe(32)`."""
POLL_TOKEN_PATTERN = re.compile(r"plt_[A-Za-z0-9_\-]{16,86}")
"""`plt_` + `secrets.token_urlsafe(16)` (22 characters) on today's server; up to 64 random bytes accepted."""

_ACCOUNT = re.compile(r"[a-z0-9.\-]+(:[0-9]{1,5})?")
_KEYCHAIN_PATH = re.compile(r"/[^\"\n\r\\]+")
_NOT_FOUND = 44  # errSecItemNotFound as `security`'s exit status


class KeychainError(Exception):
    """A Keychain failure, as a code (`unsupported_platform`, `keychain_missing`, `keychain_failed`, ...)."""


def valid_token(token: str) -> bool:
    return isinstance(token, str) and TOKEN_PATTERN.fullmatch(token) is not None


def valid_poll_token(value: str) -> bool:
    return isinstance(value, str) and POLL_TOKEN_PATTERN.fullmatch(value) is not None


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
    from .. import api
    if api.BUILD == "release":
        raise KeychainError("keychain_env_not_allowed")
    if not _KEYCHAIN_PATH.fullmatch(path) or not os.path.isfile(path):
        raise KeychainError("keychain_missing")
    return [path]


_RUNNING: set[subprocess.Popen[str]] = set()
_RUNNING_LOCK = threading.Lock()


def _security(args: list[str], *, stdin: str | None = None) -> subprocess.CompletedProcess[str]:
    if sys.platform != "darwin":
        raise KeychainError("unsupported_platform")
    try:
        proc = subprocess.Popen([SECURITY, *args], stdin=subprocess.PIPE if stdin is not None else subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    except OSError:
        raise KeychainError("keychain_failed") from None
    with _RUNNING_LOCK:
        _RUNNING.add(proc)
    try:
        out, err = proc.communicate(stdin, timeout=30)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.communicate()
        raise KeychainError("keychain_failed") from None
    except (OSError, subprocess.SubprocessError):
        raise KeychainError("keychain_failed") from None
    finally:
        with _RUNNING_LOCK:
            _RUNNING.discard(proc)
    return subprocess.CompletedProcess(proc.args, proc.returncode, out, err)


def stop_running() -> int:
    """Kill and reap every `security` child still running (a caller's deadline passed). Returns how many."""
    with _RUNNING_LOCK:
        procs = list(_RUNNING)
    for proc in procs:
        try:
            proc.kill()
            proc.wait(timeout=1)
        except (OSError, subprocess.SubprocessError):
            pass
    return len(procs)


def _store(service: str, origin: str, value: str) -> None:
    """Add or replace (`-U`) the item. The value goes on `security -i`'s standard input, never in an argument; the
    caller has checked it against a strict pattern (nothing else can ride along on that command line)."""
    account = account_for(origin)
    keychain = "".join(f' "{p}"' for p in _keychain_args())
    line = f"add-generic-password -U -a {account} -s {service} -w {value}{keychain}\n"
    done = _security(["-i"], stdin=line)
    # In interactive mode a failed command prints `<command>: returned <status>`; the exit status alone can be 0.
    if done.returncode != 0 or "returned" in done.stdout + done.stderr:
        raise KeychainError("keychain_failed")


def _read(service: str, origin: str) -> str | None:
    done = _security(["find-generic-password", "-s", service, "-a", account_for(origin), "-w", *_keychain_args()])
    if done.returncode == _NOT_FOUND:
        return None
    if done.returncode != 0:
        raise KeychainError("keychain_failed")
    return done.stdout.strip()


def _delete(service: str, origin: str) -> bool:
    done = _security(["delete-generic-password", "-s", service, "-a", account_for(origin), *_keychain_args()])
    if done.returncode == _NOT_FOUND:
        return False
    if done.returncode != 0:
        raise KeychainError("keychain_failed")
    return True


def store(origin: str, token: str) -> None:
    """Add or replace the member token. An existing item stays as it was when this fails."""
    if not valid_token(token):
        raise KeychainError("invalid_token")
    _store(SERVICE, origin, token)


def read(origin: str) -> str | None:
    """The stored token, or `None` when there is no item (or the stored value is not a token)."""
    token = _read(SERVICE, origin)
    return token if token is not None and valid_token(token) else None


def delete(origin: str) -> bool:
    """Delete the item; `False` when there was none."""
    return _delete(SERVICE, origin)


def store_poll_token(origin: str, poll_token: str) -> None:
    """Keep the poll token of the login in progress (replaces an earlier one)."""
    if not valid_poll_token(poll_token):
        raise KeychainError("invalid_poll_token")
    _store(LOGIN_SERVICE, origin, poll_token)


def read_poll_token(origin: str) -> str | None:
    value = _read(LOGIN_SERVICE, origin)
    return value if value is not None and valid_poll_token(value) else None


def delete_poll_token(origin: str) -> bool:
    return _delete(LOGIN_SERVICE, origin)
