"""CG-25: the v0.2.4 pre-release review fixes (M13-14), safety core, one test per failing scenario.

1. `paddock contribute` reads nothing before the first sign-in on this Mac;
2. `bootstrap scan` output keeps no credential-bearing README line or remote URL;
3. every caller-supplied string of a draft (IDs, status, references) goes through the secret scanner;
4. a switched-off folder stays off under another capitalisation on a case-insensitive volume;
5. a linked worktree (or a `.git` link) into a switched-off checkout is never opened or stat-ed;
6. a folder switched off between `bootstrap scan` and `bootstrap queue` stops the profile; `--input` in an off
   folder is never opened;
7. `paddock contribute` refuses a `kind: "bootstrap"` body (profiles only through `bootstrap queue`);
8. approval words that name a `#channel` outside `--channels` approve nothing.

Real client code on a temporary HOME, real `git`, the fake auth and the HTTPS fake server; synthetic data only.
"""
from __future__ import annotations

import builtins
import io
import json
import os
import re
import subprocess
from pathlib import Path

import pytest

from fixtures.server import MEMBER_A, server  # noqa: F401
from fixtures.sessions import env  # noqa: F401
from paddock_member import cli
from paddock_member import config as member_config
from paddock_member.bootstrap import commands as bootstrap
from paddock_member.local import policy, secrets
from paddock_member.outbox import commands as outbox_cmd
from paddock_member.outbox import send, store

SECRET = "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"
URL_VALUE = "SyntheticValue42"


def _git(repo: str, *args: str) -> None:
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": os.environ["HOME"], "GIT_AUTHOR_NAME": "Synthetic",
           "GIT_AUTHOR_EMAIL": "synthetic@example.test", "GIT_COMMITTER_NAME": "Synthetic",
           "GIT_COMMITTER_EMAIL": "synthetic@example.test", "GIT_CONFIG_NOSYSTEM": "1"}
    subprocess.run(["git", "-C", repo, *args], check=True, capture_output=True, env=env)


def _repo(path: str, readme: str | None = "# Tool\n", origin: str | None = None, commit: bool = False) -> str:
    os.makedirs(path, exist_ok=True)
    _git(path, "init", "-q")
    if origin:
        _git(path, "remote", "add", "origin", origin)
    if readme is not None:
        Path(path, "README.md").write_text(readme)
    if commit:
        _git(path, "add", "-A")
        _git(path, "commit", "-q", "-m", "c0")
    return path


def _off(*roots: str) -> None:
    member_config.write_json_atomic(member_config.policies_path(),
                                    {"schema": 1, "projects": [{"root": r, "sharing": "off"} for r in roots]})


@pytest.fixture
def touched(monkeypatch):
    """Every path opened, listed or stat-ed (following links), and every `git -C` folder, from here on."""
    seen: list[str] = []
    real_open, real_listdir, real_run, real_stat = builtins.open, os.listdir, subprocess.run, os.stat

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

    def stated(path, *a, **k):  # noqa: ANN001
        if isinstance(path, (str, os.PathLike)) and k.get("follow_symlinks", True):
            seen.append(os.path.realpath(os.fspath(path)))
        return real_stat(path, *a, **k)

    monkeypatch.setattr(builtins, "open", opened)
    monkeypatch.setattr(os, "listdir", listed)
    monkeypatch.setattr(subprocess, "run", ran)
    monkeypatch.setattr(os, "stat", stated)
    return seen


def _below(seen: list[str], root: str) -> list[str]:
    root = os.path.realpath(root)
    return [p for p in seen if p.startswith(root + os.sep)]


def _scan(capsys, *extra: str) -> dict:
    capsys.readouterr()
    assert cli.main(["bootstrap", "scan", "--format", "json", *extra]) == 0
    return json.loads(capsys.readouterr().out)


def _profile(**over) -> dict:
    doc = {"proposals": [
        {"predicate": "BUILT", "object": {"new": {"type": "Project", "label": "Open tool"}}, "evidence_ids": ["e1"]},
        {"predicate": "ASPIRES_TO", "object": {"new": {"type": "Topic", "label": "Agent safety"}}}],
        "evidence": [{"evidence_id": "e1", "summary": "The public repository.",
                      "source": {"kind": "github", "ref": "https://github.com/synthetic-builder/open-tool"}}]}
    doc.update(over)
    return doc


