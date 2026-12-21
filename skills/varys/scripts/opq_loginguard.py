"""#430: a sign-in that sticks. Claude Code keeps the login it started with in memory and writes it back when it refreshes, so a
session that was already running when the operator signed in again (/login, `q account renew`) can put its OLD login back over
the new one (8 Dec 2026: main was lost again and again). Two guards, both only reading logins, never copying or writing one:

  1. Signing in again parks first: `q account renew <name>` (a sign-in account) puts a hold on the account and parks every queue
     session on it (stopped, transcript kept, resumed on the new login afterwards), and says which Claude sessions it can't
     park (the operator's own terminals). The hold ends when the new sign-in lands, when it is cancelled, or after 45 minutes.
  2. A sign-in that landed some other way (/login in a terminal) or went backwards is noticed by the tick: each account's
     sign-in end date (refreshTokenExpiresAt) is kept; a date a day or more LATER means a new sign-in, so the queue's sessions on
     it are parked and resume on the new one; a date a day or more EARLIER, or a refresh token that was replaced and then comes
     back (its 6-character fingerprint seen before), means an old login was written back, so those sessions are parked and the
     operator is told once (only a new sign-in puts it right). Only a fingerprint of a token is kept, never the token.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path

HOLD_MAX = 45 * 60   # a hold that nobody ended (a sign-in given up on) lets go by itself
JUMP = 86400         # the sign-in end date moves a day or more: a new sign-in (later) or an old one written back (earlier)


def _opq():
    import opq
    return opq


def _hold_path(name: str) -> Path:
    return _opq().STATE_DIR / f"login-hold-{name}.json"


def _seen_path(name: str) -> Path:
    return _opq().STATE_DIR / f"login-seen-{name}.json"


def hold(name: str, why: str = "signing in again"):
    p = _hold_path(name)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"at": time.time(), "why": why}))


def held(name: str) -> dict | None:
    """The hold on an account, or None (none, or one past HOLD_MAX)."""
    try:
        h = json.loads(_hold_path(name).read_text())
    except (OSError, ValueError):
        return None
    if time.time() - (h.get("at") or 0) > HOLD_MAX:
        release(name)
        return None
    return h


def release(name: str):
    _hold_path(name).unlink(missing_ok=True)


def sign_in_end(folder: str):
    """The account's sign-in end date (ms), or None: a token seat, a Vampire seat or no login has none."""
    o = _opq()._creds(folder) or {}
    return o.get("refreshTokenExpiresAt") or None


def _fingerprint(folder: str) -> str | None:
    """Six hex characters of the refresh token's hash: enough to tell logins apart, nothing to use."""
    t = (_opq()._creds(folder) or {}).get("refreshToken")
    return hashlib.sha256(t.encode()).hexdigest()[:6] if t else None


def note_login(name: str, folder: str, now: float | None = None) -> str | None:
    """Compare the account's login with the last one seen. "new" (the sign-in end date a day or more later), "back" (a day or
    more earlier, or a refresh token that was replaced and is now back: an old login written over the newer), None (the same, an
    ordinary refresh, or nothing to compare). The date and the fingerprints are kept either way."""
    now = time.time() if now is None else now
    rte = sign_in_end(folder)
    if not rte:
        return None
    fp = _fingerprint(folder)
    p = _seen_path(name)
    try:
        seen = json.loads(p.read_text())
    except (OSError, ValueError):
        seen = {}
    prev, fps = seen.get("rte"), list(seen.get("fps") or [])
    ev = None
    if prev:
        if rte / 1000 - prev / 1000 >= JUMP:
            ev = "new"
        elif prev / 1000 - rte / 1000 >= JUMP or (fp and fps and fp != fps[-1] and fp in fps[:-1]):
            ev = "back"
    if fp and (not fps or fps[-1] != fp):
        fps.append(fp)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"rte": rte, "at": now, "fps": fps[-20:]}))
    return ev


def park_account(con, name: str, why: str) -> list[str]:
    """Park every queue session running on the account: stopped with its transcript kept, resumed (same account) once the
    hold is gone or the next tick for a new sign-in. Returns what was parked (one line each)."""
    opq = _opq()
    out = []
    for t in opq.live_tasks(con):
        if t["session_account"] != name:
            continue
        opq.park_task(con, t, why)
        out.append(f"#{t['id']} {t['session']}")
    return out


def other_claudes(folder: str, main_dir: str) -> list[int]:
    """Claude processes on this account's folder that the queue didn't start (the operator's own terminals): their pids.
    They hold the old login in memory too; the operator closes or restarts them after signing in. /proc, Linux only ([] elsewhere)."""
    pids = []
    want = os.path.realpath(folder)
    main = os.path.realpath(main_dir)
    me = os.getpid()
    try:
        procs = [p for p in Path("/proc").iterdir() if p.name.isdigit()]
    except OSError:
        return []
    for p in procs:
        try:
            argv0 = (p / "cmdline").read_bytes().split(b"\0")[0].decode(errors="replace")
            if int(p.name) == me or os.path.basename(argv0) != "claude":
                continue
            env = dict(kv.split("=", 1) for kv in (p / "environ").read_bytes().decode(errors="replace").split("\0") if "=" in kv)
        except (OSError, ValueError):
            continue
        if env.get("OPQ_TASK") or env.get("OPQ_ROLE"):
            continue  # the queue's own: parked by park_account
        d = os.path.realpath(env["CLAUDE_CONFIG_DIR"]) if env.get("CLAUDE_CONFIG_DIR") else main
        if d == want:
            pids.append(int(p.name))
    return pids
