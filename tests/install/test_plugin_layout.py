"""M4-16: the Claude Code plugin and the Gemini CLI extension sit at the top of the plugin repository (this folder) in
the official layouts, and their skill and hooks call the plain `paddock` command through the plugin's own launcher,
with no install-time placeholder.

Layouts followed (official docs, read 2026-12-02): code.claude.com/docs/en/plugins/marketplace-reference
(`.claude-plugin/marketplace.json` at the marketplace root, `name`/`owner`/`plugins` required, relative sources start
with `./`), code.claude.com/docs/en/plugins/manifest-reference ("Standard layout": `.claude-plugin/plugin.json`,
`skills/<name>/SKILL.md`, `hooks/hooks.json`, `bin/` on the Bash tool's PATH; `${CLAUDE_PLUGIN_ROOT}` in hook
`command`/`args`, exec form with `args`), the anthropics/claude-plugins-official repository (`plugins/<name>/`), and
geminicli.com/docs/extensions/releasing + /reference (`gemini-extension.json` at the repository root, hooks in
`hooks/hooks.json`, `${extensionPath}`)."""
import json
import os
import pathlib
import subprocess
import tomllib

from paddock_member import __version__
from paddock_member.install import setup_hooks

ROOT = pathlib.Path(__file__).resolve().parents[2]
PLUGIN = ROOT / "plugins" / "paddock"
LAUNCHER = PLUGIN / "bin" / "paddock"
CLAUDE_EVENTS = {"SessionStart", "UserPromptSubmit", "Stop", "SessionEnd", "PreCompact"}   # UserPromptSubmit: M4-27


def _shipped_files():
    for top in (ROOT / ".claude-plugin", PLUGIN, ROOT / "hooks"):
        yield from (p for p in top.rglob("*") if p.is_file())
    yield ROOT / "gemini-extension.json"


def test_marketplace_and_plugin_at_repo_root():
    """M4-16: marketplace at the repository root lists `paddock` from ./plugins/paddock; the plugin, the extension,
    the package and the release tag carry one version; nothing is left in the package's old templates folder."""
    mkt = json.loads((ROOT / ".claude-plugin" / "marketplace.json").read_text())
    assert {"name", "owner", "plugins"} <= set(mkt) and mkt["owner"]["name"]
    assert mkt["name"] == setup_hooks.MARKETPLACE
    assert [(p["name"], p["source"]) for p in mkt["plugins"]] == [(setup_hooks.TAG, "./plugins/paddock")]
    plugin = json.loads((PLUGIN / ".claude-plugin" / "plugin.json").read_text())
    assert plugin["name"] == setup_hooks.TAG
    assert (PLUGIN / "skills" / "paddock" / "SKILL.md").is_file() and (PLUGIN / "hooks" / "hooks.json").is_file()
    assert LAUNCHER.is_file() and os.access(LAUNCHER, os.X_OK)
    ext = json.loads((ROOT / "gemini-extension.json").read_text())
    assert ext["name"] == setup_hooks.TAG
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    assert plugin["version"] == ext["version"] == project["version"] == __version__
    repo, tag = setup_hooks.release()
    assert repo == project["urls"]["Repository"] and tag == f"v{__version__}"
    assert setup_hooks.github_slug(repo).count("/") == 1
    assert not (ROOT / "src" / "paddock_member" / "templates").exists() or \
        not any(p.is_file() for p in (ROOT / "src" / "paddock_member" / "templates").rglob("*"))


def test_skill_and_hooks_reference_paddock_command_without_placeholders():
    """M4-16: no `@@...@@` placeholder anywhere in what ships; every Claude Code hook is the exec-form launcher
    `${CLAUDE_PLUGIN_ROOT}/bin/paddock hook claude_code <event>`; the Gemini extension hook runs the same launcher from
    `${extensionPath}`; the skill names commands as plain `paddock ...`."""
    for f in _shipped_files():
        assert "@@" not in f.read_text(encoding="utf-8"), f
    hooks = json.loads((PLUGIN / "hooks" / "hooks.json").read_text())["hooks"]
    assert set(hooks) == CLAUDE_EVENTS
    for event, groups in hooks.items():
        entries = [h for g in groups for h in g["hooks"]]
        assert entries == [{"type": "command", "command": "${CLAUDE_PLUGIN_ROOT}/bin/paddock",
                            "args": ["hook", "claude_code", event], "timeout": entries[0]["timeout"]}]
    gem = json.loads((ROOT / "hooks" / "hooks.json").read_text())["hooks"]
    assert [h["command"] for g in gem["SessionStart"] for h in g["hooks"]] == \
        ['"${extensionPath}/plugins/paddock/bin/paddock" hook gemini_cli SessionStart']
    skill = (PLUGIN / "skills" / "paddock" / "SKILL.md").read_text(encoding="utf-8")
    assert "`paddock outbox approve`" in skill and "`bin/paddock`" in skill


def _fake_cli(folder: pathlib.Path, tag: str) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    exe = folder / "paddock"
    exe.write_text(f'#!/bin/sh\necho "{tag} $*"\n')
    exe.chmod(0o755)


def _run(env: dict, *args: str) -> subprocess.CompletedProcess:
    base = {"PATH": "/usr/bin:/bin"}
    base.update(env)
    return subprocess.run([str(LAUNCHER), *args], env=base, capture_output=True, text=True, timeout=10)


def test_M4_16_launcher_finds_the_uv_tool_cli_and_never_itself(tmp_path):
    """M4-16 (member-agent §1 `bin/paddock`): the launcher runs the CLI in uv's tool folder (UV_TOOL_BIN_DIR first,
    then ~/.local/bin), passes every argument through, falls back to another `paddock` on PATH, skips its own folder
    on PATH (no loop), and without an installed CLI exits 127 with a message on stderr."""
    home = tmp_path / "home"
    _fake_cli(home / ".local" / "bin", "local")
    _fake_cli(tmp_path / "uvbin", "uvbin")
    _fake_cli(tmp_path / "on path", "onpath")
    own = str(LAUNCHER.parent)
    cp = _run({"HOME": str(home), "PATH": f"{own}:/usr/bin:/bin"}, "hook", "claude_code", "Stop")
    assert (cp.returncode, cp.stdout) == (0, "local hook claude_code Stop\n")
    cp = _run({"HOME": str(home), "UV_TOOL_BIN_DIR": str(tmp_path / "uvbin")}, "outbox", "approve", "a b@12345678")
    assert cp.stdout == "uvbin outbox approve a b@12345678\n"
    cp = _run({"HOME": str(tmp_path / "nobody"), "PATH": f"{own}:{tmp_path / 'on path'}:/usr/bin:/bin"}, "me")
    assert cp.stdout == "onpath me\n"
    cp = _run({"HOME": str(tmp_path / "nobody"), "PATH": f"{own}:/usr/bin:/bin"}, "doctor")
    assert cp.returncode == 127 and cp.stdout == "" and "not installed" in cp.stderr
