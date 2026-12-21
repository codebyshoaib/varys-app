#!/usr/bin/env python3
"""#43 Phase 2: account limits set from the dashboard or `q limits`, checked, with an audit line; account colours.
Against a throwaway queue and config. Run: tests/sandbox.sh python3 tests/test_limits.py"""
import os as _o, pwd as _pw, sys as _s  # #430 home guard: tests write fake logins under HOME, so never a real one
_h, _sb = _o.path.realpath(_o.environ.get("HOME") or "/nonexistent"), _o.path.realpath(_o.environ.get("SANDBOX") or "/nonexistent")
if not _o.environ.get("SANDBOX") or not (_h + "/").startswith(_sb + "/") or _h == _o.path.realpath(_pw.getpwuid(_o.getuid()).pw_dir):
    raise SystemExit("REFUSING to run %s: it writes fake logins under HOME (%s). Run it in a sandbox: tests/sandbox.sh python3 %s (or tests/run-unit.sh <name>)" % (_s.argv[0], _h, _s.argv[0]))
import os
import subprocess
import sys
import tempfile
from pathlib import Path

T = Path(tempfile.mkdtemp())
os.environ.update(OPQ_DB=f"{T}/q.db", OPQ_STATE=f"{T}/state", OPQ_CONFIG=f"{T}/config", OPQ_DATA=str(T), OPQ_NO_KICK="1")
for k in ("OPQ_ROLE", "OPQ_TASK", "OPQ_SESSION", "OPQ_UNATTENDED"):
    os.environ.pop(k, None)
CFG = Path(f"{T}/config")
CFG.write_text("# my settings\nACCOUNTS=main=/x/.claude,second=/x/.claude2,third=/x/.claude3\nLAUNCH_CAP=main=85,second=95\n"
               "HARD_CAP=main=90,second=98\nTARGET_PRESENT=main=1,second=2\nTARGET_AWAY=main=2,second=4\n# a comment that stays\n")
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


con = opq.db()
L = {a["name"]: a for a in opq.limits()}
check("limits reads every account", list(L) == ["main", "second", "third"], list(L))
check("… its caps per window", L["second"]["five_hour"] == {"launch": 95, "hard": 98} and L["second"]["seven_day"] == {"launch": 95, "hard": 98}, L["second"])
check("… the defaults for an account not named", L["third"]["five_hour"] == {"launch": 85, "hard": 95}, L["third"])
check("… its sessions here and away", (L["second"]["present"], L["second"]["away"]) == (2, 4), L["second"])
check("… the first account keeps a reserve", L["main"]["reserve"] is True and opq.limits_reserve() == 10, L["main"])
check("each account has a colour", all(a["colour"].startswith("#") for a in L.values()) and len({a["colour"] for a in L.values()}) == 3,
      [a["colour"] for a in L.values()])

# validation: what the editor keeps true
bad = [
    ({"five_hour": {"launch": 0, "hard": 50}}, "five_hour.launch"),
    ({"five_hour": {"launch": 50, "hard": 101}}, "five_hour.hard"),
    ({"five_hour": {"launch": 50.5, "hard": 60}}, "five_hour.launch"),
    ({"seven_day": {"launch": 90, "hard": 88}}, "seven_day.hard"),
    ({"present": 9}, "present"),
    ({"present": 3, "away": 2}, "away"),
]
for change, field in bad:
    errs = opq.validate_limits("second", change)
    check(f"refused: {change}", field in errs, errs)
errs = opq.validate_limits("main", {"five_hour": {"launch": 92, "hard": 95}})
check("the first account's no-new-work stays at or under 90 (its reserve)", "five_hour.launch" in errs and "10%" in errs["five_hour.launch"], errs)
check("… unless the reserve is off", opq.validate_limits("main", {"five_hour": {"launch": 92, "hard": 95}, "reserve": False}) == {},
      opq.validate_limits("main", {"five_hour": {"launch": 92, "hard": 95}, "reserve": False}))
check("a good change passes", opq.validate_limits("second", {"seven_day": {"launch": 90, "hard": 95}, "present": 3, "away": 4}) == {})

