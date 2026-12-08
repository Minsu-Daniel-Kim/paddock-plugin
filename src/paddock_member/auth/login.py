"""`paddock login` and `paddock logout`.

login (the Paddock server's login, `device.py`):
1. The data notice lines (`notice.NOTICE_LINES`: what is never sent, that switched-off folders are skipped, that only
   what the member approves is shared, and the SECURITY.md link) are printed. There is no agreement step: completing the
   sign-in in the browser is the member's OK, like common developer CLIs.
   `paddock login --show-notice` prints the whole notice (`notice.NOTICE_TEXT`) and starts nothing.
2. `device.start`: the server's code and URL are shown (the browser opens for an `https` URL) and the login is
   awaited; at a terminal until the code expires, without one the run ends right away and `paddock login --continue`
   waits (about 100 seconds per run, `--wait`).
3. On success the token is in the Keychain only and `consent.json` records the sign-in: only from then on does the
   collector read anything on this Mac.

The options of the v0.2.3 agreement step (`--notice-digest`, `--said`, `--said-stdin`, `--full`) are still accepted so
an older instruction does not fail, and ignored: no words are kept or sent.

`paddock login` is the only way in: a token is never taken from an argument or from standard input. One given as an
argument is refused without being repeated, and nothing is sent.

logout: `POST /v1/auth/logout` (the server revokes this Mac's token), then the Keychain item, the login in progress
and the local Paddock inbox files are removed. When the server cannot be reached, the Keychain item is removed anyway
and the member is told to revoke it with `paddock devices`.

Nothing here prints a token or a poll token, puts one in an exception or writes it anywhere but the Keychain.
Standard library only; the network is `paddock_member.api`.
"""

from __future__ import annotations

import argparse
import errno
import os
import sys
from collections.abc import Callable

from paddock_member.auth import keychain
from paddock_member.auth.notice import NOTICE_LINES, NOTICE_TEXT

__all__ = ["NOTICE_HEADER", "TTY_PATH", "Tty", "logout", "member_terminal", "notice_lines", "open_tty", "register"]

TTY_PATH = "/dev/tty"
# The agents' tool-shell markers of the inbox commands, plus Gemini CLI's documented one: its `run_shell_command` sets
# `GEMINI_CLI=1` in the command's environment (geminicli.com/docs/tools/shell, "Environment variables"). Antigravity
# documents no such variable; there only the missing terminal applies.
GEMINI_CLI_MARKER = "GEMINI_CLI"
WAIT_MAX_S = 900

OriginSource = str | Callable[[], str]


class Tty:
    """The controlling terminal, by file descriptor."""

    def __init__(self, fd: int) -> None:
        self.fd = fd

    def write(self, text: str) -> None:
        data = text.encode("utf-8")
        while data:
            data = data[os.write(self.fd, data):]

    def readline(self) -> str:
        chunks = bytearray()
        while True:
            byte = os.read(self.fd, 1)
            if not byte or byte == b"\n":
                return chunks.decode("utf-8", "replace").rstrip("\r")
            chunks += byte

    def close(self) -> None:
        os.close(self.fd)


def open_tty() -> Tty | None:
    try:
        fd = os.open(TTY_PATH, os.O_RDWR | os.O_NOCTTY)
    except OSError as exc:
        if exc.errno in (errno.ENXIO, errno.ENOENT, errno.ENODEV, errno.EACCES, errno.EPERM, errno.ENOTTY):
            return None
        raise
    if not os.isatty(fd):
        os.close(fd)
        return None
    return Tty(fd)


def _in_agent_shell() -> bool:
    from paddock_member.inbox.commands import AGENT_ENV_MARKERS

    return any(os.environ.get(k) for k in (*AGENT_ENV_MARKERS, GEMINI_CLI_MARKER))


def member_terminal() -> Tty | None:
    """The member's own terminal, or None inside an agent's tool shell (no `/dev/tty` there, and the agents' shell
    markers as a second check: an agent tool that runs commands in a pseudo-terminal could type into it)."""
    if _in_agent_shell():
        return None
    return open_tty()


def _say(text: str) -> None:
    print(text, file=sys.stderr)


# ------------------------------------------------------------------------------------------ server login


NOTICE_HEADER = "Signing in means you are OK with how Paddock handles your data:"
WORDS_STDIN_MAX = 10_000


def notice_lines() -> str:
    """What `paddock login` and the first `paddock setup` show before the sign-in: a header and the notice lines."""
    return NOTICE_HEADER + "\n" + NOTICE_LINES


def show_notice() -> int:
    """`--show-notice`: the whole data notice (stdout). No request."""
    sys.stdout.write(NOTICE_TEXT)
    sys.stdout.flush()
    return 0


def _server_login(args: argparse.Namespace) -> int:
    from paddock_member import api as api_mod
    from paddock_member.auth import device
    from paddock_member.inbox.commands import source_agent

    wait = None if args.wait is None else float(max(0, min(args.wait, WAIT_MAX_S)))
    label = None
    if args.label is not None:
        label, why = device.check_label(args.label)
        if label is None:
            _say(f"paddock login: {why} Nothing was sent.")
            return 2
    if args.continue_:
        if args.label is not None:
            _say("paddock login --continue: the login already started; run --continue with no option but --wait.")
            return 2
        try:
            api = api_mod.Api()
        except api_mod.ApiError as e:
            _say(f"paddock login: the server address cannot be used ({e.kind}).")
            return 1
        tty = member_terminal()
        try:
            return device.resume(api, wait=wait if wait is not None else (None if tty else device.CONTINUE_WAIT_S),
                                 tty=tty, source_agent=source_agent())
        finally:
            if tty is not None:
                tty.close()
    tty = member_terminal()
    try:
        try:
            api = api_mod.Api()
        except api_mod.ApiError as e:
            _say(f"paddock login: the server address cannot be used ({e.kind}).")
            return 1
        print(notice_lines(), flush=True)
        if wait is None:
            wait = None if tty is not None else 0
        return device.start(api, wait=wait, tty=tty, source_agent=source_agent(), label=label)
    finally:
        if tty is not None:
            tty.close()


