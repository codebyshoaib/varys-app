#!/usr/bin/env python3
"""A waiting task wakes on a condition (GF-22): a time ("in 5 hours", "10 pm on Thursday") or a
Slack message from a named person about the task. On hold, either one puts it back in the queue. Parked
(waiting on the operator), a Slack message resumes it with the message handed over, since that's what it
was waiting for; a time only reminds the operator, since the decision is theirs. The queue's 3-minute tick
fires times and expires Slack watches after 7 days; Varys does the Slack check (it alone can read the
operator's Slack), asked at most every 15 minutes, and reports with `q woke` or `q wake --checked`.
Against a throwaway queue, the clock passed in. Run: tests/sandbox.sh python3 tests/test_wake.py"""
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

T = Path(tempfile.mkdtemp())
os.environ.update(OPQ_DB=f"{T}/q.db", OPQ_STATE=f"{T}/state", OPQ_CONFIG=f"{T}/config", OPQ_DATA=str(T), OPQ_NO_KICK="1")
os.environ.pop("OPQ_ROLE", None); os.environ.pop("OPQ_TASK", None)
Path(f"{T}/config").write_text(f"ACCOUNTS=main={T}/main,second={T}/second\nGODFATHER_ACCOUNT=main\n")
HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
sys.argv = ["q-dispatch"]
import opq  # noqa: E402

fails = 0


def check(name, ok, got=None):
    global fails
    if not ok:
        fails += 1
        print(f"FAIL {name}" + (f": got {got!r}" if got is not None else ""))


def q(*args):
    return subprocess.run([sys.executable, str(HERE / "q"), *args], env=dict(os.environ), capture_output=True, text=True)


NOW = time.time()
con = opq.db()
for tid, title, status in ((1, "Report layout", "parked"), (2, "Layout gap", "inbox"), (3, "Running one", "running"),
                           (4, "Held one", "ready"), (5, "Parked for a reminder", "parked"), (6, "Answered meanwhile", "parked")):
    con.execute("INSERT INTO tasks(id, title, body, status, park_reason, created_at, updated_at) VALUES (?,?,?,?,?,?,?)",
                (tid, title, f"{title} body", status, "PARK-REASON: test it on sandbox, then say promote or fix" if status == "parked" else None, NOW, NOW))
con.execute("UPDATE tasks SET held=1 WHERE id=4")
con.commit()
wake = lambda tid: json.loads(opq.get_task(con, tid)["wake"] or "null")

# ── setting a condition ──────────────────────────────────────────────────────────────────────────
r = q("wake", "1", "--slack-from", "Sam", "--about", "her sandbox test of the report layout")
w = wake(1)
check("a Slack watch on a parked task is set", r.returncode == 0 and w and w["slack"]["from"] == "Sam" and "sandbox test" in w["slack"]["about"], (r.stderr, w))
check("… it watches for 7 days", w and abs(w["slack"]["until"] - (NOW + 7 * 86400)) < 120, w)
check("… and says what happens when it fires", "resumes" in r.stdout and "Sam" in r.stdout, r.stdout)
check("a Slack watch needs what it's about (so Varys can judge)", q("wake", "1", "--slack-from", "Sam").returncode != 0)

r = q("wake", "2", "--in", "5h")
w2, t2 = wake(2), opq.get_task(con, 2)
check("in 5 hours", r.returncode == 0 and w2 and abs(w2["at"] - (NOW + 5 * 3600)) < 120, (r.stderr, w2))
check("a task not yet held is held until then", t2["held"] == 1, t2["held"])
check("… and the output says so", "on hold until" in r.stdout, r.stdout)
check("1d3h and 90m are understood", abs(opq.parse_wake_time("1d3h", None, NOW) - (NOW + 27 * 3600)) < 1 and abs(opq.parse_wake_time("90m", None, NOW) - (NOW + 5400)) < 1)
day_after = time.localtime(NOW + 2 * 86400)
iso = time.strftime("%Y-%m-%d 22:00", day_after)
check("a date and a time", abs(opq.parse_wake_time(None, iso, NOW) - time.mktime(time.strptime(iso, "%Y-%m-%d %H:%M"))) < 1)
hm = time.strftime("%H:%M", time.localtime(NOW - 3600))
check("a time already past today means tomorrow", 0 < opq.parse_wake_time(None, hm, NOW) - NOW <= 86400, opq.parse_wake_time(None, hm, NOW) - NOW)
for bad in ("yesterday", "2020-01-01 10:00", "25:00"):
    try:
        opq.parse_wake_time(None, bad, NOW); check(f"{bad!r} is refused", False)
    except ValueError:
        pass
