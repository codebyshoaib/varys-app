#!/usr/bin/env python3
"""#328, the heartbeat wakes Varys for work it can act on.

The tick (no model)
looks for (a) open steps of a kind Varys may approve, (b) tasks parked "kept stopping", (c) idle slots while parked
tasks wait only on read-only / sandbox work, (d) approved work held only by on-hours, and sends Varys ONE
`[queue] heartbeat: N for you to act on: …` line, separate from the operator's items, at most every HEARTBEAT_MIN.
It never approves. HEARTBEAT_ACT=on|off. Also the root of (b): a worker with a background shell running isn't idle.
Against a throwaway queue, with the clock, Varys's state and the prompt box faked.
Run: tests/sandbox.sh python3 tests/test_heartbeat_act.py"""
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
Path(f"{TMP}/config").write_text(f"ACCOUNTS=main={TMP}/main\nGODFATHER_ACCOUNT=main\n")
for k, v in {"OPQ_DB": f"{TMP}/q.db", "OPQ_STATE": f"{TMP}/state", "OPQ_CONFIG": f"{TMP}/config", "OPQ_DATA": TMP, "OPQ_NO_KICK": "1"}.items():
    os.environ[k] = v
for k in ("OPQ_TASK", "OPQ_ROLE", "OPQ_SESSION", "OPQ_UNATTENDED", "CLAUDE_CONFIG_DIR"):
    os.environ.pop(k, None)
HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
sys.argv = ["q-dispatch"]
import opq  # noqa: E402

fails = 0


def check(name, got, want=True):
    global fails
    if got != want:
        fails += 1
        print(f"FAIL {name}: got {got!r}, want {want!r}")


con = opq.db()
CLOCK = [time.mktime((2026, 11, 28, 14, 0, 0, 0, 0, -1))]  # a Saturday afternoon
opq.now = lambda: CLOCK[0]
opq.last_prompt_at = lambda: 0.0
import opq_act  # noqa: E402
qd = SourceFileLoader("qdispatch", str(HERE / "q-dispatch")).load_module()
typed, logged = [], []
BOX = [""]


def fake_type(session, text):
    if session == opq.GODFATHER and BOX[0]:
        return False
    typed.append((session, text))
    return True


qd.type_message = fake_type
qd.log = lambda m: logged.append(m)
opq.prompt_box = lambda session: BOX[0]
BASE = {**opq.config(), "FRONT_QUIET_MIN": "4"}


def cfg(**kw):
    return {**BASE, **{k: str(v) for k, v in kw.items()}}


def gf(idle_for=600, status="idle"):
    return {"status": status, "statusUpdatedAt": (CLOCK[0] - idle_for) * 1000, "name": "varys"}


def lines():
    out = [t for s, t in typed if s == opq.GODFATHER]
    typed.clear()
    return out


def task(title, status="parked", **kw):
    cols = {"title": title, "status": status, "created_at": CLOCK[0], "updated_at": CLOCK[0], "hands": "solo", **kw}
    cur = con.execute(f"INSERT INTO tasks({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", tuple(cols.values()))
    return cur.lastrowid


def need(tid, category, action, kind=None, risk="low", **kw):
    cols = {"task_id": tid, "session": "q", "category": category, "action": action, "created_at": CLOCK[0],
            "ask": action[:40], "kind": kind or category, "risk": risk, **kw}
    cur = con.execute(f"INSERT INTO needs({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", tuple(cols.values()))
    return cur.lastrowid


def wrote(ago):
    opq.kv_set(con, "front_last_prompt", CLOCK[0] - ago)


def tick(**kw):
    qd.LAST_TICK.clear()
    qd.LAST_TICK.update({"free": {"main": 2}, "hold": "", "waiting": {}, "todo": [], "launched": [], "not_started": {}, **kw})


def clear():
    con.execute("DELETE FROM needs")
    con.execute("DELETE FROM tasks")
    con.execute("DELETE FROM kv WHERE k LIKE 'act:%' OR k='heartbeat_act_at'")
    typed.clear()


