"""opq_focus — the weekly focus, goals that stand still, and a plan for the day.

  focus    at most three outcomes for a week, picked by the operator on its first working day from what is open (carried over, goals, commitments,
           urgent tasks). Found by rule, with no model. Nobody picks: asked once more the next working day, then left alone
  stalled  a goal with a step a week late, or with nothing done on it for two weeks (sooner when its day is near): one question a week, never
           two in one brief: start again, move its day, or drop it
  plan     fixed meetings first, then commitments due soon, then the focus, put in the operator's own focus block; the best opening goes in their
           exploring block; personal goals in the evening. What doesn't fit is named. Their events are never changed. With COS_BLOCK_MIN
           set, Varys may add one private block a day of that length (60 at most) and later remove it: its own, and no other
"""
from __future__ import annotations

import datetime as dt
import re
import time

import opq
import opq_commit as com
import opq_prep as prep
import opq_wall as wall

MAX = 3
STILL_DAYS, LATE_DAYS, NEAR_DAYS, ASK_EVERY, ASK_NEAR = 14, 7, 14, 7, 3
SLOT = 3600               # what one thing in a block is given
SCHEMA = """CREATE TABLE IF NOT EXISTS focus (
  id INTEGER PRIMARY KEY, week TEXT NOT NULL, text TEXT NOT NULL, why TEXT NOT NULL DEFAULT '', side TEXT NOT NULL, ref TEXT,
  state TEXT NOT NULL DEFAULT 'proposed',   -- proposed | chosen | reached | missed | dropped
  at REAL NOT NULL);
"""


def ensure(con):
    con.executescript(SCHEMA)


def week_of(ts: float | None = None) -> str:
    d = dt.date.fromtimestamp(opq.now() if ts is None else ts)
    return (d - dt.timedelta(days=d.weekday())).isoformat()


def rows(con, week: str | None = None, states=("chosen", "reached")) -> list[dict]:
    return [dict(r) for r in con.execute(f"SELECT * FROM focus WHERE week=? AND state IN ({','.join('?' * len(states))}) ORDER BY id", (week or week_of(), *states))]


# ── goals ─────────────────────────────────────────────────────────────────────────────────────

def goals(con, ts: float | None = None) -> list[dict]:
    """The operator's goals still being climbed: {list, n, ref, text, due, side, next, late, moved (the last time anything on it was finished or added), stalled}."""
    import opq_climb
    ts = opq.now() if ts is None else ts
    day, out = com.today(ts), []
    for lst, v in opq_climb._views(con, day):
        rs = {r["n"]: r for r in con.execute("SELECT * FROM list_items WHERE list_id=?", (lst["id"],))}
        kids: dict = {}
        for r in rs.values():
            kids.setdefault(r["parent_id"], []).append(r)
        for g in v["goals"]:
            if g["top"]:
                continue
            under, todo = [], [rs[g["n"]]]
            while todo:
                x = todo.pop()
                under.append(x)
                todo += kids.get(x["id"], [])
            steps = under[1:]
            moved = max([x["created_at"] or 0 for x in under] + [x["closed_at"] or 0 for x in steps])
            late = [s["due"] for s in steps if s["due"] and s["due"] < day and s["status"] not in ("done", "dropped", "decided")]
            days = lambda d: (dt.date.fromisoformat(d) - dt.date.fromisoformat(day)).days  # noqa: E731
            still = (ts - moved) / 86400
            near = bool(g["due"]) and days(g["due"]) <= NEAR_DAYS
            out.append({"list": lst["slug"], "n": g["n"], "ref": f"{lst['slug']}:{g['n']}", "text": g["text"], "due": g["due"], "side": wall.of_goal(con, lst["slug"], g["n"]), "next": g["next"],
                        "late": len(late), "moved": moved, "due_today": g["due_today"],
                        "stalled": bool(late and -days(min(late)) >= LATE_DAYS) or still >= STILL_DAYS or (near and (bool(late) or still >= LATE_DAYS))})
    return out


