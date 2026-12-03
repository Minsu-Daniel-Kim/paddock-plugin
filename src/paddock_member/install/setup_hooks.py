"""`setup` / `uninstall`: install the signal hooks for the four agents, showing every change first.

`plan()` lists, for every file, the exact unified diff (JSON files) and the exact commands (Claude Code plugin and
Gemini CLI extension installs, which the official `claude plugin` and `gemini extensions` CLIs perform). `apply()` backs every file up under
~/.nitro/paddock/backups/<timestamp>/ before writing and records a manifest. Uninstall removes only our entries (other
changes made since are kept) and runs the matching `claude plugin uninstall` / `marketplace remove` commands.

Order: the member settings file (`ask_before_send: true`) and the folder policy answer (the company-folder
question) are written first, before any hook.

What is installed (every hook runs `paddock hook <agent> <event>`; the Codex, Gemini settings and Antigravity hooks
use the absolute path of the installed CLI, and their text never changes between versions, so Codex hook trust survives
updates):
- Claude Code: plugin `paddock` from the plugin repository itself, at this CLI's release tag:
  `claude plugin marketplace add <owner>/<repo>@v<version>`, then `claude plugin install` and `claude plugin update`,
  per Claude config dir. The plugin (hooks SessionStart, UserPromptSubmit, Stop, SessionEnd, PreCompact; skill
  paddock; userConfig
  auto_collect / ask_before_send; `bin/paddock`, the launcher that finds the installed CLI) lives at the top of the
  repository (`.claude-plugin/marketplace.json`, `plugins/paddock/`), so the member reviews what runs. No permission
  rule is added anywhere: `outbox approve` and `settings set` always go through the agent's normal permission prompt.
- Codex: <CODEX_HOME>/hooks.json, Stop + SessionStart + UserPromptSubmit, for every CODEX_HOME found.
- Gemini CLI: ~/.gemini/settings.json named hooks paddock-member-AfterAgent / -SessionEnd, plus a small extension
  (settings, SessionStart and BeforeAgent hooks; `gemini-extension.json` and `hooks/hooks.json` at the repository
  root) installed with `gemini extensions install <repository> --ref v<version>`.
- Antigravity: ~/.gemini/config/hooks.json key "paddock-member": Stop + SessionStart + PreInvocation.

SessionStart and the prompt events (UserPromptSubmit, BeforeAgent, PreInvocation) also check the Paddock inbox with
one short request to the Paddock server (`inbox/live.py`); the other hooks never use the network.

The repository and tag come from this package's own metadata (`[project.urls] Repository` in pyproject.toml and the
version), so the plugin and the extension are always the release this CLI came from.
"""
from __future__ import annotations

import difflib
import json
import os
import re
import shlex
import shutil
import subprocess
import time
import urllib.parse
from importlib import metadata

from .. import __version__
from .. import config as member_config
from ..collector import config
from ..collector.adapters import claude_code, codex
from ..local import policy

TAG = "paddock"                     # Claude Code plugin name and Gemini CLI extension name
HOOK_KEY = "paddock-member"
# The marketplace `name` in .claude-plugin/marketplace.json (tests/install/test_plugin_layout.py checks they match).
MARKETPLACE = "paddock"
PLUGIN_ID = f"{TAG}@{MARKETPLACE}"
# v0.1.0 installed the plugin from a local marketplace of this name; setup replaces it and uninstall removes it.
LEGACY_MARKETPLACES = ("paddock-nitro",)
DIST = "paddock-member"
_AGENTS = "claude_code|codex|gemini_cli|antigravity"
CODEX_EVENTS = ("Stop", "SessionStart", "UserPromptSubmit")
ANTIGRAVITY_EVENTS = ("Stop", "SessionStart", "PreInvocation")
_OURS_CMD = re.compile(r"^(?:'[^']*/paddock'|\S*/paddock|paddock) hook (?:" + _AGENTS + r") [A-Za-z]+$")


