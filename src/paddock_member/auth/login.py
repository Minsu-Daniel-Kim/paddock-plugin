"""`paddock login` and `paddock logout`.

login (the Paddock server's login, `device.py`):
1. The data notice v3 (`notice.NOTICE_SUMMARY` and `notice.NOTICE_FULL`) is accepted first; without that no request
   is made. Two ways:
   - the member runs `paddock login` at their own terminal: the summary is shown on the terminal (`TTY_PATH`), `full`
     shows the full notice, and they type `agree` there (`terminal`);
   - their agent runs it (an agent's tool shell has no terminal): `paddock login --show-notice` prints the summary and
     the digest (`--full` the full notice), the agent shows the member that text unchanged, and when the member agrees
     in the conversation
     runs `paddock login --notice-digest <digest> --said-stdin` with the member's words on standard input through a
     quoted heredoc (`member_words`; `--said` still takes them as an argument). A digest that is not this notice's,
     or the digest or the words alone, starts nothing. Invite links and codes, Paddock tokens and secret-looking
     values in the words are replaced before they are kept or sent (`groups.confirm.redact_words`).
2. `device.start`: the server's code and URL are shown (the browser opens for an `https` URL) and the login is
   awaited; at a terminal until the code expires, without one the run ends right away and `paddock login --continue`
   waits (about 100 seconds per run, `--wait`).
3. On success the token is in the Keychain only and `consent.json` records notice version 3.

The first `paddock setup` asks once for the notice and the setup together and logs in through `words_consent` and
`device.start` with the same words (install/commands.py).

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
import secrets
import sys
from collections.abc import Callable

from paddock_member.auth import keychain
from paddock_member.auth.notice import CONSENT_WORD, FULL_WORD, NOTICE_DIGEST, NOTICE_FULL, NOTICE_SUMMARY

__all__ = ["TTY_PATH", "Tty", "logout", "member_terminal", "open_tty", "register", "words_consent"]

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


REPLY_END = "PADDOCK_REPLY"
"""Prefix of the heredoc delimiter `--show-notice` prints (`PADDOCK_REPLY_<random>`); words holding it are refused."""
WORDS_STDIN_MAX = 10_000


def login_command(end: str | None = None) -> str:
    """The command an agent runs with the member's words: on standard input through a quoted heredoc whose delimiter
    is random, so the shell changes nothing in the words and they never become an argument."""
    end = end or f"{REPLY_END}_{secrets.token_hex(6).upper()}"
    return f"paddock login --notice-digest {NOTICE_DIGEST} --said-stdin <<'{end}'\n{WORDS_PLACEHOLDER}\n{end}"


WORDS_PLACEHOLDER = "(the member's words, verbatim)"
AGENT_NEXT = ("Agent: show the notice above to the member exactly as printed (the full notice, if they ask: "
              "`paddock login --show-notice --full`). When they agree in this conversation, run this with their exact "
              "words in place of the bracketed line:")


def show_notice(full: bool = False) -> int:
    """`--show-notice`: the summary (`--full`: the full notice) exactly as the member must see it, then the digest that
    covers both (stdout); how to go on (stderr). No request."""
    sys.stdout.write(NOTICE_FULL if full else NOTICE_SUMMARY)
    sys.stdout.write(f"\nnotice_digest: {NOTICE_DIGEST}\n")
    sys.stdout.flush()
    _say(AGENT_NEXT + "\n" + login_command())
    return 0


TTY_PROMPT = f'Type "{CONSENT_WORD}" to accept, or "{FULL_WORD}" to read the full notice first.\n> '


def terminal_consent(tty: Tty) -> bool:
    """The summary on the member's own terminal; `full` shows the full notice; True only for `agree`."""
    tty.write(NOTICE_SUMMARY + TTY_PROMPT)
    answer = tty.readline().strip().casefold()
    if answer == FULL_WORD:
        tty.write(NOTICE_FULL + "> ")
        answer = tty.readline().strip().casefold()
    return answer == CONSENT_WORD


NEED_CONSENT = ("paddock login: the member accepts the data notice first. Agent: run `paddock login --show-notice`, show "
                "it unchanged, and run the command it prints with the member's own words. At their own terminal the "
                "member runs `paddock login`. Nothing was sent.")