_ASIDE = re.compile(r"(?i)\b(?:set aside|paused|on hold)\b")
_BACK = re.compile(r"(?i)\b(?:until|till|restarts?|resumes?|back)\b(?! date)[^.;]*\d")


def aside(con) -> list[dict]:
    """Goals set aside with no day to start again (the Lists page keeps them as dropped, with the note that says so): still to decide."""
    return [{"list": r["slug"], "n": r["n"], "ref": f"{r['slug']}:{r['n']}", "text": r["text"], "due": r["due"], "side": wall.of_goal(con, r["slug"], r["n"]), "next": None, "late": 0,
             "moved": r["closed_at"] or r["created_at"] or 0, "due_today": [], "stalled": True, "aside": True} for r in con.execute(
                 "SELECT i.*, l.slug FROM list_items i JOIN lists l ON l.id=i.list_id WHERE l.goals=1 AND l.archived=0 AND i.parent_id IS NULL AND i.status='dropped' AND i.waiting_on IS NOT NULL")
            if _ASIDE.search(r["waiting_on"]) and not _BACK.search(r["waiting_on"])]


def stalled(con, ts: float | None = None) -> dict | None:
    """The one goal to ask about now: the nearest end date first, and each at most once a week; every 3 days in its last week."""
    ts = opq.now() if ts is None else ts
    for g in sorted(goals(con, ts) + aside(con), key=lambda g: g["due"] or "9999"):
        near = g["due"] and 0 <= (dt.date.fromisoformat(g["due"]) - dt.date.fromisoformat(com.today(ts))).days <= ASK_EVERY  # its day is close: asked sooner again
        if g["stalled"] and ts - float(opq.kv_get(con, f"cos_stalled:{g['ref']}") or 0) >= (ASK_NEAR if near else ASK_EVERY) * 86400 - 7200:
            return g
    return None


def stalled_words(g: dict) -> str:
    import opq_lists
    since = time.strftime("%-d %b", time.localtime(g["moved"]))
    if g.get("aside"):
        return f"“{opq._cut(g['text'], 80)}” has been set aside since {since}, with no day to start again" + (f"; its end was {opq_lists.due_label(g['due'])}" if g["due"] else "") + ". Start again, move its day, or drop it?"
    return (f"“{opq._cut(g['text'], 80)}” stands still: " + (f"{g['late']} step{'s' if g['late'] != 1 else ''} late" if g["late"] else f"nothing done on it since {since}")
            + (f", and it ends {opq_lists.due_label(g['due'])}" if g["due"] else "") + ". Start again, move its day, or drop it?")


def answer(con, slug: str, n, what: str, day: str | None = None) -> str:
    """start: the next step gets a day (tomorrow when none is said); move: a new end date; drop."""
    import opq_lists as L
    g = next((g for g in goals(con) + aside(con) if g["ref"] == f"{slug}:{n}"), None)
    if not g:
        raise ValueError(f"no open goal {n} on {slug}")
    if what == "move" and not day:
        raise ValueError("to which day?")
    if g.get("aside"):  # picked up again, or dropped for good: the note goes either way
        if what in ("start", "move"):
            L.set_status(con, slug, [g["n"]], "reopen", "operator")
        elif what == "drop":
            con.execute("UPDATE list_items SET waiting_on=NULL WHERE list_id=(SELECT id FROM lists WHERE slug=?) AND n=?", (slug, g["n"]))
    if what == "start":
        nxt = g["next"] or {"n": g["n"], "text": g["text"]}
        it = L.set_due(con, slug, nxt["n"], day or "tomorrow", "operator")
        out = f"started again: “{opq._cut(nxt['text'], 60)}” is due {L.due_label(it['due'])}"
    elif what == "move":
        it = L.set_due(con, slug, g["n"], day, "operator")
        out = f"its end is now {L.due_label(it['due']) or 'open'}"
    elif what == "drop":
        L.set_status(con, slug, [g["n"]], "drop", "operator", all_=True)
        out = "dropped"
    else:
        raise ValueError("start, move or drop")
    opq.kv_set(con, f"cos_stalled:{g['ref']}", opq.now())
    return out


