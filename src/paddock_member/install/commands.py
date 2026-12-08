"""`paddock setup` and `paddock uninstall`.

Every way to install ends in the same plan (`setup_hooks.plan`: member settings, folder policy, the Claude Code plugin
through the official `claude plugin marketplace add` / `claude plugin install` for each Claude config dir, Codex,
Gemini CLI and Antigravity hooks), applied with backups and followed by `paddock doctor`:

- **First install, by the member's agent: one question, one yes.** Before the first sign-in nothing is read: no agent
  settings, no folder policy, no git config, no session.
  1. `paddock setup --plan [--off-folder <path> ...] [--format json]` prints the data notice lines, the setup
     outline (`_outline`: only what is known without reading a file: the agents found, the files it will change and
     the hooks it adds to each, the commands and the programs that run them, the release, the `paddock` the hooks run,
     the folders that stay off, the records it writes, the browser sign-in), a line asking for folders to keep out,
     and one `plan_digest` over the notice and the outline. The agent shows it unchanged and asks once.
  2. After the member's yes: `paddock setup --plan-digest <d> [--off-folder <path> ...] --said-stdin` with the reply on
     standard input. The outline is computed again and must have that digest (folders given now that the question did
     not show are left out of the digest: they only narrow what is read; they are recorded and shown). The reply goes
     to `~/.paddock/setup_pending.json` and the setup record, and the browser sign-in starts (`auth.start_login`;
     completing it is the member's OK to the data notice), waiting about 100 seconds.
  3. `paddock setup --continue` keeps waiting. Once logged in, under the setup lock the real plan is computed; when it
     does nothing beyond the outline shown (lines already in place may be missing) it is applied without asking
     again; otherwise nothing is applied and only the differing lines are shown, with the logged-in apply command.
     A failed or cancelled sign-in installs nothing.
- **A member already logged in** (`--plan` shows the exact plan, changed lines only, secret-looking values masked;
  `--plan-digest <d> --said-stdin` applies it under the lock when the files still give that digest; the reply, the
  digest and a digest of the off folders go to `~/.paddock/setup_consent.json`, mode 600, as "applying", then
  "applied" or "failed").
- **The member types it** at their own terminal: `paddock setup` runs `paddock login` when needed, asks the
  company-folder question and "apply?" on `/dev/tty`, or `--apply` applies without asking.

A reply that is empty, a placeholder (`<...>`), text Paddock printed itself, or holds a secret-looking value or a
Paddock token is refused. Inside a recognised agent shell (`inbox.commands.AGENT_ENV_MARKERS`) `--apply` is refused and
a bare `paddock setup` only shows the plan (or the first-install question).

The hooks run this installed package's own `paddock` executable: found by path (the console script next to the running
interpreter, or the `paddock` on PATH or given with `--bin` only when it resolves to that same file); no candidate
program is ever run to identify it. A failed install command stops the run and restores what it changed.

Neither path installs a permission rule or an auto-allow entry for any agent. Nothing downloads anything by itself
later. Like the inbox and channel commands, the words check guards against an agent's mistakes; it is not a security
boundary against an agent allowed to run arbitrary code.
"""
from __future__ import annotations

import argparse
import contextlib
import fcntl
import hashlib
import json
import os
import re
import secrets
import shlex
import shutil
import sys
import time

from .. import config as member_config
from . import setup_hooks

FOLDER_QUESTION = ("Any folder Paddock should never read (client or company work, for example ~/work)? Everything "
                   "inside it is off too. Paths separated by commas, or Enter for none: ")
# The same question as a line inside the one question the member's agent shows.
AGENT_FOLDER_QUESTION = ("Any folders to keep out (client or company work)? Say which; you can also switch folders off "
                         "later.")
SETUP_CONSENT_SCHEMA = 1
SETUP_CONSENT_KEEP = 50
SETUP_PENDING_SCHEMA = 1
LOCK_WAIT_S = 30.0
LOGIN_WAIT_S = 100
"""How long one run waits for the browser sign-in: under the usual agent tool time limit (`device.CONTINUE_WAIT_S`)."""
EXIT_PENDING = 3
STDIN_MAX = 10_000
REPLY_END = "PADDOCK_REPLY"
"""Prefix of the heredoc delimiter in the apply command. Each shown plan gets `PADDOCK_REPLY_<random>` (`_delimiter`),
so the member's reply cannot end the heredoc early by chance; a reply containing the prefix is refused."""
# The line the plan shows where the member's reply goes. Text Paddock printed is never accepted as the reply.
REPLY_PLACEHOLDER = "(the member's reply, verbatim)"
CONTINUE = "paddock setup --continue"
LOGIN_FIRST = ("Not logged in to Paddock and nothing was read or changed. Agent: run `paddock setup --plan`, show its "
               "output to the member unchanged and ask once; it covers the setup and the sign-in.")
AGENT_PATH = ("Agent: show the plan to the member unchanged; after their yes, run the apply command at its end with "
              "their reply in place of the bracketed line (on standard input). Nothing is applied without it.")
# Markers of a template rather than a reply (compared case-insensitively).
PLACEHOLDER = re.compile(r"<[^<>\n]{1,200}>")
TEMPLATE_MARKERS = ("the member's reply", "the member's words")
NOTHING = " Nothing was changed."


def _p(*a) -> None:
    print(*a)


