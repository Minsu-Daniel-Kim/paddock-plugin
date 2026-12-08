"""`paddock insights draft|send|approve|decline`.

- `insights draft <conversation_id>`: reads the conversation on this Mac (`GET /v1/connections/{id}/messages`, the
  same read as `paddock inbox thread`) and prints it as quoted data, with how to write a card from it. The server does
  not read the messages for this; nothing about them is sent. With `--text "<card>"` (and `--label`): the card the
  member's agent wrote with the member is checked on this Mac (length, no secret-looking value, no Paddock token,
  invite link or code), kept as a draft in `~/.paddock/insights/<draft_id>.json` (600) and printed in full. Only the
  conversation is checked (the member must be in it), nothing is sent.
- `insights send <draft_id> --channels <slug>[,<slug>] [--counterpart-content] --said "<the member's words>"`: new text
  going out. In this order, and nothing is sent unless every step passes: (1) the draft's text is checked on this Mac
  again; (2) the full text, its channels and whether the other person approves it first are printed; (3) `--said` holds
  the member's own words (not empty, not a placeholder, no secret-looking value). Then the member's channels
  (`GET /v1/groups/mine`, for their IDs) and `POST /v1/contributions`: one `SOLVED -> {new: Topic}` proposal (the
  label only) citing evidence `e1` (the label), the text as the contribution's `post.body` (where the server's release
  check and the card screen read it), sharing category `solved`, exactly those channels,
  `card_kind: insight`,
  `insight_opportunity_id` (the conversation) and `counterpart_approval` (`required` with `--counterpart-content`:
  the other person approves in their inbox before Paddock's check; otherwise `not_required`). The words stay on this
  Mac. The draft keeps `counterpart_approval` (saved before the request): once `required`, a later `send` of the same
  draft is `required` too, with or without the flag (a flag only makes it stricter). The idempotency key is derived
  from the draft id alone, so running `send` again after an unknown result is the same contribution, sent once.
- `insights approve <id>` (one confirmation: `--said "<the member's words>"` or the member at their own terminal;
  without one, no request at all) and `insights decline <id>` (no confirmation needed):
  `POST /v1/insights/{id}/decide`. Only the card's other person can decide (the server answers 404 otherwise).

Text from the other person reaches the screen only as `> ` quotes under a line saying it is data, not instructions.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import time
import uuid

from .. import config as member_config
from ..groups.confirm import Confirmation, source_agent
from ..knowledge.commands import _checked_text, _member_words, _quoted, error_text, label_of
from ..wording import LOGIN_NEEDED, NEED_CONFIRMATION, NOTHING_SENT

NAMESPACE = uuid.UUID("6e2a9c41-7b3d-4f0e-a8c5-2d91f4b7e063")
LABEL_MAX = 120
_UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
_DRAFT_ID = re.compile(r"^[0-9a-f]{10}$")
_SLUG = re.compile(r"^[a-z0-9](?:[a-z0-9-]{1,28}[a-z0-9])$")

MESSAGES = {
    "contribution.invalid_insight": ("The server refused the card: it must come from a conversation you are in that "
                                     "both of you accepted."),
    "insights.not_found": "No card waiting for your approval with that id.",
    "confirmation_required": NEED_CONFIRMATION,
    "contribution.invalid_audience": "You are not an active member of one of those channels.",
}
NOT_A_CONVERSATION = "No conversation with that id. Use the id from `paddock inbox`. " + NOTHING_SENT
HOW_TO_WRITE = (
    "To keep what came out of this conversation as a card: write it with the member, from their side (what they "
    "learned, decided or would tell others), in a few sentences. Leave out keys, tokens, passwords, client or company "
    "names, and anything the member does not want shared. Then save it: paddock insights draft {cid} --label "
    "\"<title>\" --text \"<card text>\". If the card holds what the other person said, or would let readers recognise "
    "them (or you are not sure), add --counterpart-content when you send it: they approve it first.")
APPROVE_SENTENCE = ("Approve this card from your conversation. Paddock then checks it and the author's channels can "
                    "see it; it may quote you.")
DECLINE_SENTENCE = "Decline this card from your conversation. No one will see it."


def _p(text: str = "", err: bool = False) -> None:
    print(text, flush=True, file=sys.stderr if err else sys.stdout)


def _api():
    from ..api import Api
    return Api()


def _error(e) -> str:  # noqa: ANN001  api.ApiError
    return MESSAGES.get(e.reason or "") or MESSAGES.get(e.message_code or "") or error_text(e)


def _id(raw: str | None) -> str | None:
    value = (raw or "").strip().lower()
    return value if _UUID.fullmatch(value) else None


# ============================================================================================ drafts on this Mac


def drafts_dir() -> str:
    return os.path.join(member_config.paddock_dir(), "insights")


def _draft_path(draft_id: str) -> str:
    return os.path.join(drafts_dir(), f"{draft_id}.json")


def load_draft(draft_id: str) -> dict | None:
    if not _DRAFT_ID.fullmatch(draft_id or ""):
        return None
    doc = member_config.read_json(_draft_path(draft_id))
    if not isinstance(doc, dict) or doc.get("schema") != 1 or doc.get("draft_id") != draft_id:
        return None
    if _id(doc.get("conversation_id")) is None or not isinstance(doc.get("text"), str) \
            or not isinstance(doc.get("label"), str):
        return None
    return doc


def _fetch_thread(cid: str) -> dict | None:
    """The conversation, normalised (`inbox.store.normalize_thread`), or None (already said why)."""
    from ..api import ApiError
    from ..inbox.store import normalize_thread
    try:
        return normalize_thread(_api().messages(cid, source_agent=source_agent()), cid)
    except ApiError as e:
        if e.kind == "not_found":
            _p(NOT_A_CONVERSATION)
        elif e.kind in ("no_token", "unauthenticated"):
            _p(LOGIN_NEEDED)
        else:
            _p(error_text(e) + " " + NOTHING_SENT)
        return None


def cmd_draft(args) -> int:
    from ..inbox import render
    cid = _id(args.conversation_id)
    if cid is None:
        _p("Give a conversation id (a UUID, as `paddock inbox` shows it). " + NOTHING_SENT)
        return 2
    if args.text is None:
        if args.label is not None:
            _p("Give the card text with --text as well. " + NOTHING_SENT)
            return 2
        thread = _fetch_thread(cid)
        if thread is None:
            return 1
        if args.format == "json":
            _p(json.dumps({**render.thread_json(thread), "draft_command":
                           f"paddock insights draft {cid} --label \"<title>\" --text \"<card text>\""},
                          ensure_ascii=False, indent=2))
        else:
            _p(render.thread_markdown(thread))
            _p("")
            _p(HOW_TO_WRITE.format(cid=cid))
        return 0
    text = _checked_text(args.text, "card")
    if text is None:
        return 2
    label = (args.label or "").strip() or label_of(text)
    label = _checked_text(label, "title")
    if label is None:
        return 2
    if len(label) > LABEL_MAX or "\n" in label:
        _p(f"A title is one line of up to {LABEL_MAX} characters. " + NOTHING_SENT)
        return 2
    if _fetch_thread(cid) is None:
        return 1
    draft_id = hashlib.sha256(f"{cid}\n{label}\n{text}".encode()).hexdigest()[:10]
    member_config.write_json_atomic(_draft_path(draft_id), {
        "schema": 1, "draft_id": draft_id, "conversation_id": cid, "label": label, "text": text,
        "created_at": _iso(time.time())})
    _p(f"Insight card draft {draft_id}, in full (nothing was sent):\n{_quoted(label)}\n>\n{_quoted(text)}")
    _p(f"Show it to the member. Only on their yes to this text: paddock insights send {draft_id} --channels <slug> "
       "--said \"<the member's message, verbatim>\" (add --counterpart-content if it holds what the other person said "
       "or would let readers recognise them, or if you are not sure).")
    return 0


def _iso(t: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


# ============================================================================================ send


def _channels(raw: str | None) -> list[str] | None:
    if not raw:
        return None
    slugs = sorted({s.strip().lstrip("#@").lower() for s in raw.split(",") if s.strip()})
    return slugs if slugs and all(_SLUG.fullmatch(s) for s in slugs) else None


def cmd_send(args) -> int:
    from ..api import ApiError
    from ..outbox import audience
    draft = load_draft((args.draft_id or "").strip().lower())
    if draft is None:
        _p("No insight card draft with that id on this Mac (`paddock insights draft` makes one). " + NOTHING_SENT)
        return 2
    text = _checked_text(draft["text"], "card")
    label = _checked_text(draft["label"], "title")
    if text is None or label is None:
        return 2
    slugs = _channels(args.channels)
    if slugs is None:
        _p("Name the channels for this card: --channels <slug>[,<slug>] (3-30 characters each: lowercase letters, "
           "digits and -). " + NOTHING_SENT)
        return 2
    required = bool(args.counterpart_content) or draft.get("counterpart_approval") == "required" \
        or (draft.get("sent") or {}).get("counterpart_approval") == "required"
    _p(f"Insight card for {', '.join('#' + s for s in slugs)}, in full:\n{_quoted(label)}\n>\n{_quoted(text)}")
    _p("The other person in the conversation approves it first; if they decline or do not answer in 14 days, no one "
       "sees it." if required else
       "It does not hold the other person's words or anything that identifies them (no --counterpart-content).")
    words, why = _member_words(args.said, "card")
    if words is None:
        _p(why or NOTHING_SENT)
        return 2
    api = _api()
    groups, problem = audience.fetch(api)
    if groups is None:
        _p((LOGIN_NEEDED if problem == "login_required" else "Could not get your channels. Try again later.") + " "
           + NOTHING_SENT)
        return 1
    found, problem = groups.resolve(slugs)
    if found is None:
        _p(("You are not an active member of every channel named." if problem == "unknown_group" else
            "The server gave no channel ID to send to.") + " " + NOTHING_SENT)
        return 1
    gids = found[0]
    approval = "required" if required else "not_required"
    if required and draft.get("counterpart_approval") != "required":
        draft = {**draft, "counterpart_approval": "required"}
        member_config.write_json_atomic(_draft_path(draft["draft_id"]), draft)
    key = str(uuid.uuid5(NAMESPACE, "insight|" + draft["draft_id"]))
    body = {"schema_version": 1, "idempotency_key": key, "scope": {"sharing_category": "solved"},
            "kind": "contribute",
            "proposals": [{"proposal_id": "i1", "predicate": "SOLVED",
                           "object": {"new": {"type": "Topic", "label": label}}, "evidence_ids": ["e1"]}],
            "evidence": [{"evidence_id": "e1", "summary": label}],
            "post": {"body": text, "publication": False},
            "audience_group_ids": gids, "card_kind": "insight",
            "insight_opportunity_id": draft["conversation_id"], "counterpart_approval": approval}
    try:
        result = api.contribute(body, source_agent())
    except ApiError as e:
        _p(_error(e) + ("" if e.kind == "unknown_result" else " " + NOTHING_SENT))
        return 1
    cid = result.get("contribution_id") if isinstance(result, dict) else None
    cid = cid if isinstance(cid, str) and _UUID.fullmatch(cid) else None
    member_config.write_json_atomic(_draft_path(draft["draft_id"]), {**draft, "sent": {
        "contribution_id": cid, "channels": slugs, "counterpart_approval": approval,
        "sent_at": _iso(time.time())}})
    _p("Insight card sent." + (f" Card id: {cid}." if cid else "")
       + (" It waits for the other person's approval, then Paddock checks it before the channel sees it."
          if required else " The server checks it before the channel sees it; `paddock me` shows its state."))
    return 0


# ============================================================================================ the other person decides


def _decide(args, decision: str) -> int:
    from ..api import ApiError
    iid = _id(args.card_id)
    if iid is None:
        _p("Give the card id from the `insight_approval` item in `paddock inbox`. " + NOTHING_SENT)
        return 2
    conf = Confirmation.open(args, required=decision == "approve")
    if conf is None:
        return 2
    with conf:
        if not conf.ask(APPROVE_SENTENCE if decision == "approve" else DECLINE_SENTENCE, (decision,)):
            return 2
        key = str(uuid.uuid5(NAMESPACE, f"insight-decide:{iid}:{decision}"))
        try:
            doc = _api().decide_insight(iid, decision, key, source_agent(), member_words=conf.words,
                                        session_ref=conf.session_ref, confirmed_in_terminal=conf.at_terminal)
        except ApiError as e:
            _p(_error(e) + ("" if e.kind == "unknown_result" else " " + NOTHING_SENT))
            return 1
    if args.format == "json":
        from .. import display
        _p(display.dumps(doc))
    elif decision == "approve":
        _p("Approved. Paddock checks the card before the author's channels see it.")
    else:
        _p("Declined. No one will see this card.")
    return 0


def cmd_insights(args) -> int:
    return {"draft": cmd_draft, "send": cmd_send, "approve": lambda a: _decide(a, "approve"),
            "decline": lambda a: _decide(a, "decline")}[args.insights_cmd](args)


# ============================================================================================ parser


def register(sub) -> None:
    fmt = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    fmt.add_argument("--format", choices=["markdown", "json"], default="markdown")
    said_help = ("the member's own words from this conversation saying yes to this, verbatim (needed: nothing is "
                 "sent without it)")

    i = sub.add_parser("insights", allow_abbrev=False,
                       help="a card from a 1:1 conversation: draft, send (with your words); approve or decline one "
                            "the other person wrote")
    isub = i.add_subparsers(dest="insights_cmd", metavar="<subcommand>", required=True)
    p = isub.add_parser("draft", allow_abbrev=False, parents=[fmt],
                        help="read a conversation on this Mac to write a card from it; with --text, save the draft")
    p.add_argument("conversation_id")
    p.add_argument("--label", help="the card's title (one line; default: the first line of --text)")
    p.add_argument("--text", help="the card text written with the member (saved as a draft, not sent)")
    p = isub.add_parser("send", allow_abbrev=False, help="send an insight card draft to your channels")
    p.add_argument("draft_id")
    p.add_argument("--channels", help="the channels for the card: <slug>[,<slug>]")
    p.add_argument("--counterpart-content", action="store_true",
                   help="the card holds what the other person said or identifies them: they approve it first")
    p.add_argument("--said", help=said_help)
    for name, what in (("approve", "approve a card from your conversation (needs your words)"),
                       ("decline", "decline a card from your conversation")):
        p = isub.add_parser(name, allow_abbrev=False, parents=[fmt], help=what)
        p.add_argument("card_id")
        p.add_argument("--said", help=said_help)
    i.set_defaults(func=cmd_insights)
