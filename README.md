# Varys

Varys runs a queue of Claude Code sessions on your own computer. You say what you want done. It writes a short
plan, waits for your yes, does the work in the background, and comes back when something needs you.

You talk to one session, Varys. It starts the others, keeps track of them, and stops them at the steps only you
should decide.

![The dashboard: two things that need you, three tasks in progress, two waiting, and what closed today](docs/screenshots/docket.png)

<sub>The dashboard, with made-up tasks.</sub>

It works with [Varys Canvas](https://github.com/codebyshoaib/varys-canvas), a separate app for notes and
whiteboards that you and your agents can both use. [How the two connect](#varys-canvas).

## How it works

### The queue

Everything you ask for becomes a task: "add fix the flaky checkout test". Tasks, plans, answers and reports are kept
in one SQLite file on your computer, so nothing is lost when a session closes or the computer restarts. A small timer
looks at the queue every three minutes and starts what is ready. It makes no model calls to do that.

Approved work starts by itself in your off-hours, 19:00 to 07:00 unless you change them. At any other time, say "do it
now" or press **Run now**. Plans are written at any hour. Varys stops taking new work before a Claude account reaches its usage limit, and when memory or CPU is tight.

### Plans

A planner session reads what it needs, changes nothing, and writes a short plan: what, why, the steps, and what it
will need from you. You approve it, send it back with a note, or drop it. Then a worker session does the work. For
small things, say "just do it" and there is no plan.

### The gate

Workers run without asking permission for each command, so a hook checks each tool call first. It stops these and
hands them to you as a step to approve:

- production pushes, merges and deploys, and writes to production databases
- merging into your main branch, on this computer too
- anything that reaches other people: email, Slack, invites
- payments
- credentials
- deleting what the run didn't make
- changes to the computer itself

You see the exact command, the risk and how to undo it. If the gate itself crashes, the call is refused.

**The gate is a set of rules, not a sandbox.** It reads commands and recognises risky ones. It can miss one it doesn't
know. The sessions run as you, with your files and your logins. Read
[`gate_rules.py`](skills/varys/scripts/gate_rules.py) before you trust it with anything you can't get back.

### When work is merged

Each task works in a folder of its own (a git worktree). Varys notices the merge within ten minutes, whoever made it, and removes
the folder if nothing in it would be lost; the branch stays, and `q worktrees restore` brings the folder back. In a repo with no
remote there is no pull request, so a finishing task asks you "Merge into main?". New installs only list the folders: turn the
clean-up on under Settings, Work folder clean-up.

### The dashboard

A page on your own computer, at `http://localhost:8775`:

- **Docket**: what needs you, what is running, what is next, what closed today, and your goals.
- **Brief**: your chief of staff, when it is on: the morning brief, commitments, drafts, the week ([below](#chief-of-staff)).
- **Chat**: talk to Varys. The tasks it names are there with their buttons.
- **A task's page**: its plan, timeline, files, report, and what its sessions are doing now.
- **Lists**: running checklists that aren't tasks yet.
- **People**: what Varys has noted about people, projects, decisions and saved documents, each with its source.
- **Stats** and **Settings**.

![The chat: Varys says what got done, and the plan it names has an Approve button](docs/screenshots/chat.png)

You can also type `varys` in a terminal, or open the session called "varys" in the Claude app.

### The phone

<img src="docs/screenshots/phone.png" alt="The dashboard on a phone, with a question and a plan waiting" width="260" align="right">

The same dashboard works on a phone, over your own [Tailscale](https://tailscale.com) network. Turn Tailscale on for
both devices, sign in to it as the same person, and open `https://<your-computer>.<your-tailnet>.ts.net`. You can add
it to the home screen, approve plans, chat, get notifications and talk to Varys by voice.

If Tailscale is signed in on the computer, setup turns this on by itself. Only your own tailnet login is let in.
`vq remote off` turns it off, and `vq remote` shows where it stands. Don't use Tailscale Funnel with it.

<br clear="right">

## What you need

- Linux with systemd. macOS has an installer but is [not tested in this version](#status). Windows 11 has its own
  installer, and it is experimental.
- Python 3.9 or later, `git` and `tmux`.
- [Claude Code](https://claude.com/claude-code), signed in with a claude.ai account. An API key isn't enough, because
  the main session uses Remote Control.
- Optional: Tailscale for the phone, and a Chromium-based browser (Chrome, Edge, Brave) so the dashboard can open in a
  window of its own.

The sessions use your own Claude plan. Background work can use a lot of it: set each account's limits in Settings.
If you add more than one account, check that your plan's terms allow it.

## Install

```sh
git clone https://github.com/codebyshoaib/varys-app.git
cd varys-app
./setup.sh --plan     # shows what it would do, and changes nothing
./setup.sh            # asks a few questions, then installs
```

Setup asks for your name, which Claude accounts it may use, your project folders, how technical it should sound, and
your off-hours. Enter keeps the default. If something is missing, `./setup.sh --preflight` names it and says how to
install it.

On Windows, in PowerShell:

```powershell
powershell -ExecutionPolicy Bypass -File .\setup.ps1 -Plan
powershell -ExecutionPolicy Bypass -File .\setup.ps1
```

What setup puts on your computer:

| Where | What |
| --- | --- |
| `~/.local/share/varys-app/` | the installed copy |
| `~/.local/bin/` | the commands you type: `varys` and `vq` |
| `~/.local/share/varys/` | your queue, plans, notes, reports and backups |
| `~/.config/varys/config` | the settings, each with a comment |
| each Claude account's `settings.json` | the gate's hook; the old file is kept beside it |
| each Claude account's `skills/` | links to the two Varys skills |
| systemd user units, or launchd agents | the timer and the dashboard |

To update, run `git pull` and then `./setup.sh`. It refuses if the install would drop changes you made and didn't
commit. `./setup.sh --status` shows what is installed. `./setup.sh --uninstall` removes it and keeps your queue, notes
and settings.

## First run

1. Type `varys` in a terminal, or open the dashboard at `http://localhost:8775`.
2. Say hello. The first reply explains how Varys works and asks if it may run work unattended.
3. Ask for something small, like "add tidy up the README in my project".
4. A plan appears under **Needs you** a few minutes later. Read it and press **Approve**.
5. Outside your off-hours, say "do it now" to start it straight away.
6. When it's finished, the report comes back to the Docket. Approve it as done, or send it back.

Claude Code asks once per account before it runs a session without permission prompts, which is how workers run. Until
you accept, that account's first task waits.

Some things you can say: "do 7 now", "7 can wait", "do 12 once 11 is done", "what needs me?", "stop everything",
"carry on". `vq --help` lists every command.

## Varys Canvas

[Varys Canvas](https://github.com/codebyshoaib/varys-canvas) keeps notes and Excalidraw whiteboards in folders, as
plain files on your computer. Varys works without it, and it works without Varys.

**Install it** (Linux with `systemd --user`; it needs Rust, Node.js 18 or later, `git`, and Google Chrome for drawing
and exporting from the command line):

```sh
git clone https://github.com/codebyshoaib/varys-canvas.git
cd varys-canvas
make install          # builds it, installs ~/.local/bin/vcanvas, starts it on 127.0.0.1:8776
vcanvas seed          # optional: a few starting folders and a sample board
```

**How Varys finds it.** The dashboard's sidebar has a **Canvases** link that opens `http://127.0.0.1:8776/`, Canvas's
own default address, in a new tab. Two settings change that, in `~/.config/varys/config` or under
Settings › Appearance › Varys Canvas:

| Setting | Default | What it does |
| --- | --- | --- |
| `CANVAS_PORT` | `8776` | the port, if you run `vcanvas serve` on another one |
| `CANVAS` | `on` | `off` takes the link out of the sidebar, and the notes for goals |

The link is there whether Canvas runs or not, so without Canvas it opens an empty error page: set `CANVAS=off`.

**A note for each goal.** While Canvas runs, every goal in The Climb (on the Lists page) has an **Open note** button. It
opens that goal's own note in Canvas, made the first time, with an empty board and the goal's steps inside. Tick a step
in either place and the other follows within about five seconds. Steps live only in Varys's list, thinking only in the
note.

For this Varys writes `~/.config/varys/canvas-link.json`, readable by you only: its own address and a key. With that key
Canvas can read a goal, tick or reopen one of its steps, and undo that, from this computer only. `CANVAS=off` removes it.
It needs a Varys Canvas from 24 December 2026 or later; with an older one there is no button.

**On the phone**, the link opens `/canvas/` on the same address as the dashboard. Tell Tailscale to serve it there, once:

```sh
tailscale serve --bg --https=443 --set-path /canvas http://127.0.0.1:8776
```

**For your agents**, `vcanvas` is a normal command that any session can run. Nothing in Varys calls it by itself, so
tell your sessions about it with a line in your `CLAUDE.md`:

> To draw a diagram, use `vcanvas page "<Folder>/<Canvas>" "<Page>" --from <skeleton.json>`, then give me the link
> from `vcanvas link`. Add pages; never overwrite a page a person edited.

`vcanvas` leaves private folders out of what it lists and exports. The
[Canvas README](https://github.com/codebyshoaib/varys-canvas#private-folders) says what that does and doesn't protect.

## Chief of staff

Optional, and off at first. With your Slack key and your Google sign-in, Varys reads what you could read yourself and gives you two messages on a working day: a
morning brief and an evening close. In them: your meetings with what to know before each, what you promised and what was promised to you, this week's three outcomes,
drafts of the replies people wait for, and up to two places where you could help. Between them, only five kinds of news interrupt you.

- **It sends nothing.** A mail is a draft in your Gmail; a Slack message is text for you to paste. Your inboxes stay as they are.
- **Work and personal stay apart.** Personal things are a count until you open them, and never in anything written for work.
- **It keeps little.** Messages are read and not stored: a line in Varys's words and a link. For a commitment, its one sentence, deleted 30 days after it is done.
- **It has a limit.** `PREP_WEEK_USD` (5 by default, as API prices; it runs on your Claude plan). At the limit it stops, and the brief says what it left out.

Turn it on under Settings, Schedule. Then tell it, on the Brief page under Setup, what you do and which projects and goals are work. In the settings file: `COS_ME` (what you are called
in a text), `COS_VIP` (who may interrupt you), `COS_SKIP` (people and channels never read), `COS_CAREFUL` (clients and seniors, marked on a draft), `COS_NOTES_FROM` (who mails your meeting notes), `COS_FOCUS` and
`COS_EXPLORE` (the titles of your own blocks). What you read on Slack goes to Claude to be sorted: check that your workplace is fine with that.

## Google

Optional. With a Google sign-in of your own, Varys can read your mail, write drafts, and read, make and edit sheets. It
never sends mail: you send the draft from Gmail. A sheet it didn't make changes only after your yes to that edit.
[How to connect a personal Gmail](docs/google-personal-account.md), and
[everything it can do](skills/varys/SKILL.md#connect-google-calendar-mail-drafts-sheets-45-51).

## Privacy

**What stays on your computer.** The queue, plans, reports, notes, settings and transcripts are files in your home
folder. The dashboard answers only this computer, plus your own Tailscale login if the phone link is on. This project
has no server and no telemetry, and it doesn't check for updates.

**What leaves it.**

- **Claude.** Varys and every session it starts are Claude Code sessions. What they read and write goes to Anthropic
  under your own account, the same as when you use Claude Code yourself. That includes the notes Varys gives them.
- **Usage limits.** Varys asks Anthropic how much of each account's limit is used, with that account's login.
- **Phone notifications** go through your browser maker's push service (Google, Apple or Mozilla), encrypted for your
  phone.
- **Voice.** On the desk, the chat's microphone uses Claude Code's dictation, so the sound goes to Anthropic. You can
  switch it to Whisper on your own computer. Calls use the phone's own speech recognition, which may send the sound
  to its maker, or Groq if you add a key.
- **Only if you set them up:** Slack, Google Calendar, Gmail and Sheets, documents you ask it to save from a link, and
  the monitors you create. Mail or sheet text that a session reads goes to Anthropic like anything else it reads.
- **Whatever a session does.** A worker can use the internet to do its task. The gate stops messages to other people,
  not reading.

Keys and tokens belong in files only you can read, not in the chat, notes or tasks.

## Status

This is one person's daily tool, published as it is. Expect rough edges.

- **Five browser tests of the voice call are not reliable:** `call_desk_ui.mjs` fails, and `call_live_ui.mjs`,
  `call_mode_ui.mjs`, `call_noise_ui.mjs` and `call_voice_ui.mjs` fail on some runs. CI doesn't run the browser tests.
- It is developed and used on Linux. **macOS is untested in this version**: nobody has checked it on a real Mac, and its
  CI job has never passed and runs only when started by hand. Windows is experimental.
- It relies on parts of Claude Code that aren't a published API, such as the usage figures. An update to Claude Code
  can break them.
- Some internal names and folders still say `godfather`, from before the project was renamed.

## Licence

Varys is source available, free for noncommercial use, under the
[PolyForm Noncommercial License 1.0.0](LICENSE.md). You may not use it commercially.

The Varys name and logo are not part of that. If you publish a changed version, or publish this one again, use another
name and logo, keep the notices, say it is based on Varys with a link here, and don't present it as your own original
work. [NOTICE.md](NOTICE.md) has the details.

The bundled fonts and icons keep [their own licences](NOTICE.md#parts-made-by-others). Varys Canvas has the same
noncommercial licence as Varys.

## Development

```sh
tests/run-unit.sh               # the Python and shell tests, each in a throwaway home folder
tests/run-unit.sh test_gate     # only the ones whose name matches
tests/run-ui.sh                 # browser tests; needs playwright-core and Chromium
tests/e2e.sh                    # the whole loop in Fedora and Ubuntu containers, with a stand-in for Claude (failing now)
```

Tests that write logins or settings refuse to run outside the sandbox, `tests/sandbox.sh`.

- [`skills/varys/`](skills/varys): the queue, the gate, the timer and the dashboard.
- [`skills/session-tools/`](skills/session-tools): starting and closing Claude Code sessions.
- [`docs/api.md`](docs/api.md): what the dashboard asks its server.
- [`docs/chief-of-staff.md`](docs/chief-of-staff.md): how the chief of staff is built, and the rules it must keep.
