"""Claude Code: <config dir>/projects/<encoded cwd>/<session id>.jsonl (one file per session).

Config dirs: ~/.claude, $CLAUDE_CONFIG_DIR, Orca profiles (~/Library/Application Support/orca/
claude-profiles/*/home), ~/.claude-*, config.json extra_roots, and dirs reported by hook markers.
Several config dirs may share one projects/ folder through a symlink; they are read once.
Record shape (observed on this machine, Claude Code 2.1.334; the format is not a public contract):
one JSON object per line with `type` (user, assistant, and ~20 internal kinds that are ignored),
`sessionId`, `cwd`, `gitBranch`, `entrypoint` (cli, sdk-cli, ...), `isSidechain`, `isMeta`,
`timestamp`, `message.content` (str or blocks: text, tool_use, tool_result, thinking).
"""
from __future__ import annotations

import glob
import os
import re

from .. import config
from .base import Parsed, SessionFile, Turn, add_file, home_glob, parse_ts, peek_jsonl, read_jsonl, text_of

AGENT = "claude_code"
KNOWN_TYPES = {"user", "assistant", "attachment", "system", "summary", "ai-title", "last-prompt",
               "data-flow-records", "api-request", "api-request-blob", "api-request-shape", "session-owner",
               "atis-latch", "mode", "permission-mode", "queue-operation", "file-history-snapshot",
               "file-history-delta", "frame-link", "pr-link", "tools-used", "cost-state", "custom-title",
               "tag", "agent-name"}
_FILE_KEYS = ("file_path", "path", "notebook_path")
_TAG_ONLY = re.compile(r"^\s*<([a-z-]+)>")


def config_dirs(settings, beacons: list[str]) -> list[tuple[str, str]]:
    """(config dir, host) candidates; host is 'orca' for Orca profiles, else 'default'."""
    out: list[tuple[str, str]] = []
    out.append((os.path.join(config.scan_home(), ".claude"), "default"))
    env = os.environ.get("CLAUDE_CONFIG_DIR")
    if env:
        out.append((env, "orca" if "/orca/claude-profiles/" in env else "default"))
    for d in sorted(home_glob("Library/Application Support/orca/claude-profiles/*/home")):
        out.append((d, "orca"))
    for d in sorted(home_glob(".claude-*")):
        if os.path.isdir(d):
            out.append((d, "default"))
    for d in (settings.extra_roots or {}).get(AGENT, []) + beacons:
        out.append((os.path.expanduser(d), "orca" if "/orca/claude-profiles/" in d else "default"))
    return out


def discover(settings, beacons: list[str]) -> list[SessionFile]:
    owners: dict[str, tuple[str, str]] = {}    # real projects/ path -> (config dir, host)
    aliases: dict[str, tuple[str, str]] = {}
    for cfg, host in config_dirs(settings, beacons):
        proj = os.path.join(cfg, "projects")
        if not os.path.isdir(proj):
            continue
        real = os.path.realpath(proj)
        if real == os.path.join(os.path.realpath(cfg), "projects"):
            owners.setdefault(real, (os.path.realpath(cfg), host))
        else:
            aliases.setdefault(real, (os.path.realpath(cfg), host))
    for real, v in aliases.items():
        owners.setdefault(real, (os.path.dirname(real), v[1]))
    out = []
    for real, (root, host) in owners.items():
        for p in glob.glob(os.path.join(real, "*", "*.jsonl")):
            out.append(SessionFile(AGENT, p, root, host, os.path.splitext(os.path.basename(p))[0]))
    return out


def peek(path: str) -> dict:
    m = peek_jsonl(path, ["cwd", "entrypoint", "gitBranch"])
    return {"cwd": m.get("cwd"), "entrypoint": m.get("entrypoint"), "git_branch": m.get("gitBranch")}


def parse(path: str, cursor: int) -> Parsed:
    p = Parsed(session_id=os.path.splitext(os.path.basename(path))[0], cursor_end=cursor)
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
        if t not in ("user", "assistant") or rec.get("isSidechain"):
            continue
        p.see_cwd(rec.get("cwd"))
        p.git_branch = rec.get("gitBranch") or p.git_branch
        p.entrypoint = rec.get("entrypoint") or p.entrypoint
        ts = parse_ts(rec.get("timestamp"))
        p.touch_ts(ts)
        msg = rec.get("message") if isinstance(rec.get("message"), dict) else {}
        content = msg.get("content")
        if t == "user":
            blocks = content if isinstance(content, list) else []
            if any(isinstance(b, dict) and b.get("type") == "tool_result" for b in blocks):
                if turn is not None and any(isinstance(b, dict) and b.get("is_error") for b in blocks):
                    turn.error = True
                continue
            if rec.get("isMeta"):
                continue
            text = text_of(content).strip()
            if not text:
                continue
            source = "human"
            m = _TAG_ONLY.match(text)
            if m:
                if m.group(1) in ("system-reminder", "local-command-stdout", "local-command-stderr",
                                  "local-command-caveat", "task-notification"):
                    continue
                source = "command"
                text = re.sub(r"<[^>]+>", " ", text)
                text = re.sub(r"\s+", " ", text).strip()[:300]
            if (p.entrypoint or "").startswith("sdk"):
                source = "automated"
            turn = Turn(prompt=text, prompt_source=source, ts=ts)
            p.turns.append(turn)
            if p.first_prompt is None and cursor == 0:
                p.first_prompt = text
        else:
            if turn is None:
                turn = Turn(prompt="", prompt_source="none", ts=ts)
                p.turns.append(turn)
            for b in content if isinstance(content, list) else []:
                if not isinstance(b, dict):
                    continue
                if b.get("type") == "text" and isinstance(b.get("text"), str) and b["text"].strip():
                    turn.reply = b["text"].strip()
                elif b.get("type") == "tool_use":
                    turn.tools[str(b.get("name") or "?")] += 1
                    inp = b.get("input") if isinstance(b.get("input"), dict) else {}
                    for k in _FILE_KEYS:
                        add_file(turn, inp.get(k))
    return p


def first_prompt(path: str) -> str | None:
    for rec, _ in read_jsonl(path, 0):
        if rec and rec.get("type") == "user" and not rec.get("isMeta") and not rec.get("isSidechain"):
            content = (rec.get("message") or {}).get("content")
            if isinstance(content, list) and any(isinstance(b, dict) and b.get("type") == "tool_result"
                                                 for b in content):
                continue
            text = text_of(content).strip()
            if text:
                return text
    return None
