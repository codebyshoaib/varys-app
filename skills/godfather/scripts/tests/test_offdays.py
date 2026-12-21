#!/usr/bin/env python3
"""Whole days off (#53), everywhere the off-hours setting is told or set: `q offhours [window] --days`, the
approve message, Varys's snapshot, `q-dispatch --explain`, the Stats shading and the dashboard's offhours
action. With 19:00-09:30 and Sat, Sun off, Fri 19:00 to Mon 09:30 is one stretch, and every place says
"until Mon 09:30". The clock is stubbed. Run: tests/sandbox.sh python3 tests/test_offdays.py"""
import os as _o, pwd as _pw, sys as _s  # #430 home guard: tests write fake logins under HOME, so never a real one
_h, _sb = _o.path.realpath(_o.environ.get("HOME") or "/nonexistent"), _o.path.realpath(_o.environ.get("SANDBOX") or "/nonexistent")
if not _o.environ.get("SANDBOX") or not (_h + "/").startswith(_sb + "/") or _h == _o.path.realpath(_pw.getpwuid(_o.getuid()).pw_dir):
    raise SystemExit("REFUSING to run %s: it writes fake logins under HOME (%s). Run it in a sandbox: tests/sandbox.sh python3 %s (or tests/run-unit.sh <name>)" % (_s.argv[0], _h, _s.argv[0]))
import argparse
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import time
from importlib.machinery import SourceFileLoader
from pathlib import Path

TMP = tempfile.mkdtemp()
os.environ.update(OPQ_DB=f"{TMP}/q.db", OPQ_STATE=f"{TMP}/state", OPQ_CONFIG=f"{TMP}/config", OPQ_DATA=TMP, OPQ_NO_KICK="1")
os.environ.pop("OPQ_ROLE", None)
os.environ.pop("OPQ_TASK", None)
HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
import opq  # noqa: E402
import opq_perf  # noqa: E402

fails = 0


def check(name, got, want):
    global fails
    if got != want:
        fails += 1
        print(f"FAIL {name}: got {got!r}, want {want!r}")


def at(day, hh, mm=0):  # local time, Nov 2026: Mon 2 … Sun 8, Mon 9
    return time.mktime((2026, 11, day, hh, mm, 0, 0, 0, -1))


CLOCK = [at(7, 12)]  # Saturday noon
opq.now = lambda: CLOCK[0]
Path(f"{TMP}/config").write_text("OFF_HOURS=19:00-09:30\nOFF_DAYS=Sat,Sun\n")
qq = SourceFileLoader("qcmd", str(HERE / "q")).load_module()


def q(*args) -> str:
    """Run q in this process (so the stubbed clock holds); what it prints, or its error."""
    sys.argv = ["q", *args]
    out = io.StringIO()
    try:
        with contextlib.redirect_stdout(out):
            qq.main()
    except SystemExit as e:
        return str(e.code if e.code is not None else "") + out.getvalue()
    return out.getvalue().strip()


# ── q offhours: shows it, sets the window and the days, one event per change ──
check("q offhours on Saturday", q("offhours"),
      "Off-hours 19:00–09:30, all day Sat, Sun (on now, until Mon 09:30): approved work starts by itself only then, your priorities first")
CLOCK[0] = at(6, 15)
check("q offhours on Friday afternoon", "Off-hours 19:00–09:30, all day Sat, Sun (opens at 19:00, until Mon 09:30)" in q("offhours"), True)
con = opq.db()
n0 = con.execute("SELECT COUNT(*) FROM events WHERE kind='offhours'").fetchone()[0]
out = q("offhours", "20:00-06:00", "--days", "fri,sat")
cfg = opq.config()
check("q offhours window --days: both written", (cfg["OFF_HOURS"], cfg["OFF_DAYS"]), ("20:00-06:00", "Fri,Sat"))
check("… one event", con.execute("SELECT COUNT(*) FROM events WHERE kind='offhours'").fetchone()[0] - n0, 1)
check("… the event names the new setting", con.execute("SELECT text FROM events WHERE kind='offhours' ORDER BY id DESC").fetchone()[0],
      "20:00–06:00, all day Fri, Sat")
