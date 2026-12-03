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
import shlex
import sqlite3
import time
import urllib.parse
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


class LedgerFormatError(Exception):
    """The ledger file was written in a format this build does not read. It is never changed or removed here."""


def format_stop(path: str) -> str:
    """The one line a command shows instead of reading a ledger in another format: what the file is, that nothing was
    changed, and how to set it aside (a rename with a time stamp; never a deletion). Paths go through the output
    masker."""
    from ..install.setup_hooks import mask
    aside = f"{path}.aside-{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}"
    return mask(f"collector: {path} is not in the format this version reads (which sessions were read how far, and "
                "notes waiting to become draft cards), so collection stopped. Nothing was changed: there is no code "
                "that converts it. When the member agrees, move it aside with "
                f"`mv {shlex.quote(path)} {shlex.quote(aside)}` and check with `paddock doctor`; the next collection "
                "reads only sessions from then on.")


def check_format(path: str | None = None) -> str | None:
    """None when the ledger at `path` is missing, empty or this build's own (schema version and every table);
    otherwise the one-line stop (`format_stop`). Opened read-only: nothing is created, changed or locked for long."""
    path = path or config.ledger_path()
    try:
        if os.path.getsize(path) == 0:
            return None
    except OSError:
        return None
    try:
        db = sqlite3.connect(f"file:{urllib.parse.quote(path)}?mode=ro", uri=True, timeout=30)
        try:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        finally:
            db.close()
    except sqlite3.Error:                                   # not a SQLite file at all
        return format_stop(path)
    if version == 0 and not tables:
        return None                                         # an empty database: created on first use
    if version != SCHEMA_VERSION or not set(TABLES) <= tables:
        return format_stop(path)
    return None


class Ledger:
    def __init__(self, path: str | None = None):
        self.path = path or config.ledger_path()
        if self.path != ":memory:":
            config.ensure_data_home()
            new = not os.path.exists(self.path)
            stop = check_format(self.path)                  # read-only, before anything opens it for writing
            if stop:
                raise LedgerFormatError(stop)
        else:
            new = False
        self.db = sqlite3.connect(self.path, isolation_level=None, timeout=30)
        self.db.row_factory = sqlite3.Row
        try:
            if self._version() != SCHEMA_VERSION:
                with self.tx() as db:
                    version = self._version()               # checked again: another process may have created it
                    if version != SCHEMA_VERSION:
                        has_tables = db.execute("SELECT 1 FROM sqlite_master WHERE type='table'").fetchone()
                        if version != 0 or has_tables:      # a ledger in another format: stop, change nothing
                            raise LedgerFormatError(format_stop(self.path))
                        for ddl in TABLES.values():
                            db.execute(ddl)
                        db.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        except sqlite3.DatabaseError:
            self.db.close()
            raise LedgerFormatError(format_stop(self.path)) from None
        except BaseException:
            self.db.close()
            raise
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
