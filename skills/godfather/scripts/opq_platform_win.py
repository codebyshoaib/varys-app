"""opq_platform_win — the Windows half of opq_platform (#263 step 2, native Windows 11, no WSL). Standard library only.

opq_platform calls these when the system is Windows (sys.platform == "win32", or OPQ_PLATFORM=windows in a test).
Each says what it returns when it can't tell, like its Linux and macOS counterparts, so a caller treats "unknown" as
safe. The Win32 calls (ctypes) sit in a few small functions with a stand-in each, so Linux can run the rest:

    OPQ_WIN_MEMORY   a JSON file {"total", "avail", "pagetotal", "pagefree"} in bytes     (GlobalMemoryStatusEx)
    OPQ_WIN_PROCS    a file of "pid ppid name rss_kb" lines                                (Toolhelp snapshot)
    OPQ_WIN_IDLE     seconds since the last input                                          (GetLastInputInfo)
    OPQ_WIN_LOCKED   1 / 0                                                                 (OpenInputDesktop)

Anything that runs a program (schtasks, powershell) goes through opq_platform's `_run`, so a test puts a stand-in
`schtasks` or `powershell` first on PATH.

Services are per-user Task Scheduler tasks in the folder \\Varys (no administrator rights; they run while the
user is signed in): Dispatch (the tick, every 3 minutes, wakes the PC), Dashboard (at sign-in, restarted when it
dies), Node (a hello to the hub every minute). Caps are Job Objects, kept by the sessions backend (winjob.py).
"""
from __future__ import annotations

import json
import ntpath
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path, PureWindowsPath
from xml.sax.saxutils import escape

IS_WIN = sys.platform == "win32"
GIB = 1024 ** 3
TASK_FOLDER = "Varys"
# kind → (task name, what it runs: a Varys script, its arguments, repeat every N minutes or None for "at sign-in")
TASKS = {
    "timer": ("Dispatch", "q-dispatch", (), 3),
    "dashboard": ("Dashboard", "godfather-ui", (), None),
    "node": ("Node", "q", ("node", "tick", "--quiet"), 1),
}


def _run(cmd, timeout: int = 30):
    """A command's (exit code, stdout); (None, "") when it couldn't run."""
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return r.returncode, r.stdout
    except (OSError, subprocess.SubprocessError):
        return None, ""


def _k32():
    import ctypes
    return ctypes.windll.kernel32  # AttributeError off Windows: callers catch it


# ── memory ────────────────────────────────────────────────────────────────────────────────────

def memory_status() -> dict:
    """{'total', 'avail', 'pagetotal', 'pagefree'} in bytes ({} when unknown): GlobalMemoryStatusEx."""
    stand_in = os.environ.get("OPQ_WIN_MEMORY")
    if stand_in:
        try:
            return {k: int(v) for k, v in json.loads(Path(stand_in).read_text()).items()}
        except (OSError, ValueError):
            return {}
    try:
        import ctypes
        from ctypes import wintypes

        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [("dwLength", wintypes.DWORD), ("dwMemoryLoad", wintypes.DWORD),
                        ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                        ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                        ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                        ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]

        m = MEMORYSTATUSEX()
        m.dwLength = ctypes.sizeof(m)
        if not _k32().GlobalMemoryStatusEx(ctypes.byref(m)):
            return {}
        return {"total": m.ullTotalPhys, "avail": m.ullAvailPhys, "pagetotal": m.ullTotalPageFile, "pagefree": m.ullAvailPageFile}
    except (AttributeError, OSError, ImportError):
        return {}


def meminfo() -> dict:
    """{MemTotal, MemAvailable, SwapTotal, SwapFree} in GiB, as the Linux version shapes it. Windows' "page file" is
    commit limit (RAM + page files): the swap is what's beyond RAM."""
    m = memory_status()
    if not m.get("total"):
        return {}
    swap_total = max(0, m.get("pagetotal", 0) - m["total"])
    swap_free = max(0, min(swap_total, m.get("pagefree", 0) - m.get("avail", 0)))
    return {"MemTotal": m["total"] / GIB, "MemAvailable": m.get("avail", 0) / GIB,
            "SwapTotal": swap_total / GIB, "SwapFree": swap_free / GIB}


