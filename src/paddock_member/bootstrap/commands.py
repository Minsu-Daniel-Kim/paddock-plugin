"""`paddock bootstrap scan` and `paddock bootstrap queue [--update]`: profile setup, Stage 1.

- `bootstrap scan [--root PATH ...] [--format text|json]` reads, on this Mac only, a short summary of the member's
  recent git projects so their agent can draft a profile with them. **No network**: this module imports nothing that
  opens a connection (`api.py` is the only module that does), and `git` runs only `log` with lazy fetching off. Before
  anything is touched:
  1. the member has signed in on this Mac (`config.consent_ok()`), else nothing is opened at all;
  2. every folder is checked against the folder policy by its real path (`policy.decide(realpath) == "on"`) before it
     is listed or anything inside it is opened, so a folder the member switched off, everything below it (nested git
     repositories included) and anything a symlink inside an on folder points to in an off folder is never opened.
     TCC-protected folders (Desktop, Documents, Downloads) are looked at only when the member names them (`--root`).
  It looks in the current project, `~/Code`, `~/Projects` and similar folders, the folders the member switched on, and
  the `--root` folders (two levels deep), and keeps the 12 most recently used repositories. For each: the first 1,200
  characters of its README with secret-looking values masked (a line the scanner still flags is left out), the names
  (never the contents) of its manifest files, the months of its first and latest commit, and its remote URL only when
  it is a plain public URL on a public code host, with no user part or query (anything else is only marked as left
  out). Git metadata a `.git` link or a linked worktree keeps in an off folder is never opened. The repository paths
  are kept in `~/.paddock/bootstrap_scan.json` (mode 600, on this Mac): they are the draft's source folders, checked
  against the folder policy when it is queued, approved and sent.
- `bootstrap queue --input <file|-> [--update] [--channels a,b]` takes the profile the member's agent wrote with the
  member (Historical / Living / Future facts as `proposals`, public links as `evidence`, an optional short story as
  `post`), refuses it when a scanned project or the `--input` file's folder is switched off (the file is not opened),
  checks its shape and scans every string for secrets, and queues one `kind: "bootstrap"` draft (`scope.project_key`
  null, sharing category `projects`). It is printed in full. **It is never shared without the member's own words**,
  even when "ask before sharing" is off: `paddock outbox approve <id>@<hash8> --channels <slugs> --said "<words>"` is
  the only way, the channels are always named, and `outbox/send.py` refuses to send a bootstrap draft whose approval
  lacks either. `--update` makes it a new revision of the profile already shared from this Mac (the newest sent
  bootstrap draft for this server); without it, a second profile is refused. A newer queue replaces an earlier draft
  that was not shared yet.

The member's words check stops an agent's slip; it is not a security boundary against an agent allowed to run
arbitrary code (SECURITY.md).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
import uuid

from .. import config
from ..local import policy, secrets

MAX_REPOS = 12
MAX_DEPTH = 2
MAX_DIRS = 3000
README_CHARS = 1200
README_BYTES = 16_384
README_NAMES = ("README.md", "README.markdown", "README.rst", "README.txt", "README", "readme.md", "Readme.md")
# Manifest file names (only the names are read) and the stack each one points to.
MANIFESTS = {"pyproject.toml": "Python", "setup.py": "Python", "requirements.txt": "Python", "package.json": "JavaScript",
             "tsconfig.json": "TypeScript", "deno.json": "TypeScript", "Cargo.toml": "Rust", "go.mod": "Go",
             "Gemfile": "Ruby", "pom.xml": "Java", "build.gradle": "Java", "build.gradle.kts": "Kotlin",
             "Package.swift": "Swift", "composer.json": "PHP", "mix.exs": "Elixir", "pubspec.yaml": "Dart",
             "CMakeLists.txt": "C/C++", "Dockerfile": "Docker"}
DEFAULT_ROOTS = ("Code", "code", "Projects", "projects", "src", "dev", "Developer", "GitHub", "github", "repos",
                 "workspace")
SKIP_DIRS = {"node_modules", "venv", "vendor", "Library", "Applications", "Pictures", "Music", "Movies", "Public",
             "target", "dist", "build", "__pycache__"}
PUBLIC_HOSTS = ("github.com", "gitlab.com", "codeberg.org", "bitbucket.org", "sr.ht", "huggingface.co")
SCAN_FILE = "bootstrap_scan.json"
GIT_TIMEOUT_S = 5

# Facts a profile may hold (the predicates a member may propose) and the node types each takes.
HISTORICAL = {"WORKED_AT": ("Organization",), "FOUNDED": ("Organization", "Project"), "BUILT": ("Project",),
              "CONTRIBUTED_TO": ("Project",), "AUTHORED": ("Publication",),
              "EXPERIENCED_IN": ("Topic", "Technology"), "USED": ("Technology",),
              "SOLVED": ("Question", "Topic", "Technology")}
LIVING = {"BUILDING": ("Project",), "EXPLORING": ("Topic", "Technology"), "CAN_HELP_WITH": ("Topic", "Technology"),
          "LOOKING_FOR": ("Topic", "Technology", "Question")}
FUTURE = {"ASPIRES_TO": ("Topic", "Project", "Question")}
PREDICATES = {**HISTORICAL, **LIVING, **FUTURE}
PROPOSALS_MAX = 40
EVIDENCE_MAX = 10
LABEL_MAX = 200
DESCRIPTION_MAX = 600
POST_MAX = 3000
SHARING_CATEGORY = "projects"
NAMESPACE = uuid.UUID("5d0f6a1e-2c84-4b6f-9e3a-7a1c0b9d4e21")
_PARTIAL_DATE = re.compile(r"^[0-9]{4}(-[0-9]{2}(-[0-9]{2})?)?$")
_UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
_TOKEN = re.compile(r"^[A-Za-z0-9_.:-]{1,64}$")
PRECISIONS = ("year", "month", "day", "unknown")

NOT_SIGNED_IN = ("Not signed in to Paddock on this Mac, so nothing was read. Agent: run `paddock setup --plan` (first "
                 "install) or `paddock login` first.")


def _p(*a) -> None:
    print(*a)


def register(sub) -> None:
    b = sub.add_parser("bootstrap", allow_abbrev=False,
                       help="set up your profile: scan | queue (always shown in full; shared only with your words)")
    bs = b.add_subparsers(dest="bootstrap_cmd", metavar="<subcommand>")
    s = bs.add_parser("scan", allow_abbrev=False,
                      help="summarise your recent projects on this Mac (no network; switched-off folders skipped)")
    s.add_argument("--root", action="append", default=None, metavar="PATH",
                   help="another folder to look in (repeatable; two levels deep)")
    s.add_argument("--format", choices=("text", "json"), default="text")
    q = bs.add_parser("queue", allow_abbrev=False, help="queue the profile draft written with the member (JSON)")
    q.add_argument("--input", required=True, help="file path, or - for standard input")
    q.add_argument("--update", action="store_true", help="a new version of the profile already shared from this Mac")
    q.add_argument("--channels", help="the channels the member picked (comma-separated slugs): prints the approve "
                                      "command for exactly those")
    from ..api import SOURCE_AGENTS               # names only; the scan never calls the API
    q.add_argument("--agent", default="manual", choices=list(SOURCE_AGENTS), help=argparse.SUPPRESS)
    b.set_defaults(func=cmd_bootstrap)


def cmd_bootstrap(args) -> int:
    sub = getattr(args, "bootstrap_cmd", None)
    if sub == "scan":
        return cmd_scan(args)
    if sub == "queue":
        return cmd_queue(args)
    _p("paddock bootstrap scan | queue --input <file|->. Profile setup: `paddock bootstrap scan`, a few questions to "
       "the member, then `paddock bootstrap queue`.")
    return 2


# =========================================================================================== scan (no network)

def _on(path: str) -> bool:
    """The folder policy decides by real path (`policy.decide` resolves symlinks): checked before anything at `path` is
    listed or opened."""
    return policy.decide(os.path.realpath(path)) == "on"


def _tilde(path: str) -> str:
    home = config.home()
    return "~" + path[len(home):] if path == home or path.startswith(home + os.sep) else path


def _is_repo(d: str) -> bool:
    return os.path.lexists(os.path.join(d, ".git"))     # the entry itself: a `.git` link is not followed here


def _repo_root_of(cwd: str) -> str | None:
    """The git repository holding `cwd` (only when `cwd` and every folder up to the root are on)."""
    d = os.path.realpath(cwd)
    home = config.home()
    while True:
        if not _on(d):
            return None
        if _is_repo(d):
            return d
        parent = os.path.dirname(d)
        if parent == d or d == home:
            return None
        d = parent


def _roots(extra: list[str] | None) -> list[tuple[str, bool]]:
    """(folder, named by the member) in the order they are looked at."""
    home = config.home()
    out: list[tuple[str, bool]] = []
    try:
        here = _repo_root_of(os.getcwd())
    except OSError:
        here = None
    if here:
        out.append((here, False))
    out += [(os.path.join(home, n), False) for n in DEFAULT_ROOTS]
    try:
        out += [(e["root"], False) for e in policy.folder_entries() if e["sharing"] == "on"]
    except policy.PolicyFileError:
        pass                                    # every folder is off anyway (policy.decide fails closed)
    out += [(os.path.expanduser(r), True) for r in extra or []]
    return out


def _git_activity(d: str) -> float:
    """The newest change time of the repository's git data, each path decided by the policy (by its real path) before
    it is stat-ed: a `.git` link into an off folder is not followed."""
    best = 0.0
    for rel in (".git", os.path.join(".git", "HEAD"), os.path.join(".git", "index"), os.path.join(".git", "logs", "HEAD")):
        path = os.path.join(d, rel)
        if not _on(path):
            continue
        try:
            best = max(best, os.stat(path).st_mtime)
        except OSError:
            pass
    return best


def _ident(path: str) -> tuple[int, int] | str:
    """The folder's identity (device, inode): `~/Code` and `~/code` are one folder on a case-insensitive disk."""
    try:
        st = os.stat(path)
    except OSError:
        return path
    return (st.st_dev, st.st_ino)


