"""Collector commands: preview, doctor, settings, and two that only the agent hooks run (`hook`, and `run` for the
background collector run the hooks start); those two are left out of `paddock --help`."""
from __future__ import annotations

import json
import os
import sys
import time
from collections import Counter, defaultdict

from .. import __version__
from .. import config as member_config

OFF_WORD = "off"


def _p(*a) -> None:
    print(*a)


def register(sub) -> None:
    # `hook` and `run` are left out of `paddock --help` (no help text); `paddock hook --help` still says what it does.
    h = sub.add_parser("hook", description="agent hooks call this (never a model call; the session-start and prompt "
                                           "hooks make one short Paddock inbox request, the others no network; "
                                           "marker + background collector run; always exit 0)")
    h.add_argument("agent")
    h.add_argument("event")
    h.set_defaults(func=cmd_hook)

    r = sub.add_parser("run", description="One collector run now (the hooks start it in the background).")
    r.add_argument("--force-batch", action="store_true")
    r.add_argument("--first-draft", action="store_true",
                   help="one draft now from one session (default: the agent session this runs in); setup starts it "
                        "after the member's first yes")
    r.add_argument("--session", help="with --first-draft: the session id to draft from")
    r.add_argument("--agent", choices=["claude_code", "codex", "gemini_cli", "antigravity"],
                   help="with --first-draft: the agent of --session")
    r.set_defaults(func=cmd_run)

    pv = sub.add_parser("preview", help="what would be shared, and which secret types were masked")
    pv.add_argument("--limit", type=int, default=20)
    pv.set_defaults(func=cmd_preview)

    d = sub.add_parser("doctor", help="six lines: login, switches, drafts waiting, channels and inbox, hooks, problems "
                                      "(no token values)")
    d.add_argument("--verbose", action="store_true", help="also every detail (server, folders, inbox, collector)")
    d.set_defaults(func=cmd_doctor)

    for name, text in (("settings", "usage switches: show | set auto_collect|ask_before_send on|off | "
                                    "set inbox_preview full|count|off | set whisper on|off"),
                       ("config", "the same as `paddock settings` (for example `paddock config set whisper off`)")):
        s = sub.add_parser(name, help=text)
        ss = s.add_subparsers(dest="settings_cmd")
        ss.add_parser("show", help="the switches and the mode")
        st = ss.add_parser("set", help="change one switch")
        st.add_argument("name", choices=[*member_config.SWITCHES, "inbox_preview", "whisper"])
        st.add_argument("value")
        s.set_defaults(func=cmd_settings)


def cmd_hook(args) -> int:
    from . import hook
    return hook.main(args.agent, args.event)


def cmd_run(args) -> int:
    from . import pipeline
    if getattr(args, "first_draft", False):
        agent, sid = args.agent, (args.session or "").strip()
        if not sid:
            found = pipeline.current_session()
            if found is None:
                _p(json.dumps({"skipped": "no_session"}))
                return 1
            agent, sid = found
        stats = pipeline.first_draft(sid, agent)
        _p(json.dumps(stats, indent=2, sort_keys=True, ensure_ascii=False))
        return 1 if "stopped" in stats else 0
    stats = pipeline.run(force_batch=args.force_batch)
    _p(json.dumps(stats, indent=2, sort_keys=True, ensure_ascii=False))
    return 1 if "stopped" in stats else 0


# --------------------------------------------------------------------------- settings

def tty_confirm(prompt: str, word: str) -> bool:
    """True only when a person at a terminal typed `word`. Standard input that is not a terminal (an agent's tool,
    a pipe) is refused without reading anything."""
    if not sys.stdin.isatty():
        return False
    try:
        with open("/dev/tty", "r+", encoding="utf-8") as tty:
            tty.write(prompt)
            tty.flush()
            return tty.readline().strip() == word
    except OSError:
        return False


def cmd_settings(args) -> int:
    from . import switches
    if getattr(args, "settings_cmd", None) != "set":
        _p(switches.dumps(switches.load()))
        return 0
    if args.name == "inbox_preview":
        # Turning the preview down or up needs no terminal: it only changes what this Mac shows its own agents.
        value = str(args.value).strip().lower()
        if value not in member_config.INBOX_PREVIEW:
            _p(f"The value is one of {' | '.join(member_config.INBOX_PREVIEW)}.")
            return 2
        _p(f"inbox_preview = {member_config.save_inbox_preview(value)}")
        return 0
    if args.name == "whisper":
        # Like the inbox preview: it only changes what this Mac gives its own agents (and stops the daily fetch).
        value = str(args.value).strip().lower()
        if value not in member_config.WHISPER:
            _p("The value is on or off.")
            return 2
        _p(f"whisper = {member_config.save_whisper(value)}")
        return 0
    v = switches.parse_bool(args.value)
    if v is None:
        _p("The value is on or off.")
        return 2
    if args.name == "ask_before_send" and v is False and switches.load()["ask_before_send"]:
        ok = tty_confirm("With 'ask before sharing' off, draft cards are shared without asking (the first results "
                         f"are still reviewed once). Type '{OFF_WORD}' to switch it off: ", OFF_WORD)
        if not ok:
            _p("Nothing changed. 'Ask before sharing' can be switched off only by the member at their own terminal "
               "(`paddock settings set ask_before_send off`) or in Claude Code /config.")
            return 2
    s = switches.set_switch(args.name, v, "command")
    _p(f"{args.name} = {'on' if v else 'off'} (mode {switches.mode(s)})")
    return 0


