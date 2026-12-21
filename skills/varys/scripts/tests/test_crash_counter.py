#!/usr/bin/env python3
"""#263 quick win 3: "kept dying" counts deaths, not launches.

A task resumed after a pause, an answer or a restart has `attempts` = 3 after two resumes; its next death used to
park it as "kept dying" though it had died once. Now a separate count of deaths without reporting (3 in a row parks;
a run that lasted an hour before dying starts it over; a death 6 hours old is forgotten). A start that fails keeps its
own count too ("Couldn't start 3 times").

Run: tests/sandbox.sh python3 tests/test_crash_counter.py"""
import os as _o, pwd as _pw, sys as _s  # #430 home guard: tests write fake logins under HOME, so never a real one
_h, _sb = _o.path.realpath(_o.environ.get("HOME") or "/nonexistent"), _o.path.realpath(_o.environ.get("SANDBOX") or "/nonexistent")
if not _o.environ.get("SANDBOX") or not (_h + "/").startswith(_sb + "/") or _h == _o.path.realpath(_pw.getpwuid(_o.getuid()).pw_dir):
    raise SystemExit("REFUSING to run %s: it writes fake logins under HOME (%s). Run it in a sandbox: tests/sandbox.sh python3 %s (or tests/run-unit.sh <name>)" % (_s.argv[0], _h, _s.argv[0]))
import os
import subprocess
import sys
import tempfile
from importlib.machinery import SourceFileLoader
from pathlib import Path

T = tempfile.mkdtemp(prefix="crash-")
HERE = Path(__file__).resolve().parent.parent
os.environ.update(OPQ_DB=f"{T}/q.db", OPQ_STATE=f"{T}/state", OPQ_CONFIG=f"{T}/config", OPQ_DATA=T, OPQ_NO_KICK="1")
for k in ("OPQ_ROLE", "OPQ_TASK", "OPQ_SESSION", "OPQ_UNATTENDED"):
    os.environ.pop(k, None)
Path(T, "second").mkdir()
Path(T, "config").write_text(f"ACCOUNTS=second={T}/second\nGODFATHER_ACCOUNT=second\nCLAUDE_BIN={T}/fake-claude\n")
sys.path.insert(0, str(HERE))
sys.argv = ["q-dispatch"]
import opq  # noqa: E402

fails = 0


def check(name, got, want):
    global fails
    if got != want:
        fails += 1
        print(f"FAIL {name}: got {got!r}, want {want!r}")


con = opq.db()
qd = SourceFileLoader("qdispatch", str(HERE / "q-dispatch")).load_module()
UP = {}
opq.open_sessions = lambda: dict(UP)
opq.claude_in = lambda name: None
qd.log = lambda msg: None
qd.pane_tail = lambda name: ""
CFG = {**opq.config()}


def add(i, attempts, started_ago=600, status="running"):
    t = opq.now() - 7200
    con.execute("INSERT INTO tasks(id, title, status, stake, hands, size, created_at, updated_at, session, session_account, "
                "attempts, started_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (i, f"task {i}", status, "build", "solo", "S", t, t, f"q{i}-x", "second", attempts, opq.now() - started_ago))


def die(i):
    qd.tend_sessions(con, CFG, {})
    return opq.get_task(con, i)


# resumed twice already (attempts = 3), now dies once: requeued, not parked
add(1, attempts=3)
t = die(1)
check("one death after two resumes is requeued", (t["status"], t["resume_prompt"] is not None), ("ready", True))
# three deaths in a row park it
for n in (2, 3):
    opq.update(con, 1, status="running", session="q1-x", started_at=opq.now() - 600)
    t = die(1)
    check(f"death {n} in a row", t["status"], "ready" if n < 3 else "parked")
check("parked with the number of deaths", "3 times" in (t["park_reason"] or ""), True)

# a death after a long run starts the count over
add(2, attempts=1)
for _ in range(2):
    opq.update(con, 2, status="running", session="q2-x", started_at=opq.now() - 600)
    die(2)
opq.update(con, 2, status="running", session="q2-x", started_at=opq.now() - 2 * 3600)
t = die(2)
check("a death after a 2 h run isn't the third", t["status"], "ready")
check("…and starts the count at 1", opq.kv_get(con, "deaths:2").split(":")[0], "1")

# a step written after the last death starts the count over
add(5, attempts=0)
for _ in range(2):
    opq.update(con, 5, status="running", session="q5-x", started_at=opq.now() - 600)
    die(5)
opq.event(con, 5, "step", '{"title": "Did a thing"}', "worker")
opq.update(con, 5, status="running", session="q5-x", started_at=opq.now() - 600)
t = die(5)
check("a step since the last death: the next death is the first", t["status"], "ready")
check("…count at 1", opq.kv_get(con, "deaths:5").split(":")[0], "1")

# an old count is forgotten
add(3, attempts=0)
opq.kv_set(con, "deaths:3", f"2:{opq.now() - 7 * 3600}")
t = die(3)
check("two deaths 7 h ago don't count", t["status"], "ready")

# a start that fails: own count, not attempts
add(4, attempts=2, status="ready")
opq.update(con, 4, session=None, session_account=None)
RC = {"code": 1}
qd.rc = lambda cmd, account=None, extra_env=None, timeout=180: subprocess.CompletedProcess(cmd, RC["code"], "", "boom")
qd.kill_session = lambda name: None
for n in (1, 2):
    qd.launch(con, CFG, opq.get_task(con, 4), "second")
    check(f"failed start {n} doesn't park a task resumed twice", opq.get_task(con, 4)["status"], "ready")
qd.launch(con, CFG, opq.get_task(con, 4), "second")
check("the third failed start parks", opq.get_task(con, 4)["status"], "parked")
check("…naming the start", "Couldn't start a session 3 times" in (opq.get_task(con, 4)["park_reason"] or ""), True)

print("crash counter ok" if not fails else f"{fails} FAILED")
sys.exit(1 if fails else 0)
