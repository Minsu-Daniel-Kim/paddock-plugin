"""Collector commands: preview, doctor, settings, and two that only the agent hooks run (`hook`, and `run` for the
background collector run the hooks start); those two are left out of `paddock --help`."""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from collections import Counter, defaultdict

from .. import __version__
from .. import config as member_config

OFF_WORD = "끄기"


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
    r.add_argument("--trigger", help=argparse.SUPPRESS)    # accepted and ignored: hooks of v0.1.2 and earlier pass it
    r.set_defaults(func=cmd_run)

    pv = sub.add_parser("preview", help="what would be sent, and which secret types were masked")
    pv.add_argument("--limit", type=int, default=20)
    pv.set_defaults(func=cmd_preview)

    d = sub.add_parser("doctor", help="login, switches, outbox, collection coverage (no token values)")
    d.set_defaults(func=cmd_doctor)

    s = sub.add_parser("settings", help="usage switches: show | set auto_collect|ask_before_send on|off | "
                                        "set inbox_preview full|count|off")
    ss = s.add_subparsers(dest="settings_cmd")
    ss.add_parser("show")
    st = ss.add_parser("set")
    st.add_argument("name", choices=[*member_config.SWITCHES, "inbox_preview"])
    st.add_argument("value")
    # Accepted and ignored: skills of v0.1.2 and earlier pass `--by natural_language`.
    st.add_argument("--by", help=argparse.SUPPRESS)
    s.set_defaults(func=cmd_settings)


def cmd_hook(args) -> int:
    from . import hook
    return hook.main(args.agent, args.event)


def cmd_run(args) -> int:
    from . import pipeline
    stats = pipeline.run(force_batch=args.force_batch)
    _p(json.dumps(stats, indent=2, sort_keys=True, ensure_ascii=False))
    return 0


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
            _p(f"값은 {' | '.join(member_config.INBOX_PREVIEW)} 중 하나입니다.")
            return 2
        _p(f"inbox_preview = {member_config.save_inbox_preview(value)}")
        return 0
    v = switches.parse_bool(args.value)
    if v is None:
        _p("값은 on 또는 off입니다.")
        return 2
    if args.name == "ask_before_send" and v is False and switches.load()["ask_before_send"]:
        ok = tty_confirm("'올리기 전에 묻기'를 끄면 collector 초안이 묻지 않고 올라갑니다(처음 결과는 한 번 확인). "
                         f"끄려면 '{OFF_WORD}'를 입력하세요: ", OFF_WORD)
        if not ok:
            _p("바꾸지 않았어요. '올리기 전에 묻기'는 터미널에서 직접 `paddock settings set ask_before_send off`로만 "
               "끌 수 있어요(또는 Claude Code /config).")
            return 2
    s = switches.set_switch(args.name, v, "command")
    _p(f"{args.name} = {'on' if v else 'off'} (mode {switches.mode(s)})")
    return 0


# --------------------------------------------------------------------------- preview

def cmd_preview(args) -> int:
    from ..outbox import store
    from . import config
    from .ledger import Ledger
    red: Counter = Counter()
    if os.path.exists(config.ledger_path()):
        led = Ledger()
        try:
            for r in led.q("SELECT redactions FROM chunks"):
                red.update(json.loads(r["redactions"] or "[]"))
        finally:
            led.close()
    drafts = [d for d in store.all_drafts() if d.get("state") in ("pending", "approved", "sending", "quarantined")]
    _p(f"보낼 수 있는 초안 {len(drafts)}개. 승인한 것만 올라갑니다(`paddock outbox list`, `paddock outbox approve`).")
    _p("모델에 보내기 전에 가린 비밀 값 종류(개수만): "
       + (", ".join(f"{k}={v}" for k, v in sorted(red.items())) or "없음"))
    for d in drafts[-args.limit:]:
        _p(f"\n{d['draft_id']}  [{d['state']}]  (승인할 <id>@<hash8>과 공유 대상은 `paddock outbox list`)")
        _p(json.dumps(d["contribute_context"], indent=2, ensure_ascii=False))
    return 0


# --------------------------------------------------------------------------- doctor