def find_repos(extra_roots: list[str] | None = None) -> tuple[list[str], int]:
    """(the most recently used repositories, newest first, at most MAX_REPOS; folders skipped because they are off).
    Every folder is decided by the policy before it is listed; nothing below an off folder is ever touched."""
    found: dict[tuple[int, int] | str, tuple[str, float]] = {}
    skipped = 0
    visited = 0
    seen: set[tuple[int, int] | str] = set()
    for root, named in _roots(extra_roots):
        real = os.path.realpath(root)
        if not _on(real):
            skipped += named
            continue
        if not os.path.isdir(real) or (policy._protected(real) and not named):
            continue
        key = _ident(real)
        if key in seen:
            continue
        seen.add(key)
        if _is_repo(real):
            found.setdefault(key, (real, _git_activity(real)))
            continue
        stack = [(real, 0)]
        while stack and visited < MAX_DIRS:
            d, depth = stack.pop()
            visited += 1
            try:
                names = sorted(os.listdir(d))
            except OSError:
                continue
            for n in names:
                if n.startswith(".") or n in SKIP_DIRS:
                    continue
                child = os.path.realpath(os.path.join(d, n))
                if not _on(child):              # an off folder, or a symlink into one: never touched
                    skipped += 1
                    continue
                if not os.path.isdir(child) or (policy._protected(child) and not named):
                    continue
                key = _ident(child)
                if key in seen:
                    continue
                seen.add(key)
                if _is_repo(child):
                    found.setdefault(key, (child, _git_activity(child)))
                elif depth + 1 < MAX_DEPTH:
                    stack.append((child, depth + 1))
    ranked = sorted(found.values(), key=lambda x: (-x[1], x[0]))
    return [path for path, _ in ranked[:MAX_REPOS]], skipped


