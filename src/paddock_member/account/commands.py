"""`paddock account delete --handle <handle> [--said "<the member's words>"]`.

In this order, and the account is not touched unless every step passes:
1. What will be deleted, and that it cannot be undone, is printed (`WHAT_IS_DELETED`).
2. `--handle` must be a handle (the server checks it is the member's own: 400 `account.handle_mismatch` otherwise).
3. One confirmation: the member's words from this conversation (`--said`), or the member at their own terminal typing
   `delete` (`groups.confirm.Confirmation`, required). Without one, no request at all.
4. `DELETE /v1/me {handle, member_words | confirmed_in_terminal}` with an `Idempotency-Key` derived from the handle.
5. On `{status: deleted}`: this Mac forgets Paddock (`forget_this_mac`): the hooks and plugin are removed as
   `paddock uninstall --apply` does (under the setup lock, restored from backups on a failure), the Keychain items for
   this origin (member token, login poll token) are deleted, and `~/.paddock` is removed. Each step runs even when an
   earlier one failed, and what could not be removed is named, including a plugin the plan left out because its CLI
   (`claude`, `gemini`) is not on PATH.
6. When the server does not accept this Mac's login (no token, or 401: the account may already be deleted, for example
   when an earlier answer was lost and the retry's token is revoked), the member's confirmed request still removes
   Paddock from this Mac, and the output says plainly that the server could not confirm the deletion.
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import sys
import uuid

from .. import config as member_config
from ..groups.confirm import Confirmation, source_agent
from ..knowledge.commands import error_text
from ..wording import NEED_CONFIRMATION

NAMESPACE = uuid.UUID("3c8e1f52-9a7d-4b06-b2e4-7f05a1c9d38e")
NOTHING_DELETED = "Nothing was deleted."
WHAT_IS_DELETED = (
    "Deleting your Paddock account cannot be undone.\n"
    "On the server:\n"
    "- every card you shared is taken down;\n"
    "- your messages, contact info, inbox, routed questions and nudges are deleted;\n"
    "- you leave every channel (a channel you alone run passes to its longest-standing admin or member, or is "
    "archived when no one is left);\n"
    "- every device is signed out and your handle is freed.\n"
    "Introductions already delivered are not taken back.\n"
    "On this Mac: the Paddock hooks and plugin (as `paddock uninstall`), the login in the Keychain, and "
    "~/.paddock (drafts, settings, records).")
SENTENCE = "Delete the Paddock account @{handle} and everything above."
MESSAGES = {
    "account.handle_mismatch": "That is not the handle of the account logged in here (`paddock whoami` shows it). ",
    "confirmation_required": NEED_CONFIRMATION + " ",
}
_HANDLE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{1,28}[a-z0-9])$")


def _p(text: str = "", err: bool = False) -> None:
    print(text, flush=True, file=sys.stderr if err else sys.stdout)


def forget_this_mac(origin: str) -> list[str]:
    """Remove the hooks and plugin, the Keychain items for `origin` and `~/.paddock`. Returns what could not be removed
    (empty when everything is gone)."""
    from ..install import commands as install, setup_hooks
    left: list[str] = []
    try:
        plan = setup_hooks.plan("paddock", remove=True)
        left.extend(n for n in plan.get("notes") or [] if "not found on PATH" in n)
        if plan["changes"] or plan["commands"]:
            with install.setup_lock():
                log, ok = setup_hooks.apply_checked(plan, "paddock", remove=True)
            _p(log)
            if not ok:
                left.append("the hooks and plugin (run `paddock uninstall` later)")
    except install.SetupBusy:
        left.append("the hooks and plugin (another paddock setup was running; run `paddock uninstall` later)")
    except Exception as e:  # noqa: BLE001  the next steps still run
        left.append(f"the hooks and plugin ({type(e).__name__}; run `paddock uninstall` later)")
    delete = getattr(member_config.auth(), "delete_tokens", None)
    if not callable(delete) or not delete(origin):
        left.append("the login in the Keychain (Keychain Access, items named \"paddock\")")
    home = member_config.paddock_dir()
    try:
        if os.path.islink(home):
            os.unlink(home)
        elif os.path.exists(home):
            shutil.rmtree(home)
    except OSError:
        pass
    if os.path.lexists(home):
        left.append(home)
    return left


def cmd_delete(args) -> int:
    from ..api import Api, ApiError
    _p(WHAT_IS_DELETED)
    handle = (args.handle or "").strip().lstrip("@").lower()
    if not _HANDLE.fullmatch(handle):
        _p("\nGive the member's own handle with --handle <handle> (`paddock whoami` shows it). " + NOTHING_DELETED)
        return 2
    conf = Confirmation.open(args, required=True)
    if conf is None:
        _p(NOTHING_DELETED)
        return 2
    with conf:
        if not conf.ask(SENTENCE.format(handle=handle), ("delete",)):
            return 2
        api = Api()
        key = str(uuid.uuid5(NAMESPACE, f"account-delete:{handle}"))
        try:
            doc = api.delete_account(handle, key, source_agent(), member_words=conf.words,
                                     session_ref=conf.session_ref, confirmed_in_terminal=conf.at_terminal)
        except ApiError as e:
            if e.kind in ("no_token", "unauthenticated"):
                return _forget_unconfirmed(api.origin)
            if e.kind == "unknown_result":
                _p("Not known whether the server deleted the account. Running the same command again is safe.")
            else:
                _p((MESSAGES.get(e.reason or "") or MESSAGES.get(e.message_code or "") or error_text(e) + " ")
                   + NOTHING_DELETED)
            return 1
    data = doc.get("data") if isinstance(doc.get("data"), dict) else doc
    if data.get("status") != "deleted":
        _p("The server's answer did not say the account was deleted. Nothing on this Mac was removed; `paddock "
           "whoami` shows whether the login still works.")
        return 1
    _p(f"\nThe Paddock account @{handle} is deleted.")
    return _report(forget_this_mac(api.origin))


def _forget_unconfirmed(origin: str) -> int:
    """The server did not accept this Mac's login: remove Paddock from this Mac anyway (the member asked to delete
    the account) and say that the server could not confirm it."""
    _p("\nThe server did not accept this Mac's login, so it could not confirm the account is deleted. It may already "
       "be (a deletion signs every device out). Paddock is now removed from this Mac. If the account still exists, "
       "sign in again (`paddock login`) and run this command again, or ask in the issues of Paddock's public "
       "repository.")
    _report(forget_this_mac(origin))
    return 1


def _report(left: list[str]) -> int:
    if left:
        _p("This Mac could not remove: " + "; ".join(left) + ".")
        return 1
    _p("This Mac no longer has Paddock's hooks, login or data. To remove the program too: `uv tool uninstall "
       "paddock-member`.")
    return 0


def register(sub) -> None:
    a = sub.add_parser("account", allow_abbrev=False, help="your Paddock account: delete it")
    asub = a.add_subparsers(dest="account_cmd", metavar="<subcommand>", required=True)
    d = asub.add_parser("delete", allow_abbrev=False,
                        help="delete your Paddock account and Paddock's data on this Mac (cannot be undone)")
    d.add_argument("--handle", help="your own handle, as `paddock whoami` shows it")
    d.add_argument("--said", help="the member's own words from this conversation asking to delete the account, "
                                  "verbatim (or confirm at your own terminal)")
    d.set_defaults(func=cmd_delete)
