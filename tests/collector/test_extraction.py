"""MBR-04 (P-1b robustness, ported): extraction and batch steps with a fake model runner: redaction, second scan,
backoff, caps, drafts, kill and rerun."""
import json
import os
import re
import sqlite3
import subprocess
import sys
import textwrap
import time

import pytest

from fixtures.sessions import FakeRunner, good_batch, write_claude, write_codex
from paddock_member.collector import config, extract, switches
from paddock_member.collector import pipeline as collector
from paddock_member.collector.ledger import Ledger
from paddock_member.outbox import store

# Synthetic secret-shaped strings, built at runtime so no literal key sits in the repo.
AWS = "AKIA" + "Q7XK2M3PLW4RT6ZN"         # AWS ids use A-Z and 2-7 only
GH = "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"
SRC = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "src")
TESTS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PEM = "-----BEGIN " + "RSA PRIVATE KEY-----\nMIIEowIBAAKCAQEAx7Yq\n-----END RSA PRIVATE KEY-----"


def run(**kw):
    return collector.run(baseline=0.0, **kw)


def outbox():
    led = Ledger()
    try:
        return [json.loads(r["json"]) for r in led.q("SELECT json FROM outbox ORDER BY created")]
    finally:
        led.close()


def done_first_review():
    switches.set_switch("first_review_done", True, "test")


# ----------------------------------------------------------------------------- redaction

def test_secrets_never_reach_a_model_or_the_outbox(env, fake):
    done_first_review()
    write_claude(env, sid="s1", turns=[(f"Deploy with key {AWS} and token {GH}", f"Used the key {AWS}. {PEM}")])
    run(force_batch=True)
    sent = "\n".join(p for _, p in fake.prompts)
    for secret in (AWS, GH, "MIIEowIBAAKCAQEAx7Yq"):
        assert secret not in sent
    assert "[REDACTED:" in sent
    led = Ledger()
    stored = json.dumps([dict(r) for r in led.q("SELECT digest FROM chunks")] +
                        [dict(r) for r in led.q("SELECT json FROM notes")])
    assert AWS not in stored and GH not in stored
    text = json.dumps(store.all_drafts())
    assert store.all_drafts() and AWS not in text and GH not in text
    assert {"aws-access-key", "github-token"} <= {k for r in led.q("SELECT redactions FROM chunks")
                                                 for k in json.loads(r["redactions"])}   # what `preview` counts


def test_second_scan_blocks_a_draft_with_a_secret_after_one_rewrite(env, monkeypatch):
    done_first_review()
    leaky = lambda ids: good_batch(ids, how=f"Rotate {GH} after the incident")
    f = FakeRunner(batch=leaky, rewrite=lambda d: dict(d, how=f"still {GH}"))
    monkeypatch.setattr(extract, "call", f)
    write_claude(env, sid="s1")
    run(force_batch=True)
    assert f.rewrites == 1 and outbox() == []
    led = Ledger()
    b = led.one("SELECT * FROM batches")
    assert b["blocked"] == 1 and "github-token" in b["blocked_types"]
    rewrite_prompt = [p for _, p in f.prompts if "blocked by the on-device secret scanner" in p][0]
    assert GH not in rewrite_prompt                                  # the rewrite request itself is masked


def test_second_scan_accepts_a_clean_rewrite(env, monkeypatch):
    done_first_review()
    leaky = lambda ids: good_batch(ids, how=f"Rotate {GH} after the incident")
    f = FakeRunner(batch=leaky, rewrite=lambda d: dict(d, how="Rotate the leaked token after the incident"))
    monkeypatch.setattr(extract, "call", f)
    write_claude(env, sid="s1")
    run(force_batch=True)
    [d] = outbox()
    assert "How: Rotate the leaked token" in d["contribute_context"]["post"]["body"]


# ----------------------------------------------------------------------------- drafts

