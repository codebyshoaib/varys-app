#!/usr/bin/env bash
# install.sh — set up remote-sessions on this computer: use Claude Code here from the Claude app on
# your phone, and continue the same sessions at the computer. Linux (systemd) or macOS (launchd).
# Safe to run again.
#
#   install.sh --plan [options]    say what it would do; change nothing
#   install.sh [options]           set it up, or apply changed options
#   install.sh --uninstall         stop it and remove what it added (add --plan to see what first)
#
# Options (saved in ~/.config/varys-sessions/config, so later runs reuse them):
#   --project DIR              folder new sessions open in (first run: the current folder)
#   --name NAME                the launcher's name in the Claude app (first run: "<computer> launcher")
#   --launcher on|off          keep the phone launcher running (default on; varys turns it off: Varys replaces it)
#   --owner NAME               your first name; the sessions' instructions use it
#   --permission-mode MODE     for the launcher and the sessions it starts ("" = your Claude default)
#   --slack-token-file FILE    turn the Slack watcher on; FILE holds SLACK_BOT_TOKEN=xoxb-…
#   --slack-owner-email EMAIL  your Slack email, so the watcher knows which messages are yours
#   --slack-owner-id ID        or your Slack member id, if the bot can't look up emails
#   --slack-every MINUTES      minutes between Slack checks: 5, 10, 15, 20, 30 or 60 (default 10)
#   --slack-watch-in session|tick   where the watcher runs: its own always-on session (default), or the
#                              varys's tick with no model (#222; Varys's setup picks tick)
#   --no-slack                 turn the Slack watcher off
set -uo pipefail

# RS_LINK_DIR: the folder the commands should link to, when that differs from where this runs (Varys's setup
# runs it from a versioned copy and links through its `current` link, so an update moves the commands too).
S="${RS_LINK_DIR:-$(cd "$(dirname "$0")" && pwd -P)}"
ORIG_PATH="$PATH"
CONFIG="$HOME/.config/varys-sessions/config"
FIRST=1; [ -f "$CONFIG" ] && FIRST=0
# shellcheck source=common.sh
. "$S/common.sh"     # earlier settings and the defaults; the options below override them
# The background sessions (#263): the sessions module beside this script, never tmux by hand.
RS_HERE="$(cd "$(dirname "$0")" && pwd -P)"
sess() { "$RS_PY" "$RS_HERE/sessions.py" "$@"; }

UNITS="$HOME/.config/systemd/user"
PLIST="$HOME/Library/LaunchAgents/local.varys-sessions.plist"
COMMANDS="rc-new rc-close rc-ensure rc-prune claude-rc-launcher"

usage() { sed -n '2,22p' "$0" | sed 's/^# \{0,1\}//'; exit "${1:-0}"; }
need_val() { [ $# -ge 2 ] && [ -n "$2" ] || { echo "install.sh: $1 needs a value" >&2; exit 2; }; }

MODE=install; PLAN=0; owner_email=""; given_project=0
while [ $# -gt 0 ]; do
  case "$1" in
    --plan)              PLAN=1 ;;
    --uninstall)         MODE=uninstall ;;
    --project)           need_val "$@"; PROJECT_DIR="$2"; given_project=1; shift ;;
    --name)              need_val "$@"; LAUNCHER_NAME="$2"; shift ;;
    --launcher)          need_val "$@"; LAUNCHER="$2"; shift ;;
    --owner)             need_val "$@"; OWNER="$2"; shift ;;
    --permission-mode)   [ $# -ge 2 ] || need_val "$@"; PERMISSION_MODE="$2"; shift ;;
    --slack-token-file)  need_val "$@"; SLACK_TOKEN_FILE="$2"; shift ;;
    --slack-owner-email) need_val "$@"; owner_email="$2"; shift ;;
    --slack-owner-id)    need_val "$@"; SLACK_OWNER_ID="$2"; shift ;;
    --slack-every)       need_val "$@"; SLACK_EVERY="$2"; shift ;;
    --slack-watch-in)    need_val "$@"; SLACK_WATCH_IN="$2"; shift ;;
    --no-slack)          SLACK_TOKEN_FILE=""; SLACK_OWNER_ID="" ;;
    -h|--help)           usage 0 ;;
    *)                   echo "install.sh: unknown option $1" >&2; usage 2 ;;
  esac
  shift
