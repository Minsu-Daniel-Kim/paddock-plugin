"""M11-19 (Daniel 2026-12-03): the member's agent installs and sets Paddock up, and the member only agrees in their own
words in the conversation (and signs in in the browser). `paddock setup --plan` changes nothing and shows everything;
`paddock setup --plan-digest <d> --said-stdin` applies exactly the plan the member saw, with the member's reply, and
records it; without a reply (or a terminal) nothing is applied; without a login it reads nothing and names the agent's
next command; and nothing installed lets any agent act without the member's permission prompt (BAN-19).

The safety review of 2026-12-03 (Integrator decisions, review-decisions.md) adds: no `--apply` from an agent shell; no
placeholder or Paddock-printed text as consent; the digest covers the effective off-folder list, the targets, the
programs and the release; nothing read before the login, changed lines only and secrets masked; no candidate program
run; an exclusive lock with a fresh plan; Paddock tokens refused and the reply passed on standard input; the first
failing command stops the run and rolls it back; no fixed temporary file; one backup per file per run."""
import fcntl
import io
import json
import os
import re
import stat
import subprocess
import sys

import pytest

from paddock_member import cli
from paddock_member import config as member_config
from paddock_member.install import commands, setup_hooks
from paddock_member.local import policy

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
WORDS = "응, 그 계획대로 설치해 줘. ~/work 폴더는 꺼 줘."
AGENT_SESSION = "synthetic-agent-session-7"
# A synthetic Google-style key (split so no scanner sees a key in this file).
FAKE_KEY = "AIza" + "SyD3x9k2LmN8pQ7rS6tU5vW4xY3zA1bC2dE"
FAKE_POLL_TOKEN = "plt_" + "abcdEFGHijklMNOPqrstUV"
OWN = os.path.join(os.path.dirname(sys.executable), "paddock")


def write_tool(bindir: str, name: str, body: str) -> str:
    p = os.path.join(bindir, name)
    with open(p, "w") as f:
        f.write(f"#!/bin/sh\n{body}\n")
    os.chmod(p, os.stat(p).st_mode | stat.S_IEXEC)
    return p


