"""A fake Paddock API on a local `http.server` that records every request. It keeps the server's observable contract
for the three contribution routes:
Bearer token -> member, `POST /v1/contributions` idempotent per (member, idempotency_key), `GET /v1/me`,
`POST /v1/contributions/{id}/retract`, and the error body `{"error": {"code", "message_code", "details"}}`.
The Paddock inbox routes: `GET /v1/inbox` ({"items", "unread"}; an item
is `new` only in the response that first returns it), `GET /v1/inbox/summary` ({"new", "items": [{"id", "kind",
"title", "body_preview"}]} for the new items, no state change, no body for a `message` (M4-37); `summary_delay`
holds the answer back),
`POST /v1/inbox/{delivery_id}/respond` (Idempotency-Key header; body {"response": "accepted"|"declined",
"confirmed_in_terminal": true} or {"response", "member_words": 1-500, "session_ref"?} (M4-32: relayed by the
member's agent); 200 {"status": "recorded"}, 409 invalid_state, 400 confirmation_required),
`PUT /v1/me/contact` ({"text": <=200} -> {"contact_text"}) and `contact_text` in `GET /v1/me`.
`PUT /v1/me/card-types` ({types: {<field>: bool}} + one confirmation; changes `sharing_scope` in `GET /v1/me`).
Messages between connected members (M4-32 contract): `POST /v1/connections/{id}/messages` ({"text": 1-2000,
"member_words"?, "session_ref"?}, Idempotency-Key; 201 {"message_id"}, 404 not_found for anyone outside the
connection or an unknown id, 409 connection_closed, 422 secret_detected, 429 rate_limited), `GET
/v1/connections/{id}/messages?limit=50` ({"connection": {"id", "topic", "other": {"display"}, "open"}, "messages":
[{"id", "from": "me"|"other", "text", "created_at"}]}) and `POST /v1/connections/{id}/close` (optional body
{"member_words", "session_ref"?}, M4-37; 200 {"status": "closed"}). A message also appears in the receiver's inbox
as a kind `message` item.
Login, devices and profile (identity-and-groups §3.2, §3.5, §12, §14; the M11-02 contract block; bodies of
`paddock/core/contracts/identity_api.py`): `POST /v1/auth/login/start` (no auth needed; a valid Bearer token is the
same-device proof, ADR-023 [023.3]: the login still ends as the member of the signed-in identity, `login_member`, and
`same_device` records whether the token was that member's; 503 `login.closed` while `login_open` is False), `POST /v1/auth/login/poll` (body
{poll_token, notice_version, consent}; 409 `login.notice_outdated` for another version or digest, 422 `invalid_input`
for a consent of neither shape, 410 `login.expired` for an unknown or ended poll token; then the next step of
`poll_plan`: `pending` 428, `("slow_down", n)` 429 {interval: n}, `denied` / `email_unverified` 403,
`expired` 410, `unavailable` 503 `login.provider_unavailable`, `ok` 200 {token, member,
needs_handle, handle_suggestion?} once), `POST /v1/auth/logout`, `GET /v1/me/devices`, `POST
/v1/me/devices/{id}/revoke`, `GET /v1/me/profile`, `PATCH /v1/me/profile` (Idempotency-Key, one confirmation: 400
`confirmation_required` / 422 for both; 409 `profile.handle_taken`, 422 `profile.secret_detected`, 422 `invalid_input`).
Groups (identity-and-groups §4, §5, §8.1, §8.7, §12, §14; bodies of `paddock/core/contracts/groups_api.py`, answers
`{"display": DisplayBlock, "data": {...}}` of `display.py`): `FakeGroups` (`server.g`) keeps groups, memberships,
requests, invites and the requester summary, and answers every group route of §12 (M11-03, M11-04 and M11-11's
`topics`, `members`, `members/{handle}`, `connect`) the way the Spec says: 404 `groups.not_found` for a group the
caller may not see, 403 `groups.forbidden` for a member calling an admin route, 400 `confirmation_required` without a
confirmation and 422 with both, 422 without `Idempotency-Key`, 409 `groups.summary_changed` with `details.summary_digest`
and the new `preview`, 410 `groups.invite_unavailable`. `GET /v1/groups/mine` gives each group's `group_id` as well
(see `MINE_HAS_GROUP_ID`). `POST /v1/contributions` checks `audience_group_ids` against the member's active groups
(422 `contribution.invalid_audience`, `details.indexes`). `server.g.answers[(method, path)] = (status, doc)` replaces
one answer (unknown display fields, hostile actions).
Mission 12 (channel-knowledge §11, §15; M12-03 relaxations): group, profile and inbox-respond writes take an optional
confirmation (none is fine, both is 422); `share-existing` still needs one (400 `confirmation_required`).
`GET /v1/inbox?peek=true` returns the items without marking them. Channel knowledge routes (`POST /v1/ask`,
`GET /v1/cards/{id}`, `GET /v1/groups/{slug}/questions`, `GET /v1/questions/{id}`, `POST /v1/questions/{id}/helpful`)
answer what a test put in `server.knowledge[(method, path without query)] = (status, doc)`, else 404 `not_found`;
so do the channel points and profile routes (`GET /v1/groups/{slug}/points`, `GET /v1/groups/{slug}/profile`,
`POST /v1/groups/{slug}/profile/{version}/decide`) and, without any login, the public routes
(`GET /v1/public/channels`, `GET /v1/public/channels/{slug}`; else 404 `channels.not_found`).
Insight cards and the account (channel-knowledge §9, §10, §15): `POST /v1/insights/{id}/decide` ({decision:
approve|decline} + a confirmation, required to approve: 400 `confirmation_required`; 422 without `Idempotency-Key`;
404 `insights.not_found` unless `server.insights[id]` names the caller as the other person; 200 {display, data:
{state}}) and `DELETE /v1/me` ({handle} + one confirmation: 400 `confirmation_required`, 400 `account.handle_mismatch`
for another handle; 200 {display, data: {status: deleted}}, after which the member's tokens no longer work).
`FakeServer(https=True)` serves TLS with a throw-away self-signed certificate (`cafile`, made with `openssl`; the client
trusts it through `SSL_CERT_FILE`).
The Paddock server's own test suite checks the real API against the same contract.
"""
from __future__ import annotations

import json
import os
import re
import secrets as py_secrets
import shutil
import ssl
import subprocess
import tempfile
import threading
from urllib.parse import parse_qs, urlsplit
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from fixtures.sessions import TOKEN_A, TOKEN_A2, TOKEN_B
from paddock_member.local import secrets

MEMBER_A = "11111111-1111-4111-8111-111111111111"
MEMBER_B = "22222222-2222-4222-8222-222222222222"
MEMBER_NEW = "33333333-3333-4333-8333-333333333333"
# The server's notice v3 digest (paddock/core/contracts/notice.py NOTICE_DIGEST, summary + full), written here so that the client's
# own copy of the notice is checked against the server's value, not against itself.
SERVER_NOTICE_VERSION = 3
SERVER_NOTICE_DIGEST = "37f3d38f660398b4"
HANDLE_RULE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{1,28}[a-z0-9])$")
RESERVED_HANDLES = {"admin", "paddock", "operator", "system", "support", "help", "me", "everyone"}
VERIFICATION_URI = "https://login.paddock.test/device"