done

# ── output ────────────────────────────────────────────────────────────────────────────────────
STEP=0; TOTAL=7
step() { STEP=$((STEP + 1)); printf '\n[%d/%d] %s\n' "$STEP" "$TOTAL" "$1"; }
note() { printf '      %s\n' "$*"; }
good() { printf '      ✓ %s\n' "$*"; }
bad()  { printf '      ✗ %s\n' "$*"; }
act()  { [ "$PLAN" = 0 ]; }           # false in a plan: describe, don't do
indent() { sed 's/^/      /'; }

if [ "$OS" = Darwin ]; then SVC=launchd
elif command -v systemctl >/dev/null 2>&1 && systemctl --user show-environment >/dev/null 2>&1; then SVC=systemd
else SVC=none; fi

pkg_cmd() {
  if [ "$OS" = Darwin ]; then
    command -v brew >/dev/null 2>&1 && echo "brew install $1" || echo "install Homebrew (https://brew.sh), then: brew install $1"
  elif command -v dnf >/dev/null 2>&1;     then echo "sudo dnf install -y $1"
  elif command -v apt-get >/dev/null 2>&1; then echo "sudo apt-get install -y $1"
  elif command -v pacman >/dev/null 2>&1;  then echo "sudo pacman -S --needed $1"
  elif command -v zypper >/dev/null 2>&1;  then echo "sudo zypper install -y $1"
  else echo "install $1 with your package manager"; fi
}

q() { printf "'%s'" "$(printf '%s' "$1" | sed "s/'/'\\\\''/g")"; }          # shell-quote
json_str() { printf '"%s"' "$(printf '%s' "$1" | sed 's/\\/\\\\/g; s/"/\\"/g')"; }

# render <template> <out>: @@KEY@@ becomes $R_KEY; a block between <!-- if:x --> and <!-- end -->
# is kept only when R_IF_x=1. Removes <out> first, in case it's a link into this skill.
render() {
  rm -f "$2"
  awk '
    /^<!-- if:[a-z]+ -->$/ { f = $0; sub(/^<!-- if:/, "", f); sub(/ -->$/, "", f)
                             skip = (ENVIRON["R_IF_" f] != "1"); next }
    /^<!-- end -->$/       { skip = 0; next }
    skip                   { next }
    { out = ""; line = $0
      while (match(line, /@@[A-Z_]+@@/)) {
        out = out substr(line, 1, RSTART - 1) ENVIRON["R_" substr(line, RSTART + 2, RLENGTH - 4)]
        line = substr(line, RSTART + RLENGTH)
      }
      print out line }' "$1" > "$2"
}

# write_settings <file> <defaultMode or ""> <model or ""> <allow rule>...
write_settings() {
  local f="$1" mode="$2" model="$3" sep="" r
  shift 3
  rm -f "$f"
  {
    echo "{"
    [ -n "$model" ] && echo "  \"model\": $(json_str "$model"),"
    echo "  \"permissions\": {"
    [ -n "$mode" ] && echo "    \"defaultMode\": $(json_str "$mode"),"
    echo "    \"allow\": ["
    for r in "$@"; do printf '%s      %s' "$sep" "$(json_str "$r")"; sep=$',\n'; done
    printf '\n    ]\n  }\n}\n'
  } > "$f"
}

fingerprint() { cat "$@" 2>/dev/null | cksum; }

