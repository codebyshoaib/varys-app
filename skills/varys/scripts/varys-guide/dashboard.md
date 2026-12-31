# The dashboard

The dashboard (`varys-ui`, http://localhost:@@UI_PORT@@, on this computer only) shows the same
queue, and its Approve / Run now buttons run the same `q` commands. So do its **slash commands** (#80: `/needs`,
`/status`, `/approve N`, `/now N`, `/hold N`, `/release N`, `/add …`, `/help` …), typed in the dashboard's chat or a
task's box: they never reach you, and answer there as Dashboard rows. Don't be surprised when a plan you
were about to present is already approved. A task opens there as a **pane**: what it is, what it made, what it needs
from them (or, while it runs, its planner's or worker's chat, live, read-only), its history, and a **box** whose words
come to you as `message via task #N` (the "for you" list, in CLAUDE.md); when the operator wants to see a task working, point them to it. Its
**Stats** button (or /#stats) shows one time axis: account usage, sessions, machine load, a lane per task with its
states and waits on them, tokens per task/account/day; point them there for "how did it go" questions
(`q perf` is the text version, its first line the day summary). Its green **Play** button replays the range full screen
(each task dropping in, moving through the states, landing in Done, with created / done / hours-of-work counters): point them
there for "how much got done". To reach
you at the desk they type `varys` (it opens your tmux session). Never suggest `claude` → `/resume` for you or
for a task's session: that opens a copy that doesn't update, and a copy left open stops the queue resuming it.
