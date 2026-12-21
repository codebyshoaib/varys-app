#!/usr/bin/env python3
"""#263 quick win 4: no false idle park while a worker waits on CI.

  - `q wait <minutes> <what>` (from the worker) stops the tick nudging or parking it while the time lasts
  - after the time it is nudged as before; `q wait 0` ends it at once; capped at 240 minutes
  - a launch (a resume) starts with no nudges used up and no wait left over

Run: tests/sandbox.sh python3 tests/test_worker_wait.py"""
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

T = tempfile.mkdtemp(prefix="wait-")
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


def q(*args, env=None):
    r = subprocess.run([sys.executable, str(HERE / "q"), *args], capture_output=True, text=True, env={**os.environ, **(env or {})})
    return r.returncode, (r.stdout + r.stderr).strip()


con = opq.db()
qd = SourceFileLoader("qdispatch", str(HERE / "q-dispatch")).load_module()
t0 = opq.now() - 7200
con.execute("INSERT INTO tasks(id, title, status, stake, hands, size, created_at, updated_at, session, session_account, "
            "attempts, started_at) VALUES (5,'ci task','running','build','solo','S',?,?,'q5-x','second',1,?)", (t0, t0, opq.now() - 3600))
IDLE = {"s": 20 * 60}
opq.open_sessions = lambda: {"q5-x": "1"}
opq.claude_in = lambda name: {"pid": 1, "status": "idle", "account": "second", "statusUpdatedAt": (opq.now() - IDLE["s"]) * 1000,
                              "updatedAt": (opq.now() - IDLE["s"]) * 1000}
opq.background_shells = lambda pid: []
typed = []
qd.type_message = lambda session, text: typed.append(text)
qd.log = lambda msg: None
qd.pane_tail = lambda name: ""
CFG = {**opq.config()}


def tick():
    typed.clear()
    qd.tend_sessions(con, CFG, {})
    return len(typed)


check("idle with no wait: nudged", tick(), 1)
check("the nudge names q wait", "q wait" in (typed[0] if typed else ""), True)

con.execute("UPDATE tasks SET nudged_at=NULL WHERE id=5")
opq.kv_set(con, "nudges:5", 0)
rc, out = q("wait", "30", "CI", "on", "PR", "7", env={"OPQ_TASK": "5", "OPQ_ROLE": "worker"})
check("q wait is accepted", rc, 0)
check("…and says what it will do", "waiting up to 30 min for CI on PR 7" in out, True)
check("idle but waiting: not nudged", tick(), 0)
check("…and not parked", opq.get_task(con, 5)["status"], "running")

opq.kv_set(con, "wait:5", f"{opq.now() - 5}|CI")
check("the wait ran out: nudged again", tick(), 1)

q("wait", "30", "CI", env={"OPQ_TASK": "5"})
q("wait", "0", env={"OPQ_TASK": "5"})
con.execute("UPDATE tasks SET nudged_at=NULL WHERE id=5")
check("q wait 0 ends it", tick(), 1)

rc, out = q("wait", "9999", "a very long deploy", env={"OPQ_TASK": "5"})
until = float(opq.kv_get(con, "wait:5").split("|")[0])
check("capped at 240 min", 239 * 60 < until - opq.now() <= 240 * 60 + 5, True)
rc, out = q("wait", "5")
check("no task: refused", rc != 0, True)

# a launch (resume) starts clean
opq.kv_set(con, "nudges:5", 3)
opq.update(con, 5, status="ready", session=None, session_account=None, resume_prompt="carry on")
qd.rc = lambda cmd, account=None, extra_env=None, timeout=180: subprocess.CompletedProcess(cmd, 0, "", "")
qd.launch(con, CFG, opq.get_task(con, 5), "second")
check("a launch clears the nudge count", opq.kv_get(con, "nudges:5"), "0")
check("…and the wait", opq.kv_get(con, "wait:5"), "")

print("worker wait ok" if not fails else f"{fails} FAILED")
sys.exit(1 if fails else 0)
