"""Codex: <CODEX_HOME>/sessions/YYYY/MM/DD/rollout-*.jsonl (one file per thread).

CODEX_HOMEs: ~/.codex, $CODEX_HOME, Orca accounts (~/Library/Application Support/orca/codex-accounts/*/home,
orca/codex-runtime-home/home), config.json extra_roots, hook markers.
Record shape (observed, codex-cli 0.171.0; the hooks docs say the transcript format may change):
{timestamp, type, payload}. `session_meta.payload` has id, cwd, originator (codex-tui, codex_exec),
source ("cli", "exec" or {"subagent": ...}). Human prompts: `event_msg` item_completed items of type
UserMessage (current) or `event_msg` user_message (older). `response_item` messages with role user also
carry injected context (AGENTS.md, environment_context), so they are not read as prompts.
Older rollouts are compressed to .jsonl.zst by Codex; they are read only where Python has
compression.zstd (3.14+), otherwise counted as unreadable in doctor.
"""
from __future__ import annotations

import glob
import os

from .base import Parsed, SessionFile, Turn, add_file, home_glob, parse_ts, peek_jsonl, read_jsonl, text_of

AGENT = "codex"
KNOWN_TYPES = {"session_meta", "event_msg", "response_item", "turn_context", "token_usage_record",
               "world_state", "compacted", "inter_agent_communication_metadata"}

try:  # Python 3.14+
    from compression import zstd as _zstd  # type: ignore
except Exception:  # noqa: BLE001
    _zstd = None


def zstd_available() -> bool:
    return _zstd is not None


def _open_zst(path: str) -> bytes:
    if _zstd is None:
        raise OSError("compression.zstd not available")
    with open(path, "rb") as f:
        return _zstd.decompress(f.read())


def opener_for(path: str):
    return _open_zst if path.endswith(".zst") else None


def homes(settings, beacons: list[str]) -> list[tuple[str, str]]:
    from .. import config
    out = [(os.path.join(config.scan_home(), ".codex"), "default")]
    env = os.environ.get("CODEX_HOME")
    if env:
        out.append((env, "orca" if "/orca/" in env else "default"))
    for d in sorted(home_glob("Library/Application Support/orca/codex-accounts/*/home")):
        out.append((d, "orca"))
    for d in home_glob("Library/Application Support/orca/codex-runtime-home/home"):
        out.append((d, "orca"))
    for d in (settings.extra_roots or {}).get(AGENT, []) + beacons:
        out.append((os.path.expanduser(d), "orca" if "/orca/" in d else "default"))
    return out


def discover(settings, beacons: list[str]) -> list[SessionFile]:
    seen = set()
    sids: set = set()
    out = []
    for home, host in homes(settings, beacons):
        real = os.path.realpath(home)
        if real in seen or not os.path.isdir(os.path.join(real, "sessions")):
            continue
        seen.add(real)
        for p in glob.glob(os.path.join(real, "sessions", "**", "rollout-*.jsonl*"), recursive=True):
            if not (p.endswith(".jsonl") or p.endswith(".jsonl.zst")):
                continue
            base = os.path.basename(p).split(".")[0]
            sid = base[-36:] if len(base) >= 36 else base
            if sid in sids:      # observed: Orca hardlinks the same rollout into several CODEX_HOMEs
                continue
            sids.add(sid)
            out.append(SessionFile(AGENT, p, real, host, sid))
    return out


def _source(v) -> str | None:
    if isinstance(v, str):
        return v
    if isinstance(v, dict) and v:
        return next(iter(v.keys()))
    return None


def peek(path: str) -> dict:
    m = peek_jsonl(path, ["payload.cwd", "payload.originator", "payload.source"], opener=opener_for(path))
    return {"cwd": m.get("payload.cwd"), "entrypoint": m.get("payload.originator"),
            "source": _source(m.get("payload.source"))}


def _user_text(pl: dict) -> str | None:
    if pl.get("type") == "user_message":
        return pl.get("message") if isinstance(pl.get("message"), str) else None
    if pl.get("type") == "item_completed":
        item = pl.get("item") if isinstance(pl.get("item"), dict) else {}
        if item.get("type") == "UserMessage":
            return text_of(item.get("content"))
    return None


def parse(path: str, cursor: int) -> Parsed:
    p = Parsed(cursor_end=cursor)
    turn: Turn | None = None
    for rec, end in read_jsonl(path, cursor, opener=opener_for(path)):
        p.cursor_end = end
        if rec is None:
            p.bad_lines += 1
            continue
        p.records += 1
        t = rec.get("type")
        if t not in KNOWN_TYPES:
            p.unknown_records += 1
            continue
        pl = rec.get("payload") if isinstance(rec.get("payload"), dict) else {}
        ts = parse_ts(rec.get("timestamp"))
        if t == "session_meta":
            p.session_id = str(pl.get("id") or pl.get("session_id") or p.session_id)
            p.see_cwd(pl.get("cwd"))
            p.entrypoint = pl.get("originator") or p.entrypoint
            p.source = _source(pl.get("source")) or p.source
            continue
        if t == "turn_context":
            p.see_cwd(pl.get("cwd"))
            continue
        if t == "event_msg":
            text = _user_text(pl)
            if text is not None:
                text = text.strip()
                if not text:
                    continue
                p.touch_ts(ts)
                src = "automated" if (p.entrypoint == "codex_exec" or p.source in ("exec", "subagent")) else "human"
                turn = Turn(prompt=text, prompt_source=src, ts=ts)
                p.turns.append(turn)
                if p.first_prompt is None and cursor == 0:
                    p.first_prompt = text
                continue
            if turn is None:
                turn = Turn(prompt="", prompt_source="none", ts=ts)
                p.turns.append(turn)
            p.touch_ts(ts)
            if pl.get("type") == "agent_message" and isinstance(pl.get("message"), str):
                turn.reply = pl["message"].strip() or turn.reply
            elif pl.get("type") == "item_completed":
                item = pl.get("item") if isinstance(pl.get("item"), dict) else {}
                it = item.get("type")
                if it == "AgentMessage":
                    txt = text_of(item.get("content")).strip()
                    if txt:
                        turn.reply = txt
                elif it == "CommandExecution":
                    if item.get("exit_code") not in (0, None):
                        turn.error = True
                    for pc in item.get("parsed_cmd") or []:
                        if isinstance(pc, dict):
                            add_file(turn, pc.get("path"))
                elif it == "McpToolCall":
                    turn.tools[f"mcp:{item.get('server')}.{item.get('tool')}"] += 1
        elif t == "response_item" and pl.get("type") in ("function_call", "custom_tool_call"):
            if turn is None:
                turn = Turn(prompt="", prompt_source="none", ts=ts)
                p.turns.append(turn)
            turn.tools[str(pl.get("name") or "?")] += 1
    return p


def first_prompt(path: str) -> str | None:
    for rec, _ in read_jsonl(path, 0, opener=opener_for(path)):
        if rec and rec.get("type") == "event_msg" and isinstance(rec.get("payload"), dict):
            text = _user_text(rec["payload"])
            if text and text.strip():
                return text.strip()
    return None