check("… it says the new setting", "Off-hours 20:00–06:00, all day Fri, Sat (on now, until Sun 06:00)" in out, True)
q("offhours", "--days", "none")
cfg = opq.config()
check("--days none clears the days, keeps the window", (cfg["OFF_HOURS"], cfg["OFF_DAYS"]), ("20:00-06:00", ""))
q("offhours", "19:00-09:30")
check("a window alone keeps the days", opq.config()["OFF_DAYS"], "")
q("offhours", "--days", "Sat Sun")
check("--days takes 'Sat Sun'", opq.config()["OFF_DAYS"], "Sat,Sun")
check("bad days are refused, nothing written", ("not a day" in q("offhours", "--days", "funday"), opq.config()["OFF_DAYS"]), (True, "Sat,Sun"))
n1 = con.execute("SELECT COUNT(*) FROM events WHERE kind='offhours'").fetchone()[0]
q("offhours")
check("showing it logs nothing", con.execute("SELECT COUNT(*) FROM events WHERE kind='offhours'").fetchone()[0], n1)

# ── dates off (#53): --date adds a date or a run, --no-date takes one away (or all); past dates drop off on save ──
CLOCK[0] = at(7, 12)
out = q("offhours", "--date", "2026-11-10..2026-11-12")
check("--date adds a run", opq.config()["OFF_DATES"], "2026-11-10..2026-11-12")
check("… and says so", "dates off 10–12 Nov 2026" in out, True)
q("offhours", "--date", "2026-11-20", "--date", "2026-11-13")
check("--date twice: added and joined", opq.config()["OFF_DATES"], "2026-11-10..2026-11-13,2026-11-20")
n2 = con.execute("SELECT COUNT(*) FROM events WHERE kind='offhours'").fetchone()[0]
q("offhours", "--no-date", "2026-11-11")
check("--no-date takes one out of a run", opq.config()["OFF_DATES"], "2026-11-10,2026-11-12..2026-11-13,2026-11-20")
check("… one event, naming the dates", (con.execute("SELECT COUNT(*) FROM events WHERE kind='offhours'").fetchone()[0] - n2,
      con.execute("SELECT text FROM events WHERE kind='offhours' ORDER BY id DESC").fetchone()[0]),
      (1, "19:00–09:30, all day Sat, Sun; dates off 10 Nov 2026, 12–13 Nov 2026, 20 Nov 2026"))
check("a bad date is refused, nothing written", ("not a date" in q("offhours", "--date", "2026-02-30"), opq.config()["OFF_DATES"]),
      (True, "2026-11-10,2026-11-12..2026-11-13,2026-11-20"))
q("offhours", "--no-date", "all")
check("--no-date all", opq.config()["OFF_DATES"], "")
opq.set_config("OFF_DATES", "2026-11-01,2026-11-09")
q("offhours", "--days", "Sat,Sun")
check("past dates drop off on save", opq.config()["OFF_DATES"], "2026-11-09")
check("a date on Monday stretches the weekend", "on now, until Tue 09:30" in q("offhours"), True)
CLOCK[0] = at(7, 12)
check("the snapshot names the dates", "Off-hours 19:00–09:30, all day Sat, Sun; dates off 9 Nov 2026: on now, until Tue 09:30 (" in opq.snapshot(opq.db()), True)
q("offhours", "--no-date", "all")

# ── the approve message: when it really starts ──
CLOCK[0] = at(6, 15)
q("add", "an approved task", "--go")
tid = con.execute("SELECT MAX(id) FROM tasks").fetchone()[0]
msg = qq.starts(opq.db(), tid)
check("approved on Friday afternoon: starts when off-hours open, until Mon",
      "it starts when off-hours open at 19:00 (until Mon 09:30), most important first; say 'now' to start it sooner" in msg, True)
