"""The extraction CLIs run with fixed, locked-down arguments and a reduced environment (SECURITY.md, "What leaves
your Mac"). These are pure-function checks of `collector/extract.py`: the exact argv for each runner, the child
environment, and the Antigravity clean-up call. Every other collector test uses a fake runner, so this file is what
stops a safety flag from being dropped unnoticed. A change here is a change to what runs on members' machines."""
from __future__ import annotations

import json
import os
import subprocess

import pytest

from paddock_member.collector import config, extract

SCHEMA = {"type": "object", "properties": {"items": {"type": "array"}}}
PROMPT = "SYNTHETIC PROMPT: summarize a made-up session"


def test_extract_argv_and_env_are_locked_down(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    schema_json = json.dumps(SCHEMA)
    cwd = config.extract_cwd()

    # Claude Code: safe mode, no session saved, no user/project settings, no MCP servers, no slash commands, no tools.
    argv, stdin, out = extract.argv_for("claude", "haiku", SCHEMA, PROMPT, str(tmp_path))
    assert argv == ["claude", "-p", "--safe-mode", "--no-session-persistence", "--setting-sources", "",
                    "--strict-mcp-config", "--disable-slash-commands", "--tools", "", "--output-format", "json",
                    "--json-schema", schema_json, "--model", "haiku"]
    assert (stdin, out) == (PROMPT, None)

    # Codex: ephemeral, no user config or rules, hooks/plugins/apps disabled, read-only sandbox in the empty extraction
    # folder; the prompt on stdin ("-").
    argv, stdin, out = extract.argv_for("codex", "gpt-x", SCHEMA, PROMPT, str(tmp_path))
    schema_file, last = str(tmp_path / "schema.json"), str(tmp_path / "last.json")
    assert argv == ["codex", "exec", "--ephemeral", "--ignore-user-config", "--ignore-rules", "--disable", "hooks",
                    "--disable", "plugins", "--disable", "apps", "--skip-git-repo-check", "-s", "read-only",
                    "-C", cwd, "--output-schema", schema_file, "-o", last, "-m", "gpt-x", "-"]
    assert (stdin, out) == (PROMPT, last)
    assert json.loads((tmp_path / "schema.json").read_text()) == SCHEMA

    # Antigravity: plan mode (no edits, no commands), no slash commands; the prompt is the -p argument.
    argv, stdin, out = extract.argv_for("agy", None, SCHEMA, PROMPT, str(tmp_path))
    assert argv == ["agy", "-p", PROMPT, "--output-format", "json", "--json-schema", schema_json,
                    "--disable-slash-commands", "--mode", "plan"]
    assert (stdin, out) == (None, None)

    # Without a model no model flag is added; the prompt is never an argument for claude or codex.
    for runner in ("claude", "codex"):
        argv, stdin, _ = extract.argv_for(runner, None, SCHEMA, PROMPT, str(tmp_path))
        assert not {"--model", "-m"} & set(argv) and PROMPT not in argv and stdin == PROMPT
    with pytest.raises(extract.ExtractError) as e:
        extract.argv_for("gemini", None, SCHEMA, PROMPT, str(tmp_path))
    assert e.value.kind == "missing"

    # The child environment: only PATH, HOME, user, locale, temp dir, shell and terminal from the member's
    # environment, plus the recursion guard and Claude Code's prompt-history switch. Keys, tokens, plugin options and
    # launcher variables are not passed on.
    for k in list(os.environ):
        monkeypatch.delenv(k)
    kept = {"PATH": "/usr/bin:/bin", "HOME": str(tmp_path), "USER": "synthetic", "LOGNAME": "synthetic",
            "LANG": "en_US.UTF-8", "LC_ALL": "en_US.UTF-8", "LC_CTYPE": "UTF-8", "TMPDIR": str(tmp_path),
            "SHELL": "/bin/zsh", "TERM": "xterm-256color"}
    dropped = {"ANTHROPIC_API_KEY": "sk-ant-synthetic", "OPENAI_API_KEY": "sk-synthetic", "GEMINI_API_KEY": "synthetic",
               "GITHUB_TOKEN": "ghp_synthetic", "PADDOCK_API_URL": "http://127.0.0.1:1",
               "CLAUDE_PLUGIN_OPTION_AUTO_COLLECT": "true", "CLAUDE_CONFIG_DIR": "/elsewhere", "CODEX_HOME": "/elsewhere",
               "ORCA_WORKTREE": "synthetic", "CLAUDECODE": "1", "PYTHONPATH": "/synthetic", "SSH_AUTH_SOCK": "/tmp/x"}
    for k, v in {**kept, **dropped}.items():
        monkeypatch.setenv(k, v)
    guard = {"PADDOCK_COLLECTOR": "1", "CLAUDE_CODE_SKIP_PROMPT_HISTORY": "1"}
    assert config.EXTRACTOR_ENV == "PADDOCK_COLLECTOR"
    assert extract.child_env() == {**kept, **guard}     # the same for every runner

    # Antigravity keeps every `agy -p` conversation; exactly the one this extraction made is deleted, with agy's own
    # command, the same reduced environment and the extraction folder. Anything that is not a conversation id is
    # never passed to a command.
    calls = []

    def fake_run(argv, **kw):
        calls.append((argv, kw))
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr(extract.subprocess, "run", fake_run)
    for bad in (None, 7, "", "not-a-uuid", "--all", "0e4c2a8e-1b2c-4d5e-8f90-12345678abcd; rm -rf ~",
                "0E4C2A8E-1B2C-4D5E-8F90-12345678ABCD"):
        assert extract.forget_agy(bad) is False
    assert calls == []
    conv = "0e4c2a8e-1b2c-4d5e-8f90-12345678abcd"
    assert extract.forget_agy(conv) is True
    [(argv, kw)] = calls
    assert argv == ["agy", "conversations", "clean", "--yes", conv]
    assert kw["cwd"] == cwd and kw["env"] == {**kept, **guard} and "shell" not in kw
    monkeypatch.setattr(extract.subprocess, "run",
                        lambda argv, **kw: subprocess.CompletedProcess(argv, 1, "", "failed"))
    assert extract.forget_agy(conv) is False
