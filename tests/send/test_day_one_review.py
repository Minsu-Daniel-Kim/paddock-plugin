"""MBR-10: day-one review mode (member-agent §13.2). Nothing goes up without a named approval of the exact draft."""
import json
import os
import re
import time

import pytest

from fixtures.sessions import approve_without_sending, good_batch, queue_request, write_claude
from paddock_member import cli
from paddock_member import config as member_config
from paddock_member.collector import commands, switches
from paddock_member.collector import pipeline as collector
from paddock_member.install import setup_hooks
from paddock_member.outbox import send, store

BIN = "/opt/paddock/bin/paddock"
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))   # the plugin repository


class FakeRun:
    def __init__(self):
        self.calls = []

    def __call__(self, argv, env=None, **kw):
        self.calls.append(list(argv))

        class CP:
            returncode = 0
            stdout = stderr = ""
        return CP()


def fresh_install(env) -> tuple[str, FakeRun]:
    for d in (".codex", ".gemini/config", ".claude"):
        os.makedirs(os.path.join(env.home, d), exist_ok=True)
    runner = FakeRun()
    p = setup_hooks.plan(BIN, off_folders=[])
    return setup_hooks.apply(p, BIN, runner=runner), runner


def test_MBR_10_no_upload_without_approval(env, server):
    """MBR-10: a new install writes ask_before_send on before any hook; through the first batch, a second batch,
    a collector restart and an offline period followed by online, the fake server receives no contribution."""
    assert not os.path.exists(member_config.config_path())
    log, _ = fresh_install(env)
    lines = log.splitlines()
    first_hook = min(i for i, line in enumerate(lines)
                     if line.startswith("wrote ") and not line.startswith(f"wrote {member_config.paddock_dir()}/"))
    assert lines.index(f"wrote {member_config.config_path()}") < first_hook
    assert json.load(open(member_config.config_path()))["ask_before_send"] is True
    env.fake.batch = lambda ids: good_batch(ids, label=f"Topic {ids[0][:6]}")
    t = time.time()

    write_claude(env, sid="s1")                                             # first batch
    collector.run(baseline=0.0, now=t)
    switches.set_switch("first_review_done", True, "t")                     # even after the first review
    write_claude(env, sid="s2", turns=[("Second task: add a cache", "Added an LRU cache.")])
    collector.run(baseline=0.0, now=t + 31 * 60)        # second batch
    collector.run(baseline=0.0, now=t + 62 * 60)  # collector restart
    server.go_offline()
    write_claude(env, sid="s3", turns=[("Third task: fix the build", "Pinned the compiler.")])
    collector.run(baseline=0.0, now=t + 93 * 60)        # offline
    server.go_online()
    collector.run(baseline=0.0, now=t + 124 * 60)       # online again
    send.send_due(now=t + 125 * 60)
    drafts = store.all_drafts()
    assert len(drafts) == 3 and {d["state"] for d in drafts} == {"pending"}
    assert server.contribution_posts() == []


def test_MBR_10_approve_names_exact_draft(env, server, monkeypatch, capsys):
    """MBR-10: `outbox approve <id>@<hash8>` sends exactly the named draft, once; a wrong hash sends nothing."""
    monkeypatch.chdir(env.project)
    r1 = queue_request(monkeypatch, label="First question")
    r2 = queue_request(monkeypatch, label="Second question")
    wrong = r1.split("@")[0] + "@" + ("0" * 8 if not r1.endswith("0" * 8) else "1" * 8)
    assert cli.main(["outbox", "approve", wrong]) == 1
    assert "the text or its channels changed" in capsys.readouterr().out and server.contribution_posts() == []
    assert cli.main(["outbox", "approve", r1]) == 0
    posts = server.contribution_posts()
    assert len(posts) == 1 and posts[0]["body"]["proposals"][0]["object"]["new"]["label"] == "First question"
    # every approval names its groups: member A has none, so the empty list goes explicitly
    assert {k: v for k, v in posts[0]["body"].items() if k != "audience_group_ids"} == \
        store.load(r1.split("@")[0])["contribute_context"] and posts[0]["body"]["audience_group_ids"] == []
    assert store.load(r1.split("@")[0])["state"] == "sent" and store.load(r2.split("@")[0])["state"] == "pending"
    assert cli.main(["outbox", "approve", r1]) == 1                         # already sent: not again
    assert len(server.contribution_posts()) == 1


