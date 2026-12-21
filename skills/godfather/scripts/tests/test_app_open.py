#!/usr/bin/env python3
"""`varys open` end to end on a desktop made of stand-ins (#51): with the dashboard, the timer and Varys all
stopped, one open brings all three up and opens one window; a second open raises that window (a KWin script, by the
window's process) instead of opening another; the window's wake is rate-limited; Shut down survives a tick and an
open clears it; a chat message sent while Varys is down waits and goes out once it's up.

Stand-ins on the PATH: systemctl (remembers what's started; starting the dashboard runs the real godfather-ui on a
spare port), a Chromium that records its arguments and holds its profile's lock like the real one, gdbus (records
the KWin calls), notify-send; in ~/.local/bin, rc-new / rc-close that open and close a tmux session in the sandbox's
own tmux server. Run in a sandbox (tests/run-unit.sh)."""
from __future__ import annotations
import os as _o, pwd as _pw, sys as _s  # #430 home guard: tests write fake logins under HOME, so never a real one
_h, _sb = _o.path.realpath(_o.environ.get("HOME") or "/nonexistent"), _o.path.realpath(_o.environ.get("SANDBOX") or "/nonexistent")
if not _o.environ.get("SANDBOX") or not (_h + "/").startswith(_sb + "/") or _h == _o.path.realpath(_pw.getpwuid(_o.getuid()).pw_dir):
    raise SystemExit("REFUSING to run %s: it writes fake logins under HOME (%s). Run it in a sandbox: tests/sandbox.sh python3 %s (or tests/run-unit.sh <name>)" % (_s.argv[0], _h, _s.argv[0]))

import json
import os
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

HOME = Path.home()
assert "godfather-tests" in str(HOME) or os.environ.get("SANDBOX"), "run me through tests/run-unit.sh (a throwaway HOME)"
HERE = Path(__file__).resolve().parent.parent
FAKE = HOME / "fake"
LOGS = FAKE / "logs"
for d in (FAKE / "bin", LOGS, FAKE / "units", HOME / ".local/bin", HOME / ".local/share/varys-app/bin", HOME / ".claude/sessions"):
    d.mkdir(parents=True, exist_ok=True)
s = socket.socket()
s.bind(("127.0.0.1", 0))
PORT = s.getsockname()[1]
s.close()
DATA = HOME / ".local/share/varys"
(DATA / "godfather").mkdir(parents=True, exist_ok=True)
(HOME / ".config/varys").mkdir(parents=True, exist_ok=True)
(HOME / ".config/varys/config").write_text(f"ACCOUNTS=main={HOME}/.claude\nGODFATHER_ACCOUNT=main\nUI_PORT={PORT}\n")
fails = 0


def check(name, got, want=True):
    global fails
    if got != want:
        fails += 1
        print(f"FAIL {name}: got {got!r}, want {want!r}")
    else:
        print(f"ok   {name}")


def tool(path: Path, body: str):
    path.write_text("#!/usr/bin/env bash\n" + body)
    path.chmod(0o755)


