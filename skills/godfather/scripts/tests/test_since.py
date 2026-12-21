#!/usr/bin/env python3
"""#196: "since you last wrote".



The queue keeps when the operator last wrote to Varys, from every way in: its chat (desk, phone, dashboard: the
prompt hook), their Slack DM (q say --source slack) and a task's box (q say --task N). The mark is their last message
before the one being answered: a "hi" a minute before "status" is the same return. q status and q snapshot lead with
what happened since the mark (finished, went live, started, needs them, sends made, dropped); the dashboard's state
carries it for one line by the side's buttons; the welcome-back covers the same window.
Against a throwaway queue. Run: tests/sandbox.sh python3 tests/test_since.py"""
import os as _o, pwd as _pw, sys as _s  # #430 home guard: tests write fake logins under HOME, so never a real one
_h, _sb = _o.path.realpath(_o.environ.get("HOME") or "/nonexistent"), _o.path.realpath(_o.environ.get("SANDBOX") or "/nonexistent")
if not _o.environ.get("SANDBOX") or not (_h + "/").startswith(_sb + "/") or _h == _o.path.realpath(_pw.getpwuid(_o.getuid()).pw_dir):
    raise SystemExit("REFUSING to run %s: it writes fake logins under HOME (%s). Run it in a sandbox: tests/sandbox.sh python3 %s (or tests/run-unit.sh <name>)" % (_s.argv[0], _h, _s.argv[0]))
import json
import os
import subprocess
import sys
import tempfile
import time
from importlib.machinery import SourceFileLoader
from pathlib import Path

TMP = tempfile.mkdtemp()
Path(f"{TMP}/main").mkdir()
Path(f"{TMP}/config").write_text(f"ACCOUNTS=main={TMP}/main\nGODFATHER_ACCOUNT=main\nPRESET=engineer\n")
ENV = {**os.environ, "OPQ_DB": f"{TMP}/q.db", "OPQ_STATE": f"{TMP}/state", "OPQ_CONFIG": f"{TMP}/config", "OPQ_DATA": TMP, "OPQ_NO_KICK": "1"}
for k in ("OPQ_TASK", "OPQ_ROLE", "OPQ_SESSION", "OPQ_UNATTENDED", "CLAUDE_CONFIG_DIR"):
    ENV.pop(k, None)
os.environ.update({k: v for k, v in ENV.items() if k.startswith("OPQ_")})
for k in ("OPQ_TASK", "OPQ_ROLE", "OPQ_SESSION", "OPQ_UNATTENDED"):
    os.environ.pop(k, None)
HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
sys.argv = ["q-dispatch"]
import opq  # noqa: E402
import opq_since  # noqa: E402

fails = 0


def check(name, got, want=True):
    global fails
    if got != want:
        fails += 1
        print(f"FAIL {name}: got {got!r}, want {want!r}")


def ok(name, cond, info=""):
    global fails
    if not cond:
        fails += 1
        print(f"FAIL {name}: {str(info)[:600]!r}")


def q(*args, stdin=None, role=None):
    env = {**ENV, **({"OPQ_ROLE": role} if role else {})}
    return subprocess.run([sys.executable, str(HERE / "q"), *args], capture_output=True, text=True, timeout=60, env=env, input=stdin)


def hook(prompt):
    r = q("front", "--hook", stdin=json.dumps({"prompt": prompt, "hook_event_name": "UserPromptSubmit"}))
    out = json.loads(r.stdout) if r.stdout.strip() else {}
    return (out.get("hookSpecificOutput") or {}).get("additionalContext", "")


con = opq.db()
REAL = time.time()
CLOCK = [REAL]
opq.now = lambda: CLOCK[0]
opq.last_prompt_at = lambda: 0.0


def at(ts):
    CLOCK[0] = ts


def marks():
    return [(round(t), v) for t, v in opq_since.writes(con)]


