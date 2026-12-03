"""MBR-09, IDN-10: `paddock login` / `paddock logout` (member-agent §13.1, identity-and-groups §13.1, security-data
§12.5, §13.5; M11-06: notice v2). ADR-023 [023.1], [023.2] (M11-22): the server login is the only way in; the
operator-issued token options and any other way of handing the client a token (an argument, standard input) are gone.

The real login code, the real `/usr/bin/security` on a throw-away keychain file, `consent.json` under a temporary HOME,
the HTTPS fake server. The token is a synthetic sentinel of the real shape. The Keychain writer's command line (`ps`)
during a login is checked in `test_device_login.py::test_IDN_10_secrets_absent_everywhere`.
"""

from __future__ import annotations

import argparse
import json
import re
import secrets
from pathlib import Path
from typing import Any

import pytest

from paddock_member import api
from paddock_member.auth import keychain, login, read_token, register
from paddock_member.auth.consent import consent_path
from paddock_member.auth.notice import NOTICE_FULL, NOTICE_SUMMARY, NOTICE_VERSION

ORIGIN = "https://api.paddock.test"  # the conftest's origin (conftest modules are not importable)
ROOT = Path(__file__).resolve().parents[4]


def _sentinel() -> str:
    """A token-shaped sentinel: `pdt_` + 43 URL-safe characters, with a fixed marker inside."""
    body = "SENTINEL" + secrets.token_urlsafe(32)
    return "pdt_" + body[:43]


def test_MBR_09_notice_is_the_approved_block() -> None:
    """MBR-09, security-data §13.5: the notice shown at login is the approved v3 summary and full blocks verbatim."""
    spec_path = ROOT / "docs" / "specs" / "security-data.md"
    if not spec_path.exists():  # the public plugin repository ships without the server specs
        pytest.skip("security-data.md is only in the Paddock monorepo")
    spec = spec_path.read_text("utf-8")
    section = spec[spec.index("### 13.5"):]
    blocks = re.findall(r"```\n(.*?)```", section, re.S)
    assert blocks[:2] == [NOTICE_SUMMARY, NOTICE_FULL]
    assert NOTICE_VERSION == 3


LOGIN_OPTIONS = {"-h", "--help", "--continue", "--show-notice", "--full", "--notice-digest", "--said", "--said-stdin", "--session",
                 "--label", "--wait"}
OLD_OPTIONS = ("--token-stdin", "--paste-token")


def _login_parser() -> argparse.ArgumentParser:
    from paddock_member import cli

    sub = next(a for a in cli.build_parser()._actions if isinstance(a, argparse._SubParsersAction))
    return sub.choices["login"]


def test_IDN_10_login_help_shows_only_the_server_login(capsys: pytest.CaptureFixture[str]) -> None:
    """IDN-10 (ADR-023 [023.2]): `paddock login -h` and the parser offer only the server login: the consent options
    (`--show-notice`, `--notice-digest`, `--said`), `--continue` and its helpers. No option takes a token, and no word
    of an operator-issued token or of the removed options is left in the help."""
    parser = _login_parser()
    shown = {o for a in parser._actions if a.help != argparse.SUPPRESS for o in a.option_strings}
    assert shown == LOGIN_OPTIONS
    hidden = {o for a in parser._actions if a.help == argparse.SUPPRESS for o in a.option_strings}
    assert hidden == {"--token"}                       # only the catch that refuses a token argument (MBR-09)
    from paddock_member import cli

    with pytest.raises(SystemExit) as e:
        cli.main(["login", "-h"])
    assert e.value.code == 0
    text = capsys.readouterr().out
    assert all(o in text for o in ("--show-notice", "--notice-digest", "--said", "--continue"))
    assert not any(w in text.lower() for w in (*OLD_OPTIONS, "token-stdin", "paste", "운영자", "operator", "이행"))
    assert not hasattr(login, "login") and not hasattr(login, "OPERATOR_TOKEN_CONSENT_NOTE")


