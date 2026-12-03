"""Login through the Paddock server (a device-code login the server brokers).

The client talks only to the Paddock API (`api.py`). The server starts the login with its login provider, keeps the
provider's own codes, and gives this client a `poll_token` (a credential while the login lasts), a `user_code` and the
verification URL the member opens. This module knows no provider address, endpoint or client id.

`start(api, consent, ...)`, after the member accepted the notice (`login.py`; no request is made before that):
1. `POST /v1/auth/login/start` (the Keychain token of this origin, if any, goes along: an earlier member's login is
   connected to the same member);
2. the poll token goes into the Keychain item `paddock-login` right away (`keychain.store_poll_token`), and
   `~/.nitro/paddock/login_pending.json` (mode 600) keeps what `--continue` needs and is not secret: the origin, the
   code and URLs, the expiry and interval, and the consent (method, the member's words, the notice digest);
3. the code and the URL are shown (`verification_uri_complete`, else `verification_uri` with the code to type), and
   the browser is opened only for an `https` URL;
4. the login is polled every `interval` seconds (`wait`): 428 keeps waiting, 429 waits the interval the server gives,
   503 and a network failure wait and try again, 403 / 409 / 410 say why and end, nothing past `expires_in`;
5. on success the token goes into the Keychain (`keychain.store` replaces the earlier item; when that fails the
   earlier item is unchanged), `consent.json` records notice version 2 and the method, and the poll token item and the
   pending file are removed. When the server asks for a handle, the member is asked at their terminal, or told the
   next command when there is none.

`resume(api, ...)` (`paddock login --continue`) picks the same login up from the Keychain item and the pending file:
an agent's tool call that timed out, or a process that was killed, loses nothing.

The token and the poll token are never in an argument, an environment variable, a file, a log, the screen or an
exception message: they travel only between `api.py` and the Keychain.
"""

from __future__ import annotations

import os
import re
import secrets
import sys
import time
import webbrowser
from dataclasses import dataclass
from urllib.parse import urlsplit

from paddock_member import __version__
from paddock_member import config as member_config
from paddock_member.auth import keychain
from paddock_member.auth.consent import write_consent
from paddock_member.auth.notice import NOTICE_DIGEST, NOTICE_VERSION

__all__ = ["CONTINUE_WAIT_S", "EXIT_PENDING", "Consent", "client_label", "clear_pending", "pending_path", "resume",
           "start"]

PENDING_FILE = "login_pending.json"
PENDING_SCHEMA = 1
MIN_INTERVAL_S = 1
MAX_INTERVAL_S = 60
CONTINUE_WAIT_S = 100
"""How long one run without a terminal waits (`--continue`): under the usual agent tool time limit (2 minutes)."""
EXIT_PENDING = 3
INTERRUPTED_AFTER_TOKEN = ("paddock login: 로그인을 마무리하는 중에 멈췄어요. 이 로그인은 이어 받을 수 없어요. `paddock login`으로 다시 "
                           "로그인한 뒤 `paddock devices`에서 이번에 생긴 기기를 회수해 주세요.")
"""Exit status of a run that stopped waiting while the login is still open (`paddock login --continue` resumes it)."""
LABEL_MAX = 40
_LABEL_ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"
_USER_CODE = re.compile(r"[A-Za-z0-9-]{4,32}")
_URL_CHARS = re.compile(r"[!#-~]{1,2048}")  # printable ASCII without space or quote

# Swapped by tests (a fake clock); everything else is the real thing.
_sleep = time.sleep
_now = time.time
open_browser = webbrowser.open


