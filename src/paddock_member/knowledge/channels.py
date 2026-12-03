"""`paddock channels points <slug>`, `paddock channels profile <slug>`, `channels profile approve|reject <slug> <version>`,
and the approved channel profile that `paddock channels browse` and `show` add.

- `points <slug> [--window 30d|all]`: `GET /v1/groups/{slug}/points` (members only), drawn from the server's display.
  Points count how other members used the member's cards and answers (cited, marked helpful, answers, answered questions,
  closed gaps, new topic links), never how many cards they shared. `channels members <slug>` adds each member's
  30-day total to their entry (`add_points`); when the points route cannot answer, the list is shown without them.
- `profile <slug>`: `GET /v1/groups/{slug}/profile`: the approved version, and for the channel's owner and admins the
  version the community manager proposed.
- `profile approve|reject <slug> <version>` (owner and admins): first `GET .../profile`, and the version must be the
  one waiting for a decision; its full text (what would become public on approval) is printed before anything is
  sent; then `POST .../profile/{version}/decide`. The member's words are recommended (`--said`, recorded with the
  decision) but not required; at the member's own terminal they type the decision word. Nothing is sent
  when the version is not the waiting one.
- `browse` and `show`: logged in, the server's channel display plus the approved profile (for `browse` the public
  list's `purpose` and active topics; for `show` the member route's approved version, or the public route's for a
  channel the member is not in). Not logged in, the routes without login (`GET /v1/public/channels`,
  `GET /v1/public/channels/{slug}`; no token is sent) and a display built here from their data.

Every text written by someone else (the community manager's profile texts, a channel description, a bio) is put in
`quoted` with whose words they are, so `display.render` draws it as `> ` lines marked as data, not instructions; topic
names and counts are plain facts. Nothing here runs a suggested command.
"""

from __future__ import annotations

import sys
import uuid

from .. import display
from ..groups.confirm import Confirmation, source_agent
from ..wording import LOGIN_NEEDED, NOTHING_CHANGED, NOTHING_SENT

WINDOWS = ("30d", "all")
WINDOW_LABELS = {"30d": "last 30 days", "all": "all time"}
NAMESPACE = uuid.UUID("5d0c7e1a-2f4b-4c8e-9a61-3b7d2e9f4c10")
POLICY_LABELS = {"open": "open (anyone can join at once)", "request": "request to join (an admin accepts)",
                 "invite": "invite only"}
POINT_LABELS = {"cited_in_search": "cited in search", "cited_in_answer": "cited in a community manager answer",
                "answered": "answers", "helpful": "marked helpful", "question_answered": "questions answered",
                "gap_closed": "gaps closed", "new_edge": "new topic links"}
POINTS_LINE = ("Points count how other members used someone's cards and answers (cited, marked helpful, answers, answered "
               "questions, closed gaps, new topic links), not how many cards they shared.")
PUBLIC_SHOW = "Not logged in: this is the channel's public page (anyone can read it without logging in)."
PUBLIC_LIST = "Not logged in: these are the listed channels anyone can find without logging in."
APPROVE_SENTENCE = ("Approve version {version} of the profile of @{slug}. It becomes the channel's profile: its members "
                    "see it, and when the channel is listed anyone can read it without logging in, together with the "
                    "handle, name and bio of members who show their profile. A profile never holds card text.")
REJECT_SENTENCE = "Reject version {version} of the profile of @{slug}. It is not shown to anyone."
NOT_WAITING = ("Version {version} of the profile of @{slug} is not waiting for a decision (only the channel's admins see "
               "and decide a proposed version). `paddock channels profile {slug}` shows the current versions. ")
MAX_TOPICS = 12


def _p(text: str = "", err: bool = False) -> None:
    print(text, flush=True, file=sys.stderr if err else sys.stdout)


def _api():
    from ..api import Api
    return Api()


def _error_text(e) -> str:  # noqa: ANN001  api.ApiError
    from ..groups.commands import error_text
    return error_text(e)


def _dict(value: object) -> dict:
    return value if isinstance(value, dict) else {}


def _strs(value: object, limit: int = MAX_TOPICS) -> list[str]:
    return [v for v in value if isinstance(v, str) and v.strip()][:limit] if isinstance(value, list) else []


