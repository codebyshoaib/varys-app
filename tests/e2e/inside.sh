#!/usr/bin/env bash
# inside.sh — the end-to-end test, run as the throwaway user inside a container (tests/e2e.sh starts it).
# Installs from the repo (/src, read-only) with an answers file, then proves the loop with a stand-in claude:
#   add → plan → approve → worker → park → answer → done → the back office reviews it (#62)
# plus a Slack watch the back office checks out of Varys's chat, the dashboard (/api/state, the app manifest), the desktop app's launcher entry, shut down and `varys open`
# (#51), a re-run, an upgrade to a newer version, and --uninstall.
set -uo pipefail
SRC="${SRC:-/src}"
ANSWERS="${ANSWERS:-tests/e2e/answers.conf}"
BIN="$HOME/.local/share/varys-app/bin"   # what the sessions and services call; ~/.local/bin has only what a person types
export PATH="$BIN:$HOME/.local/bin:$PATH"
pass=0; fail=0
T="$(mktemp -d)"
# a session, whatever keeps it (tmux, or claude --bg with SESSIONS_BACKEND=bg): through the sessions module, never tmux by hand
sess() { python3 "$HOME/.local/share/varys-app/app/current/skills/session-tools/scripts/sessions.py" "$@"; }
not_alive() { ! sess alive "$1" >/dev/null 2>&1; }
ok()   { pass=$((pass + 1)); echo "  ok   $*"; }
bad()  { fail=$((fail + 1)); echo "  FAIL $*"; }
check() { local what="$1"; shift; if "$@" >/dev/null 2>&1; then ok "$what"; else bad "$what"; fi; }
field() { python3 -c "import sqlite3,sys; r=sqlite3.connect('$HOME/.local/share/varys/queue.db').execute('select $2 from tasks where id=?',($1,)).fetchone(); print(r[0] if r else '')"; }
# A tick: through systemd when the timer is really running (as installed), else directly.
tick() {
  if systemctl --user is-active --quiet varys.timer 2>/dev/null; then systemctl --user start varys.service
  else q-dispatch >/dev/null 2>&1; fi
}
# wait_for <id> <status> <seconds>: tick until the task reaches the status
wait_for() {
  local end=$((SECONDS + $3)) s=""
  while [ $SECONDS -lt $end ]; do
    s=$(field "$1" status)
    [ "$s" = "$2" ] && return 0
    tick; sleep 4
  done
  echo "    (#$1 is '$s', not '$2', after $3 s)"; return 1
}

# Never on a real computer: only in a container (or a sandbox that says so), never with an existing queue.
[ -f /run/.containerenv ] || [ -f /.dockerenv ] || [ "${E2E_ALLOW_HERE:-}" = 1 ] ||
  { echo "refusing: inside.sh runs only in a container (tests/e2e.sh) or with E2E_ALLOW_HERE=1 in a sandbox"; exit 1; }
echo "── a throwaway user: $(id -un) on $(. /etc/os-release; echo "$PRETTY_NAME")"
[ "$HOME" != "/root" ] && [ -z "$(ls -A "$HOME/.local/share/varys" 2>/dev/null)" ] ||
  { echo "refusing: this HOME already has a queue"; exit 1; }

# A stand-in claude, a login it can show, and a usage endpoint that says 10% / 20%.
mkdir -p "$HOME/.local/bin" "$HOME/.claude" "$HOME/proj"
cp "$SRC/tests/fakes/claude" "$HOME/.local/bin/claude"; chmod +x "$HOME/.local/bin/claude"
exp=$(( ($(date +%s) + 30 * 86400) * 1000 ))
printf '{"claudeAiOauth": {"accessToken": "fake-token", "refreshToken": "fake", "expiresAt": %s}}\n' "$exp" > "$HOME/.claude/.credentials.json"
printf '{"oauthAccount": {"emailAddress": "tester@example.com"}}\n' > "$HOME/.claude.json"
git -C "$HOME/proj" init -q && git -C "$HOME/proj" -c user.name=t -c user.email=t@example.com commit -q --allow-empty -m init
python3 - <<'EOF' &
import http.server, json
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = json.dumps({"five_hour": {"utilization": 10, "resets_at": None}, "seven_day": {"utilization": 20, "resets_at": None}}).encode()
        self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers(); self.wfile.write(body)
    def log_message(self, *a): pass