@dataclass(frozen=True)
class Consent:
    """How the member accepted the notice: `terminal`, or `member_words` with their words and the digest of the text
    their agent showed them (and a content-free reference to the agent session)."""

    method: str
    member_words: str | None = None
    session_ref: str | None = None
    notice_digest: str | None = None

    def body(self) -> dict:
        if self.method == "terminal":
            return {"method": "terminal"}
        out = {"method": "member_words", "member_words": self.member_words, "notice_digest": self.notice_digest}
        if self.session_ref:
            out["session_ref"] = self.session_ref
        return out

    @classmethod
    def from_record(cls, raw: object) -> Consent | None:
        if not isinstance(raw, dict):
            return None
        if raw.get("method") == "terminal":
            return cls("terminal")
        words, digest, ref = raw.get("member_words"), raw.get("notice_digest"), raw.get("session_ref")
        if raw.get("method") == "member_words" and isinstance(words, str) and words and digest == NOTICE_DIGEST:
            return cls("member_words", words, ref if isinstance(ref, str) and ref else None, digest)
        return None


def _out(text: str) -> None:
    print(text, flush=True)


def _err(text: str) -> None:
    print(text, file=sys.stderr, flush=True)


def pending_path() -> str:
    return os.path.join(member_config.paddock_dir(), PENDING_FILE)


def default_label() -> str:
    """The device name sent when the member gives none: no host name (it often holds a person's name), the client
    version and 4 random characters to tell two Macs apart in `paddock devices`."""
    suffix = "".join(secrets.choice(_LABEL_ALPHABET) for _ in range(4))
    return f"Mac (paddock {__version__}) {suffix}"


def check_label(raw: str) -> tuple[str | None, str | None]:
    """(the member's device name, None) or (None, why): one line, 1-40 characters, nothing secret-looking."""
    from paddock_member.inbox.store import clean
    from paddock_member.local import secrets as secret_scan

    label = clean(raw, 10_000)
    if not label:
        return None, "--label이 비어 있어요."
    if len(label) > LABEL_MAX:
        return None, f"--label은 {LABEL_MAX}자까지예요 (지금 {len(label)}자)."
    if secret_scan.scan(label):
        return None, "--label에 비밀 값처럼 보이는 것이 있어요."
    return label, None


def _https(url: str | None) -> bool:
    if not url:
        return False
    parts = urlsplit(url)
    return parts.scheme == "https" and bool(parts.hostname) and not parts.username and not parts.password


def _clean_start(doc: dict) -> dict | None:
    """The start answer's fields when every one has its contract shape (printable, bounded), else None."""
    poll_token, code, uri = doc.get("poll_token"), doc.get("user_code"), doc.get("verification_uri")
    complete, expires_in, interval = doc.get("verification_uri_complete"), doc.get("expires_in"), doc.get("interval")
    if not keychain.valid_poll_token(poll_token if isinstance(poll_token, str) else ""):
        return None
    if not isinstance(code, str) or not _USER_CODE.fullmatch(code):
        return None
    if not isinstance(uri, str) or not _URL_CHARS.fullmatch(uri):
        return None
    if complete is not None and (not isinstance(complete, str) or not _URL_CHARS.fullmatch(complete)):
        return None
    for n in (expires_in, interval):
        if not isinstance(n, int) or isinstance(n, bool) or n <= 0:
            return None
    return {"poll_token": poll_token, "user_code": code, "verification_uri": uri,
            "verification_uri_complete": complete, "expires_in": min(expires_in, 3600),
            "interval": max(MIN_INTERVAL_S, min(interval, MAX_INTERVAL_S))}


def _write_pending(state: dict) -> None:
    member_config.write_json_atomic(pending_path(), state)


def _read_pending() -> dict | None:
    raw = member_config.read_json(pending_path())
    return raw if isinstance(raw, dict) and raw.get("schema") == PENDING_SCHEMA else None


def clear_pending(origin: str) -> None:
    """Remove the poll token item and the pending file (the login ended, or a new one replaces it)."""
    try:
        keychain.delete_poll_token(origin)
    except keychain.KeychainError:
        pass
    try:
        os.unlink(pending_path())
    except OSError:
        pass


