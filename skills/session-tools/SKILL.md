---
name: varys-session-tools
description: The session tools Varys runs on — start a Claude Code session on this computer inside herdr (or tmux), connected to the Claude app (Remote Control), so it can be used from the phone and continued at the desk (`rc-new`); close one cleanly (`rc-close`); keep the always-on ones running (`rc-ensure`); and the optional Slack watcher that brings DMs to a bot of yours to Varys. Use for "start a session called X", "open a session on the other account", "close session X", "is the Slack watcher running", "set up a Slack bot for Varys". Installed and configured by Varys's setup.sh; Linux and macOS.
---

# Session tools: rc-new, rc-close, rc-ensure, the Slack watcher

Varys starts every planner and worker with these, and you can use them yourself. Each session is an ordinary
Claude Code session in a tmux session of the same name, with Remote Control on, so it shows in the Claude app's
session list as well.

| Command | What |
|---|---|
| `rc-new <name> [--dir <folder>] [--prompt "…"]` | start a session (the folder defaults to `PROJECT_DIR`, your first project folder) |
| `rc-new <name> --overnight --prompt "…"` | unattended: bypass-permissions mode behind Varys's gate; one phone notification when done or stuck |
| `rc-new <name> --resume [<session>]` | reopen a closed session with its conversation (refused while it runs anywhere) |
| `CLAUDE_CONFIG_DIR=~/.claude2 rc-new <name> …` | on another Claude account (never set it to `~/.claude` itself) |
| `rc-new <name> --trust` | answer "trust this folder?" with yes (only for folders you made or trust) |
| `rc-new <name> --slice <s> --mem-high 3G --mem-max 5G --swap-max 1G` | a memory cap (all four, Linux with systemd): the session runs in a scope of its own in that slice, slowed at --mem-high, its biggest process stopped at --mem-max (the rest carries on). Varys passes them for its planners and workers; skipped where systemd can't |
| `rc-new <name> --slice … --cpu-weight 400 --cpu-quota 200%` | with the memory cap: that scope's CPU weight (the kernel's usual is 100; Varys gives P0 work 400) and an optional hard quota (a share of one core). Each optional |
| `rc-close <name>` | end it cleanly (`/exit`, which also takes it off the app's list) and close the tmux session |
| `rc-ensure [--status]` | keep the always-on sessions running (the Slack watcher); `--status` says what runs |
| `tmux attach -t <name>` | watch or type into it live (Ctrl-b d leaves it running) |

Settings: `~/.config/varys-sessions/config` (written by `scripts/install.sh`, which Varys's setup runs with
`--launcher off`: Varys is the front door, so the separate phone launcher stays off).

How they're built (#263): the commands are Python (`scripts/rc.py`; the `rc-*` names are thin launchers on it), and
every background session goes through one module, `scripts/sessions.py` (start, type, keys, read, alive, list, pid,
close, attach). tmux is the backend on Linux and macOS; Varys 1.0 adds Windows' own behind the same calls.
`scripts/portable.py` holds the file lock and the "is this process running?" check. Needs python3 3.9+.

## The Slack watcher (optional)

An always-on session, `slack-watch`, checks a Slack bot of yours every 10 minutes (`scripts/slack-watch.py check`):
@mentions in channels the bot is in, and DMs to it. Your own DMs reach Varys (`q say`); for other people's
messages it drafts a reply and sends nothing until you say so. It runs in `dontAsk` mode, allowed only
`slack-watch.py` and its loop and notification tools, so nothing written in Slack can make it do anything else.

With Varys installed, its setup sets `SLACK_WATCH_IN=tick` (#222): the queue's tick does the same check every
`SLACK_EVERY` minutes with no model (`q slack watch`; the same mark file), and `rc-ensure` runs no watcher session.
Your DMs reach Varys as they are; anyone else's is a phone notification and a line for Varys, which drafts
a reply only when you ask. `install.sh --slack-watch-in session` goes back to the session.

Making a bot (about five minutes): https://api.slack.com/apps → Create New App → From a manifest → paste
`scripts/slack-app-manifest.yaml` (change its two names) → Install to Workspace → copy the Bot User OAuth Token
(`xoxb-…`) into a file only you can read (`install -m 600 /dev/null ~/.config/varys-sessions/slack.env`, then one line
`SLACK_BOT_TOKEN=xoxb-…`; the token never passes through a chat) → re-run Varys's setup with
`SLACK_TOKEN_FILE=~/.config/varys-sessions/slack.env` and `SLACK_OWNER_EMAIL=<your Slack email>` in its answers.
`python3 scripts/slack-watch.py doctor` lists any scopes the bot lacks.

With Varys, add a second line from the same page, the **User OAuth Token**: `SLACK_USER_TOKEN=xoxp-…` (the
manifest's user scopes; `search:read` is the one that matters). Varys's `q slack` reads your Slack with it on any
Claude account and with no model: watched people, searches, threads by link. It only ever calls read methods with
it. `q slack doctor` says which scopes each token holds and what each enables.

## Driving a session from an agent

- Type with `tmux send-keys -t '<name>:' '<text>'`, then send `C-m` in a separate call (an Enter in the same call can
  land inside the paste and become a new line). Read the screen with `tmux capture-pane -p -t '<name>:'`.

## Gotchas

- **Never pass `CLAUDE_CONFIG_DIR=~/.claude`.** Set explicitly, Claude reads `~/.claude/.claude.json` instead of
  `~/.claude.json` and starts as a fresh install. rc-new drops it for that value.
- **Bypass mode needs a one-time yes per account** ("Yes, I accept"). rc-new stops there and says so (exit 2):
  answer it once with `tmux attach -t <name>`, or let Varys's setup accept it for the accounts you chose
  (`BYPASS_ACCEPTED=on` sets `skipDangerousModePermissionPrompt`).
- **Bypass mode isn't prompt-free**: some `rm` prompts appear anyway, and overnight nobody answers them. Varys's
  PermissionRequest hook (the gate) does.
- **Don't `claude --resume` a session another process is serving**: two writers split the conversation. Close it
  first (`rc-close`), or share it live with `tmux attach`.
- **`--bead`** starts through a project's own `.claude/scripts/claude-on-bead.sh` (a worktree and a bead claim per
  task), for projects that have one; `rc-prune` clears old worktrees there. Neither is needed otherwise.