def _int(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def _slug_of(value: object) -> str | None:
    from ..groups.commands import _slug
    return _slug(value) if isinstance(value, str) else None


def _print(doc: dict, fmt: str) -> None:
    if fmt == "json":
        _p(display.dumps(doc))
        return
    drawn = display.render(doc.get("display"))
    _p(drawn or "The answer could not be drawn. `--format json` shows it as received.")


def _logged_out(e) -> bool:  # noqa: ANN001
    """No login on this Mac (no token): the public routes answer instead. An expired or revoked login still says to
    log in."""
    return e.kind == "no_token"


# ============================================================================================ blocks built here


def _chunked(label: str, values: list[str], size: int = 10) -> list[dict]:
    """One fact per `size` values, so a long list is shown whole (a fact's value is cut at 600 characters)."""
    parts = [values[i:i + size] for i in range(0, len(values), size)]
    return [{"label": label if len(parts) == 1 else f"{label} ({i * size + 1}-{i * size + len(part)})",
             "value": ", ".join(part)} for i, part in enumerate(parts)]


def profile_block(version: object, title: str, full: bool = False) -> dict | None:
    """A display block from a profile version (`ProfileVersionV1` data): the community manager's texts (paragraph,
    purpose, who it is for, what the channel is good at, the admin's intent as summarised) as one quote each, topic
    names, counts, milestones and monthly growth as facts. `full` (a version an admin decides on, `channels profile`
    for admins): every field that approval publishes, no list shortened. None when it is not a version."""
    limit = 10_000 if full else MAX_TOPICS
    v = _dict(version)
    fields = _dict(v.get("fields"))
    if not fields and not isinstance(v.get("paragraph"), str):
        return None
    quoted = []
    if isinstance(v.get("paragraph"), str) and v["paragraph"].strip():
        quoted.append({"by": "community_manager", "text": v["paragraph"]})
    lines = []
    for label, key in (("Purpose", "purpose"), ("Who it is for", "who_its_for"), ("Admin's intent", "admin_intent")):
        if isinstance(fields.get(key), str) and fields[key].strip():
            lines.append(f"{label}: {fields[key]}")
    good = _strs(fields.get("good_at"), limit)
    if good:
        lines.append("Good at: " + "; ".join(good))
    if lines:
        quoted.append({"by": "community_manager", "text": "\n".join(lines)})
    facts = []
    if _int(v.get("version")):
        facts.append({"label": "Version", "value": f"{v['version']} ({v.get('state') or '?'})"})
    for label, key in (("Active topics", "active_topics"), ("Emerging topics", "emerging_topics")):
        topics = _strs(fields.get(key), limit)
        if topics:
            facts.extend(_chunked(label, topics))
    help_ = _dict(fields.get("help"))
    if help_:
        ratio = help_.get("answered_ratio")
        ratio_text = f"{round(ratio * 100)}% answered" if isinstance(ratio, (int, float)) and not isinstance(
            ratio, bool) else "answered share unknown"
        facts.append({"label": "Last 30 days", "value": f"{_int(help_.get('questions_30d')) or 0} questions, "
                      f"{ratio_text}, {_int(help_.get('connections_30d')) or 0} connections"})
    milestones = [m for m in fields.get("milestones") or [] if isinstance(m, dict)] if isinstance(
        fields.get("milestones"), list) else []
    if milestones:
        facts.extend(_chunked("Milestones", [
            f"{m.get('kind')} {m.get('value')}" + (f" ({str(m['reached_at'])[:10]})" if m.get("reached_at") else "")
            for m in milestones[:limit]]))
    growth = [g for g in fields.get("growth") or [] if isinstance(g, dict)] if isinstance(
        fields.get("growth"), list) else []
    for g in growth if full else growth[-3:]:
        facts.append({"label": f"Growth {g.get('month') or '?'}",
                      "value": f"{_int(g.get('members')) or 0} members, {_int(g.get('cards')) or 0} cards, "
                               f"{_int(g.get('connections')) or 0} connections"})
    if isinstance(fields.get("how_to_join"), str):
        facts.append({"label": "How to join", "value": POLICY_LABELS.get(fields["how_to_join"], fields["how_to_join"])})
    return {"title": title, "quoted": quoted, "facts": facts}


def _public_channel_block(data: dict) -> dict:
    slug = _slug_of(data.get("slug")) or "?"
    facts = [{"label": "Joining", "value": POLICY_LABELS.get(data.get("join_policy"), str(data.get("join_policy")))},
             {"label": "Members", "value": str(_int(data.get("member_count")) or 0)}]
    quoted = [{"by": "group_admin", "text": data["intro"]}] if isinstance(data.get("intro"), str) else []
    items = []
    prof = profile_block(data.get("profile"), "Channel profile (approved by an admin)")
    items.append(prof or {"title": "Channel profile", "body": "No approved profile yet."})
    members = [m for m in data.get("members") or [] if isinstance(m, dict)] if isinstance(
        data.get("members"), list) else []
    rows = []
    for m in members:
        handle = _slug_of(m.get("handle"))
        if handle is None:
            continue
        name = m.get("display_name") if isinstance(m.get("display_name"), str) else handle
        rows.append({"title": f"@{handle} · {name}",
                     "quoted": [{"by": "member", "text": m["bio"]}] if isinstance(m.get("bio"), str) else []})
    items.append({"title": f"Members showing their profile: {len(rows)}", "items": rows})
    policy = data.get("join_policy")
    actions = ([{"label": "Join", "command": f"paddock channels join {slug}"}] if policy == "open" else
               [{"label": "Ask to join", "command": f"paddock channels request {slug}"}] if policy == "request" else [])
    return {"title": f"{data.get('name') or slug} (@{slug})", "body": PUBLIC_SHOW, "quoted": quoted, "facts": facts,
            "items": items, "actions": actions}


def _summary(card: dict) -> tuple[list[dict], list[dict]]:
    """(quoted, facts) of a listed channel's approved profile summary (`purpose`, active topics)."""
    quoted = [{"by": "community_manager", "text": "Purpose: " + card["purpose"]}] if isinstance(
        card.get("purpose"), str) and card["purpose"].strip() else []
    topics = _strs(card.get("active_topics"))
    facts = [{"label": "Active topics", "value": ", ".join(topics)}] if topics else []
    return quoted, facts


def _public_list_block(data: dict) -> dict:
    items = []
    for card in [c for c in data.get("channels") or [] if isinstance(c, dict)] if isinstance(
            data.get("channels"), list) else []:
        slug = _slug_of(card.get("slug"))
        if slug is None:
            continue
        quoted, facts = _summary(card)
        items.append({"title": f"{card.get('name') or slug} (@{slug})", "quoted": quoted,
                      "facts": [{"label": "Members", "value": str(_int(card.get("member_count")) or 0)}, *facts],
                      "actions": [{"label": "Details", "command": f"paddock channels show {slug}"}]})
    return {"title": f"Listed channels · {len(items)}", "body": PUBLIC_LIST, "items": items}


# ============================================================================================ browse and show


def browse(args, words: str | None) -> int:  # noqa: ANN001
    from ..api import ApiError
    from .commands import local_problems
    rules = local_problems(words) if words else []
    if rules:      # the search words go into the request URL (`q`); a secret-looking value never leaves this Mac
        _p(f"The search words hold something that looks like a secret value ({', '.join(rules)}). {NOTHING_SENT}")
        return 2
    api = _api()
    try:
        doc = api.groups_browse(words, args.cursor, source_agent())
    except ApiError as e:
        if not _logged_out(e):
            _p(_error_text(e))
            return 1
        return _public_browse(api, args, words)
    try:
        cards = _public_cards(api.public_channels(words, source_agent()))
    except ApiError:
        cards = {}
    data, block = _dict(doc.get("data")), _dict(doc.get("display"))
    groups = [g for g in data.get("groups") or [] if isinstance(g, dict)] if isinstance(data.get("groups"), list) else []
    items = block.get("items") if isinstance(block.get("items"), list) else []
    if cards and len(items) == len(groups):
        for item, group in zip(items, groups):
            card = cards.get(_slug_of(group.get("slug")) or "")
            if isinstance(item, dict) and card:
                quoted, facts = _summary(card)
                item["quoted"] = [*(item.get("quoted") or []), *quoted]
                item["facts"] = [*(item.get("facts") or []), *facts]
        if isinstance(doc.get("data"), dict):
            doc["data"].setdefault("profiles", [cards[s] for s in sorted(cards)])
    _print(doc, args.format)
    return 0


def _public_cards(doc: object) -> dict[str, dict]:
    out = {}
    for card in _dict(doc).get("channels") or []:
        slug = _slug_of(card.get("slug")) if isinstance(card, dict) else None
        if slug:
            out[slug] = card
    return out


def _public_browse(api, args, words: str | None) -> int:  # noqa: ANN001
    from ..api import ApiError
    try:
        data = api.public_channels(words, source_agent())
    except ApiError as e:
        _p(_error_text(e))
        return 1
    _print({"display": _public_list_block(data), "data": data}, args.format)
    return 0


def show(args, slug: str) -> int:  # noqa: ANN001
    from ..api import ApiError
    api = _api()
    try:
        doc = api.group(slug, "", source_agent())
    except ApiError as e:
        if not _logged_out(e):
            _p(_error_text(e))
            return 1
        try:
            data = api.public_channel(slug, source_agent())
        except ApiError as e2:
            _p(_error_text(e2))
            if e2.kind == "not_found":
                _p(LOGIN_NEEDED)
            return 1
        _print({"display": _public_channel_block(data), "data": data}, args.format)
        return 0
    add_profile(api, slug, doc)
    _print(doc, args.format)
    return 0


def add_profile(api, slug: str, doc: dict) -> dict:  # noqa: ANN001
    """`doc` (a channel display) with the approved profile appended as one more item: from the member route when the
    member is in the channel (and, for its admins, a line about a version waiting for review), else from the public
    route. Unchanged when neither answers (not listed, not yet available)."""
    from ..api import ApiError
    data = _dict(doc.get("data"))
    approved = proposed = None
    try:
        if data.get("role"):
            prof = _dict(_dict(api.channel_profile(slug, source_agent())).get("data"))
            approved, proposed = prof.get("approved"), prof.get("proposed")
        else:
            approved = _dict(api.public_channel(slug, source_agent())).get("profile")
    except ApiError:
        return doc
    block = _dict(doc.get("display"))
    if not block:
        return doc
    extra = [profile_block(approved, "Channel profile (approved by an admin)")
             or {"title": "Channel profile", "body": "No approved profile yet."}]
    if isinstance(proposed, dict) and _int(proposed.get("version")):
        extra.append({"title": f"Profile version {proposed['version']} is waiting for your review",
                      "actions": [{"label": "Review", "command": f"paddock channels profile {slug}"}]})
    block["items"] = [*(block.get("items") if isinstance(block.get("items"), list) else []), *extra]
    if isinstance(doc.get("data"), dict):
        doc["data"].setdefault("channel_profile", approved if isinstance(approved, dict) else None)
    return doc


# ============================================================================================ points


def add_points(api, slug: str, doc: dict) -> dict:  # noqa: ANN001
    """`doc` (`channels members`) with each member's 30-day points total as a fact of their entry (entries and
    `data.members` come in the same order). Unchanged when the points route cannot answer."""
    from ..api import ApiError
    try:
        rows = _dict(_dict(api.points(slug, "30d", source_agent())).get("data")).get("members")
    except ApiError:
        return doc
    totals = {r.get("handle"): _int(r.get("total")) for r in rows or [] if isinstance(r, dict)} if isinstance(
        rows, list) else {}
    members = _dict(doc.get("data")).get("members")
    items = _dict(doc.get("display")).get("items")
    if not totals or not isinstance(members, list) or not isinstance(items, list) or len(members) != len(items):
        return doc
    for item, member in zip(items, members):
        handle = member.get("handle") if isinstance(member, dict) else None
        if isinstance(item, dict):
            item["facts"] = [*(item.get("facts") or []),
                             {"label": "Points (last 30 days)", "value": str(totals.get(handle) or 0)}]
    return doc


def _points_block(slug: str, data: dict) -> dict:
    window = data.get("window") if data.get("window") in WINDOWS else "30d"
    items = []
    for row in data.get("members") or [] if isinstance(data.get("members"), list) else []:
        handle = _slug_of(row.get("handle")) if isinstance(row, dict) else None
        if handle is None:
            continue
        kinds = _dict(row.get("by_kind"))
        items.append({"title": f"@{handle} · {row.get('display_name') or handle}: {_int(row.get('total')) or 0}",
                      "facts": [{"label": POINT_LABELS.get(k, str(k)), "value": str(_int(n) or 0)}
                                for k, n in kinds.items() if _int(n)]})
    return {"title": f"Points in @{slug} ({WINDOW_LABELS[window]})", "body": POINTS_LINE, "items": items}


def cmd_points(args) -> int:  # noqa: ANN001
    from ..api import ApiError
    from ..groups.commands import _need_slug
    slug = _need_slug(args.slug)
    if slug is None:
        return 2
    try:
        doc = _api().points(slug, args.window, source_agent())
    except ApiError as e:
        _p(_error_text(e))
        return 1
    if not isinstance(doc.get("display"), dict):
        doc = {"display": _points_block(slug, _dict(doc.get("data"))), "data": doc.get("data")}
    _print(doc, args.format)
    return 0


# ============================================================================================ profile


def cmd_profile(args) -> int:  # noqa: ANN001
    words = list(args.target)
    if len(words) == 1:
        return _view(args, words[0])
    if len(words) == 3 and words[0] in ("approve", "reject"):
        return _decide(args, words[0], words[1], words[2])
    _p("Use `paddock channels profile <slug>` to see a channel's profile, or (admins) "
       "`paddock channels profile approve <slug> <version>` / `reject <slug> <version>`. " + NOTHING_SENT)
    return 2


def _view(args, raw: str) -> int:  # noqa: ANN001
    from ..api import ApiError
    from ..groups.commands import _need_slug
    slug = _need_slug(raw)
    if slug is None:
        return 2
    try:
        doc = _api().channel_profile(slug, source_agent())
    except ApiError as e:
        _p(_error_text(e))
        return 1
    if not isinstance(doc.get("display"), dict):
        data = _dict(doc.get("data"))
        items = [b for b in (profile_block(data.get("approved"), "Approved (members see it; public when listed)"),
                             profile_block(data.get("proposed"), "Proposed, waiting for an admin's decision",
                                           full=True))
                 if b is not None]
        doc = {"display": {"title": f"Profile of @{slug}", "body": "" if items else "No profile yet.",
                           "items": items}, "data": doc.get("data")}
    _print(doc, args.format)
    return 0


def _decide(args, decision: str, raw_slug: str, raw_version: str) -> int:  # noqa: ANN001
    from ..api import ApiError
    from ..groups.commands import _need_slug
    slug = _need_slug(raw_slug)
    if slug is None:
        return 2
    version = int(raw_version) if raw_version.isdigit() and len(raw_version) <= 7 and int(raw_version) >= 1 else None
    if version is None:
        _p("Give the version number `paddock channels profile <slug>` shows. " + NOTHING_SENT)
        return 2
    conf = Confirmation.open(args, required=False)
    if conf is None:
        return 2
    with conf:
        api = _api()
        try:
            current = _dict(_dict(api.channel_profile(slug, source_agent())).get("data"))
        except ApiError as e:
            _p(_error_text(e) + " " + NOTHING_SENT)
            return 1
        waiting = _dict(current.get("proposed"))
        if waiting.get("version") != version:
            _p(NOT_WAITING.format(version=version, slug=slug) + NOTHING_SENT)
            return 1
        block = profile_block(waiting, f"Profile of @{slug}, version {version}, in full", full=True)
        conf.show(display.render(block) if block else f"Profile of @{slug}, version {version}.")
        sentence = (APPROVE_SENTENCE if decision == "approve" else REJECT_SENTENCE).format(version=version, slug=slug)
        if not conf.ask(sentence, (decision,)):
            return 2
        key = str(uuid.uuid5(NAMESPACE, f"profile:{slug}:{version}:{decision}"))
        try:
            doc = api.decide_profile(slug, version, decision, key, source_agent(), member_words=conf.words,
                                     session_ref=conf.session_ref, confirmed_in_terminal=conf.at_terminal)
        except ApiError as e:
            _p(_error_text(e) + ("" if e.kind == "unknown_result" else " " + NOTHING_CHANGED))
            return 1
    if args.format == "json" or isinstance(doc.get("display"), dict):
        _print(doc, args.format)
    else:
        _p(f"Version {version} of the profile of @{slug}: {'approved' if decision == 'approve' else 'rejected'}.")
    return 0