def test_draft_is_contribute_context_v1(env, fake):
    done_first_review()
    write_claude(env, sid="s1")
    write_codex(env, sid="77777777-7777-7777-7777-777777777777")
    st = run(force_batch=True)
    assert st["notes"] == 2                                        # one note per session
    drafts = outbox()
    d = drafts[0]
    p = d["contribute_context"]
    assert p["schema_version"] == 1 and p["kind"] == "contribute" and p["post"]["publication"] is False
    assert p["post"]["body"].startswith("Project: Webhook delivery service\n")      # the card body (card-v4)
    assert p["scope"]["sharing_category"] == "solved" and len(p["scope"]["project_key"]) == 32
    prop = p["proposals"][0]
    assert prop["predicate"] == "SOLVED" and prop["object"]["new"]["type"] == "Question"
    assert all(e["source"]["kind"] == "session" and re.fullmatch(r"(claude_code|codex):[0-9a-f]{12}", e["source"]["ref"])
               for e in p["evidence"])                             # member-agent §7-1: no local path
    assert d["state"] == "held"                                    # ask_before_send is on by default
    runners = {r for r, _ in fake.prompts}
    assert runners == {"claude", "codex"}                          # the session's own agent, notes and batch


def test_wrong_predicate_or_private_url_is_dropped(env, monkeypatch):
    done_first_review()
    bad = lambda ids: {"drafts": [
        dict(good_batch(ids)["drafts"][0], predicate="BUILDING"),                       # not allowed for solved
        dict(good_batch(ids, category="resources", predicate="SHARED", object_type="Resource",
                        url="http://10.0.0.5/wiki")["drafts"][0]),                       # private address
        dict(good_batch(ids, category="resources", predicate="SHARED", object_type="Resource", label="Docs",
                        url="https://docs.python.org/3/library/sqlite3.html")["drafts"][0])], "dropped": []}
    monkeypatch.setattr(extract, "call", FakeRunner(batch=bad))
    write_claude(env, sid="s1")
    run(force_batch=True)
    [d] = outbox()
    assert d["contribute_context"]["evidence"][-1]["source"] == {"kind": "url",
                                                                 "ref": "https://docs.python.org/3/library/sqlite3.html"}


def test_same_label_is_not_drafted_twice(env, fake):
    done_first_review()
    write_claude(env, sid="s1")
    run(force_batch=True)
    write_claude(env, sid="s2")
    run(force_batch=True)
    assert len(outbox()) == 1
    led = Ledger()
    assert sum(r["duplicates"] for r in led.q("SELECT duplicates FROM batches")) == 1


def test_batch_waits_30_minutes_and_skips_without_new_notes(env, fake):
    done_first_review()
    fake.batch = lambda ids: good_batch(ids, label=f"Topic {ids[0][:6]}")
    write_claude(env, sid="s1")
    run()
    assert len(outbox()) == 1                                      # first batch runs at once
    write_claude(env, sid="s2", turns=[("Add a dark mode toggle", "Added a CSS variable toggle.")])
    calls = fake.calls
    run()
    assert len(outbox()) == 1 and fake.calls == calls + 1          # note made, batch waits for 30 minutes
    run(now=time.time() + 31 * 60)
    assert len(outbox()) == 2


# ----------------------------------------------------------------------------- failures

def test_limit_error_backs_off_and_warns_once_a_day(env, monkeypatch):
    f = FakeRunner(fail="limit")
    monkeypatch.setattr(extract, "call", f)
    write_claude(env, sid="s1")
    write_claude(env, sid="s2")
    t = time.time()
    if config.local_day(t) != config.local_day(t + 12 * 60):
        t -= 15 * 60                                               # all three runs on one local day (near midnight)
    run(now=t)
    assert f.calls == 1                                            # second task not tried during backoff
    run(now=t)
    assert f.calls == 1
    led = Ledger()
    a = led.one("SELECT * FROM runners WHERE runner='claude'")
    assert a["backoff_until"] > t + 9 * 60 and a["last_error"] == "limit"
    run(now=t + 11 * 60)
    assert f.calls == 2
    a = led.one("SELECT * FROM runners WHERE runner='claude'")
    assert a["backoff_until"] > t + 19 * 60                        # doubled
    warnings = [l for l in open(config.log_path()) if "WARNING extraction runner claude" in l]
    assert len(warnings) == 1
    tasks = led.q("SELECT status FROM tasks")
    assert {t["status"] for t in tasks} == {"pending"}              # nothing lost; retried later


