#!/usr/bin/env bash
# prompts-real.sh: the app answers prompts of the real Claude Code on this computer (#43). By hand, after a Claude Code update:
#
#   tests/prompts-real.sh            sessions in herdr when this computer has it, else in tmux (SESSIONS_BACKEND=tmux picks it)
#
# Everything is throwaway: a sandbox home (tests/sandbox.sh) with a made-up API key, a stand-in for the Messages API
# (tests/fakes/messages_api.py: no account, no usage) and a page server whose "delete" only writes a line in a log
# (tests/fakes/pages_mcp.py). A red line names a prompt whose shape changed: save its screen in
# skills/varys/scripts/tests/screens-<version>/ and teach opq_stuck.py.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
CLAUDE="$(readlink -f "$(command -v claude)")"
command -v herdr >/dev/null 2>&1 && export SESSIONS_BACKEND="${SESSIONS_BACKEND:-herdr}"
exec "$ROOT/tests/sandbox.sh" python3 "$ROOT/tests/prompts_real.py" "$CLAUDE"
