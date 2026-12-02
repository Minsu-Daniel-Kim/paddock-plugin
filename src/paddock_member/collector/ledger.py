"""SQLite ledger: what was seen, how far each session was read, chunks, notes, drafts, labels.

Crash safety: a chunk (redacted digest) and the session cursor move in one transaction; a note and its
task's done flag move in one transaction; drafts and their notes' batched flag move in one transaction. A draft is
handed to the outbox directory (outbox/store.py) after that commit and marked handed_off; a crash in between is
repaired by the next run (pipeline.handoff), and the outbox keeps an existing file as it is, so nothing is lost or
duplicated.
"""
from __future__ import annotations

import json
import os
import sqlite3
from contextlib import contextmanager

from . import config

SCHEMA = """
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


class Ledger:
    def __init__(self, path: str | None = None):
        self.path = path or config.ledger_path()
        if self.path != ":memory:":
            config.ensure_data_home()
            new = not os.path.exists(self.path)
        else:
            new = False
        self.db = sqlite3.connect(self.path, isolation_level=None, timeout=30)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        if new:
            os.chmod(self.path, 0o600)

    @contextmanager
    def tx(self):
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield self.db
        except BaseException:
            self.db.execute("ROLLBACK")
            raise
        else:
            self.db.execute("COMMIT")

    def q(self, sql: str, args: tuple = ()) -> list[sqlite3.Row]:
        return self.db.execute(sql, args).fetchall()

    def one(self, sql: str, args: tuple = ()):
        r = self.db.execute(sql, args).fetchone()
        return r

    def get_meta(self, k: str, default=None):
        r = self.one("SELECT v FROM meta WHERE k=?", (k,))
        return json.loads(r["v"]) if r else default

    def set_meta(self, k: str, v) -> None:
        self.db.execute("INSERT OR REPLACE INTO meta (k, v) VALUES (?, ?)", (k, json.dumps(v)))

    def close(self) -> None:
        self.db.close()