def pressure(cfg: dict | None = None) -> dict:
    """Memory pressure in the shape Linux PSI has, from how little memory is free: under 10 % free reads as the launch
    line (nothing new starts), under 5 % as the pause line. (Windows has no PSI; the same trick as macOS's level.)"""
    m = meminfo()
    if not m.get("MemTotal"):
        return {}
    cfg = cfg or {}
    launch, critical = float(cfg.get("PSI_LAUNCH", 10)), float(cfg.get("PSI_CRITICAL", 25))
    free = m["MemAvailable"] / m["MemTotal"]
    some = launch if free < 0.10 else 0.0
    full = critical if free < 0.05 else 0.0
    return {"some": {"avg10": some, "avg60": some}, "full": {"avg10": full, "avg60": full}, "free": round(free, 3)}


# ── processes ─────────────────────────────────────────────────────────────────────────────────

def process_table() -> list[tuple[int, int, str, int]]:
    """Every process as (pid, parent pid, exe name, working set in kB): a Toolhelp snapshot."""
    stand_in = os.environ.get("OPQ_WIN_PROCS")
    if stand_in:
        out = []
        try:
            for ln in Path(stand_in).read_text().splitlines():
                p = ln.split()
                if len(p) >= 3:
                    out.append((int(p[0]), int(p[1]), p[2], int(p[3]) if len(p) > 3 else 0))
        except (OSError, ValueError):
            pass
        return out
    try:
        import portable
        return portable.process_table()
    except (AttributeError, OSError, ImportError, ValueError):
        return []


def children(pid) -> list[str]:
    return [str(p) for p, pp, _n, _r in process_table() if str(pp) == str(pid)]


def parent_of(pid) -> str:
    return next((str(pp) for p, pp, _n, _r in process_table() if str(p) == str(pid)), "")


def rss_kb(pid) -> int:
    """A process's working set in kB (0 when unknown): GetProcessMemoryInfo."""
    stand_in = os.environ.get("OPQ_WIN_PROCS")
    if stand_in:
        return next((r for p, _pp, _n, r in process_table() if str(p) == str(pid)), 0)
    try:
        import ctypes
        from ctypes import wintypes

        class PMC(ctypes.Structure):
            _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD), ("PeakWorkingSetSize", ctypes.c_size_t),
                        ("WorkingSetSize", ctypes.c_size_t), ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                        ("QuotaPagedPoolUsage", ctypes.c_size_t), ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                        ("QuotaNonPagedPoolUsage", ctypes.c_size_t), ("PagefileUsage", ctypes.c_size_t),
                        ("PeakPagefileUsage", ctypes.c_size_t)]

        k = _k32()
        k.OpenProcess.restype = wintypes.HANDLE
        h = k.OpenProcess(0x1000 | 0x0010, False, int(pid))  # QUERY_LIMITED_INFORMATION | VM_READ
        if not h:
            return 0
        try:
            c = PMC()
            c.cb = ctypes.sizeof(c)
            if ctypes.windll.psapi.GetProcessMemoryInfo(wintypes.HANDLE(h), ctypes.byref(c), c.cb):
                return int(c.WorkingSetSize) // 1024
            return 0
        finally:
            k.CloseHandle(wintypes.HANDLE(h))
    except (AttributeError, OSError, ImportError, ValueError):
        return 0


def cmdline(pid) -> str:
    """A process's command line ('' when it's gone or can't be read): CIM through PowerShell (slow, so rarely asked)."""
    try:
        n = int(pid)
    except (TypeError, ValueError):
        return ""
    _rc, out = _run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                     f"(Get-CimInstance Win32_Process -Filter 'ProcessId={n}').CommandLine"], timeout=20)
    return out.strip()


def cpu_load(sample: float = 0.25) -> float | None:
    """What a load average would say: the busy share of all cores over a short sample, times the cores (GetSystemTimes).
    Windows has no load average. None when it can't be read."""
    stand_in = os.environ.get("OPQ_WIN_LOAD")
    if stand_in:
        try:
            return float(stand_in)
        except ValueError:
            return None
    try:
        import ctypes
        import time
        from ctypes import wintypes

        def times():
            idle, kern, user = (wintypes.FILETIME() for _ in range(3))
            if not _k32().GetSystemTimes(ctypes.byref(idle), ctypes.byref(kern), ctypes.byref(user)):
                return None
            f = lambda t: (t.dwHighDateTime << 32) | t.dwLowDateTime  # noqa: E731
            return f(idle), f(kern) + f(user)  # kernel time includes idle

        a = times()
        time.sleep(sample)
        b = times()
        if not a or not b or b[1] <= a[1]:
            return None
        busy = 1 - (b[0] - a[0]) / (b[1] - a[1])
        return round(max(0.0, busy) * (os.cpu_count() or 1), 2)
    except (AttributeError, OSError, ImportError):
        return None


