"""CK_25 (account): `paddock account delete` deletes nothing without the member's handle and words; after the server says
the account is deleted, this Mac has no Paddock Keychain item, no Paddock hook and no `~/.paddock`."""
from __future__ import annotations

import json
import os

from fixtures.server import MEMBER_A
from paddock_member import api, cli
from paddock_member import config as member_config
from paddock_member.auth import keychain
from paddock_member.install import setup_hooks

WORDS = "Please delete my Paddock account, I'm leaving."


def _codex_hooks(home: str) -> str:
    """A Codex hooks file holding Paddock's hooks next to someone else's."""
    path = os.path.join(home, ".codex", "hooks.json")
    os.makedirs(os.path.dirname(path))
    doc = setup_hooks.merge_codex({"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "other-tool"}]}]}},
                                  "paddock")
    with open(path, "w") as f:
        json.dump(doc, f)
    return path


def test_CK_25_account_delete_needs_handle_and_words(member, capsys):
    """Without `--said` (no terminal) or without `--handle`, no request is made and the login and data stay."""
    member_config.save({"auto_collect": True})
    assert cli.main(["account", "delete", "--handle", "avery"]) == 2
    assert cli.main(["account", "delete", "--said", WORDS]) == 2
    out = capsys.readouterr().out
    assert member.requests == [] and "cannot be undone" in out
    assert keychain.read(api.api_origin()) is not None and os.path.isdir(member_config.paddock_dir())


def test_CK_25_account_delete_clears_keychain_and_home(member, capsys):
    """With the handle and the member's words: one `DELETE /v1/me` carrying both; then the member token and the poll
    token are gone from the Keychain, Paddock's Codex hooks are removed (the other tool's hook stays) and `~/.paddock`
    no longer exists."""
    home = os.environ["HOME"]
    hooks = _codex_hooks(home)
    member_config.save({"auto_collect": True})
    os.makedirs(os.path.join(member_config.paddock_dir(), "outbox"), exist_ok=True)

    assert cli.main(["account", "delete", "--handle", "@avery", "--said", WORDS]) == 0, capsys.readouterr().out
    [req] = member.requests
    assert (req["method"], req["path"]) == ("DELETE", "/v1/me") and req["headers"].get("idempotency-key")
    assert req["body"]["handle"] == "avery" and req["body"]["member_words"] == WORDS
    assert member.deleted == [MEMBER_A]

    origin = api.api_origin()
    assert keychain.read(origin) is None and keychain.read_poll_token(origin) is None
    assert not os.path.lexists(member_config.paddock_dir())
    left = json.dumps(json.load(open(hooks)))
    assert "other-tool" in left and "paddock" not in left


def test_CK_25_account_delete_wrong_handle_keeps_everything(member, capsys):
    """A handle that is not the member's: the server refuses and this Mac removes nothing."""
    member_config.save({"auto_collect": True})
    assert cli.main(["account", "delete", "--handle", "someone-else", "--said", WORDS]) == 1
    assert "not the handle" in capsys.readouterr().out
    assert keychain.read(api.api_origin()) is not None and os.path.isdir(member_config.paddock_dir())