@pytest.fixture
def home(env, monkeypatch):
    """Settings of the four agents (Claude Code, Codex with a member hook, Gemini CLI, Antigravity), fake `claude` and
    `gemini` executables on PATH that record their arguments (the real CLIs never run here), `paddock` on PATH as a
    link to this install's own executable (as uv links ~/.local/bin/paddock), and this test running inside a Claude
    Code tool shell."""
    h = env.home
    os.makedirs(os.path.join(h, ".codex"))
    json.dump({"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "other-tool notify"}]}]}},
              open(os.path.join(h, ".codex", "hooks.json"), "w"))
    os.makedirs(os.path.join(h, ".gemini", "config"))
    json.dump({"theme": "dark"}, open(os.path.join(h, ".gemini", "settings.json"), "w"))
    os.makedirs(os.path.join(h, ".claude"))
    json.dump({"theme": "dark"}, open(os.path.join(h, ".claude", "settings.json"), "w"))
    os.makedirs(os.path.join(h, "work"))
    bindir = os.path.join(env.tmp, "bin")
    os.makedirs(bindir)
    log = os.path.join(env.tmp, "calls.log")
    write_tool(bindir, "claude", f'echo "claude $*" >> "{log}"')
    write_tool(bindir, "gemini", f'echo "gemini $*" >> "{log}"')
    os.symlink(OWN, os.path.join(bindir, "paddock"))
    monkeypatch.setenv("PATH", bindir + os.pathsep + os.environ["PATH"])
    monkeypatch.setenv("CLAUDECODE", "1")
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", AGENT_SESSION)
    env.bindir = bindir
    env.log = log
    env.bin = os.path.join(bindir, "paddock")
    env.work = os.path.join(h, "work")
    env.calls = lambda: open(log).read().splitlines() if os.path.exists(log) else []
    return env


IGNORED = re.compile(r"/\.paddock(?:$|/setup\.lock$|/backups(?:/|$)|/setup_(?:consent|pending)\.json$)")


def tree(root: str, keep_ours: bool = False) -> dict:
    """Every file and folder under `root`, with its content and mode: anything written shows up. Unless `keep_ours`,
    the setup lock file, the backups and the consent record are left out (a refused or rolled-back run may leave
    those)."""
    out = {}
    for d, dirs, files in os.walk(root):
        for name in dirs:
            out[os.path.join(d, name)] = ("dir", stat.S_IMODE(os.stat(os.path.join(d, name)).st_mode))
        for name in files:
            p = os.path.join(d, name)
            out[p] = (open(p, "rb").read(), stat.S_IMODE(os.stat(p).st_mode))
    return out if keep_ours else {k: v for k, v in out.items() if not IGNORED.search(k)}


def plan_json(capsys, *folders) -> dict:
    args = ["setup", "--plan", "--format", "json"] + [x for f in folders for x in ("--off-folder", f)]
    assert cli.main(args) == 0
    return json.loads(capsys.readouterr().out)


def apply_with_reply(monkeypatch, digest: str, reply: str, *folders) -> int:
    """The documented agent path: the member's reply on standard input."""
    monkeypatch.setattr(sys, "stdin", io.StringIO(reply + "\n"))
    args = ["setup", "--plan-digest", digest] + [x for f in folders for x in ("--off-folder", f)] + ["--said-stdin"]
    return cli.main(args)


def records() -> list:
    return json.load(open(commands.setup_consent_path()))["records"]


# --------------------------------------------------------------------------- the agent path


def test_GRP_23_setup_plan_changes_nothing(home, capsys, monkeypatch):
    """GRP-23: `--plan` (text and JSON) and a bare `paddock setup` in an agent shell change no file, run no command and
    show the agents found, every file and command (with the program's path), the folders that will be off, the folder
    question, the consent record it will write and the plan_digest; the digest does not depend on the time."""
    before = tree(home.home, keep_ours=True)
    assert cli.main(["setup", "--plan"]) == 0
    text = capsys.readouterr().out
    assert "Agents found: Claude Code, Codex, Gemini CLI, Antigravity" in text
    assert commands.AGENT_FOLDER_QUESTION in text
    for path in (member_config.config_path(), member_config.policies_path(), home.home + "/.codex/hooks.json",
                 home.home + "/.gemini/settings.json", home.home + "/.gemini/config/hooks.json"):
        assert f"  - {path}" in text, path
    assert f"  - {commands.setup_consent_path()} (appended when applied" in text                       # P2: the consent record
    claude = os.path.realpath(os.path.join(home.bindir, "claude"))
    assert f"{claude} plugin install {setup_hooks.PLUGIN_ID} --scope user" in text            # the program's own path
    assert f'"command": "{home.bin} hook codex Stop"' in text                                # the changed lines
    assert re.search(r"^plan_digest: [0-9a-f]{16}$", text, re.M) and "auto-allow" in text

    doc = plan_json(capsys, home.work)
    assert doc["logged_in"] is True and doc["first_install"] is False
    assert [a["agent"] for a in doc["agents"]] == ["claude_code", "codex", "gemini_cli", "antigravity"]
    assert doc["off_folders"] == [home.work]
    assert {c["kind"] for c in doc["changes"]} == {"paddock_config", "paddock_policy", "codex", "gemini", "antigravity"}
    assert [c["argv"][:3] for c in doc["commands"]][:3] == [["claude", "plugin", "marketplace"],
                                                            ["claude", "plugin", "install"],
                                                            ["claude", "plugin", "update"]]
    assert {c["exe"] for c in doc["commands"]} == {claude, os.path.realpath(os.path.join(home.bindir, "gemini"))}
    assert doc["consent_record"]["path"] == commands.setup_consent_path() and doc["apply_reply"] == "stdin"
    assert doc["plan_digest"] != plan_json(capsys)["plan_digest"]                    # the folders are part of the plan

    monkeypatch.setattr(setup_hooks.time, "strftime", lambda fmt, *a: "2030-01-01T00:00:00Z")
    assert plan_json(capsys, home.work)["plan_digest"] == doc["plan_digest"]

    assert cli.main(["setup"]) == 0                                                  # bare, in an agent shell
    bare = capsys.readouterr().out
    assert "nothing was applied" in bare and "plan_digest:" in bare
    assert tree(home.home, keep_ours=True) == before and home.calls() == [] and home.auth.logins == 0


def test_GRP_23_setup_said_applies_and_records_words(home, capsys, monkeypatch):
    """GRP-23: with the digest of the plan the member saw and their reply on standard input, the plan is applied
    (backups, hooks, the plugin commands, the switched-off folder) and the reply, the digest and a digest of the off
    folders are recorded locally (mode 600, no folder path), marked "applied"."""
    doc = plan_json(capsys, home.work)
    rc = apply_with_reply(monkeypatch, doc["plan_digest"], WORDS, home.work)
    out = capsys.readouterr().out
    assert rc == 0, out
    codex = json.load(open(home.home + "/.codex/hooks.json"))
    assert [x["command"] for g in codex["hooks"]["Stop"] for x in g["hooks"]] == ["other-tool notify",
                                                                                f"{home.bin} hook codex Stop"]
    assert policy.decide(os.path.join(home.work, "client", "repo")) == "off"
    assert member_config.load() == {"schema": 1, "auto_collect": True, "ask_before_send": True}
    calls = home.calls()
    assert any(c.startswith("claude plugin marketplace add ") for c in calls)
    assert f"claude plugin install {setup_hooks.PLUGIN_ID} --scope user --config auto_collect=true " \
           "--config ask_before_send=true" in calls
    assert len(os.listdir(os.path.join(member_config.paddock_dir(), "backups"))) == 1
    path = commands.setup_consent_path()
    assert os.path.dirname(path) == os.path.dirname(member_config.config_path())      # next to consent.json
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    assert home.work not in open(path).read()                                       # P1: no folder path stored
    record = json.load(open(path))
    assert record["schema"] == 1 and len(record["records"]) == 1
    r = record["records"][0]
    assert r["member_words"] == WORDS and r["plan_digest"] == doc["plan_digest"] and r["method"] == "member_words"
    assert r["off_folders_digest"] == commands.folders_digest([home.work]) and r["result"] == "applied"
    assert r["source_agent"] == "claude_code"
    assert re.fullmatch(r"claude_code:[0-9a-f]{12}", r["session_ref"]) and AGENT_SESSION not in json.dumps(record)
    assert "Recorded the member's reply" in out and "/reload-plugins" in out and "\nLogin: " in out  # ends with doctor
    assert commands.NEXT_HANDLE in out and commands.NEXT_CHANNEL in out              # server unknown: both next steps
    assert setup_hooks.plan(home.bin, off_folders=[home.work])["changes"] == []      # applied exactly that plan


def test_GRP_23_setup_without_words_or_tty_applies_nothing(home, capsys, monkeypatch):
    """GRP-23: without the member's reply nothing is applied: a bare `paddock setup` in an agent shell, `--apply` from
    an agent shell, a digest without a reply, a reply without a digest, an empty or secret-looking reply, a digest of
    another plan (other folders), a reply with `--apply`, and outside an agent shell without a terminal (as before).
    Nothing printed points an agent at `--apply`."""
    digest = plan_json(capsys, home.work)["plan_digest"]
    before = tree(home.home)
    secret = "sk-" + "proj-" + "Ab3dE5fG7hJ9kL1mN3pQ5rS7tU9vW1xY3z"
    refused = [
        ["setup", "--apply"],
        ["setup", "--apply", "--off-folder", home.work],
        ["setup", "--plan-digest", digest, "--off-folder", home.work],
        ["setup", "--off-folder", home.work, "--said", WORDS],
        ["setup", "--plan-digest", digest, "--off-folder", home.work, "--said", ""],
        ["setup", "--plan-digest", digest, "--off-folder", home.work, "--said", f"응 설치해 줘 {secret}"],
        ["setup", "--plan-digest", digest, "--said", WORDS],                         # the member saw ~/work off
        ["setup", "--plan-digest", "0" * 16, "--off-folder", home.work, "--said", WORDS],
        ["setup", "--plan-digest", digest, "--off-folder", home.work, "--said", WORDS, "--apply"],
        ["setup", "--plan", "--said", WORDS],
        ["setup", "--plan-digest", digest, "--said", WORDS, "--said-stdin"],
    ]
    for argv in refused:
        assert cli.main(argv) == 2, argv
        out = capsys.readouterr().out
        assert secret not in out and "--apply" not in out.replace("reply and --apply", ""), argv
    assert cli.main(["setup", "--off-folder", home.work]) == 0                      # agent shell: the plan only
    out = capsys.readouterr()
    assert "nothing was applied" in out.out and "--apply" not in out.out + out.err
    for k in ("CLAUDECODE", "CLAUDE_CODE_SESSION_ID"):                               # no agent shell, no terminal
        monkeypatch.delenv(k)
    monkeypatch.setattr(commands, "_tty_line", lambda prompt: None)
    assert cli.main(["setup", "--off-folder", home.work]) == 0
    assert "Not applied" in capsys.readouterr().out
    assert tree(home.home) == before and home.calls() == []
    assert not os.path.exists(commands.setup_consent_path())


def test_GRP_23_setup_apply_refused_in_agent_shell(home, capsys, monkeypatch):
    """GRP-23 (review P0-1): `--apply` from a recognised agent shell without a terminal is refused, logged in or not,
    for every agent marker; nothing is written, no consent is recorded, and the agent path is named."""
    before = tree(home.home, keep_ours=True)
    for marker in ("CLAUDECODE", "CODEX_THREAD_ID", "CODEX_TOOL_CALL_ID", "GEMINI_CLI"):
        monkeypatch.delenv("CLAUDECODE", raising=False)
        monkeypatch.setenv(marker, "1")
        assert cli.main(["setup", "--apply", "--off-folder", home.work]) == 2, marker
        out = capsys.readouterr().out
        assert "nothing is applied without the member's reply" in out
        monkeypatch.delenv(marker)
    assert tree(home.home, keep_ours=True) == before and home.calls() == []


def test_GRP_23_setup_placeholder_or_printed_text_is_not_consent(home, capsys, monkeypatch):
    """GRP-23 (review P0-2): the plan's apply text has no reply filled in, and running it as printed, a `<...>`
    template, a reply that is only spaces, or any phrase Paddock printed is refused; nothing is applied."""
    doc = plan_json(capsys, home.work)
    assert "--said " not in doc["apply"] and "--said-stdin" in doc["apply"]
    assert commands.REPLY_PLACEHOLDER in doc["apply"].splitlines()
    before = tree(home.home)
    for reply in (commands.REPLY_PLACEHOLDER, "<the member's words>", "<멤버의 말>", "   ", "\t\n",
                  "응 <the member's reply, verbatim>", commands.AGENT_FOLDER_QUESTION, commands.AGENT_PATH,
                  commands.NEXT_CHANNEL):
        assert apply_with_reply(monkeypatch, doc["plan_digest"], reply, home.work) == 2, reply
        assert "Nothing was changed" in capsys.readouterr().out
    assert tree(home.home) == before and home.calls() == [] and not os.path.exists(commands.setup_consent_path())


def test_GRP_23_setup_digest_covers_existing_off_folders(home, capsys, monkeypatch):
    """GRP-23 (review P0-3): two plans with the same pending edits but a different effective off-folder list (one
    already switched off before) have different digests, so a folder switched back on in between is not applied
    under the digest the member saw."""
    other = os.path.join(home.home, "employer")
    os.makedirs(other)
    member_config.write_json_atomic(member_config.policies_path(), {"schema": 1, "projects": [
        {"root": other, "project_key": "k", "sharing": "off", "updated_at": "2026-12-01T00:00:00Z"}]})
    shown = plan_json(capsys)
    assert shown["off_folders"] == [other]
    member_config.write_json_atomic(member_config.policies_path(), {"schema": 1, "projects": [
        {"root": other, "project_key": "k", "sharing": "on", "updated_at": "2026-12-02T00:00:00Z"}]})
    now = setup_hooks.plan(home.bin)
    assert [c["kind"] for c in now["changes"]] == [c["kind"] for c in shown["changes"]]   # same pending edits
    assert setup_hooks.plan_digest(now) != shown["plan_digest"]
    assert apply_with_reply(monkeypatch, shown["plan_digest"], WORDS) == 2
    assert "differs from the one shown to the member" in capsys.readouterr().out and home.calls() == []


# --------------------------------------------------------------------------- first install: one question, one yes

OPENED: list[str] = []
_RECORDING = [False]


def _audit(event, args):
    if _RECORDING[0] and event == "open" and args and isinstance(args[0], (str, bytes)):
        OPENED.append(os.fsdecode(args[0]))


sys.addaudithook(_audit)


@pytest.fixture
def opened():
    """Every file opened between `start()` and `stop()` (Python's `open` audit event: `open`, `os.open`, `io.open`)."""
    OPENED.clear()

    class Rec:
        files = OPENED

        @staticmethod
        def start():
            _RECORDING[0] = True

        @staticmethod
        def stop():
            _RECORDING[0] = False
    yield Rec
    _RECORDING[0] = False


def logged_out(home) -> None:
    home.auth.notice, home.auth.token = None, None


def first_question(capsys, *folders) -> dict:
    args = ["setup", "--plan", "--format", "json"] + [x for f in folders for x in ("--off-folder", f)]
    assert cli.main(args) == 0
    return json.loads(capsys.readouterr().out)


def test_MBR_13_one_yes_question_reads_nothing(home, capsys, monkeypatch, opened):
    """MBR-13 (M11-20 scope 8, member-agent §14.1): before the first sign-in, `--plan`, a bare setup in an
    agent shell and a reply for another question read no agent settings, folder policy, git config or session file
    (the files opened are recorded), run no program and change nothing. The one question carries the notice lines
    unchanged, what setup will do, the folder line and one digest over both."""
    def forbidden(*a, **k):
        raise AssertionError("read before the first sign-in")
    monkeypatch.setattr(setup_hooks, "plan", forbidden)
    monkeypatch.setattr(setup_hooks, "foreign_stop", forbidden)
    monkeypatch.setattr(policy, "_entries", forbidden)
    monkeypatch.setattr(policy, "project_key", forbidden)
    monkeypatch.setattr(subprocess, "run", forbidden)
    logged_out(home)
    before = tree(home.home, keep_ours=True)
    opened.start()
    doc = first_question(capsys, home.work)
    assert doc["logged_in"] is False and doc["first_install"] is True and "changes" not in doc and "diff" not in doc
    assert doc["notice"] == home.auth.notice_lines() and doc["notice_digest"] == home.auth.notice_digest()
    assert doc["folder_question"] == commands.AGENT_FOLDER_QUESTION and doc["outline"]["off_folders"] == [home.work]
    kinds = {f["kind"]: f["hooks"] for f in doc["outline"]["files"]}
    assert kinds["codex"] == ["Stop", "SessionStart", "UserPromptSubmit"] and kinds["antigravity"]
    assert re.fullmatch(r"[0-9a-f]{16}", doc["plan_digest"]) and REPLY_HEREDOC.search(doc["apply"])
    assert cli.main(["setup", "--plan"]) == 0
    text = capsys.readouterr().out
    assert text.startswith(home.auth.notice_lines())                                 # the notice lines first, unchanged
    for line in ("What setup will do on this Mac", "Codex: add hooks Stop, SessionStart, UserPromptSubmit",
                 "Sign you in", "No permission rule or auto-allow entry", commands.AGENT_FOLDER_QUESTION,
                 commands.FIRST_AGENT_LINE):
        assert line in text, line
    assert cli.main(["setup"]) == 0                                                  # bare, in an agent shell
    assert commands.AGENT_FOLDER_QUESTION in capsys.readouterr().out
    assert apply_with_reply(monkeypatch, "0" * 16, WORDS, home.work) == 2            # another question's digest
    assert "not the question the member was shown" in capsys.readouterr().out
    opened.stop()
    agent_dirs = [os.path.join(home.home, d) for d in (".claude", ".codex", ".gemini")]
    read = [p for p in opened.files if any(os.path.realpath(p).startswith(d) for d in agent_dirs)
            or p.endswith(("projects.json", ".gitconfig", ".jsonl"))]
    assert read == [], read
    assert home.auth.logins == 0 and tree(home.home, keep_ours=True) == before and home.calls() == []


REPLY_HEREDOC = re.compile(r"--said-stdin <<'(PADDOCK_REPLY_[0-9A-F]{12})'\n\(the member's reply, verbatim\)\n\1$")


def test_MBR_13_one_yes_logs_in_and_installs(home, capsys, monkeypatch):
    """MBR-13: one reply to the one question records the setup reply, starts the browser sign-in and applies the plan;
    nothing is asked again when the real plan does nothing beyond what was shown."""
    logged_out(home)
    doc = first_question(capsys, home.work)
    assert apply_with_reply(monkeypatch, doc["plan_digest"], WORDS, home.work) == 0
    out = capsys.readouterr().out
    assert home.auth.login_starts == 1 and home.auth.logins == 1                    # the browser sign-in, no words
    assert setup_hooks.plan(home.bin, off_folders=[home.work])["changes"] == []      # installed, folder off
    r = records()[-1]
    assert r["result"] == "applied" and r["first_digest"] == doc["plan_digest"] and r["member_words"] == WORDS
    assert re.fullmatch(r"[0-9a-f]{16}", r["plan_digest"]) and r["extra_off_folders"] == 0
    assert not os.path.exists(commands.setup_pending_path()) and "differs" not in out
    assert commands.NEXT_HANDLE in out


def test_MBR_13_one_yes_waits_for_the_sign_in(home, capsys, monkeypatch):
    """MBR-13: while the member signs in, nothing is installed and the agent is told to run `paddock setup --continue`,
    which applies once the sign-in is done."""
    logged_out(home)
    before = tree(home.home)
    doc = first_question(capsys, home.work)
    home.auth.login_rc = 3
    assert apply_with_reply(monkeypatch, doc["plan_digest"], WORDS, home.work) == 3
    assert commands.CONTINUE in capsys.readouterr().out
    after = tree(home.home)
    changed = {k for k in after.keys() | before.keys() if after.get(k) != before.get(k)}
    assert {os.path.basename(k) for k in changed} <= {"policies", "projects.json"}   # only the folder exclusion
    assert policy.decide(home.work) == "off"                                         # in force before the sign-in
    assert home.calls() == [] and os.path.exists(commands.setup_pending_path())
    assert cli.main(["setup", "--continue"]) == 3                                    # still waiting
    home.auth.login_rc = 0
    assert cli.main(["setup", "--continue"]) == 0
    assert setup_hooks.plan(home.bin, off_folders=[home.work])["changes"] == [] and records()[-1]["result"] == "applied"


def test_MBR_13_one_yes_failed_sign_in_installs_nothing(home, capsys, monkeypatch):
    """MBR-13: a declined, expired or failed sign-in installs nothing, and nothing is left waiting."""
    logged_out(home)
    before = tree(home.home)
    doc = first_question(capsys, home.work)
    home.auth.login_rc = 1
    assert apply_with_reply(monkeypatch, doc["plan_digest"], WORDS, home.work) == 1
    assert "nothing was installed" in capsys.readouterr().out
    after = tree(home.home)
    changed = {k for k in after.keys() | before.keys() if after.get(k) != before.get(k)}
    assert {os.path.basename(k) for k in changed} <= {"policies", "projects.json"}
    assert home.calls() == [] and not os.path.exists(commands.setup_pending_path())
    assert records()[-1]["result"] == "login_failed"
    assert cli.main(["setup", "--continue"]) == 2 and "no first install is waiting" in capsys.readouterr().out


def test_MBR_13_one_yes_reasks_only_what_differs(home, capsys, monkeypatch):
    """MBR-13: when, after the sign-in, the real plan would do something the question did not show (here a Codex home
    that appeared while the member signed in), nothing is applied; only the differing line is shown with the
    logged-in apply command, and the member's yes to it applies."""
    logged_out(home)
    doc = first_question(capsys, home.work)
    home.auth.login_rc = 3
    assert apply_with_reply(monkeypatch, doc["plan_digest"], WORDS, home.work) == 3
    capsys.readouterr()
    other = os.path.join(home.home, "codex-two")
    os.makedirs(other)
    monkeypatch.setenv("CODEX_HOME", other)
    home.auth.login_rc = 0
    before = tree(home.home)
    assert cli.main(["setup", "--continue"]) == 2
    out = capsys.readouterr().out
    assert f"+ change {os.path.join(other, 'hooks.json')}" in out and "nothing was applied" in out
    assert out.count("+ ") == 1 and records()[-1]["result"] == "replan"
    assert tree(home.home) == before and home.calls() == []
    digest = re.search(r"--plan-digest ([0-9a-f]{16})", out).group(1)
    assert apply_with_reply(monkeypatch, digest, "응 그것도 괜찮아", home.work) == 0
    assert setup_hooks.plan(home.bin, off_folders=[home.work])["changes"] == []


def test_MBR_13_one_yes_folders_named_in_the_reply(home, capsys, monkeypatch):
    """MBR-13 (Integrator decision 2026-12-03): folders the member names in their reply are added with --off-folder
    outside the digest (they only narrow what is read), recorded and shown; anything else must match the digest."""
    logged_out(home)
    doc = first_question(capsys)
    assert doc["outline"]["off_folders"] == []
    assert apply_with_reply(monkeypatch, doc["plan_digest"], WORDS, home.work) == 0
    out = capsys.readouterr().out
    assert "Also kept off, as the member asked: " + home.work in out
    assert home.work in setup_hooks.off_folders_after(setup_hooks.plan(home.bin))
    assert records()[-1]["extra_off_folders"] == 1 and home.work not in json.dumps(records())


def test_GRP_23_setup_plan_shows_changed_lines_only_and_masks_secrets(home, capsys):
    """GRP-23 (review P0-4): after the login the plan shows only changed lines, never the unchanged context around a
    hook insertion, and a secret-looking value in any line it prints (a file reformatted on rewrite, a Paddock token)
    is masked, in text and JSON."""
    path = os.path.join(home.home, ".gemini", "settings.json")
    with open(path, "w") as f:                       # unchanged keys around the hook insertion, one-line formatting
        f.write(json.dumps({"apiKey": FAKE_KEY, "hooks": {}, "theme": "dark", "note": FAKE_POLL_TOKEN}))
    assert cli.main(["setup", "--plan"]) == 0
    text = capsys.readouterr().out
    doc = plan_json(capsys)
    for out in (text, json.dumps(doc)):
        assert FAKE_KEY not in out and FAKE_POLL_TOKEN not in out
    synthetic = {"changes": [{"kind": "gemini", "path": path, "before": '{"a": 1}\n',
                              "after": f'{{"a": 1, "apiKey": "{FAKE_KEY}", "t": "{FAKE_POLL_TOKEN}"}}\n'}],
                 "commands": [], "notes": [f"note {FAKE_KEY}"]}
    shown = setup_hooks.render(synthetic)                                           # a changed line with secrets
    assert FAKE_KEY not in shown and FAKE_POLL_TOKEN not in shown and "[REDACTED:" in shown
    path2 = os.path.join(home.home, ".codex", "hooks.json")                       # pretty-printed: no context lines
    with open(path2, "w") as f:
        f.write(json.dumps({"theme": "dark", "hooks": {"Stop": [{"hooks": [
            {"type": "command", "command": "other-tool notify"}]}]}, "zzz": "kept-unchanged-value"}, indent=2) + "\n")
    assert cli.main(["setup", "--plan"]) == 0
    text = capsys.readouterr().out
    assert "kept-unchanged-value" not in text and "other-tool notify" not in text
    assert f'"command": "{home.bin} hook codex Stop"' in text


def test_GRP_23_setup_never_runs_a_candidate_program(home, capsys, monkeypatch):
    """GRP-23 (review P0-5): neither `--bin` nor a `paddock` on PATH is run to identify it; one that is not this
    install's own executable is refused (`--bin`) or ignored (PATH), and the hooks use this install's own path. Without
    `paddock` on PATH (the README's off-PATH fallback) setup still finds itself."""
    marker = os.path.join(home.tmp, "ran")
    rogue = write_tool(home.tmp, "rogue-paddock", f'touch "{marker}"; echo "paddock-member 0.2.0"')
    before = tree(home.home, keep_ours=True)
    assert cli.main(["setup", "--plan", "--bin", rogue]) == 2
    assert "is not the paddock install that is running" in capsys.readouterr().out
    os.unlink(home.bin)
    write_tool(home.bindir, "paddock", f'touch "{marker}"; echo "paddock-member 0.2.0"')
    doc = plan_json(capsys)
    assert not os.path.exists(marker)
    assert f"{OWN} hook codex Stop" in doc["diff"] and home.bin not in doc["diff"]
    os.unlink(home.bin)                                                              # off PATH
    doc = plan_json(capsys)
    assert f"{OWN} hook codex Stop" in doc["diff"]
    assert not os.path.exists(marker) and tree(home.home, keep_ours=True) == before


# --------------------------------------------------------------------------- P1


def test_GRP_23_setup_takes_the_lock_and_plans_again(home, capsys, monkeypatch):
    """GRP-23 (review P1): apply waits for the exclusive setup lock and gives up when another setup holds it; under the
    lock it plans again from the files as they are, so a folder switched off by another setup after the plan was shown
    is never overwritten with the older snapshot."""
    doc = plan_json(capsys, home.work)
    monkeypatch.setattr(commands, "LOCK_WAIT_S", 0.3)
    lock = os.path.join(member_config.ensure_dir(member_config.paddock_dir()), "setup.lock")
    fd = os.open(lock, os.O_RDWR | os.O_CREAT, 0o600)
    fcntl.flock(fd, fcntl.LOCK_EX)
    try:
        assert apply_with_reply(monkeypatch, doc["plan_digest"], WORDS, home.work) == 2
        assert "Another paddock setup is running" in capsys.readouterr().out
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)
    assert home.calls() == [] and not os.path.exists(member_config.policies_path())

    other = os.path.join(home.home, "employer")
    real_lock = commands.setup_lock

    def lock_after_another_setup():                  # another setup switches a folder off before we get the lock
        member_config.write_json_atomic(member_config.policies_path(), {"schema": 1, "projects": [
            {"root": other, "project_key": "k", "sharing": "off", "updated_at": "2026-12-03T00:00:00Z"}]})
        return real_lock()
    monkeypatch.setattr(commands, "setup_lock", lock_after_another_setup)
    assert apply_with_reply(monkeypatch, doc["plan_digest"], WORDS, home.work) == 2
    assert "differs from the one shown to the member" in capsys.readouterr().out
    assert [e["root"] for e in json.load(open(member_config.policies_path()))["projects"]] == [other]
    assert home.calls() == []