class FakeServer:
    def __init__(self, https: bool = False):
        self.https = https
        self.cafile: str | None = None
        self.requests: list[dict] = []
        self.members = {TOKEN_A: MEMBER_A, TOKEN_A2: MEMBER_A, TOKEN_B: MEMBER_B}
        self.contributions: dict[tuple[str, str], str] = {}      # (member, idempotency_key) -> contribution_id
        self.audiences: dict[str, list[str]] = {}                # contribution_id -> group slugs
        self.categories = {c: True for c in ("interests", "resources", "technical_problems", "solved", "projects",
                                            "availability")}
        self.redirect_to: str | None = None
        self.lose_next_response = False      # process the next POST, then drop the connection without answering
        self.status_override: int | None = None
        self.inbox: dict[str, list[dict]] = {}                    # member -> InboxItems
        self.responses: dict[tuple[str, str], dict] = {}          # (member, delivery_id) -> {"response", "key"}
        self.respond_extra: dict = {}           # fields a (faulty) server might add to the respond answer
        self.contacts: dict[str, str] = {}
        self.summary_delay = 0.0                # seconds the summary answer is held back (a slow server)
        self.summary_message_bodies = False     # True: a faulty server that still sends message bodies (M4-37)
        # opportunity id -> {"members": [a, b], "names": {member: display}, "topic", "open", "messages": [...]}
        self.connections: dict[str, dict] = {}
        self.message_keys: dict[tuple[str, str], str] = {}        # (member, Idempotency-Key) -> message_id
        self.message_limit = 50                 # per member per day
        self.thread_extra: dict = {}            # fields a (faulty) server might add to the thread answer
        # login, devices, profile
        self.login_open = True
        self.poll_plan: list = ["ok"]           # one step per poll of an attempt; the last step repeats
        self.start_extra: dict = {}             # fields to change in the start answer (None: leave the field out)
        self.interval = 6
        self.expires_in = 300
        self.next_poll_token: str | None = None
        self.next_token: str | None = None
        self.needs_handle = True
        self.handle_suggestion: str | None = "avery-sample"
        self.login_member = MEMBER_NEW          # the member of the identity that signs in at the provider
        self.same_device: list[bool] = []       # per finished login: did login/start carry that member's own token
        self.attempts: dict[str, dict] = {}     # poll_token -> {"state", "polls", "claim", "label", "consent"}
        self.devices: dict[str, dict] = {}      # token -> {"credential_id", "label", "created_at", "expires_at"}
        self.revoked: list[str] = []
        self.profiles: dict[str, dict] = {}     # member -> {"handle", "display_name", "bio", "profile_hidden"}
        self.profile_patches: list[dict] = []
        self.raw_error: tuple[int, dict] | None = None   # (status, body) answered to every request (a hostile server)
        self.lock = threading.Lock()
        self.g = FakeGroups(self)
        self.knowledge: dict[tuple[str, str], tuple[int, dict]] = {}
        self.insights: dict[str, dict] = {}     # contribution id -> {"counterpart": member, "state": "pending", ...}
        self.deleted: list[str] = []            # members whose account was deleted
        server = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _body(self):
                n = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(n) if n else b""
                try:
                    return json.loads(raw) if raw else None
                except ValueError:
                    return raw.decode("utf-8", "replace")

            def _send(self, status, doc, headers=None):
                data = json.dumps(doc).encode()
                self.send_response(status)
                for k, v in (headers or {}).items():
                    self.send_header(k, v)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def _error(self, status, code, reason=None):
                self._send(status, {"error": {"code": code, "message_code": code,
                                              "details": {"reason": reason} if reason else {}}})

            def _handle(self, method):
                body = self._body() if method in ("POST", "PUT", "PATCH", "DELETE") else None
                rec = {"method": method, "path": self.path, "headers": {k.lower(): v for k, v in self.headers.items()},
                       "body": body}
                with server.lock:
                    server.requests.append(rec)
                if server.redirect_to:
                    self.send_response(302)
                    self.send_header("Location", server.redirect_to + self.path)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                if server.status_override:
                    return self._error(server.status_override, "unavailable")
                if server.raw_error:
                    return self._send(*server.raw_error)
                auth = rec["headers"].get("authorization", "")
                token = auth[7:] if auth.startswith("Bearer ") else None
                member = server.members.get(token) if token else None
                plain = urlsplit(self.path).path
                if plain.startswith("/v1/public/"):                     # no login, whoever asks
                    hit = server.knowledge.get((method, plain))
                    return self._send(*hit) if hit else self._error(404, "channels.not_found")
                if method == "POST" and self.path == "/v1/auth/login/start":
                    return self._login_start(body, member)
                if method == "POST" and self.path == "/v1/auth/login/poll":
                    return self._login_poll(body)
                if member is None:
                    return self._error(401, "unauthenticated")
                if method == "POST" and self.path == "/v1/auth/logout":
                    with server.lock:
                        server.members.pop(token, None)
                        server.devices.pop(token, None)
                        server.revoked.append(token)
                    return self._send(200, {"status": "revoked"})
                if self.path == "/v1/me/devices" or self.path.startswith("/v1/me/devices/"):
                    return self._devices(method, member, token)
                if self.path == "/v1/me/profile":
                    return self._profile(method, member, body, rec["headers"])
                if method == "PUT" and self.path == "/v1/me/card-types":
                    return self._card_types(body, rec["headers"])
                if method == "DELETE" and self.path == "/v1/me":
                    return self._delete_me(member, body, rec["headers"])
                if method == "POST" and re.fullmatch(r"/v1/insights/[0-9a-f-]{36}/decide", plain):
                    return self._decide_insight(member, plain.split("/")[3], body, rec["headers"])
                if method == "GET" and self.path == "/v1/me":
                    mine = [{"contribution_id": cid, "sharing_category": "solved", "state": "pending_check",
                             "kind": "contribute", "created_at": "2026-12-02T00:00:00Z", "revisions": [],
                             "audience_groups": server.audiences.get(cid, [])}
                            for (m, _), cid in server.contributions.items() if m == member]
                    prof = server.profile_of(member)
                    return self._send(200, {"member_id": member, "contributions": mine, "context": {},
                                            "handle": prof["handle"], "display_name": prof["display_name"],
                                            "groups_count": 0,
                                            "contact_text": server.contacts.get(member),
                                            "sharing_scope": {"schema": 1, "categories": dict(server.categories),
                                                              "confirm_before_share": False},
                                            "field_added_later": {"ignored": True}})
                if plain == "/v1/ask" or plain.startswith(("/v1/cards/", "/v1/questions/")) or (
                        plain.startswith("/v1/groups/") and plain.endswith(("/questions", "/points", "/profile"))) or \
                        re.fullmatch(r"/v1/groups/[a-z0-9-]+/profile/[0-9]+/decide", plain):
                    hit = server.knowledge.get((method, plain))
                    if hit is None:
                        return self._error(404, "not_found")
                    return self._send(*hit)
                if method == "GET" and self.path == "/v1/inbox?peek=true":
                    items = json.loads(json.dumps(server.inbox.get(member, [])))
                    return self._send(200, {"items": items,
                                            "unread": sum(1 for i in items if i.get("status") == "new")})
                if self.path.startswith("/v1/groups") or self.path == "/v1/invites/preview":
                    status, doc = server.g.route(method, self.path, member, body, rec["headers"])
                    return self._send(status, doc)
                if method == "POST" and self.path == "/v1/contributions":
                    audience = (body or {}).get("audience_group_ids") if isinstance(body, dict) else None
                    if audience is not None:
                        mine = server.g.active_group_ids(member)
                        bad = [i for i, gid in enumerate(audience) if gid not in mine]
                        if bad:
                            return self._send(422, {"error": {"code": "invalid_input",
                                                              "message_code": "contribution.invalid_audience",
                                                              "details": {"indexes": bad}}})
                    key = (member, (body or {}).get("idempotency_key"))
                    with server.lock:
                        cid = server.contributions.setdefault(key, str(uuid.uuid4()))
                        ids = audience if audience is not None else [
                            g["group_id"] for g in server.g.groups.values()
                            if g["members"].get(member, {}).get("sharing_mode") == "auto"]
                        server.audiences.setdefault(cid, sorted(g["slug"] for g in server.g.groups.values()
                                                                if g["group_id"] in ids))
                    if server.lose_next_response:
                        server.lose_next_response = False
                        self.close_connection = True
                        return
                    return self._send(202, {"contribution_id": cid, "revision_id": str(uuid.uuid4()),
                                            "state": "pending_check", "proposals": []})
                if method == "GET" and self.path == "/v1/inbox/summary":
                    if server.summary_delay:
                        time.sleep(server.summary_delay)
                    new = [i for i in server.inbox.get(member, []) if i.get("status") == "new"]
                    return self._send(200, {"new": len(new), "items": [
                        {"id": i.get("id"), "kind": i.get("kind"), "title": i.get("title"),
                         "body_preview": "" if i.get("kind") == "message" and not server.summary_message_bodies
                         else (i.get("body") or "")[:600]} for i in reversed(new)]})
                if method == "GET" and self.path == "/v1/inbox":
                    # Like the real server: an item is `new` only in the response that first returns it.
                    with server.lock:
                        items = json.loads(json.dumps(server.inbox.get(member, [])))
                        for i in server.inbox.get(member, []):
                            if i.get("status") == "new":
                                i["status"] = "seen"
                    return self._send(200, {"items": items,
                                            "unread": sum(1 for i in items if i.get("status") == "new")})
                if method == "POST" and self.path.startswith("/v1/inbox/") and self.path.endswith("/respond"):
                    return self._respond(member, self.path.split("/")[3], body, rec["headers"])
                if method == "PUT" and self.path == "/v1/me/contact":
                    text = (body or {}).get("text") if isinstance(body, dict) else None
                    if not isinstance(text, str) or not text.strip() or len(text) > 200:
                        return self._error(422, "invalid", "contact_text")
                    server.contacts[member] = text
                    return self._send(200, {"contact_text": text})
                if self.path.startswith("/v1/connections/"):
                    return self._connection(method, member, body, rec["headers"])
                if method == "POST" and self.path.startswith("/v1/contributions/") and self.path.endswith("/retract"):
                    cid = self.path.split("/")[3]
                    return self._send(202, {"contribution_id": cid, "state": "retracted", "in_flight_receipts": []})
                return self._error(404, "not_found")

            def _card_types(self, body, headers):
                """`PUT /v1/me/card-types` (identity-and-groups §11.2, §12; M11-20): `types` of the server's card type
                fields, exactly one confirmation, an Idempotency-Key. Answers `{display, data: {card_types}}`."""
                if not headers.get("idempotency-key"):
                    return self._lerr(422, "invalid_input", "invalid_input")
                if not isinstance(body, dict):
                    return self._lerr(422, "invalid_input", "invalid_input")
                words = body.get("member_words")
                terminal = body.get("confirmed_in_terminal") is True
                if words is None and not terminal:
                    return self._lerr(400, "invalid_input", "confirmation_required")
                if words is not None and terminal or set(body) - {"types", "member_words", "session_ref",
                                                                 "confirmed_in_terminal"}:
                    return self._lerr(422, "invalid_input", "invalid_input")
                types = body.get("types")
                if not isinstance(types, dict) or not types or any(
                        k not in server.categories or not isinstance(v, bool) for k, v in types.items()):
                    return self._lerr(422, "invalid_input", "invalid_input")
                with server.lock:
                    server.categories.update(types)
                    now = dict(server.categories)
                return self._send(200, {"display": {"title": "Card types updated", "body": "", "quoted": [],
                                                    "facts": [], "items": [], "actions": []},
                                        "data": {"card_types": now}})

            def _confirmed(self, body) -> bool:
                words = body.get("member_words") if isinstance(body, dict) else None
                return (isinstance(body, dict) and body.get("confirmed_in_terminal") is True) or (
                    isinstance(words, str) and bool(words.strip()))

            def _decide_insight(self, member, iid, body, headers):
                if not headers.get("idempotency-key"):
                    return self._lerr(422, "invalid_input", "invalid_input")
                decision = body.get("decision") if isinstance(body, dict) else None
                if decision not in ("approve", "decline"):
                    return self._lerr(422, "invalid_input", "invalid_input")
                if decision == "approve" and not self._confirmed(body):
                    return self._lerr(400, "invalid_input", "confirmation_required")
                row = server.insights.get(iid)
                if row is None or row.get("counterpart") != member:
                    return self._lerr(404, "not_found", "insights.not_found")
                with server.lock:
                    if row.get("state", "pending") == "pending":
                        row["state"] = "approved" if decision == "approve" else "declined"
                        row["words"] = body.get("member_words")
                return self._send(200, {"display": {"title": f"Card {row['state']}"}, "data": {"state": row["state"]}})

            def _delete_me(self, member, body, headers):
                if not headers.get("idempotency-key"):
                    return self._lerr(422, "invalid_input", "invalid_input")
                if not self._confirmed(body):
                    return self._lerr(400, "invalid_input", "confirmation_required")
                if not isinstance(body, dict) or body.get("handle") != server.profile_of(member).get("handle"):
                    return self._lerr(400, "invalid_input", "account.handle_mismatch")
                with server.lock:
                    for tok in [t for t, m in server.members.items() if m == member]:
                        server.members.pop(tok, None)
                    server.deleted.append(member)
                    server.profile_of(member)["handle"] = None
                return self._send(200, {"display": {"title": "Account deleted"}, "data": {"status": "deleted"}})

            def _lerr(self, status, code, message_code, details=None):
                self._send(status, {"error": {"code": code, "message_code": message_code, "details": details or {}}})

            def _login_start(self, body, claim):
                if not isinstance(body, dict) or set(body) != {"client_label", "client_version"} \
                        or not isinstance(body["client_label"], str) or not 1 <= len(body["client_label"]) <= 64 \
                        or not isinstance(body["client_version"], str) or not 1 <= len(body["client_version"]) <= 64:
                    return self._lerr(422, "invalid_input", "invalid_input")
                if not server.login_open:
                    return self._lerr(503, "unavailable", "login.closed")
                poll_token = server.next_poll_token or "plt_" + py_secrets.token_urlsafe(16)
                server.next_poll_token = None
                code = "RRGQ-BJVS"
                with server.lock:
                    server.attempts[poll_token] = {"state": "pending", "polls": 0, "claim": claim,
                                                   "label": body["client_label"]}
                doc = {"poll_token": poll_token, "user_code": code, "verification_uri": VERIFICATION_URI,
                       "verification_uri_complete": f"{VERIFICATION_URI}?user_code={code}",
                       "expires_in": server.expires_in, "interval": server.interval}
                doc.update(server.start_extra)
                return self._send(200, {k: v for k, v in doc.items() if v is not None})

            def _login_poll(self, body):
                if not isinstance(body, dict) or set(body) != {"poll_token", "notice_version", "consent"} \
                        or not isinstance(body["poll_token"], str) or not isinstance(body["notice_version"], int):
                    return self._lerr(422, "invalid_input", "invalid_input")
                consent = body["consent"]
                words = consent.get("member_words") if isinstance(consent, dict) else None
                if consent == {"method": "terminal"}:
                    pass
                elif (isinstance(consent, dict) and consent.get("method") == "member_words"
                      and set(consent) <= {"method", "member_words", "session_ref", "notice_digest"}
                      and isinstance(words, str) and words.strip() and len(words) <= 500
                      and isinstance(consent.get("notice_digest"), str)
                      and re.fullmatch(r"[0-9a-f]{16}", consent["notice_digest"])):
                    if consent["notice_digest"] != SERVER_NOTICE_DIGEST:
                        return self._lerr(409, "forbidden", "login.notice_outdated")
                else:
                    return self._lerr(422, "invalid_input", "invalid_input")
                if body["notice_version"] != SERVER_NOTICE_VERSION:
                    return self._lerr(409, "forbidden", "login.notice_outdated")
                with server.lock:
                    attempt = server.attempts.get(body["poll_token"])
                    if attempt is None or attempt["state"] != "pending":
                        return self._lerr(410, "not_found", "login.expired")
                    step = server.poll_plan[min(attempt["polls"], len(server.poll_plan) - 1)]
                    attempt["polls"] += 1
                    attempt["consent"] = consent
                    if isinstance(step, tuple) and step[0] == "slow_down":
                        return self._lerr(429, "forbidden", "login.slow_down", {"interval": step[1]})
                    simple = {"pending": (428, "forbidden", "login.pending", None),
                              "denied": (403, "forbidden", "login.denied", "denied"),
                              "email_unverified": (403, "forbidden", "login.email_unverified", "failed"),
                              "expired": (410, "not_found", "login.expired", "expired"),
                              "unavailable": (503, "unavailable", "login.provider_unavailable", None)}
                    if step in simple:
                        status, code, mc, end = simple[step]
                        if end:
                            attempt["state"] = end
                        return self._lerr(status, code, mc)
                    attempt["state"] = "succeeded"
                    token = server.next_token or "pdt_" + py_secrets.token_urlsafe(32)
                    server.next_token = None
                    member = server.login_member                  # never the claim's member (no linking)
                    server.same_device.append(attempt["claim"] == member)
                    server.members[token] = member
                    server.devices[token] = {"credential_id": str(uuid.uuid4()), "label": attempt["label"],
                                             "created_at": "2026-12-03T00:00:00Z", "expires_at": "2027-03-03T00:00:00Z"}
                    prof = server.profile_of(member)
                doc = {"token": token, "member": {"member_id": member, "handle": prof["handle"],
                                                  "display_name": prof["display_name"]},
                       "needs_handle": server.needs_handle and not prof["handle"]}
                if doc["needs_handle"] and server.handle_suggestion:
                    doc["handle_suggestion"] = server.handle_suggestion
                return self._send(200, doc)

            def _devices(self, method, member, token):
                with server.lock:
                    for t, m in server.members.items():
                        if m == member and t not in server.devices:
                            server.devices[t] = {"credential_id": str(uuid.uuid5(uuid.NAMESPACE_URL, t)),
                                                 "label": "Earlier Mac", "created_at": "2026-11-01T00:00:00Z",
                                                 "expires_at": "2027-01-30T00:00:00Z"}
                    mine = [(t, d) for t, d in server.devices.items() if server.members.get(t) == member]
                if method == "GET" and self.path == "/v1/me/devices":
                    devices = [{**d, "current": t == token} for t, d in mine]
                    display = {"title": "Your devices", "body": f"{len(devices)} device(s) logged in",
                               "quoted": [], "facts": [], "actions": [],
                               "items": [{"title": d["label"] or "-", "body": "", "quoted": [], "items": [],
                                          "facts": [{"label": "Logged in", "value": d["created_at"]}]
                                          + ([{"label": "This Mac", "value": "yes"}] if d["current"] else []),
                                          "actions": []} for d in devices]}
                    return self._send(200, {"display": display, "data": {"devices": devices}})
                segs = self.path.split("/")              # ["", "v1", "me", "devices", id, "revoke"]
                if method == "POST" and len(segs) == 6 and segs[5] == "revoke":
                    hit = next((t for t, d in mine if d["credential_id"] == segs[4]), None)
                    if hit is None:
                        return self._lerr(404, "not_found", "not_found")
                    with server.lock:
                        server.members.pop(hit, None)
                        server.devices.pop(hit, None)
                        server.revoked.append(hit)
                    return self._send(200, {"status": "revoked"})
                return self._error(404, "not_found")

            def _profile(self, method, member, body, headers):
                prof = server.profile_of(member)
                if method == "PATCH":
                    words = body.get("member_words") if isinstance(body, dict) else None
                    terminal = isinstance(body, dict) and body.get("confirmed_in_terminal") is True
                    if not isinstance(body, dict):
                        return self._lerr(422, "invalid_input", "invalid_input")
                    fields = {k: v for k, v in body.items() if k not in ("confirmed_in_terminal", "member_words",
                                                                        "session_ref")}
                    if (terminal and words is not None) or not headers.get("idempotency-key") or not fields \
                            or set(fields) - {"handle", "display_name", "bio", "profile_hidden"}:
                        return self._lerr(422, "invalid_input", "invalid_input")
                    hits = sorted({r for k in ("handle", "display_name", "bio") if isinstance(fields.get(k), str)
                                   for r in secrets.scan(fields[k])})
                    if hits:
                        return self._lerr(422, "invalid_input", "profile.secret_detected", {"rules": hits})
                    handle = fields.get("handle")
                    if handle is not None and (not isinstance(handle, str) or not HANDLE_RULE.match(handle)
                                               or handle in RESERVED_HANDLES):
                        return self._lerr(422, "invalid_input", "invalid_input", {"field": "handle"})
                    with server.lock:
                        if handle is not None and any(p.get("handle") == handle for m, p in server.profiles.items()
                                                      if m != member):
                            return self._lerr(409, "forbidden", "profile.handle_taken")
                        server.profile_patches.append({"member": member, "fields": fields, "member_words": words,
                                                       "session_ref": body.get("session_ref"),
                                                       "confirmed_in_terminal": terminal})
                        prof.update(fields)
                elif method != "GET":
                    return self._error(404, "not_found")
                facts = [{"label": "handle", "value": f"@{prof['handle']}" if prof["handle"] else "-"},
                         {"label": "Name", "value": prof["display_name"] or "-"},
                         {"label": "Hidden", "value": "yes" if prof["profile_hidden"] else "no"}]
                quoted = [{"by": "member", "text": prof["bio"], "flag": None}] if prof["bio"] else []
                display = {"title": "Your profile", "body": "Members of your channels see this profile.", "quoted": quoted,
                           "facts": facts, "items": [],
                           "actions": [{"label": "Change bio", "command": "paddock profile set --bio"}]}
                data = {**prof, "bio_state": "pending_check" if prof["bio"] else None,
                        "email": "avery@example.test"}
                return self._send(200, {"display": display, "data": data})

            def _respond(self, member, did, body, headers):
                key = headers.get("idempotency-key")
                if not isinstance(body, dict):
                    return self._error(400, "confirmation_required")
                words = body.get("member_words")
                if body.get("confirmed_in_terminal") is True and words is None:
                    method = "member_terminal"
                elif isinstance(words, str) and words.strip() and len(words) <= 500:
                    method = "agent_relayed"
                elif words is not None:
                    return self._error(422, "invalid", "member_words")
                else:
                    method = "no_confirmation"          # optional from Mission 12 on ([024.11])
                if not key or body.get("response") not in ("accepted", "declined"):
                    return self._error(422, "invalid")
                item = next((i for i in server.inbox.get(member, []) if i.get("id") == did), None)
                if item is None:
                    return self._error(404, "not_found")
                with server.lock:
                    prior = server.responses.get((member, did))
                    if prior is not None and prior["key"] != key:
                        return self._error(409, "invalid_state", "already_answered")
                    if prior is None and not item.get("respondable"):
                        return self._error(409, "invalid_state", "not_respondable")
                    server.responses[(member, did)] = {"response": body["response"], "key": key, "method": method,
                                                       "member_words": words, "session_ref": body.get("session_ref")}
                    item["status"], item["respondable"] = "answered", False
                return self._send(200, {"status": "recorded", **server.respond_extra})

            def _connection(self, method, member, body, headers):
                parts = urlsplit(self.path)
                segs = parts.path.split("/")              # ["", "v1", "connections", id, what]
                conn = server.connections.get(segs[3]) if len(segs) == 5 else None
                if conn is None or member not in conn["members"]:
                    return self._error(404, "not_found")
                other = next(m for m in conn["members"] if m != member)
                if method == "GET" and segs[4] == "messages":
                    limit = int((parse_qs(parts.query).get("limit") or ["50"])[0])
                    msgs = [{"id": m["id"], "from": "me" if m["sender"] == member else "other", "text": m["text"],
                             "created_at": m["created_at"], **server.thread_extra.get("message", {})}
                            for m in conn["messages"][-limit:]]
                    return self._send(200, {"connection": {"id": segs[3], "topic": conn["topic"],
                                                           "other": {"display": conn["names"][other],
                                                                     **server.thread_extra.get("other", {})},
                                                           "open": conn["open"],
                                                           **server.thread_extra.get("connection", {})},
                                            "messages": msgs})
                if method == "POST" and segs[4] == "close":
                    words = body.get("member_words") if isinstance(body, dict) else None
                    if body is not None and (not isinstance(body, dict) or set(body) - {"member_words", "session_ref"}
                                             or not isinstance(words, str) or not 1 <= len(words) <= 500):
                        return self._error(422, "invalid")
                    if words is not None and secrets.scan(words):
                        return self._error(422, "secret_detected", "secret_detected")
                    if conn["open"] and words is not None:          # only the first close records the words
                        conn["close_words"] = {"member": member, "member_words": words,
                                               "session_ref": body.get("session_ref")}
                    conn["open"] = False
                    return self._send(200, {"status": "closed"})
                if method == "POST" and segs[4] == "messages":
                    key = headers.get("idempotency-key")
                    text = (body or {}).get("text") if isinstance(body, dict) else None
                    words = (body or {}).get("member_words") if isinstance(body, dict) else None
                    if not key or not isinstance(text, str) or not 1 <= len(text) <= 2000 or (
                            words is not None and (not isinstance(words, str) or not 1 <= len(words) <= 500)):
                        return self._error(422, "invalid")
                    with server.lock:
                        if (member, key) in server.message_keys:
                            return self._send(201, {"message_id": server.message_keys[(member, key)]})
                        if not conn["open"]:
                            return self._error(409, "connection_closed")
                        if secrets.scan(text):
                            return self._error(422, "secret_detected", "secret_detected")
                        if sum(1 for m in conn["messages"] if m["sender"] == member) >= server.message_limit:
                            return self._error(429, "rate_limited")
                        mid = str(uuid.uuid4())
                        server.message_keys[(member, key)] = mid
                        conn["messages"].append({"id": mid, "sender": member, "text": text, "member_words": words,
                                                 "session_ref": body.get("session_ref"),
                                                 "created_at": "2026-12-02T10:00:00Z"})
                        server.inbox.setdefault(other, []).append(message_item(
                            segs[3], conn["names"][member], text, conn["topic"]))
                    if server.lose_next_response:
                        server.lose_next_response = False
                        self.close_connection = True
                        return
                    return self._send(201, {"message_id": mid})
                return self._error(404, "not_found")

            def do_GET(self):
                self._handle("GET")

            def do_POST(self):
                self._handle("POST")

            def do_PUT(self):
                self._handle("PUT")

            def do_PATCH(self):
                self._handle("PATCH")

            def do_DELETE(self):
                self._handle("DELETE")

        self._handler = Handler
        self.port = 0
        self.online = False
        self._tls = self._tls_context() if https else None
        self.go_online()
        self.url = f"{'https' if https else 'http'}://127.0.0.1:{self.port}"

    def _tls_context(self) -> ssl.SSLContext:
        """A throw-away self-signed certificate for 127.0.0.1 and localhost (`openssl`), and its server context."""
        openssl = shutil.which("openssl") or "/usr/bin/openssl"
        self._tls_dir = tempfile.mkdtemp(prefix="paddock-fake-tls-")
        key, cert = os.path.join(self._tls_dir, "key.pem"), os.path.join(self._tls_dir, "cert.pem")
        subprocess.run([openssl, "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1",
                        "-nodes", "-keyout", key, "-out", cert, "-days", "2", "-subj", "/CN=localhost",
                        "-addext", "subjectAltName=DNS:localhost,IP:127.0.0.1"], check=True, capture_output=True)
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(cert, key)
        self.cafile = cert
        return ctx

    def profile_of(self, member: str) -> dict:
        return self.profiles.setdefault(member, {"handle": None, "display_name": None, "bio": None,
                                                 "profile_hidden": False})

    def login_polls(self) -> list[dict]:
        return [r for r in self.requests if r["path"] == "/v1/auth/login/poll"]

    def login_starts(self) -> list[dict]:
        return [r for r in self.requests if r["path"] == "/v1/auth/login/start"]

    def go_online(self):
        """(Re)start on the same port, so the origin stays the same across an offline period."""
        self.httpd = ThreadingHTTPServer(("127.0.0.1", self.port), self._handler)
        if self._tls is not None:
            self.httpd.socket = self._tls.wrap_socket(self.httpd.socket, server_side=True)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        self.thread.start()
        self.online = True

    def go_offline(self):
        if self.online:
            self.httpd.shutdown()
            self.httpd.server_close()
            self.online = False

    def stop(self):
        self.go_offline()
        if self._tls is not None:
            shutil.rmtree(self._tls_dir, ignore_errors=True)

    def contribution_posts(self) -> list[dict]:
        return [r for r in self.requests if r["method"] == "POST" and r["path"] == "/v1/contributions"]

    def stored(self) -> int:
        return len(self.contributions)

    def connect(self, topic: str = "synthetic caching", names: tuple[str, str] = ("Avery Sample", "Rowan Example")
                ) -> str:
        """A connection between member A and member B (both accepted); returns its opportunity id."""
        cid = str(uuid.uuid4())
        self.connections[cid] = {"members": [MEMBER_A, MEMBER_B], "names": {MEMBER_A: names[0], MEMBER_B: names[1]},
                                 "topic": topic, "open": True, "messages": []}
        return cid

    def message_posts(self) -> list[dict]:
        return [r for r in self.requests if r["method"] == "POST" and r["path"].endswith("/messages")]

    def respond_posts(self) -> list[dict]:
        return [r for r in self.requests if r["method"] == "POST" and r["path"].startswith("/v1/inbox/")]


