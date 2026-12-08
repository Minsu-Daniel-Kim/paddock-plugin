"""The member client is published as its own repository, so its source explains itself: no references to documents,
tickets, reviews or people that a reader of this repository cannot see, and one definition of each shared constant."""
from __future__ import annotations

import pathlib
import re

from paddock_member import config as member_config
from paddock_member.auth import device, notice

ROOT = pathlib.Path(__file__).resolve().parents[2]
SRC = ROOT / "src" / "paddock_member"
PLUGIN = ROOT / "plugins" / "paddock"

# Pointers into the private planning repository: ticket and review IDs, spec sections and spec names, decision and
# acceptance IDs, experiment names, and paths that do not exist in this repository. Acceptance IDs stay in test
# names only (tests/README.md says what each one checks).
INTERNAL_REFERENCE = re.compile(
    r"\bM\d+-\d+\b"                                          # mission tickets
    r"|\b(?:ADR|ACT|MBR|BAN|REN|NIT|DLV)-\d+"                # decisions, acceptance scenarios, bans, tracker issues
    r"|\[\d{3}\.\d+\]"                                       # decision clauses
    r"|§"                                                    # spec sections
    r"|\b(?:member-agent|security-data|action-engine|knowledge-engine)\b"
    r"|\bP-1b?\b|\bp1b-collector\b"                          # experiment names
    r"|\b(?:Codex |review )?P\d-\d+\b|\breview P\d\b"        # review finding IDs
    r"|\b[FO]-\d+\b"                                         # spec item IDs
    r"|\bDaniel\b"
    r"|docs/(?:research|specs|adr|missions|product|architecture|evaluation)/|experiments/|REVIEW-"
    r"|repo root|server package"
)


def test_no_internal_doc_ids_in_src_comments():
    files = [*SRC.rglob("*.py"), *(f for f in PLUGIN.rglob("*") if f.is_file() and f.suffix in (".md", ".json", ""))]
    assert len(files) > 40
    def text(f):     # the approved notice is kept verbatim; its contact link names the repository owner
        t = f.read_text(encoding="utf-8")
        own = f.name == "notice.py" and f.parent.name == "auth"
        return t.replace(notice.NOTICE_TEXT, "").replace(notice.SECURITY_URL, "") if own else t
    found = [f"{f.relative_to(ROOT)}:{n}: {m.group(0)}"
             for f in files for n, line in enumerate(text(f).splitlines(), 1)
             for m in INTERNAL_REFERENCE.finditer(line)]
    assert found == []


def test_single_notice_version():
    """The notice version is defined once (`config.NOTICE_VERSION`); the sign-in records `notice.NOTICE_VERSION`, and
    the text names the same version."""
    definitions = [f"{f.relative_to(ROOT)}:{n}" for f in SRC.rglob("*.py")
                   for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1)
                   if re.match(r"\s*NOTICE_VERSION\s*[:=]", line)]
    assert len(definitions) == 1 and definitions[0].startswith("src/paddock_member/config.py:"), definitions
    assert notice.NOTICE_VERSION is member_config.NOTICE_VERSION and device.NOTICE_VERSION is member_config.NOTICE_VERSION
    assert f"(v{notice.NOTICE_VERSION})" in notice.NOTICE_TEXT.splitlines()[0]     # the text names the same version


HANGUL = re.compile(r"[\u1100-\u11ff\u3130-\u318f\uac00-\ud7af]")
MEMBER_DOCS = ["README.md", "SECURITY.md", "VISION.md", "HOW_IT_WORKS.md", "gemini-extension.json",
               ".claude-plugin/marketplace.json"]


def test_member_docs_english_only_and_carry_the_notice():
    """What a member or their agent reads in this repository is in one language (English), uses "channel" (no
    `paddock groups` command, no `references/groups.md`), and SECURITY.md carries the data notice (CG-25: byte for
    byte the client's `NOTICE_TEXT`) under "Data notice (v4)", with no agreement line."""
    files = [ROOT / name for name in MEMBER_DOCS] + [f for f in PLUGIN.rglob("*") if f.is_file() and f.suffix in (".md", ".json")]
    for f in files:
        text = f.read_text(encoding="utf-8")
        assert not HANGUL.search(text), f.relative_to(ROOT)
        assert "paddock groups" not in text and "groups.md" not in text, f.relative_to(ROOT)
    security = (ROOT / "SECURITY.md").read_text(encoding="utf-8")
    section = security.split(f"## Data notice (v{notice.NOTICE_VERSION})", 1)[1].split("\n## ", 1)[0]
    assert f"```\n{notice.NOTICE_TEXT.rstrip(chr(10))}\n```" in section
    assert security.count("Paddock data notice (v") == 1 and "agree" not in notice.NOTICE_TEXT
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert f"SECURITY.md#data-notice-v{notice.NOTICE_VERSION}" in readme
