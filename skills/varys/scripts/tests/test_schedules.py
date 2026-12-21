#!/usr/bin/env python3
"""#43 Phase 4: one Schedules mechanism, run by the tick. Kinds: ask Varys, a small-model check, a command (through
the gate), a reminder, a Slack watch. Every N minutes (5 at least), daily or on weekdays at a time, or once. Each tells
the operator on change (the default), always or never; ends at a date, when its task ends, after firing once, or never;
three failures in a row pause it. Against a throwaway queue with the clock, the runners and the Slack DM stubbed.
Run: tests/sandbox.sh python3 tests/test_schedules.py"""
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
from pathlib import Path

T = Path(tempfile.mkdtemp())
os.environ.update(OPQ_DB=f"{T}/q.db", OPQ_STATE=f"{T}/state", OPQ_CONFIG=f"{T}/config", OPQ_DATA=str(T), OPQ_NO_KICK="1")
for k in ("OPQ_ROLE", "OPQ_TASK", "OPQ_SESSION", "OPQ_UNATTENDED"):
    os.environ.pop(k, None)
Path(f"{T}/config").write_text(f"ACCOUNTS=main={T}/main\nSLACK_CHECK_EVERY_MIN=45\n")
HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
import opq  # noqa: E402

fails = 0


def check(name, ok, got=None):
    global fails
    if not ok:
        fails += 1
        print(f"FAIL {name}" + (f": got {got!r}" if got is not None else ""))


def q(*args, env=None):
    return subprocess.run([sys.executable, str(HERE / "q"), *args], capture_output=True, text=True, env={**os.environ, **(env or {})})


def at(day, hh, mm=0):  # Nov 2026: the 6th is a Friday
    return time.mktime((2026, 11, day, hh, mm, 0, 0, 0, -1))


CLOCK = [at(6, 12)]
told, results = [], {}
tell = lambda text: told.append(text) or True  # noqa: E731
RUN = {"check": lambda s: (True, results.get(s["id"], "nothing new")), "command": lambda s: (True, results.get(s["id"], "ok"))}
con = opq.db()


def tick(minutes=0):
    CLOCK[0] += minutes * 60
    return opq.run_schedules(con, now=CLOCK[0], runners=RUN, tell=tell)


def sched(sid):
    return dict(con.execute("SELECT * FROM schedules WHERE id=?", (sid,)).fetchone())


# ── when ──────────────────────────────────────────────────────────────────────────────────────
W = lambda s: opq.parse_sched_when(s, ref=at(6, 12))  # noqa: E731
check("every 10m", W("every 10m")["every_min"] == 10 and W("every 10m")["next_at"] == at(6, 12, 10), W("every 10m"))
check("every 2h", W("every 2h")["every_min"] == 120)
check("daily 10:07: tomorrow's", W("daily 10:07")["next_at"] == at(7, 10, 7) and W("daily 10:07")["days"] == "daily", W("daily 10:07"))
check("weekdays 09:00 on a Friday noon: Monday", W("weekdays 09:00")["next_at"] == at(9, 9), time.ctime(W("weekdays 09:00")["next_at"]))
check("at 17:00: today, once", W("at 17:00")["next_at"] == at(6, 17) and W("at 17:00")["once"], W("at 17:00"))
check("at 2026-11-07 17:30", W("at 2026-11-07 17:30")["next_at"] == at(7, 17, 30))
check("in 2h", W("in 2h")["next_at"] == at(6, 14) and W("in 2h")["once"])
for bad in ("every 2m", "sometimes", "daily 25:00"):
    try:
        W(bad)
        check(f"refuses {bad!r}", False)
    except ValueError:
        pass

# ── adding: checked ───────────────────────────────────────────────────────────────────────────
opq.now = lambda: CLOCK[0]
try:
    opq.add_schedule(con, "push it", "command", "git push origin main", "every 10m")
    check("a command the gate would stop is refused", False)
except ValueError as e:
    check("… with the gate's reason", "gate" in str(e).lower() or "operator" in str(e).lower(), str(e))
try:
    opq.add_schedule(con, "x", "dance", "x", "every 10m")
    check("an unknown kind is refused", False)
except ValueError:
    pass
q("add", "the CI run", "--go")
task = con.execute("SELECT max(id) FROM tasks").fetchone()[0]

