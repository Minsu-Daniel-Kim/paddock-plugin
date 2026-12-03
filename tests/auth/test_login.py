"""MBR-09: `paddock login` / `paddock logout` (member-agent §13.1, security-data §12.5, §13.5; M11-06: notice v2,
the operator-issued token path kept for the move to logins as `--token-stdin` / `--paste-token`).

The real login code on a pseudo-terminal, the real `/usr/bin/security` on a throw-away keychain file, `consent.json`
under a temporary HOME. The token is a synthetic sentinel of the real shape.
"""

from __future__ import annotations

import argparse
import json
import re
import secrets
import stat
import subprocess
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from paddock_member import api
from paddock_member.auth import accepted_notice_version, keychain, login, read_token, register
from paddock_member.auth.consent import consent_path
from paddock_member.auth.notice import NOTICE_TEXT, NOTICE_VERSION

ORIGIN = "https://api.paddock.test"  # the conftest's origin (conftest modules are not importable)
Terminal = Any  # conftest.Terminal: type(text), drain(), wait_for(text), screen
ROOT = Path(__file__).resolve().parents[4]


def _sentinel() -> str:
    """A token-shaped sentinel: `pdt_` + 43 URL-safe characters, with a fixed marker inside."""
    body = "SENTINEL" + secrets.token_urlsafe(32)
    return "pdt_" + body[:43]


def _run_in_thread(fn: Callable[[], int]) -> tuple[threading.Thread, list[int]]:
    rc: list[int] = []
    thread = threading.Thread(target=lambda: rc.append(fn()), daemon=True)
    thread.start()
    return thread, rc


def _login_through(term: Terminal, *, answer: str, token: str | None, token_stdin: bool = False) -> int:
    thread, rc = _run_in_thread(lambda: login.login(ORIGIN, token_stdin=token_stdin))
    term.wait_for("> ")
    term.type(answer + "\n")
    if token is not None and not token_stdin:
        term.wait_for("token (")
        term.type(token + "\n")
    thread.join(10)
    assert not thread.is_alive()
    return rc[0]


def _files_hold(root: Path, text: str) -> list[str]:
    return [str(p) for p in root.rglob("*") if p.is_file() and text in p.read_text("utf-8", "replace")]


def test_MBR_09_notice_is_the_approved_block() -> None:
    """MBR-09, security-data §13.5: the notice shown at login is the approved v2 block verbatim."""
    spec_path = ROOT / "docs" / "specs" / "security-data.md"
    if not spec_path.exists():  # the public plugin repository ships without the server specs
        pytest.skip("security-data.md is only in the Paddock monorepo")
    spec = spec_path.read_text("utf-8")
    section = spec[spec.index("### 13.5"):]
    block = re.search(r"```\n(.*?)```", section, re.S)
    assert block is not None and NOTICE_TEXT == block.group(1)
    assert NOTICE_VERSION == 2


def test_MBR_09_no_consent_stores_nothing(home: Path, test_keychain: Path, terminal: Terminal,
                                          capsys: pytest.CaptureFixture[str]) -> None:
    """MBR-09: any answer but `동의` stores nothing (no Keychain item, no consent.json) and exits non-zero."""
    assert _login_through(terminal, answer="아니요", token=None) == 1
    assert NOTICE_TEXT.splitlines()[0] in terminal.drain()
    assert read_token(ORIGIN) is None
    assert not consent_path().exists() and accepted_notice_version() is None
    assert "동의하지 않아" in capsys.readouterr().err


@pytest.mark.parametrize("tty_path", ["/dev/null", "/nonexistent/paddock-tty"])
def test_MBR_09_no_tty_stores_nothing(home: Path, test_keychain: Path, monkeypatch: pytest.MonkeyPatch,
                                      tty_path: str) -> None:
    """MBR-09: without a terminal (none, or not a terminal) login stores nothing and exits non-zero, even with
    `--token-stdin`."""
    monkeypatch.setattr(login, "TTY_PATH", tty_path)
    monkeypatch.setattr("sys.stdin", __import__("io").StringIO(_sentinel() + "\n"))
    assert login.login(ORIGIN, token_stdin=True) == 1
    assert read_token(ORIGIN) is None
    assert not consent_path().exists()


