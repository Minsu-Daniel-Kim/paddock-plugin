"""MBR-03: the usage switches, all four combinations through all three entry points, against the member-agent §8
table (launch default ask_before_send on, §13.2). Plus the P-1b switch and hook tests, ported (MBR-04)."""
import io
import json
import os
import re
import subprocess
import sys
import textwrap
import time

import pytest

from fixtures.sessions import good_batch, write_claude
from paddock_member import cli
from paddock_member import config as member_config
from paddock_member.collector import commands, config, hook, switches
from paddock_member.collector import pipeline as collector
from paddock_member.outbox import store

COMBOS = [(False, False), (False, True), (True, True), (True, False)]
ENTRIES = ["command", "userconfig", "file"]
SRC = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "src")
TESTS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REF = re.compile(r"\b([0-9a-f]{10}@[0-9a-f]{8})\b")


def onoff(v: bool) -> str:
    return "on" if v else "off"


def set_through(entry, auto, ask, monkeypatch):
    if entry == "command":
        monkeypatch.setattr(commands, "tty_confirm", lambda *a: True)     # the member typed "off" at a terminal
        assert cli.main(["settings", "set", "auto_collect", onoff(auto)]) == 0
        assert cli.main(["settings", "set", "ask_before_send", onoff(ask)]) == 0
    elif entry == "userconfig":                                           # Claude Code /config
        monkeypatch.setenv("CLAUDE_PLUGIN_OPTION_AUTO_COLLECT", str(auto).lower())
        monkeypatch.setenv("CLAUDE_PLUGIN_OPTION_ASK_BEFORE_SEND", str(ask).lower())
        hook.session_start("claude_code")
    else:                                                                 # editing the file
        member_config.write_json_atomic(member_config.config_path(),
                                        {"schema": 1, "auto_collect": auto, "ask_before_send": ask})


def contribute(monkeypatch, capsys, label):
    body = {"scope": {"sharing_category": "technical_problems"},
            "proposals": [{"proposal_id": "p1", "predicate": "LOOKING_FOR", "status": "open",
                           "object": {"new": {"type": "Question", "label": label, "lang": "en",
                                              "description": "Reconnect loop drops messages after laptop sleep."}},
                           "evidence_ids": ["e1"]}],
            "evidence": [{"evidence_id": "e1", "summary": "The member asked to post this while debugging."}]}
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(body)))
    capsys.readouterr()
    assert cli.main(["contribute", "--input", "-", "--agent", "claude_code"]) == 0
    return REF.search(capsys.readouterr().out).group(1)


def approve(capsys, ref):
    rc = cli.main(["outbox", "approve", ref])
    capsys.readouterr()
    return rc


@pytest.mark.parametrize("entry", ENTRIES)
@pytest.mark.parametrize("auto,ask", COMBOS)
def test_MBR_03_four_combinations(env, server, monkeypatch, capsys, auto, ask, entry):
    """MBR-03, member-agent §8 table: same synthetic sessions in every combination; the fake server's requests and the
    queue match the table, direct requests go out in every combination after approval, and the three entry points
    (`paddock settings`, userConfig, the file) give the same result."""
    monkeypatch.chdir(env.project)
    env.fake.batch = lambda ids: good_batch(ids, label=f"Topic {ids[0][:6]}")
    set_through(entry, auto, ask, monkeypatch)
    assert member_config.load() == {"schema": 1, "auto_collect": auto, "ask_before_send": ask}

    write_claude(env, sid="s1")
    first = collector.run(baseline=0.0, force_batch=True)
    drafts = store.all_drafts()
    if not auto:                                   # collector does not run (rows 1, 2)
        assert first == {"skipped": "auto_collect is off"} and env.fake.calls == 0 and drafts == []
    else:                                          # rows 3, 4: drafted and held (row 4: first results once)
        assert [d["state"] for d in drafts] == ["pending"]
    assert server.contribution_posts() == []

    pending = sum(1 for d in store.all_drafts() if d.get("state") == "pending")
    msg = switches.session_start_message(pending, now=time.time() + 7 * 3600)
    if auto:
        assert "waiting for the member's OK" in msg and "paddock outbox approve <id>@<hash8>" in msg
    elif ask:
        assert "worth sharing" in msg and "paddock skill" in msg
    else:
        assert msg is None

    if auto:                                       # the member reviews the first results once
        assert approve(capsys, store.ref(drafts[0], [])) == 0
        assert len(server.contribution_posts()) == 1 and switches.load()["first_review_done"] is True
        write_claude(env, sid="s2", turns=[("Add a dark mode toggle", "Added a CSS variable toggle.")])
        collector.run(baseline=0.0, now=time.time() + 31 * 60)
        newest = store.all_drafts()[-1]
        if ask:                                    # row 3: held until approved
            assert newest["state"] == "pending" and len(server.contribution_posts()) == 1
        else:                                      # row 4: automatic after the first review
            assert newest["state"] == "sent" and len(server.contribution_posts()) == 2
    before = len(server.contribution_posts())

    ref = contribute(monkeypatch, capsys, "Flaky websocket reconnects")   # direct request: every combination
    assert store.load(ref.split("@")[0])["state"] == "pending" and len(server.contribution_posts()) == before
    assert approve(capsys, ref) == 0
    assert len(server.contribution_posts()) == before + 1
    assert server.contribution_posts()[-1]["headers"]["x-paddock-source-agent"] == "claude_code"


