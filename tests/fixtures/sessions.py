"""Synthetic session stores for the four agents, a fake model runner, a fake `paddock_member.auth`, and the `env`
fixture. Every text here is invented; no real session content (BAN-24). Ported from the P-1b test conftest.

Each test gets its own $HOME (the collector, the outbox, ~/.paddock and every agent store live under it), a development
build of `api.py` pointed at a closed local port (so an unexpected request fails as offline), the fake model runner
in place of every headless agent CLI, and a fake `paddock_member.auth` (M4-11) with the notice accepted and a token.
Nothing outside tmp_path is read or written.
"""
from __future__ import annotations

import hashlib
import json
import os
import socket
import sys
import time
import types
import uuid

import pytest

import paddock_member
from paddock_member import api
from paddock_member import config as member_config
from paddock_member.collector import config, extract

OLD = 3 * 3600          # "settled long ago" offset used by tests (> 30 min quiet)
TOKEN_A = "pdt_" + "A" * 43
TOKEN_A2 = "pdt_" + "C" * 43
TOKEN_B = "pdt_" + "B" * 43


def iso(ts: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(ts)) + ".000Z"


from paddock_member.auth import notice as _real_notice  # noqa: E402  the real texts, imported before any swap
from paddock_member.auth.login import notice_lines as _real_notice_lines  # noqa: E402


class FakeAuth(types.ModuleType):
    """Stands in for paddock_member.auth (M4-11): read_token(origin), accepted_notice_version(), register()."""

    def __init__(self):
        super().__init__("paddock_member.auth")
        self.token: str | None = TOKEN_A
        self.notice: int | None = member_config.NOTICE_VERSION
        self.reads: list[str] = []
        self.logins = 0

    def read_token(self, origin: str) -> str | None:
        self.reads.append(origin)
        return self.token

    def accepted_notice_version(self) -> int | None:
        return self.notice

    # The first `paddock setup` (one question, member-agent §14.1): the real notice lines, and a sign-in that the test
    # decides (`login_rc`: 0 signs in, 3 is still waiting, anything else fails). `login_starts` counts the starts.
    login_rc = 0
    login_starts = 0

    def notice_lines(self) -> str:
        return _real_notice_lines()

    def notice_digest(self) -> str:
        return _real_notice.NOTICE_DIGEST

    def start_login(self, args, *, again, wait) -> int:
        self.login_starts += 1
        return self._sign_in()

    def continue_login(self, *, again, wait) -> int:
        return self._sign_in()

    def _sign_in(self) -> int:
        self.logins += 1
        if self.login_rc == 0:
            self.token, self.notice = TOKEN_A, member_config.NOTICE_VERSION
        return self.login_rc

    def register(self, sub, origin=None) -> None:
        """M4-11's `login` needs a terminal; here it records the call and fails as it does without one."""
        def login(args):
            self.logins += 1
            return 1
        sub.add_parser("login").set_defaults(func=login)
        sub.add_parser("logout").set_defaults(func=lambda args: 0)


def closed_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


