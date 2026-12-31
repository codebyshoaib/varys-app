"""opq_platform — what differs between Linux and macOS, in one place.

Everything else in the queue calls these and never reads /proc, runs loginctl / systemctl / systemd-inhibit, or
looks for Claude's login itself. Standard library only. Each function says what it returns when it can't tell
(the callers treat "unknown" as safe: no pause, at most one session, no lock).

Linux: /proc, systemd user units, logind.     macOS: sysctl / vm_stat / ps, launchd agents, ioreg,
caffeinate, the login Keychain.               Windows (#263, native, no WSL): Win32 through ctypes, Task Scheduler
tasks, Job Objects, PowerShell; its code is opq_platform_win.py. (WSL2 with systemd on is still Linux here.)

Background sessions (tmux today) are the session tools' sessions module, and file locks and "is this process
running?" their portable module (#263): both sit beside this skill, in skills/session-tools/scripts.

OPQ_PLATFORM=linux|darwin|windows overrides the detection (tests run the macOS and Windows code paths on Linux with
stand-in commands and files).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
from pathlib import Path



def _session_tools() -> Path:
    """The session tools' scripts folder (#263: their sessions and portable modules): beside this skill in the package
    (session-tools), under its name before the package (remote-sessions), else the installed app's."""
    skills = Path(__file__).resolve().parent.parent.parent
    for d in (skills / "session-tools" / "scripts", skills / "remote-sessions" / "scripts",
              Path.home() / ".local/share/varys-app/app/current/skills/session-tools/scripts"):
        if (d / "sessions.py").is_file():
            return d
    return skills / "session-tools" / "scripts"


# On the path after this skill's own folder, so nothing of the session tools can shadow a module of Varys's.
RS_SCRIPTS = _session_tools()
if str(RS_SCRIPTS) not in sys.path:
    sys.path.insert(1 if sys.path else 0, str(RS_SCRIPTS))
import portable  # noqa: E402
# rc-new, rc-close … are Python too (#263): started from here, they run on this same Python, whatever PATH a service has
os.environ.setdefault("RS_PYTHON", sys.executable or "python3")

SYSTEM = (os.environ.get("OPQ_PLATFORM") or ("darwin" if sys.platform == "darwin" else "windows" if sys.platform == "win32" else "linux")).lower()
DARWIN = SYSTEM == "darwin"
WINDOWS = SYSTEM == "windows"
LINUX = not DARWIN and not WINDOWS
if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import opq_platform_win as win  # noqa: E402  (Win32 calls and Task Scheduler; plain Python, safe to import anywhere)
GIB = 1024 ** 3


def _run(cmd: list[str], timeout: int = 5) -> str:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""


# ── processes ─────────────────────────────────────────────────────────────────────────────────

def children(pid: str) -> list[str]:
    """The direct children of a process ([] when there are none or it's gone)."""
    if WINDOWS:
        return win.children(pid)
    if LINUX:
        try:
            return Path(f"/proc/{pid}/task/{pid}/children").read_text().split()
        except OSError:
            pass
        if Path("/proc/self").exists():
            return []
    # BSD pgrep wants a pattern; ps lists every process with its parent on both systems.
    return [a for a, b in (ln.split()[:2] for ln in _run(["ps", "-A", "-o", "pid=", "-o", "ppid="]).splitlines() if len(ln.split()) >= 2)
            if b == str(pid)]


def cmdline(pid: str) -> str:
    """The command line of a process, its words joined by spaces ('' when it's gone or can't be read)."""
    if WINDOWS:
        return win.cmdline(pid)
    if LINUX:
        try:
            return Path(f"/proc/{pid}/cmdline").read_bytes().replace(b"\0", b" ").decode("utf-8", "replace").strip()
        except OSError:
            pass
        if Path("/proc/self").exists():
            return ""
    return _run(["ps", "-o", "command=", "-p", str(pid)]).strip()


def rss_kb(pid: str) -> int:
    """Resident memory of one process in kB (0 when unknown)."""
    if WINDOWS:
        return win.rss_kb(pid)
    if LINUX:
        try:
            for line in Path(f"/proc/{pid}/status").read_text().splitlines():
                if line.startswith("VmRSS:"):
                    return int(line.split()[1])
            return 0
        except (OSError, ValueError):
            if Path("/proc/self").exists():
                return 0
    try:
        return int(_run(["ps", "-o", "rss=", "-p", str(pid)]).strip() or 0)
    except ValueError:
        return 0


def loadavg() -> float | None:
    """The one-minute load average (Windows: the busy share of all cores times the cores), None when unknown."""
    if WINDOWS:
        return win.cpu_load()
    try:
        return os.getloadavg()[0]
    except (OSError, AttributeError):
        return None


