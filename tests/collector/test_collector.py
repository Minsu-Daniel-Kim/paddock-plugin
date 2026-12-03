"""MBR-04 (P-1b robustness, ported): collector runs on synthetic stores: settling, idempotence, resume, lock,
recursion guards, folder policy, jobs."""
import json
import os
import time

import pytest

from fixtures.sessions import (OLD, age, claude_records, write_agy, write_claude, write_codex, write_gemini,
                               write_jsonl, write_marker, write_policy)
from paddock_member.collector import config, switches
from paddock_member.collector import pipeline as collector
from paddock_member.collector.adapters import claude_code
from paddock_member.collector.ledger import Ledger


def run(**kw):
    kw.setdefault("baseline", 0.0)
    return collector.run(**kw)


def statuses():
    led = Ledger()
    try:
        return {(r["agent"], r["sid"]): r["status"] for r in led.q("SELECT agent, sid, status FROM sessions")}
    finally:
        led.close()


def chunks():
    led = Ledger()
    try:
        return [dict(r) for r in led.q("SELECT * FROM chunks ORDER BY created")]
    finally:
        led.close()


# ----------------------------------------------------------------------------- settling

def test_four_agents_settled_sessions_become_chunks(env):
    write_claude(env, sid="c1")
    write_codex(env, sid="44444444-4444-4444-4444-444444444444")
    write_gemini(env)
    write_agy(env, cid="a1")
    write_marker(env, "antigravity", "a1", cwds=[env.project])     # agy transcripts carry no folder; the hook does
    st = run()
    assert st["chunks"] == 4
    assert {c["agent"] for c in chunks()} == {"claude_code", "codex", "gemini_cli", "antigravity"}
    assert all(len(c["digest"]) <= config.DIGEST_MAX_CHARS for c in chunks())


def test_session_active_less_than_30_minutes_ago_stays_open(env):
    write_claude(env, sid="c1", ago=5 * 60)
    run()
    assert statuses()[("claude_code", "c1")] == "open" and chunks() == []


def test_end_marker_settles_at_once(env):
    p = write_claude(env, sid="c1", ago=60)
    os.makedirs(config.marks_dir(), exist_ok=True)
    json.dump({"agent": "claude_code", "event": "SessionEnd", "ts": time.time(), "session_id": "c1", "kind": "end",
               "transcript_path": p}, open(os.path.join(config.marks_dir(), "1-m.json"), "w"))
    run()
    assert statuses()[("claude_code", "c1")] == "processed"


def test_per_turn_stop_marker_does_not_settle(env):
    write_claude(env, sid="c1", ago=60)
    os.makedirs(config.marks_dir(), exist_ok=True)
    json.dump({"agent": "claude_code", "event": "Stop", "ts": time.time(), "session_id": "c1", "kind": "turn"},
              open(os.path.join(config.marks_dir(), "1-m.json"), "w"))
    run()
    assert statuses()[("claude_code", "c1")] == "open"


def test_long_open_session_checkpoints_after_40_prompts(env):
    turns = [(f"Step {i}: adjust the parser for case {i}", "done") for i in range(41)]
    write_claude(env, sid="c1", turns=turns, ago=60)
    run()
    assert statuses()[("claude_code", "c1")] == "processed" and len(chunks()) == 1


def test_history_before_baseline_is_not_read(env, monkeypatch):
    write_claude(env, sid="old", ago=5 * 3600)
    baseline = time.time() - 3600
    called = []
    monkeypatch.setattr(claude_code, "parse", lambda *a: called.append(a))
    run(baseline=baseline)
    assert statuses()[("claude_code", "old")] == "baseline" and called == []


# ----------------------------------------------------------------------------- idempotence, resume, crash

def test_second_run_is_idempotent(env):
    write_claude(env, sid="c1")
    write_codex(env, sid="55555555-5555-5555-5555-555555555555")
    run()
    before = chunks()
    st = run()
    assert st["chunks"] == 0 and chunks() == before


def test_resume_reads_only_the_new_part(env):
    p = write_claude(env, sid="c1", turns=[("First task: rename the module", "Renamed.")])
    run()
    write_jsonl(p, claude_records("c1", env.project, [("Second task: add type hints", "Added hints.")]), mode="a")
    age(p, OLD)
    run()
    cs = chunks()
    assert len(cs) == 2
    assert "Second task" in cs[1]["digest"] and "First task" not in cs[1]["digest"]


def test_truncated_tail_is_picked_up_after_it_is_completed(env):
    p = write_claude(env, sid="c1")
    line = json.dumps(claude_records("c1", env.project, [("Tail task: fix the CLI help", "Fixed.")])[0])
    with open(p, "a") as f:
        f.write(line[:30])
    age(p, OLD)
    run()
    with open(p, "a") as f:
        f.write(line[30:] + "\n")
    age(p, OLD)
    run()
    assert "Tail task" in chunks()[-1]["digest"]


