"""The confirmation of a channel change, decided before any request is made.

From client v0.2.2 on, routine channel changes need none: without `--said` and
without the member's terminal the change is shown on standard output and sent with no confirmation (`optional`). Changes
that widen what others see keep needing one (`required`): `join`, `share-existing`, `sharing <slug> auto` and
`request --share-profile`. A confirmation that comes is sent and recorded. Two ways, as for the inbox answers and the
profile:
- **the member's words**: their agent passes what the member said in this conversation, verbatim (`--said`, 1-500
  characters). The words go to the server with the change (`member_words`, with a content-free reference to the agent
  session); what the change is about is printed to standard output first, so it is in the conversation too. Before
  they leave this Mac, secret-looking values (`local/secrets.py`), Paddock tokens and invite links or codes in the words
  and in an explicit `--session` are replaced by a placeholder (`redact_words`); the rest of the words is kept.
- **the member's terminal**: standard input is a terminal, no agent tool-shell marker is set, and the member types the
  confirmation word on `/dev/tty` after seeing what will change (`confirmed_in_terminal: true`). There is no `--yes`.

With neither, a required confirmation makes `Confirmation.open` say why and return None, and the command ends before its
first request. This
guards against an agent's mistake; it is not a security boundary against an agent allowed to run arbitrary code on
this Mac (SECURITY.md).
"""

from __future__ import annotations

import os
import re
import sys

from ..inbox import commands as inbox_commands
from ..inbox.store import clean
from ..local import secrets
from ..wording import NEED_CONFIRMATION, not_typed, type_to_confirm

__all__ = ["NEED_CONFIRMATION", "Confirmation", "source_agent"]

# Gemini CLI's tool shell sets this (its run_shell_command documentation); the inbox markers cover Claude Code and Codex.
GEMINI_CLI_MARKER = "GEMINI_CLI"


WORDS_MAX = 500
SESSION_MAX = 200
_PADDOCK_TOKEN = re.compile(r"\b(?:pdt|plt)_[A-Za-z0-9_-]{8,}")
_INVITE_LINK = re.compile(r"\S*/j/[A-Za-z0-9_-]+\S*")
_INVITE_CODE = re.compile(r"\bpdg_[A-Za-z0-9_-]+")
EMPTY_WORDS = "--said must hold the member's own words from this conversation. Nothing was sent."


def redact_words(raw: object, limit: int) -> str:
    """The text with control and invisible characters removed and every credential-shaped part replaced: secret
    patterns of the client's scanner, Paddock tokens (`pdt_`, `plt_`), invite links (`.../j/<code>`) and codes."""
    text = clean(raw, 10_000, multiline=True)
    text = _PADDOCK_TOKEN.sub("[REDACTED:paddock-token]", text)
    text = _INVITE_LINK.sub("[invite link]", text)
    text = _INVITE_CODE.sub("[invite code]", text)
    text, _found = secrets.redact(text)
    return text[:limit] if limit else text


def _words(raw: str) -> tuple[str | None, str | None]:
    words = redact_words(raw, 0)
    if not words:
        return None, EMPTY_WORDS
    if inbox_commands.is_placeholder(words):
        return None, inbox_commands.PLACEHOLDER_WORDS
    if len(words) > WORDS_MAX:
        return None, (f"--said takes up to {WORDS_MAX} characters (now {len(words)}): only the member's sentence "
                      "asking for this, verbatim. Nothing was sent.")
    return words, None


SAID_SECRET = ("Something in --said or --session looks like a secret value, a Paddock token or an invite link. Nothing "
               "was sent. --said holds only the member's words saying yes to the text shown, never code, logs or "
               "pasted work.")


