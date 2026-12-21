#!/usr/bin/env bash
# #430 home guard: tests write fake logins under HOME, so never a real one: refuse unless HOME is inside $SANDBOX (tests/sandbox.sh)
_h=$(cd "$HOME" 2>/dev/null && pwd -P) || _h=/nonexistent; _sb=$(cd "${SANDBOX:-/nonexistent}" 2>/dev/null && pwd -P) || _sb=/nonexistent
if [ -z "${SANDBOX:-}" ] || [ "${_h#"$_sb"/}" = "$_h" ] || [ "$_h" = "$(cd "$(eval echo "~$(id -un)")" && pwd -P)" ]; then
  echo "REFUSING to run $0: it writes fake logins under HOME ($_h). Run it in a sandbox: tests/sandbox.sh bash $0 (or tests/run-unit.sh <name>)" >&2; exit 2
fi; unset _h _sb
# #163: a profile on a one-year token (env.CLAUDE_CODE_OAUTH_TOKEN pinned in its settings.json, or the original's older
# .oauth-token file) has no Remote Control, so rc-new starts it as a named session only; a signed-in profile still gets
# --remote-control. A private tmux server and a stand-in claude that logs its arguments; nothing real starts.
#   bash skills/session-tools/scripts/tests/test_rc_new_token.sh
set -euo pipefail
S="$(cd "$(dirname "$0")/.." && pwd)"
T=$(mktemp -d)
export TMUX_TMPDIR="$T/tmux" RS_CONFIG="$T/rsconfig" LOGIN_SHELL=/bin/sh
mkdir -p "$TMUX_TMPDIR" "$T/bin" "$T/work"
trap 'tmux kill-server 2>/dev/null || true; rm -rf "$T"' EXIT
printf '#!/bin/sh\nexit 1\n' > "$T/bin/systemd-run"; chmod +x "$T/bin/systemd-run"   # no systemd scope in a test
cat > "$T/bin/claude" <<'EOF'
#!/bin/sh
# log the arguments where the test reads them (env -i clears a session's variables, so a fixed place), then look like a
# session: <config dir>/sessions/<pid>.json, and stay up
d="${CLAUDE_CONFIG_DIR:-$HOME/.claude}"
echo "$*" >> "$(dirname "$0")/../args.log"
mkdir -p "$d/sessions"
echo "{\"pid\": $$, \"status\": \"idle\"}" > "$d/sessions/$$.json"
exec sleep 60
EOF
chmod +x "$T/bin/claude"
echo "CLAUDE_BIN=$T/bin/claude" > "$RS_CONFIG"
export PATH="$T/bin:$PATH"
unset TMUX CLAUDE_CODE_OAUTH_TOKEN
fail() { echo "FAIL: $*"; cat "$T/args.log" 2>/dev/null; exit 1; }

tok="sk-""ant-oat01-""$(printf 'A%.0s' $(seq 1 95))"
mkdir -p "$T/seat" "$T/signed" "$T/legacy"
printf '{"env": {"CLAUDE_CODE_OAUTH_TOKEN": "%s"}}\n' "$tok" > "$T/seat/settings.json"
printf '{"theme": "dark"}\n' > "$T/signed/settings.json"
printf '%s\n' "$tok" > "$T/legacy/.oauth-token"

CLAUDE_CONFIG_DIR="$T/seat" "$S/rc-new" tokseat --dir "$T/work" >/dev/null 2>&1 || true
CLAUDE_CONFIG_DIR="$T/signed" "$S/rc-new" signed --dir "$T/work" >/dev/null 2>&1 || true
CLAUDE_CONFIG_DIR="$T/legacy" "$S/rc-new" legacy --dir "$T/work" >/dev/null 2>&1 || true
for _ in $(seq 1 50); do [ "$(wc -l < "$T/args.log" 2>/dev/null || echo 0)" -ge 3 ] && break; sleep 0.1; done

grep -q -- "-n tokseat" "$T/args.log" || fail "the token seat's session didn't start"
grep -- "-n tokseat" "$T/args.log" | grep -q -- "--remote-control" && fail "a token seat was started with --remote-control"
grep -- "-n legacy" "$T/args.log" | grep -q -- "--remote-control" && fail "a seat with .oauth-token was started with --remote-control"
grep -q -- "--remote-control signed -n signed" "$T/args.log" || fail "a signed-in profile lost --remote-control"
grep -q "$tok" "$T/args.log" && fail "the token reached the command line"
echo "rc-new on a token seat ok"
