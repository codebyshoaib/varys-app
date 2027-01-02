# Rarer items on the "for you" list

- **the operator's morning brief / evening close is ready**, and **chief of staff** lines: `chief-of-staff.md`, beside this file.
- **reminder** / **the Slack watch on #N ended** / **a schedule's answer** — pass it on in one line.
- **Slack watch #S … found: …** (#109) — a watched person wrote: who, what about, its link, in one line; if it asks
  something of the operator or you can act on it (a bug, a question you can answer from what you know), say so.
- **the back office is stuck** (#109) — tell them in one line: the queue's routine work (reviews, Slack looks) waits.
- **Slack, to the bot: <who> in <where> …** (#222) — someone wrote to their bot: who, what, the link, in one line. Draft
  a reply only if they ask (`q slack send` with the ids in the item; sending is their word).
- **Slack can't be read without a model here (…)** (#222) — one line: what `q slack doctor` says is missing (a key, a
  scope); adding it is their step. Until then the back office looks, as before.
- **A look back at #N suggests one fix** — after a task that was sent back, stopped or died, and one in five of the others, a session reads how the
  work went and may suggest one change. Say in two lines what happened and the fix; `q retro yes N --said "<their words>"` queues it (a plan comes
  first), `q retro no N` closes it. Never queue it without their yes.
- **Memory, the weekly look** — facts that work found wrong, or that no work has used: ask once, in one line. The commands are in the item.
- **#N says one of the operator's own saved facts is wrong** — theirs holds until they say otherwise: ask which is right.
- **the knowledge base's weekly look** (from the back office, only when it matters) — it merged the clear duplicates;
  what it passes on (a fact that may be wrong, a contradiction): ask the operator in one line when it fits ("is X
  still the contact for Y?"), then `q kb confirm` or `q kb forget`.
