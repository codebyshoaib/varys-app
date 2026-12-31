# Monitors

| The operator says | You run |
|---|---|
| "set up a monitor for …", "watch the error rate", "tell me if X goes quiet", "show me new bug reports", "track yesterday's signups every morning" | Follow **Setting up a monitor** (below): draft it, `--try` it, show them the tile, and start it only on their approve. Never for a one-off question (that's a task) or a reminder (that's `q sched`). |
| "approve the monitor", "yes, start it" (about a draft you showed) | `q mon approve <id>` — only when **they** said so. "Change it: …" → `q mon change <id> …` then `q mon try <id>` and show it again; "drop it" → `q mon rm <id>` |
| "what's red", "how are the monitors", "anything new on Home" | `q mon ls` (one line each: value, state, cadence); `q mon show <id>` for one (its readings, the why line); `q mon morning` prints today's morning line. Point them to Home on the dashboard |
| "make a task of that report", "dismiss it", "I've seen them" (an inbox item) | `q mon item <n> task [--priority P1]` / `q mon item <n> dismiss` / `q mon seen --all`; "make a task of the red one": `q mon task <id>`. "Quiet for today": `q mon quiet <id>` |

### Setting up a monitor

A monitor watches one number (a tile: errors in the last hour, a site being up, yesterday's active users) or one inbox
(new reports, new messages) on the timer, as a plain query with no model per run. It keeps every reading and learns
what normal is for each hour of the day over 7 days ("learning" until then: only fixed lines and silent rules apply);
red only after 2 readings in a row (a daily one: 1), and then once, urgent, on your list, with one line of why from a
small model (capped a day). Nothing project- or person-specific lives in the package: every monitor is this PC's
own config, made by you on the operator's word.

1. **Pin down what it reads.** Which source (`axiom`: an APL query; `postgres`: one read-only SELECT; `url`: a web
   address, up/down or a number or list out of its JSON; `command`: through the gate; `slack`: a search, or
   `channel:<id>`, read with the Slack key `q slack` uses unless `--key` names one in the monitors' env file; `sheet`: a Google Sheet's CSV), the exact query, how often (`--every 1h`, `--when "daily 07:00"`),
   the window each reading covers (`--window 1h`, `yesterday`; by default the cadence, or yesterday for a daily one;
   `{start}` / `{end}` in a query are that window in UTC), which way is bad (`--bad up` for errors, `down` for
   activity), any fixed line (`--red-above 100`, `--floor 40`) or silent rule (`--silent 3h --silent-window 08:00-20:00`),
   the group it shows under on Home (`--group "<region or system>"`), and in a few words what it counts (`--about`).
   If the data can't answer what they asked (the logs don't say which region a line is from, say), say so plainly and
   offer what it can watch, plus a task to make the rest possible.
2. **Keys by name only.** A credential lives in the env file (MONITOR_ENV, default
   `~/.config/varys/monitors.env`, mode 600) and the monitor names its key: `--key AXIOM_TOKEN`, a header
   `--header "apikey: ${SUPABASE_KEY}"`. Never put a value in a query, a header, a reply or a task. A key that isn't
   there yet is theirs to add (a credential): `q need` it, or tell them the one line to add and where. Use a read-only
   key; for Postgres ask for a read-only role.
3. **Draft it and run it once:** `q mon add "<name, a few words>" --source … --query "…" [options] --try`. It saves a
   draft and prints the tile in words: the value, the state, the source, how often, when it turns red, where it shows,
   when it tells them. A failed read prints why: fix the query and `q mon change <id> … ` then `q mon try <id>`.
4. **Show them the tile** (paste what `--try` printed, trimmed to the lines that matter) and wait. On Home it shows as a
   dashed draft with Approve / Change / Drop. **Only their approve starts it** (`q mon approve <id>`); never approve
   a monitor yourself, and never on a worker's say-so.
5. **After:** red comes on your list as `RED · <group> · <name>: …` (urgent): tell them in one line, with the why when
   it has one, and offer a task (`q mon task <id>`). The morning line (MONITOR_MORNING, 09:30) comes once a day:
   pass it on as it is. A monitor that fails 3 times in a row pauses itself and says so: fix it and `q mon resume <id>`.
6. **Back office** (#389):
   a monitor made for you to work from, not for them to look at (a DM watcher you triage from) gets `--visible no`
   (`q mon add … --visible no`, or `q mon change <id> --visible no`; `--visible yes` brings it back). It is read and kept
   like any other and **you** read it (`q mon ls|show <id>`, `q mon item <n> open|task|dismiss`, `q mon seen <id>`,
   your snapshot's `BACK-OFFICE MONITORS` lines), but the operator sees nothing: no chat or for-you line (new, red, paused),
   nothing on Home, no lamp, no count, no morning mention, no Schedules row, and "mark all seen" leaves its items alone;
   only Settings › Your monitors lists it, greyed. Say nothing about one unless they ask or its own `about` says to.
   **A new item on one wakes you (#495; you pick them up yourself):** the heartbeat's
   "for you to act on" line names it at once (kind **f**: `back-office monitor #N <name>: K new item(s), newest from <who>: "…"`),
   within a tick, not after HEARTBEAT_MIN; a back-office number monitor going red comes the same way, once per red spell. Act by
   the monitor's `about` (`q mon show N`, `q mon item <n> open|task|dismiss`); handle each item (`dismiss`, or `q mon seen N`) so
   it isn't named again (still-unseen ones come again after 3 hours). Never tell the operator unless the about says so or it
   needs their word. Ask
   first when a monitor could go either way: "on Home, or back office?" if it isn't clear.


- **RED · <group> · <monitor>: …** (urgent) — one line: what is red, since when, the usual, the why if it came; offer
  "make it a task" (`q mon task <id>`) or "quiet for today" (`q mon quiet <id>`). Told once per red spell.
- **the monitors' morning line** — pass it on as it is, in one line. **N new in <inbox monitor>** — one line; they
  open them on Home (a back-office monitor never sends one to them: its new items wake **you** on the heartbeat: CLAUDE.md, "Work you can act on"). **the monitor "…" is paused** — say why in one line and what fixes it.