s_check = opq.add_schedule(con, "Check the metric", "check", "Is the error rate above 2%?", "every 10m")
s_always = opq.add_schedule(con, "Watch CI for PR #48", "command", "gh run list --limit 1", "every 5m", tell="always", until=f"task:{task}", task=task)
s_never = opq.add_schedule(con, "Log the disk", "command", "df -h /", "every 30m", tell="never")
s_rem = opq.add_schedule(con, "Send the weekly report", "reminder", "the weekly report to the team", "at 17:00")
s_ask = opq.add_schedule(con, "Ask about #37's experiment", "ask", "Is there news on the experiment?", "daily 10:07", until="2026-11-13")
s_slack = opq.add_schedule(con, "Wake when the reviewer replies", "slack", "Rev Iewer|the mockups", "every 30m")
check("each starts on, its next run set", all(sched(s["id"])["status"] == "on" and sched(s["id"])["next_at"] for s in (s_check, s_always, s_never, s_rem, s_ask, s_slack)))
check("the default tells on change", sched(s_check["id"])["tell"] == "change")
check("a one-shot ends after it fires", sched(s_rem["id"])["until_kind"] == "once")

# ── running ───────────────────────────────────────────────────────────────────────────────────
out = tick(10)  # 12:10: the check and the 5-min command run
check("a due check runs", sched(s_check["id"])["last_result"] == "nothing new" and sched(s_check["id"])["next_at"] == at(6, 12, 20), sched(s_check["id"]))
check("… its first result is the baseline: not told", not any("Check the metric" in t for t in told), told)
check("tell always: told", any("Watch CI" in t for t in told), told)
check("tell never: not told", not any("Log the disk" in t for t in told))
check("nothing runs before its time", sched(s_never["id"])["last_at"] is None)
n = len(told)
tick(10)  # 12:20: same result
check("the same result again: not told", not any("Check the metric" in t for t in told[n:]), told[n:])
results[s_check["id"]] = "the error rate is 3.1%"
tick(10)  # 12:30: changed
check("a changed result is told", any("Check the metric" in t and "3.1%" in t for t in told), told[-3:])
tick(10)
check("never: logged, never told", sched(s_never["id"])["last_result"] == "ok" and not any("Log the disk" in t for t in told))

# ask and Slack go through Varys, which reports back
msgs = [m["text"] for m in con.execute("SELECT text FROM messages ORDER BY id")]
check("a Slack watch asks Varys for one search", any("Rev Iewer" in m and "q sched result" in m for m in msgs), msgs)
sid = s_slack["id"]
q("sched", "result", str(sid), "nothing new", env={"OPQ_ROLE": "godfather"})
check("q sched result records it", sched(sid)["last_result"] == "nothing new")
n = len(told)
opq.schedule_result(con, sid, "Rev Iewer: looks good, ship it", tell=tell)
# #109: a Slack watch's finding is Varys's to act on: on its "for you" list, not the bot DM
check("… and a finding is on Varys's list", any("looks good" in m["text"] for m in opq.front_pending(con)))
check("… not the bot DM", not any("looks good" in t for t in told[n:]), told[n:])

# the reminder at 17:00, once
CLOCK[0] = at(6, 16, 59)
tick(0)
check("not before its time", sched(s_rem["id"])["status"] == "on")
tick(2)
check("a reminder tells at its time", any("weekly report" in t for t in told), told[-2:])
check("… and is done after", sched(s_rem["id"])["status"] == "done")

# daily 10:07 asks Varys; ends at its date
CLOCK[0] = at(7, 10, 8)
tick(0)
check("daily: Varys is asked", any("experiment" in m["text"] for m in con.execute("SELECT text FROM messages WHERE source LIKE 'schedule%'")))
check("… next tomorrow", sched(s_ask["id"])["next_at"] == at(8, 10, 7), time.ctime(sched(s_ask["id"])["next_at"]))
CLOCK[0] = at(14, 10, 8)
tick(0)
check("past its end date it's done", sched(s_ask["id"])["status"] == "done")

# until its task ends
con.execute("UPDATE tasks SET status='done' WHERE id=?", (task,))
tick(5)
check("its task ended: done, without running again", sched(s_always["id"])["status"] == "done")

