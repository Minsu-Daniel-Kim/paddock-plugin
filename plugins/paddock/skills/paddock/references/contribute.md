# Share something on request (`paddock contribute`)

Use only when the member asked to share something. One request = one context card = one sharing category. Queuing
uploads nothing; the card waits for the member's approval. Cards made on request look exactly like the ones Paddock
drafts from sessions, so another builder who has never seen this session can decide whether to talk to the member.

1. Pick one category:
   - `projects`: something the member is building, as a whole
   - `technical_problems`: a non-trivial problem that is still open
   - `solved`: a non-trivial problem the member solved, with a way others could reuse
   - `interests`: a topic or technology the member is actively exploring
   - `resources`: a public paper, tool, library or doc (put its public https URL in `public_url`)
2. Write the card in plain words that make sense without this session, and generalize: no company, client,
   customer or person names, no internal hostnames, ports, private URLs, repository or folder names, amounts,
   account IDs, and never a key, token or password ("multi-tenant payment pipeline", not "<client> payments").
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

4. The command prints the draft as `<id>@<hash8>`, the groups it would go to and every sentence that would be
   uploaded. Show the member that text and those groups exactly and ask whether to share it (for other groups, see
   `review.md`). If it says the groups could not be checked, there is no reference yet: run `paddock outbox list`
   later. Only after an explicit yes for this draft, run
   `paddock outbox approve <id>@<hash8>` with the id and hash exactly as printed. For a no, run
   `paddock outbox drop <id>`.
5. If the command answers that something looks like a credential, rewrite without it and try once more; do not work
   around the check. If it answers that sharing is off for this folder, tell the member and stop.
