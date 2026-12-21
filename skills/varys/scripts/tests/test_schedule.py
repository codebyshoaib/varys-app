#!/usr/bin/env python3
"""Scheduling, as tables: the off-hours window, when a task's next step may start, the pick-up order
(your priority, then auto), and the off-hours setting the dashboard writes. Run: tests/sandbox.sh python3 tests/test_schedule.py"""
import os as _o, pwd as _pw, sys as _s  # #430 home guard: tests write fake logins under HOME, so never a real one
_h, _sb = _o.path.realpath(_o.environ.get("HOME") or "/nonexistent"), _o.path.realpath(_o.environ.get("SANDBOX") or "/nonexistent")
if not _o.environ.get("SANDBOX") or not (_h + "/").startswith(_sb + "/") or _h == _o.path.realpath(_pw.getpwuid(_o.getuid()).pw_dir):
    raise SystemExit("REFUSING to run %s: it writes fake logins under HOME (%s). Run it in a sandbox: tests/sandbox.sh python3 %s (or tests/run-unit.sh <name>)" % (_s.argv[0], _h, _s.argv[0]))
import os
import sys
import tempfile
import time
from pathlib import Path

TMP = tempfile.mkdtemp()
os.environ["OPQ_CONFIG"] = f"{TMP}/config"
os.environ["OPQ_DB"] = f"{TMP}/q.db"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import opq  # noqa: E402

fails = 0


def check(name, got, want):
    global fails
    if got != want:
        fails += 1
        print(f"FAIL {name}: got {got!r}, want {want!r}")


def at(day, hh, mm=0):  # local time on 3/4 Nov 2026
    return time.mktime((2026, 11, day, hh, mm, 0, 0, 0, -1))


CFG = {**opq.DEFAULTS}
check("default window", CFG.get("OFF_HOURS"), "19:00-07:00")
check("parse", opq.off_window(CFG), (19 * 60, 7 * 60))

# ── inside the window? (it crosses midnight) ──
for hh, mm, want in [(18, 59, False), (19, 0, True), (23, 30, True), (3, 0, True), (6, 59, True), (7, 0, False), (12, 0, False)]:
    check(f"in 19-07 at {hh:02}:{mm:02}", opq.in_off_hours(at(3, hh, mm), CFG), want)
day = {**CFG, "OFF_HOURS": "13:00-15:00"}
check("daytime window inside", opq.in_off_hours(at(3, 14), day), True)
check("daytime window outside", opq.in_off_hours(at(3, 16), day), False)
check("equal ends mean always", opq.in_off_hours(at(3, 12), {**CFG, "OFF_HOURS": "00:00-00:00"}), True)
for bad in ("7pm-7am", "25:00-07:00", "19:00", ""):
    try:
        opq.parse_window(bad)
        check(f"bad window {bad!r} rejected", "accepted", "ValueError")
    except ValueError:
        pass
check("a hand-typed bad setting falls back to the default, never stops the timer", opq.off_window({**CFG, "OFF_HOURS": "7pm-7am"}), (19 * 60, 7 * 60))

# ── when it next opens or closes ──
check("noon → opens 19:00 today", opq.next_off_change(at(3, 12), CFG), at(3, 19))
check("20:00 → closes 07:00 tomorrow", opq.next_off_change(at(3, 20), CFG), at(4, 7))
check("03:00 → closes 07:00 today", opq.next_off_change(at(3, 3), CFG), at(3, 7))