def disk_free_gb(path: str = "") -> float:
    """Free space where `path` lives (default: the root / the system drive), in GiB; 0.0 when it can't be read."""
    import shutil
    try:
        return shutil.disk_usage(path or (Path.home().anchor or "/")).free / GIB
    except OSError:
        return 0.0


def tty_of(pid) -> str:
    """The terminal a process reads from (/dev/pts/3, /dev/ttys004), or ""."""
    if WINDOWS:
        return ""
    if LINUX:
        try:
            t = os.readlink(f"/proc/{pid}/fd/0")
            return t if t.startswith("/dev/pts/") or t.startswith("/dev/tty") else ""
        except OSError:
            if Path("/proc/self").exists():
                return ""
    t = _run(["ps", "-o", "tty=", "-p", str(pid)]).strip()
    return f"/dev/{t}" if t and t not in ("?", "??") else ""


# ── memory ────────────────────────────────────────────────────────────────────────────────────

def meminfo() -> dict:
    """{MemTotal, MemAvailable, SwapTotal, SwapFree} in GiB ({} when unknown)."""
    if WINDOWS and not os.environ.get("OPQ_MEMINFO"):
        return win.meminfo()
    if LINUX or os.environ.get("OPQ_MEMINFO"):
        out = {}
        try:
            for line in Path(os.environ.get("OPQ_MEMINFO") or "/proc/meminfo").read_text().splitlines():
                k, _, v = line.partition(":")
                out[k] = int(v.split()[0]) / 1048576  # kB → GiB
        except (OSError, ValueError, IndexError):
            pass
        return out
    return _darwin_meminfo()


def _darwin_meminfo() -> dict:
    out = {}
    try:
        out["MemTotal"] = int(_run(["sysctl", "-n", "hw.memsize"]).strip()) / GIB
    except ValueError:
        return {}
    vm = _run(["vm_stat"])
    m = re.search(r"page size of (\d+) bytes", vm)
    page = int(m.group(1)) if m else 4096
    pages = {k.strip().lower(): int(v.strip().rstrip(".")) for k, v in re.findall(r"^([^:\n]+):\s+(\d+)\.?$", vm, re.M)}
    # What can be had without swapping: free, inactive (reclaimable), speculative and purgeable pages.
    avail = sum(pages.get(k, 0) for k in ("pages free", "pages inactive", "pages speculative", "pages purgeable"))
    out["MemAvailable"] = avail * page / GIB
    sw = _run(["sysctl", "-n", "vm.swapusage"])  # total = 2048.00M  used = 1024.50M  free = 1023.50M  (encrypted)

    def mb(key):
        m = re.search(rf"{key} = ([\d.]+)([MG])", sw)
        return (float(m.group(1)) / (1024 if m.group(2) == "M" else 1)) if m else 0.0

    out["SwapTotal"], out["SwapFree"] = mb("total"), mb("free")
    return out


def read_psi(path) -> dict:
    """A PSI file (/proc/pressure/memory, or a cgroup's memory.pressure): {'some': {'avg10', 'avg60', 'avg300'},
    'full': {…}}; {} when it isn't there or can't be read."""
    out = {}
    try:
        for line in Path(path).read_text().splitlines():
            parts = line.split()
            if parts:
                out[parts[0]] = {k: float(v) for k, v in (p.split("=") for p in parts[1:]) if k.startswith("avg")}
    except (OSError, ValueError, IndexError):
        return {}
    return out


def pressure(cfg: dict | None = None) -> dict:
    """Memory pressure as Linux PSI shapes it: {'some': {'avg10', 'avg60', …}, 'full': {…}} ({} when unknown).
    macOS has no PSI; its kernel's own level (1 normal, 2 warn, 4 critical) is mapped onto the queue's lines: warn
    reads as the launch line (nothing new starts), critical as the pause line. OPQ_PSI (a stand-in file) is for tests."""
    if WINDOWS and not os.environ.get("OPQ_PSI"):
        return win.pressure(cfg)
    if LINUX or os.environ.get("OPQ_PSI"):
        return read_psi(os.environ.get("OPQ_PSI") or "/proc/pressure/memory")
    try:
        level = int(_run(["sysctl", "-n", "kern.memorystatus_vm_pressure_level"]).strip())
    except ValueError:
        return {}
    cfg = cfg or {}
    launch, critical = float(cfg.get("PSI_LAUNCH", 10)), float(cfg.get("PSI_CRITICAL", 25))
    some = launch if level >= 2 else 0.0
    full = critical if level >= 4 else 0.0
    return {"some": {"avg10": some, "avg60": some}, "full": {"avg10": full, "avg60": full}, "level": level}