def test_daily_cap(env, fake):
    led = Ledger()
    led.db.execute("INSERT OR REPLACE INTO runners (runner, day, calls_today) VALUES ('claude', ?, ?)",
                   (config.local_day(), config.DAILY_CALL_CAP))
    led.close()
    write_claude(env, sid="s1")
    run()
    assert fake.calls == 0


def test_bad_output_fails_the_task_after_three_attempts(env, monkeypatch):
    f = FakeRunner(fail="bad_output")
    monkeypatch.setattr(extract, "call", f)
    write_claude(env, sid="s1")
    for _ in range(4):
        run()
    led = Ledger()
    assert led.one("SELECT status, attempts FROM tasks")["status"] == "failed" and f.calls == 3


def test_missing_cli_backs_off_for_the_day(env, monkeypatch):
    f = FakeRunner(fail="missing")
    monkeypatch.setattr(extract, "call", f)
    write_claude(env, sid="s1")
    run()
    a = Ledger().one("SELECT * FROM runners WHERE runner='claude'")
    assert a["backoff_until"] >= time.time() + config.BACKOFF_MAX_SECONDS - 60


def test_classify_cli_errors():
    assert extract.classify("Error: Not logged in · Please run /login") == "auth"
    assert extract.classify("429 Too Many Requests") == "limit"
    assert extract.classify("This client is no longer supported for Gemini Code Assist for individuals") == "unsupported"
    assert extract.classify("segfault") == "error"


def test_validate_clips_and_rejects():
    from fixtures.sessions import GOOD_NOTE
    from paddock_member.collector import prompts
    note = json.loads(json.dumps(GOOD_NOTE))
    note["items"][0]["label"] = "x" * 200
    out = extract.validate(note, prompts.NOTE_SCHEMA)
    assert len(out["items"][0]["label"]) == 80
    with pytest.raises(extract.ExtractError):
        extract.validate(dict(note, session_kind="party"), prompts.NOTE_SCHEMA)


# ----------------------------------------------------------------------------- kill and rerun

