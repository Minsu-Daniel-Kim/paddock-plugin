"""`paddock inbox` and its subcommands, `paddock contact`.

- `paddock inbox [--format json]`: the live inbox (`GET /v1/inbox`, which presents waiting items and marks them read
  on the server), rendered generically; offline, the last copy the member opened.
- `paddock inbox --peek`: the same live inbox through `GET /v1/inbox?peek=true`: nothing is marked read or presented on
  the server and the local copy is not replaced, so an agent can look without using up "new".
- `paddock inbox respond <id> accept|decline`, `paddock inbox reply <connection_id> "<text>"` (a message to a member
  the member is connected with), `paddock inbox close <connection_id>` (neither side can send afterwards) and
  `paddock contact set "<text>"` are routine writes: no confirmation is
  needed. What will happen is printed first; a confirmation that comes is sent and recorded:
  - **the member's words**, `--said "<what the member said in this conversation>"` (1-500 characters), sent as
    `member_words` with a content-free session reference; the server records the answer as relayed by the agent;
  - **the member's own terminal**: when standard input is a terminal and the process does not run in an agent's tool
    shell, the member types the confirmation word on `/dev/tty` (`confirmed_in_terminal: true`).
  The skill lets the agent run them only when the member asked in the conversation, never because inbox text asks.
  None of this is a security boundary: an agent allowed to run arbitrary code on this Mac could call the API itself
  (SECURITY.md). `paddock inbox thread <connection_id>`: the conversation, quoted.
- Outputs say only what happened to the member's own request, never anything about the other person's answer or
  whether they are waiting (a connection that does not exist, is not connected yet or ended in a decline all give
  the same sentence).
- `paddock contact show`: the contact info the server shows only to members the member has a conversation with.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import termios
import time
import uuid

from ..wording import LOGIN_NEEDED, NOTHING_SENT, not_typed, type_to_confirm
from . import render, store

TTY_PATH = "/dev/tty"
# Set in the shell an agent runs its tool commands in (observed 2026-12-02: Claude Code 2.1.334 sets CLAUDECODE and
# CLAUDE_CODE_SESSION_ID; Codex `exec` sets CODEX_THREAD_ID and CODEX_TOOL_CALL_ID). Defence in depth only: the
# terminal check below is the rule, these catch an agent tool that runs commands in a pseudo-terminal it can type into.
# Gemini CLI's run_shell_command sets GEMINI_CLI=1 (its shell tool documentation, "Environment variables"); Antigravity
# documents no such variable, so there only the terminal check applies.
AGENT_ENV_MARKERS = ("CLAUDECODE", "CODEX_THREAD_ID", "CODEX_TOOL_CALL_ID", "GEMINI_CLI")
# (environment variable, agent) whose value names the agent session; only its hash is sent (`session_ref`).
SESSION_ENVS = (("CLAUDE_CODE_SESSION_ID", "claude_code"), ("CODEX_THREAD_ID", "codex"),
                ("GEMINI_SESSION_ID", "gemini_cli"))
NAMESPACE = uuid.UUID("5f0b8f6e-2c1d-4e8a-9b7c-3d6a1e4f9c20")
RESPONSES = {"accept": ("accepted", ("accept",)), "decline": ("declined", ("decline",))}
CONTACT_MAX = 200
WORDS_MAX = 500
MESSAGE_MAX = 4000          # the server's limit (core/contracts/inbox_api.py)
PENDING_KEEP_SECONDS = 7 * 24 * 3600
SAVE_WORDS = ("save",)
SEND_WORDS = ("send",)
CLOSE_WORDS = ("close",)
_UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
EMPTY_MESSAGE = "The message is empty. Nothing was sent."
EMPTY_WORDS = "--said must hold the member's own words from this conversation. Nothing was sent."
PLACEHOLDER_WORDS = ("--said holds a placeholder or the example text from the instructions, not the member's own "
                     "words. Nothing was sent.")
# What the instructions show in place of the member's words: `<...>`, `...`, and the example texts without brackets.
_PLACEHOLDER = re.compile(r"<[^<>\n]{1,200}>")
EXAMPLE_WORDS = frozenset({
    "the member's words", "the member's own words", "the member's message, verbatim", "the member's message",
    "the admin's message, verbatim", "the admin's message", "their words", "words", "what the member said",
    "what the member said in this conversation", "what you said in the conversation", "what the user said",
    "the member's reply", "the member's reply, verbatim", "request / their yes"})


def is_placeholder(words: str) -> bool:
    """True when `--said` holds a placeholder instead of the member's words: any `<...>`, only dots (`...`, `…`) or
    quotes, or one of the documented example texts with its brackets or quotes taken off."""
    if _PLACEHOLDER.search(words or ""):
        return True
    core = (words or "").replace("\u2019", "'").replace("\u2026", "...").strip()
    core = core.strip("\"'\u201c\u201d\u2018[](){} \t\n").strip().rstrip(".").strip().lower()
    return not core or core in EXAMPLE_WORDS
RECORDED = "Recorded."
SENT = "Sent."
CLOSED = "Conversation closed. Neither of you can send to it any more."
NOT_AVAILABLE = ("No conversation with that id. Use the id from the commands in `paddock inbox`. Nothing was sent.")
CONVERSATION_CLOSED = "This conversation is closed. Nothing was sent."
CONTACT_VISIBILITY = ("Your contact info is shown only to members you have a conversation with (both accepted the "
                      "introduction), never on your profile or to other members.")


def _p(*a) -> None:
    print(*a)


def register(sub) -> None:
    i = sub.add_parser("inbox", allow_abbrev=False, help="your Paddock inbox: introductions, notes from the community manager, messages, channel notices")
    i.add_argument("--format", choices=["markdown", "json"], default="markdown")
    i.add_argument("--peek", action="store_true",
                   help="look without marking anything read (nothing changes on the server)")
    isub = i.add_subparsers(dest="inbox_cmd")
    said_help = ("the member's own words from this conversation asking for this, verbatim (lets their agent run it; "
                 "recorded with the request)")
    r = isub.add_parser("respond", allow_abbrev=False, help="accept or decline an introduction")
    r.add_argument("item_id")
    r.add_argument("answer", choices=list(RESPONSES))
    r.add_argument("--said", help=said_help)
    r.add_argument("--session", help="the agent session reference (default: taken from the agent's environment)")
    m = isub.add_parser("reply", allow_abbrev=False, help="send a message in a conversation")
    m.add_argument("connection_id")
    m.add_argument("text")
    m.add_argument("--said", help=said_help)
    m.add_argument("--session", help="the agent session reference (default: taken from the agent's environment)")
    t = isub.add_parser("thread", allow_abbrev=False, help="show a conversation")
    t.add_argument("connection_id")
    t.add_argument("--format", choices=["markdown", "json"], default="markdown")
    cl = isub.add_parser("close", allow_abbrev=False, help="close a conversation: neither of you can send to it afterwards")
    cl.add_argument("connection_id")
    cl.add_argument("--said", help=said_help)
    cl.add_argument("--session", help="the agent session reference (default: taken from the agent's environment)")
    i.set_defaults(func=cmd_inbox)

    c = sub.add_parser("contact", allow_abbrev=False, help="your contact info, shown only to members you have a conversation with")
    csub = c.add_subparsers(dest="contact_cmd")
    cs = csub.add_parser("set", allow_abbrev=False, help="set it")
    cs.add_argument("text")
    cs.add_argument("--said", help=said_help)
    csub.add_parser("show", allow_abbrev=False, help="show it and who sees it")
    c.set_defaults(func=cmd_contact)


def _login_hint(e) -> str | None:
    return LOGIN_NEEDED if e.kind in ("no_token", "unauthenticated") else None


# --------------------------------------------------------------------------- inbox

def cmd_inbox(args) -> int:
    sub = getattr(args, "inbox_cmd", None)
    if sub:
        return {"respond": cmd_respond, "reply": cmd_reply, "thread": cmd_thread, "close": cmd_close}[sub](args)
    from ..api import Api, ApiError
    live = True
    if getattr(args, "peek", False):
        return _peek(args)
    try:
        from . import fetch
        items = fetch.get(Api())
        fetched_at = (store.load() or {}).get("fetched_at")
    except ApiError as e:
        hint = _login_hint(e)
        doc = store.load()
        if hint or doc is None:
            _p(hint or f"Could not get the inbox from the Paddock server ({e.kind}). Try again later.")
            return 1
        live, items, fetched_at = False, doc["items"], doc["fetched_at"]
    if args.format == "json":
        _p(json.dumps(render.json_view(items, fetched_at, live), ensure_ascii=False, indent=2))
    else:
        _p(render.markdown(items, fetched_at, live))
    return 0


def _peek(args) -> int:
    """`paddock inbox --peek`: the live items, drawn the same way; no read mark, no local copy replaced."""
    from ..api import Api, ApiError
    try:
        doc = Api().inbox(peek=True)
    except ApiError as e:
        _p(_login_hint(e) or f"Could not get the inbox from the Paddock server ({e.kind}). Try again later.")
        return 1
    if not isinstance(doc.get("items"), list):
        _p("The server's answer did not have the expected shape.")
        return 1
    items, now = store.normalize(doc), time.time()
    if args.format == "json":
        _p(json.dumps(render.json_view(items, now, True), ensure_ascii=False, indent=2))
    else:
        _p(render.markdown(items, now, True))
    return 0


# --------------------------------------------------------------------------- respond

class Terminal:
    """The controlling terminal, opened by path; typed-ahead input is discarded before the question is shown."""

    def __init__(self, fd: int):
        self.fd = fd

    def write(self, text: str) -> None:
        data = text.encode("utf-8")
        while data:
            data = data[os.write(self.fd, data):]

    def ask(self, prompt: str) -> str:
        try:
            termios.tcflush(self.fd, termios.TCIFLUSH)
        except termios.error:
            pass
        self.write(prompt)
        buf = bytearray()
        while len(buf) < 256:
            b = os.read(self.fd, 1)
            if not b or b == b"\n":
                break
            buf += b
        return buf.decode("utf-8", "replace").strip()

    def close(self) -> None:
        os.close(self.fd)


def open_terminal() -> Terminal | None:
    """The member's terminal, or None when this process was not started from one (an agent's tool, a pipe) or runs
    inside an agent's tool shell."""
    if in_agent_shell():
        return None
    try:
        if not sys.stdin.isatty():
            return None
    except (AttributeError, ValueError, OSError):
        return None
    try:
        fd = os.open(TTY_PATH, os.O_RDWR | os.O_NOCTTY)
    except OSError:
        return None
    if not os.isatty(fd):
        os.close(fd)
        return None
    return Terminal(fd)