# ── the week ──────────────────────────────────────────────────────────────────────────────────

def candidates(con, ts: float | None = None) -> list[dict]:
    """What the week could be about, the strongest first: {text, why, side, ref, score}."""
    import opq_lists as L
    ts = opq.now() if ts is None else ts
    week = week_of(ts)
    end = (dt.date.fromisoformat(week) + dt.timedelta(days=6)).isoformat()
    last = (dt.date.fromisoformat(week) - dt.timedelta(days=7)).isoformat()
    out = [{"text": r["text"], "why": "picked last week and not reached", "side": r["side"], "ref": r["ref"], "score": 5} for r in rows(con, last, ("chosen", "missed"))]
    for x in com.rows(con, ("kept",), "mine", ts=ts):
        if x["due"] and x["due"] <= end:
            out.append({"text": opq._cut(x["what"], 100), "why": (f"you told {x['who']}, " if x["who"] else "you said so, ") + ("late" if x["late"] else f"due {L.due_label(x['due'])}"), "side": x["side"], "ref": f"C{x['id']}", "score": 4 + x["late"]})
    for g in goals(con, ts):
        near = bool(g["due"]) and g["due"] <= (dt.date.fromisoformat(week) + dt.timedelta(days=20)).isoformat()
        nd = (g["next"] or {}).get("due")
        why = f"it ends {L.due_label(g['due'])}" if near else "a step is late" if g["late"] else "a step is due this week" if nd and nd <= end else "a goal of yours"
        out.append({"text": opq._cut(g["text"], 60) + (f": {opq._cut(g['next']['text'], 60)}" if g["next"] else ""), "why": why, "side": g["side"], "ref": f"goal:{g['ref']}", "score": 5 if near else 4 if g["late"] or why.endswith("week") else 2})
    for t in con.execute("SELECT * FROM tasks WHERE status NOT IN ('done','dropped','done_check') ORDER BY id"):
        if opq.prio_of(t) <= 1:
            out.append({"text": opq._cut(t["title"], 90), "why": f"#{t['id']}, {opq.prio_label(opq.prio_of(t))}", "side": wall.of_task(con, t), "ref": f"#{t['id']}", "score": 4 if opq.prio_of(t) == 0 else 3})
    seen, uniq = set(), []
    for c in sorted(out, key=lambda c: -c["score"]):
        k = c["ref"] or c["text"]
        if k not in seen and not any(com.alike(c["text"], u["text"]) >= 0.8 for u in uniq):
            seen.add(k)
            uniq.append(c)
    return uniq


def propose(con, ts: float | None = None) -> list[dict]:
    """This week's proposals, made once. Both sides have a place among them when both have something."""
    ts = opq.now() if ts is None else ts
    week = week_of(ts)
    have = rows(con, week, ("proposed", "chosen", "reached", "dropped"))
    if have:
        return [r for r in have if r["state"] == "proposed"]
    con.execute("UPDATE focus SET state='missed' WHERE week<? AND state='chosen'", (week,))
    cs = candidates(con, ts)
    pick = cs[:MAX]
    for side in wall.SIDES:
        if pick and not any(c["side"] == side for c in pick):
            other = next((c for c in cs[MAX:] if c["side"] == side and c["score"] >= 2), None)
            if other:
                pick[-1] = other
    for c in pick:
        con.execute("INSERT INTO focus(week, text, why, side, ref, at) VALUES (?,?,?,?,?,?)", (week, c["text"], c["why"], c["side"], c["ref"], ts))
    return rows(con, week, ("proposed",))


