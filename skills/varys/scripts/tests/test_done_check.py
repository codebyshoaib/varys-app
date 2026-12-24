#!/usr/bin/env python3
"""#374: done needs the operator's OK. Against a throwaway queue:

  - a worker's `q done`, `q decline` (the task's steps), and Varys's `q done` all stop at done_check ("Done?");
    with DONE_APPROVAL=off each goes to done as before
  - `q set status=done` is refused to every session the queue starts (Varys included); the operator may
  - `q done-approve N…` (several ids for a release train) and `q send-back N "words"` are the operator's alone:
    refused to worker, planner, backoffice, publisher, schedule and godfather, with OPQ_ROLE set or not at all
  - the Done? card (opq.done_check_card): outcome, where against the stages (prod_missing), what is left
    (follow-ups, open and declined steps with who declined: the #318 shape), the back office's check
  - `q ok` is "checked": the task stays at Done?; `q send-back` resumes the worker; send-back/done-approve only
    from done_check

Run: tests/sandbox.sh python3 tests/test_done_check.py"""
import os as _o, pwd as _pw, sys as _s  # #430 home guard: tests write fake logins under HOME, so never a real one
_h, _sb = _o.path.realpath(_o.environ.get("HOME") or "/nonexistent"), _o.path.realpath(_o.environ.get("SANDBOX") or "/nonexistent")
if not _o.environ.get("SANDBOX") or not (_h + "/").startswith(_sb + "/") or _h == _o.path.realpath(_pw.getpwuid(_o.getuid()).pw_dir):
    raise SystemExit("REFUSING to run %s: it writes fake logins under HOME (%s). Run it in a sandbox: tests/sandbox.sh python3 %s (or tests/run-unit.sh <name>)" % (_s.argv[0], _h, _s.argv[0]))
import os
import subprocess
import sys
import tempfile
from pathlib import Path

T = tempfile.mkdtemp(prefix="dcheck-")
HERE = Path(__file__).resolve().parent.parent
os.environ.update(OPQ_DB=f"{T}/q.db", OPQ_STATE=f"{T}/state", OPQ_CONFIG=f"{T}/config", OPQ_DATA=T, OPQ_NO_KICK="1")
for k in ("OPQ_ROLE", "OPQ_TASK", "OPQ_SESSION", "OPQ_UNATTENDED"):
    os.environ.pop(k, None)
Path(T, "config").write_text("")
sys.path.insert(0, str(HERE))
import opq  # noqa: E402

fails = 0


def check(name, got, want=True):
    global fails
    if got != want:
        fails += 1
        print(f"FAIL {name}: got {got!r}, want {want!r}")


def q(*args, role=None, task=None, config=None):
    env = {k: v for k, v in os.environ.items() if k not in ("OPQ_ROLE", "OPQ_TASK")}
    if role:
        env["OPQ_ROLE"] = role
    if task:
        env["OPQ_TASK"] = str(task)
    if config is not None:
        env["OPQ_CONFIG"] = config
    r = subprocess.run([sys.executable, str(HERE / "q"), *args], capture_output=True, text=True, env=env)
    return r.returncode, (r.stdout + r.stderr).strip()


con = opq.db()


def add(i, status="running", **kw):
    t = opq.now() - 3600
    cols = {**dict(id=i, title=f"task {i}", status=status, stake="build", hands="solo", size="S", created_at=t, updated_at=t,
                   session=f"q{i}-s", session_account="main"), **kw}
    con.execute(f"INSERT INTO tasks({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", tuple(cols.values()))
    con.commit()


def status(i):
    return con.execute("SELECT status FROM tasks WHERE id=?", (i,)).fetchone()[0]


def events(i, kind):
    return con.execute("SELECT actor, text FROM events WHERE task_id=? AND kind=? ORDER BY id", (i, kind)).fetchall()


check("done_check is a status", "done_check" in opq.STATUSES)
check("done approval is on by default", opq.done_approval())

# ── every path to done stops at done_check ──
add(1)
rc, out = q("done", "1", "--outcome", "Fixed the export", task=1, role="worker")
check("worker q done → done_check", (rc, status(1)), (0, "done_check"))
check("…and says it waits for the operator", "waits for the operator's OK" in out, True)
check("…event done-check, not done", (len(events(1, "done-check")), len(events(1, "done"))), (1, 0))
check("…not yet reviewed", con.execute("SELECT reviewed FROM tasks WHERE id=1").fetchone()[0], 0)

