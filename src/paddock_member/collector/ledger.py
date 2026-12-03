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

SCHEMA_VERSION = 2
TABLES = {
    "meta": "CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT)",
    "sessions": """CREATE TABLE IF NOT EXISTS sessions (
  agent TEXT, sid TEXT, path TEXT, root TEXT, kind TEXT, cwd TEXT, first_seen REAL, mtime REAL, size INTEGER,
  cursor INTEGER DEFAULT 0, chunk_start REAL, status TEXT, reason TEXT, job_key TEXT, chunks INTEGER DEFAULT 0,
  last_processed REAL, settled_at REAL, PRIMARY KEY (agent, sid))""",
    "chunks": """CREATE TABLE IF NOT EXISTS chunks (
  chunk_id TEXT PRIMARY KEY, agent TEXT, sid TEXT, cursor_from INTEGER, cursor_to INTEGER, created REAL,
  observed_at REAL, settled_at REAL, kind TEXT, job_key TEXT, cwd TEXT, cwds TEXT, digest TEXT, redactions TEXT,
  turns INTEGER, human_prompts INTEGER, sessions TEXT)""",
    "tasks": """CREATE TABLE IF NOT EXISTS tasks (
  chunk_id TEXT PRIMARY KEY, status TEXT, attempts INTEGER DEFAULT 0, last_error TEXT, note_id TEXT, done_at REAL)""",
    "notes": """CREATE TABLE IF NOT EXISTS notes (
  note_id TEXT PRIMARY KEY, chunk_id TEXT, runner TEXT, model TEXT, created REAL, json TEXT, batched_in TEXT)""",
    "runners": """CREATE TABLE IF NOT EXISTS runners (
  runner TEXT PRIMARY KEY, backoff_until REAL DEFAULT 0, failures INTEGER DEFAULT 0, day TEXT,
  calls_today INTEGER DEFAULT 0, warned_day TEXT, last_error TEXT)""",
    "markers": """CREATE TABLE IF NOT EXISTS markers (
  id INTEGER PRIMARY KEY AUTOINCREMENT, fname TEXT UNIQUE, agent TEXT, event TEXT, ts REAL, sid TEXT, kind TEXT,
  cwd TEXT, cwds TEXT, config_dir TEXT, transcript_path TEXT)""",
    "jobs": """CREATE TABLE IF NOT EXISTS jobs (job_key TEXT, day TEXT, chunk_id TEXT, sessions INTEGER,
  PRIMARY KEY (job_key, day))""",
    "outbox": """CREATE TABLE IF NOT EXISTS outbox (
  idempotency_key TEXT PRIMARY KEY, draft_id TEXT, created REAL, category TEXT, label_norm TEXT, status TEXT,
  json TEXT, batch_id TEXT, state TEXT, project_key TEXT, handed_off INTEGER DEFAULT 0)""",
    "batches": """CREATE TABLE IF NOT EXISTS batches (
  batch_id TEXT PRIMARY KEY, at REAL, notes INTEGER, drafts INTEGER, duplicates INTEGER, blocked INTEGER,
  blocked_types TEXT)""",
    "health": "CREATE TABLE IF NOT EXISTS health (agent TEXT PRIMARY KEY, day TEXT, ok INTEGER, detail TEXT)",
}


def _columns(db, table: str) -> list[str]:
    return [r[1] for r in db.execute(f"PRAGMA table_info({table})")]


def _migrate_v1(db) -> None:
    """Ledgers written by v0.1.0-v0.1.2 (no user_version) -> schema 2, in place and in one transaction.

    Version 1 carried columns of an earlier experiment build: an `arm` label on tasks, notes, outbox and batches,
    token and cost totals per runner (table `arms`, now `runners`), launcher labels, per-run statistics (table
    `runs`) and a settle-to-draft latency. Every table is rebuilt with the columns it keeps; the rows carry over,
    so session cursors, queued tasks, unbatched notes, the duplicate check, backoff and daily caps all continue.
    v0.1.x only ever wrote the arm 'native'; rows of any other arm (an earlier test build) are not carried over,
    as v0.1.x never batched them either."""
    have = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if "arms" in have and "runners" not in have:
        db.execute("ALTER TABLE arms RENAME TO runners")
        have = (have - {"arms"}) | {"runners"}
    for name, ddl in TABLES.items():
        if name not in have:
            continue
        old = _columns(db, name)
        db.execute(f"ALTER TABLE {name} RENAME TO {name}_v1")
        db.execute(ddl)
        keep = [c for c in _columns(db, name) if c in old]
        where = " WHERE arm IS NULL OR arm='native'" if "arm" in old else ""
        cols = ", ".join(keep)
        db.execute(f"INSERT OR IGNORE INTO {name} ({cols}) SELECT {cols} FROM {name}_v1{where}")
        db.execute(f"DROP TABLE {name}_v1")
    db.execute("DROP TABLE IF EXISTS runs")
    db.execute("DROP TABLE IF EXISTS arms")
    db.execute("UPDATE OR IGNORE meta SET k='last_batch' WHERE k='last_batch_native'")
    db.execute("DELETE FROM meta WHERE k LIKE 'last_batch_%' AND k != 'last_batch'")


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
        if self._version() < SCHEMA_VERSION:
            with self.tx() as db:
                if self._version() < SCHEMA_VERSION:          # checked again: another process may have done it
                    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='sessions'").fetchone():
                        _migrate_v1(db)
                    for ddl in TABLES.values():
                        db.execute(ddl)
                    db.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        if new:
            os.chmod(self.path, 0o600)

    def _version(self) -> int:
        return self.db.execute("PRAGMA user_version").fetchone()[0]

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