def test_lock_allows_one_run_at_a_time(env):
    with collector.RunLock(config.lock_path()):
        assert collector.is_locked()
        assert run() == {"skipped": "another collector run holds the lock"}
    assert not collector.is_locked()


def test_one_bad_file_does_not_stop_the_run(env, monkeypatch):
    bad = write_claude(env, sid="bad1")
    write_claude(env, sid="c1")
    write_codex(env, sid="66666666-6666-6666-6666-666666666666")
    real = claude_code.parse

    def parse(path, cursor):
        if path == bad:
            raise RuntimeError("boom")
        return real(path, cursor)
    monkeypatch.setattr(claude_code, "parse", parse)
    st = run()
    assert st["sessions"].get("claude_code:error") == 1 and st["chunks"] == 2
    assert statuses()[("claude_code", "c1")] == "processed"


def test_adapter_that_reads_nothing_stops_alone(env, monkeypatch):
    write_claude(env, sid="c1")
    write_codex(env, sid="67666666-6666-6666-6666-666666666666")
    monkeypatch.setattr(claude_code, "parse", lambda *a: (_ for _ in ()).throw(RuntimeError("format changed")))
    st = run()
    assert st["sessions"]["claude_code:adapter_stopped"] == 1 and st["sessions"]["codex:processed"] == 1
    led = Ledger()
    assert led.one("SELECT ok FROM health WHERE agent='claude_code'")["ok"] == 0


def test_dry_run_writes_nothing(env):
    write_claude(env, sid="c1")
    os.makedirs(config.marks_dir(), exist_ok=True)
    open(os.path.join(config.marks_dir(), "1-m.json"), "w").write("{}")
    collector.run(dry=True, baseline=0.0)
    assert not os.path.exists(config.ledger_path())
    assert os.listdir(config.marks_dir()) == ["1-m.json"]


# ----------------------------------------------------------------------------- recursion guards

def test_extraction_sessions_are_not_collected(env):
    write_claude(env, sid="x1", turns=[(config.EXTRACTOR_SENTINEL + "\nYou read a digest...", "{}")])
    write_agy(env, cid="x2", turns=[("<USER_REQUEST>\n" + config.EXTRACTOR_SENTINEL + "\nYou read...", "{}")])
    write_marker(env, "antigravity", "x2", cwds=[env.project])
    write_claude(env, sid="x3", cwd=os.path.join(env.data_home, "extract"))
    g = write_gemini(env, name="session-x4", cwd=env.tmp + "/elsewhere-x4", short="elsewhere")
    doc = json.load(open(g))
    doc["messages"][0]["content"] = [{"text": "<session_context>\nnotes\n</session_context>"},
                                     {"text": config.EXTRACTOR_SENTINEL + "\nYou read a digest..."}]
    json.dump(doc, open(g, "w"))
    age(g, OLD)
    write_claude(env, sid="h1", turns=[("Why does the string PADDOCK-COLLECTOR-EXTRACTOR v1 appear in my logs?", "ok")])
    run()
    st = statuses()
    assert st[("gemini_cli", "session-x4")] == "self" and st[("claude_code", "h1")] == "processed"
    assert st[("claude_code", "x1")] == "self" and st[("antigravity", "x2")] == "self"
    assert st[("claude_code", "x3")] == "policy_off"
    assert [c["sid"] for c in chunks()] == ["h1"]


def test_sessions_left_by_the_old_test_build_are_not_collected(env):
    write_claude(env, sid="p1", turns=[(config.OLD_SENTINELS[0] + "\nYou read a digest...", "{}")])
    write_claude(env, sid="h2", turns=[("Normal work on the parser", "ok")])
    run()
    st = statuses()
    assert st[("claude_code", "p1")] == "self" and st[("claude_code", "h2")] == "processed"
    assert [c["sid"] for c in chunks()] == ["h2"]


# ----------------------------------------------------------------------------- project policy

def _policy(env, doc):
    write_policy(env, doc)


def test_policy_off_project_is_never_parsed(env, monkeypatch):
    other = os.path.join(os.path.dirname(env.project), "client-x")
    os.makedirs(other)
    write_claude(env, sid="off1", cwd=other)
    write_claude(env, sid="on1")
    _policy(env, {"projects": [{"root": other, "sharing": "off"}]})
    parsed = []
    real = claude_code.parse
    monkeypatch.setattr(claude_code, "parse", lambda path, c: parsed.append(path) or real(path, c))
    run()
    assert statuses()[("claude_code", "off1")] == "policy_off"
    assert all("off1" not in p for p in parsed)
    assert "client-x" not in json.dumps(chunks())


