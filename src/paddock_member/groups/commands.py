"""`paddock channels` and its subcommands (the member-visible name of the server's groups; the server's routes,
tables and fields keep "group"). Each one calls one Paddock route (two for the changes that show something first) and
draws the answer with `display.render`; `--format json` prints `{display, data}` as received.

Reads, run at once: `paddock channels` (my channels and my waiting requests), `browse [words]`, `show <slug|link>`,
`topics <slug> [--tree]`, `members <slug> [--topic T]`, `member <slug> @handle`, `requests <slug>`, `invites <slug>`,
`points <slug>`, `profile <slug>`, and the read-only `--preview` of `request` and `leave`. `browse` and `show` add the
channel's approved profile and, without a login, use the public routes; `members` adds each member's points
(`knowledge/channels.py`, which also holds `points` and `profile [approve|reject <slug> <version>]`).

Changes: `request`, `cancel`, `join`, `leave`, `share-existing`, `sharing`, `create`, `edit`, `invite`,
`invites <slug> revoke <id>`, `approve`, `deny`, `remove`, `role`, `connect`. Routine changes go without a confirmation
(shown, then sent; `--said` or the member's terminal, when there, is sent too). The ones
that widen what others see need one, decided before the first request (`confirm.py`: the member's words with
`--said`, or the member at their own terminal): `join` (without one it shows the channel and joins nothing),
`share-existing`, `sharing <slug> auto`, `request --share-profile`.

- Texts other people will read (`--note`, `--description`, `--name`, `--why`) are checked on this Mac before anything
  is sent: lengths, and no secret-looking value (`local/secrets.py`); the server checks them again.
- `join <link>` takes only the code from an invite link (`.../j/<code>`), shows the channel from
  `POST /v1/invites/preview` on the Paddock server this client talks to, and joins only after the confirmation, which
  says what the channel's members will see (`wording.JOIN_VISIBLE`). The link's own host is never contacted and no
  browser is opened. When the member is not logged in, `paddock login` runs first at their terminal; their agent is
  told how to log them in first (the data notice needs their consent).
- `leave` shows the numbers of `leave-preview` (cards that stay in no channel, introductions that are withdrawn) before
  asking. `request` says what the admins will see (`wording.REQUEST_VISIBLE`); `--share-profile` shows the topic
  summary they would see and sends its digest; when the summary changed in between, the server refuses and the new
  summary is shown and confirmed again.
- `create` shows the sentence that the channel description is public to everyone who finds the channel, before asking.
- `invite` (a link) prints the link, its expiry date and uses left, and one line saying the link is all the other
  person needs. `--for-gap` / `--for-question` name the open gap or question it is for (one use unless `--uses`);
  `--note` adds a line the invited person reads, sent only with the member's words.
- Client v0.2.5 (`magnetism.py`): `fit`, `admission start|reply|status|list|decide`, `settings`, `pulse`, `apply`.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shlex
import sys
import uuid
from urllib.parse import urlsplit

from .. import display
from ..inbox.store import clean
from ..local import secrets
from ..wording import (CHANNEL_SHARING_LABELS, INVITE_SEND_LINE, JOIN_VISIBLE, LOGIN_NEEDED, NOTHING_CHANGED,
                       NEED_CONFIRMATION, NOTHING_SENT, REQUEST_VISIBLE, REQUEST_VISIBLE_SUMMARY, ROLE_LABELS)
from .confirm import Confirmation, member_terminal, source_agent

PUBLIC_SENTENCE = ("The channel description is shown to everyone who finds the channel. Paddock operators can hide a "
                   "channel that breaks the rules.")
NAME_MAX = 60
INTRO_MAX = 600
NOTE_MAX = 200
WHY_MAX = 300
USES_MAX = 200
DAYS_MAX = 30
# An invite link's default: 25 uses, 30 days.
USES_DEFAULT = 25
DAYS_DEFAULT = 30
POLICIES = ("open", "request", "invite")
POLICY_LABELS = {"open": "open (anyone can join at once; listed)", "request": "request to join (an admin accepts; listed)",
                 "invite": "invite only (not listed)"}
SLUG = re.compile(r"^[a-z0-9](?:[a-z0-9-]{1,28}[a-z0-9])$")
UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
_LINK_PATH = re.compile(r"^/j/([A-Za-z0-9_-]{1,200})/?$")

MESSAGES = {
    "groups.not_found": "Channel not found (it does not exist, is not listed, or you may not see it).",
    "groups.forbidden": "Only an admin of this channel can do that.",
    "channels.not_found": "Channel not found (it does not exist or is not listed).",
    "groups.invite_unavailable": "This invite cannot be used (expired, revoked, used up, or not a valid link).",
    "groups.slug_taken": "That slug is taken. Pick another one.",
    "groups.create_limit": "You have created as many channels as one person may.",
    "groups.use_join": "This channel is open: join it without a request (`paddock channels join <slug>`).",
    "groups.use_request": "This channel takes join requests: `paddock channels request <slug> --note \"<one line>\"`.",
    "groups.invite_required": "You can rejoin this channel only with an invite.",
    "groups.request_exists": "Your request to this channel is already waiting.",
    "groups.too_many_requests": "You have too many join requests waiting. Try again when one of them is closed.",
    "groups.request_cooldown": "You cannot ask to join this channel again yet.",
    "groups.already_decided": "This request was already accepted or declined.",
    "groups.group_full": "This channel is full.",
    "groups.last_owner": "The last admin (creator) cannot leave, be removed or lose the role.",
    "groups.too_many_invites": ("Too many open invite links. Revoke unused ones from `paddock channels invites <slug>`."),
    "groups.invite_exists": "An invite to this person is already open.",
    "groups.already_connected": "You already have a conversation with this person: continue it in `paddock inbox`.",
    "groups.stale_revision": "The channel changed in the meantime. Run the same command again.",
    "groups.connect_rate_limited": "You have used today's introduction requests. Try again tomorrow.",
    "groups.invite_rate_limited": "You have used today's invites. Try again tomorrow.",
    "groups.handle_required": "Pick a handle first: `paddock profile set --handle <handle>`.",
    "groups.secret_detected": "The server refused it: something looks like a secret value.",
    "confirmation_required": "The server refused it: the change had no confirmation.",
}
KIND_MESSAGES = {
    "no_token": LOGIN_NEEDED,
    "unauthenticated": LOGIN_NEEDED,
    "offline": "Could not reach the Paddock server. Try again later.",
    "unavailable": "The Paddock server cannot answer right now. Try again later.",
    "unknown_result": ("Not known whether the server got it. Check with `paddock channels`, then run it again if "
                       "needed."),
    "redirect": "Stopped: the server tried to send this request to another address.",
    "origin_not_allowed": "The server address cannot be used.",
    "rate_limited": "Too many requests. Try again in a moment.",
    "bad_response": "The server's answer did not have the expected shape.",
}


def _p(text: str = "", err: bool = False) -> None:
    print(text, flush=True, file=sys.stderr if err else sys.stdout)


def error_text(e) -> str:  # noqa: ANN001  api.ApiError
    code = e.message_code or e.reason
    text = MESSAGES.get(code or "")
    if text is None:
        text = KIND_MESSAGES.get(e.kind) or f"The server refused it ({code or e.kind})."
    if code == "groups.request_cooldown" and e.retry_after:
        text += f" (you can ask again after {e.retry_after})"
    return text


def _slug(raw: str) -> str | None:
    value = (raw or "").strip().lstrip("@").lower()
    return value if SLUG.fullmatch(value) else None


def _handle(raw: str) -> str | None:
    return _slug(raw)


def invite_code(raw: str) -> str | None:
    """The code of an invite link (`<scheme>://<host>/j/<code>` or `/j/<code>`), else None. Only the path is used:
    the host is never contacted."""
    text = (raw or "").strip()
    if "://" in text:
        try:
            parts = urlsplit(text)
        except ValueError:
            return None
        if parts.scheme.lower() not in ("https", "http") or parts.query or parts.fragment:
            return None
        path = parts.path
    elif text.startswith("/j/"):
        path = text
    else:
        return None
    m = _LINK_PATH.fullmatch(path)
    return m.group(1) if m else None


def _secret_rules(*texts: str | None) -> list[str]:
    found: set[str] = set()
    for text in texts:
        if text:
            found.update(secrets.scan(text))
    return sorted(found)


def _text(raw: str | None, limit: int, what: str, multiline: bool = False) -> tuple[str | None, str | None]:
    """(cleaned text, None) or (None, why)."""
    value = clean(raw, 100_000, multiline=multiline)
    if not value:
        return None, f"{what} is empty."
    if len(value) > limit:
        return None, f"{what} takes up to {limit} characters (now {len(value)})."
    return value, None


def _quoted(text: str) -> str:
    return "\n".join(f"> {line}" if line else ">" for line in text.split("\n"))


def _key() -> str:
    return str(uuid.uuid4())


def _api():
    from ..api import Api
    return Api()


def _show(doc: dict, fmt: str, before: bool = False) -> None:
    """Draw an answer. `before`: something shown before a change (a preview); with `--format json` it goes to
    standard error, so standard output holds only the change's own answer."""
    if fmt == "json":
        _p(display.dumps(doc), err=before)
        return
    drawn = display.render(doc.get("display") if isinstance(doc, dict) else None)
    _p(drawn or "The answer could not be drawn. `--format json` shows it as received.")