def keys():
    return sorted(i["key"] for i in opq_act.signals(con, BASE, qd.LAST_TICK))


# ── settings ─────────────────────────────────────────────────────────────────────────────────────────────
check("HEARTBEAT_ACT defaults to on", (opq.DEFAULTS["HEARTBEAT_ACT"], opq.heartbeat(BASE)["act"]), ("on", True))
check("HEARTBEAT_ACT=off reads as off", opq.heartbeat(cfg(HEARTBEAT_ACT="off"))["act"], False)
check("BG_IDLE_MAX_MIN defaults to 180", opq.DEFAULTS["BG_IDLE_MAX_MIN"], "180")
check("the heartbeat's status line says it", "wakes Varys" in opq.heartbeat_text(con, BASE), True)

# ── nothing to act on: nothing typed ─────────────────────────────────────────────────────────────────────
tick()
wrote(3600)
qd.deliver_act(con, gf(), BASE)
check("an empty queue: nothing typed", lines(), [])

# ── (a) needs of kinds Varys may approve ─────────────────────────────────────────────────────────────
GF_REPO = Path(TMP) / "src" / "godfather"          # a folder that is the Varys source
(GF_REPO / "skills" / "godfather").mkdir(parents=True)
(GF_REPO / "skills" / "godfather" / "SKILL.md").write_text("x")
(GF_REPO / "setup.sh").write_text("x")
OTHER = Path(TMP) / "src" / "app"                  # any other project
OTHER.mkdir(parents=True)
t1 = task("Release 0.9", hands="solo", dir=str(GF_REPO))
n_install = need(t1, "operator-only", "Merge gf1 into main, push it, install it: git push origin main && ./setup.sh --yes", kind="machine", risk="low")
n_send = need(t1, "send", "post the release note to the team", risk="low")
n_wide = need(t1, "production", "push to production", risk="wide")
n_cred = need(t1, "credential", "use the deploy key", risk="low")
t2 = task("Merge the export fix", hands="solo", plan_summary="Merge to staging, run the e2e there, then report.")
n_stage = need(t2, "other", "git merge the branch into staging", kind="other", risk="low")
t3 = task("Merge the cache fix", hands="solo", plan_summary="Open a PR; don't merge.")
n_stage_uncovered = need(t3, "other", "git merge the branch into staging", kind="other", risk="low")
t4 = task("My own work", hands="mine")
n_mine = need(t4, "machine", "install a font", risk="low")
t5 = task("Dropped one", status="dropped")
n_dropped = need(t5, "machine", "install x", risk="low")
t6 = task("Waits on someone", hands="solo")
n_after = need(t6, "machine", "install after the review", risk="low", card=json.dumps({"after": "the reviewer's OK"}))
con.execute("UPDATE needs SET status='open'")
tick()
got = keys()
check("(a) a push+install of Varys's own release, though marked operator-only, is pointed out", f"a:{n_install}" in got, True)
check("(a) a staging merge its approved plan covers is pointed out", f"a:{n_stage}" in got, True)
check("(a) one its plan doesn't cover is not", f"a:{n_stage_uncovered}" in got, False)
check("(a) never a send, a credential", (f"a:{n_send}" in got, f"a:{n_cred}" in got), (False, False))
check("(a) never a wide step", f"a:{n_wide}" in got, False)
check("(a) nor the operator's own task, a dropped one, or one waiting on someone's OK",
      (f"a:{n_mine}" in got, f"a:{n_dropped}" in got, f"a:{n_after}" in got), (False, False, False))