http.server.HTTPServer(("127.0.0.1", 28766), H).serve_forever()
EOF
USAGE_PID=$!
export OPQ_USAGE_URL=http://127.0.0.1:28766/api/oauth/usage
systemctl --user set-environment OPQ_USAGE_URL="$OPQ_USAGE_URL" 2>/dev/null || echo "  (no systemd user manager: ticks run directly)"

cp -a "$SRC" "$HOME/godfather" 2>/dev/null; rm -rf "$HOME/godfather/.git"
cd "$HOME/godfather" || exit 1

echo "── setup --plan changes nothing"
./setup.sh --plan --answers "$ANSWERS" > $T/plan.out 2>&1; rc=$?
check "plan exits 0" test $rc = 0
check "plan says it's a plan" grep -q "This was a plan" $T/plan.out
check "…and wrote no settings" test ! -e "$HOME/.config/varys/config"
check "…and linked no commands" test ! -e "$BIN/q" -a ! -e "$HOME/.local/bin/vq"

echo "── setup with an answers file"
./setup.sh --answers "$ANSWERS" > $T/setup.out 2>&1; rc=$?
check "setup exits 0" test $rc = 0
[ $rc = 0 ] || { tail -30 $T/setup.out; echo "stopping: nothing after setup can work"; kill "$USAGE_PID" 2>/dev/null; exit 1; }
for c in q q-dispatch q-gate varys-ui varys rc-new rc-close rc-ensure; do
  check "command $c" test -x "$BIN/$c"
done
# The host's load counts inside a container too: relax the machine guard here (its own unit tests cover it).
printf '\n# e2e: the machine guard off for the test\nLOAD_LAUNCH=1000\nMEM_LAUNCH_GB=0.2\nMEM_CRITICAL_GB=0.05\nPSI_LAUNCH=101\nPSI_CRITICAL=101\nDISK_MIN_GB=0.1\n' >> "$HOME/.config/varys/config"
check "commands point through app/current" sh -c "readlink $BIN/q | grep -q 'varys-app/app/current/'"
check "settings name the account and the project" sh -c "grep -q '^ACCOUNTS=main=~/.claude' $HOME/.config/varys/config && grep -q '^TRUST_DIRS=~/proj' $HOME/.config/varys/config"
check "NOTEBOOK and OPERATOR written" test -s "$HOME/.local/share/varys/godfather/NOTEBOOK.md" -a -s "$HOME/.local/share/varys/godfather/OPERATOR.md"
check "notebook names the operator" grep -q "Tester" "$HOME/.local/share/varys/godfather/NOTEBOOK.md"
check "no template placeholders left" sh -c "! grep -l '@@' $HOME/.local/share/varys/godfather/*.md"
check "the gate hook is in the account" grep -q 'q-gate\\" permission' "$HOME/.claude/settings.json"
check "skills linked for the account" test -L "$HOME/.claude/skills/varys"
if ! grep -q '^SERVICES=off' "$ANSWERS"; then
  check "timer active" systemctl --user is-active varys.timer
  check "dashboard service active" systemctl --user is-active varys-ui.service
fi
if ! systemctl --user is-active --quiet varys-ui.service 2>/dev/null; then
  varys-ui >$T/ui.log 2>&1 &   # SERVICES=off: the test runs the dashboard itself
  UI_PID=$!
