"""The one confirmation every group change needs, decided before any request is made.

Two ways, as for the inbox answers and the profile:
- **the member's words**: their agent passes what the member said in this conversation, verbatim (`--said`, 1-500
  characters). The words go to the server with the change (`member_words`, with a content-free reference to the agent
  session); what the change is about is printed to standard output first, so it is in the conversation too. Before
  they leave this Mac, secret-looking values (`local/secrets.py`), Paddock tokens and invite links or codes in the words
  and in an explicit `--session` are replaced by a placeholder (`redact_words`); the rest of the words is kept.
- **the member's terminal**: standard input is a terminal, no agent tool-shell marker is set, and the member types the
  confirmation word on `/dev/tty` after seeing what will change (`confirmed_in_terminal: true`). There is no `--yes`.

With neither, `Confirmation.open` says why and returns None, and the command ends before its first request. This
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

__all__ = ["NEED_CONFIRMATION", "Confirmation", "source_agent"]

# Gemini CLI's tool shell sets this (its run_shell_command documentation); the inbox markers cover Claude Code and Codex.
GEMINI_CLI_MARKER = "GEMINI_CLI"
NEED_CONFIRMATION = ("이 명령은 멤버가 이 대화에서 직접 요청했을 때만 에이전트가 멤버의 말을 그대로 --said \"<멤버의 말>\"에 넣어 "
                     "실행하거나, 멤버가 자기 터미널에서 직접 입력해 확인해요. 서버에 아무것도 보내지 않았어요. (Run by an "
                     "agent only when the member asked for it in this conversation, with their exact words in --said; "
                     "otherwise the member runs it in their own terminal. Nothing was sent.)")


WORDS_MAX = 500
SESSION_MAX = 200
_PADDOCK_TOKEN = re.compile(r"\b(?:pdt|plt)_[A-Za-z0-9_-]{8,}")
_INVITE_LINK = re.compile(r"\S*/j/[A-Za-z0-9_-]+\S*")
_INVITE_CODE = re.compile(r"\bpdg_[A-Za-z0-9_-]+")
EMPTY_WORDS = ("--said가 비어 있어요. 멤버가 이 대화에서 한 말을 그대로 넣어야 해요. 서버에 아무것도 보내지 않았어요. "
               "(--said must hold the member's own words from this conversation. Nothing was sent.)")


def redact_words(raw: object, limit: int) -> str:
    """The text with control and invisible characters removed and every credential-shaped part replaced: secret
    patterns of the client's scanner, Paddock tokens (`pdt_`, `plt_`), invite links (`.../j/<code>`) and codes."""
    text = clean(raw, 10_000, multiline=True)
    text = _PADDOCK_TOKEN.sub("[REDACTED:paddock-token]", text)
    text = _INVITE_LINK.sub("[초대 링크]", text)
    text = _INVITE_CODE.sub("[초대 코드]", text)
    text, _found = secrets.redact(text)
    return text[:limit] if limit else text


def _words(raw: str) -> tuple[str | None, str | None]:
    words = redact_words(raw, 0)
    if not words:
        return None, EMPTY_WORDS
    if len(words) > WORDS_MAX:
        return None, (f"--said는 {WORDS_MAX}자까지예요 (지금 {len(words)}자). 멤버가 이 요청을 말한 문장만 그대로 넣어 "
                      "주세요. 서버에 아무것도 보내지 않았어요.")
    return words, None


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

    @classmethod
    def open(cls, args) -> Confirmation | None:
        said = getattr(args, "said", None)
        if said is not None:
            words, why = _words(said)
            if words is None:
                _say(why or NEED_CONFIRMATION)
                return None
            return cls(words, _session_ref(args), None, getattr(args, "format", None) == "json")
        term = member_terminal()
        if term is None:
            _say(NEED_CONFIRMATION)
            return None
        return cls(None, None, term)

    def ask(self, shown: str, words: tuple[str, str]) -> bool:
        """Show what will change; at the terminal, go ahead only when the member types one of `words`."""
        if self.terminal is None:
            _say(shown.rstrip("\n"), err=self.quiet)
            return True
        self.terminal.write("\n" + shown.rstrip("\n") + "\n")
        typed = self.terminal.ask(f"계속하려면 '{words[0]}' (또는 '{words[1]}')를 입력하세요. 다른 입력은 취소예요: ")
        if typed in words:
            return True
        _say(f"'{words[0]}'를 입력하지 않아 서버에 아무것도 보내지 않았어요.")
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
