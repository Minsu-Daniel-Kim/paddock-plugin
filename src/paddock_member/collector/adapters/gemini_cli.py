"""Gemini CLI: ~/.gemini/tmp/<project>/chats/session-*.json (v0.69.0 on this machine) or session-*.jsonl
(newer releases, per the research report; not observed here).

.json shape (observed, v0.69.0): {sessionId, projectHash, startTime, lastUpdated, messages: [{id, timestamp,
type: user|gemini|..., content, toolCalls: [{name, args, ...}]}]}. The whole file is rewritten on every
turn, so the cursor counts messages, not bytes. A file caught mid-write fails to parse and is retried on
the next run. The project folder: ~/.gemini/projects.json maps absolute paths to the short names used for
tmp/<name>; older folders are named by a sha256 of the path.
"""
from __future__ import annotations

import glob
import hashlib
import json
import os

from .. import config
from .base import Parsed, SessionFile, Turn, add_file, parse_ts, read_jsonl, text_of

AGENT = "gemini_cli"
USER_TYPES = {"user"}
MODEL_TYPES = {"gemini", "model", "assistant"}
KNOWN_TYPES = USER_TYPES | MODEL_TYPES | {"info", "error", "warning", "tool", "system", "session_metadata"}
_FILE_ARGS = ("file_path", "absolute_path", "path", "dir_path")


def gemini_home() -> str:
    return os.path.join(os.environ.get("GEMINI_CLI_HOME") or config.scan_home(), ".gemini")


def discover(settings, beacons: list[str]) -> list[SessionFile]:
    out = []
    base = os.path.join(gemini_home(), "tmp")
    for p in glob.glob(os.path.join(base, "*", "chats", "session-*.json")) + \
            glob.glob(os.path.join(base, "*", "chats", "session-*.jsonl")):
        sid = os.path.splitext(os.path.basename(p))[0]
        out.append(SessionFile(AGENT, p, base, "cli", sid))
    return out


def _project_dir_for(path: str) -> str | None:
    name = os.path.basename(os.path.dirname(os.path.dirname(path)))
    try:
        with open(os.path.join(gemini_home(), "projects.json"), encoding="utf-8") as f:
            projects = (json.load(f) or {}).get("projects") or {}
    except (OSError, ValueError, AttributeError):
        projects = {}
    for root, short in projects.items() if isinstance(projects, dict) else []:
        if short == name or hashlib.sha256(root.encode()).hexdigest() == name:
            return root
    return None


def peek(path: str) -> dict:
    return {"cwd": _project_dir_for(path), "entrypoint": "cli"}


def _messages(path: str) -> tuple[list, int]:
    """(messages, bad) for .json or .jsonl. Raises ValueError if a .json file is not complete JSON."""
    if path.endswith(".jsonl"):
        msgs, bad = [], 0
        for rec, _ in read_jsonl(path, 0):
            if rec is None:
                bad += 1
            elif isinstance(rec.get("messages"), list):
                msgs.extend(m for m in rec["messages"] if isinstance(m, dict))
            else:
                msgs.append(rec)
        return msgs, bad
    with open(path, encoding="utf-8") as f:
        doc = json.load(f)
    if not isinstance(doc, dict) or not isinstance(doc.get("messages"), list):
        raise ValueError("unexpected gemini session shape")
    return [m for m in doc["messages"] if isinstance(m, dict)], 0


def _drop_context(content):
    """Observed (v0.69.0): the first user message carries a "<session_context>" part that Gemini CLI adds
    (environment notes, not the member's words). Drop such parts."""
    if isinstance(content, list):
        return [c for c in content if not (isinstance(c, dict) and isinstance(c.get("text"), str)
                                            and c["text"].lstrip().startswith("<session_context>"))]
    if isinstance(content, str) and content.lstrip().startswith("<session_context>"):
        return ""
    return content


def parse(path: str, cursor: int) -> Parsed:
    p = Parsed(session_id=os.path.splitext(os.path.basename(path))[0], cursor_end=cursor, entrypoint="cli")
    try:
        msgs, p.bad_lines = _messages(path)
    except (OSError, ValueError):
        p.bad_lines += 1
        return p
    p.see_cwd(_project_dir_for(path))
    turn: Turn | None = None
    for i, m in enumerate(msgs):
        if i < cursor:
            continue
        p.cursor_end = i + 1
        p.records += 1
        t = m.get("type")
        if t not in KNOWN_TYPES:
            p.unknown_records += 1
            continue
        ts = parse_ts(m.get("timestamp"))
        p.touch_ts(ts)
        if t in USER_TYPES:
            text = text_of(_drop_context(m.get("content"))).strip()
            if not text:
                continue
            turn = Turn(prompt=text, ts=ts)
            p.turns.append(turn)
            if p.first_prompt is None and cursor == 0:
                p.first_prompt = text
        elif t in MODEL_TYPES:
            if turn is None:
                turn = Turn(prompt="", prompt_source="none", ts=ts)
                p.turns.append(turn)
            txt = text_of(m.get("content")).strip()
            if txt:
                turn.reply = txt
            for tc in m.get("toolCalls") or []:
                if isinstance(tc, dict):
                    turn.tools[str(tc.get("name") or "?")] += 1
                    args = tc.get("args") if isinstance(tc.get("args"), dict) else {}
                    for k in _FILE_ARGS:
                        add_file(turn, args.get(k))
                    if tc.get("status") == "error":
                        turn.error = True
        elif t == "error" and turn is not None:
            turn.error = True
    return p


def first_prompt(path: str) -> str | None:
    return parse(path, 0).first_prompt
