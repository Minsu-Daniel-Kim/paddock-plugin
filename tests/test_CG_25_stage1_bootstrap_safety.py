"""CG-25: profile setup Stage 1 (`paddock bootstrap scan|queue`, v0.2.4) and the data notice v4, safety core.

- nothing is read before the member has signed in on this Mac (the scan, the collector, sending);
- the scan never opens a switched-off folder, anything below it (nested repositories) or anything a symlink points to
  in one, and opens no network connection;
- `bootstrap queue` keeps `kind: "bootstrap"` and `scope.project_key: null` and refuses a secret-looking value;
- a profile draft is never sent on an automatic approval (even with "ask before sharing" off), nor approved without
  named channels and the member's own words; with both it goes to exactly those channels; `--update` revises it;
- SECURITY.md carries the client's notice text byte for byte.

Real client code on a temporary HOME, real `git` for commit months, the fake auth and the HTTPS fake server.
"""
from __future__ import annotations

import ast
import builtins
import io
import json
import os
import re
import socket
import subprocess
from pathlib import Path

import pytest

from fixtures.server import MEMBER_A, server  # noqa: F401
from fixtures.sessions import env, fake, write_claude  # noqa: F401
from paddock_member import cli
from paddock_member import config as member_config
from paddock_member.auth import notice
from paddock_member.bootstrap import commands as bootstrap
from paddock_member.collector import pipeline as collector
from paddock_member.collector.adapters import ADAPTERS
from paddock_member.outbox import send, store

ROOT = Path(__file__).resolve().parents[1]
SECRET = "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"
WORDS = "Yes, share my profile with alpha"


def _git(repo: str, *args: str, date: str = "2021-03-04T10:00:00") -> None:
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": os.environ["HOME"], "GIT_AUTHOR_NAME": "Synthetic",
           "GIT_AUTHOR_EMAIL": "synthetic@example.test", "GIT_COMMITTER_NAME": "Synthetic",
           "GIT_COMMITTER_EMAIL": "synthetic@example.test", "GIT_AUTHOR_DATE": date, "GIT_COMMITTER_DATE": date,
           "GIT_CONFIG_NOSYSTEM": "1"}
    subprocess.run(["git", "-C", repo, *args], check=True, capture_output=True, env=env)


def _repo(path: str, readme: str | None, origin: str | None, commits: tuple[str, ...] = ()) -> str:
    os.makedirs(path, exist_ok=True)
    _git(path, "init", "-q")
    if origin:
        _git(path, "remote", "add", "origin", origin)
    if readme is not None:
        Path(path, "README.md").write_text(readme)
    Path(path, "pyproject.toml").write_text("[project]\nname = 'x'\n")
    for i, date in enumerate(commits):
        Path(path, f"f{i}.txt").write_text(str(i))
        _git(path, "add", "-A")
        _git(path, "commit", "-q", "-m", f"c{i}", date=date)
    return path


@pytest.fixture
def code(env):  # noqa: F811
    """~/Code with one public project, a project whose README is a symlink into the off folder, a company remote, and
    an off folder `client-work` holding a nested repository, plus a symlink in ~/Code pointing into the off folder."""
    root = os.path.join(env.home, "Code")
    off_root = os.path.join(root, "client-work")
    _repo(os.path.join(root, "open-tool"), f"# Open tool\nA synthetic search tool.\ntoken={SECRET}\n",
          "git@github.com:synthetic-builder/open-tool.git", ("2021-03-04T10:00:00", "2026-11-20T10:00:00"))
    _repo(os.path.join(off_root, "inner"), "# CLIENT SECRET PROJECT\n", "https://github.com/client/inner.git")
    Path(off_root, "notes.md").write_text("CLIENT NOTES\n")
    sneaky = _repo(os.path.join(root, "sneaky"), None, None)
    os.symlink(os.path.join(off_root, "notes.md"), os.path.join(sneaky, "README.md"))
    _repo(os.path.join(root, "company"), "# Company tool\n", "git@git.corp.example:team/tool.git")
    os.symlink(os.path.join(off_root, "inner"), os.path.join(root, "link-to-client"))
    member_config.write_json_atomic(member_config.policies_path(),
                                    {"schema": 1, "projects": [{"root": off_root, "sharing": "off"}]})
    return {"root": root, "off": os.path.realpath(off_root)}