def _readme(repo: str, names: list[str]) -> dict | None:
    for want in README_NAMES:
        if want not in names:
            continue
        path = os.path.join(repo, want)
        if not _on(path) or not os.path.isfile(path):   # a symlink into an off folder is never opened
            continue
        try:
            with open(path, "rb") as f:
                raw = f.read(README_BYTES)
        except OSError:
            return None
        text, _rules = secrets.redact(raw.decode("utf-8", "replace"))
        # a line the scanner still flags after masking (a credential in a URL query, ...) is left out whole
        text = "\n".join(line for line in text.splitlines() if not secrets.scan_text(line))
        text = re.sub(r"<!--.*?-->", " ", text, flags=re.S)
        text = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", text)          # images
        text = re.sub(r"[ \t]+", " ", text)
        text = re.sub(r"\n{3,}", "\n\n", text).strip()
        return {"file": want, "excerpt": text[:README_CHARS]}
    return None


def _git_config_path(repo: str) -> str | None:
    cfg = policy._git_config(repo)
    return cfg if cfg and _on(cfg) else None


def _remote(cfg: str) -> dict:
    """The origin's URL when it is a plain public URL on a public code host, else only a mark that it was left out."""
    try:
        with open(cfg, encoding="utf-8", errors="replace") as f:
            text = f.read(65_536)
    except OSError:
        return {"public_url": None, "left_out": "unreadable"}
    m = re.search(r'\[remote "origin"\][^\[]*?url\s*=\s*(\S+)', text, re.S)
    if not m:
        return {"public_url": None, "left_out": "no_remote"}
    raw_url = m.group(1)
    if re.search(r"[?#]", raw_url) or re.match(r"^[A-Za-z][A-Za-z0-9+.-]*://[^/]*@", raw_url) \
            or secrets.scan_text(raw_url):
        return {"public_url": None, "left_out": "credential_or_query"}   # never shown, not even with the user part cut
    url = policy.normalize_origin(raw_url)
    from ..collector.batch import public_url
    scheme, _, rest = url.partition("://")
    host = rest.split("/", 1)[0]
    if scheme == "https" and host in PUBLIC_HOSTS and public_url(url):
        return {"public_url": url, "note": "public only if the member says so (a private repository has the same form)"}
    return {"public_url": None, "left_out": "private_or_company_remote"}