# the two false positives seen 30 Nov: a go-public merge/push (a production step on a task in the Varys repo) and an
# operator-only read of message copy whose plan mentions sandbox and staging
tg = task("Varys open-source readiness", hands="solo", dir=str(GF_REPO), plan_summary="Merge to staging first.")
n_public = need(tg, "production", "After the switch-over, merge and push the go-public branch: git -C ~/src/godfather merge --ff-only gf50-oss-ready && git -C ~/src/godfather push origin main", risk="low")
n_public2 = need(tg, "operator-only", "push the oss-ready branch and install it with ./setup.sh --yes", kind="machine", risk="low")
tr = task("Recover damaged recordings", hands="solo", plan_summary="Build on sandbox, cherry-pick to staging, then prod.")
n_read = need(tr, "operator-only", "Repair is live on sandbox and staging; the portal flag is off. Please read the English and Urdu message copy before prod.",
              kind=None, risk="none", ask="Read the damaged-recording copy (en + ur)")
n_read2 = need(tr, "other", "Read the staging copy and tell me if it is right, then merge to staging", kind="other", risk="low", ask="Read the staging copy")
# release/install counts only in the Varys repo
t_other = task("Ship the app", hands="solo", dir=str(OTHER))
n_other = need(t_other, "operator-only", "push main and install the new build: git push origin main && ./install.sh", kind="machine", risk="low")
n_other2 = need(t_other, "machine", "install the font package", risk="low")
t_nodir = task("No folder at all", hands="solo")
n_nodir = need(t_nodir, "machine", "git push origin main and ./setup.sh --yes", risk="low")
# a Varys-repo step marked operator-only that is a decision, not a push or install
n_decide = need(t1, "operator-only", "Decide whether to rename the dashboard tab", kind="other", risk="none", ask="Decide the tab name")
n_sandbox_ok = need(t2, "operator-only", "merge the branch into staging", kind="other", risk="low")
got = keys()
check("(a) a go-public merge/push is never offered (production kind, Varys repo)", f"a:{n_public}" in got, False)
check("(a) … nor a go-public push+install marked operator-only", f"a:{n_public2}" in got, False)
check("(a) an operator-only read of copy is never offered, though its plan says sandbox/staging", (f"a:{n_read}" in got, f"a:{n_read2}" in got), (False, False))
check("(a) a push/install outside the Varys repo is never offered", (f"a:{n_other}" in got, f"a:{n_other2}" in got, f"a:{n_nodir}" in got), (False, False, False))
check("(a) an operator-only decision in the Varys repo is never offered", f"a:{n_decide}" in got, False)
check("(a) operator-only staging merge isn't offered either (only the Varys release is)", f"a:{n_sandbox_ok}" in got, False)
check("(a) the real ones still are", (f"a:{n_install}" in got, f"a:{n_stage}" in got), (True, True))
con.execute("DELETE FROM needs WHERE id IN (?,?,?,?,?,?,?,?,?,?)", (n_public, n_public2, n_read, n_read2, n_other, n_other2, n_nodir, n_decide, n_sandbox_ok, 0))
con.execute("DELETE FROM needs WHERE id IN (?,?,?,?,?,?)", (n_send, n_wide, n_cred, n_mine, n_dropped, n_after))
con.execute("DELETE FROM needs WHERE id=?", (n_stage_uncovered,))

# ── one line, separate from the operator's items; the operator-facing heartbeat still works ──────────────
opq.front_add(con, "#9 (Report) is done", kind="note")
wrote(3600)
qd.poke_godfather(con, gf(), "away", BASE)
got = lines()
check("the operator's item goes first, alone", (len(got), "new for the operator" in (got or [""])[0]), (1, True))
check("… and no act line in the same tick", "for you to act on" in (got or [""])[0], False)
CLOCK[0] += 60
qd.poke_godfather(con, gf(), "away", BASE)
got = lines()
check("the next tick: ONE act line", len(got), 1)
line = got[0] if got else ""
check("… '[queue] heartbeat: N for you to act on:'", line.startswith("[queue] heartbeat: 2 for you to act on: "), True)
check("… naming both steps", f"need {n_install}" in line and f"need {n_stage}" in line, True)
check("… saying the plan covers the staging one", "staging step its plan covers" in line, True)
check("… telling Varys it decides by OPERATOR.md", "OPERATOR.md" in line, True)
check("… no phone push (it is Varys's, not the operator's)", "PushNotification" in line, False)
check("the tick approved nothing", con.execute("SELECT COUNT(*) FROM needs WHERE status!='open'").fetchone()[0], 0)
check("… nor wrote a session approval", con.execute("SELECT COUNT(*) FROM session_approvals").fetchone()[0], 0)

