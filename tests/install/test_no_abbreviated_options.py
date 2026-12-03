"""MBR_08 (safety review of the group commands): no `paddock` parser accepts an abbreviated long option, so an
option such as `--sa` can never stand for `--said` (the member's words) in a command an agent was shown."""
import argparse

import pytest

from paddock_member import cli


def _parsers(parser):
    yield parser
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            for sub in action.choices.values():
                yield from _parsers(sub)


def test_MBR_08_no_parser_accepts_abbreviations():
    parsers = list(_parsers(cli.build_parser()))
    assert len(parsers) > 40 and all(p.allow_abbrev is False for p in parsers)


@pytest.mark.parametrize("argv", [["profile", "set", "--bio", "x", "--sa", "yes"], ["inbox", "close", "x", "--sa", "y"],
                                  ["login", "--sa", "yes"], ["settings", "show", "--fo", "json"],
                                  ["folders", "on", "/tmp/x", "--sa", "yes"], ["card-types", "on", "solved", "--sa", "y"]])
def test_MBR_08_abbreviated_option_is_an_error(argv):
    with pytest.raises(SystemExit):
        cli.build_parser().parse_args(argv)