@pytest.fixture
def touched(monkeypatch):
    """Every path opened or listed, and every `git -C` folder, from here on."""
    seen: list[str] = []
    real_open, real_listdir, real_run = builtins.open, os.listdir, subprocess.run

    def opened(file, *a, **k):  # noqa: ANN001
        if isinstance(file, (str, os.PathLike)):
            seen.append(os.path.realpath(os.fspath(file)))
        return real_open(file, *a, **k)

    def listed(path="."):  # noqa: ANN001
        seen.append(os.path.realpath(os.fspath(path)))
        return real_listdir(path)

    def ran(args, *a, **k):  # noqa: ANN001
        if isinstance(args, list) and "-C" in args:
            seen.append(os.path.realpath(args[args.index("-C") + 1]))
        return real_run(args, *a, **k)

    monkeypatch.setattr(builtins, "open", opened)
    monkeypatch.setattr(os, "listdir", listed)
    monkeypatch.setattr(subprocess, "run", ran)
    return seen


def _scan(capsys, *extra: str) -> dict:
    capsys.readouterr()
    assert cli.main(["bootstrap", "scan", "--format", "json", *extra]) == 0
    return json.loads(capsys.readouterr().out)


# ------------------------------------------------------------------------------------- nothing before sign-in


def test_CG_25_nothing_is_read_before_sign_in(env, code, touched, monkeypatch, capsys):  # noqa: F811
    """CG-25 (safety core): before the first sign-in on this Mac (no sign-in record) `bootstrap scan` opens and lists
    nothing in the member's folders, `bootstrap queue` queues nothing, the collector scans no session store and nothing
    is sent."""
    env.auth.notice = None
    assert not member_config.consent_ok()
    write_claude(env, sid="s1")
    for ad in ADAPTERS.values():
        monkeypatch.setattr(ad, "discover", lambda *a: pytest.fail("a session store was scanned"))
    touched.clear()
    assert cli.main(["bootstrap", "scan"]) == 1
    assert "nothing was read" in capsys.readouterr().out
    assert [p for p in touched if p.startswith(os.path.realpath(code["root"]))] == []
    assert not os.path.exists(bootstrap.scan_path())
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(_profile())))
    assert cli.main(["bootstrap", "queue", "--input", "-"]) == 1 and store.all_drafts() == []
    assert collector.run(baseline=0.0, force_batch=True) == {"skipped": "no_consent"}
    assert send.send_due() == {"skipped": "no_consent"} and env.fake.calls == 0


# ------------------------------------------------------------------------------------------------------ scan


def test_CG_25_scan_never_opens_off_folders_nested_repos_or_symlinks(env, code, touched, monkeypatch,  # noqa: F811
                                                                     capsys):
    """CG-25: the off folder, the repository nested in it, the symlink in ~/Code that points into it and a README that
    is a symlink into it are never listed, opened or given to `git`; the public project is summarised (README start
    with the secret masked, manifests, commit months, public remote) and the company remote is left out."""
    monkeypatch.chdir(env.home)
    doc = _scan(capsys)
    names = sorted(r["name"] for r in doc["repos"])
    assert names == ["company", "open-tool", "sneaky"]
    assert [p for p in touched if p == code["off"] or p.startswith(code["off"] + os.sep)] == []
    text = json.dumps(doc)
    assert "CLIENT" not in text and SECRET not in text and "inner" not in text
    tool = next(r for r in doc["repos"] if r["name"] == "open-tool")
    assert tool["readme"]["excerpt"].startswith("# Open tool") and "[REDACTED:" in tool["readme"]["excerpt"]
    assert (tool["first_commit"], tool["last_commit"]) == ("2021-03", "2026-11")
    assert tool["manifests"] == ["pyproject.toml"] and tool["stack"] == ["Python"]
    assert tool["remote"]["public_url"] == "https://github.com/synthetic-builder/open-tool"
    assert tool["path"] == "~/Code/open-tool"
    company = next(r for r in doc["repos"] if r["name"] == "company")
    assert company["remote"] == {"public_url": None, "left_out": "private_or_company_remote"}
    assert next(r for r in doc["repos"] if r["name"] == "sneaky")["readme"] is None
    assert doc["skipped_off_folders"] >= 1
    recorded = json.loads(Path(bootstrap.scan_path()).read_text())
    assert code["off"] not in json.dumps(recorded) and len(recorded["repos"]) == 3


