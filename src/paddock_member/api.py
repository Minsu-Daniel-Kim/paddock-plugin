"""THE ONLY MODULE IN THIS PACKAGE THAT OPENS A NETWORK CONNECTION (member-agent §13.5, MBR-13).

- Destination: one HTTPS origin fixed in the build (`RELEASE_ORIGIN`). A release build (`BUILD = "release"`) ignores
  `PADDOCK_API_URL` and the config file's `api_url`; only a development build reads them (and then also allows
  plain http to the loopback address, for local servers).
- Redirects are never followed: any 3xx is an error, so the `Authorization` header never reaches another origin or
  plain http. `http.client` is used directly, so no redirect handler and no proxy environment variable is involved.
  TLS verification is the stdlib default (`ssl.create_default_context()`).
- The token comes from the Keychain (`paddock_member.auth.read_token`) right before each request. It is never
  logged, printed, stored, or put in an exception; callers only ever see its fingerprint (sha256, first 16 hex).
- Headers: `X-Paddock-Client: paddock_member/<version>` and `X-Paddock-Source-Agent: <agent>` (action-engine §9.4).
- Routes: `GET /v1/me`, `POST /v1/contributions`, `POST /v1/contributions/{id}/retract` (action-engine §6.2).
- No telemetry, no update check, no other host.
"""

from __future__ import annotations

import hashlib
import http.client
import json
import os
import re
import ssl
from urllib.parse import urlsplit

from . import __version__, config

BUILD = "release"
# The production API origin this build talks to: the Render service paddock-api (M4-15; see README "Release").
RELEASE_ORIGIN = "https://paddock-api-ec9c.onrender.com"
DEV_URL_ENV = "PADDOCK_API_URL"
SOURCE_AGENTS = ("claude_code", "codex", "gemini_cli", "antigravity", "manual")
TIMEOUT_S = 20.0
MAX_RESPONSE_BYTES = 4 * 1024 * 1024
_LOOPBACK = ("127.0.0.1", "localhost", "::1")
_UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


class ApiError(Exception):
    """kind: no_token | unauthenticated | forbidden | not_found | conflict | invalid | offline (not delivered) |
    unknown_result (may have reached the server) | unavailable | redirect | bad_response | origin_not_allowed.
    `code` and `reason` are the server's error code and reason code only; there is never content or a token here."""

    def __init__(self, kind: str, status: int | None = None, code: str | None = None, reason: str | None = None):
        super().__init__(kind if reason is None else f"{kind} ({reason})")
        self.kind = kind
        self.status = status
        self.code = code
        self.reason = reason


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


class Api:
    def __init__(self, *, timeout: float = TIMEOUT_S):
        self.origin = api_origin()
        self.timeout = timeout

    def current_token_fp(self) -> str | None:
        """Fingerprint of the Keychain token for this origin, or None when not logged in."""
        token = config.read_token(self.origin)
        return token_fingerprint(token) if token else None

    # ------------------------------------------------------------------ routes

    def me(self, source_agent: str = "manual") -> dict:
        return self._request("GET", "/v1/me", None, source_agent)

    def contribute(self, body: dict, source_agent: str = "manual", expect_token_fp: str | None = None) -> dict:
        """`expect_token_fp`: send only if the Keychain token read for this request still has this fingerprint (the
        approval's binding, member-agent §13.6); otherwise nothing is sent (ApiError identity_changed)."""
        return self._request("POST", "/v1/contributions", body, source_agent, expect_token_fp)

    def retract(self, contribution_id: str, idempotency_key: str, source_agent: str = "manual") -> dict:
        if not _UUID.match(contribution_id or ""):
            raise ApiError("invalid", reason="contribution_id")
        return self._request("POST", f"/v1/contributions/{contribution_id}/retract",
                             {"idempotency_key": idempotency_key}, source_agent)

    # ------------------------------------------------------------------ transport

    def _request(self, method: str, path: str, body: dict | None, source_agent: str,
                 expect_token_fp: str | None = None) -> dict:
        p = urlsplit(self.origin)
        headers = {"Accept": "application/json", "X-Paddock-Client": f"paddock_member/{__version__}",
                   "X-Paddock-Source-Agent": source_agent if source_agent in SOURCE_AGENTS else "manual"}
        data = None
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        token = config.read_token(self.origin)
        if not token:
            raise ApiError("no_token")
        if expect_token_fp is not None and token_fingerprint(token) != expect_token_fp:
            raise ApiError("identity_changed")
        headers["Authorization"] = f"Bearer {token}"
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
                raise ApiError("offline", reason="tls") from None
            except OSError:
                raise ApiError("offline") from None
            try:
                conn.request(method, path, body=data, headers=headers)
                resp = conn.getresponse()
                raw = resp.read(MAX_RESPONSE_BYTES)
            except (OSError, http.client.HTTPException):
                # The request may have reached the server: only a resend with the same key is safe.
                raise ApiError("unknown_result" if method == "POST" else "offline") from None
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
        code = err.get("code") if isinstance(err, dict) and isinstance(err.get("code"), str) else None
        reason = None
        if isinstance(err, dict):
            details = err.get("details") if isinstance(err.get("details"), dict) else {}
            reason = details.get("reason") if isinstance(details.get("reason"), str) else err.get("message_code")
            reason = reason if isinstance(reason, str) else None
        kind = {401: "unauthenticated", 403: "forbidden", 404: "not_found", 409: "conflict", 422: "invalid"}.get(status)
        if kind is None:
            kind = ("unknown_result" if method == "POST" else "unavailable") if status >= 500 else "bad_response"
        raise ApiError(kind, status, code, reason)