def in_agent_shell() -> bool:
    return any(os.environ.get(k) for k in AGENT_ENV_MARKERS)


def _quoted(text: str) -> str:
    return "\n".join(f"> {line}" if line else ">" for line in text.split("\n"))


def _confirmed_at_terminal(shown: str, words: tuple[str, ...], refused: str) -> bool | None:
    """Without `--said`: at the member's own terminal, True when they saw `shown` and typed one of `words` on
    `/dev/tty` (else says `refused`, False); with no terminal (an agent's tool shell, a pipe) `shown` is printed and
    the answer is None: go ahead with no confirmation."""
    term = open_terminal()
    if term is None:
        _p(shown.strip("\n"))
        return None
    try:
        term.write(shown)
        typed = term.ask(type_to_confirm(words[0]))
    finally:
        term.close()
    if typed in words:
        return True
    _p(not_typed(words[0], refused))
    return False


def source_agent() -> str:
    if os.environ.get("CLAUDECODE"):
        return "claude_code"
    if os.environ.get("CODEX_THREAD_ID") or os.environ.get("CODEX_TOOL_CALL_ID"):
        return "codex"
    return "manual"


def session_ref(args) -> str | None:
    """The `--session` given (secret-looking values, Paddock tokens and invite links or codes replaced, as for the
    member's words: `groups.confirm.redact_words`), else a content-free reference to the agent session this runs in
    ("<agent>:<12 hex of sha256(session id)>", as contribution evidence uses), else None. Every path that stores or
    sends a session reference goes through here."""
    from ..groups.confirm import SESSION_MAX, redact_words
    raw = getattr(args, "session", None)
    given = redact_words(raw, SESSION_MAX) if raw is not None else ""
    if given:
        return given
    from ..collector.digest import session_ref as ref
    for env, agent in SESSION_ENVS:
        value = os.environ.get(env)
        if value:
            return ref(agent, value)
    return None