fi
for _ in $(seq 1 20); do curl -fs http://127.0.0.1:28765/api/state >/dev/null && break; sleep 1; done
check "dashboard /api/state answers" sh -c "curl -fs http://127.0.0.1:28765/api/state | python3 -c 'import json,sys; d=json.load(sys.stdin); assert \"tasks\" in d'"
check "the app manifest is served" sh -c "curl -fs http://127.0.0.1:28765/manifest.webmanifest | python3 -c 'import json,sys; d=json.load(sys.stdin); assert d[\"display\"] == \"standalone\" and any(i[\"sizes\"] == \"512x512\" for i in d[\"icons\"])'"
check "the service worker is served" sh -c "curl -fs http://127.0.0.1:28765/sw.js | grep -q fetch"
check "the page and its script are served" sh -c "curl -fs 'http://127.0.0.1:28765/?open=1' | grep -q '<title>Varys' && curl -fs http://127.0.0.1:28765/v/app.js | grep -q docket"
check "an old address (/text) leads to the page" sh -c "curl -fsL http://127.0.0.1:28765/text | grep -q '<title>Varys'"
check "Varys started in the background" sess alive varys
check "q status works" q status
check "the launcher entry (APP_ICON=on)" sh -c "grep -q 'varys open' $HOME/.local/share/applications/varys.desktop"
check "…with its icons" test -s "$HOME/.local/share/icons/hicolor/256x256/apps/varys.png"
check "the dashboard's health answers" sh -c "curl -fs http://127.0.0.1:28765/api/health | grep -q '\"ui\": \"up\"'"

echo "── the knowledge base (#69): a page Varys keeps, before the task that names it"
OPQ_ROLE=godfather q kb add project "Demo project" --alias proj --about "The folder ~/proj and what it is" > $T/kb-add.out 2>&1
check "q kb add" grep -q "Demo project" $T/kb-add.out
check "a secret is refused" sh -c '! OPQ_ROLE=godfather q kb note "Demo project" "token xo""xb-123456789012-1234567890123-abcdefghijklmnop" 2>/dev/null'

echo "── the loop: add → plan → approve → worker → park → answer → done"
q add "Demo: report what ~/proj is, in a line" --dir "$HOME/proj" > $T/add.out 2>&1
ID=$(grep -o '#[0-9]*' $T/add.out | head -1 | tr -d '#')
check "q add gives a task id ($ID)" test -n "$ID"
wait_for "$ID" plan_ready 240 && ok "a planner wrote the plan" || bad "a planner wrote the plan"
check "the plan file exists" test -s "$HOME/.local/share/varys/plans/$ID.md"
q approve "$ID" "The operator: 'go ahead with the demo'" > $T/approve.out 2>&1
check "approve accepted" grep -qi "approved\|Up next" $T/approve.out
wait_for "$ID" parked 240 && ok "a worker ran and parked with a question" || bad "a worker ran and parked with a question"
check "the park reason is the worker's question" sh -c "q show $ID | grep -q 'Which word'"
q answer "$ID" "Use the word blue." > $T/answer.out 2>&1
wait_for "$ID" done_check 300 && ok "answered: the worker resumed and finished (waits at Done?)" || bad "answered: the worker resumed and finished (waits at Done?)"
check "the report names the answer" sh -c "q show $ID | grep -q blue"
check "the timeline has the steps" sh -c "curl -fs http://127.0.0.1:28765/api/task/$ID | grep -q 'Picked up the demo'"
check "kb: the planner's brief carried the page (it noted a fact from it)" sh -c "q kb 'Demo project' | grep -q 'saw this page in its brief'"
check "kb: the worker set where it stands" sh -c "q kb 'Demo project' | grep -q 'finished the demo'"
check "kb: the task is linked to the page" sh -c "curl -fs http://127.0.0.1:28765/api/task/$ID | grep -q 'demo-project'"
check "kb: the operator's approval is a decision, in their words" sh -c "q kb decisions | grep -q 'go ahead with the demo'"
check "kb: Varys's snapshot carries KNOWLEDGE" sh -c "q snapshot | grep -q '^KNOWLEDGE'"
check "kb: the People page's lists answer" sh -c "curl -fs http://127.0.0.1:28765/api/kb | python3 -c 'import json,sys; d=json.load(sys.stdin); assert d[\"counts\"][\"project\"] == 1'"
MEM="$HOME/.claude/projects/$(echo "$HOME/.local/share/varys/godfather" | sed 's/[^A-Za-z0-9]/-/g')/memory"
mkdir -p "$MEM"
printf -- '---\nname: demo-owner\ndescription: Who owns the demo\nkb: person\npage: Demo Owner\n---\n\nDemo Owner runs ~/proj; ask before changing it.\n' > "$MEM/demo-owner.md"
SUM=$(sha256sum "$MEM/demo-owner.md")
tick
check "kb: a memory-folder file is in the KB after a tick" sh -c "q kb 'Demo Owner' | grep -q 'ask before changing it'"
check "kb: …and unchanged on disk" sh -c "echo '$SUM' | sha256sum -c --quiet"

