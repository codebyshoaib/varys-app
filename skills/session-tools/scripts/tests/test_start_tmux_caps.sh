#!/usr/bin/env bash
# #430 home guard: tests write fake logins under HOME, so never a real one: refuse unless HOME is inside $SANDBOX (tests/sandbox.sh)
_h=$(cd "$HOME" 2>/dev/null && pwd -P) || _h=/nonexistent; _sb=$(cd "${SANDBOX:-/nonexistent}" 2>/dev/null && pwd -P) || _sb=/nonexistent
if [ -z "${SANDBOX:-}" ] || [ "${_h#"$_sb"/}" = "$_h" ] || [ "$_h" = "$(cd "$(eval echo "~$(id -un)")" && pwd -P)" ]; then
  echo "REFUSING to run $0: it writes fake logins under HOME ($_h). Run it in a sandbox: tests/sandbox.sh bash $0 (or tests/run-unit.sh <name>)" >&2; exit 2
fi; unset _h _sb
# #57: rc-new --slice/--mem-high/--mem-max/--swap-max (opt-in; the queue passes them for its planners and workers only)
# run the session's command through `systemd-run --user --scope` in that slice with the three caps and OOMPolicy=continue,
# under a unit named vyq-<name> (vyq-<name>-<n> while an old one with that name is still up). Without the flags, or
# where systemd-run can't make a scope (macOS, no user manager), the session starts as before. A private tmux server and
# a stand-in systemd-run that logs its arguments and runs what a scope wraps; nothing reaches the real systemd.
#   bash skills/session-tools/scripts/tests/test_start_tmux_caps.sh
set -euo pipefail
S="$(cd "$(dirname "$0")/.." && pwd)"
T=$(mktemp -d)
export TMUX_TMPDIR="$T/tmux" RS_CONFIG="$T/none" LOGIN_SHELL=/bin/sh CALLS="$T/calls.log"
mkdir -p "$TMUX_TMPDIR" "$T/bin"
trap 'tmux kill-server 2>/dev/null || true; rm -rf "$T"' EXIT
cat > "$T/bin/systemd-run" <<'EOF'
#!/bin/sh
echo "systemd-run $*" >> "$(dirname "$0")/../calls.log"   # a fixed place: env -i clears a session's variables
[ "$1" = --version ] && { cat "$(dirname "$0")/../sdversion" 2>/dev/null || echo "systemd 259 (259.7)"; exit 0; }
scope=0
while [ $# -gt 0 ]; do
  case "$1" in
    --scope) scope=1 ;;
    --unit|--description|-p|--property|--slice) shift ;;
    -*) ;;
    *) break ;;
  esac
  shift
done
[ "$scope" = 1 ] && [ $# -gt 0 ] && exec "$@"
exit 0
EOF
cat > "$T/bin/systemctl" <<'EOF'
#!/bin/sh
echo "systemctl $*" >> "$(dirname "$0")/../calls.log"
case "$*" in *"is-active --quiet vyq-busy.scope"*) exit 0 ;; *is-active*) exit 3 ;; esac
exit 0
EOF
chmod +x "$T/bin/systemd-run" "$T/bin/systemctl"
export PATH="$T/bin:$PATH"
unset TMUX
fail() { echo "FAIL: $*"; cat "$CALLS" 2>/dev/null | sed 's/^/  calls: /'; exit 1; }
# shellcheck source=../common.sh
. "$S/common.sh"
OS=Linux

ran() { for _ in $(seq 1 50); do [ -s "$1" ] && return 0; sleep 0.1; done; return 1; }

# 1. no flags: the pane's command isn't wrapped (only the tmux client gets rc-new's usual scope)
start_tmux plain-test "$T" "echo ran > $T/plain.txt; sleep 30"
ran "$T/plain.txt" || fail "a plain session never ran"
grep -q -- '--slice=' "$CALLS" && fail "a session without --slice got one"