# ── 1. the mark is recorded from every way in ─────────────────────────────────────────────────────────────────────
check("a fresh queue: no mark", opq_since.mark(con), None)
hook("what's going on?")
w = opq_since.writes(con)
ok("their chat message (desk, phone or dashboard: the hook) is recorded, as chat", len(w) == 1 and w[0][1] == "chat"
   and abs(w[0][0] - time.time()) < 30, w)
hook("[queue] for you: something")  # the queue's own line typed in: not the operator
hook("/compact")                    # a command: not a message
check("the queue's own lines and slash commands are not the operator writing", len(opq_since.writes(con)), 1)
r = q("say", "--source", "slack", "status please")
w = opq_since.writes(con)
ok("their Slack DM (q say --source slack) is recorded, as slack", r.returncode == 0 and len(w) == 2 and w[-1][1] == "slack", (r.stderr, w))
q("add", "a task for the box")
tid = con.execute("SELECT max(id) FROM tasks").fetchone()[0]
r = q("say", "--task", str(tid), "how is this going?")
w = opq_since.writes(con)
ok("a task's box on the dashboard (q say --task N, by the operator) is recorded, as that task", r.returncode == 0 and w[-1][1] == f"task #{tid}", (r.stderr, w))
r = q("say", "--task", str(tid), "the worker's own note", role="worker")
check("… but not a session's own q say", len(opq_since.writes(con)), 3)
q("say", "--source", "backoffice", "a line from the back office", role="backoffice")
check("… nor another source's q say", len(opq_since.writes(con)), 3)

# a queue from before #196: the hook's last stamp is the one earlier message on record
con.execute("DELETE FROM kv WHERE k='operator_writes'")
opq.kv_set(con, "front_last_prompt", REAL - 3 * 3600)
at(REAL)
opq_since.wrote(con, "chat")
check("an older queue: the hook's last stamp seeds the list", marks(), [(round(REAL - 3 * 3600), "chat"), (round(REAL), "chat")])

# ── 2. which message is "the last one" ────────────────────────────────────────────────────────────────────────────
con.execute("DELETE FROM kv WHERE k IN ('operator_writes','front_last_prompt')")
T0 = REAL - 3 * 3600
opq_since.wrote(con, "chat", at=T0)
at(T0 + 3 * 3600)
check("3 h later, asked on its own (no fresh message): since that message", opq_since.mark(con), {"at": T0, "via": "chat"})
opq_since.wrote(con, "chat", at=T0 + 3 * 3600)          # "status", 3 h later
at(T0 + 3 * 3600 + 20)
check("their 'status' 3 h later: since the message before it, not since the status itself", (opq_since.mark(con) or {}).get("at"), T0)
opq_since.wrote(con, "slack", at=T0 + 3 * 3600 + 90)     # "hi" then "status": one return
at(T0 + 3 * 3600 + 100)
check("'hi' and then 'status' a minute apart are one return: still since 3 h ago", (opq_since.mark(con) or {}).get("at"), T0)
opq_since.wrote(con, "chat", at=T0 + 3 * 3600 + 15 * 60)  # a real gap: 13 min later they ask again
at(T0 + 3 * 3600 + 15 * 60 + 10)
check("a new message after a real gap: since their previous one", (opq_since.mark(con) or {}).get("at"), T0 + 3 * 3600 + 90)
check("… and it says how it came", (opq_since.mark(con) or {}).get("via"), "slack")
con.execute("DELETE FROM kv WHERE k='operator_writes'")
opq_since.wrote(con, "chat", at=REAL - 30)
at(REAL)
check("one message, the one being answered: nothing earlier on record", opq_since.mark(con), None)
con.execute("DELETE FROM kv WHERE k='operator_writes'")
for i in range(60):
    opq_since.wrote(con, "chat", at=REAL - 100000 + i * 1000)
check("only the last 40 are kept", len(opq_since.writes(con)), 40)