def choose(con, ids: list[int] = (), text: str = "", side: str = wall.PERSONAL, ref: str | None = None) -> dict:
    """The operator picks a proposal, or says one of their own. Three at most."""
    week = week_of()
    for i in ids:
        r = con.execute("SELECT * FROM focus WHERE id=? AND week=?", (int(i), week)).fetchone()
        if not r:
            raise ValueError(f"no focus {i} this week")
        if r["state"] != "chosen" and len(rows(con, week)) >= MAX:
            raise ValueError(f"{MAX} a week at most: drop one first")
        con.execute("UPDATE focus SET state='chosen' WHERE id=?", (r["id"],))
    if text:
        if len(rows(con, week)) >= MAX:
            raise ValueError(f"{MAX} a week at most: drop one first")
        con.execute("INSERT INTO focus(week, text, why, side, ref, state, at) VALUES (?,?,?,?,?,'chosen',?)", (week, opq._cut(com._flat(text), 160), "your own words", wall.parse(side), ref, opq.now()))
    return view(con)


def mark(con, i, state: str) -> dict:
    if state not in ("reached", "dropped", "chosen"):
        raise ValueError("reached, dropped or chosen")
    if not con.execute("UPDATE focus SET state=? WHERE id=?", (state, int(i))).rowcount:
        raise ValueError(f"no focus {i}")
    return view(con)


def ask_now(con, ts: float) -> bool:
    """On the week's first working day, and once more on the next one: nothing is picked yet."""
    return not rows(con, week_of(ts)) and _nth_day(ts) <= 2


def _nth_day(ts: float) -> int:
    """Which working day of its week this is."""
    import opq_brief
    monday = time.mktime(dt.date.fromisoformat(week_of(ts)).timetuple())
    return sum(1 for d in range(7) if monday + d * 86400 <= ts and opq_brief.working(monday + d * 86400 + 43200))


def first_day(ts: float) -> bool:
    return _nth_day(ts) <= 1


def view(con, ts: float | None = None) -> dict:
    ts = opq.now() if ts is None else ts
    gs = goals(con, ts)
    return {"week": week_of(ts), "chosen": rows(con, week_of(ts)), "proposed": rows(con, week_of(ts), ("proposed",)), "max": MAX,
            "no_work_goal": not any(g["side"] == wall.WORK for g in gs)}


# ── the day ───────────────────────────────────────────────────────────────────────────────────

def _hm(ts: float) -> str:
    return time.strftime("%H:%M", time.localtime(ts))


def blocks(con, ts: float) -> list[dict]:
    """Today's own blocks from the calendar: {what: focus|explore, start, end}."""
    import opq_meet
    a = prep._midnight(ts)
    return [{"what": w, "start": r["start_at"], "end": r["end_at"], "id": r["event_id"]} for r in
            con.execute("SELECT * FROM cal_events WHERE start_at>=? AND start_at<? AND all_day=0 ORDER BY start_at", (a, a + 86400)) for w in [opq_meet.own_block(r["title"])] if w]


def work_for(con, ts: float) -> list[dict]:
    """What wants focused time today, in order: commitments due within two working days, then the week's focus."""
    import opq_lists as L
    soon = com.today(ts + 2 * 86400)
    out = [{"text": x["what"], "side": x["side"], "ref": f"C{x['id']}", "why": "late" if x["late"] else f"due {L.due_label(x['due'])}"} for x in com.rows(con, ("kept",), "mine", ts=ts) if x["due"] and x["due"] <= soon]
    have = {x["ref"] for x in out}
    return out + [{"text": f["text"], "side": f["side"], "ref": f["ref"] or f"F{f['id']}", "why": "this week's focus"} for f in rows(con, week_of(ts), ("chosen",)) if f["ref"] not in have]