@pytest.fixture
def env(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    for k in ("CLAUDE_CONFIG_DIR", "CODEX_HOME", "GEMINI_CLI_HOME", "PADDOCK_COLLECTOR", "GEMINI_SESSION_ID",
              "CLAUDE_PLUGIN_OPTION_AUTO_COLLECT", "CLAUDE_PLUGIN_OPTION_ASK_BEFORE_SEND", "PADDOCK_AUTO_COLLECT",
              "PADDOCK_ASK_BEFORE_SEND", "PADDOCK_API_URL"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setattr(api, "BUILD", "dev")
    monkeypatch.setenv("PADDOCK_API_URL", f"http://127.0.0.1:{closed_port()}")
    auth = FakeAuth()
    monkeypatch.setitem(sys.modules, "paddock_member.auth", auth)
    monkeypatch.setattr(paddock_member, "auth", auth, raising=False)
    runner = FakeRunner()
    monkeypatch.setattr(extract, "call", runner)

    class E:
        pass
    e = E()
    e.home = os.path.realpath(str(home))
    e.paddock_home = os.path.join(e.home, ".paddock")
    e.data_home = config.data_home()
    e.project = os.path.realpath(str(tmp_path)) + "/work/demo-app"
    e.auth = auth
    e.fake = runner
    e.tmp = os.path.realpath(str(tmp_path))
    os.makedirs(e.project)
    # The login `paddock login` would have recorded for TOKEN_A (the fake auth's token): the inbox copies are bound to
    # it (`inbox/store.py`, `account.json`). MEMBER_A is the fake server's member of TOKEN_A.
    from paddock_member.inbox import store as inbox_store
    inbox_store.save_account(api.token_fingerprint(TOKEN_A), "11111111-1111-4111-8111-111111111111")
    return e


@pytest.fixture
def fake(env):
    return env.fake


def age(path: str, seconds_ago: float) -> None:
    t = time.time() - seconds_ago
    os.utime(path, (t, t))


def write_policy(env, doc) -> str:
    p = os.path.join(env.paddock_home, "policies", "projects.json")
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w") as f:
        f.write(doc if isinstance(doc, str) else json.dumps(doc))
    return p


def off(env, *roots) -> str:
    return write_policy(env, {"schema": 1, "projects": [{"root": r, "sharing": "off"} for r in roots]})


# ----------------------------------------------------------------------------- writers

def claude_records(sid: str, cwd: str, turns: list[tuple[str, str]], entrypoint: str = "cli", t0: float | None = None):
    t0 = t0 or time.time() - OLD - 600
    recs = []
    for i, (prompt, reply) in enumerate(turns):
        base = {"sessionId": sid, "cwd": cwd, "entrypoint": entrypoint, "gitBranch": "main", "isSidechain": False}
        recs.append({**base, "type": "user", "timestamp": iso(t0 + i * 60), "uuid": str(uuid.uuid4()),
                     "message": {"role": "user", "content": prompt}})
        recs.append({**base, "type": "assistant", "timestamp": iso(t0 + i * 60 + 20), "uuid": str(uuid.uuid4()),
                     "message": {"role": "assistant", "content": [
                         {"type": "tool_use", "id": "t1", "name": "Edit", "input": {"file_path": cwd + "/src/app.py"}},
                         {"type": "text", "text": reply}]}})
        recs.append({**base, "type": "user", "timestamp": iso(t0 + i * 60 + 25), "uuid": str(uuid.uuid4()),
                     "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t1",
                                                              "content": "TOOL OUTPUT MUST NOT APPEAR"}]}})
    return recs


def write_jsonl(path: str, recs: list, mode: str = "w") -> str:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, mode, encoding="utf-8") as f:
        for r in recs:
            f.write((r if isinstance(r, str) else json.dumps(r)) + "\n")
    return path


def claude_path(home: str, cwd: str, sid: str, config_dir: str = ".claude") -> str:
    slug = cwd.replace("/", "-")
    return os.path.join(home, config_dir, "projects", slug, f"{sid}.jsonl")


def write_claude(env, sid=None, turns=None, cwd=None, entrypoint="cli", ago=OLD, config_dir=".claude",
                 records=None) -> str:
    sid = sid or str(uuid.uuid4())
    cwd = cwd or env.project
    turns = turns or [("Add retry with jitter to the webhook sender", "Added exponential backoff with jitter; tests pass.")]
    recs = records if records is not None else claude_records(sid, cwd, turns, entrypoint)
    p = write_jsonl(claude_path(env.home, cwd, sid, config_dir), recs)
    if ago is not None:
        age(p, ago)
    return p


def codex_records(sid: str, cwd: str, turns, originator="codex-tui", source="cli", t0=None):
    t0 = t0 or time.time() - OLD - 600
    recs = [{"timestamp": iso(t0), "type": "session_meta",
             "payload": {"id": sid, "cwd": cwd, "originator": originator, "source": source}}]
    for i, (prompt, reply) in enumerate(turns):
        recs.append({"timestamp": iso(t0 + i * 60 + 1), "type": "event_msg",
                     "payload": {"type": "user_message", "message": prompt}})
        recs.append({"timestamp": iso(t0 + i * 60 + 5), "type": "response_item",
                     "payload": {"type": "function_call", "name": "shell", "arguments": "{}"}})
        recs.append({"timestamp": iso(t0 + i * 60 + 9), "type": "event_msg",
                     "payload": {"type": "agent_message", "message": reply}})
    return recs


def write_codex(env, sid=None, turns=None, cwd=None, originator="codex-tui", source="cli", ago=OLD,
                codex_home=".codex") -> str:
    sid = sid or str(uuid.uuid4())
    cwd = cwd or env.project
    turns = turns or [("Port the CSV importer to streaming reads", "Switched to a streaming reader; memory flat.")]
    p = os.path.join(env.home, codex_home, "sessions", "2026", "12", "01", f"rollout-2026-12-01T10-00-00-{sid}.jsonl")
    write_jsonl(p, codex_records(sid, cwd, turns, originator, source))
    if ago is not None:
        age(p, ago)
    return p


