# Varys

**One Claude Code session that runs the work on your computer. You say what you want; it plans it, runs it while
you sleep, and asks you only what matters.**

- **One session to talk to.** Tell Varys what you want in plain words: at your desk, from its own app on your
  phone (chat, one-tap approvals, notifications, and a hands-free call), from the Claude app, or by Slack DM.
- **Plans before it acts.** Every task gets a short plan you approve, change or drop. Then a worker session does it.
- **Works while you sleep.** Approved work starts by itself overnight, spread across your Claude accounts within
  their limits, and never past what your machine can take.
- **Asks only what matters.** Production deploys, messages to people, payments, credentials: those come back to you
  with the exact command. Everything else, it just does.
- **You can watch it.** A live dashboard on your computer shows every task, what needs you (one short decision
  per task) and what finished that you haven't looked at yet, as two buttons with counts.

The first lane is **Lists** (#392): your running lists as a sheet, what waits on you first (orange), then the newest open items; a box ticks an item (5 s Undo), its words open the Lists page at it, "Open Lists ›" opens the page. The tasks that used to stand in Inbox wait in Planning as pale cubes beside the dark ones a planner is working on.

The dashboard opens on this scene, in 3D, or drawn flat in 2D on a computer without graphics acceleration (it picks
for you and says why; Settings › Appearance › View, or the 3D | 2D switch on its tool bar).

## What you get

- **A queue with plans.** "Add …" queues a task; a planner session writes what, why, the approach, the size and what
  it will need from you. Nothing starts until you say yes ("just do it" skips the plan for small things).
- **Overnight work.** Approved work waits in *Up next* and starts by itself in your off-hours (19:00–07:00 by
  default, plus whole days off such as the weekend, and holidays by date), your own order first, then by priority. "Do it now" jumps the line.
  The dashboard's **Schedule** shows the rules in force, then every waiting task in the order it will start and what
  holds it; drag or ↑ ↓ to change the order. A follow-up can wait for another task ("after #11") and moves with it.
- **A gate that keeps you in charge.** Workers run unattended, but anything only you should decide stops and comes
  back to you as a parked step: production pushes, merges and deploys, writes to production databases, anything sent
  to people, payments, credentials, deleting what the run didn't make, changes to the machine.
- **Tracking you can read.** Each task keeps a short timeline of what was done and why, the links it made (PRs, docs,
  pages), its report, and its own sessions' chat, live. Stats puts usage, sessions, machine load and every task on
  one time axis; **Play** replays it, as above.
- **Limits respected.** It reads each Claude account's 5-hour and weekly usage, stops taking new work before the
  limit, keeps the last 10% of your own account for you, and holds back while memory or CPU is tight.
- **A machine that stays usable.** Memory limits are a share of your RAM, so the same settings fit any computer:
  new work waits under 18% free, a session is paused under 12% (both raised by half while swap is full), the lowest
  priority first: urgent (P0) work and what you started with "now" are paused only when nothing lower runs. On Linux
  each planner and worker also runs in a kernel memory cap of its own (slowed at 16% of RAM, its biggest process
  stopped at 24%), and all of them together in a slice capped at 60% / 70%, so a heavy test run slows its own
  session instead of freezing your desktop; the guard leaves those slow-downs out when it judges the machine.
  Varys and your own sessions are never capped.
- **A quiet chat.** Your conversation with Varys is only your conversation. A small back-office session does the
  queue's routine work out of sight (Slack watch checks, reviews of finished work, scheduled asks, misses). What you
  should hear waits on a "for you" list: Varys adds it to its next reply as one "Also:" line, or a heartbeat
  brings it: every tick looks at the list (a script, no model), and when something is new and you've been quiet for a
  few minutes, Varys tells you in one short message, at the desk or on your phone (with a push to the Claude app
  while you're away), at most once every 8 minutes. Nothing new, nothing said. Quiet hours, if you set them, keep it to
  the desk. Only urgent things (a production step on an urgent task, a reminder you set, your own Slack DM) come at
  once, and never while you're typing. The dashboard's chat folds what the back office did into one row you can open.
- **It never loses its place.** The queue is the record: plans, steps, reports, what you haven't been told yet.
  Varys is restarted and re-briefed from it automatically.
- **It remembers who and why.** A knowledge base of the people, projects and decisions your work touches, kept in the
  queue. Each fact says who recorded it, when and where it came from (a task, a thread, a hand-off file, the chat),
  with your own words kept apart. The queue fills it as tasks land: tasks are linked to the people and projects they
  name, and your approvals, changes and drops become the decisions log. Planners and workers add what they learn.
  Varys reads it at every start and before every compaction, and every planner and worker gets the pages its task
  names. Its **People** page (beside Schedules) shows it all; Forget or Confirm any fact there. No secrets, no phone
  numbers or emails unless you ask, colleagues summarised and never quoted.
- **It keeps the documents you're sent.** Paste a link or a file in the chat and say "save this": the whole text is
  saved on your computer as Markdown, indexed and searchable (`q doc`), tied to the people and projects it's about,
  and every planner and worker whose task names them is told where it is. A file or a public link is saved at once; a
  private Google Doc, a Slack file or a claude.ai page is read by the back office with your account, and a scanned PDF
  is read page by page. Read any of them on the People page's **Docs** tab.
- **It keeps your running lists, off the board.** "Start a list of …", "add to Tuesday's list: …", "9 waits on the
  training lead", "make 3 and 6 tasks": Varys keeps named checklists in the queue, each item with who said it,
  when and where, and where it stands (open, a task it follows live and ticks when the task is done, waiting on you or
  someone, decided, done, dropped). You see and tick them on the dashboard's **Lists** page (beside People, with an
  orange count of what waits on you) and on the phone (the round button beside ⋯, a 5 s Undo on every tick), never on
  the board or the table. Varys's snapshot carries them, so a list survives a compaction, and it hears what you
  ticked on its next turn. `q list import` turns a Markdown checklist file into lists.
- **It talks your language.** Setup (or the dashboard, the first time you open it) asks who you are. An engineer
  gets the technical record (files, branches, PRs, numbers); a product person gets plain words (what changed for
  people, what's wrong, what you decide); a productivity person gets the plainest (what was done, what's wrong, what
  you need to do). It reaches Varys's replies, the plans, progress lines and reports sessions write, Needs you,
  Finished and the dashboard's own labels. Each answer also picks a theme and a manner; change any part
  under Settings › Appearance.
- **Monitors and a Home page.** "Set up a monitor for …": Varys drafts the query (Axiom, read-only Postgres, a web
  address, a command, Slack or a Google Sheet), runs it once and shows you the tile; nothing runs until you approve it.
  The timer then runs it as a plain query, no model, keeps every reading and learns what normal is for each hour of the
  day over a week, plus fixed lines and "silent" rules (nothing for 3 hours between 08:00 and 20:00). Red only after two
  readings in a row, and then once, urgent, with one line of why from a small model (a few a day at most). The
  dashboard's **Home** tab (first on a phone) shows one morning line, the red cards, what's new in your inboxes (new
  reports: open one, make it a task, dismiss it) and the tiles by group with a sparkline each. The scene shows them too,
  on a console along the table's front edge: a lamp per monitor with its number, a section per group; red glows, and a
  lamp that turns red while you look rings out once. Press a lamp for its readings. Keys are read from an env file by
  name, never stored. A monitor can be **back office** (`--visible no`): Varys reads it and works from it, and you
  see nothing of it, no chat line, nothing on Home, no lamp, no count; Settings › Your monitors lists it, greyed.
- **A desktop app.** A Varys icon in your app launcher: one click starts whatever is down (the dashboard, the
  timer, Varys itself) and opens the dashboard in its own window, where you talk to Varys without Claude
  Code.
- **Cards, not walls of text.** What planners and workers write for you comes as short fields `q` checks against word
  caps (it refuses a longer one and says where the rest goes): a report is its outcome in one line, where it is on your
  workspace's stages (say `sandbox → staging → production`; set per workspace, none by default), up to three changes,
  what's worth knowing and the evidence as chips; a step that needs your OK is a card by its kind (production, a data
  write, a message, a key, a delete) with the risk and the undo on one line and "approve after …" when it waits on
  someone; a question has its answers as buttons. The long form is one tap away, and the Slack DM is built from the
  short fields only. Pages only you read (mockups, screenshots) open inside the task, served from this computer.