def test_GRP_23_setup_reply_tokens_refused_and_stdin_is_literal(home, capsys, monkeypatch):
    """GRP-23 (review P1): a reply holding a Paddock poll or login token is refused and not stored; the documented
    form (a quoted heredoc on standard input) passes the reply to paddock literally, without shell expansion."""
    doc = plan_json(capsys, home.work)
    for reply in (f"응 {FAKE_POLL_TOKEN}", "응 pdt_" + "A" * 43):
        assert apply_with_reply(monkeypatch, doc["plan_digest"], reply, home.work) == 2
        out = capsys.readouterr().out
        assert "token" in out and FAKE_POLL_TOKEN not in out
    assert not os.path.exists(commands.setup_consent_path()) and home.calls() == []
    reply = "응, 그대로 해 줘 $HOME `whoami` $(id) 'quoted' \"double\""
    script = ("\"$PY\" -I -c 'import sys; sys.path[:0] = sys.argv[1:]; from paddock_member.install import commands; "
              "sys.stdout.write(commands.read_said_stdin(sys.stdin))' \"$SRC\" <<'PADDOCK_REPLY'\n"
              f"{reply}\nPADDOCK_REPLY\n")
    src = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(commands.__file__))))
    got = subprocess.run(["/bin/sh", "-c", script], capture_output=True, text=True, timeout=20,
                         env={**os.environ, "SRC": src, "PY": sys.executable}).stdout
    assert got == reply
    assert apply_with_reply(monkeypatch, doc["plan_digest"], reply, home.work) == 0
    assert records()[-1]["member_words"] == reply


