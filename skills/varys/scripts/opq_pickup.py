"""opq_pickup — the one place that decides the order work starts in (#137).

pickup() is what the dispatcher launches from, and what the Schedule view, `q-dispatch --explain [--json]` and the Up
next lanes read: the rules in force now (when work may start, each account's room, the machine's guards, the order
rule), every waiting task in the order the dispatcher will start it (why it sits there, what holds it, and which rows
start at the next look, on which account), the running work, and what is not in line (waiting on you, on hold, yours).
Nothing else sorts tasks, so the page can't drift from the dispatcher.

"After #M" is a link here (task_deps), not a hold: a follower waits until #M stops (parks, finishes or is dropped) after
the link was made, as `q hold N "after #M"` did; it sits right under #M in the line and moves with it. `q after`, `q add
--after` and `q hold N "after #M"` make links; the upgrade turns each open "after #M" hold into one.
"""
from __future__ import annotations

import json
import re

import opq

DEPS = """
CREATE TABLE IF NOT EXISTS task_deps (
  task_id INTEGER NOT NULL,      -- the follower
  on_id INTEGER NOT NULL,        -- the task it waits for
  created_at REAL NOT NULL,      -- a stop of on_id at or after this time meets the link
  met_at REAL,                   -- when the tick saw it met (the follower's timeline says so)
  note TEXT,                     -- why, in the words it was made with ("the 0.3.1 merge it builds on")
  PRIMARY KEY (task_id, on_id)
);
CREATE INDEX IF NOT EXISTS task_deps_on ON task_deps(on_id);
"""

TICK_SECONDS = 180  # the timer's look (systemd OnUnitActiveSec / launchd StartInterval): every 3 minutes
LIVE = ("running", "planning")
LINE = ("inbox", "plan_ready", "ready")
# what is in line: the dispatcher's own (plans for new tasks; approved work), and plans waiting for your OK
LINE_SQL = ("COALESCE(held,0)=0 AND ((status='inbox' AND COALESCE(hands,'')!='mine') "
            "OR (status IN ('plan_ready','ready') AND COALESCE(hands,'solo') IN ('solo','review')))")
GROUPS = ("now", "plan", "resume", "work")  # run_key's first part: now; plans; work the machine paused; the rest
ORDER_STEPS = ["Now", "Plans", "Paused work", "Your order", "P0 → P4", "Due · stake · age"]


# ── links ─────────────────────────────────────────────────────────────────────────────────────

_AFTER = re.compile(r"^\s*after\s+(#\d+(?:\s*(?:,|and|&|\+)\s*#\d+)*)(.*)$", re.I | re.S)


def after_phrase(text: str):
    """A hold's words as links: 'after #74 (the 0.3.1 merge it builds on)' → ([74], 'the 0.3.1 merge it builds on').
    None when the words aren't "after #M…" first, or name another task besides (a hold that stays a hold)."""
    m = _AFTER.match(text or "")
    if not m:
        return None
    ids = list(dict.fromkeys(int(x) for x in re.findall(r"#(\d+)", m.group(1))))
    if m.group(2)[:1].isalnum() or m.group(2)[:1] == "_":
        return None  # 'after #12abc': not a task number
    rest = m.group(2).strip()
    if {int(x) for x in re.findall(r"#(\d+)", rest)} - set(ids):
        return None
    note = rest
    if note.startswith("(") and note.endswith(")"):
        note = note[1:-1]
    note = note.lstrip(":;,.-—– ").strip()
    return ids, note


def ensure(con):
    """The links table; the first time, each open task held only by an "after #M" hold gets its links instead (held
    cleared, an event on its timeline). Holds with other words stay holds. Never stops db()."""
    if con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='task_deps'").fetchone():
        return
    try:
        con.execute("BEGIN IMMEDIATE")
        con.execute(DEPS.split(";")[0])
        con.execute(DEPS.split(";")[1])
        upgrade(con)
        con.execute("COMMIT")
    except Exception:  # noqa: BLE001 — a failed upgrade leaves the holds as they were
        try:
            con.execute("ROLLBACK")
        except Exception:  # noqa: BLE001
            pass
        con.executescript(DEPS)


