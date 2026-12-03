"""`paddock whoami` and `paddock devices [revoke <credential_id>]`.

- `whoami`: `GET /v1/me`: who this Mac is logged in as (handle, name, member id), the API origin and the data notice
  version accepted here. No token is printed.
- `devices`: `GET /v1/me/devices`, the member's devices (credentials) drawn from the server's display shape, then each
  device's id for `revoke`. `devices revoke <id>`: after the member confirmed (at their terminal, typing `revoke`, or their
  agent with the member's own words, `--said`), `POST /v1/me/devices/<id>/revoke`. Revoking this Mac's own device
  also removes its token from the Keychain (as `paddock logout` does).
"""

from __future__ import annotations

import json
import re

__all__ = ["register"]

REVOKE_WORDS = ("revoke",)
_UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


def _p(text: str) -> None:
    print(text, flush=True)


def cmd_whoami(args) -> int:
    from paddock_member import config as member_config
    from paddock_member.api import Api, ApiError
    from paddock_member.inbox.commands import source_agent
    from paddock_member.inbox.store import clean
    from paddock_member.profile.commands import login_hint

    try:
        api = Api()
        me = api.me(source_agent())
    except ApiError as e:
        _p(login_hint(e) or f"Could not reach the server to check ({e.kind}). Try again later.")
        return 1
    member_id = clean(me.get("member_id"), 36)
    handle, name = clean(me.get("handle"), 31) or None, clean(me.get("display_name"), 60) or None
    notice = member_config.accepted_notice_version()
    if getattr(args, "format", "markdown") == "json":
        _p(json.dumps({"member_id": member_id or None, "handle": handle, "display_name": name, "origin": api.origin,
                       "notice_version": notice}, ensure_ascii=False))
        return 0
    who = " ".join(x for x in (f"@{handle}" if handle else "(no handle yet)", f"({name})" if name else "") if x)
    _p(f"Logged in as: {who}")
    _p(f"- member id: {member_id or '-'}")
    _p(f"- Server: {api.origin}")
    _p(f"- Data notice: {'v%d accepted' % notice if notice else 'not accepted on this Mac'}")
    if not handle:
        _p("To pick a handle: `paddock profile set --handle <handle>`")
    return 0


def _devices(doc: dict) -> list[dict]:
    from paddock_member.inbox.store import clean

    data = doc.get("data") if isinstance(doc.get("data"), dict) else {}
    out = []
    for d in data.get("devices") if isinstance(data.get("devices"), list) else []:
        if isinstance(d, dict) and isinstance(d.get("credential_id"), str) and _UUID.match(d["credential_id"]):
            out.append({"credential_id": d["credential_id"], "label": clean(d.get("label"), 64),
                        "created_at": clean(d.get("created_at"), 40), "current": d.get("current") is True})
    return out


def cmd_devices(args) -> int:
    from paddock_member.api import Api, ApiError
    from paddock_member.inbox.commands import source_agent
    from paddock_member.profile import render
    from paddock_member.profile.commands import login_hint

    try:
        api = Api()
        doc = api.devices(source_agent())
    except ApiError as e:
        _p(login_hint(e) or f"Could not reach the server for your devices ({e.kind}). Try again later.")
        return 1
    if getattr(args, "devices_cmd", None) == "revoke":
        return _revoke(api, args, _devices(doc))
    if getattr(args, "format", "markdown") == "json":
        _p(json.dumps(render.safe_json({"display": doc.get("display"), "data": doc.get("data")}), ensure_ascii=False,
                      indent=2))
        return 0
    drawn = render.render(doc.get("display"))
    if drawn:
        _p(drawn)
    devices = _devices(doc)
    if devices:
        _p("Device ids (to revoke one: `paddock devices revoke <id>`):")
        for d in devices:
            _p(f"- {d['credential_id']}  {d['label'] or '-'}  {d['created_at'] or ''}{'  (this Mac)' if d['current'] else ''}")
    return 0


def _revoke(api, args, devices: list[dict]) -> int:
    from paddock_member.api import ApiError
    from paddock_member.auth import keychain
    from paddock_member.auth.login import _clear_inbox
    from paddock_member.inbox.commands import source_agent
    from paddock_member.profile.commands import confirm, login_hint

    target = next((d for d in devices if d["credential_id"] == args.credential_id), None)
    if target is None:
        _p("No device with that id in your devices; check the id with `paddock devices`. Nothing was revoked.")
        return 1
    shown = (f"Revoke this device's login: {target['label'] or '-'} ({target['created_at'] or '-'})"
             + (" (this Mac: revoking it logs this Mac out)" if target["current"] else "")
             + "\nA revoked device's token can never be used again.")
    go, _, _ = confirm(args, shown, REVOKE_WORDS)
    if not go:
        return 2
    try:
        api.revoke_device(target["credential_id"], source_agent())
    except ApiError as e:
        if e.kind == "not_found":
            _p("That device is already revoked or is not yours. Nothing was revoked.")
        else:
            _p(login_hint(e) or f"Could not revoke it ({e.kind}). Try again later.")
        return 1
    if target["current"]:
        try:
            keychain.delete(api.origin)
        except keychain.KeychainError:
            pass
        _clear_inbox()
        _p("Revoked. This Mac's token is removed from the Keychain too (logged out).")
        return 0
    _p("Revoked. That device's token no longer works.")
    return 0


def register(sub) -> None:
    w = sub.add_parser("whoami", help="who this Mac is logged in to Paddock as")
    w.add_argument("--format", choices=["markdown", "json"], default="markdown")
    w.set_defaults(func=cmd_whoami)
    d = sub.add_parser("devices", help="the devices logged in to your Paddock account; revoke one")
    d.add_argument("--format", choices=["markdown", "json"], default="markdown")
    dsub = d.add_subparsers(dest="devices_cmd")
    r = dsub.add_parser("revoke", help="revoke a device's login (you at your terminal, or your agent with --said)")
    r.add_argument("credential_id")
    r.add_argument("--said", help="the member's own words from this conversation asking for this, verbatim")
    r.add_argument("--session", help="the agent session reference (default: from the agent's environment)")
    d.set_defaults(func=cmd_devices)