def test_MBR_10_changed_draft_voids_approval(env, server, monkeypatch):
    """MBR-10: after the content changes, the old <id>@<hash8> is refused, and an approval given before the change
    is void at send time (the draft goes back to pending)."""
    monkeypatch.chdir(env.project)
    ref = queue_request(monkeypatch)
    did = ref.split("@")[0]
    d = store.load(did)
    d["contribute_context"]["proposals"][0]["object"]["new"]["description"] = "Changed after it was shown."
    store.save(d)
    results, _ = send.approve([ref])
    assert results == [(ref, "hash_mismatch")] and server.contribution_posts() == []

    new_ref = store.ref(store.load(did), [])            # the reference for member A's groups (none)
    approve_without_sending(monkeypatch, new_ref)
    d = store.load(did)
    d["contribute_context"]["proposals"][0]["object"]["new"]["label"] = "Edited after approval"
    store.save(d)
    send.send_due()
    d = store.load(did)
    assert server.contribution_posts() == [] and d["state"] == "pending" and d["approval"] is None
    assert d["reason"] == "changed_after_approval"


AUTO_ALLOW_KEYS = {"permissions", "allow", "allowedtools", "allowed-tools", "allowed_tools", "autoapprove",
                   "trust", "trusted", "bypasspermissions", "permissionmode"}


def _keys(obj):
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield str(k).lower()
            yield from _keys(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _keys(v)


def test_MBR_10_no_auto_allow_installed(env):
    """MBR-10: no hook, plugin file, skill or installed setting allows `outbox approve` or `settings set` (or anything)
    without the agent's normal permission prompt: no permission keys, no PreToolUse/PermissionRequest hook, skills
    without `allowed-tools`, and no permission flag on the install commands."""
    os.makedirs(os.path.join(env.home, ".claude"), exist_ok=True)
    with open(os.path.join(env.home, ".claude", "settings.json"), "w") as f:
        json.dump({"theme": "dark"}, f)
    _, runner = fresh_install(env)
    written = []
    # M4-16: the plugin and the Gemini extension are installed from the repository's own top-level files.
    shipped = [os.path.join(REPO_ROOT, ".claude-plugin"), os.path.join(REPO_ROOT, "plugins"),
               os.path.join(REPO_ROOT, "hooks"), os.path.join(REPO_ROOT, "gemini-extension.json")]
    written += [p for p in shipped if os.path.isfile(p)]
    for root in [p for p in shipped if os.path.isdir(p)] + [env.home]:
        for dirpath, _dirs, files in os.walk(root):
            written += [os.path.join(dirpath, f) for f in files if f.endswith((".json", ".md"))]
    assert any(p.endswith("plugins/paddock/hooks/hooks.json") for p in written)
    for p in written:
        text = open(p, encoding="utf-8").read()
        if p.endswith(".json"):
            assert not (set(_keys(json.loads(text))) & AUTO_ALLOW_KEYS), p
        if p.endswith("SKILL.md"):
            front = text.split("---")[1]
            assert {line.split(":")[0].strip() for line in front.strip().splitlines()} == {"name", "description"}, p
        assert not re.search(r"(allow|auto|trust)[^\n]{0,40}(outbox approve|settings set)", text, re.I), p
    hooks = json.load(open(os.path.join(REPO_ROOT, "plugins", "paddock", "hooks", "hooks.json")))
    # M4-27 adds UserPromptSubmit (the inbox check); still no PreToolUse / PermissionRequest hook.
    assert set(hooks["hooks"]) == {"SessionStart", "UserPromptSubmit", "Stop", "SessionEnd", "PreCompact"}
    for argv in runner.calls:
        assert not any(a.startswith(("--allowed", "--dangerously", "--permission", "--yolo")) for a in argv), argv


def test_MBR_10_switch_off_needs_tty(env, capsys, monkeypatch):
    """MBR-10: `settings set ask_before_send off` without a terminal (an agent's tool, a pipe) is refused and the
    file stays as it is; at a terminal, typing the word turns it off. Turning it on never needs a terminal."""
    assert cli.main(["settings", "set", "ask_before_send", "off"]) == 2
    assert "only by the member at their own terminal" in capsys.readouterr().out
    assert member_config.load()["ask_before_send"] is True
    assert commands.tty_confirm("prompt", "off") is False                  # pytest's stdin is not a terminal
    monkeypatch.setattr(commands, "tty_confirm", lambda prompt, word: word == "off")
    assert cli.main(["settings", "set", "ask_before_send", "off"]) == 0
    assert member_config.load()["ask_before_send"] is False
    monkeypatch.setattr(commands, "tty_confirm", lambda *a: pytest.fail("no terminal needed to turn asking on"))
    assert cli.main(["settings", "set", "ask_before_send", "on"]) == 0
    assert member_config.load()["ask_before_send"] is True


def test_MBR_10_broken_config_reads_as_asking(env):
    """A missing key or a value that is not a JSON boolean never turns asking off."""
    os.makedirs(member_config.paddock_dir(), exist_ok=True)
    for raw in ('{"ask_before_send": "false"}', '{"ask_before_send": 0}', "{not json", "{}"):
        open(member_config.config_path(), "w").write(raw)
        assert member_config.load()["ask_before_send"] is True
