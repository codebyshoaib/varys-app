#!/usr/bin/env python3
"""#57 end to end in the sandbox (tests/run-unit.sh): the tick launches a worker and Varys through the real rc-new and
start_tmux, with the stand-in claude and the sandbox's stand-in systemd-run (which logs its arguments and runs what a
scope wraps). The worker's command goes through `systemd-run --scope --slice=varys-queue.slice --unit=vyq-<name>`
with MemoryHigh, MemoryMax, MemorySwapMax and OOMPolicy=continue; Varys's never does. Run: tests/sandbox.sh python3 …"""
import os as _o, pwd as _pw, sys as _s  # #430 home guard: tests write fake logins under HOME, so never a real one
_h, _sb = _o.path.realpath(_o.environ.get("HOME") or "/nonexistent"), _o.path.realpath(_o.environ.get("SANDBOX") or "/nonexistent")
if not _o.environ.get("SANDBOX") or not (_h + "/").startswith(_sb + "/") or _h == _o.path.realpath(_pw.getpwuid(_o.getuid()).pw_dir):
    raise SystemExit("REFUSING to run %s: it writes fake logins under HOME (%s). Run it in a sandbox: tests/sandbox.sh python3 %s (or tests/run-unit.sh <name>)" % (_s.argv[0], _h, _s.argv[0]))
import os
import shutil
import subprocess
import sys
from importlib.machinery import SourceFileLoader
from pathlib import Path

HOME = Path.home()
assert "godfather-tests" in str(HOME) or os.environ.get("SANDBOX"), "run me through tests/run-unit.sh (a throwaway HOME)"
CALLS = Path(os.environ["SANDBOX"]) / "calls.log"
HERE = Path(__file__).resolve().parent.parent
ROOT = HERE.parent.parent.parent
RS = ROOT / "skills/session-tools/scripts"
T = HOME / "q"
T.mkdir()
(HOME / ".local/bin").mkdir(parents=True)
VBIN = HOME / ".local/share/varys-app/bin"  # Varys: its commands live here, not in ~/.local/bin
VBIN.mkdir(parents=True)
for c in ("rc-new", "rc-close"):
    (VBIN / c).symlink_to(RS / c)
shutil.copy(ROOT / "tests/fakes/claude", HOME / ".local/bin/claude")
(HOME / ".local/bin/claude").chmod(0o755)
(HOME / ".claude").mkdir()
(HOME / "proj").mkdir()
os.environ.update(PATH=f"{VBIN}:{HOME / '.local/bin'}:{os.environ['PATH']}", OPQ_DB=f"{T}/q.db", OPQ_STATE=f"{T}/state",
                  OPQ_CONFIG=f"{T}/config", OPQ_DATA=str(T), OPQ_NO_KICK="1", OPQ_CAPS="on", RS_CONFIG=f"{T}/rs",
                  LOGIN_SHELL="/bin/sh", CLAUDE_BIN=str(HOME / ".local/bin/claude"))
Path(f"{T}/config").write_text(f"ACCOUNTS=main={HOME}/.claude\nTRUST_DIRS={HOME}/proj\n")
Path(f"{T}/rs").write_text(f"PROJECT_DIR={HOME}/proj\nCLAUDE_BIN={HOME}/.local/bin/claude\n")
sys.path.insert(0, str(HERE))
sys.argv = ["q-dispatch"]
import opq  # noqa: E402

qd = SourceFileLoader("qd", str(HERE / "q-dispatch")).load_module()
qd.log = lambda msg: print("  log:", msg[:300])
fails = 0


def check(name, ok, got=None):
    global fails
    if not ok:
        fails += 1
        print(f"FAIL {name}" + (f": got {got!r}" if got is not None else ""))


con = opq.db()
con.execute("INSERT INTO tasks(id, title, status, stake, hands, size, brief, created_at, updated_at) "
            "VALUES (1, 'cap me', 'ready', 'build', 'solo', 'S', 'brief: \"${USER}\" costs $5', 0, 0)")
CALLS.write_text("")
t = opq.get_task(con, 1)
check("the worker launched", qd.launch(con, opq.config(), t, "main"), CALLS.read_text())
name = opq.get_task(con, 1)["session"]
calls = CALLS.read_text().splitlines()
capped = [c for c in calls if "--slice=varys-queue.slice" in c]
c = capped[0] if capped else ""
check("its command runs in the queue's slice", bool(capped), calls)
for want in ("--scope", f"--unit=vyq-{name}", "-p MemoryHigh=", "-p MemoryMax=", "-p MemorySwapMax=", "-p OOMPolicy=continue"):
    check(f"… with {want}", f" {want}" in c, c)
want = opq.session_caps()
check("… the caps are the settings in bytes", f"MemoryHigh={opq.systemd_size(want['high'])}" in c and f"MemoryMax={opq.systemd_size(want['max'])}" in c, c)
check("the session came up (the stand-in claude, through the wrapper)", name in opq.open_sessions(), opq.open_sessions())
check("#73: a P2 worker's CPU weight is the usual 100, no quota", " -p CPUWeight=100" in c and "CPUQuota" not in c, c)

# #73: a P0 worker starts with ×1.5 memory and the CPU first; a P4 one with a quota when one is set
con.execute("INSERT INTO tasks(id, title, status, stake, hands, size, prio, brief, created_at, updated_at) "
            "VALUES (2, 'urgent', 'ready', 'fire', 'solo', 'S', 0, 'go', 0, 0)")
CALLS.write_text("")
check("the P0 worker launched", qd.launch(con, opq.config(), opq.get_task(con, 2), "main"), CALLS.read_text())
c = next((x for x in CALLS.read_text().splitlines() if "--slice=varys-queue.slice" in x), "")
p0 = opq.session_caps(None, None, opq.get_task(con, 2))
check("… its memory lines ×1.5", f"MemoryHigh={opq.systemd_size(p0['high'])}" in c and f"MemoryMax={opq.systemd_size(p0['max'])}" in c
      and p0["high"] > want["high"], c)
check("… CPU weight 400", " -p CPUWeight=400" in c, c)
Path(f"{T}/config").write_text(Path(f"{T}/config").read_text() + "SESSION_CPU_QUOTA=P4=100%\n")
con.execute("INSERT INTO tasks(id, title, status, stake, hands, size, prio, brief, created_at, updated_at) "
            "VALUES (3, 'someday', 'ready', 'explore', 'solo', 'S', 4, 'go', 0, 0)")
CALLS.write_text("")
check("the P4 worker launched", qd.launch(con, opq.config(), opq.get_task(con, 3), "main"), CALLS.read_text())
c = next((x for x in CALLS.read_text().splitlines() if "--slice=varys-queue.slice" in x), "")
check("… CPU weight 25 and its quota", " -p CPUWeight=25" in c and " -p CPUQuota=100%" in c, c)

CALLS.write_text("")
opq.GODFATHER_DIR.mkdir(parents=True, exist_ok=True)
qd.ensure_godfather(con, opq.config())
calls = CALLS.read_text().splitlines()
check("Varys launched", any("new-session" in x and " varys " in x for x in calls), calls)
check("Varys's command never runs in the slice", not any("--slice=" in x for x in calls), calls)

print("caps launch ok" if not fails else f"{fails} failure(s)")
sys.exit(1 if fails else 0)
