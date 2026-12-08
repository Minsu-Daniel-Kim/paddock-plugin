"""One collector run: consent -> lock -> markers -> inbox count -> discover -> settle -> folder policy -> parse ->
chunk -> extract -> batch -> outbox -> send approved drafts.
The inbox count is `GET /v1/inbox/summary` (no side effect on the server) saved to
~/.paddock/inbox_summary.json with the previews, at most every 5 minutes, as one more source for the local copy
the hooks fall back to (they ask the same route themselves). The run never fetches the items themselves.

Nothing at all happens before the member accepted this build's notice, or when auto_collect is off. Only one run
works at a time (fcntl lock on collector.lock; a second run exits at once). The lock is released by the kernel if the
process dies, so a crash never leaves a stale lock. The folder policy is checked before a session's turns are read,
before extraction, before the batch step, and again right before sending (outbox/send.py).
"""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
import time
from collections import Counter, defaultdict

from .. import config as member_config
from ..local import policy
from ..local import secrets as redact
from . import batch, config, digest, extract, prompts, switches
from .adapters import ADAPTERS, NATIVE_RUNNER
from .adapters.base import Parsed
from .ledger import Ledger, LedgerFormatError

TERMINAL = ("processed", "baseline", "policy_off", "policy_unknown", "multi_project", "job_covered", "empty", "self")
# Fixed salt of the collector's draft idempotency keys and batch ids. Kept exactly as earlier builds used it, so a
# draft made again from the same notes gets the same key.
KEY_SALT = "native"


class Locked(Exception):
    pass


class NoConsent(Exception):
    """The notice consent is gone (never given, or the account was deleted while this process waited)."""