# ── uninstall ─────────────────────────────────────────────────────────────────────────────────
if [ "$MODE" = uninstall ]; then
  TOTAL=4
  echo "Removing remote-sessions from this computer.$([ "$PLAN" = 1 ] && echo ' (Plan only: nothing changes.)')"
  step "Stopping the launcher and the Slack watcher"
  note "the sessions $LAUNCHER_SESSION and $WATCH_SESSION, if they're running"
  act && { "$BIN/rc-ensure" --stop 2>/dev/null || sess close "$LAUNCHER_SESSION" 2>/dev/null; } | indent
  step "Removing the background service that kept them running"
  case "$SVC" in
    systemd) note "systemd user timer varys-sessions.timer and its service"
             act && { systemctl --user disable --now varys-sessions.timer >/dev/null 2>&1
                      rm -f "$UNITS/varys-sessions.timer" "$UNITS/varys-sessions.service"
                      systemctl --user daemon-reload; } ;;
    launchd) note "launchd agent local.varys-sessions"
             act && { launchctl bootout "gui/$(id -u)/local.varys-sessions" 2>/dev/null; rm -f "$PLIST"; } ;;
    *)       note "none was installed" ;;
  esac
  step "Removing the commands from $BIN"
  for c in $COMMANDS; do
    if [ -L "$BIN/$c" ] && [ "$(readlink "$BIN/$c")" = "$S/$c" ]; then
      note "$c"; act && rm -f "$BIN/$c"
    fi
  done
  step "Removing the launcher's and the watcher's folders"
  for d in "$LAUNCHER_DIR" "$WATCH_DIR"; do
    [ -d "$d" ] && { note "$d"; act && rm -rf "$d"; }
  done
  echo
  echo "Kept: your settings in $CONFIG (delete the file to forget them),"
  echo "your Slack token file, and Claude's transcripts of every session."
  others=$(sess names 2>/dev/null | grep -vxE "$LAUNCHER_SESSION|$WATCH_SESSION" | tr '\n' ' ')
  [ -n "$others" ] && echo "Still running in the background: $others— each is an ordinary Claude session; open it with $(sess hint '<name>') and type /exit when you're done."
  [ "$PLAN" = 1 ] && echo "This was a plan: nothing changed. Run install.sh --uninstall to do it."
  exit 0
fi

# ── settings for this run ─────────────────────────────────────────────────────────────────────
if [ "$FIRST" = 1 ]; then
  [ "$given_project" = 1 ] || PROJECT_DIR="$PWD"
  first_name=$(git config --global user.name 2>/dev/null | awk '{print $1}')
  [ "$OWNER" = "$USER" ] && [ -n "$first_name" ] && OWNER="$first_name"
fi
PROJECT_DIR="${PROJECT_DIR/#\~/$HOME}"
[ -d "$PROJECT_DIR" ] && PROJECT_DIR="$(cd "$PROJECT_DIR" && pwd)"
SLACK_TOKEN_FILE="${SLACK_TOKEN_FILE/#\~/$HOME}"
case "$SLACK_TOKEN_FILE" in ""|/*) ;; *) SLACK_TOKEN_FILE="$PWD/$SLACK_TOKEN_FILE" ;; esac
case "$PERMISSION_MODE" in
  ""|default|manual|acceptEdits|auto|plan|dontAsk|bypassPermissions) ;;
  *) echo "install.sh: --permission-mode must be empty, manual, acceptEdits, auto, plan, dontAsk or bypassPermissions" >&2; exit 2 ;;
esac
case "${SLACK_WATCH_IN:=session}" in
  session|tick) ;;
  *) echo "install.sh: --slack-watch-in must be session or tick" >&2; exit 2 ;;
esac
case "$SLACK_EVERY" in
  5|10|15|20|30) CRON="*/$SLACK_EVERY * * * *" ;;
  60)            CRON="7 * * * *" ;;
  *) echo "install.sh: --slack-every must be 5, 10, 15, 20, 30 or 60" >&2; exit 2 ;;