def _queue(monkeypatch, capsys, body: dict, *extra: str) -> tuple[int, str]:
    capsys.readouterr()
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(body)))
    rc = cli.main(["bootstrap", "queue", "--input", "-", *extra])
    return rc, capsys.readouterr().out


def _contribute(monkeypatch, capsys, body: dict) -> tuple[int, str]:
    capsys.readouterr()
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(body)))
    rc = cli.main(["contribute", "--input", "-"])
    return rc, capsys.readouterr().out


def _card_body(**proposal) -> dict:
    return {"scope": {"sharing_category": "technical_problems"},
            "proposals": [{"proposal_id": "p1", "predicate": "LOOKING_FOR", "status": "open",
                           "object": {"new": {"type": "Question", "label": "Flaky reconnects", "lang": "en",
                                              "description": "Reconnect loop drops messages."}},
                           "evidence_ids": ["e1"], **proposal}],
            "evidence": [{"evidence_id": "e1", "summary": "The member asked to post this."}]}


@pytest.fixture
def world(env, server, monkeypatch):  # noqa: F811
    monkeypatch.chdir(env.project)
    server.g.add("alpha", "Alpha", members={MEMBER_A: ("member", "auto")})
    server.g.add("beta", "Beta", members={MEMBER_A: ("member", "auto")})
    return server


# ---------------------------------------------------------------------------------------- 1. before sign-in


def test_CG_25_contribute_reads_nothing_before_sign_in(env, monkeypatch, capsys):  # noqa: F811
    """CG-25 (review 1): before the first sign-in, `paddock contribute --input <file>` never opens the file and
    queues nothing."""
    env.auth.notice = None
    assert not member_config.consent_ok()
    monkeypatch.chdir(env.project)
    draft = os.path.join(env.project, "draft.json")
    Path(draft).write_text(json.dumps(_card_body()))
    monkeypatch.setattr(outbox_cmd, "_read_input", lambda *a: pytest.fail("the input was read before sign-in"))
    capsys.readouterr()
    assert cli.main(["contribute", "--input", draft]) == 1
    assert "sign" in capsys.readouterr().out.lower()
    assert store.all_drafts() == []


# ---------------------------------------------------------------------------------------- 2. scan output


def test_CG_25_scan_keeps_no_credential_url(env, monkeypatch, capsys):  # noqa: F811
    """CG-25 (review 2): a README line with `?access_token=...` and a GitHub origin with a query or user info never
    reach the scan output; the clean README lines and a plain public origin still do."""
    code = os.path.join(env.home, "Code")
    _repo(os.path.join(code, "docs-tool"),
          f"# Docs tool\nA synthetic docs tool.\nSee https://docs.example.com/x?access_token={URL_VALUE} here.\n",
          f"https://github.com/synthetic-builder/docs-tool.git?access_token={URL_VALUE}")
    _repo(os.path.join(code, "user-tool"), "# User tool\n",
          f"https://synthetic:{URL_VALUE}@github.com/synthetic-builder/user-tool.git")
    _repo(os.path.join(code, "plain-tool"), "# Plain tool\n", "https://github.com/synthetic-builder/plain-tool.git")
    monkeypatch.chdir(env.home)
    doc = _scan(capsys)
    text = json.dumps(doc)
    assert URL_VALUE not in text and "access_token" not in text
    by = {r["name"]: r for r in doc["repos"]}
    assert by["docs-tool"]["readme"]["excerpt"].startswith("# Docs tool\nA synthetic docs tool.")
    assert by["docs-tool"]["remote"]["public_url"] is None
    assert by["user-tool"]["remote"]["public_url"] in (None, "https://github.com/synthetic-builder/user-tool")
    assert by["plain-tool"]["remote"]["public_url"] == "https://github.com/synthetic-builder/plain-tool"
    capsys.readouterr()
    assert cli.main(["bootstrap", "scan"]) == 0
    out = capsys.readouterr().out
    assert URL_VALUE not in out and "access_token" not in out


# ---------------------------------------------------------------------------------------- 3. identifiers


