#!/usr/bin/env python3
"""#263 step 2: opq_platform on Windows, from Linux. OPQ_PLATFORM=windows with stand-ins for the Win32 calls
(OPQ_WIN_MEMORY, OPQ_WIN_PROCS, OPQ_WIN_IDLE, OPQ_WIN_LOCKED) and for schtasks / powershell on the PATH; the real Windows
run of the same code is in the VM (tools/windows-vm.sh)."""
from __future__ import annotations
import os as _o, pwd as _pw, sys as _s  # #430 home guard: tests write fake logins under HOME, so never a real one
_h, _sb = _o.path.realpath(_o.environ.get("HOME") or "/nonexistent"), _o.path.realpath(_o.environ.get("SANDBOX") or "/nonexistent")
if not _o.environ.get("SANDBOX") or not (_h + "/").startswith(_sb + "/") or _h == _o.path.realpath(_pw.getpwuid(_o.getuid()).pw_dir):
    raise SystemExit("REFUSING to run %s: it writes fake logins under HOME (%s). Run it in a sandbox: tests/sandbox.sh python3 %s (or tests/run-unit.sh <name>)" % (_s.argv[0], _h, _s.argv[0]))

import json
import os
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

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


T = Path(tempfile.mkdtemp(prefix="platwin-"))
BIN = T / "bin"
BIN.mkdir()
LOG = T / "calls.log"
# stand-ins: schtasks prints what Windows prints for /Query, powershell just logs; both log their arguments
(BIN / "schtasks").write_text(f"""#!/bin/sh
echo "schtasks $*" >> {LOG}
case "$1" in
  /Query) [ -f {T}/missing ] && exit 1
          printf 'Folder: \\\\Varys\\nTaskName: \\\\Varys\\\\Dispatch\\nNext Run Time: 12/10/2026 5:24:00 PM\\nStatus: %s\\nLast Result: 0\\n' "$(cat {T}/status)" ;;
  /Create) for a in "$@"; do case "$a" in *.xml) cp "$a" {T}/created.xml ;; esac; done ;;
esac
exit 0
""")
(BIN / "powershell").write_text(f"""#!/bin/sh
echo "powershell $*" >> {LOG}
[ -f {T}/ps-fail ] && exit 1
echo 4321
exit 0
""")
for f in BIN.iterdir():
    f.chmod(0o755)
(T / "status").write_text("Ready")
(T / "mem.json").write_text(json.dumps({"total": 16 * 1024**3, "avail": 8 * 1024**3, "pagetotal": 20 * 1024**3, "pagefree": 11 * 1024**3}))
(T / "procs.txt").write_text("4 0 System 0\n100 4 python.exe 51200\n200 100 pythonw.exe 2048\n300 100 claude.exe 409600\n")


def probe(code: str, env: dict | None = None):
    e = {**os.environ, "OPQ_PLATFORM": "windows", "PATH": f"{BIN}:{os.environ['PATH']}", "OPQ_WIN_MEMORY": str(T / "mem.json"),
         "OPQ_WIN_PROCS": str(T / "procs.txt"), **(env or {})}
    r = subprocess.run([sys.executable, "-c", f"import sys, json; sys.path.insert(0, {str(SCRIPTS)!r}); import opq_platform as p\n{code}"],
                       capture_output=True, text=True, env=e, timeout=60)
    if r.returncode:
        print(r.stderr)
    return json.loads(r.stdout or "null")


