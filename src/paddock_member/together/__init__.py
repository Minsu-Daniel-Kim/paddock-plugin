"""Field Note approvals and Synthesis Pods (client v0.2.5, channel magnetism): `paddock field-notes` and
`paddock pods`."""


def register(sub) -> None:
    from . import commands
    commands.register(sub)
