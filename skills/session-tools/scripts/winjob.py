"""winjob — memory and CPU caps for a session's process on native Windows: a Job Object (#263 step 2). Standard library only.

Linux caps a session with a systemd scope (sessions.py); Windows has Job Objects. The process goes into a job of its own
named vyq-<session>; everything it starts afterwards (Claude's tools, its shells) is in the job too:

    apply(name, pid, caps) -> (True, "") | (False, why)     caps = {slice, high, max, swap[, cpu_weight, cpu_quota]}

  max         the most one process in the job may commit (JOB_OBJECT_LIMIT_PROCESS_MEMORY): the one that goes over fails its
              allocation and dies, the rest of the session carries on (systemd's MemoryMax with OOMPolicy=continue)
  cpu_quota   "200%" = two cores' worth, a hard cap (CPU rate control, hard cap; a share of the whole machine)
  cpu_weight  1-10000 (100 is the kernel's usual) as the job's relative weight 1-9, when there is no cpu_quota
  high, swap, slice have no Windows counterpart and are ignored.

The size and rate arithmetic (parse_size, cpu_rate, cpu_weight_9) is plain Python and tests on any system; the Win32 calls are
only made on Windows. The job is left to Windows to end: it goes with its last process (no kill-on-close).
"""
from __future__ import annotations

import math
import os
import re
import sys

UNITS = {"": 1, "B": 1, "K": 1 << 10, "M": 1 << 20, "G": 1 << 30, "T": 1 << 40}


def parse_size(text) -> int | None:
    """"3276M" / "2G" / "512K" / "1048576" (systemd's sizes) as bytes; None when it isn't one."""
    m = re.fullmatch(r"\s*([0-9]+(?:\.[0-9]+)?)\s*([KMGT]?)B?\s*", str(text or ""), re.I)
    if not m:
        return None
    return int(float(m.group(1)) * UNITS[m.group(2).upper()])


def cpu_rate(quota, ncpu: int | None = None) -> int | None:
    """systemd's CPUQuota ("200%": two cores) as the job's hard cap: hundredths of a percent of the whole machine, 1-10000."""
    m = re.fullmatch(r"\s*([0-9]+(?:\.[0-9]+)?)\s*%?\s*", str(quota or ""))
    if not m or float(m.group(1)) <= 0:
        return None
    n = ncpu or os.cpu_count() or 1
    return max(1, min(10000, round(float(m.group(1)) / n * 100)))


def cpu_weight_9(weight) -> int | None:
    """systemd's CPUWeight (1-10000, 100 usual) as a job weight 1-9 (5 usual), on a log scale."""
    try:
        w = float(weight)
    except (TypeError, ValueError):
        return None
    if w <= 0:
        return None
    return max(1, min(9, round(1 + 8 * math.log10(max(w, 1.0)) / 4)))


def plan(caps: dict, ncpu: int | None = None) -> dict:
    """What the job gets: {"memory": bytes|None, "rate": hundredths|None, "weight": 1-9|None}."""
    rate = cpu_rate(caps.get("cpu_quota"), ncpu)
    return {"memory": parse_size(caps.get("max")), "rate": rate,
            "weight": None if rate else cpu_weight_9(caps.get("cpu_weight"))}


def apply(name: str, pid, caps: dict) -> tuple[bool, str]:
    """Put process pid in the job vyq-<name> with the caps. (False, why) when it can't (not Windows, no such process)."""
    if sys.platform != "win32":
        return False, "Job Object caps are Windows-only"
    p = plan(caps)
    if not (p["memory"] or p["rate"] or p["weight"]):
        return False, "the caps hold nothing a job can limit"
    try:
        return _win_apply(name, int(pid), p)
    except Exception as e:  # noqa: BLE001 (ctypes: a missing export or a bad struct is a message, never a crash)
        return False, f"{type(e).__name__}: {e}"


def _win_apply(name: str, pid: int, p: dict) -> tuple[bool, str]:
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)

    class BASIC(ctypes.Structure):
        _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                    ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                    ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD), ("SchedulingClass", wintypes.DWORD)]

    class IO(ctypes.Structure):
        _fields_ = [(n, ctypes.c_uint64) for n in ("ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
                                                   "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]

    class EXTENDED(ctypes.Structure):
        _fields_ = [("BasicLimitInformation", BASIC), ("IoInfo", IO), ("ProcessMemoryLimit", ctypes.c_size_t),
                    ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
                    ("PeakJobMemoryUsed", ctypes.c_size_t)]

    class CPU(ctypes.Structure):  # the union is one DWORD: CpuRate (hard cap) or Weight
        _fields_ = [("ControlFlags", wintypes.DWORD), ("Value", wintypes.DWORD)]

    k32.CreateJobObjectW.restype = wintypes.HANDLE
    k32.OpenProcess.restype = wintypes.HANDLE
    job = k32.CreateJobObjectW(None, f"vyq-{name}")  # an existing job of that name is opened, not duplicated
    if not job:
        return False, f"CreateJobObject failed ({ctypes.get_last_error()})"
    try:
        if p["memory"]:
            info = EXTENDED()
            info.BasicLimitInformation.LimitFlags = 0x100  # JOB_OBJECT_LIMIT_PROCESS_MEMORY
            info.ProcessMemoryLimit = p["memory"]
            if not k32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)):  # ExtendedLimitInformation
                return False, f"memory limit refused ({ctypes.get_last_error()})"
        if p["rate"] or p["weight"]:
            cpu = CPU()
            cpu.ControlFlags = 0x1 | (0x4 if p["rate"] else 0x2)  # ENABLE | HARD_CAP | WEIGHT_BASED
            cpu.Value = p["rate"] or p["weight"]
            if not k32.SetInformationJobObject(job, 15, ctypes.byref(cpu), ctypes.sizeof(cpu)):  # CpuRateControlInformation
                return False, f"cpu limit refused ({ctypes.get_last_error()})"
        proc = k32.OpenProcess(0x0100 | 0x0001, False, pid)  # PROCESS_SET_QUOTA | PROCESS_TERMINATE: what assigning needs
        if not proc:
            return False, f"no process {pid} ({ctypes.get_last_error()})"
        try:
            if not k32.AssignProcessToJobObject(job, proc):
                return False, f"couldn't put {pid} in the job ({ctypes.get_last_error()})"
        finally:
            k32.CloseHandle(proc)
        return True, ""
    finally:
        k32.CloseHandle(job)
