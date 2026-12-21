"""opq_perf — how the queue's agents performed, and what missed. Read-only: it changes nothing in the queue.

  perf(con, id)        one task's timeline: time in each state (adding up to its wall time), why approved
                       work waited, launch tries and failures, nudges, parks, gate blocks, accounts,
                       tokens, outcome
  perf_list(con, …)    the same, one line per task
  misses(con, since)   anomalies flagged automatically (the 2–3 Nov misses are its fixtures)

`q perf [id]`, `q misses`, the dashboard (/api/perf, /api/misses, the Problems button, Stats › What slipped) and Varys's
snapshot read it; the tick pokes Varys once per new high-severity miss that is still going on.

Sources, oldest first: the events table (every task's history), the transitions table (status / hold /
hands / now, written by a trigger since #11), ticks.jsonl (one line per tick since #11: free slots, the
hold, why each waiting task waited), dispatch.log (pokes, "still open"), gate.jsonl (what the gate
stopped), the needs table, and the task sessions' transcripts (tokens, "Login expired", a brief sent twice).
Before ticks.jsonl existed, why approved work waited is worked out from the events and dispatch.log, else
"unknown". Times in each state use today's off-hours setting (the window and the days off) for the past too.
"""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

import opq
import sessions  # noqa: E402  (the session tools' module: opq puts their folder on the path)

# Thresholds; each can be set in ~/.config/varys/config.
PERF_DEFAULTS = {
    "MISS_SINCE": "1d",              # the window q misses and the dashboard show by default
    "MISS_READY_STALL_MIN": "10",    # approved, startable, a slot free, yet not started for longer than this
    "MISS_LAUNCH_FAILS": "2",        # this many failed launches of one task within an hour
    "MISS_POKE_REPEAT": "3",         # the same poke into Varys this many times within a day
    "MISS_STUCK_TICKS": "3",         # a task's old session "still open" for this many ticks in a row
    "MISS_HOLD_AFTER_MIN": "10",     # a task held "until #N" still held this long after #N stopped
    "MISS_OPERATOR_WAIT_H": "12",    # a plan or a parked task waiting on the operator longer than this
    "MISS_NEED_STALE_H": "24",       # an open operator-only step older than this
    "MISS_STARTING_MIN": "5",        # a queue session stuck at startup (a trust or login prompt) this long
}
TERMINAL = ("done", "dropped")
OPERATOR = ("plan_ready", "parked", "done_check")  # #374: Done? waits on the operator too
STATE_ORDER = ["inbox", "planning", "plan_ready", "ready", "running", "parked", "done_check", "done", "dropped"]
SEVERITY = {"high": 0, "medium": 1, "low": 2}


def setting(cfg, key) -> float:
    try:
        return float(cfg.get(key, PERF_DEFAULTS[key]))
    except (TypeError, ValueError):
        return float(PERF_DEFAULTS[key])


def parse_since(s, ref=None) -> float:
    """'3d', '12h', '90m', '1d6h' back from now, or 'YYYY-MM-DD[ HH:MM]'. ValueError says why."""
    ref = opq.now() if ref is None else ref
    s = (s or "").strip().lower()
    if re.fullmatch(r"(?:\d+(?:\.\d+)?[dhm])+", s):
        return ref - sum(float(n) * {"d": 86400, "h": 3600, "m": 60}[u] for n, u in re.findall(r"(\d+(?:\.\d+)?)([dhm])", s))
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return time.mktime(time.strptime(s, fmt))
        except ValueError:
            pass
    raise ValueError(f"--since takes 3d, 12h, 90m or YYYY-MM-DD[ HH:MM], not {s!r}")


def dur(secs) -> str:
    secs = max(0, int(secs or 0))
    if secs < 60:
        return f"{secs}s"
    m = secs // 60
    if m < 60:
        return f"{m}m"
    h, m = divmod(m, 60)
    if h < 48:
        return f"{h}h {m:02d}m" if m else f"{h}h"
    d, h = divmod(h, 24)
    return f"{d}d {h}h" if h else f"{d}d"


def when(ts) -> str:
    return time.strftime("%a %d %b %H:%M", time.localtime(ts)) if ts else "-"


# ── the logs ──────────────────────────────────────────────────────────────────────────────────

_FILE_CACHE: dict = {}


def _cached(path: Path, parse):
    try:
        st = path.stat()
    except OSError:
        return []
    key = (str(path), parse.__name__)
    hit = _FILE_CACHE.get(key)
    if hit and hit[0] == (st.st_size, st.st_mtime):
        return hit[1]
    try:
        val = parse(path)
    except OSError:
        val = []
    _FILE_CACHE[key] = ((st.st_size, st.st_mtime), val)
    return val


_LOG_LINE = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d) (?:\[dry\] )?(.*)$")


def _parse_dispatch_log(path: Path) -> list:
    out = []
    for raw in path.read_text(errors="replace").splitlines():
        m = _LOG_LINE.match(raw)
        if m:
            try:
                ts = time.mktime(time.strptime(m.group(1), "%Y-%m-%d %H:%M:%S"))
            except ValueError:
                continue
            if raw.find("[dry] ") == 20:
                continue  # a dry run changed nothing
            out.append([ts, m.group(2)])
        elif out:
            out[-1][1] += "\n" + raw  # a multi-line message (a launch error with the screen)
    return [tuple(x) for x in out]


def dispatch_log() -> list:
    """[(at, message)] from dispatch.log."""
    return _cached(opq.STATE_DIR / "dispatch.log", _parse_dispatch_log)


def _parse_jsonl(path: Path) -> list:
    out = []
    for raw in path.read_text(errors="replace").splitlines():
        try:
            d = json.loads(raw)
        except ValueError:
            continue
        if isinstance(d, dict) and isinstance(d.get("at"), (int, float)):
            out.append(d)
    return out


def gate_log() -> list:
    return _cached(opq.STATE_DIR / "gate.jsonl", _parse_jsonl)


def ticks() -> list:
    """ticks.jsonl (and the one older file kept when it rolls over), oldest first."""
    return sorted(_cached(opq.STATE_DIR / "ticks.jsonl.1", _parse_jsonl) + _cached(opq.STATE_DIR / "ticks.jsonl", _parse_jsonl),
                  key=lambda d: d["at"])


# ── transcripts: tokens, login errors, briefs ─────────────────────────────────────────────────

_TX: dict = {}
_LOGIN = re.compile(r"login expired|please run /login|oauth token has expired|authentication_error|\b401\b", re.I)
TOKEN_KEYS = ("output", "input", "cache_read", "cache_write")
_UKEYS = ("output_tokens", "input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")
SCAN_VERSION = 2  # 2 (#29): side threads counted apart, tokens per hour; a cache entry without it is scanned again


def _sum_usage(us) -> list:
    us = list(us)
    return [sum(u.get(k) or 0 for u in us) for k in _UKEYS]


