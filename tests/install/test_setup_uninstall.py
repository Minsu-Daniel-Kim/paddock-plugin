"""MBR-05: `paddock setup` shows the diff for the four agents, backs up and merges after approval, and `paddock
uninstall` takes out only our entries; the company-folder answer lands in projects.json. P-1b setup tests ported."""
import json
import os
import stat

import pytest

from paddock_member import cli
from paddock_member import config as member_config
from paddock_member.collector import config
from paddock_member.install import setup_hooks
from paddock_member.local import policy

FILES = ("/.codex/hooks.json", "/.gemini/settings.json", "/.gemini/config/hooks.json",
         "/Library/Application Support/orca/codex-accounts/a1/home/hooks.json")


@pytest.fixture
def home(env, monkeypatch):
    """Existing settings of the four agents (with the member's own entries), and fake `claude`, `gemini` and
    `paddock` executables on PATH that record their arguments (the real CLIs are never run in tests)."""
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
    for name, body in (("claude", f'echo "claude $*" >> "{log}"'), ("gemini", f'echo "gemini $*" >> "{log}"'),
                       ("paddock", 'echo "paddock-member 0.1.0"')):
        p = os.path.join(bindir, name)
        with open(p, "w") as f:
            f.write(f"#!/bin/sh\n{body}\n")
        os.chmod(p, os.stat(p).st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", bindir + os.pathsep + os.environ["PATH"])
    env.bin = os.path.join(bindir, "paddock")
    env.calls = lambda: open(log).read().splitlines() if os.path.exists(log) else []
    return env


def snapshot(h):
    return {p: (open(h + p).read() if os.path.exists(h + p) else None) for p in FILES}


def test_MBR_05_four_agents_diff_backup_restore(home, capsys):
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
    assert '"sharing": "off"' in out and "ask_before_send" in out and "적용하지 않았어요" in out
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
    assert setup_hooks.plan(config.Settings(), home.bin)["changes"] == []  # running setup again adds nothing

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


def test_M4_16_setup_replaces_the_v0_1_0_local_marketplace_and_linked_extension(home):
    """M4-16: a Claude config dir that still declares v0.1.0's local marketplace gets it uninstalled and removed before
    the repository marketplace is added (otherwise the plugin would run twice); an existing Gemini extension is
    uninstalled before the install (`gemini extensions install` refuses an installed name). Uninstall removes both."""
    h = home.home
    json.dump({"enabledPlugins": {"paddock@paddock-nitro": True},
               "extraKnownMarketplaces": {"paddock-nitro": {"source": {"source": "directory", "path": "/x"}}}},
              open(os.path.join(h, ".claude", "settings.json"), "w"))
    os.makedirs(os.path.join(h, ".gemini", "extensions", "paddock"))
    argv = [" ".join(c["argv"]) for c in setup_hooks.plan(config.Settings(), home.bin)["commands"]]
    old = ["claude plugin uninstall paddock@paddock-nitro --scope user", "claude plugin marketplace remove paddock-nitro"]
    add = next(i for i, a in enumerate(argv) if a.startswith("claude plugin marketplace add "))
    assert argv[:add] == old
    gem = next(i for i, a in enumerate(argv) if a.startswith("gemini extensions install "))
    assert argv[gem - 1] == "gemini extensions uninstall paddock"
    gone = [" ".join(c["argv"]) for c in setup_hooks.plan(config.Settings(), home.bin, remove=True)["commands"]]
    assert set(old) <= set(gone) and f"claude plugin uninstall {setup_hooks.PLUGIN_ID} --scope user" in gone


def test_setup_starts_with_login_and_stops_without_it(home, capsys):
    """M4-12 install flow: `setup` runs `paddock login` (M4-11) first when the notice was not accepted; when login
    does not succeed (here: no terminal) nothing is installed."""
    home.auth.notice = None
    before = snapshot(home.home)
    assert cli.main(["setup", "--apply", "--off-folder", home.home]) != 0
    assert home.auth.logins == 1 and "로그인하지 않아 설치를 멈췄어요" in capsys.readouterr().out
    assert snapshot(home.home) == before and not os.path.exists(member_config.config_path()) and home.calls() == []


def test_setup_ends_with_doctor(home, capsys):
    assert cli.main(["setup", "--apply", "--off-folder", os.path.join(home.home, "work")]) == 0
    out = capsys.readouterr().out
    assert home.auth.logins == 0 and "안내 동의: v1 동의함" in out and "스위치: auto_collect=on ask_before_send=on" in out


def test_setup_refuses_an_executable_that_is_not_this_package(home, capsys, tmp_path):
    other = tmp_path / "server-paddock"
    other.write_text("#!/bin/sh\necho 'Usage: paddock [OPTIONS] COMMAND'\n")
    other.chmod(0o755)
    assert cli.main(["setup", "--apply", "--bin", str(other), "--off-folder", home.home]) == 2
    assert not os.path.exists(member_config.config_path())


def test_non_json_settings_file_is_left_alone(home):
    open(home.home + "/.gemini/settings.json", "w").write("// comments\n{")
    p = setup_hooks.plan(config.Settings(), home.bin)
    assert any("not valid JSON" in n for n in p["notes"])
    assert all(c["path"] != home.home + "/.gemini/settings.json" for c in p["changes"])


def test_unreadable_policy_file_is_left_alone(home):
    os.makedirs(os.path.dirname(member_config.policies_path()))
    open(member_config.policies_path(), "w").write("{broken")
    p = setup_hooks.plan(config.Settings(), home.bin, off_folders=[home.home])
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