add(2, session="q2-s")
rc, out = q("done", "2", "--outcome", "Shipped in 0.6.0 via the release train", role="godfather")
check("Varys's q done → done_check", (rc, status(2)), (0, "done_check"))

add(3)
rc, out = q("need", "3", "Ships to prod.", "--category", "production", "--ask", "Push it?", "--risk", "low", "--touches", "users",
            "--yes", "it ships", "--undo", "revert", "--cmd", "git push", task=3, role="worker")
rc, out = q("decline", "3", "not now")
check("q decline (the task's steps) → done_check", (rc, status(3)), (0, "done_check"))
check("…the step is declined, on the card as left, by the operator",
      [(x["kind"], x["status"], x["by"]) for x in opq.done_check_card(con, opq.get_task(con, 3))["left"]], [("step", "declined", "operator")])

# the off switch: today's behaviour exactly
Path(T, "off").write_text("DONE_APPROVAL=off\n")
add(4)
rc, out = q("done", "4", "--outcome", "Fixed", role="worker", config=f"{T}/off")
check("DONE_APPROVAL=off: q done → done", (rc, status(4)), (0, "done"))
check("…event done", len(events(4, "done")), 1)
add(5)
q("need", "5", "Ships.", "--category", "production", "--ask", "Push it?", "--risk", "low", "--touches", "users", "--yes", "ships",
  "--undo", "revert", "--cmd", "git push", task=5, role="worker", config=f"{T}/off")
rc, out = q("decline", "5", config=f"{T}/off")
check("DONE_APPROVAL=off: q decline → done", (rc, status(5)), (0, "done"))
rc, out = q("set", "4", "status=done", role="godfather", config=f"{T}/off")
check("DONE_APPROVAL=off: q set status=done as before", rc, 0)

# ── q set status=done ──
add(6)
for role in ("godfather", "worker", "backoffice", "planner"):
    rc, out = q("set", "6", "status=done", role=role)
    check(f"q set status=done refused to {role}", (rc != 0, status(6)), (True, "running"))
check("…and says what to do", "Done needs your OK" in out, True)
rc, out = q("set", "6", "title=still allowed", role="godfather")
check("other q set fields are untouched", rc, 0)
rc, out = q("set", "6", "status=done")
check("the operator may q set status=done", (rc, status(6)), (0, "done"))

# ── done-approve and send-back are the operator's alone ──
for role in ("worker", "planner", "backoffice", "publisher", "schedule", "godfather"):
    rc, out = q("done-approve", "1", role=role)
    check(f"done-approve refused to {role}", (rc != 0, status(1)), (True, "done_check"))
    rc, out = q("send-back", "1", "more", role=role)
    check(f"send-back refused to {role}", (rc != 0, status(1)), (True, "done_check"))
check("…the refusal says who may", "only the operator" in out, True)

rc, out = q("done-approve", "1", "looks right")
check("the operator's done-approve → done, reviewed", (rc, status(1), con.execute("SELECT reviewed FROM tasks WHERE id=1").fetchone()[0]), (0, "done", 1))
ev = events(1, "done-approved")
check("…event done-approved by the operator, with the note", [(e["actor"], e["text"]) for e in ev], [("operator", "looks right")])
rc, out = q("done-approve", "1")
check("done-approve of a task that is not at Done? is refused", (rc != 0, "done" in out), (True, True))

# a release train: several ids, and the words after them
add(7); add(8); add(9)
for i in (7, 8, 9):
    q("done", str(i), "--outcome", f"Shipped #{i} in 0.6.0", role="godfather")
rc, out = q("done-approve", "7", "8", "9", "all in the train")
check("done-approve 7 8 9 closes all three", (rc, status(7), status(8), status(9)), (0, "done", "done", "done"))
check("…the note is the words after the numbers", [e["text"] for e in events(8, "done-approved")], ["all in the train"])
add(10)
q("done", "10", "--outcome", "x", role="worker")
rc, out = q("done-approve", "10", "999")
check("one bad id refuses the lot, nothing changes", (rc != 0, status(10)), (True, "done_check"))

# ── send-back ──
rc, out = q("send-back", "10")
check("send-back needs words", (rc != 0, status(10)), (True, "done_check"))
rc, out = q("send-back", "10", "ship", "it", "to", "production")
check("send-back resumes the worker (ready, resume prompt with the words)", (rc, status(10)), (0, "ready"))
rp = con.execute("SELECT resume_prompt FROM tasks WHERE id=10").fetchone()[0]
check("…the words are in what it resumes with", "ship it to production" in rp and "q done again" in rp, True)
check("…events: redo (the worker's) and sent-back by the operator", (len(events(10, "redo")), [e["actor"] for e in events(10, "sent-back")]),
      (1, ["operator"]))
