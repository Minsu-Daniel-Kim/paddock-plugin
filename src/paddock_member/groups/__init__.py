"""`paddock channels ...`: the member's Paddock channels (find, look at, join, ask to join, leave, share, manage), drawn
from the server's display shape. The package keeps its name `groups` (the server's internal name). Reads run at once;
every change runs only with the member's own words from the conversation (`--said`, run by their agent) or after the
member confirmed at their own terminal."""


def register(sub) -> None:
    from . import commands
    commands.register(sub)