def register(sub) -> None:
    s = sub.add_parser("setup", help="install the hooks for the four agents (shows every change first)")
    s.add_argument("--plan", action="store_true",
                   help="show what setup will do and its plan_digest; changes nothing (before the first login: the "
                        "data notice lines and the setup outline as one question)")
    s.add_argument("--format", choices=("text", "json"), default="text", help="output of --plan")
    s.add_argument("--said", help="the member's own reply agreeing to the plan shown (when their agent applies it)")
    s.add_argument("--said-stdin", action="store_true",
                   help="read the member's reply from standard input instead of --said")
    s.add_argument("--plan-digest", help="the plan_digest of the plan shown to the member (`paddock setup --plan`)")
    s.add_argument("--continue", dest="continue_", action="store_true",
                   help="first install: keep waiting for the browser sign-in, then apply")
    s.add_argument("--wait", type=int, help="with --continue: seconds to wait for the sign-in in this run")
    s.add_argument("--apply", action="store_true",
                   help="at your own terminal: apply without asking (the diff is still printed)")
    s.add_argument("--bin", help="path of this installed paddock executable (must be this install's own)")
    s.add_argument("--off-folder", action="append", default=None, metavar="PATH",
                   help="folder to switch off (repeatable); without it the question is asked at the terminal")
    s.set_defaults(func=cmd_setup)
    u = sub.add_parser("uninstall", help="remove our hooks and plugin (shows every change first)")
    u.add_argument("--apply", action="store_true")
    u.set_defaults(func=cmd_uninstall)


def _tty_line(prompt: str) -> str | None:
    """A line typed by a person at the terminal, or None without a terminal."""
    if not sys.stdin.isatty():
        return None
    try:
        with open("/dev/tty", "r+", encoding="utf-8") as tty:
            tty.write(prompt)
            tty.flush()
            return tty.readline().strip()
    except OSError:
        return None


def own_executable(given: str | None) -> tuple[str | None, str | None]:
    """(path, None) of this installed package's own `paddock` executable, or (None, why). Found by path only: the
    console script next to the running interpreter; the `paddock` on PATH or `--bin` is used (for the hook text) only
    when it resolves to that same file. Nothing is run to identify it, and no file is read."""
    own = os.path.join(os.path.dirname(sys.executable), "paddock")
    if not os.path.isfile(own):
        return None, "Could not find this install's paddock executable (run the installed paddock)." + NOTHING
    own_real = os.path.realpath(own)
    if given:
        cand = os.path.abspath(os.path.expanduser(given))
        if os.path.realpath(cand) != own_real:
            return None, f"--bin {cand} is not the paddock install that is running; it was not run or used." + NOTHING
        return cand, None
    found = shutil.which("paddock")
    if found and os.path.realpath(found) == own_real:
        return os.path.abspath(found), None
    return own, None


def _logged_in() -> bool:
    from ..api import Api, ApiError
    try:
        return member_config.consent_ok() and Api().current_token_fp() is not None
    except ApiError:
        return False


def _login() -> int:
    """`paddock login` through the auth subpackage's own command: the notice lines, then the browser sign-in."""
    mod = member_config.auth()
    ap = argparse.ArgumentParser(prog="paddock")
    sub = ap.add_subparsers(dest="cmd")
    mod.register(sub)
    args = ap.parse_args(["login"])
    return int(args.func(args) or 0)


def _at_terminal() -> bool:
    """A person at a real terminal: standard input is a terminal, `/dev/tty` opens, and no agent shell marker is set.
    `--apply` (applying without the member's recorded reply) needs all three."""
    if _in_agent_shell() or not sys.stdin.isatty():
        return False
    try:
        fd = os.open("/dev/tty", os.O_RDWR | os.O_NOCTTY)
    except OSError:
        return False
    try:
        return os.isatty(fd)
    finally:
        os.close(fd)


def _in_agent_shell() -> bool:
    """Run by an agent's tool shell (Claude Code, Codex, Gemini CLI set these markers)."""
    from ..inbox.commands import AGENT_ENV_MARKERS
    return any(os.environ.get(k) for k in AGENT_ENV_MARKERS)


# --------------------------------------------------------------------------- the member's reply

def read_said_stdin(stream) -> str:
    """The member's reply from standard input (the documented form is a quoted heredoc, so the shell expands nothing):
    at most STDIN_MAX characters, the final line break(s) removed."""
    return stream.read(STDIN_MAX + 1).rstrip("\n")


def _norm(text: str) -> str:
    return " ".join(text.casefold().split()).strip(" \"'`.,!?()[]")


def _printed_phrases() -> set[str]:
    return {_norm(x) for x in (REPLY_PLACEHOLDER, AGENT_PATH, LOGIN_FIRST, FOLDER_QUESTION, AGENT_FOLDER_QUESTION,
                               FIRST_AGENT_LINE, *NEXT_STEPS_TEXTS)}


def check_reply(raw: str | None) -> tuple[str | None, str | None]:
    """(the member's reply, None) or (None, why): refused when empty after trimming, a placeholder or text Paddock
    printed itself, holding a Paddock token or a secret-looking value, or longer than the words limit."""
    from ..inbox.commands import check_words
    if raw is None or not raw.strip():
        return None, "The member's reply is empty: pass exactly what the member said in this conversation." + NOTHING
    low = raw.casefold()
    if PLACEHOLDER.search(raw) or any(m.casefold() in low for m in TEMPLATE_MARKERS) \
            or _norm(raw) in _printed_phrases():
        return None, ("That is a placeholder or text Paddock printed, not the member's reply. Pass only what the "
                      "member said agreeing to the plan." + NOTHING)
    if setup_hooks.PADDOCK_TOKEN.search(raw):
        return None, "The reply contains something that looks like a Paddock token." + NOTHING
    if REPLY_END.casefold() in low:
        return None, f"The reply contains {REPLY_END} (the end-of-input marker). Pass only the member's reply." + NOTHING
    words, why = check_words(raw)
    if words is None:
        return None, f"{why}{NOTHING}"
    return words, None


