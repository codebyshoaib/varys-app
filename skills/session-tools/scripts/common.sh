# common.sh — shared by the remote-sessions commands; sourced, not run.
# Loads ~/.config/varys-sessions/config (written by install.sh) and holds the helpers that differ
# between Linux and macOS. Written for bash 3.2, the bash macOS ships.

RS_CONFIG="${RS_CONFIG:-$HOME/.config/varys-sessions/config}"
# shellcheck source=/dev/null
[ -f "$RS_CONFIG" ] && . "$RS_CONFIG"

# Containers, cron and some services start without USER.
: "${USER:=$(id -un)}"

# Defaults for anything the config doesn't set.
: "${PROJECT_DIR:=$HOME}"
: "${LAUNCHER_NAME:=$(hostname -s 2>/dev/null || echo this computer) launcher}"
: "${OWNER:=$USER}"
: "${PERMISSION_MODE:=}"
: "${LOGIN_SHELL:=${SHELL:-/bin/bash}}"
: "${SLACK_TOKEN_FILE:=}"
: "${SLACK_OWNER_ID:=}"
: "${SLACK_EVERY:=10}"
: "${SLACK_WATCH_IN:=session}"   # session | tick (#222: the varys's tick checks the bot, no model)
# Services start with a bare PATH; the config keeps the one install.sh saw.
[ -n "${RS_PATH:-}" ] && export PATH="$RS_PATH:$PATH"
: "${CLAUDE_BIN:=$(command -v claude 2>/dev/null || echo "$HOME/.local/bin/claude")}"

BIN="$HOME/.local/share/varys-app/bin"   # Varys: its own commands; upstream's stay in ~/.local/bin
LAUNCHER_SESSION=rc-launcher
LAUNCHER_DIR="$HOME/.local/share/varys-rc-launcher"
WATCH_SESSION=slack-watch
WATCH_DIR="$HOME/.local/share/varys-slack-watch"
OS="$(uname -s)"

# #263: the commands themselves are Python now (rc.py, on the sessions module), so nothing here runs tmux. What stays
# is the settings, for install.sh and claude-rc-launcher, and start_tmux, which the older shell tests call.
RS_DIR="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")" && pwd -P)"
RS_PY="$(command -v python3 2>/dev/null || echo python3)"

# start_tmux <name> <folder> <command line>: a detached session running the command in your login shell, with a clean
# environment (rc.py start_session). CAP_SLICE, CAP_HIGH, CAP_MAX, CAP_SWAP, CAP_CPU_WEIGHT, CAP_CPU_QUOTA in the
# environment put the command in a capped scope, as rc-new's cap flags do.
start_tmux() { RS_OS="$OS" "$RS_PY" "$RS_DIR/rc.py" start-session "$@"; }

# A unix time as "Wed 28 Oct 15:24", on GNU or BSD date.
fmt_time() { date -d "@$1" '+%a %d %b %H:%M' 2>/dev/null || date -r "$1" '+%a %d %b %H:%M'; }
