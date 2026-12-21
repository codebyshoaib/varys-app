#!/usr/bin/env bash
# #430 home guard: tests write fake logins under HOME, so never a real one: refuse unless HOME is inside $SANDBOX (tests/sandbox.sh)
_h=$(cd "$HOME" 2>/dev/null && pwd -P) || _h=/nonexistent; _sb=$(cd "${SANDBOX:-/nonexistent}" 2>/dev/null && pwd -P) || _sb=/nonexistent
if [ -z "${SANDBOX:-}" ] || [ "${_h#"$_sb"/}" = "$_h" ] || [ "$_h" = "$(cd "$(eval echo "~$(id -un)")" && pwd -P)" ]; then
  echo "REFUSING to run $0: it writes fake logins under HOME ($_h). Run it in a sandbox: tests/sandbox.sh bash $0 (or tests/run-unit.sh <name>)" >&2; exit 2
fi; unset _h _sb
# The queue's lifecycle against a throwaway database: add → triage → running → need → done (parks)
# → approve (ready to resume, approval recorded) → done; answer; drop; and the gate's approval check.
set -euo pipefail
S="$(cd "$(dirname "$0")/.." && pwd)"
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
export OPQ_DB="$T/q.db" OPQ_STATE="$T/state" OPQ_CONFIG="$T/none" OPQ_NO_KICK=1
q() { python3 "$S/q" "$@"; }
fail() { echo "FAIL: $*"; exit 1; }
field() { python3 -c "import sqlite3,sys; c=sqlite3.connect('$OPQ_DB'); print(c.execute('select $2 from tasks where id=?',($1,)).fetchone()[0])"; }

q add "fix the export button on the admin portal" | grep -q '#1 queued' || fail add
[ "$(field 1 status)" = inbox ] || fail "inbox"
q add "nightly numbers for the north region" --stake promise --hands solo --size S --due 2026-10-29 --ready | grep -q 'approved without a plan' || fail ready-add
q triage 1 --stake build --hands solo --size M --brief "Goal: … Done means: …" | grep -q 'ready' || fail triage
q ls | head -3 | grep -q '#2' || fail "dated promise should outrank build"
sqlset() { python3 -c "import sqlite3; c=sqlite3.connect('$OPQ_DB'); c.execute(\"update tasks set $2 where id=$1\"); c.commit()"; }
sqlset 1 "status='running', session='q1-fix', session_account='second'"
OPQ_TASK=1 q need "Ships the fix to main." --category production --ask "Push the fix to main?" --risk low --touches "the app's users" \
  --yes "the fix ships" --undo "revert the commit" --cmd "git push origin HEAD:main" | grep -q recorded || fail need