def _reply(args) -> tuple[str | None, str | None]:
    if args.said_stdin:
        return check_reply(read_said_stdin(sys.stdin))
    return check_reply(args.said)


# --------------------------------------------------------------------------- lock and consent record

class SetupBusy(Exception):
    pass


@contextlib.contextmanager
def setup_lock():
    """An exclusive lock (`~/.paddock/setup.lock`, fcntl) around planning again, comparing and applying."""
    path = os.path.join(member_config.ensure_dir(member_config.paddock_dir()), "setup.lock")
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    deadline = time.monotonic() + LOCK_WAIT_S
    try:
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise SetupBusy() from None
                time.sleep(0.1)
        try:
            yield
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)


BUSY = "Another paddock setup is running. Try again when it is done." + NOTHING


def setup_consent_path() -> str:
    return os.path.join(member_config.paddock_dir(), "setup_consent.json")


def setup_pending_path() -> str:
    return os.path.join(member_config.paddock_dir(), "setup_pending.json")


def folders_digest(folders: list[str]) -> str:
    return hashlib.sha256(json.dumps(sorted(folders), ensure_ascii=False).encode("utf-8")).hexdigest()[:16]


def _records() -> list:
    raw = member_config.read_json(setup_consent_path())
    return raw.get("records") if isinstance(raw, dict) and isinstance(raw.get("records"), list) else []


def _write_records(records: list) -> None:
    member_config.write_json_atomic(setup_consent_path(),
                                    {"schema": SETUP_CONSENT_SCHEMA, "records": records[-SETUP_CONSENT_KEEP:]})


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _append_record(rec: dict) -> None:
    records = _records()
    records.append({"accepted_at": _now(), "method": "member_words", **rec})
    _write_records(records)


def _record_words(words: str, digest: str, p: dict, args) -> str:
    """Append the member's reply and the digest of the plan they agreed to, as "applying" (under the setup lock). No
    folder path is stored: only a digest of the off-folder list the plan showed."""
    from ..groups.confirm import redact_words
    from ..inbox.commands import session_ref, source_agent
    _append_record({"member_words": redact_words(words, 0), "plan_digest": digest,
                    "off_folders_digest": folders_digest(p.get("off_folders") or []),
                    "session_ref": session_ref(args), "source_agent": source_agent(), "result": "applying"})
    return setup_consent_path()


def _set_result(digest: str, result: str, key: str = "plan_digest", was: str = "applying") -> None:
    records = _records()
    for r in reversed(records):
        if isinstance(r, dict) and r.get(key) == digest and r.get("result") == was:
            r["result"] = result
            break
    _write_records(records)


# --------------------------------------------------------------------------- the plan as shown

def _delimiter() -> str:
    return f"{REPLY_END}_{secrets.token_hex(6).upper()}"


def _apply_text(digest: str, off: list[str]) -> str:
    folders = "".join(f" --off-folder {shlex.quote(x)}" for x in off)
    end = _delimiter()
    return (f"paddock setup --plan-digest {digest}{folders} --said-stdin <<'{end}'\n"
            f"{REPLY_PLACEHOLDER}\n{end}")


def _plan_doc(b: str, off: list[str]) -> tuple[dict, dict]:
    """(the plan, what `--plan` shows of it). Reads only; called only after the login."""
    p = setup_hooks.plan(b, off_folders=off)
    digest = setup_hooks.plan_digest(p)
    doc = {
        "schema": 1,
        "logged_in": True,
        "first_install": False,
        "agents": setup_hooks.agents_found(),
        "off_folders": list(p.get("off_folders") or []),
        "folder_question": AGENT_FOLDER_QUESTION,
        "changes": [{"kind": c["kind"], "path": c["path"], "creates": not os.path.exists(c["path"])}
                    for c in p["changes"]],
        "commands": [{"env": c["env"], "argv": c["argv"], "exe": c.get("exe")} for c in p["commands"]],
        "release": p.get("release"),
        "consent_record": {"path": setup_consent_path(),
                           "stores": ["member_words", "plan_digest", "off_folders_digest", "session_ref",
                                      "source_agent", "result"]},
        "notes": list(p["notes"]),
        "diff": setup_hooks.render(p),
        "plan_digest": digest,
        "apply": _apply_text(digest, off),
        "apply_reply": "stdin",
    }
    return p, doc


AGENT_NAMES = {"claude_code": "Claude Code", "codex": "Codex", "gemini_cli": "Gemini CLI", "antigravity": "Antigravity"}


def _command_line(c: dict) -> str:
    return (" ".join(f"{k}={shlex.quote(v)}" for k, v in c["env"].items()) + (" " if c["env"] else "")
            + " ".join(shlex.quote(a) for a in [c.get("exe") or c["argv"][0], *c["argv"][1:]]))


def _release_line(rel: dict) -> str:
    commit = rel.get("commit")
    check = (f"commit {commit}, checked after install (a different commit stops and restores everything)" if commit
             else "development install: its commit is unknown and not checked")
    return f"{setup_hooks.github_slug(rel['repo'])}@{rel['tag']} ({check})"