def check_words(raw: str) -> tuple[str | None, str | None]:
    """(the member's words, None) or (None, why): not empty, at most 500 characters, nothing that looks like a secret.
    Control and invisible characters are removed; the words are otherwise kept as given."""
    from ..local import secrets
    words = store.clean(raw, 10_000, multiline=True)
    if not words:
        return None, EMPTY_WORDS
    if is_placeholder(words):
        return None, PLACEHOLDER_WORDS
    if len(words) > WORDS_MAX:
        return None, (f"--said takes up to {WORDS_MAX} characters (now {len(words)}): only the member's sentence "
                      "asking for this, verbatim. Nothing was sent.")
    if secrets.scan(words):
        return None, "Something in --said looks like a secret value. Nothing was sent."
    return words, None


def idempotency_key(item_id: str, response: str) -> str:
    return str(uuid.uuid5(NAMESPACE, f"inbox-respond:{item_id}:{response}"))


def cmd_respond(args) -> int:
    response, _ = RESPONSES[args.answer]
    if getattr(args, "said", None) is not None:
        words, why = check_words(args.said)
        if words is None:
            _p(why)
            return 2
        return _respond(args.item_id, response, None, words, session_ref(args))
    term = open_terminal()
    if term is None:
        return _respond(args.item_id, response, None, None, None)
    try:
        return _respond(args.item_id, response, term, None, None)
    finally:
        term.close()


