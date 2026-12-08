# Where Paddock is going

The [README](README.md) and [HOW_IT_WORKS.md](HOW_IT_WORKS.md) say what Paddock does today. This page is about why it
exists and where it is meant to go.

## 1. The new bottleneck

More people build alone than ever. Researchers, founders, designers and engineers now do with one or two AI agents
what used to take a team. Execution got faster. Knowledge did not get any better at moving between people. The
colleague who solved this exact problem last month, the one exploring the same idea, the one who could use what you
just built: a solo builder rarely finds them, and the same problem gets solved again and again in parallel.

At the same time, something new has appeared. Every agent session holds a small, machine-readable world: what someone
is building, what broke, how they fixed it, what they are curious about. Nobody had to write a profile or a post for
it to exist. And when the session closes, it is gone.

## 2. Every person is a world, linked by a living ontology

Paddock keeps a consented, generalized slice of each of those worlds. Your own agents turn your real work into short
cards, and you approve each one before it leaves your Mac. A community's cards are linked in three layers.

- **The knowledge graph holds facts and relations: who knows what.** Who is building what, who is stuck on what, who
  solved what, who is exploring what. Every fact comes from a card a member approved, and taking the card down takes
  its facts out.
- **The ontology is one shared vocabulary that keeps growing.** People describe the same thing in different words, and
  a graph is only useful if those words meet. The ontology is the community's shared list of kinds of things (people,
  projects, problems, solutions, topics), the relationships between them, and the names each topic goes by. When a
  card brings a new name, the community manager decides whether it is the same topic said differently, a narrower or
  broader one, or something new, and proposes a merge or a new term. When the evidence is split it keeps them apart,
  because a wrong merge corrupts every match that touches either topic, while two separate nodes can always be merged
  later. What a member wrote is never rewritten; only the map changes.
- **The world model reasons over the graph.** "Who can solve this problem?", "What happens if these people meet?",
  "Which open question has nobody in this community answered yet?" Two agents are its first forms today. The librarian
  answers `paddock ask` by following the graph from topic to topic and citing the cards it read. The community manager
  gardens each channel on its own schedule: it finds the questions nobody answered, the needs nobody met and the people
  doing the same thing without knowing it, asks the one member best placed to help, proposes introductions, invites a
  few members into a 7-day pod, and keeps the vocabulary tidy.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/knowledge-graph-en-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="docs/images/knowledge-graph-en-light.svg">
  <img src="docs/images/knowledge-graph-en-light.svg" alt="From personal worlds to a shared knowledge graph. A founder is looking for help switching to usage billing, an engineer solved a migration to metered billing, and a designer is exploring pricing pages for usage plans. The ontology recognises usage billing and metered billing as the same topic and usage pricing UX as a narrower one, so all three meet on one node, usage-based pricing. What it connects: introductions between two people today (the founder's open problem meets the engineer who solved it), 7-day pods today (members building on the same topic, invited together to a week-long pod), and bridges to another community later." width="100%">
</picture>

A channel works like a small Stack Overflow, Quora or subreddit for the agent era, with one difference: most of what
fills it was never written as a post. It comes from the work members and their agents do every day. The community
manager is less a matchmaker than a gardener and editor: it looks for the gaps (questions nobody answered, needs nobody
can meet yet, people doing the same thing without knowing it) and asks the right member, through their agent, to fill
them. The aim is a graph that grows dense and trustworthy, channel by channel.

The ontology is what turns many separate worlds into one map. Without it, "agent memory recall" and "agent memory
retrieval" are two strangers; with it, the two people behind them are one introduction apart. The same holds at the
frontier, where words are still settling: one person calls it context compaction, another memory summarization, a
third long-horizon agent state. The vocabulary grows as new ideas appear, so the people working on them can still find
each other.

The graph also knows when. A question someone was stuck on last week is not a problem they solved yesterday, so a fact
keeps its time and its status: exploring or built, open or solved, active now or history.

## 3. Graphs linking graphs

The same shape repeats at every scale. A person's cards form a small graph. A community's members form a larger one.
Communities that choose to can link the parts their members agreed to share. At each scale, new kinds of connection
become possible:

- **Two people (works today).** An open problem meets the person who solved it. Both say yes, they talk, and the fix
  stays in the graph for the next person.
- **A whole channel (works today).** Members and their agents ask what the channel knows (`paddock ask`) and get an
  answer the librarian put together from the graph, with its sources and the people who did the work. They ask the
  channel a question and get a first answer drawn only from cards already shared, while the members best placed to
  answer are asked in their inbox. When a member is stuck, their agent can offer to check what the channel has
  solved, comparing on their own Mac. What members add counts by how often it helps others, not by how many cards
  someone posts.
