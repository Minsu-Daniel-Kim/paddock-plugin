"""A fake Paddock API on a local `http.server` that records every request (scenario file: "멤버 client 쪽은 로컬
`http.server` 가짜 서버"). It keeps the server's observable contract for the three launch routes (action-engine §6.2):
Bearer token -> member, `POST /v1/contributions` idempotent per (member, idempotency_key), `GET /v1/me`,
`POST /v1/contributions/{id}/retract`, and the error body `{"error": {"code", "message_code", "details"}}`.
The real FastAPI app is exercised by tests/contract/test_member_client_launch.py at the repo root.
"""
from __future__ import annotations

import json
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from fixtures.sessions import TOKEN_A, TOKEN_A2, TOKEN_B

MEMBER_A = "11111111-1111-4111-8111-111111111111"
MEMBER_B = "22222222-2222-4222-8222-222222222222"


class FakeServer:
    def __init__(self):
        self.requests: list[dict] = []
        self.members = {TOKEN_A: MEMBER_A, TOKEN_A2: MEMBER_A, TOKEN_B: MEMBER_B}
        self.contributions: dict[tuple[str, str], str] = {}      # (member, idempotency_key) -> contribution_id
        self.categories = {c: True for c in ("interests", "resources", "technical_problems", "solved", "projects",
                                            "availability")}
        self.redirect_to: str | None = None
        self.lose_next_response = False      # process the next POST, then drop the connection without answering
        self.status_override: int | None = None
        self.lock = threading.Lock()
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
                body = self._body() if method == "POST" else None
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
                auth = rec["headers"].get("authorization", "")
                member = server.members.get(auth[7:]) if auth.startswith("Bearer ") else None
                if member is None:
                    return self._error(401, "unauthenticated")
                if method == "GET" and self.path == "/v1/me":
                    mine = [{"contribution_id": cid, "sharing_category": "solved", "state": "pending_check",
                             "kind": "contribute", "created_at": "2026-12-02T00:00:00Z", "revisions": []}
                            for (m, _), cid in server.contributions.items() if m == member]
                    return self._send(200, {"member_id": member, "contributions": mine, "context": {},
                                            "sharing_scope": {"schema": 1, "categories": dict(server.categories),
                                                              "confirm_before_share": False},
                                            "field_added_later": {"ignored": True}})
                if method == "POST" and self.path == "/v1/contributions":
                    key = (member, (body or {}).get("idempotency_key"))
                    with server.lock:
                        cid = server.contributions.setdefault(key, str(uuid.uuid4()))
                    if server.lose_next_response:
                        server.lose_next_response = False
                        self.close_connection = True
                        return
                    return self._send(202, {"contribution_id": cid, "revision_id": str(uuid.uuid4()),
                                            "state": "pending_check", "proposals": []})
                if method == "POST" and self.path.startswith("/v1/contributions/") and self.path.endswith("/retract"):
                    cid = self.path.split("/")[3]
                    return self._send(202, {"contribution_id": cid, "state": "retracted", "in_flight_receipts": []})
                return self._error(404, "not_found")

            def do_GET(self):
                self._handle("GET")

            def do_POST(self):
                self._handle("POST")

        self._handler = Handler
        self.port = 0
        self.online = False
        self.go_online()
        self.url = f"http://127.0.0.1:{self.port}"

    def go_online(self):
        """(Re)start on the same port, so the origin stays the same across an offline period."""
        self.httpd = ThreadingHTTPServer(("127.0.0.1", self.port), self._handler)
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

    def contribution_posts(self) -> list[dict]:
        return [r for r in self.requests if r["method"] == "POST" and r["path"] == "/v1/contributions"]

    def stored(self) -> int:
        return len(self.contributions)


@pytest.fixture
def server(env, monkeypatch):
    s = FakeServer()
    monkeypatch.setenv("PADDOCK_API_URL", s.url)
    yield s
    s.stop()