@pytest.mark.parametrize("argv", [[o] for o in OLD_OPTIONS] + [[o, "{t}"] for o in OLD_OPTIONS]
                         + [["--continue", o] for o in OLD_OPTIONS])
def test_IDN_10_removed_token_options_end_with_no_request(login_server: Any, home: Path,
                                                          monkeypatch: pytest.MonkeyPatch,
                                                          capsys: pytest.CaptureFixture[str], argv: list[str]) -> None:
    """IDN-10 (ADR-023 [023.2]): the removed `--token-stdin` / `--paste-token` are unknown options now: the command
    ends with a usage error (exit 2) before anything runs: no request, no standard input read, nothing stored, and a
    token given after them is not repeated."""
    from paddock_member import cli

    token = _sentinel()
    stdin = __import__("io").StringIO(token + "\n")
    monkeypatch.setattr("sys.stdin", stdin)
    with pytest.raises(SystemExit) as e:
        cli.main(["login", *[a.format(t=token) for a in argv]])
    assert e.value.code == 2
    assert login_server.requests == [] and stdin.tell() == 0
    out = capsys.readouterr()
    assert token not in out.out + out.err
    assert read_token(api.api_origin()) is None and not consent_path().exists()


@pytest.mark.parametrize("argv", [["login", "{t}"], ["login", "--token", "{t}"], ["login", "--token={t}"],
                                  ["login", "--token"], ["login", "--continue", "{t}"],
                                  ["login", "--show-notice", "{t}"]])
def test_MBR_09_token_argument_refused(login_server: Any, home: Path, capsys: pytest.CaptureFixture[str],
                                       argv: list[str]) -> None:
    """MBR-09: a token given as an argument is refused (exit 2) without being repeated; nothing is stored or sent."""
    token = _sentinel()
    parser = argparse.ArgumentParser(prog="paddock")
    register(parser.add_subparsers())
    args = parser.parse_args([a.format(t=token) for a in argv])
    assert args.func(args) == 2
    out = capsys.readouterr()
    assert token not in out.out + out.err and "is never taken as an argument" in out.err
    assert login_server.requests == []
    assert read_token(api.api_origin()) is None and not consent_path().exists()


def test_MBR_09_logout_removes_item(login_server: Any, capsys: pytest.CaptureFixture[str]) -> None:
    """MBR-09: after `paddock logout` there is no Keychain item (the server revoked the token first: MBR-01)."""
    origin = api.api_origin()
    token = _sentinel()
    login_server.members[token] = "11111111-1111-4111-8111-111111111111"
    keychain.store(origin, token)                      # as a finished `paddock login` leaves it
    assert read_token(origin) == token
    parser = argparse.ArgumentParser(prog="paddock")
    register(parser.add_subparsers())
    args = parser.parse_args(["logout"])
    assert args.func(args) == 0
    assert read_token(origin) is None and login_server.revoked == [token]
    assert "the server revoked this Mac's token" in capsys.readouterr().err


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


def test_MBR_09_consent_writer_never_follows_a_planted_symlink(home: Path, tmp_path: Path) -> None:
    """MBR-09 (review P1): the consent record is written through a new temporary file in the same folder and an atomic
    rename. A symlink planted at the old fixed temporary name, or at the record's own name, is never written through:
    the file it points to keeps its content and mode, and the record ends up a regular file with mode 600."""
    from paddock_member.auth.consent import write_consent

    target = tmp_path / "outside.txt"
    target.write_text("member's own file\n")
    target.chmod(0o644)
    consent_path().parent.mkdir(parents=True, exist_ok=True)
    (consent_path().parent / "consent.json.tmp").symlink_to(target)
    write_consent(2, ORIGIN, "terminal")
    assert target.read_text() == "member's own file\n" and (target.stat().st_mode & 0o777) == 0o644
    consent_path().unlink()
    consent_path().symlink_to(target)
    write_consent(2, ORIGIN, "terminal")
    assert target.read_text() == "member's own file\n"
    assert not consent_path().is_symlink() and (consent_path().stat().st_mode & 0o777) == 0o600
    assert json.loads(consent_path().read_text())["notice_version"] == 2