# 2. with the caps: the session's command runs in a scope of its own in the slice, with the three caps
: > "$CALLS"
CAP_SLICE=varys-queue.slice CAP_HIGH=3276M CAP_MAX=5242M CAP_SWAP=1638M start_tmux q7-capped "$T" "echo \$\$ > $T/capped.txt; sleep 30"
ran "$T/capped.txt" || fail "the capped session never ran"
line=$(grep -- '--slice=varys-queue.slice' "$CALLS" | head -1 || true)
[ -n "$line" ] || fail "no systemd-run --slice=varys-queue.slice"
for want in "--user" "--scope" "--unit=vyq-q7-capped" "-p MemoryHigh=3276M" "-p MemoryMax=5242M" "-p MemorySwapMax=1638M" "-p OOMPolicy=continue"; do
  case "$line" in *" $want"*) ;; *) fail "missing $want in: $line" ;; esac
done
grep -q 'systemctl --user reset-failed vyq-q7-capped.scope' "$CALLS" || fail "a failed scope of the same name isn't cleared first"
# the pane runs the scope's command: the shell it started is the pane's process (Watch its chat, rc-close, the roster
# read the pane's process tree, so they see the session as before)
pane_pid=$(tmux display-message -p -t "=q7-capped:" '#{pane_pid}')
[ -n "$pane_pid" ] || fail "no pane"

# systemd 254+ would expand ${VAR} / $$ in the session's command, which the cap wrapper hands it unescaped: turned off
case "$line" in *" --expand-environment=no "*) ;; *) fail "the cap wrapper should pass --expand-environment=no: $line" ;; esac

# an older systemd: no OOMPolicy= on a scope (252) and no --expand-environment (253); passing them would stop the session
for v in 252 253; do
  : > "$CALLS"; echo "systemd $v (old)" > "$T/sdversion"
  CAP_SLICE=varys-queue.slice CAP_HIGH=1G CAP_MAX=2G CAP_SWAP=0 start_tmux "q$v-old" "$T" "echo ran > $T/old$v.txt; sleep 30"
  ran "$T/old$v.txt" || fail "on systemd $v the capped session never ran"
  old=$(grep -- '--slice=' "$CALLS" | head -1 || true)
  case "$old" in *expand-environment*) fail "systemd $v has no --expand-environment: $old" ;; esac
  case "$v:$old" in 252:*OOMPolicy*) fail "systemd 252 takes no OOMPolicy on a scope: $old" ;; 253:*"OOMPolicy=continue"*) ;; 253:*) fail "systemd 253 should get OOMPolicy: $old" ;; esac
done
rm -f "$T/sdversion"

# 3. an old scope with the same name still up (a leftover process of an earlier run): a unit name of its own
: > "$CALLS"
CAP_SLICE=varys-queue.slice CAP_HIGH=1G CAP_MAX=2G CAP_SWAP=0 start_tmux busy "$T" "echo ran > $T/busy.txt; sleep 30"
ran "$T/busy.txt" || fail "the second session never ran"
grep -q -- "--unit=vyq-busy-" "$CALLS" || fail "a leftover vyq-busy.scope should give a new unit name: $(cat "$CALLS")"

# 4. no systemd scopes here (macOS, no user manager): the caps are dropped and the session starts anyway
: > "$CALLS"
printf '#!/bin/sh\necho "systemd-run $*" >> "$(dirname "$0")/../calls.log"\nexit 1\n' > "$T/bin/systemd-run"
CAP_SLICE=varys-queue.slice CAP_HIGH=1G CAP_MAX=2G CAP_SWAP=0 start_tmux q8-nocg "$T" "echo ran > $T/nocg.txt; sleep 30" 2> "$T/nocg.err"
ran "$T/nocg.txt" || fail "without systemd the session didn't start"
grep -q -- '--slice=' "$CALLS" && fail "it tried a slice without systemd"
grep -q 'memory caps skipped' "$T/nocg.err" || fail "it should say the caps were skipped: $(cat "$T/nocg.err")"

