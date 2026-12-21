#!/usr/bin/env bash
# caps-real.sh — #57's one check against this computer's real systemd (everything else runs in tests/sandbox.sh with a
# stand-in systemd-run). It starts two sessions the way rc-new does, on a private tmux server: a queue session with
# memory caps in a test slice (godfather-queue-test.slice, under varys-queue.slice) and one without, like
# Varys's. Then it proves:
#   - the queue session's pane runs in godfather-queue-test.slice/vyq-<name>.scope with MemoryHigh, MemoryMax,
#     MemorySwapMax and OOMPolicy=continue set; the other session isn't in the slice
#   - a memory hog in the capped session is stopped by the kernel (oom_kill) while the session's shell lives on
#   - opq reads the cap and the stopped process from the scope; set-property --runtime moves a cap (what the tick does)
#   - #70: a session held at its own slow line reads as slowed by its cap, and its stalls (which show in the machine's)
#     don't fire the guard's stall rule: they're left out as the queue's own
#   - #73: the queue session's scope has the CPU weight and quota it was given (cpu.weight, cpu.max), opq reads them back,
#     and set-property --runtime moves the weight (what the tick does when a task's priority changes). Skipped, and said,
#     where the user manager doesn't delegate the cpu controller.
# Then it removes what it made: the tmux server, the scopes, the test slice and its runtime settings (and the parent
# slices, when they weren't there before and are empty). Linux with a systemd user manager and the memory controller
# delegated; it says so and stops otherwise.
#   bash tests/caps-real.sh
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
S="$ROOT/skills/session-tools/scripts"
SLICE=godfather-queue-test.slice
NAME=q0-captest
UNIT=vyq-$NAME.scope
pass=0; fail=0
ok()  { pass=$((pass + 1)); echo "  ok   $*"; }
bad() { fail=$((fail + 1)); echo "  FAIL $*"; }

[ "$(uname -s)" = Linux ] || { echo "caps-real: Linux only (macOS has no cgroups: the guards are its protection)"; exit 0; }
uid=$(id -u)
um="/sys/fs/cgroup/user.slice/user-$uid.slice/user@$uid.service"
systemctl --user show-environment >/dev/null 2>&1 || { echo "caps-real: no systemd user manager here"; exit 0; }
grep -qw memory "$um/cgroup.subtree_control" 2>/dev/null || { echo "caps-real: the memory controller isn't delegated to the user manager"; exit 0; }
parent_before=$(systemctl --user is-active varys-queue.slice 2>/dev/null)

T=$(mktemp -d)
export TMUX_TMPDIR="$T/tmux" RS_CONFIG="$T/none" LOGIN_SHELL=/bin/sh
mkdir -p "$TMUX_TMPDIR"
cleanup() {
  tmux kill-server 2>/dev/null
  sleep 1
  systemctl --user stop "$UNIT" vyq-q0-slowtest.scope "$SLICE" >/dev/null 2>&1
  systemctl --user revert "$SLICE" "$UNIT" vyq-q0-slowtest.scope >/dev/null 2>&1
  systemctl --user reset-failed "$UNIT" vyq-q0-slowtest.scope >/dev/null 2>&1
  if [ "$parent_before" != active ]; then  # this check made the parents: take them away again, if nothing else is in them
    for p in varys-queue.slice varys.slice; do
      d="$um/varys.slice"; [ "$p" = varys-queue.slice ] && d="$d/varys-queue.slice"
      [ -z "$(find "$d" -name cgroup.procs -exec cat {} + 2>/dev/null)" ] && systemctl --user stop "$p" >/dev/null 2>&1
    done
  fi
  rm -rf "$T"
}
trap cleanup EXIT
unset TMUX
# shellcheck source=../skills/session-tools/scripts/common.sh
. "$S/common.sh"

cat > "$T/hog.py" <<'EOF'
# grows by 10 MB at a time to 1 GB, far past the 200 MB cap
b = []
for i in range(100):
    b.append(bytearray(10 * 1024 * 1024))
