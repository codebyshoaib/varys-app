#!/usr/bin/env python3
"""#38: a throwaway queue with goals on it, for v_climb_ui.mjs and the screenshots. Every goal and step is made up.
CLIMB_EMPTY=1: no goals, only a plain list."""
import datetime as dt
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.argv = ["q-dispatch"]
import opq  # noqa: E402
import opq_lists as L  # noqa: E402

con = opq.db()
GF = "godfather"
day = lambda n: (dt.date.today() + dt.timedelta(days=n)).isoformat()  # noqa: E731
p = L.new_list(con, "Errands", about="Small things, any order.", who=GF)
for t in ("Return the library books", "Buy printer paper"):
    L.add_item(con, p, t, who="you", actor=GF)
if not os.environ.get("CLIMB_EMPTY"):
    GOALS = [  # (goal, end, [(step, day, milestone, done)])
        ("Spring fair", 4, [("Print the stall sign", -1, 0, 1), ("Trial run, timed", -1, 0, 1), ("Price list", 0, 0, 0),
                           ("Trial runs done", 1, 1, 0), ("List what is missing", 2, 0, 0), ("Pack the bag", 3, 1, 0), ("Open the stall", 4, 0, 0)]),
        ("Garden plot form", 23, [("Shortlist the plots", -2, 0, 1), ("Ask for the neighbour's letter", -1, 0, 0), ("Scan the papers", 3, 0, 0),
                                  ("Papers in hand", 6, 1, 0), ("Draft the letter", 13, 0, 0), ("Submit it", 23, 0, 0)]),
        ("Back to running", 52, [("First easy run", 1, 0, 0), ("Four runs in a week", 11, 1, 0), ("Run 5 km", 52, 0, 0)]),
        ("Case study posted", None, [("Pick the story", None, 0, 0), ("Write the draft", None, 1, 0), ("Post it", None, 0, 0)]),
    ]
    for g, end, steps in GOALS:
        it = L.add_goal(con, g, due=day(end) if end is not None else None, who="you", actor=GF)
        for t, d, m, done in steps:
            s = L.add_item(con, "goals", t, who="you", actor=GF, under=it["n"], due=day(d) if d is not None else None, milestone=bool(m))
            if done:
                L.set_status(con, "goals", [s["n"]], "tick", who="operator")
if os.environ.get("CLIMB_TASKS"):  # a Docket that isn't empty, for the pictures
    now = opq.now()
    for title, st in (("Fix the export button", "running"), ("Translate the help page", "ready"), ("Tidy the old branches", "ready"), ("Weekly numbers", "done")):
        con.execute("INSERT INTO tasks(title, body, status, created_at, updated_at, started_at, finished_at, size, prio, progress) VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (title, title, st, now - 9000, now - 600, now - 3000, now - 700 if st == "done" else None, "M", 2, "Wrote the failing test" if st == "running" else None))
