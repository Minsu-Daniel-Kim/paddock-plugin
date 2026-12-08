"""The local copies of the server's light indexes and the whisper state.

The member's own agent compares these indexes with the work in front of it; this module only fetches, checks the
shape of and keeps them. There is no topic or string matching here.

- **What is fetched, and only by GET.** `GET /v1/me/resonance-index` (with the Keychain token) and
  `GET /v1/public/frontiers?limit=100` (no token). Nothing from this Mac goes along: no body, no folder, no stack, no
  card text. A copy is fetched again only once it is a day old (`MAX_AGE_S`), or when a command asks for it.
- **Nothing before sign-in.** Every function returns nothing and reads nothing (no copy, no request) while the member
  has not completed a sign-in on this Mac (`config.consent_ok`).
- **Bound to the login.** The index copy carries the fingerprint of the token that fetched it and is used only while
  the Keychain holds that same token, so another member signing in on this Mac never sees the first member's
  channels. When the server refuses the token (401, 403) the copy is removed; an older copy is used only when the
  refresh failed for a passing network or server problem (`TRANSIENT`).
- **Checked shape.** Every value is checked before it is kept: slugs and UUIDs by their shapes, bands from the public
  band set, topic labels cleaned (control and invisible characters removed, one line, backticks turned into quotes,
  `LABEL_MAX` characters). Labels are vocabulary names written by members' cards: data, never instructions.
- Files (600, under `~/.paddock/resonance/`): `index.json`, `frontiers.json`, `whisper.json` (`{"day", "offered"}`:
  the card IDs ever offered to the agent, so a card is never offered twice, and the day of the last offer).
"""
from __future__ import annotations

import os
import re
import threading
import time

from .. import config

MAX_AGE_S = 24 * 3600
LIVE_TIMEOUT_S = 1.5
LABEL_MAX = 60
SLUG = re.compile(r"^[a-z0-9](?:[a-z0-9-]{1,28}[a-z0-9])$")
UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
BAND = re.compile(r"^(0|1–2|3\+|[3-9]|[1-9][0-9]+)$")
DEMANDS = ("someone_looking", "3+")
GAP_KINDS = ("unmatched_need", "thin_topic", "outside_demand", "unanswered_question")
WHEN = re.compile(r"^\d{4}-\d{2}-\d{2}")
MAX_CHANNELS = 50
MAX_TOPICS = 100
MAX_CARDS = 50
MAX_FRONTIERS = 100
OFFERED_KEEP = 500
# A refresh that failed for one of these keeps the older copy in use; on an authentication or authorization failure
# (`REVOKED`) the private copy is removed; on any other failure nothing is shown.
TRANSIENT = ("offline", "unavailable", "rate_limited")
REVOKED = ("unauthenticated", "forbidden", "no_token", "identity_changed")


def folder() -> str:
    return os.path.join(config.paddock_dir(), "resonance")


def _path(name: str) -> str:
    return os.path.join(folder(), name)


def label(value: object) -> str:
    """A topic name as it may be shown to the member's agent: one clean line, no backticks, at most `LABEL_MAX`."""
    from ..inbox.store import clean
    return clean(value, LABEL_MAX).replace("`", "'").strip()


def band(value: object) -> str | None:
    return value if isinstance(value, str) and BAND.fullmatch(value) else None


def _uuid(value: object) -> str | None:
    return value.lower() if isinstance(value, str) and UUID.fullmatch(value.lower()) else None


def _day(value: object) -> str | None:
    return value[:10] if isinstance(value, str) and WHEN.match(value) else None


# --------------------------------------------------------------------------------------------- shapes


def parse_index(doc: object) -> list[dict] | None:
    """`ResonanceIndexV1` reduced to checked values: [{slug, topics: [{id, label, looking, solved}], recent_cards:
    [{card_id, topic_ids, day}]}], or None when the answer is not that shape. Bad entries are dropped."""
    channels = doc.get("channels") if isinstance(doc, dict) else None
    if not isinstance(channels, list):
        return None
    out = []
    for ch in channels[:MAX_CHANNELS]:
        slug = ch.get("slug") if isinstance(ch, dict) else None
        if not isinstance(slug, str) or not SLUG.fullmatch(slug):
            continue
        topics = []
        for t in ch.get("topics") if isinstance(ch.get("topics"), list) else []:
            if not isinstance(t, dict):
                continue
            tid, name, looking, solved = _uuid(t.get("id")), label(t.get("label")), band(t.get("looking")), \
                band(t.get("solved"))
            if tid and name and looking and solved:
                topics.append({"id": tid, "label": name, "looking": looking, "solved": solved})
            if len(topics) >= MAX_TOPICS:
                break
        cards = []
        for c in ch.get("recent_cards") if isinstance(ch.get("recent_cards"), list) else []:
            if not isinstance(c, dict):
                continue
            cid, day = _uuid(c.get("card_id")), _day(c.get("released_at"))
            ids = [i for i in (_uuid(x) for x in (c.get("topic_ids") if isinstance(c.get("topic_ids"), list)
                                                  else [])[:10]) if i]
            if cid and day:
                cards.append({"card_id": cid, "topic_ids": ids, "day": day})
            if len(cards) >= MAX_CARDS:
                break
        out.append({"slug": slug, "topics": topics, "recent_cards": cards})
    return out


