#!/usr/bin/env python3
"""home_sample.py — fill a throwaway queue (OPQ_DB …) with sample monitors for Home (#125): a week of hourly and daily
readings through the real engine (opq_monitor.run_once, sources faked), so every tile state is there: normal, high, red
(very high, two readings in a row), silent, learning, couldn't read, a draft, an inbox with new reports, and the
morning line. Invented numbers and roles only. Used by home_ui.mjs and for screenshots.

    OPQ_DB=… OPQ_CONFIG=… OPQ_DATA=… python3 tests/home_sample.py [--now <epoch>] [--sheet]"""
import json
import math
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import opq  # noqa: E402
import opq_monitor as mon  # noqa: E402

NOW = float(sys.argv[sys.argv.index("--now") + 1]) if "--now" in sys.argv else time.time()
NOW -= NOW % 3600 - 120  # a reading at :02 past the hour, like the tick's
con = opq.db()
VAL = {}
RUN = {"command": lambda ctx: VAL[ctx.m["id"]](ctx.at) if not isinstance(VAL[ctx.m["id"]], Exception) else (_ for _ in ()).throw(VAL[ctx.m["id"]])}


def mk(name, group, when, fn, days=8, rule=None, about=None, kind="number", unit=None, approve=True):
    m = mon.add(con, name, "command", "echo 1", group=group, when=when, rule=rule or {}, about=about, kind=kind, unit=unit)
    VAL[m["id"]] = fn
    if not approve:
        return m
    con.execute("UPDATE monitors SET status='on', approved_at=? WHERE id=?", (NOW - days * 86400, m["id"]))
    step = (m["every_min"] or 1440) * 60
    t = NOW - days * 86400 if m["every_min"] else NOW - days * 86400
    if not m["every_min"]:  # daily at 07:00
        t = mon._midnight(NOW - days * 86400) + 7 * 3600
    opq.now = lambda: t
    while t <= NOW:
        opq.now = lambda t=t: t
        mon.run_once(con, mon.get(con, m["id"]), at=t, runners=RUN, explain=lambda *a: None)
        t += step
    opq.now = lambda: NOW
    con.execute("UPDATE monitors SET next_at=? WHERE id=?", (mon.next_at(mon.get(con, m["id"]), NOW), m["id"]))
    return mon.get(con, m["id"])