# ── presence ──────────────────────────────────────────────────────────────────────────────────

def idle_seconds() -> float | None:
    """Seconds since the last keyboard or mouse input (GetLastInputInfo), None when unknown."""
    stand_in = os.environ.get("OPQ_WIN_IDLE")
    if stand_in:
        try:
            return float(stand_in)
        except ValueError:
            return None
    try:
        import ctypes
        from ctypes import wintypes

        class LASTINPUTINFO(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]

        li = LASTINPUTINFO()
        li.cbSize = ctypes.sizeof(li)
        if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(li)):
            return None
        return ((_k32().GetTickCount() - li.dwTime) & 0xFFFFFFFF) / 1000.0  # ms, wraps every 49 days
    except (AttributeError, OSError, ImportError):
        return None


def screen_locked(user: str = "") -> bool | None:
    """Is the workstation locked? While it is, the input desktop belongs to the lock screen and a program can't open it
    (OpenInputDesktop fails). None when unknown."""
    stand_in = os.environ.get("OPQ_WIN_LOCKED")
    if stand_in:
        return stand_in == "1"
    try:
        import ctypes
        u = ctypes.windll.user32
        u.OpenInputDesktop.restype = ctypes.c_void_p
        h = u.OpenInputDesktop(0, False, 0x0100)  # DESKTOP_SWITCHDESKTOP
        if not h:
            return True
        u.CloseDesktop(ctypes.c_void_p(h))
        return False
    except (AttributeError, OSError, ImportError):
        return None


# ── keeping the machine awake ─────────────────────────────────────────────────────────────────

AWAKE_MARK = "godfather-awake"
# ES_CONTINUOUS | ES_SYSTEM_REQUIRED: the request lasts as long as this thread (this process) does.
AWAKE_SCRIPT = ("import ctypes,time;ctypes.windll.kernel32.SetThreadExecutionState(0x80000001)\n"
                "while True: time.sleep(3600)")


def pythonw() -> str:
    """The Python without a console window, beside the running one (the running one when there's no such file)."""
    exe = Path(sys.executable or "python")
    w = exe.with_name("pythonw.exe")
    return str(w if w.is_file() else exe)


def awake_command() -> list[str]:
    return [pythonw(), "-c", AWAKE_SCRIPT, AWAKE_MARK]


# ── services: Task Scheduler ──────────────────────────────────────────────────────────────────

def task_path(kind: str) -> str:
    return f"\\{TASK_FOLDER}\\{TASKS[kind][0]}"


def task_xml(kind: str, python: str, scripts: str | Path, work: str | Path, *, minutes: int | None = None,
             start: str = "2000-01-01T00:00:00") -> str:
    """The Task Scheduler definition (XML 1.2) of one of TASKS: per user, no password (it runs while they're signed in),
    without admin rights, hidden (pythonw), one instance at a time. The tick wakes the PC (WakeToRun) and is cut
    off after 30 minutes; the dashboard starts at sign-in, restarts when it ends and is never cut off."""
    name, script, args, every = TASKS[kind]
    every = minutes or every
    cmdline = " ".join(f'"{a}"' if " " in a else a for a in [str(PureWindowsPath(scripts) / script), *args])
    if every:
        trigger = (f"<TimeTrigger><StartBoundary>{start}</StartBoundary><Enabled>true</Enabled>"
                   f"<Repetition><Interval>PT{every}M</Interval><StopAtDurationEnd>false</StopAtDurationEnd></Repetition>"
                   "</TimeTrigger>")
        settings = ("<MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy><StartWhenAvailable>true</StartWhenAvailable>"
                    f"<WakeToRun>{'true' if kind == 'timer' else 'false'}</WakeToRun>"
                    "<ExecutionTimeLimit>PT30M</ExecutionTimeLimit>")
    else:
        trigger = "<LogonTrigger><Enabled>true</Enabled></LogonTrigger>"
        settings = ("<MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy><StartWhenAvailable>true</StartWhenAvailable>"
                    "<RestartOnFailure><Interval>PT1M</Interval><Count>999</Count></RestartOnFailure>"
                    "<ExecutionTimeLimit>PT0S</ExecutionTimeLimit>")
    return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo><Description>Varys: {escape(name)}</Description><URI>{escape(task_path(kind))}</URI></RegistrationInfo>
  <Triggers>{trigger}</Triggers>
  <Principals><Principal id="Author"><LogonType>InteractiveToken</LogonType><RunLevel>LeastPrivilege</RunLevel></Principal></Principals>
  <Settings>{settings}<DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries><StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <AllowStartOnDemand>true</AllowStartOnDemand><Enabled>true</Enabled><Hidden>true</Hidden></Settings>
  <Actions Context="Author"><Exec><Command>{escape(python)}</Command><Arguments>{escape(cmdline)}</Arguments>
    <WorkingDirectory>{escape(str(work))}</WorkingDirectory></Exec></Actions>
