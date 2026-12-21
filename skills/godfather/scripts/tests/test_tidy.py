#!/usr/bin/env python3
"""#263 quick win 5: the tick stops the scopes of closed sessions and prunes old scratch folders (opq_tidy).

Run: tests/sandbox.sh python3 tests/test_tidy.py"""
import os as _o, pwd as _pw, sys as _s  # #430 home guard: tests write fake logins under HOME, so never a real one
_h, _sb = _o.path.realpath(_o.environ.get("HOME") or "/nonexistent"), _o.path.realpath(_o.environ.get("SANDBOX") or "/nonexistent")
if not _o.environ.get("SANDBOX") or not (_h + "/").startswith(_sb + "/") or _h == _o.path.realpath(_pw.getpwuid(_o.getuid()).pw_dir):
    raise SystemExit("REFUSING to run %s: it writes fake logins under HOME (%s). Run it in a sandbox: tests/sandbox.sh python3 %s (or tests/run-unit.sh <name>)" % (_s.argv[0], _h, _s.argv[0]))
import os
import sys
import tempfile
import time
from pathlib import Path

T = tempfile.mkdtemp(prefix="tidy-")
HERE = Path(__file__).resolve().parent.parent
os.environ.update(OPQ_DB=f"{T}/q.db", OPQ_STATE=f"{T}/state", OPQ_CONFIG=f"{T}/config", OPQ_DATA=T, OPQ_NO_KICK="1")
Path(T, "config").write_text("")
sys.path.insert(0, str(HERE))
import opq  # noqa: E402
import opq_tidy as tidy  # noqa: E402

fails = 0


def check(name, got, want):
    global fails
    if got != want:
        fails += 1
        print(f"FAIL {name}: got {got!r}, want {want!r}")


# ── scopes ───────────────────────────────────────────────────────────────────────────────────
units = [("vyq-q10-open-task.scope", 9999), ("vyq-q11-closed-task.scope", 9999), ("vyq-q12-young-one.scope", 30),
         ("vyq-q13-old-12345.scope", 9999), ("vyq-q14-open-12345.scope", 9999), ("vyq-p15-planner.scope", 9999),
         ("vyq-godfather.scope", 9999), ("rc-godfather-4242.scope", 9999), ("vyq-q1-a.scope", 9999)]
got = tidy.stale_scopes(units, {"q10-open-task", "q14-open", "q1-a-longer"}, 0)
check("only queue scopes with no open session, old enough", sorted(got),
      ["vyq-p15-planner.scope", "vyq-q1-a.scope", "vyq-q11-closed-task.scope", "vyq-q13-old-12345.scope"])
check("a younger scope is left (it may be starting)", "vyq-q12-young-one.scope" in got, False)
check("a pid-suffixed scope of an open session is kept", "vyq-q14-open-12345.scope" not in got, True)
check("Varys's own and rc- scopes are never queue scopes", [u for u in got if "godfather" in u], [])

con = opq.db()
t0 = opq.now()
con.execute("INSERT INTO tasks(id, title, status, stake, hands, size, created_at, updated_at, session) "
            "VALUES (20,'t','running','build','solo','S',?,?,'q20-live')", (t0, t0))
opq_units = [("vyq-q20-live.scope", 9999), ("vyq-q21-gone.scope", 9999)]
tidy.list_scopes = lambda: opq_units
opq.open_sessions = lambda: {}
stopped = []
import subprocess  # noqa: E402
real_run = subprocess.run
subprocess.run = lambda cmd, **kw: (stopped.append(cmd), subprocess.CompletedProcess(cmd, 0, "", ""))[1]
lines = tidy.reap_scopes(con)
subprocess.run = real_run
check("a running task's scope is kept even if tmux listed nothing", [c[-1] for c in stopped], ["vyq-q21-gone.scope"])
check("…and the log says so", lines, ["stopped vyq-q21-gone.scope: its session is closed"])
check("--no-block", "--no-block" in stopped[0], True)

# ── scratchpads ──────────────────────────────────────────────────────────────────────────────
root = Path(T, "claude-1000")
now = time.time()


def mk(proj, sess, age_h, size=1000):
    d = root / proj / sess / "scratchpad"
    d.mkdir(parents=True)
    f = d / "x.txt"
    f.write_text("x" * size)
    old = now - age_h * 3600
    os.utime(f, (old, old)); os.utime(d, (old, old)); os.utime(d.parent, (old, old))


mk("-home-a", "old-session", 100)
mk("-home-a", "fresh-session", 1)
mk("-home-b", "mixed", 100)
(root / "-home-b" / "mixed" / "scratchpad" / "new.txt").write_text("new")  # one fresh file keeps the whole session
(root / "stray.txt").write_text("not a project")
(root / "-home-c").mkdir()
os.symlink(T, root / "-home-c" / "link")
n, size = tidy.prune_scratch(48, root=root, now=now, dry=True)
check("dry run: counts, deletes nothing", (n, (root / "-home-a" / "old-session").exists()), (1, True))
n, size = tidy.prune_scratch(48, root=root, now=now)
check("one session untouched for 100 h goes", (n, size >= 1000), (1, True))
check("…the folder is gone", (root / "-home-a" / "old-session").exists(), False)
check("a fresh one stays", (root / "-home-a" / "fresh-session").exists(), True)
check("one with a fresh file in it stays", (root / "-home-b" / "mixed").exists(), True)
check("a stray file and a symlink are left", ((root / "stray.txt").exists(), (root / "-home-c" / "link").is_symlink(), Path(T).exists()), (True, True, True))
check("keep_hours 0 never prunes", tidy.prune_scratch(0, root=root, now=now + 10**7), (0, 0))

# ── tick: scratch at most every 6 hours ──────────────────────────────────────────────────────
os.environ["OPQ_SCRATCH_ROOT"] = str(root)
mk("-home-d", "ancient", 500)
opq_units.clear()
out = tidy.tick(con)
check("tick prunes once", any("removed 1" in x for x in out), True)
mk("-home-d", "ancient2", 500)
check("…and not again within 6 h", [x for x in tidy.tick(con) if "scratch" in x], [])
check("SCRATCH_KEEP_HOURS default", opq.DEFAULTS["SCRATCH_KEEP_HOURS"], "48")

print("tidy ok" if not fails else f"{fails} FAILED")
sys.exit(1 if fails else 0)