def upgrade(con) -> list[str]:
    out = []
    for t in con.execute(f"SELECT * FROM tasks WHERE COALESCE(held,0)=1 AND status IN {opq.WAITING}").fetchall():
        if opq.get_wake(t):
            continue  # a wake-up rules it
        e = con.execute(f"SELECT at, kind, text FROM events WHERE task_id=? AND kind IN {opq._HOLD_EVENTS} "
                        "ORDER BY at DESC, id DESC LIMIT 1", (t["id"],)).fetchone()
        if not e or e["kind"] != "hold":
            continue
        p = after_phrase(e["text"])
        if not p:
            continue
        ids = [i for i in p[0] if i != t["id"] and con.execute("SELECT 1 FROM tasks WHERE id=?", (i,)).fetchone()]
        if not ids:
            continue
        for i in ids:
            con.execute("INSERT OR IGNORE INTO task_deps(task_id, on_id, created_at, note) VALUES (?,?,?,?)",
                        (t["id"], i, e["at"], p[1] or None))
        con.execute("UPDATE tasks SET held=0, updated_at=? WHERE id=?", (opq.now(), t["id"]))
        what = " and ".join(f"#{i}" for i in ids)
        opq.event(con, t["id"], "after", f"{what} (was the hold \"{opq._cut(e['text'], 120)}\")", "queue")
        out.append(f"#{t['id']}: hold → after {what}")
    return out


def links(con, tid: int, open_only: bool = True) -> list:
    return con.execute("SELECT * FROM task_deps WHERE task_id=?" + (" AND met_at IS NULL" if open_only else "")
                       + " ORDER BY created_at, on_id", (tid,)).fetchall()


def unmet(con, tid: int) -> list[dict]:
    """The links of a task still waiting: [{id, status, title, note}], #M not stopped since the link was made."""
    out = []
    for d in links(con, tid):
        if opq.stopped_since(con, d["on_id"], d["created_at"]) is not None:
            continue
        p = con.execute("SELECT id, status, title, held FROM tasks WHERE id=?", (d["on_id"],)).fetchone()
        if not p:
            continue
        out.append({"id": p["id"], "status": p["status"], "title": p["title"], "held": p["held"], "note": d["note"]})
    return out


def waits_on(con, tid: int, seen=None) -> set:
    """Every task <tid> waits for, through its open links (a chain)."""
    seen = set() if seen is None else seen
    for d in links(con, tid):
        if d["on_id"] not in seen:
            seen.add(d["on_id"])
            waits_on(con, d["on_id"], seen)
    return seen


def set_after(con, tid: int, ids: list[int], note: str = "", who: str | None = None) -> dict:
    """Make <tid>'s open links exactly <ids> (none: no link). Refuses a task that has started or finished, a #M that is
    done, dropped or missing, itself, and a loop. Returns {added, removed, kept}."""
    t = opq.get_task(con, tid)
    if t["status"] not in opq.WAITING:
        raise ValueError(f"#{tid} is {t['status']}; only work that hasn't started can wait for another task")
    ids = list(dict.fromkeys(int(i) for i in ids))
    for i in ids:
        if i == tid:
            raise ValueError(f"#{tid} can't wait for itself")
        p = con.execute("SELECT id, status FROM tasks WHERE id=?", (i,)).fetchone()
        if not p:
            raise ValueError(f"there is no #{i}")
        if p["status"] in ("done_check", "done", "dropped"):  # #374: finished work waiting for the OK is not in the way
            raise ValueError(f"#{i} is already {p['status']}: nothing to wait for")
        if tid in waits_on(con, i):
            raise ValueError(f"#{i} already waits for #{tid}: that would be a loop")
    now = opq.now()
    have = {d["on_id"]: d for d in links(con, tid)}
    removed = [i for i in have if i not in ids]
    added = [i for i in ids if i not in have]
    for i in removed:
        con.execute("DELETE FROM task_deps WHERE task_id=? AND on_id=? AND met_at IS NULL", (tid, i))
    for i in added:
        con.execute("INSERT OR REPLACE INTO task_deps(task_id, on_id, created_at, note) VALUES (?,?,?,?)",
                    (tid, i, now, note or None))
    if added or removed:
        opq.event(con, tid, "after", " and ".join(f"#{i}" for i in ids) if ids else "none", who)
        opq.update(con, tid)  # its updated_at: the dashboard redraws it
    return {"added": added, "removed": removed, "kept": [i for i in ids if i in have]}