CLOCK[0] = at(7, 12)
msg = qq.starts(opq.db(), tid)
check("approved on Saturday: starts when a slot is free, off-hours until Mon", "it starts when a slot is free (off-hours until Mon 09:30)" in msg, True)

# ── Varys's snapshot ──
CLOCK[0] = at(7, 12)
snap = opq.snapshot(opq.db())
check("snapshot on Saturday", "Off-hours 19:00–09:30, all day Sat, Sun: on now, until Mon 09:30 (" in snap, True)
CLOCK[0] = at(6, 15)
snap = opq.snapshot(opq.db())
check("snapshot on Friday afternoon", "Off-hours 19:00–09:30, all day Sat, Sun: opens at 19:00, until Mon 09:30 (" in snap, True)

# ── q-dispatch --explain (its own process: the real clock, so only what is always true) ──
r = subprocess.run([sys.executable, str(HERE / "q-dispatch"), "--explain"], capture_output=True, text=True, env=os.environ)
line = next((x for x in r.stdout.splitlines() if x.startswith("off-hours")), "")
check("--explain names the days and when it changes", ("all day Sat, Sun" in line, "until " in line), (True, True))

# ── Stats: Fri 19:00 → Mon 09:30 is one shaded block ──
cfg = {**opq.DEFAULTS, "OFF_HOURS": "19:00-09:30", "OFF_DAYS": "Sat,Sun"}
spans = opq_perf.off_spans(at(2, 0), at(9, 12), cfg)
check("off_spans over a week: one Fri → Mon block", [[a, b] for a, b in spans if b - a > 86400], [[at(6, 19), at(9, 9, 30)]])
check("off_spans: the weeknights", [[a, b] for a, b in spans if b - a <= 86400][:2], [[at(2, 0), at(2, 9, 30)], [at(2, 19), at(3, 9, 30)]])

# ── the dashboard's offhours action: q's own arguments, nothing else ──
ui = SourceFileLoader("gfui", str(HERE / "godfather-ui")).load_module()
for text, want in [("19:00-09:30", ["19:00-09:30"]), ("19:00-09:30 --days Sat,Sun", ["19:00-09:30", "--days", "Sat,Sun"]),
                   ("--days none", ["--days", "none"]), ("20:00–06:00", ["20:00-06:00"])]:
    check(f"offhours args {text!r}", ui.offhours_args(text), want)
for text, want in [("--date 2027-03-10..2027-03-12 --date 2027-05-16 --no-date 2027-04-01",
                    ["--date", "2027-03-10..2027-03-12", "--date", "2027-05-16", "--no-date", "2027-04-01"]),
                   ("--no-date all", ["--no-date", "all"]), ("19:00-09:30 --days none --date 2027-03-10", ["19:00-09:30", "--days", "none", "--date", "2027-03-10"])]:
    check(f"offhours args {text!r}", ui.offhours_args(text), want)
for bad in ("--days", "19:00-09:30 --rm", "--days Sat,Sun; rm", "now", "--help", "19:00-09:30 19:00-09:30", "--days Sat --days Sun",
            "--date 10/03/2027", "--date", "--date all", "--no-date 2027-03-10;x"):
    check(f"offhours args {bad!r} refused", ui.offhours_args(bad), None)

# ── the dashboard state carries the words, so no page builds its own ──
CLOCK[0] = at(7, 12)
st = json.loads(json.dumps(ui.state(), default=str))["off_hours"]
check("state: label, state, until, days", {k: st.get(k) for k in ("label", "state", "until", "days", "on")},
      {"label": "19:00–09:30, all day Sat, Sun", "state": "on now, until Mon 09:30", "until": "Mon 09:30", "days": ["Sat", "Sun"], "on": True})
check("state: where now falls in the week (Mon 00:00 = 0), for the week bar", st.get("week_now"), 5 * 1440 + 12 * 60)

print("offdays ok" if not fails else f"{fails} failure(s)")
sys.exit(1 if fails else 0)
