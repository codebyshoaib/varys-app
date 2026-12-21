#!/usr/bin/env python3
"""The account-limit policy and the machine's resource levels, as tables. Run: tests/sandbox.sh python3 tests/test_policy.py"""
import os as _o, pwd as _pw, sys as _s  # #430 home guard: tests write fake logins under HOME, so never a real one
_h, _sb = _o.path.realpath(_o.environ.get("HOME") or "/nonexistent"), _o.path.realpath(_o.environ.get("SANDBOX") or "/nonexistent")
if not _o.environ.get("SANDBOX") or not (_h + "/").startswith(_sb + "/") or _h == _o.path.realpath(_pw.getpwuid(_o.getuid()).pw_dir):
    raise SystemExit("REFUSING to run %s: it writes fake logins under HOME (%s). Run it in a sandbox: tests/sandbox.sh python3 %s (or tests/run-unit.sh <name>)" % (_s.argv[0], _h, _s.argv[0]))
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import opq  # noqa: E402

# Two accounts, as setup.sh writes them for someone with a second login: the first keeps its last 10%,
# the second goes to 95 / 98.
CFG = {**opq.DEFAULTS, "ACCOUNTS": "main=~/.claude,second=~/.claude2", "LAUNCH_CAP": "main=85,second=95",
       "HARD_CAP": "main=90,second=98"}
fails = 0


def check(name, got, want):
    global fails
    if got != want:
        fails += 1
        print(f"FAIL {name}: got {got!r}, want {want!r}")


def u(five, week, locked=False):
    return {"ok": True, "five_hour": five, "seven_day": week, "locked": locked}


# main: no new work from 85% of EITHER window; pause at 90%. second: 95 / 98.
for name, usage, launch, hard in [
    ("main", u(10, 50), True, False),
    ("main", u(84.9, 20), True, False),
    ("main", u(85, 20), False, False),       # 5-hour at the launch cap
    ("main", u(20, 86), False, False),       # weekly at the launch cap
    ("main", u(89, 89), False, False),
    ("main", u(90, 10), False, True),        # 5-hour at the hard cap: pause
    ("main", u(10, 95), False, True),        # weekly past it
    ("main", u(10, 10, locked=True), False, True),
    ("second", u(94, 50), True, False),
    ("second", u(95, 50), False, False),
    ("second", u(50, 98), False, True),
]:
    p = opq.usage_policy(name, usage, CFG)
    check(f"{name} {usage}", (p["launch"], p["hard"]), (launch, hard))

p = opq.usage_policy("main", {"ok": False}, CFG)
check("unknown usage launches (capped at 1 by the dispatcher) and never pauses", (p["launch"], p["hard"], p["unknown"]), (True, False, True))

# The weekly window can have caps of its own (LAUNCH_CAP_7D / HARD_CAP_7D); an account they don't name keeps
# LAUNCH_CAP / HARD_CAP for both windows. (4 Nov: main may use its whole week before it resets, 5-hour to 95%.)
WCFG = dict(CFG, LAUNCH_CAP="main=90,second=95", HARD_CAP="main=95,second=98", LAUNCH_CAP_7D="main=95", HARD_CAP_7D="main=100")
for name, usage, launch, hard in [
    ("main", u(50, 94.9), True, False),      # weekly past the 5-hour launch cap, under its own
    ("main", u(50, 96), False, False),       # weekly past its launch cap: nothing new starts, nothing pauses
    ("main", u(50, 99.9), False, False),     # running work carries on to the end of the week
    ("main", u(50, 100), False, True),       # the week used up
    ("main", u(91, 50), False, False),       # the 5-hour window keeps its own caps
    ("main", u(95, 50), False, True),
    ("second", u(50, 98), False, True),      # not named by the weekly caps: HARD_CAP for the week too
]:
    p = opq.usage_policy(name, usage, WCFG)
    check(f"weekly caps {name} {usage}", (p["launch"], p["hard"]), (launch, hard))
p = opq.usage_policy("main", u(50, 97), WCFG)
check("the why names the weekly window and its own cap", ("weekly" in p["why"], "95%" in p["why"]), (True, True))
check("caps() per window", opq.caps("main", WCFG), {"five_hour": (90.0, 95.0), "seven_day": (95.0, 100.0)})
check("caps() without weekly caps", opq.caps("second", CFG), {"five_hour": (95.0, 98.0), "seven_day": (95.0, 98.0)})


