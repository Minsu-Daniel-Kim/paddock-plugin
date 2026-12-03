"""MBR-04 (P-1b robustness, ported): each adapter on synthetic files: normal, unknown record, truncated last line,
empty file, broken JSON."""
import json
import os

import pytest

from paddock_member.collector import digest
from paddock_member.collector.adapters import antigravity, claude_code, codex, gemini_cli
from fixtures.sessions import write_agy, write_claude, write_codex, write_gemini, write_jsonl


def _all_prompts(p):
    return [t.prompt for t in p.turns if t.prompt]


# ----------------------------------------------------------------------------- Claude Code

def test_claude_normal_keeps_prompts_replies_tools_not_tool_output(env):
    path = write_claude(env, turns=[("Fix the flaky login test", "Pinned the clock; the test is stable."),
                                    ("Now add a changelog line", "Added one line under Unreleased.")])
    p = claude_code.parse(path, 0)
    assert _all_prompts(p) == ["Fix the flaky login test", "Now add a changelog line"]
    assert p.turns[0].reply == "Pinned the clock; the test is stable."
    assert p.turns[0].tools["Edit"] == 1
    assert p.cwd == env.project and p.entrypoint == "cli"
    text, _ = digest.build("claude_code", "interactive", p)
    assert "TOOL OUTPUT MUST NOT APPEAR" not in text
    assert "src/app.py" in text and env.project not in text      # paths relative to the project


def test_claude_discovery_finds_every_config_dir_once(env):
    write_claude(env, sid="11111111-1111-1111-1111-111111111111")
    prof = os.path.join("Library", "Application Support", "orca", "claude-profiles", "p1", "home")
    write_claude(env, sid="22222222-2222-2222-2222-222222222222", config_dir=prof)
    os.symlink(os.path.join(env.home, ".claude", "projects"), os.path.join(env.home, "alias-projects"))
    os.makedirs(os.path.join(env.home, ".claude-work"))
    os.symlink(os.path.join(env.home, ".claude", "projects"), os.path.join(env.home, ".claude-work", "projects"))
    files = claude_code.discover([])
    sids = sorted(f.session_id for f in files)
    assert sids == ["11111111-1111-1111-1111-111111111111", "22222222-2222-2222-2222-222222222222"]
    roots = {f.session_id[:1]: f.root for f in files}
    assert roots == {"1": os.path.realpath(os.path.join(env.home, ".claude")),
                     "2": os.path.realpath(os.path.join(env.home, prof))}       # the Orca profile is its own root


def test_claude_unknown_record_is_counted_not_fatal(env):
    path = write_claude(env)
    write_jsonl(path, [{"type": "brand-new-kind", "x": 1}], mode="a")
    p = claude_code.parse(path, 0)
    assert p.unknown_records == 1 and len(p.turns) == 1


def test_claude_truncated_last_line_is_left_for_next_run(env):
    path = write_claude(env)
    size = os.path.getsize(path)
    with open(path, "a") as f:
        f.write('{"type": "user", "message": {"content": "half a li')
    p = claude_code.parse(path, 0)
    assert p.cursor_end == size and len(p.turns) == 1 and p.bad_lines == 0


def test_claude_empty_file(env):
    path = write_claude(env)
    open(path, "w").close()
    p = claude_code.parse(path, 0)
    assert p.turns == [] and p.cursor_end == 0


def test_claude_broken_json_line_is_skipped(env):
    path = write_claude(env)
    with open(path, "a") as f:
        f.write("{not json}\n")
    write_jsonl(path, [{"type": "user", "sessionId": "s", "cwd": env.project, "timestamp": "2026-12-01T10:00:00Z",
                        "message": {"role": "user", "content": "After the broken line"}}], mode="a")
    p = claude_code.parse(path, 0)
    assert p.bad_lines == 1 and _all_prompts(p)[-1] == "After the broken line"


def test_claude_meta_and_tag_only_prompts_are_not_human(env):
    path = write_claude(env, turns=[("<command-name>/clear</command-name>", "ok"), ("Real question here", "answer")])
    write_jsonl(path, [{"type": "user", "isMeta": True, "sessionId": "s", "cwd": env.project,
                        "message": {"role": "user", "content": "Caveat: injected"}}], mode="a")
    p = claude_code.parse(path, 0)
    assert "Caveat: injected" not in _all_prompts(p)
    assert p.human_prompts == 1


def test_claude_sdk_session_is_automated(env):
    path = write_claude(env, entrypoint="sdk-cli")
    m = claude_code.peek(path)
    assert digest.session_kind("claude_code", m["entrypoint"], None) == "automated"


# ----------------------------------------------------------------------------- Codex

def test_codex_normal(env):
    path = write_codex(env, turns=[("Speed up the importer", "Batched inserts; 4x faster.")])
    p = codex.parse(path, 0)
    assert _all_prompts(p) == ["Speed up the importer"]
    assert p.turns[0].reply == "Batched inserts; 4x faster." and p.turns[0].tools["shell"] == 1
    assert p.cwd == env.project and p.entrypoint == "codex-tui"


