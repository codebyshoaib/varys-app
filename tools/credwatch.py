#!/usr/bin/env python3
"""#430: who writes a Claude account's login or settings? Logs every change to <account>/.credentials.json and settings.json.

    python3 tools/credwatch.py [--log FILE] [folder …]      (default folders: ~/.claude ~/.claude2 ~/.claude3)

One line per change in ~/.local/state/varys/credwatch.log (mode 600): when, which file, its size, and the
likely writer: processes that have the file open, then processes started in the last 20 seconds that name a test, setup, the
queue or a Claude session (pid, parent, the first 110 characters of the command line; hooks and the gate are left out). A login file
also says whether the refresh date went forward (a refresh or /login), back (an OLD login written back over a newer
one: a stale session), whether an older refresh token (a 6-character fingerprint) came back after a newer one, or whether
it looks fake (a token under 20 characters: a test's). Only sizes, dates and fingerprints are logged, never a token. Needs inotifywait (inotify-tools). Run it with `nohup setsid python3 tools/credwatch.py &`.
Without root there is no kernel audit of the writer's pid, so this samples processes just after the write: a writer
that lives under 20 ms may only show as its parent.
"""
import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path

WATCH = ("settings.json", ".credentials.json")
NAMED = ("test_", "/tests/", "setup.sh", "godfather_setup", "opq_", "q-dispatch", "rc-new", "rc.py", "vampire", ".mjs", "q account", "install.sh")
SKIP = ("/hooks/", "statusline", "q-gate", "shell-snapshots")   # run on every tool call: noise


def procs():
    """[(pid, ppid, age_s, cmdline)] for every process we can read."""
    out = []
    try:
        hz = os.sysconf("SC_CLK_TCK")
        up = float(open("/proc/uptime").read().split()[0])
    except (OSError, ValueError):
        return out
    for p in Path("/proc").iterdir():
        if not p.name.isdigit():
            continue
        try:
            st = (p / "stat").read_text()
            rest = st[st.rindex(")") + 2:].split()
            ppid, start = int(rest[1]), int(rest[19])
            cmd = (p / "cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace").strip()
            out.append((int(p.name), ppid, up - start / hz, cmd))
        except (OSError, ValueError, IndexError):
            continue
    return out


def holders(path: str) -> list[int]:
    out = []
    for p in Path("/proc").iterdir():
        if p.name.isdigit():
            try:
                for fd in (p / "fd").iterdir():
                    if os.readlink(fd) == path:
                        out.append(int(p.name))
                        break
            except OSError:
                continue
    return out


def login_note(path: str, last: dict) -> str:
    """Dates and sizes of a login file, never the token."""
    try:
        o = json.loads(Path(path).read_text())["claudeAiOauth"]
    except (OSError, ValueError, KeyError, TypeError):
        return "login unreadable"
    exp, rexp = o.get("expiresAt") or 0, o.get("refreshTokenExpiresAt") or 0
    bits = [f"access ends {time.strftime('%d %H:%M', time.localtime(exp / 1000))}" if exp else "no access date",
            f"sign-in ends {time.strftime('%d %b', time.localtime(rexp / 1000))}" if rexp else "no sign-in date"]
    if len(str(o.get("accessToken") or "")) < 20 or len(str(o.get("refreshToken") or "")) < 20:
        bits.append("LOOKS FAKE (token under 20 characters: a test's)")
    fp = hashlib.sha256(str(o.get("refreshToken") or "").encode()).hexdigest()[:6]
    bits.append(f"refresh token #{fp}, {len(o.get('scopes') or [])} scopes, {len(json.loads(Path(path).read_text()).get('mcpOAuth') or {})} MCP logins")
    seen = last.setdefault(path + "#fps", [])
    if seen and fp != seen[-1] and fp in seen[:-1]:
        bits.append("AN OLD REFRESH TOKEN WAS WRITTEN BACK (this one was replaced earlier): a stale session")
    if not seen or seen[-1] != fp:
        seen.append(fp)
    prev = last.get(path)
    if prev:
        if rexp and prev[1] and rexp < prev[1]:
            bits.append("SIGN-IN DATE WENT BACK: an older login was written over a newer one (a stale session)")
        elif rexp and prev[1] and rexp > prev[1]:
            bits.append("new sign-in")
        elif exp and prev[0] and exp < prev[0]:
            bits.append("access date went back")
    last[path] = (exp, rexp)
    return ", ".join(bits)


def main(argv):
    log = Path.home() / ".local/state/varys/credwatch.log"
    if "--log" in argv:
        i = argv.index("--log")
        log = Path(argv[i + 1])
        argv = argv[:i] + argv[i + 2:]
    dirs = [os.path.realpath(os.path.expanduser(d)) for d in (argv or ["~/.claude", "~/.claude2", "~/.claude3"])]
    dirs = [d for d in dirs if os.path.isdir(d)]
    log.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(log, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    last: dict = {}
    me = os.getpid()
    cmd = ["inotifywait", "-m", "-q", "-e", "close_write,create,delete,moved_to,moved_from", "--format", "%w%f|%e", *dirs]
    w = subprocess.Popen(cmd, stdout=subprocess.PIPE, text=True)
    os.write(fd, f"{time.strftime('%F %T')} credwatch started on {', '.join(dirs)} (pid {me})\n".encode())
    seen = {}
    for line in w.stdout:
        path, _, ev = line.rstrip("\n").rpartition("|")
        if os.path.basename(path) not in WATCH:
            continue
        now = time.time()
        if seen.get((path, ev), 0) > now - 0.3:  # one write is often several events
            continue
        seen[(path, ev)] = now
        try:
            size = os.stat(path).st_size
        except OSError:
            size = -1
        note = login_note(path, last) if path.endswith(".credentials.json") and size > 0 else ""
        ps = procs()
        byp = {p[0]: p for p in ps}
        open_by = holders(path)
        keep = [p for p in ps if p[0] not in (me, w.pid) and (p[0] in open_by or (
            p[2] < 20 and not any(x in p[3] for x in SKIP)
            and (any(n in p[3] for n in NAMED) or os.path.basename(p[3].split(" ")[0]) == "claude")))]
        # their parents too: a writer that lived 10 ms may be known only by who started it
        for p in list(keep):
            q = byp.get(p[1])
            if q and q not in keep and not any(x in q[3] for x in SKIP) and q[0] not in (me, w.pid, 1):
                keep.append(q)
        lines = [f"{time.strftime('%F %T')} {ev} {path} ({size} B){' · ' + note if note else ''} · open by {open_by or 'nobody now'}"]
        for pid, ppid, age, c in sorted(keep, key=lambda p: p[2])[:25]:
            par = byp.get(ppid)
            lines.append(f"    pid {pid} (parent {ppid}{' ' + par[3][:50] if par else ''}) age {age:.0f}s: {c[:110]}")
        os.write(fd, ("\n".join(lines) + "\n").encode())


if __name__ == "__main__":
    main(sys.argv[1:])
