"""CK-23 (client relaxations, [024.11]): right after the member's first yes (notice consent and sign-in), one draft is
made from the session they are in, read from its start, without waiting for it to settle. Before the consent no
session file is opened (Python's `open` audit event), and other sessions stay history."""
from __future__ import annotations

import json
import os
import sys

from fixtures.sessions import OLD, claude_path, env, fake, write_claude  # noqa: F401
from paddock_member import cli
from paddock_member import config as member_config
from paddock_member.outbox import store

CURRENT = "5f1c2a90-0000-4000-8000-00000000c0de"
OLDER = "5f1c2a90-0000-4000-8000-0000000001d0"
OPENED: list[str] = []
_RECORDING = [False]


def _audit(event, args):
    if _RECORDING[0] and event == "open" and args and isinstance(args[0], (str, bytes)):
        OPENED.append(os.fsdecode(args[0]))


sys.addaudithook(_audit)


def _run(capsys, *argv) -> tuple[int, list[str]]:
    OPENED.clear()
    _RECORDING[0] = True
    try:
        rc = cli.main(list(argv))
    finally:
        _RECORDING[0] = False
    capsys.readouterr()
    return rc, list(OPENED)


def test_CK_23_no_session_read_before_consent_then_one_draft(env, fake, monkeypatch, capsys):  # noqa: F811
    current = write_claude(env, sid=CURRENT, ago=None,
                           turns=[("Make the CSV importer skip duplicate rows", "Added a seen-key set; tests pass.")])
    older = write_claude(env, sid=OLDER, ago=OLD,
                         turns=[("An older synthetic session about caching", "Cached the config lookups.")])
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", CURRENT)
    projects = os.path.dirname(os.path.dirname(claude_path(env.home, env.project, CURRENT)))

    env.auth.notice = None                                    # the notice is not accepted yet
    for argv in (["run", "--first-draft"], ["run"]):
        rc, opened = _run(capsys, *argv)
        assert not [p for p in opened if p.startswith(projects)], argv
    assert store.all_drafts() == [] and fake.calls == 0

    env.auth.notice = member_config.NOTICE_VERSION            # the first yes: notice accepted, signed in
    rc, opened = _run(capsys, "run", "--first-draft")
    assert rc == 0
    assert current in opened and older not in opened           # only the session the member is in
    drafts = store.all_drafts()
    assert len(drafts) == 1 and drafts[0]["state"] == "pending" and drafts[0]["origin"] == "collector"
    notes = fake.note_prompts()
    assert len(notes) == 1 and "CSV importer" in notes[0][1] and "caching" not in notes[0][1]
    assert "TOOL OUTPUT MUST NOT APPEAR" not in json.dumps(drafts[0]["contribute_context"])

    rc, _ = _run(capsys, "run", "--first-draft")               # again: the session was drafted once
    assert rc == 0 and len(store.all_drafts()) == 1 and len(fake.note_prompts()) == 1


def test_CK_25_first_draft_after_account_delete_recreates_nothing(env, monkeypatch):  # noqa: F811
    """A first-draft worker that passed the consent check and then took the collector lock after `paddock account
    delete` (the consent is gone by then) stops without recreating `~/.paddock` or opening a session."""
    from paddock_member.collector import pipeline
    env.auth.notice = member_config.NOTICE_VERSION
    if os.path.isdir(member_config.paddock_dir()):
        import shutil
        shutil.rmtree(member_config.paddock_dir())          # the deletion already ran
    answers = iter([True, True])                            # the checks before the wait and before creating the folder

    def consent_ok() -> bool:
        return next(answers, False)                         # ... then the account is deleted: no consent any more

    monkeypatch.setattr(member_config, "consent_ok", consent_ok)
    assert pipeline.first_draft(CURRENT, wait_s=0) == {"skipped": "no_consent"}
    assert not os.path.exists(member_config.paddock_dir())
