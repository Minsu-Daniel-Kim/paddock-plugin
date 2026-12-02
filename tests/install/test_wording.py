"""M4-18 (Daniel 2026-12-02, v0.1.1 publish prep): Paddock is not tied to one community and is for anyone who works with
AI agents, not only coders. Every text the member or the member's agent reads (the skill and its references, the
extraction prompts, the session-start notes, the plugin, marketplace, extension and package descriptions, SECURITY.md)
names no community and says "agent session" / "AI agent", not "coding session" / "coding agent". The member client is
Apache-2.0.

Stated exceptions, left unchanged on purpose:
- the approved data notice (security-data §12.6, auth/notice.py; "Nitro Paddock 담당자" is Daniel's approved wording)
  and the logout line that names the same contact (auth/login.py): not scanned;
- the local data folder `~/.nitro/` (moving it needs a data migration, next version): the path is removed before the
  scan;
- the Acknowledgements section of README.md / README.ko.md (Daniel 2026-12-02: the one place that names the first
  pilot community)."""
import json
import pathlib
import re
import time
import tomllib

from paddock_member import cli
from paddock_member import config as member_config
from paddock_member.auth import notice
from paddock_member.collector import prompts, switches

ROOT = pathlib.Path(__file__).resolve().parents[2]
PLUGIN = ROOT / "plugins" / "paddock"
SKILL = PLUGIN / "skills" / "paddock"

NITRO_PATH = re.compile(r"~/\.nitro\b")                       # the local folder, kept until the data migration
FORBIDDEN = re.compile(r"nitro|coding[ -](?:agent|session)|코딩 (?:에이전트|세션)", re.I)
ACKNOWLEDGEMENTS = re.compile(r"^## (?:Acknowledgements|감사)\n.*", re.M | re.S)   # the last section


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
    for doc in ("README.md", "README.ko.md", "VISION.md"):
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
    assert "Nitro Paddock 담당자" in notice.NOTICE_TEXT and notice.NOTICE_VERSION == 1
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
