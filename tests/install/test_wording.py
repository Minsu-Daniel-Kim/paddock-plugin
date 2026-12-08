"""M4-18 (Daniel 2026-12-02, v0.1.1 publish prep): Paddock is not tied to one community and is for anyone who works with
AI agents, not only coders. Every text the member or the member's agent reads (the skill and its references, the
extraction prompts, the session-start notes, the plugin, marketplace, extension and package descriptions, SECURITY.md)
names no community and says "agent session" / "AI agent", not "coding session" / "coding agent". The member client is
Apache-2.0.

Stated exceptions, left unchanged on purpose:
- the approved data notice v1 named "Nitro Paddock 담당자" (security-data §12.6); notice v2 (security-data §13.5, M11-06,
  auth/notice.py) says "Paddock 담당자", so the notice no longer needs the exception (checked below);
- the Acknowledgements section of README.md (Daniel 2026-12-02: the one place that names the first pilot community).

M4-26 (Daniel 2026-12-02): the public documents are English only (README.ko.md is gone, no language link), use no
region- or language-specific examples, and refer to invented people by name or as they/them, never he/she. The README
diagram is generated in English only (light and dark).

Daniel 2026-12-03: three generated diagrams (knowledge-graph, how-it-connects, trust-boundary), each in English only,
light and dark, plus one illustration without text (hero.jpg).

v0.2.5 public docs (Daniel 2026-12-08, the approved docs blueprint): HOW_IT_WORKS.md is a fourth public document under
the same rules. The README keeps hero.jpg; each generated diagram moved to the one document it belongs to:
how-it-connects to HOW_IT_WORKS.md, knowledge-graph to VISION.md, trust-boundary to SECURITY.md. The README stays the
only document with an Acknowledgements section.

GitHub's mobile app shows ```mermaid blocks as code (Daniel 2026-12-08), so the four flow diagrams are rendered from
their Mermaid sources (docs/images/mermaid/) to light and dark SVGs and shown through <picture> like the others:
system-loop and reciprocity-flywheel in the README, ontology-bridge and sharing-loop in HOW_IT_WORKS.md."""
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

FORBIDDEN = re.compile(r"nitro|coding[ -](?:agent|session)|코딩 (?:에이전트|세션)", re.I)
ACKNOWLEDGEMENTS = re.compile(r"^## Acknowledgements\n.*", re.M | re.S)   # the last section
PUBLIC_DOCS = ("README.md", "VISION.md", "HOW_IT_WORKS.md")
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
        # The data notice is Daniel's approved wording, kept verbatim (it says "coding-agent sessions").
        "SECURITY.md": (ROOT / "SECURITY.md").read_text(encoding="utf-8").replace(notice.NOTICE_TEXT, ""),
    }
    for doc in PUBLIC_DOCS:
        text = (ROOT / doc).read_text(encoding="utf-8")
        texts[doc] = ACKNOWLEDGEMENTS.sub("", text)
        if doc == "README.md":
            assert ACKNOWLEDGEMENTS.search(text), doc               # the exception is a real, final section
        else:
            assert "## Acknowledgements" not in text, doc           # and it is the README's alone
    for i, note in enumerate(_session_start_notes(tmp_path, monkeypatch)):
        texts[f"session-start note {i}"] = note
    return texts