def hook_cmd(bin_path: str, agent: str, event: str) -> str:
    return f"{shlex.quote(bin_path)} hook {agent} {event}"


def _is_ours(h) -> bool:
    """Exactly our hook entries: our name, or the command `<.../paddock> hook <agent> <event>`."""
    if not isinstance(h, dict):
        return False
    return str(h.get("name", "")).startswith(HOOK_KEY + "-") or bool(_OURS_CMD.match(str(h.get("command", ""))))


def _without_ours(groups) -> list:
    """Hook groups with only our hook entries taken out; a group is dropped only when nothing else is left in it
    (a member's own hook placed in the same group stays)."""
    out = []
    for g in groups or []:
        if not isinstance(g, dict):
            out.append(g)
            continue
        hs = g.get("hooks") or []
        keep = [h for h in hs if not _is_ours(h)]
        if len(keep) == len(hs):
            out.append(g)
        elif keep:
            out.append({**g, "hooks": keep})
    return out


# --------------------------------------------------------------------------- JSON merges (pure functions)

def merge_codex(doc: dict, bin_path: str) -> dict:
    doc = json.loads(json.dumps(doc or {}))
    hooks = doc.setdefault("hooks", {})
    for ev in CODEX_EVENTS:
        groups = _without_ours(hooks.get(ev, []))
        groups.append({"hooks": [{"type": "command", "command": hook_cmd(bin_path, "codex", ev), "timeout": 5}]})
        hooks[ev] = groups
    return doc


def merge_gemini_settings(doc: dict, bin_path: str) -> dict:
    doc = json.loads(json.dumps(doc or {}))
    hooks = doc.setdefault("hooks", {})
    for ev in ("AfterAgent", "SessionEnd"):
        groups = _without_ours(hooks.get(ev, []))
        groups.append({"hooks": [{"name": f"{HOOK_KEY}-{ev}", "type": "command",
                                  "command": hook_cmd(bin_path, "gemini_cli", ev), "timeout": 5000,
                                  "description": "Paddock: leave a marker for the local collector"}]})
        hooks[ev] = groups
    return doc


def merge_antigravity(doc: dict, bin_path: str) -> dict:
    doc = json.loads(json.dumps(doc or {}))
    doc[HOOK_KEY] = {ev: [{"type": "command", "command": hook_cmd(bin_path, "antigravity", ev), "timeout": 5}]
                     for ev in ANTIGRAVITY_EVENTS}
    return doc


def installed_events() -> list[tuple[str, str, list[str]]]:
    """(agent, file, events with our hook) for the hook files `setup` writes, for `paddock doctor`."""
    out = []
    for kind, path in json_targets():
        doc, err = _read_json(path)
        if err or doc is None:
            continue
        if kind == "antigravity":
            ours = doc.get(HOOK_KEY) if isinstance(doc.get(HOOK_KEY), dict) else {}
            events = sorted(ev for ev, hs in ours.items() if isinstance(hs, list) and any(_is_ours(h) for h in hs))
        else:
            hooks = doc.get("hooks") if isinstance(doc.get("hooks"), dict) else {}
            events = sorted(ev for ev, groups in hooks.items() if isinstance(groups, list) and any(
                _is_ours(h) for g in groups if isinstance(g, dict) for h in (g.get("hooks") or [])))
        out.append((kind, path, events))
    return out


def remove_ours(kind: str, doc: dict) -> dict:
    doc = json.loads(json.dumps(doc or {}))
    if kind == "antigravity":
        doc.pop(HOOK_KEY, None)
        return doc
    hooks = doc.get("hooks")
    if isinstance(hooks, dict):
        for ev in list(hooks.keys()):
            groups = _without_ours(hooks[ev])
            if groups:
                hooks[ev] = groups
            else:
                del hooks[ev]
        if not hooks:
            del doc["hooks"]
    return doc