def test_CG_25_every_caller_string_is_scanned(env, monkeypatch, capsys):  # noqa: F811
    """CG-25 (review 3): a token-shaped `proposal_id`, `status`, evidence ID or evidence reference queues nothing
    (`bootstrap queue`, `contribute`), and a stored draft carrying one is blocked right before sending."""
    monkeypatch.chdir(env.project)
    p0 = _profile()["proposals"][0]
    for bad in (_profile(proposals=[{**p0, "proposal_id": SECRET}]),
                _profile(proposals=[{**p0, "status": SECRET}]),
                _profile(proposals=[{**p0, "evidence_ids": [SECRET]}],
                         evidence=[{**_profile()["evidence"][0], "evidence_id": SECRET}])):
        rc, out = _queue(monkeypatch, capsys, bad)
        assert rc == 2 and "nothing was queued" in out.lower() and SECRET not in out
    for bad in (_card_body(proposal_id=SECRET), _card_body(status=SECRET)):
        rc, out = _contribute(monkeypatch, capsys, bad)
        assert rc == 2 and SECRET not in out
    assert store.all_drafts() == []
    assert secrets.scan_payload({"proposals": [{"proposal_id": SECRET}]})
    assert secrets.scan_payload({"evidence": [{"evidence_id": "e1", "source": {"source_id": SECRET}}]})
    assert secrets.scan_payload(bootstrap.build_body(_profile())[0]) == []

    rc, _out = _queue(monkeypatch, capsys, _profile())
    assert rc == 0
    [d] = store.all_drafts()
    d["contribute_context"]["proposals"][0]["proposal_id"] = SECRET     # changed on disk after queueing
    d["approval"] = {"content_hash": store.audience_hash(d["contribute_context"], []), "by": "member",
                     "member_words": "yes", "audience_group_ids": [], "api_origin": "x", "token_fp": "y"}
    d["state"] = "approved"
    store.save(d)
    send.send_due()
    assert store.load(d["draft_id"])["state"] == "blocked"


# ---------------------------------------------------------------------------------------- 4. capitalisation


def test_CG_25_off_folder_holds_under_another_capitalisation(env, monkeypatch, touched, capsys):  # noqa: F811
    """CG-25 (review 4): on a case-insensitive volume, a folder switched off as `~/code/client-work` is off as
    `~/Code/CLIENT-WORK` too, and the scan (which walks `~/Code`) never opens the repository inside it."""
    code = os.path.join(env.home, "Code")
    inner = _repo(os.path.join(code, "client-work", "inner"), "# CLIENT PROJECT\n")
    other = os.path.join(env.home, "code", "CLIENT-WORK")
    if not os.path.exists(other) or not os.path.samefile(other, os.path.join(code, "client-work")):
        pytest.skip("this volume is case-sensitive")
    _off(os.path.join(env.home, "code", "client-work"))
    assert policy.decide(inner) == "off"
    assert policy.decide(os.path.join(env.home, "CODE", "Client-Work", "inner", "README.md")) == "off"
    assert policy.decide(os.path.join(code, "client-work-copy")) == "on"
    _repo(os.path.join(code, "open-tool"))
    monkeypatch.chdir(env.home)
    touched.clear()
    doc = _scan(capsys)
    assert [r["name"] for r in doc["repos"]] == ["open-tool"]
    assert "CLIENT" not in json.dumps(doc)
    assert _below(touched, os.path.join(code, "client-work")) == []


# ---------------------------------------------------------------------------------------- 5. linked worktree


def test_CG_25_linked_worktree_into_off_checkout_is_not_opened(env, monkeypatch, touched, capsys):  # noqa: F811
    """CG-25 (review 5): a linked worktree in an on folder whose main checkout is off, and a repository whose `.git`
    is a link into an off checkout: the scan lists them but never opens, stat-s or runs `git` on anything inside the
    off checkout (no remote, no commit months from it)."""
    code = os.path.join(env.home, "Code")
    off_root = os.path.join(env.home, "client")
    main = _repo(os.path.join(off_root, "main"), "# CLIENT MAIN\n", "https://github.com/client/main.git", commit=True)
    _git(main, "worktree", "add", "-q", os.path.join(code, "wt"))
    linked = os.path.join(code, "linked")
    os.makedirs(linked)
    os.symlink(os.path.join(main, ".git"), os.path.join(linked, ".git"))
    _off(off_root)
    monkeypatch.chdir(env.home)
    touched.clear()
    doc = _scan(capsys)
    assert _below(touched, off_root) == []
    by = {r["name"]: r for r in doc["repos"]}
    assert sorted(by) == ["linked", "wt"]
    for name in ("wt", "linked"):
        assert by[name]["remote"] is None and by[name]["first_commit"] is None
    assert "client/main" not in json.dumps(doc)
    assert policy.project_key(os.path.join(code, "wt")) is not None      # the key never needs the off metadata
    assert _below(touched, off_root) == []