def test_no_nitro_in_member_facing_texts(tmp_path, monkeypatch):
    texts = member_facing_texts(tmp_path, monkeypatch)
    found = {where: sorted({m.group(0) for m in FORBIDDEN.finditer(text)})
             for where, text in texts.items()}
    assert {k: v for k, v in found.items() if v} == {}
    assert prompts.PROMPT_VERSION == "card-v4"                # the prompt wording changed, so its version did
    front = texts["plugins/paddock/skills/paddock/SKILL.md"].split("---")[1]
    assert "share this with my channel" in front              # the English trigger example that used to name Nitro
    # Notice v4 names no community: questions go to the public repository's issues. The data folder is `~/.paddock`
    # since ADR-023 Q-ADR023-3 (M11-22), so the folder path is no longer an exception.
    full = notice.NOTICE_LINES + notice.NOTICE_TEXT
    assert "github.com/Minsu-Daniel-Kim/paddock-plugin/issues" in full and "nitro" not in full.lower()
    assert notice.NOTICE_VERSION == 4
    assert member_config.paddock_dir().endswith("/.paddock") and not hasattr(member_config, "nitro_dir")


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
    texts |= {f.name: f.read_text(encoding="utf-8") for f in (IMAGES / "mermaid").glob("*.mmd")}
    found = {where: sorted({m.group(0) for m in pattern.finditer(text)})
             for where, text in texts.items() for pattern in (REGIONAL, GENDERED)
             if pattern.search(text)}
    assert found == {}
    # Each diagram exists only in English, light and dark, and exactly one public document shows both through
    # <picture>; no other public document points at it. The README keeps the illustration.
    placement = {"knowledge-graph": "VISION.md", "how-it-connects": "HOW_IT_WORKS.md", "trust-boundary": "SECURITY.md",
                 "system-loop": "README.md", "reciprocity-flywheel": "README.md",
                 "ontology-bridge": "HOW_IT_WORKS.md", "sharing-loop": "HOW_IT_WORKS.md"}
    names = sorted(f"{d}-en-{theme}.svg" for d in placement for theme in ("dark", "light"))
    assert sorted(f.name for f in IMAGES.glob("*.svg")) == names
    docs = {doc: (ROOT / doc).read_text(encoding="utf-8") for doc in (*PUBLIC_DOCS, "SECURITY.md")}
    for diagram, home in placement.items():
        for doc, text in docs.items():
            for theme in ("dark", "light"):
                name = f"docs/images/{diagram}-en-{theme}.svg"
                assert (name in text) == (doc == home), (name, doc)
        pictures = re.findall(r"<picture>.*?</picture>", docs[home], re.S)
        assert any(f"{diagram}-en-dark.svg" in p and f"{diagram}-en-light.svg" in p for p in pictures), (diagram, home)
    assert "docs/images/hero.jpg" in readme
    # Every Mermaid diagram is a pre-rendered picture: GitHub's mobile app shows ```mermaid blocks as code.
    mermaid = {"system-loop", "reciprocity-flywheel", "ontology-bridge", "sharing-loop"}
    assert {f.stem for f in (IMAGES / "mermaid").glob("*.mmd")} == mermaid and mermaid <= set(placement)
    assert all("```mermaid" not in text for text in docs.values())
    assert not re.search(r"[\uac00-\ud7af]", readme) and "not in English yet" not in readme  # all output is English now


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
            assert re.search(r"(?:ask_before_send|ask before sharing) on \(the default\)", flat), where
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


# ----------------------------------------------------------------------------- one language, one set of terms

# Words the member vocabulary replaced (the member screen review of 2026-12-03, its term table). Command and API names
# (`paddock contact`, `/v1/contributions`, `contribution_id` fields) are not member text and are left out by the
# lookarounds.
OLD_TERMS = re.compile(r"(?<![/_`.\w-])(?:[Cc]ontributions?|[Cc]ontext cards?|[Cc]ontact (?:line|text)|one-line bio|"
                       r"[Gg]roup intro|paddock groups|community operator|Paddock contact|[Oo]pportunit(?:y|ies))"
                       r"(?![\w/_-])")
HANGUL = re.compile(r"[가-힯]")
# Card content may be Korean: the card labels the extraction prompt gives a model and the script check of a draft.
CARD_CONTENT_FILES = {"prompts.py", "batch.py"}


def _help_texts(parser, name="paddock"):
    yield name, parser.format_help()
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            for sub, p in action.choices.items():
                yield from _help_texts(p, f"{name} {sub}")


def _string_literals(path: pathlib.Path):
    import ast
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            yield node.value


def test_MBR_13_member_screens_one_language_and_member_terms():
    """M11-20 (scope 2, 3): what the member or their agent reads uses the member terms only (no "contribution",
    "context card", "contact line", "group intro", `paddock groups` ...) and one language: no Korean in any CLI help,
    any string the client can print, the member documents, or (in the monorepo) the server's member-facing query
    texts and invite page."""
    found = []
    for where, text in _help_texts(cli.build_parser()):
        found += [(where, m.group(0)) for m in OLD_TERMS.finditer(text)]
        found += [(where, "Korean")] if HANGUL.search(text) else []
    docs = [ROOT / "README.md", ROOT / "SECURITY.md", ROOT / "VISION.md", ROOT / "HOW_IT_WORKS.md",
            *SKILL.rglob("*.md")]
    for f in docs:
        # The approved data notice is kept word for word (it counts "contributions" in a channel).
        text = f.read_text(encoding="utf-8").replace(notice.NOTICE_TEXT, "")
        found += [(f.name, m.group(0)) for m in OLD_TERMS.finditer(text)]
        found += [(f.name, "Korean")] if HANGUL.search(text) else []
    sources = [f for f in (ROOT / "src" / "paddock_member").rglob("*.py") if f.name not in CARD_CONTENT_FILES]
    server = ROOT.parents[1] / "paddock"
    if server.is_dir():
        sources += [server / "application" / "queries" / n for n in
                    ("inbox.py", "groups.py", "group_views.py", "identity.py", "me.py", "card_types.py")]
        sources += [server / "interfaces" / "api" / "routes" / "invite_page.py"]
    for f in sources:
        found += [(f.name, s[:40]) for s in _string_literals(f) if HANGUL.search(s)]
    assert found == []
