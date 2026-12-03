"""Login through the Paddock server (a device-code login the server brokers).

The client talks only to the Paddock API (`api.py`). The server starts the login with its login provider, keeps the
provider's own codes, and gives this client a `poll_token` (a credential while the login lasts), a `user_code` and the
verification URL the member opens. This module knows no provider address, endpoint or client id.

`start(api, consent, ...)`, after the member accepted the notice (`login.py`; no request is made before that):
1. `POST /v1/auth/login/start` (the Keychain token of this origin, if any, goes along as the same-device proof: when
   it is a valid token of the member who logs in, the server knows this Mac is not a new device and sends no new-device
   notice; it never joins the login to another member);
2. the poll token goes into the Keychain item `paddock-login` right away (`keychain.store_poll_token`), and
   `~/.paddock/login_pending.json` (mode 600) keeps what `--continue` needs and is not secret: the origin, the
   code and URLs, the expiry and interval, and the consent (method, the member's words, the notice digest);
3. the code and the URL are shown (`verification_uri_complete`, else `verification_uri` with the code to type), and
   the browser is opened only for an `https` URL;
4. the login is polled every `interval` seconds (`wait`): 428 keeps waiting, 429 waits the interval the server gives,
   503 and a network failure wait and try again, 403 / 410 (and any other refusal) say why and end, nothing past
   `expires_in`;
5. on success the token goes into the Keychain (`keychain.store` replaces the earlier item; when that fails the
   earlier item is unchanged), the local inbox copies of the earlier login are removed (`_clear_member_state`),
   `consent.json` records the notice version (3) and the method, and the poll token item and the pending file are removed.
   When the server asks for a handle, the member is asked at their terminal, or told the next command when there is
   none.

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
INTERRUPTED_AFTER_TOKEN = ("paddock login: stopped while finishing the login, which cannot be resumed. Log in again with "
                           "`paddock login`, then revoke the device this attempt created in `paddock devices`.")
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
        return None, "--label is empty."
    if len(label) > LABEL_MAX:
        return None, f"--label takes up to {LABEL_MAX} characters (this one has {len(label)})."
    if secret_scan.scan(label):
        return None, "--label contains something that looks like a secret."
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
    _out("Paddock sign-in")
    if complete:
        _out(f"In the browser, confirm the code shows {code} and sign in.")
    else:
        _out(f"Open this address in the browser, enter the code {code} and sign in:")
    if not _https(url):
        _out(f"{url}  (not an https address, so the browser was not opened)")
        return
    opened = False
    if open_it:
        try:
            opened = bool(open_browser(url))
        except Exception:  # noqa: BLE001  no browser is not an error: the URL is shown
            opened = False
    _out(f"{url}" + ("  (browser opened)" if opened else ""))


LOGIN_CONTINUE = "paddock login --continue"


def start(api, consent: Consent, *, wait: float | None, tty=None, source_agent: str = "manual",
          label: str | None = None, again: str = LOGIN_CONTINUE, ask_handle: bool = True) -> int:
    """Start a login (after consent) and wait up to `wait` seconds (`None`: until the code expires; 0: not at all).
    `label` is the device name the member chose (`check_label`), else `default_label()`; it is shown before it is sent.
    `again` is the command that keeps waiting (the first `paddock setup` passes `paddock setup --continue`), and
    `ask_handle=False` leaves the handle to the caller's next steps."""
    from paddock_member.api import ApiError

    origin = api.origin
    label = label or default_label()
    _out(f"This Mac shows as '{label}' in `paddock devices` (name it with --label \"<name>\").")
    try:
        doc = api.login_start(label, __version__, source_agent)
    except ApiError as e:
        if e.message_code == "login.closed":
            _err("paddock login: sign-in is not open yet. Try again later. Nothing was saved.")
        elif e.kind in ("offline", "unknown_result", "unavailable"):
            _err(f"paddock login: could not reach the server ({e.kind}). Try again later. Nothing was saved.")
        else:
            _err(f"paddock login: could not start the sign-in ({e.message_code or e.kind}). Nothing was saved.")
        return 1
    fields = _clean_start(doc)
    del doc
    if fields is None:
        _err("paddock login: the server's answer did not match the contract, so nothing started. Nothing was saved.")
        return 1
    poll_token = fields.pop("poll_token")
    clear_pending(origin)
    try:
        keychain.store_poll_token(origin, poll_token)
    except keychain.KeychainError as e:
        _err(f"paddock login: could not keep the sign-in state in the Keychain ({e}). Nothing was saved.")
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
        _err("paddock login: could not write the sign-in state file. Nothing was saved.")
        return 1
    _show(state, open_it=True)
    if wait == 0:
        minutes = max(1, round(fields["expires_in"] / 60))
        _out(f"The code is valid for about {minutes} minutes. After signing in in the browser, finish with `{again}`.")
        return 0
    _out(f"Waiting for the sign-in… (up to {max(1, round(fields['expires_in'] / 60))} minutes)")
    return _wait(api, state, poll_token, consent, wait=wait, tty=tty, sleep_first=True, source_agent=source_agent,
                 again=again, ask_handle=ask_handle)


def resume(api, *, wait: float | None, tty=None, source_agent: str = "manual", again: str = LOGIN_CONTINUE,
           ask_handle: bool = True) -> int:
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
        _err("paddock login --continue: no login to continue. Start one with `paddock login`.")
        return 1
    if _now() >= state["expires_at"]:
        clear_pending(origin)
        _err("paddock login: the sign-in code expired. Start again with `paddock login`.")
        return 1
    _show(state, open_it=False)
    _out("Waiting for the sign-in…")
    return _wait(api, state, poll_token, consent, wait=wait, tty=tty, sleep_first=False, source_agent=source_agent,
                 again=again, ask_handle=ask_handle)