# ── whole days off (OFF_DAYS, #53; 7 Nov: "these are technically off hours because weekend"): a day off is
# off-hours from 00:00 to 24:00, and the window's evening and morning join around it. 2 Nov 2026 is a Monday. ──
check("default: no days off", (CFG.get("OFF_DAYS"), opq.off_days(CFG)), ("", []))
WK = {**CFG, "OFF_HOURS": "19:00-09:30", "OFF_DAYS": "Sat,Sun"}
check("days off as weekday numbers, Mon 0", opq.off_days(WK), [5, 6])
for day, hh, mm, want in [(6, 18, 59, False), (6, 19, 0, True), (6, 23, 59, True), (7, 0, 0, True), (7, 12, 0, True), (8, 15, 0, True),
                          (8, 23, 59, True), (9, 0, 0, True), (9, 9, 29, True), (9, 9, 30, False), (9, 12, 0, False), (4, 12, 0, False), (4, 20, 0, True)]:
    check(f"19:00-09:30 + Sat, Sun at {time.strftime('%a', time.localtime(at(day, 12)))} {hh:02}:{mm:02}", opq.in_off_hours(at(day, hh, mm), WK), want)
check("Fri 20:00 → Mon 09:30 (one stretch over the weekend)", opq.next_off_change(at(6, 20), WK), at(9, 9, 30))
check("Sat noon → Mon 09:30", opq.next_off_change(at(7, 12), WK), at(9, 9, 30))
check("Sun 23:00 → Mon 09:30", opq.next_off_change(at(8, 23), WK), at(9, 9, 30))
check("Fri 15:00 → Fri 19:00", opq.next_off_change(at(6, 15), WK), at(6, 19))
check("Mon 10:00 → Mon 19:00", opq.next_off_change(at(9, 10), WK), at(9, 19))
check("Wed 20:00 → Thu 09:30", opq.next_off_change(at(4, 20), WK), at(5, 9, 30))
WED = {**CFG, "OFF_HOURS": "19:00-09:30", "OFF_DAYS": "wed"}
check("a lone Wed off: Tue 15:00 → Tue 19:00", opq.next_off_change(at(3, 15), WED), at(3, 19))
check("a lone Wed off: Tue 20:00 → Thu 09:30", opq.next_off_change(at(3, 20), WED), at(5, 9, 30))
NOON = {**CFG, "OFF_HOURS": "13:00-15:00", "OFF_DAYS": "sat"}
check("a daytime window and Sat off: Fri 16:00 → Sat 00:00 (midnight is an edge)", opq.next_off_change(at(6, 16), NOON), at(7, 0))
check("… Sat 10:00 → Sun 00:00", opq.next_off_change(at(7, 10), NOON), at(8, 0))
ALL7 = {**CFG, "OFF_HOURS": "19:00-09:30", "OFF_DAYS": "mon,tue,wed,thu,fri,sat,sun"}
check("all 7 days off: always on, never changes", (opq.in_off_hours(at(4, 12), ALL7), opq.next_off_change(at(4, 12), ALL7)), (True, None))
check("all 7 days off: 'always'", opq.off_hours(ALL7, at(4, 12))["always"], True)
BAD = {**CFG, "OFF_HOURS": "19:00-09:30", "OFF_DAYS": "funday"}
check("a hand-typed bad OFF_DAYS falls back to none, never stops the timer",
      (opq.off_days(BAD), opq.in_off_hours(at(7, 12), BAD), opq.next_off_change(at(7, 12), BAD)), ([], False, at(7, 19)))
for raw, want in [("sat,sun", [5, 6]), ("Sat Sun", [5, 6]), ("Saturday, Sunday", [5, 6]), ("SUN,sat", [5, 6]), ("none", []), ("", []),
                  ("Mon-Fri", [0, 1, 2, 3, 4]), ("Fri–Mon", [0, 4, 5, 6]), ("thurs", [3]), (" wed ", [2])]:
    check(f"parse_days {raw!r}", opq.parse_days(raw), want)
for bad in ("funday", "sa", "8", "sat;sun", "weekend"):
    try:
        opq.parse_days(bad)
        check(f"bad days {bad!r} refused", "accepted", "ValueError")
    except ValueError:
        pass
for days, want in [([5, 6], "Sat, Sun"), ([0, 1, 2, 3, 4], "Mon–Fri"), ([2], "Wed"), ([], ""), ([0, 2, 4], "Mon, Wed, Fri")]:
    check(f"days_text {days}", opq.days_text(days), want)
    check(f"days_text {days} reads back", opq.parse_days(opq.days_text(days) or "none"), days)

