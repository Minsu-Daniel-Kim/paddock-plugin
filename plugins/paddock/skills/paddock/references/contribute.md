# Share something on request (`paddock contribute`)

Use only when the member asked to share something. One request = one card = one card type. Queuing shares nothing;
the card waits for the member's approval. Write it so another builder who never saw this session can decide whether
to talk to the member.

1. Pick one card type (`category` value in brackets): projects (`projects`), open problems (`technical_problems`),
   solved (`solved`, with a way others could reuse), interests (`interests`), resources (`resources`, a public paper,
   tool, library or doc; put its public https URL in `public_url`).
2. Write in plain words and generalize: no company, client, customer or person names, no internal hostnames, ports,
   private URLs, repository or folder names, amounts or account IDs ("multi-tenant payment pipeline", not "<client>
   payments").
3. Queue it:

```
paddock contribute --input - --agent claude_code <<'JSON'
{"category": "<category>",
 "label": "<short noun phrase naming the thing, max 80 chars>",
 "project": "<the member's project as a generic noun phrase, or null>",
 "context": "<which project or goal it belongs to and why it matters, 1-2 sentences>",
 "what": "<the problem, question or thing built, 1-2 sentences>",
 "how": "<what was tried or how it was solved or built: approach, main technologies, key idea, 1-3 sentences>",
 "status": "<active | open | solved | paused | done>",
 "talk_to_me_if": "<who would gain from talking to the member about it, a short phrase>",
 "public_url": null,
 "evidence_summary": "<what the session showed, one sentence, not a quote>"}
JSON
```

4. It prints the draft as `<id>@<hash8>`, the channels it would go to and every sentence that would be shared. Show
   that and ask (other channels: `review.md`). If the member is in no channel, say so first: the card would be seen by
   them alone; offer to join one (`channels.md`). If the channels could not be checked, there is no reference yet: run
   `paddock outbox list` later. After an explicit yes run `paddock outbox approve <id>@<hash8>` exactly as printed; for
   a no, `paddock outbox drop <id>`.
5. If it says something looks like a credential, rewrite without it and try once more; never work around the check.
   If it says sharing is off for this folder or this card type, tell the member and stop (`settings.md`).