# ------------------------------------------------------------------------------------------------- logout

REVOKE_FAILED = "the server could not revoke it: revoke it again with `paddock devices`"


def logout(origin: str | None = None) -> int:
    """Revoke this Mac's token on the server, then remove it (and the login in progress, and the inbox copy).

    `origin` names the Keychain item (by default the API origin); the server is asked only for the API origin's own
    token."""
    from paddock_member import api as api_mod
    from paddock_member.auth import device

    try:
        api = api_mod.Api()
    except api_mod.ApiError as e:
        if origin is None:
            _say(f"paddock logout: the server address cannot be used ({e.kind}).")
            return 1
        api = None
    origin = origin or api.origin
    try:
        had = keychain.read(origin) is not None
    except keychain.KeychainError:
        had = False  # unreadable: still try to delete it below
    revoked = True
    if had:
        revoked = False
        if api is not None and api.origin == origin:
            try:
                api.logout()
                revoked = True
            except api_mod.ApiError as e:
                revoked = e.kind == "unauthenticated"  # already revoked or expired: nothing left to revoke
    device.clear_pending(origin)
    try:
        keychain.delete(origin)
    except keychain.KeychainError as exc:
        _say(f"paddock logout: could not remove it from the Keychain ({exc}).")
        return 1
    _clear_inbox()
    if not had:
        _say("paddock logout: no token in the Keychain.")
        return 0
    if not revoked:
        _say(f"paddock logout: removed the token from the Keychain, but {REVOKE_FAILED}.")
        return 1
    _say("paddock logout: the server revoked this Mac's token and it is removed from the Keychain.")
    return 0


def _clear_inbox() -> None:
    """The local copy of the Paddock inbox belongs to the member who logged out: remove it."""
    try:
        from paddock_member.inbox import store

        store.clear()
    except Exception:  # noqa: BLE001  logging out never fails on the inbox files
        pass


def _resolve(origin: OriginSource | None) -> str:
    if origin is None:
        from paddock_member import api  # the pinned origin

        return str(api.api_origin())
    return origin() if callable(origin) else origin


def register(subparsers: argparse._SubParsersAction, origin: OriginSource | None = None) -> None:  # type: ignore[type-arg]
    """Add `login` and `logout`; each sets `func(args) -> int` (the exit code).

    `origin` is the API origin whose host names the Keychain item `logout` removes; by default
    `paddock_member.api.api_origin()`. The server login always uses `paddock_member.api.Api().origin`, and `logout`
    asks the server only for that origin's token."""
    p_login = subparsers.add_parser(
        "login", help="sign in to Paddock in the browser (the token stays in the Keychain)",
        usage="paddock login [--continue] [--show-notice] [--label NAME] [--wait SECONDS]")
    p_login.add_argument("--continue", dest="continue_", action="store_true",
                         help="keep waiting for the login already started (while the member signs in in the browser)")
    p_login.add_argument("--show-notice", action="store_true", help="print the whole data notice; starts nothing")
    p_login.add_argument("--session", help="agent session reference (default: from the agent's environment)")
    p_login.add_argument("--label", help="this Mac's device name in `paddock devices` (up to 40 characters; default "
                                         "'Mac (paddock <version>) <4 random characters>')")
    p_login.add_argument("--wait", type=int, help="seconds to wait for the sign-in in this run (0: do not wait)")
    # The v0.2.3 agreement step's options: accepted so an older instruction does not fail, and ignored.
    p_login.add_argument("--full", action="store_true", help=argparse.SUPPRESS)
    p_login.add_argument("--notice-digest", help=argparse.SUPPRESS)
    p_login.add_argument("--said", help=argparse.SUPPRESS)
    p_login.add_argument("--said-stdin", action="store_true", help=argparse.SUPPRESS)
    # A token given as an argument is caught here and refused without echoing it (argparse would repeat it).
    p_login.add_argument("--token", nargs="?", const="", default=None, help=argparse.SUPPRESS)
    p_login.add_argument("extra", nargs="*", help=argparse.SUPPRESS)

    def run_login(args: argparse.Namespace) -> int:
        if args.token is not None or args.extra:
            _say("paddock login: a token is never taken as an argument; log in with `paddock login`. Nothing was "
                 "saved and nothing was sent.")
            return 2
        if args.show_notice:
            return show_notice()
        if args.said_stdin:
            sys.stdin.read(WORDS_STDIN_MAX + 1)     # the old heredoc: read and dropped, never kept or sent
        try:
            return _server_login(args)
        except KeyboardInterrupt:
            _say("paddock login: stopped. A login already started can be awaited with `paddock login --continue`.")
            return 130

    p_login.set_defaults(func=run_login)
    p_logout = subparsers.add_parser("logout", help="revoke this Mac's token on the server and remove it from the Keychain")
    p_logout.set_defaults(func=lambda args: logout(None if origin is None else _resolve(origin)))
