"""The collector ledger of an installed v0.1.0-v0.1.2 (schema 1, no `user_version`) keeps working after the update to
schema 2 (audit C4: experiment columns removed). A ledger caught in the middle of its work is upgraded in place, and
the next runs continue it: the session cursor, a queued extraction task, the batch clock, the daily call count, the
duplicate check against earlier drafts and a draft not yet handed to the outbox all carry over. An old marker file
(with the field v0.1.x hooks wrote) is still read."""
import json
import os
import sqlite3
import time

from fixtures.sessions import good_batch, write_claude
from paddock_member.collector import batch, config, pipeline, switches
from paddock_member.collector.ledger import SCHEMA_VERSION, Ledger
from paddock_member.local import policy
from paddock_member.outbox import store

# The ledger schema exactly as v0.1.0-v0.1.2 created it (collector/ledger.py before this change).
SCHEMA_V1 = """
CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS sessions (
  agent TEXT, sid TEXT, path TEXT, root TEXT, host TEXT, launcher TEXT, kind TEXT, cwd TEXT,
  first_seen REAL, mtime REAL, size INTEGER, cursor INTEGER DEFAULT 0, chunk_start REAL,
  status TEXT, reason TEXT, job_key TEXT, chunks INTEGER DEFAULT 0, last_processed REAL,
  settled_at REAL, PRIMARY KEY (agent, sid));
CREATE TABLE IF NOT EXISTS chunks (
  chunk_id TEXT PRIMARY KEY, agent TEXT, sid TEXT, cursor_from INTEGER, cursor_to INTEGER, created REAL,
  observed_at REAL, settled_at REAL, kind TEXT, launcher TEXT, job_key TEXT, cwd TEXT, cwds TEXT, digest TEXT,
  digest_chars INTEGER, redactions TEXT, turns INTEGER, human_prompts INTEGER, sessions TEXT);
CREATE TABLE IF NOT EXISTS tasks (
  chunk_id TEXT, arm TEXT, status TEXT, attempts INTEGER DEFAULT 0, last_error TEXT, note_id TEXT,
  done_at REAL, PRIMARY KEY (chunk_id, arm));
CREATE TABLE IF NOT EXISTS notes (
  note_id TEXT PRIMARY KEY, chunk_id TEXT, arm TEXT, runner TEXT, model TEXT, created REAL, json TEXT,
  batched_in TEXT);
CREATE TABLE IF NOT EXISTS arms (
  runner TEXT PRIMARY KEY, backoff_until REAL DEFAULT 0, failures INTEGER DEFAULT 0, day TEXT,
  calls_today INTEGER DEFAULT 0, warned_day TEXT, last_error TEXT, spend_usd REAL DEFAULT 0,
  calls_total INTEGER DEFAULT 0, in_tokens INTEGER DEFAULT 0, out_tokens INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS markers (
  id INTEGER PRIMARY KEY AUTOINCREMENT, fname TEXT UNIQUE, agent TEXT, event TEXT, ts REAL, sid TEXT,
  kind TEXT, cwd TEXT, cwds TEXT, launcher_hint TEXT, config_dir TEXT, transcript_path TEXT);
CREATE TABLE IF NOT EXISTS jobs (job_key TEXT, day TEXT, chunk_id TEXT, sessions INTEGER,
  PRIMARY KEY (job_key, day));
CREATE TABLE IF NOT EXISTS outbox (
  idempotency_key TEXT PRIMARY KEY, draft_id TEXT, arm TEXT, created REAL, category TEXT,
  label_norm TEXT, status TEXT, json TEXT, batch_id TEXT, latency_s REAL, state TEXT, project_key TEXT,
  handed_off INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS batches (
  batch_id TEXT PRIMARY KEY, arm TEXT, at REAL, notes INTEGER, drafts INTEGER, duplicates INTEGER,
  blocked INTEGER, blocked_types TEXT, error TEXT);
CREATE TABLE IF NOT EXISTS health (agent TEXT PRIMARY KEY, day TEXT, ok INTEGER, detail TEXT);
CREATE TABLE IF NOT EXISTS runs (run_id TEXT PRIMARY KEY, started REAL, ended REAL, trigger TEXT,
  stats TEXT, error TEXT);
"""