def swap_kind(path: str | None = None) -> str:
    """Where swap lives: 'zram' (compressed, in RAM: it never adds to the total, and its free space isn't free memory),
    'disk', or '' when there is none. macOS swaps to disk."""
    if (DARWIN or WINDOWS) and not path:
        return "disk"
    try:
        rows = [ln.split() for ln in Path(path or os.environ.get("OPQ_SWAPS") or "/proc/swaps").read_text().splitlines()[1:] if ln.strip()]
    except OSError:
        return ""
    if not rows:
        return ""
    return "zram" if all(r[0].startswith("/dev/zram") for r in rows) else "disk"


# ── memory caps (cgroups) ─────────────────────────────────────────────────────────────────────
# Each queue session runs in a systemd scope of its own (vyq-<name>.scope) inside varys-queue.slice, with a memory
# line where the kernel slows it (MemoryHigh) and one where it stops its biggest process (MemoryMax). That needs Linux,
# a systemd user manager and the memory controller delegated to it. #73: a CPU weight by priority (CPUWeight) needs the cpu
# controller delegated too. OPQ_CAPS=on|off overrides the check (OPQ_CAPS_CPU=on|off the CPU part); OPQ_CGROUP_ROOT
# (a stand-in /sys/fs/cgroup) and OPQ_CGROUP_PROC (a folder of <pid>/cgroup files) are for tests.

def _cg_root() -> Path:
    return Path(os.environ.get("OPQ_CGROUP_ROOT") or "/sys/fs/cgroup")


def cgroup_of(pid) -> str:
    """A process's cgroup (v2) path, e.g. /user.slice/user-1000.slice/user@1000.service/app.slice/x.scope; "" if unknown."""
    if not LINUX:
        return ""
    for base in (os.environ.get("OPQ_CGROUP_PROC"), "/proc"):
        if not base:
            continue
        try:
            for line in Path(f"{base}/{pid}/cgroup").read_text().splitlines():
                if line.startswith("0::"):
                    return line[3:].strip()
        except OSError:
            continue
    return ""


def user_manager_cgroup() -> str:
    """The systemd user manager's cgroup (…/user@<uid>.service), from where this process sits, else the usual place."""
    own = cgroup_of("self")
    m = re.match(r"^(.*?/user@\d+\.service)(/|$)", own)
    if m:
        return m.group(1)
    uid = os.getuid() if hasattr(os, "getuid") else 0
    return f"/user.slice/user-{uid}.slice/user@{uid}.service"


def slice_dir(name: str, own: str | None = None) -> Path:
    """The folder of a user slice under /sys/fs/cgroup: systemd nests by dashes (varys-queue.slice sits in
    varys.slice). `own` is a cgroup path under the user manager to place it from (default: this process's)."""
    if own is not None:
        m = re.match(r"^(.*?/user@\d+\.service)(/|$)", own)
        um = m.group(1) if m else user_manager_cgroup()
    else:
        um = user_manager_cgroup()
    parts = name[: -len(".slice")].split("-") if name.endswith(".slice") else [name]
    path = "/".join("-".join(parts[: i + 1]) + ".slice" for i in range(len(parts)))
    return _cg_root() / um.lstrip("/") / path


NO_CPU = "the cpu controller isn't delegated to the user manager"


def cgroup_caps() -> dict:
    """{'available': bool, 'why': str, 'cpu': bool, 'cpu_why': str}: can this computer cap a queue session's memory, and
    (#73) weight its CPU? CPU needs the memory caps' scopes and the cpu controller delegated to the user manager."""
    force = (os.environ.get("OPQ_CAPS") or "").lower()
    if force in ("on", "off"):
        cpu = (os.environ.get("OPQ_CAPS_CPU") or force).lower() == "on" and force == "on"
        return {"available": force == "on", "why": "" if force == "on" else "turned off (OPQ_CAPS=off)",
                "cpu": cpu, "cpu_why": "" if cpu else ("turned off (OPQ_CAPS_CPU=off)" if force == "on" else "turned off (OPQ_CAPS=off)")}
    if WINDOWS:  # Job Objects, put on each session by the sessions backend (winjob.py): memory per process, CPU rate
        return {"available": True, "why": "", "cpu": True, "cpu_why": ""}
    if DARWIN:
        return {"available": False, "why": "macOS has no cgroups", "cpu": False, "cpu_why": "macOS has no cgroups"}
    run = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    if not Path(run, "systemd", "private").exists():
        return {"available": False, "why": "no systemd user manager", "cpu": False, "cpu_why": "no systemd user manager"}
    try:
        ctl = (_cg_root() / user_manager_cgroup().lstrip("/") / "cgroup.subtree_control").read_text().split()
    except OSError:
        return {"available": False, "why": "no cgroup v2 memory controller here", "cpu": False, "cpu_why": "no cgroup v2 here"}
    if "memory" not in ctl:
        return {"available": False, "why": "the memory controller isn't delegated to the user manager", "cpu": False,
                "cpu_why": "no memory caps here"}
    cpu = "cpu" in ctl
    return {"available": True, "why": "", "cpu": cpu, "cpu_why": "" if cpu else NO_CPU}


