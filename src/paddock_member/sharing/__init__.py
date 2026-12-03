"""`paddock folders ...` (which folders on this Mac Paddock may read) and `paddock card-types ...` (which card types
are shared)."""


def register(sub) -> None:
    from . import commands
    commands.register(sub)
