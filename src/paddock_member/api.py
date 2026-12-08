"""THE ONLY MODULE IN THIS PACKAGE THAT OPENS A NETWORK CONNECTION.

- Destination: one HTTPS origin fixed in the build (`RELEASE_ORIGIN`). A release build (`BUILD = "release"`) ignores
  `PADDOCK_API_URL` and the config file's `api_url`; only a development build reads them (and then also allows
  plain http to the loopback address, for local servers).
- Redirects are never followed: any 3xx is an error, so the `Authorization` header never reaches another origin or
  plain http. `http.client` is used directly, so no redirect handler and no proxy environment variable is involved.
  TLS verification is the stdlib default (`ssl.create_default_context()`).
- The token comes from the Keychain (`paddock_member.auth.read_token`) right before each request. It is never
  logged, printed, stored, or put in an exception; callers only ever see its fingerprint (sha256, first 16 hex).
- Headers: `X-Paddock-Client: paddock_member/<version>` and `X-Paddock-Source-Agent: <agent>`.
- Routes: `GET /v1/me`, `POST /v1/contributions`, `POST /v1/contributions/{id}/retract`;
  the Paddock inbox: `GET /v1/inbox` (presents waiting items: only on `paddock inbox`),
  `GET /v1/inbox/summary` (no side effect: the background run and the agent hooks, `inbox/live.py`),
  `POST /v1/inbox/{delivery_id}/respond` and `PUT /v1/me/contact` (after the member typed a confirmation at their
  terminal, or run by their agent with the member's own words from the conversation, `--said`; inbox/commands.py,
  a guard against an agent's mistake, not a security boundary: see SECURITY.md), and messages between two connected
  members: `POST /v1/connections/{id}/messages`, `GET /v1/connections/{id}/messages`, `POST /v1/connections/{id}/close`.
- Login, devices and profile (`auth/`, `profile/`): `POST /v1/auth/login/start` (the
  Keychain token, when there is one, goes along as `Authorization` so the server can connect the new login to the same
  member; there is never another host to send it to), `POST /v1/auth/login/poll` (no `Authorization`: the poll token is
  in the body), `POST /v1/auth/logout`, `GET /v1/me/devices`, `POST /v1/me/devices/{id}/revoke`, `GET /v1/me/profile`
  and `PATCH /v1/me/profile`; card types (`sharing/`): `PUT /v1/me/card-types` (one confirmation, an
  `Idempotency-Key`). The server alone talks to the login provider: this client knows no provider address,
  endpoint or client id, and opens only the verification URL the server gave (in the browser, `https` only).
- Channels (`groups/`, the server's groups): reads `GET /v1/groups`, `/v1/groups/mine`, `/v1/groups/{slug}` and its `topics`, `members`,
  `members/{handle}`, `request-preview`, `leave-preview`, `requests`, `invites`, and `POST /v1/invites/preview` (the
  invite code goes in the body, never in a URL); writes (each with an `Idempotency-Key` and one confirmation: the
  member's words `member_words` or `confirmed_in_terminal: true`) `POST /v1/groups`, `PATCH /v1/groups/{slug}`, and
  under `/v1/groups/{slug}`: `join`, `requests`, `requests/mine` (DELETE), `requests/{id}/decide`, `invites`,
  `invites/{id}` (DELETE), `leave`, `members/{handle}/remove`, `members/{handle}/role`, `sharing`, `share-existing`,
  `connect`. Every path segment is checked against its shape (slug, handle, UUID) before a request is made. An invite
  link's host is never contacted: only its code is sent, to this origin.
- Channel knowledge (`knowledge/`): `POST /v1/ask` (not a write: the question is not stored),
  `GET /v1/cards/{id}`, `GET /v1/groups/{slug}/questions`, `GET /v1/questions/{id}`, `POST /v1/questions/{id}/helpful`
  (an `Idempotency-Key`), and `GET /v1/inbox?peek=true` (no read marks). Questions and answers go out through
  `POST /v1/contributions` (`card_kind`), only after the local secret check and with the member's words.
  Channel points and profile: `GET /v1/groups/{slug}/points`, `GET /v1/groups/{slug}/profile`,
  `POST /v1/groups/{slug}/profile/{version}/decide` (an `Idempotency-Key`, an optional confirmation), and the two
  routes without login, `GET /v1/public/channels` and `GET /v1/public/channels/{slug}`: the Keychain token is never
  sent to them.
- Insight cards and the account (`insights/`, `account/`): an insight card goes out through `POST /v1/contributions`
  (`card_kind: insight`, the conversation's id, `counterpart_approval`); the other person decides with
  `POST /v1/insights/{id}/decide` (an `Idempotency-Key`; approving needs one confirmation); `DELETE /v1/me`
  (`{handle}` and one confirmation, an `Idempotency-Key`) deletes the member's account.
- Channel magnetism (Mission 14, client v0.2.5): local resonance reads only GETs (`resonance/`):
  `GET /v1/me/resonance-index` (the member's channels' topic bands and recent card IDs), and without login (the token
  is never sent) `GET /v1/public/frontiers?limit=` and `GET /c/{slug}.json`; none of them carries anything from this
  Mac (no body, no folder, no stack, no card text: the comparison is done by the member's own agent). The applicant's
  interview `POST /v1/groups/{slug}/admissions/start`, `.../admissions/{id}/reply` (the member's words required),
  `GET .../admissions/{id}`, and for admins `GET .../admissions?state=` and `POST .../admissions/{id}/decide`;
  `PUT /v1/groups/{slug}/pulse`; `POST /v1/field-notes/{id}/decide` (the member's words required);
  `POST /v1/groups/{slug}/applications` (the member's words required) and `POST /v1/applications/{id}/helpful`;
  pods `GET /v1/pods/{id}`, `POST /v1/pods/{id}/respond`, `/messages`, `/close`. Every write has an
  `Idempotency-Key`.
- No telemetry, no update check, no other host.
"""

from __future__ import annotations

import hashlib
import http.client
import json
import os
import re
import ssl
import threading
import uuid
from urllib.parse import quote, urlsplit