# --------------------------------------------------------------------------- targets

def _read_json(path: str) -> tuple[dict | None, str | None]:
    """(doc, error). Missing or empty file = {}. Non-JSON content = error (the file is left alone)."""
    try:
        text = open(path, encoding="utf-8").read()
    except FileNotFoundError:
        return {}, None
    except OSError as e:
        return None, type(e).__name__
    if not text.strip():
        return {}, None
    try:
        doc = json.loads(text)
    except ValueError:
        return None, "not valid JSON; left untouched"
    return (doc, None) if isinstance(doc, dict) else (None, "not a JSON object; left untouched")


def _dump(doc: dict) -> str:
    return json.dumps(doc, indent=2, ensure_ascii=False) + "\n"


def json_targets() -> list[tuple[str, str]]:
    home = config.scan_home()
    out = []
    for h in codex.homes([]):
        if os.path.isdir(h):
            out.append(("codex", os.path.join(os.path.realpath(h), "hooks.json")))
    seen = set()
    out = [t for t in out if not (t[1] in seen or seen.add(t[1]))]
    if os.path.isdir(os.path.join(home, ".gemini")):
        out.append(("gemini", os.path.join(home, ".gemini", "settings.json")))
        out.append(("antigravity", os.path.join(home, ".gemini", "config", "hooks.json")))
    return out


def claude_config_dirs() -> list[str]:
    seen, out = set(), []
    for d in claude_code.config_dirs([]):
        r = os.path.realpath(os.path.expanduser(d))
        if r not in seen and os.path.isdir(r):
            seen.add(r)
            out.append(r)
    return out


def release() -> tuple[str, str]:
    """(repository URL, tag) this CLI was released from: the `Repository` project URL of this package and v<version>.
    The Claude Code plugin and the Gemini extension are installed from exactly there."""
    for entry in metadata.metadata(DIST).get_all("Project-URL") or []:
        label, _, url = entry.partition(",")
        if label.strip().lower() == "repository":
            return url.strip().rstrip("/"), f"v{__version__}"
    raise LookupError(f"{DIST} has no Repository project URL")


def github_slug(url: str) -> str:
    """`owner/repo` of a GitHub repository URL (the form `claude plugin marketplace add` takes)."""
    return urllib.parse.urlsplit(url).path.strip("/").removesuffix(".git")


def _legacy_installs(cfg_dir: str) -> list[str]:
    """Old marketplaces of ours that this Claude config dir still declares (from v0.1.0)."""
    doc, _err = _read_json(os.path.join(cfg_dir, "settings.json"))
    doc = doc or {}
    known = doc.get("extraKnownMarketplaces") if isinstance(doc.get("extraKnownMarketplaces"), dict) else {}
    enabled = doc.get("enabledPlugins") if isinstance(doc.get("enabledPlugins"), dict) else {}
    return [m for m in LEGACY_MARKETPLACES if m in known or f"{TAG}@{m}" in enabled]


def claude_commands(cfg_dir: str, remove: bool = False) -> list[list[str]]:
    legacy = []
    for m in _legacy_installs(cfg_dir):
        legacy += [["claude", "plugin", "uninstall", f"{TAG}@{m}", "--scope", "user"],
                   ["claude", "plugin", "marketplace", "remove", m]]
    if remove:
        return [["claude", "plugin", "uninstall", PLUGIN_ID, "--scope", "user"],
                ["claude", "plugin", "marketplace", "remove", MARKETPLACE], *legacy]
    repo, tag = release()
    sw = member_config.load()
    # --config writes pluginConfigs, so /config shows the same values as config.json from the start
    # (observed: without it, Claude Code exports no CLAUDE_PLUGIN_OPTION_* variable to the hooks).
    cfg = [x for k in member_config.SWITCHES for x in ("--config", f"{k}={'true' if sw.get(k) else 'false'}")]
    # `marketplace add` with a new ref re-points an existing marketplace of the same name; `install` is a no-op when
    # the plugin is already installed, so `update` moves it to the version at the new ref (both observed with
    # Claude Code 2.1.334).
    return [*legacy,
            ["claude", "plugin", "marketplace", "add", f"{github_slug(repo)}@{tag}", "--scope", "user"],
            ["claude", "plugin", "install", PLUGIN_ID, "--scope", "user", *cfg],
            ["claude", "plugin", "update", PLUGIN_ID, "--scope", "user"]]