def test_GRP_23_setup_binds_the_programs_it_runs(home, capsys, monkeypatch):
    """GRP-23 (review P1): the plan names each command's program by its resolved absolute path, the digest covers it,
    and apply runs exactly that path: another `claude` first on PATH after the plan was shown changes the digest."""
    doc = plan_json(capsys, home.work)
    other = os.path.join(home.tmp, "other-bin")
    os.makedirs(other)
    write_tool(other, "claude", f'echo "other-claude $*" >> "{home.log}"')
    monkeypatch.setenv("PATH", other + os.pathsep + os.environ["PATH"])
    assert plan_json(capsys, home.work)["plan_digest"] != doc["plan_digest"]
    assert apply_with_reply(monkeypatch, doc["plan_digest"], WORDS, home.work) == 2
    assert home.calls() == []
    seen = []
    p = setup_hooks.plan(home.bin, off_folders=[home.work])

    def runner(argv, **kw):
        seen.append(argv[0])

        class CP:
            returncode, stdout, stderr = 0, "", ""
        return CP()
    _log, ok = setup_hooks.apply_checked(p, home.bin, runner=runner)
    assert ok and set(seen) == {os.path.realpath(os.path.join(other, "claude")),
                                os.path.realpath(os.path.join(home.bindir, "gemini"))}


