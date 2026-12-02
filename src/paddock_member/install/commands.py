"""`paddock setup` and `paddock uninstall` (member-agent §9, §13.2, §13.7, [016.4]).

Install flow (M4-12 "설치 방식", Daniel 2026-12-02): the member runs `uv tool install git+<repo>@v<version>`, then
`paddock setup`, which (1) runs `paddock login` (notice consent and token, M4-11) unless this build's notice was already
accepted and a token is in the Keychain, (2) asks the company-folder question, (3) shows every change (member settings,
folder policy, the Claude Code plugin through the official `claude plugin marketplace add` / `claude plugin install`
for each Claude config dir, Codex, Gemini CLI and Antigravity hooks) and applies it after the member's yes, with backups,
and (4) ends with `paddock doctor`. Nothing downloads anything by itself later.
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys

from .. import config as member_config
from ..collector import config
from . import setup_hooks

FOLDER_QUESTION = ("회사 일을 하는 폴더(예: ~/work)는 끌까요? 끌 폴더 경로를 쉼표로 구분해 입력하세요. "
                   "그 아래 모든 폴더(안의 git 저장소 포함)도 꺼집니다. 없으면 Enter: ")


def _p(*a) -> None:
    print(*a)


def register(sub) -> None:
    s = sub.add_parser("setup", help="install hooks for the four agents (shows every change first)")
    s.add_argument("--apply", action="store_true", help="apply without asking (the diff is still printed)")
    s.add_argument("--bin", help="path of the installed paddock executable")
    s.add_argument("--off-folder", action="append", default=None, metavar="PATH",
                   help="folder to switch off (repeatable); without it the question is asked at the terminal")
    s.set_defaults(func=cmd_setup)
    u = sub.add_parser("uninstall", help="remove our hooks and plugin (shows every change first)")
    u.add_argument("--apply", action="store_true")
    u.set_defaults(func=cmd_uninstall)


def _tty_line(prompt: str) -> str | None:
    """A line typed by a person at the terminal, or None without a terminal."""
    if not sys.stdin.isatty():
        return None
    try:
        with open("/dev/tty", "r+", encoding="utf-8") as tty:
            tty.write(prompt)
            tty.flush()
            return tty.readline().strip()
    except OSError:
        return None


def _bin(path: str | None) -> str | None:
    """The installed `paddock` executable, checked to be this package (the server package's CLI has the same name)."""
    b = path or shutil.which("paddock")
    if not b:
        return None
    b = os.path.abspath(os.path.expanduser(b))
    try:
        cp = subprocess.run([b, "--version"], capture_output=True, text=True, timeout=20, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return b if cp.stdout.strip().startswith("paddock-member ") else None


def _logged_in() -> bool:
    from ..api import Api, ApiError
    try:
        return member_config.consent_ok() and Api().current_token_fp() is not None
    except ApiError:
        return False


def _login() -> int:
    """`paddock login` through the auth subpackage's own command (M4-11): notice, consent, hidden token prompt."""
    mod = member_config.auth()
    if mod is None:
        return 2
    ap = argparse.ArgumentParser(prog="paddock")
    sub = ap.add_subparsers(dest="cmd")
    mod.register(sub)
    args = ap.parse_args(["login"])
    return int(args.func(args) or 0)


def cmd_setup(args) -> int:
    b = _bin(args.bin)
    if not b:
        _p("설치된 paddock 실행 파일을 찾지 못했어요(`paddock --version`이 paddock-member여야 함). --bin으로 경로를 주세요.")
        return 2
    if not _logged_in():
        _p("1/3 안내 동의와 로그인")
        rc = _login()
        if rc != 0 or not _logged_in():
            _p("로그인하지 않아 설치를 멈췄어요(아무것도 바뀌지 않음). 터미널에서 `paddock setup`을 다시 실행하세요.")
            return rc or 2
    off = args.off_folder
    if off is None:
        answer = _tty_line(FOLDER_QUESTION)
        off = [x.strip() for x in (answer or "").split(",") if x.strip()]
        if answer is None:
            _p("(터미널이 아니라 폴더 질문을 건너뜀. 나중에 --off-folder로 줄 수 있어요.)")
    p = setup_hooks.plan(config.Settings.load(), b, off_folders=off)
    _p(setup_hooks.render(p) or "바꿀 것이 없어요.")
    if not args.apply:
        answer = _tty_line("\n위 변경을 적용할까요? 파일은 먼저 백업합니다. [y/N]: ")
        if (answer or "").lower() not in ("y", "yes"):
            _p("\n적용하지 않았어요(아무것도 바뀌지 않음). 적용하려면 터미널에서 `paddock setup`에 y, 또는 --apply.")
            return 0
    _p(setup_hooks.apply(p, b))
    _p("\n초안은 `paddock outbox list`로 보고, 이름을 붙여 승인한 것만 올라가요.\n")
    from ..collector import commands as collector_commands
    collector_commands.cmd_doctor(args)
    return 0


def cmd_uninstall(args) -> int:
    p = setup_hooks.plan(config.Settings.load(), "paddock", remove=True)
    _p(setup_hooks.render(p) or "지울 것이 없어요.")
    if not args.apply:
        answer = _tty_line("\n위 항목을 지울까요? 파일은 먼저 백업합니다. [y/N]: ")
        if (answer or "").lower() not in ("y", "yes"):
            _p("\n지우지 않았어요. 지우려면 터미널에서 y, 또는 --apply.")
            return 0
    _p(setup_hooks.apply(p, "paddock", remove=True))
    _p(f"설정·대기열·동의 기록은 {member_config.paddock_dir()}에 남아 있어요. 모두 지우려면 그 폴더를 지우세요.")
    return 0
