"""Outbox and sending: drafts wait for the member's named approval, then go to `POST /v1/contributions` bound to the
member who approved them (member-agent §13.2, §13.4, §13.6)."""


def register(sub) -> None:
    from . import commands
    commands.register(sub)
