#!/usr/bin/env python3
"""#263: the sessions module (every background session goes through it) and the portable module (the lock and the
liveness check), on the sandbox's own tmux server. What Varys and the rc commands rely on:

  start (a list or a command line; a clean environment; a size; kept after it ends), alive / names / panes / pid /
  created / cwd, read (plain, with colours, with scrollback, joined), type (literal and as one bracketed paste), keys,
  exited and keep_on_exit, clear, close; an exact name (q7 never reaches q70); a missing session reads None, not an
  error; the command line install.sh uses. portable: an exclusive lock across processes, a non-blocking one that
  refuses at once, pid_alive never signalling. Run in a sandbox: tests/sandbox.sh python3 tests/unit/test_sessions.py
"""
from __future__ import annotations
import os as _o, pwd as _pw, sys as _s  # #430 home guard: tests write fake logins under HOME, so never a real one
_h, _sb = _o.path.realpath(_o.environ.get("HOME") or "/nonexistent"), _o.path.realpath(_o.environ.get("SANDBOX") or "/nonexistent")
if not _o.environ.get("SANDBOX") or not (_h + "/").startswith(_sb + "/") or _h == _o.path.realpath(_pw.getpwuid(_o.getuid()).pw_dir):
    raise SystemExit("REFUSING to run %s: it writes fake logins under HOME (%s). Run it in a sandbox: tests/sandbox.sh python3 %s (or tests/run-unit.sh <name>)" % (_s.argv[0], _h, _s.argv[0]))

import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RS = ROOT / "skills/session-tools/scripts"
sys.path.insert(0, str(RS))
if not os.environ.get("TMUX_TMPDIR"):
    sys.exit("run it in a sandbox (tests/sandbox.sh): it starts tmux sessions")
import portable  # noqa: E402
import sessions  # noqa: E402

OK, BAD = [], []
T = Path(os.environ.get("TMPDIR") or "/tmp") / "sess-test"
T.mkdir(parents=True, exist_ok=True)


def check(label, cond, detail=""):
    (OK if cond else BAD).append(label)
    print(("ok    " if cond else "FAIL  ") + label + ("" if cond else f"\n      {detail!r}"))


def wait(fn, secs=8.0):
    end = time.time() + secs
    while time.time() < end:
        v = fn()
        if v:
            return v
        time.sleep(0.1)
    return fn()


# ── start, list, read ─────────────────────────────────────────────────────────────────────────
check("nothing running: panes() is {}", sessions.panes() == {})
check("…a missing session reads None, its pid None, alive False", (sessions.read("nope"), sessions.pid("nope"), sessions.alive("nope"))
      == (None, None, False))
ok = sessions.start("q7-cat", ["cat"], cwd=str(T), size=(100, 20))
check("start: a list of words", ok and wait(lambda: sessions.alive("q7-cat")))
check("…names() and panes() have it", "q7-cat" in sessions.names() and "q7-cat" in sessions.panes())
check("…its pid is the process it started", (sessions.pid("q7-cat") or "").isdigit() and portable.pid_alive(sessions.pid("q7-cat")))
check("…created is about now", abs((sessions.created("q7-cat") or 0) - time.time()) < 30, sessions.created("q7-cat"))
check("…its folder", os.path.realpath(sessions.cwd("q7-cat") or "") == os.path.realpath(str(T)), sessions.cwd("q7-cat"))
check("…an exact name: q7 is not q7-cat", not sessions.alive("q7") and sessions.read("q7") is None)

sessions.type("q7-cat", "hello there")
sessions.keys("q7-cat", "Enter")
check("type + keys: the line reaches the program (cat echoes it)", wait(lambda: (sessions.read("q7-cat") or "").count("hello there") >= 2),
      sessions.read("q7-cat"))
sessions.type("q7-cat", "one\ntwo", paste=True)
sessions.keys("q7-cat", "C-m")
check("type(paste=True): newlines arrive inside one paste", wait(lambda: "two" in (sessions.read("q7-cat") or "")), sessions.read("q7-cat"))

# a coloured screen, scrollback and a long wrapped line
script = T / "colour.sh"
script.write_text("printf '\\033[2mdim words\\033[0m\\n'; for i in $(seq 1 60); do echo line$i; done; "
                  "printf 'https://example.com/%0200d\\n' 0; sleep 60\n")
sessions.start("q8-screen", f"sh {script}", size=(80, 20))
wait(lambda: "example.com" in (sessions.read("q8-screen") or ""))
plain, coloured = sessions.read("q8-screen") or "", sessions.read("q8-screen", colours=True) or ""
check("read: plain text has no escape codes", "\x1b[" not in plain and "line60" in plain, plain[-200:])
check("read(colours=True): the escape codes stay", "\x1b[" in sessions.read("q8-screen", colours=True, history="all"), coloured[-200:])
check("read(history=…): lines above the screen too", "line1\n" in (sessions.read("q8-screen", history=100) or "")
      and "line1\n" not in plain)