py = sys.executable
tool(FAKE / "bin/systemctl", f"""echo "$*" >> {LOGS}/systemctl.log
[ "$1" = --user ] && shift
case "$1" in
  show-environment) exit 0 ;;
  show) echo loaded; exit 0 ;;
  is-active) shift; quiet=; [ "$1" = --quiet ] && {{ quiet=1; shift; }}
    if [ "$(cat {FAKE}/units/$1 2>/dev/null)" = active ]; then [ -n "$quiet" ] || echo active; exit 0; fi
    [ -n "$quiet" ] || echo inactive; exit 3 ;;
  start|restart) shift; for u in "$@"; do echo active > {FAKE}/units/$u
      if [ "$u" = varys-ui.service ]; then
        nohup {py} {HERE}/godfather-ui > {LOGS}/ui.log 2>&1 &
        echo $! > {FAKE}/ui.pid
      fi; done ;;
  stop) shift; for u in "$@"; do echo inactive > {FAKE}/units/$u
      [ "$u" = varys-ui.service ] && kill "$(cat {FAKE}/ui.pid)" 2>/dev/null; done ;;
esac
exit 0
""")
# Chromium: one process per profile, like the real one (its SingletonLock names host-pid)
tool(FAKE / "bin/chromium-browser", f"""echo "$*" >> {LOGS}/chromium.log
for a in "$@"; do case "$a" in --user-data-dir=*) prof="${{a#--user-data-dir=}}" ;; esac; done
mkdir -p "$prof"
nohup sleep 600 >/dev/null 2>&1 &
ln -sfn "$(hostname)-$!" "$prof/SingletonLock"
""")
tool(FAKE / "bin/gdbus", f"""echo "$*" >> {LOGS}/gdbus.log
for a in "$@"; do case "$a" in *.js) cp "$a" {LOGS}/kwin-script.js ;; esac; done
case "$*" in *loadScript*) echo "(7,)" ;; esac
exit 0
""")
tool(FAKE / "bin/notify-send", f'echo "$*" >> {LOGS}/notify.log\n')
tool(HOME / ".local/share/varys-app/bin/rc-new", f"""echo "$*" >> {LOGS}/rc-new.log
tmux new-session -d -s "$1" sleep 600
""")
tool(HOME / ".local/share/varys-app/bin/rc-close", f"""echo "$*" >> {LOGS}/rc-close.log
for a in "$@"; do case "$a" in -*) ;; *) tmux kill-session -t "=$a" 2>/dev/null ;; esac; done
""")
env = {**os.environ, "PATH": f"{FAKE / 'bin'}:{HOME / '.local/share/varys-app/bin'}:{HOME / '.local/bin'}:{os.environ['PATH']}",
       "XDG_CURRENT_DESKTOP": "KDE", "WAYLAND_DISPLAY": "wayland-0", "XDG_SESSION_TYPE": "wayland"}
for k in ("OPQ_TASK", "OPQ_ROLE", "OPQ_SESSION"):
    env.pop(k, None)


def run(*cmd, timeout=90):
    return subprocess.run([str(c) for c in cmd], capture_output=True, text=True, env=env, timeout=timeout)


def log(name) -> str:
    try:
        return (LOGS / f"{name}.log").read_text()
    except OSError:
        return ""


def wait(cond, secs=15):
    end = time.time() + secs
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.3)
    return False


def get(path):
    with urllib.request.urlopen(f"http://127.0.0.1:{PORT}{path}", timeout=5) as r:
        return json.loads(r.read())


def starts() -> int:
    """How many times rc-new started Varys (each line: its arguments, the session's name first)."""
    return sum(1 for ln in log("rc-new").splitlines() if ln.split()[:1] == ["varys"])


def tmux_has(name) -> bool:
    return run("tmux", "has-session", "-t", f"={name}").returncode == 0


GF = [py, HERE / "godfather"]
Q = [py, HERE / "q"]
QD = [py, HERE / "q-dispatch"]

# ── 1. everything stopped: one open brings all three up and opens one window ──
r = run(*GF, "open")
check("open exits 0", r.returncode, 0)
if r.returncode:
    print(r.stdout, r.stderr)
check("the dashboard was started", "start varys-ui.service" in log("systemctl"), True)
check("…and answers", wait(lambda: get("/api/health")["ui"] == "up"), True)
check("a desktop notice said it was starting", "Starting" in log("notify"), True)
check("the timer was started", "start varys.timer" in log("systemctl"), True)
check("Varys was started now (not in 10 minutes)", wait(lambda: "varys" in log("rc-new")), True)
check("…in tmux", wait(lambda: tmux_has("varys")), True)
cl = log("chromium").splitlines()
check("one window", len(cl), 1)
check("…an app window at /?open=1", f"--app=http://localhost:{PORT}/?open=1" in (cl or [""])[0], True)
check("…on its own profile", "--user-data-dir=" in (cl or [""])[0] and "varys-app/window" in (cl or [""])[0], True)
h = get("/api/health")
check("health: Varys starting, the steps listed", (h["state"], [x["key"] for x in h["steps"]]), ("starting", ["dashboard", "timer", "godfather"]))

# ── 2. a second open raises the same window ──
r = run(*GF, "open")
check("second open exits 0", r.returncode, 0)
check("no second window", len(log("chromium").splitlines()), 1)
check("the window is raised through KWin", "loadScript" in log("gdbus") and "org.kde.kwin.Script" in log("gdbus"), True)
pid = os.readlink(HOME / ".local/share/varys-app/window/SingletonLock").rsplit("-", 1)[1]
check("…by its process", f"== {pid}" in (LOGS / "kwin-script.js").read_text(), True)
check("…and the script is unloaded again", "unloadScript" in log("gdbus"), True)
check("Varys isn't started twice", starts(), 1)