@pytest.mark.parametrize("failure", ["marketplace_add_fails", "wrong_commit"])
def test_GRP_23_setup_failed_install_command_rolls_back(home, capsys, monkeypatch, failure):
    """GRP-23 (review P1): the first failing install command (an exit code, or a marketplace clone not at the commit
    this CLI was installed from) stops the run: the later commands do not run, every file this run changed is
    restored, setup exits non-zero, and the consent record says "failed"."""
    if failure == "marketplace_add_fails":
        write_tool(home.bindir, "claude",
                   f'echo "claude $*" >> "{home.log}"; case "$*" in *"marketplace add"*) exit 1;; esac')
    else:
        monkeypatch.setattr(setup_hooks, "release_commit", lambda: "a" * 40)
        monkeypatch.setattr(setup_hooks, "marketplace_commit", lambda cfg, runner=None: "b" * 40)
    doc = plan_json(capsys, home.work)
    before = tree(home.home)
    assert apply_with_reply(monkeypatch, doc["plan_digest"], WORDS, home.work) == 1
    out = capsys.readouterr().out
    assert "FAILED claude plugin marketplace add" in out and "restored" in out
    assert tree(home.home) == before
    assert [c.split()[:4] for c in home.calls()] == [["claude", "plugin", "marketplace", "add"]]
    assert records()[-1]["result"] == "failed"