def daily(base, spread, last=None):
    def f(t):
        if last is not None and t > NOW - 86400:
            return last
        d = int(t // 86400)
        return round(base + spread * math.sin(d * 1.7))
    return f


def hourly(base, amp, last=None, last_n=1):
    def f(t):
        if last is not None and t > NOW - last_n * 3600 + 60:
            return last
        hh = time.localtime(t).tm_hour
        day = int(t // 86400)
        return max(0, round(base + amp * math.sin((hh - 6) / 24 * 2 * math.pi) + (day % 3) * 2))
    return f


# Region A: messages went silent three hours ago (red), the dailies
def msgs_a(t):
    if t > NOW - 3 * 3600 - 1800:
        return 0
    hh = time.localtime(t).tm_hour
    return 0 if hh < 7 or hh > 21 else 40 + (hh % 5) * 9


mk("WhatsApp messages, last hour", "Region A", "every 1h", msgs_a, rule={"silent_h": 3, "silent_window": "08:00-20:00", "bad": "down"},
   about="messages from region A's users in the hour")
mk("Active teachers, yesterday", "Region A", "daily 07:00", daily(38, 5, 41), about="teachers who did anything in the app, yesterday")
mk("Lesson plans, yesterday", "Region A", "daily 07:00", daily(26, 4, 28))
mk("Observations, yesterday", "Region A", "daily 07:00", daily(18, 2, 9), rule={"bad": "down"})
mk("Video uploads, yesterday", "Region A", "daily 07:00", daily(2, 1, 3), days=3)
# Region B: all normal
mk("WhatsApp messages, last hour", "Region B", "every 1h", hourly(1200, 250), about="messages from region B's users in the hour")
mk("Active teachers, yesterday", "Region B", "daily 07:00", daily(1100, 60, 1106))
mk("Lesson plans, yesterday", "Region B", "daily 07:00", daily(800, 60, 812))
# The bot: errors normal, failed sends high, then very high twice (red)
mk("Errors, last hour", "Bot", "every 1h", hourly(22, 10), rule={"bad": "up", "floor": 40}, about="error-level log lines, both regions")
mk("Failed sends, last hour", "Bot", "every 1h", hourly(5, 2, 19), rule={"bad": "up"})
mk("5xx answers, last hour", "Bot", "every 1h", hourly(2, 1, 60, last_n=2), rule={"bad": "up", "floor": 10})
bad = mk("Signups, yesterday", "Bot", "daily 07:00", daily(30, 3), days=4)
VAL[bad["id"]] = mon.MonitorError("the database refused the key")
for i in range(2):
    mon.run_once(con, mon.get(con, bad["id"]), at=NOW - (1 - i) * 600, runners=RUN)
# a draft, tried once
dr = mk("Portal sign-ins, last hour", "Bot", "every 1h", hourly(60, 20), approve=False)
mon.run_once(con, dr, at=NOW, runners=RUN, try_=True)
# an inbox of reports
ROWS = [
    {"id": "nf-1", "created_at": NOW - 1500, "topic": "broken", "text": "When I tap Next on the lesson plan the page stays white.", "role": "Teacher · Region A"},
    {"id": "nf-2", "created_at": NOW - 4300, "topic": "idea", "text": "Can the quiz show the right answer after I finish? Call me on 0300 1234567",
     "role": "Teacher · Region B"},
    {"id": "nf-3", "created_at": NOW - 7900, "topic": "numbers", "text": "My school shows 14 teachers; we have 16.", "role": "Principal · Region B"},
    {"id": "nf-4", "created_at": NOW - 9900, "topic": "other", "text": "The observe link expired before I could open it.", "role": "Mentor · Region A"},
]
ib = mon.add(con, "Reports", "command", "echo []", kind="inbox", group="Reports", when="every 15m")
VAL[ib["id"]] = lambda t: ROWS
con.execute("UPDATE monitors SET status='on', approved_at=? WHERE id=?", (NOW - 2 * 86400, ib["id"]))
mon.run_once(con, mon.get(con, ib["id"]), at=NOW, runners=RUN)
con.execute("UPDATE monitors SET next_at=? WHERE id=?", (NOW + 900, ib["id"]))
# --sheet: a second, busier inbox (#225: Home's new items by monitor): 8 rows from a bug sheet, its newest item newer than
# the reports'
if "--sheet" in sys.argv:
    SHEET = [{"id": f"row-{40 + i}", "created_at": NOW - 600 - i * 3000, "topic": f"row {40 + i}", "role": "Tester · Region A",
              "text": ["The quiz timer keeps running after the last answer.", "Library button shows for a role that can't use it.",
                       "Attendance saves twice when the network drops.", "The class list is empty after switching schools.",
                       "Voice note plays at double speed on older phones.", "Sync spinner never stops on the report screen.",
                       "Lesson 12's slide 3 is missing its picture.", "Search finds nothing for names with an apostrophe."][i]}
             for i in range(8)]
    sh = mon.add(con, "Bug sheet: new rows", "command", "echo []", kind="inbox", group="Region A", when="every 15m")
    VAL[sh["id"]] = lambda t: SHEET
    con.execute("UPDATE monitors SET status='on', approved_at=? WHERE id=?", (NOW - 2 * 86400, sh["id"]))
    mon.run_once(con, mon.get(con, sh["id"]), at=NOW, runners=RUN)
    con.execute("UPDATE monitors SET next_at=? WHERE id=?", (NOW + 900, sh["id"]))
# the morning line, as the tick would have put it at 09:30
text = mon.morning_text(con, NOW)
opq.kv_set(con, "mon_morning", json.dumps({"day": time.strftime("%Y-%m-%d", time.localtime(NOW)), "at": mon._midnight(NOW) + 9.5 * 3600, "text": text}))
opq.mark_delivered(con, [m["id"] for m in opq.front_pending(con)], "sample: said by Varys")  # as if Varys had said them
print(json.dumps({"monitors": con.execute("SELECT count(*) FROM monitors").fetchone()[0], "morning": text, "counts": mon.counts(con)}))