esac
CLAUDE_BIN="$(command -v claude 2>/dev/null || echo "$CLAUDE_BIN")"
if [ "$OS" = Darwin ]; then LOGIN_SHELL=$(dscl . -read "/Users/$USER" UserShell 2>/dev/null | awk '{print $2}')
else LOGIN_SHELL=$(getent passwd "$USER" 2>/dev/null | cut -d: -f7); fi
[ -x "${LOGIN_SHELL:-}" ] || LOGIN_SHELL="${SHELL:-/bin/bash}"
RS_PATH=$(printf '%s' "$BIN:$ORIG_PATH" | awk -v RS=: 'length($0) && !seen[$0]++' | paste -sd: -)
SLACK=$([ -n "$SLACK_TOKEN_FILE" ] && echo 1 || echo 0)
# #222: in the varys's tick (Varys's setup asks for it) there is no watcher session, and no model
SESSION_WATCH=$([ "$SLACK" = 1 ] && [ "$SLACK_WATCH_IN" = session ] && echo 1 || echo 0)

[ "$PLAN" = 1 ] && echo "Plan only: this says what install.sh would do and changes nothing."

# ── 1. prerequisites ──────────────────────────────────────────────────────────────────────────
step "Checking what this needs"
missing=0
if [ -x "$CLAUDE_BIN" ]; then
  good "Claude Code $("$CLAUDE_BIN" --version 2>/dev/null | awk 'NR==1 {print $1}') ($CLAUDE_BIN)"
  if "$CLAUDE_BIN" auth status 2>/dev/null | grep -q '"authMethod": *"claude.ai"'; then
    good "logged in with a claude.ai account (Remote Control needs one; an API key can't connect)"
  else
    bad "not logged in with a claude.ai account, which Remote Control needs. Run: claude auth login"; missing=1
  fi
else
  bad "Claude Code isn't installed. Install it: curl -fsSL https://claude.ai/install.sh | bash"; missing=1
fi
if ! command -v "$RS_PY" >/dev/null 2>&1; then
  bad "python3 isn't installed. The commands (rc-new, rc-close, rc-ensure) are Python. Install it: $(pkg_cmd python3)"; missing=1
elif lack=$(sess missing); then
  good "$(sess version): keeps each session running in the background, so the phone and this computer can both reach it"
else
  [ -n "$lack" ] || { bad "couldn't check what the sessions need ($RS_PY $RS_HERE/sessions.py missing failed)"; missing=1; }
  while IFS=$'\t' read -r prog why; do
    [ -n "$prog" ] && { bad "$prog isn't installed. It $why, so the phone and this computer can both reach it. Install it: $(pkg_cmd "$prog")"; missing=1; }
  done <<<"$lack"
fi
case "$SVC" in
  systemd) good "systemd user services, to start the launcher at boot and keep it running" ;;
  launchd) good "launchd, to start the launcher when you log in and keep it running" ;;
  *)       bad "no systemd user services here, so nothing restarts the launcher after a reboot; you'd run rc-ensure yourself" ;;
esac
if [ -d "$PROJECT_DIR" ]; then good "project folder $PROJECT_DIR"
else bad "the project folder $PROJECT_DIR doesn't exist"; missing=1; fi