# ── what every place says, from one function (off_hours: the label, the state, and its parts) ──
for label, cfg, ts, want in [
    ("Sat noon", WK, at(7, 12), {"label": "19:00–09:30, all day Sat, Sun", "on": True, "until": "Mon 09:30", "state": "on now, until Mon 09:30"}),
    ("Fri 20:00", WK, at(6, 20), {"on": True, "until": "Mon 09:30", "state": "on now, until Mon 09:30"}),
    ("Fri 15:00", WK, at(6, 15), {"on": False, "opens": "19:00", "then": "Mon 09:30", "state": "opens at 19:00, until Mon 09:30"}),
    ("Wed noon", WK, at(4, 12), {"on": False, "opens": "19:00", "then": "Thu 09:30", "state": "opens at 19:00, until Thu 09:30"}),
    ("no days off", {**CFG, "OFF_HOURS": "19:00-09:30"}, at(4, 12), {"label": "19:00–09:30", "days": [], "state": "opens at 19:00, until Thu 09:30"}),
    ("equal ends", {**CFG, "OFF_HOURS": "00:00-00:00"}, at(4, 12), {"label": "all day, every day", "always": True, "state": "on all the time", "until": None}),
    ("all 7 days", ALL7, at(4, 12), {"label": "all day, every day", "state": "on all the time"}),
    ("the days as names", WK, at(4, 12), {"days": ["Sat", "Sun"], "window": "19:00-09:30", "start": "19:00", "end": "09:30"}),
]:
    oh = opq.off_hours(cfg, ts)
    check(f"off_hours at {label}", {k: oh.get(k) for k in want}, want)
check("when_text counts from the moment asked about", opq.when_text(at(9, 9, 30), at(7, 12)), "Mon 09:30")


# ── dates off (OFF_DATES, #53): holidays such as Eid, set by date, off-hours 00:00–24:00 like a day off ──
from datetime import date  # noqa: E402
check("default: no dates off", (CFG.get("OFF_DATES"), opq.off_dates(CFG)), ("", []))
for raw, want in [("2027-03-10", [date(2027, 3, 10)]), ("2027-03-10..2027-03-12", [date(2027, 3, 10), date(2027, 3, 11), date(2027, 3, 12)]),
                  ("2027-05-16, 2027-03-10", [date(2027, 3, 10), date(2027, 5, 16)]), ("none", []), ("", []),
                  ("2027-03-11,2027-03-10..2027-03-11", [date(2027, 3, 10), date(2027, 3, 11)])]:
    check(f"parse_dates {raw!r}", opq.parse_dates(raw), want)
for bad in ("2027-02-30", "10/03/2027", "2027-03-12..2027-03-10", "2027-01-01..2028-06-01", "tomorrow", "2027-3-1"):
    try:
        opq.parse_dates(bad)
        check(f"bad dates {bad!r} refused", "accepted", "ValueError")
    except ValueError:
        pass
check("format_dates joins runs", opq.format_dates([date(2027, 3, 12), date(2027, 3, 10), date(2027, 3, 11), date(2027, 5, 16)]), "2027-03-10..2027-03-12,2027-05-16")
for a, b, want in [((2027, 3, 10), (2027, 3, 12), "10–12 Mar 2027"), ((2027, 5, 16), (2027, 5, 16), "16 May 2027"),
                   ((2027, 3, 30), (2027, 4, 2), "30 Mar–2 Apr 2027"), ((2026, 12, 31), (2027, 1, 1), "31 Dec 2026–1 Jan 2027")]:
    check(f"dates_text {a}..{b}", opq.dates_text(date(*a), date(*b)), want)
DT = {**CFG, "OFF_HOURS": "19:00-09:30", "OFF_DAYS": "Sat,Sun", "OFF_DATES": "2026-11-04..2026-11-05"}
for day, hh, mm, want in [(3, 18, 0, False), (3, 19, 0, True), (4, 12, 0, True), (5, 12, 0, True), (6, 9, 29, True), (6, 9, 30, False)]:
    check(f"Wed 4 and Thu 5 Nov off: {day} Nov {hh:02}:{mm:02}", opq.in_off_hours(at(day, hh, mm), DT), want)