def gemini_commands(remove: bool = False) -> list[list[str]]:
    if remove:
        return [["gemini", "extensions", "uninstall", TAG]]
    repo, tag = release()
    # `install` refuses an extension that is already there, including v0.1.0's linked one (observed, Gemini CLI
    # 0.69.0), so an existing one is uninstalled first. --consent: the member has seen the files in this plan and
    # the repository; --skip-settings: the switches live in config.json, and the settings prompt waits on stdin.
    pre = [["gemini", "extensions", "uninstall", TAG]] \
        if os.path.isdir(os.path.join(config.scan_home(), ".gemini", "extensions", TAG)) else []
    return [*pre, ["gemini", "extensions", "install", repo, "--ref", tag, "--consent", "--skip-settings"]]


# --------------------------------------------------------------------------- plan / apply

def _text(path: str) -> str:
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except OSError:
        return ""


def _paddock_changes(off_folders: list[str], notes: list[str]) -> list[dict]:
    """The member settings file (created with the launch defaults when missing) and the folder policy answer. Both
    come first so that no hook ever runs before `ask_before_send: true` is on disk."""
    out = []
    cp = member_config.config_path()
    if not os.path.exists(cp):
        out.append({"kind": "paddock_config", "path": cp, "before": "",
                    "after": _dump(member_config.DEFAULTS)})
    pp = member_config.policies_path()
    try:
        entries = policy._entries()
    except policy.PolicyFileError as e:
        notes.append(f"{pp}: {e}; left untouched (every folder counts as off until it is fixed)")
        return out
    stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    new = [dict(e) for e in entries]
    for p in off_folders:
        root = os.path.realpath(os.path.expanduser(p))
        hit = next((e for e in new if os.path.realpath(e["root"]) == root), None)
        if hit is not None:
            if hit["sharing"] != "off":
                hit.update(sharing="off", updated_at=stamp)
        else:
            new.append({"root": root, "project_key": policy.project_key(root), "sharing": "off", "updated_at": stamp})
    before = _text(pp)
    after = _dump({"schema": 1, "projects": new})
    if not os.path.exists(pp) or new != entries:
        out.append({"kind": "paddock_policy", "path": pp, "before": before, "after": after})
    return out


def plan(bin_path: str, remove: bool = False, off_folders: list[str] | None = None) -> dict:
    changes, notes = [], []
    if not remove:
        changes += _paddock_changes(list(off_folders or []), notes)
    for kind, path in json_targets():
        doc, err = _read_json(path)
        if err:
            notes.append(f"{path}: {err}")
            continue
        new = remove_ours(kind, doc) if remove else {"codex": merge_codex, "gemini": merge_gemini_settings,
                                                     "antigravity": merge_antigravity}[kind](doc, bin_path)
        before = _dump(doc) if os.path.exists(path) else ""
        after = _dump(new)
        if remove and not os.path.exists(path):
            continue
        if before != after:
            changes.append({"kind": kind, "path": path, "before": before, "after": after})
    commands = []
    for d in claude_config_dirs():
        for c in claude_commands(d, remove):
            commands.append({"env": {"CLAUDE_CONFIG_DIR": d}, "argv": c, "settings": os.path.join(d, "settings.json")})
    if os.path.isdir(os.path.join(config.scan_home(), ".gemini")):
        for c in gemini_commands(remove):
            commands.append({"env": {}, "argv": c, "settings": None})
    if not remove and any(c["kind"] == "codex" for c in changes):
        notes.append("Codex runs a new hook only after you review it: open Codex, type /hooks and trust the three "
                     "paddock hooks (developers.openai.com/codex/hooks, 'Review and trust hooks'). Until then Codex "
                     "skips them without a warning. The hook text does not change between versions, so this is "
                     "needed once for each new hook.")
    return {"changes": changes, "commands": commands, "notes": notes}


