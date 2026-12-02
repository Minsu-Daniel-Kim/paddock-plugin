"""Google Antigravity (app, CLI, IDE): <app data dir>/brain/<conversation id>/.system_generated/logs/transcript.jsonl
with app data dir ~/.gemini/antigravity (app), ~/.gemini/antigravity-cli (agy), ~/.gemini/antigravity-ide (IDE)
(antigravity.google/docs/hooks, transcriptPath example).

Record shape (observed, agy 1.5.21): {step_index, source (USER_EXPLICIT, MODEL, SYSTEM), type (USER_INPUT,
PLANNER_RESPONSE, GENERIC, SYSTEM_MESSAGE, CHECKPOINT, ERROR_MESSAGE), status, created_at, content,
tool_calls: [{name, args}], thinking, model, token counts}. The transcript has no working directory; it
comes from the Stop hook marker (workspacePaths) when there is one.
"""
from __future__ import annotations

import glob
import os

from .. import config
from .base import Parsed, SessionFile, Turn, add_file, parse_ts, read_jsonl

AGENT = "antigravity"
APPS = {"antigravity": "app", "antigravity-cli": "cli", "antigravity-ide": "ide"}
KNOWN_TYPES = {"USER_INPUT", "PLANNER_RESPONSE", "GENERIC", "SYSTEM_MESSAGE", "CHECKPOINT", "ERROR_MESSAGE"}
_FILE_ARGS = ("Path", "AbsolutePath", "TargetFile", "File", "path", "file_path")


def discover(settings, beacons: list[str]) -> list[SessionFile]:
    out = []
    for app, host in APPS.items():
        base = os.path.join(config.scan_home(), ".gemini", app, "brain")
        for p in glob.glob(os.path.join(base, "*", ".system_generated", "logs", "transcript.jsonl")):
            sid = os.path.basename(os.path.dirname(os.path.dirname(os.path.dirname(p))))
            out.append(SessionFile(AGENT, p, base, host, sid))
    return out


def peek(path: str) -> dict:
    """No cwd in the transcript. 'subagent' when the file opens with a SYSTEM_MESSAGE (see parse)."""
    first = next((rec for rec, _ in read_jsonl(path, 0) if rec), None)
    return {"cwd": None, "entrypoint": None,
            "source": "subagent" if first and first.get("type") == "SYSTEM_MESSAGE" else None}


def parse(path: str, cursor: int) -> Parsed:
    sid = os.path.basename(os.path.dirname(os.path.dirname(os.path.dirname(path))))
    p = Parsed(session_id=sid, cursor_end=cursor)
    turn: Turn | None = None
    for rec, end in read_jsonl(path, cursor):
        p.cursor_end = end
        if rec is None:
            p.bad_lines += 1
            continue
        p.records += 1
        t = rec.get("type")
        if t not in KNOWN_TYPES:
            p.unknown_records += 1
            continue
        ts = parse_ts(rec.get("created_at"))
        p.touch_ts(ts)
        content = rec.get("content") if isinstance(rec.get("content"), str) else ""
        if t == "USER_INPUT":
            text = content.strip()
            if not text:
                continue
            turn = Turn(prompt=text, ts=ts)
            p.turns.append(turn)
            if p.first_prompt is None and cursor == 0:
                p.first_prompt = text
            continue
        if t == "SYSTEM_MESSAGE" and cursor == 0 and p.records == 1 and content.strip():
            # Observed: conversations started by another agent (subagents) open with a SYSTEM_MESSAGE that
            # carries the task and have no USER_INPUT. Read it as an automated prompt.
            p.source = "subagent"
            turn = Turn(prompt=content.strip(), prompt_source="automated", ts=ts)
            p.turns.append(turn)
            p.first_prompt = p.first_prompt or turn.prompt
            continue
        if t in ("SYSTEM_MESSAGE", "CHECKPOINT"):
            continue
        if turn is None:
            turn = Turn(prompt="", prompt_source="none", ts=ts)
            p.turns.append(turn)
        if t == "ERROR_MESSAGE":
            turn.error = True
            continue
        if t == "PLANNER_RESPONSE" and content.strip():
            turn.reply = content.strip()
        for tc in rec.get("tool_calls") or []:
            if isinstance(tc, dict):
                turn.tools[str(tc.get("name") or "?")] += 1
                args = tc.get("args") if isinstance(tc.get("args"), dict) else {}
                for k in _FILE_ARGS:
                    add_file(turn, args.get(k))
    return p


def first_prompt(path: str) -> str | None:
    for rec, _ in read_jsonl(path, 0):
        if rec and rec.get("type") in ("USER_INPUT", "SYSTEM_MESSAGE") and isinstance(rec.get("content"), str) \
                and rec["content"].strip():
            return rec["content"].strip()
    return None