# ---------------------------------------------------------------------------------------- 6. off after scan


def test_CG_25_folder_switched_off_after_scan_stops_the_profile(world, env, monkeypatch, touched,
                                                                  capsys):  # noqa: F811
    """CG-25 (review 6): the profile draft keeps the scanned repositories as its sources; a repository switched off
    after the scan stops `bootstrap queue`, and one switched off after queueing stops approval and sending (never the
    home folder in their place). A `--input` file in an off folder is never opened."""
    repo = _repo(os.path.join(env.home, "Code", "open-tool"))
    _scan(capsys)
    rc, out = _queue(monkeypatch, capsys, _profile(), "--channels", "alpha")
    assert rc == 0, out
    [d] = store.all_drafts()
    assert d["source_cwds"] == [os.path.realpath(repo)]
    ref = re.search(r"paddock outbox approve (\S+@[0-9a-f]{8}) --channels alpha", out).group(1)
    policy.set_off_folders([repo])
    capsys.readouterr()
    assert cli.main(["outbox", "approve", ref, "--channels", "alpha", "--said", "Yes, share it with alpha"]) == 1
    assert world.contribution_posts() == []
    d["approval"] = {"content_hash": store.audience_hash(d["contribute_context"], []), "by": "member",
                     "member_words": "yes", "audience_group_ids": [], "api_origin": "x", "token_fp": "y"}
    d["state"] = "approved"
    store.save(d)
    send.send_due()
    assert store.load(d["draft_id"])["reason"] == "project_off" and world.contribution_posts() == []

    rc, out = _queue(monkeypatch, capsys, _profile(post={"body": "Another version."}))
    assert rc == 2 and "nothing was queued" in out.lower()
    assert [x for x in store.all_drafts() if x["state"] == "pending"] == []

    off_dir = os.path.join(env.home, "private-notes")
    os.makedirs(off_dir)
    secret_file = os.path.join(off_dir, "profile.json")
    Path(secret_file).write_text(json.dumps(_profile()))
    policy.set_on_folder(repo)
    policy.set_off_folders([off_dir])
    touched.clear()
    capsys.readouterr()
    assert cli.main(["bootstrap", "queue", "--input", secret_file]) == 2
    assert "nothing was queued" in capsys.readouterr().out.lower()
    assert os.path.realpath(secret_file) not in touched
    assert [x for x in store.all_drafts() if x["state"] == "pending"] == []


# ---------------------------------------------------------------------------------------- 7. contribute kind


def test_CG_25_contribute_refuses_a_bootstrap_body(env, monkeypatch, capsys):  # noqa: F811
    """CG-25 (review 7): a `kind: "bootstrap"` body given to `paddock contribute` queues nothing and points at
    `paddock bootstrap queue` (so a profile never loses its approval rules)."""
    monkeypatch.chdir(env.project)
    body, _ = bootstrap.build_body(_profile())
    rc, out = _contribute(monkeypatch, capsys, body)
    assert rc == 2 and "bootstrap queue" in out
    assert store.all_drafts() == []


# ---------------------------------------------------------------------------------------- 8. #channel in words


def test_CG_25_words_naming_another_channel_approve_nothing(world, env, monkeypatch, capsys):  # noqa: F811
    """CG-25 (review 8): `--channels beta --said "Only share this with #alpha"` approves and sends nothing; words that
    name only the chosen channels (or none) still approve."""
    rc, out = _queue(monkeypatch, capsys, _profile(), "--channels", "beta")
    assert rc == 0, out
    ref = re.search(r"paddock outbox approve (\S+@[0-9a-f]{8}) --channels beta", out).group(1)
    capsys.readouterr()
    assert cli.main(["outbox", "approve", ref, "--channels", "beta", "--said", "Only share this with #alpha"]) == 2
    assert "#alpha" in capsys.readouterr().out
    assert world.contribution_posts() == [] and store.all_drafts()[0]["state"] == "pending"
    assert cli.main(["outbox", "approve", ref, "--channels", "beta", "--said", "Yes, share it with #beta"]) == 0
    [post] = world.contribution_posts()
    assert post["body"]["audience_group_ids"] == [world.g.groups["beta"]["group_id"]]
