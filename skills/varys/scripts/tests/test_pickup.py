#!/usr/bin/env python3
"""#137: opq.pickup(), the one place that decides the pick-up order, against a throwaway queue with the clock and the
launcher stubbed. What it puts in line and why, what holds each row (the window, accounts, slots, the per-tick cap, the
machine, approval, "after #M"), which rows start at the next look; that the dispatcher starts exactly those rows and no
others (the no-drift test); "after #M" links (q after, q add --after, q hold "after #M", the upgrade from old holds);
and q-dispatch --explain --json. Run: tests/sandbox.sh python3 tests/test_pickup.py (tests/run-unit.sh runs it in a sandbox)."""
import os as _o, pwd as _pw, sys as _s  # #430 home guard: tests write fake logins under HOME, so never a real one
_h, _sb = _o.path.realpath(_o.environ.get("HOME") or "/nonexistent"), _o.path.realpath(_o.environ.get("SANDBOX") or "/nonexistent")
if not _o.environ.get("SANDBOX") or not (_h + "/").startswith(_sb + "/") or _h == _o.path.realpath(_pw.getpwuid(_o.getuid()).pw_dir):
    raise SystemExit("REFUSING to run %s: it writes fake logins under HOME (%s). Run it in a sandbox: tests/sandbox.sh python3 %s (or tests/run-unit.sh <name>)" % (_s.argv[0], _h, _s.argv[0]))
import copy
import json
import os
import subprocess
import sys
import tempfile
import time
from importlib.machinery import SourceFileLoader
from pathlib import Path

TMP = tempfile.mkdtemp()
os.environ.update(OPQ_DB=f"{TMP}/q.db", OPQ_STATE=f"{TMP}/state", OPQ_CONFIG=f"{TMP}/config", OPQ_DATA=TMP, OPQ_NO_KICK="1")
for k in ("OPQ_ROLE", "OPQ_TASK", "OPQ_SESSION", "OPQ_UNATTENDED"):
    os.environ.pop(k, None)
Path(f"{TMP}/config").write_text("OFF_HOURS=19:00-07:00\nOFF_DAYS=none\nMAX_LAUNCH_PER_TICK=2\n")
HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
sys.argv = ["q-dispatch"]
import opq  # noqa: E402
import opq_pickup  # noqa: E402

qd = SourceFileLoader("qdispatch", str(HERE / "q-dispatch")).load_module()
fails = 0


def check(name, got, want):
    global fails
    if got != want:
        fails += 1
        print(f"FAIL {name}: got {got!r}, want {want!r}")


def at(day, hh, mm=0):
    return time.mktime((2026, 11, day, hh, mm, 0, 0, 0, -1))  # 2 Nov 2026 is a Monday


CLOCK = [at(3, 12)]
opq.now = lambda: CLOCK[0]
qd.log = lambda msg: None
opq.open_sessions = lambda: {}
CFG = opq.config()


def fresh():
    con = opq.db()
    for t in ("tasks", "events", "task_deps", "needs", "transitions"):
        con.execute(f"DELETE FROM {t}")
    con.execute("DELETE FROM kv")
    return con


def add(con, i, status="ready", **kw):
    t = opq.now() - 3600
    cols = {**dict(id=i, title=f"task {i}", status=status, stake="build", hands="solo", size="S", created_at=t, updated_at=t, prio=2), **kw}
    con.execute(f"INSERT INTO tasks({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", tuple(cols.values()))


def view(**caps):
    caps = caps or {"main": 3}
    return [{"name": n, "policy": {"launch": c is not None, "why": "" if c is not None else f"{n} weekly usage at 90% (no new work from 85%)"},
             "cap": c or 0, "usage": {}, "target": c or 0, "busy_other": 0, "queue": 0} for n, c in caps.items()]


def rule(key, group="hold", soft=False, fired=True):
    return {"key": key, "group": group, "soft": soft, "fired": fired, "short": f"{key} rule", "text": key, "now": "x", "why": f"{key} fired", "rule": key}