def followers(con, tid: int) -> list[int]:
    return [r["task_id"] for r in con.execute(
        "SELECT task_id FROM task_deps WHERE on_id=? AND met_at IS NULL ORDER BY task_id", (tid,))]


def meet_links(con, dry: bool = False) -> list[str]:
    """The tick: each open link whose #M has stopped since it was made is met; the follower's timeline says so. (The
    line reads stops itself, so a follower is free the moment #M stops; this keeps the record.)"""
    out = []
    for d in con.execute("SELECT * FROM task_deps WHERE met_at IS NULL").fetchall():
        at = opq.stopped_since(con, d["on_id"], d["created_at"])
        if at is None:
            continue
        out.append(f"#{d['task_id']}: #{d['on_id']} stopped")
        if not dry:
            con.execute("UPDATE task_deps SET met_at=? WHERE task_id=? AND on_id=?", (opq.now(), d["task_id"], d["on_id"]))
            t = con.execute("SELECT status FROM tasks WHERE id=?", (d["task_id"],)).fetchone()
            if t and t["status"] in opq.WAITING:
                opq.event(con, d["task_id"], "after-met", f"#{d['on_id']} stopped", "dispatcher")
    return out


# ── the accounts' room (moved from q-dispatch) ────────────────────────────────────────────────

def accounts_view(con, cfg, presence_state, usage_by_acct) -> list[dict]:
    """Each account, most use-it-or-lose-it first: its usage, its policy (may new work start there), and its free
    slots: the session target (here / away) less the operator's own busy sessions and the queue's on it."""
    target = {k: int(v) for k, v in opq.kv_list(cfg["TARGET_AWAY" if presence_state == "away" else "TARGET_PRESENT"]).items()}
    # #263: a task running on another computer uses that computer's account, not one of these
    live = con.execute(f"SELECT * FROM tasks WHERE status IN {LIVE} AND NOT (node IS NOT NULL AND status='running')").fetchall()
    up = opq.open_sessions()
    queue_pids = set()
    for t in live:
        if t["session"] in up:
            s = opq.claude_in(t["session"])
            if s and s.get("pid"):
                queue_pids.add(str(s["pid"]))
    for own in (opq.GODFATHER, opq.PUBLISHER, opq.BACKOFFICE):  # the queue's own, not the operator's busy sessions
        s = opq.claude_in(own)
        if s and s.get("pid"):
            queue_pids.add(str(s["pid"]))
    view = []
    for a in opq.accounts():
        u = usage_by_acct.get(a["name"]) or {}
        pol = opq.usage_policy(a["name"], u, cfg)
        sess = opq.live_sessions(a["dir"])
        busy_other = sum(1 for s in sess if s.get("status") == "busy" and str(s["pid"]) not in queue_pids)
        mine = sum(1 for t in live if t["session_account"] == a["name"])
        aim = target.get(a["name"], 0)
        cap = aim - busy_other - mine
        why = f"target {aim} − {busy_other} busy of yours − {mine} queue session(s)"
        if pol.get("unknown"):
            cap = min(cap, 1 - mine)
            why += "; usage unknown, so at most 1"
        if not pol["launch"]:
            why += f"; {pol['why']}"
        # Use-it-or-lose-it (#163 stage B): the week's spare up to its no-new-work line (so an owner's share is never
        # counted), per hour until it resets. Highest goes first.
        sp = spare(a["name"], u, cfg)
        view.append({**a, "usage": u, "policy": pol, "cap": max(0, cap), "why": why, "urgency": sp["per_hour"],
                     "spare": sp["spare"], "hours_left": sp["hours"], "mode": opq.account_mode(a["name"], cfg),
                     "target": aim, "busy_other": busy_other, "queue": mine, "token": opq.plat.has_token(a["dir"])})
    view.sort(key=lambda v: (-v["urgency"], -(100 - v["usage"].get("five_hour", 100))))
    return view