def _old_envelope(d: dict, payload: dict, project_key: str, cwd: str) -> dict:
    """A ledger outbox record as v0.1.x wrote it, with the experiment fields this change no longer writes."""
    return {"draft_id": payload["idempotency_key"].replace("-", "")[:10], "project_key": project_key,
            "source_cwds": [cwd], "summary": batch.summary(d), "arm": "native", "state": "held", "batch_id": "b0",
            "created_at": config.iso(1.0), "source_agents": ["claude_code"], "launchers": ["cli@default"],
            "session_kinds": ["interactive"], "note_ids": ["n0"], "change": "new", "redactions_in_inputs": {},
            "scan": "pass", "prompt_version": "card-v2", "card": None, "contribute_context": payload}


def _write_v1_ledger(env, t: float) -> dict:
    """A v0.1.x ledger in the middle of its work: s1 read to its end and chunked, its extraction task still queued
    (plus a task of another arm that v0.1.x never ran), the batch step ran 10 minutes ago, 5 model calls today, one
    earlier draft sent with the label the next batch will propose again, one draft not yet handed to the outbox."""
    path = write_claude(env, sid="s1")
    st = os.stat(path)
    pkey = policy.project_key(env.project)
    config.ensure_data_home()
    db = sqlite3.connect(config.ledger_path())
    db.executescript(SCHEMA_V1)
    day = config.local_day(t)
    rows = {
        "meta": [("baseline", json.dumps(0.0)), ("last_batch_native", json.dumps(t - 600))],
        "sessions": [("claude_code", "s1", path, os.path.dirname(path), "default", "cli@default", "interactive",
                      env.project, t - 7200, st.st_mtime, st.st_size, st.st_size, None, "processed", None, None, 1,
                      t - 3600, t - 3600)],
        "chunks": [("c1", "claude_code", "s1", 0, st.st_size, t - 3600, t - 3700, t - 3600, "interactive",
                    "cli@default", None, env.project, json.dumps([env.project]), "AGENT: claude_code\nLAUNCHER: x",
                    30, "[]", 1, 1, json.dumps(["s1"]))],
        "tasks": [("c1", "native", "pending", 0, None, None, None), ("c1", "deepseek", "pending", 0, None, None, None)],
        "arms": [("claude", 0, 0, day, 5, None, None, 1.25, 40, 90000, 4000)],
        "markers": [(1, "1-claude_code-x-Stop.json", "claude_code", "Stop", t - 3600, "s1", "turn", env.project,
                     json.dumps([env.project]), "orca", None, path)],
        "health": [("claude_code", day, 1, "1/1 recent files readable")],
        "runs": [("r1", t - 3600, t - 3590, "hook:claude_code:Stop", "{}", None)],
        "batches": [("b0", "native", t - 600, 1, 1, 0, 0, "{}", None)],
    }
    for table, values in rows.items():
        for v in values:
            db.execute(f"INSERT INTO {table} VALUES ({','.join('?' * len(v))})", v)
    for label, handed in (("Webhook retries with jitter", 1), ("Feature store as-of joins", 0)):
        d = good_batch(["n0"], label=label)["drafts"][0]
        chunk = {"chunk_id": "c0", "agent": "claude_code", "sid": "s0", "sessions": '["s0"]', "observed_at": t - 9000,
                 "cwd": env.project, "cwds": json.dumps([env.project])}
        payload = batch.build_payload(d, [{"note_id": "n0", "chunk_id": "c0"}], {"c0": chunk}, "native", t - 9000)
        env_ = _old_envelope(d, payload, pkey, env.project)
        db.execute("INSERT INTO outbox VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                   (payload["idempotency_key"], env_["draft_id"], "native", t - 9000, "solved", batch.norm_label(label),
                    None, json.dumps(env_), "b0", 12.5, "held", pkey, handed))
    db.commit()
    db.close()
    os.makedirs(config.marks_dir(), exist_ok=True)
    with open(os.path.join(config.marks_dir(), "2-claude_code-y-SessionEnd.json"), "w") as f:
        json.dump({"agent": "claude_code", "event": "SessionEnd", "ts": t - 60, "session_id": "s1", "kind": "end",
                   "transcript_path": path, "cwd": env.project, "cwds": [env.project], "launcher_hint": "orca",
                   "config_dir": None}, f)
    return {"pkey": pkey}