def _data(doc: object) -> dict:
    data = doc.get("data") if isinstance(doc, dict) else None
    return data if isinstance(data, dict) else {}


# ============================================================================================ reads


def _read(args, call) -> int:  # noqa: ANN001
    from ..api import ApiError
    try:
        doc = call(_api())
    except ApiError as e:
        _p(error_text(e))
        return 1
    _show(doc, args.format)
    return 0


def cmd_mine(args) -> int:
    return _read(args, lambda api: api.groups_mine(source_agent()))


def cmd_browse(args) -> int:
    from ..knowledge import channels
    return channels.browse(args, " ".join(args.words).strip() or None)


def cmd_show(args) -> int:
    code = invite_code(args.target)
    if code is not None:
        return _read(args, lambda api: api.invite_preview(code, source_agent()))
    slug = _slug(args.target)
    if slug is None:
        _p("Give a channel slug (for example eval-builders) or an invite link (…/j/<code>). " + NOTHING_SENT)
        return 2
    from ..knowledge import channels
    return channels.show(args, slug)


def _need_slug(raw: str) -> str | None:
    slug = _slug(raw)
    if slug is None:
        _p("A channel slug is 3-30 characters: lowercase letters, digits and -. " + NOTHING_SENT)
    return slug


def cmd_topics(args) -> int:
    slug = _need_slug(args.slug)
    return 2 if slug is None else _read(args, lambda api: api.group_topics(slug, args.tree, source_agent()))


MEMBERS_CURSOR = re.compile(r"[0-2]\.[a-z0-9][a-z0-9-]{0,62}")


def cmd_members(args) -> int:
    """One page of the channel's members (`--limit`, 1-30, default 20 on the server); `--cursor` takes the next page
    the previous one named."""
    from ..api import ApiError
    slug = _need_slug(args.slug)
    topic = clean(args.topic, 100) if args.topic else None
    if slug is None:
        return 2
    cursor = (args.cursor or "").strip() or None
    if cursor is not None and not MEMBERS_CURSOR.fullmatch(cursor):
        _p("--cursor takes the value the previous page printed (Next page). " + NOTHING_SENT)
        return 2
    if args.limit is not None and not 1 <= args.limit <= 30:
        _p("--limit is 1-30. " + NOTHING_SENT)
        return 2
    from ..knowledge.channels import add_points
    try:
        api = _api()
        doc = add_points(api, slug, api.group_members(slug, topic, source_agent(), cursor=cursor, limit=args.limit))
    except ApiError as e:
        _p(error_text(e))
        return 1
    _show(doc, args.format)
    nxt = _data(doc).get("next_cursor")
    if args.format != "json" and isinstance(nxt, str) and MEMBERS_CURSOR.fullmatch(nxt):
        more = [f"paddock channels members {slug}"]
        if topic:
            more.append(f"--topic {shlex.quote(topic)}")
        if args.limit is not None:
            more.append(f"--limit {args.limit}")
        _p(f"Next page: `{' '.join(more)} --cursor {nxt}`")
    return 0