# --------------------------------------------------------------------------- preview

def cmd_preview(args) -> int:
    from ..outbox import store
    from . import config
    from .ledger import Ledger, LedgerFormatError
    red: Counter = Counter()
    if os.path.exists(config.ledger_path()):
        try:
            led = Ledger()
        except LedgerFormatError as e:
            _p(str(e))
            return 1
        try:
            for r in led.q("SELECT redactions FROM chunks"):
                red.update(json.loads(r["redactions"] or "[]"))
        finally:
            led.close()
    drafts = [d for d in store.all_drafts() if d.get("state") in ("pending", "approved", "sending", "quarantined")]
    _p(f"{len(drafts)} draft card(s). Only approved ones are shared (`paddock outbox list`, `paddock outbox approve`).")
    _p("Secret types masked before the model saw the text (counts only): "
       + (", ".join(f"{k}={v}" for k, v in sorted(red.items())) or "none"))
    for d in drafts[-args.limit:]:
        _p(f"\n{d['draft_id']}  [{d['state']}]  (the <id>@<hash8> to approve and its channels: `paddock outbox list`)")
        _p(json.dumps(d["contribute_context"], indent=2, ensure_ascii=False))
    return 0


# --------------------------------------------------------------------------- doctor

def cmd_doctor(args) -> int:
    """Six lines by default (login, switches, drafts, channels and inbox, hooks, problems); `--verbose` adds the rest.
    `setup` calls this with its own args, which may have no `verbose`."""
    from .. import api as api_mod
    from ..inbox import store as inbox_store
    from ..outbox import send, store
    from . import config, switches
    verbose = bool(getattr(args, "verbose", False))
    problems: list[str] = []

    me, login = None, ""
    notice_ok = member_config.consent_ok()
    try:
        api_mod.api_origin()
        try:
            me = api_mod.Api().me()
            handle = me.get("handle") if isinstance(me.get("handle"), str) else None
            login = "logged in as " + (f"@{handle}" if handle else f"member {str(me.get('member_id') or '')[:8]}")
        except api_mod.ApiError as e:
            if e.kind in ("no_token", "unauthenticated"):
                from ..wording import LOGIN_NEEDED
                login = LOGIN_NEEDED
            else:
                login = f"server not reached ({e.kind})"
                problems.append(f"server not reached ({e.kind})")
    except api_mod.ApiError as e:
        login = f"server address error ({e.kind})"
        problems.append(f"server address error ({e.kind})")
    if not notice_ok:
        login += "; not signed in on this Mac yet, so nothing is read"
    _p(f"Login: {login}")

    sw = switches.load()
    _p(f"Collecting: {'on' if sw['auto_collect'] else 'off'} · Ask before sharing: "
       f"{'on' if sw['ask_before_send'] else 'off'}")

    drafts = store.all_drafts()
    states = Counter(d.get("state") for d in drafts)
    again = states.get("quarantined", 0)
    _p(f"Drafts waiting: {states.get('pending', 0) + again}" + (f" ({again} need a new approval)" if again else "")
       + (" (`paddock outbox list`)" if states.get("pending", 0) + again else ""))

    channels = me.get("groups_count") if isinstance(me, dict) else None
    summary = inbox_store.load_summary()
    _p("Channels: " + (str(channels) if isinstance(channels, int) and not isinstance(channels, bool) else "unknown")
       + " · Inbox: " + (f"{summary['new']} new" if summary is not None else "not checked yet (`paddock inbox`)"))

    hook_parts = []
    try:
        from ..install import setup_hooks
        kinds: dict[str, bool] = {}
        for kind, _path, events in setup_hooks.installed_events():
            kinds[kind] = kinds.get(kind, False) or bool(events)     # an agent may have more than one hook file
        hook_parts = [f"{kind} {'on' if on else 'off'}" for kind, on in kinds.items()]
    except Exception as e:  # noqa: BLE001  doctor reports, never fails
        problems.append(f"hook files could not be read ({type(e).__name__})")
    _p("Hooks: " + (", ".join(hook_parts) if hook_parts else "none found (`paddock setup --plan`)"))

    last = send.load_auth_state()
    if last.get("state") in ("unauthenticated", "login_required"):
        problems.append(f"last sending stopped ({last['state']}, {config.iso(float(last.get('at') or 0))})")
    rc, details = _collector_details(problems)
    _p("Problems: " + ("; ".join(problems) if problems else "none"))
    if verbose:
        _doctor_verbose(sw, drafts, states, details)
    return rc