BOT=""
if [ "$SLACK" = 1 ]; then
  if ! command -v python3 >/dev/null 2>&1; then
    bad "the Slack watcher needs python3: $(pkg_cmd python3)"; missing=1
  elif [ ! -r "$SLACK_TOKEN_FILE" ]; then
    bad "can't read the Slack token file $SLACK_TOKEN_FILE"; missing=1
  else
    perm=$(ls -l "$SLACK_TOKEN_FILE" | cut -c5-10)
    [ "$perm" = "------" ] || note "! $SLACK_TOKEN_FILE is readable by other users of this computer: chmod 600 it"
    doc=$(SLACK_TOKEN_FILE="$SLACK_TOKEN_FILE" SLACK_OWNER_ID="$SLACK_OWNER_ID" \
          python3 "$S/slack-watch.py" doctor ${owner_email:+--owner-email "$owner_email"} 2>&1); drc=$?
    BOT=$(awk '/^bot / {print "@" $2}' <<<"$doc")
    id=$(sed -n 's/^SLACK_OWNER_ID=//p' <<<"$doc"); [ -n "$id" ] && SLACK_OWNER_ID="$id"
    if [ -n "$BOT" ]; then
      good "Slack bot $BOT in $(sed -n 's/^workspace *//p' <<<"$doc") (the token itself is never printed)"
      grep -E '^owner ' <<<"$doc" | sed 's/^owner */you on Slack: /' | indent
    fi
    if [ "$drc" != 0 ]; then
      grep -vE '^(bot|workspace|url|token file|owner|SLACK_OWNER_ID)' <<<"$doc" | sed '/^$/d' | indent; missing=1
    fi
    [ -n "$SLACK_OWNER_ID" ] || { bad "the watcher needs to know which Slack user is you: add --slack-owner-email you@example.com"; missing=1; }
    if [ -x "$BIN/q" ]; then  # #222: the queue's Slack script reads with the same file; what it can do, never a token
      qdoc=$(SLACK_TOKEN_FILE="$SLACK_TOKEN_FILE" "$BIN/q" slack doctor 2>&1); qrc=$?
      if grep -q '^key file' <<<"$qdoc"; then
        if [ "$qrc" = 0 ]; then
          good "Slack reads without a model (q slack): as $(sed -n 's/^you  *//p' <<<"$qdoc" | sed 's/ (.*//')"
        else
          note "! Slack reads without a model (q slack) need more; the back office (a model) does them until then:"
          grep -E '^(you  +no |you  +.*: |  missing )' <<<"$qdoc" | sed 's/^ *//' | head -3 | indent
        fi
      fi
    fi
  fi
fi
if [ "$missing" = 1 ] && [ "$PLAN" = 0 ]; then
  echo
  echo "Fix what's marked ✗ above, then run install.sh again. Nothing was changed."
  exit 1
fi

# ── 2. settings ───────────────────────────────────────────────────────────────────────────────
step "Saving your settings in $CONFIG"
note "project folder  $PROJECT_DIR  (new sessions open here)"
note "launcher name   $LAUNCHER_NAME  (how it appears in the Claude app)"
note "your name       $OWNER"
note "permissions     ${PERMISSION_MODE:-your usual Claude default (sessions ask before risky actions; you answer in the app)}"
if [ "$SLACK" = 1 ]; then note "Slack watcher   on, every $SLACK_EVERY minutes$([ "$SLACK_WATCH_IN" = tick ] && echo ", in Varys's tick (no model)")"
else note "Slack watcher   off"; fi
before=$(fingerprint "$CONFIG" "$LAUNCHER_DIR/CLAUDE.md" "$LAUNCHER_DIR/.claude/settings.json")
before_watch=$(fingerprint "$CONFIG" "$WATCH_DIR/CLAUDE.md" "$WATCH_DIR/.claude/settings.json")
if act; then
  mkdir -p "$(dirname "$CONFIG")"
  cat > "$CONFIG.tmp" <<EOF
# remote-sessions settings, written by install.sh. To change one, run install.sh again with that
# option (install.sh --help), or edit this file and then run install.sh again.
PROJECT_DIR=$(q "$PROJECT_DIR")
LAUNCHER_NAME=$(q "$LAUNCHER_NAME")
# on | off. off when something else is the front door (varys's Varys sets it).
LAUNCHER=$(q "${LAUNCHER:-on}")
OWNER=$(q "$OWNER")
PERMISSION_MODE=$(q "$PERMISSION_MODE")
SLACK_TOKEN_FILE=$(q "$SLACK_TOKEN_FILE")
SLACK_OWNER_ID=$(q "$SLACK_OWNER_ID")
SLACK_EVERY=$(q "$SLACK_EVERY")
# session | tick: tick when the varys's tick checks the bot itself, with no model (#222)
SLACK_WATCH_IN=$(q "$SLACK_WATCH_IN")
# Found on this computer by install.sh; background services start with a bare environment.
CLAUDE_BIN=$(q "$CLAUDE_BIN")
LOGIN_SHELL=$(q "$LOGIN_SHELL")
RS_PATH=$(q "$RS_PATH")
EOF
  mv "$CONFIG.tmp" "$CONFIG"
