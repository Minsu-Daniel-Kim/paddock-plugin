"""Common digest: deterministic text built from adapter Turns, capped and redacted. No model involved.

Kept: human/script prompts, the last assistant text of each turn, tool names with counts, touched file
paths (relative to the project folder), an error flag, timestamps. Dropped: tool output, file contents,
code, logs, thinking. Cap: DIGEST_MAX_CHARS, head DIGEST_HEAD_CHARS + tail; human prompts survive longest.
Every secret-looking value becomes [REDACTED:<type>] before the digest is stored or shown to a model.
"""
from __future__ import annotations

import hashlib
import os
import re

from . import config
from ..local import secrets as redact
from .adapters.base import Parsed, Turn

AUTOMATED_ENTRYPOINTS = ("sdk", "codex_exec")


def session_kind(agent: str, entrypoint: str | None, source: str | None) -> str:
    """automated when the session was started by a script or SDK (structural fields only);
    otherwise interactive. The model may refine interactive vs orchestrated."""
    ep = (entrypoint or "").lower()
    if ep.startswith("sdk") or ep == "codex_exec" or source in ("exec", "subagent"):
        return "automated"
    return "interactive"


def _rel(path: str, cwd: str | None) -> str:
    if cwd:
        try:
            if os.path.isabs(path) and (path == cwd or path.startswith(cwd.rstrip("/") + "/")):
                return os.path.relpath(path, cwd)
        except ValueError:
            pass
    home = config.scan_home()
    if path.startswith(home + "/"):
        return "~/" + path[len(home) + 1:]
    return path


def _clip(s: str, n: int) -> str:
    s = s.strip()
    return s if len(s) <= n else s[: n - 1] + "…"


def render_turn(i: int, t: Turn, cwd: str | None, reply_max: int) -> str:
    lines = [f"## Turn {i} ({t.prompt_source})"]
    if t.prompt:
        lines.append("PROMPT: " + _clip(t.prompt, config.PROMPT_MAX_CHARS))
    if t.tools:
        lines.append("TOOLS: " + ", ".join(f"{k}x{v}" for k, v in sorted(t.tools.items())))
    if t.files:
        lines.append("FILES: " + ", ".join(_rel(f, cwd) for f in t.files[: config.FILES_PER_TURN]))
    if t.error:
        lines.append("ERRORS: yes")
    if t.reply and reply_max > 0:
        lines.append("REPLY: " + _clip(t.reply, reply_max))
    return "\n".join(lines)


def build(agent: str, launcher: str, kind: str, parsed: Parsed, label: str = "",
          max_chars: int = config.DIGEST_MAX_CHARS) -> tuple[str, list[str]]:
    """Return (redacted digest text, redaction types)."""
    cwd = parsed.cwd
    header = [f"AGENT: {agent}", f"LAUNCHER: {launcher}", f"SESSION_KIND_HINT: {kind}",
              f"PROJECT_FOLDER: {os.path.basename(cwd.rstrip('/')) if cwd else 'unknown'}"]
    if parsed.first_ts and parsed.last_ts:
        header.append(f"TIME: {config.iso(parsed.first_ts)} .. {config.iso(parsed.last_ts)}")
    if label:
        header.append(label)
    head = "\n".join(header)
    turns = [t for t in parsed.turns if t.prompt or t.reply or t.tools]

    def render(reply_max: int) -> list[str]:
        return [render_turn(i + 1, t, cwd, reply_max) for i, t in enumerate(turns)]

    blocks = render(config.REPLY_MAX_CHARS)
    budget = max_chars - len(head) - 2
    head_share = max(400, int(max_chars * config.DIGEST_HEAD_CHARS / config.DIGEST_MAX_CHARS))
    if sum(len(b) + 2 for b in blocks) > budget:
        blocks = render(400)      # shrink replies first so prompts survive
    if sum(len(b) + 2 for b in blocks) > budget:
        head_budget, tail_budget = head_share, budget - head_share - 60
        first, used = [], 0
        for b in blocks:
            if used + len(b) + 2 > head_budget:
                break
            first.append(b)
            used += len(b) + 2
        last, used = [], 0
        for b in reversed(blocks[len(first):]):
            if used + len(b) + 2 > tail_budget:
                break
            last.insert(0, b)
            used += len(b) + 2
        omitted = len(blocks) - len(first) - len(last)
        if not first and not last and blocks:
            first = [_clip(blocks[0], head_budget)]
            last = [_clip(blocks[-1], tail_budget)] if len(blocks) > 1 else []
            omitted = max(0, len(blocks) - 1 - len(last))
        blocks = first + ([f"[... {omitted} turns omitted ...]"] if omitted else []) + last
    text = head + "\n\n" + "\n\n".join(blocks)
    text = text[:max_chars]
    return redact.redact(text)


_NORM = [
    (re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.I), "<uuid>"),
    (re.compile(r"\b\d{4}-\d{2}-\d{2}(?:[T ][0-9:.]+Z?)?\b"), "<date>"),
    (re.compile(r"\b[0-9a-f]{7,}\b", re.I), "<hex>"),
    (re.compile(r"\d+"), "<n>"),
    (re.compile(r"\s+"), " "),
]


def prompt_template(text: str | None) -> str:
    s = (text or "").lower()
    for rx, rep in _NORM:
        s = rx.sub(rep, s)
    return s.strip()[:120]


def job_key(agent: str, repo_key: str | None, first_prompt: str | None) -> str:
    """Same agent + same repository + same first-prompt shape = one automated job (Daniel 2026-12-02:
    grouped by repository, not by folder). Observed on this machine, automated runs use a new worktree or
    temp folder per run (305 sessions in 89 folders in one day); worktrees of one repository share a
    repo_key, and sessions outside any repository group by prompt shape alone."""
    raw = f"{agent}\n{repo_key or ''}\n{prompt_template(first_prompt)}"
    return hashlib.sha256(raw.encode()).hexdigest()[:24]


def session_ref(agent: str, session_id: str) -> str:
    """Content-free reference used in evidence.source.ref: "<agent>:<first 12 hex of sha256(session id)>"
    (member-agent §7-1). No local path."""
    return f"{agent}:{hashlib.sha256(session_id.encode()).hexdigest()[:12]}"
