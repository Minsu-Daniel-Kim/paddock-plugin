"""Usage switches (member-agent §8, P-1b "사용 방식 스위치", Daniel 2026-12-02; launch defaults §13.2).

The switches live in ~/.nitro/paddock/config.json (paddock_member.config), the one source of truth. Collector
bookkeeping (first review done, entry points last seen, nudge times) lives in the collector's state.json.

Entry points that change the switches (all go through set_switch / sync_entry_point):
- `paddock settings set <name> on|off` (also what the settings skill runs when the member says it in their own words).
  Turning ask_before_send off needs the member at a terminal (collector/commands.py; member-agent §13.2).
- Claude Code plugin userConfig booleans (shown in /config, a screen people use). Claude Code exports them to plugin
  hooks as CLAUDE_PLUGIN_OPTION_AUTO_COLLECT / _ASK_BEFORE_SEND (observed by P-1b, claude 2.1.334); the plugin's
  SessionStart hook calls sync_entry_point("claude_userconfig", ...).
- Gemini CLI extension settings (envVar PADDOCK_AUTO_COLLECT / PADDOCK_ASK_BEFORE_SEND). This entry point can turn
  ask_before_send on but never off (it is not a screen listed in member-agent §13.2).
- Editing config.json directly.
An entry point's value is applied only when it CHANGED since that entry point was last seen, so a value left in
/config does not overwrite a newer change made with the command.
"""
from __future__ import annotations

import json
import os
import time

from .. import config as member_config
from . import config

NAMES = member_config.SWITCHES
DEFAULTS = {"auto_collect": True, "ask_before_send": True, "first_review_done": False}
# Entry points that may turn ask_before_send off (member-agent §13.2: the terminal command and Claude Code /config).
OFF_ALLOWED = ("command", "claude_userconfig")
ASK_COOLDOWN_SECONDS = 6 * 3600       # how often "anything worth sharing?" may be raised
NUDGE_COOLDOWN_SECONDS = 2 * 3600     # how often "N candidates are waiting" may be raised


def load_state() -> dict:
    raw = member_config.read_json(config.state_path())
    return raw if isinstance(raw, dict) else {}


def save_state(state: dict) -> None:
    member_config.write_json_atomic(config.state_path(), state)


def load() -> dict:
    """Switches (from config.json) merged with the collector's bookkeeping."""
    state = load_state()
    s = {"first_review_done": state.get("first_review_done") is True}
    s.update({k: v for k, v in state.items() if k not in NAMES and k != "first_review_done"})
    s.update(member_config.load())
    return s


def parse_bool(v) -> bool | None:
    if isinstance(v, bool):
        return v
    if v is None:
        return None
    t = str(v).strip().lower()
    if t in ("1", "true", "on", "yes", "y"):
        return True
    if t in ("0", "false", "off", "no", "n"):
        return False
    return None


def set_switch(name: str, value: bool, by: str) -> dict:
    if name in NAMES:
        member_config.save({name: bool(value)})
        state = load_state()
        state.update(updated_at=time.time(), updated_by=by)
        save_state(state)
    elif name == "first_review_done":
        state = load_state()
        state["first_review_done"] = bool(value)
        save_state(state)
    else:
        raise ValueError(f"unknown switch {name}")
    return load()


def sync_entry_point(entry: str, values: dict) -> list[str]:
    """Apply values from an entry point (e.g. Claude userConfig) that changed since it was last seen.
    Returns the switch names that were changed."""
    state = load_state()
    current = member_config.load()
    seen = state.setdefault("entry_points", {}).setdefault(entry, {})
    changed: dict = {}
    for name in NAMES:
        v = parse_bool(values.get(name))
        if v is None:
            continue
        first = seen.get(name) is None
        differs = seen.get(name) != v
        seen[name] = v
        if (first and (v == DEFAULTS[name] or current[name] != DEFAULTS[name])) or (not first and not differs):
            continue                    # first sight of the default, or nothing new from this entry point
        if name == "ask_before_send" and v is False and entry not in OFF_ALLOWED:
            continue
        if current[name] != v:
            changed[name] = v
    if changed:
        member_config.save(changed)
        state.update(updated_at=time.time(), updated_by=entry)
    save_state(state)
    return sorted(changed)


def mode(s: dict | None = None) -> str:
    s = s or load()
    a, k = bool(s.get("auto_collect")), bool(s.get("ask_before_send"))
    return {(False, False): "manual_only", (False, True): "ask_only",
            (True, True): "auto_and_ask", (True, False): "auto_only"}[(a, k)]


def hold_new_drafts(s: dict | None = None) -> bool:
    """Collector drafts wait for the member when ask_before_send is on, and always until the first results were
    reviewed once (member-agent §7-6)."""
    s = s or load()
    return bool(s.get("ask_before_send")) or not bool(s.get("first_review_done"))


def session_start_message(pending: int, quarantined: int = 0, now: float | None = None,
                          commit: bool = True) -> str | None:
    """Text the session-start hook gives the agent, or None. The collector state decides; not the model."""
    now = now if now is not None else time.time()
    s = load()
    state = load_state()
    m = mode(s)
    msg = None
    waiting = pending + quarantined
    if waiting > 0:
        if now - float(state.get("last_nudge_at") or 0) >= NUDGE_COOLDOWN_SECONDS:
            msg = (f"Paddock: {waiting} contribution draft(s) from recent agent sessions are waiting for the "
                   "member's OK" + (f" ({quarantined} need a new approval)" if quarantined else "") + ". Nothing "
                   "is uploaded until the member approves a draft by name. At a natural pause (not in the middle "
                   "of the member's task), tell the member in one line and offer to show them. If they agree, run "
                   "`paddock outbox list` and show the drafts exactly as printed. Only for a draft the member "
                   "explicitly says yes to, run `paddock outbox approve <id>@<hash8>` with the id and hash shown "
                   "in the list; for a no, run `paddock outbox drop <id>`. Never approve on your own.")
            state["last_nudge_at"] = now
    elif m == "ask_only":
        if now - float(state.get("last_ask_at") or 0) >= ASK_COOLDOWN_SECONDS:
            msg = ("Paddock: once, near the end of substantial work in this session (not for quick questions), "
                   "ask the member in one line whether anything from it is worth sharing with their Paddock "
                   "community. If yes, use the paddock skill (references/contribute.md). If no, drop it.")
            state["last_ask_at"] = now
    if msg and commit:
        save_state(state)
    return msg


def dumps(s: dict) -> str:
    return json.dumps({k: s.get(k) for k in (*NAMES, "first_review_done")} | {"mode": mode(s)}, indent=2)


def state_file_exists() -> bool:
    return os.path.exists(config.state_path())