def test_GRP_23_setup_never_writes_through_a_planted_temp_file(home, capsys, monkeypatch):
    """GRP-23 (review P1): a hook file is replaced through a new temporary file; a symlink planted at the old fixed
    temporary name (or any sibling) is never written through."""
    victim = os.path.join(home.home, "victim.txt")
    with open(victim, "w") as f:
        f.write("member's own file\n")
    hooks = os.path.join(home.home, ".codex", "hooks.json")
    os.symlink(victim, hooks + f".{setup_hooks.HOOK_KEY}.tmp")
    doc = plan_json(capsys, home.work)
    assert apply_with_reply(monkeypatch, doc["plan_digest"], WORDS, home.work) == 0
    assert open(victim).read() == "member's own file\n"
    assert "paddock" in open(hooks).read()


def test_GRP_23_setup_keeps_one_backup_per_file_per_run(home, capsys, monkeypatch):
    """GRP-23 (review P1): each file is backed up once per run, before the first change; a later command of the same
    run (Claude's marketplace add, install and update all touch settings.json) does not overwrite that backup. Same
    for uninstall."""
    settings = os.path.join(home.home, ".claude", "settings.json")
    original = open(settings).read()
    write_tool(home.bindir, "claude",
               f'echo "claude $*" >> "{home.log}"; echo "{{\\"step\\": \\"$3\\"}}" > "$CLAUDE_CONFIG_DIR/settings.json"')
    doc = plan_json(capsys, home.work)
    assert apply_with_reply(monkeypatch, doc["plan_digest"], WORDS, home.work) == 0
    capsys.readouterr()
    runs = os.listdir(os.path.join(member_config.paddock_dir(), "backups"))
    assert len(runs) == 1
    backup = os.path.join(member_config.paddock_dir(), "backups", runs[0], settings.strip("/").replace("/", "__"))
    assert open(backup).read() == original
    changed = open(settings).read()
    monkeypatch.delenv("CLAUDECODE")
    assert cli.main(["uninstall", "--apply"]) == 0
    capsys.readouterr()
    runs2 = sorted(set(os.listdir(os.path.join(member_config.paddock_dir(), "backups"))) - set(runs))
    assert len(runs2) == 1
    backup2 = os.path.join(member_config.paddock_dir(), "backups", runs2[0], settings.strip("/").replace("/", "__"))
    assert open(backup2).read() == changed