def cmd_member(args) -> int:
    slug, handle = _need_slug(args.slug), _handle(args.handle)
    if slug is None:
        return 2
    if handle is None:
        _p("Give a handle (for example @sam). " + NOTHING_SENT)
        return 2
    return _read(args, lambda api: api.group_member(slug, handle, source_agent()))


def cmd_requests(args) -> int:
    slug = _need_slug(args.slug)
    return 2 if slug is None else _read(args, lambda api: api.group(slug, "requests", source_agent()))


def cmd_invites(args) -> int:
    slug = _need_slug(args.slug)
    if slug is None:
        return 2
    if args.action is None:
        return _read(args, lambda api: api.group(slug, "invites", source_agent()))
    if args.action != "revoke" or not args.invite_id or not UUID.fullmatch(args.invite_id.lower()):
        _p("To revoke an invite: `paddock channels invites <slug> revoke <invite_id>` (ids from "
           "`paddock channels invites <slug>`). " + NOTHING_SENT)
        return 2
    invite_id = args.invite_id.lower()
    return _change(args, slug, "DELETE", f"invites/{invite_id}", {},
                   f"Revoke invite {invite_id} of @{slug}. Nobody can join with it afterwards.", ("revoke",))


# ============================================================================================ changes


def _send(api, conf: Confirmation, method: str, slug: str | None, sub: str, fields: dict, fmt: str) -> int:  # noqa: ANN001
    from ..api import ApiError
    try:
        doc = api.group_write(method, slug, sub, fields, _key(), source_agent(), member_words=conf.words,
                              session_ref=conf.session_ref, confirmed_in_terminal=conf.at_terminal)
    except ApiError as e:
        _p(error_text(e) + ("" if e.kind == "unknown_result" else " " + NOTHING_CHANGED))
        return 1
    _show(doc, fmt)
    return 0


def _change(args, slug: str | None, method: str, sub: str, fields: dict, shown: str, words: tuple[str, str],
            required: bool = False) -> int:
    """A change with nothing to look up first: confirmation (when one is needed or comes), then the one request."""
    conf = Confirmation.open(args, required)
    if conf is None:
        return 2
    with conf:
        if not conf.ask(shown, words):
            return 2
        return _send(_api(), conf, method, slug, sub, fields, args.format)


def cmd_cancel(args) -> int:
    slug = _need_slug(args.slug)
    if slug is None:
        return 2
    return _change(args, slug, "DELETE", "requests/mine", {}, f"Cancel your join request to @{slug}.", ("cancel",))


def cmd_share_existing(args) -> int:
    slug = _need_slug(args.slug)
    if slug is None:
        return 2
    shown = (f"Share your existing cards with @{slug} too. {JOIN_VISIBLE} To undo, leave the channel or take the "
             "cards down.")
    return _change(args, slug, "POST", "share-existing", {}, shown, ("share",), required=True)


def cmd_sharing(args) -> int:
    slug = _need_slug(args.slug)
    if slug is None:
        return 2
    shown = f"Channel sharing for @{slug} -> {CHANNEL_SHARING_LABELS[args.mode]}."
    return _change(args, slug, "PUT", "sharing", {"mode": args.mode}, shown, ("save",), required=args.mode == "auto")


def cmd_remove(args) -> int:
    slug, handle = _need_slug(args.slug), _handle(args.handle)
    if slug is None or handle is None:
        if handle is None and slug is not None:
            _p("Give the handle of the member to remove (for example @sam). " + NOTHING_SENT)
        return 2
    shown = f"Remove @{handle} from @{slug}. They can come back only with an invite."
    return _change(args, slug, "POST", f"members/{handle}/remove", {}, shown, ("remove",))


def cmd_role(args) -> int:
    slug, handle = _need_slug(args.slug), _handle(args.handle)
    if slug is None or handle is None:
        if handle is None and slug is not None:
            _p("Give the handle of the member whose role changes (for example @sam). " + NOTHING_SENT)
        return 2
    shown = f"Make @{handle} {ROLE_LABELS[args.role]} of @{slug}."
    return _change(args, slug, "PUT", f"members/{handle}/role", {"role": args.role}, shown, ("save",))


def cmd_connect(args) -> int:
    slug, handle = _need_slug(args.slug), _handle(args.handle)
    if slug is None:
        return 2
    if handle is None:
        _p("Give the handle of the member you want an introduction to (for example @sam). " + NOTHING_SENT)
        return 2
    why, problem = (None, None) if args.why is None else _text(args.why, WHY_MAX, "--why")
    if args.why is not None and why is None:
        _p(f"{problem} {NOTHING_SENT}")
        return 2
    if not _secret_rule_check(why):
        return 2
    shown = (f"Send an introduction request to @{handle} in @{slug}. "
             + (f"They will see this reason:\n{_quoted(why)}" if why else "No reason given."))
    return _change(args, slug, "POST", "connect", {"handle": handle, **({"why": why} if why else {})}, shown,
                   ("send",))


def _secret_rule_check(*texts: str | None) -> bool:
    rules = _secret_rules(*texts)
    if rules:
        _p(f"Something looks like a secret value ({', '.join(rules)}). Nothing was sent. Leave it out and try again.")
        return False
    return True