def write_gemini(env, name="session-2026-12-01T10-00-abc", turns=None, cwd=None, ago=OLD, short="demo-app") -> str:
    cwd = cwd or env.project
    turns = turns or [("Explain why the cache misses on cold start", "The key included a timestamp; I removed it.")]
    gh = os.path.join(env.home, ".gemini")
    os.makedirs(gh, exist_ok=True)
    pj = os.path.join(gh, "projects.json")
    projects = json.load(open(pj))["projects"] if os.path.exists(pj) else {}
    projects[cwd] = short
    json.dump({"projects": projects}, open(pj, "w"))
    t0 = time.time() - OLD - 600
    msgs = []
    for i, (prompt, reply) in enumerate(turns):
        msgs.append({"id": f"u{i}", "timestamp": iso(t0 + i * 60), "type": "user", "content": prompt})
        msgs.append({"id": f"g{i}", "timestamp": iso(t0 + i * 60 + 9), "type": "gemini", "content": reply,
                     "toolCalls": [{"name": "read_file", "args": {"file_path": cwd + "/cache.py"}, "status": "success"}]})
    p = os.path.join(gh, "tmp", short, "chats", f"{name}.json")
    os.makedirs(os.path.dirname(p), exist_ok=True)
    json.dump({"sessionId": name, "projectHash": hashlib.sha256(cwd.encode()).hexdigest(), "messages": msgs},
              open(p, "w"))
    if ago is not None:
        age(p, ago)
    return p


def agy_records(turns, t0=None, first_system: str | None = None):
    t0 = t0 or time.time() - OLD - 600
    recs, step = [], 0
    if first_system:
        recs.append({"step_index": step, "source": "SYSTEM", "type": "SYSTEM_MESSAGE", "status": "DONE",
                     "created_at": iso(t0), "content": first_system})
        step += 1
    for i, (prompt, reply) in enumerate(turns):
        if prompt:
            recs.append({"step_index": step, "source": "USER_EXPLICIT", "type": "USER_INPUT", "status": "DONE",
                         "created_at": iso(t0 + i * 60), "content": prompt})
            step += 1
        recs.append({"step_index": step, "source": "MODEL", "type": "PLANNER_RESPONSE", "status": "DONE",
                     "created_at": iso(t0 + i * 60 + 9), "content": reply,
                     "tool_calls": [{"name": "view_file", "args": {"AbsolutePath": "/tmp/x/notes.md"}}]})
        step += 1
    return recs


def write_agy(env, cid=None, turns=None, app="antigravity-cli", ago=OLD, first_system=None) -> str:
    cid = cid or str(uuid.uuid4())
    turns = turns or [("Sketch a landing page layout for a CLI tool", "Drafted a three-section layout.")]
    p = os.path.join(env.home, ".gemini", app, "brain", cid, ".system_generated", "logs", "transcript.jsonl")
    write_jsonl(p, agy_records(turns, first_system=first_system))
    if ago is not None:
        age(p, ago)
    return p


def write_marker(env, agent, sid, event="Stop", kind="turn", cwds=None, transcript_path=None, ts=None) -> str:
    """A hook marker as collector/hook.py writes it (metadata only)."""
    d = config.marks_dir()
    os.makedirs(d, exist_ok=True)
    m = {"agent": agent, "event": event, "ts": ts or time.time(), "session_id": sid, "kind": kind,
         "transcript_path": transcript_path, "cwd": (cwds or [None])[0], "cwds": list(cwds or [])}
    p = os.path.join(d, f"{time.time_ns()}-{agent}-{event}.json")
    with open(p, "w") as f:
        json.dump(m, f)
    return p


# ----------------------------------------------------------------------------- fake model runner

GOOD_LINKS = [{"role": "problem_topic", "type": "Topic", "label": "Webhook retry storms", "realised": True},
              {"role": "used_tool", "type": "Technology", "label": "Redis", "realised": True}]

GOOD_NOTE = {"session_kind": "interactive", "skip_reason": None,
             "project": {"name": "Webhook delivery service", "goal": "Reliable event delivery to partner endpoints."},
             "items": [
    {"category": "solved", "about": "member_work", "label": "Webhook retries with jitter",
     "context": "Part of a webhook delivery service that must not flood slow receivers.",
     "problem": "Retry storms sent duplicate deliveries when a receiver slowed down.",
     "decision": None,
     "how": "Exponential backoff with jitter and an idempotency key per event.",
     "outcome": "Duplicate deliveries stopped.", "outcome_kind": "observed", "caveat": "",
     "status": "solved", "talk_to_me_if": "you run webhooks and see retry storms", "links": GOOD_LINKS,
     "public_url": None, "confidence": 0.9, "confidential_risk": "low", "evidence_turns": [1]}]}