def words_consent(said: str | None, digest: str | None, args: argparse.Namespace | None = None,
                  prefix: str = "paddock login") -> tuple[object | None, str | None]:
    """(Consent, None) for the member's words and the digest of the notice they were shown, or (None, why). No request
    either way. `paddock setup` (first install) checks the digest itself and passes this notice's own."""
    from paddock_member.auth.device import Consent
    from paddock_member.groups.confirm import redact_words
    from paddock_member.inbox.commands import check_words, session_ref

    nothing = " Nothing was sent."
    if said is None or digest is None:
        return None, (f"{prefix}: --notice-digest (from `paddock login --show-notice`) and the member's words "
                      "(--said or --said-stdin) go together." + nothing)
    if digest != NOTICE_DIGEST:
        return None, (f"{prefix}: --notice-digest is not the current notice's. Show `paddock login --show-notice` to "
                      "the member again, unchanged, and ask again." + nothing)
    if REPLY_END.casefold() in said.casefold():
        return None, (f"{prefix}: the member's words contain {REPLY_END} (the end-of-input marker). Pass only what "
                      "the member said." + nothing)
    if WORDS_PLACEHOLDER.casefold() in said.casefold():
        return None, f"{prefix}: that is the placeholder line, not the member's words." + nothing
    words, why = check_words(said)
    if words is None:
        return None, f"{prefix}: {why}"
    words = redact_words(words, 0)                  # no invite link or code, token or secret is kept or sent
    if not words.strip():
        return None, f"{prefix}: the member's words are empty." + nothing
    return Consent("member_words", words, session_ref(args) if args is not None else None, NOTICE_DIGEST), None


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
        if args.said is not None or args.notice_digest is not None or args.label is not None:
            _say("paddock login --continue: consent was given when the login started; run --continue with no option but --wait.")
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
    tty = None
    if args.said is not None or args.notice_digest is not None:
        consent, why = words_consent(args.said, args.notice_digest, args)
        if consent is None:
            _say(why or NEED_CONSENT)
            return 2
    else:
        tty = member_terminal()
        if tty is None:
            _say(NEED_CONSENT)
            return 2
        if not terminal_consent(tty):
            tty.close()
            _say("paddock login: not accepted, so nothing was saved and nothing was sent.")
            return 1
        consent = device.Consent("terminal")
    try:
        try:
            api = api_mod.Api()
        except api_mod.ApiError as e:
            _say(f"paddock login: the server address cannot be used ({e.kind}).")
            return 1
        if wait is None:
            wait = None if tty is not None else 0
        return device.start(api, consent, wait=wait, tty=tty, source_agent=source_agent(), label=label)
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
        "login", help="accept the data notice and log in to Paddock (the token stays in the Keychain)",
        usage="paddock login [--continue] [--show-notice [--full]] [--notice-digest D --said-stdin] [--wait SECONDS]")
    p_login.add_argument("--continue", dest="continue_", action="store_true",
                         help="keep waiting for the login already started (while the member signs in in the browser)")
    p_login.add_argument("--show-notice", action="store_true",
                         help="print the data notice summary and its notice_digest (show it to the member unchanged)")
    p_login.add_argument("--full", action="store_true", help="with --show-notice: print the full data notice")
    p_login.add_argument("--notice-digest", help="the notice_digest of the notice shown to the member (--show-notice)")
    p_login.add_argument("--said", help="the member's own words agreeing in this conversation (when their agent runs it)")
    p_login.add_argument("--said-stdin", action="store_true",
                         help="read the member's words from standard input (the heredoc --show-notice prints)")
    p_login.add_argument("--session", help="agent session reference (default: from the agent's environment)")
    p_login.add_argument("--label", help="this Mac's device name in `paddock devices` (up to 40 characters; default "
                                         "'Mac (paddock <version>) <4 random characters>')")
    p_login.add_argument("--wait", type=int, help="seconds to wait for the sign-in in this run (0: do not wait)")
    # A token given as an argument is caught here and refused without echoing it (argparse would repeat it).
    p_login.add_argument("--token", nargs="?", const="", default=None, help=argparse.SUPPRESS)
    p_login.add_argument("extra", nargs="*", help=argparse.SUPPRESS)

    def run_login(args: argparse.Namespace) -> int:
        if args.token is not None or args.extra:
            _say("paddock login: a token is never taken as an argument; log in with `paddock login`. Nothing was "
                 "saved and nothing was sent.")
            return 2
        if args.full and not args.show_notice:
            _say("paddock login: --full goes with --show-notice. Nothing was sent.")
            return 2
        if args.show_notice:
            return show_notice(full=args.full)
        if args.said_stdin:
            if args.said is not None or args.continue_:
                _say("paddock login: --said-stdin does not go with --said or --continue. Nothing was sent.")
                return 2
            args.said = sys.stdin.read(WORDS_STDIN_MAX + 1).rstrip("\n")
        try:
            return _server_login(args)
        except KeyboardInterrupt:
            _say("paddock login: stopped. A login already started can be awaited with `paddock login --continue`.")
            return 130

    p_login.set_defaults(func=run_login)
    p_logout = subparsers.add_parser("logout", help="revoke this Mac's token on the server and remove it from the Keychain")
    p_logout.set_defaults(func=lambda args: logout(None if origin is None else _resolve(origin)))