def _respond(item_id: str, response: str, term: Terminal | None, words: str | None, ref: str | None) -> int:
    from ..api import Api, ApiError
    from . import fetch
    api = Api()
    try:
        items = fetch.get(api)
    except ApiError as e:
        _p(_login_hint(e) or f"Could not reach the Paddock server ({e.kind}). Nothing was recorded. Try again later.")
        return 1
    item = next((i for i in items if i["id"] == item_id), None)
    if item is not None and not item["respondable"] and item["status"] == "answered":
        _p("This item already has an answer.")
        return 1
    if item is None or not item["respondable"]:
        _p("No inbox item with that id can be answered. Check the id with `paddock inbox`. Nothing was recorded.")
        return 1
    if term is None and words is None:
        _p(f"Answer to inbox item {item['id']}: {response}")
    if term is not None:
        confirm = RESPONSES["accept" if response == "accepted" else "decline"][1]
        term.write(f"\nInbox item: {item['title'] or item['id']}\n")
        typed = term.ask(type_to_confirm(confirm[0]))
        if typed not in confirm:
            _p(not_typed(confirm[0], "Nothing was recorded."))
            return 2
    try:
        api.respond(item["id"], response, idempotency_key(item["id"], response),
                    source_agent=source_agent() if term is None else "manual",
                    member_words=words, session_ref=ref, confirmed_in_terminal=term is not None)
    except ApiError as e:
        if e.kind == "conflict":
            _p("This item cannot be answered (already answered, or not an item that takes an answer).")
        elif e.kind == "unknown_result":
            _p("Not known whether it was recorded. Running the same command again records it only once.")
        else:
            _p(_login_hint(e) or f"Not recorded ({e.kind}). Run the same command again later.")
        return 1
    _p(RECORDED)
    return 0


# --------------------------------------------------------------------------- messages between connected members

def _connection(raw: str) -> str | None:
    cid = (raw or "").strip().lower()
    if _UUID.match(cid):
        return cid
    _p("Not a conversation id. Use the id from the message commands in `paddock inbox`. Nothing was sent.")
    return None


