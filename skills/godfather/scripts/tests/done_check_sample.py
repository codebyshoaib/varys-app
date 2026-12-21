#!/usr/bin/env python3
"""#374: a throwaway queue for the Done? screens, written through q itself (so every card passed its caps).

  python3 tests/done_check_sample.py       with OPQ_DB / OPQ_DATA / OPQ_CONFIG … set to a throwaway queue

Sample data only. Tasks, by number (workspace 1's stages: sandbox, staging, production):
  1  done_check: live on staging only; its production step was declined by Varys; a follow-up; checked by the back office
  2  done_check: on production, nothing left, checked
  3  plan_ready: a plan (its cube has no mark)
  4  running
  5  parked: a question
"""
import os
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
import opq  # noqa: E402

opq.db().close()  # the schema, before the first insert
ENV = {k: v for k, v in os.environ.items() if k not in ("OPQ_ROLE", "OPQ_TASK", "OPQ_SESSION", "OPQ_UNATTENDED")}


def q(*args, task=None, role="worker"):
    env = dict(ENV, **({"OPQ_ROLE": role, "OPQ_TASK": str(task), "OPQ_SESSION": f"q{task}-sample"} if task else ({"OPQ_ROLE": role} if role != "worker" else {})))
    r = subprocess.run([sys.executable, str(HERE / "q"), *args], capture_output=True, text=True, env=env)
    if r.returncode != 0:
        raise SystemExit(f"q {' '.join(args)}: {r.stderr.strip() or r.stdout.strip()}")
    return r


con = sqlite3.connect(os.environ["OPQ_DB"])
t0 = time.time() - 7200
for i, (title, status) in enumerate([("Lesson plan button on recording pages", "running"), ("Export the monthly report", "running"),
                                      ("Weekly usage chart", "plan_ready"), ("Flaky checkout test", "running"), ("Skip the retry?", "parked")], 1):
    con.execute("INSERT INTO tasks(id, title, body, status, stake, hands, size, created_at, updated_at, started_at, session, session_account) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", (i, title, title, status, "build", "solo", "M", t0, t0, t0, f"q{i}-sample" if status == "running" else None,
                                                      "main" if status == "running" else None))
con.execute("UPDATE tasks SET plan_summary='What: One chart of active users by region, each Monday\nWhy: asked for it' WHERE id=3")
con.execute("UPDATE tasks SET park_reason='Skip it on CI until fixed, or keep it blocking?', ask='Skip the retry?' WHERE id=5")
con.commit()
con.close()
q("ws", "set", "1", "--stages", "sandbox,staging,production", role="operator")

# #1: its production step is declined by Varys, then the worker finishes with what is true
q("need", "1", "Ships the button to production.", "--category", "production", "--ask", "Merge the button to production?", "--risk", "low",
  "--touches", "teachers on recording pages", "--yes", "the button goes live", "--undo", "revert the merge", "--cmd", "git push origin main", task=1)
con = sqlite3.connect(os.environ["OPQ_DB"])
nid = con.execute("SELECT id FROM needs WHERE task_id=1").fetchone()[0]
con.close()
q("decline", "--need", str(nid), "not this round", task=None, role="godfather")
q("done", "1", "--outcome", "The button is live on staging with its switch on; production waits", "--where", "sandbox", "--where", "staging",
  "--next", "Check on a real Android phone", "--evidence", "PR merged to staging", "--report", "Live on staging; the production step was declined, so it is not live there.", task=1)
q("ok", "1", "PR merged, deploy ok", task=None, role="backoffice")
q("done", "2", "--outcome", "The monthly report is a page; the export runs on the 1st", "--where", "sandbox", "--where", "staging", "--where", "production",
  "--evidence", "page opens, cron listed", task=2)
q("ok", "2", "page opens, cron listed", task=None, role="backoffice")
print("sample ready")
