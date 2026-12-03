"""M11-20 scope 7 (member-agent §14.3): `paddock folders list | on <path> | off <path>` and
`paddock card-types [list] | on <type> | off <type>`.

MBR_11: `folders off` narrows reading at once (the next collector run reads nothing under that folder) and needs no
confirmation; `folders on` widens it, so without the member's words (`--said` / `--said-stdin`) or their own terminal
it changes nothing. Paths go through `realpath` and nothing inside the folder is opened.

GRP_22: `card-types on|off` change the server's sharing scope through `PUT /v1/me/card-types` only with the member's
words or their terminal; without them no request is made at all. `list` reads `sharing_scope` from `GET /v1/me`."""
from __future__ import annotations

import io
import json
import os
import sys

import pytest

from fixtures.inbox import run_at_terminal
from fixtures.sessions import queue_request, write_claude
from paddock_member import cli, wording
from paddock_member import config as member_config
from paddock_member.collector import pipeline as collector
from paddock_member.local import policy

WORDS = "yes, switch my work folder back on"


def _policy_file() -> str | None:
    path = member_config.policies_path()
    return open(path, encoding="utf-8").read() if os.path.exists(path) else None


def _prompts(env) -> str:
    return "\n".join(p for _, p in env.fake.note_prompts())


@pytest.fixture
def folders(env, monkeypatch):
    for k in ("CLAUDECODE", "CODEX_THREAD_ID", "CODEX_TOOL_CALL_ID", "GEMINI_CLI", "CLAUDE_CODE_SESSION_ID"):
        monkeypatch.delenv(k, raising=False)
    work, oss = os.path.join(env.home, "work"), os.path.join(env.home, "oss")
    os.makedirs(work)
    os.makedirs(oss)
    return work, oss


# ============================================================================================ folders


