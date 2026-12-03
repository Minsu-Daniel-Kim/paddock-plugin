"""GRP-23 (Gate P2-1, M11-18): an agent without the Paddock skill (Codex in its default sandbox, no network) runs
`paddock` and the server cannot be reached. The output then ends with one line the agent can pass on to the member: the
agent's sandbox may block the network, and the member can approve running `paddock` outside the sandbox or run it in
their own terminal. It names the agent when its shell marker is set. It is an explanation for the member, never a
command for the agent to change its own permissions (BAN-19 in spirit).

MBR-13: the line is only for "not delivered" (`offline`); an answer from the server (4xx, 5xx) never gets it.

The real client (`cli.main`) against the fake server (`fixtures/server.py`), stopped for the offline cases; `paddock
login` with the real login module and a throw-away keychain, as in the Gate session."""
import subprocess
import sys

import pytest

from paddock_member import api, cli
from paddock_member.inbox.commands import AGENT_ENV_MARKERS

HINT_START = "Note: could not reach the Paddock server."
CODEX = "If this ran inside Codex's sandbox, the sandbox may block the network"
GENERIC = "If this ran inside an AI agent's sandbox, the sandbox may block the network"
# A line that tells the agent to change its own permissions or sandbox (rules file, config, flags) is never shown.
PERMISSION_CHANGES = ("prefix_rule", ".codex", "config.toml", "sandbox_mode", "danger", "--sandbox", "--yolo",
                      "approval_policy", "settings.json", "allowedTools", "allowed-tools")


@pytest.fixture
def no_agent(monkeypatch):
    for k in (*AGENT_ENV_MARKERS, "CLAUDE_CODE_SESSION_ID"):
        monkeypatch.delenv(k, raising=False)


def _last_line(text: str) -> str:
    return text.rstrip("\n").split("\n")[-1]


def _hint_ok(line: str) -> None:
    assert line.startswith(HINT_START)
    assert ("the member can approve running `paddock` outside the sandbox, or run it in their own terminal." in line)
    assert "the agent does not change it" in line
    assert not any(p in line for p in PERMISSION_CHANGES), line


@pytest.mark.parametrize("marker,agent", [("CODEX_THREAD_ID", "Codex"), ("CODEX_TOOL_CALL_ID", "Codex"),
                                          ("CLAUDECODE", "Claude Code"), ("GEMINI_CLI", "Gemini CLI"), (None, None)])
def test_GRP_23_offline_hint_names_the_sandbox(env, server, no_agent, monkeypatch, capsys, marker, agent):
    """GRP-23: offline (the server unreachable), the last line explains the sandbox and names the agent."""
    if marker:
        monkeypatch.setenv(marker, "synthetic-session")
    server.g.add("gamma", "Gamma Lab", "request", "Ask to join the synthetic lab.", {})
    server.go_offline()
    for argv in (["channels", "browse", "gamma"], ["me"]):
        code = cli.main(argv)
        out, err = capsys.readouterr()
        assert code != 0, argv
        line = _last_line(err)
        _hint_ok(line)
        assert HINT_START not in out                         # stderr only: `--format json` output stays JSON
        assert err.count(HINT_START) == 1
        if agent:
            assert f"If this ran inside {agent}'s sandbox, the sandbox may block the network:" in line
        else:
            assert GENERIC in line and not any(f"{a}'s sandbox" in line for a in ("Codex", "Claude Code", "Gemini CLI"))
    assert server.requests == []
    code = cli.main(["channels", "browse", "gamma", "--format", "json"])
    out, err = capsys.readouterr()
    assert code != 0 and HINT_START not in out and _last_line(err).startswith(HINT_START)


@pytest.fixture
def throwaway_keychain(tmp_path, monkeypatch):
    """The real login module (no fake auth), HOME and the Keychain throw-away (never the login keychain)."""
    from paddock_member.auth import keychain

    if sys.platform != "darwin":
        pytest.skip("macOS Keychain only ([020.7])")
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    path = tmp_path / "paddock-test.keychain-db"
    subprocess.run([keychain.SECURITY, "create-keychain", "-p", "paddock-test-only", str(path)], check=True,
                   capture_output=True)
    monkeypatch.setattr(api, "BUILD", "dev")
    monkeypatch.setenv(keychain.KEYCHAIN_ENV, str(path))
    yield path
    subprocess.run([keychain.SECURITY, "delete-keychain", str(path)], check=False, capture_output=True)


def test_GRP_23_offline_login_in_codex_sandbox(throwaway_keychain, no_agent, monkeypatch, capsys):
    """GRP-23 (the Gate session, turn 1): Codex runs `paddock login` with the member's consent words and the network is
    blocked; the login error is followed by the hint naming Codex."""
    from fixtures.sessions import closed_port
    from paddock_member.auth.notice import NOTICE_DIGEST

    monkeypatch.setenv("PADDOCK_API_URL", f"http://127.0.0.1:{closed_port()}")
    monkeypatch.setenv("CODEX_THREAD_ID", "synthetic-thread")
    code = cli.main(["login", "--notice-digest", NOTICE_DIGEST, "--said", "안내 읽었어요, 동의해요"])
    err = capsys.readouterr().err
    assert code == 1
    lines = err.rstrip("\n").split("\n")
    assert "paddock login: could not reach the server (offline)" in lines[-2]
    _hint_ok(lines[-1])
    assert CODEX in lines[-1]


@pytest.mark.parametrize("status", [400, 401, 403, 404, 409, 422, 429, 500, 503])
def test_MBR_13_no_hint_on_server_errors(env, server, no_agent, monkeypatch, capsys, status):
    """MBR-13: the server answered (4xx, 5xx): the error is shown as before and no sandbox hint follows, even inside
    Codex."""
    monkeypatch.setenv("CODEX_THREAD_ID", "synthetic-session")
    server.raw_error = (status, {"error": {"code": "synthetic", "message_code": "synthetic.error"}})
    for argv in (["channels", "browse", "gamma"], ["me"]):
        code = cli.main(argv)
        out, err = capsys.readouterr()
        assert code != 0, (argv, status)
        assert HINT_START not in out and HINT_START not in err
        assert "sandbox" not in out + err
    assert len(server.requests) == 2


def test_MBR_13_no_hint_when_online(env, server, no_agent, monkeypatch, capsys):
    """MBR-13: a command that reached the server, and a command with no request at all, end without the hint."""
    monkeypatch.setenv("CODEX_THREAD_ID", "synthetic-session")
    assert cli.main(["me"]) == 0
    assert cli.main(["channels", "browse", "gamma"]) == 0
    out, err = capsys.readouterr()
    assert HINT_START not in out + err