def r(mem=16.0, psi60=0.0, full10=0.0, load=1.0, cores=8, disk=100.0, swap=100, total=32.0, swap_total=8.0):
    return {"mem_avail_gb": mem, "mem_total_gb": total, "psi_some60": psi60, "psi_full10": full10, "load1": load, "cores": cores,
            "disk_free_gb": disk, "swap_used_pct": swap, "swap_total_gb": swap_total}


for label, res, want in [
    ("healthy, swap full", r(), "ok"),                       # half free: full swap only raises the lines
    ("memory under the launch line", r(mem=4.5, swap=10), "tight"),     # 14% < 18%
    ("memory critical", r(mem=3.5, swap=10), "critical"),               # 11% < 12%
    ("pressure", r(psi60=12), "tight"),
    ("stalled, half the memory free: not an emergency (#70)", r(full10=30), "ok"),
    ("stalled and under the hold line: pause", r(mem=5.0, full10=30), "critical"),
    ("cpu load", r(load=12.5, cores=8), "tight"),
    ("cpu load just under", r(load=11.9, cores=8), "ok"),
    ("disk", r(disk=5), "tight"),
]:
    check(label, opq.resource_level(res, CFG)[0], want)

# ── #57: the lines are a share of installed RAM, so the same settings fit any machine ──
# 18% to start anything, 12% before the newest is paused; MemTotal is the whole (zram lives inside it) and swap's free
# space never counts as free memory. Swap 90% full or more raises both lines by half (27% / 18%).
for label, res, want in [
    ("32 GB, 6.4 GB free (20%): ok", r(mem=6.4, swap=50), "ok"),
    ("32 GB, 5.4 GB free (17%): tight", r(mem=5.4, swap=50), "tight"),
    ("32 GB, 3.7 GB free (11.6%): critical", r(mem=3.7, swap=50), "critical"),
    ("8 GB, 1.6 GB free (20%): ok, the same rule", r(mem=1.6, total=8, swap=50), "ok"),
    ("8 GB, 0.9 GB free (11%): critical", r(mem=0.9, total=8, swap=50), "critical"),
    ("64 GB, 10 GB free (15.6%): tight", r(mem=10, total=64, swap=0), "tight"),
    ("swap 90% full: hold under 27%", r(mem=8.0, swap=90), "tight"),          # 25% free
    ("swap full: pause under 18%", r(mem=5.6, swap=100), "critical"),         # 17.5% free
    ("swap 89%: the usual lines", r(mem=5.9, swap=89), "ok"),                 # 18.4% free
    ("no swap at all: the usual lines", r(mem=5.9, swap=0, swap_total=0), "ok"),
    ("this morning, 11:03 (4.6 of 31 GB, swap full): paused", r(mem=4.6, total=31, swap=100), "critical"),
    ("this morning, 10:41 (9.1 of 31 GB, swap full): held", r(mem=9.1, total=31, swap=100), "ok"),
    ("this morning, 10:30 (6.7 of 31 GB, swap full): held, not paused", r(mem=6.7, total=31, swap=100), "tight"),
]:
    check(label, opq.resource_level(res, CFG)[0], want)

lvl, why = opq.resource_level(r(mem=5.4, swap=50), CFG)
# the free share is rounded down, so a reading under a line never shows as the line itself
check("the reason says GB and %", why, "5.4 GB (16%) memory free (hold under 18%)")
lvl, why = opq.resource_level(r(mem=3.7, swap=50), CFG)
check("the critical reason says GB and %", why, "only 3.7 GB (11%) memory free (pause under 12%)")
lvl, why = opq.resource_level(r(mem=8.0, swap=95), CFG)
check("raised lines say why", why, "8.0 GB (25%) memory free (hold under 27%: swap is full)")

ml = opq.memory_lines(r(mem=11.2, total=31, swap=40), CFG)
check("memory_lines", (ml["free_pct"], ml["hold_pct"], ml["pause_pct"], ml["raised"], ml["hold_gb"], ml["pause_gb"]), (36, 18, 12, False, 5.6, 3.7))
ml = opq.memory_lines(r(mem=11.2, total=31, swap=95), CFG)
check("memory_lines raised", (ml["hold_pct"], ml["pause_pct"], ml["raised"], ml["base_hold_pct"]), (27, 18, True, 18))
check("the machine line", opq.memory_text(r(mem=11.2, total=31, swap=40), CFG),
      "memory: 11.2 of 31 GB free (36%) · hold under 18% · pause under 12%")