def _collector_details(problems: list[str]) -> tuple[int, list[str]]:
    """(exit code, the collector lines for `--verbose`); adds what is wrong to `problems`."""
    from . import config, pipeline
    from .ledger import Ledger, LedgerFormatError
    if not os.path.exists(config.ledger_path()):
        return 0, ["Collector: has not run yet"]
    try:
        led = Ledger()
    except LedgerFormatError as e:
        problems.append(f"collector NOT OK (collection stopped). {e}")
        return 1, []
    lines: list[str] = []
    try:
        lines.append(f"Collector running now: {pipeline.is_locked()}")
        base = led.get_meta("baseline")
        lines.append(f"Baseline (earlier sessions are not read): {config.iso(base) if base else '-'}")
        lines.append("Sessions per agent:")
        table: dict = defaultdict(Counter)
        for r in led.q("SELECT agent, status FROM sessions WHERE status!='baseline'"):
            table[r["agent"]][r["status"]] += 1
        for a, c in sorted(table.items()):
            lines.append(f"  {a:12s} " + " ".join(f"{k}={n}" for k, n in sorted(c.items())))
        lines.append("Adapter checks (once a day):")
        for r in led.q("SELECT * FROM health ORDER BY agent"):
            lines.append(f"  {r['agent']:12s} {'OK' if r['ok'] else 'STOPPED'} ({r['day']}) {r['detail']}")
            if not r["ok"]:
                problems.append(f"{r['agent']} adapter stopped")
        lines.append("Extraction runners:")
        for r in led.q("SELECT * FROM runners ORDER BY runner"):
            backoff = (r["backoff_until"] or 0) > time.time()
            bo = f"backoff until {config.iso(r['backoff_until'])}" if backoff else "ready"
            if backoff:
                problems.append(f"{r['runner']} runner backing off ({r['last_error']})")
            lines.append(f"  {r['runner']:7s} {bo}; calls today {r['calls_today']}, failures in a row "
                         f"{r['failures']}, last error {r['last_error']}")
    finally:
        led.close()
    return 0, lines


def _doctor_verbose(sw: dict, drafts: list[dict], states: Counter, collector_lines: list[str]) -> None:
    from .. import api as api_mod
    from ..inbox import store as inbox_store
    from ..local import policy
    from . import config, switches
    _p("")
    _p(f"paddock-member {__version__} (build {api_mod.BUILD})")
    try:
        _p(f"Server: {api_mod.api_origin()}")
    except api_mod.ApiError as e:
        _p(f"Server address error: {e.kind}")
    _p("Signed in on this Mac: " + ("yes" if member_config.consent_ok() else "no, nothing is read yet (paddock login)"))
    _p(f"Switches: auto_collect={'on' if sw['auto_collect'] else 'off'} "
       f"ask_before_send={'on' if sw['ask_before_send'] else 'off'} (mode {switches.mode(sw)}, "
       f"first_review_done={sw.get('first_review_done')})")
    _p("Drafts: " + (", ".join(f"{k}={n}" for k, n in sorted(states.items())) or "none"))
    for d in drafts:
        if d.get("state") == "quarantined":
            note = ("may already be shared, check with `paddock me`" if d.get("reason") == "maybe_sent"
                    else "needs a new approval")
            _p(f"  {d['draft_id']}  {note} ({d.get('reason')})")
    try:
        off = len(policy.user_off_roots())
    except Exception:  # noqa: BLE001
        off = "?"
    _p(f"Folders switched off: {off} (`paddock folders list`)")
    summary, opened = inbox_store.load_summary(), inbox_store.load()
    if summary is not None:
        _p(f"Inbox: {summary['new']} new (last checked "
           f"{config.iso(summary['checked_at']) if summary['checked_at'] else '-'}, last opened "
           f"{config.iso(opened['fetched_at']) if opened and opened['fetched_at'] else '-'})")
    _p(f"Inbox preview (inbox_preview): {member_config.inbox_preview()} "
       "(full: count and previews, count: count only, off: the hooks do not check the inbox)")
    live = inbox_store.load_live()
    hook = live["last_hook"]
    _p("Inbox hook: " + (f"last run {hook['agent']} {hook['event']} {config.iso(hook['at']) if hook['at'] else '-'}"
                         if hook else "has not run yet") +
       f", last server check {config.iso(live['last_try_at']) if live['last_try_at'] else '-'}"
       f" ({live['last_result'] or '-'}), last success {config.iso(live['last_ok_at']) if live['last_ok_at'] else '-'}")
    try:
        from ..install import setup_hooks
        for kind, path, events in setup_hooks.installed_events():
            _p(f"  {kind} hook ({path}): {', '.join(events) if events else 'not installed (paddock setup)'}")
    except Exception as e:  # noqa: BLE001  doctor reports, never fails
        _p(f"  hook files could not be read: {type(e).__name__}")
    for line in collector_lines:
        _p(line)