def cmd_invite(args) -> int:
    from ..api import ApiError
    slug = _need_slug(args.slug)
    if slug is None:
        return 2
    fields: dict = {}
    if any(getattr(args, k, None) is not None for k in ("note", "for_gap", "for_question")):
        from . import magnetism              # the client v0.2.5 invite context: signed in, strict words
        if not magnetism.signed_in():
            return 1
        why = magnetism.strict_problem(args)
        if why:
            _p(why)
            return 2
    context, why = _invite_context(args)
    if why:
        _p(why)
        return 2
    if args.handle is not None:
        handle = _handle(args.handle)
        if handle is None or args.uses is not None or args.days is not None:
            _p("A handle invite is `paddock channels invite <slug> @handle` only (30 days, one use); --uses and --days "
               "are for links. " + NOTHING_SENT)
            return 2
        fields["invitee_handle"] = handle
        shown = f"Invite @{handle} to @{slug}. The invite goes to their Paddock inbox."
    else:
        if args.uses is not None and not 1 <= args.uses <= USES_MAX or args.days is not None and not 1 <= args.days <= DAYS_MAX:
            _p(f"--uses is 1-{USES_MAX} and --days is 1-{DAYS_MAX}. " + NOTHING_SENT)
            return 2
        # An invite for one gap or question is for one person unless the member says otherwise.
        default_uses = 1 if (context.get("for_gap_id") or context.get("for_question_id")) else USES_DEFAULT
        args.uses = default_uses if args.uses is None else args.uses
        args.days = DAYS_DEFAULT if args.days is None else args.days
        fields["max_uses"] = args.uses
        fields["expires_days"] = args.days
        shown = (f"Make an invite link for @{slug} ({args.days} days, {args.uses} uses). Anyone with the link joins "
                 "without approval. The link is shown only once, in this output.")
    fields.update(context)
    if context.get("for_gap_id"):
        shown += f"\nThe invited person sees which open gap of the channel it is for ({context['for_gap_id']})."
    if context.get("for_question_id"):
        shown += f"\nThe invited person sees the topic of the question it is for ({context['for_question_id']})."
    if context.get("note"):
        shown += "\nThe invited person reads your note, in full:\n" + _quoted(context["note"])
    conf = Confirmation.open(args, required=bool(context.get("note")))
    if conf is None:
        return 2
    with conf:
        if not conf.ask(shown, ("create",)):
            return 2
        api = _api()
        try:
            doc = api.group_write("POST", slug, "invites", fields, _key(), source_agent(), member_words=conf.words,
                                  session_ref=conf.session_ref, confirmed_in_terminal=conf.at_terminal)
        except ApiError as e:
            _p(error_text(e) + ("" if e.kind == "unknown_result" else " " + NOTHING_CHANGED))
            return 1
        data = _data(doc)
        link = data.get("link")
        if args.format == "json" or args.handle is not None or not isinstance(link, str):
            _show(doc, args.format)
            return 0
        _p("\n".join(invite_lines(link, data, args.uses, lambda: _invite_listing(api, slug))))
        return 0


def _invite_context(args) -> tuple[dict, str | None]:  # noqa: ANN001
    """The Mission 14 invite fields: `note` (the inviter's line, checked here; sent only with the member's
    words), and at most one of `for_gap_id` / `for_question_id`. ({fields}, None) or ({}, why)."""
    out: dict = {}
    note = getattr(args, "note", None)
    gap, question = getattr(args, "for_gap", None), getattr(args, "for_question", None)
    if gap is not None and question is not None:
        return {}, "Give at most one of --for-gap and --for-question. " + NOTHING_SENT
    for value, key in ((gap, "for_gap_id"), (question, "for_question_id")):
        if value is not None:
            if not UUID.fullmatch(value.strip().lower()):
                return {}, f"--{key[:-3].replace('_', '-')} takes an id (a UUID, as the inbox hint shows it). " \
                           + NOTHING_SENT
            out[key] = value.strip().lower()
    if note is not None:
        text, why = _text(note, NOTE_MAX, "--note")
        if text is None:
            return {}, f"{why} {NOTHING_SENT}"
        from ..knowledge.commands import local_problems
        if local_problems(text):
            return {}, "Something in --note looks like a secret value. Nothing was sent. Leave it out and try again."
        out["note"] = text
    return out, None


def _invite_listing(api, slug: str) -> dict:  # noqa: ANN001
    return _data(api.group(slug, "invites", source_agent()))