def line_of(p):
    return [(r["id"], r["depth"]) for r in p["line"]]


def nexts(p):
    return [(r["id"], r["next"]) for r in p["line"] if r["next"]]


def waits(p, i):
    r = next(r for r in p["line"] if r["id"] == i)
    return [w["text"] for w in r["waits"]]


def pick(con, v=None, rules=(), **kw):
    return opq.pickup(con, CFG, copy.deepcopy(v or view()), list(rules), presence=("away", "test"), paused=kw.pop("paused", False),
                      shutdown=kw.pop("shutdown", False), **kw)


# the no-drift check: the real launch() (its rc-new stubbed), so the dispatcher's own path runs, and what it started
STARTED = []
FAIL_ON = set()


def fake_rc(cmd, account=None, extra_env=None, timeout=180):
    tid = int(extra_env["OPQ_TASK"])
    if tid in FAIL_ON:
        return subprocess.CompletedProcess(cmd, 1, "", "boom")
    STARTED.append((tid, account))
    return subprocess.CompletedProcess(cmd, 0, "", "")


qd.rc = fake_rc
qd.cap_flags = lambda cfg, t=None: []
qd.record_tick = lambda tick: TICKS.append(tick)
TICKS = []


def no_drift(name, con, v=None, rules=()):
    """pickup() then dispatch() on the same queue: the dispatcher starts exactly the rows pickup() marked."""
    p = pick(con, v, rules)
    want = nexts(p)
    STARTED.clear()
    con.execute("SAVEPOINT nd")  # the launches change the queue: put it back for the next check
    try:
        qd.dispatch(con, CFG, copy.deepcopy(v or view()), list(rules))
        started = [r["id"] for r in con.execute("SELECT id FROM tasks WHERE status IN ('running','planning') AND started_at=?", (opq.now(),))]
    finally:
        con.execute("ROLLBACK TO nd")
        con.execute("RELEASE nd")
    check(f"no drift: {name}", STARTED, [w for w in want if w[0] not in FAIL_ON])
    check(f"no drift: {name}: the queue has them running", sorted(started), sorted(w[0] for w in want if w[0] not in FAIL_ON))
    return p


# ── noon on a weekday (on-hours): plans and "now" start; approved work waits for 19:00 ──
con = fresh()
add(con, 1, status="inbox")
add(con, 2)                                                    # by priority: waits for 19:00
add(con, 3, sched_order=1)                                     # yours 1: still waits for 19:00
add(con, 4, now_flag=1)                                        # now: first
add(con, 5, resume_prompt="carry on", session="q5-x", carry_on=1, session_account="main")  # paused by the machine: any time
add(con, 6, resume_prompt="answer", session="q6-x", session_account="main")               # answered: waits its turn at night
add(con, 7, status="plan_ready")                               # waits for your OK
p = pick(con)
check("noon: the order (now, plans, paused work, yours, priority)", [r["id"] for r in p["line"]], [4, 1, 5, 3, 2, 6, 7])
check("noon: groups", [r["group"] for r in p["line"]], ["now", "plan", "resume", "work", "work", "work", "work"])
check("noon: steps", [r["step"] for r in p["line"]], ["work", "plan", "resume", "work", "work", "resume", "work"])
check("noon: places 1…n", [r["place"] for r in p["line"]], list(range(1, 8)))
check("noon: now and the plan start at the next look", nexts(p), [(4, "main"), (1, "main")])
check("noon: the paused work waits for the next look (2 a look)", waits(p, 5), ["2 starts a look"])
check("noon: yours 1 waits for the window", waits(p, 3), ["from 19:00"])
check("noon: why chips", [r["why"] for r in p["line"]], ["now", "P2", "paused work", "yours 1", "P2", "P2", "P2"])
check("noon: a plan waiting for you", waits(p, 7), ["your OK on the plan"])
check("noon: only plans and work in the line are movable", [r["id"] for r in p["line"] if r["movable"]], [1, 3, 2, 6, 7])
no_drift("noon", con)