check("a running task can't wait for a condition", q("wake", "3", "--in", "1h").returncode != 0)
check("both a time and a Slack watch can be set: whichever comes first",
      q("wake", "4", "--at", iso, "--slack-from", "Alex", "--about", "the staging check").returncode == 0 and wake(4)["at"] and wake(4)["slack"])
txt = opq.wake_text(wake(4))
check("it reads plainly", "22:00" in txt and "Alex" in txt and "staging check" in txt, txt)
check("q wake <id> shows it", "Alex" in q("wake", "4").stdout)

# ── the tick: times fire, watches expire ─────────────────────────────────────────────────────────
told, msgs = [], []
fired = opq.fire_wakes(con, now=NOW + 5 * 3600 + 60, tell=lambda text: told.append(text) or True)
t2 = opq.get_task(con, 2)
check("the time comes: a held task is back in the queue", t2["held"] == 0 and wake(2) is None, (t2["held"], wake(2)))
ev = con.execute("SELECT text FROM events WHERE task_id=2 AND kind='woke'").fetchone()
check("… with a line saying so", ev and "time" in ev["text"], ev and ev["text"])
check("nothing else fired early", wake(4) and wake(1), (wake(4), wake(1)))

q("wake", "5", "--in", "2h")
fired = opq.fire_wakes(con, now=NOW + 2 * 3600 + 60, tell=lambda text: told.append(text) or True)
t5 = opq.get_task(con, 5)
check("a parked task's time only reminds you", t5["status"] == "parked" and told and "Parked for a reminder" in told[-1] and "PARK-REASON" in told[-1], (t5["status"], told))
check("… once", wake(5) is None, wake(5))
q("wake", "5", "--in", "2h")
told.clear()
opq.fire_wakes(con, now=NOW + 2 * 3600 + 60, tell=lambda text: False)
m = con.execute("SELECT * FROM messages WHERE text LIKE '%Parked for a reminder%'").fetchone()
check("if the Slack DM fails, Varys is asked to pass the reminder on", m is not None)

q("wake", "6", "--slack-from", "Jordan", "--about", "the login bug")
con.execute("UPDATE tasks SET status='ready', resume_prompt='answered by hand' WHERE id=6"); con.commit()
opq.fire_wakes(con, now=NOW + 60, tell=lambda text: True)
check("a task that stopped waiting (answered by hand) drops its condition", wake(6) is None, wake(6))

# ── the Slack check: Varys, at most every 15 minutes ─────────────────────────────────────────
q("wake", "1", "--slack-from", "Sam", "--about", "her sandbox test of the report layout")
due = [x[0]["id"] for x in opq.slack_checks_due(con, now=NOW + 60)]
check("a new watch is due a check", 1 in due and 4 in due, due)
opq.mark_asked(con, 1, now=NOW + 60)
check("asked: not again within the check interval", 1 not in [x[0]["id"] for x in opq.slack_checks_due(con, now=NOW + opq.SLACK_CHECK_EVERY - 300)])
check("… due again after the interval", 1 in [x[0]["id"] for x in opq.slack_checks_due(con, now=NOW + 60 + opq.SLACK_CHECK_EVERY + 1)])
r = q("wake", "1", "--checked")
check("Varys reports a check that found nothing", r.returncode == 0 and wake(1).get("checked_at"), (r.stderr, wake(1)))