check("Tue 20:00 → Fri 09:30 (two dates off in a row)", opq.next_off_change(at(3, 20), DT), at(6, 9, 30))
check("a date next to the weekend joins it: Fri 20:00 → Tue 09:30",
      opq.next_off_change(at(6, 20), {**DT, "OFF_DATES": "2026-11-09"}), at(10, 9, 30))
check("a hand-typed bad OFF_DATES means none, never stops the timer", (opq.off_dates({**DT, "OFF_DATES": "eid"}), opq.in_off_hours(at(4, 12), {**DT, "OFF_DATES": "eid"})), ([], False))
oh = opq.off_hours(DT, at(4, 12))
check("off_hours on a date off", {k: oh[k] for k in ("state", "dates", "dates_label", "week_start", "week_dates", "today")},
      {"state": "on now, until Fri 09:30", "dates": [{"from": "2026-11-04", "to": "2026-11-05", "text": "4–5 Nov 2026"}],
       "dates_label": "4–5 Nov 2026", "week_start": "2026-11-02", "week_dates": [2, 3], "today": "2026-11-04"})
check("past dates are not listed", (opq.off_hours(DT, at(6, 12))["dates"], opq.off_hours(DT, at(6, 12))["week_dates"]), ([], [2, 3]))
check("the label leaves dates to their own line", oh["label"], "19:00–09:30, all day Sat, Sun")
check("off_text adds them", opq.off_text(oh), "19:00–09:30, all day Sat, Sun; dates off 4–5 Nov 2026")


def task(i, status="ready", order=None, now_flag=0, resume=None, session=None, stake="build", sched="auto", sched_at=None, held=0, prio=2, carry_on=None):
    return {"id": i, "status": status, "sched": sched, "sched_at": sched_at, "sched_order": order, "now_flag": now_flag,
            "resume_prompt": resume, "session": session, "stake": stake, "due": None, "created_at": at(3, 9), "hands": "solo", "held": held,
            "prio": prio, "carry_on": carry_on}


# ── may its next step start now? In on-hours only your own moves (now), plans and resumes do ──
noon, night = at(3, 12), at(3, 22)
for label, t, ts, want in [
    ("a plan is written any time", task(1, status="inbox"), noon, True),
    ("approved work waits for off-hours", task(2), noon, False),
    ("approved work with your priority still waits for off-hours", task(3, order=1), noon, False),
    ("approved work starts in off-hours", task(4), night, True),
    ("'now' starts at noon", task(5, now_flag=1), noon, True),
    ("work the machine paused carries on any time", task(6, resume="carry on", session="q6-x", carry_on=1), noon, True),
    ("work you answered or approved waits for off-hours (5 Nov: approving #17 must not start it)", task(10, resume="answer", session="q10-x"), noon, False),
    ("… and starts in off-hours", task(11, resume="answer", session="q11-x"), night, True),
    ("an old 'at a time' task is just auto: it waits at noon", task(7, sched="at", sched_at=at(3, 11)), noon, False),
    ("a held task waits, even in off-hours", task(8, held=1), night, False),
    ("a held task's plan waits too", task(9, status="inbox", held=1), noon, False),
]:
    check(label, opq.startable(t, CFG, ts)[0], want)
check("the reason names the window", "19:00" in opq.startable(task(2), CFG, noon)[1], True)
check("the reason says on hold", "hold" in opq.startable(task(8, held=1), CFG, night)[1], True)
check("the startable reason in a weekend: until when", opq.startable(task(2), WK, at(7, 12)), (True, "off-hours until Mon 09:30"))
check("the startable reason on Fri afternoon: from and until", opq.startable(task(2), WK, at(6, 15)),
      (False, "waits for off-hours (from 19:00, until Mon 09:30) or your 'now'"))