fi

# ── 3. commands ───────────────────────────────────────────────────────────────────────────────
step "Adding the commands to $BIN"
note "rc-new starts a session, rc-close ends one, rc-ensure keeps the launcher running,"
note "rc-prune clears old worktrees (projects with the bead harness). They're links into"
note "$S, so updating the skill updates them."
if act; then
  mkdir -p "$BIN"
  for c in $COMMANDS; do chmod +x "$S/$c"; ln -sfn "$S/$c" "$BIN/$c"; done
fi
case ":$ORIG_PATH:" in
  *":$BIN:"*) ;;
  *) note "! $BIN isn't on your PATH. Add it in your shell profile to type these commands yourself;"
     note "  the launcher uses full paths, so it works either way." ;;
esac

# ── 4. launcher ───────────────────────────────────────────────────────────────────────────────
export R_LAUNCHER_NAME="$LAUNCHER_NAME" R_OWNER="$OWNER" R_BIN="$BIN" R_PROJECT_DIR="$PROJECT_DIR" \
       R_SLACK="$S/slack-watch.py" R_EVERY="$SLACK_EVERY" R_CRON="$CRON" R_BOT="${BOT:-your bot}" \
       R_IF_slack="$SLACK"
R_IF_beads=0; [ -f "$PROJECT_DIR/.claude/scripts/claude-on-bead.sh" ] && R_IF_beads=1
R_IF_prune=0; [ -f "$PROJECT_DIR/.claude/scripts/worktree-prune.sh" ] && R_IF_prune=1
# The varys skill, when installed, adds a task queue the launcher and the watcher feed.
R_IF_queue=0; [ -x "$BIN/q" ] && R_IF_queue=1
R_IF_noqueue=$((1 - R_IF_queue))
export R_IF_beads R_IF_prune R_IF_queue R_IF_noqueue

step "Setting up the launcher's own folder, $LAUNCHER_DIR"
note "The launcher is the always-on Claude session you open from the app to start and close the"
note "others. Its folder holds two files:"
note "  CLAUDE.md               its instructions: start, list and close sessions"
note "  .claude/settings.json   what it may run without asking: rc-new, rc-close, rc-ensure, tmux ls."
if [ "$PERMISSION_MODE" = bypassPermissions ]; then
  note "                          (you run Claude in bypassPermissions, so it won't ask about anything)"
else
  note "                          Anything else, it asks you first in the app."
fi
[ "$R_IF_beads" = 1 ] && note "Your project has the bead harness, so it also knows rc-new --bead and rc-prune."
allow=("Bash($BIN/rc-new:*)" "Bash($BIN/rc-close:*)" "Bash($BIN/rc-ensure:*)"
       "Bash(tmux ls:*)" "Bash(tmux has-session:*)" "Bash(tmux capture-pane:*)")
[ "$R_IF_prune" = 1 ] && allow+=("Bash($BIN/rc-prune:*)")
[ "$SESSION_WATCH" = 1 ] && allow+=("Bash(python3 $S/slack-watch.py check:*)")
[ "$R_IF_queue" = 1 ] && allow+=("Bash($BIN/q:*)")
if act; then
  mkdir -p "$LAUNCHER_DIR/.claude"
  render "$S/launcher-CLAUDE.md" "$LAUNCHER_DIR/CLAUDE.md"
  write_settings "$LAUNCHER_DIR/.claude/settings.json" "" "" "${allow[@]}"
fi