# ── 22:00: your order, then priority; at most 2 a look; slots run out ──
CLOCK[0] = at(3, 22)
con = fresh()
for i, kw in ((10, {}), (11, {"sched_order": 2}), (12, {"sched_order": 1}), (13, {"prio": 0}), (14, {"prio": 4}), (15, {"prio": 1})):
    add(con, i, **kw)
p = pick(con, view(main=5))
check("night: yours, then P0 … P4", [r["id"] for r in p["line"]], [12, 11, 13, 15, 10, 14])
check("night: two starts a look", nexts(p), [(12, "main"), (11, "main")])
check("night: the third waits for the next look", waits(p, 13), ["2 starts a look"])
no_drift("night, two a look", con, view(main=5))
p = pick(con, view(main=1))
check("night: one slot: one starts", nexts(p), [(12, "main")])
check("night: the second waits for a slot", waits(p, 11), ["no free slot"])
no_drift("night, one slot", con, view(main=1))
p = pick(con, view(main=1, second=1))
check("night: two accounts, a slot each", nexts(p), [(12, "main"), (11, "second")])
no_drift("night, two accounts", con, view(main=1, second=1))
p = pick(con, view(main=0, second=None))
check("night: one full, one taking no new work: no free slot wins", waits(p, 12), ["no free slot"])
p = pick(con, view(main=None))
check("night: no account takes work: the hold", p["rules"]["hold"].startswith("main weekly usage"), True)
check("night: …and every row says so", waits(p, 12), ["main full"])
no_drift("night, no account", con, view(main=None))

# ── "now" goes past the session target; a task's own account; a resume goes back to its account ──
con = fresh()
add(con, 20, now_flag=1)
add(con, 21, account="second")
add(con, 22, resume_prompt="carry on", session="q22-x", session_account="second", carry_on=1)
add(con, 23)
p = pick(con, view(main=0, second=1))
check("now starts with no free slot; the resume takes second's slot", nexts(p), [(20, "main"), (22, "second")])
check("then the two a look are used", waits(p, 21), ["2 starts a look"])
no_drift("now and accounts", con, view(main=0, second=1))
p = pick(con, view(main=0, second=0))
check("no slots: now still starts", nexts(p), [(20, "main")])
check("the resume waits for a slot on its account", waits(p, 22), ["no free slot on second"])
check("the task pinned to second waits for a slot there", waits(p, 21), ["no free slot on second"])
check("the rest wait for a slot", waits(p, 23), ["no free slot"])
no_drift("no slots", con, view(main=0, second=0))

# ── the machine: a hard rule holds everything; a soft one lets P0 and now through ──
con = fresh()
add(con, 30)
add(con, 31, prio=0)
add(con, 32, now_flag=1)
p = pick(con, rules=[rule("free_hold")])
check("hard machine rule: nothing starts", nexts(p), [])
check("hard machine rule: the hold names the machine", p["rules"]["hold"].startswith("machine tight"), True)
check("hard machine rule: the chip", waits(p, 30), ["machine: free_hold rule"])
no_drift("machine hard", con, rules=[rule("free_hold")])
p = pick(con, rules=[rule("cpu", soft=True)])
check("soft machine rule: P0 and now still start", sorted(nexts(p)), [(31, "main"), (32, "main")])
check("soft machine rule: the rest wait", waits(p, 30), ["machine: cpu rule"])
no_drift("machine soft", con, rules=[rule("cpu", soft=True)])
p = pick(con, paused=True)
check("paused: nothing starts", (nexts(p), waits(p, 30)), ([], ["queue paused"]))
p = pick(con, shutdown=True)
check("shut down: nothing starts", (nexts(p), waits(p, 32)), ([], ["shut down"]))

# ── a failed launch leaves its slot free until the next tick (it isn't handed to the next row) ──
con = fresh()
add(con, 40, sched_order=1)
add(con, 41, sched_order=2)
add(con, 42, sched_order=3)
FAIL_ON.add(40)
p = no_drift("a failed launch", con, view(main=1))
check("…the failed row was the only one marked", nexts(p), [(40, "main")])
check("…and the tick says why", TICKS[-1]["not_started"].get(40, "").startswith("launch on main"), True)
FAIL_ON.clear()