# the old GB keys still count for a config that has them (uncommented), as their share of this machine
OLD = {**CFG, "MEM_LAUNCH_GB": "6", "MEM_CRITICAL_GB": "4"}
ml = opq.memory_lines(r(mem=11.2, total=32, swap=10), OLD)
check("old GB keys read as %", (ml["hold_pct"], ml["pause_pct"], ml["from_gb"]), (18.8, 12.5, True))
check("old GB keys: 5.9 GB free is tight", opq.resource_level(r(mem=5.9, swap=10), OLD)[0], "tight")
check("old GB keys: 3.9 GB free is critical", opq.resource_level(r(mem=3.9, swap=10), OLD)[0], "critical")
check("a PCT key set beside an old GB key wins", opq.memory_lines(r(swap=10), {**OLD, "MEM_LAUNCH_PCT": "20", "MEM_CRITICAL_PCT": "10"})["hold_pct"], 20)
check("…and the pause line too", opq.memory_lines(r(swap=10), {**OLD, "MEM_LAUNCH_PCT": "20", "MEM_CRITICAL_PCT": "10"})["pause_pct"], 10)
check("no PCT keys in the settings: 18 / 12", (opq.DEFAULTS["MEM_LAUNCH_PCT"], opq.DEFAULTS["MEM_CRITICAL_PCT"]), ("18", "12"))
check("the GB keys are no longer defaults", "MEM_LAUNCH_GB" in opq.DEFAULTS, False)

# ── #70: a fair guard. Stalls the queue's own caps cause (its slice's memory.pressure) are left out, and pressure
# pauses only when free memory is short as well. Replays of real readings on this 31 GB PC.
GB31 = dict(total=31.0)


def rs(slice_full10=None, slice_some60=None, **kw):
    """A reading with the queue slice's own pressure (None: no slice here, as on macOS or without caps)."""
    x = r(**kw)
    if slice_full10 is not None:
        x.update(slice_full10=slice_full10, slice_some60=slice_some60 if slice_some60 is not None else 0.0)
    return x


R1329 = rs(mem=17.7, swap=23, psi60=52.5, full10=30.0, slice_full10=29.0, slice_some60=50.5, load=42.9, cores=8, **GB31)
R1413 = rs(mem=18.0, swap=25, psi60=45.0, full10=32.0, slice_full10=30.5, slice_some60=43.0, load=20.0, cores=8, **GB31)
for label, res in (("9 Nov 13:29 (17.7 of 31 GB free, stalls 30%, the queue's own 29%)", R1329),
                   ("9 Nov 14:13 (18 of 31 GB free, stalls 32%, the queue's own 30.5%)", R1413)):
    lvl, why = opq.resource_level(res, CFG)
    check(f"{label}: not critical", lvl, "tight")
    check(f"{label}: tight only by CPU load", why.startswith("CPU load") and "pressure" not in why, True)
for label, res in (("7 Nov 11:22 (1.9 of 31 GB free)", rs(mem=1.9, swap=100, full10=12, slice_full10=2, **GB31)),
                   ("7 Nov 11:33 (1.3 of 31 GB free)", rs(mem=1.3, swap=100, full10=40, slice_full10=1, **GB31))):
    check(f"{label}: still critical", opq.resource_level(res, CFG)[0], "critical")
check("outside pressure 30% with 16% free: critical",
      opq.resource_level(rs(mem=5.0, swap=50, full10=35, slice_full10=5, **GB31), CFG)[0], "critical")
check("outside pressure 30% with 20% free: not critical",
      opq.resource_level(rs(mem=6.3, swap=50, full10=35, slice_full10=5, **GB31), CFG)[0], "ok")
check("stalls that are nearly all the queue's own, 16% free: not critical (the free-memory rule holds)",
      opq.resource_level(rs(mem=5.0, swap=50, full10=35, slice_full10=33, **GB31), CFG), ("tight", "5.0 GB (16%) memory free (hold under 18%)"))
check("no slice (macOS, no caps): outside pressure is the machine's, and still needs free memory short",
      (opq.resource_level(rs(mem=5.0, swap=50, full10=30, **GB31), CFG)[0], opq.resource_level(rs(mem=17.7, swap=50, full10=30, **GB31), CFG)[0]),
      ("critical", "ok"))
