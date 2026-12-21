#!/usr/bin/env python3
"""#276: a throwaway queue's running lists, as the mockups drew them: five open lists and an archived one, items in every
state (open, a task followed live, waiting on the operator or on someone else, decided, done, dropped), full texts and
histories. Every name and item is made up. Not a test itself: lists_ui.mjs and the screenshots use it.

  OPQ_DB=… OPQ_STATE=… OPQ_CONFIG=… OPQ_DATA=… python3 tests/lists_sample.py      prints the task ids it made, as JSON"""
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.argv = ["q-dispatch"]
import opq  # noqa: E402
import opq_lists as L  # noqa: E402

con = opq.db()
now = time.time()
D = 86400
t0 = now - 2 * D  # "Tuesday"


def task(title, status, **kw):
    return con.execute("INSERT INTO tasks(title, body, status, created_at, updated_at, size, prio, started_at, finished_at) VALUES (?,?,?,?,?,?,?,?,?)",
                       (title, title, status, t0, now - 600, "M", 2, kw.get("started"), kw.get("finished"))).lastrowid


running = task("Lesson-plan link opens the plan offline", "running", started=now - 3000)
ready = task("Show message bookings in the portal", "plan_ready")
inbox = task("Trainer report names the discussed area", "inbox")

GF = "godfather"
tue = L.new_list(con, "Issues from Tuesday's talk", about="Your list from Tuesday's talk; collect first, tasks only when you say go.",
                 slug="tuesday", who=GF)
con.execute("UPDATE lists SET created_at=? WHERE id=?", (t0 + 14 * 3600 + 55 * 60, tue["id"]))
ITEMS = [  # (text, who, minutes after 14:00, source, status, extra)
    ("Lesson-plan download link only opens online", "the field lead", 50, "support sheet", "task", {"task_id": running}),
    ("Visits booked by message should show in the portal too", "you", 55, "chat", "task", {"task_id": ready}),
    ("Raise the photo limit in the review flow; pick several photos at once", "you", 57, "chat", "open", {}),
    ("Daily brief may count one visit on two days (recorded day 1, form day 2)", "you", 60, "chat", "open",
     {"detail": "A visitor records and submits on day 1 but fills the observation form on day 2; the brief seems to count that visit on "
                "both days. Not confirmed: investigate first. Your message stopped at \"So for some reason\"."}),
    ("Pre-mark the strengths in the review form, as the area to work on is", "you", 63, "chat", "open", {}),
    ("Report should name what the trainer discussed, not the suggestion in the notes", "the field lead", 140, "Slack DM", "task",
     {"task_id": inbox, "detail": "Often the report names the area suggested in the visit notes instead of the one the trainer actually discussed "
                                  "with the teacher. The report should follow the discussion."}),
    ("Plan fidelity by plan quality (good plans vs weak ones)", "you", 150, "chat", "waiting", {"waiting_on": "you + data lead"}),
    ("Study: does a natural review score lower than a scripted one?", "you", 160, "chat", "open", {}),
    ("A report format without scores; A/B it against today's", "the training lead", 165, "chat", "waiting", {"waiting_on": "training lead"}),
    ("Fill the visits sheet a trainer shared", "you", 165, "Slack DM", "waiting", {"waiting_on": "you"}),
    ("When the new rubric goes live for the daily assistant", "you", 170, "chat", "open", {}),
    ("Pilot QA before the start", "you", 175, "chat", "done", {}),
    ("A trainer says three reviews a day is too many: try it first", "you", 180, "chat", "waiting", {"waiting_on": "a trainer"}),
    ("Comments on the observer manual: resolve them going forward", "you", 185, "chat", "open", {}),
    ("Get through every reported sheet row", "you", 190, "chat", "done", {}),
    ("Lesson plans mandatory in the brief?", "you", 195, "chat", "waiting", {"waiting_on": "you"}),
    ("Check the brief's numbers with the data lead", "you", 205, "chat", "waiting", {"waiting_on": "data lead"}),
    ("Plan fidelity inside the report or apart?", "you", 420, "chat", "waiting", {"waiting_on": "you"}),
    ("A gold-standard review to calibrate against", "you", 420, "chat", "waiting", {"waiting_on": "the training lead"}),
    ("Why these eight review behaviours?", "you", 420, "chat", "decided", {"decided": "keep them; write the reasons into the guide"}),
    ("Report rescue sweeps time out about a third of runs", "a worker", 600, "task:272", "open", {}),
    ("Overnight message sends doubled for some teachers", "a worker", 600, "task:272", "dropped", {}),
    ("Form says \"reason or level missing\" too often", "a worker", 600, "task:272", "done", {}),
]
for i, (text, who, mins, src, st, x) in enumerate(ITEMS, 1):
    it = L.add_item(con, tue, text, who=who, said_at=t0 + 14 * 3600 + mins * 60, source=src, detail=x.get("detail"), actor=GF,
                    at=t0 + 14 * 3600 + mins * 60 + 30)
    if st == "task":
        L.link(con, tue, it["n"], x["task_id"], who=GF)
    elif st == "waiting":
        L.wait(con, tue, it["n"], x["waiting_on"], who=GF)
    elif st == "decided":
        L.decide(con, tue, it["n"], x["decided"], who="operator")
    elif st in ("done", "dropped"):
        L.set_status(con, tue, [it["n"]], "tick" if st == "done" else "drop", who="operator" if st == "done" else GF)