# ── 3. what happened since the mark ───────────────────────────────────────────────────────────────────────────────
con.execute("DELETE FROM kv WHERE k='operator_writes'")
con.execute("DELETE FROM tasks")
con.execute("DELETE FROM transitions")
MARK = REAL - 3 * 3600


def task(i, title, **kw):
    cols = {**dict(id=i, title=title, status="inbox", stake="build", hands="solo", size="S", created_at=MARK - 7200,
                   updated_at=MARK - 7200, reviewed=1, poked_at=MARK - 7200), **kw}
    con.execute(f"INSERT INTO tasks({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", tuple(cols.values()))


def move(i, when, **fields):
    at(when)
    opq.update(con, i, **fields)


# before the mark: #1 finished, #2 parked (still waits), #3 running (still runs)
task(1, "Old finished work")
move(1, MARK - 3600, status="done", finished_at=MARK - 3600, report="Done long ago.")
task(2, "Old question")
move(2, MARK - 1800, status="parked", park_reason="Which one?", ask="Which one?")
task(3, "Long runner")
move(3, MARK - 1200, status="running", started_at=MARK - 1200)
opq_since.wrote(con, "chat", at=MARK)
# after it
task(4, "Ship the export")
move(4, MARK + 600, status="running", started_at=MARK + 600)
move(4, MARK + 3600, status="done", finished_at=MARK + 3600, report="Export shipped.",
     card=json.dumps({"report": {"outcome": "Export live for everyone", "where": ["production"]}}))
task(5, "Fix the login timeout")
move(5, MARK + 900, status="running", started_at=MARK + 900)
move(5, MARK + 2400, status="done", finished_at=MARK + 2400, report="Fixed; tests added. Details: branch x",
     card=json.dumps({"report": {"outcome": "Login timeout fixed, on a branch", "where": ["sandbox"], "stages": ["sandbox", "staging", "production"]}}))
task(6, "Build the importer")
move(6, MARK + 1200, status="running", started_at=MARK + 1200)
task(7, "Pick the format")
move(7, MARK + 300, status="running", started_at=MARK + 300)
move(7, MARK + 1500, status="parked", park_reason="CSV or XLSX?", ask="CSV or XLSX for the export?")
task(8, "Tidy the settings page")
move(8, MARK + 1800, status="plan_ready", plan_summary="three sections")
task(9, "Post the summary")
move(9, MARK + 2000, status="parked", park_reason="Waiting on the operator to approve")
con.execute("INSERT INTO needs(task_id, session, category, action, status, created_at, ask, kind) VALUES (9,'q9-x','send','slack post',"
            "'open',?, 'Post the summary in the team channel', 'send')", (MARK + 2000,))
task(10, "Old idea")
move(10, MARK + 2500, status="dropped")
move(3, MARK + 2600, status="parked", park_reason="out of memory, paused")  # #3 parked in the window
move(3, MARK + 2700, status="running")                                        # … and resumed: started again
task(11, "Email the partner")
move(11, MARK + 200, status="running", started_at=MARK + 200)
# the gate: steps the operator approved that ran (sends, production), one before the mark
Path(f"{TMP}/state").mkdir(exist_ok=True)
gate = [
    {"at": MARK - 600, "task": "11", "session": "q11-x", "decision": "allow", "category": "send", "reason": "approved by the operator: a message", "what": "early"},
    {"at": MARK + 1000, "task": "11", "session": "q11-x", "decision": "allow", "category": "send", "reason": "approved by the operator: a message", "what": "slack send"},
    {"at": MARK + 1100, "task": "11", "session": "q11-x", "decision": "allow", "category": "send", "reason": "approved by the operator: a message", "what": "slack send 2"},
    {"at": MARK + 1200, "task": "6", "session": "q6-x", "decision": "allow", "category": "production", "reason": "approved by the operator: a push", "what": "git push"},
    {"at": MARK + 1300, "task": "6", "session": "q6-x", "decision": "deny", "category": "production", "reason": "not approved", "what": "git push"},
    {"at": MARK + 1400, "task": "6", "session": "q6-x", "decision": "allow", "category": "", "what": "ls"},
]
with open(f"{TMP}/state/gate.jsonl", "w") as f:
    f.write("not json\n")
    for g in gate:
        f.write(json.dumps(g) + "\n")