# ── "after #M": a follower sits under its task and moves with it; it starts once the task stops ──
con = fresh()
add(con, 50, prio=1)
add(con, 51, prio=1)
add(con, 52, prio=0)                                           # P0: it would go first, but it waits for #51
add(con, 53, prio=2)
add(con, 54, status="inbox")                                   # a follow-up not planned yet: waits too
opq_pickup.set_after(con, 52, [51])
opq_pickup.set_after(con, 54, [52])                            # a chain: 51 → 52 → 54
p = pick(con, view(main=5))
check("chain: the follower under its task, its follower under it", line_of(p), [(50, 0), (51, 0), (52, 1), (54, 2), (53, 0)])
check("chain: under", [r["under"] for r in p["line"]], [None, None, 51, 52, None])
check("chain: the follower waits for its task", waits(p, 52), ["after #51"])
check("chain: a follower is never moved on its own", [r["id"] for r in p["line"] if r["movable"]], [50, 51, 53])
check("chain: nothing waiting starts", nexts(p), [(50, "main"), (51, "main")])
no_drift("chain", con, view(main=5))
con.execute("UPDATE tasks SET sched_order=1 WHERE id=51")       # your move carries the followers with it
p = pick(con, view(main=5))
check("a move carries the followers", line_of(p), [(51, 0), (52, 1), (54, 2), (50, 0), (53, 0)])
opq.update(con, 51, status="running", session="q51-x", session_account="main", started_at=opq.now())
p = pick(con, view(main=5))
check("its task running: the follower keeps its own place and says so", line_of(p), [(52, 0), (54, 1), (50, 0), (53, 0)])
check("…after #51 ▶", waits(p, 52), ["after #51 ▶"])
check("…and the running one lists its follower", p["running"][0]["followers"], [52])
CLOCK[0] += 60
opq.update(con, 51, status="parked", park_reason="a question")
p = pick(con, view(main=5))
check("its task parked: the follower is free, at its own place (P0 first)", line_of(p), [(52, 0), (54, 1), (50, 0), (53, 0)])
check("…and starts", nexts(p)[:1], [(52, "main")])
check("the tick records the met link on the follower's timeline", opq_pickup.meet_links(con), ["#52: #51 stopped"])
check("…once", opq_pickup.meet_links(con), [])
check("…with an event", con.execute("SELECT text FROM events WHERE task_id=52 AND kind='after-met'").fetchone()[0], "#51 stopped")
check("a met link no longer shows", opq_pickup.unmet(con, 52), [])
no_drift("follower freed", con, view(main=5))

# ── set_after refuses loops, itself, finished tasks; none clears ──
con = fresh()
add(con, 60)
add(con, 61)
add(con, 62, status="done")
opq_pickup.set_after(con, 61, [60])
for ids, why in (([61], "loop"), ([60], "itself"), ([62], "done"), ([99], "missing")):
    tid = 60 if why != "itself" else 60
    try:
        opq_pickup.set_after(con, tid, ids)
        check(f"set_after refuses {why}", "accepted", "refused")
    except ValueError:
        pass
check("set_after none clears", opq_pickup.set_after(con, 61, [])["removed"], [60])

# ── plans follow your order too (#137: ↑ ↓ move plans) ──
con = fresh()
add(con, 70, status="inbox", prio=0)
add(con, 71, status="inbox", prio=3, sched_order=1)
p = pick(con)
check("plans: yours before priority", [r["id"] for r in p["line"]], [71, 70])

