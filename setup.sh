#!/usr/bin/env bash
# setup.sh — install Varys on this computer, update it, or remove it. Start with: ./setup.sh --plan
#
#   ./setup.sh --plan              what it would do (nothing changes)
#   ./setup.sh                     install or update (asks a few questions in a terminal)
#   ./setup.sh --answers FILE      the same, answers from FILE (KEY=value lines; ./setup.sh --help lists them)
#   ./setup.sh --status | --uninstall | --adopt
#
# Linux (systemd) and macOS (launchd). Windows 11 runs natively with setup.ps1 (experimental). Needs python3 3.9+, tmux, git and
# Claude Code logged in with a claude.ai account.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
if ! command -v python3 >/dev/null 2>&1; then
  hint="install python3 with your package manager"
  if [ "$(uname -s)" = Darwin ]; then hint="brew install python3"
  elif command -v dnf >/dev/null 2>&1; then hint="sudo dnf install -y python3"
  elif command -v apt-get >/dev/null 2>&1; then hint="sudo apt-get install -y python3"; fi
  echo "setup.sh: needs python3 (3.9 or newer): $hint" >&2
  exit 1
fi
python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)' ||
  { echo "setup.sh: python3 is $(python3 -V 2>&1); 3.9 or newer is needed" >&2; exit 1; }
exec python3 "$here/skills/godfather/scripts/godfather_setup.py" "$@"
