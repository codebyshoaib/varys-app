#!/usr/bin/env python3
"""#263 step 2: setup on native Windows, run from Linux (OPQ_PLATFORM=windows, a stand-in schtasks and powershell on the
PATH). Install: the `current` link, launchers for every command (a .cmd and a Git Bash script), the hooks' full-path Python,
the session tools' settings, the three scheduled tasks, the Start-menu shortcut. Then --status and --uninstall. The real
thing runs in the Windows VM (tools/windows-vm.sh)."""
from __future__ import annotations
import os as _o, pwd as _pw, sys as _s  # #430 home guard: tests write fake logins under HOME, so never a real one
_h, _sb = _o.path.realpath(_o.environ.get("HOME") or "/nonexistent"), _o.path.realpath(_o.environ.get("SANDBOX") or "/nonexistent")
if not _o.environ.get("SANDBOX") or not (_h + "/").startswith(_sb + "/") or _h == _o.path.realpath(_pw.getpwuid(_o.getuid()).pw_dir):
    raise SystemExit("REFUSING to run %s: it writes fake logins under HOME (%s). Run it in a sandbox: tests/sandbox.sh python3 %s (or tests/run-unit.sh <name>)" % (_s.argv[0], _h, _s.argv[0]))

import json
import os
import subprocess
import sys
from pathlib import Path

HOME = Path.home()
ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "skills/godfather/scripts"
fails = 0


def check(name, got, want=True):
    global fails
    if got != want:
        fails += 1
        print(f"FAIL {name}: got {got!r}, want {want!r}")
    else:
        print(f"ok   {name}")


# a machine: one account with a login, a project folder, stand-ins for claude, schtasks and powershell
(HOME / ".claude").mkdir(parents=True)
(HOME / ".claude/.credentials.json").write_text(json.dumps({"claudeAiOauth": {"accessToken": "x", "expiresAt": 9e12}}))
(HOME / "src").mkdir()
BIN = HOME / "standins"
BIN.mkdir()
LOG = HOME / "calls.log"
(BIN / "claude").write_text((ROOT / "tests/fakes/claude").read_text())
(BIN / "schtasks").write_text(f"""#!/bin/sh
echo "schtasks $*" >> {LOG}
case "$1" in /Query) exit 1 ;; /Create) for a in "$@"; do case "$a" in *.xml) n=$(echo "$3" | tr -d '\\\\'); cp "$a" {HOME}/task-$n.xml ;; esac; done ;; esac
exit 0
""")
(BIN / "powershell").write_text(f"""#!/bin/sh
echo "powershell $*" >> {LOG}
exit 0
""")
for f in BIN.iterdir():
    f.chmod(0o755)
(HOME / "answers").write_text("NAME=Sam\nACCOUNTS=main=~/.claude\nPROJECTS=~/src\nSTART=off\nREMOTE=off\nAPP_ICON=on\nAPP_AUTOSTART=on\n")
env = {**os.environ, "OPQ_PLATFORM": "windows", "PATH": f"{BIN}:{os.environ['PATH']}", "APPDATA": str(HOME / "AppData/Roaming")}


def setup(*args):
    r = subprocess.run([sys.executable, str(SCRIPTS / "godfather_setup.py"), *args], capture_output=True, text=True, env=env, timeout=300, cwd=str(HOME))
    return r.returncode, r.stdout + r.stderr


rc, out = setup("--plan", "--answers", str(HOME / "answers"), "--yes")
check("plan: ends 'nothing changed' and writes no launcher", rc == 0 and "nothing changed" in out and not (HOME / ".local/share/varys-app/bin/q.cmd").exists(), True)
check("plan: says Task Scheduler, not systemd", "Task Scheduler tasks" in out and "systemd" not in out.replace("No systemd", ""), True)
LOG.write_text("")
rc, out = setup("--answers", str(HOME / "answers"), "--yes")
check("install exits 0", rc, 0)
if rc:
    print(out[-2500:])
b = HOME / ".local/share/varys-app/bin"  # Varys: its own commands (no vq launcher on Windows yet)
check("launchers: every command has a .cmd and a shell script", all((b / f"{c}.cmd").is_file() and (b / c).is_file() for c in ("q", "q-dispatch", "q-gate", "godfather-ui", "godfather", "rc-new", "rc-close", "rc-ensure", "rc-prune")), True)
cmd = (b / "q.cmd").read_bytes().decode()
check("a .cmd runs this Python on the script, CRLF", cmd.startswith("@echo off\r\n") and cmd.endswith("q\" %*\r\n") and sys.executable.replace("/", "\\") in cmd, True)
sh = (b / "q").read_text()
check("the Git Bash script execs Python on the script, forward slashes", sh.startswith("#!/bin/sh\nexec \"") and "\\" not in sh, True)
check("current points at the version", (HOME / ".local/share/varys-app/app/current").resolve().name, (ROOT / "VERSION").read_text().strip())
st = json.loads((HOME / ".claude/settings.json").read_text())
cmdline = st["hooks"]["PermissionRequest"][0]["hooks"][0]["command"]
check("the gate hook names Python by its full path, quoted, forward slashes", cmdline.startswith(f'"{sys.executable}" "') and cmdline.endswith('q-gate" permission') and "\\" not in cmdline, True)
check("… not a bare `python3`", cmdline.startswith("python3 "), False)
gf = json.loads((HOME / ".local/share/varys/godfather/.claude/settings.json").read_text())
check("Varys's own hooks too", all(not h["command"].startswith("python3 ") for g in gf["hooks"].values() for e in g for h in e["hooks"]), True)
rs = (HOME / ".config/varys-sessions/config").read_text()
check("session tools' settings: launcher off, claude's path, no backslashes", "LAUNCHER='off'" in rs and f"CLAUDE_BIN={BIN}/claude" in rs.replace("'", "") and "\\" not in rs, True)
calls = LOG.read_text()
check("tasks: Dispatch and Dashboard registered, replacing", "/Create /TN \\Varys\\Dispatch" in calls and "/Create /TN \\Varys\\Dashboard" in calls and calls.count("/F") >= 2, True)
check("the tick's task runs q-dispatch through current", "app\\current\\skills\\godfather\\scripts\\q-dispatch" in (HOME / "task-VarysDispatch.xml").read_bytes().decode("utf-16", "ignore"), True)
check("the dashboard was started", "/Run /TN \\Varys\\Dashboard" in calls, True)
check("the Start menu shortcut was asked for (PowerShell, WScript.Shell, our mark)", "powershell" in calls and "CreateShortcut" in calls and "X-Varys-Managed" in calls, True)
rc, out = setup("--status")
check("status: launcher commands and tasks", "a launcher (godfather)" in out and "services" in out, True)
rc, out = setup("--uninstall")
check("uninstall exits 0", rc, 0)
check("uninstall removes the launchers and the installed copies", not (b / "q.cmd").exists() and not (b / "q").exists() and not (HOME / ".local/share/varys-app/app").exists(), True)
check("uninstall removes the hook", "PermissionRequest" not in json.loads((HOME / ".claude/settings.json").read_text()).get("hooks", {}), True)

print(f"\n{fails} failed" if fails else "\nall ok")
sys.exit(1 if fails else 0)