# ----------------------------------------------------------------------------- entry points (P-1b, ported)

def test_command_entry(env, capsys):
    """The settings command is one entry point, whether the member types it or their agent runs it for them."""
    assert cli.main(["settings", "set", "auto_collect", "off"]) == 0
    s = switches.load()
    assert s["auto_collect"] is False and s["updated_by"] == "command"
    assert cli.main(["settings", "set", "auto_collect", "maybe"]) == 2
    assert cli.main(["settings", "set", "auto_collect", "on"]) == 0
    s = switches.load()
    assert s["auto_collect"] is True and s["updated_by"] == "command"
    # The removed `--by` option (ADR-023 [023.2]) is an error now, and nothing changes.
    with pytest.raises(SystemExit):
        cli.main(["settings", "set", "auto_collect", "off", "--by", "x"])
    assert switches.load()["auto_collect"] is True


def test_claude_userconfig_applies_only_when_changed(env, monkeypatch):
    # Observed by P-1b (claude 2.1.334, --plugin-dir): saved userConfig values reach hooks as
    # CLAUDE_PLUGIN_OPTION_<KEY>="true"/"false"; options never saved are not exported at all.
    monkeypatch.setenv("CLAUDE_PLUGIN_OPTION_AUTO_COLLECT", "true")
    monkeypatch.setenv("CLAUDE_PLUGIN_OPTION_ASK_BEFORE_SEND", "false")
    hook.session_start("claude_code")
    assert switches.mode() == "auto_only"                                # /config is a screen people use (§13.2)
    switches.set_switch("ask_before_send", True, "natural_language")    # member says "ask me first"
    hook.session_start("claude_code")                                    # unchanged /config value
    assert switches.load()["ask_before_send"] is True                    # newer voice change kept
    monkeypatch.setenv("CLAUDE_PLUGIN_OPTION_AUTO_COLLECT", "false")      # member flips it in /config
    hook.session_start("claude_code")
    assert switches.load()["auto_collect"] is False and switches.load()["updated_by"] == "claude_userconfig"


def test_claude_userconfig_unset_changes_nothing(env):
    switches.set_switch("auto_collect", False, "command")
    hook.session_start("claude_code")
    assert switches.load()["auto_collect"] is False


def test_MBR_10_gemini_extension_turns_asking_on_but_never_off(env, monkeypatch):
    """member-agent §13.2: only a terminal or Claude Code /config turns ask_before_send off."""
    monkeypatch.setenv("PADDOCK_ASK_BEFORE_SEND", "false")
    hook.session_start("gemini_cli")
    assert switches.load()["ask_before_send"] is True
    member_config.save({"ask_before_send": False})
    monkeypatch.setenv("PADDOCK_ASK_BEFORE_SEND", "true")
    hook.session_start("gemini_cli")
    assert switches.load()["ask_before_send"] is True


def test_session_start_output_shapes(env):
    switches.set_switch("auto_collect", False, "command")
    out = json.loads(hook.session_start("claude_code"))
    assert out["hookSpecificOutput"]["hookEventName"] == "SessionStart"
    st = switches.load_state()
    st["last_ask_at"] = 0
    switches.save_state(st)
    out = json.loads(hook.session_start("antigravity"))
    assert "systemMessage" in out["injectSteps"][0]["systemMessage"]


# ----------------------------------------------------------------------------- hook (P-1b, ported)

