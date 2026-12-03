"""MBR-05: `paddock setup` shows the diff for the four agents, backs up and merges after approval, and `paddock
uninstall` takes out only our entries; the company-folder answer lands in projects.json. P-1b setup tests ported."""
import contextlib
import json
import os
import stat
import sys

import pytest

from paddock_member import cli
from paddock_member import config as member_config
from paddock_member.install import setup_hooks
from paddock_member.local import policy

FILES = ("/.codex/hooks.json", "/.gemini/settings.json", "/.gemini/config/hooks.json",
         "/Library/Application Support/orca/codex-accounts/a1/home/hooks.json")


@pytest.fixture
def home(env, monkeypatch):
    """Existing settings of the four agents (with the member's own entries), and fake `claude`, `gemini` and
    executables on PATH that record their arguments (the real CLIs are never run in tests), and `paddock` on PATH as a link to this install's own executable."""
    h = env.home
    os.makedirs(os.path.join(h, ".codex"))
    json.dump({"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "other-tool notify"}]}]}},
              open(os.path.join(h, ".codex", "hooks.json"), "w"))
    os.makedirs(os.path.join(h, "Library", "Application Support", "orca", "codex-accounts", "a1", "home", "sessions"))
    os.makedirs(os.path.join(h, ".gemini", "config"))
    json.dump({"theme": "dark", "hooks": {"AfterAgent": [{"hooks": [{"name": "theirs", "type": "command",
                                                                    "command": "x"}]}]}},
              open(os.path.join(h, ".gemini", "settings.json"), "w"))
    open(os.path.join(h, ".gemini", "config", "hooks.json"), "w").close()            # observed: empty file
    os.makedirs(os.path.join(h, ".claude"))
    bindir = os.path.join(env.tmp, "bin")
    os.makedirs(bindir)
    log = os.path.join(env.tmp, "calls.log")
    for name, body in (("claude", f'echo "claude $*" >> "{log}"'), ("gemini", f'echo "gemini $*" >> "{log}"')):
        p = os.path.join(bindir, name)
        with open(p, "w") as f:
            f.write(f"#!/bin/sh\n{body}\n")
        os.chmod(p, os.stat(p).st_mode | stat.S_IEXEC)
    # `paddock` on PATH is this install's own executable under another name (as uv links ~/.local/bin/paddock).
    os.symlink(os.path.join(os.path.dirname(sys.executable), "paddock"), os.path.join(bindir, "paddock"))
    monkeypatch.setenv("PATH", bindir + os.pathsep + os.environ["PATH"])
    env.bin = os.path.join(bindir, "paddock")
    env.calls = lambda: open(log).read().splitlines() if os.path.exists(log) else []
    return env


def snapshot(h):
    return {p: (open(h + p).read() if os.path.exists(h + p) else None) for p in FILES}


def test_MBR_05_four_agents_diff_backup_restore(home, capsys, member_terminal):
    """MBR-05: setup without approval changes nothing and prints every diff; with approval it backs up, merges our
    entries for the four agents and writes the company-folder answer to projects.json; the member then adds an entry
    of their own; uninstall leaves every file as before except that member entry."""
    h = home.home
    before = snapshot(h)
    work = os.path.join(h, "work")
    os.makedirs(work)
    assert cli.main(["setup", "--off-folder", work]) == 0                  # no terminal: shown, not applied
    out = capsys.readouterr().out
    assert f'"command": "{home.bin} hook codex Stop"' in out and "paddock-member-AfterAgent" in out
    assert '"paddock-member": {' in out and f"claude plugin install {setup_hooks.PLUGIN_ID}" in out
    assert '"sharing": "off"' in out and "ask_before_send" in out and "Not applied" in out
    assert snapshot(h) == before and not os.path.exists(member_config.config_path()) and home.calls() == []

    assert cli.main(["setup", "--apply", "--off-folder", work]) == 0
    codex = json.load(open(h + "/.codex/hooks.json"))
    assert [x["command"] for g in codex["hooks"]["Stop"] for x in g["hooks"]] == ["other-tool notify",
                                                                                f"{home.bin} hook codex Stop"]
    assert os.path.exists(h + FILES[3])                                    # every CODEX_HOME found
    gem = json.load(open(h + "/.gemini/settings.json"))
    assert gem["theme"] == "dark" and len(gem["hooks"]["AfterAgent"]) == 2
    agy = json.load(open(h + "/.gemini/config/hooks.json"))
    assert agy["paddock-member"]["Stop"][0]["command"] == f"{home.bin} hook antigravity Stop"
    calls = home.calls()
    repo, tag = setup_hooks.release()                                     # M4-16: from the plugin repository
    assert calls.index(f"claude plugin marketplace add {setup_hooks.github_slug(repo)}@{tag} --scope user") \
        < calls.index(f"claude plugin install {setup_hooks.PLUGIN_ID} --scope user --config auto_collect=true "
                      "--config ask_before_send=true") \
        < calls.index(f"claude plugin update {setup_hooks.PLUGIN_ID} --scope user")
    assert f"gemini extensions install {repo} --ref {tag} --consent --skip-settings" in calls
    assert len(os.listdir(os.path.join(member_config.paddock_dir(), "backups"))) == 1
    doc = json.load(open(member_config.policies_path()))
    assert doc["schema"] == 1 and [(e["root"], e["sharing"]) for e in doc["projects"]] == [(work, "off")]
    assert doc["projects"][0]["project_key"] == policy.project_key(work)
    assert policy.decide(os.path.join(work, "client", "repo")) == "off"
    assert oct(os.stat(member_config.policies_path()).st_mode & 0o777) == "0o600"
    assert not os.path.exists(os.path.join(member_config.paddock_dir(), "integrations"))   # nothing generated locally
    assert setup_hooks.plan(home.bin)["changes"] == []  # running setup again adds nothing

    g = json.load(open(h + "/.gemini/settings.json"))                      # the member adds something of their own
    g["newKey"] = 1
    g["hooks"]["SessionEnd"].append({"hooks": [{"name": "mine", "type": "command", "command": "my-tool"}]})
    json.dump(g, open(h + "/.gemini/settings.json", "w"))
    assert cli.main(["uninstall", "--apply"]) == 0
    after = snapshot(h)
    for k in FILES:
        if k == "/.gemini/settings.json":
            expected = json.loads(before[k])
            expected["newKey"] = 1
            expected["hooks"]["SessionEnd"] = [{"hooks": [{"name": "mine", "type": "command", "command": "my-tool"}]}]
            assert json.loads(after[k]) == expected
        elif before[k] is None:
            assert after[k] is None or json.loads(after[k]) == {}
        elif before[k] == "":
            assert json.loads(after[k]) == {}
        else:
            assert json.loads(after[k]) == json.loads(before[k])
    assert f"claude plugin uninstall {setup_hooks.PLUGIN_ID} --scope user" in home.calls()
    assert f"claude plugin marketplace remove {setup_hooks.MARKETPLACE}" in home.calls()
    assert any(c.startswith("gemini extensions uninstall paddock") for c in home.calls())
    assert json.load(open(member_config.policies_path()))["projects"]          # the member's answer stays


OTHER_PLUGIN = "paddock@old-local-copy"          # a `paddock` plugin from some other marketplace (synthetic name)
WORDS = "응, 그 계획대로 설치해 줘."


def _with_other_plugin(h: str) -> None:
    json.dump({"enabledPlugins": {OTHER_PLUGIN: True, "other-tool@old-local-copy": True},
               "extraKnownMarketplaces": {"old-local-copy": {"source": {"source": "directory", "path": "/x"}}}},
              open(os.path.join(h, ".claude", "settings.json"), "w"))


def _write(path: str, doc: dict) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    json.dump(doc, open(path, "w"))


def _one_line(out: str) -> str:
    lines = [line for line in out.splitlines() if line.strip()]
    assert len(lines) == 1, lines
    return lines[0]


@pytest.mark.parametrize("argv", [["setup", "--apply"], ["setup", "--plan"], ["setup", "--plan", "--format", "json"],
                                  ["setup", "--plan-digest", "0" * 16, "--said", WORDS], ["setup"]])
def test_GRP_23_setup_stops_on_another_paddock_plugin(home, capsys, monkeypatch, member_terminal, argv):
    """GRP-23, ADR-023 [023.2]: when a Claude config dir declares a `paddock` plugin from another marketplace, every way
    of running setup stops with one line that names that plugin and the one command that uninstalls exactly it (never
    a marketplace removal), and changes nothing (no file, no command, no backup)."""
    h = home.home
    _with_other_plugin(h)
    work = os.path.join(h, "work")
    before = snapshot(h)
    settings = open(os.path.join(h, ".claude", "settings.json")).read()
    if "--said" in argv:
        monkeypatch.setenv("CLAUDECODE", "1")                         # the member's agent applies with their words
    assert cli.main([*argv, "--off-folder", work]) == 2
    out = capsys.readouterr().out
    if "json" in argv:
        out = json.loads(out)["stopped"]
    line = _one_line(out)
    assert OTHER_PLUGIN in line and f"claude plugin uninstall {OTHER_PLUGIN} --scope user" in line
    assert "marketplace remove" not in line and "paddock setup" in line
    assert snapshot(h) == before and open(os.path.join(h, ".claude", "settings.json")).read() == settings
    assert home.calls() == [] and not os.path.exists(member_config.config_path())
    assert not os.path.exists(os.path.join(member_config.paddock_dir(), "backups"))


def test_GRP_23_plain_setup_reads_no_agent_settings_before_login(home, capsys, monkeypatch, member_terminal):
    """GRP-23 (review P0-1): a plain `paddock setup` on a Mac without the notice consent and login reads no agent's
    settings (no Claude config dir is even listed, so no foreign-plugin line) before the login; when the login does not
    succeed it stops there."""
    _with_other_plugin(home.home)
    home.auth.notice = None
    listed: list[int] = []
    real = setup_hooks.claude_config_dirs
    monkeypatch.setattr(setup_hooks, "claude_config_dirs", lambda: listed.append(1) or real())
    assert cli.main(["setup", "--off-folder", home.home]) != 0
    out = capsys.readouterr().out
    assert home.auth.logins == 1 and listed == [] and OTHER_PLUGIN not in out


def test_GRP_23_project_scope_install_is_found(home, capsys, member_terminal):
    """GRP-23 (review P1): a `paddock` plugin of another marketplace installed only at project scope
    (`plugins/installed_plugins.json`) stops setup too, and the line names the project-scope uninstall in that
    folder."""
    proj = os.path.join(home.home, "proj")
    _write(os.path.join(home.home, ".claude", "plugins", "installed_plugins.json"),
           {"version": 2, "plugins": {OTHER_PLUGIN: [{"scope": "project", "projectPath": proj}]}})
    assert cli.main(["setup", "--apply", "--off-folder", home.home]) == 2
    line = _one_line(capsys.readouterr().out)
    assert f"cd {proj} && " in line and f"claude plugin uninstall {OTHER_PLUGIN} --scope project" in line
    assert home.calls() == []


@pytest.mark.parametrize("source", [{"source": "directory", "path": "/somewhere/else"},
                                    {"source": "github", "repo": "someone-else/paddock-plugin"}])
def test_GRP_23_marketplace_named_like_ours_from_another_source(home, capsys, member_terminal, source):
    """GRP-23 (review P1): ours is identified by the marketplace source (this CLI's repository), not by its name. A
    marketplace called `paddock` from anywhere else stops setup (it would be re-pointed) with no removal command, and
    uninstall leaves it alone."""
    _write(os.path.join(home.home, ".claude", "plugins", "known_marketplaces.json"), {"paddock": {"source": source}})
    assert cli.main(["setup", "--apply", "--off-folder", home.home]) == 2
    line = _one_line(capsys.readouterr().out)
    assert "marketplace" in line and "claude plugin" not in line and home.calls() == []
    gone = [" ".join(c["argv"]) for c in setup_hooks.plan(home.bin, remove=True)["commands"]]
    assert not any(c.startswith("claude ") for c in gone)


def test_GRP_23_our_own_marketplace_is_not_foreign(home):
    """GRP-23: a `paddock` marketplace from this CLI's own repository (any ref, any letter case), as
    `claude plugin marketplace add <owner>/<repo>@<ref>` records it, is ours: no stop."""
    repo, _tag = setup_hooks.release()
    slug = setup_hooks.github_slug(repo)
    _write(os.path.join(home.home, ".claude", "plugins", "known_marketplaces.json"),
           {"paddock": {"source": {"source": "github", "repo": slug.upper(), "ref": "v0.0.1"}}})
    _write(os.path.join(home.home, ".claude", "settings.json"), {"enabledPlugins": {setup_hooks.PLUGIN_ID: True}})
    assert setup_hooks.foreign_stop() is None


def test_GRP_23_plugin_appearing_while_waiting_for_the_lock_stops_the_apply(home, capsys, monkeypatch):
    """GRP-23 (review P1): the check runs again under the setup lock. A foreign plugin that appears after the member
    saw the plan (here: while the apply waits for the lock) stops the apply with nothing changed."""
    from paddock_member.install import commands
    monkeypatch.setenv("CLAUDECODE", "1")
    work = os.path.join(home.home, "work")
    assert cli.main(["setup", "--plan", "--format", "json", "--off-folder", work]) == 0
    digest = json.loads(capsys.readouterr().out)["plan_digest"]
    real_lock = commands.setup_lock

    @contextlib.contextmanager
    def lock_then_change():
        with real_lock():
            _with_other_plugin(home.home)
            yield
    monkeypatch.setattr(commands, "setup_lock", lock_then_change)
    before = snapshot(home.home)
    assert cli.main(["setup", "--plan-digest", digest, "--off-folder", work, "--said", WORDS]) == 2
    assert OTHER_PLUGIN in capsys.readouterr().out
    assert snapshot(home.home) == before and home.calls() == []
    assert not os.path.exists(commands.setup_consent_path())


def test_023_2_uninstall_touches_only_our_plugin(home):
    """ADR-023 [023.2]: uninstall removes our plugin and marketplace only; another marketplace's `paddock` plugin is
    the member's to remove (setup's stop line names the command)."""
    _with_other_plugin(home.home)
    gone = [" ".join(c["argv"]) for c in setup_hooks.plan(home.bin, remove=True)["commands"]]
    assert f"claude plugin uninstall {setup_hooks.PLUGIN_ID} --scope user" in gone
    assert f"claude plugin marketplace remove {setup_hooks.MARKETPLACE}" in gone
    assert not any("old-local-copy" in c for c in gone)


def test_M4_16_existing_gemini_extension_is_uninstalled_before_install(home):
    """M4-16: an existing Gemini extension is uninstalled before the install (`gemini extensions install` refuses an
    installed name); the Claude Code marketplace is added first thing for our own plugin."""
    os.makedirs(os.path.join(home.home, ".gemini", "extensions", "paddock"))
    argv = [" ".join(c["argv"]) for c in setup_hooks.plan(home.bin)["commands"]]
    assert argv[0].startswith("claude plugin marketplace add ")
    gem = next(i for i, a in enumerate(argv) if a.startswith("gemini extensions install "))
    assert argv[gem - 1] == "gemini extensions uninstall paddock"


def test_setup_starts_with_login_and_stops_without_it(home, capsys, member_terminal):
    """M4-12 install flow: `setup` runs `paddock login` (M4-11) first when the notice was not accepted; when login
    does not succeed (here: no terminal) nothing is installed."""
    home.auth.notice = None
    before = snapshot(home.home)
    assert cli.main(["setup", "--apply", "--off-folder", home.home]) != 0
    assert home.auth.logins == 1 and "Not logged in, so setup stopped" in capsys.readouterr().out
    assert snapshot(home.home) == before and not os.path.exists(member_config.config_path()) and home.calls() == []


def test_setup_ends_with_doctor(home, capsys, member_terminal):
    assert cli.main(["setup", "--apply", "--off-folder", os.path.join(home.home, "work")]) == 0
    out = capsys.readouterr().out
    assert home.auth.logins == 0 and "\nLogin: " in out and "Collecting: on · Ask before sharing: on" in out


def test_setup_refuses_an_executable_that_is_not_this_package(home, capsys, tmp_path):
    other = tmp_path / "server-paddock"
    other.write_text("#!/bin/sh\necho 'Usage: paddock [OPTIONS] COMMAND'\n")
    other.chmod(0o755)
    assert cli.main(["setup", "--apply", "--bin", str(other), "--off-folder", home.home]) == 2
    assert not os.path.exists(member_config.config_path())


def test_non_json_settings_file_is_left_alone(home):
    open(home.home + "/.gemini/settings.json", "w").write("// comments\n{")
    p = setup_hooks.plan(home.bin)
    assert any("not valid JSON" in n for n in p["notes"])
    assert all(c["path"] != home.home + "/.gemini/settings.json" for c in p["changes"])


def test_unreadable_policy_file_is_left_alone(home):
    os.makedirs(os.path.dirname(member_config.policies_path()))
    open(member_config.policies_path(), "w").write("{broken")
    p = setup_hooks.plan(home.bin, off_folders=[home.home])
    assert any("projects.json" in n for n in p["notes"])
    assert all(c["kind"] != "paddock_policy" for c in p["changes"])


def test_uninstall_keeps_a_members_hook_placed_in_our_group_and_their_own_paddock_tools():
    doc = setup_hooks.merge_codex({}, "/opt/paddock/bin/paddock")
    doc["hooks"]["Stop"][-1]["hooks"].append({"type": "command", "command": "/usr/local/bin/my-own-hook"})
    doc["hooks"]["Stop"].append({"hooks": [{"type": "command", "command": "/usr/local/bin/paddock-notes sync"}]})
    after = setup_hooks.remove_ours("codex", doc)
    assert after["hooks"]["Stop"] == [{"hooks": [{"type": "command", "command": "/usr/local/bin/my-own-hook"}]},
                                      {"hooks": [{"type": "command", "command": "/usr/local/bin/paddock-notes sync"}]}]


def test_hook_command_quotes_a_path_with_spaces():
    cmd = setup_hooks.hook_cmd("/Users/a b/.local/bin/paddock", "codex", "Stop")
    assert cmd == "'/Users/a b/.local/bin/paddock' hook codex Stop" and setup_hooks._is_ours({"command": cmd})


@pytest.mark.parametrize("argv", [["setup", "--apply"], ["setup", "--plan"]])
def test_GRP_23_setup_stops_on_a_foreign_ledger(home, capsys, member_terminal, argv):
    """GRP-23 (review P1): setup checks the collector ledger before planning and again before applying; a ledger this
    build does not read stops it with the one-line stop (set aside, never delete) and nothing changed, instead of
    installing hooks and reporting success."""
    from collector.test_ledger_format import assert_stop_line, write_foreign_ledger
    path = write_foreign_ledger("not_sqlite")
    before = snapshot(home.home)
    data = open(path, "rb").read()
    assert cli.main([*argv, "--off-folder", home.home]) == 2
    assert_stop_line(_one_line(capsys.readouterr().out), path)
    assert snapshot(home.home) == before and home.calls() == [] and open(path, "rb").read() == data
    assert not os.path.exists(member_config.config_path())


def test_MBR_11_planning_an_off_folder_never_reads_inside_it(home, monkeypatch):
    """MBR-11 (review P1): planning (and applying) a newly switched-off folder computes its key from the path only:
    nothing inside the folder (its `.git/config`) is opened, before or after the member agreed."""
    repo = os.path.join(home.home, "employer-repo")
    os.makedirs(os.path.join(repo, ".git"))
    with open(os.path.join(repo, ".git", "config"), "w") as f:
        f.write('[remote "origin"]\n\turl = git@github.com:sample-org/x.git\n')
    opened: list[str] = []
    real_open = open

    def watching_open(file, *a, **kw):
        if isinstance(file, (str, os.PathLike)) and os.path.realpath(file).startswith(os.path.realpath(repo) + os.sep):
            opened.append(str(file))
        return real_open(file, *a, **kw)
    monkeypatch.setattr("builtins.open", watching_open)
    p = setup_hooks.plan(home.bin, off_folders=[repo])
    change = next(c for c in p["changes"] if c["kind"] == "paddock_policy")
    [entry] = json.loads(change["after"])["projects"]
    assert entry["project_key"] == policy.path_key(repo) and opened == []
    policy.set_off_folders([os.path.join(home.home, "employer-repo")])
    assert opened == []