OPQ_TASK=1 q done --outcome "Fixed; the push waits on you" --report "fixed, PR #9 open" | grep -q parked || fail "done with an open need should park"
q needs | grep -q 'q approve 1' || fail needs
python3 - <<EOF || fail "gate should not see an approval yet"
import os, sys; sys.path.insert(0, "$S"); os.environ["OPQ_DB"]="$OPQ_DB"
import importlib.util
spec = importlib.util.spec_from_loader("qgate", loader=None)
src = open("$S/q-gate").read(); g = {"__file__": "$S/q-gate", "__name__": "qgate"}
exec(compile(src.replace('if __name__ == "__main__":', 'if False:'), "q-gate", "exec"), g)
assert not g["approved"]("1", "production")
EOF
q approve 1 "go ahead" > "$T/approve.out"; grep -q approved "$T/approve.out" || fail approve
grep -q 'waits in Up next' "$T/approve.out" || fail "approving says where it waits (5 Nov: it must not start right away)"
[ "$(field 1 status)" = ready ] || fail "approve → ready"
[ "$(field 1 carry_on)" = None ] || fail "an approval doesn't carry on any time: it waits its turn"
python3 - <<EOF || fail "an approval still holds when the task finally starts (it may wait for off-hours)"
import os, sys; sys.path.insert(0, "$S"); os.environ["OPQ_DB"]="$OPQ_DB"
import opq
con = opq.db(); con.execute("UPDATE approvals SET expires_at=? WHERE task_id=1", (opq.now() - 60,)); con.commit()
opq.refresh_approvals(con, opq.get_task(con, 1)); con.commit()
assert con.execute("SELECT MIN(expires_at) FROM approvals WHERE task_id=1").fetchone()[0] > opq.now() + 2.9 * 3600
EOF
field 1 resume_prompt | grep -q 'git push origin HEAD:main' || fail "resume prompt names the step"
python3 - <<EOF || fail "gate should see the approval"
import os, sys; sys.path.insert(0, "$S"); os.environ["OPQ_DB"]="$OPQ_DB"
src = open("$S/q-gate").read(); g = {"__file__": "$S/q-gate", "__name__": "qgate"}
exec(compile(src.replace('if __name__ == "__main__":', 'if False:'), "q-gate", "exec"), g)
assert g["approved"]("1", "production") and not g["approved"]("2", "production")
EOF
sqlset 2 "status='running'"
OPQ_TASK=2 q park "The report needs a week; both are in use." --ask "Which week counts as 'last week'?" --option "Mon–Sun" --option "Sun–Sat" | grep -q parked || fail park
q answer 2 "Mon–Sun, local time" | grep -q 'answered; it waits in Up next' || fail answer
field 2 resume_prompt | grep -q 'Mon–Sun' || fail "answer in resume prompt"
q drop 2 "not needed" | grep -q dropped || fail drop
q show 1 | grep -q 'approved' || fail show

# ── the plan gate ──
q add "move the weekly report send to Friday" --stake promise | grep -q 'planner writes its plan' || fail "add → plan first"
[ "$(field 3 status)" = inbox ] || fail "new task waits for a planner"
sqlset 3 "status='planning', session='p3-move', session_account='main'"
{ OPQ_TASK=3 q done --report x 2>&1 || true; } | grep -q 'you.re the planner' || fail "a planner can't q done"
echo "# Plan: move the send" > "$T/plan.md"
OPQ_TASK=3 q progress "read the scheduler; next the plan" | grep -q noted || fail progress
field 3 progress | grep -q 'read the scheduler' || fail "progress stored"
OPQ_TASK=3 q plan --file "$T/plan.md" --summary "Move the cron from Thu to Fri. Size S." --size S | grep -q 'waits for the operator' || fail plan
[ "$(field 3 status)" = plan_ready ] || fail "plan → plan_ready"
[ "$(field 3 size)" = S ] || fail "planner sets size"
q needs | grep -q '#3 PLAN' || fail "needs lists the plan"
q snapshot | grep -q '#3 P[0-4] plan ready' || fail "snapshot lists the plan, with its priority"
q revise 3 "also keep Thursday for the report" | grep -q 'back to a planner' || fail revise
[ "$(field 3 status)" = inbox ] && field 3 body | grep -q 'keep Thursday' || fail "revise → inbox with the changes"
sqlset 3 "status='plan_ready', plan_summary='v2'"
q approve 3 "fine" | grep -q 'plan approved' || fail "approve a plan"
[ "$(field 3 status)" = ready ] && field 3 brief | grep -q '# Plan: move the send' || fail "approved plan becomes the brief"
q add "rename the old dashboard tab" | grep -q '#4 queued' || fail add4
q go 4 | grep -q 'without a plan' || fail "just do it on an inbox task"
[ "$(field 4 status)" = ready ] || fail "go → ready"
q add "a quick check" --go --now | grep -q 'starts now' || fail "add --go --now"
[ "$(field 5 now_flag)" = 1 ] || fail "now flag"
q ls | sed -n 2p | grep -q '#5' || fail "now goes first"
q add "a doubtful idea" >/dev/null; sqlset 6 "status='plan_ready'"
q decline 6 | grep -q 'plan declined' || fail "decline a plan"
[ "$(field 6 status)" = dropped ] || fail "declined plan → dropped"
q say "from slack: what's running?" --source slack | grep -q 'passed to Varys' || fail say
q snapshot | grep -q 'what.s running' || fail "snapshot shows undelivered messages"
q snapshot --hook SessionStart | python3 -c "import json,sys; d=json.load(sys.stdin); assert 'additionalContext' in d['hookSpecificOutput']" || fail "hook json"