def _show(state: dict, *, open_it: bool) -> None:
    code, uri, complete = state["user_code"], state["verification_uri"], state.get("verification_uri_complete")
    url = complete or uri
    _out("Paddock 로그인")
    if complete:
        _out(f"브라우저에서 이 코드가 보이는지 확인하고 승인하세요: {code}")
    else:
        _out(f"브라우저에서 아래 주소를 열고 이 코드를 넣으세요: {code}")
    if not _https(url):
        _out(f"{url}  (https 주소가 아니어서 브라우저를 열지 않았어요)")
        return
    opened = False
    if open_it:
        try:
            opened = bool(open_browser(url))
        except Exception:  # noqa: BLE001  no browser is not an error: the URL is shown
            opened = False
    _out(f"{url}" + ("  (브라우저를 열었어요)" if opened else ""))


def start(api, consent: Consent, *, wait: float | None, tty=None, source_agent: str = "manual",
          label: str | None = None) -> int:
    """Start a login (after consent) and wait up to `wait` seconds (`None`: until the code expires; 0: not at all).
    `label` is the device name the member chose (`check_label`), else `default_label()`; it is shown before it is sent."""
    from paddock_member.api import ApiError

    origin = api.origin
    label = label or default_label()
    _out(f"이 Mac은 기기 목록(`paddock devices`)에 '{label}'(으)로 보여요. 이름을 정하려면 --label \"<이름>\"을 쓰세요.")
    try:
        doc = api.login_start(label, __version__, source_agent)
    except ApiError as e:
        if e.message_code == "login.closed":
            _err("paddock login: 아직 로그인이 열리지 않았어요. 나중에 다시 해 주세요. 아무것도 저장하지 않았어요.")
        elif e.kind in ("offline", "unknown_result", "unavailable"):
            _err(f"paddock login: 서버에 닿지 않았어요 ({e.kind}). 나중에 다시 해 주세요. 아무것도 저장하지 않았어요.")
        else:
            _err(f"paddock login: 로그인을 시작하지 못했어요 ({e.message_code or e.kind}). 아무것도 저장하지 않았어요.")
        return 1
    fields = _clean_start(doc)
    del doc
    if fields is None:
        _err("paddock login: 서버 응답이 계약과 달라 시작하지 않았어요. 아무것도 저장하지 않았어요.")
        return 1
    poll_token = fields.pop("poll_token")
    clear_pending(origin)
    try:
        keychain.store_poll_token(origin, poll_token)
    except keychain.KeychainError as e:
        _err(f"paddock login: Keychain에 로그인 상태를 두지 못해 멈췄어요 ({e}). 아무것도 저장하지 않았어요.")
        return 1
    now = _now()
    record = {"method": consent.method}
    if consent.method == "member_words":
        record.update({"member_words": consent.member_words, "notice_digest": consent.notice_digest,
                       "session_ref": consent.session_ref})
    state = {"schema": PENDING_SCHEMA, "origin": origin, "notice_version": NOTICE_VERSION, "consent": record,
             "started_at": now, "expires_at": now + fields["expires_in"], **fields}
    try:
        _write_pending(state)
    except OSError:
        clear_pending(origin)
        _err("paddock login: 로그인 상태 파일을 쓰지 못해 멈췄어요. 아무것도 저장하지 않았어요.")
        return 1
    _show(state, open_it=True)
    if wait == 0:
        minutes = max(1, round(fields["expires_in"] / 60))
        _out(f"이 코드는 약 {minutes}분 동안 유효해요. 브라우저에서 승인한 뒤 `paddock login --continue`로 로그인을 마치세요.")
        return 0
    _out(f"승인을 기다리는 중… (최대 {max(1, round(fields['expires_in'] / 60))}분)")
    return _wait(api, state, poll_token, consent, wait=wait, tty=tty, sleep_first=True, source_agent=source_agent)


