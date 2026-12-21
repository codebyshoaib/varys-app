#!/usr/bin/env python3
"""#163 stage B: the pool. Each account has an owner and a mode: pool (any time, within its caps), nights (work starts
there only in off-hours) or handed (nothing starts there; still watched). Handing one over with a reserve sets its weekly
caps (no new work at 100 - N - 5, paused at 100 - N); taking it back undoes that. The fill order is the week's spare up
to its no-new-work line per hour until it resets, so an owner's share is never counted as spare. `q-dispatch --explain`
with stand-in usage (fresh usage readings in the state folder) picks the seat with the most spare per hour, skips a
nights-only seat by day and a handed-over one, and never goes past an owner's reserve. Run: tests/sandbox.sh python3 tests/test_pool.py"""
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
HOME = Path(os.environ.get("HOME", T))
HERE = Path(__file__).resolve().parent.parent
DAY = 86400
NAMES = {"main": ".claude", "second": ".claude2", "third": ".claude3", "fourth": ".claude4", "fifth": ".claude5"}
for n, d in NAMES.items():
    (HOME / d).mkdir(parents=True, exist_ok=True)
    (HOME / d / ".credentials.json").write_text(json.dumps({"claudeAiOauth": {"accessToken": "x", "refreshToken": "y", "expiresAt": 9999999999999,
                                                                             "refreshTokenExpiresAt": int((time.time() + 20 * DAY) * 1000)}}))
# a calm stand-in machine: plenty of free memory, no stalls, no load (the real one may be busy)
(T / "meminfo").write_text("MemTotal:       32529620 kB\nMemFree:        20000000 kB\nMemAvailable:   24000000 kB\n"
                           "SwapTotal:       8388604 kB\nSwapFree:        8388604 kB\n")
(T / "psi").write_text("some avg10=0.00 avg60=0.00 avg300=0.00 total=1\nfull avg10=0.00 avg60=0.00 avg300=0.00 total=1\n")
os.environ.update(OPQ_DB=f"{T}/q.db", OPQ_STATE=f"{T}/state", OPQ_CONFIG=f"{T}/config", OPQ_DATA=str(T), OPQ_NO_KICK="1",
                  OPQ_MEMINFO=str(T / "meminfo"), OPQ_PSI=str(T / "psi"), OPQ_LOADAVG="0.2", OPQ_CAPS="off")
for k in ("OPQ_ROLE", "OPQ_TASK", "OPQ_SESSION", "OPQ_UNATTENDED", "CLAUDE_CODE_OAUTH_TOKEN", "CLAUDE_CONFIG_DIR"):
    os.environ.pop(k, None)
ACCTS = ",".join(f"{n}={HOME}/{d}" for n, d in NAMES.items())
BASE = (f"ACCOUNTS={ACCTS}\nTARGET_PRESENT=main=1,second=2,third=2,fourth=2,fifth=2\nTARGET_AWAY=main=2,second=2,third=2,fourth=2,fifth=2\n"
        "LAUNCH_CAP=main=85,second=85\nHARD_CAP=main=90,second=95\nPRESET=engineer\n")
Path(f"{T}/config").write_text(BASE + "OFF_HOURS=00:00-00:00\n")   # all day off-hours: the night
sys.path.insert(0, str(HERE))
import opq  # noqa: E402
import opq_accounts as oa  # noqa: E402
import opq_pickup  # noqa: E402

fails = 0


def check(name, ok, got=None):
    global fails
    if not ok:
        fails += 1
        print(f"FAIL {name}" + (f": got {got!r}" if got is not None else ""))


def q(*args):
    return subprocess.run([sys.executable, str(HERE / "q"), *args], capture_output=True, text=True, timeout=120)


def iso(h):
    return time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(time.time() + h * 3600))


# the stand-in week: fourth 12% resetting in 9 h; third 40% (2 days); second 27% (5 days); main 88% (1 day); fifth 5%
U = {"main": (34, 88, 24), "second": (21, 27, 120), "third": (0, 40, 48), "fourth": (4, 12, 9), "fifth": (2, 5, 30)}


def stand_in(over=None):
    """Fresh usage readings in the state folder, so opq.usage() (and q-dispatch) read these."""
    opq.STATE_DIR.mkdir(parents=True, exist_ok=True)
    for n, (f, w, h) in {**U, **(over or {})}.items():
        (opq.STATE_DIR / f"usage-{NAMES[n]}.json").write_text(json.dumps({
            "ok": True, "at": time.time(), "ttl": 99999, "five_hour": f, "seven_day": w,
            "five_hour_resets": iso(3), "seven_day_resets": iso(h)}))


stand_in()
con = opq.db()

# ── hand over and take back ──
r = q("account", "hand", "third", "--to", "Field team", "--nights", "--reserve", "35")
out = r.stdout + r.stderr
check("hand third to the field team, nights only, 35% theirs", r.returncode == 0 and "Field team's now" in out and "stops at 60%" in out
      and "pausing at 65%" in out, out)
cfg = opq.config()
check("… its mode, owner and weekly caps", opq.account_mode("third", cfg) == "nights" and opq.owners(cfg)["third"] == "Field team"
      and opq.caps("third", cfg)["seven_day"] == (60.0, 65.0) and opq.owner_keeps("third", cfg) == 35, (cfg.get("ACCOUNT_MODES"), opq.caps("third", cfg)))