check("the hold on pressure leaves the queue's own out too",
      opq.resource_level(rs(psi60=40, slice_some60=35, slice_full10=0), CFG)[0], "ok")
check("… and holds on what is left", opq.resource_level(rs(psi60=40, slice_some60=20, slice_full10=0), CFG), ("tight", "memory pressure 20% outside the queue"))
check("outside pressure is never under 0", opq.outside_pressure(rs(psi60=5, full10=1, slice_some60=9, slice_full10=4)), {"some60": 0.0, "full10": 0.0})
lvl, why = opq.resource_level(rs(mem=5.0, swap=50, full10=35, slice_full10=5, **GB31), CFG)
check("the stall rule's reason names it", why, "memory pressure 30% outside the queue with only 5.0 GB (16%) free (pause at 25% under 18% free)")

# ── one rule list: the dashboard, q health, --explain and pause events all read it ──
rules = opq.guard_rules(R1329, CFG)
check("the rules, in order", [(x["key"], x["group"]) for x in rules],
      [("free_pause", "pause"), ("stall_pause", "pause"), ("free_hold", "hold"), ("stall_hold", "hold"), ("cpu", "hold"), ("disk", "hold")])
check("13:29: only CPU load fired", [x["key"] for x in rules if x["fired"]], ["cpu"])
check("each rule has its text and where it stands now", all(x["text"] and x["short"] and x["now"] for x in rules), True)
by = {x["key"]: x for x in rules}
check("the pause line in words", (by["free_pause"]["text"], by["free_pause"]["now"]), ("Free memory is under 12%", "57% free"))
check("the stall rule in words", by["stall_pause"]["text"], "The machine stalls 25%+ and free memory is under 18%")
check("… with the queue's own stalls left out", by["stall_pause"]["now"], "stalls 1% (the queue's own 29% left out) · 57% free")
check("CPU load in words, and who goes past it", (by["cpu"]["text"], by["cpu"]["now"]),
      ("CPU load is over 1.5 a core", '5.4 a core (42.9 on 8) · P0 and "now" still start'))
check("soft rules: CPU load and pressure (P0 and now go past them)", [x["key"] for x in rules if x["soft"]], ["stall_hold", "cpu"])
pool = opq.guard_rules({**R1329, "pool_used": int(11.4 * opq.GIB), "pool_high": int(15.5 * opq.GIB), "session_high": int(3.1 * opq.GIB)}, CFG)
check("with caps: one more session against the queue's slice", [x["key"] for x in pool][-1], "pool")
pr = pool[-1]
check("the slice rule in words", (pr["text"], pr["now"], pr["fired"], pr["soft"]),
      ("One more session would pass the queue's 15.5 GB", "11.4 + 3.1 GB = 14.5 GB", False, False))
pr = opq.guard_rules({**R1329, "pool_used": int(13.5 * opq.GIB), "pool_high": int(16 * opq.GIB), "session_high": int(3.2 * opq.GIB)}, CFG)[-1]
check("the slice rule fires, with today's hold text", (pr["fired"], pr["why"]),
      (True, "queue sessions use 13.5 of 16.0 GB together; one more could pass it"))
check("resource_level reads the same list (the slice rule holds)",
      opq.resource_level({**r(), "pool_used": int(13.5 * opq.GIB), "pool_high": int(16 * opq.GIB), "session_high": int(3.2 * opq.GIB)}, CFG),
      ("tight", "queue sessions use 13.5 of 16.0 GB together; one more could pass it"))

# ── #70 defaults, re-checked on a 31 GB PC: sessions 16 / 24, the queue 60 / 70; the guard lines stay ──
check("defaults: each session 16 / 24, the queue 60 / 70",
      tuple(opq.DEFAULTS[k] for k in ("SESSION_MEM_HIGH_PCT", "SESSION_MEM_MAX_PCT", "QUEUE_MEM_HIGH_PCT", "QUEUE_MEM_MAX_PCT")), ("16", "24", "60", "70"))
check("defaults: the guard lines and swap stay",
      tuple(opq.DEFAULTS[k] for k in ("MEM_LAUNCH_PCT", "MEM_CRITICAL_PCT", "PSI_CRITICAL", "PSI_LAUNCH", "SESSION_SWAP_MAX_PCT")), ("18", "12", "25", "10", "5"))

print("policy ok" if not fails else f"{fails} failure(s)")
sys.exit(1 if fails else 0)
