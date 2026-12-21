#!/usr/bin/env python3
"""scene_sample.py — fill a throwaway queue (OPQ_DB …) with a queue like a busy day's, for the scene (#136): tasks in
every lane at every priority and size, two running on accounts' sessions, two waiting on you with their sessions, a lane
with more P1 work than its band holds, and finished work on all three piles. Task titles are generic. Used by
scene_2d_ui.mjs, view_default_ui.mjs and for screenshots.

    OPQ_DB=… OPQ_CONFIG=… OPQ_DATA=… python3 tests/scene_sample.py"""
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
import opq  # noqa: E402

con = opq.db()
NOW = time.time()
# (status, priority, size, account of its session or None) — the open tasks, in lanes
OPEN = [
    ("inbox", 1, "M", None), ("inbox", 1, "S", None), ("inbox", 2, "M", None), ("inbox", 2, "L", None), ("inbox", 3, "S", None),
    ("planning", 1, "L", "second"),
    ("plan_ready", 1, "M", None), ("plan_ready", 3, "S", None), ("plan_ready", 3, "M", None),
    ("ready", 0, "M", None), ("ready", 0, "S", None), ("ready", 1, "L", None), ("ready", 1, "M", None), ("ready", 2, "S", None),
    ("running", 1, "L", "main"),
    ("parked", 0, "M", "main"), ("parked", 1, "M", "main"), ("parked", 1, "S", "main"), ("parked", 1, "L", "main"), ("parked", 1, "M", "main"),
    ("parked", 3, "S", "second"),
]
ws = opq.default_workspace(con)


def add(title, status, prio=2, size="M", acct=None, at=None):
    t = at or NOW
    cur = con.execute("INSERT INTO tasks(title, body, status, stake, hands, size, account, workspace, source, now_flag, created_at, updated_at, prio,"
                      " session, session_account, park_reason, plan_summary, finished_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                      (title, title, status, "build", "solo", size, acct, ws["id"] if ws else None, "operator", 0, t, t, prio,
                       f"q-sample-{title[-3:]}" if acct else None, acct, "Which of two ways?" if status == "parked" else None,
                       "What: a plan to approve." if status == "plan_ready" else None, t if status == "done" else None))
    return cur.lastrowid


ids = [add(f"Sample task {i + 1}: {st.replace('_', ' ')}", st, prio, size, acct) for i, (st, prio, size, acct) in enumerate(OPEN)]
# finished work: 12 today, 20 over the past 7 days, 30 earlier
for n, ago in ((12, 3600), (20, 3 * 86400), (30, 20 * 86400)):
    for j in range(n):
        add(f"Finished sample {j + 1}", "done", at=NOW - ago - j * 60)
con.commit()
print(" ".join(map(str, ids)))