class RunLock:
    """The collector's one-run lock. The consent is checked before `~/.paddock` is created and again once the lock is
    held, so a run that waited (or started just before `paddock account delete`) never recreates the data folder:
    with no consent it takes back what it created and raises `NoConsent`."""

    def __init__(self, path: str):
        self.path = path
        self.fd = None

    def __enter__(self):
        if not member_config.consent_ok():
            raise NoConsent()
        existed = os.path.isdir(member_config.paddock_dir())
        config.ensure_data_home()
        self.fd = os.open(self.path, os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            os.close(self.fd)
            raise Locked() from None
        if not member_config.consent_ok():
            fcntl.flock(self.fd, fcntl.LOCK_UN)
            os.close(self.fd)
            if not existed:
                _take_back(self.path)
            raise NoConsent()
        os.ftruncate(self.fd, 0)
        os.write(self.fd, str(os.getpid()).encode())
        return self

    def __exit__(self, *exc):
        try:
            fcntl.flock(self.fd, fcntl.LOCK_UN)
        finally:
            os.close(self.fd)


def _take_back(lock: str) -> None:
    """Undo what `ensure_data_home` and the lock file made, each folder only while it is otherwise empty."""
    d = config.data_home()
    for path, undo in ((lock, os.unlink), (os.path.join(d, "marks"), os.rmdir), (d, os.rmdir),
                       (member_config.paddock_dir(), os.rmdir)):
        try:
            undo(path)
        except OSError:
            pass


def is_locked() -> bool:
    try:
        with RunLock(config.lock_path()):
            return False
    except Locked:
        return True
    except NoConsent:
        return False


# --------------------------------------------------------------------------- markers

def ingest_markers(led: Ledger, consume: bool = True) -> int:
    d = config.marks_dir()
    n = 0
    try:
        names = sorted(os.listdir(d))
    except OSError:
        return 0
    for name in names:
        if not name.endswith(".json"):
            continue
        path = os.path.join(d, name)
        try:
            with open(path, encoding="utf-8") as f:
                m = json.load(f)
        except (OSError, ValueError):
            if consume:
                _unlink(path)
            continue
        if not isinstance(m, dict):
            continue
        cwds = [c for c in (m.get("cwds") or [m.get("cwd")]) if isinstance(c, str) and c]
        with led.tx() as db:
            db.execute("INSERT OR IGNORE INTO markers (fname, agent, event, ts, sid, kind, cwd, cwds, config_dir, "
                       "transcript_path) VALUES (?,?,?,?,?,?,?,?,?,?)",
                       (name, m.get("agent"), m.get("event"), m.get("ts"), m.get("session_id"), m.get("kind"),
                        cwds[0] if cwds else None, json.dumps(cwds), m.get("config_dir"), m.get("transcript_path")))
        if consume:
            _unlink(path)
        n += 1
    return n


def _unlink(p: str) -> None:
    try:
        os.unlink(p)
    except OSError:
        pass


def marker_index(led: Ledger) -> dict:
    """(agent, key) -> {end, compact, cwd, cwds}; key is the session id and the transcript realpath."""
    idx: dict = defaultdict(dict)
    for r in led.q("SELECT * FROM markers ORDER BY ts"):
        keys = [r["sid"]] if r["sid"] else []
        if r["transcript_path"]:
            keys.append(os.path.realpath(os.path.expanduser(r["transcript_path"])))
        for k in keys:
            e = idx[(r["agent"], k)]
            if r["kind"] == "end":
                e["end"] = max(e.get("end", 0), r["ts"] or 0)
            if r["kind"] == "compact":
                e["compact"] = max(e.get("compact", 0), r["ts"] or 0)
            if r["cwd"]:
                e["cwd"] = r["cwd"]
            for c in json.loads(r["cwds"] or "[]"):
                e.setdefault("cwds", set()).add(c)
    return idx


def beacons(led: Ledger, agent: str) -> list[str]:
    return [r["config_dir"] for r in led.q("SELECT DISTINCT config_dir FROM markers WHERE agent=? AND "
                                           "config_dir IS NOT NULL", (agent,))]


# --------------------------------------------------------------------------- contract check

def contract_check(led: Ledger, agent: str, files, now: float, baseline: float = 0.0, force: bool = False) -> bool:
    """Once a day: the adapter must still read turns with timestamps from this machine's recent files.
    If it cannot, only this adapter stops and doctor shows why. Only files the collector may read anyway
    are used: changed after the baseline, and in a project whose sharing is on (policy checked first)."""
    day = config.local_day(now)
    row = led.one("SELECT * FROM health WHERE agent=?", (agent,))
    if row and row["day"] == day and not force:
        return bool(row["ok"])
    ad = ADAPTERS[agent]
    cands = sorted((f for f in files if _size(f.path) > 0 and _mtime(f.path) >= baseline),
                   key=lambda f: _mtime(f.path), reverse=True)
    recent = []
    for f in cands:
        if len(recent) == 3:
            break
        try:
            # Our own extraction runs are not member sessions (observed: a refused Gemini extraction left a
            # session file with no turns, which stopped the adapter for the day).
            if policy.decide(ad.peek(f.path).get("cwd")) == "on" and not _has_sentinel(f.path):
                recent.append(f)
        except Exception:  # noqa: BLE001
            continue
    if not recent:
        ok, detail = True, "no recent session files to check"
    else:
        good, details = 0, []
        for f in recent:
            try:
                p = ad.parse(f.path, 0)
            except Exception as e:  # noqa: BLE001
                details.append(f"parse error {type(e).__name__}")
                continue
            if p.records and p.bad_lines <= p.records and any(t.prompt and t.ts for t in p.turns):
                good += 1
            details.append(f"records={p.records} unknown={p.unknown_records} bad={p.bad_lines} turns={len(p.turns)}")
        ok = good > 0
        detail = f"{good}/{len(recent)} recent files readable; " + "; ".join(details)
    led.db.execute("INSERT OR REPLACE INTO health (agent, day, ok, detail) VALUES (?,?,?,?)",
                   (agent, day, int(ok), detail))
    if not ok:
        config.log(f"WARNING adapter {agent} contract check failed: {detail}")
    return ok


def _has_sentinel(path: str) -> bool:
    """The extractor sentinel appears in the first 256 KiB of the raw file (only the daily health check uses
    this; a member session that merely quotes the sentinel is just not picked as a health sample)."""
    try:
        with open(path, "rb") as f:
            head = f.read(256 * 1024)
    except OSError:
        return False
    return any(m.encode() in head for m in (config.EXTRACTOR_SENTINEL, *config.OLD_SENTINELS))


def _size(p: str) -> int:
    try:
        return os.path.getsize(p)
    except OSError:
        return 0


def _mtime(p: str) -> float:
    try:
        return os.path.getmtime(p)
    except OSError:
        return 0.0


def end_cursor(agent: str, path: str) -> int:
    if agent == "gemini_cli" and path.endswith(".json"):
        try:
            return len(json.load(open(path, encoding="utf-8")).get("messages") or [])
        except (OSError, ValueError, AttributeError):
            return 0
    if path.endswith(".zst"):
        return 1 << 62          # compressed archives are never appended to
    return _size(path)


# --------------------------------------------------------------------------- main run

def run(now: float | None = None, dry: bool = False, force_batch: bool = False, api=None,
        baseline: float | None = None) -> dict:
    """One collector run. dry=True: in-memory ledger, no markers consumed, no model calls, nothing written.
    `baseline` is used only when the ledger has none yet (default: now, so sessions untouched before the first run
    are history and never read)."""
    if not member_config.consent_ok():
        return {"skipped": "no_consent"}            # no scan, no extraction, no batch
    if not member_config.load()["auto_collect"]:
        return {"skipped": "auto_collect is off"}
    if dry:
        return _run(Ledger(":memory:"), now, True, force_batch, api, baseline)
    try:
        with RunLock(config.lock_path()):
            led = Ledger()
            try:
                return _run(led, now, False, force_batch, api, baseline)
            finally:
                led.close()
    except Locked:
        return {"skipped": "another collector run holds the lock"}
    except NoConsent:
        return {"skipped": "no_consent"}
    except LedgerFormatError as e:
        return {"stopped": str(e)}                  # no scan, no extraction, the file left as it is


def _run(led: Ledger, now: float | None, dry: bool, force_batch: bool, api=None,
         first_baseline: float | None = None) -> dict:
    t0 = time.time()
    now = now if now is not None else t0
    stats: dict = {"dry": dry, "sessions": Counter(), "chunks": 0, "jobs": 0, "notes": 0,
                   "extract_failures": Counter(), "drafts": 0, "markers": 0}
    if not dry:
        stats["markers"] = ingest_markers(led)
        stats["inbox"] = _refresh_inbox(api, now)
    baseline = led.get_meta("baseline")
    if baseline is None:
        baseline = first_baseline if first_baseline is not None else now
        led.set_meta("baseline", baseline)
    midx = marker_index(led)

    jobs: dict[str, list] = defaultdict(list)
    for agent, ad in ADAPTERS.items():
        files = ad.discover(beacons(led, agent))
        if not contract_check(led, agent, files, now, baseline):
            stats["sessions"][f"{agent}:adapter_stopped"] += len(files)
            continue
        for sf in files:
            try:
                _one_session(led, ad, sf, now, baseline, midx, stats, jobs)
            except Exception as e:  # noqa: BLE001  one bad file never stops the run
                stats["sessions"][f"{agent}:error"] += 1
                config.log(f"session error agent={agent} kind={type(e).__name__}")
                led.db.execute("UPDATE sessions SET status='error', reason=? WHERE agent=? AND sid=?",
                               (type(e).__name__, agent, sf.session_id))
    for jk, items in jobs.items():
        _materialize_job(led, jk, items, now, stats)

    if not dry:
        _extract_pending(led, now, t0, stats)
        _batches(led, now, stats, force_batch)
        stats["outbox"] = handoff(led, now, api)
        stats["send"] = _send(api, now)
    return _jsonable(stats)


def current_session() -> tuple[str, str] | None:
    """(agent, session id) of the agent session this command runs in, from the agent's environment
    (`inbox.commands.SESSION_ENVS`), or None."""
    from ..inbox.commands import SESSION_ENVS
    for env, agent in SESSION_ENVS:
        value = (os.environ.get(env) or "").strip()
        if value and agent in ADAPTERS:
            return agent, value
    return None


def find_session(led: Ledger | None, session_id: str, agent: str | None = None):
    """The session file of that session id (directory listings only; no session file is opened), or None."""
    for name, ad in ADAPTERS.items():
        if agent is not None and name != agent:
            continue
        for sf in ad.discover(beacons(led, name) if led is not None else []):
            if sf.session_id == session_id:
                return sf
    return None


def first_draft(session_id: str, agent: str | None = None, now: float | None = None, api=None,
                wait_s: float = 120.0) -> dict:
    """Right after the member accepted the notice (the first yes of `paddock setup`): one draft from one
    session, the one the member is in (or one they named), without waiting for it to settle. Before the consent
    nothing is opened, exactly as in `run`. The folder policy, the secret scans and the approval rules are the
    collector's own; the draft waits in the outbox for the member. Other sessions stay history (the baseline)."""
    if not member_config.consent_ok():
        return {"skipped": "no_consent"}
    if not member_config.load()["auto_collect"]:
        return {"skipped": "auto_collect is off"}
    deadline = time.time() + wait_s
    while True:
        try:
            with RunLock(config.lock_path()):
                led = Ledger()
                try:
                    return _first_draft(led, session_id, agent, now, api)
                finally:
                    led.close()
        except Locked:
            if time.time() >= deadline:
                return {"skipped": "another collector run holds the lock"}
            time.sleep(2)
        except NoConsent:
            return {"skipped": "no_consent"}
        except LedgerFormatError as e:
            return {"stopped": str(e)}


def _first_draft(led: Ledger, session_id: str, agent: str | None, now: float | None, api=None) -> dict:
    t0 = time.time()
    now = now if now is not None else t0
    stats: dict = {"dry": False, "sessions": Counter(), "chunks": 0, "jobs": 0, "notes": 0,
                   "extract_failures": Counter(), "drafts": 0, "markers": 0, "first_draft": True}
    baseline = led.get_meta("baseline")
    if baseline is None:
        baseline = now
        led.set_meta("baseline", baseline)
    sf = find_session(led, session_id, agent)
    if sf is None:
        return {"skipped": "session_not_found"}
    jobs: dict[str, list] = defaultdict(list)
    _one_session(led, ADAPTERS[sf.agent], sf, now, baseline, marker_index(led), stats, jobs, first=True)
    for jk, items in jobs.items():
        _materialize_job(led, jk, items, now, stats)
    _extract_pending(led, now, t0, stats)
    _batches(led, now, stats, True)
    stats["outbox"] = handoff(led, now, api)
    return _jsonable(stats)


def _jsonable(stats: dict) -> dict:
    return {k: (dict(v) if isinstance(v, Counter) else v) for k, v in stats.items()}


_SENTINEL_LINE = re.compile(r"(?:^|\n)\s*(?:<[A-Z_]+>\s*)?" + re.escape(config.EXTRACTOR_SENTINEL) + r"(?![\w-])")
_OLD_SENTINEL_LINES = [re.compile(r"(?:^|\n)\s*(?:<[A-Z_]+>\s*)?" + re.escape(m) + r"(?![\w-])")
                       for m in config.OLD_SENTINELS]


def _is_ours(prompt: str | None) -> bool:
    """Extraction prompts start with the sentinel on its own line. Agents may put something before it
    (observed: agy wraps the prompt in a tag; Gemini CLI stores a <session_context> part first), so the
    sentinel line is looked for anywhere in the prompt, not only at the start."""
    return bool(prompt) and any(rx.search(prompt) for rx in (_SENTINEL_LINE, *_OLD_SENTINEL_LINES))


def _one_session(led, ad, sf, now, baseline, midx, stats, jobs, first: bool = False) -> None:
    """`first`: the session the member was in when they accepted the notice (`first_draft`): read from its start even
    though it began before the baseline, and drafted now instead of when it settles."""
    agent = sf.agent
    try:
        st = os.stat(sf.path)
    except OSError:
        return
    row = led.one("SELECT * FROM sessions WHERE agent=? AND sid=?", (agent, sf.session_id))
    if first and row is not None and row["status"] == "baseline" and not row["chunks"]:
        led.db.execute("DELETE FROM sessions WHERE agent=? AND sid=?", (agent, sf.session_id))
        row = None
    mk = dict(midx.get((agent, sf.session_id), {}))
    mk.update(midx.get((agent, os.path.realpath(sf.path)), {}))
    if row is None:
        status, cursor = "new", 0
        if st.st_mtime < baseline and not first:
            status, cursor = "baseline", end_cursor(agent, sf.path)
        led.db.execute("INSERT INTO sessions (agent, sid, path, root, first_seen, mtime, size, cursor, status)"
                       " VALUES (?,?,?,?,?,?,?,?,?)", (agent, sf.session_id, sf.path, sf.root, now, st.st_mtime,
                                                       st.st_size, cursor, status))
        row = led.one("SELECT * FROM sessions WHERE agent=? AND sid=?", (agent, sf.session_id))
        if status == "baseline":
            stats["sessions"][f"{agent}:baseline"] += 1
            return
    unchanged = row["mtime"] == st.st_mtime and row["size"] == st.st_size
    led.db.execute("UPDATE sessions SET path=?, mtime=?, size=? WHERE agent=? AND sid=?",
                   (sf.path, st.st_mtime, st.st_size, agent, sf.session_id))
    if row["status"] == "self" or (unchanged and row["status"] in TERMINAL):
        stats["sessions"][f"{agent}:{row['status']}"] += 1
        return
    if sf.path.endswith(".zst") and row["status"] == "baseline":
        return

    # Folder policy BEFORE any turn is read. peek() reads metadata fields
    # only. The working folder comes from the session file, else from a hook marker; unknown = off (fail closed).
    meta = ad.peek(sf.path)
    cwd = meta.get("cwd") or mk.get("cwd")
    known = sorted({c for c in [meta.get("cwd"), *(mk.get("cwds") or ()), mk.get("cwd")] if c})
    decision = policy.decide_all(known)
    if decision != "on":
        _skip(led, agent, sf, "policy_off" if decision == "off" else "policy_unknown", cwd, stats)
        return

    quiet = now - st.st_mtime >= config.QUIET_SECONDS
    ended = mk.get("end", 0) >= st.st_mtime - 2
    parsed: Parsed = ad.parse(sf.path, row["cursor"] or 0)
    parsed.cwd = parsed.cwd or cwd
    folders = set(known) | parsed.cwds
    decision = policy.decide_all(folders)
    if decision != "on":                # the session moved into an off folder after its first record
        _skip(led, agent, sf, "policy_off" if decision == "off" else "policy_unknown", cwd, stats)
        return
    if len({policy.project_key(c) for c in folders}) > 1:
        _skip(led, agent, sf, "multi_project", cwd, stats)    # one draft = one project
        return
    if parsed.cursor_end <= (row["cursor"] or 0):
        stats["sessions"][f"{agent}:{row['status'] if row['status'] in TERMINAL else 'open'}"] += 1
        return
    if any(_is_ours(t.prompt) for t in parsed.turns) or (row["cursor"] == 0 and _is_ours(parsed.first_prompt)):
        led.db.execute("UPDATE sessions SET status='self', cursor=? WHERE agent=? AND sid=?",
                       (parsed.cursor_end, agent, sf.session_id))
        stats["sessions"][f"{agent}:self"] += 1
        return
    chunk_start = row["chunk_start"] or parsed.first_ts or now
    checkpoint = (first or parsed.human_prompts >= config.CHECKPOINT_PROMPTS
                  or now - chunk_start >= config.CHECKPOINT_SECONDS
                  or mk.get("compact", 0) > (row["last_processed"] or 0))
    if not (quiet or ended or checkpoint):
        led.db.execute("UPDATE sessions SET status='open', chunk_start=?, cwd=? WHERE agent=? AND sid=?",
                       (chunk_start, parsed.cwd, agent, sf.session_id))
        stats["sessions"][f"{agent}:open"] += 1
        return
    settled_at = st.st_mtime if quiet else (mk.get("end") or now)
    if not any(t.prompt or t.reply for t in parsed.turns):
        led.db.execute("UPDATE sessions SET status='empty', cursor=?, chunk_start=NULL WHERE agent=? AND sid=?",
                       (parsed.cursor_end, agent, sf.session_id))
        stats["sessions"][f"{agent}:empty"] += 1
        return
    kind = digest.session_kind(agent, meta.get("entrypoint") or parsed.entrypoint, meta.get("source") or parsed.source)
    if kind == "automated":
        fp = parsed.first_prompt if (row["cursor"] or 0) == 0 else ad.first_prompt(sf.path)
        jk = digest.job_key(agent, policy.repo_key(parsed.cwd), fp)
        jobs[jk].append({"sf": sf, "parsed": parsed, "settled_at": settled_at, "cursor_from": row["cursor"] or 0,
                         "cwds": sorted(folders)})
        led.db.execute("UPDATE sessions SET kind='automated', job_key=?, cwd=? WHERE agent=? AND sid=?",
                       (jk, parsed.cwd, agent, sf.session_id))
        return
    text, red = digest.build(agent, kind, parsed)
    chunk_id = hashlib.sha256(f"{agent}|{sf.session_id}|{row['cursor'] or 0}|{parsed.cursor_end}".encode()).hexdigest()[:24]
    with led.tx() as db:
        _insert_chunk(db, chunk_id, agent, sf.session_id, row["cursor"] or 0, parsed.cursor_end, now,
                      parsed.last_ts or settled_at, settled_at, kind, None, parsed.cwd, text, red,
                      len(parsed.turns), parsed.human_prompts, [sf.session_id], cwds=folders)
        db.execute("UPDATE sessions SET cursor=?, status='processed', reason=NULL, chunks=chunks+1, chunk_start=NULL,"
                   " last_processed=?, settled_at=?, kind=?, cwd=? WHERE agent=? AND sid=?",
                   (parsed.cursor_end, now, settled_at, kind, parsed.cwd, agent, sf.session_id))
    stats["chunks"] += 1
    stats["sessions"][f"{agent}:processed"] += 1


def _skip(led, agent, sf, status, cwd, stats) -> None:
    led.db.execute("UPDATE sessions SET status=?, cursor=?, cwd=? WHERE agent=? AND sid=?",
                   (status, end_cursor(agent, sf.path), cwd, agent, sf.session_id))
    stats["sessions"][f"{agent}:{status}"] += 1


def _insert_chunk(db, chunk_id, agent, sid, cfrom, cto, now, observed, settled, kind, job_key, cwd, text, red, turns,
                  prompts_n, sessions, cwds=None) -> None:
    """`cwds`: every working folder the chunk's sessions named; extraction, batch and sending recheck all of them."""
    folders = sorted({c for c in (cwds or [cwd]) if c})
    db.execute("INSERT OR IGNORE INTO chunks (chunk_id, agent, sid, cursor_from, cursor_to, created, observed_at,"
               " settled_at, kind, job_key, cwd, cwds, digest, redactions, turns, human_prompts, sessions)"
               " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
               (chunk_id, agent, sid, cfrom, cto, now, observed, settled, kind, job_key, cwd, json.dumps(folders),
                text, json.dumps(red), turns, prompts_n, json.dumps(sessions)))
    db.execute("INSERT OR IGNORE INTO tasks (chunk_id, status) VALUES (?,'pending')", (chunk_id,))


def _materialize_job(led, jk, items, now, stats) -> None:
    """Automated sessions: one extraction per job (same agent + folder + first-prompt shape) per day, on up
    to three representative sessions (first, middle, last seen so far that day)."""
    day = config.local_day(now)
    done = led.one("SELECT * FROM jobs WHERE job_key=? AND day=?", (jk, day))
    items.sort(key=lambda it: it["parsed"].first_ts or 0)
    with led.tx() as db:
        if done is None:
            reps = [items[0]] + ([items[len(items) // 2]] if len(items) > 2 else []) + ([items[-1]] if len(items) > 1 else [])
            per = config.DIGEST_MAX_CHARS // len(reps)
            parts, red_all = [], []
            for it in reps:
                txt, red = digest.build(it["sf"].agent, "automated", it["parsed"], max_chars=per - 80)
                parts.append(txt)
                red_all += red
            text = (f"AUTOMATED JOB: {len(items)} session(s) today in this folder with the same first-prompt shape; "
                    f"showing {len(reps)}.\n\n" + "\n\n=====\n\n".join(parts))[: config.DIGEST_MAX_CHARS]
            first = reps[0]
            chunk_id = hashlib.sha256(f"job|{jk}|{day}".encode()).hexdigest()[:24]
            _insert_chunk(db, chunk_id, first["sf"].agent, first["sf"].session_id, 0, 0, now,
                          max(it["parsed"].last_ts or it["settled_at"] for it in items),
                          max(it["settled_at"] for it in items), "automated", jk, first["parsed"].cwd, text,
                          red_all, sum(len(it["parsed"].turns) for it in reps),
                          sum(it["parsed"].human_prompts for it in reps), [it["sf"].session_id for it in items],
                          cwds=[c for it in reps for c in it["cwds"]])
            db.execute("INSERT INTO jobs (job_key, day, chunk_id, sessions) VALUES (?,?,?,?)",
                       (jk, day, chunk_id, len(items)))
            stats["jobs"] += 1
            stats["chunks"] += 1
        else:
            db.execute("UPDATE jobs SET sessions=sessions+? WHERE job_key=? AND day=?", (len(items), jk, day))
        for it in items:
            db.execute("UPDATE sessions SET cursor=?, status='job_covered', chunk_start=NULL, last_processed=?,"
                       " settled_at=? WHERE agent=? AND sid=?",
                       (it["parsed"].cursor_end, now, it["settled_at"], it["sf"].agent, it["sf"].session_id))
            stats["sessions"][f"{it['sf'].agent}:job_covered"] += 1


# --------------------------------------------------------------------------- extraction

def _runner_state(led, runner: str, now: float):
    day = config.local_day(now)
    led.db.execute("INSERT OR IGNORE INTO runners (runner, day) VALUES (?,?)", (runner, day))
    r = led.one("SELECT * FROM runners WHERE runner=?", (runner,))
    if r["day"] != day:
        led.db.execute("UPDATE runners SET day=?, calls_today=0 WHERE runner=?", (day, runner))
        r = led.one("SELECT * FROM runners WHERE runner=?", (runner,))
    return r


def runner_blocked(led, runner: str, now: float) -> str | None:
    """None if the runner may be called now, else the reason."""
    r = _runner_state(led, runner, now)
    if r["backoff_until"] and r["backoff_until"] > now:
        return "backoff"
    if r["calls_today"] >= config.DAILY_CALL_CAP:
        return "daily_cap"
    return None


def record_success(led, runner: str) -> None:
    led.db.execute("UPDATE runners SET failures=0, backoff_until=0, calls_today=calls_today+1 WHERE runner=?",
                   (runner,))


def record_failure(led, runner: str, kind: str, now: float) -> None:
    r = _runner_state(led, runner, now)
    failures = (r["failures"] or 0) + 1
    wait = min(config.BACKOFF_BASE_SECONDS * (2 ** (failures - 1)), config.BACKOFF_MAX_SECONDS)
    if kind in ("missing", "unsupported"):
        wait = config.BACKOFF_MAX_SECONDS     # will not fix itself within the day
    day = config.local_day(now)
    led.db.execute("UPDATE runners SET failures=?, backoff_until=?, last_error=?, calls_today=calls_today+1 "
                   "WHERE runner=?",
                   (failures, now + wait, kind, runner))
    if r["warned_day"] != day:
        led.db.execute("UPDATE runners SET warned_day=? WHERE runner=?", (day, runner))
        config.log(f"WARNING extraction runner {runner} failed ({kind}); backing off {int(wait)}s; "
                   "further failures today are not repeated here (see doctor)")


def _model_for(runner: str, purpose: str) -> str | None:
    if runner == "claude":
        return config.MODELS["claude_batch" if purpose == "batch" else "claude_note"]
    return config.MODELS.get(runner)


def _extract_pending(led, now, t0, stats) -> None:
    """Model calls run in worker threads, at most config.RUNNER_CONCURRENCY per runner; every ledger write
    stays on this thread. Each runner gets one call first and goes parallel only after it succeeds; a runner
    that fails is skipped for the rest of the run (backoff as before)."""
    from concurrent.futures import ThreadPoolExecutor, FIRST_COMPLETED, wait
    rows = led.q("SELECT t.chunk_id, t.attempts, c.agent, c.digest, c.cwd, c.cwds FROM tasks t JOIN chunks c "
                 "ON c.chunk_id=t.chunk_id WHERE t.status='pending' ORDER BY c.created")
    queues: dict[str, list] = defaultdict(list)
    for r in rows:
        # The folder may have been switched off after this chunk was queued: check again before extraction.
        if not policy.allowed(json.loads(r["cwds"] or "[]") or [r["cwd"]]):
            with led.tx() as db:
                db.execute("UPDATE tasks SET status='policy_off' WHERE chunk_id=?", (r["chunk_id"],))
            stats["sessions"]["queued:policy_off"] += 1
            continue
        queues[NATIVE_RUNNER[r["agent"]]].append(r)
    stopped: set[str] = set()
    proven: set[str] = set()          # one call per runner first; parallel only after it has succeeded
    timeouts: Counter = Counter()      # consecutive timeouts per runner in this run
    inflight: dict = {}

    def work(runner, r):
        obj = extract.call(runner, prompts.note_prompt(r["digest"]), prompts.NOTE_SCHEMA, _model_for(runner, "note"))
        return extract.validate(obj, prompts.NOTE_SCHEMA)

    def fill(pool):
        for runner, q in queues.items():
            busy = sum(1 for (rn, _) in inflight.values() if rn == runner)
            limit = config.RUNNER_CONCURRENCY.get(runner, 1) if runner in proven else 1
            while q and runner not in stopped and busy < limit:
                if time.time() - t0 > config.RUN_MAX_SECONDS or runner_blocked(led, runner, now):
                    stopped.add(runner)
                    break
                r = q.pop(0)
                inflight[pool.submit(work, runner, r)] = (runner, r)
                busy += 1

    with ThreadPoolExecutor(max_workers=max(1, sum(config.RUNNER_CONCURRENCY.values()))) as pool:
        fill(pool)
        while inflight:
            done, _ = wait(list(inflight), return_when=FIRST_COMPLETED)
            for fut in done:
                runner, r = inflight.pop(fut)
                try:
                    note = fut.result()
                except extract.ExtractError as e:
                    stats["extract_failures"][f"{runner}:{e.kind}"] += 1
                    # One slow request is the task's problem, not the runner's: a long digest can time out once
                    # without the runner being down. Three in a row is the runner's problem.
                    timeouts[runner] = timeouts[runner] + 1 if e.kind == "timeout" else 0
                    task_level = e.kind == "bad_output" or (e.kind == "timeout" and timeouts[runner] < 3)
                    with led.tx() as db:
                        failed = task_level and (r["attempts"] or 0) + 1 >= 3
                        db.execute("UPDATE tasks SET attempts=attempts+1, last_error=?, status=? WHERE chunk_id=?",
                                   (e.kind, "failed" if failed else "pending", r["chunk_id"]))
                        if not task_level:
                            record_failure(led, runner, e.kind, now)
                            stopped.add(runner)
                    continue
                # Notes stay on the device, but they are cleaned the same way before they are stored.
                clean, _ = redact.redact(json.dumps(note, ensure_ascii=False))
                note_id = hashlib.sha256(f"{r['chunk_id']}|{KEY_SALT}".encode()).hexdigest()[:16]
                with led.tx() as db:
                    db.execute("INSERT OR IGNORE INTO notes (note_id, chunk_id, runner, model, created, json) VALUES "
                               "(?,?,?,?,?,?)", (note_id, r["chunk_id"], runner, _model_for(runner, "note"),
                                                 time.time(), clean))
                    db.execute("UPDATE tasks SET status='done', note_id=?, done_at=? WHERE chunk_id=?",
                               (note_id, time.time(), r["chunk_id"]))
                    record_success(led, runner)
                proven.add(runner)
                timeouts[runner] = 0
                stats["notes"] += 1
            fill(pool)


# --------------------------------------------------------------------------- batch

def _batches(led, now, stats, force: bool) -> None:
    last = led.get_meta("last_batch", 0)
    if not force and now - last < config.BATCH_INTERVAL_SECONDS:
        return
    rows = led.q("SELECT n.*, c.agent, c.kind AS ckind, c.observed_at, c.cwd, c.cwds FROM notes n JOIN chunks c ON "
                 "c.chunk_id=n.chunk_id WHERE n.batched_in IS NULL ORDER BY n.created")
    if not rows:
        return            # no new notes: skip, and do not move the 30-minute clock
    # One batch call per (project, runner): drafts never mix projects, and a session's notes go only to
    # the provider of the agent that made the session (as the data notice says).
    groups: dict = defaultdict(list)
    for r in rows:
        groups[(policy.project_key(r["cwd"]), NATIVE_RUNNER[r["agent"]])].append(r)
    for (pkey, runner), grp in sorted(groups.items(), key=lambda kv: (kv[0][0] or "", kv[0][1])):
        run_batch(led, grp, now, stats, runner=runner, project_key=pkey)
    led.set_meta("last_batch", now)


def run_batch(led, rows, now, stats, runner: str = "claude", project_key: str | None = None) -> None:
    notes = []
    for r in rows:
        if not policy.allowed(json.loads(r["cwds"] or "[]") or [r["cwd"]]):   # switched off after the note was made
            stats["sessions"]["note:policy_off"] += 1
            with led.tx() as db:
                db.execute("UPDATE notes SET batched_in='policy_off' WHERE note_id=?", (r["note_id"],))
            continue
        try:
            n = json.loads(r["json"])
        except ValueError:
            n = {"items": []}
        notes.append({"note_id": r["note_id"], "chunk_id": r["chunk_id"], "agent": r["agent"],
                      "session_kind": n.get("session_kind") or r["ckind"],
                      "observed_at": config.iso(r["observed_at"]) if r["observed_at"] else None,
                      "project": n.get("project"),
                      # noise rule: personal setup, environment issues and chores never reach the batch step
                      "items": prompts.shareable_only(n.get("items"))})
    if not notes:
        return
    note_ids = [n["note_id"] for n in notes]
    bid = batch.batch_id_for(KEY_SALT, note_ids)
    with_items = [n for n in notes if n["items"]]
    drafts, dropped, blocked, blocked_types = [], 0, 0, Counter()
    if with_items:
        why = runner_blocked(led, runner, now)
        if why:
            stats["extract_failures"][f"{runner}:{why}"] += 1
            return        # notes stay unbatched; retried on a later run
        already = []
        for r in led.q("SELECT * FROM outbox WHERE project_key IS ? ORDER BY created DESC LIMIT 200",
                       (project_key,)):
            env = json.loads(r["json"])
            already.append({"category": r["category"], "status": r["status"],
                            "label": env["contribute_context"]["proposals"][0]["object"]["new"]["label"],
                            "project": (env.get("card") or {}).get("project")})
        model_notes = [{k: v for k, v in n.items() if k != "chunk_id"} for n in with_items]
        try:
            obj = extract.call(runner, prompts.batch_prompt(model_notes, already), prompts.BATCH_SCHEMA,
                               _model_for(runner, "batch"))
            out = extract.validate(obj, prompts.BATCH_SCHEMA)
            record_success(led, runner)
        except extract.ExtractError as e:
            stats["extract_failures"][f"{runner}:batch_{e.kind}"] += 1
            if e.kind != "bad_output":
                record_failure(led, runner, e.kind, now)
            return
        dropped = len(out.get("dropped") or [])
        chunk_ids = {n["chunk_id"] for n in notes}
        chunks = {r["chunk_id"]: r for r in led.q(
            f"SELECT * FROM chunks WHERE chunk_id IN ({','.join('?' * len(chunk_ids))})", tuple(chunk_ids))}
        for d in out.get("drafts") or []:
            if d.get("about") not in prompts.SHAREABLE:      # the noise rule again, on the batch model's own cards
                dropped += 1
                continue
            d = repaired(runner, d, model_notes, stats)
            if d is None:
                dropped += 1                                   # dropped: weak (the structure gate, after one repair)
                continue
            payload = batch.build_payload(d, notes, chunks, KEY_SALT, now)
            if payload is None:
                dropped += 1
                continue
            hits = batch.scan_payload(payload)
            if hits:
                # one rewrite request, with the matched values masked by both scanner lists (the card is blocked if
                # anything still matches), then the card gate and the scan again
                mask = batch.redact_draft_text(d)
                try:
                    if not _clean_for_model(mask):
                        raise extract.ExtractError("bad_output")
                    obj2 = extract.call(runner, prompts.rewrite_prompt(mask, hits),
                                        prompts.DRAFT_SCHEMA, _model_for(runner, "batch"))
                    record_success(led, runner)
                    d2 = extract.validate(obj2, prompts.DRAFT_SCHEMA)
                    for k in _KEPT_BY_REWRITE:
                        d2[k] = d.get(k)
                    payload = batch.build_payload(d2, notes, chunks, KEY_SALT, now) if gate_ok(d2) else None
                    hits = batch.scan_payload(payload) if payload else ["invalid"]
                    d = d2
                except extract.ExtractError:
                    pass
                if hits:
                    blocked += 1
                    blocked_types.update(hits)
                    continue
            drafts.append((d, payload, chunks))
    state = "held" if switches.hold_new_drafts() else "ready"
    added = dupes = 0
    with led.tx() as db:
        for d, payload, chunks in drafts:
            label_norm = batch.norm_label(d["label"])
            status = payload["proposals"][0].get("status")
            pkey = payload["scope"]["project_key"]
            dup = db.execute("SELECT 1 FROM outbox WHERE category=? AND label_norm=? AND IFNULL(status,'')=?"
                             " AND project_key IS ?", (d["category"], label_norm, status or "", pkey)).fetchone()
            if dup:
                dupes += 1
                continue
            env = batch.envelope(payload, d, notes, chunks, bid, now, state)
            cur = db.execute("INSERT OR IGNORE INTO outbox (idempotency_key, draft_id, created, category, label_norm,"
                             " status, json, batch_id, state, project_key, handed_off) VALUES (?,?,?,?,?,?,?,?,?,?,0)",
                             (payload["idempotency_key"], env["draft_id"], now, d["category"], label_norm, status,
                              json.dumps(env, ensure_ascii=False, sort_keys=True), bid, state, pkey))
            added += cur.rowcount
        db.execute(f"UPDATE notes SET batched_in=? WHERE note_id IN ({','.join('?' * len(note_ids))})",
                   (bid, *note_ids))
        db.execute("INSERT OR REPLACE INTO batches (batch_id, at, notes, drafts, duplicates, blocked, blocked_types)"
                   " VALUES (?,?,?,?,?,?,?)", (bid, now, len(notes), added, dupes + dropped, blocked,
                                               json.dumps(dict(blocked_types))))
    stats["drafts"] += added
    if blocked:
        config.log(f"WARNING batch {bid}: {blocked} draft(s) blocked by the second secret scan "
                   f"(types: {','.join(sorted(blocked_types))})")


# --------------------------------------------------------------------------- outbox

# What a repair or a rewrite may not change: the card stays this card (its category, classification, graph identity
# and the notes it rests on).
_KEPT_BY_REPAIR = ("category", "about", "predicate", "object_type", "label", "note_ids", "change")
_KEPT_BY_REWRITE = ("category", "about", "predicate", "object_type", "note_ids", "change")


def _clean_for_model(value) -> bool:  # noqa: ANN001
    """True when no string of `value` still matches either scanner list."""
    return not any(redact.scan_text(s) for s in redact.string_values(value))


def gate_ok(d: dict) -> bool:
    """The card gate a repaired or rewritten card passes again: a shareable `about` and no required field missing."""
    return d.get("about") in prompts.SHAREABLE and not prompts.missing_fields(d)


def repaired(runner: str, d: dict, model_notes: list[dict], stats: dict) -> dict | None:
    """The structure gate (prompts.missing_fields) with at most one repair call: the card as it is when nothing is
    missing; else one model call with the notes the card cites (a card citing no note, or a note not in this batch,
    is dropped before any call); the card and the notes are masked with both scanner lists first and the card is dropped
    if anything still matches. The repaired card keeps the original's category, classification, graph identity and
    notes (`_KEPT_BY_REPAIR`) and must then pass the gate; None when it does not, the model says the notes do not show
    it (`drop`), or the call fails (dropped: weak)."""
    missing = prompts.missing_fields(d)
    if not missing:
        return d
    ids = [i for i in d.get("note_ids") or [] if isinstance(i, str)]
    by_id = {n.get("note_id"): n for n in model_notes}
    if not ids or any(i not in by_id for i in ids):
        stats["weak"] = stats.get("weak", 0) + 1
        return None
    used = batch.redact_draft_text([by_id[i] for i in dict.fromkeys(ids)])
    card = batch.redact_draft_text(d)
    if not (_clean_for_model(card) and _clean_for_model(used)):
        stats["weak"] = stats.get("weak", 0) + 1
        return None
    stats["repairs"] = stats.get("repairs", 0) + 1
    try:
        obj = extract.call(runner, prompts.repair_prompt(card, missing, used), prompts.REPAIR_SCHEMA,
                           _model_for(runner, "batch"))
        fixed = extract.validate(obj, prompts.REPAIR_SCHEMA)
    except extract.ExtractError:
        fixed = None
    if not fixed or fixed.pop("drop", True):
        stats["weak"] = stats.get("weak", 0) + 1
        return None
    for k in _KEPT_BY_REPAIR:
        fixed[k] = d.get(k)
    if not gate_ok(fixed):
        stats["weak"] = stats.get("weak", 0) + 1
        return None
    return fixed


def handoff(led, now: float, api=None) -> int:
    """Copy drafts the ledger has not handed off yet into the outbox directory. A held draft waits for the member
    (pending); a ready one (auto mode, first review done) is bound to the token in the Keychain right now, or waits
    for the member when nobody is logged in. Returns the number handed off in this run."""
    from ..outbox import send, store
    rows = led.q("SELECT idempotency_key, json, state FROM outbox WHERE handed_off=0 ORDER BY created")
    if not rows:
        return 0
    n = 0
    for r in rows:
        env = json.loads(r["json"])
        payload = env["contribute_context"]
        draft = store.new_draft(payload, origin="collector", source_agent=(env.get("source_agents") or ["manual"])[0],
                                summary=env.get("summary") or "", project_key=env.get("project_key"),
                                source_cwds=env.get("source_cwds") or [], now=now)
        if r["state"] == "ready":
            if api is None:
                from ..api import Api
                api = Api()
            approval = send.auto_approval(api, payload, now)
            if approval is not None:
                draft.update(state="approved", approval=approval)
        store.put_new(draft)
        with led.tx() as db:
            db.execute("UPDATE outbox SET handed_off=1 WHERE idempotency_key=?", (r["idempotency_key"],))
        n += 1
    return n


def _refresh_inbox(api, now: float) -> dict:
    """Keep the count of new Paddock inbox items for the session-start note (`GET /v1/inbox/summary` only).
    The hooks ask the same route themselves (`inbox/live.py`). Not logged in or offline: skipped quietly, tried
    again on a later run."""
    from ..inbox import fetch
    return fetch.refresh(api, now)


def _send(api, now: float) -> dict:
    from ..api import ApiError
    from ..outbox import send
    try:
        return send.send_due(api, now=now)
    except ApiError as e:
        return {"stopped": e.kind}
