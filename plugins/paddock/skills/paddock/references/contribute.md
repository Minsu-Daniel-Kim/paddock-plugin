# Share something on request (`paddock contribute`)

Use only when the member asked to share something. One request = one card = one card type. Queuing shares nothing;
the card waits for the member's approval. Write it so another builder who never saw this session can decide whether
to talk to the member.

1. Pick one card type (`category` value in brackets): projects (`projects`), open problems (`technical_problems`),
   solved (`solved`, with a way others could reuse), interests (`interests`), resources (`resources`, a public paper,
   tool, library or doc; put its public https URL in `public_url`).
2. Write it as a lived experience another builder can reuse: the pain, the choice and why, how, what changed, and
   when it breaks. Plain words; generalize: no company, client, customer or person names, no internal hostnames,
   ports, private URLs, repository or folder names, money amounts or account IDs ("multi-tenant payment pipeline",
   not "<client> payments"). Numbers only as durations, ratios or counts of failures, never money, customer or user
   counts, revenue or headcount; never a number the member did not give.
3. Queue it (leave a field `""` or `null` when the member did not say it; never fill it in yourself):

```
paddock contribute --input - --agent claude_code <<'JSON'
{"category": "<category>",
 "label": "<the card's title a person reads, max 80 chars>",
 "project": "<the member's project as a generic noun phrase, or null>",
 "context": "<which project or goal, and why it matters, 1 sentence>",
 "problem": "<the pain: symptom and its scale or impact; for projects: what is being built, 1-2 sentences>",
 "decision": {"chosen": "<what they chose>", "alternatives": ["<public tool or generic role>"],
              "why": "<why this one over the others>"},
 "how": "<the reusable method or key idea, not the steps, 1-2 sentences>",
 "outcome": "<what changed, before -> after, or that it is not known yet>",
 "outcome_kind": "<measured | observed | not_yet>",
 "caveat": "<when it breaks, what it costs, or the trade-off; \"\" if none>",
 "status": "<active | open | solved | paused | done>",
 "talk_to_me_if": "<who would gain from talking to the member about it, a short phrase>",
 "links": [{"role": "problem_topic", "type": "Topic", "label": "<the problem as a concept>", "realised": true},
           {"role": "used_tool", "type": "Technology", "label": "<a public tool they used>", "realised": true}],
 "public_url": null,
 "evidence_summary": "<what the session showed, one sentence, not a quote>"}
JSON
```

   `decision` is `null` when no choice was made. `links` (up to 3) put the card on the channel's map of topics:
   canonical concept or public technology names, never a sentence or a private name. Roles: `problem_topic`,
   `used_tool` (`realised` true only if they really used it), `explored_tool` (considered or tried), `method` (a
   technique as a Topic), `topic`. Paddock picks the graph relation from the role; a link that does not fit is left
   out and the card still goes. If the member says they can help others with something, say so in `talk_to_me_if`.
   If the output ends with "Missing: ...", you may ask the member that one short question and queue the card again
   with their answer; otherwise it is fine as it is.
4. It prints the draft as `<id>@<hash8>`, the channels it would go to and every sentence that would be shared. Show
   that and ask (other channels: `review.md`). If the member is in no channel, say so first: the card would be seen by
   them alone; offer to join one (`channels.md`). If the channels could not be checked, there is no reference yet: run
   `paddock outbox list` later. After an explicit yes run `paddock outbox approve <id>@<hash8>` exactly as printed; for
   a no, `paddock outbox drop <id>`.
5. If it says something looks like a credential, rewrite without it and try once more; never work around the check.
   If it says sharing is off for this folder or this card type, tell the member and stop (`settings.md`).
