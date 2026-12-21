#!/usr/bin/env python3
"""#316: effort per role. The four settings and their defaults, the check on them, a task's own effort (q set N effort=),
and what the dispatcher puts on rc-new's command line (and nothing when rc-new is too old to know the flag).
Run: tests/sandbox.sh python3 tests/test_effort.py"""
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

T = tempfile.mkdtemp()
os.environ.update(OPQ_DB=f"{T}/q.db", OPQ_STATE=f"{T}/state", OPQ_CONFIG=f"{T}/config", OPQ_DATA=T, OPQ_NO_KICK="1")
for k in ("OPQ_ROLE", "OPQ_TASK", "OPQ_SESSION", "OPQ_UNATTENDED"):
    os.environ.pop(k, None)
HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
sys.argv = ["q-dispatch"]
import opq  # noqa: E402

qd = SourceFileLoader("qdispatch316", str(HERE / "q-dispatch")).load_module()
fails = 0


def check(name, got, want=True):
    global fails
    if got != want:
        fails += 1
        print(f"FAIL {name}: got {got!r}, want {want!r}")


def q(*args):
    return subprocess.run([sys.executable, str(HERE / "q"), *args], capture_output=True, text=True)


cfg = opq.config()
check("defaults", [opq.DEFAULTS[k] for k in ("PLANNER_EFFORT", "WORKER_EFFORT", "BACKOFFICE_EFFORT", "PUBLISHER_EFFORT")],
      ["high", "high", "medium", "low"])
check("no Varys effort setting", "GODFATHER_EFFORT" in opq.DEFAULTS, False)
check("effort_for: role defaults", [opq.effort_for(cfg, r) for r in ("planner", "worker", "backoffice", "publisher")],
      ["high", "high", "medium", "low"])
check("effort_for: the setting", opq.effort_for({"WORKER_EFFORT": "MAX"}, "worker"), "max")
check("effort_for: a bad word falls back to the default", opq.effort_for({"BACKOFFICE_EFFORT": "loud; rm"}, "backoffice"), "medium")

# settings: checked, listed in the registry
for v in ("low", "medium", "high", "xhigh", "max"):
    check(f"valid {v}", opq.validate_settings({"WORKER_EFFORT": v}, cfg), {})
check("invalid refused", "WORKER_EFFORT" in opq.validate_settings({"WORKER_EFFORT": "ultra"}, cfg))
view = opq.settings_view()
keys = {k for g in view["groups"] for r in g["rows"] for k in r.get("keys", [])} if isinstance(view, dict) and "groups" in view else str(view)
for k in ("PLANNER_EFFORT", "WORKER_EFFORT", "BACKOFFICE_EFFORT", "PUBLISHER_EFFORT"):
    check(f"{k} shown in settings", k in keys)
r = q("settings", "WORKER_EFFORT=xhigh")
check("q settings sets it", r.returncode == 0 and opq.config()["WORKER_EFFORT"] == "xhigh")
cfg = opq.config()

# per task
con = opq.db()
r = q("add", "--go", "an effort task")
tid = int(con.execute("SELECT MAX(id) FROM tasks").fetchone()[0])
t = opq.get_task(con, tid)
check("a task has no effort of its own", opq.effort_for(cfg, "worker", t), "xhigh")
r = q("set", str(tid), "effort=max")
check("q set effort", r.returncode == 0 and opq.get_task(con, tid)["effort"] == "max")
check("the task's effort beats the worker line", opq.effort_for(cfg, "worker", opq.get_task(con, tid)), "max")
check("… and the planner's", opq.effort_for(cfg, "planner", opq.get_task(con, tid)), "max")
check("… but not the back office's", opq.effort_for(cfg, "backoffice", opq.get_task(con, tid)), "medium")
r = q("set", str(tid), "effort=loud")
check("q set refuses a bad effort", r.returncode != 0 and opq.get_task(con, tid)["effort"] == "max")
r = q("set", str(tid), "effort=")
check("empty clears it", r.returncode == 0 and not opq.get_task(con, tid)["effort"])

# the launch command
seen = []
qd.rc = lambda cmd, account=None, extra_env=None, timeout=180: seen.append(cmd) or subprocess.CompletedProcess(cmd, 1, "", "stop")
qd.log = lambda m: None
qd.kill_session = lambda n: None
opq.open_sessions = lambda: set()
for known, want in ((True, ["--effort", "max"]), (False, None)):
    qd._EFFORT_OK[:] = [known]
    seen.clear()
    q("set", str(tid), "effort=max")
    qd.launch(con, cfg, opq.get_task(con, tid), "main")
    cmd = seen[0]
    check(f"worker launch, rc-new knows --effort={known}", cmd[cmd.index("--effort"):cmd.index("--effort") + 2] if "--effort" in cmd else None, want)
qd._EFFORT_OK[:] = [True]
con.execute("UPDATE tasks SET status='inbox', effort=NULL WHERE id=?", (tid,))
seen.clear()
qd.launch(con, cfg, opq.get_task(con, tid), "main")
cmd = seen[0]
check("planner launch uses PLANNER_EFFORT", cmd[cmd.index("--effort") + 1], "high")

print("effort: FAIL" if fails else "effort: ok (defaults, validation, settings rows, q set, launch flag, old rc-new)")
sys.exit(1 if fails else 0)