def spare(name: str, u: dict, cfg=None) -> dict:
    """#163 stage B: an account's spare week: {spare (points up to its weekly no-new-work line), launch (that line),
    hours (until the week resets), per_hour (spare ÷ hours: the fill order)}. Unknown usage: no spare, no order."""
    c = opq.caps(name, cfg)
    launch7 = c["seven_day"][0]
    if not u.get("ok"):
        return {"spare": None, "launch": launch7, "hours": None, "per_hour": 0.0}
    reset = opq.iso_to_ts(u.get("seven_day_resets"))
    hours = max(1.0, (reset - opq.now()) / 3600) if reset else 168.0
    sp = max(0.0, launch7 - (u.get("seven_day") or 0))
    return {"spare": sp, "launch": launch7, "hours": hours, "per_hour": sp / hours}


def pool_order(view) -> list[str]:
    """#163 stage B: tonight's order, the accounts the queue may fill (not handed over, credential alive, spare left),
    most spare week per hour first. A nights-only account counts: tonight is off-hours."""
    rows = [v for v in view if v.get("mode") != "handed" and (v.get("spare") or 0) > 0 and not v["policy"].get("login")]
    return [v["name"] for v in sorted(rows, key=lambda v: -v["urgency"])]


def prefer_workspace_account(con, t, view):
    """Its workspace's account first, when the task names none (#43): a soft preference, so a full account never
    blocks the work; the others follow in their usual order."""
    if t["account"]:
        return view
    pref = opq.task_workspace(con, t).get("account")
    return sorted(view, key=lambda v: v["name"] != pref) if pref else view


def goes_past(t) -> bool:
    """#70: work that goes past the soft holds (CPU load, pressure outside the queue): P0 and the operator's "now"."""
    return opq.prio_of(t) == 0 or bool(t["now_flag"])


# ── the line ──────────────────────────────────────────────────────────────────────────────────

def _step(t) -> str:
    if t["status"] == "inbox":
        return "plan"
    return "resume" if (t["resume_prompt"] and t["session"]) else "work"