# 4b. #73: a CPU weight and an optional quota for the same scope (the queue gives P0 work the CPU first)
printf '#!/bin/sh\necho "systemd-run $*" >> "$(dirname "$0")/../calls.log"\n[ "$1" = --version ] && { echo "systemd 259 (259.7)"; exit 0; }\nscope=0\nwhile [ $# -gt 0 ]; do case "$1" in --scope) scope=1 ;; --unit|--description|-p|--property|--slice) shift ;; -*) ;; *) break ;; esac; shift; done\n[ "$scope" = 1 ] && [ $# -gt 0 ] && exec "$@"\nexit 0\n' > "$T/bin/systemd-run"
: > "$CALLS"
CAP_SLICE=varys-queue.slice CAP_HIGH=1G CAP_MAX=2G CAP_SWAP=0 CAP_CPU_WEIGHT=400 start_tmux q10-p0 "$T" "echo ran > $T/p0.txt; sleep 30"
ran "$T/p0.txt" || fail "the weighted session never ran"
line=$(grep -- '--slice=varys-queue.slice' "$CALLS" | head -1 || true)
case "$line" in *" -p CPUWeight=400"*) ;; *) fail "no -p CPUWeight=400 in: $line" ;; esac
case "$line" in *CPUQuota*) fail "a quota nobody asked for: $line" ;; esac
: > "$CALLS"
CAP_SLICE=varys-queue.slice CAP_HIGH=1G CAP_MAX=2G CAP_SWAP=0 CAP_CPU_WEIGHT=25 CAP_CPU_QUOTA=100% start_tmux q11-p4 "$T" "echo ran > $T/p4.txt; sleep 30"
ran "$T/p4.txt" || fail "the P4 session never ran"
line=$(grep -- '--slice=varys-queue.slice' "$CALLS" | head -1 || true)
for want in "-p CPUWeight=25" "-p CPUQuota=100%"; do
  case "$line" in *" $want"*) ;; *) fail "missing $want in: $line" ;; esac
done
: > "$CALLS"
start_tmux q12-plain "$T" "echo ran > $T/p12.txt; sleep 30"
ran "$T/p12.txt" || fail "a plain session never ran"
grep -q CPUWeight "$CALLS" && fail "a session without caps got a CPU weight"

# 5. rc-new takes the four flags (and refuses a half set)
out=$(bash "$S/rc-new" q9-x --slice varys-queue.slice --mem-high 1G 2>&1) && fail "a half set of cap flags was taken"
case "$out" in *"--slice needs --mem-high, --mem-max and --swap-max"*) ;; *) fail "rc-new's refusal: $out" ;; esac
bash "$S/rc-new" --help | grep -q -- '--mem-high' || fail "rc-new's usage doesn't name --mem-high"
# #73: --cpu-weight / --cpu-quota go with the memory caps' scope, and are checked
out=$(bash "$S/rc-new" q13-x --cpu-weight 400 2>&1) && fail "--cpu-weight without the cap flags was taken"
case "$out" in *"--cpu-weight and --cpu-quota need the memory cap flags"*) ;; *) fail "rc-new's refusal (no slice): $out" ;; esac
out=$(bash "$S/rc-new" q14-x --slice s.slice --mem-high 1G --mem-max 2G --swap-max 0 --cpu-weight lots 2>&1) && fail "a bad weight was taken"
case "$out" in *"--cpu-weight is a whole number from 1 to 10000"*) ;; *) fail "rc-new's refusal (weight): $out" ;; esac
out=$(bash "$S/rc-new" q15-x --slice s.slice --mem-high 1G --mem-max 2G --swap-max 0 --cpu-quota 200 2>&1) && fail "a quota without % was taken"
case "$out" in *"--cpu-quota is a share of one core, such as 200%"*) ;; *) fail "rc-new's refusal (quota): $out" ;; esac
bash "$S/rc-new" --help | grep -q -- '--cpu-weight' || fail "rc-new's usage doesn't name --cpu-weight"
# #263: rc-new is rc.py's now; its cap flags reach the scope through start_session's caps
grep -q '"--cpu-weight": ("c", "cpu_weight")' "$S/rc.py" || fail "rc-new doesn't pass the weight on"
echo "start_tmux caps ok"