def test_CG_25_scan_opens_no_network_connection(env, code, monkeypatch, capsys):  # noqa: F811
    """CG-25: `bootstrap scan` opens no socket (every way to connect fails the test) and its module imports nothing
    that could (`api.py` is the only module that does)."""
    def refuse(*a, **k):  # noqa: ANN001
        raise AssertionError("bootstrap scan tried to use the network")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket.socket, "connect_ex", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    monkeypatch.chdir(env.home)
    doc = _scan(capsys)
    assert doc["network"] == "none" and len(doc["repos"]) == 3
    tree = ast.parse(Path(bootstrap.__file__).read_text(encoding="utf-8"))
    top = [n for n in tree.body if isinstance(n, (ast.Import, ast.ImportFrom))]
    modules = {a.name for n in top if isinstance(n, ast.Import) for a in n.names} | \
        {f"{'.' * n.level}{n.module or ''}" for n in top if isinstance(n, ast.ImportFrom)}
    assert not modules & {"socket", "http", "http.client", "urllib", "urllib.request", "ssl", "..api", ".api"}


# ----------------------------------------------------------------------------------------------------- queue


def _profile(**over) -> dict:
    doc = {"proposals": [
        {"predicate": "WORKED_AT", "object": {"new": {"type": "Organization", "label": "Synthetic Labs"}},
         "valid": {"from": "2021-03", "to": "2024-01", "precision": "month"}},
        {"predicate": "BUILT", "object": {"new": {"type": "Project", "label": "Open tool",
                                                  "description": "A synthetic search tool."}}, "evidence_ids": ["e1"]},
        {"predicate": "BUILDING", "object": {"new": {"type": "Project", "label": "Eval harness"}}, "status": "active"},
        {"predicate": "ASPIRES_TO", "object": {"new": {"type": "Topic", "label": "Agent safety"}}}],
        "evidence": [{"evidence_id": "e1", "summary": "The public repository.",
                      "source": {"kind": "github", "ref": "https://github.com/synthetic-builder/open-tool"}}],
        "post": {"body": "I build search tools for small teams and now work on agent evaluation."}}
    doc.update(over)
    return doc


def _queue(monkeypatch, capsys, body: dict, *extra: str) -> tuple[int, str]:
    capsys.readouterr()
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(body)))
    rc = cli.main(["bootstrap", "queue", "--input", "-", *extra])
    return rc, capsys.readouterr().out


def test_CG_25_queue_keeps_bootstrap_kind_and_refuses_secrets(env, monkeypatch, capsys):  # noqa: F811
    """CG-25: the queued draft is `kind: "bootstrap"` with `scope.project_key: null` (sharing category `projects`),
    the story is never a publication, and every fact and the full text are printed; a secret-looking value anywhere,
    a local or private link, or a predicate a profile may not hold queues nothing."""
    for bad in (_profile(post={"body": f"my token {SECRET}"}),
                _profile(evidence=[{"summary": "x", "source": {"kind": "local_file", "ref": "/Users/x/notes.md"}}]),
                _profile(evidence=[{"summary": "x", "source": {"kind": "url", "ref": "https://10.0.0.5/wiki"}}]),
                _profile(proposals=[{"predicate": "SHARED", "object": {"new": {"type": "Resource", "label": "x"}}}])):
        rc, out = _queue(monkeypatch, capsys, bad)
        assert rc == 2 and "nothing was queued" in out.lower()
        assert SECRET not in out
    assert store.all_drafts() == []
    rc, out = _queue(monkeypatch, capsys, _profile())
    assert rc == 0, out
    [d] = store.all_drafts()
    body = d["contribute_context"]
    assert body["kind"] == "bootstrap" and body["scope"] == {"project_key": None, "sharing_category": "projects"}
    assert body["post"] == {"body": _profile()["post"]["body"], "publication": False}
    assert d["origin"] == "bootstrap" and d["state"] == "pending"
    assert "Historical: worked at Synthetic Labs (2021-03 to 2024-01)" in out and "Future: aims at Agent safety" in out
    assert "post.body: I build search tools" in out and "--said" in out


@pytest.fixture
def world(env, server, monkeypatch):  # noqa: F811
    monkeypatch.chdir(env.project)
    server.g.add("alpha", "Alpha", members={MEMBER_A: ("member", "auto")})
    server.g.add("beta", "Beta", members={MEMBER_A: ("member", "auto")})
    return server