def _git(repo: str, *args: str) -> str | None:
    """`git log` output (never anything that fetches: lazy fetching off, no pager, no prompts), or None."""
    env = dict(os.environ, GIT_NO_LAZY_FETCH="1", GIT_TERMINAL_PROMPT="0", GIT_OPTIONAL_LOCKS="0", GIT_PAGER="cat",
               GIT_CONFIG_NOSYSTEM="1")
    try:
        out = subprocess.run(["git", "-C", repo, "-c", "core.fsmonitor=false", "--no-pager", "log", *args],
                             capture_output=True, text=True, timeout=GIT_TIMEOUT_S, env=env,
                             stdin=subprocess.DEVNULL, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout if out.returncode == 0 else None


def _months(repo: str) -> tuple[str | None, str | None]:
    latest = _git(repo, "-1", "--format=%cs")
    first = _git(repo, "--max-parents=0", "--format=%cs")
    def month(text: str | None, pick) -> str | None:  # noqa: ANN001
        days = [x.strip() for x in (text or "").splitlines() if re.fullmatch(r"\d{4}-\d{2}-\d{2}", x.strip())]
        return pick(days)[:7] if days else None
    return month(first, min), month(latest, max)


def repo_summary(repo: str) -> dict:
    try:
        names = os.listdir(repo)
    except OSError:
        names = []
    manifests = sorted(n for n in names if n in MANIFESTS)
    doc = {"name": os.path.basename(repo), "path": _tilde(repo), "readme": _readme(repo, names),
           "manifests": manifests, "stack": sorted({MANIFESTS[n] for n in manifests}),
           "first_commit": None, "last_commit": None, "remote": None}
    cfg = _git_config_path(repo)
    if cfg is not None:                         # the repository's own git data is in an on folder too
        doc["remote"] = _remote(cfg)
        doc["first_commit"], doc["last_commit"] = _months(repo)
    return doc


def scan_path() -> str:
    return os.path.join(config.paddock_dir(), SCAN_FILE)


def last_scan_repos() -> list[str]:
    raw = config.read_json(scan_path())
    repos = raw.get("repos") if isinstance(raw, dict) else None
    return [r for r in repos if isinstance(r, str) and os.path.isabs(r)] if isinstance(repos, list) else []


SCAN_AGENT_LINE = (
    "Agent: this stayed on this Mac. Show the member the projects in a few lines, then ask 2-3 short questions: their "
    "public GitHub or blog links (only the ones they say are public), one line on their main work or something they "
    "built, and what they are looking for or aiming at now. Write the profile with them (references/bootstrap.md), "
    "leave out client or company names they do not want shared and every local path, then `paddock bootstrap queue`.")


def cmd_scan(args) -> int:
    if not config.consent_ok():                 # nothing is opened before the first sign-in on this Mac
        _p(NOT_SIGNED_IN)
        return 1
    repos, skipped = find_repos(args.root)
    docs = [repo_summary(r) for r in repos]
    config.write_json_atomic(scan_path(), {"schema": 1, "scanned_at": time.time(), "repos": repos})
    if args.format == "json":
        _p(json.dumps({"schema": 1, "repos": docs, "skipped_off_folders": skipped, "network": "none"},
                      ensure_ascii=False, indent=2))
        return 0
    if not docs:
        _p("No git projects found in the usual folders (~/Code, ~/Projects, ...). Name one with "
           "`paddock bootstrap scan --root <folder>`, or set up the profile from the member's answers alone.")
    else:
        _p(f"Recent projects on this Mac ({len(docs)}; read here only, nothing was sent):")
    for d in docs:
        when = " to ".join(x for x in (d["first_commit"], d["last_commit"]) if x)
        remote = d["remote"] or {}
        link = remote.get("public_url") or ("remote left out (private or company)" if remote.get("left_out") ==
                                            "private_or_company_remote" else "no public remote")
        _p(f"\n## {d['name']}  ({d['path']})")
        _p(f"Stack: {', '.join(d['stack']) or '-'}  Manifests: {', '.join(d['manifests']) or '-'}"
           + (f"  Commits: {when}" if when else ""))
        _p(f"Remote: {link}")
        if d["readme"]:
            _p(f"{d['readme']['file']} (start):")
            for line in d["readme"]["excerpt"].splitlines():
                _p("  > " + line)
    if skipped:
        _p(f"\nSkipped {skipped} switched-off folder(s); nothing inside them was opened.")
    _p("\n" + SCAN_AGENT_LINE)
    return 0


# ============================================================================================= queue

def _text(v, limit: int) -> str | None:  # noqa: ANN001
    return v.strip() if isinstance(v, str) and v.strip() and len(v.strip()) <= limit else None


def _check_valid(v) -> tuple[dict | None, str | None]:  # noqa: ANN001
    if v is None:
        return None, None
    if not isinstance(v, dict) or v.get("precision", "month") not in PRECISIONS:
        return None, "valid: {from, to, precision (year|month|day|unknown)}"
    out = {"precision": v.get("precision", "month")}
    for k in ("from", "to"):
        if v.get(k) is not None:
            if not isinstance(v[k], str) or not _PARTIAL_DATE.fullmatch(v[k]):
                return None, f"valid.{k} is YYYY, YYYY-MM or YYYY-MM-DD"
            out[k] = v[k]
    return out, None


def _check_proposal(i: int, p) -> tuple[dict | None, str | None]:  # noqa: ANN001
    where = f"proposals[{i}]"
    if not isinstance(p, dict):
        return None, f"{where} is not an object"
    pred = p.get("predicate")
    if pred not in PREDICATES:
        return None, f"{where}.predicate must be one of {', '.join(sorted(PREDICATES))}"
    obj = p.get("object")
    if isinstance(obj, dict) and isinstance(obj.get("node_id"), str) and _UUID.fullmatch(obj["node_id"]):
        out_obj: dict = {"node_id": obj["node_id"]}
    elif isinstance(obj, dict) and isinstance(obj.get("new"), dict):
        new = obj["new"]
        if new.get("type") not in PREDICATES[pred]:
            return None, f"{where}: {pred} takes a {' or '.join(PREDICATES[pred])}"
        label = _text(new.get("label"), LABEL_MAX)
        if label is None:
            return None, f"{where}.object.new.label is 1-{LABEL_MAX} characters"
        n: dict = {"type": new["type"], "label": label}
        if new.get("description") is not None:
            desc = _text(new.get("description"), DESCRIPTION_MAX)
            if desc is None:
                return None, f"{where}.object.new.description is up to {DESCRIPTION_MAX} characters"
            n["description"] = desc
        if isinstance(new.get("lang"), str) and re.fullmatch(r"[A-Za-z]{2,8}(-[A-Za-z0-9]{1,8})*", new["lang"]):
            n["lang"] = new["lang"]
        out_obj = {"new": n}
    else:
        return None, f"{where}.object is {{\"new\": {{type, label, description?}}}}"
    q: dict = {"proposal_id": p["proposal_id"] if isinstance(p.get("proposal_id"), str)
               and _TOKEN.fullmatch(p["proposal_id"]) else f"p{i + 1}", "predicate": pred, "object": out_obj}
    valid, why = _check_valid(p.get("valid"))
    if why:
        return None, f"{where}.{why}"
    if valid:
        q["valid"] = valid
    if p.get("status") is not None:
        if not isinstance(p["status"], str) or not _TOKEN.fullmatch(p["status"]):
            return None, f"{where}.status is one word (for example active, open)"
        q["status"] = p["status"]
    ev = p.get("evidence_ids")
    if ev is not None:
        if not isinstance(ev, list) or not all(isinstance(x, str) and _TOKEN.fullmatch(x) for x in ev):
            return None, f"{where}.evidence_ids is a list of evidence ids"
        q["evidence_ids"] = list(ev)
    return q, None


def _check_evidence(i: int, e) -> tuple[dict | None, str | None]:  # noqa: ANN001
    from ..collector.batch import public_url
    where = f"evidence[{i}]"
    if not isinstance(e, dict):
        return None, f"{where} is not an object"
    summary = _text(e.get("summary"), DESCRIPTION_MAX)
    if summary is None:
        return None, f"{where}.summary is 1-{DESCRIPTION_MAX} characters"
    out: dict = {"evidence_id": e["evidence_id"] if isinstance(e.get("evidence_id"), str)
                 and _TOKEN.fullmatch(e["evidence_id"]) else f"e{i + 1}", "summary": summary}
    src = e.get("source")
    if src is not None:
        ref = src.get("ref") if isinstance(src, dict) else None
        if not isinstance(src, dict) or src.get("kind") not in ("github", "url") or not isinstance(ref, str) \
                or not ref.strip().startswith("https://") or public_url(ref) is None:
            return None, (f"{where}.source is a public link only: {{\"kind\": \"github\" | \"url\", \"ref\": "
                          "an https link}} (no local file, session, private address or login in the URL)")
        out["source"] = {"kind": src["kind"], "ref": ref.strip()}
    return out, None


def build_body(raw) -> tuple[dict | None, str | None]:  # noqa: ANN001
    """The contribute_context v1 body of a profile draft (`kind: bootstrap`), or (None, why)."""
    if not isinstance(raw, dict):
        return None, "the input is a JSON object: {proposals, evidence?, post?}"
    props = raw.get("proposals")
    if not isinstance(props, list) or not 1 <= len(props) <= PROPOSALS_MAX:
        return None, f"proposals is a list of 1-{PROPOSALS_MAX} facts"
    proposals = []
    for i, p in enumerate(props):
        q, why = _check_proposal(i, p)
        if q is None:
            return None, why
        proposals.append(q)
    evs = raw.get("evidence") or []
    if not isinstance(evs, list) or len(evs) > EVIDENCE_MAX:
        return None, f"evidence is a list of up to {EVIDENCE_MAX} public links"
    evidence = []
    for i, e in enumerate(evs):
        f, why = _check_evidence(i, e)
        if f is None:
            return None, why
        evidence.append(f)
    ids = {e["evidence_id"] for e in evidence}
    if any(x not in ids for p in proposals for x in p.get("evidence_ids", [])):
        return None, "a proposal names an evidence id that is not in evidence"
    post = None
    if raw.get("post") is not None:
        body = raw["post"].get("body") if isinstance(raw["post"], dict) else None
        body = _text(body, POST_MAX)
        if body is None:
            return None, f"post is {{\"body\": \"...\"}}, 1-{POST_MAX} characters"
        post = {"body": body, "publication": False}
    return {"schema_version": 1, "kind": "bootstrap",
            "scope": {"project_key": None, "sharing_category": SHARING_CATEGORY},
            "proposals": proposals, "evidence": evidence, "post": post}, None


def summary_of(body: dict) -> str:
    groups = {"Historical": HISTORICAL, "Living": LIVING, "Future": FUTURE}
    parts = []
    for name, preds in groups.items():
        n = sum(1 for p in body["proposals"] if p["predicate"] in preds)
        if n:
            parts.append(f"{name} {n}")
    return "Your profile (setup): " + ", ".join(parts) + (" + a short story" if body.get("post") else "")


FACT_WORDS = {"WORKED_AT": "worked at", "FOUNDED": "founded", "BUILT": "built", "CONTRIBUTED_TO": "contributed to",
              "AUTHORED": "wrote", "EXPERIENCED_IN": "experienced in", "USED": "used", "SOLVED": "solved",
              "BUILDING": "building", "EXPLORING": "exploring", "CAN_HELP_WITH": "can help with",
              "LOOKING_FOR": "looking for", "ASPIRES_TO": "aims at"}


def fact_lines(body: dict) -> list[str]:
    """The profile's facts as the member reads them ("Historical: worked at Acme (2021-03 to 2024-01)"), from what is
    sent; the free text itself is printed by the caller field by field."""
    from ..inbox.store import clean
    out = []
    for name, preds in (("Historical", HISTORICAL), ("Living", LIVING), ("Future", FUTURE)):
        for p in body.get("proposals") or []:
            if not isinstance(p, dict) or p.get("predicate") not in preds:
                continue
            new = (p.get("object") or {}).get("new") or {}
            what = clean(new.get("label"), LABEL_MAX) or "(an existing node)"
            valid = p.get("valid") or {}
            when = " to ".join(x for x in (valid.get("from"), valid.get("to")) if isinstance(x, str))
            out.append(f"{name}: {FACT_WORDS.get(p['predicate'], p['predicate'])} {what}"
                       + (f" ({when})" if when else "") + (f" [{p['status']}]" if p.get("status") else ""))
    return out


def is_bootstrap(draft: dict) -> bool:
    return isinstance(draft.get("contribute_context"), dict) and draft["contribute_context"].get("kind") == "bootstrap"


def _shared_profile(origin: str) -> dict | None:
    """The newest bootstrap draft shared from this Mac to `origin` (its result has the contribution and revision)."""
    from ..outbox import store
    sent = [d for d in store.all_drafts() if is_bootstrap(d) and d.get("state") == "sent"
            and (d.get("approval") or {}).get("api_origin") == origin
            and isinstance((d.get("result") or {}).get("contribution_id"), str)]
    return sent[-1] if sent else None


def _sources() -> list[str]:
    """The folders the profile rests on, checked against the folder policy when it is queued, approved and sent: every
    repository of the last scan (a folder switched off since then stays listed, so the profile stops; never replaced by
    another folder), else the home folder (a profile from the member's answers alone)."""
    return [os.path.realpath(r) for r in last_scan_repos()] or [config.home()]


def cmd_queue(args) -> int:
    from ..api import Api, ApiError
    from ..outbox import commands as outbox_cmd
    from ..outbox import store
    if not config.consent_ok():
        _p(NOT_SIGNED_IN.replace("nothing was read", "nothing was queued"))
        return 1
    sources = _sources()
    if not policy.allowed(sources):
        _p("A project this profile was drafted from is switched off now (`paddock folders list`), so nothing was "
           "queued. Run `paddock bootstrap scan` again and write the profile from what it shows.")
        return 2
    if args.input != "-":
        path = os.path.realpath(os.path.expanduser(args.input))
        if policy.decide(path) != "on":         # decided before the file is opened
            _p("The input file is in a switched-off folder (`paddock folders list`), so it was not opened and nothing "
               "was queued.")
            return 2
        sources = sources + [os.path.dirname(path)]
    try:
        text = sys.stdin.read() if args.input == "-" else open(path, encoding="utf-8").read()
        raw = json.loads(text)
    except (OSError, ValueError, UnicodeDecodeError):
        _p("The input is not JSON. Nothing was queued.")
        return 2
    body, why = build_body(raw)
    if body is None:
        _p(f"The profile does not have the expected shape: {why}. Nothing was queued. (references/bootstrap.md)")
        return 2
    hits = secrets.scan_payload(body)
    if hits:
        _p("Something looks like a secret value (" + ", ".join(hits) + "), so nothing was queued. Leave it out and "
           "try again.")
        return 2
    try:
        origin = Api().origin
    except ApiError as e:
        _p(f"The server address cannot be used ({e.kind}). Nothing was queued.")
        return 1
    shared = _shared_profile(origin)
    if args.update:
        if shared is None:
            _p("No profile was shared from this Mac yet, so there is nothing to update. Run it without --update. "
               "Nothing was queued.")
            return 2
        body["contribution_id"] = shared["result"]["contribution_id"]
        if isinstance(shared["result"].get("revision_id"), str):
            body["expected_content_revision"] = shared["result"]["revision_id"]
    elif shared is not None:
        _p("A profile was already shared from this Mac. To change it, run this again with --update (a new version of "
           "the same profile). Nothing was queued.")
        return 2
    body["idempotency_key"] = str(uuid.uuid5(NAMESPACE, "bootstrap|" + store.canonical(body)))
    with store.lock(wait_seconds=30) as held:
        if not held:
            _p("Another paddock command is running; try again when it is done. Nothing was queued.")
            return 1
        for d in store.all_drafts():                # an earlier profile draft that was not shared yet is replaced
            if is_bootstrap(d) and d.get("state") in ("pending", "quarantined") \
                    and d["contribute_context"].get("idempotency_key") != body["idempotency_key"]:
                d.update(state="dropped", reason="replaced", approval=None)
                store.save(d)
        draft = store.new_draft(body, origin="bootstrap", source_agent=args.agent, summary=summary_of(body),
                                project_key=None, source_cwds=sources)
        stored, created = store.put_new(draft)
    chosen, flag = None, None
    if args.channels is not None:
        from ..outbox import audience as audience_mod
        slugs = audience_mod.parse_slugs(args.channels)
        if slugs is None:
            _p("--channels takes comma-separated slugs of your channels (for example --channels alpha,beta).")
            return 2
        mine, why = audience_mod.fetch(Api())
        if mine is not None:
            chosen, why = mine.resolve(slugs)
        if chosen is None:
            _p(f"Queued, but the channels could not be checked: {outbox_cmd.GROUPS_WHY.get(why, why)}")
        else:
            flag = ",".join(chosen[1]) or "none"
    v = outbox_cmd._draft_view(stored, None, chosen)
    _p(("Profile draft queued: " if created else "Already queued: ") + stored["draft_id"]
       + (" (a new version of your shared profile)" if args.update else ""))
    _p(v["summary"])
    for line in fact_lines(stored["contribute_context"]):
        _p("  " + line)
    _p("Full text to share (show all of it to the member):")
    for item in v["text_to_send"]:
        _p(f"  - {item['field']}: {item['text']}")
    _p(approve_line(stored, v["ref"] if chosen is not None else None, flag))
    return 0


def approve_line(draft: dict, ref: str | None, flag: str | None) -> str:
    if ref is None or flag is None:
        return ("A profile is never shared without the member's words. Show it in full, ask which channels get it, "
                f"then run `paddock outbox show {draft['draft_id']} --channels <slugs>` for its reference and, after "
                "their yes, `paddock outbox approve <id>@<hash8> --channels <slugs> --said \"<the member's words, "
                "verbatim>\"`.")
    return (f"When the member says yes to this text for these channels: `paddock outbox approve {ref} --channels {flag} "
            "--said \"<the member's words, verbatim>\"`. Nothing is shared without their words.")
