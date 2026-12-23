#!/usr/bin/env python3
"""An install or update restarts only the dashboard and the timer: never a worker's session, never Varys's tmux.

The operator was promised this for 0.6.0 (20 Nov): "installing 0.6.0 must restart only the dashboard and the timer, never
the running worker sessions or Varys's tmux". Here, in a sandbox (tests/run-unit.sh: a throwaway HOME, its own tmux
server, systemctl/loginctl stand-ins that log their arguments to $SANDBOX/calls.log): a tmux session named godfather and
one named like a worker run, then setup.sh installs with services on, then updates over it. Both sessions are still
there afterwards with the same pane process and the same start time; the services setup touched are the dashboard
(restarted) and the timer (enabled, never restarted or stopped); no session was killed, closed or restarted.

Run: tests/run-unit.sh install_restarts"""
from __future__ import annotations
import os as _o, pwd as _pw, sys as _s  # #430 home guard: tests write fake logins under HOME, so never a real one
_h, _sb = _o.path.realpath(_o.environ.get("HOME") or "/nonexistent"), _o.path.realpath(_o.environ.get("SANDBOX") or "/nonexistent")
if not _o.environ.get("SANDBOX") or not (_h + "/").startswith(_sb + "/") or _h == _o.path.realpath(_pw.getpwuid(_o.getuid()).pw_dir):
    raise SystemExit("REFUSING to run %s: it writes fake logins under HOME (%s). Run it in a sandbox: tests/sandbox.sh python3 %s (or tests/run-unit.sh <name>)" % (_s.argv[0], _h, _s.argv[0]))

import json
import os
import subprocess
import sys
import time
from pathlib import Path

HOME = Path.home()
ROOT = Path(__file__).resolve().parents[2]
assert os.environ.get("SANDBOX") and "godfather-tests" in str(HOME), "run me through tests/run-unit.sh (a throwaway HOME)"
CALLS = Path(os.environ["SANDBOX"]) / "calls.log"
fails = 0


def check(name, ok, detail=None):
    global fails
    if ok:
        print(f"ok   {name}")
    else:
        fails += 1
        print(f"FAIL {name}: {detail!r}")


# A machine: one Claude account with a login, a project folder, a stand-in claude on the PATH.
(HOME / ".claude").mkdir(parents=True, exist_ok=True)
(HOME / ".claude/.credentials.json").write_text(json.dumps({"claudeAiOauth": {"accessToken": "x", "expiresAt": 9e12}}))
(HOME / "src").mkdir(exist_ok=True)
(HOME / ".local/bin").mkdir(parents=True, exist_ok=True)
fake = HOME / ".local/bin/claude"
fake.write_text((ROOT / "tests/fakes/claude").read_text())
fake.chmod(0o755)
os.environ["PATH"] = f"{HOME / '.local/bin'}:{os.environ['PATH']}"

SESSIONS = ("godfather", "q42-some-worker")


def sessions() -> dict:
    """{name: (pane pid, created)} of the sandbox's tmux sessions."""
    r = subprocess.run(["tmux", "list-panes", "-a", "-F", "#{session_name} #{pane_pid} #{session_created}"], capture_output=True, text=True)
    out = {}
    for line in r.stdout.splitlines():
        name, pid, created = line.split()
        out[name] = (int(pid), int(created))
    return out


for name in SESSIONS:
    subprocess.run(["tmux", "new-session", "-d", "-s", name, "-x", "80", "-y", "20", "sleep 3600"], check=True)
before = sessions()
check("two sessions run before the install: godfather and a worker", sorted(before) == sorted(SESSIONS), before)
time.sleep(1.1)  # a session made again would show a later start time

ANS = {"NAME": "Robin", "PROJECTS": "~/src", "WHO": "engineer", "OFF_HOURS": "20:00-06:00", "SERVICES": "on", "START": "off",
       "UI_PORT": "28772", "BYPASS_ACCEPTED": "on", "APP_ICON": "off", "LOCKSCREEN": "off"}
ans = HOME / "answers.conf"
ans.write_text("".join(f"{k}={v}\n" for k, v in ANS.items()))
for what in ("install", "update"):
    CALLS.write_text("")
    r = subprocess.run([str(ROOT / "setup.sh"), "--yes", "--any-branch", "--answers", str(ans)], capture_output=True, text=True, timeout=600,
                       stdin=subprocess.DEVNULL)
    check(f"{what}: setup exits 0", r.returncode == 0, (r.stdout[-1500:], r.stderr[-1500:]))
    after = sessions()
    for name in SESSIONS:
        check(f"{what}: {name} still runs, the same process since the same time (not restarted)", after.get(name) == before[name],
              (before[name], after.get(name)))
    calls = [line.split(" ", 1)[1] if " " in line else "" for line in CALLS.read_text().splitlines() if line.startswith("systemctl ")]
    touched = [c for c in calls if any(w in c.split() for w in ("restart", "stop", "kill", "try-restart", "reload-or-restart"))]
    check(f"{what}: the one service restarted is the dashboard", touched == ["--user restart varys-ui.service"], touched)
    check(f"{what}: the timer is enabled (started if it wasn't), never restarted or stopped",
          "--user enable --now varys.timer" in calls and not any("varys.timer" in c for c in touched), calls)
    check(f"{what}: no worker or Varys service of any kind touched", not any(("vyq-" in c or "rc-" in c) for c in calls), calls)
    other = [line for line in CALLS.read_text().splitlines() if line.startswith(("systemd-run", "launchctl"))]
    check(f"{what}: nothing started in a scope or under launchd by setup itself", other == [], other)

for name in SESSIONS:
    subprocess.run(["tmux", "kill-session", "-t", f"={name}"], capture_output=True)
print(f"{fails} failure(s)" if fails else "install restarts only the dashboard and the timer")
sys.exit(1 if fails else 0)
