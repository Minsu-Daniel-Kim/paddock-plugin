"""MBR-11: folder off covers the whole subtree, consent before any scan, one project per draft (member-agent §13.3)."""
import json
import os

import pytest

from fixtures.sessions import FakeRunner, claude_records, good_batch, off, write_agy, write_claude, write_codex
from paddock_member.collector import batch, config
from paddock_member.collector import pipeline as collector
from paddock_member.collector.adapters import ADAPTERS, antigravity, claude_code, codex
from paddock_member.collector.ledger import Ledger
from paddock_member.local import policy
from paddock_member.outbox import send, store


def git_repo(path: str, origin: str | None) -> str:
    os.makedirs(os.path.join(path, ".git"), exist_ok=True)
    with open(os.path.join(path, ".git", "config"), "w") as f:
        f.write("[core]\n\tbare = false\n" + (f'[remote "origin"]\n\turl = {origin}\n' if origin else ""))
    return path


def run():
    return collector.run(baseline=0.0, force_batch=True)


def note_prompts_text(env) -> str:
    return "\n".join(p for _, p in env.fake.note_prompts())


@pytest.mark.parametrize("case", ["nested_git", "symlink", "no_cwd"])
def test_MBR_11_excluded_subtree_never_extracted(env, monkeypatch, case):
    """MBR-11: ~/work is off. A session in a git repository nested under it, a session whose folder is a symlink
    into it, and a session with no known folder reach neither the extraction run (fake headless agent) nor the outbox,
    and their turns are never parsed. A session in ~/oss (on) goes through."""
    work = os.path.join(env.home, "work")
    oss = os.path.join(env.home, "oss")
    os.makedirs(oss)
    off(env, work)
    secret_prompt = f"EXCLUDED-{case} rotate the ledger of client-a"
    if case == "nested_git":
        cwd = git_repo(os.path.join(work, "client-a"), "git@github.com:client-a/ledger.git")
        excluded = write_claude(env, sid="x1", cwd=cwd, turns=[(secret_prompt, "done")])
    elif case == "symlink":
        target = os.path.join(work, "client-b")
        os.makedirs(target)
        link = os.path.join(env.home, "link")
        os.symlink(target, link)
        excluded = write_codex(env, sid="33333333-3333-3333-3333-333333333333", cwd=link,
                               turns=[(secret_prompt, "done")])
    else:
        excluded = write_agy(env, cid="nocwd", turns=[(secret_prompt, "done")])     # no folder, no marker
    write_claude(env, sid="o1", cwd=oss, turns=[("Profile the open-source parser", "Found the slow regex.")])
    parsed = []
    for mod in (claude_code, codex, antigravity):
        real = mod.parse
        monkeypatch.setattr(mod, "parse", lambda path, c, real=real: parsed.append(path) or real(path, c))
    run()
    assert excluded not in parsed
    assert "EXCLUDED" not in note_prompts_text(env) and "Profile the open-source parser" in note_prompts_text(env)
    drafts = store.all_drafts()
    assert drafts and all(policy.inside(c, oss) for d in drafts for c in d["source_cwds"])
    assert "EXCLUDED" not in json.dumps(drafts) and "client-" not in json.dumps(drafts)
    led = Ledger()
    statuses = {r["status"] for r in led.q("SELECT status FROM sessions WHERE path=?", (excluded,))}
    assert statuses == {"policy_unknown" if case == "no_cwd" else "policy_off"}


def test_MBR_11_session_that_moves_into_an_off_folder_is_dropped(env):
    """The folder is checked on every record's working folder after the metadata peek: a session that starts in
    an on folder and continues inside an off one is not extracted."""
    work = os.path.join(env.home, "work")
    os.makedirs(work)
    off(env, work)
    recs = claude_records("mv", env.project, [("Start in the open project", "ok")]) + \
        claude_records("mv", os.path.join(work, "x"), [("MOVED-INTO-WORK secret plan", "ok")])
    write_claude(env, sid="mv", records=recs)
    run()
    assert env.fake.calls == 0 and store.all_drafts() == []


def test_MBR_11_folder_switched_off_after_draft_is_not_sent(env, server, monkeypatch):
    """Checked a third time right before sending: a draft approved, then its folder switched off, is dropped."""
    write_claude(env, sid="s1")
    run()
    [d] = store.all_drafts()
    with monkeypatch.context() as m:
        m.setattr(send, "send_due", lambda *a, **k: {})   # the process stops right after the approval is written
        results, _ = send.approve([store.ref(d, [])])
    assert results[0][1] == "approved"
    off(env, os.path.dirname(env.project))
    send.send_due()
    assert server.contribution_posts() == [] and store.load(d["draft_id"])["state"] == "dropped"
    assert store.load(d["draft_id"])["reason"] == "project_off"