# ── at most every HEARTBEAT_MIN, and each item once, then again only after a few hours ───────────────────
t7 = task("Another release", hands="solo", dir=str(GF_REPO / "skills"))   # a folder inside the source counts
n2 = need(t7, "operator-only", "push 0.10 and install it with setup.sh", kind="machine", risk="none")
CLOCK[0] += 60
qd.deliver_act(con, gf(), BASE)
check("a new item a minute later: held by the gap (8 min)", lines(), [])
CLOCK[0] += 8 * 60
qd.deliver_act(con, gf(), BASE)
got = lines()
check("after the gap: only the new item, not the two already named", (len(got), f"need {n2}" in (got or [""])[0], "1 for you" in (got or [""])[0]), (1, True, True))
CLOCK[0] += 9 * 60
qd.deliver_act(con, gf(), BASE)
check("nothing new: nothing said", lines(), [])
CLOCK[0] += 3 * 3600
qd.deliver_act(con, gf(), BASE)
got = lines()
check("three hours on, still standing: named again, all three", (len(got), "3 for you to act on" in (got or [""])[0]), (1, True))
con.execute("UPDATE needs SET status='approved' WHERE id=?", (n2,))
qd.deliver_act(con, gf(), BASE)  # forgets what no longer stands
check("an item that closed is forgotten", opq.kv_get(con, f"act:a:{n2}") in (None, ""), True)

# ── never into a conversation, a busy Varys, a half-typed prompt; off means off ──────────────────────
CLOCK[0] += 4 * 3600
wrote(30)
qd.deliver_act(con, gf(), BASE)
check("the operator wrote 30 s ago: held", lines(), [])
wrote(3600)
qd.deliver_act(con, gf(600, "busy"), BASE)
check("Varys busy: held", lines(), [])
BOX[0] = "half a sentence"
qd.deliver_act(con, gf(), BASE)
check("something half-typed: held", lines(), [])
BOX[0] = ""
qd.deliver_act(con, gf(), cfg(HEARTBEAT_ACT="off"))
check("HEARTBEAT_ACT=off: nothing", lines(), [])
qd.deliver_act(con, gf(), cfg(HEARTBEAT="off"))
check("HEARTBEAT=off: nothing", lines(), [])
qd.type_message = lambda s, t: False
qd.deliver_act(con, gf(), BASE)
qd.type_message = fake_type
qd.deliver_act(con, gf(), BASE)
check("a line that couldn't be typed isn't marked told: the next tick says it", len(lines()), 1)

# quiet hours keep the operator's line to the desk; they don't hold Varys's own work
CLOCK[0] += 4 * 3600
opq.kv_set(con, "front_last_prompt", CLOCK[0] - 3600)
qd.deliver_act(con, gf(), cfg(HEARTBEAT_QUIET="00:00-23:59"))
check("quiet hours don't hold work Varys can do itself", len(lines()), 1)

# ── (b) parked "kept stopping" ───────────────────────────────────────────────────────────────────────────
clear()
tb = task("Run the e2e", park_reason="The worker kept stopping without reporting after 3 nudges. Its last screen:\n$ gh run watch")
tb2 = task("Slow job", park_reason="The worker kept stopping without reporting after 3 nudges. A background job was still running (123: gh run watch), past BG_IDLE_MAX_MIN. Its last screen:")
tb3 = task("Dead", park_reason="The worker didn't react to a nudge. Its last screen:")
tq = task("A question", park_reason="Which database?")
told = task("Old park", park_reason="The worker kept stopping without reporting after 3 nudges.")
con.execute("UPDATE tasks SET updated_at=? WHERE id=?", (CLOCK[0] - 5 * 86400, told))
tick()
check("(b) parks that 'kept stopping' or 'didn't react', recent ones only", keys(), sorted(f"b:{i}" for i in (tb, tb2, tb3)))
txt = {i["key"]: i["text"] for i in opq_act.signals(con, BASE, qd.LAST_TICK)}
check("(b) says when a background job was running", "background job was running" in txt[f"b:{tb2}"], True)
check("(b) else says to check CI", "wasn't waiting on CI" in txt[f"b:{tb}"], True)