# ── 5. Slack watcher ──────────────────────────────────────────────────────────────────────────
step "The Slack watcher"
if [ "$SLACK" = 1 ] && [ "$SLACK_WATCH_IN" = tick ]; then
  note "Varys's tick checks ${BOT:-your bot} every $SLACK_EVERY minutes for @mentions and DMs, with no model:"
  note "your own messages go to Varys as they are; anyone else's is a notification and a line for"
  note "Varys, which drafts a reply only when you ask. Nothing is sent to anyone without your word."
  if sess alive "$WATCH_SESSION"; then
    note "The watcher session that's running now gets closed: the tick does its work."
    act && "$BIN/rc-close" "$WATCH_SESSION" | indent
  fi
elif [ "$SLACK" = 1 ]; then
  note "An always-on session, slack-watch, checks ${BOT:-your bot} every $SLACK_EVERY minutes for @mentions (in"
  note "channels it's in) and DMs. When something's new it lists it, sends one notification to your"
  note "phone, and drafts replies; it sends nothing to anyone else until you say so in that session."
  note "Your own DMs to the bot count as requests to Claude, and it answers them in the DM."
  note "It runs on Sonnet, since a check is one small command, and in dontAsk mode: it may run only"
  note "slack-watch.py, so nothing written in Slack can get it to do anything else."
  note "Its folder: $WATCH_DIR. It only sees channels the bot is in: /invite ${BOT:-@your-bot} where you want it."
  if act; then
    mkdir -p "$WATCH_DIR/.claude"
    render "$S/slack-watch-CLAUDE.md" "$WATCH_DIR/CLAUDE.md"
    watch_allow=("Bash(python3 $S/slack-watch.py:*)" CronCreate CronList CronDelete PushNotification)
    [ "$R_IF_queue" = 1 ] && watch_allow+=("Bash($BIN/q say:*)")
    write_settings "$WATCH_DIR/.claude/settings.json" dontAsk sonnet "${watch_allow[@]}"
  fi
else
  note "Off: no Slack bot is set up, and everything else works without it."
  note "It's there whenever you want it: an always-on session that checks a Slack bot of yours every"
  note "few minutes for @mentions and DMs, sends one notification to your phone when there's"
  note "something new, and drafts replies for you to approve. Making a bot takes about five minutes;"
  note "the skill's \"Slack watcher\" section walks through it."
  if sess alive "$WATCH_SESSION"; then
    note "The watcher that's running now gets stopped."
    act && "$BIN/rc-close" "$WATCH_SESSION" | indent
  fi
fi

# ── 6. service ────────────────────────────────────────────────────────────────────────────────
case "$SVC" in
  systemd)
    step "Registering a background service: the systemd user timer varys-sessions.timer"
    note "A minute after the computer starts, and every 10 minutes after that, it runs rc-ensure,"
    note "which starts the launcher (and the watcher) if they aren't running."
    linger=$(loginctl show-user "$USER" -p Linger --value 2>/dev/null)
    [ "$linger" = yes ] || note "It also turns on lingering for $USER, so this keeps running when you're logged out."
    if act; then
      mkdir -p "$UNITS"
      cat > "$UNITS/varys-sessions.service" <<EOF
[Unit]
Description=remote-sessions: keep the Claude launcher (and Slack watcher) running

[Service]
Type=oneshot
# The sessions live in tmux, in scopes of their own: never let systemd clean them up with this unit.
KillMode=process
TimeoutStartSec=15min
# the Python the commands run on (#263: they are Python now), found by install.sh
Environment="RS_PYTHON=$RS_PY"
ExecStart=%h/.local/share/varys-app/bin/rc-ensure
EOF
      cat > "$UNITS/varys-sessions.timer" <<'EOF'
[Unit]
Description=remote-sessions: check on the Claude launcher and Slack watcher every 10 minutes

[Timer]
OnBootSec=1min
OnUnitActiveSec=10min

