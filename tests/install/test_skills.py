"""M4-12 skill (Daniel 2026-12-02): the member's agent runs the CLI, so the plugin ships one skill, `paddock`, in the
skill-creator layout: SKILL.md routes each kind of request to a reference file, and every command the skill names
exists in the CLI. The skill is English only, with one short description and one rules block."""
import argparse
import pathlib
import re

from paddock_member import cli

SKILLS = pathlib.Path(__file__).resolve().parents[2] / "plugins" / "paddock" / "skills"     # M4-16 repo-root layout
REFERENCES = {"contribute": {"contribute"}, "review": {"outbox", "preview"},
              "me": {"me", "retract", "doctor", "login", "logout", "whoami", "devices", "profile", "uninstall"},
              "settings": {"settings", "folders", "card-types", "setup"}, "inbox": {"inbox", "contact"},
              "channels": {"channels"}, "ask": {"ask", "cards"}, "questions": {"questions"}}
# `paddock <command>` in inline code, or at the start of a line in a code block (M4-16: plain `paddock`, no placeholder)
# (commands and subcommands may hold a hyphen: `paddock card-types`, `paddock channels share-existing`)
COMMAND = re.compile(r"(?:`|^)paddock[ \t]+([a-z][a-z-]*)(?:[ \t]+([a-z][a-z-]*))?", re.M)
HANGUL = re.compile(r"[\u1100-\u11ff\u3130-\u318f\uac00-\ud7af]")


def _choices(parser: argparse.ArgumentParser) -> dict[str, argparse.ArgumentParser]:
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            return dict(action.choices)
    return {}


def _commands(text: str, top: dict, where: str) -> set[str]:
    found = COMMAND.findall(text)
    for cmd, sub in found:
        assert cmd in top, f"{where}: paddock {cmd}"
        nested = _choices(top[cmd])
        if nested and sub:
            assert sub in nested, f"{where}: paddock {cmd} {sub}"
    return {cmd for cmd, _ in found}


def test_paddock_skill_routes_and_references_real_commands():
    top = _choices(cli.build_parser())
    assert sorted(p.name for p in SKILLS.iterdir() if p.is_dir()) == ["paddock"]
    skill = SKILLS / "paddock"
    text = (skill / "SKILL.md").read_text(encoding="utf-8")
    front = text.split("---")[1]
    assert "name: paddock" in front and "description:" in front
    description = re.search(r"^description: (.+)$", front, re.M).group(1)
    assert re.search(r'"[A-Za-z][^"]+"', description) and "Also in any language the member uses" in description
    assert not HANGUL.search(text) and len(description) <= 600            # English-first, one short trigger list
    assert sorted(p.stem for p in (skill / "references").iterdir()) == sorted(REFERENCES)
    _commands(text, top, "SKILL.md")
    for ref, expected in REFERENCES.items():
        assert f"`references/{ref}.md`" in text                                   # routed from the table
        body = (skill / "references" / f"{ref}.md").read_text(encoding="utf-8")
        assert expected <= _commands(body, top, f"{ref}.md"), ref
    mentioned = set()
    for f in [skill / "SKILL.md", *(skill / "references").iterdir()]:
        mentioned |= _commands(f.read_text(encoding="utf-8"), top, f.name)
    assert set(top) - {"hook", "run"} <= mentioned       # every member-facing command (`paddock --help`) is covered
    for rule in ("explicit yes", "exactly as `paddock` prints", "secret", "permission prompt",
                 'never do: turn "ask before sharing" off'):
        assert rule in text, rule