check("read(join=True): a wrapped line comes back whole", "0" * 200 in (sessions.read("q8-screen", join=True) or ""))

# a clean environment (env=): nothing of the caller's leaks in
os.environ["LEAKY"] = "1"
sessions.start("q9-env", f"env > {T}/env.txt; sleep 60", env={"HOME": os.environ["HOME"], "PATH": os.environ["PATH"], "MINE": "yes"})
env = wait(lambda: (T / "env.txt").exists() and (T / "env.txt").read_text())
check("start(env=…): the session's whole environment", env and "MINE=yes" in env and "LEAKY" not in env, env)

# kept after its program ends, then let go
sessions.start("q10-dies", "echo bye; sleep 1; exit 3", keep_on_exit=True)  # (one that ends at once beats the option: as before)
check("keep_on_exit: the session stays with its last screen", wait(lambda: sessions.exited("q10-dies")) and "bye" in (sessions.read("q10-dies", history="all") or ""))
sessions.keep_on_exit("q10-dies", False)
sessions.close("q10-dies")
check("…and goes when closed", wait(lambda: not sessions.alive("q10-dies")))

# clear and close
check("clear: the scrollback is forgotten", sessions.clear("q8-screen") and "line1\n" not in (sessions.read("q8-screen", history="all") or ""))
check("close", sessions.close("q7-cat") and sessions.wait_gone("q7-cat", 5))
check("close of a missing session: False, no error", sessions.close("q7-cat") is False)

# hints and what the backend needs
check("attach_hint / detach_hint", sessions.attach_hint("w3") == "tmux attach -t w3" and sessions.detach_hint() == "Ctrl-b d")
check("missing(): tmux is here", sessions.missing() == [])
check("version(): tmux N", sessions.version().startswith("tmux "), sessions.version())

# the command line (install.sh)
cli = [sys.executable, str(RS / "sessions.py")]
check("sessions.py alive", subprocess.run(cli + ["alive", "q8-screen"]).returncode == 0
      and subprocess.run(cli + ["alive", "nope"]).returncode == 1)
check("sessions.py names", "q8-screen" in subprocess.run(cli + ["names"], capture_output=True, text=True).stdout.split())
check("sessions.py hint", subprocess.run(cli + ["hint", "x"], capture_output=True, text=True).stdout.strip() == "tmux attach -t x")
check("sessions.py close", subprocess.run(cli + ["close", "q8-screen"]).returncode == 0 and not sessions.alive("q8-screen"))

# another backend's name: refused at import, not silently tmux
r = subprocess.run([sys.executable, "-c", f"import sys; sys.path.insert(0, {str(RS)!r}); import sessions"],
                   env={**os.environ, "SESSIONS_BACKEND": "conpty"}, capture_output=True, text=True)
check("SESSIONS_BACKEND=<unknown>: refused at import", r.returncode != 0 and "no backend" in r.stderr, r.stderr[-200:])

# ── portable ──────────────────────────────────────────────────────────────────────────────────
check("pid_alive: this process", portable.pid_alive(os.getpid()))
p = subprocess.Popen(["true"])
p.wait()
check("pid_alive: one that ended", not portable.pid_alive(p.pid))
check("pid_alive: nonsense", not any(portable.pid_alive(x) for x in (None, "", "abc", 0, -1)))

lock = T / "x.lock"
holder = subprocess.Popen([sys.executable, "-c", f"import sys, time; sys.path.insert(0, {str(RS)!r}); import portable\n"
                           f"with portable.locked({str(lock)!r}):\n print('held', flush=True); time.sleep(3)"],
                          stdout=subprocess.PIPE, text=True)
holder.stdout.readline()
try:
    with portable.locked(lock, wait=False):
        refused = False
except BlockingIOError:
    refused = True
check("locked(wait=False): refused at once while another process holds it", refused)
t0 = time.time()
with portable.locked(lock):
    waited = time.time() - t0
check("locked(): waits for it, then has it", waited > 0.5, waited)
holder.wait()
f = portable.hold(lock, wait=False)
try:
    portable.hold(lock, wait=False)
    again = False
except BlockingIOError:
    again = True
f.close()
check("hold(): kept while the file is open, refused to a second taker (flock is per open file)", again)
log = T / "detached.log"
portable.detach(log, ["sh", "-c", "echo $$; ps -o sid= -p $$"]).wait()
check("detach: runs in a session of its own, output to the log", wait(lambda: log.exists() and log.read_text().strip()))

for n in list(sessions.panes()):
    sessions.close(n)
print(f"\n{len(OK)} passed, {len(BAD)} failed")
sys.exit(1 if BAD else 0)
