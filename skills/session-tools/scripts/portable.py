"""portable — the few process and file calls that differ between POSIX and Windows. Standard library only.

    with locked(path): …              an exclusive lock on a file, held for the block (waits for it)
    with locked(path, wait=False): …  the same, or BlockingIOError at once when someone else holds it
    pid_alive(pid)                    is that process running? (never sends it anything)
    terminate(pid, force=False)       end a process: SIGTERM (SIGKILL when force); Windows: TerminateProcess
    detach(log, argv)                 run a command in a session of its own, so it outlives the caller

POSIX: fcntl.flock, os.kill(pid, 0), setsid. Windows: msvcrt.locking, OpenProcess and its exit code (os.kill(pid, 0)
there ends the process), DETACHED_PROCESS. The lock is advisory on both: only callers that take it wait for it.
"""
from __future__ import annotations

import contextlib
import os
import subprocess
import sys
from pathlib import Path

WINDOWS = os.name == "nt"

if WINDOWS and (sys.stdout is None or sys.stderr is None):
    # pythonw (what the scheduled tasks run, with no console window) has no stdout or stderr: print() would be a no-op but
    # sys.stdout.flush() raises. Give it somewhere to write: nothing for stdout, a log for what goes wrong.
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        _log = Path(os.environ.get("USERPROFILE") or Path.home()) / ".local/state/varys/pythonw-errors.log"
        try:
            _log.parent.mkdir(parents=True, exist_ok=True)
            sys.stderr = open(_log, "a", encoding="utf-8")
        except OSError:
            sys.stderr = open(os.devnull, "w", encoding="utf-8")

if WINDOWS:  # the variables every script here reads, which Windows names differently; UTF-8 for files and pipes (the screen has ❯ and ✻)
    os.environ.setdefault("HOME", os.environ.get("USERPROFILE") or str(Path.home()))
    os.environ.setdefault("USER", os.environ.get("USERNAME", ""))
    os.environ.setdefault("LOGNAME", os.environ.get("USERNAME", ""))
    os.environ.setdefault("PYTHONUTF8", "1")

# Varys's commands (q, rc-new …) are Python files with no extension, started by path: `[str(BIN / "rc-new"), …]`.
# POSIX runs them by their #! line; Windows' CreateProcess can't. On Windows every Popen that names one of them (by
# bare name or by path, with or without .cmd) runs it on this Python instead (#263: one place, not forty call sites).
COMMANDS = ("q", "q-dispatch", "q-gate", "godfather-ui", "godfather", "rc-new", "rc-close", "rc-ensure", "rc-prune",
            "claude-rc-launcher", "slack-watch")


def command_script(arg0) -> str | None:
    """The Python file behind one of Varys's commands, named by path or bare name ('q', 'C:/…/bin/rc-new',
    'rc-close.cmd'); None for anything else. Looked up in this package's two script folders."""
    name = Path(str(arg0)).name
    if name.lower().endswith((".cmd", ".bat", ".py")):
        name = name.rsplit(".", 1)[0]
    if name not in COMMANDS:
        return None
    here = Path(__file__).resolve().parent
    for d in (here, here.parent.parent / "godfather" / "scripts"):
        if (d / name).is_file():
            return str(d / name)
    return None


def shebang_argv(argv):
    """argv with a leading Varys command replaced by [python, its file] (unchanged when it isn't one)."""
    if isinstance(argv, (list, tuple)) and argv and isinstance(argv[0], (str, os.PathLike)):
        script = command_script(argv[0])
        if script:
            return [sys.executable or "python", script, *argv[1:]]
    return argv


def _install_shim():
    real = subprocess.Popen.__init__

    def init(self, args, *a, **kw):
        if not kw.get("shell"):
            args = shebang_argv(args)
        if kw.get("start_new_session") and not kw.get("creationflags"):  # POSIX setsid: here, a console-less group of its own
            kw["creationflags"] = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
        real(self, args, *a, **kw)

    subprocess.Popen.__init__ = init


@contextlib.contextmanager
def locked(path, wait: bool = True):
    """Hold an exclusive lock on <path> (made if missing, with its folder) for the with-block. wait=False: raise
    BlockingIOError at once when another process holds it."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a+") as f:
        _lock(f, wait)
        try:
            yield f
        finally:
            _unlock(f)


def hold(path, wait: bool = True):
    """Take the lock on <path> and keep it for as long as the returned file stays open (to the end of the process, or
    its close()). wait=False: BlockingIOError at once when another process holds it."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    f = open(path, "a+")
    try:
        _lock(f, wait)
    except BaseException:
        f.close()
        raise
    return f


