"""M4-18 (Daniel 2026-12-02, v0.1.1 publish prep): Paddock is not tied to one community and is for anyone who works with
AI agents, not only coders. Every text the member or the member's agent reads (the skill and its references, the
extraction prompts, the session-start notes, the plugin, marketplace, extension and package descriptions, SECURITY.md)
names no community and says "agent session" / "AI agent", not "coding session" / "coding agent". The member client is
Apache-2.0.

Stated exceptions, left unchanged on purpose:
- the approved data notice v1 named "Nitro Paddock 담당자" (security-data §12.6); notice v2 (security-data §13.5, M11-06,
  auth/notice.py) says "Paddock 담당자", so the notice no longer needs the exception (checked below);
- the local data folder `~/.nitro/` (moving it needs a data migration, next version): the path is removed before the
  scan;
- the Acknowledgements section of README.md (Daniel 2026-12-02: the one place that names the first pilot community).

M4-26 (Daniel 2026-12-02): the public documents are English only (README.ko.md is gone, no language link), use no
region- or language-specific examples, and refer to invented people by name or as they/them, never he/she. The README
diagram is generated in English only (light and dark).

Daniel 2026-12-03: the README has three generated diagrams (knowledge-graph, how-it-connects, trust-boundary), each in
English only, light and dark, plus one illustration without text (hero.jpg)."""
import argparse
import json
import os
import pathlib
import re
import time
import tomllib

from paddock_member import cli
from paddock_member import config as member_config
from paddock_member.auth import notice
from paddock_member.collector import config as collector_config
from paddock_member.collector import prompts, switches
from paddock_member.inbox import store as inbox_store

ROOT = pathlib.Path(__file__).resolve().parents[2]
PLUGIN = ROOT / "plugins" / "paddock"
SKILL = PLUGIN / "skills" / "paddock"

NITRO_PATH = re.compile(r"~/\.nitro\b")                       # the local folder, kept until the data migration
FORBIDDEN = re.compile(r"nitro|coding[ -](?:agent|session)|코딩 (?:에이전트|세션)", re.I)
ACKNOWLEDGEMENTS = re.compile(r"^## Acknowledgements\n.*", re.M | re.S)   # the last section
PUBLIC_DOCS = ("README.md", "VISION.md")
IMAGES = ROOT / "docs" / "images"
REGIONAL = re.compile(r"\bkorean?\b|\bjapan(?:ese)?\b|\bchin(?:a|ese)\b|[\u3040-\u30ff\u3130-\u318f\uac00-\ud7af\u4e00-\u9fff]",
                      re.I)                                   # region or language examples, and CJK text
GENDERED = re.compile(r"\b(?:he|she|him|his|her|hers|himself|herself)\b", re.I)