check("… audit lines for the caps", any("third · week" in e["text"] for e in opq.limits_audit(con, 10)), opq.limits_audit(con, 10))
r = q("account", "hand", "fifth", "--to", "Content team")
check("hand fifth over outright", r.returncode == 0 and "starts nothing there" in r.stdout and opq.account_mode("fifth") == "handed", r.stdout + r.stderr)
check("… a nights-only hand-over without --reserve keeps 35% for the owner", oa.DEFAULT_RESERVE == 35)
r = q("account", "hand", "main", "--to", "me")
check("your own account isn't handed over", r.returncode != 0 and "your own account" in r.stdout + r.stderr, r.stdout + r.stderr)
check("a reserve over 90 is refused", q("account", "hand", "fourth", "--to", "x", "--reserve", "95").returncode != 0)

# ── the policy by mode ──
handed = opq.usage_policy("fifth", {"ok": True, "five_hour": 1, "seven_day": 1})
check("handed over: nothing starts, nothing paused", not handed["launch"] and not handed["hard"] and "Content team" in handed["why"], handed)
night = opq.usage_policy("third", {"ok": True, "five_hour": 1, "seven_day": 30})
check("nights only, in off-hours: work may start", night["launch"], night)
over = opq.usage_policy("third", {"ok": True, "five_hour": 1, "seven_day": 61})
check("… but never past the owner's share (60% here)", not over["launch"] and "60%" in over["why"], over)

# ── the fill order: spare to the no-new-work line, per hour until it resets ──
usage = {n: opq.usage(opq.account_dir(n)) for n in NAMES}
view = opq_pickup.accounts_view(con, opq.config(), "away", usage)
sp = {v["name"]: (v["spare"], round(v["urgency"], 2)) for v in view}
check("spare is up to the weekly no-new-work line", sp["fourth"][0] == 73 and sp["third"][0] == 20 and sp["main"][0] == 0 and sp["second"][0] == 58, sp)
order = opq_pickup.pool_order(view)
check("tonight's order: most spare per hour first; nothing spare and handed over left out", order == ["fourth", "second", "third"], order)

# ── q-dispatch --explain with stand-in usage ──
for i in range(3):
    q("add", f"work {i}", "--go")


def explain():
    env = {**os.environ}
    r = subprocess.run([sys.executable, str(HERE / "q-dispatch"), "--explain", "--json"], capture_output=True, text=True, timeout=120, env=env)
    return json.loads(r.stdout) if r.returncode == 0 and r.stdout.strip().startswith("{") else {"error": r.stdout + r.stderr}


p = explain()
starts = [x.get("next") for x in p.get("line", [])]
check("by night: the first starts on the seat with the most spare per hour", starts[:1] == ["fourth"], (starts, p.get("error")))
check("… never on the handed-over seat", "fifth" not in starts, starts)
acc = {a["name"]: a for a in p["rules"]["accounts"]}
check("… the explain names tonight's order", acc["fourth"]["order"] == 1 and acc["fifth"]["order"] is None and acc["fifth"]["mode"] == "handed", acc["fourth"])
r = subprocess.run([sys.executable, str(HERE / "q-dispatch"), "--explain"], capture_output=True, text=True, timeout=120)
check("… and says it in words", "#1 tonight: 73 spare to its 85% line" in r.stdout and "handed over" in r.stdout, r.stdout[:1500])

Path(f"{T}/config").write_text(BASE + "OFF_HOURS=00:00-00:01\n" + "\n".join(
    line for line in Path(f"{T}/config").read_text().splitlines() if line.startswith(("ACCOUNT_", "LAUNCH_CAP_7D", "HARD_CAP_7D"))) + "\n")
stand_in({"fourth": (90, 12, 9)})  # by day, with fourth's 5 hours full: what's left? (by day only "now" work starts)
q("add", "now work", "--now")
p = explain()
starts = [x.get("next") for x in p.get("line", []) if x.get("next")]
check("by day: a nights-only seat is skipped", "third" not in starts and starts, (starts, p.get("error")))
acc = {a["name"]: a for a in p["rules"]["accounts"]}
check("… and says why", acc["third"]["short"] == "third: nights only", acc["third"])

Path(f"{T}/config").write_text(Path(f"{T}/config").read_text().replace("OFF_HOURS=00:00-00:01", "OFF_HOURS=00:00-00:00"))
stand_in({"fourth": (90, 12, 9), "second": (90, 27, 120), "third": (0, 62, 48)})  # third past its owner's line
p = explain()
starts = [x.get("next") for x in p.get("line", []) if x.get("next")]
check("at night with third past 60%: nothing goes past the owner's reserve", "third" not in starts, starts)

# ── take back; rename carries the mode ──
r = q("account", "take", "third")
cfg = opq.config()
check("take third back: pool again, its week's caps back to its 5-hour ones", r.returncode == 0 and "back in the pool" in r.stdout
      and opq.account_mode("third", cfg) == "pool" and opq.caps("third", cfg)["seven_day"] == opq.caps("third", cfg)["five_hour"], (r.stdout, opq.caps("third", cfg)))
r = q("account", "rename", "fifth", "content")
check("rename carries the mode and owner", opq.account_mode("content") == "handed" and opq.owners().get("content") == "Content team", opq.config().get("ACCOUNT_MODES"))
rows = json.loads(q("accounts", "--json").stdout)
check("q accounts --json has the mode", {x["name"]: x["mode"] for x in rows}.get("content") == "handed", rows)
out = q("accounts").stdout
check("q accounts shows the mode column", "handed over" in out and "mode" in out.splitlines()[0], out)

print("pool: " + ("ok" if not fails else f"{fails} failed"))
sys.exit(1 if fails else 0)
