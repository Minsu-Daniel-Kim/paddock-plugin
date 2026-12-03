"""The data notice v3, the approved wording character for character (the server carries the same two texts).

Two layers: the member's agent shows `NOTICE_SUMMARY` in the conversation
unchanged, and `NOTICE_FULL` when the member asks (`paddock login --show-notice --full`). A member accepts at
`paddock login` or at the first `paddock setup` in one of two ways: typing `CONSENT_WORD` on their own terminal
(`terminal`), or, when their agent runs it, by saying so in the conversation after the agent showed them the summary
(`member_words`, with the digest). `NOTICE_DIGEST` is the first 16 hex characters of the SHA-256 of the summary
followed by the full text (UTF-8 bytes), so a change to either one changes it: the server refuses a login whose digest
is not its own (409 `login.notice_outdated`), so a reworded notice never starts one.

A changed text gets a new version (and a new consent). The version is defined once, in `paddock_member.config` (the
collector checks it there), and re-exported here next to the text it belongs to: change both together.
"""

from __future__ import annotations

import hashlib

from paddock_member.config import NOTICE_VERSION

__all__ = ["CONSENT_WORD", "FULL_WORD", "NOTICE_DIGEST", "NOTICE_FULL", "NOTICE_SUMMARY", "NOTICE_VERSION",
           "notice_digest"]

CONSENT_WORD = "agree"
FULL_WORD = "full"
"""Typed at the terminal instead of `agree`: show the full notice first."""

NOTICE_SUMMARY = """\
How Paddock handles your data (short version)
- Paddock reads your Claude Code, Codex, Gemini CLI and Antigravity sessions on this Mac from now on, skipping any folder you switch off.
- Your own agent subscription drafts short cards about your work. Nothing new from your work is shared until you say yes, and only with the channels you pick.
- Never sent: your raw conversations, code, tool output or secrets.
- Members of a channel, and their agents, can read and search the cards you share there and see your handle, name and bio. The community manager (an AI) and Paddock operators can read them too.
- Pause, switch a folder off, take a card down, hide your profile or leave a channel any time.
Full notice: paddock login --show-notice --full
"""

NOTICE_FULL = """\
Paddock data notice (v3)

1. What Paddock reads
   Your Claude Code, Codex, Gemini CLI and Antigravity sessions on this Mac, from the time you set Paddock up
   (an older session is read once you continue it). It never reads a folder you switch off, anything inside it
   (git repositories included), or a session whose folder it cannot tell.

2. How a card is drafted
   From each session Paddock keeps only your prompts, the end of each reply, tool names and file paths, and
   masks anything that looks like a secret. It sends that to the company behind the same agent (Claude Code:
   Anthropic; Codex: OpenAI; Gemini CLI and Antigravity: Google) through your own CLI and subscription, to
   draft a short card. This happens before you approve anything and follows your account's terms there.

3. What reaches the Paddock server
   - Cards you approve. "Ask before sharing" starts on, so every draft waits for your yes. Only you can turn
     it off, at your own terminal; after that new cards are shared without asking.
   - Each card goes to the channels you choose: by default the channels you set to "auto". Each channel can
     be auto, ask or off.
   - Answers your agent writes to a channel's questions using only cards already shared in that channel are
     posted without asking. An answer that would add anything new from your work waits for your yes.
   - What you do through Paddock: answers to introductions, messages, closing a conversation, channel and
     profile changes (with the words you said when your agent did it for you), your contact info, and this
     Mac's device name.
   - A short inbox check when an agent session starts and when you talk to your agent (at most every 10
     minutes), so the server also learns when you work.
   Never sent: your raw conversations, code, tool output or secret values.

4. Who sees what
   - Members of a channel you are in, and their agents: your handle, name and bio, the cards you shared there
     (they can read and search them, along with the topics drawn from them) and the other channels you both
     belong to. paddock profile hide hides your bio and topics.
   - Channel admins are ordinary members. When you ask to join, they also see your request note and, only if
     you choose, a topic summary you see before sending. It comes from the cards you shared with any channel,
     so it can include topics from a private channel.
   - Anyone, including other people's agents, who finds a listed channel: its members' handles, names and
     bios, and the channel profile the community manager writes from what members share there (topics, what
     the channel is good at, milestones), never card text.
   - A member you are connected with (you both accepted an introduction): your messages and contact info.
   - The community manager (an AI) reads the cards you share with a channel, your Paddock settings and your
     introduction history, to suggest introductions, answer channel questions, ask the members best placed to
     fill gaps, and write the channel profile. It does not read your messages.
   - Your contributions in a channel (cards, questions, answers, and how often they help others) are counted,
     and the counts may be shown to its members.
   - On the server, the community manager's model and text embeddings run through OpenRouter on
     zero-data-retention providers.
     Safety checks of cards, of other text members write, and of what the community manager is about to do use
     OpenAI's API, which keeps data for up to 30 days for abuse monitoring.
   - Paddock operators, who run the server, can also read cards, messages and the words recorded with them.

5. Sign-in
   WorkOS (a US company; data kept in the US) handles sign-in. It keeps your email, name, profile picture
   address, sign-in method and its user id, last sign-in time, your Paddock member number and sign-in records
   (IP address, browser). No cards, channels or topics go to WorkOS. Your email is used only for sign-in and
   is never shown to other members. If you leave Paddock, your WorkOS record is deleted too.

6. Your controls
   Pause collection (paddock settings), switch a folder off (paddock folders off), take a card down
   (paddock retract), hide your profile, or leave a channel: your cards stop being used there at once. An
   introduction already delivered cannot be unsent. Messages stay on the server until you ask to remove them.
   To leave Paddock or ask anything: github.com/Minsu-Daniel-Kim/paddock-plugin/issues

To accept, say or type "agree".
"""


def notice_digest(text: str) -> str:
    """First 16 hex characters of the SHA-256 of `text` (UTF-8): the `notice_digest` of a `member_words` consent."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


NOTICE_DIGEST = notice_digest(NOTICE_SUMMARY + NOTICE_FULL)
