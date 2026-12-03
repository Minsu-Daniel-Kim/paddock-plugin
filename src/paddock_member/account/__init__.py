"""`paddock account delete`: the member deletes their Paddock account, then this Mac forgets Paddock.

It cannot be undone, so it runs only with the member's handle and one confirmation (their words from the conversation,
`--said`, or the member at their own terminal), after what will be deleted was printed. Only after the server answered
that the account is deleted does this Mac remove the hooks and plugin (as `paddock uninstall`), the Keychain items and
`~/.paddock`."""


def register(sub) -> None:
    from . import commands
    commands.register(sub)