# ── memory and processes ──
m = probe("print(json.dumps(p.meminfo()))")
check("memory: total and available in GiB", (m["MemTotal"], m["MemAvailable"]), (16.0, 8.0))
check("memory: swap is the commit limit beyond RAM", (m["SwapTotal"], m["SwapFree"]), (4.0, 3.0))
check("pressure: plenty free is none", probe("print(json.dumps(p.pressure()))")["some"]["avg10"], 0.0)
(T / "mem.json").write_text(json.dumps({"total": 16 * 1024**3, "avail": int(1.2 * 1024**3), "pagetotal": 20 * 1024**3, "pagefree": 6 * 1024**3}))
pr = probe("print(json.dumps(p.pressure()))")
check("pressure: 7% free reads as the launch line", (pr["some"]["avg10"], pr["full"]["avg10"]), (10.0, 0.0))
(T / "mem.json").write_text(json.dumps({"total": 16 * 1024**3, "avail": int(0.5 * 1024**3), "pagetotal": 20 * 1024**3, "pagefree": 5 * 1024**3}))
check("pressure: 3% free reads as the pause line", probe("print(json.dumps(p.pressure()))")["full"]["avg10"], 25.0)
check("swap is on disk", probe("print(json.dumps(p.swap_kind()))"), "disk")
check("children come from the process table", probe("print(json.dumps(p.children('100')))"), ["200", "300"])
check("resident memory in kB", probe("print(p.rss_kb('300'))"), 409600)
check("no terminal on Windows", probe("print(json.dumps(p.tty_of(300)))"), "")
check("no cgroups: read_cgroup is empty", probe("print(json.dumps(p.read_cgroup('/x')))"), {})
check("caps are there (Job Objects)", probe("v=p.cgroup_caps(); print(json.dumps([v['available'], v['cpu']]))"), [True, True])
check("no machine guards to report", probe("print(json.dumps(p.machine_guards()))"), {"watchdog": None, "earlyoom": None, "oomd": None})
check("the desktop is there", probe("print(json.dumps(p.graphical()))"), True)

check("load: the busy share of the cores", probe("print(p.loadavg())", {"OPQ_WIN_LOAD": "3.5"}), 3.5)
check("disk free is a positive number of GiB", probe("print(json.dumps(p.disk_free_gb() > 0))"), True)

# ── presence ──
check("idle seconds", probe("print(p.idle_seconds())", {"OPQ_WIN_IDLE": "42.5"}), 42.5)
check("locked", probe("print(json.dumps(p.screen_locked('me')))", {"OPQ_WIN_LOCKED": "1"}), True)
check("not locked", probe("print(json.dumps(p.screen_locked('me')))", {"OPQ_WIN_LOCKED": "0"}), False)

# ── services: Task Scheduler ──
check("timer is active when the task is Ready", probe("print(json.dumps(p.service_state('timer')))"), "active")
(T / "status").write_text("Disabled")
check("timer is inactive when the task is Disabled", probe("print(json.dumps(p.service_state('timer')))"), "inactive")
(T / "missing").write_text("")
check("not installed when /Query fails", probe("print(json.dumps(p.service_installed('timer')))"), False)
(T / "missing").unlink()
check("installed when /Query works", probe("print(json.dumps(p.service_installed('dashboard')))"), True)
LOG.write_text("")
check("start enables and runs the task", probe("print(json.dumps(p.service_start('dashboard')))"), True)
calls = LOG.read_text()
check("  /Change /ENABLE then /Run, by the \\Varys\\Dashboard path",
      "schtasks /Change /TN \\Varys\\Dashboard /ENABLE" in calls and "schtasks /Run /TN \\Varys\\Dashboard" in calls, True)
LOG.write_text("")
probe("print(json.dumps(p.service_stop('timer')))")
calls = LOG.read_text()
check("stop disables the task and ends the run", "/Change /TN \\Varys\\Dispatch /DISABLE" in calls and "/End /TN \\Varys\\Dispatch" in calls, True)

# the task definitions
xml = probe("""import opq_platform_win as w
print(json.dumps({k: w.task_xml(k, 'C:\\\\Python 3.12\\\\pythonw.exe', 'C:\\\\Users\\\\a b\\\\.local\\\\share\\\\godfather\\\\app\\\\current\\\\skills\\\\godfather\\\\scripts', 'C:\\\\Users\\\\a b') for k in ('timer', 'dashboard', 'node')}))""")
ns = {"t": "http://schemas.microsoft.com/windows/2004/02/mit/task"}
docs = {k: ET.fromstring(v.split("?>", 1)[1]) for k, v in xml.items()}  # all three are well-formed XML
check("task XML: all three parse", sorted(docs), ["dashboard", "node", "timer"])
t = docs["timer"]
check("tick: every 3 minutes", t.find(".//t:Repetition/t:Interval", ns).text, "PT3M")
check("tick: wakes the PC", t.find(".//t:WakeToRun", ns).text, "true")
check("tick: cut off after 30 minutes", t.find(".//t:ExecutionTimeLimit", ns).text, "PT30M")
check("tick: hidden, per user, no admin", (t.find(".//t:Hidden", ns).text, t.find(".//t:RunLevel", ns).text, t.find(".//t:LogonType", ns).text),
      ("true", "LeastPrivilege", "InteractiveToken"))