print("hog survived")
EOF
echo "── a capped queue session (stopped at 200M, no swap), a slowed one (slowed at 100M) and an uncapped one, in a private tmux"
# The stop line: slow and stop at the same 200M, so the hog meets the kernel's OOM killer at once instead of waiting at
# the slow line (between the two the kernel makes a growing process wait: "slowed down", checked below).
cpu=0; grep -qw cpu "$um/cgroup.subtree_control" 2>/dev/null && cpu=1
CW=""; CQ=""; [ "$cpu" = 1 ] && { CW=400; CQ=50%; }   # #73: what a P0 session gets, and a quota
CAP_SLICE=$SLICE CAP_HIGH=200M CAP_MAX=200M CAP_SWAP=0 CAP_CPU_WEIGHT=$CW CAP_CPU_QUOTA=$CQ \
  start_tmux "$NAME" "$T" "echo \$\$ > $T/shell.pid; python3 $T/hog.py; echo \$? > $T/hog.rc; sleep 600"
CAP_SLICE=$SLICE CAP_HIGH=100M CAP_MAX=1G CAP_SWAP=0 \
  start_tmux q0-slowtest "$T" "printf '%s' '\$HOME, \${USER} and \$\$' > $T/lit.txt; python3 $T/hog.py; sleep 600"
start_tmux gf-captest "$T" "sleep 600"
for _ in $(seq 1 50); do [ -s "$T/shell.pid" ] && break; sleep 0.2; done
pane=$(tmux display-message -p -t "=$NAME:" '#{pane_pid}' 2>/dev/null)
other=$(tmux display-message -p -t "=gf-captest:" '#{pane_pid}' 2>/dev/null)
cg=$(sed -n 's/^0:://p' "/proc/$pane/cgroup" 2>/dev/null)
case "$cg" in */varys-queue.slice/$SLICE/$UNIT) ok "the queue session's pane is in $SLICE/$UNIT" ;; *) bad "the pane's cgroup is $cg" ;; esac
case "$(sed -n 's/^0:://p' "/proc/$other/cgroup")" in *"$SLICE"*) bad "the uncapped session is in the slice" ;; *) ok "the uncapped session (like Varys's) isn't in the slice" ;; esac
props=$(systemctl --user show "$UNIT" -p MemoryHigh -p MemoryMax -p MemorySwapMax -p OOMPolicy 2>/dev/null | sort | tr '\n' ' ')
[ "$props" = "MemoryHigh=209715200 MemoryMax=209715200 MemorySwapMax=0 OOMPolicy=continue " ] && ok "its caps: $props" || bad "its caps: $props"

for _ in $(seq 1 30); do [ -s "$T/lit.txt" ] && break; sleep 0.2; done
[ "$(cat "$T/lit.txt" 2>/dev/null)" = '$HOME, ${USER} and $$' ] && ok "a \$ in a capped session's command arrives as typed (systemd-run doesn't expand it)" ||
  bad "a \$ in the command arrived as '$(cat "$T/lit.txt" 2>/dev/null)'"

echo "── the hog at the stop line"
for _ in $(seq 1 120); do [ -s "$T/hog.rc" ] && break; sleep 0.5; done
rc=$(cat "$T/hog.rc" 2>/dev/null)
[ "$rc" = 137 ] && ok "the kernel stopped the hog (exit 137, SIGKILL)" || bad "the hog ended with '${rc:-nothing}' (want 137)"
kills=$(awk '$1 == "oom_kill" {print $2}' "/sys/fs/cgroup$cg/memory.events" 2>/dev/null)
[ "${kills:-0}" -ge 1 ] && ok "memory.events counts it (oom_kill $kills)" || bad "oom_kill is '${kills:-?}'"
kill -0 "$(cat "$T/shell.pid")" 2>/dev/null && ok "the session's shell lives on (OOMPolicy=continue)" || bad "the session's shell is gone"
[ "$(tmux display-message -p -t "=$NAME:" '#{pane_dead}' 2>/dev/null)" = 0 ] && ok "its pane is alive" || bad "its pane died"

echo "── the hog at the slow line"
sleep 4
scg=$(sed -n 's/^0:://p' "/proc/$(tmux display-message -p -t "=q0-slowtest:" '#{pane_pid}')/cgroup")
highs=$(awk '$1 == "high" {print $2}' "/sys/fs/cgroup$scg/memory.events" 2>/dev/null)
cur=$(cat "/sys/fs/cgroup$scg/memory.current" 2>/dev/null)
[ "${highs:-0}" -ge 1 ] && [ "${cur:-0}" -lt $((160 * 1024 * 1024)) ] &&
  ok "the kernel holds it near its slow line (memory.events high $highs, $((cur / 1048576)) MB in use, its stop line 1 GB)" ||
  bad "slow line: memory.events high '${highs:-?}', ${cur:-?} bytes in use"