def _columns(led: Ledger, table: str) -> set[str]:
    return {r[1] for r in led.q(f"PRAGMA table_info({table})")}


def test_v01_ledger_is_upgraded_in_place(env):
    t = time.time()
    _write_v1_ledger(env, t)
    led = Ledger()
    try:
        assert led.one("PRAGMA user_version")[0] == SCHEMA_VERSION == 2
        tables = {r["name"] for r in led.q("SELECT name FROM sqlite_master WHERE type='table'")}
        assert {"arms", "runs"}.isdisjoint(tables) and "runners" in tables
        assert not {c for tb in tables - {"sqlite_sequence"} for c in _columns(led, tb)} & {
            "arm", "launcher", "host", "launcher_hint", "spend_usd", "calls_total", "in_tokens", "out_tokens",
            "latency_s", "digest_chars"}
        s = led.one("SELECT * FROM sessions WHERE sid='s1'")
        assert s["status"] == "processed" and s["cursor"] == s["size"] > 0
        assert [dict(r) for r in led.q("SELECT chunk_id, status FROM tasks")] == [{"chunk_id": "c1", "status": "pending"}]
        r = led.one("SELECT * FROM runners WHERE runner='claude'")
        assert (r["day"], r["calls_today"], r["failures"]) == (config.local_day(t), 5, 0)
        assert led.get_meta("last_batch") == t - 600 and led.get_meta("last_batch_native") is None
        assert led.get_meta("baseline") == 0.0
        assert led.one("SELECT COUNT(*) AS n FROM outbox")["n"] == 2
        assert led.one("SELECT COUNT(*) AS n FROM markers")["n"] == 1
    finally:
        led.close()
    again = Ledger()                                              # a second open changes nothing
    try:
        assert again.one("SELECT COUNT(*) AS n FROM outbox")["n"] == 2
    finally:
        again.close()


def test_v01_ledger_work_continues_after_the_update(env, fake):
    switches.set_switch("first_review_done", True, "t")
    t = time.time()
    if config.local_day(t) != config.local_day(t + 40 * 60):
        t -= 45 * 60                                              # keep both runs on one local day (daily count)
    _write_v1_ledger(env, t)

    st = pipeline.run(now=t)
    assert st["markers"] == 1                                     # the old marker file (with launcher_hint) was read
    assert st["notes"] == 1 and st["chunks"] == 0                 # the queued task ran; s1 was not read again
    assert fake.calls == 1                                        # the other arm's task was not carried over
    assert st["drafts"] == 0                                      # the batch clock carried over: not yet
    assert st["outbox"] == 1                                      # the draft v0.1.x had not handed off yet
    [waiting] = store.all_drafts()
    assert waiting["state"] == "pending" and "Feature store as-of joins" in waiting["summary"]

    st = pipeline.run(now=t + 31 * 60)
    assert st["drafts"] == 0                                      # same label as the earlier draft: not again
    led = Ledger()
    try:
        assert led.one("SELECT duplicates FROM batches ORDER BY at DESC LIMIT 1")["duplicates"] == 1
        assert led.one("SELECT calls_today FROM runners WHERE runner='claude'")["calls_today"] == 7   # 5 + note + batch
        assert led.one("SELECT COUNT(*) AS n FROM notes WHERE batched_in IS NOT NULL")["n"] == 1
    finally:
        led.close()
    assert len(store.all_drafts()) == 1