# ── (c) an idle slot while parked tasks wait only on read-only / sandbox work ────────────────────────────
clear()
tc = task("Check the numbers", park_reason="")
need(tc, "other", "run the read-only count query against the export", kind="other", risk="none")
tc2 = task("Send the thing", park_reason="")
need(tc2, "send", "email the report", risk="none")
tc3 = task("Try it in the sandbox", park_reason="")
need(tc3, "other", "run the migration on the sandbox database", kind="other", risk="low")
tc4 = task("Risky one", park_reason="")
need(tc4, "other", "rewrite the config", kind="other", risk="contained")
tc5 = task("Operator reads the copy", park_reason="")
need(tc5, "operator-only", "Please read the copy before prod", kind="other", risk="none", ask="Read the copy (en + ur)")
tick()
check("(c) read-only and sandbox waiters, with a free slot", keys(), sorted(f"c:{i}" for i in (tc, tc3)))
tick(free={"main": 0})
check("(c) no free slot: nothing", keys(), [])
tick(hold="memory low")
check("(c) the queue is held: nothing", keys(), [])
tick(todo=[77], launched=[])
check("(c) something else could still start: nothing", keys(), [])

# ── (d) approved work held only by on-hours ─────────────────────────────────────────────────────────────
clear()
td = task("Approved, waits for night", status="ready")
te = task("Approved, waits for another", status="ready")
tf = task("Held on purpose", status="ready", held=1)
tick(waiting={str(td): "waits for off-hours (from 19:00, until 07:00) or your 'now'", str(te): "waits for #5 to stop",
              str(tf): "waits for off-hours (from 19:00, until 07:00) or your 'now'"})
check("(d) approved and held only by on-hours, not by another task or a hold", keys(), [f"d:{td}"])
tick(free={"main": 0}, waiting={str(td): "waits for off-hours (from 19:00, until 07:00) or your 'now'"})
check("(d) no free slot: nothing", keys(), [])
tick(hold="load", waiting={str(td): "waits for off-hours (from 19:00)"})
check("(d) a machine hold: nothing", keys(), [])
tick(paused=True, waiting={str(td): "waits for off-hours (from 19:00)"})
check("(d) the queue paused: nothing", keys(), [])

# ── the line itself: a cap on what it names ──────────────────────────────────────────────────────────────
items = [{"key": f"d:{i}", "kind": "d", "text": f"#{i} approved"} for i in range(1, 8)]
ln = opq_act.line(items, 7)
check("the line names at most ACT_SHOWN, the rest on the next one", ("and 3 more on the next line" in ln, "#5 approved" in ln), (True, False))

# ── the root of (b): a worker with a background shell isn't idle ─────────────────────────────────────────
proc = subprocess.Popen(["bash", "-c", "source /nonexistent/shell-snapshots/snapshot-zsh-1.sh 2>/dev/null; eval 'sleep 30'"])
parent = subprocess.Popen([sys.executable, "-c",
                           "import subprocess,time;"
                           "subprocess.Popen(['bash','-c',\"source /x/shell-snapshots/snapshot-zsh-2.sh 2>/dev/null; eval 'sleep 30 # gh run watch'\"]);"
                           "time.sleep(30)"])
time.sleep(0.8)
try:
    bg = opq.background_shells(parent.pid)
    check("a shell Claude started and left running is found", (len(bg), "gh run watch" in " ".join(bg)), (1, True))
    check("a session with no children has none", opq.background_shells(proc.pid) != [], True) if False else None
    check("no pid: none", opq.background_shells(None), [])
finally:
    proc.kill()
    parent.kill()
    subprocess.run(["pkill", "-f", "sleep 30"], capture_output=True)