@pytest.mark.parametrize("way", ["hidden_prompt", "token_stdin"])
def test_MBR_09_hidden_prompt_and_stdin_to_keychain(home: Path, test_keychain: Path, terminal: Terminal,
                                                    monkeypatch: pytest.MonkeyPatch,
                                                    capsys: pytest.CaptureFixture[str], way: str) -> None:
    """MBR-09: after `동의`, the token from the hidden prompt (not echoed) or from one stdin line goes to the
    Keychain only; consent.json (mode 600) records notice version 2, the method and the origin, not the token; the
    screen and the output do not show it."""
    token = _sentinel()
    if way == "token_stdin":
        monkeypatch.setattr("sys.stdin", __import__("io").StringIO(token + "\n"))
    assert _login_through(terminal, answer="동의", token=token, token_stdin=way == "token_stdin") == 0
    assert read_token(ORIGIN) == token
    record = json.loads(consent_path().read_text("utf-8"))
    assert {k: record[k] for k in ("schema", "notice_version", "api_origin", "method")} == {
        "schema": 1, "notice_version": 2, "api_origin": ORIGIN, "method": "terminal"}
    assert accepted_notice_version() == 2
    assert stat.S_IMODE(consent_path().stat().st_mode) == 0o600
    out = capsys.readouterr()
    assert login.OPERATOR_TOKEN_CONSENT_NOTE in out.err      # the server records consent at the next `paddock login`
    assert token not in terminal.drain() and token not in out.out + out.err
    assert _files_hold(home, token) == []


@pytest.mark.parametrize("argv", [["login", "{t}"], ["login", "--token", "{t}"], ["login", "--token={t}"],
                                  ["login", "--token-stdin", "{t}"], ["login", "--paste-token", "{t}"],
                                  ["login", "--continue", "{t}"]])
def test_MBR_09_token_argument_refused(home: Path, test_keychain: Path, capsys: pytest.CaptureFixture[str],
                                       argv: list[str]) -> None:
    """MBR-09: a token given as an argument is refused (exit 2) without being repeated, and nothing is stored."""
    token = _sentinel()
    parser = argparse.ArgumentParser(prog="paddock")
    register(parser.add_subparsers(), origin=ORIGIN)
    args = parser.parse_args([a.format(t=token) for a in argv])
    assert args.func(args) == 2
    out = capsys.readouterr()
    assert token not in out.out + out.err and "인자로 받지 않습니다" in out.err
    assert read_token(ORIGIN) is None and not consent_path().exists()


def test_MBR_09_token_absent_from_ps_and_files(home: Path, test_keychain: Path, terminal: Terminal,
                                               monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
                                               capsys: pytest.CaptureFixture[str]) -> None:
    """MBR-09: while login stores the token (a first login and a confirmed replace), `ps -A -o args` recorded over
    and over by four recorders never shows it. `security -i` lives a few milliseconds, so the Keychain writer is
    started through a pass-through script that waits 0.25 s and then `exec`s `/usr/bin/security` with the same
    arguments and the same standard input: the recorders must see that writer's command line. No file under HOME
    (the keychain file aside, it is outside HOME) holds the token."""
    token = _sentinel()
    writer = tmp_path / "security-passthrough"
    writer.write_text(f'#!/bin/sh\nif [ "$1" = "-i" ]; then sleep 0.25; fi\nexec {keychain.SECURITY} "$@"\n')
    writer.chmod(0o700)
    monkeypatch.setattr(keychain, "SECURITY", str(writer))
    stop = threading.Event()
    snapshots: list[str] = []

    def record() -> None:
        while not stop.is_set():
            snapshots.append(subprocess.run(["ps", "-A", "-o", "args="], capture_output=True, text=True).stdout)

    recorders = [threading.Thread(target=record, daemon=True) for _ in range(4)]
    for r in recorders:
        r.start()
    try:
        assert _login_through(terminal, answer="동의", token=token) == 0
        terminal.drain()
        terminal.screen.clear()
        thread, rc = _run_in_thread(lambda: login.login(ORIGIN))  # replace: asked on the terminal first
        terminal.wait_for("> ")
        terminal.type("동의\n")
        terminal.wait_for("token (")
        terminal.type(token + "\n")
        terminal.wait_for("[y/N] ")
        terminal.type("y\n")
        thread.join(10)
        assert rc == [0]
    finally:
        stop.set()
        for r in recorders:
            r.join(5)
    assert len(snapshots) > 10
    assert not any(token in s for s in snapshots)
    assert any(f"{writer} -i" in s for s in snapshots), "the recorders never saw the Keychain writer"
    assert read_token(ORIGIN) == token
    out = capsys.readouterr()
    assert token not in out.out + out.err
    assert _files_hold(home, token) == []