def _render_plan(doc: dict) -> str:
    out = ["Paddock setup plan (nothing has changed yet)", ""]
    agents = ", ".join(AGENT_NAMES.get(a["agent"], a["agent"]) for a in doc["agents"]) or "none found"
    out.append(f"Agents found: {agents}")
    out.append("Folders kept off (never read or shared; those already off included): "
               + (", ".join(doc["off_folders"]) or "none"))
    out.append(f"Ask the member: {doc['folder_question']}")
    if doc.get("release"):
        out.append(f"Claude Code plugin from: {_release_line(doc['release'])}")
    out.append("")
    out.append("Files it changes (each backed up first):")
    out.extend(f"  - {c['path']}{' (new)' if c['creates'] else ''}" for c in doc["changes"])
    out.append(f"  - {doc['consent_record']['path']} (appended when applied: the member's reply, plan_digest, a digest "
               "of the folders kept off, a session reference, the result)")
    out.append("Commands it runs (program paths as shown; the first failure stops the run and restores what it "
               "changed):")
    out.extend("  - " + _command_line(c) for c in doc["commands"])
    if not doc["commands"]:
        out.append("  - none")
    out.append("No permission rule or auto-allow entry is added to any agent.")
    if doc["notes"]:
        out.append("Notes:")
        out.extend(f"  - {n}" for n in doc["notes"])
    out.append("")
    out.append("Changed lines only (secret-looking values masked):")
    out.append(doc["diff"] or "Nothing to change.")
    out.append("")
    out.append(f"plan_digest: {doc['plan_digest']}")
    out.append("Apply (only after the member agrees, with their reply in place of the bracketed line):")
    out.append(doc["apply"])
    return "\n".join(out)


class SetupStopped(Exception):
    """Setup cannot go on and nothing was changed: the message is the one line to show."""


def preflight() -> str | None:
    """Why setup must stop before planning or applying (another `paddock` plugin or a marketplace named like ours from
    another source in a Claude config dir; a collector ledger this build does not read), or None. Reads only; called
    only after the sign-in, and again under the setup lock right before applying."""
    from ..collector import ledger
    return setup_hooks.foreign_stop() or ledger.check_format()


def _show_stop(args, stop: str) -> int:
    if getattr(args, "plan", False) and getattr(args, "format", "text") == "json":
        print(json.dumps({"schema": 1, "logged_in": True, "stopped": stop}, ensure_ascii=False, indent=2))
    else:
        _p(stop)
    return 2


def _show_plan(args, b: str, header: str | None = None) -> int:
    stop = preflight()
    if stop:
        return _show_stop(args, stop)
    _plan, doc = _plan_doc(b, list(args.off_folder or []))
    if args.format == "json":
        print(setup_hooks.mask(json.dumps(doc, ensure_ascii=False, indent=2)))
        return 0
    if header:
        _p(header + "\n")
    _p(setup_hooks.mask(_render_plan(doc)))
    return 0


# --------------------------------------------------------------------------- first install: one question

FIRST_AGENT_LINE = ("Agent: show everything above to the member unchanged (the whole data notice, if they ask: "
                    "`paddock login --show-notice`) and ask once whether to go ahead. After their yes, run this "
                    "with their reply in place of the bracketed line, adding --off-folder <path> for each folder they "
                    "named:")


def _off_paths(folders: list[str] | None) -> list[str]:
    """The folders as setup records them (`realpath`; nothing inside them is read), in order, without repeats."""
    out: list[str] = []
    for f in folders or []:
        r = os.path.realpath(os.path.expanduser(f))
        if r not in out:
            out.append(r)
    return out


def _outline(b: str, off: list[str]) -> dict:
    """What setup will do, from what is known without reading any file: which agent config folders and settings
    files exist (not their content), the programs on PATH, this package's release, the `paddock` the hooks run, the
    folders the member named. Used before the first sign-in."""
    notes: list[str] = []
    files: list[dict] = []
    if not member_config.exists():
        files.append({"kind": "paddock_config", "path": member_config.config_path(), "hooks": []})
    # The folder policy file: setup creates it even when no folder is switched off, so it is always shown.
    files.append({"kind": "paddock_policy", "path": member_config.policies_path(), "hooks": []})
    targets = setup_hooks.json_targets()
    files += [{"kind": k, "path": path, "hooks": list(setup_hooks.HOOKS[k])} for k, path in targets]
    commands, claude_dirs = setup_hooks.planned_commands(False, notes)
    if any(k == "codex" for k, _p in targets):
        notes.append(setup_hooks.CODEX_TRUST_NOTE)
    repo, tag = setup_hooks.release()
    return {"agents": setup_hooks.agents_found(), "files": files,
            "commands": [{"env": c["env"], "argv": c["argv"], "exe": c.get("exe")} for c in commands],
            "claude_dirs": claude_dirs, "release": {"repo": repo, "tag": tag, "commit": setup_hooks.release_commit()},
            "bin": b, "off_folders": sorted(off), "notes": notes}


