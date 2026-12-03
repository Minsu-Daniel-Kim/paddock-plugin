"""`paddock groups ...`: the member's Paddock groups (find, look at, join, request, leave, share, manage), drawn from
the server's display shape. Reads run at once; every change runs only with the member's own words from the
conversation (`--said`, run by their agent) or after the member confirmed at their own terminal."""


def register(sub) -> None:
    from . import commands
    commands.register(sub)