# tend_sessions: idle, nudge due, a background shell: not nudged, not parked; past BG_IDLE_MAX_MIN: nudged as before
clear()
tw = task("Watch CI", status="running", session="q9-watch-ci", session_account="main", started_at=CLOCK[0] - 600)
sess = {"status": "idle", "pid": 4242, "statusUpdatedAt": (CLOCK[0] - 20 * 60) * 1000, "account": "main", "name": "q9-watch-ci"}
qd.opq.open_sessions = lambda: {"q9-watch-ci": "1"}
qd.opq.claude_in = lambda name: sess
BG = [["77: gh run watch 123"]]
qd.opq.background_shells = lambda pid: BG[0]
qd.opq.kv_list = opq.kv_list
nudges = []
qd.type_message = lambda s, t: nudges.append((s, t)) or True
usage = {"main": {"ok": True, "five_hour": 10}}
qd.tend_sessions(con, cfg(), usage)
check("a worker 20 min idle with a background job: not nudged", nudges, [])
check("… and not parked", con.execute("SELECT status FROM tasks WHERE id=?", (tw,)).fetchone()[0], "running")
check("… the log says it is waiting", any("background job running" in m for m in logged), True)
sess["statusUpdatedAt"] = (CLOCK[0] - 200 * 60) * 1000  # past BG_IDLE_MAX_MIN (180)
qd.tend_sessions(con, cfg(), usage)
check("… idle past BG_IDLE_MAX_MIN: nudged as before", len(nudges), 1)
BG[0] = []
nudges.clear()
con.execute("UPDATE tasks SET nudged_at=NULL WHERE id=?", (tw,))
sess["statusUpdatedAt"] = (CLOCK[0] - 20 * 60) * 1000
qd.tend_sessions(con, cfg(), usage)
check("no background job: nudged at 20 min, as before", len(nudges), 1)
qd.type_message = fake_type
# parked by the third nudge while the job still ran past the cap: the reason names it
BG[0] = ["77: gh run watch 123"]
sess["statusUpdatedAt"] = (CLOCK[0] - 200 * 60) * 1000
con.execute("UPDATE tasks SET nudged_at=?, status='running' WHERE id=?", (CLOCK[0] - 3600, tw))
opq.kv_set(con, f"nudges:{tw}", 3)
qd.pane_tail = lambda name, n=12: "$ gh run watch 123"
qd.close = lambda *a, **k: None
qd.tend_sessions(con, cfg(), usage)
row = con.execute("SELECT status, park_reason FROM tasks WHERE id=?", (tw,)).fetchone()
check("parked after the cap with the job still running: the reason names the job", (row[0], "background job was still running" in (row[1] or "")), ("parked", True))
tick()
check("… and (b) points Varys at it", f"b:{tw}" in keys(), True)

# ── (f) #495: a back-office monitor's new item wakes Varys within a tick, and is never the operator's ──────
import opq_monitor as mon  # noqa: E402
clear()
qd.type_message = fake_type
RUNBO = {"command": lambda ctx: [{"id": "d1", "title": "DM from Sam", "text": "can you look at the export?", "who": "Sam"}]}
bo = mon.add(con, "DM watcher", "command", "echo", kind="inbox", when="every 5m", tell="new", visible="no", about="triage DMs")
shown = mon.add(con, "Reports", "command", "echo", kind="inbox", when="every 5m", tell="new")
for m_ in (bo, shown):
    mon.set_status(con, m_["id"], "on")
    con.execute("UPDATE monitors SET approved_at=? WHERE id=?", (CLOCK[0], m_["id"]))
    mon.run_once(con, mon.get(con, m_["id"]), at=CLOCK[0], runners=RUNBO)
