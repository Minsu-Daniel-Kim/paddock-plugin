"""Common shapes and tolerant readers shared by the four adapters.

Adapters turn one agent's session file into a list of Turns: the human (or script) prompt, the last
assistant text of that turn, tool names, touched file paths, and an error flag. Tool output, file
contents, thinking blocks and logs are never kept (ticket design 3).
"""
from __future__ import annotations

import json
import os
import time
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime

from .. import config


@dataclass
class Turn:
    prompt: str = ""
    prompt_source: str = "human"       # human | command | automated
    reply: str = ""
    tools: Counter = field(default_factory=Counter)
    files: list = field(default_factory=list)
    error: bool = False
    ts: float | None = None


@dataclass
class Parsed:
    session_id: str = ""
    cwd: str | None = None
    git_branch: str | None = None
    entrypoint: str | None = None       # Claude entrypoint / Codex originator / app kind
    source: str | None = None           # Codex source (cli, exec, subagent)
    turns: list = field(default_factory=list)
    cursor_end: int = 0                 # bytes (JSONL) or messages (Gemini .json)
    first_ts: float | None = None
    last_ts: float | None = None
    records: int = 0
    unknown_records: int = 0
    bad_lines: int = 0
    first_prompt: str | None = None     # first human prompt of the whole file (for job keys / sentinel)
    cwds: set = field(default_factory=set)   # every working folder the records name (folder policy checks all)

    def see_cwd(self, cwd) -> None:
        if isinstance(cwd, str) and cwd:
            self.cwd = cwd
            self.cwds.add(cwd)

    @property
    def human_prompts(self) -> int:
        return sum(1 for t in self.turns if t.prompt and t.prompt_source == "human")

    def touch_ts(self, ts: float | None) -> None:
        if ts is None:
            return
        if self.first_ts is None or ts < self.first_ts:
            self.first_ts = ts
        if self.last_ts is None or ts > self.last_ts:
            self.last_ts = ts


@dataclass
class SessionFile:
    agent: str
    path: str
    root: str            # config dir / CODEX_HOME / store dir it was found under
    host: str            # where it ran from, as far as the path tells: default | orca | app | cli | ide
    session_id: str


def parse_ts(v) -> float | None:
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v) / (1000.0 if v > 1e11 else 1.0)
    if isinstance(v, str):
        s = v.strip()
        if not s:
            return None
        try:
            if s.endswith("Z"):
                s = s[:-1] + "+00:00"
            return datetime.fromisoformat(s).timestamp()
        except ValueError:
            return None
    return None


def read_jsonl(path: str, offset: int, opener=None):
    """Yield (record, end_offset) for complete lines after offset, reading one line at a time (memory stays
    at the size of the longest line). A last line without a newline is not consumed (still being written,
    or truncated). Lines that are not JSON objects yield (None, end)."""
    try:
        if opener is not None:
            import io
            f = io.BytesIO(opener(path))          # compressed archives: decompressed in memory
        else:
            f = open(path, "rb")
    except (OSError, ValueError):
        return
    with f:
        try:
            f.seek(offset)
        except (OSError, ValueError):
            return
        end = offset
        for raw in f:
            if not raw.endswith(b"\n"):
                break
            end += len(raw)
            body = raw.strip()
            if not body:
                yield None, end
                continue
            try:
                rec = json.loads(body.decode("utf-8", errors="replace"))
            except ValueError:
                yield None, end
                continue
            yield (rec if isinstance(rec, dict) else None), end


def peek_jsonl(path: str, keys: list[str], max_bytes: int = 256 * 1024, opener=None) -> dict:
    """Metadata only: first values of the given top-level (or 'payload.'-prefixed) keys from the start of
    the file. Used for the project policy check before any turn is parsed."""
    found: dict = {}
    try:
        if opener is not None:
            head = opener(path)[:max_bytes]
        else:
            with open(path, "rb") as f:
                head = f.read(max_bytes)
    except OSError:
        return found
    for raw in head.split(b"\n"):
        try:
            rec = json.loads(raw)
        except ValueError:
            continue
        if not isinstance(rec, dict):
            continue
        for k in keys:
            if k in found:
                continue
            if k.startswith("payload."):
                pl = rec.get("payload")
                if isinstance(pl, dict) and pl.get(k[8:]) not in (None, ""):
                    found[k] = pl[k[8:]]
            elif rec.get(k) not in (None, ""):
                found[k] = rec[k]
        if len(found) == len(keys):
            break
    return found


def text_of(content) -> str:
    """Plain text from a str or a list of {type: text, text: ...} blocks."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        out = []
        for b in content:
            if isinstance(b, str):
                out.append(b)
            elif isinstance(b, dict) and isinstance(b.get("text"), str) and b.get("type") in (
                    None, "text", "Text", "input_text", "output_text"):
                out.append(b["text"])
        return "\n".join(out)
    return ""


def add_file(turn: Turn, path) -> None:
    if isinstance(path, str) and path and len(turn.files) < 50 and path not in turn.files:
        turn.files.append(path)


def home_glob(pattern: str) -> list[str]:
    import glob
    return glob.glob(os.path.join(config.scan_home(), pattern))


def now() -> float:
    return time.time()
