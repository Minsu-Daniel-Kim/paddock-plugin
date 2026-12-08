"""Folder policy: may anything from this folder be read, extracted or sent?

- Off folders: `~/.paddock/policies/projects.json` entries with `"sharing": "off"`, plus this package's own data
  directory (`~/.paddock`, where extraction runs live: recursion guard).
- An off folder covers itself and **every path below it** (nested git repositories and folders reached through a
  symlink included): both sides go through `realpath`, then a path-component prefix comparison (so `/a/P-copy` is not
  inside `/a/P`). This is not a git top-level comparison.
- A session whose working folder is unknown is treated as off (fail closed). So is every folder when the policy file
  exists but cannot be read or does not have the expected shape.
- The check runs before a session's turns are read, before extraction, and right before sending (callers).

`project_key` is the first 32 hex of sha256("paddock-project:v1\\n" + normalized origin URL),
or of "local:" + the repository root without a remote, or "local:" + the folder outside a repository. Repository
metadata is read from `.git/config` directly (no git subprocess).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time

from .. import config

POLICY_PREFIX = "paddock-project:v1\n"
# TCC-protected folders (support.apple.com/guide/security/secddd1d86a6): never opened by the collector.
_PROTECTED = ("Desktop", "Documents", "Downloads", "Library/Mobile Documents")


class PolicyFileError(Exception):
    """projects.json exists but is not readable in the expected shape."""


def _real(p: str) -> str:
    return os.path.realpath(os.path.expanduser(p))


def inside(path: str, root: str) -> bool:
    """`path` is `root` or below it: by path components after `realpath`, else by filesystem identity, so another
    spelling of the same folder (another capitalisation on a case-insensitive volume) is inside too."""
    a, b = _real(path).rstrip(os.sep) or os.sep, _real(root).rstrip(os.sep) or os.sep
    if a == b or b == os.sep or a.startswith(b + os.sep):
        return True
    try:
        r = os.lstat(b)                 # both sides are real paths: lstat is the folder itself
    except OSError:
        return False
    chain = [a]
    while os.path.dirname(chain[-1]) != chain[-1]:
        chain.append(os.path.dirname(chain[-1]))
    for d in reversed(chain):           # from the top down; stops where the path no longer exists
        try:
            st = os.lstat(d)
        except OSError:
            return False
        if (st.st_dev, st.st_ino) == (r.st_dev, r.st_ino):
            return True
    return False


def _entries() -> list[dict]:
    """Entries of projects.json ([] when the file does not exist). Raises PolicyFileError on any other problem."""
    try:
        with open(config.policies_path(), encoding="utf-8") as f:
            doc = json.load(f)
    except FileNotFoundError:
        return []
    except (OSError, ValueError, UnicodeDecodeError):
        raise PolicyFileError("project_policy_unreadable") from None
    if not isinstance(doc, dict) or doc.get("schema", 1) != 1 or not isinstance(doc.get("projects"), list):
        raise PolicyFileError("project_policy_invalid")
    for e in doc["projects"]:
        if not (isinstance(e, dict) and isinstance(e.get("root"), str) and e.get("sharing") in ("on", "off")):
            raise PolicyFileError("project_policy_invalid")
    return doc["projects"]


def off_roots() -> list[str]:
    roots = [config.paddock_dir()]
    try:
        roots += [e["root"] for e in _entries() if e["sharing"] == "off"]
    except PolicyFileError:
        roots.append(os.sep)            # fail closed for everything
    return roots


def user_off_roots() -> list[str]:
    """Off folders other than this package's own data directory (for doctor)."""
    own = _real(config.paddock_dir())
    return [r for r in off_roots() if _real(r) != own]


def decide(cwd: str | None) -> str:
    """'on' | 'off' | 'unknown'. Unknown (no absolute working folder) must be treated as off by every caller."""
    if not isinstance(cwd, str) or not os.path.isabs(os.path.expanduser(cwd)):
        return "unknown"
    return "off" if any(inside(cwd, r) for r in off_roots()) else "on"


def decide_all(cwds) -> str:
    """One decision for a set of working folders: 'on' only when there is at least one and every one is on."""
    cwds = list(cwds or [])
    if not cwds:
        return "unknown"
    decisions = [decide(c) for c in cwds]
    if "off" in decisions:
        return "off"
    return "unknown" if "unknown" in decisions else "on"


def allowed(cwds) -> bool:
    return decide_all(cwds) == "on"


# --------------------------------------------------------------------------- writing

def set_off_folders(paths: list[str], now: float | None = None) -> list[str]:
    """Add each folder as `sharing: off` (realpath root). Existing entries are kept; a folder already listed is set
    to off. Returns the realpath roots written. Refuses to overwrite a policy file it cannot read."""
    entries = _entries()
    stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now if now is not None else time.time()))
    written = []
    for p in paths:
        root = _real(p)
        written.append(root)
        for e in entries:
            if _real(e["root"]) == root:
                e.update(sharing="off", updated_at=stamp)
                break
        else:
            entries.append({"root": root, "project_key": path_key(root), "sharing": "off", "updated_at": stamp})
    config.write_json_atomic(config.policies_path(), {"schema": 1, "projects": entries})
    return written


