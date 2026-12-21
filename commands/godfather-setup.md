---
description: Set Varys up on this computer (or update, check or remove it) — asks a few questions, shows the plan, then installs
argument-hint: "[status|update|uninstall]"
---

Set up Varys on this computer for the user, using this plugin's installer: `${CLAUDE_PLUGIN_ROOT}/setup.sh`.
(If that path shows unexpanded, find it: `ls -d ~/.claude*/plugins/cache/*/godfather/*/setup.sh | sort -V | tail -1`,
and use that path wherever this says `${CLAUDE_PLUGIN_ROOT}/setup.sh`.)
Varys is one long-lived Claude session that runs a queue of the user's work: they say what they want, a planner
session writes a short plan, they approve it, and a worker session does it — mostly overnight, behind a permission
gate that stops for anything only they should decide. A dashboard (installable as a desktop app) shows it all.

The argument, if any: $ARGUMENTS
- `status` → run `${CLAUDE_PLUGIN_ROOT}/setup.sh --status` and explain it in a few lines. Stop.
- `uninstall` → run `${CLAUDE_PLUGIN_ROOT}/setup.sh --uninstall --plan`, show it, ask for a yes, then run it without
  `--plan`. Say what was kept (the queue, the notebook, the settings). Stop.
- `update` or nothing → the steps below.

1. **Check what it needs**: `${CLAUDE_PLUGIN_ROOT}/setup.sh --preflight`. For anything marked ✗, tell the user the
   fix line it prints. Install a missing package only after they say yes (it may need their password).
2. **Ask the questions**, in one go if you can (AskUserQuestion), with the defaults `--plan` shows (run
   `${CLAUDE_PLUGIN_ROOT}/setup.sh --plan` first to see them):
   - their name (what Varys calls them);
   - which Claude accounts the queue may use (setup lists every `~/.claude*` folder with a login; the first is
     their own; one is enough — say plainly that a second account is only for people who already have one, and that
     their account's terms are theirs to check);
   - their project folders (sessions open in the first; these are the folders sessions may trust without asking);
   - who they are, so Varys talks their language (it also picks a theme and a manner; all changeable later under
     Personalise on the dashboard). Offer the three, one line each, plus their own words:
     - **Engineer**: technical: files, branches, commands, numbers;
     - **Product person**: plain: what changed for people, what's wrong, what you decide; no code words;
     - **Productivity**: plainest: what was done, what's wrong, what you need to do;
     - in their own words (then also ask how technical: technical, plain or plainest). Skipping it is fine: plain
       words, and the dashboard asks;
   - off-hours, when approved work starts by itself (default 19:00–07:00);
   - the desktop app: a Varys icon in their app launcher that starts whatever is down and opens the dashboard in
     its own window (default yes when the computer has a desktop), and whether that window should also open when
     they log in (default no; Varys itself starts at boot either way);
   - optional: a Slack bot so their DMs reach Varys (a token file and their Slack email), beads as a project
     tracker.
3. **Write the answers** to a file in your scratchpad (or `~/.config/varys/answers.conf`), one `KEY=value` a
   line: `NAME`, `ACCOUNTS` (`main=~/.claude,second=~/.claude2`), `PROJECTS` (comma separated), `WHO`
   (`engineer`, `product`, `productivity`, or their own words; leave it out when they skipped it; with their own words,
   `REGISTER=technical|plain|plainest` too), `OFF_HOURS`, `BYPASS_ACCEPTED` (on only after they say yes: queue sessions run in bypass-permissions mode behind
   the gate, and Claude asks once per account to accept that mode), and when wanted `SLACK_TOKEN_FILE`,
   `SLACK_OWNER_EMAIL`, `TRACKER=beads`, `APP_ICON=on|off`, `APP_AUTOSTART=on|off`, `REMOTE=tailscale|off` (the phone
   app's private link; tailscale by default: on wherever Tailscale is logged in on this computer, with no code (the
   operator's own tailnet login is the key); without it nothing changes, and the tick turns it on once it is. Logging
   in is the operator's own step, `sudo tailscale up --operator=$USER`; setup says so).
4. **Show the plan**: `${CLAUDE_PLUGIN_ROOT}/setup.sh --plan --answers <file>`. Summarise in plain words what it
   will change: commands in `~/.local/bin`, a timer and the dashboard as background services, a permission hook in
   each chosen account's `settings.json` (backed up first), the queue's folders, and the launcher icon (with the
   window at login, if they asked). Ask for a yes.
5. **Install**: `${CLAUDE_PLUGIN_ROOT}/setup.sh --answers <file>`. If it stops, show the reason and the fix.
6. **Hand over**: tell them, in a few lines, how to use it:
   - open **Varys** from their app launcher (or `varys open`): it starts whatever is down and opens the
     dashboard in its own window; they talk to Varys in its chat, and closing the window stops nothing (⋯ → Shut
     down does);
   - or type `varys` in a terminal (or open "godfather" in the Claude app) and say what they want done; its first
     reply walks them through what it is and asks them to agree to unattended work;
   - `setup.sh --status` for health, `setup.sh --uninstall` to remove it (the queue is kept).
Never change the user's existing settings files by hand: setup.sh does that, with backups.
