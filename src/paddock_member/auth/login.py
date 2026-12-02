"""`paddock login [--token-stdin]` and `paddock logout` (member-agent §13.1, security-data §12.5; MBR-09).

login:
1. The data notice (`notice.NOTICE_TEXT`, v`NOTICE_VERSION`) is shown on the terminal (`TTY_PATH`) and the member
   types `동의` there. No terminal, or any other answer: nothing is stored, exit 1.
2. The token is read from a hidden prompt on the terminal (echo off), or with `--token-stdin` as one line of
   standard input. Never from an argument or an environment variable: a token-shaped argument is refused without
   being repeated.
3. Its shape is checked (`pdt_` + 43 URL-safe characters).
4. It is stored in the Keychain (`keychain.store`, service `paddock`, account = the API origin's host). When a token
   is already stored, the member is asked before it is replaced (drafts approved under the old token then need a
   new approval, member-agent §13.6).
5. `consent.json` records the notice version (`consent.write_consent`). The token is in no file.

logout: deletes the Keychain item and asks the member to have the token revoked (the server route is the next
release). The consent record stays.

Nothing here prints the token, puts it in an exception or writes it anywhere but the Keychain. Standard library
only, no network.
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
from paddock_member.auth.notice import CONSENT_WORD, NOTICE_TEXT, NOTICE_VERSION

__all__ = ["TTY_PATH", "Tty", "login", "logout", "open_tty", "register"]

TTY_PATH = "/dev/tty"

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


def _say(text: str) -> None:
    print(text, file=sys.stderr)


def login(origin: str, *, token_stdin: bool = False) -> int:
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
        write_consent(NOTICE_VERSION, origin)
    except keychain.KeychainError as exc:
        _say(f"paddock login: Keychain에 저장하지 못했습니다 ({exc}).")
        return 1
    finally:
        tty.close()
    _say("paddock login: 로그인했습니다. token은 Keychain에만 있습니다. token을 받은 Discord 메시지는 지워 주세요.")
    return 0


def logout(origin: str) -> int:
    try:
        removed = keychain.delete(origin)
    except keychain.KeychainError as exc:
        _say(f"paddock logout: Keychain에서 지우지 못했습니다 ({exc}).")
        return 1
    state = "Keychain의 token을 지웠습니다." if removed else "Keychain에 token이 없습니다."
    _say(f"paddock logout: {state} Nitro Paddock 담당자에게 token 회수를 요청하세요.")
    return 0


def _resolve(origin: OriginSource | None) -> str:
    if origin is None:
        from paddock_member import api  # the pinned origin (member-agent §13.5, M4-12)

        return str(api.api_origin())
    return origin() if callable(origin) else origin


def register(subparsers: argparse._SubParsersAction, origin: OriginSource | None = None) -> None:  # type: ignore[type-arg]
    """Add `login` and `logout`; each sets `func(args) -> int` (the exit code).

    `origin` is the API origin whose host names the Keychain item; by default `paddock_member.api.api_origin()`."""
    p_login = subparsers.add_parser("login", help="데이터 안내에 동의하고 token을 Keychain에 넣습니다.",
                                    usage="paddock login [--token-stdin]")
    p_login.add_argument("--token-stdin", action="store_true", help="token을 표준 입력 한 줄로 받습니다.")
    # A token given as an argument is caught here and refused without echoing it (argparse would repeat it).
    p_login.add_argument("--token", nargs="?", const="", default=None, help=argparse.SUPPRESS)
    p_login.add_argument("extra", nargs="*", help=argparse.SUPPRESS)

    def run_login(args: argparse.Namespace) -> int:
        if args.token is not None or args.extra:
            _say("paddock login: token은 인자로 받지 않습니다. `paddock login`(숨김 입력)이나 "
                 "`paddock login --token-stdin`을 쓰세요. 아무것도 저장하지 않았습니다.")
            return 2
        return login(_resolve(origin), token_stdin=args.token_stdin)

    p_login.set_defaults(func=run_login)
    p_logout = subparsers.add_parser("logout", help="Keychain의 token을 지웁니다.")
    p_logout.set_defaults(func=lambda args: logout(_resolve(origin)))