def set_on_folder(path: str, now: float | None = None) -> tuple[str, str]:
    """Switch one folder back on: its own `sharing: off` entry becomes `sharing: on` (realpath root; nothing inside
    the folder is opened). Returns (root, outcome): `on` (changed), `already_on` (no off entry for this root) or
    `inside_off:<root>` (still off: a folder above it, or this package's own data directory, is off; nothing is
    changed for that). Refuses to overwrite a policy file it cannot read (PolicyFileError)."""
    root = _real(path)
    entries = _entries()
    own = _real(config.paddock_dir())
    if inside(root, own):
        return root, f"inside_off:{own}"
    above = [e["root"] for e in entries if e["sharing"] == "off" and _real(e["root"]) != root and inside(root, e["root"])]
    if above:
        return root, f"inside_off:{_real(above[0])}"
    stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now if now is not None else time.time()))
    changed = False
    for e in entries:
        if _real(e["root"]) == root and e["sharing"] == "off":
            e.update(sharing="on", updated_at=stamp)
            changed = True
    if not changed:
        return root, "already_on"
    config.write_json_atomic(config.policies_path(), {"schema": 1, "projects": entries})
    return root, "on"


def folder_entries() -> list[dict]:
    """The folders of projects.json as {root, sharing, updated_at} (PolicyFileError when it cannot be read)."""
    return [{"root": e["root"], "sharing": e["sharing"], "updated_at": e.get("updated_at")} for e in _entries()]


# --------------------------------------------------------------------------- project identity

def _protected(path: str) -> bool:
    home = config.home()
    return any(inside(path, os.path.join(home, d)) for d in _PROTECTED)


def normalize_origin(url: str) -> str:
    """Lowercase host, user info removed, `git@host:path` -> `https://host/path`, trailing `.git`
    and `/` removed."""
    u = url.strip()
    m = re.match(r"^[\w.-]+@([\w.-]+):(?!//)(.+)$", u)
    if m:
        u = f"https://{m.group(1)}/{m.group(2).lstrip('/')}"
    u = re.sub(r"^([A-Za-z][A-Za-z0-9+.-]*://)[^@/]+@", r"\1", u)
    m = re.match(r"^([A-Za-z][A-Za-z0-9+.-]*://)([^/]+)(.*)$", u)
    if m:
        u = m.group(1).lower() + m.group(2).lower() + m.group(3)
    while u.endswith("/") or u.endswith(".git"):
        u = u[:-1] if u.endswith("/") else u[:-4]
    return u


def _git_meta(d: str) -> tuple[str | None, bool]:
    """(config path, git metadata is off). Every step (the `.git` entry, a worktree's gitdir, its common directory and
    the config) is decided by the folder policy before it is opened or stat-ed: a `.git` link or a linked worktree
    pointing from an on folder into a switched-off checkout is never followed. (For a folder that is itself off, the
    callers decide; its key stays the one it had when it was on.)"""
    g = os.path.join(d, ".git")
    if not os.path.lexists(g):
        return None, False
    gate = decide(d) == "on"
    def off(p: str) -> bool:
        return gate and decide(p) != "on"
    if off(g):
        return None, True
    if os.path.isdir(g):
        cfg = os.path.join(g, "config")
        if off(cfg):
            return None, True
        return (cfg if os.path.isfile(cfg) else None), False
    if os.path.isfile(g):
        try:
            with open(g, encoding="utf-8", errors="replace") as f:
                line = f.read(4096).strip()
        except OSError:
            return None, False
        if line.startswith("gitdir:"):
            gd = line[7:].strip()
            gd = gd if os.path.isabs(gd) else os.path.normpath(os.path.join(d, gd))
            if off(gd):
                return None, True
            common = gd
            try:
                with open(os.path.join(gd, "commondir"), encoding="utf-8") as f:
                    c = f.read().strip()
                common = c if os.path.isabs(c) else os.path.normpath(os.path.join(gd, c))
            except OSError:
                pass
            cfg = os.path.join(common, "config")
            if off(cfg):
                return None, True
            return (cfg if os.path.isfile(cfg) else None), False
    return None, False


def _git_config(d: str) -> str | None:
    """<d>/.git/config, or for a worktree (.git is a file "gitdir: <repo>/.git/worktrees/<name>") the main
    repository's config, so every worktree of one repository gets the same project_key. None when it is in an off
    folder (nothing there is opened)."""
    return _git_meta(d)[0]


def _repo_ident(cwd: str) -> str | None:
    """Normalized origin URL of the repository holding cwd, else "local:" + the main repository root. None outside
    a git repository and inside TCC-protected folders."""
    if _protected(cwd):
        return None
    d = _real(cwd)
    while True:
        cfg, meta_off = _git_meta(d)
        if meta_off:                    # its git metadata is in an off folder: identified by its own path only
            return "local:" + d
        if cfg:
            try:
                with open(cfg, encoding="utf-8", errors="replace") as f:
                    text = f.read()
                m = re.search(r'\[remote "origin"\][^\[]*?url\s*=\s*(\S+)', text, re.S)
                origin = m.group(1) if m else None
            except OSError:
                origin = None
            if origin:
                return normalize_origin(origin)
            root = os.path.dirname(cfg)
            if os.path.basename(root) == ".git":
                root = os.path.dirname(root)
            return "local:" + root
        parent = os.path.dirname(d)
        if parent == d:
            return None
        d = parent


def _key(ident: str) -> str:
    return hashlib.sha256((POLICY_PREFIX + ident).encode("utf-8")).hexdigest()[:32]


def repo_key(cwd: str | None) -> str | None:
    """Repository identity for grouping automated jobs (worktrees of one repository group together)."""
    if not cwd:
        return None
    ident = _repo_ident(cwd)
    return _key(ident) if ident else None


def path_key(root: str) -> str:
    """The key written for a folder being switched off: from its path only ("local:" + realpath). Nothing inside the
    folder is opened (not its `.git/config`), since the member is excluding it. Decisions use `root`, never this key."""
    return _key("local:" + _real(root))


def project_key(cwd: str | None) -> str | None:
    """The project_key of the folder (None when the folder is unknown)."""
    if not cwd:
        return None
    return _key(_repo_ident(cwd) or "local:" + _real(cwd))