# ── pick-up order: now; plans by priority; work the machine paused; then your order (1 first); then by priority
# (P0 first), then score (stake, due date, age) ──
rows = [task(10), task(11, order=2), task(12, order=1), task(13, sched="at", sched_at=at(4, 1)),
        task(14, now_flag=1), task(15, status="inbox"), task(16, stake="fire"), task(17, prio=0), task(18, prio=4, stake="fire"),
        task(19, resume="carry on", session="q19-x", carry_on=1), task(20, status="inbox", prio=0), task(21, prio=1, resume="answer", session="q21-x")]
check("pick-up order", [t["id"] for t in sorted(rows, key=opq.run_key)], [14, 20, 15, 19, 12, 11, 17, 21, 16, 10, 13, 18])

# ── priority: P0–P4, from words or numbers; a task's stake gives its first priority ──
for raw, want in [("P0", 0), ("p3", 3), ("2", 2), ("urgent", 0), ("high", 1), ("normal", 2), ("low", 3), ("someday", 4), (" P1 ", 1)]:
    check(f"parse {raw!r}", opq.parse_prio(raw), want)
for bad in ("5", "auto", "P9", "", "first"):
    try:
        opq.parse_prio(bad)
        check(f"bad priority {bad!r} refused", "accepted", "ValueError")
    except ValueError:
        pass
check("labels", [opq.prio_label(n) for n in range(5)], ["P0 urgent", "P1 high", "P2 normal", "P3 low", "P4 someday"])
check("from stake", [opq.stake_prio(s) for s in ("fire", "promise", "build", "tend", "explore", None)], [0, 1, 2, 3, 4, 2])
# start times stay dropped (GF-12); the one time the queue reads is a wake-up ("not before", q wake, GF-22)
check("no start times to parse, only wake-ups", (hasattr(opq, "parse_when"), hasattr(opq, "parse_wake_time")), (False, True))

# ── labels and ranks (ranks count only tasks still waiting, so a finished one leaves no gap) ──
check("label: not in your order", opq.line_label(task(1)), "by priority")
check("label: in your order", [opq.line_label(task(1, order=7), rank=n) for n in (1, 2, 3, 4, 11, 12, 21)],
      ["1st in line", "2nd in line", "3rd in line", "4th in line", "11th in line", "12th in line", "21st in line"])
check("label now", opq.line_label(task(1, now_flag=1)), "now")
check("label held", opq.line_label(task(1, held=1)), "on hold")
con = opq.db()
for i, (st, o, held) in enumerate([("ready", 5, 0), ("plan_ready", 2, 0), ("ready", None, 0), ("done", 1, 0), ("inbox", 9, 0), ("ready", 3, 1)], 1):
    con.execute("INSERT INTO tasks(id, title, status, sched_order, held, created_at, updated_at) VALUES (?,?,?,?,?,?,?)", (i, f"t{i}", st, o, held, 0, 0))
check("ranks over waiting tasks, none on hold", opq.priority_ranks(con), {2: 1, 1: 2, 5: 3})

# ── the setting the dashboard writes ──
Path(f"{TMP}/config").write_text("# settings\n# OFF_HOURS=19:00-07:00\nUI_PORT=8775\n")
opq.set_config("OFF_HOURS", "20:00-06:00")
check("set appends", opq.config()["OFF_HOURS"], "20:00-06:00")
opq.set_config("OFF_HOURS", "21:00-05:30")
text = Path(f"{TMP}/config").read_text()
check("set replaces, keeps the rest", (opq.config()["OFF_HOURS"], text.count("\nOFF_HOURS="), "UI_PORT=8775" in text), ("21:00-05:30", 1, True))

opq.set_config("OFF_DAYS", "Sat,Sun")
check("days off are a setting of their own", (opq.config()["OFF_DAYS"], opq.config()["OFF_HOURS"]), ("Sat,Sun", "21:00-05:30"))

print("schedule ok" if not fails else f"{fails} failure(s)")
sys.exit(1 if fails else 0)
