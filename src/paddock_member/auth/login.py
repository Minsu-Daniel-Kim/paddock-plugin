"""`paddock login` and `paddock logout`.

login (the Paddock server's login, `device.py`):
1. The data notice v2 (`notice.NOTICE_TEXT`) is accepted first; without that no request is made. Two ways:
   - the member runs `paddock login` at their own terminal: the notice is shown on the terminal (`TTY_PATH`) and they
     type `동의` there (`terminal`);
   - their agent runs it (an agent's tool shell has no terminal): `paddock login --show-notice` prints the full notice
     and its digest, the agent shows the member that text unchanged, and when the member agrees in the conversation
     runs `paddock login --notice-digest <digest> --said "<the member's words>"` (`member_words`). A digest that is
     not this notice's, or one of the two options alone, starts nothing.
2. `device.start`: the server's code and URL are shown (the browser opens for an `https` URL) and the login is
   awaited; at a terminal until the code expires, without one the run ends right away and `paddock login --continue`
   waits (about 100 seconds per run, `--wait`).
3. On success the token is in the Keychain only and `consent.json` records notice version 2.

The operator-issued token path stays for the move to logins (`--token-stdin`: one line of standard input;
`--paste-token`: a hidden prompt on the terminal), after `동의` on the terminal. A token is never taken from an
argument: one given as an argument is refused without being repeated.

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
import termios
from collections.abc import Callable

from paddock_member.auth import keychain
from paddock_member.auth.consent import write_consent
from paddock_member.auth.notice import CONSENT_WORD, NOTICE_DIGEST, NOTICE_TEXT, NOTICE_VERSION

__all__ = ["TTY_PATH", "Tty", "login", "logout", "member_terminal", "open_tty", "register"]

TTY_PATH = "/dev/tty"
OPERATOR_TOKEN_CONSENT_NOTE = ("paddock login: 안내 v2 동의는 이 Mac에만 기록했어요. 서버의 동의 기록은 다음 `paddock login` 때 "
                               "남아요.")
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

    def read_hidden(self, prompt: str) -> str:
        """One line with echo off (restored afterwards, also on error). Echo goes off (and input typed ahead is
        discarded) before the prompt is shown, so nothing typed after the prompt is ever echoed or lost."""
        old = termios.tcgetattr(self.fd)
        new = termios.tcgetattr(self.fd)
        new[3] &= ~termios.ECHO
        termios.tcsetattr(self.fd, termios.TCSAFLUSH, new)
        try:
            self.write(prompt)
            return self.readline()
        finally:
            termios.tcsetattr(self.fd, termios.TCSAFLUSH, old)
            self.write("\n")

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


# ------------------------------------------------------------------------------------- operator-issued token


def login(origin: str, *, token_stdin: bool = False) -> int:
    """The operator-issued token path: notice and `동의` on the terminal, then the token from standard input or a
    hidden prompt, into the Keychain."""
    tty = open_tty()
    if tty is None:
        _say("paddock login: 터미널에서만 로그인할 수 있습니다. 아무것도 저장하지 않았습니다.")
        return 1
    try:
        tty.write(NOTICE_TEXT + "> ")
        if tty.readline().strip() != CONSENT_WORD:
            _say("paddock login: 동의하지 않아 아무것도 저장하지 않았습니다.")
            return 1
        if token_stdin:
            token = sys.stdin.readline().strip()
        else:
            token = tty.read_hidden("token (화면에 보이지 않습니다): ").strip()
        if not keychain.valid_token(token):
            _say("paddock login: token 모양이 아닙니다(pdt_로 시작). 아무것도 저장하지 않았습니다.")
            return 1
        if keychain.read(origin) is not None:
            tty.write("이미 로그인되어 있습니다. token을 바꾸면 전에 승인한 초안은 다시 승인해야 보내집니다.\n"
                      "바꿀까요? [y/N] ")
            if tty.readline().strip().lower() not in ("y", "yes"):
                _say("paddock login: 그대로 두었습니다.")
                return 1
        keychain.store(origin, token)
        write_consent(NOTICE_VERSION, origin, "terminal")
    except keychain.KeychainError as exc:
        _say(f"paddock login: Keychain에 저장하지 못했습니다 ({exc}).")
        return 1
    finally:
        tty.close()
    _say("paddock login: 로그인했습니다. token은 Keychain에만 있습니다. token을 받은 메시지는 지워 주세요.")
    _say(OPERATOR_TOKEN_CONSENT_NOTE)
    return 0


# ------------------------------------------------------------------------------------------ server login


def show_notice() -> int:
    """`--show-notice`: the notice exactly as the member must see it, then its digest (stdout); how to go on (stderr).
    No request."""
    sys.stdout.write(NOTICE_TEXT)
    sys.stdout.write(f"\nnotice_digest: {NOTICE_DIGEST}\n")
    sys.stdout.flush()
    _say("에이전트에게: 위 안내 전문을 줄이거나 바꾸지 말고 그대로 멤버에게 보여 주세요. 멤버가 이 대화에서 동의하면 그 말을 "
         f"그대로 넣어 실행하세요: paddock login --notice-digest {NOTICE_DIGEST} --said \"<멤버의 말 그대로>\" "
         "(Show the full notice above to the member unchanged; when they agree in this conversation, run the command "
         "with their exact words.)")
    return 0


NEED_CONSENT = ("paddock login: 데이터 안내에 동의해야 로그인할 수 있어요. 멤버가 자기 터미널에서 `paddock login`을 실행하거나, "
                "에이전트가 `paddock login --show-notice`의 안내 전문을 그대로 보이고 멤버가 동의한 말을 넣어 "
                "`paddock login --notice-digest <digest> --said \"<멤버의 말>\"`로 실행해요. 서버에 아무것도 보내지 "
                "않았어요.")


def _words_consent(args: argparse.Namespace) -> tuple[object | None, str | None]:
    """(Consent, None) for `--notice-digest` + `--said`, or (None, why). No request either way."""
    from paddock_member.auth.device import Consent
    from paddock_member.inbox.commands import check_words, session_ref

    if args.said is None or args.notice_digest is None:
        return None, ("paddock login: --notice-digest(`paddock login --show-notice`가 준 값)와 --said(안내를 본 멤버가 "
                      "동의한 말 그대로)는 함께 줘야 해요. 서버에 아무것도 보내지 않았어요.")
    if args.notice_digest != NOTICE_DIGEST:
        return None, ("paddock login: --notice-digest가 지금 안내와 달라요. `paddock login --show-notice`의 안내 전문을 "
                      "다시 그대로 보이고 멤버의 동의를 받아 주세요. 서버에 아무것도 보내지 않았어요.")
    words, why = check_words(args.said)
    if words is None:
        return None, f"paddock login: {why}"
    return Consent("member_words", words, session_ref(args), NOTICE_DIGEST), None


def _server_login(args: argparse.Namespace) -> int:
    from paddock_member import api as api_mod
    from paddock_member.auth import device
    from paddock_member.inbox.commands import source_agent

    wait = None if args.wait is None else float(max(0, min(args.wait, WAIT_MAX_S)))
    label = None
    if args.label is not None:
        label, why = device.check_label(args.label)
        if label is None:
            _say(f"paddock login: {why} 서버에 아무것도 보내지 않았어요.")
            return 2
    if args.continue_:
        if args.said is not None or args.notice_digest is not None or args.label is not None:
            _say("paddock login --continue: 동의는 시작할 때 받았어요. --continue는 --wait 말고 다른 옵션 없이 실행하세요.")
            return 2
        try:
            api = api_mod.Api()
        except api_mod.ApiError as e:
            _say(f"paddock login: 서버 주소를 쓸 수 없어요 ({e.kind}).")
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
        consent, why = _words_consent(args)
        if consent is None:
            _say(why or NEED_CONSENT)
            return 2
    else:
        tty = member_terminal()
        if tty is None:
            _say(NEED_CONSENT)
            return 2
        tty.write(NOTICE_TEXT + "> ")
        if tty.readline().strip() != CONSENT_WORD:
            tty.close()
            _say("paddock login: 동의하지 않아 아무것도 저장하지 않았어요. 서버에 아무것도 보내지 않았어요.")
            return 1
        consent = device.Consent("terminal")
    try:
        try:
            api = api_mod.Api()
        except api_mod.ApiError as e:
            _say(f"paddock login: 서버 주소를 쓸 수 없어요 ({e.kind}).")
            return 1
        if wait is None:
            wait = None if tty is not None else 0
        return device.start(api, consent, wait=wait, tty=tty, source_agent=source_agent(), label=label)
    finally:
        if tty is not None:
            tty.close()


# ------------------------------------------------------------------------------------------------- logout

REVOKE_FAILED = "서버 회수에 실패했어요: paddock devices로 다시 회수하세요"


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
            _say(f"paddock logout: 서버 주소를 쓸 수 없어요 ({e.kind}).")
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
        _say(f"paddock logout: Keychain에서 지우지 못했어요 ({exc}).")
        return 1
    _clear_inbox()
    if not had:
        _say("paddock logout: Keychain에 token이 없어요.")
        return 0
    if not revoked:
        _say(f"paddock logout: Keychain의 token을 지웠어요. {REVOKE_FAILED}")
        return 1
    _say("paddock logout: 서버에서 이 Mac의 token을 회수하고 Keychain에서 지웠어요.")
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

    `origin` is the API origin whose host names the Keychain item of the operator-issued token path and of `logout`;
    by default `paddock_member.api.api_origin()`. The server login always uses `paddock_member.api.Api().origin`, and
    `logout` asks the server only for that origin's token."""
    p_login = subparsers.add_parser(
        "login", help="데이터 안내에 동의하고 Paddock에 로그인합니다(token은 Keychain에만).",
        usage="paddock login [--continue] [--show-notice] [--notice-digest D --said \"...\"] [--wait SECONDS]")
    p_login.add_argument("--continue", dest="continue_", action="store_true",
                         help="시작한 로그인을 이어서 기다립니다(브라우저에서 승인한 뒤).")
    p_login.add_argument("--show-notice", action="store_true",
                         help="데이터 안내 전문과 notice_digest를 보입니다(에이전트가 멤버에게 그대로 보일 것).")
    p_login.add_argument("--notice-digest", help="멤버에게 보인 안내의 notice_digest (--show-notice).")
    p_login.add_argument("--said", help="안내를 본 멤버가 이 대화에서 동의한 말 그대로 (에이전트가 실행할 때).")
    p_login.add_argument("--session", help="agent session reference (default: from the agent's environment)")
    p_login.add_argument("--label", help="이 Mac의 기기 이름 (paddock devices에 보임, 40자까지). "
                                         "없으면 'Mac (paddock <버전>) <임의 4자>'.")
    p_login.add_argument("--wait", type=int, help="이번 실행에서 승인을 기다릴 최대 초 (0이면 기다리지 않음).")
    p_login.add_argument("--token-stdin", action="store_true",
                         help="운영자가 준 token을 표준 입력 한 줄로 받습니다(이행 기간).")
    p_login.add_argument("--paste-token", action="store_true",
                         help="운영자가 준 token을 숨김 입력으로 받습니다(이행 기간).")
    # A token given as an argument is caught here and refused without echoing it (argparse would repeat it).
    p_login.add_argument("--token", nargs="?", const="", default=None, help=argparse.SUPPRESS)
    p_login.add_argument("extra", nargs="*", help=argparse.SUPPRESS)

    def run_login(args: argparse.Namespace) -> int:
        if args.token is not None or args.extra:
            _say("paddock login: token은 인자로 받지 않습니다. `paddock login`으로 로그인하거나, 운영자가 준 token은 "
                 "`paddock login --paste-token`(숨김 입력)이나 `paddock login --token-stdin`으로 넣으세요. "
                 "아무것도 저장하지 않았습니다.")
            return 2
        if args.show_notice:
            return show_notice()
        if args.token_stdin or args.paste_token:
            if args.continue_ or args.said is not None or args.notice_digest is not None or args.label is not None:
                _say("paddock login: 운영자 token 경로는 터미널 동의로만 씁니다. 아무것도 저장하지 않았습니다.")
                return 2
            return login(_resolve(origin), token_stdin=args.token_stdin)
        try:
            return _server_login(args)
        except KeyboardInterrupt:
            _say("paddock login: 멈췄어요. 시작한 로그인이 있으면 `paddock login --continue`로 이어서 기다릴 수 있어요.")
            return 130

    p_login.set_defaults(func=run_login)
    p_logout = subparsers.add_parser("logout", help="서버에서 이 Mac의 token을 회수하고 Keychain에서 지웁니다.")
    p_logout.set_defaults(func=lambda args: logout(None if origin is None else _resolve(origin)))