def _lock(f, wait: bool):
    if WINDOWS:
        import msvcrt
        f.seek(0)
        while True:
            try:  # one byte at offset 0 stands for the file; LK_NBLCK fails at once, LK_LOCK gives up after 10 s
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                return
            except OSError:
                if not wait:
                    raise BlockingIOError(f"{f.name} is locked by another process") from None
                import time
                time.sleep(0.1)
    import fcntl
    fcntl.flock(f, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))


def _unlock(f):
    if WINDOWS:
        import msvcrt
        try:
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
        except OSError:
            pass
        return
    import fcntl
    fcntl.flock(f, fcntl.LOCK_UN)


def pid_alive(pid) -> bool:
    """Is a process with this pid running now? False for a bad pid, one that has ended, or one this user may not see.
    Never signals it: on Windows os.kill(pid, 0) would end it."""
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if pid <= 0:
        return False
    if WINDOWS:
        return _win_alive(pid)
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _win_alive(pid: int) -> bool:
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.OpenProcess.restype = wintypes.HANDLE
    h = k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return False
    try:
        code = wintypes.DWORD()
        return bool(k32.GetExitCodeProcess(h, ctypes.byref(code))) and code.value == 259  # STILL_ACTIVE
    finally:
        k32.CloseHandle(h)


def process_table() -> list[tuple[int, int, str, int]]:
    """Every process as (pid, parent pid, name, resident kB; 0 when not known): ps on POSIX, a Toolhelp snapshot on Windows."""
    if not WINDOWS:
        try:
            out = subprocess.run(["ps", "-A", "-o", "pid=", "-o", "ppid=", "-o", "rss=", "-o", "comm="], capture_output=True, text=True, timeout=10).stdout
        except (OSError, subprocess.SubprocessError):
            return []
        rows = []
        for ln in out.splitlines():
            p = ln.split(None, 3)
            if len(p) >= 3 and p[0].isdigit() and p[1].isdigit():
                rows.append((int(p[0]), int(p[1]), p[3] if len(p) > 3 else "", int(p[2]) if p[2].isdigit() else 0))
        return rows
    import ctypes
    from ctypes import wintypes

    class PROCESSENTRY32W(ctypes.Structure):
        _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ProcessID", wintypes.DWORD),
                    ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", wintypes.DWORD), ("cntThreads", wintypes.DWORD),
                    ("th32ParentProcessID", wintypes.DWORD), ("pcPriClassBase", wintypes.LONG), ("dwFlags", wintypes.DWORD),
                    ("szExeFile", ctypes.c_wchar * 260)]

    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    k.Process32FirstW.argtypes = k.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
    snap = k.CreateToolhelp32Snapshot(0x2, 0)  # TH32CS_SNAPPROCESS
    if not snap or snap == wintypes.HANDLE(-1).value:
        return []
    rows = []
    try:
        e = PROCESSENTRY32W()
        e.dwSize = ctypes.sizeof(e)
        ok = k.Process32FirstW(snap, ctypes.byref(e))
        while ok:
            rows.append((e.th32ProcessID, e.th32ParentProcessID, e.szExeFile, 0))
            ok = k.Process32NextW(snap, ctypes.byref(e))
    finally:
        k.CloseHandle(snap)
    return rows


def terminate(pid, force: bool = False) -> bool:
    """End a process: SIGTERM, or SIGKILL when force. Windows has no polite signal for a process without a window:
    TerminateProcess either way. True when it was sent; False when the process isn't there."""
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if pid <= 0:
        return False
    if WINDOWS:
        import ctypes
        from ctypes import wintypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.OpenProcess.restype = wintypes.HANDLE
        h = k32.OpenProcess(0x0001, False, pid)  # PROCESS_TERMINATE
        if not h:
            return False
        try:
            return bool(k32.TerminateProcess(h, 1))
        finally:
            k32.CloseHandle(h)
    import signal
    try:
        os.kill(pid, signal.SIGKILL if force else signal.SIGTERM)
        return True
    except OSError:
        return False


def detach(log, argv: list[str], env: dict | None = None) -> subprocess.Popen:
    """Run argv in a session of its own (it outlives the caller and its terminal), output appended to <log>."""
    log = Path(log)
    log.parent.mkdir(parents=True, exist_ok=True)
    out = open(log, "a")
    kw = {"creationflags": 0x00000008 | 0x00000200} if WINDOWS else {"start_new_session": True}  # DETACHED, NEW_GROUP
    try:
        return subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=out, stderr=out, env=env, **kw)
    finally:
        out.close()


def python() -> str:
    """This Python, for running a sibling script."""
    return sys.executable or "python3"


if WINDOWS:
    _install_shim()