echo "── the quiet chat (#62): routine work goes to the back office, never into Varys's chat"
GF_TX="$HOME/.claude/projects/-home-$(id -un)--local-share-varys-godfather"
reviewed=0; for _ in $(seq 1 40); do tick; [ "$(field "$ID" reviewed)" = 1 ] && { reviewed=1; break; }; sleep 4; done
[ "$reviewed" = 1 ] && ok "the back office reviewed the finished task" || bad "the back office reviewed the finished task"
check "…as itself: the review's actor is backoffice" sh -c "q log $ID | grep reviewed | grep -q backoffice"
check "…in its own session, varys-back" sess alive varys-back
q done-approve "$ID" "e2e: the operator's OK" > $T/doneok.out 2>&1   # #374: reviewed work waits at Done? for the operator's OK
check "the operator's OK makes it done" wait_for "$ID" done 30
q add "Wait for Sam's word on the demo" --dir "$HOME/proj" > $T/add2.out 2>&1
W=$(grep -o '#[0-9]*' $T/add2.out | head -1 | tr -d '#')
q hold "$W" "waits for Sam" >/dev/null 2>&1
q wake "$W" --slack-from Sam --about "the demo" > $T/wake.out 2>&1
check "a Slack watch is set on #$W" grep -q "Sam" $T/wake.out
watched() { python3 -c "import json,sqlite3,sys; r=sqlite3.connect('$HOME/.local/share/varys/queue.db').execute('select wake from tasks where id=?',($W,)).fetchone(); w=json.loads(r[0] or '{}'); sys.exit(0 if w.get('checked_at') else 1)"; }
checked=0; for _ in $(seq 1 40); do tick; watched && { checked=1; break; }; sleep 4; done
[ "$checked" = 1 ] && ok "the due watch reached the back office, which checked it" || bad "the due watch reached the back office, which checked it"
tick; sleep 2
check "…Varys's transcript has no line of it" sh -c "! grep -qs 'slack watch' $GF_TX/*.jsonl"
check "…nothing of it was typed into Varys" sh -c "! grep -q \"typed into varys: .*slack watch\" $HOME/.fake-claude/log"
check "…a check that found nothing reaches nobody" sh -c "! q front --list | grep -q 'Sam'"
check "…and the back office's list is clear" sh -c "q office | grep -q 'nothing open'"
office=$(curl -fsS http://127.0.0.1:28765/api/chat 2>&1 | python3 -c 'import json,sys; d=json.load(sys.stdin); print(" ".join(sorted({r["what"] for r in d.get("office", [])})))' 2>&1)
case "$office" in *review*slack-watch*) ok "the dashboard's chat carries the back office's rows" ;;
  *) bad "the dashboard's chat carries the back office's rows (got: $(printf '%s' "$office" | tail -3))" ;; esac
check "OPQ_ROLE=backoffice q approve is refused" sh -c "! OPQ_ROLE=backoffice q approve $W"

echo "── shut down, a tick, then varys open (#51)"
q shutdown > $T/shutdown.out 2>&1
check "q shutdown says so" grep -q "Shut down" $T/shutdown.out
gone=0; for _ in $(seq 1 60); do sess alive varys 2>/dev/null || { gone=1; break; }; sleep 1; done
[ "$gone" = 1 ] && ok "Varys closed" || bad "Varys closed"
if ! grep -q '^SERVICES=off' "$ANSWERS"; then
  check "the timer stopped" sh -c "! systemctl --user is-active --quiet varys.timer"
