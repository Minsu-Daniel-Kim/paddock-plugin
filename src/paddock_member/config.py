"""Member settings file, file locations and the three things this package takes from `paddock_member.auth`.

Files (member-agent §8, §13):
- `~/.nitro/paddock/config.json` (600): `{"schema": 1, "auto_collect": true, "ask_before_send": true}`. The one source
  of truth for the usage switches. A missing file, a missing key or a value that is not a JSON boolean reads as the
  launch defaults, so a broken file never turns "ask before send" off.
- `~/.nitro/paddock/consent.json` (written by `paddock login`, M4-11), `~/.nitro/paddock/outbox/` (drafts),
  `~/.nitro/paddock/collector/` (collector state), `~/.nitro/policies/projects.json` (folder policy, security-data §8).

From `paddock_member.auth` (M4-11) only `read_token(origin)`, `accepted_notice_version()` and `register(subparsers)`
are used. When that subpackage is not installed, nobody is logged in and nothing was agreed to (fail closed).
"""

from __future__ import annotations

import importlib
import json
import os
import tempfile
from types import ModuleType

# The data-flow notice version this build ships with (security-data §12.6). Scanning, extraction and sending run only
# when the member accepted exactly this version (member-agent §13.3).
NOTICE_VERSION = 1

SWITCHES = ("auto_collect", "ask_before_send")
DEFAULTS = {"schema": 1, "auto_collect": True, "ask_before_send": True}


def home() -> str:
    return os.path.realpath(os.path.expanduser("~"))


def nitro_dir() -> str:
    return os.path.join(home(), ".nitro")


def paddock_dir() -> str:
    return os.path.join(nitro_dir(), "paddock")


def config_path() -> str:
    return os.path.join(paddock_dir(), "config.json")


def outbox_dir() -> str:
    return os.path.join(paddock_dir(), "outbox")


def policies_path() -> str:
    return os.path.join(nitro_dir(), "policies", "projects.json")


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


def exists() -> bool:
    return os.path.exists(config_path())


# --------------------------------------------------------------------------- paddock_member.auth (M4-11)

def auth() -> ModuleType | None:
    try:
        return importlib.import_module("paddock_member.auth")
    except ModuleNotFoundError as e:
        if e.name in ("paddock_member.auth",):
            return None
        raise


def read_token(origin: str) -> str | None:
    """The member token for `origin` from the Keychain, read right before a request. Never stored or printed."""
    mod = auth()
    if mod is None:
        return None
    token = mod.read_token(origin)
    return token if isinstance(token, str) and token else None


def accepted_notice_version() -> int | None:
    mod = auth()
    if mod is None:
        return None
    v = mod.accepted_notice_version()
    return v if isinstance(v, int) and not isinstance(v, bool) else None


def consent_ok() -> bool:
    """True only when the member accepted this build's notice version (member-agent §13.3)."""
    return accepted_notice_version() == NOTICE_VERSION
