"""`setup` / `uninstall`: install the signal hooks for the four agents, showing every change first.

`plan()` lists, for every file, the exact change (JSON files; `render()` shows only the changed lines, secret-looking
values masked) and the exact commands (Claude Code plugin and Gemini CLI extension installs, which the official
`claude plugin` and `gemini extensions` CLIs perform), each with the absolute path of the program found at plan time,
the release (tag, and the commit this CLI was installed from), the targets and the full off-folder list; `plan_digest()`
covers all of it. `apply_checked()` backs every file up once per run, before its first change, in a new folder under
~/.paddock/backups/, writes hook files through `mkstemp`, runs the commands in order, checks that Claude Code's
marketplace clone and the Gemini extension are at that commit, and on the first failure stops and restores everything
from the backups. It records a manifest. Uninstall removes only our entries (other changes made since are kept) and
runs the matching `claude plugin uninstall` / `marketplace remove` commands.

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
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import tempfile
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
DIST = "paddock-member"
_AGENTS = "claude_code|codex|gemini_cli|antigravity"
CODEX_EVENTS = ("Stop", "SessionStart", "UserPromptSubmit")
ANTIGRAVITY_EVENTS = ("Stop", "SessionStart", "PreInvocation")
GEMINI_SETTINGS_EVENTS = ("AfterAgent", "SessionEnd")
# The hooks of the Claude Code plugin (plugins/paddock/hooks/hooks.json) and of the Gemini CLI extension
# (hooks/hooks.json at the repository root), for the setup outline shown before anything is read (a test compares them).
CLAUDE_PLUGIN_HOOKS = ("SessionStart", "UserPromptSubmit", "Stop", "SessionEnd", "PreCompact")
GEMINI_EXTENSION_HOOKS = ("SessionStart", "BeforeAgent")
HOOKS = {"codex": CODEX_EVENTS, "gemini": GEMINI_SETTINGS_EVENTS, "antigravity": ANTIGRAVITY_EVENTS}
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
    for ev in GEMINI_SETTINGS_EVENTS:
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


def _our_source(src) -> bool:
    """A marketplace source that is this CLI's own repository (any ref):
    `{"source": "github", "repo": "<owner>/<repo>"}` as `claude plugin marketplace add <owner>/<repo>@<ref>` records it in `known_marketplaces.json` and
    `extraKnownMarketplaces` (observed, Claude Code 2.1.334)."""
    try:
        repo, _tag = release()
    except LookupError:
        return False
    return isinstance(src, dict) and src.get("source") == "github" \
        and str(src.get("repo", "")).casefold() == github_slug(repo).casefold()


def foreign_marketplace(cfg_dir: str) -> bool:
    """True when this Claude config dir knows a marketplace named like ours whose source is not our repository: setup
    would re-point it and uninstall would remove it, so neither may touch it."""
    known, _e = _read_json(os.path.join(cfg_dir, "plugins", "known_marketplaces.json"))
    settings, _e = _read_json(os.path.join(cfg_dir, "settings.json"))
    extra = (settings or {}).get("extraKnownMarketplaces")
    for doc in (known or {}, extra if isinstance(extra, dict) else {}):
        entry = doc.get(MARKETPLACE) if isinstance(doc, dict) else None
        if isinstance(entry, dict) and not _our_source(entry.get("source")):
            return True
    return False


def foreign_plugins(cfg_dir: str) -> list[tuple[str, str, str | None]]:
    """`(plugin id, scope, project path)` of every `paddock@<marketplace>` this Claude config dir declares from a
    marketplace other than ours, enabled or not, at user scope (`settings.json` `enabledPlugins`) or installed at any
    scope (`plugins/installed_plugins.json`, project installs included): a `paddock` plugin installed some other way,
    whose hooks and skill would run next to ours."""
    out: list[tuple[str, str, str | None]] = []
    settings, _e = _read_json(os.path.join(cfg_dir, "settings.json"))
    enabled = (settings or {}).get("enabledPlugins")
    for k in enabled if isinstance(enabled, dict) else {}:
        if isinstance(k, str) and k.startswith(f"{TAG}@") and k != PLUGIN_ID:
            out.append((k, "user", None))
    installed, _e = _read_json(os.path.join(cfg_dir, "plugins", "installed_plugins.json"))
    plugins = (installed or {}).get("plugins")
    for k, entries in (plugins.items() if isinstance(plugins, dict) else []):
        if not (isinstance(k, str) and k.startswith(f"{TAG}@") and k != PLUGIN_ID):
            continue
        for e in entries if isinstance(entries, list) else []:
            if isinstance(e, dict):
                scope = e.get("scope") if e.get("scope") in ("user", "project", "local") else "user"
                where = e.get("projectPath") if isinstance(e.get("projectPath"), str) else None
                out.append((k, scope, where))
    return sorted(set(out), key=lambda t: (t[0], t[1], t[2] or ""))


def foreign_stop(cfg_dirs: list[str] | None = None) -> str | None:
    """The one line `paddock setup` stops with when a Claude config dir has another `paddock` plugin or a marketplace
    named like ours from another source (None when there is none). Setup never changes or removes either: the line
    names the one command that uninstalls exactly that plugin (never a marketplace), for the member to approve."""
    for d in claude_config_dirs() if cfg_dirs is None else cfg_dirs:
        env = f"CLAUDE_CONFIG_DIR={shlex.quote(d)}"
        for pid, scope, where in foreign_plugins(d):
            cmd = f"{env} claude plugin uninstall {shlex.quote(pid)} --scope {scope}"
            if where:
                cmd = f"cd {shlex.quote(where)} && {cmd}"
            return mask(f"paddock setup: Claude Code ({d}) has another paddock plugin, {pid} ({scope}), from another "
                        "marketplace; its hooks and skill would run alongside this one, so setup stopped and changed "
                        f"nothing. If the member agrees to remove that plugin, run only `{cmd}`, then `paddock setup` "
                        "again.")
        if foreign_marketplace(d):
            return mask(f"paddock setup: Claude Code ({d}) has a marketplace named {MARKETPLACE} from another source; "
                        "setup would point it at this repository, so it stopped and changed nothing. Show the member "
                        "what that marketplace is and let them decide; this client never removes or changes it.")
    return None


def claude_commands(cfg_dir: str, remove: bool = False) -> list[list[str]]:
    if remove:
        if foreign_marketplace(cfg_dir):            # not ours under our name: uninstall leaves it alone
            return []
        return [["claude", "plugin", "uninstall", PLUGIN_ID, "--scope", "user"],
                ["claude", "plugin", "marketplace", "remove", MARKETPLACE]]
    repo, tag = release()
    sw = member_config.load()
    # --config writes pluginConfigs, so /config shows the same values as config.json from the start
    # (observed: without it, Claude Code exports no CLAUDE_PLUGIN_OPTION_* variable to the hooks).
    cfg = [x for k in member_config.SWITCHES for x in ("--config", f"{k}={'true' if sw.get(k) else 'false'}")]
    # `marketplace add` with a new ref re-points an existing marketplace of the same name; `install` is a no-op when
    # the plugin is already installed, so `update` moves it to the version at the new ref (both observed with
    # Claude Code 2.1.334).
    return [["claude", "plugin", "marketplace", "add", f"{github_slug(repo)}@{tag}", "--scope", "user"],
            ["claude", "plugin", "install", PLUGIN_ID, "--scope", "user", *cfg],
            ["claude", "plugin", "update", PLUGIN_ID, "--scope", "user"]]


def gemini_commands(remove: bool = False) -> list[list[str]]:
    if remove:
        return [["gemini", "extensions", "uninstall", TAG]]
    repo, tag = release()
    # The extension comes from exactly the commit this CLI was installed from when that is known: `--ref <commit>` makes
    # Gemini CLI clone and check out that commit (observed, Gemini CLI 0.69.0: no GitHub release under that name, so it
    # falls back to `git fetch <ref>` + checkout, and records `"type": "git", "ref": "<commit>"` in the extension's
    # `.gemini-extension-install.json`); `apply_checked` reads that record back. A development build uses the tag.
    ref = release_commit() or tag
    # `install` refuses an extension that is already there, a linked one included (observed, Gemini CLI 0.69.0), so
    # an existing one is uninstalled first. --consent: the member has seen the files in this plan and
    # the repository; --skip-settings: the switches live in config.json, and the settings prompt waits on stdin.
    pre = [["gemini", "extensions", "uninstall", TAG]] \
        if os.path.isdir(os.path.join(config.scan_home(), ".gemini", "extensions", TAG)) else []
    return [*pre, ["gemini", "extensions", "install", repo, "--ref", ref, "--consent", "--skip-settings"]]


GEMINI_INSTALL_RECORD = ".gemini-extension-install.json"


def gemini_installed_ref() -> str | None:
    """The ref Gemini CLI recorded for our installed extension (`.gemini-extension-install.json`), or None."""
    doc, _e = _read_json(os.path.join(config.scan_home(), ".gemini", "extensions", TAG, GEMINI_INSTALL_RECORD))
    ref = (doc or {}).get("ref")
    return ref if isinstance(ref, str) and (doc or {}).get("type") == "git" else None


# --------------------------------------------------------------------------- plan / apply

def _text(path: str) -> str:
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except OSError:
        return ""


def _paddock_changes(off_folders: list[str], notes: list[str], stamp: str) -> list[dict]:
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
    new = [dict(e) for e in entries]
    for p in off_folders:
        root = os.path.realpath(os.path.expanduser(p))
        hit = next((e for e in new if os.path.realpath(e["root"]) == root), None)
        if hit is not None:
            if hit["sharing"] != "off":
                hit.update(sharing="off", updated_at=stamp)
        else:
            new.append({"root": root, "project_key": policy.path_key(root), "sharing": "off", "updated_at": stamp})
    before = _text(pp)
    after = _dump({"schema": 1, "projects": new})
    if not os.path.exists(pp) or new != entries:
        out.append({"kind": "paddock_policy", "path": pp, "before": before, "after": after})
    return out


TOOL_NOT_FOUND = "{tool} CLI not found on PATH: {what} is left out of this plan (install {tool} and run setup again)."
# Secret-looking values the plan never prints: the scanner's patterns (`local/secrets.py`) and Paddock's own login and
# poll tokens (the `auth/keychain.py` shapes, written here because tests may stand in for the auth package).
PADDOCK_TOKEN = re.compile(r"\b(?:pdt|plt)_[A-Za-z0-9_\-]{16,}")


def mask(text: str) -> str:
    """`text` with every secret-looking value replaced: what `--plan` and the apply log may show an agent."""
    from ..local import secrets
    masked, _types = secrets.redact(text)
    return PADDOCK_TOKEN.sub("[REDACTED:paddock-token]", masked)


def release_commit() -> str | None:
    """The git commit this CLI was installed from (`direct_url.json`, PEP 610, which uv writes for a git install), when
    it came from the plugin repository; None for any other install (a local or development build)."""
    try:
        raw = metadata.distribution(DIST).read_text("direct_url.json")
        doc = json.loads(raw) if raw else {}
        repo, _tag = release()
    except (metadata.PackageNotFoundError, ValueError, LookupError, OSError):
        return None
    vcs = doc.get("vcs_info") if isinstance(doc, dict) else None
    commit = vcs.get("commit_id") if isinstance(vcs, dict) else None
    same = str(doc.get("url", "")).rstrip("/").removesuffix(".git") == repo.removesuffix(".git")
    return commit if same and isinstance(commit, str) and re.fullmatch(r"[0-9a-f]{40}", commit) else None


def marketplace_dir(cfg_dir: str) -> str:
    """Where Claude Code keeps its clone of a marketplace added from GitHub: `<plugins root>/marketplaces/<name>/`
    (code.claude.com/docs/en/plugins/loading, the table of plugin files)."""
    return os.path.join(cfg_dir, "plugins", "marketplaces", MARKETPLACE)


def marketplace_commit(cfg_dir: str, runner=subprocess.run) -> str | None:
    """The commit of Claude Code's clone of our marketplace (a local `git rev-parse`, no network), or None."""
    d = marketplace_dir(cfg_dir)
    git = shutil.which("git")
    if not git or not os.path.isdir(os.path.join(d, ".git")):
        return None
    try:
        cp = runner([git, "-C", d, "rev-parse", "HEAD"], capture_output=True, text=True, timeout=20,
                    stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        return None
    out = (cp.stdout or "").strip()
    return out if cp.returncode == 0 and re.fullmatch(r"[0-9a-f]{40}", out) else None


def _claude_state(cfg_dir: str) -> list[str]:
    """What a `claude plugin` command may change in a config dir: saved before it runs, restored on a rollback."""
    root = os.path.join(cfg_dir, "plugins")
    return [os.path.join(cfg_dir, "settings.json"), os.path.join(root, "known_marketplaces.json"),
            os.path.join(root, "installed_plugins.json"), marketplace_dir(cfg_dir),
            os.path.join(root, "cache", MARKETPLACE)]


CODEX_TRUST_NOTE = ("Codex runs a new hook only after you review it: open Codex, type /hooks and trust the three "
                    "paddock hooks (developers.openai.com/codex/hooks, 'Review and trust hooks'). Until then Codex skips "
                    "them without a warning. The hook text does not change between versions, so this is needed once for "
                    "each new hook.")


def planned_commands(remove: bool, notes: list[str]) -> tuple[list[dict], list[str]]:
    """(the `claude plugin` / `gemini extensions` commands, the Claude config dirs). Reads no file: which config dirs
    and extension folders exist, the programs on PATH (`which`), this package's own release and the member's Paddock
    switches (`~/.paddock/config.json`). A missing CLI adds a note."""
    commands: list[dict] = []
    claude_dirs = claude_config_dirs()
    claude_exe = shutil.which("claude") if claude_dirs else None
    if claude_dirs and not claude_exe:
        notes.append(TOOL_NOT_FOUND.format(tool="claude", what="the Claude Code plugin"))
    for d in claude_dirs if claude_exe else []:
        for c in claude_commands(d, remove):
            commands.append({"env": {"CLAUDE_CONFIG_DIR": d}, "argv": c, "exe": os.path.realpath(claude_exe),
                             "settings": os.path.join(d, "settings.json"), "state": _claude_state(d)})
    gemini_home = os.path.join(config.scan_home(), ".gemini")
    if os.path.isdir(gemini_home):
        gemini_exe = shutil.which("gemini")
        if not gemini_exe:
            notes.append(TOOL_NOT_FOUND.format(tool="gemini", what="the Gemini CLI extension"))
        for c in gemini_commands(remove) if gemini_exe else []:
            commands.append({"env": {}, "argv": c, "exe": os.path.realpath(gemini_exe), "settings": None,
                             "state": [os.path.join(gemini_home, "extensions", TAG)]})
    return commands, claude_dirs


def plan(bin_path: str, remove: bool = False, off_folders: list[str] | None = None) -> dict:
    changes, notes = [], []
    stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    if not remove:
        changes += _paddock_changes(list(off_folders or []), notes, stamp)
    targets = json_targets()
    for kind, path in targets:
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
    commands, claude_dirs = planned_commands(remove, notes)
    if not remove and any(c["kind"] == "codex" for c in changes):
        notes.append(CODEX_TRUST_NOTE)
    out = {"changes": changes, "commands": commands, "notes": notes, "stamp": stamp, "bin": bin_path,
           "targets": [path for _k, path in targets] + claude_dirs}
    if not remove:
        repo, tag = release()
        out["release"] = {"repo": repo, "tag": tag, "commit": release_commit()}
        out["off_folders"] = off_folders_after(out)
    return out


def plan_digest(p: dict) -> str:
    """First 16 hex characters of the SHA-256 of everything `p` would do and protect: each file's path, its content now
    and after, each command with its environment and the absolute path of the program that runs it, the release (tag
    and commit) the plugin comes from, the paddock executable the hooks run, every target file and folder, and the
    full list of folders that are off once it is applied (those already off included). The time written into the
    folder policy is left out, so the same plan shown a moment later has the same digest. `paddock setup --said`
    applies a plan only when it has the digest the member was shown (`paddock setup --plan`)."""
    stamp = p.get("stamp") or ""
    doc = {"changes": [[c["kind"], c["path"], c["before"], c["after"].replace(stamp, "<now>") if stamp else c["after"]]
                       for c in p["changes"]],
           "commands": [[c["env"], c["argv"], c.get("exe")] for c in p["commands"]],
           "notes": list(p["notes"]), "bin": p.get("bin"), "targets": list(p.get("targets") or []),
           "release": p.get("release"), "off_folders": sorted(p.get("off_folders") or [])}
    return hashlib.sha256(json.dumps(doc, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:16]


def agents_found() -> list[dict]:
    """The agents whose settings `setup` would change on this Mac, and where (read only)."""
    out = []
    dirs = claude_config_dirs()
    if dirs:
        out.append({"agent": "claude_code", "where": dirs})
    targets = json_targets()
    for kind, agent in (("codex", "codex"), ("gemini", "gemini_cli"), ("antigravity", "antigravity")):
        where = [path for k, path in targets if k == kind]
        if where:
            out.append({"agent": agent, "where": where})
    return out


def off_folders_after(p: dict) -> list[str]:
    """The folders switched off once `p` is applied (those already off, and those `p` adds)."""
    change = next((c for c in p["changes"] if c["kind"] == "paddock_policy"), None)
    if change is not None:
        try:
            doc = json.loads(change["after"])
        except ValueError:
            doc = {}
        entries = doc.get("projects") if isinstance(doc, dict) else None
    else:
        try:
            entries = policy._entries()
        except policy.PolicyFileError:
            entries = None
    return [str(e["root"]) for e in (entries or []) if isinstance(e, dict) and e.get("sharing") == "off"]


def _argv_text(c: dict) -> str:
    argv = [c.get("exe") or c["argv"][0], *c["argv"][1:]]
    return " ".join(json.dumps(a) if (" " in a or not a) else a for a in argv)


def render(p: dict) -> str:
    """Every change as the lines it changes (no unchanged context), every command with the program that runs it, and
    the notes; secret-looking values masked."""
    out = []
    for c in p["changes"]:
        out.append(f"=== {c['kind']}: {c['path']}")
        out.extend(difflib.unified_diff(c["before"].splitlines(), c["after"].splitlines(),
                                        fromfile=c["path"] + " (now)", tofile=c["path"] + " (after)", lineterm="",
                                        n=0))
    for c in p["commands"]:
        env = " ".join(f"{k}={json.dumps(v)}" for k, v in c["env"].items())
        out.append(f"=== command: {env + ' ' if env else ''}{_argv_text(c)}")
        if c["settings"] and c["argv"][2:3] in (["install"], ["uninstall"]) and PLUGIN_ID in c["argv"]:
            verb = "adds" if c["argv"][2] == "install" else "removes"
            out.append(f"    changes {c['settings']} ({verb} extraKnownMarketplaces[\"{MARKETPLACE}\"], enabledPlugins"
                       f"[\"{PLUGIN_ID}\"], pluginConfigs[\"{PLUGIN_ID}\"]); the real diff is printed after it runs")
    for n in p["notes"]:
        out.append(f"!!! {n}")
    return mask("\n".join(out))


class _Run:
    """One apply run: a backup of each path taken before this run first changes it (one per path, never overwritten
    by a later step of the same run), and the rollback that restores them."""

    def __init__(self, bdir: str):
        self.bdir = bdir
        self.saved: dict[str, str | None] = {}           # path -> its backup, or None when it did not exist

    def save(self, path: str, log: list[str]) -> None:
        if path in self.saved:
            return
        if not os.path.lexists(path):
            # The highest missing folder above it is created by this run too: a rollback removes it again.
            top, parent = None, os.path.dirname(path)
            while parent and parent != os.path.dirname(parent) and not os.path.lexists(parent):
                top, parent = parent, os.path.dirname(parent)
            if top is not None and top not in self.saved:
                self.saved[top] = None
            self.saved[path] = None
            return
        dst = os.path.join(self.bdir, path.strip("/").replace("/", "__"))
        if os.path.isdir(path) and not os.path.islink(path):
            shutil.copytree(path, dst, symlinks=True)
        else:
            shutil.copy2(path, dst, follow_symlinks=False)
        self.saved[path] = dst
        log.append(f"backup {path} -> {dst}")

    def rollback(self, log: list[str]) -> None:
        for path, dst in reversed(list(self.saved.items())):
            try:
                if os.path.isdir(path) and not os.path.islink(path):
                    shutil.rmtree(path)
                elif os.path.lexists(path):
                    os.unlink(path)
                if dst is not None:
                    if os.path.isdir(dst) and not os.path.islink(dst):
                        shutil.copytree(dst, path, symlinks=True)
                    else:
                        shutil.copy2(dst, path, follow_symlinks=False)
                    log.append(f"restored {path}")
                elif not os.path.lexists(path):
                    log.append(f"removed {path} (created by this run)")
            except OSError as e:
                log.append(f"COULD NOT RESTORE {path}: {type(e).__name__}; its backup is {dst}")


def _write_file(path: str, text: str) -> None:
    """Replace `path` with `text` through a new temporary file in the same folder (`mkstemp`: O_CREAT | O_EXCL, never
    an existing file or a symlink), keeping the old file's mode."""
    folder = os.path.dirname(path)
    os.makedirs(folder, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=folder, prefix=f".{HOOK_KEY}-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        if os.path.isfile(path) and not os.path.islink(path):
            shutil.copymode(path, tmp)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def apply_checked(p: dict, bin_path: str, remove: bool = False, runner=subprocess.run) -> tuple[str, bool]:
    """Apply `p`: files first, then the commands in order. The first command that fails (an exit code other than 0, a
    timeout, a missing program, or a marketplace clone not at the commit this CLI was installed from) stops the run,
    and everything this run changed is restored from its backups. Returns (log, ok)."""
    backups = member_config.ensure_dir(os.path.join(member_config.ensure_dir(member_config.paddock_dir()), "backups"))
    # A new folder for every run (never shared with another run in the same second or process).
    bdir = tempfile.mkdtemp(prefix=time.strftime("%Y%m%d-%H%M%S") + f"-{os.getpid()}-", dir=backups)
    log: list[str] = []
    run = _Run(bdir)
    ok = True
    try:
        for c in p["changes"]:
            run.save(c["path"], log)
            if c["kind"] in ("paddock_config", "paddock_policy"):
                member_config.write_json_atomic(c["path"], json.loads(c["after"]))
            else:
                _write_file(c["path"], c["after"])
            log.append(f"wrote {c['path']}")
        commit = (p.get("release") or {}).get("commit")
        for c in p["commands"]:
            for path in c.get("state") or ([c["settings"]] if c["settings"] else []):
                run.save(path, log)
            sp = c["settings"]
            before = _text(sp) if sp else ""
            env = dict(os.environ)
            env.update(c["env"])
            argv = [c.get("exe") or c["argv"][0], *c["argv"][1:]]
            shown = " ".join(c["argv"])
            try:
                cp = runner(argv, env=env, capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL)
                code = cp.returncode
            except (subprocess.TimeoutExpired, OSError) as e:
                log.append(f"FAILED {shown}: {type(e).__name__}")
                ok = False
                break
            log.append(f"ran {shown} -> exit {code}")
            if code != 0:
                log.append(f"FAILED {shown}: exit {code}")
                ok = False
                break
            if sp:
                log.extend(difflib.unified_diff(before.splitlines(), _text(sp).splitlines(), fromfile=sp + " (before)",
                                                tofile=sp + " (after)", lineterm="", n=0))
            if not remove and commit and c["argv"][1:4] == ["plugin", "marketplace", "add"]:
                got = marketplace_commit(c["env"]["CLAUDE_CONFIG_DIR"], runner)
                if got != commit:
                    log.append(f"FAILED {shown}: the marketplace clone is at {got or 'an unknown commit'}, not at "
                               f"{commit} (the commit this CLI was installed from)")
                    ok = False
                    break
                log.append(f"checked: the marketplace clone is at {commit}")
            if not remove and commit and c["argv"][1:3] == ["extensions", "install"]:
                got = gemini_installed_ref()
                if got != commit:
                    log.append(f"FAILED {shown}: the Gemini extension was installed from {got or 'an unknown ref'}, "
                               f"not from {commit} (the commit this CLI was installed from)")
                    ok = False
                    break
                log.append(f"checked: the Gemini extension is at {commit}")
    except OSError as e:
        log.append(f"FAILED: {type(e).__name__} while writing")
        ok = False
    if not ok:
        log.append("Stopped at the first failure; restoring everything this run changed from its backups.")
        run.rollback(log)
    with open(os.path.join(bdir, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump({"remove": remove, "bin": bin_path, "ok": ok, "changes": [c["path"] for c in p["changes"]],
                   "commands": p["commands"], "saved": run.saved}, f, indent=2)
    return mask("\n".join(log)), ok


def apply(p: dict, bin_path: str, remove: bool = False, runner=subprocess.run) -> str:
    """`apply_checked` for callers that only print the log."""
    return apply_checked(p, bin_path, remove=remove, runner=runner)[0]