def scan_transcript(path: str) -> dict:
    """Tokens a conversation used (each reply counted once), API errors such as 'Login expired', and how many
    queue briefs were typed into it. The main thread and side threads (sub-agent work an older Claude Code wrote
    inline, isSidechain) are counted apart; a sub-agent's own transcript (…/<session>/subagents/*.jsonl) is all
    side thread. Tokens per hour too ("hours": {hour start: [output, input, cache read, cache write]}, the main
    thread's and the side threads' together), so a range or a day can be summed. Cached on the file's size."""
    try:
        st = os.stat(path)
    except OSError:
        return {}
    key = (st.st_size, st.st_mtime)
    hit = _TX.get(path)
    if hit and hit[0] == key:
        return hit[1]
    disk = _disk_cache().get(path)
    if disk and tuple(disk[0]) == key and disk[1].get("v") == SCAN_VERSION:
        _TX[path] = (key, disk[1])
        return disk[1]
    all_side = f"{os.sep}subagents{os.sep}" in path
    usage, side, errors, briefs, first, last = {}, {}, [], 0, None, None
    with open(path, "rb") as f:
        for raw in f:
            if b'"usage"' not in raw and b"isApiErrorMessage" not in raw and b"[Queue task" not in raw:
                continue
            try:
                d = json.loads(raw)
            except ValueError:
                continue
            is_side = all_side or bool(d.get("isSidechain"))
            ts = opq.iso_to_ts(d.get("timestamp"))
            if ts and not (is_side and not all_side):
                first = first or ts
                last = ts
            m = d.get("message") or {}
            if d.get("type") == "assistant":
                u = m.get("usage")
                if u and not d.get("isApiErrorMessage"):
                    k = m.get("id") or d.get("uuid")
                    book = side if is_side else usage
                    prev = book.get(k)
                    if not prev or (u.get("output_tokens") or 0) >= (prev[1].get("output_tokens") or 0):
                        book[k] = (ts or (prev[0] if prev else None), u)
                if d.get("isApiErrorMessage") and not is_side:
                    c = m.get("content")
                    text = c if isinstance(c, str) else " ".join(b.get("text", "") for b in c or [] if isinstance(b, dict))
                    errors.append([ts, (text or "").strip()[:160]])
            elif d.get("type") == "user" and not d.get("isMeta") and not is_side:
                c = m.get("content")
                text = c if isinstance(c, str) else " ".join(b.get("text", "") for b in c or [] if isinstance(b, dict) and b.get("type") == "text")
                if (text or "").lstrip().startswith("[Queue task"):
                    briefs += 1
    hours: dict = {}  # hour start: [output, input, cache read, cache write, of which side-thread output]
    for book, is_side in ((usage, all_side), (side, True)):
        for ts, u in book.values():
            h = str(int((ts or first or 0) // 3600 * 3600))
            row = hours.setdefault(h, [0, 0, 0, 0, 0])
            for i, v in enumerate(_sum_usage([u])):
                row[i] += v
            if is_side:
                row[4] += u.get("output_tokens") or 0
    main_t, side_t = _sum_usage(u for _, u in usage.values()), _sum_usage(u for _, u in side.values())
    if all_side:  # a sub-agent's own transcript: all of it is side thread
        main_t, side_t = [0, 0, 0, 0], [a + b for a, b in zip(main_t, side_t)]
        nside, nmain = len(usage) + len(side), 0
    else:
        nside, nmain = len(side), len(usage)
    val = {"v": SCAN_VERSION, **dict(zip(TOKEN_KEYS, main_t)), "replies": nmain,
           "side": {**dict(zip(TOKEN_KEYS, side_t)), "replies": nside}, "hours": hours,
           "api_errors": errors[-20:], "briefs": briefs, "first": first, "last": last}
    _TX[path] = (key, val)
    _disk_put(path, key, val)
    return val


def subagent_files(path: str) -> list[dict]:
    """A session's sub-agent transcripts: <folder>/<session>/subagents/**/agent-*.jsonl, each with its
    description from the .meta.json beside it (Claude Code writes them there since late 2026)."""
    out = []
    base = Path(path).with_suffix("") / "subagents"
    if not base.is_dir():
        return out
    for f in sorted(base.rglob("*.jsonl")):
        name = f.stem
        try:
            meta = json.loads(f.with_suffix(".meta.json").read_text())
            name = meta.get("description") or meta.get("agentType") or name
        except (OSError, ValueError):
            pass
        out.append({"path": str(f), "name": str(name)[:80]})
    return out


_DISK: dict = {}


def _disk_path() -> Path:
    return opq.STATE_DIR / "perf-transcripts.json"


def _disk_cache() -> dict:
    if not _DISK:
        try:
            _DISK.update(json.loads(_disk_path().read_text()))
        except (OSError, ValueError):
            _DISK["_"] = 1
    return _DISK


def _disk_put(path, key, val):
    """Keep scans across runs (a long transcript takes a moment); a write that fails is only a slower next run."""
    c = _disk_cache()
    c[path] = [list(key), val]
    try:
        p = _disk_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_name(p.name + f".{os.getpid()}")
        tmp.write_text(json.dumps({k: v for k, v in c.items() if k == "_" or os.path.exists(k)}))
        tmp.replace(p)
    except OSError:
        pass


_TITLES: dict = {}
_TITLE = re.compile(rb'"customTitle": ?"([^"]{1,80})"')


def _titles(adir: str, since: float) -> dict:
    """{session name rc-new gave it: [conversation files]} on one account, for files written since <since>;
    each file's names cached on its size."""
    import glob
    out: dict = {}
    for f in glob.glob(os.path.join(adir, "projects", "*", "*.jsonl")):
        try:
            st = os.stat(f)
        except OSError:
            continue
        if st.st_mtime < since:
            continue
        hit = _TITLES.get(f)
        if not hit or hit[0] != (st.st_size, st.st_mtime):
            try:
                with open(f, "rb") as fh:
                    head = fh.read(65536)
                    tail = b""
                    if st.st_size > 65536:
                        fh.seek(max(65536, st.st_size - 65536))
                        tail = fh.read()
            except OSError:
                continue
            hit = ((st.st_size, st.st_mtime), {m.decode("utf-8", "replace") for m in _TITLE.findall(head + tail)})
            _TITLES[f] = hit
        for name in hit[1]:
            out.setdefault(name, []).append(f)
    return out


def task_files(con, tid) -> list[dict]:
    """[{path, name, account, live}] — every conversation file of a task's planner and worker sessions:
    those its start events name, and any other conversation rc-new gave its usual names (p<id>-… / q<id>-…),
    such as a planner whose launch looked failed (a trust prompt) but ran after all."""
    t = opq.get_task(con, tid)
    files = {}
    known = opq.task_sessions(con, tid)
    for a in opq.accounts():
        idx = _titles(a["dir"], t["created_at"] - 300)
        for pre in ("p", "q"):
            name = f"{pre}{t['id']}-{opq.slug(t['title'])}"
            for f in idx.get(name, []):
                files.setdefault(f, {"path": f, "name": name, "account": a["name"], "live": False})
    for (name, acct), since in known.items():
        try:
            adir = opq.account_dir(acct)
        except SystemExit:
            continue
        for s in opq.live_sessions(adir):
            if s.get("name") == name and s.get("sessionId") and s.get("cwd"):
                p = Path(adir, "projects", re.sub(r"[^A-Za-z0-9]", "-", s["cwd"]), s["sessionId"] + ".jsonl")
                if p.exists():
                    files[str(p)] = {"path": str(p), "name": name, "account": acct, "live": True}
        hit = opq._TASK_FILES.get((name, acct))
        if not hit or opq.now() - hit[0] > 30:
            hit = (opq.now(), opq.named_transcripts(adir, name, since - 300))
            opq._TASK_FILES[(name, acct)] = hit
        for f in hit[1]:
            files.setdefault(f, {"path": f, "name": name, "account": acct, "live": False})
    return list(files.values())


def _zero() -> dict:
    return {**{k: 0 for k in TOKEN_KEYS}, "replies": 0}


def _add(into: dict, frm: dict) -> dict:
    for k in (*TOKEN_KEYS, "replies"):
        into[k] = into.get(k, 0) + (frm.get(k) or 0)
    return into


def tokens_of_files(files: list[dict], hours=False) -> dict:
    """Tokens of conversation files ({path, account}) and their sub-agents: everything (output, input, cache
    read, cache write, replies), the main thread and the sub-agents apart, per account; with hours=True also
    {hour start: {account: [output, input, cache read, cache write]}}."""
    tot = {**_zero(), "sessions": 0, "main": _zero(), "subagents": {**_zero(), "agents": []}, "by_account": {}, "api_errors": []}
    hrs: dict = {}

    def hour_add(s, acct):
        for h, v in (s.get("hours") or {}).items():
            row = hrs.setdefault(h, {}).setdefault(acct, [0, 0, 0, 0, 0])
            for i in range(5):
                row[i] += v[i]

    for f in files:
        s = scan_transcript(f["path"])
        if not s:
            continue
        acct = f.get("account") or "?"
        tot["sessions"] += 1
        _add(tot["main"], s)
        side = s.get("side") or {}
        if side.get("replies"):
            _add(tot["subagents"], side)
            tot["subagents"]["agents"].append({"name": "side threads in the main transcript", **{k: side.get(k) or 0 for k in (*TOKEN_KEYS, "replies")}})
        ba = tot["by_account"].setdefault(acct, _zero())
        _add(ba, s)
        _add(ba, side)
        tot["api_errors"] += [[ts, opq.mask(x)] for ts, x in s.get("api_errors") or []]
        hour_add(s, acct)
        for sa in subagent_files(f["path"]):
            x = scan_transcript(sa["path"])
            if not x:
                continue
            xs = x.get("side") or {}
            _add(tot["subagents"], xs)
            _add(ba, xs)
            tot["subagents"]["agents"].append({"name": sa["name"], **{k: xs.get(k) or 0 for k in (*TOKEN_KEYS, "replies")}})
            hour_add(x, acct)
    _add(tot, tot["main"])
    _add(tot, tot["subagents"])
    tot["subagents"]["count"] = len(tot["subagents"]["agents"])
    tot["api_errors"] = sorted(tot["api_errors"], key=lambda e: e[0] or 0)[-10:]
    if hours:
        tot["hours"] = hrs
    return tot


def tokens(con, tid, hours=False) -> dict:
    """A task's tokens: its planner and worker sessions and their sub-agents (tokens_of_files)."""
    return tokens_of_files(task_files(con, tid), hours)


# ── a task's states over time ─────────────────────────────────────────────────────────────────

_SET = re.compile(r"(?:^|, )(status|hands)=([a-z_]+|None)\b")
_STARTS = ("planner-started", "worker-started", "worker-resumed", "started")


def launch_kind(text: str) -> str:
    t = (text or "").lower()
    if "too long" in t:
        return "too-long"
    if "still running" in t or "still open" in t:
        return "still-running"
    if "trust" in t:
        return "trust"
    if "login" in t or "401" in t:
        return "login"
    return "other"


LAUNCH_WORDS = {"too-long": "the command was too long", "still-running": "its last session was still running",
                "trust": "a folder-trust prompt", "login": "the account's login had expired", "other": "an error"}


def _initial_hands(t, evs):
    """What hands a task had when it was added. `q add` leaves hands NULL unless told (just-do-it: solo);
    the events don't say, so: the current value when nothing ever changed it, else NULL."""
    changed = [e for e in evs if (e["kind"] == "set" and _SET.search(e["text"] or "") and "hands=" in (e["text"] or ""))
               or e["kind"] in ("just-do-it", "triaged", "release")
               or (e["kind"] == "hold" and "operator's own" in (e["text"] or ""))]
    if not changed:
        return t["hands"]
    added = next((e for e in evs if e["kind"] == "added"), None)
    return "solo" if added and (added["text"] or "").startswith("[just do it]") else None


def _apply(st: dict, e) -> dict:
    """The task's state after one event (the queue's rules, as q and q-dispatch apply them)."""
    s = dict(st)
    k, x = e["kind"], e["text"] or ""
    if k == "added":
        s["status"] = "ready" if x.startswith("[just do it]") else "inbox"
    elif k in _STARTS:
        s.update(status="planning" if k == "planner-started" else "running", now=False, resume=False, attempts=s["attempts"] + 1)
    elif k == "planned":
        s["status"] = "plan_ready"
    elif k == "revise":
        s["status"] = "inbox"
    elif k == "approved-plan":
        s.update(status="ready", attempts=0, resume=False)
    elif k == "just-do-it":
        s.update(status="ready", hands=s["hands"] if s["hands"] in ("solo", "review") else "solo")
    elif k == "triaged":
        parts = x.split("/")
        s.update(status="ready", hands=parts[1] if len(parts) > 1 else s["hands"])
    elif k == "parked":
        s["status"] = "parked"
    elif k in ("done", "done-approved"):
        s["status"] = "done"
    elif k == "done-check":  # #374: finished, waiting for the operator's OK
        s["status"] = "done_check"
    elif k in ("answered", "approved", "redo"):
        s.update(status="ready", resume=True)
    elif k == "woke":
        if "wrote on Slack" in x and s["status"] == "parked":
            s.update(status="ready", resume=True)
        elif "back in the queue" in x or "wrote on Slack" in x:
            s["held"] = False
    elif k == "declined":
        s["status"] = "done"
    elif k in ("declined-plan", "dropped"):
        s["status"] = "dropped"
    elif k == "requeued":
        s["status"] = "inbox" if x.startswith("planner") else "ready"
        if "ended" in x:
            s["resume"] = True
    elif k == "paused":
        s.update(status="inbox" if s["status"] == "planning" else "ready", resume=True)
    elif k == "set":
        for key, val in _SET.findall(x):
            if key == "status" and val in opq.STATUSES:
                s["status"] = val
            elif key == "hands":
                s["hands"] = None if val == "None" else val
    elif k == "now":
        s.update(now=True, held=False)
    elif k == "hold":
        s.update(held=True, now=False)
        if "operator's own" in x:  # 3 Nov: tasks marked the operator's own only to hold them became plain holds (hands NULL)
            s["hands"] = None
    elif k == "release":
        s["held"] = False
        if s["hands"] == "mine":
            s["hands"] = "solo" if s["status"] == "ready" else None
    elif k == "wake" and x.startswith("on hold"):
        s.update(held=True, now=False)
    elif k == "launch-failed":
        s["attempts"] += 1
        if s["attempts"] >= 3 and s["status"] in ("ready", "inbox"):
            s["status"] = "parked"  # launch() parks after the third failure, with no event of its own
    return s


def changes(con, t) -> tuple[list, str]:
    """[(at, state, cause)] oldest first, and where it came from: 'events' (replayed), 'transitions'
    (recorded) or both (events until the first recorded change)."""
    evs = con.execute("SELECT id, at, kind, actor, text FROM events WHERE task_id=? ORDER BY at, id", (t["id"],)).fetchall()
    trs = con.execute("SELECT * FROM transitions WHERE task_id=? ORDER BY at, id", (t["id"],)).fetchall()
    st = {"status": "inbox", "held": False, "hands": _initial_hands(t, evs), "now": False, "resume": False, "attempts": 0}
    out = [(t["created_at"], st, "added")]
    cut = trs[0]["at"] if trs else None
    for e in evs:
        if cut is not None and e["at"] >= cut:
            break
        new = _apply(st, e)
        if new != st:
            out.append((max(e["at"], t["created_at"]), new, e["kind"]))
            st = new
    for r in trs:
        cause = next((e["kind"] for e in evs if abs(e["at"] - r["at"]) < 2 and e["kind"] not in ("dashboard", "progress", "step")),
                     "change")
        new = {"status": r["status"], "held": bool(r["held"]), "hands": r["hands"], "now": bool(r["now_flag"]),
               "resume": bool(r["resume"]), "attempts": r["attempts"] or 0}
        if r["old_status"] is None and out and out[0][2] == "added" and len(out) == 1:
            out = [(r["at"], new, "added")]
        else:
            out.append((r["at"], new, cause))
        st = new
    source = "transitions" if trs and len(out) == len(trs) else "events+transitions" if trs else "events"
    return out, source


def _off_edges(a: float, b: float, cfg) -> list[float]:
    """Times in (a, b) where off-hours open or close (the window and the days off)."""
    out, ts = [], a
    while True:
        nxt = opq.next_off_change(ts, cfg)
        if nxt is None or nxt >= b:
            return out
        out.append(nxt)
        ts = nxt + 1


def _replay_why(st: dict, ts: float, cfg) -> str:
    """Why work that could start didn't, from the queue's rules alone (before ticks were recorded)."""
    if st["held"]:
        return "on hold"
    if st["hands"] == "mine":
        return "the operator's own (never auto-run)"
    if st["status"] == "ready" and not (st["now"] or st["resume"] or opq.in_off_hours(ts, cfg)):
        return "waits for off-hours or a 'now'"
    if st["status"] == "ready" and st["hands"] not in ("solo", "review"):
        return "hands not set: the dispatcher skipped it"
    return "startable"


def _log_why(tid: int, a: float, b: float, failed=()) -> str | None:
    """Evidence for a startable span, from the task's failed launches and dispatch.log: a launch failing,
    an old session still open, the machine or the limits holding everything."""
    pre = f"#{tid}:"
    fails, still, holding = [k for ts, k in failed if a - 1 <= ts <= b + 1], 0, []
    for ts, msg in dispatch_log():
        if ts < a - 1 or ts > b + 1:
            continue
        if msg.startswith(pre) and "launch on" in msg and "failed" in msg:
            if not failed:  # the events have them already
                fails.append(launch_kind(msg))
        elif msg.startswith(pre) and "still open" in msg:
            still += 1
        elif re.match(r"holding \d+ task\(s\): ", msg):
            holding.append(msg.split(": ", 1)[-1])
    if fails:
        k = max(set(fails), key=fails.count)
        return f"launch failing: {LAUNCH_WORDS[k]}"
    if still:
        return "its old session was still open"
    if holding:
        return "held back: " + holding[-1][:80]
    return None


def _tick_why(tid: int, tk: dict) -> str | None:
    k = str(tid)
    if k in (tk.get("not_started") or {}):
        why = tk["not_started"][k]
        free = sum(v for v in (tk.get("free") or {}).values() if isinstance(v, (int, float)))
        return f"{why}" + (" (slots free)" if free > 0 and "slot" not in why else "")
    if k in (tk.get("waiting") or {}):
        w = tk["waiting"][k]
        return "on hold" if "hold" in w else "waits for off-hours or a 'now'" if "off-hours" in w else w
    if tk.get("paused"):
        return "dispatching paused"
    if tid in (tk.get("launched") or []) or k in (tk.get("launched") or []):
        return None
    if tk.get("hold"):
        return "held back: " + str(tk["hold"])[:80]
    # a task that could start but wasn't in the tick's lists at all: skipped silently (as hands NULL was)
    free = sum(v for v in (tk.get("free") or {}).values() if isinstance(v, (int, float)))
    return "skipped by the tick (not in its list)" + (" (slots free)" if free > 0 else "")


def _split_waiting(t, st: dict, a: float, b: float, cfg, tks: list, failed=()) -> list[tuple[float, float, str]]:
    """A waiting span (inbox or ready) as [(start, end, why)]."""
    tid = t["id"]
    first_tick = tks[0]["at"] if tks else None
    cuts = sorted({a, b, *_off_edges(a, b, cfg)} | ({first_tick} if first_tick and a < first_tick < b else set()))
    pieces = []
    for x, y in zip(cuts, cuts[1:]):
        if first_tick is not None and x >= first_tick:
            # recorded: each tick says why; its reason holds until the next tick
            inside = [tk for tk in tks if x <= tk["at"] < y]
            base = _replay_why(st, x, cfg)
            if base in ("on hold", "the operator's own (never auto-run)"):
                pieces.append((x, y, base))
                continue
            cur, cur_at = None, x
            for tk in inside:
                why = _tick_why(tid, tk)
                if why is None:
                    why = base if base != "startable" else "startable; no tick reason"
                if cur is None:
                    cur = why
                elif why != cur:
                    pieces.append((cur_at, tk["at"], cur))
                    cur, cur_at = why, tk["at"]
            pieces.append((cur_at, y, cur or (base if base != "startable" else "startable; between ticks")))
        else:
            why = _replay_why(st, x, cfg)
            if why == "startable":
                why = _log_why(tid, x, y, failed) or ("startable; reason unknown (no tick record)" if y - x > 300 else "starting (the next tick)")
            pieces.append((x, y, why))
    merged = []
    for p in pieces:
        if merged and merged[-1][2] == p[2] and abs(merged[-1][1] - p[0]) < 1:
            merged[-1] = (merged[-1][0], p[1], p[2])
        elif p[1] > p[0]:
            merged.append(p)
    return merged


def spans(con, t, cfg=None, now=None, tks=None) -> tuple[list, str, float]:
    """[{state, why, start, end, secs, cause}] covering the task's life with no gaps, its source, and its end."""
    cfg = cfg or opq.config()
    now = opq.now() if now is None else now
    tks = ticks() if tks is None else tks
    pts, source = changes(con, t)
    failed = [(e["at"], launch_kind(e["text"])) for e in con.execute(
        "SELECT at, kind, text FROM events WHERE task_id=? AND (kind='launch-failed' OR (kind='requeued' AND text LIKE '%didn''t start%'))",
        (t["id"],))]
    last = pts[-1]
    end = last[0] if last[1]["status"] in TERMINAL else max(now, last[0])
    out = []
    for i, (at, st, cause) in enumerate(pts):
        nxt = pts[i + 1][0] if i + 1 < len(pts) else end
        a, b = at, max(at, nxt)
        if st["status"] in ("inbox", "ready") and b > a:
            for x, y, why in _split_waiting(t, st, a, b, cfg, tks, failed):
                out.append({"state": st["status"], "why": why, "start": x, "end": y, "secs": y - x, "cause": cause if x == a else ""})
        else:
            out.append({"state": st["status"], "why": "", "start": a, "end": b, "secs": b - a, "cause": cause,
                        **({"held": True} if st["held"] else {})})
    merged = []
    for s in out:
        p = merged[-1] if merged else None
        if p and p["state"] == s["state"] and p["why"] == s["why"] and p.get("held") == s.get("held") and abs(p["end"] - s["start"]) < 1:
            p["end"], p["secs"] = s["end"], p["secs"] + s["secs"]
        elif s["secs"] > 0 or s is out[-1]:
            merged.append(dict(s))
    return merged, source, end


# ── one task ──────────────────────────────────────────────────────────────────────────────────

def _gate_blocks(t, names: set) -> list:
    out = []
    for g in gate_log():
        if g.get("decision") != "deny":
            continue
        if str(g.get("task")) == str(t["id"]) or (g.get("session") in names and g.get("task") in (None, "None", str(t["id"]))):
            out.append({"at": g["at"], "category": g.get("category"), "reason": opq.mask(str(g.get("reason") or ""))[:160],
                        "what": opq.mask(str(g.get("what") or ""))[:160], "session": g.get("session")})
    return out


def _parks(evs) -> list:
    out = []
    for e in evs:
        if e["kind"] != "parked":
            continue
        x = e["text"] or ""
        m = re.match(r"done except (\d+)", x)
        why = (f"needs you ({m.group(1)} step{'s' if m.group(1) != '1' else ''})" if m
               else x if e["actor"] == "dispatcher" else "a question for you")
        out.append({"at": e["at"], "why": why[:160], "by": e["actor"]})
    return out


def _outcome(t, evs) -> str:
    kinds = [e["kind"] for e in evs]
    redo = kinds.count("redo")
    tail = f" · {redo} redo{'s' if redo != 1 else ''}" if redo else ""
    st = t["status"]
    if st == "done":
        if "declined" in kinds and kinds[::-1].index("declined") < (kinds[::-1].index("done") if "done" in kinds else 10 ** 9):
            return "closed without its operator-only steps" + tail
        return ("done · reviewed OK" if t["reviewed"] else "done · not reviewed yet") + tail
    if st == "done_check":
        return "finished: waiting for your OK to be done" + tail
    if st == "dropped":
        return ("plan declined" if "declined-plan" in kinds else "dropped") + tail
    if st == "parked":
        return "parked: waiting on you" + tail
    return {"running": "in progress", "planning": "being planned", "plan_ready": "plan waiting for approval",
            "ready": "approved, not started", "inbox": "waiting for a planner"}.get(st, st) + tail


def perf(con, tid, cfg=None, deep=True) -> dict:
    """One task's performance. deep=False skips the transcripts (tokens)."""
    cfg = cfg or opq.config()
    t = opq.get_task(con, tid)
    sp, source, end = spans(con, t, cfg)
    evs = con.execute("SELECT id, at, kind, actor, text FROM events WHERE task_id=? ORDER BY at, id", (t["id"],)).fetchall()
    totals = {s: 0.0 for s in STATE_ORDER}
    waits: dict = {}
    for s in sp:
        totals[s["state"]] = totals.get(s["state"], 0.0) + s["secs"]
        if s["state"] == "ready":
            waits[s["why"]] = waits.get(s["why"], 0.0) + s["secs"]
    fails = [e for e in evs if e["kind"] == "launch-failed" or (e["kind"] == "requeued" and "didn't start" in (e["text"] or ""))]
    by_kind: dict = {}
    for e in fails:
        k = launch_kind(e["text"])
        by_kind[k] = by_kind.get(k, 0) + 1
    started = [e for e in evs if e["kind"] in _STARTS]
    names = {n for n, _ in opq.task_sessions(con, t["id"])}
    accts = []
    for e in started:
        m = re.match(r"^\S+ on (\S+)", e["text"] or "")
        if m and m.group(1) not in accts:
            accts.append(m.group(1))
    out = {
        "id": t["id"], "title": t["title"], "status": t["status"], "source": source,
        "created": t["created_at"], "end": end, "wall": end - t["created_at"], "ongoing": t["status"] not in TERMINAL,
        "spans": sp, "totals": totals,
        "waiting_on_operator": totals["plan_ready"] + totals["parked"],
        "ready_not_started": waits,
        "launches": {"tries": len(started) + len(fails), "started": len(started), "failed": len(fails), "failed_by": by_kind,
                     "failures": [{"at": e["at"], "kind": launch_kind(e["text"]), "text": opq.mask((e["text"] or "").splitlines()[0][:160])}
                                  for e in fails]},
        "nudges": [{"at": e["at"], "text": e["text"]} for e in evs if e["kind"] == "nudged"],
        "parks": _parks(evs),
        "gate_blocks": _gate_blocks(t, names),
        "accounts": accts or ([t["account"]] if t["account"] else []),
        "outcome": _outcome(t, evs),
        "redo": sum(1 for e in evs if e["kind"] == "redo"),
        # #29: when things happened, for the stats timeline's markers and sessions per account
        "approvals": [{"at": e["at"], "kind": e["kind"], "text": APPROVAL_WORDS.get(e["kind"], e["kind"])
                       + (": " + opq.mask(e["text"])[:100] if e["text"] and e["kind"] in ("answered", "revise") else "")}
                      for e in evs if e["kind"] in APPROVAL_WORDS],
        "redos": [{"at": e["at"], "text": opq.mask(e["text"] or "")[:120]} for e in evs if e["kind"] == "redo"],
        "starts": [{"at": e["at"], "kind": e["kind"], "account": m.group(2) if m else None, "session": m.group(1) if m else None}
                   for e in started for m in [re.match(r"^(\S+) on (\S+)", e["text"] or "")]],
        "waits_grouped": waits_grouped(waits),
    }
    if deep:
        out["tokens"] = tokens(con, t["id"])
    return out


APPROVAL_WORDS = {"approved-plan": "plan approved", "approved": "operator-only step approved", "just-do-it": "just do it",
                  "answered": "you answered", "revise": "you asked for changes", "reviewed": "reviewed OK"}


def why_family(why: str) -> str:
    """A wait reason without its numbers ("machine tight: CPU load 21.92 on 8 cores" → "machine tight: CPU load"),
    so a day of 3-minute ticks reads as one line."""
    w = re.sub(r"\s*\((?:slots free)\)", "", why or "")
    w = re.sub(r"(CPU load) [\d.]+ on \d+ cores?", r"\1", w)
    w = re.sub(r"[\d.]+ GB memory left \(need [\d.]+\)", "memory low", w)
    w = re.sub(r"(?:only )?[\d.]+ GB \(\d+%\) memory free \([^)]*\)", "memory low", w)  # #57's wording
    w = re.sub(r"memory pressure [\d.]+%", "memory pressure", w)
    w = re.sub(r"queue sessions use [\d.]+ of [\d.]+ GB together; one more could pass it", "queue sessions near their line", w)  # #70
    w = re.sub(r"\s*\(P0 and \"now\" still start\)", "", w)
    w = re.sub(r"[\d.]+ GB disk free", "disk low", w)
    return w.strip()


def is_machine_wait(why: str) -> bool:
    return (why or "").startswith(("machine tight", "held back: machine"))


def waits_grouped(waits: dict) -> list:
    """[[reason family, seconds, how many spans]], longest first."""
    g: dict = {}
    for why, secs in waits.items():
        f = why_family(why)
        cur = g.setdefault(f, [f, 0.0, 0])
        cur[1] += secs
        cur[2] += 1
    return sorted(g.values(), key=lambda x: -x[1])


def perf_list(con, since=None, cfg=None, deep=False) -> list:
    """One row per task that was alive since <since> (default: the last 7 days)."""
    since = opq.now() - 7 * 86400 if since is None else since
    rows = con.execute("SELECT id FROM tasks WHERE status NOT IN ('done','dropped') OR COALESCE(finished_at, updated_at)>=? "
                       "ORDER BY id", (since,)).fetchall()
    out = []
    for r in rows:
        try:
            out.append(perf(con, r["id"], cfg, deep=deep))
        except Exception as e:  # noqa: BLE001 — one odd task never hides the rest
            out.append({"id": r["id"], "error": f"{type(e).__name__}: {e}"})
    return out


# ── misses ────────────────────────────────────────────────────────────────────────────────────

def _miss(kind, severity, task, at, until, live, title, detail="", key=None, **extra) -> dict:
    return {"key": key or f"{kind}:{task or '-'}:{int(at or 0)}", "kind": kind, "severity": severity, "task": task,
            "at": at, "until": until, "live": bool(live), "title": title, "detail": detail, **extra}


_Q_CMD = re.compile(r"(?:^|[;&|(]\s*|&&\s*)q\s+(add|ok|go|approve|answer|note|progress|step|done|park|need|set|show|log|"
                    r"hold|release|now|redo|drop|say|plan|premise|wake|woke|priority|order|ls|needs|snapshot|status)\b")


def misses(con, since=None, cfg=None, deep=True, now=None) -> list:
    """Anomalies since <since> (default MISS_SINCE back), plus anything still going on, most severe and
    newest first. deep=False skips the transcripts (login errors, a brief sent twice)."""
    cfg = cfg or opq.config()
    now = opq.now() if now is None else now
    if since is None:
        since = parse_since(cfg.get("MISS_SINCE", PERF_DEFAULTS["MISS_SINCE"]), now)
    out: list = []
    tks = ticks()
    tasks = {r["id"]: r for r in con.execute("SELECT * FROM tasks")}
    alive = [t for t in tasks.values() if t["status"] not in TERMINAL or (t["finished_at"] or t["updated_at"] or 0) >= since
             or con.execute("SELECT 1 FROM events WHERE task_id=? AND at>=? LIMIT 1", (t["id"], since)).fetchone()]
    roster = None

    def in_window(a, b=None):
        return (b or a or 0) >= since

    stall = setting(cfg, "MISS_READY_STALL_MIN") * 60
    op_wait = setting(cfg, "MISS_OPERATOR_WAIT_H") * 3600
    for t in alive:
        try:
            sp, _, _ = spans(con, t, cfg, now, tks)
        except Exception:  # noqa: BLE001
            continue
        tid, live_task = t["id"], t["status"] not in TERMINAL
        for i, s in enumerate(sp):
            if not in_window(s["start"], s["end"]):
                continue
            is_last = i == len(sp) - 1 and live_task
            why = s["why"] or ""
            if s["state"] == "ready" and why.startswith("hands not set"):
                out.append(_miss("bad-hands", "high", tid, s["start"], s["end"], is_last,
                                 f"#{tid} approved but never started: hands not set, the dispatcher skipped it ({dur(s['secs'])})",
                                 f"from {when(s['start'])} to {when(s['end'])}. q-dispatch only took hands solo/review; "
                                 "fixed in #11 (NULL counts as solo)"))
            elif s["state"] in ("ready", "inbox") and s["secs"] > stall and (
                    "slots free" in why or why.startswith(("startable", "skipped"))):
                sev = "high" if "slots free" in why or why.startswith("skipped") else "medium"
                out.append(_miss("ready-stall", sev, tid, s["start"], s["end"], is_last,
                                 f"#{tid} could start but didn't for {dur(s['secs'])}: {why}",
                                 f"{s['state']} from {when(s['start'])} to {when(s['end'])}", why=why))
            elif s["state"] in OPERATOR and s["secs"] > op_wait:
                what = "its plan waited for approval" if s["state"] == "plan_ready" else "parked, waiting on you"
                out.append(_miss("operator-wait", "medium", tid, s["start"], s["end"], is_last,
                                 f"#{tid} {what} {dur(s['secs'])}", f"from {when(s['start'])} to {when(s['end'])}"))
        # a hold that names another task ("start with #8; #10 after it"), still on after that task stopped
        evs = con.execute("SELECT at, kind, text FROM events WHERE task_id=? ORDER BY at, id", (tid,)).fetchall()
        for i, e in enumerate(evs):
            if e["kind"] != "hold":
                continue
            names = [int(n) for n in re.findall(r"#(\d+)", e["text"] or "") if int(n) != tid and int(n) in tasks]
            if not names:
                continue
            released = next((x["at"] for x in evs[i + 1:] if x["kind"] in ("release", "now", "woke", "dropped")), None)
            for n in names:
                stop = _stopped_at(con, tasks[n], e["at"], cfg, now, tks)
                if stop is None:
                    continue
                end = released or now
                if end - stop > setting(cfg, "MISS_HOLD_AFTER_MIN") * 60 and in_window(stop, end):
                    out.append(_miss("hold-after", "high" if released is None else "medium", tid, stop, released, released is None,
                                     f"#{tid} held until #{n}; #{n} stopped at {when(stop)[-5:]} but #{tid} waited {dur(end - stop)} more",
                                     f"hold: “{opq.mask(e['text'] or '')[:100]}”. Since #20 the tick releases such a hold once #{n} stops "
                                     "(a stop after the hold; every task it names)",
                                     key=f"hold-after:{tid}:{n}:{int(e['at'])}"))
        # launch failures
        fails = [x for x in evs if x["kind"] == "launch-failed" or (x["kind"] == "requeued" and "didn't start" in (x["text"] or ""))]
        by_kind: dict = {}
        for x in fails:
            by_kind.setdefault(launch_kind(x["text"]), []).append(x["at"])
        for k, ats in by_kind.items():
            ats = [a for a in ats if a >= since - 3600]
            if not ats:
                continue
            burst = max(sum(1 for b in ats if a <= b < a + 3600) for a in ats)
            if k in ("too-long", "trust", "login") or burst >= setting(cfg, "MISS_LAUNCH_FAILS"):
                if not in_window(ats[-1]):
                    continue
                started_after = con.execute(f"SELECT 1 FROM events WHERE task_id=? AND at>? AND kind IN {_STARTS} LIMIT 1",
                                            (tid, ats[-1])).fetchone()
                live = live_task and not started_after and t["status"] in ("ready", "inbox")
                out.append(_miss("launch-fails", "high" if live or k in ("trust", "login") else "medium", tid, ats[0], ats[-1], live,
                                 f"#{tid} couldn't start {len(ats)}× ({dur(ats[-1] - ats[0]) if len(ats) > 1 else 'once'}): {LAUNCH_WORDS[k]}",
                                 {"too-long": "the brief went on the command line; fixed in #11 (a long brief goes through a file)",
                                  "still-running": "its conversation was still open somewhere (perhaps the operator's own terminal)",
                                  "trust": "a new folder asked 'trust this folder?' and the launch hung; since #20 a folder under TRUST_DIRS "
                                           "gets rc-new --trust, and one that still stops at a question is closed and parked",
                                  "login": "the account's login had expired"}.get(k, ""),
                                 key=f"launch-fails:{tid}:{k}:{int(ats[0])}"))
        for x in evs:
            if x["at"] < since:
                continue
            if x["kind"] == "nudged":
                out.append(_miss("nudge", "low", tid, x["at"], None, False, f"#{tid}'s session went quiet without reporting ({x['text']}); nudged"))
            elif x["kind"] == "parked" and (re.search(r"nudge|kept (stopping|dying)|over time", x["text"] or "")):
                out.append(_miss("park", "medium", tid, x["at"], None, live_task and t["status"] == "parked",
                                 f"#{tid} parked by the queue: {x['text']}"))
            elif x["kind"] == "redo":
                out.append(_miss("redo", "low", tid, x["at"], None, False, f"#{tid} sent back for a redo: {opq.mask(x['text'] or '')[:80]}"))

    # the same poke into Varys, again and again
    pokes: dict = {}
    for ts, msg in dispatch_log():
        if ts < since - 86400 or not msg.startswith(("poke godfather:", "poke godfather (", "poke chief:")):  # (urgent|quiet): #62
            continue
        body = msg.split("[queue]", 1)[-1].strip().rstrip(".")
        for part in body.split("; "):
            part = part.strip().rstrip(".")
            if part and not part.startswith("message via"):
                pokes.setdefault(part[:90], []).append(ts)
    for part, ats in pokes.items():
        burst = max(sum(1 for b in ats if a <= b < a + 86400) for a in ats)
        if burst >= setting(cfg, "MISS_POKE_REPEAT") and in_window(ats[-1]):
            ids = re.findall(r"#(\d+)", part)
            recent = sum(1 for a in ats if a >= now - 86400)
            out.append(_miss("repeat-poke", "medium", int(ids[0]) if len(ids) == 1 else None, ats[0], ats[-1],
                             now - ats[-1] < 3600 and recent >= setting(cfg, "MISS_POKE_REPEAT"),
                             f"the same poke into Varys {len(ats)}× ({dur(ats[-1] - ats[0])}): “{part[:60]}”",
                             f"{burst} within one day at most; from {when(ats[0])} to {when(ats[-1])}",
                             key=f"repeat-poke:{part[:40]}:{int(ats[0])}"))

    # an old session that stayed open, so the next one couldn't start
    runs: dict = {}
    for ts, msg in dispatch_log():
        m = re.match(r"#(\d+): (\S+) is still open; waiting for it to close", msg)
        if not m:
            continue
        key = (int(m.group(1)), m.group(2))
        r = runs.setdefault(key, [])
        if r and ts - r[-1][-1] > 15 * 60:
            r.append([ts])
        elif r:
            r[-1].append(ts)
        else:
            r.append([ts])
    for (tid, name), groups in runs.items():
        for g in groups:
            if len(g) >= setting(cfg, "MISS_STUCK_TICKS") and in_window(g[-1]):
                roster = roster if roster is not None else {s["name"]: s for s in opq.roster()}
                live = now - g[-1] < 15 * 60 and name in roster
                trust = name.startswith("p") and any(f"#{tid}: launch" in m and "trust" in m.lower()
                                                    for ts, m in dispatch_log() if g[0] - 900 <= ts <= g[0])
                out.append(_miss("stuck-session", "high" if live else "medium", tid, g[0], g[-1], live,
                                 f"{name} stayed open {dur(g[-1] - g[0])} ({len(g)} ticks), so #{tid} couldn't start",
                                 ("it sat at the 'trust this folder?' prompt; since #20 --trust answers it under TRUST_DIRS" if trust else
                                  "the session didn't close (busy, or open in someone's terminal); since #20 the tick closes a "
                                  "planner left open after q revise, once idle"),
                                 key=f"stuck-session:{name}:{int(g[0])}"))
    # live: a queue session stuck at startup, or one with no task
    try:
        roster = roster if roster is not None else {s["name"]: s for s in opq.roster()}
    except Exception:  # noqa: BLE001
        roster = {}
    by_session = {t["session"]: t for t in tasks.values() if t["session"]}
    for name, s in roster.items():
        if s["role"] not in ("worker", "planner"):
            continue
        t = by_session.get(name)
        if s["state"] == "starting" and t and t["started_at"] and now - t["started_at"] > setting(cfg, "MISS_STARTING_MIN") * 60:
            out.append(_miss("stuck-session", "high", t["id"], t["started_at"], None, True,
                             f"{name} has been starting for {dur(now - t['started_at'])}: a prompt (trust, login) is in its way",
                             f"look: {sessions.attach_hint(name)}", key=f"starting:{name}:{int(t['started_at'])}"))
        elif not t:
            out.append(_miss("orphan-session", "medium", None, s["since"], None, True,
                             f"{name} is open but no task owns it", f"{s['state']}, {s['mem_gb']} GB; close it with rc-close",
                             key=f"orphan:{name}"))

    # operator-only steps nobody will see, or that have waited too long
    dead = []  # open steps left on finished or dropped tasks: one line for all of them
    for n in con.execute("SELECT n.*, t.status AS tstatus FROM needs n LEFT JOIN tasks t ON t.id=n.task_id WHERE n.status='open'"):
        age = now - n["created_at"]
        what = opq.mask(n["action"] or "")[:90].replace("\n", " ")
        if n["task_id"] is not None and n["tstatus"] in TERMINAL:
            dead.append(n)
        elif n["task_id"] is None:
            out.append(_miss("loose-need", "medium", None, n["created_at"], None, True,
                             f"need {n['id']} from {n['session'] or 'a session'} ({n['category']}) waits on you: "
                             f"q approve --need {n['id']} / q decline --need {n['id']}",
                             f"open {dur(age)}: {what}", key=f"need:{n['id']}"))
        elif n["tstatus"] != "parked":
            out.append(_miss("orphan-need", "medium", n["task_id"], n["created_at"], None, True,
                             f"need {n['id']} on #{n['task_id']} is still open but the task is {n['tstatus']}",
                             f"open {dur(age)}: {what}", key=f"need:{n['id']}"))
        elif age > setting(cfg, "MISS_NEED_STALE_H") * 3600:
            out.append(_miss("stale-need", "low", n["task_id"], n["created_at"], None, True,
                             f"need {n['id']} on #{n['task_id']} has waited {dur(age)} for you", what, key=f"need:{n['id']}"))

    if dead:
        ids = sorted({n["task_id"] for n in dead})
        out.append(_miss("orphan-need", "low", ids[0] if len(ids) == 1 else None, min(n["created_at"] for n in dead), None, True,
                         f"{len(dead)} operator-only step(s) still open on finished or dropped tasks "
                         + ", ".join(f"#{i}" for i in ids),
                         "needs " + ", ".join(str(n["id"]) for n in dead) + ": nobody will act on them; close each with "
                         "q decline --need <n> \"why\"",
                         key="dead-needs:" + ",".join(str(n["id"]) for n in dead)))

    # the gate stopping the queue's own commands, or Varys
    for g in gate_log():
        if g.get("decision") != "deny" or g["at"] < since:
            continue
        what = str(g.get("what") or "")
        qcmd = _Q_CMD.search(what)
        gf = g.get("session") == opq.GODFATHER
        if not (qcmd or gf):
            continue
        tid = int(g["task"]) if str(g.get("task") or "").isdigit() else None
        who = "Varys" if gf else f"#{tid}" if tid else g.get("session") or "a session"
        title = (f"the gate stopped {who}'s `q {qcmd.group(1)}` as {g.get('category')}" if qcmd
                 else f"the gate stopped Varys ({g.get('category')})")
        out.append(_miss("gate-block", "medium", tid, g["at"], None, False, title,
                         f"reason: {opq.mask(str(g.get('reason') or ''))[:100]} · command: {opq.mask(what)[:100]}",
                         key=f"gate:{int(g['at'])}"))

    # an account whose login has expired (the usage endpoint answers 401): now, and in the ticks
    for a in opq.accounts():
        try:
            u = json.loads((opq.STATE_DIR / f"usage-{Path(a['dir']).name}.json").read_text())
        except (OSError, ValueError):
            continue
        u = opq._with_login(a["dir"], u)
        if not u.get("auth") or (u["auth"] == "expired" and not u.get("login_blocked")):
            continue  # a token past its date that the tick hasn't tried to renew yet is routine
        blocked = u.get("login_blocked")
        out.append(_miss("account-login", "high", None, u.get("at"), None, True,
                         f"{a['name']}'s login has expired ({u.get('error', '')[:40]}); "
                         + ("launches there are blocked until /login" if blocked else "the tick renews it, else blocks launches there"),
                         ("renewing it (a short claude -p, then a tmux session) didn't work: the operator logs in again on that account"
                          if blocked else "fixed in #20: no longer 'unknown, allow'; the tick tries a renewal at most every 30 min"),
                         key=f"account-login:{a['name']}:{time.strftime('%Y%m%d', time.localtime(now))}"))
    seen_login = set()
    for tk in tks:
        if tk["at"] < since or not tk.get("launched"):
            continue
        for acct, info in (tk.get("accounts") or {}).items():
            if re.search(r"\b401\b|unauthori", info.get("usage_error") or "", re.I) and acct not in seen_login:
                seen_login.add(acct)
                out.append(_miss("account-login", "high", None, tk["at"], None, False,
                                 f"the tick started work while {acct}'s usage check said 401 (login expired)",
                                 f"launched {tk['launched']} at {when(tk['at'])}", key=f"tick-login:{acct}:{int(tk['at'])}"))

    if deep:
        for t in alive:
            for f in task_files(con, t["id"]):
                s = scan_transcript(f["path"])
                if not s or (s.get("last") or 0) < since:
                    continue
                logins = [e for e in s.get("api_errors") or [] if _LOGIN.search(e[1] or "")]
                if logins:
                    live = f["live"] and t["status"] in ("running", "planning") and logins[-1][0] and now - logins[-1][0] < 3600
                    out.append(_miss("login-expired", "high", t["id"], logins[0][0], logins[-1][0], live,
                                     f"{f['name']} on {f['account']} hit “{logins[0][1][:40]}”",
                                     f"{len(logins)} API error(s); the session sat there until someone logged in again",
                                     key=f"login:{f['name']}:{int(logins[0][0] or 0)}"))
                if s.get("briefs", 0) > 1:
                    out.append(_miss("brief-twice", "low", t["id"], s.get("first"), s.get("last"), False,
                                     f"{f['name']} received its brief {s['briefs']} times",
                                     "a launch that looked failed (a prompt in the way) was retried into the same conversation",
                                     key=f"brief-twice:{f['path'][-44:]}"))

    out.sort(key=lambda m: (not m["live"], SEVERITY.get(m["severity"], 3), -(m["until"] or m["at"] or 0)))
    seen, uniq = set(), []
    for m in out:
        if m["key"] not in seen:
            seen.add(m["key"])
            uniq.append(m)
    return uniq


def _stopped_at(con, t, after, cfg, now, tks):
    """When task t next stopped (parked, done, dropped) at or after <after>, from its spans."""
    try:
        sp, _, _ = spans(con, t, cfg, now, tks)
    except Exception:  # noqa: BLE001
        return None
    for s in sp:
        if s["start"] >= after - 1 and s["state"] in ("parked", "done_check", "done", "dropped"):
            return s["start"]
    return None


# #132: the dashboard's side shows a Problems button only for something broken going on now; the rest is history,
# grouped on Stats › What slipped. A wait on the operator (a plan or a parked task too long, a step or a loose need
# waiting, a task the queue parked for them) repeats Needs you. Nudges, redos, a brief sent twice and a stall the
# limits or the machine guard chose (an account past its cap takes no new work; memory tight: the Limits and Machine
# panels show those) are the queue's routine. Everything else broke.
DUPLICATE_KINDS = {"operator-wait", "stale-need", "park", "loose-need"}
ROUTINE_KINDS = {"nudge", "redo", "brief-twice"}
_BY_DESIGN = re.compile(r"takes no new work|^(?:machine tight|held back: machine)")


def miss_group(m: dict) -> str:
    """waited, routine or broke (above)."""
    k = m["kind"]
    if k in DUPLICATE_KINDS:
        return "waited"
    if k in ROUTINE_KINDS or (k == "ready-stall" and _BY_DESIGN.search(m.get("why") or "")):
        return "routine"
    return "broke"


def problems(ms: list) -> list:
    """What is broken and going on now (a live miss in the broke group): the side's red Problems button."""
    return [m for m in ms if m["live"] and miss_group(m) == "broke"]


def misses_json(con, since=None, cfg=None, deep=True) -> dict:
    """What `q misses --json` prints and /api/misses returns; each miss with its group, and the problems (#132)."""
    cfg = cfg or opq.config()
    since = parse_since(cfg.get("MISS_SINCE", PERF_DEFAULTS["MISS_SINCE"])) if since is None else since
    ms = misses(con, since, cfg, deep)
    for m in ms:
        m["group"] = miss_group(m)
    return {"since": since, "live": sum(1 for m in ms if m["live"]), "count": len(ms), "misses": ms, "problems": problems(ms)}


# ── the tick's poke, and Varys's snapshot ─────────────────────────────────────────────────

def new_live_high(con, cfg=None) -> list:
    """High-severity misses still going on that Varys hasn't heard about: [(key, line)]."""
    cfg = cfg or opq.config()
    told = _told(con)
    out = []
    for m in misses(con, opq.now() - 86400, cfg, deep=False):
        if m["live"] and m["severity"] == "high" and m["key"] not in told:
            out.append((m["key"], m["title"]))
    return out[:3]


def _told(con) -> dict:
    try:
        return json.loads(opq.kv_get(con, "perf_poked") or "{}")
    except ValueError:
        return {}


def mark_told(con, keys):
    told = {k: v for k, v in _told(con).items() if opq.now() - v < 14 * 86400}
    for k in keys:
        told[k] = opq.now()
    opq.kv_set(con, "perf_poked", json.dumps(told))


def snapshot_lines(con, cfg=None) -> list[str]:
    """The MISSES block of Varys's snapshot: what is going wrong now, and a count of the rest."""
    ms = misses(con, None, cfg, deep=False)
    if not ms:
        return []
    live = [m for m in ms if m["live"]]
    lines = [f"\nMISSES (q misses; {len(live)} still going on, {len(ms) - len(live)} more in the last day)"]
    for m in (live or ms)[:6]:
        lines.append(f"  {'●' if m['live'] else '○'} {m['severity']}: {m['title'][:150]}")
    return lines


# ── utilisation over time, and the stats timeline (#29) ──────────────────────────────────────

SAMPLE_KEEP_DAYS = 14
SAMPLE_MAX = 8 * 1024 * 1024      # past this the file is cut to the keep window too (a tick every 3 min is ~1 MB a fortnight)
MAX_POINTS = 720                  # utilisation points sent for one range; more are bucketed (max of use, min of free memory)
STATS_MAX_DAYS = 31


def _samples_path() -> Path:
    return opq.STATE_DIR / "samples.jsonl"


def sample_now(usage_by_acct: dict, res: dict, level: str, sessions: dict | None = None) -> dict:
    """One utilisation sample: each account's 5-hour and weekly % (null when unknown) and its Claude sessions
    (all, busy, the queue's planners and workers), the machine's load, cores, free memory and level."""
    accts = {}
    for a in opq.accounts():
        u = (usage_by_acct or {}).get(a["name"]) or {}
        ss = sessions.get(a["name"], []) if sessions is not None else opq.live_sessions(a["dir"])
        ok = bool(u.get("ok"))
        pct = lambda k: float(u[k]) if ok and isinstance(u.get(k), (int, float)) else None  # noqa: E731
        accts[a["name"]] = {"five_hour": pct("five_hour"), "seven_day": pct("seven_day"), "sessions": len(ss),
                            "busy": sum(1 for s in ss if s.get("status") == "busy"),
                            "queue": sum(1 for s in ss if re.match(r"^[pq]\d+-", s.get("name") or ""))}
    return {"at": round(opq.now(), 1), "load": res.get("load1"), "cores": res.get("cores"), "mem_avail_gb": res.get("mem_avail_gb"),
            "mem_total_gb": res.get("mem_total_gb"), "swap_used_pct": res.get("swap_used_pct"), "psi": res.get("psi_some60"),
            "level": level, "accounts": accts}


def record_sample(usage_by_acct: dict, res: dict, level: str, sessions: dict | None = None) -> None:
    """The tick's one line in samples.jsonl (the stats timeline's utilisation bands). Lines older than
    SAMPLE_KEEP_DAYS are cut once a day. Never stops a tick."""
    try:
        p = _samples_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "a") as f:
            f.write(json.dumps(sample_now(usage_by_acct, res, level, sessions)) + "\n")
        with open(p) as f:
            first = json.loads(f.readline() or "{}").get("at") or opq.now()
        keep = opq.now() - SAMPLE_KEEP_DAYS * 86400
        if first < keep - 86400 or p.stat().st_size > SAMPLE_MAX:
            lines = [x for x in p.read_text().splitlines() if _sample_at(x) >= keep]
            tmp = p.with_name(p.name + f".{os.getpid()}")
            tmp.write_text("".join(x + "\n" for x in lines))
            tmp.replace(p)
    except Exception:  # noqa: BLE001 — a sample is never worth a broken tick
        pass


def _sample_at(line: str) -> float:
    try:
        return float(json.loads(line).get("at") or 0)
    except (ValueError, AttributeError, TypeError):
        return 0.0


def samples(since: float, until: float) -> list:
    return [s for s in _cached(_samples_path(), _parse_jsonl) if since <= s["at"] <= until]


_LOAD = re.compile(r"CPU load ([\d.]+) on (\d+) cores?")
_MEM = re.compile(r"([\d.]+) GB (?:\(\d+%\) )?memory (?:left|free)")  # "3.2 GB memory left", "5.4 GB (16%) memory free"
_PCT = re.compile(r"(\d+(?:\.\d+)?)%")


def _bf_point(ts, text, src, level=None, worst=None) -> dict:
    d = {"at": ts, "src": src, "level": level or ("critical" if "critical" in text else "tight" if "machine tight" in text else "ok")}
    if worst:
        d["worst"] = worst
    m = _LOAD.search(text)
    if m:
        d["load"], d["cores"] = float(m.group(1)), int(m.group(2))
    m = _MEM.search(text)
    if m:
        d["mem_avail_gb"] = float(m.group(1))
    return d


def backfill(since: float, until: float) -> list:
    """The utilisation history from before the samples began, as far as the logs tell it: each tick's busiest
    window per account (ticks.jsonl says "main at 42%") and the load or free memory it held work for; before
    the ticks, dispatch.log's "holding … machine tight" lines."""
    first_sample = next(iter(_cached(_samples_path(), _parse_jsonl)), {}).get("at") or float("inf")
    tks = ticks()
    first_tick = tks[0]["at"] if tks else float("inf")
    out = []
    for ts, msg in dispatch_log():
        if since <= ts <= until and ts < min(first_tick, first_sample) and msg.startswith("holding ") and "machine" in msg:
            out.append(_bf_point(ts, msg, "log"))
    for tk in tks:
        if not (since <= tk["at"] <= until) or tk["at"] >= first_sample:
            continue
        worst = {}
        for name, info in (tk.get("accounts") or {}).items():
            m = _PCT.search((info or {}).get("why") or "")
            if m:
                worst[name] = float(m.group(1))
        text = " ".join([str(tk.get("hold") or "")] + [str(x) for x in (tk.get("not_started") or {}).values()])
        out.append(_bf_point(tk["at"], text, "tick", tk.get("level"), worst))
    return out


def _bucket(points: list, since: float, until: float, merge) -> list:
    if len(points) <= MAX_POINTS:
        return points
    width = (until - since) / MAX_POINTS
    out, cur, key = [], [], None
    for p in points:
        k = int((p["at"] - since) // width)
        if cur and k != key:
            out.append(merge(cur))
            cur = []
        cur.append(p)
        key = k
    if cur:
        out.append(merge(cur))
    return out


_LEVEL_RANK = {"ok": 0, "tight": 1, "critical": 2}


def _worst_level(ps):
    return max((p.get("level") or "ok" for p in ps), key=lambda x: _LEVEL_RANK.get(x, 0))


def _merge_samples(ps: list) -> dict:
    """Many samples as one point: the most used, the least free."""
    def mx(vals):
        vals = [v for v in vals if isinstance(v, (int, float))]
        return max(vals) if vals else None
    out = {"at": ps[-1]["at"], "load": mx(p.get("load") for p in ps), "cores": ps[-1].get("cores"),
           "mem_avail_gb": min((p["mem_avail_gb"] for p in ps if isinstance(p.get("mem_avail_gb"), (int, float))), default=None),
           "mem_total_gb": ps[-1].get("mem_total_gb"), "level": _worst_level(ps), "n": len(ps), "accounts": {}}
    for name in {n for p in ps for n in (p.get("accounts") or {})}:
        rows = [(p.get("accounts") or {}).get(name) or {} for p in ps]
        out["accounts"][name] = {k: mx(r.get(k) for r in rows) for k in ("five_hour", "seven_day", "sessions", "busy", "queue")}
    return out


def _merge_backfill(ps: list) -> dict:
    out = {"at": ps[-1]["at"], "src": ps[-1]["src"], "level": _worst_level(ps), "n": len(ps)}
    loads = [p for p in ps if "load" in p]
    if loads:
        out["load"], out["cores"] = max(p["load"] for p in loads), loads[-1]["cores"]
    mems = [p["mem_avail_gb"] for p in ps if "mem_avail_gb" in p]
    if mems:
        out["mem_avail_gb"] = min(mems)
    worst: dict = {}
    for p in ps:
        for k, v in (p.get("worst") or {}).items():
            worst[k] = max(worst.get(k, 0), v)
    if worst:
        out["worst"] = worst
    return out


def off_spans(since: float, until: float, cfg=None) -> list:
    """[[start, end]] of off-hours inside the range: with 19:00-09:30 and Sat, Sun off, Fri 19:00 → Mon 09:30 is one."""
    cfg = cfg or opq.config()
    edges = _off_edges(since, until, cfg)
    pts = [since, *edges, until]
    on = opq.in_off_hours(since, cfg)
    out = []
    for a, b in zip(pts, pts[1:]):
        if on and b > a:
            out.append([a, b])
        on = not on
    return out


def godfather_files(since: float) -> list[dict]:
    """Varys's own conversations written to since <since> (it runs on GODFATHER_ACCOUNT, in its own folder)."""
    cfg = opq.config()
    acct = cfg.get("GODFATHER_ACCOUNT") or "main"
    try:
        adir = opq.account_dir(acct)
    except SystemExit:
        return []
    if not adir:
        return []
    folder = Path(adir, "projects", re.sub(r"[^A-Za-z0-9]", "-", str(opq.GODFATHER_DIR)))
    out = []
    for f in folder.glob("*.jsonl"):
        try:
            if f.stat().st_mtime >= since:
                out.append({"path": str(f), "account": acct, "name": opq.GODFATHER})
        except OSError:
            pass
    return out


def _in_range_tokens(hours: dict, since: float, until: float) -> dict:
    """{output, input, cache_read, cache_write, subagents_output, by_account: {…}, by_day: {YYYY-MM-DD: {acct: output}}}
    from tokens per hour; an hour counts when it starts inside the range (the range's own first hour included)."""
    lo = since // 3600 * 3600
    out = {**{k: 0 for k in TOKEN_KEYS}, "subagents_output": 0, "by_account": {}, "by_day": {}}
    for h, per in (hours or {}).items():
        h = float(h)
        if not (lo <= h < until):
            continue
        day = time.strftime("%Y-%m-%d", time.localtime(h))
        for acct, v in per.items():
            for i, k in enumerate(TOKEN_KEYS):
                out[k] += v[i]
            out["subagents_output"] += v[4]
            ba = out["by_account"].setdefault(acct, {k: 0 for k in TOKEN_KEYS})
            for i, k in enumerate(TOKEN_KEYS):
                ba[k] += v[i]
            bd = out["by_day"].setdefault(day, {})
            bd[acct] = bd.get(acct, 0) + v[0]
    return out


def _overlap(s: dict, since: float, until: float) -> float:
    return max(0.0, min(s["end"], until) - max(s["start"], since))


def stats(con, since: float, until: float | None = None, cfg=None) -> dict:
    """The stats timeline's data, on one time axis from <since> to <until> (default now): off-hours, each
    account's utilisation (samples, and the backfill from before them), queue sessions per account, every task
    alive in the range (its spans clipped to it, its markers, its running and waiting-on-you time, its tokens),
    and the totals (tokens per task, account and day; waiting on you vs running; machine waits). `/api/stats`
    serves it; `q perf`'s daily summary is made from it."""
    cfg = cfg or opq.config()
    now = opq.now()
    until = now if until is None else float(until)
    since = max(float(since), until - STATS_MAX_DAYS * 86400)
    if since >= until:
        raise ValueError("the range ends before it starts")
    rows = [p for p in perf_list(con, since, cfg, deep=False) if not p.get("error") and p["created"] <= until]
    names = {a["name"] for a in opq.accounts()}
    sess_d: dict = {n: [] for n in names}
    tasks, by_task = [], []
    tot = {**{k: 0 for k in TOKEN_KEYS}, "subagents_output": 0}
    by_account: dict = {}
    by_day: dict = {}
    run_t = you_t = mach_t = wait_t = 0.0
    mach_why: dict = {}

    def add_tokens(rt):
        for k in (*TOKEN_KEYS, "subagents_output"):
            tot[k] += rt[k]
        for acct, v in rt["by_account"].items():
            ba = by_account.setdefault(acct, {k: 0 for k in TOKEN_KEYS})
            for k in TOKEN_KEYS:
                ba[k] += v[k]
        for day, per in rt["by_day"].items():
            bd = by_day.setdefault(day, {})
            for acct, v in per.items():
                bd[acct] = bd.get(acct, 0) + v

    for p in rows:
        sp = [{"state": s["state"], "why": s["why"], "start": max(s["start"], since), "end": min(s["end"], until),
               **({"held": True} if s.get("held") else {})}
              for s in p["spans"] if s["end"] >= since and s["start"] <= until]
        if not sp:
            continue
        running = sum(_overlap(s, since, until) for s in sp if s["state"] == "running")
        on_you = sum(_overlap(s, since, until) for s in sp if s["state"] in OPERATOR)
        for s in sp:
            if s["state"] in ("ready", "inbox"):
                secs = _overlap(s, since, until)
                if is_machine_wait(s["why"]):
                    mach_t += secs
                    f = why_family(s["why"]).split(": ", 1)[-1]
                    mach_why[f] = mach_why.get(f, 0) + secs
                else:
                    wait_t += secs
        run_t += running
        you_t += on_you
        # sessions per account: each planning / running span on the account its start named; the span carries it
        # too (#42: Stats' Play puts a running task on its account)
        for s in sp:
            if s["state"] not in ("planning", "running"):
                continue
            st = [x for x in p["starts"] if x["at"] <= s["start"] + 5 and x.get("account")]
            acct = st[-1]["account"] if st else (p["accounts"][0] if p["accounts"] else "?")
            s["account"] = acct
            if s["end"] > s["start"]:
                sess_d.setdefault(acct, []).extend([(s["start"], 1), (s["end"], -1)])
        mk = [{"at": x["at"], "kind": "approval", "text": x["text"]} for x in p["approvals"]]
        mk += [{"at": x["at"], "kind": "nudge", "text": "nudged: " + (x["text"] or "")} for x in p["nudges"]]
        mk += [{"at": x["at"], "kind": "gate", "text": f"the gate stopped it ({x['category']}): {x['reason']}"} for x in p["gate_blocks"]]
        mk += [{"at": x["at"], "kind": "park", "text": "parked: " + x["why"]} for x in p["parks"]]
        mk += [{"at": x["at"], "kind": "redo", "text": "sent back: " + x["text"]} for x in p["redos"]]
        mk += [{"at": x["at"], "kind": "launch-failed", "text": "couldn't start: " + LAUNCH_WORDS.get(x["kind"], x["kind"])}
               for x in p["launches"]["failures"]]
        mk = sorted((m for m in mk if since <= m["at"] <= until), key=lambda m: m["at"])
        tk = tokens(con, p["id"], hours=True)
        rt = _in_range_tokens(tk.get("hours"), since, until)
        add_tokens(rt)
        if rt["output"] or rt["input"]:
            by_task.append({"id": p["id"], "title": p["title"], **{k: rt[k] for k in (*TOKEN_KEYS, "subagents_output")}})
        tasks.append({"id": p["id"], "title": p["title"], "status": p["status"], "outcome": p["outcome"], "ongoing": p["ongoing"],
                      "created": p["created"], "accounts": p["accounts"], "spans": sp, "markers": mk,
                      "running": running, "on_you": on_you, "tokens": {k: rt[k] for k in (*TOKEN_KEYS, "subagents_output")}})
    gf = _in_range_tokens(tokens_of_files(godfather_files(since), hours=True).get("hours"), since, until)
    add_tokens(gf)
    if gf["output"] or gf["input"]:
        by_task.append({"id": "godfather", "title": "Varys (the orchestrator)", **{k: gf[k] for k in (*TOKEN_KEYS, "subagents_output")}})
    by_task.sort(key=lambda x: -x["output"])
    sessions = {}
    for acct, deltas in sess_d.items():
        n, pts = 0, [[since, 0]]
        for ts, d in sorted(deltas, key=lambda x: (x[0], x[1])):
            n += d
            if pts and abs(pts[-1][0] - ts) < 0.5:
                pts[-1][1] = n
            else:
                pts.append([ts, n])
        sessions[acct] = pts
    smp = _bucket(samples(since, until), since, until, _merge_samples)
    bf = _bucket(backfill(since, until), since, until, _merge_backfill)
    days = [{"day": d, "label": time.strftime("%a %-d %b", time.strptime(d, "%Y-%m-%d")), "output": sum(per.values()), "by_account": per}
            for d, per in sorted(by_day.items())]
    busiest = max(by_account.items(), key=lambda kv: kv[1]["output"])[0] if any(v["output"] for v in by_account.values()) else None
    return {
        "since": since, "until": until, "now": now,
        "off_hours": off_spans(since, until, cfg), "off_window": opq.off_hours(cfg)["window"], "off_label": opq.off_label(cfg),
        "accounts": [{"name": a["name"], "caps": {k: list(v) for k, v in opq.caps(a["name"], cfg).items()}} for a in opq.accounts()],
        "machine": _machine(cfg), "samples": smp, "backfill": bf, "sessions": sessions, "tasks": tasks,
        "totals": {"tokens": tot, "by_task": by_task, "by_account": by_account, "by_day": days, "busiest_account": busiest,
                   "on_you": you_t, "running": run_t, "machine_waits": mach_t, "machine_why": mach_why, "queue_waits": wait_t},
    }


def _machine(cfg) -> dict:
    """The machine's size and the lines where the queue holds work (for the bands' scales)."""
    try:
        r = opq.resources()
    except Exception:  # noqa: BLE001
        r = {}
    num = lambda k: float(cfg[k]) if str(cfg.get(k, "")).replace(".", "", 1).isdigit() else None  # noqa: E731
    ms = opq.memory_settings(cfg, r.get("mem_total_exact") or r.get("mem_total_gb") or None) if r.get("mem_total_gb") else {}
    hold = ms.get("hold")
    return {"cores": r.get("cores"), "mem_total_gb": r.get("mem_total_gb"), "load_launch": num("LOAD_LAUNCH"),
            "mem_launch_pct": hold, "mem_launch_gb": round(r["mem_total_gb"] * hold / 100, 1) if hold else None}


def compact(n) -> str:
    n = float(n or 0)
    for div, unit in ((1e9, "B"), (1e6, "M"), (1e3, "k")):
        if abs(n) >= div * 10:
            return f"{n / div:.0f}{unit}"
        if abs(n) >= div:
            return f"{n / div:.1f}{unit}"
    return f"{n:.0f}"


def summary_line(D: dict, label: str) -> str:
    """One line: tokens and who used them, the busiest account, what the machine held up, waiting vs running."""
    T = D["totals"]
    tk = T["tokens"]
    if not tk["output"] and not T["running"] and not T["on_you"]:
        return f"{label}: no queue work recorded yet"
    parts = [f"{label}: {tk['output']:,} output tokens" + (f" ({tk['subagents_output']:,} by sub-agents)" if tk["subagents_output"] else "")]
    who = [f"{'Varys' if x['id'] == 'godfather' else '#' + str(x['id'])} {x['output']:,}" for x in T["by_task"][:4] if x["output"]]
    if who:
        parts.append(", ".join(who) + (f" +{len(T['by_task']) - 4} more" if len(T["by_task"]) > 4 else ""))
    if T["busiest_account"]:
        share = 100 * T["by_account"][T["busiest_account"]]["output"] / (tk["output"] or 1)
        parts.append(f"busiest account {T['busiest_account']} ({share:.0f}% of output)")
    if T["machine_waits"] >= 60:
        fam = sorted(T["machine_why"].items(), key=lambda kv: -kv[1])
        why = fam[0][0] if len(fam) == 1 else ", ".join(f"{k} {dur(v)}" for k, v in fam)
        parts.append(f"machine held work {dur(T['machine_waits'])}" + (f" ({why})" if why else ""))
    else:
        parts.append("the machine held nothing up")
    parts.append(f"task time {dur(T['running'])} running, {dur(T['on_you'])} waiting on you")
    return " · ".join(parts)


def day_summary(con, day_start: float | None = None, cfg=None) -> str:
    """`q perf`'s first line: a day of queue work (default today, from local midnight)."""
    now = opq.now()
    if day_start is None:
        day_start = time.mktime(time.localtime(now)[:3] + (0, 0, 0, 0, 0, -1))
    end = min(now, day_start + 86400)
    today = time.strftime("%Y-%m-%d", time.localtime(now)) == time.strftime("%Y-%m-%d", time.localtime(day_start))
    label = "Today" if today else time.strftime("%a %-d %b", time.localtime(day_start))
    return summary_line(stats(con, day_start, max(end, day_start + 1), cfg), label)


# ── text, for q ───────────────────────────────────────────────────────────────────────────────

def perf_text(p: dict) -> str:
    L = [f"#{p['id']} {p['title'][:70]} — {p['outcome']}",
         f"  {dur(p['wall'])} from {when(p['created'])} to {'now' if p['ongoing'] else when(p['end'])}"
         f" · on {', '.join(p['accounts']) or '-'} · from {p['source']}"]
    L.append("  time in each state (adds up to the wall time):")
    for s in STATE_ORDER:
        v = p["totals"].get(s) or 0
        if v >= 1:
            extra = "  ← waiting on you" if s in OPERATOR else ""
            L.append(f"    {s:11} {dur(v):>8}{extra}")
    if p["ready_not_started"]:
        L.append("  approved but not started, why:")
        for why, secs, n in p.get("waits_grouped") or waits_grouped(p["ready_not_started"]):
            L.append(f"    {dur(secs):>8}  {why}" + (f" ({n} readings)" if n > 1 else ""))
    lt = p["launches"]
    fb = ", ".join(f"{n} {LAUNCH_WORDS.get(k, k)}" for k, n in sorted(lt["failed_by"].items(), key=lambda x: -x[1]))
    L.append(f"  launches: {lt['tries']} tries, {lt['started']} started, {lt['failed']} failed" + (f" ({fb})" if fb else ""))
    L.append(f"  nudges {len(p['nudges'])} · parks {len(p['parks'])} · gate blocks {len(p['gate_blocks'])}"
             + (f" · redos {p['redo']}" if p.get("redo") else ""))
    tk = p.get("tokens")
    if tk:
        sa = tk.get("subagents") or {}
        split = (f" ({tk['main']['output']:,} main thread, {sa['output']:,} by {sa.get('count', 0)} sub-agent"
                 f"{'s' if sa.get('count', 0) != 1 else ''})") if sa.get("replies") else ""
        L.append(f"  tokens: {tk['output']:,} output{split} · {tk['input'] + tk['cache_read'] + tk['cache_write']:,} input "
                 f"({tk['cache_read']:,} read from cache) · {tk['replies']} replies in {tk['sessions']} session file(s)"
                 + (f" · {len(tk['api_errors'])} API error(s)" if tk.get("api_errors") else ""))
    L.append("  timeline (· marks something that happened inside a span):")
    rows = [(s["start"], 0, f"{s['state']:10} {dur(s['secs']):>8}" + (f" — {s['why']}" if s["why"] else "")
             + (" (on hold)" if s.get("held") and not s["why"] else "")) for s in p["spans"]]
    rows += [(x["at"], 1, f"  · couldn't start: {LAUNCH_WORDS.get(x['kind'], x['kind'])}") for x in p["launches"]["failures"]]
    rows += [(x["at"], 1, f"  · nudged: {x['text']}") for x in p["nudges"]]
    rows += [(x["at"], 1, f"  · parked: {x['why'][:90]}") for x in p["parks"]]
    rows += [(x["at"], 1, f"  · gate stopped it ({x['category']}): {x['reason'][:80]}") for x in p["gate_blocks"]]
    for at, _, text in sorted(rows, key=lambda r: (r[0], r[1])):
        L.append(f"    {when(at)}  {text}")
    return "\n".join(L)


def perf_list_text(rows: list) -> str:
    L = [f"{'id':4} {'status':10} {'wall':>8} {'running':>8} {'on you':>8} {'not started':>11} {'fails':>5} {'nudges':>6}  outcome"]
    for p in rows:
        if p.get("error"):
            L.append(f"#{p['id']:<3} error: {p['error']}")
            continue
        L.append(f"#{p['id']:<3} {p['status']:10} {dur(p['wall']):>8} {dur(p['totals'].get('running')):>8} "
                 f"{dur(p['waiting_on_operator']):>8} {dur(sum(p['ready_not_started'].values())):>11} "
                 f"{p['launches']['failed']:>5} {len(p['nudges']):>6}  {p['outcome'][:40]}")
    return "\n".join(L)


def misses_text(d: dict) -> str:
    ms = d["misses"]
    if not ms:
        return f"no misses since {when(d['since'])}"
    live = [m for m in ms if m["live"]]
    over = [m for m in ms if not m["live"]]
    L = [f"Misses since {when(d['since'])}: {len(live)} still going on, {len(over)} over (q perf <id> for a task's timeline)"]
    for head, group in (("STILL GOING ON", live), ("OVER", over)):
        if not group:
            continue
        L.append(f"\n{head}")
        for m in group:
            span = f"{when(m['at'])}" + (f" → {when(m['until'])[-5:]}" if m["until"] and m["until"] - (m["at"] or 0) > 60 else "")
            L.append(f"  {m['severity']:6} {m['kind']:14} {m['title']}")
            L.append(f"  {'':6} {'':14} {span}" + (f" · {m['detail']}" if m["detail"] else ""))
    return "\n".join(L)