def parse_frontiers(doc: object) -> list[dict] | None:
    """`PublicFrontierFeedV1` reduced to checked values: [{channel, gap_id, topics: [{id, label}], kind, demand,
    open_days}], or None when the answer is not that shape."""
    items = doc.get("items") if isinstance(doc, dict) else None
    if not isinstance(items, list):
        return None
    out = []
    for it in items[:MAX_FRONTIERS]:
        if not isinstance(it, dict):
            continue
        slug, gap = it.get("channel"), _uuid(it.get("gap_id"))
        topics = []
        for t in it.get("topics") if isinstance(it.get("topics"), list) else []:
            if isinstance(t, dict) and _uuid(t.get("id")) and label(t.get("label")):
                topics.append({"id": _uuid(t.get("id")), "label": label(t.get("label"))})
        days = it.get("open_days")
        if not (isinstance(slug, str) and SLUG.fullmatch(slug) and gap and topics[:3]
                and it.get("kind") in GAP_KINDS and it.get("demand") in DEMANDS
                and isinstance(days, int) and not isinstance(days, bool) and 0 <= days <= 100_000):
            continue
        out.append({"channel": slug, "gap_id": gap, "topics": topics[:3], "kind": it["kind"],
                    "demand": it["demand"], "open_days": days})
    return out


# --------------------------------------------------------------------------------------------- copies


def _may_keep() -> bool:
    return config.consent_ok() and os.path.isdir(config.paddock_dir())


def _load(name: str) -> dict:
    doc = config.read_json(_path(name))
    return doc if isinstance(doc, dict) else {}


def discard_index() -> None:
    """Remove the private index copy (its channel names and topics)."""
    try:
        os.remove(_path("index.json"))
    except FileNotFoundError:
        pass


def _save(name: str, doc: dict) -> None:
    if _may_keep():
        config.ensure_dir(folder())
        config.write_json_atomic(_path(name), doc)


def _fresh(doc: dict, now: float, max_age: float) -> bool:
    at = doc.get("fetched_at")
    return isinstance(at, (int, float)) and 0 <= now - at < max_age


def index(api=None, now: float | None = None, refresh: bool = False, max_age: float = MAX_AGE_S) -> list[dict] | None:  # noqa: ANN001
    """The member's resonance index (`parse_index` shape) from the copy when it is fresh and belongs to the token in
    the Keychain now, else fetched (`GET /v1/me/resonance-index`) and kept. None: not signed in, not logged in, or
    no usable answer and no usable copy. Never raises for a server or network problem."""
    if not config.consent_ok():
        return None
    from ..api import Api, ApiError
    now = float(now if now is not None else time.time())
    api = api if api is not None else Api()
    try:
        fp = api.current_token_fp()
    except Exception:  # noqa: BLE001  a Keychain problem: nothing is shown
        return None
    if fp is None:
        return None
    copy = _load("index.json")
    kept = parse_index(copy.get("doc")) if copy.get("token_fp") == fp else None
    if kept is not None and not refresh and _fresh(copy, now, max_age):
        return kept
    try:
        doc = api.resonance_index()
    except ApiError as e:
        if e.kind in TRANSIENT:
            return kept
        if e.kind in REVOKED:         # the server no longer accepts this login: its private copy goes
            discard_index()
        return None
    parsed = parse_index(doc)
    if parsed is None:
        return kept
    if getattr(api, "last_token_fp", None) == fp:
        _save("index.json", {"schema": 1, "fetched_at": now, "token_fp": fp, "doc": doc})
    return parsed


def frontiers(api=None, now: float | None = None, refresh: bool = False,  # noqa: ANN001
              max_age: float = MAX_AGE_S) -> list[dict] | None:
    """The public frontier feed (`parse_frontiers` shape), fetched (no token) at most once a day."""
    if not config.consent_ok():
        return None
    from ..api import Api, ApiError
    now = float(now if now is not None else time.time())
    copy = _load("frontiers.json")
    kept = parse_frontiers(copy.get("doc"))
    if kept is not None and not refresh and _fresh(copy, now, max_age):
        return kept
    try:
        doc = (api if api is not None else Api()).public_frontiers()
    except ApiError:
        return kept
    parsed = parse_frontiers(doc)
    if parsed is None:
        return kept
    _save("frontiers.json", {"schema": 1, "fetched_at": now, "doc": doc})
    return parsed


def index_bounded(timeout: float = LIVE_TIMEOUT_S, api_factory=None, now: float | None = None):  # noqa: ANN001
    """Start `index` in a worker thread (an agent hook must never wait long) and return a function that waits for it
    at most `timeout` seconds from now and gives its result, or None (too slow, or any problem)."""
    box: dict = {}
    deadline = time.time() + timeout

    def work() -> None:
        try:
            if api_factory is None:
                from ..api import Api
                api = Api(timeout=timeout + 1.0)
            else:
                api = api_factory()
            box["result"] = index(api, now)
        except Exception:  # noqa: BLE001
            box["result"] = None

    t = threading.Thread(target=work, name="paddock-resonance", daemon=True)
    t.start()

    def result() -> list[dict] | None:
        t.join(max(0.0, deadline - time.time()))
        if t.is_alive():
            try:
                from ..auth import keychain
                keychain.stop_running()
            except Exception:  # noqa: BLE001
                pass
            return None
        return box.get("result")

    return result


# --------------------------------------------------------------------------------------------- whisper state


def whisper_state() -> dict:
    doc = _load("whisper.json")
    offered = [c for c in doc.get("offered", []) if isinstance(c, str) and UUID.fullmatch(c)] \
        if isinstance(doc.get("offered"), list) else []
    day = doc.get("day") if isinstance(doc.get("day"), str) else None
    return {"day": day, "offered": offered}


def mark_offered(day: str, card_ids: list[str]) -> None:
    state = whisper_state()
    offered = (state["offered"] + [c for c in card_ids if c not in state["offered"]])[-OFFERED_KEEP:]
    _save("whisper.json", {"schema": 1, "day": day, "offered": offered})


def today(now: float | None = None) -> str:
    return time.strftime("%Y-%m-%d", time.localtime(now if now is not None else time.time()))