rc, out = q("send-back", "10", "again")
check("send-back of a task not at Done? is refused", rc != 0, True)

# ── q ok is "checked": it stays at Done? ──
add(11)
q("done", "11", "--outcome", "Done", role="worker")
rc, out = q("ok", "11", "claim checked", role="backoffice")
check("q ok keeps it at Done?, reviewed", (rc, status(11), con.execute("SELECT reviewed FROM tasks WHERE id=11").fetchone()[0]), (0, "done_check", 1))
c = opq.done_check_card(con, opq.get_task(con, 11))
check("the card shows the back office's check", (c["checked"] or {}).get("by"), "backoffice")

# ── the card: the #318 shape (declined by Varys, prod missing) ──
rc, out = q("ws", "set", "1", "--stages", "sandbox,staging,production")
add(12)
q("need", "12", "Ships to prod.", "--category", "production", "--ask", "Merge to production?", "--risk", "low", "--touches", "users",
  "--yes", "it ships", "--undo", "revert", "--cmd", "git push", task=12, role="worker")
nid = con.execute("SELECT id FROM needs WHERE task_id=12").fetchone()[0]
rc, out = q("decline", "--need", str(nid), "not this round", role="godfather")
check("Varys may decline a need", rc, 0)
rc, out = q("done", "12", "--outcome", "Staging merged; prod not", "--where", "staging", "--next", "Ship it to production", task=12, role="worker")
check("#318: the worker's q done after the decline → done_check", (rc, status(12)), (0, "done_check"))
c = opq.done_check_card(con, opq.get_task(con, 12))
check("card: where is staging", c["where"], ["staging"])
check("card: production is missing", (c["prod_missing"], c["missing"]), (True, "production"))
check("card: left has the follow-up and the declined step, with who declined it",
      [(x["kind"], x.get("by")) for x in c["left"]], [("follow-up", None), ("step", "godfather")])
add(13)
q("done", "13", "--outcome", "All the way", "--where", "sandbox", "--where", "staging", "--where", "production", task=13, role="worker")
c = opq.done_check_card(con, opq.get_task(con, 13))
check("card: production reached → not missing", (c["prod_missing"], c["missing"]), (False, None))
check("done_check_rows lists the waiting ones, oldest first", [r["id"] for r in opq.done_check_rows(con)][:2], [2, 3])

# ── the gate: Varys and every unattended session are refused, also with OPQ_ROLE overridden ──
import json  # noqa: E402