# ============================================================================================ groups

MINE_HAS_GROUP_ID = True
"""`GET /v1/groups/mine` gives each group's `group_id`. The merged server model (`MyGroupV1`) does not have it yet: the
client needs it to send `audience_group_ids` (a proposed Spec addition); without it the client falls back to the
server's default audience. Tests set `server.g.mine_has_group_id = False` for that case."""
PUBLIC_SENTENCE = ("The channel description is shown to everyone who finds the channel. Paddock operators can hide a "
                   "channel that breaks the rules.")
_SLUG = re.compile(r"^[a-z0-9](?:[a-z0-9-]{1,28}[a-z0-9])$")
_KEY = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.:/@+\-]{0,199}$")
POLICY_LABELS = {"open": "Open", "request": "Request to join", "invite": "Invite only"}


def block(title: str, body: str = "", quoted=(), facts=(), items=(), actions=()) -> dict:
    """A DisplayBlock (display.py) as JSON."""
    return {"title": title, "body": body, "quoted": [dict(q) for q in quoted],
            "facts": [{"label": k, "value": v} for k, v in facts], "items": list(items),
            "actions": [{"label": k, "command": v} for k, v in actions]}


def answer(display: dict, data: dict | None = None) -> dict:
    return {"display": display, "data": data or {}}