# --------------------------------------------------------------------------- next steps and auto-allow


@pytest.mark.parametrize("profile,groups,expected", [
    ({"handle": None}, [], ["NEXT_HANDLE", "NEXT_CHANNEL", "NEXT_PROFILE"]),
    ({"handle": "avery-sample"}, [], ["NEXT_CHANNEL", "NEXT_PROFILE"]),
    ({"handle": "avery-sample"}, [{"slug": "builders"}], ["NEXT_PROFILE"]),   # no profile shared from this Mac yet
])
def test_GRP_23_setup_ends_with_handle_and_group_next_steps(home, monkeypatch, profile, groups, expected):
    """GRP-23 (coherence review F2): after setup the agent is told what is still missing: a handle (group commands need
    one) and a group (in no group, approved cards stay "only me" and no introductions happen), and the profile setup
    until a profile was shared from this Mac (CG-25)."""
    from paddock_member import api
    monkeypatch.setattr(api.Api, "profile", lambda self, source_agent="manual": {"data": profile})
    monkeypatch.setattr(api.Api, "groups_mine", lambda self, source_agent="manual": {"data": {"groups": groups}})
    steps = commands.next_steps("claude_code")
    assert steps[1:] == [getattr(commands, name) for name in expected]
    assert bool(steps) == bool(expected)
    assert all("--said" in line for line in steps[1:])
    terminal = commands.next_steps("manual", agent=False)
    assert all("--said" not in line for line in terminal)


AUTO_ALLOW = re.compile(r'"(?:permissions|allow|allowedTools|allowed-tools|autoApprove|defaultMode|'
                        r'bypassPermissions|trust(?:ed)?_?\w*|approval_policy|sandbox_mode)"|allowed-tools|'
                        r"dangerously|PermissionRequest|PreToolUse|prefix_rule", re.I)


def test_MBR_13_setup_said_never_installs_auto_allow(home, capsys, monkeypatch):
    """MBR-13 / BAN-19: the agent path installs no permission rule, auto-allow entry, trust setting or approval hook
    for any agent: every file setup writes, every command it runs, and the plugin it installs are free of them."""
    doc = plan_json(capsys, home.work)
    assert not AUTO_ALLOW.search(doc["diff"])
    before = tree(home.home, keep_ours=True)
    assert apply_with_reply(monkeypatch, doc["plan_digest"], WORDS, home.work) == 0
    capsys.readouterr()
    after = tree(home.home, keep_ours=True)
    written = {p: v for p, v in after.items() if before.get(p) != v and v[0] != "dir"}
    assert written                                                                   # setup did write
    for p, (content, _mode) in written.items():
        if "/backups/" in p:
            continue
        assert not AUTO_ALLOW.search(content.decode("utf-8", "replace")), p
    assert not any(os.path.basename(p) in ("config.toml", "default.rules") or "/rules/" in p for p in written)
    assert json.load(open(home.home + "/.claude/settings.json")) == {"theme": "dark"}  # only the fake CLI touched it
    for call in home.calls():
        assert not AUTO_ALLOW.search(call), call
        assert call.split()[:3] in (["claude", "plugin", "marketplace"], ["claude", "plugin", "install"],
                                    ["claude", "plugin", "update"], ["gemini", "extensions", "install"]), call
    plugin = os.path.join(ROOT, "plugins", "paddock")
    for d, _dirs, files in os.walk(plugin):                                          # what the plugin installs
        for name in files:
            text = open(os.path.join(d, name), encoding="utf-8", errors="replace").read()
            assert not re.search(r"allowed-tools|PermissionRequest|PreToolUse|bypassPermissions", text), name


def test_GRP_23_release_commit_comes_from_the_install_record(monkeypatch):
    """GRP-23 (review P1): the commit the plugin must come from is the one uv recorded when it installed this CLI from
    the plugin repository (`direct_url.json`, PEP 610; the shape observed for `uv tool install git+...@v0.2.0`); any
    other install record gives no commit (nothing to check against)."""
    repo, tag = setup_hooks.release()
    commit = "c9149ba7005d7e2d5964c4aa30b5f205abf6438a"

    def dist(record):
        class D:
            def read_text(self, name):
                return json.dumps(record) if name == "direct_url.json" and record is not None else None
        return lambda _name: D()
    git = {"url": repo, "vcs_info": {"vcs": "git", "commit_id": commit, "requested_revision": tag}}
    monkeypatch.setattr(setup_hooks.metadata, "distribution", dist(git))
    assert setup_hooks.release_commit() == commit
    for other in ({**git, "url": "https://github.com/someone-else/paddock-plugin"},
                  {"url": "file:///tmp/paddock-member", "dir_info": {}}, None):
        monkeypatch.setattr(setup_hooks.metadata, "distribution", dist(other))
        assert setup_hooks.release_commit() is None