def test_policy_component_match_not_prefix(env):
    a = os.path.join(os.path.dirname(env.project), "app")
    b = os.path.join(os.path.dirname(env.project), "app-public")
    os.makedirs(a)
    os.makedirs(b)
    write_claude(env, sid="b1", cwd=b)
    _policy(env, {"projects": [{"root": a, "sharing": "off"}]})
    run()
    assert statuses()[("claude_code", "b1")] == "processed"


def test_unreadable_policy_fails_closed(env):
    write_claude(env, sid="c1")
    _policy(env, "{not json")
    run()
    assert statuses()[("claude_code", "c1")] == "policy_off" and chunks() == []


def test_unknown_cwd_fails_closed(env):
    """member-agent §13.3: a session whose folder is unknown is off, with or without off folders configured."""
    write_agy(env, cid="a1")                                       # agy transcript has no cwd, and no marker
    run()
    assert statuses()[("antigravity", "a1")] == "policy_unknown"


# ----------------------------------------------------------------------------- automated jobs

def test_automated_sessions_grouped_into_one_job_per_day(env):
    for i in range(5):
        write_claude(env, sid=f"j{i}", entrypoint="sdk-cli",
                     turns=[(f"Review PR #{100 + i} for style issues in file_{i}.py", "Left 3 comments.")])
    write_claude(env, sid="h1")                                    # one interactive session
    st = run()
    cs = chunks()
    jobs = [c for c in cs if c["kind"] == "automated"]
    assert len(jobs) == 1 and json.loads(jobs[0]["sessions"]) and len(json.loads(jobs[0]["sessions"])) == 5
    assert jobs[0]["digest"].count("AGENT: claude_code") == 3      # three representative sessions
    assert st["sessions"]["claude_code:job_covered"] == 5
    write_claude(env, sid="j9", entrypoint="sdk-cli", turns=[("Review PR #200 for style issues in file_9.py", "ok")])
    run()
    assert len([c for c in chunks() if c["kind"] == "automated"]) == 1  # same job, same day: no new chunk


# ----------------------------------------------------------------------------- usage switch: auto_collect off

def test_auto_collect_off_reads_nothing(env, monkeypatch):
    write_claude(env, sid="c1")
    switches.set_switch("auto_collect", False, "command")
    monkeypatch.setattr(collector.RunLock, "__enter__", lambda self: pytest.fail("a run started"))
    monkeypatch.setattr(claude_code, "discover", lambda *a: pytest.fail("store was read"))
    assert run()["skipped"] == "auto_collect is off"


def test_automated_jobs_group_by_repository_not_folder(env, tmp_path):
    """Daniel 2026-12-02: worktrees of one repository (no origin) and two temp folders outside any repository
    each form one job per prompt shape."""
    from paddock_member.local import policy
    repo = tmp_path / "repo"
    (repo / ".git" / "worktrees" / "w1").mkdir(parents=True)
    (repo / ".git" / "config").write_text("[core]\n\tbare = false\n")
    (repo / ".git" / "worktrees" / "w1" / "commondir").write_text("../..\n")
    wt = tmp_path / "wt" / "w1"
    wt.mkdir(parents=True)
    (wt / ".git").write_text(f"gitdir: {repo / '.git' / 'worktrees' / 'w1'}\n")
    assert policy.repo_key(str(wt)) == policy.repo_key(str(repo)) is not None
    assert policy.repo_key(str(tmp_path / "wt")) is None
    t1, t2 = tmp_path / "tmp1", tmp_path / "tmp2"
    t1.mkdir(), t2.mkdir()
    for i, cwd in enumerate([repo, wt, t1, t2]):
        write_claude(env, sid=f"r{i}", entrypoint="sdk-cli", cwd=str(cwd),
                     turns=[(f"Review PR #{300 + i} for style issues in file_{i}.py", "ok")])
    run()
    assert len([c for c in chunks() if c["kind"] == "automated"]) == 2


def test_gemini_cli_sessions_are_extracted_with_agy():
    from paddock_member.collector.adapters import NATIVE_RUNNER
    assert NATIVE_RUNNER["gemini_cli"] == "agy"


def test_health_check_ignores_our_own_extraction_sessions(env):
    """Observed in Phase 2: a refused Gemini extraction left a session file with no turns; the daily check
    picked it and stopped the Gemini adapter."""
    g = write_gemini(env, name="session-x9", cwd=env.tmp + "/elsewhere-x9", short="elsewhere9")
    doc = json.load(open(g))
    doc["messages"] = [{"type": "user", "content": [{"text": config.EXTRACTOR_SENTINEL + "\nYou read a digest"}]}]
    json.dump(doc, open(g, "w"))
    age(g, OLD)
    run()
    led = Ledger()
    assert led.one("SELECT ok FROM health WHERE agent='gemini_cli'")["ok"] == 1