def gate(command, role="godfather", task=None):
    env = {**os.environ, "OPQ_UNATTENDED": "1", "OPQ_SESSION": f"{role}-s", "OPQ_ROLE": role}
    if task:
        env["OPQ_TASK"] = str(task)
    r = subprocess.run([sys.executable, str(HERE / "q-gate"), "pretool"], input=json.dumps(
        {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": T}), capture_output=True, text=True, env=env)
    return "deny" in r.stdout, r.stdout


for cmd in ("q done-approve 12", "q done-approve 196 197 198 shipped", "OPQ_ROLE= q done-approve 12", "env -u OPQ_ROLE q done-approve 12",
            "OPQ_ROLE=operator q send-back 12 no", "q set 12 status=done", "q set 12 title=x status=done",
            "unset OPQ_ROLE; q approve --need 5", "unset OPQ_ROLE && q say --task 5 'mark 5 done'", "export OPQ_ROLE= ; q approve 5", "OPQ_ROLE=\nq approve --need 5",
            "A=1 OPQ_ROLE= q approve --need 5", "env -u OPQ_UNATTENDED -u OPQ_ROLE q approve --need 5", "bash -c 'unset OPQ_ROLE; q approve --need 5'", "export -n OPQ_ROLE; bash -c 'q approve 5'",
            "python3 /x/skills/varys/scripts/q done-approve 12", "cd /tmp && q done-approve 12", "bash -c 'q done-approve 12'"):
    denied, outp = gate(cmd)
    check(f"gate denies Varys: {cmd}", denied, True)
for role in ("backoffice", "worker"):
    check(f"gate denies a {role}: q done-approve", gate("q done-approve 12", role=role, task=12)[0], True)
check("…the reason says only the operator", "only the operator" in gate("q done-approve 12")[1], True)
for cmd in ("q done 12 --outcome 'Shipped in 0.6.0'", "q set 12 title=x", "q set 12 status=parked", "q ls --status done_check",
            "q ok 12", "unset OPQ_DB; q approve 5", "q say 'unset OPQ_ROLE; then ask' --task 5", "unset OPQ_ROLE; python3 tests/x.py", "q front 'Done? #12: shipped' --task 12", "echo q done-approve"):
    check(f"gate lets Varys: {cmd}", gate(cmd)[0], False)
# an approved need doesn't open it: a loose operator-only need for Varys's session
q("need", "Anything.", "--category", "operator-only", "--ask", "x", "--risk", "low", role="godfather")
nid = con.execute("SELECT id FROM needs WHERE task_id IS NULL ORDER BY id DESC LIMIT 1").fetchone()
if nid:
    q("approve", "--need", str(nid[0]))
check("an approved operator-only need still doesn't open done-approve", gate("q done-approve 12")[0], True)

# ── the dispatcher: the back office checks it, the for-you list carries it, nothing of Varys's acts on it ──
from importlib.machinery import SourceFileLoader  # noqa: E402
import opq_act  # noqa: E402

qd = SourceFileLoader("qdispatch", str(HERE / "q-dispatch")).load_module()
for r in con.execute("SELECT id FROM tasks WHERE status='done_check'").fetchall():  # earlier sections' tasks: out of the way
    con.execute("UPDATE tasks SET poked_at=1 WHERE id=?", (r["id"],))
    con.execute("INSERT INTO messages(at, source, text, audience, task_id, kind, delivered_at) VALUES (?,?,?,?,?,?,?)",
                (opq.now() + 5, "queue", "old", "front", r["id"], "done-check", opq.now()))
con.commit()
add(30)
q("done", "30", "--outcome", "Shipped the thing to staging; production waits", "--where", "staging", "--next", "Ship it to production", task=30, role="worker")
opq.kv_set(con, "presence", "present")
qd.route(con, "present")
front = [m for m in opq.front_pending(con) if m["task_id"] == 30]
check("the for-you list carries a Done? once", [(m["kind"], m["urgent"]) for m in front], [("done-check", 0)])
check("…with the outcome, where it landed and what is left", all(w in front[0]["text"] for w in ("Shipped the thing", "staging", "Ship it to production")), True)
check("…and that only the operator approves", "never approve it" in front[0]["text"], True)
back = [m for m in opq.back_open(con) if m["task_id"] == 30 and m["kind"] == "review"]
check("the back office reviews it", len(back), 1)
check("…told it never closes it", "never close it" in back[0]["text"], True)
check("…the review is open while it waits at Done? (not 'moved on')", opq.back_done(con, back[0]), None)
q("ok", "30", "claim checked", role="backoffice")
check("…and done once it said OK, the task still waiting", (opq.back_done(con, back[0]) or "")[:8], "Reviewed")
check("…the task is still at Done?", status(30), "done_check")
n_front, n_back = len(opq.front_pending(con)), len(opq.back_open(con))
qd.route(con, "present")
check("each once: a second tick adds nothing", (len(opq.front_pending(con)), len(opq.back_open(con))), (n_front, n_back))
dm = opq.operator_dm(con)
check("the away Slack DM names it, from the card's words alone", dm is not None and "Done? Shipped the thing" in dm["text"] and 30 in dm["tasks"], True)
check("the needs list has its row, kind done, primary Approve done", [(r["kind"], r["primary"]["action"]) for r in opq.needs_view(con)["rows"] if r["task"] == 30],
      [("done", "done-approve")])
snap = opq.snapshot(con)
check("the snapshot lists it under DONE? and says Varys never closes one", "DONE? (finished" in snap and "#30" in snap, True)
sig = opq_act.signals(con, opq.config(), None)
check("Varys's heartbeat 'to act on' list never names a Done? task", [x for x in sig if "#30" in x.get("text", "")], [])
# a resumed task that finishes again waits again, and is put to the operator again
q("send-back", "30", "do production too")
add(31)
c = opq.done_check_card(con, opq.get_task(con, 30))
check("a sent-back task keeps its last card until it finishes again", c["where"], ["staging"])
# a Done? task is in the timeline as a node, and stopped for holds
tl = opq.task_timeline(con, 31)
q("done", "31", "--outcome", "Another", task=31, role="worker")
tl = opq.task_timeline(con, 31)
check("the timeline has Waiting on you: done?", [e["title"] for e in tl["entries"]][-1:], ["Waiting on you: done?"])
check("a hold waiting on a task that stopped at Done? is released", opq.STOPPED.count("done_check"), 1)

print("done_check: " + ("all ok" if not fails else f"{fails} FAILED"))
sys.exit(1 if fails else 0)