def first_digest(outline: dict, notice_digest: str) -> str:
    """The one digest of the first-install question: the data notice (lines and full text, through its own digest) and
    the whole setup outline."""
    doc = {"notice_digest": notice_digest, "outline": outline}
    return hashlib.sha256(json.dumps(doc, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:16]


def _outline_lines(o: dict) -> list[str]:
    out = ["What setup will do on this Mac (nothing has been read or changed yet):",
           "- Sign you in: your browser opens; sign in with Google, GitHub or email."]
    by_kind = {f["kind"]: f for f in o["files"]}
    if o["claude_dirs"]:
        cmds = [c for c in o["commands"] if c["argv"] and c["argv"][0] == "claude"]
        where = ", ".join(o["claude_dirs"])
        how = f"install the paddock plugin from {_release_line(o['release'])}" if cmds else \
            "the claude CLI is not on PATH, so the plugin is left out"
        out.append(f"- Claude Code ({where}): {how}; plugin hooks "
                   f"{', '.join(setup_hooks.CLAUDE_PLUGIN_HOOKS)} and the paddock skill.")
    for f in o["files"]:
        if f["kind"] == "codex":
            out.append(f"- Codex: add hooks {', '.join(f['hooks'])} to {f['path']}.")
    if "gemini" in by_kind:
        f = by_kind["gemini"]
        ext = any(c["argv"][:3] == ["gemini", "extensions", "install"] for c in o["commands"])
        out.append(f"- Gemini CLI: add hooks {', '.join(f['hooks'])} to {f['path']}"
                   + (f"; install the paddock extension (hooks {', '.join(setup_hooks.GEMINI_EXTENSION_HOOKS)}) "
                      f"from {_release_line(o['release'])}." if ext else "."))
    if "antigravity" in by_kind:
        f = by_kind["antigravity"]
        out.append(f"- Antigravity: add hooks {', '.join(f['hooks'])} to {f['path']}.")
    if "paddock_config" in by_kind:
        out.append(f"- Create {by_kind['paddock_config']['path']} with \"ask before sharing\" on.")
    out.append("- Keep these folders off (never read, drafted or shared; everything inside too): "
               + (", ".join(o["off_folders"]) or "none yet") + ".")
    out.append(f"- The hooks run {o['bin']}. Every changed file is backed up first; if a step fails, everything is "
               "restored.")
    out.append(f"- Record your reply in {setup_consent_path()} (on this Mac only).")
    out.append("- No permission rule or auto-allow entry is added to any agent.")
    out.append("Commands it runs:")
    out.extend("  - " + _command_line(c) for c in o["commands"])
    if not o["commands"]:
        out.append("  - none")
    if o["notes"]:
        out.append("Notes:")
        out.extend(f"  - {n}" for n in o["notes"])
    return out


def _first_question(args, b: str) -> int:
    """Before the login: the one question (notice lines + setup outline + folder line + one digest). Reads nothing."""
    auth = member_config.auth()
    off = _off_paths(args.off_folder)
    outline = _outline(b, off)
    nd = auth.notice_digest()
    digest = first_digest(outline, nd)
    apply = _apply_text(digest, off)
    if getattr(args, "format", "text") == "json":
        doc = {"schema": 1, "logged_in": False, "first_install": True, "notice": auth.notice_lines(),
               "notice_full": "paddock login --show-notice", "notice_digest": nd, "outline": outline,
               "folder_question": AGENT_FOLDER_QUESTION, "plan_digest": digest, "apply": apply, "apply_reply": "stdin"}
        print(setup_hooks.mask(json.dumps(doc, ensure_ascii=False, indent=2)))
        return 0
    text = "\n".join([auth.notice_lines().rstrip("\n"), "", *_outline_lines(outline), "",
                      AGENT_FOLDER_QUESTION, "", f"plan_digest: {digest}", FIRST_AGENT_LINE, apply])
    _p(setup_hooks.mask(text))
    return 0


def _pending() -> dict | None:
    raw = member_config.read_json(setup_pending_path())
    if not isinstance(raw, dict) or raw.get("schema") != SETUP_PENDING_SCHEMA or not isinstance(raw.get("outline"), dict):
        return None
    return raw


def _clear_pending() -> None:
    with contextlib.suppress(FileNotFoundError):
        os.remove(setup_pending_path())


def _first_yes(args, b: str) -> int:
    """The member's one yes before the login: same outline and digest, the reply recorded, the login started with it."""
    from ..groups.confirm import redact_words
    from ..inbox.commands import session_ref, source_agent
    auth = member_config.auth()
    words, why = _reply(args)
    if words is None:
        _p(f"paddock setup: {why}")
        return 2
    given = _off_paths(args.off_folder)
    shown_off, extra = given, []
    nd = auth.notice_digest()
    outline = _outline(b, shown_off)
    if first_digest(outline, nd) != args.plan_digest:
        # Folders named only in the reply narrow what is read: they need not be in the digest.
        for n in range(len(given) - 1, -1, -1):
            cand = given[:n]
            o = _outline(b, cand)
            if first_digest(o, nd) == args.plan_digest:
                shown_off, extra, outline = cand, given[n:], o
                break
        else:
            _p("paddock setup: this is not the question the member was shown (the notice or what setup will do "
               "changed). Run `paddock setup --plan` again, show it unchanged and ask again. Nothing was sent." + NOTHING)
            return 2
    why = exclude_now(shown_off + extra)
    if why:
        _p(why)
        return 2
    pending = {"schema": SETUP_PENDING_SCHEMA, "created_at": _now(), "first_digest": args.plan_digest,
               "outline": outline, "extra_off_folders": extra, "member_words": redact_words(words, 0),
               "session_ref": session_ref(args), "source_agent": source_agent()}
    member_config.write_json_atomic(setup_pending_path(), pending)
    _append_record({"member_words": pending["member_words"], "first_digest": args.plan_digest,
                    "off_folders_digest": folders_digest(shown_off + extra), "extra_off_folders": len(extra),
                    "session_ref": pending["session_ref"], "source_agent": pending["source_agent"],
                    "result": "waiting_login"})
    rc = auth.start_login(args, again=CONTINUE, wait=LOGIN_WAIT_S)
    return _after_login(rc, pending, b, args)


def _after_login(rc: int, pending: dict, b: str, args) -> int:
    if rc == 0 and _logged_in():
        return _first_apply(pending, b, args)
    if rc == EXIT_PENDING:
        _p(f"\nAgent: the member signs in in the browser now; run `{CONTINUE}` until it finishes. Nothing is installed "
           "before the sign-in.")
        return EXIT_PENDING
    _clear_pending()
    _set_result(pending["first_digest"], "login_failed", key="first_digest", was="waiting_login")
    _p("paddock setup: the sign-in did not finish, so nothing was installed. Run `paddock setup --plan` to start "
       "again.")
    return rc or 1


def exclude_now(folders: list[str]) -> str | None:
    """Switch the folders the member named off at once (only narrows what is read), under the setup lock, before the
    consent is recorded or the sign-in starts: hooks already installed never collect from them in between. The message
    to show when it cannot be done, else None."""
    if not folders:
        return None
    from ..local import policy
    try:
        with setup_lock():
            policy.set_off_folders(folders)
    except SetupBusy:
        return BUSY
    except policy.PolicyFileError:
        return ("paddock setup: the folder settings file cannot be read, so every folder is treated as off. Fix or "
                "move it, then run this again." + NOTHING)
    return None


def _continue(args, b: str) -> int:
    pending = _pending()
    if pending is None:
        _p("paddock setup --continue: no first install is waiting. Run `paddock setup --plan`." + NOTHING)
        return 2
    more = [f for f in _off_paths(args.off_folder) if f not in (pending["outline"].get("off_folders") or [])
            and f not in (pending.get("extra_off_folders") or [])]
    if more:                                 # folders the member named while signing in: off at once, and recorded
        why = exclude_now(more)
        if why:
            _p(why)
            return 2
        pending["extra_off_folders"] = [*(pending.get("extra_off_folders") or []), *more]
        member_config.write_json_atomic(setup_pending_path(), pending)
        records = _records()
        for r in reversed(records):
            if isinstance(r, dict) and r.get("first_digest") == pending["first_digest"]:
                r["extra_off_folders"] = len(pending["extra_off_folders"])
                break
        _write_records(records)
    if _logged_in():
        return _first_apply(pending, b, args)
    wait = LOGIN_WAIT_S if args.wait is None else max(0, min(args.wait, 900))
    rc = member_config.auth().continue_login(again=CONTINUE, wait=wait)
    return _after_login(rc, pending, b, args)


def _plan_outline(p: dict) -> dict:
    return {"files": {(c["kind"], c["path"]) for c in p["changes"]},
            "commands": {json.dumps([c["env"], c["argv"], c.get("exe")], sort_keys=True) for c in p["commands"]}}


def beyond_outline(p: dict, shown: dict, extra: list[str]) -> list[str]:
    """What the real plan `p` would do that the outline the member agreed to did not show: a file or a command not in
    it, another program, release or `paddock`. Folders kept off beyond those shown only narrow what is read, and lines
    already in place (missing from `p`) are less work: neither is asked again."""
    allowed_files = {(f["kind"], f["path"]) for f in shown["files"]}
    if extra:
        allowed_files.add(("paddock_policy", member_config.policies_path()))
    allowed_cmds = {json.dumps([c["env"], c["argv"], c.get("exe")], sort_keys=True) for c in shown["commands"]}
    real = _plan_outline(p)
    out = [f"+ change {path}" for kind, path in sorted(real["files"] - allowed_files)]
    for c in sorted(real["commands"] - allowed_cmds):
        env, argv, exe = json.loads(c)
        out.append(f"+ run {_command_line({'env': env, 'argv': argv, 'exe': exe})}")
    if p.get("release") != shown.get("release") and p.get("release"):
        out.append(f"+ the plugin now comes from {_release_line(p['release'])}")
    if p.get("bin") != shown.get("bin"):
        out.append(f"+ the hooks now run {p.get('bin')}")
    return out


def _first_apply(pending: dict, b: str, args) -> int:
    """Logged in: apply the real plan when it does nothing beyond the outline the member agreed to."""
    shown = pending["outline"]
    extra = [x for x in pending.get("extra_off_folders") or [] if isinstance(x, str)]
    off = list(shown.get("off_folders") or []) + extra
    first = pending["first_digest"]
    try:
        with setup_lock():
            stop = preflight()
            if stop:
                _clear_pending()
                _set_result(first, "stopped", key="first_digest", was="waiting_login")
                _p(stop)
                return 2
            p = setup_hooks.plan(b, off_folders=off)
            more = beyond_outline(p, shown, extra)
            digest = setup_hooks.plan_digest(p)
            if more:
                _clear_pending()
                _set_result(first, "replan", key="first_digest", was="waiting_login")
                _p("paddock setup: signed in. Setup on this Mac now differs from what the member agreed to in these "
                   "lines, so nothing was applied:")
                _p(setup_hooks.mask("\n".join("  " + x for x in more)))
                _p("Agent: show the member only these lines and ask about them. After their yes, run this with their "
                   "reply in place of the bracketed line:")
                _p(_apply_text(digest, off))
                return 2
            _set_result(first, "applying", key="first_digest", was="waiting_login")
            records = _records()
            for r in reversed(records):
                if isinstance(r, dict) and r.get("first_digest") == first and r.get("result") == "applying":
                    r["plan_digest"] = digest
                    break
            _write_records(records)
            log, ok = setup_hooks.apply_checked(p, b)
            _set_result(digest, "applied" if ok else "failed")
    except SetupBusy:
        _p(BUSY + f" Then run `{CONTINUE}`.")
        return 2
    _clear_pending()
    _p(log)
    if extra:
        _p("Also kept off, as the member asked: " + ", ".join(extra))
    if not ok:
        _p(FAILED)
        return 1
    _finish(args, agent=True, first=True)
    return 0


# --------------------------------------------------------------------------- applying (logged in)

def _apply_locked(b: str, off: list[str], expected: str, record=None, done=None) -> tuple[str | None, bool]:
    """Under the setup lock: plan again from the files as they are now, apply only when the plan has `expected` as
    its digest. (None, False) when it changed. `record(p)` runs before applying (the consent record) and `done(ok)`
    after it, both still under the lock."""
    with setup_lock():
        stop = preflight()
        if stop:
            raise SetupStopped(stop)
        p = setup_hooks.plan(b, off_folders=off)
        if setup_hooks.plan_digest(p) != expected:
            return None, False
        if record is not None:
            record(p)
        log, ok = setup_hooks.apply_checked(p, b)
        if done is not None:
            done(ok)
        return log, ok


CHANGED = ("paddock setup: the plan differs from the one shown to the member (folders, file contents, programs or "
           "targets changed). Run `paddock setup --plan` again (with the same --off-folder), show the new plan "
           "unchanged and ask again." + NOTHING)
FAILED = ("paddock setup: an install command failed, so the run stopped and everything it changed was restored from "
          "the backups. Show the log above to the member.")


def _setup_with_words(args, b: str) -> int:
    """The member's agent applies the plan the member agreed to, with their reply."""
    if not args.plan_digest:
        _p("paddock setup: the reply needs the --plan-digest of the plan shown to the member." + NOTHING)
        return 2
    words, why = _reply(args)
    if words is None:
        _p(f"paddock setup: {why}")
        return 2
    off = list(args.off_folder or [])
    digest = args.plan_digest

    def record(p):
        where = _record_words(words, digest, p, args)
        _p(f"Recorded the member's reply and the plan (plan_digest {digest}) in {where}.")
    try:
        log, ok = _apply_locked(b, off, digest, record, done=lambda ok: _set_result(digest, "applied" if ok else "failed"))
    except SetupBusy:
        _p(BUSY)
        return 2
    except SetupStopped as e:
        return _show_stop(args, str(e))
    if log is None:
        _p(CHANGED)
        return 2
    _p(log)
    if not ok:
        _p(FAILED)
        return 1
    _finish(args, agent=True)
    return 0


NEXT_HANDLE = ("- Pick a handle: ask the member which handle to use in channels, then "
               "`paddock profile set --handle <handle> --said \"<the member's words>\"`. Channel commands need one.")
NEXT_CHANNEL = ("- Join a channel: until then an approved card reaches nobody and no introduction happens. With the "
                "invite link the member got, `paddock channels join <link>` shows a preview; after their yes, the same "
                "with --said \"<the member's words>\". Or find one with `paddock channels browse <topic>`.")
# The same at the member's own terminal (the commands there ask for confirmation instead of --said).
NEXT_HANDLE_TERMINAL = "- Pick a handle: `paddock profile set --handle <handle>`. Channel commands need one."
NEXT_CHANNEL_TERMINAL = ("- Join a channel: until then an approved card reaches nobody. With an invite link: "
                         "`paddock channels join <link>`, or find one with `paddock channels browse <topic>`.")
NEXT_PROFILE = ("- Offer the profile setup once (about 30 seconds): `paddock bootstrap scan` looks at recent projects on "
                "this Mac only, then a few short questions and one profile draft the member reads in full; it is "
                "shared only with `paddock outbox approve <id>@<hash8> --channels <slugs> --said \"<the member's "
                "words>\"` (the skill's bootstrap reference).")
NEXT_PROFILE_TERMINAL = "- Set up your profile with your agent: say \"set up my Paddock profile\"."
NEXT_STEPS_TEXTS = (NEXT_HANDLE, NEXT_CHANNEL, NEXT_HANDLE_TERMINAL, NEXT_CHANNEL_TERMINAL, NEXT_PROFILE,
                    NEXT_PROFILE_TERMINAL)


def next_steps(source_agent: str = "manual", agent: bool = True) -> list[str]:
    """What the member (through their agent) does next after setup: a handle and a channel, each only when missing.
    Two reads (`GET /v1/me/profile`, `GET /v1/groups/mine`); when the server cannot say, both lines are shown."""
    from ..api import Api, ApiError
    need_handle, need_channel = True, True
    try:
        api = Api()
        prof = api.profile(source_agent).get("data") or {}
        need_handle = not prof.get("handle")
        mine = api.groups_mine(source_agent).get("data") or {}
        need_channel = not mine.get("groups")
    except (ApiError, AttributeError, TypeError):
        pass
    handle, channel = (NEXT_HANDLE, NEXT_CHANNEL) if agent else (NEXT_HANDLE_TERMINAL, NEXT_CHANNEL_TERMINAL)
    lines = ([handle] if need_handle else []) + ([channel] if need_channel else [])
    if not _profile_shared():
        lines.append(NEXT_PROFILE if agent else NEXT_PROFILE_TERMINAL)
    return ["Next steps:", *lines] if lines else []


def _profile_shared() -> bool:
    """A profile (bootstrap) draft from this Mac was approved or sent (the local outbox only)."""
    from ..outbox import store
    return any((d.get("contribute_context") or {}).get("kind") == "bootstrap"
               and d.get("state") in ("approved", "sending", "sent") for d in store.all_drafts())


FIRST_DRAFT = ("Paddock is drafting a first card from this session now, in the background (about a minute). Then run "
               "`paddock outbox list` and show it to the member unchanged; nothing is shared until they say which "
               "numbers to share.")


def start_first_draft() -> str | None:
    """After the member's first yes and the sign-in: one draft from the agent session they are in, made by a
    background `paddock run --first-draft` (the model calls take longer than an agent's tool call should wait). Only
    the session's id is looked up here (directory listings); the background run reads it under the collector's own
    rules (consent, folder policy, secret scans). The line for the agent, or None when there is no such session."""
    import subprocess
    from ..collector import config as collector_config
    from ..collector import pipeline
    found = pipeline.current_session()
    if found is None or pipeline.find_session(None, found[1], found[0]) is None:
        return None
    agent, sid = found
    keep = ("PATH", "HOME", "USER", "LANG", "TMPDIR", "CLAUDE_CONFIG_DIR", "CODEX_HOME", "GEMINI_CLI_HOME")
    try:
        collector_config.ensure_data_home()
        subprocess.Popen([sys.executable, "-I", "-m", "paddock_member", "run", "--first-draft", "--agent", agent,
                          "--session", sid], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True, close_fds=True,
                         cwd=collector_config.data_home(), env={k: v for k, v in os.environ.items() if k in keep})
    except OSError:
        return None
    return FIRST_DRAFT


def _finish(args, agent: bool = False, first: bool = False) -> None:
    from ..inbox.commands import source_agent
    _p("\nDrafts show up in `paddock outbox list`; only a draft approved by name is shared.")
    if first:
        line = start_first_draft()
        if line:
            _p(line)
    if agent:
        _p("The Claude Code plugin loads in a new session, or in an open one after the member types /reload-plugins.")
    steps = next_steps(source_agent(), agent=agent)
    if steps:
        _p("\n".join(steps))
    _p("")
    from ..collector import commands as collector_commands
    collector_commands.cmd_doctor(args)


def cmd_setup(args) -> int:
    agent_shell = _in_agent_shell()
    words_given = args.said is not None or args.said_stdin
    if args.said is not None and args.said_stdin:
        _p("paddock setup: use --said or --said-stdin, not both." + NOTHING)
        return 2
    if args.plan and (args.apply or words_given or args.plan_digest is not None or args.continue_):
        _p("paddock setup: --plan only shows; it does not go with the options that apply." + NOTHING)
        return 2
    if args.continue_ and (args.apply or words_given or args.plan_digest is not None):
        _p("paddock setup --continue: takes no option but --off-folder, --wait and --bin." + NOTHING)
        return 2
    if args.wait is not None and not args.continue_:
        _p("paddock setup: --wait goes with --continue." + NOTHING)
        return 2
    if args.plan_digest is not None and not words_given:
        _p("paddock setup: --plan-digest goes with the member's reply (--said-stdin)." + NOTHING)
        return 2
    if words_given and args.apply:
        _p("paddock setup: the member's reply and --apply do not go together." + NOTHING)
        return 2
    if args.apply and agent_shell:
        _p("paddock setup: in an agent shell nothing is applied without the member's reply." + NOTHING + " " + AGENT_PATH)
        return 2
    if args.apply and not _at_terminal():
        _p("paddock setup: --apply is only for the member at their own terminal (there is none)." + NOTHING
           + " Without a terminal, apply only with the member's reply: `paddock setup --plan-digest <d> --said-stdin`. "
           + AGENT_PATH)
        return 2
    b, why = own_executable(args.bin)
    if not b:
        _p(why)
        return 2
    if args.continue_:
        return _continue(args, b)
    logged_in = _logged_in()
    if not logged_in and (args.plan or words_given or agent_shell):
        # The first install: nothing but paths and programs is looked at before the first sign-in.
        if words_given:
            if not args.plan_digest:
                _p("paddock setup: the reply needs the --plan-digest of the question shown to the member." + NOTHING)
                return 2
            return _first_yes(args, b)
        return _first_question(args, b)
    if args.plan:
        return _show_plan(args, b)
    if words_given:
        return _setup_with_words(args, b)
    if agent_shell:
        # An agent's tool shell: no terminal to ask, and no reply given; show the plan and how to apply it.
        return _show_plan(args, b, header="paddock setup: in an agent shell this only shows the plan; nothing was "
                                          "applied. " + AGENT_PATH)
    if not logged_in:
        _p("1/3 Sign in")
        rc = _login()
        if rc != 0 or not _logged_in():
            _p("Not logged in, so setup stopped (nothing changed). Run `paddock setup` again at your terminal.")
            return rc or 2
    stop = preflight()                       # read only after the sign-in
    if stop:
        return _show_stop(args, stop)
    off = args.off_folder
    if off is None:
        answer = _tty_line(FOLDER_QUESTION)
        off = [x.strip() for x in (answer or "").split(",") if x.strip()]
        if answer is None:
            _p("(No terminal, so the folder question was skipped; give folders with --off-folder later.)")
    p = setup_hooks.plan(b, off_folders=off)
    _p(setup_hooks.render(p) or "Nothing to change.")
    if not args.apply:
        answer = _tty_line("\nApply these changes? Files are backed up first. [y/N]: ")
        if (answer or "").lower() not in ("y", "yes"):
            _p("\nNot applied (nothing changed). To apply, run `paddock setup` at your terminal and answer y, or "
               "add --apply.")
            return 0
    try:
        log, ok = _apply_locked(b, off, setup_hooks.plan_digest(p))
    except SetupBusy:
        _p(BUSY)
        return 2
    except SetupStopped as e:
        return _show_stop(args, str(e))
    if log is None:
        _p("\nThe files changed after they were shown." + NOTHING + " Run `paddock setup` again.")
        return 2
    _p(log)
    if not ok:
        _p(FAILED)
        return 1
    _finish(args)
    return 0


def cmd_uninstall(args) -> int:
    p = setup_hooks.plan("paddock", remove=True)
    _p(setup_hooks.render(p) or "Nothing to remove.")
    if not args.apply:
        answer = _tty_line("\nRemove these? Files are backed up first. [y/N]: ")
        if (answer or "").lower() not in ("y", "yes"):
            _p("\nNothing removed. To remove, answer y at your terminal, or add --apply.")
            return 0
    try:
        with setup_lock():
            log, ok = setup_hooks.apply_checked(p, "paddock", remove=True)
    except SetupBusy:
        _p(BUSY)
        return 2
    _p(log)
    if not ok:
        _p("paddock uninstall: a command failed, so the run stopped and everything it changed was restored from the "
           "backups.")
        return 1
    _p(f"Settings, the queue and the consent records are still in {member_config.paddock_dir()}. Delete that folder "
       "to remove them all.")
    return 0