def test_codex_injected_context_is_not_a_prompt(env):
    path = write_codex(env)
    write_jsonl(path, [{"timestamp": "2026-12-01T10:05:00Z", "type": "response_item",
                        "payload": {"type": "message", "role": "user",
                                    "content": [{"type": "input_text", "text": "<environment_context>x</environment_context>"}]}}],
                mode="a")
    assert len(codex.parse(path, 0).turns) == 1


def test_codex_unknown_truncated_empty_broken(env):
    path = write_codex(env)
    write_jsonl(path, [{"timestamp": "2026-12-01T10:05:00Z", "type": "future_kind", "payload": {}}, "{oops"], mode="a")
    size_ok = os.path.getsize(path)
    with open(path, "a") as f:
        f.write('{"timestamp": "2026-12-01T10:06:00Z", "type": "event_')
    p = codex.parse(path, 0)
    assert p.unknown_records == 1 and p.bad_lines == 1 and p.cursor_end == size_ok
    open(path, "w").close()
    assert codex.parse(path, 0).turns == []


def test_codex_exec_is_automated_and_homes_deduplicated(env):
    sid = "33333333-3333-3333-3333-333333333333"
    a = write_codex(env, sid=sid, originator="codex_exec", source="exec")
    acct = os.path.join(env.home, "Library", "Application Support", "orca", "codex-accounts", "a1", "home",
                        "sessions", "2026", "12", "01")
    os.makedirs(acct)
    os.link(a, os.path.join(acct, os.path.basename(a)))           # Orca hardlinks rollouts across homes
    files = codex.discover([])
    assert [f.session_id for f in files] == [sid]
    m = codex.peek(a)
    assert digest.session_kind("codex", m["entrypoint"], m["source"]) == "automated"


# ----------------------------------------------------------------------------- Gemini CLI

def test_gemini_normal_and_cwd_from_projects_json(env):
    path = write_gemini(env)
    p = gemini_cli.parse(path, 0)
    assert _all_prompts(p) == ["Explain why the cache misses on cold start"]
    assert p.cwd == env.project and p.cursor_end == 2
    assert gemini_cli.peek(path)["cwd"] == env.project


def test_gemini_unknown_record_and_resume_by_message_count(env):
    path = write_gemini(env)
    doc = json.load(open(path))
    doc["messages"].append({"type": "telemetry-v9", "content": "x"})
    doc["messages"].append({"type": "user", "content": "Second question", "timestamp": "2026-12-01T11:00:00Z"})
    json.dump(doc, open(path, "w"))
    p = gemini_cli.parse(path, 2)
    assert p.unknown_records == 1 and _all_prompts(p) == ["Second question"] and p.cursor_end == 4


def test_gemini_mid_write_json_makes_no_progress(env):
    path = write_gemini(env)
    text = open(path).read()
    open(path, "w").write(text[: len(text) // 2])               # file being rewritten
    p = gemini_cli.parse(path, 0)
    assert p.bad_lines == 1 and p.cursor_end == 0 and p.turns == []
    open(path, "w").close()
    assert gemini_cli.parse(path, 0).turns == []


# ----------------------------------------------------------------------------- Antigravity

def test_agy_normal(env):
    path = write_agy(env)
    p = antigravity.parse(path, 0)
    assert _all_prompts(p) == ["Sketch a landing page layout for a CLI tool"]
    assert p.turns[0].tools["view_file"] == 1
    assert antigravity.peek(path)["cwd"] is None                  # comes from the hook marker


def test_agy_subagent_conversation_is_automated(env):
    path = write_agy(env, turns=[("", "Did the sub-task.")], first_system="You are a helper agent. Task: summarize X.")
    m = antigravity.peek(path)
    assert m["source"] == "subagent"
    assert digest.session_kind("antigravity", None, m["source"]) == "automated"
    assert antigravity.first_prompt(path).startswith("You are a helper agent")


@pytest.mark.parametrize("tail", ['{"type": "FUTURE_STEP", "content": "x"}', "{broken"])
def test_agy_unknown_and_broken(env, tail):
    path = write_agy(env)
    write_jsonl(path, [tail], mode="a")
    p = antigravity.parse(path, 0)
    assert (p.unknown_records, p.bad_lines) in ((1, 0), (0, 1)) and len(p.turns) == 1


def test_agy_truncated_and_empty(env):
    path = write_agy(env)
    size = os.path.getsize(path)
    with open(path, "a") as f:
        f.write('{"type": "USER_INPUT", "content": "par')
    assert antigravity.parse(path, 0).cursor_end == size
    open(path, "w").close()
    assert antigravity.parse(path, 0).turns == []


def test_gemini_session_context_part_is_not_the_members_prompt(env):
    path = write_gemini(env)
    doc = json.load(open(path))
    doc["messages"][0]["content"] = [{"text": "<session_context>\nThis is the CLI. Date: today.\n</session_context>"},
                                     {"text": "Real member question"}]
    json.dump(doc, open(path, "w"))
    assert _all_prompts(gemini_cli.parse(path, 0)) == ["Real member question"]