# ── what is not in line: waiting on you, on hold, a wake-up, yours ──
con = fresh()
add(con, 80, status="parked")
con.execute("INSERT INTO needs(task_id, category, action, status, created_at) VALUES (80, 'production', 'push', 'open', 0)")
add(con, 81, status="parked")
add(con, 82, held=1)
opq.event(con, 82, "hold", "maybe later")
add(con, 83, held=1, wake=json.dumps({"at": opq.now() + 86400}))
add(con, 84, status="inbox", hands="mine")
add(con, 85, status="running", session="q85", session_account="main", started_at=opq.now() - 60)
p = pick(con)
check("not in line: you first, then held, then yours", [(r["id"], r["kind"]) for r in p["not_in_line"]],
      [(80, "you"), (81, "you"), (82, "held"), (83, "held"), (84, "mine")])
check("not in line: in words", [r["text"] for r in p["not_in_line"]][:3], ["your OK on a step", "a question for you", "held: maybe later"])
check("not in line: a wake-up says when", p["not_in_line"][3]["text"].startswith("wakes "), True)
check("running", [r["id"] for r in p["running"]], [85])
check("nothing of them in line", p["line"], [])

# ── the rules: window, accounts, machine, order ──
p = pick(con, view(main=2, second=None), rules=[rule("cpu", soft=True, fired=False)])
r = p["rules"]
check("rules: the window (22:01: off-hours until 07:00)", (r["when"]["on"], r["when"]["until"], r["when"]["opens"]), (True, "Wed 07:00", None))
check("rules: each account's free slots", [(a["name"], a["free"], a["launch"]) for a in r["accounts"]], [("main", 2, True), ("second", 0, False)])
check("rules: the machine's lines", [x["key"] for x in r["machine"]["lines"]], ["cpu"])
check("rules: the order", r["order"]["steps"][:4], ["Now", "Plans", "Paused work", "Your order"])
check("rules: JSON-clean", json.loads(opq_pickup.as_json(p))["line"], [])

# ── q after, q add --after, q hold "after #M" (a link, not a hold), q show ──
con = fresh()
env = {**os.environ}


def q(*a, ok=True):
    r = subprocess.run([sys.executable, str(HERE / "q"), *a], env=env, capture_output=True, text=True)
    if ok and r.returncode:
        check(f"q {' '.join(a)} runs", r.stderr.strip(), "")
    return (r.stdout + r.stderr).strip()


q("add", "parent", "--go")                                   # #1
out = q("add", "child", "--go", "--after", "1")              # #2
check("q add --after links it", [d["on_id"] for d in opq_pickup.links(con, 2)], [1])
check("q add --after says it starts after #1", "starts after #1 stops" in out, True)
out = q("add", "a follow-up", "--after", "#1")               # #3: an inbox one
check("q add --after on a plan: waits, then a planner", out.split("— ", 1)[-1].startswith("waits until #1 stops; then a planner"), True)
check("q add --after a missing task is refused, adds nothing", (q("add", "x", "--after", "99", ok=False).startswith("q add: --after #99"),
                                                                con.execute("SELECT count(*) FROM tasks").fetchone()[0]), (True, 3))
check("q after <id> lists", q("after", "2"), "#2 waits for #1 (ready)")
out = q("after", "3", "2")
check("q after sets the links exactly", ([d["on_id"] for d in opq_pickup.links(con, 3)], "no longer #1" in out), ([2], True))
check("q after refuses a loop", q("after", "1", "3", ok=False), "q after: #3 already waits for #1: that would be a loop")
check("q after none clears", (q("after", "3", "none").startswith("#3 waits for no other task"), opq_pickup.links(con, 3)), (True, []))
q("add", "other", "--go")                                    # #4
out = q("hold", "4", "after #1 (the merge it builds on)")
t4 = opq.get_task(con, 4)
check("q hold 'after #M' makes a link, not a hold", (t4["held"], [(d["on_id"], d["note"]) for d in opq_pickup.links(con, 4)]),
      (0, [(1, "the merge it builds on")]))
check("…and says so", "as a link, not a hold" in out, True)
q("hold", "4", "once #1 has pushed")
check("q hold with other words is still a hold", opq.get_task(con, 4)["held"], 1)
check("q show lists the link and the followers", ["after      #1" in q("show", "2"), "followers  #2" in q("show", "1")], [True, True])
check("q ls shows the link", "⛓ after #1" in q("ls"), True)