# three failures in a row pause it
bad = opq.add_schedule(con, "Flaky", "check", "x", "every 5m")
RUN["check"] = lambda s: (False, "the check failed: timeout")
for _ in range(3):
    tick(5)
check("three failures pause it", sched(bad["id"])["status"] == "paused" and sched(bad["id"])["fails"] == 3, sched(bad["id"]))
check("… and say so", any("Flaky" in t and "paused" in t for t in told) or any("Flaky" in m["text"] for m in con.execute("SELECT text FROM messages")))
RUN["check"] = lambda s: (True, "fine")

# ── q sched ───────────────────────────────────────────────────────────────────────────────────
r = q("sched", "add", "Check Slack for the design lead", "--kind", "slack", "--action", "Design Lead|the mockups", "--when", "every 10m", "--until", "2030-11-13")
check("q sched add", r.returncode == 0 and "every 10 min" in r.stdout, r.stdout + r.stderr)
r = q("sched", "add", "too often", "--kind", "check", "--action", "x", "--when", "every 1m")
check("q sched refuses under 5 minutes", r.returncode != 0 and "5" in (r.stdout + r.stderr), r.stdout + r.stderr)
r = q("sched", "ls")
check("q sched ls lists them", "Check Slack for the design lead" in r.stdout and "paused" in r.stdout, r.stdout)
last = con.execute("SELECT max(id) FROM schedules").fetchone()[0]
q("sched", "pause", str(last))
check("q sched pause", sched(last)["status"] == "paused")
q("sched", "resume", str(last))
check("q sched resume", sched(last)["status"] == "on")
q("sched", "run", str(last))
check("q sched run: due now", sched(last)["next_at"] <= time.time() + 1)
q("sched", "rm", str(last))
check("q sched rm", con.execute("SELECT status FROM schedules WHERE id=?", (last,)).fetchone()[0] == "removed")

# ── the old pieces, in one list ───────────────────────────────────────────────────────────────
check("SLACK_CHECK_EVERY is a setting", opq.slack_check_every() == 45 * 60, opq.slack_check_every())
q("add", "waits for a reply", "--go")
w = con.execute("SELECT max(id) FROM tasks").fetchone()[0]
q("hold", str(w), "until they reply")
q("wake", str(w), "--in", "5h")
rows = opq.timed(con)
check("task wake-ups are listed with the schedules", any(x["source"] == "wake" and x["task"] == w for x in rows), [x["source"] for x in rows])

# hand-made timers can be imported
U = T / "units"
U.mkdir()
(U / "opq-remind-x.timer").write_text("[Timer]\nOnCalendar=*-*-* 10:07:00\n")
(U / "opq-remind-x.service").write_text("[Service]\nExecStart=/usr/bin/python3 -c \"import sqlite3; c.execute('INSERT INTO messages(at, source, text) VALUES (?,?,?)',(time.time(),'reminder','daily reminder: ask about the experiment'))\"\n")
(U / "opq-prep.timer").write_text("[Timer]\nOnCalendar=2030-11-07 17:30:00\n")
(U / "opq-prep.service").write_text("[Service]\nExecStart=/usr/bin/python3 -c \"import opq; t='Demo at 8pm: time to prepare.'; opq.tell_operator(t)\"\n")
r = q("sched", "import-timers", "--dir", str(U))
check("import: a plan first, nothing made", "daily 10:07" in r.stdout and "at 2030-11-07 17:30" in r.stdout and "--apply" in r.stdout
      and not con.execute("SELECT 1 FROM schedules WHERE what LIKE '%experiment%' AND created_by LIKE '%import%'").fetchone(), r.stdout)
r = q("sched", "import-timers", "--dir", str(U), "--apply")
got = {x["what"]: x for x in opq.schedules(con)}
check("import --apply: an ask and a reminder", any(v["kind"] == "ask" and "experiment" in v["action"] for v in got.values())
      and any(v["kind"] == "reminder" and "Demo at 8pm" in v["action"] for v in got.values()), list(got))
check("… and says how to retire the old units", "systemctl --user disable --now opq-remind-x.timer" in r.stdout, r.stdout)

print("ok" if not fails else f"{fails} failed")
sys.exit(1 if fails else 0)