def _pending_key(cid: str, text: str, now: float) -> tuple[str, str]:
    """(slot, Idempotency-Key): the key kept from an earlier try of this same message whose result is unknown,
    else a new one. The slot is a hash; no message text is stored."""
    from .. import config as member_config
    slot = hashlib.sha256(f"{cid}\n{text}".encode("utf-8")).hexdigest()
    raw = member_config.read_json(store.pending_path())
    replies = raw.get("replies") if isinstance(raw, dict) and isinstance(raw.get("replies"), dict) else {}
    entry = replies.get(slot) if isinstance(replies.get(slot), dict) else {}
    at = entry.get("at")
    if isinstance(entry.get("key"), str) and isinstance(at, (int, float)) and 0 <= now - at < PENDING_KEEP_SECONDS:
        return slot, entry["key"]
    return slot, str(uuid.uuid4())


def _pending_set(slot: str, key: str | None, now: float) -> None:
    from .. import config as member_config
    raw = member_config.read_json(store.pending_path())
    replies = raw.get("replies") if isinstance(raw, dict) and isinstance(raw.get("replies"), dict) else {}
    replies = {k: v for k, v in replies.items() if isinstance(v, dict) and isinstance(v.get("at"), (int, float))
               and 0 <= now - v["at"] < PENDING_KEEP_SECONDS and k != slot}
    if key is not None:
        replies[slot] = {"key": key, "at": now}
    if replies or os.path.exists(store.pending_path()):
        member_config.write_json_atomic(store.pending_path(), {"schema": store.SCHEMA, "replies": replies})


def cmd_reply(args) -> int:
    from ..api import Api, ApiError
    from ..local import secrets
    cid = _connection(args.connection_id)
    if cid is None:
        return 2
    text = store.clean(args.text, 10_000, multiline=True)
    if not text:                       # blank, or only control or invisible characters (the server refuses it too)
        _p(EMPTY_MESSAGE)
        return 2
    if len(text) > MESSAGE_MAX:
        _p(f"A message takes up to {MESSAGE_MAX} characters (now {len(text)}). Nothing was sent.")
        return 2
    if secrets.scan(text):
        _p("Something in the message looks like a secret value. Nothing was sent. Leave out keys, tokens and "
           "passwords and try again.")
        return 2
    words, at_terminal = None, False
    if getattr(args, "said", None) is not None:
        words, why = check_words(args.said)
        if words is None:
            _p(why)
            return 2
    else:
        confirmed = _confirmed_at_terminal(f"\nMessage to send:\n{_quoted(text)}\n", SEND_WORDS, NOTHING_SENT)
        if confirmed is False:
            return 2
        at_terminal = confirmed is True
    now = time.time()
    slot, key = _pending_key(cid, text, now)
    try:
        Api().send_message(cid, text, key, source_agent="manual" if at_terminal else source_agent(),
                           member_words=words, session_ref=session_ref(args) if words is not None else None)
    except ApiError as e:
        if e.kind == "unknown_result":
            _pending_set(slot, key, now)
            _p("Not known whether it was sent. Running the same command again sends it only once.")
        elif e.kind == "not_found":
            _p(NOT_AVAILABLE)
        elif e.kind == "conflict":
            _p(CONVERSATION_CLOSED)
        elif e.kind == "rate_limited":
            _p("You have used today's messages. Send it tomorrow. Nothing was sent.")
        elif e.kind == "invalid" and "secret" in f"{e.code} {e.reason}":
            _p("The server found something that looks like a secret value. Nothing was sent. Leave out keys, tokens "
               "and passwords and try again.")
        else:
            _p(_login_hint(e) or f"Not sent ({e.kind}). Run the same command again later.")
        return 1
    _pending_set(slot, None, now)
    _p(SENT)
    return 0


