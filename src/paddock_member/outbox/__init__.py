"""Outbox and sending: drafts wait for the member's named approval, then go to `POST /v1/contributions` bound to the
member who approved them."""


def register(sub) -> None:
    from . import commands
    commands.register(sub)
