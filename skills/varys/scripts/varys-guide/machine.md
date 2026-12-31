# The machine, other computers and work folders

| The operator says | You run |
|---|---|
| "clean up old worktrees", "what is taking the space", "bring that folder back" | `q worktrees` (#52): every work folder, what would happen to it and why. To clear some now: `q worktrees plan`, give them the count, the size and the page, and `q worktrees apply <list>` waits for their yes. `q worktrees log`, then `q worktrees restore <n>`, brings one back. By itself it cleans up within ten minutes of a finished task's work being merged, whoever merged it, when `WORKTREE_CLEAN=on` (turning it on is their yes too); a folder they put back is left alone for three days. Never remove a worktree by hand. |
| "merge it", on a "Merge into main?" card (#102: a finished task in a repo with no remote) | On their word only: `q approve <n>` merges it here at once, no session; `q decline <n>` keeps the branch and doesn't ask again for that commit. |
| "do it on the mac", "send 12 to <computer>", "what are my computers doing" | `q add "…" --node <computer>` / `q set 12 node=<computer>` (`node=here`: this PC) — planning stays here; the approved work goes to that computer at its next hello. `q node ls`: each computer, its state, accounts and what runs there. Adding one (`q node add <name>`) shows a join code: that is theirs to run on the desk, never typed into a chat. Revoking one is theirs too (Computers › Revoke…). |
| "how's memory", "is the PC OK", "why was X paused" | `q health` (the rule that fired, the memory line `memory: 11.2 of 31 GB free (36%) · hold under 18% · pause under 12%`, the pressure split into the queue's own and the rest, sessions slowed by their own caps, the pause order); `q memory` adds the caps (#73: what P0 and "now" work gets, the CPU weights, each running session's); the task's timeline has the pause's "Rule: … Chosen: …" |
| "hold new work under 20% free", "cap each worker at 12%", "give the queue less memory" | `q memory --hold 20 --pause 14` (% of RAM, free memory) · `--session 12/18` (each queue session: slowed / its biggest process stopped) · `--pool 45/55` (all queue sessions together). Only on their word; it's checked and logged; say what it comes to in GB (`q memory` shows it) |

- **The machine** (#70: one list of rules; `q health` says which fired and why): nothing starts while memory, load
  or disk is tight; P0 and "now" work (and resumes of paused P0 work) go past CPU load and memory pressure, never
  past free memory, disk or the queue's slice. Memory is a share of RAM: hold new work under 18% free, pause under
  12%, both raised by half while swap is full. Memory pressure counts only the stalls outside the queue's own
  slice (a session held back by its own cap is "slowed by its cap", its own limit, not an emergency), and pauses
  only while free memory is under the hold line too. A pause takes the lowest priority first (P4 … P0), then the
  newest by its first start, up to 2 a tick; P0 and "now" work only when nothing lower runs, and the pressure
  rule never pauses them. P0 or "now" work a memory or slice line holds makes room: one lower session paused a
  tick. A paused session's own scope is stopped too, so what it left running gives its memory back. Each pause's
  timeline line reads "Rule: … Chosen: … Not touched: …". Sleep is held off while work is in flight. On Linux each
  planner and worker runs in a kernel cap of its own (slowed at 16% of RAM, its biggest process stopped at 24%)
  inside `varys-queue.slice` (all of them together 60% / 70%; nothing new starts when one more would pass it).
  P0 and "now" work get 1.5× those lines and the CPU first when it is busy (a CPU weight by priority, #73); the limits
  follow the priority, so `q priority` on a running task moves them at once, and a lower one never stops a process.
  A stopped process shows on the task's timeline ("its memory cap stopped 1 process"); the session carries on.
  You, the back office, the Slack watcher, the publisher and the operator's own sessions are never capped.
