#!/usr/bin/env bash
# #430 home guard: tests write fake logins under HOME, so never a real one: refuse unless HOME is inside $SANDBOX (tests/sandbox.sh)
_h=$(cd "$HOME" 2>/dev/null && pwd -P) || _h=/nonexistent; _sb=$(cd "${SANDBOX:-/nonexistent}" 2>/dev/null && pwd -P) || _sb=/nonexistent
if [ -z "${SANDBOX:-}" ] || [ "${_h#"$_sb"/}" = "$_h" ] || [ "$_h" = "$(cd "$(eval echo "~$(id -un)")" && pwd -P)" ]; then
  echo "REFUSING to run $0: it writes fake logins under HOME ($_h). Run it in a sandbox: tests/sandbox.sh bash $0 (or tests/run-unit.sh <name>)" >&2; exit 2
fi; unset _h _sb
# start_tmux gives a session a clean environment, but one that still says what the terminal can do:
# without TERM and COLORTERM, Claude Code inside the session draws without colour. Starts a real
# session on a private tmux server (its own TMUX_TMPDIR), so it never touches your sessions.
#   bash skills/remote-sessions/scripts/tests/test_start_tmux_env.sh
set -euo pipefail
S="$(cd "$(dirname "$0")/.." && pwd)"
T=$(mktemp -d)
export TMUX_TMPDIR="$T/tmux" RS_CONFIG="$T/none" LOGIN_SHELL=/bin/sh
mkdir -p "$TMUX_TMPDIR" "$T/bin"
trap 'tmux kill-server 2>/dev/null || true; rm -rf "$T"' EXIT
printf '#!/bin/sh\nexit 1\n' > "$T/bin/systemd-run"; chmod +x "$T/bin/systemd-run"   # no systemd scope in a test
export PATH="$T/bin:$PATH"
unset TMUX
fail() { echo "FAIL: $*"; exit 1; }
# shellcheck source=../common.sh
. "$S/common.sh"

export CLAUDECODE=1 TERM=xterm-kitty COLORTERM=truecolor   # the caller's: must not leak, except as below
start_tmux rcenv-test "$T" "env > $T/env.txt; sleep 30"
for _ in $(seq 1 50); do [ -s "$T/env.txt" ] && break; sleep 0.1; done
[ -s "$T/env.txt" ] || fail "the session never ran"
want=$(tmux show -gv default-terminal 2>/dev/null || echo tmux-256color)
grep -qx "TERM=$want" "$T/env.txt" || fail "TERM should be tmux's default-terminal ($want); got: $(grep '^TERM=' "$T/env.txt" || echo none)"
grep -qx 'COLORTERM=truecolor' "$T/env.txt" || fail "COLORTERM=truecolor missing (tmux passes 24-bit colour on, or maps it down)"
grep -q '^CLAUDECODE=' "$T/env.txt" && fail "CLAUDECODE leaked from the caller"
grep -qx 'DISABLE_AUTO_UPDATE=true' "$T/env.txt" || fail "DISABLE_AUTO_UPDATE=true missing (oh-my-zsh's update question stops an unattended shell)"
grep -q "^HOME=$HOME\$" "$T/env.txt" || fail "HOME missing"
echo "start_tmux env ok"