def good_batch(note_ids, label="Webhook retries with jitter", how="Exponential backoff with jitter stopped duplicate deliveries.",
               category="solved", predicate="SOLVED", object_type="Question", status="solved", url=None,
               project="Webhook delivery service", about="member_work", links=None, outcome="Duplicate deliveries stopped."):
    """A card-v4 batch answer (the card-v2 webhook card of P-1b, main 46f4450, with the v4 fields)."""
    return {"drafts": [{"category": category, "about": about, "predicate": predicate, "object_type": object_type,
                        "label": label, "project": project,
                        "context": "Part of a webhook delivery service that must not flood slow receivers.",
                        "problem": "Retry storms sent duplicate deliveries when a receiver slowed down.",
                        "decision": None, "how": how, "outcome": outcome, "outcome_kind": "observed", "caveat": "",
                        "status": status, "talk_to_me_if": "you run webhooks and see retry storms",
                        "links": [dict(x) for x in (GOOD_LINKS if links is None else links)],
                        "public_url": url,
                        "evidence_summary": "A session fixed retry storms in a webhook sender.",
                        "note_ids": list(note_ids), "change": "new", "lang": "en"}], "dropped": []}


def one_draft_per_note(ids):
    """A batch answer with one draft per note (distinct labels), so every session's draft is visible."""
    out = {"drafts": [], "dropped": []}
    for i in ids:
        out["drafts"] += good_batch([i], label=f"Topic {i[:8]}")["drafts"]
    return out


class FakeRunner:
    """Stands in for extract.call (every headless agent CLI). Records every prompt so tests can check what a model
    would have seen, and which runner (provider) saw it."""

    def __init__(self, note=None, batch=None, fail: str | None = None, rewrite=None, repair=None):
        self.prompts: list[tuple[str, str]] = []
        self.rewrite = rewrite       # callable(masked draft) -> draft
        self.rewrites = 0
        self.repair = repair         # callable(card) -> repaired card (with "drop"); None: the notes do not show it
        self.repairs = 0
        self.note = note or GOOD_NOTE
        self.batch = batch           # callable(note_ids) -> dict, or None for good_batch
        self.fail = fail
        self.calls = 0

    def __call__(self, runner, prompt, schema, model=None, timeout=None):
        self.calls += 1
        self.prompts.append((runner, prompt))
        if self.fail:
            raise extract.ExtractError(self.fail, "fake")
        if "blocked by the on-device secret scanner" in prompt:
            self.rewrites += 1
            return self.rewrite(json.loads(prompt.split("\n")[-2])) if self.rewrite else good_batch(["x"])["drafts"][0]
        if "\nREPAIR_NOTES:\n" in prompt:
            self.repairs += 1
            card = json.loads(prompt.rsplit("\nCARD:\n", 1)[1])
            return self.repair(card) if self.repair else dict(card, drop=True)
        if "\nNOTES:\n" in prompt:
            ids = [n["note_id"] for n in json.loads(prompt.rsplit("\nNOTES:\n", 1)[1])]
            return self.batch(ids) if self.batch else good_batch(ids)
        return json.loads(json.dumps(self.note))

    def note_prompts(self) -> list[tuple[str, str]]:
        return [(r, p) for r, p in self.prompts if "\nDIGEST:\n" in p]


def approve_without_sending(monkeypatch, ref: str) -> None:
    """`paddock outbox approve` whose process stops right after the approval is written (before any request)."""
    from paddock_member.outbox import send
    with monkeypatch.context() as m:
        m.setattr(send, "send_due", lambda *a, **k: {})
        results, _ = send.approve([ref])
    assert results[0][1] == "approved", results


def queue_request(monkeypatch, label="Flaky websocket reconnects", description="Reconnect loop drops messages.",
                  category="technical_problems", agent="claude_code") -> str:
    """`paddock contribute --input -` from the project folder; returns the printed <id>@<hash8>."""
    import contextlib
    import io
    import re
    import sys
    from paddock_member import cli
    body = {"scope": {"sharing_category": category},
            "proposals": [{"proposal_id": "p1", "predicate": "LOOKING_FOR", "status": "open",
                           "object": {"new": {"type": "Question", "label": label, "lang": "en",
                                              "description": description}},
                           "evidence_ids": ["e1"]}],
            "evidence": [{"evidence_id": "e1", "summary": "The member asked to post this while debugging."}]}
    out = io.StringIO()
    with monkeypatch.context() as m:
        m.setattr(sys, "stdin", io.StringIO(json.dumps(body)))
        with contextlib.redirect_stdout(out):
            rc = cli.main(["contribute", "--input", "-", "--agent", agent])
    assert rc == 0, out.getvalue()
    return re.search(r"\b([0-9a-f]{10}@[0-9a-f]{8})\b", out.getvalue()).group(1)
