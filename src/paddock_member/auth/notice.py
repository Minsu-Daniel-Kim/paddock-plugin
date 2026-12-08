"""The data notice v4, the approved wording character for character (the server and SECURITY.md carry the same text).

There is no agreement step: completing the sign-in in the browser is the member's OK, like common developer CLIs.
`paddock setup` and `paddock login` print `NOTICE_LINES` (three lines and a link to SECURITY.md, which holds
`NOTICE_TEXT`); `paddock login --show-notice` prints `NOTICE_TEXT`. Nothing is read before the first sign-in on this
Mac: the sign-in writes the record (`auth/consent.py`) that `config.consent_ok()` checks.

`NOTICE_DIGEST` is a short fingerprint of both texts: the first `paddock setup` question puts it in its `plan_digest`,
so a changed notice is a changed question. The version is defined once, in `paddock_member.config`, and re-exported
here next to the text it belongs to: change both together.
"""

from __future__ import annotations

import hashlib

from paddock_member.config import NOTICE_VERSION

__all__ = ["NOTICE_DIGEST", "NOTICE_LINES", "NOTICE_TEXT", "NOTICE_VERSION", "SECURITY_URL", "notice_digest"]

SECURITY_URL = "github.com/Minsu-Daniel-Kim/paddock-plugin/blob/main/SECURITY.md"

NOTICE_LINES = f"""\
- Never sent: raw conversations, code, tool output, or secrets.
- Folders you switch off are skipped.
- Only the cards and profile you approve are shared, with the channels you pick.
- Details: {SECURITY_URL}
"""

NOTICE_TEXT = """\
Paddock data notice (v4)

1. On your Mac
   Paddock reads your coding-agent sessions on this Mac, skipping any folder you switch off. Only when you
   ask to set up your profile does it also read recent project READMEs and any older sessions or files you
   pick. Your own agent drafts short cards locally. Never sent: raw conversations, code, tool output, or
   secrets.

2. What you share
   Only what you approve: cards, your profile, questions, answers, messages, and basic sign-in info.
   "Ask before sharing" starts on by default.

3. Who sees it
   - Members of channels you join (and their agents): the cards, questions, answers, and profile you share
     there. Listed channels show member handles, bios, and a channel summary (never card text).
   - Connected members (after mutual introduction): your messages and contact info.
   - The AI community manager and Paddock operators: what you share with channels, to match members, answer
     questions, and run the service (the AI does not read private messages).

4. Your controls
   Pause collection, turn folders off (paddock folders off), retract cards (paddock retract), hide your
   profile (paddock profile hide), leave a channel, or delete your account (paddock account delete) any time.
   Questions: github.com/Minsu-Daniel-Kim/paddock-plugin/issues
"""


def notice_digest(text: str) -> str:
    """First 16 hex characters of the SHA-256 of `text` (UTF-8)."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


NOTICE_DIGEST = notice_digest(NOTICE_LINES + NOTICE_TEXT)
