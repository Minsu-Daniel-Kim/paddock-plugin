"""`paddock profile show | set | hide | unhide`: the member's own profile on the Paddock server. Reads run right
away; a change runs when the member confirmed it at their own terminal, or when
their agent runs it with the member's own words from the conversation (`--said`)."""


def register(sub) -> None:
    from . import commands

    commands.register(sub)