def invite_lines(link: str, data: dict, uses_asked: int | None, listing=None) -> list[str]:  # noqa: ANN001
    """What `channels invite` prints for a new link: the link, its expiry date and uses left, and the one line that
    says the link is all the other person needs. Uses left come from the answer (`max_uses`), else the uses asked for,
    else the open-invites listing (best effort; left out when unknown)."""
    from ..api import ApiError
    link_text = display.plain(link, 600)
    expires = data.get("expires_at")
    day = expires[:10] if isinstance(expires, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", expires[:10]) else None
    left = data.get("max_uses") if isinstance(data.get("max_uses"), int) else uses_asked
    if left is None and listing is not None:
        try:
            invites = listing().get("invites") or []
        except ApiError:
            invites = []
        mine = [i for i in invites if isinstance(i, dict) and i.get("invite_id") == data.get("invite_id")]
        if mine and isinstance(mine[0].get("max_uses"), int) and isinstance(mine[0].get("uses"), int):
            left = mine[0]["max_uses"] - mine[0]["uses"]
    details = [f"expires {day}" if day else None,
               f"{left} use{'' if left == 1 else 's'} left" if isinstance(left, int) and not isinstance(left, bool)
               else None]
    shown = ", ".join(d for d in details if d)
    return [f"Invite link: {link_text}" + (f" ({shown})" if shown else ""), INVITE_SEND_LINE]


def cmd_create(args) -> int:
    slug = None
    if args.slug is not None:           # optional: without one the server makes it from the name
        slug = _slug(args.slug)
        if slug is None:
            _p("--slug is 3-30 characters: lowercase letters, digits and -, starting and ending with a letter or "
               "digit. " + NOTHING_SENT)
            return 2
    name, why = _text(args.name, NAME_MAX, "--name")
    intro, why2 = (None, None) if args.intro is None else _text(args.intro, INTRO_MAX, "--description", multiline=True)
    if name is None or (args.intro is not None and intro is None):
        _p(f"{why or why2} {NOTHING_SENT}")
        return 2
    if not _secret_rule_check(name, intro):
        return 2
    at = f"@{slug}" if slug else "slug made from the name by the server"
    shown = "\n".join([PUBLIC_SENTENCE, "", f"New channel: {name} ({at}) · {POLICY_LABELS[args.policy]}",
                       *(["Channel description, in full:", _quoted(intro)] if intro else ["No description."])])
    fields = {**({"slug": slug} if slug else {}), "name": name, "policy": args.policy,
              **({"intro": intro} if intro else {})}
    return _change(args, None, "POST", "", fields, shown, ("create",))


def cmd_edit(args) -> int:
    from ..api import ApiError
    slug = _need_slug(args.slug)
    if slug is None:
        return 2
    fields: dict = {}
    lines = [f"Change @{slug}:"]
    if args.name is not None:
        name, why = _text(args.name, NAME_MAX, "--name")
        if name is None:
            _p(f"{why} {NOTHING_SENT}")
            return 2
        fields["name"] = name
        lines.append(f"- name: {name}")
    if args.intro is not None:
        intro, why = _text(args.intro, INTRO_MAX, "--description", multiline=True)
        if intro is None:
            _p(f"{why} {NOTHING_SENT}")
            return 2
        fields["intro"] = intro
        lines += [f"- channel description, in full ({PUBLIC_SENTENCE})", _quoted(intro)]
    if args.policy is not None:
        fields["policy"] = args.policy
        lines.append(f"- joining: {POLICY_LABELS[args.policy]}")
    if not fields:
        _p("Give at least one change: --name, --description or --policy. " + NOTHING_SENT)
        return 2
    if not _secret_rule_check(fields.get("name"), fields.get("intro")):
        return 2
    conf = Confirmation.open(args)
    if conf is None:
        return 2
    with conf:
        api = _api()
        try:
            group = api.group(slug, "", source_agent())
        except ApiError as e:
            _p(f"{error_text(e)} {NOTHING_CHANGED}")
            return 1
        revision = _data(group).get("revision")
        if not isinstance(revision, int) or isinstance(revision, bool) or revision < 1:
            _p("You are not an admin who can change this channel (the channel view had no revision to change). "
               + NOTHING_SENT)
            return 1
        if not conf.ask("\n".join(lines), ("save",)):
            return 2
        return _send(api, conf, "PATCH", slug, "", {"expected_revision": revision, **fields}, args.format)


def cmd_decide(args) -> int:
    from ..api import ApiError
    slug = _need_slug(args.slug)
    if slug is None:
        return 2
    who = (args.who or "").strip().lower()
    request_id = who if UUID.fullmatch(who) else None
    handle = None if request_id else _handle(who)
    if request_id is None and handle is None:
        _p("Give whose request it is: a handle (for example @sam) or a request id. " + NOTHING_SENT)
        return 2
    decision = "approve" if args.groups_cmd == "approve" else "deny"
    conf = Confirmation.open(args)
    if conf is None:
        return 2
    with conf:
        api = _api()
        if request_id is None:
            try:
                listing = api.group(slug, "requests", source_agent())
            except ApiError as e:
                _p(f"{error_text(e)} {NOTHING_CHANGED}")
                return 1
            found = [r for r in _data(listing).get("requests") or [] if isinstance(r, dict) and r.get("handle") == handle]
            rid = found[0].get("request_id") if len(found) == 1 else None
            if not isinstance(rid, str) or not UUID.fullmatch(rid):
                _p(f"@{handle} has no waiting request to @{slug}. Check with `paddock channels requests {slug}`. "
                   + NOTHING_SENT)
                return 1
            request_id = rid
        who_text = f"@{handle}" if handle else f"request {request_id}"
        shown = (f"Accept the join request of {who_text} to @{slug}. They become a member at once."
                 if decision == "approve" else
                 f"Decline the join request of {who_text} to @{slug}. They are told only that the request is closed.")
        words = ("accept",) if decision == "approve" else ("decline",)
        if not conf.ask(shown, words):
            return 2
        return _send(api, conf, "POST", slug, f"requests/{request_id}/decide", {"decision": decision}, args.format)


def cmd_leave(args) -> int:
    from ..api import ApiError
    slug = _need_slug(args.slug)
    if slug is None:
        return 2
    if args.preview:
        return _read(args, lambda api: api.group(slug, "leave-preview", source_agent()))
    conf = Confirmation.open(args)
    if conf is None:
        return 2
    with conf:
        api = _api()
        try:
            preview = api.group(slug, "leave-preview", source_agent())
        except ApiError as e:
            _p(f"{error_text(e)} {NOTHING_CHANGED}")
            return 1
        _show(preview, args.format, before=True)
        data = _data(preview)
        numbers = [data.get(k) for k in ("cards_only_here", "cards_shared_here", "pending_intros")]
        if not all(isinstance(n, int) and not isinstance(n, bool) and n >= 0 for n in numbers):
            _p("Stopped: the server did not give the numbers to show before leaving. " + NOTHING_SENT)
            return 1
        only, shared, intros = numbers
        shown = (f"Leave @{slug}. Your {shared} card(s) shared here stop being used here; {only} of them are then in "
                 f"no channel (only you see them). {intros} waiting introduction(s) through this channel are "
                 "withdrawn. Conversations you already have stay.")
        if not conf.ask(shown, ("leave",)):
            return 2
        return _send(api, conf, "POST", slug, "leave", {}, args.format)


def _ensure_login(conf: Confirmation) -> bool:
    """True when a Paddock login is there (or was just made at the member's terminal)."""
    api = _api()
    if api.current_token_fp() is not None:
        return True
    if conf.terminal is None:
        _p(f"{LOGIN_NEEDED} Then run the same `paddock channels join` command again. {NOTHING_SENT}")
        return False
    _p("A Paddock login is needed first. Starting the login.")
    from .. import cli
    rc = cli.main(["login"])
    if rc != 0 or _api().current_token_fp() is None:
        _p("The login did not finish, so you did not join. Run the same command again after logging in.")
        return False
    return True


def cmd_join(args) -> int:
    from ..api import ApiError
    code = invite_code(args.target)
    slug = None if code is not None else _slug(args.target)
    if code is None and slug is None:
        _p("Give an invite link (…/j/<code>) or a channel slug. " + NOTHING_SENT)
        return 2
    if getattr(args, "said", None) is None:
        term = member_terminal()
        if term is None:
            return _join_preview_only(args, code, slug)
        term.close()
    conf = Confirmation.open(args, required=True)
    if conf is None:
        return 2
    with conf:
        if not _ensure_login(conf):
            return 1
        api = _api()
        try:
            preview = api.invite_preview(code, source_agent()) if code else api.group(slug, "", source_agent())
        except ApiError as e:
            _p(f"{error_text(e)} {NOTHING_CHANGED}")
            return 1
        _show(preview, args.format, before=True)
        data = _data(preview)
        target = data.get("slug") if code else slug
        if not isinstance(target, str) or not SLUG.fullmatch(target):
            _p("Stopped: the server did not say which channel to join. " + NOTHING_SENT)
            return 1
        if isinstance(data.get("role"), str):
            _p(f"You are already a member of @{target}. " + NOTHING_SENT)
            return 0
        shown = f"Join @{target}. {JOIN_VISIBLE}"
        if not conf.ask(shown, ("join",)):
            return 2
        return _send(api, conf, "POST", target, "join", {"invite_code": code} if code else {}, args.format)


def _join_preview_only(args, code: str | None, slug: str | None) -> int:
    """`join` without the member's words and without their terminal: show the channel and what its members would see,
    join nothing (reads only)."""
    from ..api import ApiError
    api = _api()
    if api.current_token_fp() is None:
        _p(f"{LOGIN_NEEDED} {NOTHING_SENT}")
        return 1
    try:
        preview = api.invite_preview(code, source_agent()) if code else api.group(slug, "", source_agent())
    except ApiError as e:
        _p(f"{error_text(e)} {NOTHING_CHANGED}")
        return 1
    _show(preview, args.format)
    data = _data(preview)
    target = data.get("slug") if code else slug
    if isinstance(data.get("role"), str) and isinstance(target, str):
        _p(f"You are already a member of @{target}.")
        return 0
    _p(f"If you join: {JOIN_VISIBLE}")
    _p(NEED_CONFIRMATION)
    return 2


def request_visible(share_profile: bool) -> str:
    """Who sees what when the member asks to join (the server says the same sentence)."""
    return REQUEST_VISIBLE + (REQUEST_VISIBLE_SUMMARY if share_profile else "")


def cmd_request(args) -> int:
    from ..api import ApiError
    slug = _need_slug(args.slug)
    if slug is None:
        return 2
    note = None
    if args.note is not None:
        note, why = _text(args.note, NOTE_MAX, "--note")
        if note is None:
            _p(f"{why} Leave --note out to send no note. {NOTHING_SENT}")
            return 2
        if not _secret_rule_check(note):
            return 2
    if args.preview:
        if not args.share_profile:
            _p(request_visible(False) + (f"\nRequest note:\n{_quoted(note)}" if note else ""))
            return 0
        try:
            preview = _api().group(slug, "request-preview", source_agent())
        except ApiError as e:
            _p(error_text(e))
            return 1
        checked = verified_summary(preview)
        if checked is None:
            _p(SUMMARY_UNVERIFIED + " " + NOTHING_SENT)
            return 1
        lines, digest = checked
        _show(preview, args.format)
        if args.format != "json":
            _p("\n".join(lines))
            _p(request_visible(True))
            _p(f"summary_digest: {digest}")
            _p("(Show this whole summary to the member. Only when they ask in this conversation to send the request: "
               f"`paddock channels request {slug} --note \"<note>\" --share-profile --summary-digest {digest} "
               "--said \"<the member's words>\"`.)")
        return 0
    if args.summary_digest is not None and not args.share_profile:
        _p("--summary-digest goes only with --share-profile. " + NOTHING_SENT)
        return 2
    if args.share_profile and args.said is not None and not (
            args.summary_digest and re.fullmatch(r"[0-9a-f]{16}", args.summary_digest)):
        _p("To send your topic summary too, first show the member the summary of `paddock channels request <slug> "
           "--share-profile --preview` unchanged, then give its summary_digest with --summary-digest. " + NOTHING_SENT)
        return 2
    conf = Confirmation.open(args, required=bool(args.share_profile))
    if conf is None:
        return 2
    with conf:
        api = _api()
        digest = args.summary_digest
        if args.share_profile and conf.terminal is not None:
            try:
                preview = api.group(slug, "request-preview", source_agent())
            except ApiError as e:
                _p(f"{error_text(e)} {NOTHING_CHANGED}")
                return 1
            checked = verified_summary(preview)
            if checked is None:
                _p(SUMMARY_UNVERIFIED + " " + NOTHING_SENT)
                return 1
            lines, digest = checked
            conf.show("\n".join(lines))
        base = (f"Ask to join @{slug}. {request_visible(bool(args.share_profile))}"
                + (f"\nRequest note:\n{_quoted(note)}" if note else "\nNo request note."))
        if not conf.ask(base, ("send",)):
            return 2
        for _attempt in range(3):
            fields = {"share_profile": bool(args.share_profile), **({"note": note} if note else {})}
            if args.share_profile:
                fields["summary_digest"] = digest
            try:
                doc = api.group_write("POST", slug, "requests", fields, _key(), source_agent(),
                                      member_words=conf.words, session_ref=conf.session_ref,
                                      confirmed_in_terminal=conf.at_terminal)
            except ApiError as e:
                if e.message_code != "groups.summary_changed":
                    _p(error_text(e) + ("" if e.kind == "unknown_result" else " " + NOTHING_CHANGED))
                    return 1
                checked = verified_summary(e.preview)
                if checked is None or (e.summary_digest is not None and e.summary_digest != checked[1]):
                    _p("The topic summary the admins would see changed in the meantime, and the new summary did not "
                       f"come in full. Check again with `paddock channels request {slug} --share-profile --preview`. "
                       f"{NOTHING_CHANGED}")
                    return 1
                lines, new = checked
                _p("The topic summary the admins would see changed in the meantime.")
                if conf.terminal is None:
                    _p("\n".join(lines))
                    _p("Show the whole new summary to the member, ask again, then run it again with "
                       f"--summary-digest {new}. {NOTHING_CHANGED}")
                    return 1
                conf.show("\n".join(lines))
                if not conf.ask("Send the request with this new summary?", ("send",)):
                    return 2
                digest = new
                continue
            _show(doc, args.format)
            return 0
        _p("Stopped: the topic summary kept changing. Try again in a moment. " + NOTHING_CHANGED)
        return 1


SUMMARY_AXES = (("building", "building"), ("exploring", "exploring"), ("looking_for", "looking for"),
                ("can_help_with", "can help with"), ("solved", "solved"))
SUMMARY_UNVERIFIED = "Stopped: the topic summary from the server does not match its digest (or there is no summary)."


def verified_summary(doc: object) -> tuple[list[str], str] | None:
    """(every line of the topic summary the admins would see, its digest) when the digest is the SHA-256 prefix of the
    summary's canonical JSON (the same rule the server uses), else None: what the member confirms is then exactly
    what the digest covers, shown in full (never cut to a display limit)."""
    data = _data(doc)
    summary, digest = data.get("summary"), data.get("summary_digest")
    if not isinstance(summary, dict) or not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{16}", digest):
        return None
    if set(summary) != {key for key, _ in SUMMARY_AXES}:
        return None
    canonical = json.dumps(summary, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    if hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16] != digest:
        return None
    lines = ["The whole topic summary the admins would see (exactly what summary_digest covers):"]
    for key, label in SUMMARY_AXES:
        topics = summary[key]
        if not isinstance(topics, list) or not all(isinstance(t, dict) and isinstance(t.get("name"), str)
                                                    for t in topics):
            return None
        names = [display.plain(t["name"], 200) for t in topics]
        lines.append(f"- {label}: {', '.join(names) if names else 'none'}")
    return lines, digest


# ============================================================================================ parser


def _points(args) -> int:
    from ..knowledge import channels
    return channels.cmd_points(args)


def _profile(args) -> int:
    from ..knowledge import channels
    return channels.cmd_profile(args)


def cmd_groups(args) -> int:
    handlers = {None: cmd_mine, "browse": cmd_browse, "show": cmd_show, "topics": cmd_topics, "members": cmd_members,
                "member": cmd_member, "request": cmd_request, "cancel": cmd_cancel, "join": cmd_join,
                "leave": cmd_leave, "share-existing": cmd_share_existing, "sharing": cmd_sharing,
                "create": cmd_create, "edit": cmd_edit, "invite": cmd_invite, "invites": cmd_invites,
                "requests": cmd_requests, "approve": cmd_decide, "deny": cmd_decide, "remove": cmd_remove,
                "role": cmd_role, "connect": cmd_connect, "points": _points, "profile": _profile,
                "fit": _fit, "admission": _magnetism("cmd_admission"), "settings": _magnetism("cmd_settings"),
                "pulse": _magnetism("cmd_pulse"), "apply": _magnetism("cmd_apply")}
    return handlers[getattr(args, "groups_cmd", None)](args)


def _fit(args) -> int:
    slug = _need_slug(args.slug)
    if slug is None:
        return 2
    from ..resonance import commands as resonance
    return resonance.fit(args, slug)


def _magnetism(name: str):  # noqa: ANN202
    def run(args) -> int:
        from . import magnetism
        if not magnetism.signed_in():      # before any local record, terminal or Keychain read
            return 1
        return getattr(magnetism, name)(args)
    return run


def register(sub) -> None:
    fmt = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    fmt.add_argument("--format", choices=["markdown", "json"], default="markdown")
    said = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    said.add_argument("--said", help="the member's own words from this conversation asking for this, verbatim (lets "
                                     "their agent run it; sent with the request)")
    said.add_argument("--session", help="the agent session reference (default: from the agent's environment)")
    write = [fmt, said]

    g = sub.add_parser("channels", allow_abbrev=False, parents=[fmt],
                       help="your Paddock channels: find, look at, join, ask to join, leave, manage")
    gs = g.add_subparsers(dest="groups_cmd", metavar="<subcommand>")
    p = gs.add_parser("browse", allow_abbrev=False, parents=[fmt], help="find listed channels")
    p.add_argument("words", nargs="*")
    p.add_argument("--cursor")
    p = gs.add_parser("show", allow_abbrev=False, parents=[fmt], help="a channel (or the channel an invite link opens)")
    p.add_argument("target", metavar="<slug|link>")
    p = gs.add_parser("topics", allow_abbrev=False, parents=[fmt], help="a channel's topic map")
    p.add_argument("slug")
    p.add_argument("--tree", action="store_true")
    p = gs.add_parser("members", allow_abbrev=False, parents=[fmt], help="a channel's members, one page at a time "
                                                                          "(members only)")
    p.add_argument("slug")
    p.add_argument("--topic")
    p.add_argument("--cursor", help="the next page, as the previous page printed it")
    p.add_argument("--limit", type=int, help="members per page, 1-30 (default 20)")
    p = gs.add_parser("member", allow_abbrev=False, parents=[fmt], help="one member's topic profile (members only)")
    p.add_argument("slug")
    p.add_argument("handle", metavar="@handle")
    p = gs.add_parser("request", allow_abbrev=False, parents=write, help="ask to join a channel")
    p.add_argument("slug")
    p.add_argument("--note", help="one line the channel's admins read (up to 200 characters)")
    p.add_argument("--share-profile", action="store_true", help="also show the admins your topic summary")
    p.add_argument("--summary-digest", help="the summary_digest of the summary the member saw (--preview)")
    p.add_argument("--preview", action="store_true", help="show what the admins would see; send nothing")
    p = gs.add_parser("cancel", allow_abbrev=False, parents=write, help="cancel your waiting join request")
    p.add_argument("slug")
    p = gs.add_parser("join", allow_abbrev=False, parents=write,
                      help="join with an invite link, a handle invite or an open channel (shows the channel first)")
    p.add_argument("target", metavar="<link|slug>")
    p = gs.add_parser("leave", allow_abbrev=False, parents=write, help="leave a channel (shows what changes first)")
    p.add_argument("slug")
    p.add_argument("--preview", action="store_true", help="show what leaving would change; leave nothing")
    p = gs.add_parser("share-existing", allow_abbrev=False, parents=write,
                      help="share your existing cards with a channel too")
    p.add_argument("slug")
    p = gs.add_parser("sharing", allow_abbrev=False, parents=write,
                      help="channel sharing: share new cards here automatically (auto), ask each time (ask) or no (off)")
    p.add_argument("slug")
    p.add_argument("mode", choices=["auto", "ask", "off"])
    p = gs.add_parser("create", allow_abbrev=False, parents=write, help="create a channel")
    p.add_argument("--slug", help="optional: 3-30 lowercase letters, digits and - (default: made from the name)")
    p.add_argument("--name", required=True)
    p.add_argument("--description", dest="intro",
                   help="optional: the channel description, one paragraph, public to everyone who finds the channel")
    p.add_argument("--policy", choices=list(POLICIES), default="request")
    p = gs.add_parser("edit", allow_abbrev=False, parents=write,
                      help="change a channel's name, description or joining policy (admins)")
    p.add_argument("slug")
    p.add_argument("--name")
    p.add_argument("--description", dest="intro")
    p.add_argument("--policy", choices=list(POLICIES))
    p = gs.add_parser("invite", allow_abbrev=False, parents=write,
                      help="make an invite link, or invite a member by handle (admins)")
    p.add_argument("slug")
    p.add_argument("handle", nargs="?", metavar="@handle")
    p.add_argument("--uses", type=int)
    p.add_argument("--days", type=int)
    p.add_argument("--note", help="optional: one line the invited person reads (up to 200 characters; needs the "
                                  "member's words)")
    p.add_argument("--for-gap", help="optional: the open gap of the channel this invite is for (default: one use)")
    p.add_argument("--for-question", help="optional: the channel question this invite is for (default: one use)")
    p = gs.add_parser("invites", allow_abbrev=False, parents=write,
                      help="open invites; `revoke <id>` takes one back (admins)")
    p.add_argument("slug")
    p.add_argument("action", nargs="?", choices=["revoke"])
    p.add_argument("invite_id", nargs="?")
    p = gs.add_parser("requests", allow_abbrev=False, parents=[fmt], help="waiting join requests (admins)")
    p.add_argument("slug")
    for name, text in (("approve", "accept a join request (admins)"), ("deny", "decline a join request (admins)")):
        p = gs.add_parser(name, allow_abbrev=False, parents=write, help=text)
        p.add_argument("slug")
        p.add_argument("who", metavar="<@handle|request_id>")
    p = gs.add_parser("remove", allow_abbrev=False, parents=write, help="remove a member (admins)")
    p.add_argument("slug")
    p.add_argument("handle", metavar="@handle")
    p = gs.add_parser("role", allow_abbrev=False, parents=write, help="make a member admin or member (admin (creator))")
    p.add_argument("slug")
    p.add_argument("handle", metavar="@handle")
    p.add_argument("role", choices=["admin", "member"])
    p = gs.add_parser("connect", allow_abbrev=False, parents=write,
                      help="send an introduction request to a member of your channel")
    p.add_argument("slug")
    p.add_argument("handle", metavar="@handle")
    p.add_argument("--why", help="optional: why you want to talk (up to 300 characters; they read it)")
    p = gs.add_parser("points", allow_abbrev=False, parents=[fmt],
                      help="how members' cards and answers were used in a channel (members only)")
    p.add_argument("slug")
    p.add_argument("--window", choices=["30d", "all"], default="30d")
    p = gs.add_parser("profile", allow_abbrev=False, parents=write,
                      help="a channel's profile; (admins) `approve|reject <slug> <version>` decides a proposed version")
    p.add_argument("target", nargs="+", metavar="<slug> | approve <slug> <version> | reject <slug> <version>")
    p = gs.add_parser("fit", allow_abbrev=False, parents=[fmt],
                      help="what a listed channel offers next to your own cards, and a join note draft (sends nothing)")
    p.add_argument("slug")
    p = gs.add_parser("admission", allow_abbrev=False,
                      help="ask to join with a short interview (start, reply, status); admins: list, decide")
    asub = p.add_subparsers(dest="admission_cmd", metavar="<start|reply|status|list|decide>", required=True)
    a = asub.add_parser("start", allow_abbrev=False, parents=write,
                        help="start the interview (the claim becomes your first card if you are admitted)")
    a.add_argument("slug")
    a.add_argument("--claim", required=True, help="one line about your real work (up to 280 characters; your first "
                                                  "card in the channel if you are admitted)")
    a.add_argument("--note", help="optional: one line the admins read (up to 200 characters)")
    a.add_argument("--share-profile", action="store_true", help="also show the admins your topic summary")
    a.add_argument("--summary-digest", help="the summary_digest of the summary the member saw (request --preview)")
    a.add_argument("--bootstrap-summary", help="optional: your profile summary (up to 1200 characters)")
    a.add_argument("--ref", action="append", help="optional: a public link to your work (up to 3; never opened)")
    a = asub.add_parser("reply", allow_abbrev=False, parents=write, help="answer the waiting interview question")
    a.add_argument("slug")
    a.add_argument("interview_id", nargs="?", help="default: the interview started on this Mac")
    a.add_argument("--answer", required=True, help="the member's answer, from their real work (up to 1200 characters)")
    a = asub.add_parser("status", allow_abbrev=False, parents=[fmt],
                        help="where the interview stands, and the waiting question (to resume)")
    a.add_argument("slug")
    a.add_argument("interview_id", nargs="?", help="default: the interview started on this Mac")
    a = asub.add_parser("list", allow_abbrev=False, parents=[fmt], help="(admins) interviews to review, held or admitted")
    a.add_argument("slug")
    a.add_argument("--state", choices=["review", "held", "admitted"], default="review")
    a = asub.add_parser("decide", allow_abbrev=False, parents=write,
                        help="(admins) approve or deny an applicant, or revoke an automatic admission")
    a.add_argument("slug")
    a.add_argument("interview_id")
    a.add_argument("decision", choices=["approve", "deny", "revoke"])
    p = gs.add_parser("settings", allow_abbrev=False, parents=write,
                      help="(admins) whether members can invite, and the interview for people who ask to join")
    p.add_argument("slug")
    p.add_argument("--members-can-invite", choices=["on", "off"])
    p.add_argument("--interview", choices=["auto", "admin", "off"])
    p = gs.add_parser("pulse", allow_abbrev=False, parents=write, help="the channel's weekly Frontier Pulse: on or off")
    p.add_argument("slug")
    p.add_argument("state", choices=["on", "off"])
    p = gs.add_parser("apply", allow_abbrev=False, parents=write,
                      help="answer a listed channel's open question or need as a way in (Answer-as-Application)")
    p.add_argument("slug")
    p.add_argument("--gap", required=True, help="the open frontier's gap id (from `channels fit` or `radar`)")
    p.add_argument("--answer", help="the member's answer, from their real work (up to 2000 characters)")
    p.add_argument("--card", help="an answer card already sent (to apply with it once it is checked)")
    g.set_defaults(func=cmd_groups)