def render(p: dict) -> str:
    out = []
    for c in p["changes"]:
        out.append(f"=== {c['kind']}: {c['path']}")
        out.extend(difflib.unified_diff(c["before"].splitlines(), c["after"].splitlines(),
                                        fromfile=c["path"] + " (now)", tofile=c["path"] + " (after)", lineterm=""))
    for c in p["commands"]:
        env = " ".join(f"{k}={json.dumps(v)}" for k, v in c["env"].items())
        out.append(f"=== command: {env + ' ' if env else ''}{' '.join(json.dumps(a) if (' ' in a or not a) else a for a in c['argv'])}")
        if c["settings"] and c["argv"][2:3] in (["install"], ["uninstall"]) and PLUGIN_ID in c["argv"]:
            verb = "adds" if c["argv"][2] == "install" else "removes"
            out.append(f"    changes {c['settings']} ({verb} extraKnownMarketplaces[\"{MARKETPLACE}\"], enabledPlugins"
                       f"[\"{PLUGIN_ID}\"], pluginConfigs[\"{PLUGIN_ID}\"]); the real diff is printed after it runs")
    for n in p["notes"]:
        out.append(f"!!! {n}")
    return "\n".join(out)


def apply(p: dict, bin_path: str, remove: bool = False, runner=subprocess.run) -> str:
    ts = time.strftime("%Y%m%d-%H%M%S") + f"-{os.getpid()}"
    bdir = os.path.join(member_config.ensure_dir(member_config.paddock_dir()), "backups", ts)
    os.makedirs(bdir, mode=0o700, exist_ok=True)
    log = []
    for c in p["changes"]:
        path = c["path"]
        if os.path.exists(path):
            dst = os.path.join(bdir, path.strip("/").replace("/", "__"))
            shutil.copy2(path, dst)
            log.append(f"backup {path} -> {dst}")
        if c["kind"] in ("paddock_config", "paddock_policy"):
            member_config.write_json_atomic(path, json.loads(c["after"]))
            log.append(f"wrote {path}")
            continue
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + f".{HOOK_KEY}.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(c["after"])
        if os.path.exists(path):
            shutil.copymode(path, tmp)
        os.replace(tmp, path)
        log.append(f"wrote {path}")
    for c in p["commands"]:
        sp = c["settings"]
        before = open(sp).read() if sp and os.path.exists(sp) else ""
        if sp and os.path.exists(sp):
            shutil.copy2(sp, os.path.join(bdir, sp.strip("/").replace("/", "__")))
        env = dict(os.environ)
        env.update(c["env"])
        try:
            cp = runner(c["argv"], env=env, capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL)
            log.append(f"ran {' '.join(c['argv'])} -> exit {cp.returncode}")
        except (subprocess.TimeoutExpired, OSError) as e:
            log.append(f"FAILED {' '.join(c['argv'])}: {type(e).__name__}; the other changes stay applied")
        if sp:
            after = open(sp).read() if os.path.exists(sp) else ""
            log.extend(difflib.unified_diff(before.splitlines(), after.splitlines(), fromfile=sp + " (before)",
                                            tofile=sp + " (after)", lineterm=""))
    with open(os.path.join(bdir, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump({"remove": remove, "bin": bin_path, "changes": [c["path"] for c in p["changes"]],
                   "commands": p["commands"]}, f, indent=2)
    return "\n".join(log)