def test_MBR_09_logout_removes_item(login_server: Any, terminal: Terminal, capsys: pytest.CaptureFixture[str]) -> None:
    """MBR-09: after `paddock logout` there is no Keychain item (the server revoked the token first: MBR-01)."""
    origin = api.api_origin()
    token = _sentinel()
    login_server.members[token] = "11111111-1111-4111-8111-111111111111"
    thread, rc = _run_in_thread(lambda: login.login(origin, token_stdin=False))
    terminal.wait_for("> ")
    terminal.type("동의\n")
    terminal.wait_for("token (")
    terminal.type(token + "\n")
    thread.join(10)
    assert rc == [0] and read_token(origin) == token
    parser = argparse.ArgumentParser(prog="paddock")
    register(parser.add_subparsers())
    args = parser.parse_args(["logout"])
    assert args.func(args) == 0
    assert read_token(origin) is None and login_server.revoked == [token]
    assert "회수하고 Keychain에서 지웠어요" in capsys.readouterr().err


@pytest.mark.parametrize("argv", [["login"], ["login", "--continue"]])
def test_MBR_09_server_login_without_terminal_stores_nothing(login_server: Any, home: Path, no_terminal: None,
                                                             capsys: pytest.CaptureFixture[str],
                                                             argv: list[str]) -> None:
    """MBR-09: `paddock login` with no terminal and no member's words, or `--continue` with nothing started, stores
    nothing (no Keychain item, no consent.json) and sends nothing."""
    parser = argparse.ArgumentParser(prog="paddock")
    register(parser.add_subparsers())
    args = parser.parse_args(argv)
    assert args.func(args) in (1, 2)
    assert login_server.requests == []
    assert read_token(api.api_origin()) is None and keychain.read_poll_token(api.api_origin()) is None
    assert not consent_path().exists()
    assert "paddock login" in capsys.readouterr().err


def test_release_build_never_moves_the_keychain(home: Path, test_keychain: Path, monkeypatch: pytest.MonkeyPatch,
                                                capsys: pytest.CaptureFixture[str]) -> None:
    """Audit C7: a release build does not let an environment variable choose where the member's token is kept. With
    KEYCHAIN_ENV set it stores, reads and deletes nothing (neither in that file nor in the login keychain) and says why;
    only a development build uses the named file."""
    monkeypatch.setattr(api, "BUILD", "release")
    for op in (lambda: keychain.store(ORIGIN, _sentinel()), lambda: keychain.read(ORIGIN),
               lambda: keychain.delete(ORIGIN)):
        with pytest.raises(keychain.KeychainError, match="keychain_env_not_allowed"):
            op()
    assert read_token(ORIGIN) is None
    monkeypatch.setattr(api, "BUILD", "dev")
    token = _sentinel()
    keychain.store(ORIGIN, token)
    assert keychain.read(ORIGIN) == token
    assert keychain.delete(ORIGIN) is True