</Task>
"""


def task_create(kind: str, xml: str) -> bool:
    """Register (or replace) the task from its XML: schtasks /Create /XML wants UTF-16 on disk."""
    with tempfile.NamedTemporaryFile("wb", suffix=".xml", delete=False) as f:
        f.write(b"\xff\xfe" + xml.replace("\n", "\r\n").encode("utf-16-le"))
        path = f.name
    try:
        rc, _ = _run(["schtasks", "/Create", "/TN", task_path(kind), "/XML", path, "/F"])
        return rc == 0
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass


def task_delete(kind: str) -> bool:
    rc, _ = _run(["schtasks", "/Delete", "/TN", task_path(kind), "/F"])
    return rc == 0


def task_info(kind: str) -> dict:
    """{'installed', 'status' ('Ready' / 'Running' / 'Disabled' …), 'next', 'last_result'} from schtasks /Query."""
    rc, out = _run(["schtasks", "/Query", "/TN", task_path(kind), "/FO", "LIST", "/V"])
    if rc != 0:
        return {"installed": False, "status": "", "next": "", "last_result": ""}
    got = {k.strip(): v.strip() for k, _, v in (ln.partition(":") for ln in out.splitlines()) if _}
    return {"installed": True, "status": got.get("Status", ""), "next": got.get("Next Run Time", ""),
            "last_result": got.get("Last Result", "")}


def service_state(kind: str) -> str:
    """'active' (Ready or Running), 'inactive' (not registered or disabled)."""
    i = task_info(kind)
    return "active" if i["installed"] and i["status"] in ("Ready", "Running") else "inactive"


def service_start(kind: str) -> bool:
    _run(["schtasks", "/Change", "/TN", task_path(kind), "/ENABLE"])
    rc, _ = _run(["schtasks", "/Run", "/TN", task_path(kind)])
    return rc == 0


def service_stop(kind: str) -> bool:
    """Disable it (no more ticks) and end the run in progress."""
    rc, _ = _run(["schtasks", "/Change", "/TN", task_path(kind), "/DISABLE"])
    _run(["schtasks", "/End", "/TN", task_path(kind)])
    return rc == 0


# ── the desktop ───────────────────────────────────────────────────────────────────────────────

def _ps_quote(s: str) -> str:
    return "'" + s.replace("'", "''") + "'"


def notify(title: str, body: str) -> bool:
    """A toast notification, from Windows PowerShell's own WinRT classes (nothing to install)."""
    esc = lambda s: s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")  # noqa: E731
    xml = f"<toast><visual><binding template='ToastGeneric'><text>{esc(title)}</text><text>{esc(body)}</text></binding></visual></toast>"
    script = ("[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType=WindowsRuntime] | Out-Null;"
              "[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType=WindowsRuntime] | Out-Null;"
              f"$x = New-Object Windows.Data.Xml.Dom.XmlDocument; $x.LoadXml({_ps_quote(xml)});"
              "$t = [Windows.UI.Notifications.ToastNotification]::new($x);"
              "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('Varys').Show($t)")
    rc, _ = _run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], timeout=20)
    return rc == 0


