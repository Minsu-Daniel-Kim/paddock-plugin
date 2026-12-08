# Paddock channels (`paddock channels`)

Members of a channel see each other's handle, name, bio, the topics drawn from the cards shared there and the cards
themselves (`paddock ask`, `references/ask.md`), and ask the channel questions (`references/questions.md`); introductions happen only inside one channel. A channel is open, request (an admin accepts or declines; the default) or
invite only (not listed). Changes run when the member asks, without `--said`; `join`, `share-existing`,
`sharing <slug> auto` and `request --share-profile` take the member's words in `--said "..."` (SKILL.md rule 1).

## Commands

| The member wants | Run |
|---|---|
| their channels | `paddock channels` |
| to find one ("find a channel about agent evaluation") | `paddock channels browse agent evaluation` |
| details, what it talks about | `paddock channels show <slug>`, `paddock channels topics <slug>` |
| who is in it | `paddock channels members <slug>`: one page (20 by default, `--limit` up to 30; narrow with `--topic "<topic>"`; each entry shows the member's project, topics and points). When it prints a "Next page" command, run it only if the member wants more. One person's full profile: `paddock channels member <slug> @<handle>` |
| points, the channel's profile, (admins) deciding a proposed profile | `references/channels-profile.md`: `paddock channels points <slug>`, `paddock channels profile <slug>`, `paddock channels profile approve <slug> <version>` or `reject` (the admin's words recommended) |
| to ask to join | the request steps below; withdraw with `paddock channels cancel <slug>` |
| to join with an invite link, or an open channel | `paddock channels join <link>` or `paddock channels join <slug>`: the join steps below |
| to leave | the leave steps below |
| to share their existing cards there too | `paddock channels share-existing <slug> --said "..."` (the default is not to) |
| to change whether new cards go there | `paddock channels sharing <slug> ask` or `off`; `paddock channels sharing <slug> auto --said "..."` (share new cards here: automatically / ask each time / no) |
| to talk to someone ("I'd like to talk to @sam") | the introduction request steps below |
| to create a channel | the create steps below |
| (admins) to change the description | show the new full description, then `paddock channels edit <slug> --description "<text>"` |
| (admins) to invite someone | `paddock channels invite <slug>` (a link for 25 uses and 30 days; `--uses <n>` and `--days <n>` only when the member asks for other values) or `paddock channels invite <slug> @<handle>` (30 days). The link is printed once and says: "Send just this link; the other person's agent does the rest." The member sends it to the people it is for |
| to invite someone for one open gap or question (an inbox hint suggests it) | `paddock channels invite <slug> --uses 1 --for-gap <id>` (or `--for-question <id>`), as the hint prints it. A note the invited person reads (`--note "<one line>"`, at most 200 characters) is shown in full and sent only on the member's words (`--said "..."`). Any member can invite unless the admins switched that off |
| (admins) whether members can invite, the interview for people who ask without an invite | `paddock channels settings <slug> --members-can-invite on` (or `off`) and `--interview auto` (or `admin`, `off`; auto: clear fits join at once and admins can revoke; admin: an admin decides each one) |
| the channel's weekly Frontier Pulse in the inbox | `paddock channels pulse <slug> on` or `off` |
| whether a channel fits them, before joining | `paddock channels fit <slug>` (`references/resonance.md`) |
| to join a channel that interviews, or answer its open question to get in; (admins) review applicants | `references/admission.md`: `paddock channels admission start`, `paddock channels apply` |
| (admins) open invites | `paddock channels invites <slug>`; take one back: `paddock channels invites <slug> revoke <invite_id>` |
| (admins) join requests | `paddock channels requests <slug>`; then `paddock channels approve <slug> @<handle>` (accept) or `paddock channels deny <slug> @<handle>` (decline) |
| (admins) remove someone, make someone admin | say what will happen, then `paddock channels remove <slug> @<handle>` or `paddock channels role <slug> @<handle> admin` |

## Steps

**Ask to join.** A request note is optional: offer one line for the admins (at most 200 characters) and leave out
`--note` if the member does not want one. Ask whether the admins should also see their topic summary. To show it, run `paddock channels request <slug> --share-profile --preview`,
show the summary as printed and keep its `summary_digest`. After the member's yes, run
`paddock channels request <slug> --note "<note>" --share-profile --summary-digest <digest> --said "..."`; without the
summary it is just `paddock channels request <slug> --note "<note>"`. If it answers that the summary changed, show
the new one and ask again. The answer arrives later in the inbox. If it answers that this channel interviews people
who ask to join, or `paddock channels fit` said so, follow `references/admission.md` instead.

**Join.** Run `paddock channels join <link>` (or `<slug>`) without `--said`: it shows the channel and what its members
will see, and joins nothing. Show it; only after the member says to join, run the same command with `--said "..."`. It
sends only the code to the Paddock server, never visits the link and opens no browser. An invite sent to the member's
handle arrives in the inbox and joins the same way. Afterwards, ask whether to share their existing cards there too,
and, if this is their first channel and they have no profile yet, offer the profile setup once (`bootstrap.md`).

**Leave.** Run `paddock channels leave <slug> --preview` and tell the member what it says (cards that stop being used
there, cards left in no channel, waiting introductions withdrawn; existing conversations stay). Only after their yes,
run `paddock channels leave <slug>`.

**Introduction request.** A reason is optional (at most 300 characters; the other person reads it): offer one, show it,
and after their yes run `paddock channels connect <slug> @<handle> --why "<reason>"` (without `--why` when they want
no reason). It always
answers the same way; the member hears back only if the other person accepts.

**Create.** Agree on a name, the kind (`--policy open`, `request` or `invite`) and, if the member wants them, a slug
(3–30 lowercase letters, digits and `-`; without `--slug` the server makes one from the name) and a one-paragraph
description (at most 600 characters; leave out `--description` otherwise). Show the full description and the sentence
`paddock channels create` prints (the description is public to everyone who finds the channel). After their yes, run
`paddock channels create --name "<name>" --policy request --description "<description>"` (add `--slug <slug>` when
they chose one).