# ── the upgrade: each open "after #M" hold becomes a link; other words stay holds ──
con = fresh()
CLOCK[0] = at(4, 10)
add(con, 90, status="running")
add(con, 91, status="ready")
add(con, 92, held=1)
opq.event(con, 92, "hold", "after #90: builds on it")         # → link to 90
add(con, 93, held=1)
opq.event(con, 93, "hold", "after #90 and #91")               # → links to 90 and 91
add(con, 94, held=1)
opq.event(con, 94, "hold", "once #90 has pushed")             # stays a hold
add(con, 95, held=1)
opq.event(con, 95, "hold", "after #90: also see #94")         # names another task: stays a hold
add(con, 96, held=1, status="done")
opq.event(con, 96, "hold", "after #90")                       # finished: left alone
add(con, 97, held=1)
opq.event(con, 97, "hold", "after #90")
opq.event(con, 97, "release", "")                              # its latest is a release: not this hold
con.execute("DROP TABLE task_deps")
opq_pickup.ensure(con)
got = {r["task_id"]: [] for r in con.execute("SELECT task_id FROM task_deps")}
for r in con.execute("SELECT task_id, on_id FROM task_deps ORDER BY task_id, on_id"):
    got[r["task_id"]].append(r["on_id"])
check("upgrade: links from 'after #M' holds", got, {92: [90], 93: [90, 91]})
check("upgrade: their holds cleared", [opq.get_task(con, i)["held"] for i in (92, 93, 94, 95)], [0, 0, 1, 1])
check("upgrade: the note kept", con.execute("SELECT note FROM task_deps WHERE task_id=92").fetchone()[0], "builds on it")
check("upgrade: an event says what happened", con.execute("SELECT text FROM events WHERE task_id=92 AND kind='after'").fetchone()[0].startswith("#90 (was the hold"), True)
check("upgrade: the link counts from the hold's time", con.execute("SELECT created_at FROM task_deps WHERE task_id=92").fetchone()[0],
      con.execute("SELECT at FROM events WHERE task_id=92 AND kind='hold'").fetchone()[0])
opq_pickup.ensure(con)  # once only
check("upgrade: once", con.execute("SELECT count(*) FROM events WHERE kind='after'").fetchone()[0], 2)
for text, want in (("after #12", ([12], "")), ("after #74 (the 0.3.1 merge it builds on)", ([74], "the 0.3.1 merge it builds on")),
                   ("After #8, #9: both first", ([8, 9], "both first")), ("after #12abc", None), ("after the train: once #137 has pushed", None),
                   ("operator: start with #8; #10 after it", None), ("after #3 is merged", ([3], "is merged"))):
    check(f"after_phrase {text!r}", opq_pickup.after_phrase(text), want)

# ── q-dispatch --explain --json: the same object; --explain prints it as text ──
con = fresh()
CLOCK[0] = at(3, 12)
add(con, 100, status="inbox")
add(con, 101)
r = subprocess.run([sys.executable, str(HERE / "q-dispatch"), "--explain", "--json"], env=env, capture_output=True, text=True)
try:
    j = json.loads(r.stdout)
except ValueError:
    j = {}
    check("--explain --json prints JSON", r.stdout[-300:] + r.stderr[-300:], "JSON")
check("--explain --json: the parts", sorted(j), ["at", "every", "last_look", "line", "next_look", "not_in_line", "presence", "rules", "running"])
check("--explain --json: the line", [x["id"] for x in j.get("line", [])], [100, 101])
r = subprocess.run([sys.executable, str(HERE / "q-dispatch"), "--explain"], env=env, capture_output=True, text=True)
check("--explain: the line in words", any(ln.strip().startswith("1. #100") for ln in r.stdout.splitlines()), True)

print(f"{fails} failure(s)" if fails else "ok")
sys.exit(1 if fails else 0)
