# Set up the member's profile (`paddock bootstrap scan`, `paddock bootstrap queue`)

A profile tells the member's channels who they are: what they built before (Historical), what they work on now
(Living) and what they are looking for or aiming at (Future). It is what other members see first and what the
community manager uses to welcome them and suggest people to meet. It takes about 30 seconds.

**When to offer it.** Right after the first `paddock setup`, or right after the member joins their first channel, if
they have no profile yet (`paddock outbox list --all` shows no "profile (setup)" draft that was sent). Offer once, in one
line ("Want me to set up your Paddock profile from your recent projects? About 30 seconds."). Also when the member asks
("set up my profile", "update my profile").

## Steps

1. **Look on this Mac.** Run `paddock bootstrap scan` (`--format json` if you prefer). It reads only on this Mac and
   sends nothing: recent git projects, the start of each README, the stack, commit months and public repository links.
   Folders the member switched off are never opened. Add `--root <folder>` for a folder the member names.
2. **Ask two or three short questions**, in one message:
   - their public GitHub, blog or site links (only the ones they say are public; a GitHub URL from the scan may be a
     private repository);
   - one line on their main work or something they built (and roughly when, if they want dates on it);
   - what they are looking for or aiming at now.
   If they want to leave a project out, leave it out.
3. **Write the profile with them**, from the scan and their answers only. Generalize: no client, customer or company
   names they do not want shared, no local paths, folder names of private work, internal hosts, amounts or secrets.
   Facts use these predicates (object `type` in brackets):
   - Historical: `WORKED_AT` (Organization), `FOUNDED` (Organization or Project), `BUILT` and `CONTRIBUTED_TO`
     (Project), `AUTHORED` (Publication), `EXPERIENCED_IN` (Topic or Technology), `USED` (Technology), `SOLVED`
     (Question, Topic or Technology). Add `valid` (`from`, `to` as `YYYY` or `YYYY-MM`, `precision`) when known.
   - Living: `BUILDING` (Project, `status` `active`), `EXPLORING`, `CAN_HELP_WITH` (Topic or Technology),
     `LOOKING_FOR` (Topic, Technology or Question, `status` `open`).
   - Future: `ASPIRES_TO` (Topic, Project or Question).
   Something the member offers others (mentoring, reviews, advice on a topic) is `CAN_HELP_WITH` that topic.
   A `post` of one or two short paragraphs in the member's voice is optional. Every fact cites evidence with
   `evidence_ids`: a public link (`source` `kind` `github` or `url`, `https` only) or, when there is no link, a one-line
   summary of what the member told you, with no `source`.
4. **Queue it.** Ask which channels should see it first if they have not said; add `--channels <slugs>` so the command
   prints the approve reference for exactly those:

```
paddock bootstrap queue --input - --channels <slug,slug> <<'JSON'
{"proposals": [
  {"predicate": "BUILT", "object": {"new": {"type": "Project", "label": "<generic name>",
                                            "description": "<one sentence>"}}, "evidence_ids": ["e1"]},
  {"predicate": "WORKED_AT", "object": {"new": {"type": "Organization", "label": "<organization>"}},
   "valid": {"from": "2021-03", "to": "2024-01", "precision": "month"}, "evidence_ids": ["e2"]},
  {"predicate": "BUILDING", "object": {"new": {"type": "Project", "label": "<what now>"}}, "status": "active",
   "evidence_ids": ["e2"]},
  {"predicate": "LOOKING_FOR", "object": {"new": {"type": "Topic", "label": "<what they look for>"}}, "status": "open",
   "evidence_ids": ["e2"]},
  {"predicate": "ASPIRES_TO", "object": {"new": {"type": "Topic", "label": "<aim>"}}, "evidence_ids": ["e2"]}],
 "evidence": [{"evidence_id": "e1", "summary": "<what the link shows>",
               "source": {"kind": "github", "ref": "https://github.com/<public repo>"}},
              {"evidence_id": "e2", "summary": "<what the member told you, one line, in your words>"}],
 "post": {"body": "<optional short story in their voice>"}}
JSON
```

5. **Show all of it and ask.** The command prints every fact and every sentence that would be shared. Show that
   output unchanged. A profile is never shared without the member's own words, even when "ask before sharing" is off,
   because it is the most personal thing Paddock sends. After their explicit yes, run the command it printed with their
   words verbatim:
   `paddock outbox approve <id>@<hash8> --channels <slugs> --said "<the member's words>"`.
   For other channels, `paddock outbox show <id> --channels <slugs>` prints the reference for those. A profile is not
   in the numbered batch of `paddock outbox list`; approve it on its own. If the member wants something changed
   ("yes, but drop that link"), change the JSON, queue it again (it replaces the earlier draft), show the new output
   and ask again: a yes counts only for the text it answered.
6. Tell the member in one line that it was shared and with which channels. The community manager may welcome them in
   their inbox with people to meet.

## Changing it later

`--update` sends a whole new version that replaces the shared profile, so start from what was shared: run
`paddock outbox list --all` and find the sent "profile (setup)" draft, which shows every fact and sentence. Keep what
the member still wants, change or add what they asked (a new scan is optional), then queue it with
`paddock bootstrap queue --update --input - --channels <slugs>` and continue at step 5: it needs the member's words
again, even when "ask before sharing" is off. Without `--update` a second profile is refused. A profile draft that was
never shared is simply replaced by the newer one.

## If something stops it

- Not signed in: nothing is read; finish the sign-in first (`references/me.md`).
- "looks like a secret value" or "a public link only": rewrite without it and queue once more; never work around it.
- "does not have the expected shape": fix what it names (a predicate a profile may not hold, a type the predicate does
  not take, a date not in `YYYY-MM`).
