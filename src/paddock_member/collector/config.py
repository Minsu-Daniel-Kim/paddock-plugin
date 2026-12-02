"""Collector paths, limits and the extraction settings (ported from P-1b `config.py`).

State lives under ~/.nitro/paddock/collector (mode 700): ledger.sqlite, marks/, collector.lock, collector.log,
state.json, extract-cwd/ (extraction runs; inside the package's own data directory, which is never collected).
"""
from __future__ import annotations

import os
import time
from dataclasses import dataclass, field

from .. import config as member_config

AGENTS = ("claude_code", "codex", "gemini_cli", "antigravity")

# Settled-session rules (P-1b design 2).
QUIET_SECONDS = 30 * 60          # a session is settled after 30 minutes without writes
CHECKPOINT_PROMPTS = 40          # long open session: process a chunk every 40 new human prompts
CHECKPOINT_SECONDS = 4 * 3600    # ... or every 4 hours of new activity
BATCH_INTERVAL_SECONDS = 30 * 60 # batch step at most every 30 minutes, skipped without new notes

# Digest limits (P-1b design 3: about 16k characters per session chunk, head 4k + tail 12k).
DIGEST_MAX_CHARS = 16_000
DIGEST_HEAD_CHARS = 4_000
PROMPT_MAX_CHARS = 2_000
REPLY_MAX_CHARS = 1_500
FILES_PER_TURN = 8

# Extraction safety rails (P-1b).
RUN_MAX_SECONDS = 20 * 60        # one collector run stops starting new model calls after this
DAILY_CALL_CAP = 150             # per extraction runner per local day
RUNNER_CONCURRENCY = {"claude": 3, "codex": 2, "agy": 2}   # parallel note calls
BACKOFF_BASE_SECONDS = 10 * 60
BACKOFF_MAX_SECONDS = 6 * 3600
CLI_TIMEOUT_SECONDS = 180

# Marker sentinel: the first line of every extraction prompt. Sessions that carry it are ours (recursion guard).
EXTRACTOR_SENTINEL = "PADDOCK-COLLECTOR-EXTRACTOR v1"
OLD_SENTINELS = ("PADDOCK-P1B-EXTRACTOR v1",)      # sessions left by the P-1b experiment on pilot machines
EXTRACTOR_ENV = "PADDOCK_COLLECTOR"


def scan_home() -> str:
    return member_config.home()


def data_home() -> str:
    return os.path.join(member_config.paddock_dir(), "collector")


def nitro_home() -> str:
    return member_config.nitro_dir()


def ensure_data_home() -> str:
    d = data_home()
    for p in (member_config.nitro_dir(), member_config.paddock_dir(), d, os.path.join(d, "marks")):
        os.makedirs(p, mode=0o700, exist_ok=True)
    try:
        os.chmod(d, 0o700)
    except OSError:
        pass
    return d


def marks_dir() -> str:
    return os.path.join(data_home(), "marks")


def ledger_path() -> str:
    return os.path.join(data_home(), "ledger.sqlite")


def lock_path() -> str:
    return os.path.join(data_home(), "collector.lock")


def log_path() -> str:
    return os.path.join(data_home(), "collector.log")


def state_path() -> str:
    return os.path.join(data_home(), "state.json")


def extract_cwd() -> str:
    """Dedicated, empty working directory for extraction runs (inside the package's data directory, which the folder
    policy always treats as off: recursion guard 2 of 3)."""
    d = os.path.join(data_home(), "extract-cwd")
    os.makedirs(d, mode=0o700, exist_ok=True)
    return d


@dataclass
class Settings:
    """Collector settings. Fixed in the build (there is no settings file for these on member machines)."""

    extra_roots: dict = field(default_factory=dict)     # {"claude_code": [config dirs], "codex": [CODEX_HOMEs]}
    claude_config_dir: str | None = None     # CLAUDE_CONFIG_DIR for extraction runs (None = CLI default)
    models: dict = field(default_factory=lambda: {
        "claude_note": "haiku", "claude_batch": "sonnet", "codex": "gpt-6.1-terra", "agy": None,
    })
    baseline: float | None = None            # sessions untouched since before this time are history

    @classmethod
    def load(cls) -> "Settings":
        return cls()


def local_day(ts: float | None = None) -> str:
    return time.strftime("%Y-%m-%d", time.localtime(ts if ts is not None else time.time()))


def iso(ts: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts))


def log(msg: str) -> None:
    """Counts and states only. Never pass session text here."""
    try:
        ensure_data_home()
        fd = os.open(log_path(), os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        try:
            os.write(fd, f"{time.strftime('%Y-%m-%dT%H:%M:%S%z')} {msg}\n".encode("utf-8"))
        finally:
            os.close(fd)
    except OSError:
        pass