def gerror(message_code: str, status: int, code: str = "forbidden", **details) -> tuple[int, dict]:
    return status, {"error": {"code": code, "message_code": message_code, "details": details}}


NOT_FOUND = ("groups.not_found", 404, "not_found")


class FakeGroups:
    """The group side of the fake server (module docstring). Members are the fake server's member ids; handles come
    from `server.profile_of(member)["handle"]`."""

    def __init__(self, server: "FakeServer"):
        self.server = server
        self.groups: dict[str, dict] = {}
        self.codes: dict[str, str] = {}             # invite link code -> slug
        self.summary = {"building": [{"node_id": "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa", "name": "agent evaluation",
                                      "type": "Topic"}], "exploring": [], "looking_for": [], "can_help_with": [],
                        "solved": []}
        self.summary_changes_on_send = 0             # the next N requests with share_profile answer summary_changed
        self.leave_numbers = {"cards_only_here": 1, "cards_shared_here": 3, "pending_intros": 1}
        self.answers: dict[tuple[str, str], tuple[int, dict]] = {}
        self.writes: list[dict] = []
        self.mine_has_group_id = MINE_HAS_GROUP_ID

    # ------------------------------------------------------------------ world

    def add(self, slug: str, name: str | None = None, policy: str = "request", intro: str = "A synthetic group.",
            members: dict | None = None, intro_flag: str | None = None) -> dict:
        """A group; `members` = {member_id: role or (role, sharing_mode)}."""
        g = {"group_id": str(uuid.uuid4()), "slug": slug, "name": name or slug.title(), "policy": policy,
             "intro": intro, "intro_flag": intro_flag, "revision": 1, "members": {}, "requests": [], "invites": {}}
        for m, role in (members or {}).items():
            role, mode = role if isinstance(role, tuple) else (role, "auto")
            g["members"][m] = {"role": role, "sharing_mode": mode}
        self.groups[slug] = g
        return g

    def handle(self, member: str) -> str | None:
        return self.server.profile_of(member)["handle"]

    def member_by_handle(self, handle: str) -> str | None:
        return next((m for m, p in self.server.profiles.items() if p.get("handle") == handle), None)

    def active_group_ids(self, member: str) -> set[str]:
        return {g["group_id"] for g in self.groups.values() if member in g["members"]}

    def summary_digest(self) -> str:
        import hashlib
        canonical = json.dumps(self.summary, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]

    # ------------------------------------------------------------------ helpers

    def _visible(self, slug: str, member: str, code_ok: bool = False) -> dict | None:
        g = self.groups.get(slug)
        if g is None:
            return None
        if g["policy"] == "invite" and member not in g["members"] and not code_ok and not any(
                i.get("invitee") == member for i in g["invites"].values()):
            return None
        return g

    def _role(self, g: dict, member: str) -> str | None:
        m = g["members"].get(member)
        return m["role"] if m else None

    def _view(self, g: dict, member: str) -> tuple[int, dict]:
        role = self._role(g, member)
        admins = sorted(self.handle(m) or "-" for m, v in g["members"].items() if v["role"] in ("owner", "admin"))
        facts = [("Joining", POLICY_LABELS[g["policy"]]), ("Members", f"{len(g['members'])}"), ("Started", "2026-12"),
                 ("Admins", ", ".join(f"@{h}" for h in admins) or "-")]
        data = {"slug": g["slug"], "policy": g["policy"], "member_count": len(g["members"]),
                "created_at": "2026-12-01T00:00:00+00:00", "admins": admins,
                "topics": {"view": "outsider", "topics": [], "looking_for": [], "small": True,
                           "member_count": len(g["members"])}}
        quoted = [{"by": "group_admin", "text": g["intro"], "flag": g["intro_flag"]}]
        if role is None:
            actions = [("Ask to join", f"paddock channels request {g['slug']}")] if g["policy"] == "request" else \
                [("Join", f"paddock channels join {g['slug']}")]
            body = "You are not in this channel, so member names and cards are not shown."
        else:
            data.update(role=role, sharing_mode=g["members"][member]["sharing_mode"], revision=g["revision"])
            actions = [("Members", f"paddock channels members {g['slug']}"),
                       ("Leave", f"paddock channels leave {g['slug']}")]
            body = f"Your role: {role}"
        return 200, answer(block(f"{g['name']} (@{g['slug']})", body, quoted, facts, actions=actions), data)

    def _confirmation(self, body: object, headers: dict, required: bool = False) -> tuple[int, dict] | None:
        if not isinstance(body, dict):
            body = {}
        terminal = body.get("confirmed_in_terminal") is True
        words = body.get("member_words")
        has_words = isinstance(words, str) and words.strip() != ""
        if required and not terminal and not has_words:
            return gerror("confirmation_required", 400, "invalid_input", reason="confirmation_required")
        if terminal and words is not None or isinstance(words, str) and not 1 <= len(words) <= 500:
            return gerror("api.body_invalid", 422, "invalid_input")
        if not _KEY.match((headers.get("idempotency-key") or "").strip()):
            return gerror("api.idempotency_key_invalid", 422, "invalid_input")
        return None

    # ------------------------------------------------------------------ routes

    def route(self, method: str, path: str, member: str, body: object, headers: dict) -> tuple[int, dict]:
        split = urlsplit(path)
        query = {k: v[0] for k, v in parse_qs(split.query).items()}
        parts = split.path.split("/")[3:]                          # after /v1/groups
        if (method, split.path) in self.answers:
            return self.answers[(method, split.path)]
        if method in ("POST", "PUT", "PATCH", "DELETE") and split.path != "/v1/invites/preview":
            refused = self._confirmation(body, headers, required=split.path.endswith("/share-existing"))
            if refused is not None:
                return refused
            self.writes.append({"method": method, "path": split.path, "body": body})
        with self.server.lock:
            return self._route(method, split.path, parts, query, member, body if isinstance(body, dict) else {})

    def _route(self, method, path, parts, query, member, body) -> tuple[int, dict]:  # noqa: ANN001, C901
        if path == "/v1/invites/preview":
            slug = self.codes.get(body.get("code") or "")
            if slug is None or slug not in self.groups:
                return gerror("groups.invite_unavailable", 410, "not_found")
            status, doc = self._view(self.groups[slug], member)
            if self._role(self.groups[slug], member) is None:
                doc["display"]["actions"] = [{"label": "Join", "command": f"paddock channels join {slug}"}]
            return status, doc
        if path == "/v1/groups/mine" and method == "GET":
            out, items = [], []
            for g in sorted(self.groups.values(), key=lambda g: g["slug"]):
                if member in g["members"]:
                    m = g["members"][member]
                    row = {"slug": g["slug"], "role": m["role"], "sharing_mode": m["sharing_mode"], "new_intros": 0,
                           "pending_requests": sum(1 for r in g["requests"] if r["state"] == "pending")
                           if m["role"] in ("owner", "admin") else None}
                    if self.mine_has_group_id:
                        row["group_id"] = g["group_id"]
                    out.append(row)
                    items.append(block(f"{g['name']} (@{g['slug']})", f"{m['role']} · sharing {m['sharing_mode']}",
                                       actions=[("Details", f"paddock channels show {g['slug']}")]))
            waiting = [{"slug": g["slug"], "state": "pending", "created_at": "2026-12-02T00:00:00+00:00"}
                       for g in self.groups.values() for r in g["requests"]
                       if r["member"] == member and r["state"] == "pending"]
            return 200, answer(block(f"Your channels: {len(out)}", items=items,
                                     facts=[("Your waiting requests", ", ".join(f"@{w['slug']}" for w in waiting) or "none")]),
                               {"groups": out, "requests": waiting})
        if path == "/v1/groups" and method == "GET":
            q = (query.get("q") or "").lower()
            found = [g for g in self.groups.values() if g["policy"] != "invite" and (not q or q in g["name"].lower())]
            items = [block(f"{g['name']} (@{g['slug']})", f"{POLICY_LABELS[g['policy']]} · members {len(g['members'])}",
                           [{"by": "group_admin", "text": g["intro"], "flag": g["intro_flag"]}],
                           actions=[("Details", f"paddock channels show {g['slug']}")]) for g in found]
            data = {"groups": [{"slug": g["slug"], "policy": g["policy"], "member_count": len(g["members"]),
                                "created_at": "2026-12-01T00:00:00+00:00"} for g in found], "next_cursor": None}
            return 200, answer(block(f"Paddock channels · {len(items)}", items=items), data)
        if path == "/v1/groups" and method == "POST":
            slug = body.get("slug")
            if slug in self.groups:
                return gerror("groups.slug_taken", 409)
            g = self.add(slug, body.get("name"), body.get("policy") or "request", body.get("intro"), {member: "owner"})
            return 201, answer(block(f"Channel created: {g['name']} (@{slug})", "You are its admin (creator).",
                                     actions=[("Invite link", f"paddock channels invite {slug}")]),
                               {"slug": slug, "revision": 1})
        slug = parts[0] if parts else ""
        rest = "/".join(parts[1:])
        g = self._visible(slug, member, code_ok=(rest == "join" and bool(body.get("invite_code"))))
        if g is None or (rest == "join" and body.get("invite_code") and self.codes.get(body["invite_code"]) != slug):
            if rest == "join" and body.get("invite_code"):
                return gerror("groups.invite_unavailable", 410, "not_found")
            return gerror(*NOT_FOUND)
        role = self._role(g, member)
        admin = role in ("owner", "admin")
        member_only = rest in ("members", "leave-preview", "leave", "sharing", "share-existing",
                               "connect") or rest.startswith("members/") and method == "GET"
        admin_only = rest in ("requests", "invites") and method == "GET" or rest.startswith("requests/") and \
            rest.endswith("/decide") or rest == "invites" or rest.startswith("invites/") or (
            rest.startswith("members/") and method != "GET") or (rest == "" and method == "PATCH")
        if (member_only or admin_only) and role is None:
            return gerror(*NOT_FOUND)
        if admin_only and not admin:
            return gerror("groups.forbidden", 403)
        if rest == "" and method == "GET":
            return self._view(g, member)
        if rest == "" and method == "PATCH":
            if body.get("expected_revision") != g["revision"]:
                return gerror("groups.stale_revision", 409, "revision_conflict")
            for k in ("name", "intro", "policy"):
                if body.get(k) is not None:
                    g[k] = body[k]
            g["revision"] += 1
            return 200, answer(block(f"Channel updated: {g['name']} (@{slug})"), {"slug": slug, "revision": g["revision"]})
        if rest == "topics":
            view = "member" if role else "outsider"
            topics = [{"node_id": "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb", "name": "agent evaluation", "type": "Topic",
                       "member_count": 3, "members": ["avery", "rowan"] if role else [], "narrower": []}]
            return 200, answer(block(f"{g['name']} topic map", facts=[("agent evaluation", "3 members")]),
                               {"view": view, "topics": topics, "looking_for": [], "small": False,
                                "member_count": len(g["members"])})
        if rest == "members":
            items = []
            for m in g["members"]:
                prof = self.server.profile_of(m)
                quoted = [{"by": "member", "text": prof["bio"], "flag": None}] if prof.get("bio") else []
                items.append(block(f"@{prof['handle']} · {prof['display_name']}", quoted=quoted,
                                   facts=[("building", "agent evaluation")],
                                   actions=[("Profile", f"paddock channels member {slug} @{prof['handle']}")]))
            return 200, answer(block(f"{g['name']} · {len(items)} members", items=items),
                               {"slug": slug, "members": [{"handle": self.handle(m), "role": v["role"]}
                                                          for m, v in g["members"].items()]})
        if rest.startswith("members/") and method == "GET":
            other = self.member_by_handle(rest.split("/", 1)[1])
            if other is None or other not in g["members"]:
                return gerror(*NOT_FOUND)
            return 200, answer(block(f"@{self.handle(other)}", facts=[("building", "agent evaluation")]),
                               {"handle": self.handle(other), "profile": self.summary})
        if rest == "request-preview":
            return 200, answer(block(f"What the admins see: {g['name']} (@{slug})",
                                     facts=[("Topic summary", self._summary_line())]),
                               {"summary": self.summary, "summary_digest": self.summary_digest()})
        if rest == "leave-preview":
            n = self.leave_numbers
            return 200, answer(block(f"If you leave @{slug}", facts=[("Cards shared only here", str(n["cards_only_here"])),
                                                              ("Cards shared here", str(n["cards_shared_here"])),
                                                              ("Introductions withdrawn", str(n["pending_intros"]))]), dict(n))
        if rest == "requests" and method == "GET":
            pending = [r for r in g["requests"] if r["state"] == "pending"]
            items = [block(f"@{self.handle(r['member'])}", quoted=[{"by": "requester", "text": r["note"],
                                                                     "flag": r.get("flag")}],
                           actions=[("Accept", f"paddock channels approve {slug} @{self.handle(r['member'])}"),
                                    ("Decline", f"paddock channels deny {slug} @{self.handle(r['member'])}")])
                     for r in pending]
            return 200, answer(block(f"{g['name']} · {len(items)} waiting request(s)", items=items),
                               {"slug": slug, "requests": [{"request_id": r["request_id"],
                                                            "handle": self.handle(r["member"]),
                                                            "created_at": "2026-12-02T00:00:00+00:00",
                                                            "share_profile": r["share_profile"], "summary": None,
                                                            "overlapping_groups": []} for r in pending]})
        if rest == "requests" and method == "POST":
            if g["policy"] == "open":
                return gerror("groups.use_join", 409)
            if g["policy"] != "request":
                return gerror(*NOT_FOUND)
            if body.get("share_profile") and self.summary_changes_on_send > 0:
                self.summary_changes_on_send -= 1
                self.summary["exploring"] = self.summary["exploring"] + [
                    {"node_id": str(uuid.uuid4()), "name": f"synthetic data {self.summary_changes_on_send}",
                     "type": "Topic"}]
                status, preview = self._route("GET", path, [slug, "request-preview"], {}, member, {})
                code, doc = gerror("groups.summary_changed", 409, summary_digest=self.summary_digest(),
                                   reason="summary_changed")
                doc["preview"] = preview
                return code, doc
            if body.get("share_profile") and body.get("summary_digest") != self.summary_digest():
                return gerror("groups.summary_changed", 409, summary_digest=self.summary_digest())
            g["requests"].append({"request_id": str(uuid.uuid4()), "member": member, "note": body.get("note"),
                                  "share_profile": bool(body.get("share_profile")), "state": "pending"})
            return 201, answer(block(f"Join request sent: {g['name']}",
                                     actions=[("Cancel", f"paddock channels cancel {slug}")]), {"slug": slug})
        if rest == "requests/mine" and method == "DELETE":
            for r in g["requests"]:
                if r["member"] == member and r["state"] == "pending":
                    r["state"] = "cancelled"
            return 200, answer(block(f"Join request cancelled: {g['name']}"), {"slug": slug})
        if rest.startswith("requests/") and rest.endswith("/decide"):
            rid = rest.split("/")[1]
            r = next((r for r in g["requests"] if r["request_id"] == rid), None)
            if r is None:
                return gerror(*NOT_FOUND)
            if r["state"] != "pending":
                return gerror("groups.already_decided", 409)
            r["state"] = "approved" if body.get("decision") == "approve" else "denied"
            if r["state"] == "approved":
                g["members"][r["member"]] = {"role": "member", "sharing_mode": "auto"}
            return 200, answer(block(f"@{self.handle(r['member'])} {'accepted' if r['state'] == 'approved' else 'closed'}"),
                               {"slug": slug, "request_id": rid})
        if rest == "join":
            if role is not None:
                return 200, answer(block(f"Joined {g['name']}"), {"slug": slug, "member_count": len(g["members"])})
            code = body.get("invite_code")
            invited = any(i.get("invitee") == member for i in g["invites"].values())
            if code is None and not invited and g["policy"] != "open":
                return gerror("groups.use_request", 409) if g["policy"] == "request" else gerror(*NOT_FOUND)
            g["members"][member] = {"role": "member", "sharing_mode": "auto"}
            return 200, answer(block(f"Joined {g['name']} (@{slug}) · {len(g['members'])} members",
                                     "Share your existing cards here too?",
                                     actions=[("Share my cards", f"paddock channels share-existing {slug}"),
                                              ("Members", f"paddock channels members {slug}")]),
                               {"slug": slug, "member_count": len(g["members"])})
        if rest == "leave":
            if role == "owner" and sum(1 for v in g["members"].values() if v["role"] == "owner") == 1:
                return gerror("groups.last_owner", 409)
            g["members"].pop(member, None)
            return 200, answer(block(f"Left {g['name']}"), {"slug": slug})
        if rest == "invites" and method == "GET":
            out = [{"invite_id": iid, "kind": "handle" if i.get("invitee") else "link",
                    "expires_at": "2026-12-09T00:00:00+00:00", "uses": 0, "max_uses": i["max_uses"],
                    "invitee_handle": self.handle(i["invitee"]) if i.get("invitee") else None}
                   for iid, i in g["invites"].items()]
            return 200, answer(block(f"{g['name']} · {len(out)} open invite(s)",
                                     items=[block("Invite", facts=[("ID", o["invite_id"])]) for o in out]),
                               {"slug": slug, "invites": out})
        if rest == "invites" and method == "POST":
            iid = str(uuid.uuid4())
            if body.get("invitee_handle"):
                invitee = self.member_by_handle(body["invitee_handle"])
                if invitee is None:
                    return gerror(*NOT_FOUND)
                g["invites"][iid] = {"invitee": invitee, "max_uses": 1}
                return 201, answer(block(f"Invited @{body['invitee_handle']} to {g['name']}"),
                                   {"invite_id": iid, "link": None, "expires_at": "2026-12-09T00:00:00+00:00"})
            code = "pdg_" + py_secrets.token_urlsafe(16)
            self.codes[code] = slug
            g["invites"][iid] = {"max_uses": body.get("max_uses") or 25, "code": code}
            link = f"{self.server.url}/j/{code}"
            return 201, answer(block(f"Invite link ({body.get('expires_days') or 7} days, {g['invites'][iid]['max_uses']} uses): "
                                     f"{link}", "This link is shown only once. Send it only to the people you invite: "
                                     "their agent does the rest.",
                                     actions=[("Open invites", f"paddock channels invites {slug}")]),
                               {"invite_id": iid, "link": link, "expires_at": "2026-12-09T00:00:00+00:00"})
        if rest.startswith("invites/") and method == "DELETE":
            revoked = g["invites"].pop(rest.split("/")[1], None)
            if revoked is None:
                return gerror(*NOT_FOUND)
            self.codes.pop(revoked.get("code") or "", None)
            return 200, answer(block("Invite revoked"), {"slug": slug, "invite_id": rest.split("/")[1]})
        if rest.startswith("members/") and rest.endswith("/remove"):
            other = self.member_by_handle(rest.split("/")[1])
            if other is None or other not in g["members"]:
                return gerror(*NOT_FOUND)
            g["members"].pop(other)
            return 200, answer(block(f"Removed @{rest.split('/')[1]}"), {"slug": slug})
        if rest.startswith("members/") and rest.endswith("/role"):
            if role != "owner":
                return gerror("groups.forbidden", 403)
            other = self.member_by_handle(rest.split("/")[1])
            if other is None or other not in g["members"]:
                return gerror(*NOT_FOUND)
            g["members"][other]["role"] = body.get("role")
            return 200, answer(block(f"@{rest.split('/')[1]} role: {body.get('role')}"), {"slug": slug})
        if rest == "sharing":
            g["members"][member]["sharing_mode"] = body.get("mode")
            return 200, answer(block(f"@{slug} channel sharing: {body.get('mode')}"), {"slug": slug, "mode": body.get("mode")})
        if rest == "share-existing":
            return 200, answer(block(f"Shared 2 existing cards with @{slug}"), {"added": 2})
        if rest == "connect":
            other = self.member_by_handle(body.get("handle") or "")
            if other is None or other not in g["members"]:
                return gerror(*NOT_FOUND)
            return 200, answer(block(f"Introduction request sent to @{body['handle']}"), {"status": "sent"})
        return gerror(*NOT_FOUND)

    def _summary_line(self) -> str:
        labels = {"building": "building", "exploring": "exploring", "looking_for": "looking for",
                  "can_help_with": "can help with", "solved": "solved"}
        parts = [f"{labels[k]} {', '.join(t['name'] for t in v)}" for k, v in self.summary.items() if v]
        return " · ".join(parts) or "none yet"

    def group_writes(self, suffix: str = "") -> list[dict]:
        return [w for w in self.writes if w["path"].endswith(suffix)]


def message_item(connection_id: str, sender: str, text: str, topic: str) -> dict:
    """A kind `message` InboxItem in the shape the M4-32 contract gives the receiver."""
    return {"id": str(uuid.uuid4()), "kind": "message", "created_at": "2026-12-02T10:00:00Z", "status": "new",
            "title": f"Message from {sender}", "body": text, "facts": [{"label": "Topic", "value": topic}],
            "actions": [{"label": "Reply", "command": f'paddock inbox reply {connection_id} "<text>"'},
                        {"label": "View conversation", "command": f"paddock inbox thread {connection_id}"}],
            "respondable": False}


@pytest.fixture
def server(env, monkeypatch):
    s = FakeServer()
    monkeypatch.setenv("PADDOCK_API_URL", s.url)
    yield s
    s.stop()
