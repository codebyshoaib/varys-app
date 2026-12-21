"""opq_tidy — the tick's housekeeping after finished work (#263 quick win 5, from #309's research).

  stale scopes   A queue session (p<id>-… / q<id>-…) runs in a systemd scope of its own (vyq-<name>.scope). Closing the
                 session leaves whatever it started in the background alive in that scope: three of five live scopes
                 belonged to finished tasks, one held 2 GB for three days. A scope with no open session behind it, once
                 it is a few minutes old, is stopped (--no-block). Nothing else is touched: only vyq-p/q<id>- units.
  briefs         briefs/<id>-<role>-<time>.md older than BRIEF_KEEP_DAYS (14; 0 = forever) go (416 of them were on disk).
  finished list  A done or dropped task nobody has marked seen for AWAY_AGE_DAYS (7; 0 = never) is marked seen by the
                 tick, so the Finished badge can reach zero (104 were "new", 68 KB of the 155 KB /api/state poll).
  scratchpads    Claude Code's per-session scratch folders (/tmp/claude-<uid>/<project>/<session>) pile up in RAM-backed
                 /tmp (303 folders, 3.9 GB). A folder nothing in has changed for SCRATCH_KEEP_HOURS (48; 0 = never) goes,
                 at most every 6 hours. The session being worked in changes its folder, so it never qualifies.

Linux only for scopes (systemd); scratch pruning anywhere /tmp/claude-<uid> exists. Never raises into the tick."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import time
from pathlib import Path

import opq

QUEUE_UNIT = re.compile(r"^vyq-([pq]\d+-.+?)(?:-\d+)?\.scope$")  # vyq-<session name>[-<pid>].scope
SCOPE_GRACE_S = 180      # a scope younger than this may belong to a session still being started
SCRATCH_EVERY_S = 6 * 3600


def stale_scopes(units: list[tuple[str, float]], open_names, now_mono: float, grace: float = SCOPE_GRACE_S) -> list[str]:
    """units: (unit name, seconds since it became active). The queue scopes no open session names, old enough to be
    sure. The unit's stem is vyq-<name> or vyq-<name>-<pid>; a name that merely starts with another's doesn't match."""
    open_names = set(open_names)
    out = []
    for unit, age in units:
        m = QUEUE_UNIT.match(unit)
        if not m or age < grace:
            continue
        stem = unit[len("vyq-"):-len(".scope")]
        if any(stem == n or re.fullmatch(re.escape(n) + r"-\d+", stem) for n in open_names):
            continue
        out.append(unit)
    return out


def _systemctl(*args, timeout=15) -> str:
    r = subprocess.run(["systemctl", "--user", *args], capture_output=True, text=True, timeout=timeout)
    return r.stdout


def list_scopes() -> list[tuple[str, float]]:
    if not shutil.which("systemctl"):
        return []
    units = [ln.split()[0] for ln in _systemctl("list-units", "--type=scope", "--no-legend", "--plain", "--no-pager",
                                                "vyq-*").splitlines() if ln.strip()]
    out = []
    mono = time.monotonic()
    for u in units:
        if not QUEUE_UNIT.match(u):
            continue
        v = _systemctl("show", u, "-p", "ActiveEnterTimestampMonotonic", "--value").strip()
        try:
            out.append((u, mono - int(v) / 1e6))
        except ValueError:
            continue  # no age, no stopping
    return out


def reap_scopes(con, dry: bool = False) -> list[str]:
    """A running or planning task's session is never reaped, even if tmux didn't list it just now (a tmux that can't be
    asked would otherwise make every scope look abandoned): the tick's tend_sessions requeues a dead one, and its scope
    goes on a later tick."""
    live = {r["session"] for r in con.execute("SELECT session FROM tasks WHERE session IS NOT NULL AND status IN ('running','planning')")}
    stale = stale_scopes(list_scopes(), set(opq.open_sessions()) | live, time.monotonic())
    done = []
    for unit in stale:
        if not dry:
            r = subprocess.run(["systemctl", "--user", "stop", "--no-block", unit], capture_output=True, text=True, timeout=30)
            if r.returncode != 0:
                done.append(f"couldn't stop {unit}: {(r.stderr or r.stdout).strip()[-120:]}")
                continue
        done.append(f"stopped {unit}: its session is closed")
    return done


def _newest(path: Path) -> float:
    newest = path.lstat().st_mtime
    for root, dirs, files in os.walk(path, followlinks=False):
        for n in dirs + files:
            try:
                newest = max(newest, os.lstat(os.path.join(root, n)).st_mtime)
            except OSError:
                pass
    return newest


def scratch_root() -> Path:
    return Path(os.environ.get("OPQ_SCRATCH_ROOT") or f"/tmp/claude-{(os.getuid() if hasattr(os, "getuid") else 0)}")