# ── scheduling ──
[ "$(field 4 sched_order)" = None ] || fail "every task starts out of your order"
[ "$(field 4 prio)" = 2 ] || fail "a task with no stake or priority is P2"
q priority 4 P1 | grep -q 'P1 high' || fail "priority set"
[ "$(field 4 prio)" = 1 ] || fail "priority stored"
q priority 4 low | grep -q 'P3 low' || fail "priority from a word"
q ls | grep '#4' | grep -q 'P3' || fail "ls shows the priority"
{ q priority 4 auto 2>&1 || true; } | grep -q "q line" || fail "the old 'auto' points to q line"
{ q priority 4 7 2>&1 || true; } | grep -q "P0" || fail "bad priority refused"
q add "a fire" --stake fire >/dev/null; [ "$(field 7 prio)" = 0 ] || fail "a fire starts at P0"
q add "a chore" --stake tend --priority P1 >/dev/null; [ "$(field 8 prio)" = 1 ] || fail "--priority beats the stake"
q line 4 1 | grep -q '1st in line' || fail "line set"
q line 1 1 | grep -q '1st in line' || fail "line insert"
[ "$(field 1 sched_order)" = 1 ] && [ "$(field 4 sched_order)" = 2 ] || fail "inserting shifts the others"
q ls | grep '#4' | grep -q '2nd in line' || fail "ls shows the line"
q line 1 auto | grep -q 'by priority' || fail "out of the line"
[ "$(field 1 sched_order)" = None ] && [ "$(field 4 sched_order)" = 1 ] || fail "auto removes and renumbers"
{ q line 4 0 2>&1 || true; } | grep -q "1 or more" || fail "bad line refused"
{ q schedule 4 at 02:00 2>&1 || true; } | grep -q "invalid choice" || fail "'at a time' is gone"
q order 4 1 | grep -q 'your order' || fail order
[ "$(field 4 sched_order)" = 1 ] && [ "$(field 1 sched_order)" = 2 ] || fail "order numbers"
q order none | grep -q 'cleared' || fail "order cleared"
[ "$(field 4 sched_order)" = None ] || fail "order none clears"
q offhours | grep -q '19:00' || fail "offhours shows the default"
q offhours 20:00-06:00 | grep -q '20:00' || fail "offhours set"
grep -q '^OFF_HOURS=20:00-06:00' "$OPQ_CONFIG" || fail "offhours written to the config"
{ q offhours 7pm-7am 2>&1 || true; } | grep -q 'HH:MM' || fail "bad window refused"
q hold 4 "waiting for Sam" | grep -q 'on hold' || fail hold
[ "$(field 4 held)" = 1 ] || fail "held"
q ls | grep '#4' | grep -q 'on hold' || fail "ls shows the hold"
q snapshot | grep '#4' | grep -q 'on hold' || fail "snapshot shows the hold"
q release 4 | grep -q 'released' || fail release
[ "$(field 4 held)" = 0 ] || fail "released"
{ q release 4 2>&1 || true; } | grep -q "isn't on hold" || fail "release twice"
q hold 4 >/dev/null; q now 4 | grep -q 'jumps the line' || fail "now on a held task"
[ "$(field 4 held)" = 0 ] || fail "now releases the hold"
q add "call the district office" --hands mine | grep -q 'never auto-run' || fail "add one of the operator's own"
M=$(python3 -c "import sqlite3; print(sqlite3.connect('$OPQ_DB').execute('select max(id) from tasks').fetchone()[0])")
q release $M | grep -q 'released' || fail "release one of yours"
[ "$(field $M hands)" = None ] && [ "$(field $M held)" = 0 ] || fail "released into the queue: a planner picks it up"
q snapshot | grep -q 'Off-hours 20:00' || fail "snapshot names the window"
echo "queue lifecycle ok"