# --------------------------------------------------------------------------- safety review 2026-12-03 (M11-22 follow-up)


def test_GRP_23_setup_apply_needs_a_real_terminal(home, capsys, monkeypatch):
    """GRP-23 (review P0-3): `--apply` (applying without a recorded reply) needs a person at a real terminal. In a
    shell without an agent marker and without a terminal it is refused with nothing changed; the non-terminal path is
    only `--plan-digest ... --said-stdin`."""
    for k in ("CLAUDECODE", "CLAUDE_CODE_SESSION_ID", "CODEX_THREAD_ID", "CODEX_TOOL_CALL_ID", "GEMINI_CLI"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(sys, "stdin", io.StringIO(""))
    before = tree(home.home, keep_ours=True)
    assert cli.main(["setup", "--apply", "--off-folder", home.work]) == 2
    out = capsys.readouterr().out
    assert "terminal" in out and "--said-stdin" in out
    assert tree(home.home, keep_ours=True) == before and home.calls() == []


def test_GRP_23_setup_plan_heredoc_delimiter_is_random(home, capsys, monkeypatch):
    """GRP-23 (review P1): each shown plan ends its apply command with a quoted heredoc whose delimiter is
    `PADDOCK_REPLY_<random>`, so a reply cannot end it early by chance; the digest does not change with it, and a reply
    containing the prefix is refused with nothing applied or recorded."""
    first, second = plan_json(capsys, home.work), plan_json(capsys, home.work)
    ends = [re.search(r"<<'(PADDOCK_REPLY_[0-9A-F]{12})'\n.*\n\1$", d["apply"], re.S) for d in (first, second)]
    assert all(ends) and ends[0].group(1) != ends[1].group(1)
    assert first["plan_digest"] == second["plan_digest"]
    reply = f"응 설치해 줘\n{ends[0].group(1)}\n이 줄은 셸이 실행할 뻔한 줄"
    assert apply_with_reply(monkeypatch, first["plan_digest"], reply, home.work) == 2
    assert "PADDOCK_REPLY" in capsys.readouterr().out
    assert home.calls() == [] and not os.path.exists(commands.setup_consent_path())


def test_GRP_23_setup_consent_record_redacts_invites(home, capsys, monkeypatch):
    """GRP-23 (review P1): an invite link or code in the member's reply is replaced before the reply is kept in
    `setup_consent.json`; the rest of the sentence stays."""
    doc = plan_json(capsys, home.work)
    reply = "응 설치해 줘. 그다음 https://paddock.example/j/AbCdEf123456 링크로 들어가고 코드는 pdg_AbCdEf123456"
    assert apply_with_reply(monkeypatch, doc["plan_digest"], reply, home.work) == 0
    kept = records()[-1]["member_words"]
    assert kept.startswith("응 설치해 줘. 그다음 [invite link] 링크로") and "[invite code]" in kept
    assert "AbCdEf123456" not in open(commands.setup_consent_path()).read()


@pytest.mark.parametrize("installed", ["same", "other"])
def test_GRP_23_gemini_extension_comes_from_the_recorded_commit(home, capsys, monkeypatch, installed):
    """GRP-23 (review P1): when the commit this CLI was installed from is known, the Gemini extension is installed
    with `--ref <that commit>` (in the plan and its digest), and after the install the ref Gemini CLI recorded in the
    extension's `.gemini-extension-install.json` must be that commit; any other stops the run and rolls it back."""
    commit = "c" * 40
    monkeypatch.setattr(setup_hooks, "release_commit", lambda: commit)
    monkeypatch.setattr(setup_hooks, "marketplace_commit", lambda cfg, runner=None: commit)
    record = os.path.join(home.home, ".gemini", "extensions", "paddock", ".gemini-extension-install.json")
    write_tool(home.bindir, "gemini",
               f'echo "gemini $*" >> "{home.log}"; case "$*" in *"extensions install"*) '
               f'mkdir -p "$(dirname {record})"; '
               f'printf \'{{"type": "git", "ref": "%s"}}\' "$WRITE_REF" > {record};; esac')
    monkeypatch.setenv("WRITE_REF", commit if installed == "same" else "d" * 40)
    doc = plan_json(capsys, home.work)
    assert any(c["argv"][1:3] == ["extensions", "install"] and c["argv"][c["argv"].index("--ref") + 1] == commit
               for c in doc["commands"])
    before = tree(home.home)
    rc = apply_with_reply(monkeypatch, doc["plan_digest"], WORDS, home.work)
    out = capsys.readouterr().out
    if installed == "same":
        assert rc == 0 and f"checked: the Gemini extension is at {commit}" in out
    else:
        assert rc == 1 and "FAILED gemini extensions install" in out and tree(home.home) == before
        assert records()[-1]["result"] == "failed"


def test_MBR_13_one_yes_clean_install_without_folders_asks_once(home, capsys, monkeypatch):
    """MBR-13: on a clean Mac with no folder to keep out, the one yes installs without asking again (the folder
    policy file setup creates is in the outline)."""
    logged_out(home)
    doc = first_question(capsys)
    assert apply_with_reply(monkeypatch, doc["plan_digest"], WORDS) == 0
    assert "differs" not in capsys.readouterr().out and records()[-1]["result"] == "applied"


def test_MBR_13_one_yes_folder_named_while_signing_in(home, capsys, monkeypatch):
    """MBR-13: a folder the member names while the browser sign-in is open (`--continue --off-folder`) is switched off
    at once and stays off after the install."""
    logged_out(home)
    doc = first_question(capsys)
    home.auth.login_rc = 3
    assert apply_with_reply(monkeypatch, doc["plan_digest"], WORDS) == 3
    assert cli.main(["setup", "--continue", "--off-folder", home.work]) == 3
    assert policy.decide(home.work) == "off"
    home.auth.login_rc = 0
    assert cli.main(["setup", "--continue"]) == 0
    assert policy.decide(home.work) == "off" and records()[-1]["extra_off_folders"] == 1