L.event(con, tue["id"], con.execute("SELECT id FROM list_items WHERE list_id=? AND n=4", (tue["id"],)).fetchone()[0], "note",
        "proposed: investigate, P1 (no answer yet)", who=GF, at=now - D + 3600)

sup = L.new_list(con, "Support sheet issues", about="The rows the support team reported, and telling them when they're fixed.", slug="support", who=GF)
for text, st, x in (("Batch 1: four simple fixes", "done", {}), ("The next ten rows, recent first", "task", {"task_id": running}),
                    ("Tell the reporters the rows are fixed", "waiting", {"waiting_on": "you"}), ("Two new rows since Monday", "open", {})):
    it = L.add_item(con, sup, text, source="support sheet", actor=GF)
    if st == "task":
        L.link(con, sup, it["n"], x["task_id"], who=GF)
    elif st == "waiting":
        L.wait(con, sup, it["n"], x["waiting_on"], who=GF)
    elif st == "done":
        L.set_status(con, sup, [it["n"]], "tick", who=GF)

brief = L.new_list(con, "Daily brief updates", slug="brief", who=GF)
for text in ("Possible double count: recorded day 1, form day 2", "Lesson plans mandatory in the brief", "Numbers check with the data lead"):
    L.add_item(con, brief, text, who="you", source="chat", actor=GF)
L.wait(con, brief, 3, "data lead", who=GF)

queue = L.new_list(con, "Queue reshuffle", about="Proposal 25 Nov 10:58, no answer yet.", slug="reshuffle", who=GF)
L.add_item(con, queue, "Close the five that shipped or folded into others", source="chat", actor=GF)
L.add_item(con, queue, "Keep the rest, in the proposed order", source="chat", actor=GF)

fol = L.new_list(con, "Today's follow-ups", slug="follow-ups", who=GF)
for text in ("Teachers got 78 \"please try again\" messages during the outage: a follow-up?", "Confirm the pick rule (lowest level first)",
             "Send the trainer's draft from its report", "An early warning before the model key's limit", "Resume the paused Slack watch after the reset",
             "Phone test of the in-app recorder"):
    L.add_item(con, fol, text, who="you", source="chat", actor=GF)
L.wait(con, fol, 1, "you", who=GF)
L.wait(con, fol, 3, "you", who=GF)
L.set_status(con, fol, [6], "tick", who="operator")

# #313: one nested list: two parents, sub-items, one sub-sub-item (made up)
plat = L.new_list(con, "Platform clean-up", about="A project of projects: each part with the steps under it.", slug="platform", who=GF)
P = {}
for key, text, under, st in (("sync", "Sync reliability", None, "open"), ("retry", "Retry on timeout", "sync", "done"), ("alert", "Alert when a sweep stalls", "sync", "open"),
                             ("night", "Nightly report", "sync", "open"), ("fails", "Include failures in it", "night", "open"),
                             ("fast", "Faster pages", None, "open"), ("img", "Compress images", "fast", "open"), ("cache", "Cache the list view", "fast", "open")):
    it = L.add_item(con, plat, text, who="you", source="chat", actor=GF, under=P[under]["n"] if under else None)
    P[key] = it
    if st == "done":
        L.set_status(con, plat, [it["n"]], "tick", who="operator")

old = L.new_list(con, "Launch checklist (Oct)", slug="launch", who=GF)
for i in range(14):
    L.add_item(con, old, f"Launch step {i + 1}", source="chat", actor=GF)
L.set_status(con, old, list(range(1, 15)), "tick", who="operator")
L.archive(con, old, who=GF)
con.execute("UPDATE lists SET created_at=?, archived_at=? WHERE id=?", (now - 30 * D, now - 23 * D, old["id"]))
print(json.dumps({"running": running, "ready": ready, "inbox": inbox}))