def _wait(api, state: dict, poll_token: str, consent: Consent, *, wait: float | None, tty, sleep_first: bool,
          source_agent: str, again: str = LOGIN_CONTINUE, ask_handle: bool = True) -> int:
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
                _err("paddock login: the sign-in code expired before the sign-in. Start again with `paddock login`.")
                return 1
            if now + delay > budget_end:
                left = int(expires_at - now)
                _out(f"Not signed in in the browser yet (about {left} seconds left). Run `{again}` again after "
                     "signing in.")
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
        _err(f"paddock login: stopped waiting. `{again}` waits for the same login.")
        return 130
    try:
        return _finish(api, state, result, consent, tty=tty, source_agent=source_agent, ask_handle=ask_handle)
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
        return "paddock login: the sign-in was declined in the browser. Nothing was saved."
    if code == "login.email_unverified":
        return "paddock login: the email is not verified, so no login was made. Verify it and try again."
    if code == "login.notice_outdated":
        return ("paddock login: the server's data notice differs from this client's. Update the client and log in "
                "again. Nothing was saved.")
    if e.status == 410:
        return "paddock login: the sign-in timed out or already ended. Start again with `paddock login`."
    return f"paddock login: the login failed ({code or e.kind}). Nothing was saved."


def _finish(api, state: dict, result: dict, consent: Consent, *, tty, source_agent: str, ask_handle: bool = True) -> int:
    origin = state["origin"]
    token = result.get("token") if isinstance(result, dict) else None
    clear_pending(origin)  # the attempt is over on the server either way: the token is in this answer only
    if not keychain.valid_token(token if isinstance(token, str) else ""):
        _err("paddock login: the server's answer had no token, so nothing was saved. Try `paddock login` again.")
        return 1
    try:
        had_token = keychain.read(origin) is not None
    except keychain.KeychainError:
        had_token = False
    try:
        keychain.store(origin, token)
    except keychain.KeychainError as e:
        _err(f"paddock login: could not put the new token in the Keychain ({e}); the previous token is unchanged. The "
             "server has a device for this login: log in again and revoke it in `paddock devices`.")
        return 1
    from paddock_member import api as api_mod
    token_fp = api_mod.token_fingerprint(token)
    del token
    member = result.get("member") if isinstance(result.get("member"), dict) else {}
    _clear_member_state(token_fp, member.get("member_id"))
    try:
        write_consent(NOTICE_VERSION, origin, consent.method)
    except OSError:
        _err("paddock login: logged in, but the consent record (consent.json) could not be written. Collection starts only once it exists.")
        return 1
    from paddock_member.inbox.store import clean

    handle = clean(member.get("handle"), 31)
    name = clean(member.get("display_name"), 60)
    who = " ".join(x for x in (f"@{handle}" if handle else "", f"({name})" if name else "") if x) or "Paddock member"
    _out(f"Logged in: {who}. The token is only in this Mac's Keychain.")
    if had_token:
        _out("The previous token was replaced. Drafts approved before need a new approval to be shared.")
    if result.get("needs_handle") is True and ask_handle:
        suggestion = clean(result.get("handle_suggestion"), 31) or None
        try:
            _ask_handle(api, suggestion, tty, source_agent)
        except KeyboardInterrupt:  # logged in already: only the handle is left for later
            _out("\nPick a handle later with `paddock profile set --handle <handle>`.")
    return 0


def _clear_member_state(token_fp: str, member_id: object) -> None:
    """After a new token is in the Keychain: remove the local copies that belong to whoever was logged in before (the
    inbox, its previews and notes, the live inbox state, reply keys in flight), so another member's inbox is never
    shown on this Mac, offline included. The next request fills them again for this login. Drafts approved under the
    earlier token are held at send time (their approval is bound to that token and member, `outbox/send.py`)."""
    from paddock_member.inbox import store

    try:
        store.clear()
        # The login recorded now: every inbox copy is bound to it, so an answer to a request still in flight with the
        # earlier token is never shown (`inbox/store.py`, `_owned`).
        store.save_account(token_fp, member_id if isinstance(member_id, str) else None)
    except OSError:
        _err("paddock login: could not remove the previous login's inbox copy. Run `paddock logout`, then log in again.")


def _ask_handle(api, suggestion: str | None, tty, source_agent: str) -> None:
    """First login: the member picks a handle at their terminal (the suggestion on Enter), or is told the command."""
    from paddock_member.profile import commands as profile

    hint = f" (suggestion: @{suggestion})" if suggestion else ""
    if tty is None:
        target = suggestion or "<handle>"
        _out(f"Next: ask the member for a handle{hint}; when they pick one, "
             f"`paddock profile set --handle {target} --said \"<the member's words>\"`")
        return
    for _ in range(3):
        tty.write(f"Pick your Paddock handle{hint}. Enter takes the suggestion, 'later' skips: ")
        answer = tty.readline().strip().lstrip("@")
        if answer.casefold() == "later" or (not answer and not suggestion):
            _out("Pick a handle later with `paddock profile set --handle <handle>`.")
            return
        ok, why = profile.save_handle(api, answer or suggestion or "", source_agent)
        if ok:
            _out(f"Your handle is now @{answer or suggestion}.")
            return
        tty.write(why + "\n")
    _out("Pick a handle later with `paddock profile set --handle <handle>`.")