def _hook(env, stdin=b"", agent="claude_code", event="Stop", consent=True, extra=None):
    """Run the hook in a fresh interpreter as an agent would (`-I`), with the fake auth of the test. maybe_spawn's
    Popen is recorded to spawned.json instead of starting a real collector."""
    driver = os.path.join(env.tmp, "hook_driver.py")
    with open(driver, "w") as f:
        f.write(textwrap.dedent(f"""
            import json, subprocess, sys
            sys.path[:0] = [{SRC!r}, {TESTS!r}]
            import paddock_member
            from fixtures.sessions import FakeAuth
            a = FakeAuth()
            a.notice = {member_config.NOTICE_VERSION!r} if {consent!r} else None
            sys.modules["paddock_member.auth"] = paddock_member.auth = a
            def record(argv, **kw):
                json.dump({{"argv": argv, "new_session": kw.get("start_new_session")}},
                          open({os.path.join(env.tmp, "spawned.json")!r}, "w"))
            subprocess.Popen = record
            from paddock_member import cli
            sys.exit(cli.main(["hook", sys.argv[1], sys.argv[2]]))
        """))
    e = os.environ.copy()
    e.update(extra or {})
    t = time.time()
    cp = subprocess.run([sys.executable, "-I", driver, agent, event], input=stdin, env=e, capture_output=True,
                        timeout=10)
    return cp, time.time() - t


def _markers():
    d = config.marks_dir()
    return [json.load(open(os.path.join(d, n))) for n in sorted(os.listdir(d)) if n.endswith(".json")] \
        if os.path.isdir(d) else []


def _spawned(env):
    p = os.path.join(env.tmp, "spawned.json")
    return json.load(open(p)) if os.path.exists(p) else None


@pytest.mark.slow
def test_hook_exits_0_fast_and_writes_only_metadata(env):
    payload = {"session_id": "abc", "transcript_path": "/x/y.jsonl", "cwd": env.project,
               "prompt": "SECRET PROMPT TEXT", "last_assistant_message": "SECRET REPLY"}
    cp, dt = _hook(env, stdin=json.dumps(payload).encode())
    assert cp.returncode == 0 and dt < 1.0
    [m] = _markers()
    assert m["session_id"] == "abc" and m["cwd"] == env.project and m["cwds"] == [env.project] and m["kind"] == "turn"
    assert "SECRET" not in json.dumps(m)


@pytest.mark.slow
def test_hook_exits_0_on_garbage_and_on_no_stdin(env):
    for stdin in (b"\x00\xff not json", b""):
        cp, dt = _hook(env, stdin=stdin)
        assert cp.returncode == 0 and dt < 1.0


@pytest.mark.slow
def test_hook_with_collector_already_running_does_not_start_another(env):
    with collector.RunLock(config.lock_path()):
        cp, dt = _hook(env)
        assert cp.returncode == 0 and dt < 1.0
    assert _spawned(env) is None


@pytest.mark.slow
def test_hook_does_nothing_when_auto_collect_off(env):
    switches.set_switch("auto_collect", False, "command")
    cp, _ = _hook(env)
    assert cp.returncode == 0 and _markers() == [] and _spawned(env) is None


@pytest.mark.slow
def test_MBR_11_hook_does_nothing_before_consent(env):
    cp, _ = _hook(env, stdin=json.dumps({"session_id": "abc", "cwd": env.project}).encode(), consent=False)
    assert cp.returncode == 0 and _markers() == [] and _spawned(env) is None


@pytest.mark.slow
def test_hook_is_a_no_op_inside_extraction_runs(env):
    cp, _ = _hook(env, extra={config.EXTRACTOR_ENV: "1"})
    assert cp.returncode == 0 and _markers() == []


@pytest.mark.slow
def test_hook_returns_0_even_if_data_dir_is_unwritable(env):
    os.makedirs(os.path.join(env.home, ".paddock"), exist_ok=True)
    os.chmod(os.path.join(env.home, ".paddock"), 0o500)
    try:
        cp, dt = _hook(env)
        assert cp.returncode == 0 and dt < 1.0
    finally:
        os.chmod(os.path.join(env.home, ".paddock"), 0o700)


@pytest.mark.slow
def test_hook_spawns_one_detached_run(env):
    cp, dt = _hook(env, agent="claude_code", event="SessionEnd")
    assert cp.returncode == 0 and dt < 1.0
    s = _spawned(env)
    assert s["argv"][1:] == ["-I", "-m", "paddock_member", "run"]
    with pytest.raises(SystemExit):                               # the removed `run --trigger` (ADR-023 [023.2])
        cli.build_parser().parse_args(["run", "--trigger", "x"])
    assert s["new_session"] is True
    os.unlink(os.path.join(env.tmp, "spawned.json"))
    _hook(env)                                                    # within 60 s: no second spawn
    assert _spawned(env) is None
