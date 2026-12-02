"""Hook entry: `paddock hook <agent> <event>` (member-agent §9; ported from P-1b).

Always exits 0, well under one second, no network, no model call:
1. does nothing at all under PADDOCK_COLLECTOR=1 (our own extraction runs) or before the member accepted this
   build's notice (member-agent §13.3);
2. on SessionStart: syncs the usage switches from this agent's settings entry point and, when the state calls for
   it, prints the one-line note for the agent (drafts waiting for approval / "anything worth sharing?");
3. when auto_collect is on: drops a marker file (agent, event, time, session id, transcript path, working folders,
   launcher hint, config dir; no prompt, reply or tool output) and starts a detached collector run unless one holds
   the lock or one was started in the last 60 seconds. When auto_collect is off it does nothing else.
"""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
import subprocess
import sys
import time

from . import config

END_EVENTS = {("claude_code", "SessionEnd"), ("gemini_cli", "SessionEnd"), ("codex", "SessionEnd")}
COMPACT_EVENTS = {"PreCompact", "PreCompress"}
SPAWN_GAP_SECONDS = 60
MAX_STDIN = 4 * 1024 * 1024


def _hint() -> str | None:
    """Launcher hint from environment variable NAMES only (values are never stored)."""
    if any(k.startswith("ORCA_") for k in os.environ):
        return "orca"
    tp = os.environ.get("TERM_PROGRAM", "")
    if tp in ("vscode", "cursor"):
        return "ide"
    return None


def _config_dir(agent: str) -> str | None:
    return {"claude_code": os.environ.get("CLAUDE_CONFIG_DIR"), "codex": os.environ.get("CODEX_HOME"),
            "gemini_cli": os.environ.get("GEMINI_CLI_HOME")}.get(agent)


def _kind(agent: str, event: str, data: dict) -> str:
    if (agent, event) in END_EVENTS:
        return "end"
    if event in COMPACT_EVENTS:
        return "compact"
    if event == "SessionStart":
        return "start"
    if agent == "antigravity" and event == "Stop":
        return "idle" if data.get("fullyIdle") else "turn"
    return "turn"


def write_marker(agent: str, event: str, data: dict) -> str:
    config.ensure_data_home()
    sid = data.get("session_id") or data.get("conversationId") or os.environ.get("GEMINI_SESSION_ID") or ""
    wp = data.get("workspacePaths")
    cwds = [p for p in ([data.get("cwd")] + (list(wp) if isinstance(wp, list) else []))
            if isinstance(p, str) and p][:20]
    m = {
        "agent": agent, "event": event, "ts": time.time(), "session_id": str(sid)[:200],
        "kind": _kind(agent, event, data),
        "transcript_path": data.get("transcript_path") or data.get("transcriptPath"),
        "cwd": cwds[0] if cwds else None, "cwds": cwds, "launcher_hint": _hint(), "config_dir": _config_dir(agent),
    }
    name = f"{time.time_ns()}-{agent}-{hashlib.sha1(str(sid).encode()).hexdigest()[:10]}-{event}.json"
    path = os.path.join(config.marks_dir(), name)
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(m, f)
    os.replace(tmp, path)
    return path


def _locked() -> bool:
    try:
        fd = os.open(config.lock_path(), os.O_RDWR | os.O_CREAT, 0o600)
    except OSError:
        return False
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        fcntl.flock(fd, fcntl.LOCK_UN)
        return False
    except BlockingIOError:
        return True
    finally:
        os.close(fd)


def maybe_spawn(trigger: str) -> bool:
    stamp = os.path.join(config.data_home(), "last_spawn")
    try:
        if time.time() - os.path.getmtime(stamp) < SPAWN_GAP_SECONDS:
            return False
    except OSError:
        pass
    if _locked():
        return False
    with open(stamp, "w") as f:
        f.write(str(time.time()))
    subprocess.Popen([sys.executable, "-I", "-m", "paddock_member", "run", "--trigger", trigger],
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True, close_fds=True, cwd=config.data_home(),
                     env={k: v for k, v in os.environ.items() if k in ("PATH", "HOME", "USER", "LANG", "TMPDIR")})
    return True


def _session_start_output(agent: str, msg: str) -> str:
    if agent == "antigravity":
        return json.dumps({"injectSteps": [{"systemMessage": {"systemMessage": msg}}]})
    return json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": msg}})


def session_start(agent: str) -> str | None:
    from ..outbox import store
    from . import switches
    if agent == "claude_code":
        switches.sync_entry_point("claude_userconfig", {
            "auto_collect": os.environ.get("CLAUDE_PLUGIN_OPTION_AUTO_COLLECT"),
            "ask_before_send": os.environ.get("CLAUDE_PLUGIN_OPTION_ASK_BEFORE_SEND")})
    elif agent == "gemini_cli":
        switches.sync_entry_point("gemini_extension", {
            "auto_collect": os.environ.get("PADDOCK_AUTO_COLLECT"),
            "ask_before_send": os.environ.get("PADDOCK_ASK_BEFORE_SEND")})
    drafts = store.all_drafts()
    pending = sum(1 for d in drafts if d.get("state") == "pending")
    quarantined = sum(1 for d in drafts if d.get("state") == "quarantined")
    msg = switches.session_start_message(pending, quarantined)
    return _session_start_output(agent, msg) if msg else None


def _read_stdin(budget: float) -> str:
    """Read the hook input without ever waiting more than `budget` seconds in total."""
    import select
    fd = sys.stdin.fileno()
    chunks, size, deadline = [], 0, time.time() + budget
    while size < MAX_STDIN:
        left = deadline - time.time()
        if left <= 0 or not select.select([fd], [], [], left)[0]:
            break
        b = os.read(fd, 65536)
        if not b:
            break
        chunks.append(b)
        size += len(b)
    return b"".join(chunks).decode("utf-8", errors="replace")


def main(agent: str, event: str) -> int:
    out = None
    try:
        if os.environ.get(config.EXTRACTOR_ENV) == "1" or agent not in config.AGENTS:
            return 0
        from .. import config as member_config
        if not member_config.consent_ok():
            return 0
        data: dict = {}
        if not sys.stdin.isatty():
            raw = _read_stdin(0.5)
            try:
                parsed = json.loads(raw) if raw.strip() else {}
                data = parsed if isinstance(parsed, dict) else {}
            except ValueError:
                data = {}
        if event == "SessionStart":
            out = session_start(agent)
        if member_config.load()["auto_collect"]:
            write_marker(agent, event, data)
            maybe_spawn(f"hook:{agent}:{event}")
    except BaseException:  # noqa: BLE001  a hook must never fail the agent
        pass
    try:
        if out:
            sys.stdout.write(out)
            sys.stdout.flush()
    except BaseException:  # noqa: BLE001
        pass
    return 0