def read_cgroup(path: str) -> dict:
    """A cgroup's memory files: current, high, max, swap_max (bytes, None for no limit), inactive_file, events
    (high / max / oom_kill counts) and pressure (its own stalls, PSI-shaped; {} without memory.pressure, #70); and its CPU
    (#73): cpu_weight (cpu.weight, None without the cpu controller) and cpu_quota (cpu.max as % of one core, None for
    none). {} when it isn't there."""
    d = _cg_root() / path.lstrip("/")

    def val(name):
        try:
            v = (d / name).read_text().strip()
        except OSError:
            return None
        return None if v in ("max", "") else int(v)

    cur = val("memory.current")
    if cur is None:
        return {}
    out = {"current": cur, "high": val("memory.high"), "max": val("memory.max"), "swap_max": val("memory.swap.max"),
           "inactive_file": 0, "events": {}, "pressure": read_psi(d / "memory.pressure")}
    out["cpu_weight"] = val("cpu.weight")
    try:  # "max 100000" (none) or "200000 100000" (CPUQuota=200%)
        q, period = ((d / "cpu.max").read_text().split() + ["100000"])[:2]
        out["cpu_quota"] = None if q == "max" else round(100 * int(q) / int(period), 1)
    except (OSError, ValueError, ZeroDivisionError):
        out["cpu_quota"] = None
    for name, key in (("memory.stat", "inactive_file"),):
        try:
            for line in (d / name).read_text().splitlines():
                k, _, v = line.partition(" ")
                if k == key:
                    out[key] = int(v)
        except (OSError, ValueError):
            pass
    try:
        out["events"] = {k: int(v) for k, _, v in (ln.partition(" ") for ln in (d / "memory.events").read_text().splitlines()) if v}
    except (OSError, ValueError):
        pass
    return out


# ── presence ──────────────────────────────────────────────────────────────────────────────────

def screen_locked(user: str) -> bool | None:
    """True / False when the graphical session's lock state is known (Linux: logind's LockedHint), else None."""
    if WINDOWS:
        return win.screen_locked(user)
    if DARWIN:
        return None  # no reliable lock signal without extra frameworks: idle_seconds() stands in
    try:
        r = _run(["loginctl", "list-sessions", "--no-legend"])
        for line in r.splitlines():
            parts = line.split()
            if len(parts) >= 3 and parts[2] == user:
                p = _run(["loginctl", "show-session", parts[0], "-p", "Type", "-p", "LockedHint"])
                if re.search(r"Type=(wayland|x11)", p):
                    return "LockedHint=yes" in p
    except (OSError, IndexError):
        pass
    return None


def console_locked(text: str | None = None, uid: int | None = None) -> bool | None:
    """macOS: is this user's screen locked? ioreg's root entry lists "CGSSessionScreenIsLocked"=Yes in the user's
    IOConsoleUsers entry only while it is (#63). The key is undocumented, so it is only ever a guard beside idle time,
    never the one signal. False when the user's entry is there without it; None when unknown (not a Mac, no ioreg,
    nobody logged in, no entry of this user's). `text` is ioreg's output (tests pass a sample)."""
    if text is None:
        if not DARWIN:
            return None
        text = _run(["ioreg", "-n", "Root", "-d1"])
    m = re.search(r'"IOConsoleUsers" = \((.*)\)\s*$', text or "", re.M)
    if not m:
        return None
    uid = os.getuid() if uid is None else uid
    for entry in re.findall(r"\{([^{}]*)\}", m.group(1)):
        if re.search(rf'"kCGSSessionUserIDKey"={uid}(?!\d)', entry):
            return '"CGSSessionScreenIsLocked"=Yes' in entry
    return None


def idle_seconds() -> float | None:
    """Seconds since the last keyboard or mouse input (macOS: IOHIDSystem; Windows: GetLastInputInfo), or None when
    unknown."""
    if WINDOWS:
        return win.idle_seconds()
    if not DARWIN:
        return None
    m = re.search(r'"HIDIdleTime" = (\d+)', _run(["ioreg", "-c", "IOHIDSystem", "-d", "4"]))
    return int(m.group(1)) / 1e9 if m else None


# ── keeping the machine awake ─────────────────────────────────────────────────────────────────

AWAKE_UNIT = "godfather-awake"


def awake_active(state_dir: Path) -> bool:
    if WINDOWS:
        try:
            pid = int((state_dir / "awake.pid").read_text())
            return portable.pid_alive(pid) and win.AWAKE_MARK in cmdline(str(pid))
        except (OSError, ValueError):
            return False
    if LINUX:
        if not shutil.which("systemctl"):
            return False
        return subprocess.run(["systemctl", "--user", "is-active", "--quiet", AWAKE_UNIT],
                              capture_output=True).returncode == 0
    try:
        pid = int((state_dir / "awake.pid").read_text())
        return portable.pid_alive(pid) and "caffeinate" in _run(["ps", "-o", "comm=", "-p", str(pid)])
    except (OSError, ValueError):
        return False


