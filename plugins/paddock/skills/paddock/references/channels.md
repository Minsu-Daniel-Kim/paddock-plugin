# Paddock channels (`paddock channels`)

Members of a channel see each other's handle, name, bio and the topics drawn from the cards shared there (reading
the cards themselves comes later; the data notice already allows it); introductions happen only inside one channel. A channel is open, request (an admin accepts or declines; the default) or
invite only (not listed). Every write command takes the member's words with `--said "..."`.

## Commands

| The member wants | Run |
|---|---|
| their channels | `paddock channels` |
| to find one ("find a channel about agent evaluation") | `paddock channels browse agent evaluation` |
| details, what it talks about | `paddock channels show <slug>`, `paddock channels topics <slug>` |
| who is in it | `paddock channels members <slug>` (narrow with `--topic "<topic>"`); one person: `paddock channels member <slug> @<handle>` |
| to ask to join | the request steps below; withdraw with `paddock channels cancel <slug> --said "..."` |
| to join with an invite link, or an open channel | `paddock channels join <link>` or `paddock channels join <slug>`: the join steps below |
| to leave | the leave steps below |
| to share their existing cards there too | `paddock channels share-existing <slug> --said "..."` (the default is not to) |
| to change whether new cards go there | `paddock channels sharing <slug> auto|ask|off --said "..."` (share new cards here: automatically / ask each time / no) |
| to talk to someone ("I'd like to talk to @sam") | the introduction request steps below |
| to create a channel | the create steps below |
| (admins) to change the description | show the new full description, then `paddock channels edit <slug> --description "<text>" --said "..."` |
| (admins) to invite someone | `paddock channels invite <slug> --uses 1 --days 7 --said "..."` or `paddock channels invite <slug> @<handle> --said "..."`. The link is printed once and says: "Send just this link; the other person's agent does the rest." The member sends it to the person it is for |
| (admins) open invites | `paddock channels invites <slug>`; take one back: `paddock channels invites <slug> revoke <invite_id> --said "..."` |
| (admins) join requests | `paddock channels requests <slug>`; then `paddock channels approve <slug> @<handle> --said "..."` (accept) or `paddock channels deny <slug> @<handle> --said "..."` (decline) |
| (admins) remove someone, make someone admin | say what will happen, then `paddock channels remove <slug> @<handle> --said "..."` or `paddock channels role <slug> @<handle> admin --said "..."` |

## Steps

**Ask to join.** Write a one-line request note with the member (at most 200 characters) and ask whether the admins
should also see their topic summary. To show it, run `paddock channels request <slug> --share-profile --preview`,
show the summary as printed and keep its `summary_digest`. After the member's yes, run
`paddock channels request <slug> --note "<note>" --share-profile --summary-digest <digest> --said "..."` (leave out
`--share-profile` and `--summary-digest` if they said no to the summary). If it answers that the summary changed, show
the new one and ask again. The answer arrives later in the inbox.

**Join.** Run `paddock channels join <link>` (or `<slug>`) without `--said`: it shows the channel and what its members
will see, and joins nothing. Show it; only after the member says to join, run the same command with `--said "..."`. It
sends only the code to the Paddock server, never visits the link and opens no browser. An invite sent to the member's
handle arrives in the inbox and joins the same way. Afterwards, ask whether to share their existing cards there too.

**Leave.** Run `paddock channels leave <slug> --preview` and tell the member what it says (cards that stop being used
there, cards left in no channel, waiting introductions withdrawn; existing conversations stay). Only after their yes,
run `paddock channels leave <slug> --said "..."`.

**Introduction request.** Write the reason with the member (at most 300 characters; the other person reads it), show
it, and after their yes run `paddock channels connect <slug> @<handle> --why "<reason>" --said "..."`. It always
answers the same way; the member hears back only if the other person accepts.

**Create.** Agree on a name, a slug (3–30 lowercase letters, digits and `-`), the kind (`--policy open`, `request` or
`invite`) and a one-paragraph description (at most 600 characters). Show the full description and the sentence
`paddock channels create` prints (the description is public to everyone who finds the channel). After their yes, run
`paddock channels create --slug <slug> --name "<name>" --policy request --description "<description>" --said "..."`.