def test_MBR_11_folders_off_stops_collection_on_the_next_run(env, folders, capsys, monkeypatch):
    """`folders off <path>` (no confirmation: it narrows) writes a realpath `sharing: off` entry, and the next collector
    run reads nothing under that folder (a nested folder and a symlink into it included) while another folder goes
    through. Nothing inside the folder is opened to switch it off."""
    work, oss = folders
    nested = os.path.join(work, "client-a")
    os.makedirs(nested)
    link = os.path.join(env.home, "link-to-work")
    os.symlink(work, link)
    opened = []
    real_open = open

    def spy(path, *a, **k):
        if isinstance(path, str) and os.path.realpath(path).startswith(os.path.realpath(work) + os.sep):
            opened.append(path)
        return real_open(path, *a, **k)
    monkeypatch.setattr("builtins.open", spy)
    assert cli.main(["folders", "off", link]) == 0                 # given through the symlink: stored as realpath
    monkeypatch.setattr("builtins.open", real_open)
    out = capsys.readouterr().out
    assert out.startswith("Switched off: ~/work.") and opened == []
    assert [(e["root"], e["sharing"]) for e in policy.folder_entries()] == [(os.path.realpath(work), "off")]

    write_claude(env, sid="w1", cwd=nested, turns=[("EXCLUDED rotate the client ledger", "done")])
    write_claude(env, sid="w2", cwd=link, turns=[("EXCLUDED through the symlink", "done")])
    write_claude(env, sid="o1", cwd=oss, turns=[("Profile the open-source parser", "Found the slow regex.")])
    collector.run(baseline=0.0, force_batch=True)
    assert "EXCLUDED" not in _prompts(env) and "Profile the open-source parser" in _prompts(env)

    assert cli.main(["folders", "list"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("Folders switched off on this Mac: 1") and "- ~/work\n" in out


def test_MBR_11_folders_on_without_words_or_terminal_changes_nothing(env, folders, capsys, monkeypatch):
    """`folders on` without --said, --said-stdin or the member's terminal (an agent's shell) changes nothing; empty,
    placeholder and secret-looking words are refused too."""
    work, _oss = folders
    assert cli.main(["folders", "off", work]) == 0
    before = _policy_file()
    capsys.readouterr()
    assert cli.main(["folders", "on", work]) == 2
    out = capsys.readouterr().out
    assert "Nothing changed." in out and "--said" in out and _policy_file() == before
    for said in ("   ", "<what the member said>", "x" * 501, "yes, my key is ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"):
        assert cli.main(["folders", "on", work, "--said", said]) == 2
    monkeypatch.setenv("CLAUDECODE", "1")                          # an agent's shell is never the member's terminal
    assert cli.main(["folders", "on", work]) == 2
    assert _policy_file() == before and policy.decide(work) == "off"
    assert "ghp_" not in capsys.readouterr().out


def test_MBR_11_folders_on_with_words_or_at_terminal(env, folders, capsys, monkeypatch, terminal):
    """With the member's words (or typed `on` at their terminal) the folder's own entry becomes `on` and the next run
    reads it again; a folder inside another switched-off folder stays off."""
    work, oss = folders
    assert cli.main(["folders", "off", work]) == 0
    assert cli.main(["folders", "on", work, "--said", WORDS]) == 0
    assert "Switched on: ~/work." in capsys.readouterr().out and policy.decide(work) == "on"
    write_claude(env, sid="w3", cwd=work, turns=[("Back on: tune the work parser", "done")])
    collector.run(baseline=0.0, force_batch=True)
    assert "Back on: tune the work parser" in _prompts(env)

    assert cli.main(["folders", "off", work]) == 0
    assert run_at_terminal(terminal, ["folders", "on", work], "no") == 2
    assert policy.decide(work) == "off"
    assert run_at_terminal(terminal, ["folders", "on", work], "on") == 0
    assert policy.decide(work) == "on"

    inner = os.path.join(oss, "inner")
    os.makedirs(inner)
    assert cli.main(["folders", "off", oss]) == 0
    capsys.readouterr()
    assert cli.main(["folders", "on", inner, "--said", WORDS]) == 1
    assert "stays off" in capsys.readouterr().out and policy.decide(inner) == "off"

    monkeypatch.setattr(sys, "stdin", io.StringIO(WORDS + "\n"))
    assert cli.main(["folders", "on", oss, "--said-stdin"]) == 0 and policy.decide(oss) == "on"


def test_MBR_11_folders_unreadable_policy_file_is_never_overwritten(env, folders, capsys):
    work, _oss = folders
    os.makedirs(os.path.dirname(member_config.policies_path()), exist_ok=True)
    with open(member_config.policies_path(), "w") as f:
        f.write("{not json")
    for argv in (["folders", "list"], ["folders", "off", work], ["folders", "on", work, "--said", WORDS]):
        assert cli.main(argv) == 1
    assert _policy_file() == "{not json" and "every folder is treated as off" in capsys.readouterr().out


# ============================================================================================ card types


def _puts(server) -> list[dict]:
    return [r for r in server.requests if r["method"] == "PUT" and r["path"] == "/v1/me/card-types"]


def test_GRP_22_card_types_list_reads_sharing_scope(env, server, capsys):
    server.categories["technical_problems"] = False
    assert cli.main(["card-types"]) == 0
    out = capsys.readouterr().out
    assert "- open-problems: off" in out and "- projects: on" in out and "- availability: on" in out
    assert [(r["method"], r["path"]) for r in server.requests] == [("GET", "/v1/me")]
    assert cli.main(["me"]) == 0
    out = capsys.readouterr().out
    assert "open problems off" in out and "`paddock card-types on <type>`" in out


@pytest.mark.parametrize("argv", [["card-types", "on", "projects"], ["card-types", "off", "open-problems"]])
def test_GRP_22_card_types_change_needs_words_or_terminal(env, server, capsys, monkeypatch, argv):
    """Without the member's words and without their terminal: no request at all (not even a read)."""
    for k in ("CLAUDECODE", "CODEX_THREAD_ID", "CODEX_TOOL_CALL_ID", "GEMINI_CLI"):
        monkeypatch.delenv(k, raising=False)
    assert cli.main(argv) == 2
    assert wording.NEED_CONFIRMATION in capsys.readouterr().out and server.requests == []
    monkeypatch.setenv("CODEX_THREAD_ID", "synthetic-thread")
    assert cli.main(argv) == 2 and server.requests == []
    assert cli.main([*argv, "--said", "<the member's words>"]) == 2 and server.requests == []
    assert cli.main(["card-types", "on", "everything", "--said", "turn it all on"]) == 2 and server.requests == []


def test_GRP_22_card_types_with_words_sends_the_right_body(env, server, capsys, monkeypatch):
    monkeypatch.setenv("CLAUDECODE", "1")
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "synthetic-session-7")
    assert cli.main(["card-types", "off", "open-problems", "--said", "stop sharing my open problems"]) == 0
    [put] = _puts(server)
    assert put["headers"].get("idempotency-key") and put["headers"]["x-paddock-source-agent"] == "claude_code"
    body = put["body"]
    assert body["types"] == {"technical_problems": False} and body["member_words"] == "stop sharing my open problems"
    assert body["session_ref"].startswith("claude_code:") and "confirmed_in_terminal" not in body
    assert server.categories["technical_problems"] is False
    assert "Card type open problems: off." in capsys.readouterr().out
    assert [r["path"] for r in server.requests] == ["/v1/me/card-types"]


def test_GRP_22_card_types_at_terminal(env, server, terminal):
    assert run_at_terminal(terminal, ["card-types", "off", "solved"], "no") == 2
    assert _puts(server) == []
    assert run_at_terminal(terminal, ["card-types", "off", "solved"], "off") == 0
    [put] = _puts(server)
    assert put["body"] == {"types": {"solved": False}, "confirmed_in_terminal": True}
    assert "Paddock stops sharing cards of this type." in terminal.drain()


def test_GRP_22_outbox_points_to_card_types_on(env, server, capsys, monkeypatch):
    """A draft held because its card type is off names the command that turns it on."""
    from paddock_member.outbox import commands as outbox_commands
    d = {"state": "pending", "reason": "sharing_category_off", "sharing_category": "technical_problems"}
    assert outbox_commands._state_text(d) == ("pending: the card type open problems is off "
                                              "(`paddock card-types on open-problems`)")


def test_GRP_22_outbox_list_one_sentence_and_no_channel_line(env, server, capsys, monkeypatch):
    """`outbox list` starts with one sentence; a member in no channel is told the card would reach nobody, once."""
    queue_request(monkeypatch)
    queue_request(monkeypatch, label="Second synthetic card")
    capsys.readouterr()
    assert cli.main(["outbox", "list"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == "2 drafts waiting. Nothing is shared until the member approves one by name."
    assert lines[1] == wording.NO_CHANNEL_CARD and lines.count(wording.NO_CHANNEL_CARD) == 1
    assert cli.main(["outbox", "list", "--format", "json"]) == 0
    assert [v["audience"]["groups"] for v in json.loads(capsys.readouterr().out)] == [[], []]
