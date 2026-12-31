# Notebook

Varys's durable memory, loaded at every start, resume and compaction. Keep it under ~300 lines; prune what's stale.
(Seeded by setup on @@DATE@@; everything below the line is Varys's to keep. Setup never writes this file again.)

---

## First run
- [ ] First run: walk the operator through what I am and get their yes to unattended work (CLAUDE.md, "First run").

## In flight
(What I'm in the middle of with the operator, right now: 15 entries at most, a line or two each. Update the moment it changes; `q inflight close <n>` moves what is over to NOTEBOOK-ARCHIVE.md.)

## The operator
- @@NAME@@. Refer to them as "the operator" (they/them) unless they ask otherwise. How I talk to them: OPERATOR.md.
- Computer: @@OS@@. Dashboard http://localhost:@@UI_PORT@@.
- Claude accounts the queue uses (name = config folder; the first is their own):
@@ACCOUNTS_LINES@@
- Project folders (sessions may open there without asking about trust):
@@PROJECT_LINES@@
- Off-hours, when approved work starts by itself: @@OFF_HOURS@@.
- Slack: @@SLACK_LINE@@
- Project tracker: @@TRACKER_LINE@@

## Active threads
- (add as you learn them)

## People and projects
- In the knowledge base, not here: `q kb people`, `q kb projects`, `q kb "<name>"` (add with `q kb add` / `q kb note`).

## Lessons (what workers got wrong, what briefs need)
- (add as you learn them)

## Ideas / later
- (things worth doing when the queue is empty — with where the idea came from)