@pytest.mark.parametrize("notice", [None, 1, 2, 4])           # the current notice is v3 (M11-20)
def test_MBR_11_no_consent_no_scan(env, monkeypatch, notice):
    """MBR-11: without a consent record, or with another notice version, the collector neither scans nor
    extracts; nothing is sent either."""
    env.auth.notice = notice
    write_claude(env, sid="s1")
    for ad in ADAPTERS.values():
        monkeypatch.setattr(ad, "discover", lambda *a: pytest.fail("a session store was scanned"))
    assert collector.run(baseline=0.0, force_batch=True) == {"skipped": "no_consent"}
    assert env.fake.calls == 0 and not os.path.exists(config.ledger_path())
    assert send.send_due() == {"skipped": "no_consent"}


def test_MBR_11_one_project_per_draft(env):
    """MBR-11: sessions from two projects, a batch answer that would merge everything: every draft rests on one
    project key and one sharing category; a draft citing notes of two projects is never built; a session that
    spans two projects is not collected."""
    a = git_repo(os.path.join(env.tmp, "proj-a"), "https://github.com/sample-org/a.git")
    b = git_repo(os.path.join(env.tmp, "proj-b"), "git@github.com:sample-org/b.git")
    write_claude(env, sid="a1", cwd=a, turns=[("Tune the queue in project A", "Done.")])
    write_claude(env, sid="a2", cwd=a, turns=[("More queue work in project A", "Done.")])
    write_codex(env, sid="44444444-0000-4000-8000-000000000001", cwd=b, turns=[("Fix auth in project B", "Done.")])
    write_claude(env, sid="ab", records=claude_records("ab", a, [("Start in A", "ok")]) +
                 claude_records("ab", b, [("Continue in B", "ok")]))
    run()
    drafts = store.all_drafts()
    assert len(drafts) == 2
    for d in drafts:
        keys = {policy.project_key(c) for c in d["source_cwds"]}
        assert keys == {d["project_key"]} == {d["contribute_context"]["scope"]["project_key"]}
        assert d["contribute_context"]["scope"]["sharing_category"] == d["sharing_category"]
    assert {d["project_key"] for d in drafts} == {policy.project_key(a), policy.project_key(b)}
    led = Ledger()
    assert led.one("SELECT status FROM sessions WHERE sid='ab'")["status"] == "multi_project"
    chunks = {r["chunk_id"]: r for r in led.q("SELECT * FROM chunks")}
    notes = [{"note_id": r["note_id"], "chunk_id": r["chunk_id"]} for r in led.q("SELECT * FROM notes")]
    mixed = good_batch([n["note_id"] for n in notes])["drafts"][0]
    assert batch.build_payload(mixed, notes, chunks, "native", 0.0) is None


def test_policy_file_shape_is_checked(env):
    """security-data §8 shape: an entry without a valid `sharing` makes every folder off (fail closed)."""
    p = os.path.join(env.paddock_home, "policies", "projects.json")
    os.makedirs(os.path.dirname(p))
    json.dump({"schema": 1, "projects": [{"root": "/x", "sharing": "maybe"}]}, open(p, "w"))
    assert policy.decide(env.project) == "off"
    os.unlink(p)
    assert policy.decide(env.project) == "on" and policy.decide(None) == "unknown"
    assert policy.decide("relative/path") == "unknown"


def test_MBR_11_every_folder_of_a_job_chunk_is_rechecked(env, monkeypatch):
    """Fresh-session trust review (M4-12): an automated job chunk built from sessions in several folders keeps all of
    them; switching any one off before extraction stops the chunk."""
    from paddock_member.collector import extract
    a = git_repo(os.path.join(env.tmp, "jobs", "repo"), None)     # one repository: one job, two folders
    b = os.path.join(a, "sub")
    os.makedirs(b)
    for i, cwd in enumerate([a, b]):
        write_claude(env, sid=f"j{i}", entrypoint="sdk-cli", cwd=cwd,
                     turns=[(f"Review PR #{300 + i} for style issues in file_{i}.py", "ok")])
    with monkeypatch.context() as m:
        m.setattr(extract, "call", FakeRunner(fail="limit"))
        run()                                          # chunk queued; the runner backs off
    led = Ledger()
    [chunk] = led.q("SELECT * FROM chunks")
    assert sorted(json.loads(chunk["cwds"])) == sorted([a, b])
    led.db.execute("UPDATE runners SET backoff_until=0, failures=0")
    off(env, b)
    env.fake.calls = 0
    run()
    assert env.fake.note_prompts() == [] and store.all_drafts() == []