def cmd_thread(args) -> int:
    from ..api import Api, ApiError
    cid = _connection(args.connection_id)
    if cid is None:
        return 2
    try:
        thread = store.normalize_thread(Api().messages(cid), cid)
    except ApiError as e:
        if e.kind == "not_found":
            _p(NOT_AVAILABLE)
        else:
            _p(_login_hint(e) or f"Could not get the conversation from the Paddock server ({e.kind}). Try again later.")
        return 1
    if getattr(args, "format", "markdown") == "json":
        _p(json.dumps(render.thread_json(thread), ensure_ascii=False, indent=2))
    else:
        _p(render.thread_markdown(thread))
    return 0


def cmd_close(args) -> int:
    from ..api import Api, ApiError
    cid = _connection(args.connection_id)
    if cid is None:
        return 2
    words, at_terminal = None, False
    if getattr(args, "said", None) is not None:
        words, why = check_words(args.said)
        if words is None:
            _p(why)
            return 2
    else:
        confirmed = _confirmed_at_terminal("\nClose this conversation: neither of you can send to it afterwards.\n",
                                           CLOSE_WORDS, "The conversation was not closed.")
        if confirmed is False:
            return 2
        at_terminal = confirmed is True
    try:
        Api().close_connection(cid, source_agent="manual" if at_terminal else source_agent(),
                               member_words=words, session_ref=session_ref(args) if words is not None else None)
    except ApiError as e:
        if e.kind == "not_found":
            _p(NOT_AVAILABLE)
        elif e.kind == "unknown_result":
            _p("Not known whether it was closed. Run the same command again.")
        elif e.kind == "invalid" and "secret" in f"{e.code} {e.reason}":
            _p("The server found something in --said that looks like a secret value. The conversation was not closed.")
        else:
            _p(_login_hint(e) or f"Not closed ({e.kind}). Try again later.")
        return 1
    _p(CLOSED)
    return 0


# --------------------------------------------------------------------------- contact

def check_contact(text: str) -> tuple[str | None, str | None]:
    """(clean text, None) or (None, why). One line, at most 200 characters, nothing that looks like a secret."""
    from ..local import secrets
    clean = store.clean(text, 10_000)
    if not clean:
        return None, "The contact info is empty."
    if len(clean) > CONTACT_MAX:
        return None, f"Contact info takes up to {CONTACT_MAX} characters (now {len(clean)})."
    if secrets.scan(clean):
        return None, "Something looks like a secret value, so it was not saved. Write only how to reach you."
    return clean, None


def cmd_contact(args) -> int:
    from ..api import Api, ApiError
    sub = getattr(args, "contact_cmd", None) or "show"
    try:
        if sub == "set":
            text, why = check_contact(args.text)
            if text is None:
                _p(why)
                return 2
            if getattr(args, "said", None) is not None:
                words, why = check_words(args.said)
                if words is None:
                    _p(why)
                    return 2
                agent = source_agent()
            else:
                agent = "manual"
                term = open_terminal()
                if term is None:                         # an agent's shell: no confirmation needed
                    agent = source_agent()
                    _p(f"Contact info to save: {text}")
                else:
                    try:
                        term.write(f"\nContact info to save: {text}\n{CONTACT_VISIBILITY}\n")
                        typed = term.ask(type_to_confirm(SAVE_WORDS[0]))
                    finally:
                        term.close()
                    if typed not in SAVE_WORDS:
                        _p(not_typed(SAVE_WORDS[0], "Nothing was saved."))
                        return 2
            doc = Api().set_contact(text, source_agent=agent)
            _p(f"Contact info saved: {store.clean(doc.get('contact_text'), CONTACT_MAX) or text}")
            _p(CONTACT_VISIBILITY)
            return 0
        me = Api().me()
        current = store.clean(me.get("contact_text"), CONTACT_MAX)
        _p(f"Contact info: {current}" if current else
           "No contact info yet. When the member asks: `paddock contact set \"<how to reach them>\" --said "
           "\"<the member's words>\"`.")
        _p(CONTACT_VISIBILITY)
        return 0
    except ApiError as e:
        if e.kind == "invalid":
            _p(f"The server refused this contact info ({e.reason or e.code or 'invalid'}).")
        else:
            _p(_login_hint(e) or f"Could not reach the Paddock server ({e.kind}). Try again later.")
        return 1