def resume(api, *, wait: float | None, tty=None, source_agent: str = "manual") -> int:
    """`paddock login --continue`: the login in progress, from the Keychain item and the pending file."""
    origin = api.origin
    state = _read_pending()
    try:
        poll_token = keychain.read_poll_token(origin)
    except keychain.KeychainError:
        poll_token = None
    consent = Consent.from_record(state.get("consent")) if state else None
    if (state is None or poll_token is None or consent is None or state.get("origin") != origin
            or state.get("notice_version") != NOTICE_VERSION or not isinstance(state.get("expires_at"), (int, float))
            or not isinstance(state.get("interval"), int) or not isinstance(state.get("user_code"), str)
            or not isinstance(state.get("verification_uri"), str)):
        clear_pending(origin)
        _err("paddock login --continue: 이어 받을 로그인이 없어요. `paddock login`으로 새로 시작하세요.")
        return 1
    if _now() >= state["expires_at"]:
        clear_pending(origin)
        _err("paddock login: 로그인 코드가 만료됐어요. `paddock login`으로 새로 시작하세요.")
        return 1
    _show(state, open_it=False)
    _out("승인을 기다리는 중…")
    return _wait(api, state, poll_token, consent, wait=wait, tty=tty, sleep_first=False, source_agent=source_agent)


def _wait(api, state: dict, poll_token: str, consent: Consent, *, wait: float | None, tty, sleep_first: bool,
          source_agent: str) -> int:
    from paddock_member.api import ApiError

    origin = state["origin"]
    expires_at = float(state["expires_at"])
    budget_end = expires_at if wait is None else _now() + max(0.0, wait)
    interval = max(MIN_INTERVAL_S, min(int(state["interval"]), MAX_INTERVAL_S))
    delay = float(interval) if sleep_first else 0.0
    failures = 0
    try:
        while True:
            now = _now()
            if now + delay >= expires_at:
                clear_pending(origin)
                _err("paddock login: 승인 전에 로그인 코드가 만료됐어요. `paddock login`으로 새로 시작하세요.")
                return 1
            if now + delay > budget_end:
                left = int(expires_at - now)
                _out(f"아직 브라우저에서 승인하지 않았어요 (남은 시간 약 {left}초). 승인한 뒤 `paddock login --continue`를 "
                     "다시 실행하세요.")
                return EXIT_PENDING
            if delay:
                _sleep(delay)
            try:
                result = api.login_poll(poll_token, NOTICE_VERSION, consent.body(), source_agent)
            except ApiError as e:
                outcome = _poll_error(e)
                if outcome == "wait":
                    failures = 0
                    delay = float(interval)
                    continue
                if outcome == "slow_down":
                    failures = 0
                    interval = max(interval, min(e.interval or interval + 5, MAX_INTERVAL_S))
                    delay = float(interval)
                    continue
                if outcome == "retry":
                    failures += 1
                    delay = float(min(interval * (2 ** min(failures - 1, 2)), MAX_INTERVAL_S))
                    continue
                clear_pending(origin)
                _err(outcome)
                return 1
            break
    except KeyboardInterrupt:
        _err("paddock login: 기다리기를 멈췄어요. `paddock login --continue`로 같은 로그인을 이어서 기다릴 수 있어요.")
        return 130
    try:
        return _finish(api, state, result, consent, tty=tty, source_agent=source_agent)
    except KeyboardInterrupt:
        # The server already ended this login (the token is in its one answer): nothing is left to continue.
        clear_pending(origin)
        _err(INTERRUPTED_AFTER_TOKEN)
        return 130


def _poll_error(e) -> str:
    """`wait` (428), `slow_down` (429), `retry` (503, network) or the sentence that ends the login."""
    code = e.message_code
    if e.status == 428:
        return "wait"
    if e.status == 429:
        return "slow_down"
    if e.status == 503 or e.kind in ("offline", "unknown_result", "unavailable"):
        return "retry"
    if code == "login.denied":
        return "paddock login: 브라우저에서 로그인을 거부했어요. 아무것도 저장하지 않았어요."
    if code == "login.email_unverified":
        return "paddock login: 확인되지 않은 이메일이라 로그인하지 않았어요. 이메일을 확인한 뒤 다시 해 주세요."
    if code == "login.notice_outdated":
        return ("paddock login: 서버의 데이터 안내가 이 client의 안내와 달라요. client를 업데이트한 뒤 다시 로그인해 "
                "주세요. 아무것도 저장하지 않았어요.")
    if code == "login.identity_conflict":
        return ("paddock login: 이 Mac은 다른 계정으로 로그인했던 멤버예요. 처음 로그인한 이메일로 들어오거나 운영자에게 "
                "합치기를 요청하세요.")
    if e.status == 410:
        return "paddock login: 로그인 시간이 지났거나 이미 끝난 로그인이에요. `paddock login`으로 새로 시작하세요."
    return f"paddock login: 로그인하지 못했어요 ({code or e.kind}). 아무것도 저장하지 않았어요."