- **Every setting in one place.** The gear (top right, in both views, on a phone too) opens Settings: the theme and
  Varys's look, each account's caps, the machine's lines, off-hours, workspaces, the models. One line a row; its
  (i) says what it does, which key it writes and its default; rows nobody changed fold under More, and Find still
  finds them. Edits are checked and listed under Recent changes.

## How you use it

Talk to Varys in plain words. Nothing else.

| You say | What happens |
|---|---|
| "add fix the flaky checkout test" | queued; a plan arrives within minutes |
| "approve" / "change X" / "drop it" | the plan goes to a worker / back to the planner / away |
| "just do it" | skips the plan |
| "do 7 now" | jumps the line (limits and memory still rule) |
| "7 is urgent" / "7 can wait" | its priority, P0 urgent … P4 someday |
| "tonight do 9 first, then 7" | your order for the night |
| "not yet" / "go ahead with 8" | on hold / released |
| "do 12 once 11 is done" | 12 waits for 11 and sits under it in the Schedule |
| "what's going on?" / "status" / "what needs me?" | a short answer that starts with what happened since you last wrote (what finished, went live, started, needs you, was sent), however you wrote; the dashboard says the same in one line under Needs you and Finished, whose Needs you shows one decision per task |
| "got it" (after it lists what finished) | marks that work seen; the dashboard's Finished count drops (what a welcome-back named already counts as seen) |
| "is #14 done?" / "approve done 14" / "send #12 back, ship it to prod" | a finished task waits as **Done?** (a pale, dashed ✓? cube at the Done? step, just before Done; still counted as waiting on you) until you approve it: the dashboard's Approve done / Send back…, the phone's Done? chip, or `/done-approve 14` and `q send-back 12 "…"` typed in the chat. Varys closes a task only when your own latest message asks for a task by name ("447 done 377 done": each task its own done; any message of the last hour counts, once per task), or is a plain "lgtm"/👍 to the one Done? line it just put to you (`q done-approve N --on-their-word`; one task, the quote on its timeline) (Settings › Queue › Done needs your OK turns it off) |
| "stop everything" / "carry on" | pause / resume |
| "shut down" / "start" | Varys, the timer and new work stop until you open the app (or say start) |
| "call me Sam, and I'll call you Don" / "use the Harbour theme" | how you address each other, and the dashboard's look |
| "I'm not technical" / "talk plainer" / "I'm an engineer" | how technical every text is, from replies to the dashboard's labels |
| "add another account" | a sign-in link for you, then you send the code; the rest is set up for you |
| "add the field team's spare seat as a token" | a sign-in link to open as that seat's account; you send the code back; a one-year token is checked and kept in that seat's settings only |
| "renew second" | a new sign-in (or a new token on a token seat): one link, one code |
| "hand third to the field team, nights only, keep them 35%" | third is filled only in off-hours and stops at 60% of its week; "take third back" undoes it |
| "check Slack for Sam every 10 min until Friday" / "remind me at 5pm" | a schedule: it tells you when something changes |
| "set up a monitor for the error rate" / "tell me if signups go quiet" | a monitor: Varys drafts the query, runs it once and shows you the tile; it starts on your approve and shows on Home |
| "add a workspace for ~/src/app, call it App" | tasks about it then run in that folder, with its own rules |
| "let second go to 95 this week" | the account's limits (also the dashboard's Limits → Edit), checked, with an audit line |
| "let workers use sonnet" / "hold new work above load 2.5" | a setting (also the dashboard's Settings), checked, with an audit line |
| "is the phone link on?" / "how do I open it on my phone?" | where the link stands, its address, and the one step left, if any (also Settings › Phone) |
| "who's our contact for the rollout?" / "why are we doing #7?" | answered from the knowledge base, with the source and date |
| "remember that Sam owns the billing page" / "forget that" | a fact on Sam's page, in the knowledge base (also the dashboard's People) |
| "pin this", `q pin add <link>`, a ☆ on a task's page, `/pins`, `gb` | the links you open often, one tap away: the Pins page, Home's strip, the phone's star; what you open most is offered to pin |
| "start a list of the issues from today's talk" / "add to it: …" / "tick 3" / "make 3 a task" | a running list (also the dashboard's Lists page and the phone), off the board |
| pull a message right (phone), its ↩ Reply (desk), or Alt+↑ in the box, then write | a reply, like WhatsApp's: the quote sits above your words, and Varys is told what you are answering |

### Copy on hover

In the chat, hovering a link, a file path or command in code, a code block or a link card shows a small copy button: one click copies
the raw address (not its label), the text as typed or the whole block. On the phone a long press does the same and does not open the link.
Selecting words in the chat or in a task's window shows the same button beside the selection; it copies exactly what is selected, as plain text.

### Keyboard

The desk dashboard (all three views: 3D, 2D and text) is fully drivable from the keyboard, vim-style. The phone app has no key
layer. Press `?` on the dashboard for the sheet; it is written from the same key table the code uses, so it cannot drift.
The focus ring, the mode line (bottom left) and the key badges on buttons appear only after you press a key, so a mouse
user sees nothing new. Settings › Appearance › Keyboard (`KEYS=vim|off`, default `vim`), or `:set keys off`, turns it all off.

| Keys | What they do |
|---|---|
| `j` `k` · `h` `l` | next / previous task, in layout order (lane by lane, P0 first) · the lane to the left / right |
| `gg` `G` · `357G` · `⌃d` `⌃u` | first / last · task #357 · half a page; any move takes a count (`5j`) |
| `/` then `n` `N` | search task titles and `#numbers` (on a page: the text on it) |
| `⏎` / `o` | open the task under the cursor, a "+N more" tile's lane list, a Done pile, a Lists-lane row's item on the Lists page |
| `x` | tick the Lists-lane row under the cursor (5 s Undo) |
| `a` `A` `c` `s` | its main button (Approve, Plan now, Run now, OK, Answer), its next button (Just do it, Approve the steps, Redo), Change…, now |
| `p` `P` · `+` `-` | hold / release · priority up / down |
| `dd` · `X` | drop · decline the plan; both ask first (`y` yes, any other key no) and ignore a count |
| `yy` · `m` `u` | copy "#N title" · mark seen / undo |
| `gh gq gs gw gi gp gl gc gb` | Home, Queue, Schedule, Schedules, Stats, People, Lists, Settings, Pins |
| `gn gf ge` · `gv` · `gt gT` · `zz` | Needs you, Finished, Problems · next view (3D, 2D, text) · next / previous tab in a pane · reset the 3D view |
| `i` `I` · `Esc` | the Varys chat, centred, box focused · the task's own box (INSERT: letters are letters; the first Esc leaves the box and keeps your words, the next closes the layer) |
| `:` | the command line: `:approve 357 note`, `:hold 357`, `:now 357`, `:plan 357`, `:add words` (the chat's `/` commands, run through `/api/slash`), and `:home :stats :3d :2d :text :drop N :decline N :go N :ok N :redo N words :priority N P1 :set keys off :357`; Tab completes |

Inside a page (People, Lists, Home, Schedule, the side lists) `j` `k` move between rows and `⏎` opens one; elsewhere they scroll.
Keys never act while you type in a box, during IME composition, or with a modifier held (browser keys such as ctrl-w stay yours;
`⌃d` / `⌃u` are the exception, kept from the browser's bookmark / view-source in NORMAL mode). Play, the Stats chart, Schedule's
reorder handle and an open `/` menu keep their own keys.

## Install

As a Claude Code plugin:

```
/plugin marketplace add codebyshoaib/varys-app
/plugin install varys@varys
/varys-setup
```

Or from a clone, in a terminal:

```
git clone https://github.com/codebyshoaib/varys-app && cd varys-app
./setup.sh --plan        # what it would do; nothing changes
./setup.sh               # asks a few questions, then installs
```

It needs Linux with systemd or macOS, python3 3.9+, tmux, git, and Claude Code logged in with a claude.ai account
(Remote Control needs one; an API key can't connect). **Windows 11 runs natively, no WSL: experimental**, see below.
Setup asks for your name, which Claude accounts the queue may use (it finds every `~/.claude*` folder with a login;
one is enough), your project folders, who you are (an engineer, a product person, a productivity person, or in your
own words: it sets the colours, Varys's manner and how technical its words are; skip it and the words are plain
until the dashboard asks), and off-hours; optionally a Slack bot (your DMs reach Varys), beads (a project tracker)
and, on KDE Plasma or a Mac, the queue on your lock screen. An agent passes the same
answers in a file: `./setup.sh --help` lists them.

**On Windows (native, no WSL; experimental).** In PowerShell, from the clone:

```
powershell -ExecutionPolicy Bypass -File .\setup.ps1 -Plan     # what it would do; installs nothing, not even Python
powershell -ExecutionPolicy Bypass -File .\setup.ps1           # installs (a node of another Varys: add -Node)
```

It needs Windows 11, Git for Windows (Claude Code runs its commands in Git Bash) and Claude Code signed in with a claude.ai
account. `setup.ps1` finds Python 3.9+ (it installs one with winget if there is none) and keeps a small virtual environment of
its own for `pyte`, the screen reader (LGPL-3, installed from PyPI, never bundled). There is no tmux on Windows: sessions run
as `claude --bg` background sessions behind the same session calls, typed into and read through `claude attach`; the memory
and CPU caps are Job Objects. The tick (every 3 minutes, wakes the PC) and the dashboard (at sign-in) are per-user Task
Scheduler tasks in the folder `\Varys`; they run while you are signed in, which is how Windows lets a task act as you
without a stored password. The gate reads PowerShell and cmd as well as bash. The lock screen picture is not available.
It is **experimental**: the Linux and macOS suites run on every change, and the Windows code is tested from Linux with stand-ins; a Windows 11 VM
(`tools/windows-vm.sh`) and Claude Code itself on Windows are checked by hand before 1.0. `setup.ps1` is not code-signed, so Windows may ask about it
once (`Unblock-File .\setup.ps1`).

Then type `varys` in a terminal (or open "varys" in the Claude app). Its first reply explains what it is and
asks you to agree to unattended work; it offers a harmless demo task.

**Using more than one Claude account** is optional: setup offers the ones you already have, and the queue spreads
work across them within each one's limits. Whether that suits your plan's terms is yours to check.

**Spare seats as token seats.** An account can also join from a one-year `claude setup-token` token (`q account add
<name> --token --owner "<whose seat>"`, or Add account › One-year token): one browser trip, signed in as that seat's
account. The token is checked with a one-word reply and kept only in that seat's own `settings.json` (mode 600). A
token seat runs planners and workers only: it has no Remote Control and no claude.ai connectors, so Varys, its back
office and the publisher stay on a sign-in account, and a task that needs a connector can be kept off token seats
(`q set N login_only=1`). Its usage is read off a one-token request. Sign-ins end about four weeks after you sign in,
used or not, and tokens after a year: Varys warns 5 days and 1 day before, and when one has ended (Needs you, the
account's row, Varys's chat); `q account renew <name>` signs in again or makes a new token. `q accounts` lists them all.

**The pool.** Each account has an owner and a mode: pool (any time, within its caps), nights only (someone uses it by
day; the queue fills it in off-hours) or handed over (the queue leaves it alone). `q account hand <name> --to
"<owner>" [--nights] [--reserve N]` hands one over and keeps N% of its week for the owner; `q account take <name>`
takes it back. Overnight work goes first to the seat with the most unused week, up to its no-new-work line, per hour
until that week resets. The dashboard's Limits panel is the pool: one row per account in tonight's order; a row opens
to its bars, a 7-day line of its use, and hand over / take back.

### What it changes on your computer

| Where | What |
|---|---|
| `~/.local/share/varys-app/app/<version>/` | the runtime; `current` points at the version in use, and every command, service and hook goes through it (an update is one link flip; the previous version stays for a rollback) |
| `~/.local/bin/` | `q`, `q-dispatch`, `q-gate`, `varys-ui`, `varys`, `rc-new`, `rc-close`, `rc-ensure`, … |
| `~/.local/share/varys/` | the queue (`queue.db`), plans, Varys's folder (`CLAUDE.md`, `NOTEBOOK.md`, `OPERATOR.md`), backups |
| `~/.config/varys/config` | settings, every default listed and commented |
| each chosen account's `settings.json` | a PermissionRequest hook (the gate), with a backup beside it (none for a token seat's, which holds its token) |
| a token seat's folder (`~/.claudeN`, only with `q account add --token`) | made at mode 700; its `settings.json` (mode 600) holds the one-year token, `.oauth-token.json` when it was made and ends |
| systemd user units / launchd agents | `varys.timer` + `varys-ui.service` (Linux), `local.varys.dispatch` + `local.varys.ui` (macOS) |
| `~/.local/share/plasma/wallpapers/org.godfather.lockscreen/` | only with `LOCKSCREEN=on` (KDE Plasma): the lock-screen plugin. Your lock screen itself is never changed by setup |
| `~/Library/Screen Savers/Varys.saver` | only with `LOCKSCREEN=on` (macOS): the screen saver, built on your Mac. Setup never picks it as your screen saver |

`./setup.sh --status` says what's installed. `./setup.sh --uninstall` removes the services, hooks, commands and
copies, and keeps the queue, the notebook and the settings.

### The desktop app

Setup puts a **Varys icon in your app launcher** (Linux: `~/.local/share/applications/varys.desktop` and
hicolor icons; macOS: `~/Applications/Varys.app`). Opening it runs `varys open`:

1. whatever is down starts: the dashboard (a desktop notice says so; it waits up to 20 s for it), the queue's timer,
   and Varys's session, at once rather than at the next tick's 10-minute retry (one forced start a minute at
   most). It resumes its conversation.
2. the dashboard opens in a **window of its own**: a Chromium-family browser's app window (Chromium, Chrome, Edge,
   Brave, Vivaldi) on a profile of its own (`~/.local/share/varys-app/window`). With none installed it opens as a
   tab in your default browser, and the system still starts. A second click **brings that window forward** (KDE:
   a KWin script, by the window's process, checked on Plasma 6 / Wayland; macOS: System Events); where the desktop
   gives no way to do that (GNOME on Wayland), it opens a second window. The window groups under the Varys icon
   by the name the browser gives an app window (Chromium: `chrome-localhost__-Default`); `APP_WM_CLASS` changes it
   (on X11, try `APP_WM_CLASS=godfather`). **Links to other sites** (claude.ai, GitHub, Slack, any address that is not the
   dashboard) leave that window and open in your **default browser** (`xdg-open` / `open` / Windows' shell), whichever it is
   (Zen, Firefox, Safari...): the window itself has to be a Chromium one, your browser need not be. The dashboard's own pages
   (a task's `/pages/…`, `#task`) stay in the window; the phone is unchanged. Settings › Appearance › Outside links
   (`LINKS_EXTERNAL=default|window`) puts them back in the window. The page asks its own dashboard to open them
   (`POST /api/open-external`: this computer's own browser only, a token, http(s) addresses only, never the dashboard's own),
   and opens the link itself if that says no.
3. the window says what's happening in a line under the header: **Starting…** with its steps, **Online** for a few
   seconds, **paused** (with Resume), **didn't start** and why (the tick's log, a logged-out account; Try again), or
   **shut down** (Start). The cursor waits in the chat box: that chat is how you talk to Varys from the app.
   A message typed while Varys is down or starting **waits** ("Waiting to send · Cancel") and goes out, in
   order, once it's up.

**Closing the window stops nothing**: Varys and the work carry on (the window says so the first time). To stop
the system: **⋯ → Shut down Varys…** in the dashboard, the icon's right-click **Shut down Varys…**,
`varys shutdown` or `q shutdown [--stop-workers]`. That pauses the queue, closes Varys (its conversation is
kept) and stops the timer; the tick then starts nothing, also after a reboot, until you open the app again (or
`q start`). Running work finishes unless you stop it too (it then resumes where it was). A pause you set before stays.
"Pause the queue" (nothing new starts; Varys stays up) is the other choice in the same dialog.

The system starts at boot either way (systemd lingering; launchd). **⋯ → App** (or `APP_AUTOSTART=on` in setup)
also opens the window when you log in; the same card switches the icon off and says which browser the window uses.
The icon's right-click also has **Open in a terminal** (today's `varys`, in tmux). `varys app` is the same as
`varys open`. The installed web app (Install in the tool bar or the browser's address bar) opens `/?open=1`, so it
too starts whatever is down; a second launch focuses its window.

| After | What brings it back | Opening the app |
|---|---|---|
| a reboot or power cut | systemd / launchd: the dashboard at boot, Varys at the first tick (~2 min) | starts Varys at once |
| Varys crashed or `/exit` | the next tick, at most one start per 10 minutes | starts it at once |
| the dashboard crashed | `Restart=always` (5 s) / `KeepAlive` | the "Can't reach" page retries by itself |
| you shut it down | nothing: it stays down, across reboots | starts everything |

Why not Electron or Tauri: an Electron app would add a ~100 MB download and a second Chromium in memory, plus
signing and an update server; Tauri needs a Rust build per OS and WebKitGTK on Linux. The window is the same
dashboard, updates with the package, and costs a browser process only while it's open. The macOS bundle is built and
checked in CI but **untested on a real Mac by a person** so far.

### On your phone

Varys has its **own phone app**, so the phone no longer depends on the Claude app (or on Claude at all: the app
talks only to the dashboard, which talks to the model through one small adapter, `opq_chat`). It is the dashboard's
`/m`, installable from the phone's browser (Android: Install app; iPhone: Share › Add to Home Screen):

- **The table first**: the dashboard's own 3D scene, seen from a portrait angle (drag to turn it). Over it, how
  Varys is, **3D | 2D**, ⋯ and "**N need you**"; at the bottom the round **Varys button** (the chat) and the
  call. Tap a block for its task (an orange one opens its decision), Varys's block for the chat, "+N" or a lane's
  name for the lane's list, a pile for what finished.
- **Chat**: full height, nothing under the message box; ‹ (or a swipe from the left edge) goes back to the table.
  Type, or dictate one message with the mic. Enter starts a new line and **Send** sends, as in a messenger (the
  keyboard stays up for the next one); at the desk Enter still sends. The box grows to five lines, then scrolls. Pull a message right (or tap it, then ↩ Reply) to answer it: its quote
  sits above your words, as in WhatsApp. A message typed with no signal waits on the phone and goes when it's
  back; with the computer unreachable the app shows the last state it saw, read-only, and says so.
- **After an install** the app reloads itself the next time you come back to it (never while you're typing or in a
  call), so a phone that kept it open gets the new version without a manual reload.
- **When the computer can't be reached** (the private network off on the phone, the computer asleep): opening the app
  says so in one line, "Can't reach your computer. Is Tailscale on?" (the network named from the link's setting), with
  **Retry**, and tries again by itself, opening the app as soon as the computer answers (at once when you come back to
  it after turning the network on). **See the last state** opens the app as it last was, read-only. Never a blank page.
- **2D**: the same table in portrait, its own page: a row per stage, the bars and Varys on top, Done's three
  piles below. It scrolls when the day is busy, keeps its place across the chat and back, and draws again only the
  lane that changed. The phone opens on whichever of 3D and 2D you used last.
- **The decisions, one tap each**: a question's answers are its buttons (the first is the recommendation), a plan has
  Approve, Change… and Decline, a step its Approve. No "are you sure?": an **Undo** for 5 seconds instead. A step that
  goes live, writes data, sends a message or hands over a key asks for the **phone's fingerprint** (WebAuthn; at the
  desk it doesn't), and the fingerprint is the confirmation.
- **Light on data**: the phone reads its own slim state (`/api/m/state`, a few KB compressed) when the queue changes,
  not the dashboard's whole state every few seconds; text goes gzip-compressed. ⋯ has the call's language, the
  motion (Light by default, easy on the battery) and what tasks made lately.
- **Notifications** of its own (Web Push, no account anywhere: the keys are made on your computer and each message is
  encrypted for your phone alone): a plan to approve (**Approve** works from the lock screen), a question, a step for
  your OK, a task done, and Varys's replies while the app is closed when you're away or chatted from the phone.
  `q tell` reaches the phone first, then Slack.
- **Call on the desk too** (0.7.2): the dashboard's chat (the 2D page's box, the 3D side, the large chat) has a **mic**
  to dictate into the box (Groq hears it when its key is in, else the browser's speech; a second click ends it) and a
  **✆** that opens the same call screen as a panel in the middle of the window. Same settings (Settings › Phone ›
  Calls), same weekly cap, same pop-up when the mic is blocked.
- **Call** (the round phone button): it acts like a call, on a dark screen that explains itself (0.7.2): the state big
  and coloured (**Listening**, **Thinking**, **Speaking**) with one line on what happens now, the talk as chat bubbles
  labelled **You** and **Varys** (the current one highlighted, the sentence being said bright), what hears and speaks,
  a mic level, the words to say (wait, stop, next, repeat), and "the mic is blocked" only as a pop-up when it really is.
  Varys's replies are spoken as they are written (0.8: each finished line, while the next is being
  written); the mic opens when it stops; a short pause (`CALL_PAUSE`, 1.2 s) sends what you said, with no button; speak over it to cut in; "stop"
  stops what it's doing; a soft cue while it works. In a call Varys follows a **voice protocol**: how many things
  and their names first, then one point per turn ending "Next?", nothing that reads badly aloud, every yes read back.
  Text replies stay one message. **The first words are never cut off** (0.7.2): before each reply the mic finishes
  changing hands and the audio settles (`CALL_LEAD_MS`, 0.3 s), a silent lead-in comes first, and inaudible sound keeps
  the speaker or Bluetooth awake all call long.
- **Replies as they are written** (0.8, `CHAT_LIVE`, on by default): on the desk and the phone a reply grows a line at a time,
  as the terminal draws it, in the same bubble it ends as; on a call each sentence is spoken as soon as its line is
  written. The text comes from a Claude Code `MessageDisplay` hook in Varys's own session (async, prints nothing);
  Varys restarts once to pick it up. `CHAT_LIVE=off`, or a Claude Code without that hook, and a reply shows when it
  is finished, as before.
- **What it is doing now**: under the chat, the step Varys is in ("Sending Ali a message", "Reading notes.md") with how long it
  has run, in place of "Varys is working"; a task's planner and worker show the same in its pane. A **Move to background** button
  beside it lets a long step keep running while Varys carries on (the terminal's Ctrl+B).
- **When Varys is stuck** (`STUCK_WORK_MIN`, `STUCK_PUSH_AFTER`): if its own session stops on a prompt only you can pass (a
  permission or approval dialog, a question), the chat on the desk and the phone says "Varys is waiting on you" with the prompt and
  its options as buttons that answer it; when you are away the phone is told once. A long step shows as "working: <step> · 7m".
- **The call's ears, through your computer** (0.6.9, `opq_voice`): the app sends a clip of what you said to your
  computer, which has it heard by **Groq's Whisper** (its free tier is enough; it is told Varys's name, "Claude
  Code" and your open tasks' titles, so they come through right). Varys stays the brain: only one clip leaves the
  computer at a time, never the conversation, and your voice is never kept. Language: English, اردو or **Both** (Groq
  says which). The replies are read by **the phone's own voice**, as before; or pick **Piper**, a free voice on your
  computer, for English (about half a second a sentence; Urdu stays the phone's). No paid voice.
  - **The key** goes in `~/.config/varys/voice.env`, which only you may read (`chmod 600`; otherwise it isn't
    used): `GROQ_API_KEY=…` (free at console.groq.com). It is never printed or logged.
  - **A noisy room is not you** (0.8.6): steady noise (a fan, a street, a TV) is learned as the room's level and
    ignored, a clip whose level never changes is dropped before it leaves the phone, and what Groq makes of noise (a
    segment it is unsure of, words that loop, the vocabulary played back) is dropped by the computer: never sent to
    Varys as yours. One line says "background noise: I'm ignoring it". With the phone's own voice reading, the mic
    hears that voice too, so a cut-in must be clearly louder than it; a cut-in that turns out to be noise, a cough or its
    own voice gives the reply back (it is said again from where it was cut).
  - **`q call doctor`** checks the key file, then hears a sentence back with the timings; **`q call setup`** puts Piper
    on the computer (its own Python environment, about 270 MB, under the data folder); **`q call spend`** is this
    week's estimate at Groq's list price ($0.04 an hour; the free tier bills nothing).
  - **The mic beside Send in the chat** (#36): tap (or Alt+M), speak, tap again; your words go to Varys as a normal message
    and the answer is text. Esc cancels. On this computer Claude Code's own dictation listens, in a small session of its own
    (`varys-ears`, closed after 10 idle minutes); **the sound goes to Anthropic**, and it knows no Urdu. On the phone, or here
    with **Settings › Phone › Chat mic** on Whisper (`CHAT_EARS=whisper`), Whisper on this computer hears a clip of up to 60
    seconds and nothing leaves your devices: **`q call setup --whisper`** installs it once (about 300 MB, and the 484 MB model if
    it isn't here). Fewer than three words, or a recording that broke off, wait in the box for you to send.
  - **Settings › Phone › Call ears and voice** (and ⋯ › Calls on the phone): who hears you (`CALL_EARS`: groq or the
    phone), whose voice reads (`CALL_VOICE`: the phone, the default, or piper; `CALL_VOICE_NAME`: another Piper voice)
    and a weekly cap on the estimate (`CALL_WEEK_USD`, $1). **Calls now** shows what a call uses and why, whether the
    key is there, this week's spend, and plays a test of Piper.
  - **Never a dropped call**: no key, or the week's cap, means the phone's own recogniser, as before; a turn that fails
    says so in one line and the phone hears for the rest of the call (or reads that sentence, if Piper failed).

**The link** is your own private network, [Tailscale](https://tailscale.com) (free for one person; no open port, no
domain, nothing on the internet). It is **on by default** (`REMOTE=tailscale`) wherever Tailscale on this computer is
logged in: the only thing to do on the phone is turn Tailscale on. Without Tailscale nothing changes: the dashboard
answers this computer only.

1. On this computer, once: `sudo tailscale up --operator=$USER` and open the link it prints. In the Tailscale admin
   console turn on **MagicDNS** and **HTTPS certificates**. Install Tailscale on the phone with the same login.
   (Already logged in without `--operator`? `sudo tailscale set --operator=$USER` once, so Varys may set the
   forward up without sudo.)
2. That's it: within 3 minutes the tick runs `tailscale serve --bg --https=443 http://127.0.0.1:8775`, so
   `https://<this computer>.<your tailnet>.ts.net` reaches the dashboard (never Funnel), and Varys tells you the
   address once. Tailscale keeps the forward across reboots; if it ever drops, the next tick puts it back. If 443 on
   this computer already forwards somewhere else, it is left alone and `q remote status` says so.
3. On the phone, with Tailscale on, open that address. No code: **your own tailnet login is the key**. Then allow
   notifications, and set up the fingerprint (in the phone's first 15 minutes).

What the dashboard lets in through the link: only that one name, only from Tailscale's forward, only with your own
tailnet login (`Tailscale-User-Login`, which Tailscale sets and a client can't forge; anyone else on your tailnet, and a
request with no login, as from the internet, gets 403). A phone's browser gets a cookie of its own on its first visit,
for its notifications and fingerprint; posts need its own token, never the desk's. Adding accounts, workspaces and the
desktop app's settings stay at the desk. `q remote` (status, devices, forget) and Settings › Phone list the phones;
**Forget** clears what this computer keeps for one. To shut a lost phone out, remove it from your tailnet in
Tailscale's admin console. `q remote off` turns the link off and removes the forward (`q remote on` brings it back).

### On your lock screen (KDE Plasma, macOS)

While the PC is locked, the lock screen can show a calm picture of the queue over your wallpaper: Varys's lamp and
how many sessions run, counts per stage, the queue as a small table of task numbers (height is size, orange waits on
you, a coloured lid is the account it runs on), each account's 5-hour and weekly use, CPU and memory, and how long
since you locked with what finished since. **Never shown:** people's names, your name, Slack or chat text, plan and
step text, the questions waiting for you, links, folder paths and workspace names. Task titles stay hidden unless you
choose short ones (the first 28 characters of three tasks: what waits on you, then what runs). Nothing on it can be
clicked, and keys go only to the password box.

How it works: KDE's lock screen refuses web pages on purpose, so the dashboard draws the picture itself, every 30 s
while the screen is locked and never while it isn't, into `$XDG_RUNTIME_DIR/godfather/lock.svg` (memory, not disk).
A small wallpaper plugin shows it, and shows only your wallpaper when the picture is missing or more than two minutes
old (the dashboard stopped, the PC just booted). It costs under 1% of one CPU core while locked.

- **On:** `./setup.sh` with `LOCKSCREEN=on` (it asks on KDE Plasma 6) installs the plugin and prints one command for
  you to run: `kwriteconfig6 --file kscreenlockerrc --group Greeter --key WallpaperPlugin org.godfather.lockscreen`
  (or System Settings → Screen Locking → Appearance → Wallpaper type: Varys). Back up `~/.config/kscreenlockerrc`
  first if you like; setup prints that too.
- **Off:** Personalise → Lock screen → Off (the picture stops; your wallpaper alone), or put the lock screen back:
  `kwriteconfig6 --file kscreenlockerrc --group Greeter --key WallpaperPlugin --delete`. Your wallpaper setting was never
  touched, so that is all it takes. `LOCKSCREEN=off` or `--uninstall` then removes the plugin.
- **GNOME:** only a GNOME Shell extension allowed on the unlock screen could do this, and it would need redoing for
  each GNOME release: not built; setup says so and skips it.

**macOS** (**untested on a real Mac by a person** so far; CI's macOS job builds, signs and loads it when GitHub
Actions are on): macOS lets no app draw on its lock screen, so on a Mac the picture is a **Varys screen saver**.
With "Require password after screen saver begins: Immediately" the screen saver is what a locked Mac shows. It is the
same picture, with "since you left" instead of "since you locked", over a dark backdrop with a clock at the top
centre. The screen saver is a small web view of the dashboard's `http://127.0.0.1:<UI_PORT>/lock/saver.html`; the page
asks for the picture every 30 s, and the dashboard draws it only while you're away (macOS's lock flag, or no keyboard
or mouse for 10 s), once per 30 s however many screens ask. Nothing new runs while you're at the Mac: the screen saver
asking is the signal. If the dashboard stops, the picture goes after two minutes and one dim line says so; it comes
back with the dashboard. Nothing on it can be clicked: any key or click goes to macOS's password prompt.

- **On:** `./setup.sh` with `LOCKSCREEN=on` (it asks on a Mac). It needs Apple's Command Line Tools to build the screen
  saver here (`xcode-select --install`; git needs them too). Setup builds `~/Library/Screen Savers/Varys.saver`,
  signs it for this Mac only, and prints your one step: System Settings → Wallpaper → Screen Saver… → Other →
  Varys, and System Settings → Lock Screen → Require password after screen saver begins: Immediately. To see it,
  use a hot corner or `open -a ScreenSaverEngine` (Ctrl-Cmd-Q locks without the screen saver until its own timer).
- **Off:** Settings › Appearance › Lock screen → Off (the clock alone), or pick another screen saver. `LOCKSCREEN=off` or
  `--uninstall` then removes `Varys.saver` (only one setup made).
- **Known macOS limits** (Sonoma to Tahoe): macOS sometimes doesn't stop a third-party screen saver (it drops its web
  view when macOS says it's stopping, so that costs nothing), and a second display may stay black.
- The 15-minute check for whoever has a Mac: [docs/macos-lockscreen-checklist.md](docs/macos-lockscreen-checklist.md).

### Other computers as nodes

This computer stays the hub: the queue, the dashboard, Varys, your needs and approvals live here. Another computer
of yours joins once and then runs the tasks you pin to it:

1. **Here:** Computers › **+ Computer** on the dashboard (or `q node add mac-mini`): a join code that works once, for
   15 minutes, shown on this screen only.
2. **There** (signed in to your tailnet as you, like the phone; this hub's phone link on): `./setup.sh --node`, then
   `q node join https://<this pc>.<tailnet>.ts.net <CODE> --name mac-mini`. Its key goes to
   `~/.config/varys/node.json` (mode 600); the hub keeps only its hash.
3. **There:** `q node ws add app ~/src/app` for each workspace it may work in (by this hub's workspace names), and its
   own accounts (`q account add seat-2 --token`): their tokens never leave it.
4. **Here:** `q add "…" --node mac-mini` (or `q set <id> node=mac-mini`). Planning stays here; the approved work goes to
   that computer at its next hello (every minute). Steps, questions, needs, the report and pages come back as the task;
   the session, its transcript and the code stay there (the code leaves only by a push you approved: the gate runs on
   that computer and reads your approvals from the hub).

The node asks, the hub answers: the hub has no way into it. Quiet 3 minutes, nothing new goes to it; 15 minutes,
offline; 2 hours in off-hours, one card for you (`q set <id> node=here` starts a waiting task fresh on this PC). While
the hub is away a node finishes what it runs, starts nothing new, and keeps its `q` lines in an outbox. **Revoke…** on
its card (`q node revoke mac-mini`) stops its key at once; also remove it from your tailnet. Hub and node run the same
version (a different minor version is refused). `q node status` on the node, `q node ls` here.

### Updating and moving an existing install

`git pull && ./setup.sh` (or update the plugin and run `/varys-setup update`): the new version is copied in,
`current` flips to it, and nothing you set changes. `./setup.sh --adopt` moves an install made before this package
(an `varys` skill folder with its own `install.sh`) onto it: commands, services and hooks move to the package;
the queue, the notebook, `OPERATOR.md` and the settings file are never written (an answers file only adds settings the
file doesn't set yet; an `OPERATOR.md` you wrote yourself also adds `PRESET=own` and `REGISTER=technical`, so the words
stay as they were and nobody asks who you are); the old skill folder is moved into a backup with a `rollback.sh` beside it.

## Good to know

- **The usage meter** reads the OAuth usage endpoint Claude Code itself uses. It isn't a published API and may
  change; when it can't be read, the queue runs at most one session per account. A token seat's (which that endpoint
  refuses) comes from the rate-limit headers of a one-token request to the first of `USAGE_PROBE_MODELS`, every 10
  minutes (3 near a cap); a refused token stops new work there until a new one.
- **Token seats** (#163) follow the original's file format (its seat tokens, with thanks to its author), so either tool reads the
  other's seats. Never print a token seat's environment or `settings.json`: the gate refuses it in queue sessions, and
  `q page` / `q artifact` refuse a page holding a Claude token.
- **The gate is strict by default.** Loosen it for your own repos in the settings: `GATE_STAGING_OK_REPOS` (repos
  whose `staging` branch you may push unattended), `GATE_PRECIOUS_DIRS`, `GATE_DB_CLIENTS`.
- **Sleep**: while work is in flight the computer is kept from idle sleep; closing a laptop lid still sleeps it.
- **The back office** (`varys-back`, Settings › Queue › Back office): a second session on Varys's account, started
  when routine queue work waits and closed after `BACKOFFICE_IDLE_MIN` (20) idle minutes, on `BACKOFFICE_MODEL`
  (sonnet). It runs behind the gate like a worker, never approves, answers or tells anyone anything (`q` refuses it),
  and never writes Varys's notebook. An item it doesn't finish goes back on its list after 30 minutes and, the
  second time, to Varys. `FRONT_QUIET_MIN` (4, Settings › Schedule › Quiet chat) is how long you've been quiet
  in Varys's chat before it says what's waiting; it needs the hook setup writes into Varys's folder, so run
  `setup.sh` again after updating.
- **The machine's memory** (Machine panel → Edit memory, or `q memory`): six numbers, each a share of your RAM.
  Free memory is what the kernel calls available; swap's free space never counts, and zram swap lives inside RAM.
  With swap 90% full or more, the two free-memory lines rise by half. Each queue session runs in
  `varys-queue.slice/vyq-<name>.scope` (Linux with a systemd user manager): at its slow line the kernel makes it
  wait, at its stop line it ends the session's biggest process (a browser, a test run) and Claude carries on and sees
  the error; the Sessions table shows "slowed down" and "1 process stopped". On a small machine a session is never
  capped under 1.5 GB (slow) and 2 GB (stop). Fedora's systemd-oomd may still end a whole session that stays slowed
  under heavy pressure; the queue resumes it. On macOS, or Linux without a systemd user manager, there are no session
  caps: the two lines are the protection, and the dashboard says so. An older config's `MEM_LAUNCH_GB` /
  `MEM_CRITICAL_GB` still count (as their share of your RAM) until you save a value in % (setup says what they come to).

- **Running lists** (`q list`, the Lists page, #276) live in `queue.db` (`lists`, `list_items`, `list_events`): every
  change says who made it (you, Varys, a task finishing) and when. Your changes on the page or the phone are yours;
  Varys's snapshot says what you changed since it last looked. Rename and archive go through Varys. Workers and
  planners may add an item they found (`q list add`), nothing else.

- **The knowledge base** (`q kb`, the People page) lives in `queue.db` with the rest of the queue. Varys's own
  Claude Code memory folder is read into it on every tick, one way: a note Varys writes there becomes facts on the
  page it names, and the files are never changed. `q kb export <folder>` writes it all as Markdown. A name or alias
  links a task when the task's words contain it as a whole word (two-letter acronyms such as `GB` only in capitals);
  a wrong link is removed with `q kb unlink`. Facts recorded from the chat say "not confirmed" until you confirm them,
  and any fact unconfirmed for 30 days is flagged. A weekly tidy (on the Schedules page) finds duplicate pages, stale
  facts and, with a small model, facts that contradict each other, and hands them to Varys.

- **The document library** (`q doc`, the People page's Docs tab) keeps each doc as `docs/<name>.md` in the queue's
  folder (a short YAML header: title, kind, source, owner, who shared it, dates, what it's about; then the text), with
  an original PDF or Word file in `docs/files/` and `docs/INDEX.md` rewritten after every change; `queue.db` is the
  truth. It reads Markdown, text, HTML, Word (.docx), CSV and PDF (with `pdftotext`, from poppler; a scanned PDF has
  no text, so the back office reads its pages). A public Google Doc is downloaded as Markdown and a Sheet as CSV per tab;
  anything that needs your Google or Slack sign-in waits for the back office. `q doc refresh N` fetches it again and
  keeps the last copy as `.prev.md`; `q doc rm N` moves it to `docs/.removed/`. Docs are copies kept as written (only
  secrets are masked), never part of the package, the lock screen or a brief's text.

## Develop

`tests/run-unit.sh` (Python and shell tests, each in a sandbox; a test run outside one refuses to start, because it writes fake logins under `$HOME`, #430: use `tests/sandbox.sh <command>`), `tests/e2e.sh` (Fedora and Ubuntu containers with
systemd: setup, then add → plan → approve → worker → park → answer → done with a stand-in `claude`),
`tests/run-ui.sh` (browser tests; needs playwright-core and Chromium). The two skills are `skills/varys` and `skills/session-tools`.

## License

Not chosen yet.