def _json(path: pathlib.Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _session_start_notes(tmp_path, monkeypatch) -> list[str]:
    """Both notes the session-start hook can give the agent: drafts waiting, and the ask-only reminder."""
    monkeypatch.setenv("HOME", str(tmp_path))
    later = time.time() + 30 * 24 * 3600
    notes = []
    for auto, pending in ((True, 2), (False, 0)):
        member_config.write_json_atomic(member_config.config_path(),
                                        {"schema": 1, "auto_collect": auto, "ask_before_send": True})
        notes.append(switches.session_start_message(pending, quarantined=1 if pending else 0, now=later,
                                                    commit=False))
    assert all(notes), notes
    return notes


def member_facing_texts(tmp_path, monkeypatch) -> dict[str, str]:
    plugin, market = _json(PLUGIN / ".claude-plugin" / "plugin.json"), _json(ROOT / ".claude-plugin" / "marketplace.json")
    gemini = _json(ROOT / "gemini-extension.json")
    package = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    texts = {f.relative_to(ROOT).as_posix(): f.read_text(encoding="utf-8") for f in [SKILL / "SKILL.md",
                                                                                     *(SKILL / "references").iterdir()]}
    texts |= {
        "prompts.NOTE_INSTRUCTIONS": prompts.NOTE_INSTRUCTIONS,
        "prompts.BATCH_INSTRUCTIONS": prompts.BATCH_INSTRUCTIONS,
        "prompts.REWRITE_INSTRUCTIONS": prompts.REWRITE_INSTRUCTIONS,
        "plugin.json": json.dumps({k: plugin[k] for k in ("description", "author", "userConfig")}, ensure_ascii=False),
        "marketplace.json": json.dumps({k: market[k] for k in ("owner", "description", "plugins")}, ensure_ascii=False),
        "gemini-extension.json": json.dumps({k: gemini[k] for k in ("description", "settings")}, ensure_ascii=False),
        "pyproject.toml description": package["description"],
        "paddock --help": cli.build_parser().description,
        "SECURITY.md": (ROOT / "SECURITY.md").read_text(encoding="utf-8"),
    }
    for doc in PUBLIC_DOCS:
        text = (ROOT / doc).read_text(encoding="utf-8")
        texts[doc] = ACKNOWLEDGEMENTS.sub("", text)
        if doc != "VISION.md":
            assert ACKNOWLEDGEMENTS.search(text), doc               # the exception is a real, final section
    for i, note in enumerate(_session_start_notes(tmp_path, monkeypatch)):
        texts[f"session-start note {i}"] = note
    return texts


def test_no_nitro_in_member_facing_texts(tmp_path, monkeypatch):
    texts = member_facing_texts(tmp_path, monkeypatch)
    found = {where: sorted({m.group(0) for m in FORBIDDEN.finditer(NITRO_PATH.sub("~/<data>", text))})
             for where, text in texts.items()}
    assert {k: v for k, v in found.items() if v} == {}
    assert prompts.PROMPT_VERSION == "card-v3"                # the prompt wording changed, so its version did
    front = texts["plugins/paddock/skills/paddock/SKILL.md"].split("---")[1]
    assert "share this with my community" in front            # the English trigger example that used to name Nitro
    # The stated exceptions are still there, unchanged (approved wording; the folder moves with a data migration).
    assert "Paddock 담당자" in notice.NOTICE_TEXT and "nitro" not in notice.NOTICE_TEXT.lower()
    assert notice.NOTICE_VERSION == 2
    assert member_config.nitro_dir().endswith("/.nitro")


def test_license_apache_2():
    text = (ROOT / "LICENSE").read_text(encoding="utf-8")
    assert "Apache License" in text and "Version 2.0, January 2004" in text
    assert "TERMS AND CONDITIONS FOR USE, REPRODUCTION, AND DISTRIBUTION" in text and "END OF TERMS AND CONDITIONS" in text
    package = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    assert package["license"] == "Apache-2.0" and package["license-files"] == ["LICENSE"]
    assert _json(PLUGIN / ".claude-plugin" / "plugin.json")["license"] == "Apache-2.0"
    market = _json(ROOT / ".claude-plugin" / "marketplace.json")
    assert [p.get("license") for p in market["plugins"]] == ["Apache-2.0"]
    # Names stay `paddock` (Daniel 2026-12-02): marketplace, plugin, skill and package command.
    assert market["name"] == "paddock" and [p["name"] for p in market["plugins"]] == ["paddock"]
    assert _json(PLUGIN / ".claude-plugin" / "plugin.json")["name"] == "paddock"
    assert list(package["scripts"]) == ["paddock"]


def test_public_docs_english_only_without_regional_examples():
    assert not (ROOT / "README.ko.md").exists()
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "README.ko.md" not in readme and "한국어" not in readme          # no language link either
    texts = {doc: ACKNOWLEDGEMENTS.sub("", (ROOT / doc).read_text(encoding="utf-8")) for doc in PUBLIC_DOCS}
    texts |= {f.name: f.read_text(encoding="utf-8") for f in IMAGES.glob("*.svg")}
    texts["make_diagram.py"] = (IMAGES / "make_diagram.py").read_text(encoding="utf-8")
    found = {where: sorted({m.group(0) for m in pattern.finditer(text)})
             for where, text in texts.items() for pattern in (REGIONAL, GENDERED)
             if pattern.search(text)}
    assert found == {}
    # Each diagram exists only in English, light and dark, and the README shows both through <picture>.
    diagrams = ("knowledge-graph", "how-it-connects", "trust-boundary")
    names = sorted(f"{d}-en-{theme}.svg" for d in diagrams for theme in ("dark", "light"))
    assert sorted(f.name for f in IMAGES.glob("*.svg")) == names
    for name in names:
        assert f"docs/images/{name}" in readme
    assert "docs/images/hero.jpg" in readme
    assert "Some command output is not in English yet." in readme      # the honest notice replaces the Korean one


# ----------------------------------------------------------------------------- what the manifests say the hooks do

# The claims that were wrong: every hook offline and only a marker, the inbox read from the local copy only.
OLD_HOOK_CLAIMS = re.compile(r"(?<!other )hooks only|\(no network|read the local inbox copy", re.I)


def _hook_help() -> str:
    """What `paddock hook --help` prints about the command (it is left out of `paddock --help`, audit C7)."""
    parser = cli.build_parser()
    sub = next(a for a in parser._actions if isinstance(a, argparse._SubParsersAction))
    assert "hook" not in {a.dest for a in sub._choices_actions}
    return sub.choices["hook"].description


def _installed_hooks() -> dict[str, set[str]]:
    """Every (agent -> events) a Paddock hook is installed for, read from the files and the installer itself."""
    from paddock_member.install import setup_hooks
    gemini = set(setup_hooks.merge_gemini_settings({}, "/bin/paddock")["hooks"]) | set(_json(ROOT / "hooks" / "hooks.json")["hooks"])
    return {"claude_code": set(_json(PLUGIN / "hooks" / "hooks.json")["hooks"]),
            "codex": set(setup_hooks.merge_codex({}, "/bin/paddock")["hooks"]),
            "gemini_cli": gemini,
            "antigravity": set(setup_hooks.merge_antigravity({}, "/bin/paddock")[setup_hooks.HOOK_KEY])}


def test_manifests_match_hook_behaviour(env, server):
    """The plugin, marketplace and extension descriptions and the `paddock hook` help say what the hooks they install
    do, as README.md and SECURITY.md do: no hook calls a model; the session-start and prompt hooks check the Paddock
    inbox with one short request to the Paddock server; the other hooks leave a marker for the local collector and use
    no network; and "nothing is uploaded until you approve" is stated only together with the default it depends on
    (ask_before_send on). The second half runs every installed hook and checks that behaviour."""
    from inbox.test_live_hooks import age_live_check, run_hook
    from paddock_member.inbox import live

    asking = {"SessionStart", *live.PROMPT_EVENTS}               # the events whose hook makes the one inbox request
    installed = _installed_hooks()
    plugin, market = _json(PLUGIN / ".claude-plugin" / "plugin.json"), _json(ROOT / ".claude-plugin" / "marketplace.json")
    gemini_extension = set(_json(ROOT / "hooks" / "hooks.json")["hooks"])
    claims = {
        "plugin.json": (plugin["description"], installed["claude_code"]),
        "marketplace.json": (market["plugins"][0]["description"], installed["claude_code"]),
        "gemini-extension.json": (_json(ROOT / "gemini-extension.json")["description"], gemini_extension),
        "paddock hook --help": (_hook_help(), set().union(*installed.values())),
    }
    for where, (text, events) in claims.items():
        flat = " ".join(text.split())
        assert not OLD_HOOK_CLAIMS.search(flat), where
        assert re.search(r"\b(?:no|never a|never call a) model\b", flat), where
        if events & asking:
            assert "Paddock inbox" in flat and re.search(r"one short (?:Paddock inbox )?request", flat), where
            assert "Paddock server" in flat or where == "paddock hook --help", where
        if events - asking:
            assert re.search(r"\bmarkers?\b", flat), where
        if "until you approve" in flat:
            assert re.search(r"ask_before_send on \(the default\)", flat), where
    assert member_config.DEFAULTS["ask_before_send"] is True
    assert plugin["userConfig"]["ask_before_send"]["default"] is True
    assert gemini_extension <= asking                           # the extension's own hooks are both inbox checks

    # What the hooks really do, run as the agents start them (fresh interpreter, audit hook on every connection).
    for agent, events in sorted(installed.items()):
        for event in sorted(events):
            marks = collector_config.marks_dir()
            before = len(os.listdir(marks)) if os.path.isdir(marks) else 0
            if os.path.exists(inbox_store.live_path()):
                age_live_check(3600)          # past the prompt cooldown, so any hook that asks really asks now
            res = run_hook(env, agent, event, {"session_id": f"{agent}-{event}"})
            after = len(os.listdir(marks)) if os.path.isdir(marks) else 0
            assert res["rc"] == 0, (agent, event, res["stderr"])
            if event in asking:
                assert res["network"], (agent, event)            # the one inbox request
            else:
                assert res["network"] == [] and res["token_reads"] == 0, (agent, event)
                assert after == before + 1, (agent, event)       # a marker for the local collector