[Install]
WantedBy=timers.target
EOF
      systemctl --user daemon-reload
      if [ "$linger" != yes ] && ! loginctl enable-linger "$USER" 2>/dev/null; then
        note "! couldn't turn on lingering. Run: sudo loginctl enable-linger $USER"
        note "  (without it, the launcher stops when you log out)"
      fi
    fi ;;
  launchd)
    step "Registering a background service: the launchd agent local.varys-sessions"
    note "When you log in, and every 10 minutes after, macOS runs rc-ensure, which starts the"
    note "launcher (and the watcher) if they aren't running. Log: ~/Library/Logs/remote-sessions.log"
    if act; then
      mkdir -p "$(dirname "$PLIST")" "$HOME/Library/Logs"
      cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>local.varys-sessions</string>
  <key>ProgramArguments</key><array><string>$BIN/rc-ensure</string></array>
  <key>EnvironmentVariables</key><dict><key>RS_PYTHON</key><string>$RS_PY</string></dict>
  <key>RunAtLoad</key><true/>
  <key>StartInterval</key><integer>600</integer>
  <key>AbandonProcessGroup</key><true/>
  <key>StandardOutPath</key><string>$HOME/Library/Logs/remote-sessions.log</string>
  <key>StandardErrorPath</key><string>$HOME/Library/Logs/remote-sessions.log</string>
</dict>
</plist>
EOF
    fi ;;
  *)
    step "No background service on this computer"
    note "After each restart, run rc-ensure yourself to start the launcher." ;;
esac

# ── 7. start ──────────────────────────────────────────────────────────────────────────────────
step "Starting it"
after=$(fingerprint "$CONFIG" "$LAUNCHER_DIR/CLAUDE.md" "$LAUNCHER_DIR/.claude/settings.json")
after_watch=$(fingerprint "$CONFIG" "$WATCH_DIR/CLAUDE.md" "$WATCH_DIR/.claude/settings.json")
if act; then
  if [ "${LAUNCHER:-on}" != off ] && sess alive "$LAUNCHER_SESSION" && [ "$before" != "$after" ]; then
    note "The launcher's settings changed, so it restarts to pick them up."
    "$BIN/rc-ensure" --restart launcher 2>&1 | indent
  fi
  if [ "$SESSION_WATCH" = 1 ] && sess alive "$WATCH_SESSION" && [ "$before_watch" != "$after_watch" ]; then
    note "The watcher's settings changed, so it restarts to pick them up."
    "$BIN/rc-ensure" --restart slack-watch 2>&1 | indent
  fi
  "$BIN/rc-ensure" 2>&1 | indent
  case "$SVC" in
    systemd) systemctl --user enable --now varys-sessions.timer >/dev/null 2>&1 ;;
    launchd) launchctl bootout "gui/$(id -u)/local.varys-sessions" 2>/dev/null
             launchctl bootstrap "gui/$(id -u)" "$PLIST" 2>/dev/null || launchctl load -w "$PLIST" ;;
  esac
  echo
  "$BIN/rc-ensure" --status | indent
else
  note "rc-ensure starts the launcher. The first time, Claude asks whether to trust its folder;"
  note "rc-ensure answers yes, because it's the folder this setup made."
  [ "$SESSION_WATCH" = 1 ] && note "Then it starts the Slack watcher, which schedules its check every $SLACK_EVERY minutes."
fi

echo
if [ "$PLAN" = 1 ]; then
  echo "This was a plan: nothing changed. Run install.sh again without --plan, with the same options, to do it."
  exit 0
fi
echo "Done. How to use it:"
echo "  • Phone: Claude app → Code → \"$LAUNCHER_NAME\" (a computer icon with a green dot). Ask it to"
echo "    \"start a session called test\"; the new session appears in the list as test."
echo "  • This computer: tmux attach -t test opens the same session; Ctrl-b d leaves it running."
echo "  • Finished: tell the session \"we're done\", or run rc-close test."
[ "$SLACK" = 1 ] && echo "  • Slack: DM ${BOT:-the bot} \"hello\"; within $SLACK_EVERY minutes you get a notification and a reply."
echo "  • Keep the computer awake while it's plugged in, or the phone can't reach it."
echo "  • Health: rc-ensure --status    Undo: bash $S/install.sh --uninstall"