def test_CG_25_bootstrap_needs_the_members_words_and_channels_even_with_asking_off(world, env, monkeypatch,
                                                                                  capsys):  # noqa: F811
    """CG-25: with "ask before sharing" off, an automatic approval of a profile draft is never sent (quarantined
    `bootstrap_needs_member`); it is not in the numbered batch; `outbox approve` without `--channels` or without
    `--said` approves nothing; with both it is sent once, as `kind: bootstrap`, to exactly the named channel."""
    member_config.save({"ask_before_send": False})
    rc, _out = _queue(monkeypatch, capsys, _profile())
    assert rc == 0
    [d] = store.all_drafts()
    from paddock_member.api import Api
    api = Api()
    d["approval"] = {**send.auto_approval(api, d["contribute_context"], 0.0), "audience_group_ids": None}
    d["state"] = "approved"
    store.save(d)
    stats = send.send_due(api)
    assert world.contribution_posts() == [] and stats["quarantined"] == 1
    assert store.load(d["draft_id"])["reason"] == "bootstrap_needs_member"

    capsys.readouterr()
    assert cli.main(["outbox", "list"]) == 0
    listed = capsys.readouterr().out
    assert "profile (setup)" in listed and not re.search(r"^Batch ", listed, re.M)
    alpha = sorted([world.g.groups["alpha"]["group_id"]])
    ref = store.ref(store.load(d["draft_id"]), alpha)
    assert cli.main(["outbox", "approve", store.ref(store.load(d["draft_id"]), sorted(
        [world.g.groups["alpha"]["group_id"], world.g.groups["beta"]["group_id"]])), "--said", WORDS]) == 1
    assert "--channels" in capsys.readouterr().out
    assert cli.main(["outbox", "approve", ref, "--channels", "alpha"]) == 1
    assert "--said" in capsys.readouterr().out
    assert world.contribution_posts() == []

    assert cli.main(["outbox", "approve", ref, "--channels", "alpha", "--said", WORDS]) == 0
    [post] = world.contribution_posts()
    assert post["body"]["kind"] == "bootstrap" and post["body"]["scope"]["project_key"] is None
    assert post["body"]["audience_group_ids"] == alpha
    sent = store.load(d["draft_id"])
    assert sent["state"] == "sent" and sent["approval"]["member_words"] == WORDS


def test_CG_25_update_revises_the_shared_profile(world, env, monkeypatch, capsys):  # noqa: F811
    """CG-25: once a profile was shared, a second one is refused; `--update` queues a new version of the same profile
    (`contribution_id` and `expected_content_revision` of the shared one), shared again only with the member's words."""
    rc, out = _queue(monkeypatch, capsys, _profile(), "--channels", "alpha")
    assert rc == 0, out
    ref = re.search(r"paddock outbox approve (\S+@[0-9a-f]{8}) --channels alpha", out).group(1)
    assert cli.main(["outbox", "approve", ref, "--channels", "alpha", "--said", WORDS]) == 0
    first = next(d for d in store.all_drafts() if d["state"] == "sent")
    rc, out = _queue(monkeypatch, capsys, _profile(post={"body": "Now also mentoring."}))
    assert rc == 2 and "--update" in out
    rc, out = _queue(monkeypatch, capsys, _profile(post={"body": "Now also mentoring."}), "--update")
    assert rc == 0, out
    new = next(d for d in store.all_drafts() if d["state"] == "pending")
    assert new["contribute_context"]["contribution_id"] == first["result"]["contribution_id"]
    assert new["contribute_context"]["expected_content_revision"] == first["result"]["revision_id"]
    assert len(world.contribution_posts()) == 1


# ------------------------------------------------------------------------------------------------- notice v4


def test_CG_25_security_md_carries_the_notice_byte_for_byte():
    """CG-25: SECURITY.md holds the client's notice text (`auth/notice.py`) byte for byte, and the lines setup and login
    print point at it."""
    security = (ROOT / "SECURITY.md").read_text(encoding="utf-8")
    assert f"```\n{notice.NOTICE_TEXT}```" in security
    assert notice.NOTICE_LINES.rstrip("\n").endswith("SECURITY.md") and "agree" not in notice.NOTICE_TEXT
