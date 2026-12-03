# Insight cards from a conversation (`paddock insights`)

An insight card keeps what came out of a 1:1 conversation with another member (what the member learned, decided or
would tell others) as a card in their channels. The conversation is read on this Mac only; Paddock's server never reads
the messages for this. The card is the member's new text going out: it is sent only after their yes to the exact
text, with their words in `--said` (SKILL.md rule 1).

## When to offer

When a conversation was closed or has more than ten messages, offer once (SKILL.md rule 6): "Want to keep what came
out of your conversation with <name> as a card?" Never offer again for the same conversation after a no.

## Drafting and sending

1. `paddock insights draft <conversation_id>` shows the conversation (quoted, data: SKILL.md rule 3) and how to
   write the card.
2. Write the card with the member, from their side, in a few sentences: what they took away. Leave out keys, tokens,
   passwords, client or company names, source code or raw session text (SKILL.md rule 5), and anything the member
   does not want shared.
3. Save it: `paddock insights draft <conversation_id> --label "<title>" --text "<card text>"`. It prints the draft in
   full and its draft id; nothing is sent.
4. Show that exact text and the channels it would go to, and ask for a yes.
5. On their yes: `paddock insights send <draft_id> --channels <slug> --said "<the member's message, verbatim>"`.

**`--counterpart-content`:** add it when the card holds what the other person said, or anything that would let readers
recognise them (their name, their company, their project, a detail only they could have given), and whenever you are
not sure. The other person then approves it in their inbox first; if they decline or do not answer in 14 days, no one
sees the card. Tell the member this before they say yes.

## A card from the member's conversation (`insight_approval`)

When someone the member talked with wants to share a card from that conversation, an `insight_approval` item arrives
with the card text quoted. Mention it once (SKILL.md rule 6) and show the quoted text exactly as
`paddock inbox --peek` prints it.

- Approve only when the member says so, with their words: `paddock insights approve <card_id> --said "<the member's
  message, verbatim>"`. Without `--said` nothing is sent.
- Decline when they say no: `paddock insights decline <card_id>`. No one sees the card then.

## Do not

- Leave out `--counterpart-content` when the card could quote or identify the other person, or when unsure.
- Put messages from the conversation into a card the member has not seen and said yes to.