def plan(con, ts: float, opening: dict | None = None) -> dict:
    """{lines: items for the brief, left: what didn't fit}. Work in work blocks; what is personal is for the evening."""
    import opq_meet
    bs, ms, lines = blocks(con, ts), opq_meet.today(con, ts), []
    todo = [w for w in work_for(con, ts) if w["side"] == wall.WORK]
    for b in bs:
        if b["end"] <= ts:
            continue
        head = f"{_hm(b['start'])}–{_hm(b['end'])}"
        if b["what"] == "focus":
            a = max(b["start"], ts)
            taken = sum(max(0, min(m["end"], b["end"]) - max(m["start"], a)) for m in ms)
            n = max(1, int((b["end"] - a - taken + SLOT / 2) // SLOT))
            here, todo = todo[:n], todo[n:]
            lines.append({"text": f"{head} focus: " + ("; ".join(f"{w['text']} ({w['why']})" for w in here) if here else "nothing asks for it yet"), "side": wall.WORK})
        elif opening:
            lines.append({"text": f"{head} exploring: {opening['what']} First step: {opening['step']}", "side": wall.WORK, "ref": f"O{opening['id']}", "link": opening["link"]})
    for w in [w for w in work_for(con, ts) if w["side"] != wall.WORK][:2]:
        lines.append({"text": f"this evening: {w['text']} ({w['why']})", "side": wall.PERSONAL})
    if todo and not any(b["what"] == "focus" for b in bs):
        lines.insert(0, {"text": "No focus block on your calendar today. First: " + todo[0]["text"] + f" ({todo[0]['why']})", "side": wall.WORK})
        todo = todo[1:]
    if todo:
        lines.append({"text": "Doesn't fit today: " + "; ".join(w["text"] for w in todo[:4]) + (f"; {len(todo) - 4} more" if len(todo) > 4 else ""), "side": wall.WORK})
    return {"lines": lines, "left": len(todo)}


def block_min(cfg=None) -> int:
    try:
        return max(0, min(60, int(prep.setting("COS_BLOCK_MIN", cfg))))
    except ValueError:
        return 0


def gap(con, ts: float, mins: int, day_end: float) -> float | None:
    """The first free stretch of that length today, on the half hour."""
    a = prep._midnight(ts)
    busy = [(r["start_at"], r["end_at"]) for r in con.execute("SELECT start_at, end_at FROM cal_events WHERE start_at<? AND end_at>? AND all_day=0", (a + 86400, a))]
    t = a + (int((ts - a) // 1800) + 1) * 1800
    while t + mins * 60 <= day_end:
        if not any(s < t + mins * 60 and e > t for s, e in busy):
            return t
        t += 1800
    return None


def add_block(con, ts: float, day_end: float) -> str:
    """One private block of its own, when something doesn't fit and the operator allows it. Only on their calendar: no guests, nobody told."""
    import opq_cal
    mins, day = block_min(), com.today(ts)
    if not mins or (opq.kv_get(con, "cos_block") or "").startswith(day) or not opq_cal.logged_in():
        return ""
    at = gap(con, ts, mins, day_end)
    if at is None:
        return ""
    title = (prep.setting("COS_FOCUS").split(",")[0] or "Focus Time").strip()
    a, b = (dt.datetime.fromtimestamp(x, opq_cal.tz()) for x in (at, at + mins * 60))
    eid = opq_cal.new_id()
    opq_cal.call("POST", "/calendars/primary/events", {"sendUpdates": "none"}, opq_cal._body(title, a, b, "focus", eid, {"visibility": "private"}))
    opq.kv_set(con, "cos_block", f"{day} {eid}")
    opq_cal.pull(con)
    return f"{_hm(at)}–{_hm(at + mins * 60)}: a private focus block added, because not everything fits (q cos block rm takes it off)"


def rm_block(con) -> str:
    """Only the block of add_block(): any other event is the operator's."""
    import opq_cal
    day, _, eid = (opq.kv_get(con, "cos_block") or "").partition(" ")
    if not eid:
        raise ValueError("there is no block of Varys's to remove")
    ev = opq_cal.call("GET", f"/calendars/primary/events/{eid}")
    if opq_cal._priv(ev).get("godfather_kind") != "focus" or ev.get("attendees"):
        raise ValueError("that event isn't Varys's own block any more: it is left alone")
    opq_cal.call("DELETE", f"/calendars/primary/events/{eid}", {"sendUpdates": "none"})
    opq.kv_set(con, "cos_block", day)
    opq_cal.pull(con)
    return "removed"