@pytest.mark.slow
def test_kill_mid_run_then_rerun_loses_and_duplicates_nothing(env, tmp_path):
    """A run killed (SIGKILL) in the middle of extraction loses and duplicates nothing. No timing guess: the first
    model call returns, every later call hangs, the test waits until the first note is committed and kills the run
    then; the rerun (calls return at once) finishes the job."""
    for i in range(6):
        write_claude(env, sid=f"k{i}", turns=[(f"Task {i}: tidy module {i}", "Tidied.")])
    driver = tmp_path / "driver.py"
    driver.write_text(textwrap.dedent(f"""
        import sys, threading, json
        sys.path[:0] = [{SRC!r}, {TESTS!r}]
        from fixtures.sessions import FakeAuth, FakeRunner
        import paddock_member
        sys.modules["paddock_member.auth"] = paddock_member.auth = FakeAuth()
        from paddock_member.collector import extract, switches
        from paddock_member.collector import pipeline as collector
        switches.set_switch("first_review_done", True, "t")
        f = FakeRunner()
        hang_after_first = sys.argv[1] == "hang"
        def call(*a, **k):
            if hang_after_first and f.calls >= 1:
                threading.Event().wait()                 # never returns: the run is killed here
            return f(*a, **k)
        extract.call = call
        print(json.dumps(collector.run(baseline=0.0)))
    """))

    def notes() -> int:
        try:
            db = sqlite3.connect(f"file:{config.ledger_path()}?mode=ro", uri=True, timeout=5)
            try:
                return db.execute("SELECT COUNT(*) FROM notes").fetchone()[0]
            finally:
                db.close()
        except sqlite3.OperationalError:              # the ledger or its tables do not exist yet
            return 0

    p = subprocess.Popen([sys.executable, "-I", str(driver), "hang"], env=os.environ.copy(),
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        deadline = time.monotonic() + 60
        while notes() < 1:
            assert p.poll() is None, "the run ended before it was killed"
            assert time.monotonic() < deadline, "no note was committed within 60 s"
            time.sleep(0.05)
    finally:
        p.kill()
        p.wait()
    assert notes() == 1                                           # killed mid-run: one note, five tasks left
    assert not collector.is_locked()                              # the kernel released the lock
    subprocess.run([sys.executable, "-I", str(driver), "rerun"], env=os.environ.copy(), check=True,
                   capture_output=True)
    led = Ledger()
    assert led.one("SELECT COUNT(*) AS n FROM chunks")["n"] == 6
    assert led.one("SELECT COUNT(*) AS n FROM notes")["n"] == 6
    assert led.one("SELECT COUNT(*) AS n FROM tasks WHERE status='done'")["n"] == 6
    assert len(outbox()) == 1                                      # same label from every note: one draft


# ----------------------------------------------------------------------------- Phase 2 review fixes

def test_folder_switched_off_after_queueing_is_not_extracted(env, monkeypatch):
    """member-agent §13.3: checked again before extraction."""
    f = FakeRunner()
    monkeypatch.setattr(extract, "call", FakeRunner(fail="limit"))
    write_claude(env, sid="q1")
    collector.run(baseline=0.0)                       # queued; the runner is backing off
    led = Ledger()
    led.db.execute("UPDATE runners SET backoff_until=0, failures=0")
    led.close()
    monkeypatch.setattr(extract, "call", f)
    os.makedirs(os.path.join(env.paddock_home, "policies"), exist_ok=True)
    json.dump({"projects": [{"root": env.project, "sharing": "off"}]},
              open(os.path.join(env.paddock_home, "policies", "projects.json"), "w"))
    collector.run(baseline=0.0)
    assert f.calls == 0


def test_rewrite_request_masks_every_draft_string():
    from paddock_member.collector import batch
    tok = "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"
    d = {"label": "x", "resource": {"url": f"https://example.com/?t={tok}"}, "aliases": [tok]}
    assert tok not in json.dumps(batch.redact_draft_text(d))


def test_one_timeout_retries_the_task_three_in_a_row_back_off(env, monkeypatch):
    good = FakeRunner()
    calls = []

    def runner_with(kinds):
        seq = iter(kinds)

        def call(*a, **k):
            calls.append(1)
            kind = next(seq, None)
            if kind:
                raise extract.ExtractError(kind)
            return good(*a, **k)
        return call
    monkeypatch.setattr(extract, "call", runner_with(["timeout"]))           # one slow request, then fine
    for i in range(3):
        write_claude(env, sid=f"t{i}")
    collector.run(baseline=0.0)
    led = Ledger()
    assert led.one("SELECT backoff_until FROM runners WHERE runner='claude'")["backoff_until"] == 0
    assert led.one("SELECT COUNT(*) AS n FROM notes")["n"] == 2
    assert led.one("SELECT attempts, status FROM tasks WHERE status!='done'")["attempts"] == 1   # retried next run
    led.close()


def test_three_timeouts_in_a_row_back_off_the_runner(env, monkeypatch):
    calls = []

    def call(*a, **k):
        calls.append(1)
        raise extract.ExtractError("timeout")
    monkeypatch.setattr(extract, "call", call)
    for i in range(5):
        write_claude(env, sid=f"t{i}")
    collector.run(baseline=0.0)
    led = Ledger()
    assert len(calls) == 3                                                    # the 4th and 5th are not tried
    assert led.one("SELECT backoff_until FROM runners WHERE runner='claude'")["backoff_until"] > time.time()
