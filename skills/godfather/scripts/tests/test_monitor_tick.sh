#!/usr/bin/env bash
# #430 home guard: tests write fake logins under HOME, so never a real one: refuse unless HOME is inside $SANDBOX (tests/sandbox.sh)
_h=$(cd "$HOME" 2>/dev/null && pwd -P) || _h=/nonexistent; _sb=$(cd "${SANDBOX:-/nonexistent}" 2>/dev/null && pwd -P) || _sb=/nonexistent
if [ -z "${SANDBOX:-}" ] || [ "${_h#"$_sb"/}" = "$_h" ] || [ "$_h" = "$(cd "$(eval echo "~$(id -un)")" && pwd -P)" ]; then
  echo "REFUSING to run $0: it writes fake logins under HOME ($_h). Run it in a sandbox: tests/sandbox.sh bash $0 (or tests/run-unit.sh <name>)" >&2; exit 2
fi; unset _h _sb
# test_monitor_tick.sh — #125 through the real tick: two monitors approved, q-dispatch run twice (in a throwaway home,
# tests/sandbox.sh; the fake claude on PATH). A monitor forced red reaches Varys's for-you list once, urgent; the
# normal one's runs say "no model" in the tick's log; every reading is kept. Run: tests/sandbox.sh bash tests/test_monitor_tick.sh
set -u
S="$(cd "$(dirname "$0")/.." && pwd)"
case "$HOME" in "$SANDBOX"/*) ;; *) echo "run me through tests/sandbox.sh"; exit 2 ;; esac
mkdir -p "$HOME/.config/varys" "$HOME/main"
printf 'ACCOUNTS=main=%s/main\nMONITOR_EXPLAIN_MAX=0\nMONITOR_MORNING=off\n' "$HOME" > "$HOME/.config/varys/config"
FAKES="$(cd "$S/../../../tests/fakes" 2>/dev/null && pwd)"
[ -n "$FAKES" ] && export PATH="$FAKES:$PATH"
export OPQ_NO_KICK=1
fails=0
check() { if [ "$2" != "$3" ]; then echo "FAIL $1: got '$2', want '$3'"; fails=$((fails + 1)); fi; }
db() { python3 -c "import sqlite3,os,sys; c=sqlite3.connect(os.path.expanduser('~/.local/share/varys/queue.db')); r=c.execute(sys.argv[1]).fetchone(); c.commit(); print(r[0] if r else '')" "$1"; }

python3 "$S/q" mon add "Errors, last hour" --source command --query "echo 22" --group Bot --every 15m --bad up >/dev/null || fails=$((fails + 1))
python3 "$S/q" mon add "Forced red" --source command --query "echo 500" --group Bot --every 15m --red-above 100 --confirm 1 >/dev/null || fails=$((fails + 1))
check "a draft doesn't run" "$(timeout 120 python3 "$S/q-dispatch" >/dev/null 2>&1; db "select count(*) from monitor_readings")" "0"
python3 "$S/q" mon approve 1 >/dev/null && python3 "$S/q" mon approve 2 >/dev/null
for _ in 1 2; do
  timeout 120 python3 "$S/q-dispatch" >/dev/null 2>&1
  db "update monitors set next_at=0 where status='on'" >/dev/null
done
LOG="$HOME/.local/state/varys/dispatch.log"
check "every reading kept" "$(db "select count(*) from monitor_readings")" "4"
check "red told once, urgent" "$(db "select count(*) from messages where source='monitor #2' and urgent=1 and text like '%RED · Bot · Forced red: 500%'")" "1"
check "the normal one tells nothing" "$(db "select count(*) from messages where source='monitor #1'")" "0"
check "its runs say no model in the tick's log" "$(grep -c 'monitor #1 Errors, last hour: 22 .* no model' "$LOG")" "2"
check "the red run says it went on the list" "$(grep -c 'monitor #2 Forced red: 500 (very high) · RED, on the for-you list' "$LOG")" "1"
[ "$fails" = 0 ] && echo ok || { echo "$fails failure(s)"; tail -20 "$LOG"; exit 1; }