def awake_start(state_dir: Path, why: str = "queue work in flight"):
    """Hold off idle sleep until awake_stop(). Linux: a systemd-inhibit lock in a transient user unit. macOS:
    caffeinate -i in the background (its pid kept in the state folder). Windows: a small hidden Python that asks
    SetThreadExecutionState for "system required" for as long as it lives (pid kept the same way). A closed lid still sleeps."""
    if WINDOWS:
        p = subprocess.Popen(win.awake_command(), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             creationflags=0x00000008 | 0x00000200 | 0x08000000)  # DETACHED | NEW_PROCESS_GROUP | NO_WINDOW
        state_dir.mkdir(parents=True, exist_ok=True)
        (state_dir / "awake.pid").write_text(str(p.pid))
        return
    if LINUX:
        if not shutil.which("systemd-run"):  # no systemd: nothing here can hold a lock
            return
        subprocess.run(["systemd-run", "--user", f"--unit={AWAKE_UNIT}", "--collect", "--quiet",
                        "systemd-inhibit", "--what=sleep:idle", "--who=Varys",
                        f"--why={why}", "--mode=block", "sleep", "infinity"], timeout=20, capture_output=True)
        return
    p = subprocess.Popen(["caffeinate", "-i"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
    state_dir.mkdir(parents=True, exist_ok=True)
    (state_dir / "awake.pid").write_text(str(p.pid))


def awake_stop(state_dir: Path):
    if WINDOWS:
        try:
            pid = int((state_dir / "awake.pid").read_text())
            if win.AWAKE_MARK in cmdline(str(pid)):
                portable.terminate(pid)
        except (OSError, ValueError):
            pass
        (state_dir / "awake.pid").unlink(missing_ok=True)
        return
    if LINUX:
        if not shutil.which("systemctl"):
            return
        subprocess.run(["systemctl", "--user", "stop", AWAKE_UNIT], timeout=20, capture_output=True)
        return
    try:
        pid = int((state_dir / "awake.pid").read_text())
        if "caffeinate" in _run(["ps", "-o", "comm=", "-p", str(pid)]):
            os.kill(pid, signal.SIGTERM)
    except (OSError, ValueError):
        pass
    (state_dir / "awake.pid").unlink(missing_ok=True)


# ── services ──────────────────────────────────────────────────────────────────────────────────

# The queue's background jobs: systemd user units on Linux, launchd agents on macOS, Task Scheduler tasks on Windows
# (\\Varys\\Dispatch and \\Varys\\Dashboard, opq_platform_win.TASKS).
SERVICES = {"timer": ("varys.timer", "local.varys.dispatch"),
            "dashboard": ("varys-ui.service", "local.varys.ui")}


def service_state(kind: str) -> str:
    """'active', 'inactive' or '' (unknown) for one of SERVICES."""
    unit, label = SERVICES[kind]
    if WINDOWS:
        return win.service_state(kind)
    if LINUX:
        return _run(["systemctl", "--user", "is-active", unit]).strip()
    out = _run(["launchctl", "list", label])
    return "active" if out.strip() else "inactive"


def machine_guards() -> dict:
    """What protects the machine itself (Linux: a hardware watchdog, earlyoom or systemd-oomd). macOS has its own
    memory killer and no watchdog setting: reported as None (not applicable); so does Windows."""
    if DARWIN or WINDOWS:
        return {"watchdog": None, "earlyoom": None, "oomd": None}
    wd = _run(["systemctl", "show", "-p", "RuntimeWatchdogUSec", "--value"]).strip()
    return {"watchdog": bool(wd) and wd not in ("0", "infinity", "0s"),
            "earlyoom": _run(["systemctl", "is-active", "earlyoom"]).strip() == "active",
            "oomd": _run(["systemctl", "is-active", "systemd-oomd"]).strip() == "active"}


# ── Claude's login ────────────────────────────────────────────────────────────────────────────

def keychain_service(account_dir: str, home: Path) -> str:
    """The macOS Keychain item Claude Code keeps an account's login in: "Claude Code-credentials" for the default
    config folder, with "-<first 8 hex of sha256(folder)>" added for any other (CLAUDE_CONFIG_DIR)."""
    d = os.path.normpath(os.path.expanduser(account_dir))
    if d == os.path.normpath(str(home / ".claude")):
        return "Claude Code-credentials"
    return "Claude Code-credentials-" + hashlib.sha256(d.encode()).hexdigest()[:8]


def oauth_credentials(account_dir: str, home: Path | None = None) -> dict:
    """An account's claude.ai login ({accessToken, refreshToken, expiresAt, …}), read only; {} when there is none.
    Linux keeps it in <config dir>/.credentials.json; macOS in the login Keychain (the file when it exists)."""
    try:
        return json.loads(Path(account_dir, ".credentials.json").read_text())["claudeAiOauth"] or {}
    except (OSError, ValueError, KeyError, TypeError):
        pass
    if not DARWIN:
        return {}
    raw = _run(["security", "find-generic-password", "-s", keychain_service(account_dir, home or Path.home()), "-w"])
    try:
        return json.loads(raw)["claudeAiOauth"] or {}
    except (ValueError, KeyError, TypeError):
        return {}


def has_token(account_dir: str) -> bool:
    """#163: does this config folder run on a one-year token pinned in its settings.json (env.CLAUDE_CODE_OAUTH_TOKEN),
    or the original's older <folder>/.oauth-token file? (opq_seats.pinned_token reads the same two.) A Vampire seat's folder
    (its .vampire-seat marker, #334) counts: its token is leased per session."""
    if Path(account_dir, ".vampire-seat").exists():
        return True
    try:
        env = json.loads(Path(account_dir, "settings.json").read_text()).get("env") or {}
        if str(env.get("CLAUDE_CODE_OAUTH_TOKEN") or "").strip():
            return True
    except (OSError, ValueError, AttributeError):
        pass
    try:
        return bool(Path(account_dir, ".oauth-token").read_text().strip())
    except OSError:
        return False


def has_login(account_dir: str, home: Path | None = None) -> bool:
    """Does this Claude config folder hold a claude.ai login, or a one-year token (#163)? (setup.sh uses it to find
    accounts.)"""
    if oauth_credentials(account_dir, home) or has_token(account_dir):
        return True
    home = home or Path.home()
    d = Path(account_dir)
    cfg = home / ".claude.json" if os.path.normpath(str(d)) == os.path.normpath(str(home / ".claude")) else d / ".claude.json"
    try:
        return bool(json.loads(cfg.read_text()).get("oauthAccount"))
    except (OSError, ValueError, AttributeError):
        return False


# ── the desktop app (#51) ─────────────────────────────────────────────────────────────────────
# What `varys open` needs from the system: is there a desktop, a notice, starting and stopping the background
# services, a browser that opens app windows, whether that window is open (its profile's lock) and bringing it
# forward, a terminal, a yes/no dialog. Each says what it returns when it can't (the launcher falls back: a second
# window instead of a raise, a browser tab instead of an app window, a shut down without asking).

def graphical() -> bool:
    """Is there a desktop to put an icon and a window on? macOS: yes. Linux: a Wayland or X display in this
    session or in the user's service manager (setup.sh may run over ssh while the desktop is up)."""
    if DARWIN or WINDOWS:
        return True
    if os.environ.get("WAYLAND_DISPLAY") or os.environ.get("DISPLAY"):
        return True
    env = _run(["systemctl", "--user", "show-environment"])
    return bool(re.search(r"^(WAYLAND_DISPLAY|DISPLAY)=\S", env, re.M))


def desktop_env() -> dict:
    """The graphical session's variables (display, bus, desktop name), for a launcher run from a service or a
    terminal that lacks them: this process's own first, then the user's service manager's."""
    keys = ("WAYLAND_DISPLAY", "DISPLAY", "XDG_CURRENT_DESKTOP", "XDG_SESSION_TYPE", "DBUS_SESSION_BUS_ADDRESS", "XAUTHORITY")
    out = {k: os.environ[k] for k in keys if os.environ.get(k)}
    if DARWIN or WINDOWS or ("WAYLAND_DISPLAY" in out or "DISPLAY" in out):
        return out
    for line in _run(["systemctl", "--user", "show-environment"]).splitlines():
        k, _, v = line.partition("=")
        if k in keys and k not in out and v:
            out[k] = v
    return out


def xdg_data_home() -> Path:
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")


def xdg_config_home() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")


def notify(title: str, body: str, icon: str = "varys") -> bool:
    """A desktop notice (notify-send, or macOS's own). False when there's no way to show one."""
    import shutil
    if WINDOWS:
        return win.notify(title, body)
    if DARWIN:
        esc = lambda s: s.replace("\\", "\\\\").replace('"', '\\"')  # noqa: E731
        return subprocess.run(["osascript", "-e", f'display notification "{esc(body)}" with title "{esc(title)}"'],
                              capture_output=True, timeout=10).returncode == 0
    if not shutil.which("notify-send"):
        return False
    try:
        return subprocess.run(["notify-send", "-a", "Varys", "-i", icon, title, body], capture_output=True,
                              timeout=10, env={**os.environ, **desktop_env()}).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def _agent(kind: str) -> tuple[str, Path]:
    label = SERVICES[kind][1]
    return label, Path.home() / "Library/LaunchAgents" / f"{label}.plist"


def service_installed(kind: str) -> bool:
    """Is the timer / dashboard registered here (a systemd user unit, a launchd agent, a scheduled task)?"""
    if WINDOWS:
        return win.task_info(kind)["installed"]
    if DARWIN:
        return _agent(kind)[1].exists()
    return _run(["systemctl", "--user", "show", "-p", "LoadState", "--value", SERVICES[kind][0]]).strip() == "loaded"


def service_start(kind: str) -> bool:
    if WINDOWS:
        return win.service_start(kind)
    if not DARWIN:
        try:
            return subprocess.run(["systemctl", "--user", "start", SERVICES[kind][0]], capture_output=True, timeout=30).returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            return False
    label, plist = _agent(kind)
    dom = f"gui/{os.getuid()}"
    _run(["launchctl", "bootstrap", dom, str(plist)])  # loaded already: an error, and that's fine
    return subprocess.run(["launchctl", "kickstart", f"{dom}/{label}"], capture_output=True, timeout=30).returncode == 0


def service_stop(kind: str) -> bool:
    if WINDOWS:
        return win.service_stop(kind)
    if not DARWIN:
        try:
            return subprocess.run(["systemctl", "--user", "stop", SERVICES[kind][0]], capture_output=True, timeout=30).returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            return False
    label, _ = _agent(kind)
    return subprocess.run(["launchctl", "bootout", f"gui/{os.getuid()}/{label}"], capture_output=True, timeout=30).returncode == 0


# Browsers that open a window of their own for one page (--app=): the Chromium family. Firefox-based ones can't.
LINUX_BROWSERS = ["chromium-browser", "chromium", "google-chrome", "google-chrome-stable", "brave-browser", "brave",
                  "microsoft-edge", "microsoft-edge-stable", "vivaldi", "vivaldi-stable"]
MAC_BROWSERS = ["Google Chrome", "Chromium", "Brave Browser", "Microsoft Edge", "Vivaldi", "Arc"]


def app_browser(prefer: str = "") -> str | None:
    """The browser the window opens in: `prefer` (APP_BROWSER) when it exists, else the first Chromium-family one
    found. Linux: a command's full path; macOS: an application's name; Windows: Edge (always there), Chrome or Brave's
    exe. None: there's none (a tab instead)."""
    import shutil
    if WINDOWS:
        return win.app_browser(prefer)
    if DARWIN:
        names = ([prefer] if prefer else []) + MAC_BROWSERS
        for b in names:
            if any(Path(d, f"{b}.app").exists() for d in ("/Applications", Path.home() / "Applications")):
                return b
        return None
    for b in ([prefer] if prefer else []) + LINUX_BROWSERS:
        p = shutil.which(b)
        if p:
            return p
    return None


def profile_pid(profile: Path) -> int | None:
    """The browser process that has this profile open, from the lock Chromium keeps in it (SingletonLock →
    "<host>-<pid>"; Windows: a process whose command line names the folder); None when it isn't running (a stale lock
    after a crash counts as not running)."""
    if WINDOWS:
        return win.profile_pid(profile)
    try:
        pid = int(os.readlink(Path(profile) / "SingletonLock").rsplit("-", 1)[1])
    except (OSError, ValueError, IndexError):
        return None
    return pid if portable.pid_alive(pid) else None


def kwin() -> bool:
    """Is this a KDE Plasma session whose window manager takes scripts over D-Bus?"""
    import shutil
    return (LINUX and "KDE" in (desktop_env().get("XDG_CURRENT_DESKTOP") or "").upper()
            and bool(shutil.which("gdbus")))


KWIN_RAISE = """// Varys (#51): bring its window forward. `varys open` loads this for a moment, runs it and unloads it.
(function () {
  var list = workspace.windowList ? workspace.windowList() : workspace.clientList();
  for (var i = 0; i < list.length; i++) {
    var w = list[i];
    var cls = String(w.resourceClass || "").toLowerCase(), app = String(w.desktopFileName || "").toLowerCase();
    if (w.pid == @@PID@@ || ((cls == "@@CLASS@@" || app == "@@CLASS@@") && !w.skipTaskbar)) {
      if (w.minimized) w.minimized = false;
      if (workspace.activeWindow !== undefined) workspace.activeWindow = w; else workspace.activeClient = w;
      return;
    }
  }
})();
"""


def raise_window(pid: int, wm_class: str = "godfather", state_dir: Path | None = None) -> bool:
    """Bring the window of process `pid` forward. KDE: a KWin script by the window's process (and its class), run
    over D-Bus and unloaded again. macOS: System Events, by process id. Elsewhere (GNOME on Wayland has no way to
    do it): False, and the launcher opens a second window instead. Windows: user32, by process id."""
    if WINDOWS:
        return win.raise_window(pid)
    if DARWIN:
        return subprocess.run(["osascript", "-e", f'tell application "System Events" to set frontmost of (first process '
                               f'whose unix id is {int(pid)}) to true'], capture_output=True, timeout=15).returncode == 0
    if not kwin():
        return False
    env = {**os.environ, **desktop_env()}
    d = Path(state_dir or Path.home() / ".local/state/varys")
    d.mkdir(parents=True, exist_ok=True)
    js = d / "godfather-raise.js"
    js.write_text(KWIN_RAISE.replace("@@PID@@", str(int(pid))).replace("@@CLASS@@", re.sub(r"[^a-z0-9._-]", "", wm_class.lower())))
    base = ["gdbus", "call", "--session", "--dest", "org.kde.KWin"]
    scripting = base + ["--object-path", "/Scripting", "--method"]

    def call(cmd):
        try:
            return subprocess.run(cmd, capture_output=True, text=True, timeout=10, env=env)
        except (OSError, subprocess.TimeoutExpired):
            return subprocess.CompletedProcess(cmd, 1, "", "")

    call(scripting + ["org.kde.kwin.Scripting.unloadScript", "godfather-raise"])
    r = call(scripting + ["org.kde.kwin.Scripting.loadScript", str(js), "godfather-raise"])
    m = re.search(r"(-?\d+)", r.stdout)
    if r.returncode != 0 or not m or int(m.group(1)) < 0:
        return False
    ran = False
    for path in (f"/Scripting/Script{m.group(1)}", f"/{m.group(1)}"):  # Plasma 6, then 5
        if call(base + ["--object-path", path, "--method", "org.kde.kwin.Script.run"]).returncode == 0:
            ran = True
            break
    import time as _t
    _t.sleep(0.5)
    call(scripting + ["org.kde.kwin.Scripting.unloadScript", "godfather-raise"])
    return ran


def open_url(url: str) -> bool:
    """A page in the default browser."""
    import shutil
    if WINDOWS:
        return win.open_url(url)
    cmd = ["open", url] if DARWIN else ([shutil.which("xdg-open"), url] if shutil.which("xdg-open") else None)
    if not cmd:
        return False
    subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True, env={**os.environ, **desktop_env()})
    return True


TERMINALS = [("konsole", ["-e"]), ("gnome-terminal", ["--"]), ("kgx", ["-e"]), ("xfce4-terminal", ["-x"]),
             ("alacritty", ["-e"]), ("kitty", []), ("foot", []), ("wezterm", ["start", "--"]), ("ptyxis", ["--"]),
             ("x-terminal-emulator", ["-e"]), ("xterm", ["-e"])]


def terminal_cmd(cmd: list[str]) -> list[str] | None:
    """`cmd` in a new terminal window: $TERMINAL, else the first terminal found; macOS: Terminal.app."""
    import shlex
    import shutil
    if WINDOWS:
        return win.terminal_cmd(cmd)
    if DARWIN:
        line = " ".join(shlex.quote(c) for c in cmd).replace("\\", "\\\\").replace('"', '\\"')
        return ["osascript", "-e", f'tell application "Terminal" to do script "{line}"', "-e", 'tell application "Terminal" to activate']
    own = os.environ.get("TERMINAL")
    if own and shutil.which(own):
        flag = next((f for t, f in TERMINALS if t == Path(own).name), ["-e"])
        return [shutil.which(own), *flag, *cmd]
    for t, flag in TERMINALS:
        p = shutil.which(t)
        if p:
            return [p, *flag, *cmd]
    return None


def confirm(title: str, text: str, yes: str = "OK") -> bool | None:
    """A yes/no dialog: kdialog, zenity, or macOS's own. None when there's no way to ask."""
    import shutil
    env = {**os.environ, **desktop_env()}
    if WINDOWS:
        return win.confirm(title, text, yes)
    try:
        if DARWIN:
            esc = lambda s: s.replace("\\", "\\\\").replace('"', '\\"')  # noqa: E731
            r = subprocess.run(["osascript", "-e", f'display dialog "{esc(text)}" with title "{esc(title)}" buttons '
                                f'{{"Cancel", "{esc(yes)}"}} default button "{esc(yes)}"'], capture_output=True, timeout=600)
            return r.returncode == 0
        if shutil.which("kdialog"):
            return subprocess.run(["kdialog", "--title", title, "--yes-label", yes, "--no-label", "Cancel", "--yesno", text],
                                  capture_output=True, timeout=600, env=env).returncode == 0
        if shutil.which("zenity"):
            return subprocess.run(["zenity", "--question", "--title", title, "--ok-label", yes, "--cancel-label", "Cancel",
                                   "--text", text], capture_output=True, timeout=600, env=env).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return None
    return None