from . import __version__, config

BUILD = "release"
# The production API origin this build talks to (fixed in each release; see SECURITY.md).
RELEASE_ORIGIN = "https://paddock-api-ec9c.onrender.com"
DEV_URL_ENV = "PADDOCK_API_URL"
SOURCE_AGENTS = ("claude_code", "codex", "gemini_cli", "antigravity", "manual")
TIMEOUT_S = 20.0
MAX_RESPONSE_BYTES = 4 * 1024 * 1024
_LOOPBACK = ("127.0.0.1", "localhost", "::1")
_UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
WORDS_MAX = 500          # member_words: the member's own words from the conversation (server contract 1-500)
SESSION_REF_MAX = 200
MESSAGE_MAX = 2000       # a message between connected members (server contract 1-2000)
MEMBERS_PAGE_MAX = 30    # `channels members --limit` (server: 1-30, default 20)
LABEL_MAX = 64           # login client_label (server contract 1-64)
SLUG = re.compile(r"^[a-z0-9](?:[a-z0-9-]{1,28}[a-z0-9])$")       # group slug and member handle: 3-30 characters
INVITE_CODE = re.compile(r"^[A-Za-z0-9_-]{1,200}$")
GROUP_POLICIES = ("open", "request", "invite")
SHARING_MODES = ("auto", "ask", "off")
# The server's card type fields (`SharingCategoriesV1`), the only keys `PUT /v1/me/card-types` takes.
ASK_MAX = 500            # `POST /v1/ask` question (server contract 1-500)
QUESTION_STATES = ("open", "answered", "all")
POINTS_WINDOWS = ("30d", "all")
CARD_TYPE_FIELDS = ("projects", "technical_problems", "solved", "interests", "resources", "availability")
FRONTIERS_LIMIT = 100    # `GET /v1/public/frontiers?limit=` (server: <= 100)
ADMISSION_ANSWER_MAX = 1200
ADMISSION_LIST_STATES = ("held", "review", "admitted")


_CODE = re.compile(r"^[a-z0-9_.]{1,64}$")
_DIGEST = re.compile(r"^[0-9a-f]{16}$")
_RETRY = re.compile(r"^[0-9][0-9T:.+Z-]{0,39}$")
UNEXPECTED_CODE = "unexpected"
# Set when a request in this process could not reach the server (`offline`: nothing delivered). `cli.main` reads it to
# end the command's output with one line for the member (an agent's sandbox may block the network); never content.
_offline_seen = False


def offline_seen() -> bool:
    return _offline_seen


def reset_offline() -> None:
    global _offline_seen
    _offline_seen = False


def _offline(reason: str | None = None) -> ApiError:
    global _offline_seen
    _offline_seen = True
    return ApiError("offline", reason=reason)


def _code(value: object) -> str | None:
    """A server error code as this client passes it on: only `[a-z0-9_.]{1,64}`; any other string (escape sequences,
    words meant for an agent) becomes `UNEXPECTED_CODE`, so nothing the server wrote reaches the screen unchecked."""
    if value is None:
        return None
    return value if isinstance(value, str) and _CODE.fullmatch(value) else UNEXPECTED_CODE


def _words(member_words: str, session_ref: str | None) -> dict:
    if not isinstance(member_words, str) or not 1 <= len(member_words) <= WORDS_MAX:
        raise ApiError("invalid", reason="member_words")
    out = {"member_words": member_words}
    if session_ref:
        out["session_ref"] = str(session_ref)[:SESSION_REF_MAX]
    return out


def _confirmation(member_words: str | None, session_ref: str | None, confirmed_in_terminal: bool) -> dict:
    """The optional confirmation of a routine write: the member's words when
    their agent passed them (`member_words`), `confirmed_in_terminal: true` only when the member really typed the
    confirmation at their own terminal, else nothing (the server records what comes and needs none)."""
    if member_words is not None:
        return _words(member_words, session_ref)
    return {"confirmed_in_terminal": True} if confirmed_in_terminal is True else {}


def _segment(value: str | None, what: str) -> str:
    """A slug or handle used in a path: lower case, 3-30 of `a-z 0-9 -`, else nothing is sent."""
    if not isinstance(value, str) or not SLUG.fullmatch(value):
        raise ApiError("invalid", reason=what)
    return value


def _uuid(value: str | None, what: str) -> str:
    if not isinstance(value, str) or not _UUID.fullmatch(value):
        raise ApiError("invalid", reason=what)
    return value


class ApiError(Exception):
    """kind: no_token | unauthenticated | forbidden | not_found | conflict | invalid | rate_limited | gone | pending |
    offline (not delivered) |
    unknown_result (may have reached the server) | unavailable | redirect | bad_response | origin_not_allowed.
    `code`, `message_code` and `reason` are the server's error code, message code and reason code only, and `interval`
    its `details.interval` (seconds, `login.slow_down`); there is never content or a token here. A group request
    refused with `groups.summary_changed` also carries the server's new preview (`preview`: `{display, data}`, drawn by
    `display` like any answer) and its `summary_digest`; `groups.request_cooldown` its `retry_after` (when it is a
    number or a timestamp-shaped string)."""

    def __init__(self, kind: str, status: int | None = None, code: str | None = None, reason: str | None = None,
                 message_code: str | None = None, interval: int | None = None):
        super().__init__(kind if reason is None else f"{kind} ({reason})")
        self.kind = kind
        self.status = status
        self.code = code
        self.reason = reason
        self.message_code = message_code
        self.interval = interval
        self.preview: dict | None = None
        self.summary_digest: str | None = None
        self.retry_after: str | None = None


def _origin(url: str) -> str:
    try:
        p = urlsplit((url or "").strip())
        port = p.port
    except ValueError:
        raise ApiError("origin_not_allowed") from None
    scheme, host = (p.scheme or "").lower(), (p.hostname or "").lower()
    if not host or p.username or p.password:
        raise ApiError("origin_not_allowed")
    if scheme == "https":
        pass
    elif scheme == "http" and BUILD != "release" and host in _LOOPBACK:
        pass
    else:
        raise ApiError("origin_not_allowed")
    return f"{scheme}://{host}" + (f":{port}" if port else "")