# saving: the config keeps its other lines; each change is an audit line
before = CFG.read_text()
out = opq.set_limits(con, "second", {"five_hour": {"launch": 95, "hard": 95.0 if False else 96}, "seven_day": {"launch": 90, "hard": 95},
                                     "present": 3, "away": 4}, who="operator")
check("set_limits says what changed", any("5-hour pause 98% → 96%" in x for x in out) and any("week" in x for x in out), out)
cfg = opq.config()
check("the 5-hour caps are written", opq.kv_list(cfg["HARD_CAP"]).get("second") == "96" and opq.kv_list(cfg["LAUNCH_CAP"]).get("second") == "95", cfg["HARD_CAP"])
check("the weekly ones apart", opq.kv_list(cfg["LAUNCH_CAP_7D"]).get("second") == "90" and opq.kv_list(cfg["HARD_CAP_7D"]).get("second") == "95", cfg.get("HARD_CAP_7D"))
check("main's line is untouched", opq.kv_list(cfg["HARD_CAP"]).get("main") == "90", cfg["HARD_CAP"])
check("sessions written", opq.kv_list(cfg["TARGET_PRESENT"]).get("second") == "3" and opq.kv_list(cfg["TARGET_AWAY"]).get("second") == "4")
check("the config's own comments stay", "# my settings" in CFG.read_text() and "# a comment that stays" in CFG.read_text(), CFG.read_text())
check("the policy reads it at once", opq.caps("second") == {"five_hour": (95.0, 96.0), "seven_day": (90.0, 95.0)}, opq.caps("second"))
ev = con.execute("SELECT actor, text FROM events WHERE kind='limits' ORDER BY id").fetchall()
check("every change leaves an audit line", len(ev) >= 4 and all(e["actor"] == "operator" for e in ev), [tuple(e) for e in ev])
check("… old → new", any("second · 5-hour pause 98% → 96%" == e["text"] for e in ev), [e["text"] for e in ev])
try:
    opq.set_limits(con, "second", {"seven_day": {"launch": 90, "hard": 80}})
    check("a bad change is refused by set_limits too", False)
except ValueError as e:
    check("… with the reason", "above" in str(e), str(e))
check("an unchanged save writes nothing", opq.set_limits(con, "second", {"present": 3}) == [])

# the reserve switch
r = q("limits", "main", "--5h", "92/95")
check("q limits refuses main over 90 with its reserve", r.returncode != 0 and "reserve" in (r.stderr + r.stdout), r.stderr + r.stdout)
r = q("limits", "main", "--reserve", "off", "--5h", "92/95")
check("… and takes it with the reserve off", r.returncode == 0 and opq.config().get("MAIN_RESERVE") == "off", r.stderr + r.stdout)
check("… with a warning", "warning" in r.stdout.lower() or "yours" in r.stdout.lower(), r.stdout)
q("limits", "main", "--reserve", "on", "--5h", "85/90")
r = q("limits", "second", "--week", "88/94", "--here", "2", "--away", "3")
check("q limits sets a week and sessions", r.returncode == 0 and opq.caps("second")["seven_day"] == (88.0, 94.0), r.stderr + r.stdout)
r = q("limits")
check("q limits alone lists every account", all(n in r.stdout for n in ("main", "second", "third")) and "88" in r.stdout, r.stdout)
r = q("limits", "second", "--week", "88/94", env={"OPQ_ROLE": "worker", "OPQ_TASK": "1"})
check("a worker can't change limits", r.returncode != 0, r.stdout)
r = q("limits", "nobody", "--here", "1")
check("an unknown account is refused", r.returncode != 0, r.stdout)

# colours
r = q("limits", "third", "--colour", "#0f8f7e")
check("an account's colour is set", r.returncode == 0 and opq.limits()[2]["colour"] == "#0f8f7e", r.stderr + r.stdout)
r = q("limits", "third", "--colour", "red;}")
check("a colour must be #rrggbb", r.returncode != 0, r.stdout)

print("ok" if not fails else f"{fails} failed")
sys.exit(1 if fails else 0)
