"""Hook entry: `paddock hook <agent> <event>`.

Always exits 0, no model call, and at most one short request to the Paddock server (the inbox summary, about 1.5
seconds at most, `inbox/live.py`; nothing from this Mac is sent):
1. does nothing at all under PADDOCK_COLLECTOR=1 (our own extraction runs) or before the member accepted this
   build's notice; a member who accepted only an earlier notice (v1, before logins) gets, at most once a day, on
   SessionStart or a prompt event, the note "로그인을 연결해 주세요: paddock login" for their agent (`LOGIN_NOTE`; no
   network, no collection, `~/.nitro/paddock/login_note.json` keeps when);
2. on SessionStart: syncs the usage switches from this agent's settings entry point and, when the state calls for
   it, prints the note for the agent (drafts waiting for approval / "anything worth sharing?"), plus what is new in
   the Paddock inbox (asked live, quoted previews of new items, the local copy when the server cannot be reached);
3. on a prompt event (Claude Code and Codex `UserPromptSubmit`, Gemini CLI `BeforeAgent`, Antigravity
   `PreInvocation`): only the inbox part, with the server asked at most every 10 minutes; no marker, no collector run;
4. otherwise, when auto_collect is on: drops a marker file (agent, event, time, session id, transcript path, working
   folders, config dir; no prompt, reply or tool output) and starts a detached collector run unless one
   holds the lock or one was started in the last 60 seconds. When auto_collect is off it does nothing else.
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
LOGIN_NOTE_GAP_SECONDS = 24 * 3600
LOGIN_NOTE = ("Paddock: 로그인을 연결해 주세요: paddock login\n"
              "(Paddock의 데이터 안내가 v2로 바뀌었어요. 멤버가 새 안내에 동의하고 로그인할 때까지 이 Mac의 세션 수집을 "
              "멈췄어요. 멤버에게 한 번 알려 주고, 멤버가 원하면 로그인을 도와주세요. The Paddock data notice changed: "
              "session collection is paused until the member accepts it and logs in.)")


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
        "cwd": cwds[0] if cwds else None, "cwds": cwds, "config_dir": _config_dir(agent),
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


def maybe_spawn() -> bool:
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
    subprocess.Popen([sys.executable, "-I", "-m", "paddock_member", "run"],
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True, close_fds=True, cwd=config.data_home(),
                     env={k: v for k, v in os.environ.items() if k in ("PATH", "HOME", "USER", "LANG", "TMPDIR")})
    return True


def _output(agent: str, event: str, msg: str) -> str:
    """The context-adding output of each agent: Antigravity `injectSteps` systemMessage (SessionStart and
    PreInvocation, antigravity.google/docs/hooks), otherwise `hookSpecificOutput.additionalContext` (Claude Code
    SessionStart / UserPromptSubmit, Codex the same, Gemini CLI SessionStart / BeforeAgent; their hooks references)."""
    if agent == "antigravity":
        # Antigravity offers no context-only field: `systemMessage` ("an out-of-band system instruction") is the
        # documented way; `userMessage` would speak as the member. The metadata labels where it came from.
        return json.dumps({"injectSteps": [{"systemMessage": {"systemMessage": msg,
                                                              "metadata": {"source": "paddock"}}}]})
    return json.dumps({"hookSpecificOutput": {"hookEventName": event, "additionalContext": msg}})


def _session_key(agent: str, data: dict) -> str:
    sid = data.get("session_id") or data.get("conversationId") or os.environ.get("GEMINI_SESSION_ID") or ""
    return f"{agent}:{str(sid)[:150]}"


def _source(data: dict) -> str | None:
    src = data.get("source")
    return src if isinstance(src, str) else None


def _inbox(agent: str, event: str, data: dict) -> str | None:
    try:
        from ..inbox import live
        return live.context(agent, event, _session_key(agent, data), _source(data))
    except Exception:  # noqa: BLE001  the inbox never breaks a hook
        return None


def prompt_event(agent: str, event: str, data: dict) -> str | None:
    msg = _inbox(agent, event, data)
    return _output(agent, event, msg) if msg else None


def session_start(agent: str, data: dict | None = None) -> str | None:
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
    msg = "\n\n".join(m for m in (msg, _inbox(agent, "SessionStart", data or {})) if m) or None
    return _output(agent, "SessionStart", msg) if msg else None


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


def login_note(agent: str, event: str) -> str | None:
    """The once-a-day note for a member who accepted only an earlier notice (v1): connect a login. None otherwise."""
    from .. import config as member_config
    from ..inbox import live
    if event != "SessionStart" and event not in live.PROMPT_EVENTS:
        return None
    accepted = member_config.accepted_notice_version()
    if accepted is None or accepted >= member_config.NOTICE_VERSION:
        return None
    stamp = os.path.join(member_config.paddock_dir(), "login_note.json")
    last = member_config.read_json(stamp)
    if isinstance(last, dict) and isinstance(last.get("noted_at"), (int, float)) \
            and 0 <= time.time() - last["noted_at"] < LOGIN_NOTE_GAP_SECONDS:
        return None
    member_config.write_json_atomic(stamp, {"noted_at": time.time()})   # no note when it cannot be kept to once a day
    return _output(agent, event, LOGIN_NOTE)


def main(agent: str, event: str) -> int:
    out = None
    try:
        if os.environ.get(config.EXTRACTOR_ENV) == "1" or agent not in config.AGENTS:
            return 0
        from .. import config as member_config
        if not member_config.consent_ok():
            out = login_note(agent, event)
            return 0
        data: dict = {}
        if not sys.stdin.isatty():
            raw = _read_stdin(0.5)
            try:
                parsed = json.loads(raw) if raw.strip() else {}
                data = parsed if isinstance(parsed, dict) else {}
            except ValueError:
                data = {}
        from ..inbox import live
        if event in live.PROMPT_EVENTS:
            out = prompt_event(agent, event, data)
            return 0
        if event == "SessionStart":
            out = session_start(agent, data)
        if member_config.load()["auto_collect"]:
            write_marker(agent, event, data)
            maybe_spawn()
    except BaseException:  # noqa: BLE001  a hook must never fail the agent
        pass
    finally:
        try:
            if out:
                sys.stdout.write(out)
                sys.stdout.flush()
        except BaseException:  # noqa: BLE001
            pass
    return 0
