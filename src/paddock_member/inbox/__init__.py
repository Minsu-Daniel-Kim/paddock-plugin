"""The Paddock inbox on the member's Mac: the agent hooks ask what is new (`live.py`, one short summary
request through `api.py`, the local copy when that fails) and put quoted previews into the agent session, the
background collector run keeps the count too, and `paddock inbox` / `paddock contact` talk to the server through
`api.py`. Answering an item or sending a message happens when the member asks their agent in the conversation (the
member's words go with it, `--said`) or types the command at their own terminal."""


def register(sub) -> None:
    from . import commands
    commands.register(sub)