check("tick: runs pythonw with the script path in quotes (a space in it)", (t.find(".//t:Command", ns).text, t.find(".//t:Arguments", ns).text),
      ("C:\\Python 3.12\\pythonw.exe", '"C:\\Users\\a b\\.local\\share\\godfather\\app\\current\\skills\\godfather\\scripts\\q-dispatch"'))
d = docs["dashboard"]
check("dashboard: at sign-in, restarts, never cut off", (d.find(".//t:LogonTrigger", ns) is not None, d.find(".//t:RestartOnFailure/t:Count", ns).text,
      d.find(".//t:ExecutionTimeLimit", ns).text, d.find(".//t:WakeToRun", ns)), (True, "999", "PT0S", None))
check("node: a minute, with its arguments", (docs["node"].find(".//t:Repetition/t:Interval", ns).text, docs["node"].find(".//t:Arguments", ns).text.endswith("q\" node tick --quiet")
      or docs["node"].find(".//t:Arguments", ns).text.endswith("q node tick --quiet")), ("PT1M", True))
LOG.write_text("")
ok = probe("import opq_platform_win as w\nprint(json.dumps(w.task_create('timer', w.task_xml('timer', 'py', 'S', 'W'))))")
raw = (T / "created.xml").read_bytes()
check("create: registers from a UTF-16 file with a BOM, replacing (/F)", (ok, raw[:2], b"<Task" in raw.decode("utf-16").encode()),
      (True, b"\xff\xfe", True))
check("  schtasks /Create /TN \\Varys\\Dispatch /XML … /F", "schtasks /Create /TN \\Varys\\Dispatch /XML" in LOG.read_text() and LOG.read_text().strip().endswith("/F"), True)

# ── the desktop ──
LOG.write_text("")
check("notify runs powershell with a toast", probe("print(json.dumps(p.notify('Done', 'Task <7> & more')))"), True)
log = LOG.read_text()
check("  the title and the escaped text are in it", "Done" in log and "&lt;7&gt; &amp; more" in log, True)
(T / "ps-fail").write_text("")
check("confirm: a No is False", probe("print(json.dumps(p.confirm('T', 'Quit?')))"), False)
(T / "ps-fail").unlink()
check("confirm: a Yes is True", probe("print(json.dumps(p.confirm('T', 'Quit?')))"), True)
pf = T / "pf" / "Microsoft" / "Edge" / "Application"
pf.mkdir(parents=True)
(pf / "msedge.exe").write_text("")
check("app browser: Edge from %ProgramFiles%", probe("print(json.dumps(p.app_browser()))", {"ProgramFiles": str(T / "pf"), "ProgramFiles(x86)": str(T / "none"), "LocalAppData": str(T / "none")}),
      str(pf / "msedge.exe"))
check("app browser: none", probe("print(json.dumps(p.app_browser()))", {"ProgramFiles": str(T / "none"), "ProgramFiles(x86)": str(T / "none"), "LocalAppData": str(T / "none")}), None)
check("profile pid: the number powershell printed", probe("print(json.dumps(p.profile_pid(__import__('pathlib').Path('/x/window'))))"), 4321)
check("terminal: a console of its own without Windows Terminal", probe("print(json.dumps(p.terminal_cmd(['q', 'x'])))")[:3], ["cmd", "/c", "start"])
check("Linux is unchanged: the default platform here is not Windows", subprocess.run([sys.executable, "-c", f"import sys; sys.path.insert(0, {str(SCRIPTS)!r}); import opq_platform as p; print(p.WINDOWS, p.LINUX)"],
      capture_output=True, text=True, env={k: v for k, v in os.environ.items() if k != "OPQ_PLATFORM"}).stdout.split(), ["False", "True"] if sys.platform == "linux" else ["False", "False"])

print(f"\n{fails} failed" if fails else "\nall ok")
sys.exit(1 if fails else 0)