qd = SourceFileLoader("qdispatch", str(HERE / "q-dispatch")).load_module()
typed = []
qd.type_message = lambda session, text: typed.append(text)
qd.log = lambda msg: None
con.execute("UPDATE tasks SET wake=json_set(wake, '$.asked_at', NULL)"); con.commit()
qd.poke_godfather(con, {"status": "idle", "updated_at": 0, "name": "varys"}, "present")
# #62: the check is the back office's, out of the operator's chat; nothing about it is typed into Varys
back = [m["text"] for m in opq.back_open(con) if m["kind"] == "slack-watch" and m["task_id"] == 1]
poke = back[-1] if back else ""
check("the back office's item asks for the Slack check, with who, what about and since when",
      "slack watch #1" in poke and "Sam" in poke and "sandbox test" in poke and "q woke 1" in poke and "q wake 1 --checked" in poke, poke)
check("… and nothing about it is typed into Varys", not any("slack watch" in x for x in typed), typed)
typed.clear()
qd.poke_godfather(con, {"status": "idle", "updated_at": 0, "name": "varys"}, "present")
check("… and doesn't ask again on the next tick", len([m for m in opq.back_open(con) if m["kind"] == "slack-watch" and m["task_id"] == 1]), 1)

# ── the message comes ────────────────────────────────────────────────────────────────────────────
r = q("woke", "1", "--slack", "Tested on sandbox: notes and report look right, promote it", "--link", "https://example.slack.com/archives/D1/p1")
t1 = opq.get_task(con, 1)
check("Sam's message resumes the parked task", r.returncode == 0 and t1["status"] == "ready", (r.stderr, t1["status"]))
check("… handing her words over", "Sam" in (t1["resume_prompt"] or "") and "promote it" in t1["resume_prompt"] and "slack.com" in t1["resume_prompt"], t1["resume_prompt"])
check("… and the watch is done", wake(1) is None, wake(1))
r = q("woke", "4", "--slack", "Staging looks fine")
t4 = opq.get_task(con, 4)
check("on a held task, the message releases it", r.returncode == 0 and t4["held"] == 0 and wake(4) is None, (r.stderr, t4["held"]))
check("… and its words reach whoever picks it up", "Staging looks fine" in t4["body"], t4["body"][-200:])
check("q woke on a task with no watch is refused", q("woke", "3", "--slack", "x").returncode != 0)

# ── clearing, the timeline, the dashboard ────────────────────────────────────────────────────────
q("wake", "2", "--in", "3h")
check("q wake --clear removes it", q("wake", "2", "--clear").returncode == 0 and wake(2) is None)
titles = [x["title"] for x in opq.task_timeline(con, 1)["entries"]] + [x["title"] for x in opq.task_timeline(con, 2)["entries"]]
check("the timeline shows setting, firing and clearing", all(s in titles for s in ("You set a wake-up", "Woke up: Sam wrote", "Woke up: the time came", "You cleared the wake-up")), titles)
cmd = (HERE / "backoffice-brief.md").read_text()  # #62: the back office does the check now
check("the back office's guide covers the wording, the check and q woke",
      "q wake" in cmd and "slack watch #N" in cmd and "q woke" in cmd and "--checked" in cmd, None)
ui = (HERE / "godfather-ui").read_text()
check("the dashboard sends the condition with each task and can clear it", '"wake"' in ui and "wake_text" in ui and '"unwake"' in ui)

# ── a watch that never hears back ───────────────────────────────────────────────────────────────
con.execute("INSERT INTO tasks(id, title, body, status, park_reason, created_at, updated_at) VALUES (7, 'Quiet one', 'b', 'parked', 'why', ?, ?)", (NOW, NOW))
con.commit()
q("wake", "7", "--slack-from", "Sam", "--about", "the quiz")
opq.fire_wakes(con, now=NOW + 8 * 86400, tell=lambda text: True)
check("a Slack watch stops after 7 days", wake(7) is None, wake(7))
ev = con.execute("SELECT text FROM events WHERE task_id=7 AND kind='wake-expired'").fetchone()
check("… with a line saying so", ev and "Sam" in ev["text"], ev and ev["text"])
check("… and Varys hears it, to tell you", con.execute("SELECT 1 FROM messages WHERE text LIKE '%#7%' AND text LIKE '%Slack%'").fetchone() is not None)
check("… while the task stays parked", opq.get_task(con, 7)["status"] == "parked")

print("wake ok" if not fails else f"{fails} failure(s)")
sys.exit(1 if fails else 0)