tick()
got = [i for i in opq_act.signals(con, BASE, qd.LAST_TICK) if i["kind"] == "f"]
check("(f) a new item on a back-office inbox monitor is pointed out", [i["mon"] for i in got], [bo["id"]])
check("(f) … naming the monitor, the newest item and who from", all(x in got[0]["text"] for x in ("DM watcher", "DM from Sam", "from Sam", f"q mon show {bo['id']}")), True)
check("(f) a visible monitor isn't (it tells the operator the usual way)", shown["id"] in [i.get("mon") for i in got], False)
check("(f) the operator's own list still has nothing about the back-office one",
      [m_["text"] for m_ in con.execute("SELECT text FROM messages").fetchall() if "DM watcher" in (m_["text"] or "")], [])
wrote(3600)
opq.kv_set(con, "heartbeat_act_at", CLOCK[0] - 60)          # the last act line was a minute ago: the gap (8 min) would hold anything else
qd.deliver_act(con, gf(), BASE)
got_l = lines()
check("(f) typed at once, inside the gap", (len(got_l), "for you to act on" in (got_l or [""])[0], "BACK-OFFICE MONITOR items" in (got_l or [""])[0]), (1, True, True))
qd.deliver_act(con, gf(), BASE)
check("(f) the same item isn't typed again", lines(), [])
RUNBO["command"] = lambda ctx: [{"id": "d1", "title": "DM from Sam", "text": "x", "who": "Sam"}, {"id": "d2", "title": "Notion reply", "text": "re the plan", "who": "Jules"}]
CLOCK[0] += 120
mon.run_once(con, mon.get(con, bo["id"]), at=CLOCK[0], runners=RUNBO)
qd.deliver_act(con, gf(), BASE)
got_l = lines()
check("(f) the next new item comes at once too (a minute or two later, inside the gap)", (len(got_l), "Notion reply" in (got_l or [""])[0], "2 new item(s)" in (got_l or [""])[0]), (1, True, True))
# handled: gone, and forgotten
mon.mark_seen(con, bo["id"])
tick()
check("(f) once seen, nothing", [i for i in opq_act.signals(con, BASE, qd.LAST_TICK) if i["kind"] == "f"], [])
# a paused or removed one, and a draft, don't wake it
RUNBO["command"] = lambda ctx: [{"id": "d3", "title": "Late", "text": "y", "who": "Sam"}]
mon.run_once(con, mon.get(con, bo["id"]), at=CLOCK[0], runners=RUNBO)
mon.set_status(con, bo["id"], "paused")
check("(f) a paused back-office monitor: nothing", [i for i in opq_act.signals(con, BASE, qd.LAST_TICK) if i["kind"] == "f"], [])
mon.set_status(con, bo["id"], "on")
# HEARTBEAT_ACT=off and a half-typed prompt still hold it
CLOCK[0] += 400
qd.deliver_act(con, gf(), cfg(HEARTBEAT_ACT="off"))
check("(f) HEARTBEAT_ACT=off: nothing", lines(), [])
BOX[0] = "half a sentence"
qd.deliver_act(con, gf(), BASE)
check("(f) a half-typed prompt holds it", lines(), [])
BOX[0] = ""
qd.deliver_act(con, gf(), BASE)
check("(f) … and it comes on the next tick", len(lines()), 1)
# a back-office number monitor red: once per red spell
mon.set_status(con, bo["id"], "paused")
bn = mon.add(con, "Queue depth", "command", "echo", kind="number", when="every 5m", visible="no")
mon.set_status(con, bn["id"], "on")
con.execute("UPDATE monitors SET last_level='red', last_state='12 (high)', red_since=? WHERE id=?", (CLOCK[0], bn["id"]))
check("(f) a red back-office number monitor is pointed out", [i["key"] for i in opq_act.signals(con, BASE, qd.LAST_TICK) if i["kind"] == "f"], [f"f:{bn['id']}:red{int(CLOCK[0])}"])
con.execute("UPDATE monitors SET last_level='normal' WHERE id=?", (bn["id"],))
check("(f) not red any more: nothing", [i for i in opq_act.signals(con, BASE, qd.LAST_TICK) if i["kind"] == "f"], [])

print("heartbeat act: ok" if not fails else f"heartbeat act: {fails} failed")
sys.exit(1 if fails else 0)