def prune_scratch(keep_hours: float, root: Path | None = None, now: float | None = None, dry: bool = False) -> tuple[int, int]:
    """Remove each <root>/<project>/<session> folder untouched for keep_hours: (folders, bytes). Symlinks are never
    followed; only folders exactly two levels under the root go."""
    root = root or scratch_root()
    now = time.time() if now is None else now
    if keep_hours <= 0 or not root.is_dir() or root.is_symlink():
        return 0, 0
    n = size = 0
    for proj in root.iterdir():
        if proj.is_symlink() or not proj.is_dir():
            continue
        for sess in proj.iterdir():
            if sess.is_symlink() or not sess.is_dir():
                continue
            try:
                if now - _newest(sess) < keep_hours * 3600:
                    continue
                b = sum(os.lstat(os.path.join(r, f)).st_size for r, _, fs in os.walk(sess) for f in fs
                        if os.path.lexists(os.path.join(r, f)))
                if not dry:
                    shutil.rmtree(sess, ignore_errors=True)
                n, size = n + 1, size + b
            except OSError:
                continue
    return n, size


def prune_briefs(keep_days: float, folder: Path | None = None, now: float | None = None, dry: bool = False) -> int:
    """Remove briefs/*.md not changed for keep_days. Only plain files of that folder, by that name pattern."""
    folder = folder or (opq.DATA_DIR / "briefs")
    now = time.time() if now is None else now
    if keep_days <= 0 or not folder.is_dir():
        return 0
    n = 0
    for f in folder.glob("*-*-*.md"):
        try:
            if f.is_file() and not f.is_symlink() and now - f.lstat().st_mtime > keep_days * 86400:
                if not dry:
                    f.unlink()
                n += 1
        except OSError:
            continue
    return n


def age_out_unseen(con, days: float, dry: bool = False) -> int:
    """Mark seen (by "queue", one event) the finished and dropped tasks that have been new for more than `days`."""
    if days <= 0:
        return 0
    cutoff = opq.now() - days * 86400
    ids = [r["id"] for r in con.execute(
        f"SELECT id FROM tasks WHERE status IN ('done','dropped') AND {opq.UNSEEN} AND COALESCE(finished_at, updated_at) < ? ORDER BY id",
        (cutoff,))]
    if ids and not dry:
        opq.mark_seen(con, ids, who="queue")
    return len(ids)


def tick(con, dry: bool = False) -> list[str]:
    """Log lines for what was tidied. The stale-scope check runs every tick (two cheap systemctl calls); the scratch
    pruning at most every 6 hours."""
    out = []
    try:
        out += reap_scopes(con, dry)
    except (OSError, subprocess.SubprocessError, ValueError) as e:
        out.append(f"tidy scopes: {type(e).__name__}: {e}")
    try:  # once a day: old briefs, and finished work that has been "new" for a week
        if time.time() - float(opq.kv_get(con, "tidy_daily_at", 0) or 0) >= 86400:
            if not dry:
                opq.kv_set(con, "tidy_daily_at", time.time())
            cfg = opq.config()
            nb = prune_briefs(float(cfg.get("BRIEF_KEEP_DAYS", opq.DEFAULTS["BRIEF_KEEP_DAYS"])), dry=dry)
            na = age_out_unseen(con, float(cfg.get("AWAY_AGE_DAYS", opq.DEFAULTS["AWAY_AGE_DAYS"])), dry=dry)
            if nb:
                out.append(f"tidy briefs: removed {nb} older than {cfg.get('BRIEF_KEEP_DAYS', opq.DEFAULTS['BRIEF_KEEP_DAYS'])} days")
            if na:
                out.append(f"tidy finished: {na} task(s) new for over {cfg.get('AWAY_AGE_DAYS', opq.DEFAULTS['AWAY_AGE_DAYS'])} days counted seen")
    except (OSError, ValueError) as e:
        out.append(f"tidy daily: {type(e).__name__}: {e}")
    try:
        last = float(opq.kv_get(con, "tidy_scratch_at", 0) or 0)
        keep = float(opq.config().get("SCRATCH_KEEP_HOURS", opq.DEFAULTS["SCRATCH_KEEP_HOURS"]))
        if time.time() - last >= SCRATCH_EVERY_S:
            if not dry:
                opq.kv_set(con, "tidy_scratch_at", time.time())
            n, size = prune_scratch(keep, dry=dry)
            if n:
                out.append(f"tidy scratchpads: removed {n} untouched for {keep:g}h ({size / 1e6:.0f} MB)")
    except (OSError, ValueError) as e:
        out.append(f"tidy scratchpads: {type(e).__name__}: {e}")
    return out