echo "── #70: a session pinned at its own slow line is slowed by its cap, not a machine emergency"
read -r slowed stalled crit outside host < <(python3 - "$ROOT/skills/godfather/scripts" "$scg" <<'EOF'
import sys
sys.path.insert(0, sys.argv[1])
import opq
c = opq.cgroup_cap(sys.argv[2]) or {}
r = opq.resources()
rules = {x["key"]: x for x in opq.guard_rules(r)}
print(c.get("slowed"), c.get("stalled"), rules["stall_pause"]["fired"], opq.outside_pressure(r)["full10"], r["psi_full10"])
EOF
)
[ "$slowed" = True ] && [ "$stalled" != None ] && ok "opq reads it as slowed by its cap (its own stalls ${stalled}%)" || bad "slowed '$slowed', stalled '$stalled'"
[ "$crit" = False ] && ok "the stall rule doesn't fire (outside the queue ${outside}% of the machine's ${host}%)" ||
  bad "the stall rule fired (outside the queue $outside%, the machine $host%)"

echo "── what the dashboard and the tick see"
read -r high kills2 < <(python3 - "$ROOT/skills/godfather/scripts" "$cg" <<'EOF'
import sys
sys.path.insert(0, sys.argv[1])
import opq
c = opq.cgroup_cap(sys.argv[2]) or {}
print(c.get("high_gb"), c.get("kills"))
EOF
)
[ "$high" = 0.2 ] && [ "${kills2:-0}" -ge 1 ] && ok "opq.cgroup_cap reads the cap (0.2 GB) and the stopped process" || bad "opq.cgroup_cap: high $high, kills $kills2"
systemctl --user set-property --runtime "$UNIT" MemoryHigh=170M MemoryMax=190M >/dev/null 2>&1
[ "$(cat "/sys/fs/cgroup$cg/memory.high")" = 178257920 ] && ok "set-property --runtime moves a running session's cap (what the tick does)" ||
  bad "memory.high is $(cat "/sys/fs/cgroup$cg/memory.high") after set-property"

echo "── #73: the CPU weight and quota by priority"
if [ "$cpu" = 1 ]; then
  w=$(cat "/sys/fs/cgroup$cg/cpu.weight" 2>/dev/null); m=$(cat "/sys/fs/cgroup$cg/cpu.max" 2>/dev/null)
  [ "$w" = 400 ] && ok "the scope's cpu.weight is 400 (what a P0 session gets)" || bad "cpu.weight is '${w:-none}'"
  [ "$m" = "50000 100000" ] && ok "its cpu.max is half a core (CPUQuota=50%)" || bad "cpu.max is '${m:-none}'"
  read -r rw rq < <(python3 - "$ROOT/skills/godfather/scripts" "$cg" <<'EOF'
import sys
sys.path.insert(0, sys.argv[1])
import opq
c = opq.cgroup_cap(sys.argv[2]) or {}
print(c.get("cpu_weight"), c.get("cpu_quota"))
EOF
)
  [ "$rw" = 400 ] && [ "$rq" = 50.0 ] && ok "opq reads them back (weight 400, quota 50%)" || bad "opq read weight '$rw', quota '$rq'"
  systemctl --user set-property --runtime "$UNIT" CPUWeight=25 CPUQuota= >/dev/null 2>&1
  w=$(cat "/sys/fs/cgroup$cg/cpu.weight" 2>/dev/null); m=$(cat "/sys/fs/cgroup$cg/cpu.max" 2>/dev/null)
  [ "$w" = 25 ] && [ "${m%% *}" = max ] && ok "set-property --runtime moves the weight (P0 → P4: 25) and takes the quota off" ||
    bad "after set-property: cpu.weight '$w', cpu.max '$m'"
  cpuflag=$(python3 -c 'import sys; sys.path.insert(0, sys.argv[1]); import opq; print(opq.plat.cgroup_caps().get("cpu"))' "$ROOT/skills/godfather/scripts")
  [ "$cpuflag" = True ] && ok "opq sees the cpu controller delegated here" || bad "opq's cpu flag is '$cpuflag'"
else
  echo "  skip the cpu controller isn't delegated to the user manager here: CPU weights are skipped (q health says so)"
fi

echo "real caps: $pass ok, $fail failed (then removed: the tmux server, the vyq-* scopes, $SLICE)"
[ "$fail" = 0 ]