def cmd_doctor(args) -> int:
    from .. import api as api_mod
    from ..local import policy
    from ..outbox import send, store
    from . import config, pipeline, switches
    from .ledger import Ledger
    _p(f"paddock-member {__version__} (build {api_mod.BUILD})")
    try:
        origin = api_mod.api_origin()
        _p(f"서버: {origin}")
    except api_mod.ApiError as e:
        _p(f"서버 주소 오류: {e.kind}")
        origin = None
    v = member_config.accepted_notice_version()
    _p(f"안내 동의: {'v%d 동의함' % v if v == member_config.NOTICE_VERSION else '필요 (paddock login)'}")
    if origin:
        try:
            me = api_mod.Api().me()
            mid = str(me.get("member_id") or "")
            _p(f"로그인: 확인됨 (멤버 {mid[:8]})")
        except api_mod.ApiError as e:
            label = {"no_token": "로그인 필요 (paddock login)", "unauthenticated": "로그인 필요: 서버가 token을 거절함 "
                     "(paddock login, 또는 운영자에게 새 token 요청)"}.get(e.kind, f"서버에 닿지 않음 ({e.kind})")
            _p(f"로그인: {label}")
    last = send.load_auth_state()
    if last.get("state") in ("unauthenticated", "login_required"):
        _p(f"마지막 보내기: 멈춤 ({last['state']}, {config.iso(float(last.get('at') or 0))})")
    sw = switches.load()
    _p(f"스위치: auto_collect={'on' if sw['auto_collect'] else 'off'} "
       f"ask_before_send={'on' if sw['ask_before_send'] else 'off'} (mode {switches.mode(sw)}, "
       f"first_review_done={sw.get('first_review_done')})")
    drafts = store.all_drafts()
    states = Counter(d.get("state") for d in drafts)
    _p("대기열: " + (", ".join(f"{k}={v}" for k, v in sorted(states.items())) or "비어 있음"))
    for d in drafts:
        if d.get("state") == "quarantined":
            note = ("이미 올라갔을 수 있음, `paddock me`로 확인" if d.get("reason") == "maybe_sent"
                    else "다시 승인 필요")
            _p(f"  {d['draft_id']}  {note} ({d.get('reason')})")
    _p(f"꺼진 폴더: {len(policy.user_off_roots())}개 (~/.nitro/policies/projects.json)")
    from ..inbox import store as inbox_store
    summary, opened = inbox_store.load_summary(), inbox_store.load()
    if summary is None:
        _p("인박스: 아직 확인한 적 없음 (`paddock inbox`)")
    else:
        _p(f"인박스: 새 항목 {summary['new']}개 (마지막 확인 "
           f"{config.iso(summary['checked_at']) if summary['checked_at'] else '-'}, 마지막으로 연 시각 "
           f"{config.iso(opened['fetched_at']) if opened and opened['fetched_at'] else '-'})")
    _p(f"인박스 미리보기(inbox_preview): {member_config.inbox_preview()} "
       "(full: 개수와 새 항목 미리보기, count: 개수만, off: hook이 인박스를 확인하지 않음)")
    live = inbox_store.load_live()
    hook = live["last_hook"]
    _p("인박스 hook: " + (f"마지막 실행 {hook['agent']} {hook['event']} {config.iso(hook['at']) if hook['at'] else '-'}"
                         if hook else "아직 실행된 적 없음") +
       f", 마지막 서버 확인 {config.iso(live['last_try_at']) if live['last_try_at'] else '-'}"
       f" ({live['last_result'] or '-'}), 마지막 성공 {config.iso(live['last_ok_at']) if live['last_ok_at'] else '-'}")
    try:
        from ..install import setup_hooks
        for kind, path, events in setup_hooks.installed_events():
            _p(f"  {kind} hook ({path}): {', '.join(events) if events else '설치 안 됨 (paddock setup)'}")
    except Exception as e:  # noqa: BLE001  doctor reports, never fails
        _p(f"  hook 파일 확인 실패: {type(e).__name__}")
    if not os.path.exists(config.ledger_path()):
        _p("collector: 아직 돈 적 없음")
        return 0
    led = Ledger()
    try:
        _p(f"collector 실행 중: {pipeline.is_locked()}")
        base = led.get_meta("baseline")
        _p(f"기준 시각(이전 세션은 읽지 않음): {config.iso(base) if base else '-'}")
        _p("세션 처리 현황, agent별:")
        table: dict = defaultdict(Counter)
        for r in led.q("SELECT agent, status FROM sessions WHERE status!='baseline'"):
            table[r["agent"]][r["status"]] += 1
        for a, c in sorted(table.items()):
            _p(f"  {a:12s} " + " ".join(f"{k}={n}" for k, n in sorted(c.items())))
        _p("adapter 점검(하루 한 번):")
        for r in led.q("SELECT * FROM health ORDER BY agent"):
            _p(f"  {r['agent']:12s} {'OK' if r['ok'] else 'STOPPED'} ({r['day']}) {r['detail']}")
        _p("추출 실행기:")
        for r in led.q("SELECT * FROM runners ORDER BY runner"):
            bo = (f"backoff until {config.iso(r['backoff_until'])}" if (r["backoff_until"] or 0) > time.time()
                  else "ready")
            _p(f"  {r['runner']:7s} {bo}; calls today {r['calls_today']}, failures in a row {r['failures']}, "
               f"last error {r['last_error']}")
    finally:
        led.close()
    return 0