# ── 3. the forced start is rate-limited ──
run("tmux", "kill-session", "-t", "=varys")
r = run(*QD, "--godfather-now")
check("a forced start within a minute of the last is refused", "minute" in r.stdout + r.stderr, True)
check("…rc-new not called again", starts(), 1)

# ── 4. a message while Varys is down waits ──
tok = (HOME / ".config/varys/ui-token").read_text().strip()


def post(path, body):
    req = urllib.request.Request(f"http://127.0.0.1:{PORT}{path}", data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "X-Varys-Token": tok, "Host": f"localhost:{PORT}"})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


code, body = post("/api/chat", {"text": "what needs me?"})
check("a message to a stopped Varys is queued, not refused", (code, body.get("queued")), (202, True))
chat = get("/api/chat")
check("…the chat lists it as waiting", [m["text"] for m in chat.get("outbox", [])], ["what needs me?"])
# Varys comes up (a stand-in Claude in its tmux session, idle)
run(py, "-c", "import os, sys; sys.path.insert(0, %r); import opq; c = opq.db(); opq.kv_set(c, 'godfather_start_at', 0); "
    "opq.kv_set(c, 'godfather_force_at', 0)" % str(HERE))
run("tmux", "new-session", "-d", "-s", "varys", "sleep 600")
pane = run("tmux", "list-panes", "-t", "=varys", "-F", "#{pane_pid}").stdout.strip()
(HOME / ".claude/sessions" / f"{pane}.json").write_text(json.dumps({"pid": int(pane), "sessionId": "S1", "cwd": str(DATA / "godfather"),
                                                                    "status": "idle", "statusUpdatedAt": 0}))
r = run(*QD)
check("the tick sends the waiting message once Varys is up", wait(lambda: get("/api/chat").get("outbox") == [], 5), True)
check("…and says so in its log", "outbox: sent 1" in (HOME / ".local/state/varys/dispatch.log").read_text(), True)

# ── 5. shut down survives a tick; open clears it ──
r = run(*Q, "shutdown")
check("q shutdown exits 0", r.returncode, 0)
check("…closes Varys", wait(lambda: "varys" in log("rc-close") and not tmux_has("varys")), True)
check("…stops the timer", "stop varys.timer" in log("systemctl"), True)
check("…the dashboard stays up", get("/api/health")["ui"], "up")
check("health: shut down", get("/api/health")["state"], "shutdown")
run(py, "-c", "import sys; sys.path.insert(0, %r); import opq; c = opq.db(); opq.kv_set(c, 'godfather_start_at', 0)" % str(HERE))
n = starts()
r = run(*QD)
check("a tick while shut down starts nothing", starts(), n)
check("…and says why", "shut down" in r.stdout, True)
code, body = post("/api/chat", {"text": "are you there?"})
check("a message while shut down waits too", (code, body.get("queued")), (202, True))
run(py, "-c", "import sys; sys.path.insert(0, %r); import opq; c = opq.db(); opq.kv_set(c, 'godfather_force_at', 0)" % str(HERE))
r = run(*GF, "open")
check("open after a shut down clears it", get("/api/health")["state"] != "shutdown", True)
check("…and starts Varys again", wait(lambda: starts() == n + 1), True)
check("…and the timer", (FAKE / "units/varys.timer").read_text().strip(), "active")

# ── 6. q start from a shut down ──
run(*Q, "shutdown")
wait(lambda: not tmux_has("varys"))
run(py, "-c", "import sys; sys.path.insert(0, %r); import opq; c = opq.db(); opq.kv_set(c, 'godfather_force_at', 0)" % str(HERE))
r = run(*Q, "start")
check("q start exits 0 and clears the shut down", (r.returncode, get("/api/health")["state"] != "shutdown"), (0, True))

# ── tidy up: the dashboard and the stand-in window ──
run(FAKE / "bin/systemctl", "--user", "stop", "varys-ui.service")
try:
    os.kill(int(pid), 15)
except (OSError, ValueError):
    pass
print(f"{fails} failure(s)" if fails else "app open ok")
sys.exit(1 if fails else 0)