fi
check "the dashboard stays up" curl -fs http://127.0.0.1:28765/api/health
q-dispatch > $T/sd-tick.out 2>&1
sleep 3
check "a tick while shut down starts nothing" not_alive varys
check "…and says why" grep -q "shut down" $T/sd-tick.out
varys open > $T/open.out 2>&1
check "varys open runs without a desktop" grep -q "no desktop here" $T/open.out
up=0; for _ in $(seq 1 60); do sess alive varys 2>/dev/null && { up=1; break; }; sleep 1; done
[ "$up" = 1 ] && ok "…and starts Varys at once" || { bad "…and starts Varys at once"; cat $T/open.out; }
check "…the shut down is cleared" sh -c "! q status | grep -q 'SHUT DOWN'"
if ! grep -q '^SERVICES=off' "$ANSWERS"; then
  check "…the timer runs again" systemctl --user is-active varys.timer
fi

echo "── a re-run changes nothing it shouldn't"
cp "$HOME/.local/share/varys/godfather/NOTEBOOK.md" $T/nb.before
cp "$HOME/.config/varys/config" $T/config.before
./setup.sh --answers "$ANSWERS" > $T/rerun.out 2>&1; rc=$?
check "re-run exits 0" test $rc = 0
NB="$HOME/.local/share/varys/godfather/NOTEBOOK.md"; CF="$HOME/.config/varys/config"
cmp -s $T/nb.before "$NB" && ok "notebook untouched" || { bad "notebook untouched"; diff $T/nb.before "$NB" | head -20; }
cmp -s $T/config.before "$CF" && ok "settings untouched" || { bad "settings untouched"; diff $T/config.before "$CF" | head -20; }
check "one gate hook, not two" sh -c "test \$(grep -c 'q-gate' $HOME/.claude/settings.json) = 1"

echo "── an upgrade to a newer version"
cp -a "$HOME/godfather" "$HOME/godfather-next"; echo "9.9.9" > "$HOME/godfather-next/VERSION"
(cd "$HOME/godfather-next" && ./setup.sh --answers "$ANSWERS" > $T/upgrade.out 2>&1); rc=$?
check "upgrade exits 0" test $rc = 0
check "current points at 9.9.9" sh -c "test \$(readlink $HOME/.local/share/varys-app/app/current) = 9.9.9"
check "the earlier version is kept for a rollback" sh -c "ls $HOME/.local/share/varys-app/app | grep -qv '9.9.9\|current'"
check "the queue survived (task $ID still done)" test "$(field "$ID" status)" = done
check "the knowledge base survived" sh -c "q kb 'Demo project' | grep -q 'saw this page'"
tick; check "a tick runs from the new version" sh -c "q-dispatch --dry-run >/dev/null"

echo "── uninstall keeps the data"
"$HOME/.local/share/varys-app/app/current/setup.sh" --uninstall > $T/uninstall.out 2>&1; rc=$?
check "uninstall exits 0" test $rc = 0
check "commands gone" test ! -e "$BIN/q" -a ! -e "$HOME/.local/bin/vq"
check "hook gone" sh -c "! grep -q q-gate $HOME/.claude/settings.json"
check "units gone" test ! -e "$HOME/.config/systemd/user/varys.timer"
check "the launcher entry gone" test ! -e "$HOME/.local/share/applications/varys.desktop"
check "its icons gone" test ! -e "$HOME/.local/share/icons/hicolor/256x256/apps/varys.png"
check "app copies gone" test ! -e "$HOME/.local/share/varys-app/app"
check "queue kept" test -s "$HOME/.local/share/varys/queue.db"
check "notebook kept" test -s "$HOME/.local/share/varys/godfather/NOTEBOOK.md"
check "Varys closed" not_alive varys

kill "$USAGE_PID" ${UI_PID:-} 2>/dev/null
echo "── $(. /etc/os-release; echo "$ID"): $pass passed, $fail failed"
[ "$fail" = 0 ]