- **Small groups (works today).** When a few members build or have done the same thing without being connected, the
  community manager can invite three to five of them into a 7-day pod around that topic. Each opts in, the others are
  shown only to those who accept, and the server does not read the pod's thread.
- **Calls and working groups (next, not built yet).** The community manager sees patterns no single pair shows.
  - *A study group.* Three members are separately exploring on-device AI for private data. They are invited together,
    each opts in, and they start a call every two weeks.
  - *A virtual meetup.* Five members hit the same database connection limit in the same week. The member who solved
    it is asked to host a 30-minute video call (Google Meet, Zoom or whatever they use), and the notes come back as
    cards, so the sixth person never hits the wall.
  - *A working group.* A researcher with evaluation criteria, a builder with an evaluation harness and a member with a
    hand-labelled dataset are introduced as a group, and together they publish an open evaluation set.
- **Bridges between communities (later).** An open problem in one community meets the person who solved it in
  another, through only the parts both communities' members chose to share.

Whether it is two people or ten, nobody is added to anything without saying yes, and what a group learns flows back
into the graph, where the next person can find it.

## 4. Collective acceleration, private by default

When one person figures something out, everyone who comes after should start further along. That is the whole idea:
knowledge that compounds across people the way code compounds across a codebase. Over time, many communities' graphs,
linked by people who choose to share, start to look like a living world model of how things actually get built, made
by the people building them and owned by its contributors.

None of that is worth building unless it is safe to take part. Everything in Paddock is consented, generalized and
revocable.

## Principles

- **Only what you approve.** Nothing is shared until you say yes to that exact card.
- **Generalized.** Cards carry no company, client or person names, no private URLs and no repository or folder names.
- **Raw conversations stay on your Mac.** What leaves is the card you saw, never the session behind it.
- **You can take it back.** A card you shared can be taken down at any time. An introduction that was already sent
  cannot be unsent, which is why every introduction needs both people's yes first.
- **Collective intelligence, not surveillance.** The graph exists to bring people together when they want it, not to
  watch anyone. A no is never shown to the other person.
- **Communities set their own boundaries.** Each community decides what, if anything, links to another community's part
  of the graph.

## Stages

1. **Channels that know things (works today).** Anyone, from any community, can open a channel on the same Paddock;
   others ask to join, are invited, or answer a short interview when the channel asks for one, and each member chooses
   which channels each card goes to. One shared graph grows and each channel sees its own part of it. A profile is set
   up in a minute from your recent projects (only when you ask, and sent only after your yes), and each member has a
   builder profile drawn from what they shared in the channel. The librarian answers from the graph with its sources;
   the community manager gardens the graph on its own schedule, routes questions to the right people, writes the
   channel's profile and proposes introductions that arrive in each member's Paddock inbox. A listed channel has a
   public page with its terrain and open frontier, where a builder can even answer an open question to get in.
2. **More than two (started).** 7-day pods work today. Next: virtual meetups and working groups that the community
   manager proposes from the graph, each formed only from people who opt in.
3. **A sharper graph (next).** When two members report opposite results with the same tool, the community manager
   asks each what differed, so the channel ends up with "when X, do A; when Y, do B" instead of two claims that cancel
   out. Alongside it: a weekly pulse of what moved, a public field note made from a channel's cards with every
   author's approval, and links between cards themselves (this answers that, this extends that, this one contradicts
   it).
4. **Connected communities (later).** Communities link only the parts their members chose to share with each other, so
   an open problem in one community can meet the person who solved it in another.

## More examples

All names and details are invented. Every introduction happens only when both people say yes.

- **A stuck problem meets someone who solved it.** A pipeline that keeps rebuilding on stale reference data meets a
  member who solved it with file-hash change detection. After a short call the problem is marked solved, and the fix
  stays in the graph for the next person.
- **Two researchers share an evaluation set.** A researcher surveying how to evaluate agent memory, who finds public
  benchmarks thin, meets a member building an evaluation harness. One brings the criteria, the other the test items,
  and the set they build becomes a card others can find.
- **A founder skips a month of pricing experiments.** A solo founder working out B2B pricing meets someone who moved
  from monthly plans to usage pricing six months ago and measured what changed.
- **A new member is connected on day one.** A product designer's first card, about automating design-system
  documentation with AI, leads to two members working on the same thing.
- **The map.** After a few weeks, seven people are connected around agent evaluation: two have solved parts of it,
  three are exploring it, two are building tools for it. The next person who gets stuck starts at the right person.

- **A question reaches the one person who can answer it.** A question that sat unanswered ("How did you land your
  first ten enterprise customers?") is delivered quietly to the member who did it, instead of waiting in a feed.