def _why(t, rank, ts) -> str:
    """Why it sits where it is, in a chip's words: now · yours 2 · paused work · P1 · due Mon · 4 days old."""
    if t["now_flag"]:
        return "now"
    if t["status"] != "inbox" and t["resume_prompt"] and t["session"] and opq._get(t, "carry_on"):
        return "paused work"
    if rank:
        return f"yours {rank}"
    out = f"P{opq.prio_of(t)}"
    if t["due"]:
        try:
            d = opq._date(t["due"][:10])
            out += f" · due {d.strftime('%a') if 0 <= (d - opq._dt.date.fromtimestamp(ts)).days < 7 else d.strftime('%-d %b')}"
        except ValueError:
            pass
    else:
        days = int((ts - t["created_at"]) // 86400)
        if days >= 2:
            out += f" · {days} days old"
    return out


def _after_text(p: dict) -> str:
    mark = " ▶" if p["status"] in LIVE else " ⏸" if (p["status"] == "parked" or p["held"]) else ""
    return f"after #{p['id']}{mark}"


def line(con, cfg=None, ts=None) -> list[dict]:
    """Every waiting task in pick-up order (opq.run_key), a follower right under the task it waits for: [{id, title,
    prio, status, step, group, place, depth, under, why, yours, after, go, sched, movable}]. go: may it start now as far
    as the schedule goes (its turn; accounts, slots and the machine come after); sched: why, as opq.startable says it."""
    cfg = cfg or opq.config()
    ts = opq.now() if ts is None else ts
    ranks = opq.priority_ranks(con)
    rows = con.execute(f"SELECT * FROM tasks WHERE {LINE_SQL}").fetchall()
    rows = sorted(rows, key=lambda t: (opq.run_key(t), t["id"]))
    ids = {t["id"] for t in rows}
    base = {t["id"]: i for i, t in enumerate(rows)}
    info, kids, top = {}, {}, []
    for t in rows:
        um = unmet(con, t["id"])
        parents = [p["id"] for p in um if p["id"] in ids]
        under = max(parents, key=base.get) if parents else None
        if um:
            go, sched = False, "waits for " + " and ".join(f"#{p['id']}" for p in um) + " to stop"
        elif t["status"] == "plan_ready":
            go, sched = False, "waits for your OK on its plan"
        else:
            go, sched = opq.startable(t, cfg, ts)
        k = opq.run_key(t)[0]
        info[t["id"]] = {"id": t["id"], "title": t["title"], "prio": opq.prio_of(t), "status": t["status"],
                         "step": _step(t), "group": GROUPS[k], "why": _why(t, ranks.get(t["id"]), ts),
                         "yours": ranks.get(t["id"]), "after": [{"id": p["id"], "text": _after_text(p), "status": p["status"],
                                                                  "note": p["note"]} for p in um],
                         "go": bool(go), "sched": sched, "under": under, "_t": t}
        if opq._get(t, "node") and t["status"] == "ready":  # #263: pinned to another computer: it goes there, at its hello
            info[t["id"]].update(node=t["node"], node_go=bool(go), go=False,
                                 sched=f"goes to {t['node']} at its next hello" if go else sched)
        (kids.setdefault(under, []) if under else top).append(t["id"])
    out, done = [], set()

    def emit(i, depth):
        if i in done:
            return
        done.add(i)
        r = info[i]
        r["depth"] = depth
        out.append(r)
        for c in kids.get(i, []):
            emit(c, depth + 1)

    for i in top:
        emit(i, 0)
    for t in rows:  # a loop (never made by q after, but a hand-typed row could): each still shows, at its own place
        if t["id"] not in done:
            info[t["id"]]["under"] = None
            emit(t["id"], 0)
    for n, r in enumerate(out, 1):
        r["place"] = n
        r["movable"] = r["depth"] == 0 and r["group"] in ("plan", "work")
    return out


def places(con, cfg=None, ts=None) -> dict:
    """{task id: its place in the line}: what /api/state gives each waiting task (the Up next lanes)."""
    return {r["id"]: r["place"] for r in line(con, cfg, ts)}


# ── the whole picture ─────────────────────────────────────────────────────────────────────────

def _usage_bits(u: dict) -> dict:
    if not u.get("ok"):
        return {"ok": False, "error": (u.get("error") or "")[:120] or None, "login": bool(u.get("auth"))}
    return {"ok": True, "five_hour": u.get("five_hour"), "seven_day": u.get("seven_day"),
            "five_hour_resets": u.get("five_hour_resets"), "seven_day_resets": u.get("seven_day_resets")}


def _short_account(v) -> str:
    """'second: week 86%' — why an account takes no new work, for a chip."""
    pol, u = v["policy"], v.get("usage") or {}
    if pol.get("mode") == "handed":
        return f"{v['name']}: handed over"
    if pol.get("mode") == "nights":
        return f"{v['name']}: nights only"
    if pol.get("login"):
        return f"{v['name']}: login"
    if u.get("ok"):
        five, week = u.get("five_hour") or 0, u.get("seven_day") or 0
        c = opq.caps(v["name"])
        if week >= c["seven_day"][0]:
            return f"{v['name']}: week {week:.0f}%"
        return f"{v['name']}: 5 h {five:.0f}%"
    return f"{v['name']} full"


def pickup(con, cfg=None, view=None, rules=None, ts=None, paused=None, shutdown=None, presence=None) -> dict:
    """The rules, the line with what holds each row and which start at the next look, the running work and what is not
    in line. view: the accounts' room (accounts_view; computed when not given); rules: the machine's guard rules
    (opq.guard_rules). The dispatcher starts exactly the rows whose `next` names an account."""
    cfg = cfg or opq.config()
    ts = opq.now() if ts is None else ts
    pres = presence or opq.presence()
    if view is None:
        view = accounts_view(con, cfg, pres[0], {a["name"]: opq.usage(a["dir"]) for a in opq.accounts()})
    if rules is None:
        rules = opq.guard_rules(opq.resources(), cfg)
    paused = (opq.kv_get(con, "paused") == "1") if paused is None else paused
    shutdown = bool(opq.kv_get(con, "shutdown")) if shutdown is None else shutdown
    level, lwhy = opq.resource_level(None, cfg, rules)
    rows = line(con, cfg, ts)
    todo = [r for r in rows if r["go"]]
    hard = [x for x in rules if x["fired"] and (x["group"] == "pause" or not x["soft"])]
    soft = [x for x in rules if x["fired"] and x["group"] == "hold" and x["soft"]]
    hold, soft_hold, hold_chip = "", "", None
    if shutdown:
        hold, hold_chip = "shut down: nothing starts until Varys is opened (or q start)", ("paused", "shut down")
    elif paused:
        hold, hold_chip = "the queue is paused (q resume)", ("paused", "queue paused")
    elif hard:
        hold, hold_chip = f"machine {level}: {lwhy}", ("machine", "machine: " + hard[0]["short"].lower())
    elif todo and not any(v["policy"]["launch"] for v in view):
        hold = "; ".join(v["policy"]["why"] for v in view)
        hold_chip = ("account", "no account takes work" if len(view) != 1 else _short_account(view[0]))
    elif soft:
        soft_hold = "machine tight: " + "; ".join(x["why"] for x in soft)
        if not any(goes_past(r["_t"]) for r in todo):
            hold, hold_chip = soft_hold, ("machine", "machine: " + soft[0]["short"].lower())
    caps = {v["name"]: v["cap"] for v in view}
    limit = int(cfg["MAX_LAUNCH_PER_TICK"])
    starts = 0
    for r in rows:
        t, waits = r["_t"], []
        r["next"], r["held_by"] = None, None
        for p in r["after"]:
            waits.append({"k": "dep", "text": p["text"], "title": f"waits until #{p['id']} stops (parks, finishes or is dropped)"
                          + (f": {p['note']}" if p["note"] else "")})
        if t["status"] == "plan_ready":
            waits.append({"k": "approval", "text": "your OK on the plan", "title": "its plan waits for your approval"})
        if not r["go"]:
            if not r["after"] and t["status"] != "plan_ready":
                oh = opq.off_hours(cfg, ts)
                waits.append({"k": "window", "text": f"from {oh['opens']}" if oh["opens"] else "your Now", "title": r["sched"]})
            r["waits"] = waits
            continue
        why = None
        if hold:
            why = hold
            waits.append({"k": hold_chip[0], "text": hold_chip[1], "title": hold})
        elif soft_hold and not goes_past(t):
            why = soft_hold
            waits.append({"k": "machine", "text": "machine: " + soft[0]["short"].lower(), "title": soft_hold + ' (P0 and "now" still start)'})
        elif starts >= limit:
            why = f"at most {limit} launches a tick"
            waits.append({"k": "tick", "text": f"{limit} starts a look", "title": f"at most {limit} sessions start at one look; the next look is in about 3 minutes"})
        else:
            must = t["session_account"] if (t["resume_prompt"] and t["session"]) else t["account"]
            urgent = bool(t["now_flag"])  # the operator's own move goes past the session target
            why, chip = (f"its account {must} isn't set up", f"{must}: not set up") if must else ("no account set up", "no account")
            kind, full, skipped = "account", None, []
            for v in prefer_workspace_account(con, t, view):
                if v.get("token") and opq._get(t, "login_only") and not (must and v["name"] == must):
                    skipped.append(v["name"])  # #163: it needs claude.ai connectors or the Claude app: a sign-in account only
                    if not must:
                        why, chip, kind = f"it needs a sign-in account; {v['name']} runs on a one-year token", "sign-in only", "account"
                    continue
                if (must and v["name"] != must) or not v["policy"]["launch"]:
                    if not must or v["name"] == must:
                        why, chip, kind = f"{v['name']} takes no new work: {v['policy'].get('why', '')}", _short_account(v), "account"
                    continue
                if caps[v["name"]] <= 0 and not urgent:
                    full = "no free slot" + (f" on {must}" if must else "")
                    why, chip, kind = full, full, "slot"
                    continue
                r["next"] = v["name"]
                caps[v["name"]] -= 1
                starts += 1
                why = None
                waits.append({"k": "go", "text": f"next look · {v['name']}", "title": f"starts at the next look, on {v['name']}"})
                break
            if why and full and kind != "slot":  # an account with room for it but no free slot says more than a full one
                why, chip, kind = full, full, "slot"
            if why and skipped and "one-year token" not in why:
                why += f"; it needs a sign-in account, so {', '.join(skipped)} (one-year token{'s' if len(skipped) > 1 else ''}) can't take it"
            if why:
                waits.append({"k": kind, "text": chip, "title": why})
        r["held_by"] = why
        r["waits"] = waits
    running = []
    for t in con.execute(f"SELECT * FROM tasks WHERE status IN {LIVE} ORDER BY COALESCE(started_at, created_at)").fetchall():
        running.append({"id": t["id"], "title": t["title"], "prio": opq.prio_of(t), "status": t["status"],
                        "step": "plan" if t["status"] == "planning" else "work", "account": t["session_account"],
                        "started_at": t["started_at"], "resumed": bool(t["run_started_at"] and t["started_at"]
                                                                        and t["started_at"] - t["run_started_at"] > 60),
                        "followers": followers(con, t["id"])})
    out_rows = []
    for t in con.execute(f"SELECT * FROM tasks WHERE (status='parked') OR (status IN {LINE} AND "
                         "(COALESCE(held,0)=1 OR hands='mine')) ORDER BY id").fetchall():
        w = opq.get_wake(t)
        if t["status"] == "parked":
            n = con.execute("SELECT count(*) FROM needs WHERE task_id=? AND status='open'", (t["id"],)).fetchone()[0]
            kind, text = "you", "your OK on a step" if n else "a question for you"
            act = "open"
        elif t["hands"] == "mine" and not t["held"]:
            kind, text, act = "mine", "yours: the queue never runs it", "release"
        else:
            e = con.execute(f"SELECT text FROM events WHERE task_id=? AND kind IN {opq._HOLD_EVENTS} "
                            "ORDER BY at DESC, id DESC LIMIT 1", (t["id"],)).fetchone()
            words = (e["text"] if e and e["text"] else "").strip()
            kind, act = "held", "release"
            text = f"wakes {opq.wake_text(w)}" if w else (f"held: {opq._cut_words(words, 6)}" if words else "on hold")
        out_rows.append({"id": t["id"], "title": t["title"], "prio": opq.prio_of(t), "status": t["status"], "kind": kind,
                         "text": text, "action": act, "followers": followers(con, t["id"])})
    rank = {"you": 0, "held": 1, "mine": 2}
    out_rows.sort(key=lambda r: (rank[r["kind"]], r["prio"], r["id"]))
    oh = opq.off_hours(cfg, ts)
    last = float(opq.kv_get(con, "last_tick", 0) or 0) or None
    lim = {x["name"]: x for x in opq.limits(cfg)}
    accts = []
    order = pool_order(view)
    for v in view:
        c = opq.caps(v["name"], cfg)
        accts.append({"name": v["name"], "colour": (lim.get(v["name"]) or {}).get("colour"), "usage": _usage_bits(v.get("usage") or {}),
                      "launch": bool(v["policy"]["launch"]), "hard": bool(v["policy"].get("hard")), "why": v["policy"].get("why", ""),
                      "short": "" if v["policy"]["launch"] else _short_account(v),
                      "free": caps_free(v), "target": v.get("target"), "busy_other": v.get("busy_other"), "queue": v.get("queue"),
                      "caps": {k: {"launch": x[0], "hard": x[1]} for k, x in c.items()},
                      "mode": v.get("mode") or "pool", "spare": v.get("spare"), "per_hour": round(v.get("urgency") or 0, 2),
                      "order": (order.index(v["name"]) + 1) if v["name"] in order else None})
    for r in rows:
        r.pop("_t", None)
    return {
        "at": ts,
        "last_look": last,
        "next_look": (last + TICK_SECONDS) if last else None,
        "every": TICK_SECONDS,
        "presence": pres[0],
        "rules": {
            "when": {k: oh[k] for k in ("label", "state", "on", "always", "until", "opens", "then", "start", "end", "days",
                                        "dates_label", "week_now", "week_dates")},
            "accounts": accts,
            "machine": {"level": level, "why": lwhy,
                        "lines": [{k: x[k] for k in ("key", "group", "soft", "short", "text", "now", "fired", "why")} for x in rules]},
            "order": {"steps": ORDER_STEPS, "per_tick": limit},
            "hold": hold, "soft_hold": soft_hold, "paused": paused, "shutdown": shutdown,
        },
        "line": rows,
        "running": running,
        "not_in_line": out_rows,
    }


def caps_free(v) -> int:
    return int(v["cap"]) if v["policy"]["launch"] else 0


# ── --explain, as text ────────────────────────────────────────────────────────────────────────

def explain_text(p: dict) -> list[str]:
    """The line and the accounts in words, from pickup()'s object (q-dispatch --explain)."""
    r = p["rules"]
    w = r["when"]
    out = [f"off-hours {w['label']}" + (f"; dates off {w['dates_label']}" if w.get("dates_label") else "") + f" ({w['state']})"]
    for a in r["accounts"]:
        u = a["usage"]
        use = f"5h {u['five_hour']:.0f}% week {u['seven_day']:.0f}%" if u.get("ok") else "usage unknown"
        fill = (f"; #{a['order']} tonight: {a['spare']:.0f} spare to its {a['caps']['seven_day']['launch']:.0f}% line, "
                f"{a['per_hour']:.2f}/h" if a.get("order") else "") + (f"; {opq.MODE_WORDS[a['mode']]}" if a.get("mode", "pool") != "pool" else "")
        out.append(f"{a['name']:8} free slots {a['free']}{'' if a['launch'] else ' (no new work: ' + a['why'] + ')'}  "
                   f"(target {a['target']} − {a['busy_other']} busy of yours − {a['queue']} queue; {use}{fill})")
    if r["hold"]:
        out.append(f"holding: {r['hold']}")
    elif r["soft_hold"]:
        out.append(f"{r['soft_hold']} (P0 and \"now\" still start)")
    out.append(f"order: {' › '.join(r['order']['steps'])}; at most {r['order']['per_tick']} starts a look")
    if not p["line"]:
        out.append("line: nothing waiting")
    for x in p["line"]:
        waits = ", ".join(w["text"] for w in x["waits"])
        out.append(f"  {x['place']:>3}. {'  ' * x['depth']}#{x['id']:<4} {x['step']:6} {x['why']:16} "
                   + (f"▶ starts at the next look on {x['next']}" if x["next"] else f"waits: {waits}" if waits else ""))
    for x in p["running"]:
        out.append(f"  run  #{x['id']:<4} {x['step']:6} P{x['prio']} on {x['account'] or '?'}")
    for x in p["not_in_line"]:
        out.append(f"  out  #{x['id']:<4} P{x['prio']} {x['text']}")
    return out


def as_json(p: dict) -> str:
    return json.dumps(p, indent=1, default=str)