def strict_problem(args) -> str | None:  # noqa: ANN001
    """Why the member's words of a client v0.2.5 send path (admission, application, field note, pod, settings, pulse)
    may not leave this Mac, else None: the older commands' check (`inbox.commands.check_words`: not empty, not a
    placeholder, at most 500 characters) and, refused rather than masked, anything the client's full scanner, the
    Paddock token or the invite rules match in `--said` or an explicit `--session`."""
    from ..knowledge.commands import local_problems
    said, session = getattr(args, "said", None), getattr(args, "session", None)
    if said is not None:
        _words_ok, why = inbox_commands.check_words(said)
        if why:
            return why
        if local_problems(clean(said, 10_000, multiline=True)):
            return SAID_SECRET
    if session is not None and local_problems(clean(session, 10_000, multiline=True)):
        return SAID_SECRET
    return None


def _session_ref(args) -> str | None:
    given = getattr(args, "session", None)
    if given is not None:
        return redact_words(given, SESSION_MAX) or None
    return inbox_commands.session_ref(args)


def _say(text: str, err: bool = False) -> None:
    print(text, flush=True, file=sys.stderr if err else sys.stdout)


def source_agent() -> str:
    if os.environ.get("CLAUDECODE"):
        return "claude_code"
    if os.environ.get("CODEX_THREAD_ID") or os.environ.get("CODEX_TOOL_CALL_ID"):
        return "codex"
    if os.environ.get(GEMINI_CLI_MARKER):
        return "gemini_cli"
    return "manual"


def member_terminal() -> inbox_commands.Terminal | None:
    """The member's own terminal, or None (an agent's tool shell, a pipe, no terminal)."""
    if os.environ.get(GEMINI_CLI_MARKER):
        return None
    return inbox_commands.open_terminal()


class Confirmation:
    """`words` (and `session_ref`) for the member's words, or a terminal to ask on."""

    def __init__(self, words: str | None, session_ref: str | None, terminal: inbox_commands.Terminal | None,
                 quiet: bool = False):
        self.words = words
        self.session_ref = session_ref
        self.terminal = terminal
        self.quiet = quiet          # `--format json`: what is shown before the change goes to standard error

    @property
    def at_terminal(self) -> bool:
        """True when the member confirms at their own terminal (`confirmed_in_terminal: true` is then sent)."""
        return self.terminal is not None

    @classmethod
    def open(cls, args, required: bool = False, strict: bool = False) -> Confirmation | None:
        """`required`: a change that widens sharing; otherwise a missing confirmation is fine. `strict` (the client
        v0.2.5 send paths): words or a session reference with anything secret-looking are refused (`strict_problem`),
        not masked."""
        if strict:
            why = strict_problem(args)
            if why:
                _say(why)
                return None
        said = getattr(args, "said", None)
        if said is not None:
            words, why = _words(said)
            if words is None:
                _say(why or NEED_CONFIRMATION)
                return None
            return cls(words, _session_ref(args), None, getattr(args, "format", None) == "json")
        term = member_terminal()
        if term is None:
            if required:
                _say(NEED_CONFIRMATION)
                return None
            return cls(None, None, None, getattr(args, "format", None) == "json")
        return cls(None, None, term)

    def ask(self, shown: str, words: tuple[str, ...]) -> bool:
        """Show what will change; at the terminal, go ahead only when the member types one of `words`."""
        if self.terminal is None:
            _say(shown.rstrip("\n"), err=self.quiet)
            return True
        self.terminal.write("\n" + shown.rstrip("\n") + "\n")
        typed = self.terminal.ask(type_to_confirm(words[0]))
        if typed in words:
            return True
        _say(not_typed(words[0]))
        return False

    def show(self, text: str) -> None:
        """Something the member should see before deciding, on the terminal when there is one."""
        if self.terminal is None:
            _say(text.rstrip("\n"), err=self.quiet)
        else:
            self.terminal.write("\n" + text.rstrip("\n") + "\n")

    def close(self) -> None:
        if self.terminal is not None:
            self.terminal.close()
            self.terminal = None

    def __enter__(self) -> Confirmation:
        return self

    def __exit__(self, *exc) -> None:
        self.close()