con.execute("INSERT INTO needs(task_id, session, category, action, status, created_at, decided_at, ask, kind, card) VALUES "
            "(11,'q11-x','send','slack send','approved',?,?,'Email the partner the dates','send',?)",
            (MARK + 100, MARK + 150, json.dumps({"to": "the partner"})))
at(REAL)

v = opq_since.view(con)
ids = lambda k: [x["id"] for x in v[k]]  # noqa: E731
check("the window starts at the mark", v["since"], MARK)
check("finished: #4 and #5, not #1 (before the mark)", ids("finished"), [5, 4])
check("went live: #4 (production on its card), #6 (an approved production step ran), not #5 (a branch)", sorted(ids("live")), [4, 6])
check("started: #6, #11 (still running) and #3 (resumed); not #4, #5 (they finished)", sorted(ids("started")), [3, 6, 11])
check("… #3 is said as resumed", next((x["resumed"] for x in v["started"] if x["id"] == 3), None), True)
check("needs them: #7 (question), #8 (plan), #9 (a step to approve), not #2 (from before)", ids("needs"), [7, 8, 9])
check("… with what each needs", [x["what"] for x in v["needs"]], ["question", "plan", "1 step to approve"])
check("… and #2 counted as waiting from before", v["older_waits"], 1)
check("sends made: #11, twice (the one before the mark not counted)", [(x["id"], x["n"]) for x in v["sends"]], [(11, 2)])
check("… with the approved step's own words", v["sends"][0]["what"] if v["sends"] else None, "Email the partner the dates")
check("dropped: #10", ids("dropped"), [10])
check("the finished and dropped ones it covers, for a welcome-back's seen", sorted(v["seen_ids"]), [4, 5, 10])

with open(f"{TMP}/state/gate.jsonl", "a") as f:  # the gate writes on: the next look reads only what was added
    f.write(json.dumps({"at": MARK + 1150, "task": "11", "decision": "allow", "category": "send", "reason": "approved by the operator: a message"}) + "\n")
    f.write('{"at": ' + str(MARK + 1160) + ', "task": "11", "decision": "allow", "category": "send", "reason": "approved')  # half written
check("a step added to the gate's log since: counted; a line still being written: not yet",
      [(x["id"], x["n"]) for x in opq_since.view(con)["sends"]], [(11, 3)])
with open(f"{TMP}/state/gate.jsonl", "a") as f:
    f.write(' by the operator: a message"}\n')
check("… once it is whole, it is", [(x["id"], x["n"]) for x in opq_since.view(con)["sends"]], [(11, 4)])
lines = opq_since.lines(con, v)
txt = "\n".join(lines)
hh = time.strftime("%H:%M", time.localtime(MARK))
ok("the heading: since you last wrote (HH:MM, 3h ago)", lines[0].startswith(f"since you last wrote ({hh}, 3h ago"), lines[0])
ok("… finished, with outcomes", "#4 Ship the export" in txt and "Export live for everyone" in txt and "#5 Fix the login timeout" in txt, txt)
ok("… went live, with the production step", "went live" in txt and "#6" in txt and "production step" in txt, txt)
ok("… started, needs you, sends, dropped", all(w in txt for w in ("started", "needs you", "sends", "dropped", "#3", "resumed",
                                                                    "CSV or XLSX", "1 waiting from before")), txt)
ok("… no command text from the gate's log", "slack send 2" not in txt and "git push" not in txt, txt)

empty = opq_since.lines(con, opq_since.view(con, {"at": REAL - 60, "via": "chat"}))
ok("nothing since: one line that says so", len(empty) == 1 and "nothing" in empty[0], empty)