def confirm(title: str, text: str, yes: str = "OK") -> bool | None:
    """A yes/no message box (Windows Forms through PowerShell). None when there's no way to ask."""
    script = ("Add-Type -AssemblyName System.Windows.Forms;"
              f"$r = [System.Windows.Forms.MessageBox]::Show({_ps_quote(text)}, {_ps_quote(title)}, 'YesNo', 'Question');"
              "if ($r -eq 'Yes') { exit 0 } else { exit 1 }")
    rc, _ = _run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], timeout=600)
    return None if rc is None else rc == 0


EDGE_PATHS = [r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe", r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe",
              r"%ProgramFiles%\Google\Chrome\Application\chrome.exe", r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe",
              r"%LocalAppData%\Google\Chrome\Application\chrome.exe",
              r"%ProgramFiles%\BraveSoftware\Brave-Browser\Application\brave.exe"]


def app_browser(prefer: str = "") -> str | None:
    """A Chromium-family browser that opens an --app= window: `prefer` when it exists, else Edge (on every Windows 11),
    Chrome or Brave. A full path; None when there's none."""
    import shutil
    for cand in ([prefer] if prefer else []) + EDGE_PATHS:
        p = ntpath.expandvars(cand)  # %ProgramFiles% … (os.path.expandvars only knows $VAR off Windows)
        if os.sep == "/":
            p = p.replace("\\", "/")  # a test's stand-in folders on Linux
        if Path(p).is_file():
            return p
        found = shutil.which(cand)
        if found:
            return found
    return None


def open_url(url: str) -> bool:
    """A page in the default browser (the shell's own "open")."""
    try:
        os.startfile(url)  # type: ignore[attr-defined]  # noqa: S606
        return True
    except (AttributeError, OSError):
        rc, _ = _run(["cmd", "/c", "start", "", url])
        return rc == 0


def profile_pid(profile: Path) -> int | None:
    """The browser process that has this profile open: a process whose command line names the folder (Chromium keeps no
    lock link on Windows). None when it isn't running."""
    pattern = "*--user-data-dir=*" + str(profile) + "*"
    script = ("Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like " + _ps_quote(pattern)
              + " -and $_.CommandLine -notlike '*--type=*' } | Select-Object -First 1 -ExpandProperty ProcessId")
    _rc, out = _run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], timeout=30)
    m = re.search(r"\d+", out)
    return int(m.group(0)) if m else None


def raise_window(pid: int) -> bool:
    """Bring the main window of process `pid` forward (user32 SetForegroundWindow, through PowerShell)."""
    script = ("Add-Type @'\nusing System; using System.Runtime.InteropServices;\n"
              "public class GF { [DllImport(\"user32.dll\")] public static extern bool SetForegroundWindow(IntPtr h);"
              " [DllImport(\"user32.dll\")] public static extern bool ShowWindow(IntPtr h, int n); }\n'@;"
              f"$p = Get-Process -Id {int(pid)} -ErrorAction SilentlyContinue; if (-not $p -or $p.MainWindowHandle -eq 0) {{ exit 1 }};"
              "[GF]::ShowWindow($p.MainWindowHandle, 9) | Out-Null; if ([GF]::SetForegroundWindow($p.MainWindowHandle)) { exit 0 } else { exit 1 }")
    rc, _ = _run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], timeout=20)
    return rc == 0


def shortcut(path: Path, target: str, arguments: str, description: str, workdir: str = "") -> bool:
    """Make a .lnk (WScript.Shell through PowerShell): the Start menu entry, or the sign-in one in the Startup folder."""
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    script = ("$s = (New-Object -ComObject WScript.Shell).CreateShortcut(" + _ps_quote(str(path)) + ");"
              f"$s.TargetPath = {_ps_quote(target)}; $s.Arguments = {_ps_quote(arguments)}; $s.Description = {_ps_quote(description)};"
              + (f"$s.WorkingDirectory = {_ps_quote(workdir)};" if workdir else "") + "$s.Save()")
    rc, _ = _run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], timeout=30)
    return rc == 0


def terminal_cmd(cmd: list[str]) -> list[str] | None:
    """`cmd` in a new terminal window: Windows Terminal when there is one, else a console of its own."""
    import shutil
    wt = shutil.which("wt")
    if wt:
        return [wt, *cmd]
    return ["cmd", "/c", "start", "", *cmd]
