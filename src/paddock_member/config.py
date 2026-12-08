"""Member settings file, file locations and the three things this package takes from `paddock_member.auth`.

Files, all under the data folder `~/.paddock` (700):
- `~/.paddock/config.json` (600): `{"schema": 1, "auto_collect": true, "ask_before_send": true}`. The one source
  of truth for the usage switches. A missing file, a missing key or a value that is not a JSON boolean reads as the
  launch defaults, so a broken file never turns "ask before send" off.
- `~/.paddock/consent.json` (written by `paddock login` once the browser sign-in completed), `~/.paddock/outbox/` (drafts),
  `~/.paddock/collector/` (collector state), `~/.paddock/policies/projects.json` (folder policy).

From `paddock_member.auth` only `read_token(origin)`, `accepted_notice_version()` and `register(subparsers)`
are used. When that subpackage is not installed, nobody is logged in and nothing was agreed to (fail closed).
"""

from __future__ import annotations

import importlib
import json
import os
import tempfile
from types import ModuleType

# The data notice version this build ships with (the one definition; `auth/notice.py` re-exports it next to the notice
# text). There is no agreement step: the first completed sign-in on this Mac writes `consent.json`, and scanning,
# extraction and sending run only once it exists (`consent_ok`); before that nothing is read. A member signed in under
# an earlier notice version is never asked to sign in again.
NOTICE_VERSION = 4

SWITCHES = ("auto_collect", "ask_before_send")
DEFAULTS = {"schema": 1, "auto_collect": True, "ask_before_send": True}


def home() -> str:
    return os.path.realpath(os.path.expanduser("~"))


def paddock_dir() -> str:
    """The data folder of this client: every file it keeps on this Mac is under it."""
    return os.path.join(home(), ".paddock")


def config_path() -> str:
    return os.path.join(paddock_dir(), "config.json")


def outbox_dir() -> str:
    return os.path.join(paddock_dir(), "outbox")


def policies_path() -> str:
    return os.path.join(paddock_dir(), "policies", "projects.json")


def ensure_dir(path: str) -> str:
    os.makedirs(path, mode=0o700, exist_ok=True)
    return path


def write_json_atomic(path: str, doc: object) -> None:
    """Write `doc` to `path` with mode 600 through a temporary file and rename (a crash leaves the old file)."""
    ensure_dir(os.path.dirname(path))
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".tmp-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(doc, f, indent=2, ensure_ascii=False, sort_keys=True)
            f.write("\n")
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def read_json(path: str) -> object | None:
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def load() -> dict:
    """The usage switches. Only a JSON boolean counts; anything else falls back to the launch default."""
    raw = read_json(config_path())
    out = dict(DEFAULTS)
    if isinstance(raw, dict):
        for name in SWITCHES:
            if isinstance(raw.get(name), bool):
                out[name] = raw[name]
    return out


def load_raw() -> dict:
    raw = read_json(config_path())
    return raw if isinstance(raw, dict) else {}


def save(values: dict) -> dict:
    """Write the switches (other keys already in the file are kept)."""
    doc = load_raw()
    doc.update({"schema": 1, **{k: bool(values[k]) for k in SWITCHES if k in values}})
    for name in SWITCHES:
        doc.setdefault(name, DEFAULTS[name])
    write_json_atomic(config_path(), doc)
    return load()


INBOX_PREVIEW = ("full", "count", "off")
"""`inbox_preview`: what the agent hooks give an agent session from the Paddock inbox. `full` (the
default): the count line and a quoted preview of each new item; `count`: only the "N new" line;
`off`: nothing at all and no request to the server."""


def inbox_preview() -> str:
    """The member's `inbox_preview` value; anything missing or unknown is the default `full`."""
    v = load_raw().get("inbox_preview")
    return v if v in INBOX_PREVIEW else INBOX_PREVIEW[0]


def save_inbox_preview(value: str) -> str:
    if value not in INBOX_PREVIEW:
        raise ValueError(f"inbox_preview must be one of {', '.join(INBOX_PREVIEW)}")
    doc = load_raw()
    doc["schema"] = 1
    doc["inbox_preview"] = value
    for name in SWITCHES:
        doc.setdefault(name, DEFAULTS[name])
    write_json_atomic(config_path(), doc)
    return inbox_preview()


WHISPER = ("on", "off")
"""`whisper` (client v0.2.5, channel magnetism): `on` (the default) lets the session-start hook give the member's
agent the cached channel resonance (at most one card offered per day, the topics their channels solved); `off` gives
nothing and fetches nothing for it (`paddock config set whisper off`)."""


def whisper() -> str:
    v = load_raw().get("whisper")
    return v if v in WHISPER else WHISPER[0]


def save_whisper(value: str) -> str:
    if value not in WHISPER:
        raise ValueError(f"whisper must be one of {', '.join(WHISPER)}")
    doc = load_raw()
    doc["schema"] = 1
    doc["whisper"] = value
    for name in SWITCHES:
        doc.setdefault(name, DEFAULTS[name])
    write_json_atomic(config_path(), doc)
    return whisper()


def exists() -> bool:
    return os.path.exists(config_path())


# --------------------------------------------------------------------------- paddock_member.auth

def auth() -> ModuleType:
    """The auth subpackage, imported when first needed (it imports this module)."""
    return importlib.import_module("paddock_member.auth")


def read_token(origin: str) -> str | None:
    """The member token for `origin` from the Keychain, read right before a request. Never stored or printed."""
    token = auth().read_token(origin)
    return token if isinstance(token, str) and token else None


def accepted_notice_version() -> int | None:
    v = auth().accepted_notice_version()
    return v if isinstance(v, int) and not isinstance(v, bool) else None


def consent_ok() -> bool:
    """True only when the member completed a sign-in on this Mac (the record `paddock login` writes after the browser
    sign-in, under this or an earlier notice version). Without it nothing is read, extracted or sent."""
    return accepted_notice_version() is not None