def _finish(api, state: dict, result: dict, consent: Consent, *, tty, source_agent: str) -> int:
    origin = state["origin"]
    token = result.get("token") if isinstance(result, dict) else None
    clear_pending(origin)  # the attempt is over on the server either way: the token is in this answer only
    if not keychain.valid_token(token if isinstance(token, str) else ""):
        _err("paddock login: 서버 응답에 token이 없어 저장하지 않았어요. `paddock login`으로 다시 해 주세요.")
        return 1
    try:
        had_token = keychain.read(origin) is not None
    except keychain.KeychainError:
        had_token = False
    try:
        keychain.store(origin, token)
    except keychain.KeychainError as e:
        _err(f"paddock login: 새 token을 Keychain에 넣지 못했어요 ({e}). 이전 token은 그대로예요. 서버에는 이 로그인의 "
             "기기가 생겼으니 다시 로그인한 뒤 `paddock devices`에서 회수해 주세요.")
        return 1
    del token
    try:
        write_consent(NOTICE_VERSION, origin, consent.method)
    except OSError:
        _err("paddock login: 로그인했지만 동의 기록(consent.json)을 쓰지 못했어요. 수집은 동의 기록이 생긴 뒤에 돌아요.")
        return 1
    member = result.get("member") if isinstance(result.get("member"), dict) else {}
    from paddock_member.inbox.store import clean

    handle = clean(member.get("handle"), 31)
    name = clean(member.get("display_name"), 60)
    who = " ".join(x for x in (f"@{handle}" if handle else "", f"({name})" if name else "") if x) or "Paddock 멤버"
    _out(f"로그인했어요: {who}. token은 이 Mac의 Keychain에만 저장했어요.")
    if had_token:
        _out("이전 token은 새 token으로 바뀌었어요. 전에 승인한 초안은 다시 승인해야 보내져요.")
    if result.get("needs_handle") is True:
        suggestion = clean(result.get("handle_suggestion"), 31) or None
        try:
            _ask_handle(api, suggestion, tty, source_agent)
        except KeyboardInterrupt:  # logged in already: only the handle is left for later
            _out("\nhandle은 나중에 `paddock profile set --handle <handle>`로 정할 수 있어요.")
    return 0


def _ask_handle(api, suggestion: str | None, tty, source_agent: str) -> None:
    """First login: the member picks a handle at their terminal (the suggestion on Enter), or is told the command."""
    from paddock_member.profile import commands as profile

    hint = f" (제안: @{suggestion})" if suggestion else ""
    if tty is None:
        target = suggestion or "<handle>"
        _out(f"다음: 그룹에서 쓸 handle을 정해 주세요{hint}. 멤버가 정하면 "
             f"`paddock profile set --handle {target} --said \"<멤버의 말 그대로>\"`")
        return
    for _ in range(3):
        tty.write(f"그룹에서 쓸 handle을 정해 주세요{hint}. Enter면 제안을 쓰고, '나중에'면 건너뜁니다: ")
        answer = tty.readline().strip().lstrip("@")
        if answer == "나중에" or (not answer and not suggestion):
            _out("handle은 나중에 `paddock profile set --handle <handle>`로 정할 수 있어요.")
            return
        ok, why = profile.save_handle(api, answer or suggestion or "", source_agent)
        if ok:
            _out(f"handle을 @{answer or suggestion}(으)로 정했어요.")
            return
        tty.write(why + "\n")
    _out("handle은 나중에 `paddock profile set --handle <handle>`로 정할 수 있어요.")