b = opq_since.brief(con)
check("the dashboard's brief: the mark and the counts", (b["at"], b["counts"]),
      (MARK, {"finished": 2, "live": 2, "started": 3, "needs": 3, "sends": 4, "dropped": 1, "lists": 0}))  # the 2, and 2 added since; #276: no list changes

# ── 4. q status and q snapshot lead with it ───────────────────────────────────────────────────────────────────────
r = q("status")
first = r.stdout.splitlines()[0] if r.stdout else ""
ok("q status: the first line is since you last wrote", r.returncode == 0 and first.startswith(f"since you last wrote ({hh}"), (r.stderr, r.stdout[:400]))
r = q("snapshot")
sl = r.stdout.splitlines()
ok("q snapshot: the section right after the header line", r.returncode == 0 and len(sl) > 2 and sl[1] == ""
   and sl[2].startswith("SINCE THE OPERATOR LAST WROTE") and hh in sl[2], (r.stderr, sl[:4]))
con.execute("DELETE FROM kv WHERE k='operator_writes'")
r = q("status")
ok("no message on record: it says so, first", r.stdout.startswith("since you last wrote: no message from the operator on record yet"), r.stdout[:200])
opq_since.wrote(con, "chat", at=MARK)

# ── 5. the dashboard's state carries it ───────────────────────────────────────────────────────────────────────────
r = subprocess.run([sys.executable, str(HERE / "godfather-ui"), "--state"], capture_output=True, text=True, timeout=120, env=ENV)
try:
    st = json.loads(r.stdout)
except ValueError:
    st = {}
ok("godfather-ui --state: since {at, via, counts}", (st.get("since") or {}).get("at") == MARK
   and (st.get("since") or {}).get("counts", {}).get("finished") == 2, (r.stderr[-400:], st.get("since")))

# ── 6. the welcome-back covers the same window ────────────────────────────────────────────────────────────────────
qd = SourceFileLoader("qdispatch", str(HERE / "q-dispatch")).load_module()
qd.log = lambda m: None
con.execute("UPDATE tasks SET seen_at=NULL")
opq.kv_set(con, "presence", "away")
opq.kv_set(con, "back_digest_at", 0)
qd.route(con, "present")
wl = [m for m in opq.front_pending(con) if m["kind"] == "welcome"]
text = wl[0]["text"] if wl else ""
ok("a welcome on the list, since they last wrote", len(wl) == 1 and f"since they last wrote ({hh}" in text, text)
ok("… names what finished and needs them in the window, not #1 from before", "#4" in text and "#5" in text and "#7" in text and "#1 " not in text, text)
check("… and covers the window's finished and dropped work for seen",
      sorted(int(x) for x in (wl[0]["ref"] or "").removeprefix("seen:").split()) if wl else None, [4, 5, 10])
ok("… the numbers first, so a cut line keeps them", f"3h ago): 2 finished, 2 went live, 3 started, 3 need them, 4 sent, 1 dropped (q status has it all). finished: #5" in text, text)
ctx = hook("morning")
ok("their next message carries it, past the 300 characters other items get", "the operator is back" in ctx and "went live: #6" in ctx, ctx)
opq.kv_set(con, "presence", "present")
con.execute("DELETE FROM kv WHERE k='operator_writes'")
con.execute("UPDATE messages SET delivered_at=1 WHERE kind='welcome'")
opq.kv_set(con, "presence", "away")
opq.kv_set(con, "back_digest_at", 0)
qd.route(con, "present")
wl = [m for m in opq.front_pending(con) if m["kind"] == "welcome"]
ok("no message on record: the welcome is the Finished list's, as before", wl and "finished while they were away" in wl[0]["text"]
   and "#1 " in wl[0]["text"], wl[0]["text"] if wl else None)

print("since ok" if not fails else f"{fails} failure(s)")
sys.exit(1 if fails else 0)