def api_origin() -> str:
    """The origin every request goes to. In a release build this is always `RELEASE_ORIGIN`."""
    if BUILD == "release":
        return _origin(RELEASE_ORIGIN)
    url = os.environ.get(DEV_URL_ENV) or config.load_raw().get("api_url") or RELEASE_ORIGIN
    return _origin(str(url))


def token_fingerprint(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()[:16]


_this_thread = threading.local()


def last_request_token_fp() -> str | None:
    """Fingerprint of the token the last request made in this thread carried (None: none yet, or no token). The inbox
    copies a caller writes after its request are bound to it (`inbox/store.py`), so an answer fetched with an earlier
    login's token is never stamped as the login recorded when it is written."""
    return getattr(_this_thread, "token_fp", None)


class Api:
    def __init__(self, *, timeout: float = TIMEOUT_S):
        self.origin = api_origin()
        self.timeout = timeout
        self.last_token_fp: str | None = None
        """Fingerprint of the token the last request carried (None: none): what the inbox copies are bound to."""

    def current_token_fp(self) -> str | None:
        """Fingerprint of the Keychain token for this origin, or None when not logged in."""
        token = config.read_token(self.origin)
        return token_fingerprint(token) if token else None

    # ------------------------------------------------------------------ routes

    def me(self, source_agent: str = "manual") -> dict:
        return self._request("GET", "/v1/me", None, source_agent)

    def contribute(self, body: dict, source_agent: str = "manual", expect_token_fp: str | None = None) -> dict:
        """`expect_token_fp`: send only if the Keychain token read for this request still has this fingerprint (the
        approval's binding); otherwise nothing is sent (ApiError identity_changed)."""
        return self._request("POST", "/v1/contributions", body, source_agent, expect_token_fp)

    def retract(self, contribution_id: str, idempotency_key: str, source_agent: str = "manual") -> dict:
        if not _UUID.fullmatch(contribution_id or ""):
            raise ApiError("invalid", reason="contribution_id")
        return self._request("POST", f"/v1/contributions/{contribution_id}/retract",
                             {"idempotency_key": idempotency_key}, source_agent)

    def inbox(self, source_agent: str = "manual", peek: bool = False) -> dict:
        """`GET /v1/inbox`: {"items": [InboxItem], "unread": int}. Side effect on the server: waiting
        Deliveries become `presented` and every item gets a read mark, so only `paddock inbox` calls this. `peek`
        (`?peek=true`): the same items, and nothing is marked."""
        return self._request("GET", "/v1/inbox?peek=true" if peek else "/v1/inbox", None, source_agent)

    def inbox_summary(self, source_agent: str = "manual") -> dict:
        """`GET /v1/inbox/summary`: {"new": int, "items": [preview]}. Changes nothing on the server (the background run
        and the agent hooks ask only this)."""
        return self._request("GET", "/v1/inbox/summary", None, source_agent)

    def respond(self, delivery_id: str, response: str, idempotency_key: str, source_agent: str = "manual",
                member_words: str | None = None, session_ref: str | None = None,
                confirmed_in_terminal: bool = False) -> dict:
        """`POST /v1/inbox/{delivery_id}/respond`. Only `paddock inbox respond` calls this. The confirmation is optional
        (client v0.2.2 on): the member's own words from the conversation (`member_words`, 1-500 characters; the server
        records the answer as relayed by the agent), `confirmed_in_terminal` after the member typed the confirmation
        word at their own terminal, or none."""
        if not _UUID.fullmatch(delivery_id or ""):
            raise ApiError("invalid", reason="delivery_id")
        if response not in ("accepted", "declined"):
            raise ApiError("invalid", reason="response")
        if not idempotency_key:
            raise ApiError("invalid", reason="idempotency_key")
        body = {"response": response, **_confirmation(member_words, session_ref, confirmed_in_terminal)}
        return self._request("POST", f"/v1/inbox/{delivery_id}/respond", body, source_agent,
                             headers={"Idempotency-Key": idempotency_key})

    def send_message(self, connection_id: str, text: str, idempotency_key: str, source_agent: str = "manual",
                     member_words: str | None = None, session_ref: str | None = None) -> dict:
        """`POST /v1/connections/{id}/messages` {"text", "member_words"?, "session_ref"?} -> {"message_id"}."""
        if not _UUID.fullmatch(connection_id or ""):
            raise ApiError("invalid", reason="connection_id")
        if not isinstance(text, str) or not 1 <= len(text) <= MESSAGE_MAX:
            raise ApiError("invalid", reason="text")
        if not idempotency_key:
            raise ApiError("invalid", reason="idempotency_key")
        body = {"text": text, **(_words(member_words, session_ref) if member_words is not None else {})}
        return self._request("POST", f"/v1/connections/{connection_id}/messages", body, source_agent,
                             headers={"Idempotency-Key": idempotency_key})

    def messages(self, connection_id: str, limit: int = 50, source_agent: str = "manual") -> dict:
        """`GET /v1/connections/{id}/messages?limit=N`: {"connection", "messages"}; the server marks them read."""
        if not _UUID.fullmatch(connection_id or ""):
            raise ApiError("invalid", reason="connection_id")
        return self._request("GET", f"/v1/connections/{connection_id}/messages?limit={max(1, min(int(limit), 50))}",
                             None, source_agent)

    def close_connection(self, connection_id: str, source_agent: str = "manual", member_words: str | None = None,
                         session_ref: str | None = None) -> dict:
        """`POST /v1/connections/{id}/close` {"member_words"?, "session_ref"?} (no body without words): neither side
        can send afterwards."""
        if not _UUID.fullmatch(connection_id or ""):
            raise ApiError("invalid", reason="connection_id")
        body = _words(member_words, session_ref) if member_words is not None else None
        return self._request("POST", f"/v1/connections/{connection_id}/close", body, source_agent)

    def set_contact(self, text: str, source_agent: str = "manual") -> dict:
        """`PUT /v1/me/contact`: the contact text shown only to members the member is connected with."""
        return self._request("PUT", "/v1/me/contact", {"text": text}, source_agent)

    # ------------------------------------------------------------------ login, devices, profile

    def login_start(self, client_label: str, client_version: str, source_agent: str = "manual") -> dict:
        """`POST /v1/auth/login/start` {client_label, client_version} -> {poll_token, user_code, verification_uri,
        verification_uri_complete?, expires_in, interval}. The Keychain token of this origin, if any, is sent as
        `Authorization`: the same-device proof (a valid token of the member who logs in means this Mac is not a new
        device, so no new-device notice). It never joins the login to another member; none is needed."""
        body = {"client_label": client_label[:LABEL_MAX], "client_version": client_version[:64]}
        return self._request("POST", "/v1/auth/login/start", body, source_agent, auth="optional")

    def login_poll(self, poll_token: str, source_agent: str = "manual") -> dict:
        """`POST /v1/auth/login/poll` {poll_token} -> {token, member, needs_handle, handle_suggestion?}; 428 / 429 /
        403 / 410 / 503 as `ApiError` (`message_code`, `interval`). No `Authorization`. Completing the sign-in in the
        browser is the member's OK to the data notice, so no consent goes along. The answer holds the new token once:
        the caller puts it in the Keychain and nowhere else."""
        body = {"poll_token": poll_token}
        return self._request("POST", "/v1/auth/login/poll", body, source_agent, auth="none")

    def logout(self, source_agent: str = "manual") -> dict:
        """`POST /v1/auth/logout` -> {"status": "revoked"}: the server revokes the token of this request."""
        return self._request("POST", "/v1/auth/logout", None, source_agent)

    def devices(self, source_agent: str = "manual") -> dict:
        """`GET /v1/me/devices` -> {display, data: {devices: [{credential_id, label, created_at, expires_at, current}]}}."""
        return self._request("GET", "/v1/me/devices", None, source_agent)

    def revoke_device(self, credential_id: str, source_agent: str = "manual") -> dict:
        """`POST /v1/me/devices/{credential_id}/revoke` -> {"status": "revoked"} (404 for anything not the member's)."""
        if not _UUID.fullmatch(credential_id or ""):
            raise ApiError("invalid", reason="credential_id")
        return self._request("POST", f"/v1/me/devices/{credential_id}/revoke", None, source_agent)

    def profile(self, source_agent: str = "manual") -> dict:
        """`GET /v1/me/profile` -> {display, data: {handle, display_name, bio, bio_state, profile_hidden, email}}."""
        return self._request("GET", "/v1/me/profile", None, source_agent)

    def set_profile(self, fields: dict, idempotency_key: str, source_agent: str = "manual",
                    member_words: str | None = None, session_ref: str | None = None,
                    confirmed_in_terminal: bool = False) -> dict:
        """`PATCH /v1/me/profile` {handle?, display_name?, bio?, profile_hidden?} plus an optional confirmation
       : the member's words from the conversation (`member_words`, run by their agent),
        `confirmed_in_terminal: true` (the member confirmed at their own terminal) or none."""
        allowed = {"handle", "display_name", "bio", "profile_hidden"}
        if not fields or set(fields) - allowed:
            raise ApiError("invalid", reason="fields")
        if not idempotency_key:
            raise ApiError("invalid", reason="idempotency_key")
        confirmation = _confirmation(member_words, session_ref, confirmed_in_terminal)
        return self._request("PATCH", "/v1/me/profile", {**fields, **confirmation}, source_agent,
                             headers={"Idempotency-Key": idempotency_key})

    def set_card_types(self, types: dict, source_agent: str = "manual", member_words: str | None = None,
                       confirmed_in_terminal: bool = False, session_ref: str | None = None,
                       idempotency_key: str | None = None) -> dict:
        """`PUT /v1/me/card-types` {types: {<server card type field>: bool}} plus exactly one confirmation: the
        member's words from the conversation (`member_words`, run by their agent) or `confirmed_in_terminal: true`
        (the member confirmed at their own terminal). Without either nothing is sent."""
        if not isinstance(types, dict) or not types or any(
                k not in CARD_TYPE_FIELDS or not isinstance(v, bool) for k, v in types.items()):
            raise ApiError("invalid", reason="types")
        if member_words is not None:
            confirmation = _words(member_words, session_ref)
        elif confirmed_in_terminal is True:
            confirmation = {"confirmed_in_terminal": True}
        else:
            raise ApiError("invalid", reason="confirmation")
        key = idempotency_key or str(uuid.uuid4())
        return self._request("PUT", "/v1/me/card-types", {"types": dict(types), **confirmation}, source_agent,
                             headers={"Idempotency-Key": key})

    # ------------------------------------------------------------------ groups

    def groups_mine(self, source_agent: str = "manual") -> dict:
        """`GET /v1/groups/mine` -> {display, data: {groups: [{slug, role, sharing_mode, ...}], requests}}."""
        return self._request("GET", "/v1/groups/mine", None, source_agent)

    def groups_browse(self, q: str | None = None, cursor: str | None = None, source_agent: str = "manual") -> dict:
        """`GET /v1/groups?q=&cursor=` (listed, active groups)."""
        query = []
        if q:
            query.append("q=" + quote(q[:100], safe=""))
        if cursor:
            if not cursor.isdigit() or len(cursor) > 9:
                raise ApiError("invalid", reason="cursor")
            query.append(f"cursor={cursor}")
        return self._request("GET", "/v1/groups" + ("?" + "&".join(query) if query else ""), None, source_agent)

    def group(self, slug: str, view: str = "", source_agent: str = "manual", query: str = "") -> dict:
        """`GET /v1/groups/{slug}[/<view>][?query]`: the group (member view or preview) and its read-only views
        `topics`, `members`, `request-preview`, `leave-preview`, `requests`, `invites` (or `members/<handle>`)."""
        views = {"", "topics", "members", "request-preview", "leave-preview", "requests", "invites"}
        if view.startswith("members/"):
            _segment(view.split("/", 1)[1], "handle")
        elif view not in views:
            raise ApiError("invalid", reason="view")
        path = f"/v1/groups/{_segment(slug, 'slug')}" + (f"/{view}" if view else "") + (f"?{query}" if query else "")
        return self._request("GET", path, None, source_agent)

    def group_topics(self, slug: str, tree: bool = False, source_agent: str = "manual") -> dict:
        return self.group(slug, "topics", source_agent, "tree=true" if tree else "")

    def group_members(self, slug: str, topic: str | None = None, source_agent: str = "manual",
                      cursor: str | None = None, limit: int | None = None) -> dict:
        """`GET /v1/groups/{slug}/members?topic=&cursor=&limit=`: one page of the channel's member directory
        (`data.next_cursor` names the next page, `None` on the last). The cursor is `<role rank>.<handle>`."""
        query = []
        if topic:
            query.append("topic=" + quote(topic[:100], safe=""))
        if cursor:
            if not re.fullmatch(r"[0-2]\.[a-z0-9][a-z0-9-]{0,62}", cursor):
                raise ApiError("invalid", reason="cursor")
            query.append("cursor=" + quote(cursor, safe=""))
        if limit is not None:
            query.append(f"limit={max(1, min(int(limit), MEMBERS_PAGE_MAX))}")
        return self.group(slug, "members", source_agent, "&".join(query))

    def group_member(self, slug: str, handle: str, source_agent: str = "manual") -> dict:
        return self.group(slug, f"members/{handle}", source_agent)

    def invite_preview(self, code: str, source_agent: str = "manual") -> dict:
        """`POST /v1/invites/preview {code}`: the code goes in the body (never in a URL), to this origin only."""
        if not isinstance(code, str) or not INVITE_CODE.fullmatch(code):
            raise ApiError("invalid", reason="invite_code")
        return self._request("POST", "/v1/invites/preview", {"code": code}, source_agent)

    def group_write(self, method: str, slug: str | None, sub: str, fields: dict, idempotency_key: str,
                    source_agent: str = "manual", member_words: str | None = None,
                    session_ref: str | None = None, confirmed_in_terminal: bool = False) -> dict:
        """One group write: `method /v1/groups[/{slug}][/{sub}]` with `fields` plus the confirmation, the member's
        words from the conversation (`member_words`, run by their agent), `confirmed_in_terminal: true` (the member
        confirmed at their own terminal) or none: optional for routine writes (client v0.2.2 on); the
        commands give one for `share-existing` and the other writes that widen sharing (`groups/commands.py`). `sub` is one of the write routes (`join`, `requests`, `requests/mine`,
        `requests/<uuid>/decide`, `invites`, `invites/<uuid>`, `leave`, `members/<handle>/remove`,
        `members/<handle>/role`, `sharing`, `share-existing`, `connect`) or "" (create, edit)."""
        routes = {("POST", ""), ("PATCH", ""), ("POST", "join"), ("POST", "requests"), ("DELETE", "requests/mine"),
                  ("POST", "invites"), ("POST", "leave"), ("PUT", "sharing"), ("POST", "share-existing"),
                  ("POST", "connect"), ("PUT", "pulse")}
        parts = sub.split("/") if sub else []
        if len(parts) == 3 and (method, parts[0], parts[2]) == ("POST", "requests", "decide"):
            _uuid(parts[1], "request_id")
        elif len(parts) == 2 and (method, parts[0]) == ("DELETE", "invites"):
            _uuid(parts[1], "invite_id")
        elif len(parts) == 3 and parts[0] == "members" and (method, parts[2]) in (("POST", "remove"), ("PUT", "role")):
            _segment(parts[1], "handle")
        elif (method, sub) not in routes:
            raise ApiError("invalid", reason="route")
        if (method == "POST" and sub == "") != (slug is None):
            raise ApiError("invalid", reason="slug")
        if not idempotency_key:
            raise ApiError("invalid", reason="idempotency_key")
        confirmation = _confirmation(member_words, session_ref, confirmed_in_terminal)
        if sub == "share-existing" and not confirmation:
            raise ApiError("invalid", reason="confirmation")
        path = "/v1/groups" + (f"/{_segment(slug, 'slug')}" if slug is not None else "") + (f"/{sub}" if sub else "")
        return self._request(method, path, {**fields, **confirmation}, source_agent,
                             headers={"Idempotency-Key": idempotency_key})

    # ------------------------------------------------------------------ channel knowledge

    def ask(self, question: str, group: str | None = None, k: int | None = None, source_agent: str = "manual") -> dict:
        """`POST /v1/ask` {question: 1-500, group?, k?: 1-20} -> {display, data: {as_of, channels, cards, people,
        resources}}. Not a write: no `Idempotency-Key`; the server stores no question text."""
        if not isinstance(question, str) or not 1 <= len(question) <= ASK_MAX:
            raise ApiError("invalid", reason="question")
        body: dict = {"question": question}
        if group is not None:
            body["group"] = _segment(group, "slug")
        if k is not None:
            if not isinstance(k, int) or isinstance(k, bool) or not 1 <= k <= 20:
                raise ApiError("invalid", reason="k")
            body["k"] = k
        return self._request("POST", "/v1/ask", body, source_agent)

    def card(self, contribution_id: str, source_agent: str = "manual") -> dict:
        """`GET /v1/cards/{id}` -> {display, data: {card}}: a card visible in one of my channels (404 otherwise)."""
        return self._request("GET", f"/v1/cards/{_uuid(contribution_id, 'contribution_id')}", None, source_agent)

    def questions(self, slug: str, state: str = "open", limit: int | None = None,
                  source_agent: str = "manual") -> dict:
        """`GET /v1/groups/{slug}/questions?state=open|answered|all&limit=` -> {display, data: {questions}}."""
        if state not in QUESTION_STATES:
            raise ApiError("invalid", reason="state")
        query = f"state={state}"
        if limit is not None:
            if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 100:
                raise ApiError("invalid", reason="limit")
            query += f"&limit={limit}"
        return self._request("GET", f"/v1/groups/{_segment(slug, 'slug')}/questions?{query}", None, source_agent)

    def question(self, contribution_id: str, source_agent: str = "manual") -> dict:
        """`GET /v1/questions/{id}` -> {display, data: {question, question_node_id?, cm_answer, answers, routed_to}}."""
        return self._request("GET", f"/v1/questions/{_uuid(contribution_id, 'contribution_id')}", None, source_agent)

    def helpful(self, question_id: str, answer_id: str | None, idempotency_key: str,
                source_agent: str = "manual") -> dict:
        """`POST /v1/questions/{qid}/helpful` {answer: {kind: member_answer, contribution_id} | {kind: cm_answer}}
        (`answer_id` None: the community manager's answer). No confirmation; an `Idempotency-Key`."""
        qid = _uuid(question_id, "question_id")
        answer = {"kind": "cm_answer"} if answer_id is None else {
            "kind": "member_answer", "contribution_id": _uuid(answer_id, "answer_id")}
        if not idempotency_key:
            raise ApiError("invalid", reason="idempotency_key")
        return self._request("POST", f"/v1/questions/{qid}/helpful", {"answer": answer}, source_agent,
                             headers={"Idempotency-Key": idempotency_key})

    # ------------------------------------------------------------------ channel points and profile

    def points(self, slug: str, window: str = "30d", source_agent: str = "manual") -> dict:
        """`GET /v1/groups/{slug}/points?window=30d|all` -> {display, data: {window, members: [{handle, display_name,
        total, by_kind}]}} (members only; 404 otherwise)."""
        if window not in POINTS_WINDOWS:
            raise ApiError("invalid", reason="window")
        return self._request("GET", f"/v1/groups/{_segment(slug, 'slug')}/points?window={window}", None, source_agent)

    def channel_profile(self, slug: str, source_agent: str = "manual") -> dict:
        """`GET /v1/groups/{slug}/profile` -> {display, data: {approved, proposed}} (members; `proposed` only for the
        channel's owner and admins)."""
        return self._request("GET", f"/v1/groups/{_segment(slug, 'slug')}/profile", None, source_agent)

    def decide_profile(self, slug: str, version: int, decision: str, idempotency_key: str,
                       source_agent: str = "manual", member_words: str | None = None, session_ref: str | None = None,
                       confirmed_in_terminal: bool = False) -> dict:
        """`POST /v1/groups/{slug}/profile/{version}/decide` {decision: approve|reject} plus an optional confirmation
        (the member's words are recommended and recorded, not required) and an `Idempotency-Key` (owner and admins)."""
        if decision not in ("approve", "reject"):
            raise ApiError("invalid", reason="decision")
        if not isinstance(version, int) or isinstance(version, bool) or not 1 <= version <= 1_000_000:
            raise ApiError("invalid", reason="version")
        if not idempotency_key:
            raise ApiError("invalid", reason="idempotency_key")
        body = {"decision": decision, **_confirmation(member_words, session_ref, confirmed_in_terminal)}
        return self._request("POST", f"/v1/groups/{_segment(slug, 'slug')}/profile/{version}/decide", body,
                             source_agent, headers={"Idempotency-Key": idempotency_key})

    def public_channels(self, q: str | None = None, source_agent: str = "manual") -> dict:
        """`GET /v1/public/channels?q=` (no login: the Keychain token is never sent) -> {channels: [{slug, name,
        member_count, purpose, active_topics}]}: listed channels, the data shape itself (no display)."""
        query = ("?q=" + quote(q[:100], safe="")) if q else ""
        return self._request("GET", "/v1/public/channels" + query, None, source_agent, auth="none")

    def public_channel(self, slug: str, source_agent: str = "manual") -> dict:
        """`GET /v1/public/channels/{slug}` (no login: the token is never sent) -> {name, slug, intro, join_policy,
        member_count, profile, members: [{handle, display_name, bio}]} for a listed, active channel (else 404)."""
        return self._request("GET", f"/v1/public/channels/{_segment(slug, 'slug')}", None, source_agent, auth="none")

    # ------------------------------------------------------------------ insight cards and the account

    def decide_insight(self, contribution_id: str, decision: str, idempotency_key: str, source_agent: str = "manual",
                       member_words: str | None = None, session_ref: str | None = None,
                       confirmed_in_terminal: bool = False) -> dict:
        """`POST /v1/insights/{id}/decide` {decision: approve|decline} plus a confirmation and an `Idempotency-Key`
        (only the card's other person; 404 `insights.not_found` otherwise) -> {display?, data: {state}}. Approving
        without a confirmation is refused here, before any request (the server says 400 `confirmation_required`)."""
        if decision not in ("approve", "decline"):
            raise ApiError("invalid", reason="decision")
        if not idempotency_key:
            raise ApiError("invalid", reason="idempotency_key")
        body = {"decision": decision, **_confirmation(member_words, session_ref, confirmed_in_terminal)}
        if decision == "approve" and len(body) == 1:
            raise ApiError("invalid", reason="confirmation_required")
        return self._request("POST", f"/v1/insights/{_uuid(contribution_id, 'contribution_id')}/decide", body,
                             source_agent, headers={"Idempotency-Key": idempotency_key})

    def delete_account(self, handle: str, idempotency_key: str, source_agent: str = "manual",
                       member_words: str | None = None, session_ref: str | None = None,
                       confirmed_in_terminal: bool = False) -> dict:
        """`DELETE /v1/me` {handle, member_words | confirmed_in_terminal} with an `Idempotency-Key` -> {display?,
        data: {status: deleted}}. Cannot be undone; without a confirmation nothing is sent."""
        if not idempotency_key:
            raise ApiError("invalid", reason="idempotency_key")
        body = {"handle": _segment(handle, "handle"),
                **_confirmation(member_words, session_ref, confirmed_in_terminal)}
        if len(body) == 1:
            raise ApiError("invalid", reason="confirmation_required")
        return self._request("DELETE", "/v1/me", body, source_agent, headers={"Idempotency-Key": idempotency_key})

    # ------------------------------------------------------------------ channel magnetism (Mission 14)

    def resonance_index(self, source_agent: str = "manual") -> dict:
        """`GET /v1/me/resonance-index` -> `ResonanceIndexV1` {channels: [{slug, topics: [{id, label, looking,
        solved}], recent_cards: [{card_id, topic_ids, released_at}]}], generated_at}. Nothing goes along but the
        token."""
        return self._request("GET", "/v1/me/resonance-index", None, source_agent)

    def public_frontiers(self, limit: int = FRONTIERS_LIMIT, source_agent: str = "manual") -> dict:
        """`GET /v1/public/frontiers?limit=` (no login: the token is never sent) -> `PublicFrontierFeedV1`."""
        n = max(1, min(int(limit), FRONTIERS_LIMIT))
        return self._request("GET", f"/v1/public/frontiers?limit={n}", None, source_agent, auth="none")

    def storefront(self, slug: str, source_agent: str = "manual") -> dict:
        """`GET /c/{slug}.json` (no login: the token is never sent) -> `PublicStorefrontV1` of a listed channel."""
        return self._request("GET", f"/c/{_segment(slug, 'slug')}.json", None, source_agent, auth="none")

    def _keyed(self, method: str, path: str, body: dict | None, idempotency_key: str, source_agent: str) -> dict:
        if not idempotency_key:
            raise ApiError("invalid", reason="idempotency_key")
        return self._request(method, path, body, source_agent, headers={"Idempotency-Key": idempotency_key})

    def admission_start(self, slug: str, fields: dict, idempotency_key: str, member_words: str,
                        session_ref: str | None = None, source_agent: str = "manual") -> dict:
        """`POST /v1/groups/{slug}/admissions/start` {note?, share_profile, summary_digest?, claim, bootstrap_summary?,
        external_refs?, member_words} -> 201 {interview_id, state, turn, question}. The member's words are required."""
        allowed = {"note", "share_profile", "summary_digest", "claim", "bootstrap_summary", "external_refs"}
        if set(fields) - allowed or "claim" not in fields or "share_profile" not in fields:
            raise ApiError("invalid", reason="fields")
        body = {**fields, **_words(member_words, session_ref)}
        return self._keyed("POST", f"/v1/groups/{_segment(slug, 'slug')}/admissions/start", body, idempotency_key,
                           source_agent)

    def admission_reply(self, slug: str, interview_id: str, answer: str, idempotency_key: str, member_words: str,
                        session_ref: str | None = None, source_agent: str = "manual") -> dict:
        """`POST /v1/groups/{slug}/admissions/{id}/reply` {answer (1-1200), member_words} -> {state, turn?, question?}."""
        if not isinstance(answer, str) or not 1 <= len(answer) <= ADMISSION_ANSWER_MAX:
            raise ApiError("invalid", reason="answer")
        body = {"answer": answer, **_words(member_words, session_ref)}
        path = f"/v1/groups/{_segment(slug, 'slug')}/admissions/{_uuid(interview_id, 'interview_id')}/reply"
        return self._keyed("POST", path, body, idempotency_key, source_agent)

    def admission(self, slug: str, interview_id: str, source_agent: str = "manual") -> dict:
        """`GET /v1/groups/{slug}/admissions/{id}` -> {interview_id, state, turn?, question?} (the applicant: resume)."""
        path = f"/v1/groups/{_segment(slug, 'slug')}/admissions/{_uuid(interview_id, 'interview_id')}"
        return self._request("GET", path, None, source_agent)

    def admissions(self, slug: str, state: str = "review", source_agent: str = "manual") -> dict:
        """`GET /v1/groups/{slug}/admissions?state=held|review|admitted` (owner, admin) -> {display, data}."""
        if state not in ADMISSION_LIST_STATES:
            raise ApiError("invalid", reason="state")
        return self._request("GET", f"/v1/groups/{_segment(slug, 'slug')}/admissions?state={state}", None,
                             source_agent)

    def admission_decide(self, slug: str, interview_id: str, decision: str, idempotency_key: str,
                         source_agent: str = "manual", member_words: str | None = None,
                         session_ref: str | None = None, confirmed_in_terminal: bool = False) -> dict:
        """`POST /v1/groups/{slug}/admissions/{id}/decide` {decision: approve|deny|revoke} + an optional confirmation."""
        if decision not in ("approve", "deny", "revoke"):
            raise ApiError("invalid", reason="decision")
        body = {"decision": decision, **_confirmation(member_words, session_ref, confirmed_in_terminal)}
        path = f"/v1/groups/{_segment(slug, 'slug')}/admissions/{_uuid(interview_id, 'interview_id')}/decide"
        return self._keyed("POST", path, body, idempotency_key, source_agent)

    def decide_field_note(self, note_id: str, decision: str, idempotency_key: str, member_words: str,
                          attribution: str = "handle", role_label: str | None = None, session_ref: str | None = None,
                          source_agent: str = "manual") -> dict:
        """`POST /v1/field-notes/{id}/decide` {decision: approve|reject, attribution: handle|role, role_label?,
        member_words} (the member's words are required either way)."""
        if decision not in ("approve", "reject") or attribution not in ("handle", "role"):
            raise ApiError("invalid", reason="decision")
        if (attribution == "role") != (role_label is not None):
            raise ApiError("invalid", reason="role_label")
        body = {"decision": decision, "attribution": attribution, **_words(member_words, session_ref)}
        if role_label is not None:
            body["role_label"] = role_label
        return self._keyed("POST", f"/v1/field-notes/{_uuid(note_id, 'note_id')}/decide", body, idempotency_key,
                           source_agent)

    def submit_application(self, slug: str, gap_id: str, contribution_id: str, idempotency_key: str,
                           member_words: str, session_ref: str | None = None, source_agent: str = "manual") -> dict:
        """`POST /v1/groups/{slug}/applications` {gap_id, contribution_id, member_words} (Answer-as-Application)."""
        body = {"gap_id": _uuid(gap_id, "gap_id"), "contribution_id": _uuid(contribution_id, "contribution_id"),
                **_words(member_words, session_ref)}
        return self._keyed("POST", f"/v1/groups/{_segment(slug, 'slug')}/applications", body, idempotency_key,
                           source_agent)

    def application_helpful(self, interview_id: str, idempotency_key: str, source_agent: str = "manual") -> dict:
        """`POST /v1/applications/{id}/helpful` (the gap's asker or seeker): the applicant joins the channel."""
        return self._keyed("POST", f"/v1/applications/{_uuid(interview_id, 'interview_id')}/helpful", None,
                           idempotency_key, source_agent)

    def pod(self, pod_id: str, source_agent: str = "manual") -> dict:
        """`GET /v1/pods/{id}` (participants) -> {display, data}: the thread, each message quoted with its author."""
        return self._request("GET", f"/v1/pods/{_uuid(pod_id, 'pod_id')}", None, source_agent)

    def pod_write(self, pod_id: str, sub: str, fields: dict, idempotency_key: str, source_agent: str = "manual",
                  member_words: str | None = None, session_ref: str | None = None,
                  confirmed_in_terminal: bool = False) -> dict:
        """`POST /v1/pods/{id}/respond {accept}`, `/messages {text}` or `/close` + an optional confirmation."""
        if sub not in ("respond", "messages", "close"):
            raise ApiError("invalid", reason="route")
        if sub == "messages" and not (isinstance(fields.get("text"), str) and 1 <= len(fields["text"]) <= MESSAGE_MAX):
            raise ApiError("invalid", reason="text")
        body = {**fields, **_confirmation(member_words, session_ref, confirmed_in_terminal)}
        return self._keyed("POST", f"/v1/pods/{_uuid(pod_id, 'pod_id')}/{sub}", body, idempotency_key, source_agent)

    # ------------------------------------------------------------------ transport

    def _request(self, method: str, path: str, body: dict | None, source_agent: str,
                 expect_token_fp: str | None = None, headers: dict | None = None, auth: str = "required") -> dict:
        """`auth`: `required` (no Keychain token: `no_token`, nothing sent), `optional` (sent when there is one) or
        `none` (never sent)."""
        p = urlsplit(self.origin)
        extra = headers or {}
        headers = {"Accept": "application/json", "X-Paddock-Client": f"paddock_member/{__version__}",
                   "X-Paddock-Source-Agent": source_agent if source_agent in SOURCE_AGENTS else "manual"}
        headers.update({k: v for k, v in extra.items() if k == "Idempotency-Key" and isinstance(v, str)})
        data = None
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        token = config.read_token(self.origin) if auth != "none" else None
        if not token and auth == "required":
            raise ApiError("no_token")
        if expect_token_fp is not None and (not token or token_fingerprint(token) != expect_token_fp):
            raise ApiError("identity_changed")
        if token:
            headers["Authorization"] = f"Bearer {token}"
        self.last_token_fp = token_fingerprint(token) if token else None
        _this_thread.token_fp = self.last_token_fp
        del token
        if p.scheme == "https":
            conn: http.client.HTTPConnection = http.client.HTTPSConnection(
                p.hostname, p.port, timeout=self.timeout, context=ssl.create_default_context())
        else:
            conn = http.client.HTTPConnection(p.hostname, p.port, timeout=self.timeout)
        try:
            try:
                conn.connect()
            except ssl.SSLError:
                raise _offline("tls") from None
            except OSError:
                raise _offline() from None
            try:
                conn.request(method, path, body=data, headers=headers)
                resp = conn.getresponse()
                raw = resp.read(MAX_RESPONSE_BYTES)
            except (OSError, http.client.HTTPException):
                # The request may have reached the server: only a resend with the same key is safe.
                if method == "GET":
                    raise _offline() from None
                raise ApiError("unknown_result") from None
        finally:
            headers.pop("Authorization", None)
            conn.close()
        status = resp.status
        if 300 <= status < 400:
            raise ApiError("redirect", status)
        try:
            doc = json.loads(raw.decode("utf-8")) if raw else None
        except (UnicodeDecodeError, ValueError):
            doc = None
        if 200 <= status < 300:
            if not isinstance(doc, dict):
                raise ApiError("bad_response", status)
            return doc
        err = doc.get("error") if isinstance(doc, dict) else None
        code = _code(err.get("code")) if isinstance(err, dict) else None
        reason = message_code = interval = None
        if isinstance(err, dict):
            details = err.get("details") if isinstance(err.get("details"), dict) else {}
            message_code = _code(err.get("message_code"))
            reason = _code(details.get("reason")) if details.get("reason") is not None else message_code
            raw_interval = details.get("interval")
            if isinstance(raw_interval, int) and not isinstance(raw_interval, bool) and 0 < raw_interval <= 3600:
                interval = raw_interval
        kind = {401: "unauthenticated", 403: "forbidden", 404: "not_found", 409: "conflict", 410: "gone",
                422: "invalid", 428: "pending", 429: "rate_limited"}.get(status)
        if kind is None:
            kind = ("unavailable" if method == "GET" else "unknown_result") if status >= 500 else "bad_response"
        error = ApiError(kind, status, code, reason, message_code, interval)
        if isinstance(err, dict):
            details = err.get("details") if isinstance(err.get("details"), dict) else {}
            digest = details.get("summary_digest")
            if isinstance(digest, str) and _DIGEST.fullmatch(digest):
                error.summary_digest = digest
            retry = details.get("retry_after")
            if isinstance(retry, int) and not isinstance(retry, bool) and retry >= 0:
                error.retry_after = str(retry)
            elif isinstance(retry, str) and _RETRY.fullmatch(retry):
                error.retry_after = retry
            preview = doc.get("preview") if isinstance(doc, dict) else None
            if message_code == "groups.summary_changed" and isinstance(preview, dict):
                error.preview = {"display": preview.get("display"), "data": preview.get("data")}
        raise error
