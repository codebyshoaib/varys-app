#!/usr/bin/env bash
# #430 home guard: tests write fake logins under HOME, so never a real one: refuse unless HOME is inside $SANDBOX (tests/sandbox.sh)
_h=$(cd "$HOME" 2>/dev/null && pwd -P) || _h=/nonexistent; _sb=$(cd "${SANDBOX:-/nonexistent}" 2>/dev/null && pwd -P) || _sb=/nonexistent
if [ -z "${SANDBOX:-}" ] || [ "${_h#"$_sb"/}" = "$_h" ] || [ "$_h" = "$(cd "$(eval echo "~$(id -un)")" && pwd -P)" ]; then
  echo "REFUSING to run $0: it writes fake logins under HOME ($_h). Run it in a sandbox: tests/sandbox.sh bash $0 (or tests/run-unit.sh <name>)" >&2; exit 2
fi; unset _h _sb
# The `varys` command: one word opens the real Varys (its tmux session), never a copy.
# Runs against a throwaway queue folder, two fake accounts and a fake tmux that only records what it
# was asked to do, so it never touches the real Varys.
#   bash tests/test_godfather_cmd.sh
set -euo pipefail
S="$(cd "$(dirname "$0")/.." && pwd)"
T=$(mktemp -d); trap 'kill $(jobs -p) 2>/dev/null; rm -rf "$T"' EXIT
fail() { echo "FAIL: $*"; exit 1; }
mkdir -p "$T/bin" "$T/main/sessions" "$T/second/sessions" "$T/data/godfather"
export OPQ_DATA="$T/data" OPQ_CONFIG="$T/config" OPQ_STATE="$T/state" OPQ_DB="$T/q.db" OPQ_NO_KICK=1
printf 'ACCOUNTS=main=%s/main,second=%s/second\nGODFATHER_ACCOUNT=main\n' "$T" "$T" > "$OPQ_CONFIG"
GD="$T/data/godfather"

# fake tmux: "godfather" exists while $T/up exists; its pane is the pid in $T/up
cat > "$T/bin/tmux" <<EOF
#!/usr/bin/env bash
echo "\$*" >> "$T/tmux.log"
case "\$1" in
  list-panes) [ -f "$T/up" ] && echo "varys \$(cat "$T/up")"; exit 0 ;;
  has-session) [ -f "$T/up" ] ;;
  *) exit 0 ;;
esac
EOF
chmod +x "$T/bin/tmux"
export PATH="$T/bin:$PATH"
gf() { python3 "$S/godfather" "$@"; }
session() {  # session <account> <pid> <session id> <folder>
  printf '{"pid": %s, "sessionId": "%s", "cwd": "%s", "status": "idle", "kind": "interactive", "startedAt": %s000}\n' \
    "$2" "$3" "$4" "$(date +%s)" > "$T/$1/sessions/$2.json"
}

# ── not running ──
out=$(gf 2>&1) && fail "should fail while Varys isn't running"
echo "$out" | grep -q "isn't running" || fail "says it isn't running: $out"
echo "$out" | grep -q 'q-dispatch' || fail "says how to start it now: $out"

# ── running in tmux ──
sleep 300 & GF=$!
echo "$GF" > "$T/up"
session main "$GF" S1 "$GD"
out=$(gf --status 2>&1) || fail "status: $out"
echo "$out" | grep -q "tmux session 'varys'" || fail "status names the tmux session: $out"
echo "$out" | grep -q 'main' || fail "status names the account: $out"
echo "$out" | grep -q 'Ctrl-b d' || fail "status says how to leave it running: $out"
echo "$out" | grep -qi 'copy' && fail "no copies yet: $out"
grep -q attach "$T/tmux.log" && fail "--status must not attach"

: > "$T/tmux.log"
env -u TMUX python3 "$S/godfather" >/dev/null 2>&1 || fail "attach"
grep -q '^attach-session -t =varys' "$T/tmux.log" || fail "attaches to godfather: $(cat "$T/tmux.log")"
grep -q 'Ctrl-b d' "$T/tmux.log" || fail "reminds, inside tmux, how to leave it running"

: > "$T/tmux.log"
TMUX=/tmp/x,1,0 python3 "$S/godfather" >/dev/null 2>&1 || fail "switch"
grep -q '^switch-client -t =varys' "$T/tmux.log" || fail "switches when already in tmux: $(cat "$T/tmux.log")"

# ── a second copy of its conversation (claude → /resume in its folder), and another session there ──
sleep 300 & COPY=$!
session main "$COPY" S1 "$GD"
sleep 300 & OTHER=$!
session second "$OTHER" S9 "$GD"
sleep 300 & ELSEWHERE=$!
session main "$ELSEWHERE" S1x "$T"
out=$(gf --status 2>&1) || fail "status with copies: $out"
echo "$out" | grep -q "second copy" || fail "names the second copy: $out"
echo "$out" | grep -q "$COPY" || fail "gives the copy's pid: $out"
echo "$out" | grep -q '/exit' || fail "says how to close it: $out"
echo "$out" | grep -q "$OTHER" || fail "names another Claude session in Varys's folder: $out"
echo "$out" | grep -q "$ELSEWHERE" && fail "a session in another folder is none of its business: $out"
echo "$out" | grep -q "$GF" && echo "$out" | grep "$GF" | grep -qi copy && fail "the real one is not a copy: $out"
: > "$T/tmux.log"
out=$(env -u TMUX python3 "$S/godfather" </dev/null 2>&1) || fail "attach with a copy open: $out"
echo "$out" | grep -q "second copy" || fail "warns before attaching: $out"
grep -q '^attach-session' "$T/tmux.log" || fail "still opens the real one"

# ── a dead session file is ignored ──
kill "$COPY" "$OTHER"; wait "$COPY" "$OTHER" 2>/dev/null || true
out=$(gf --status 2>&1)
echo "$out" | grep -qi 'copy' && fail "a closed copy is gone: $out"

# ── installed with the other commands ──
grep -q '"godfather"' <(grep '^CMDS = ' "$S/godfather_setup.py") || fail "setup links godfather into ~/.local/bin"
echo "varys command ok"
