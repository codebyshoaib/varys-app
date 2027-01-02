"""opq_climb — The Climb (#38): the operator's goals as mountains, read from Varys's running lists.

Nothing is stored here. A list marked as
goals (lists.goals, opq_lists) holds them: a top-level item is a goal and its day the end date; the items right under it
are the steps, each with an optional day; a step marked as a milestone is a camp. How far up the marker stands is how many
of its steps are closed, so a tick on the dashboard, on the phone, by Varys in the chat (q list tick) or by the task a
step follows all move it.

view() is what the Lists page draws, strip() the Docket's strip (in /api/state), goal_lines() Varys's snapshot, morning()
the one line a day on the "for you" list about the steps due today."""
from __future__ import annotations

import datetime as dt
import time

import opq
import opq_lists as L

LOOKS = 6            # the page has six mountains (colour, shape); a goal keeps its own
STRIP_MAX = 6        # goals the Docket's strip carries
MORNING_KV = "climb_morning"   # the last day the morning look was made


def _today(ts: float | None = None) -> str:
    return dt.date.fromtimestamp(opq.now() if ts is None else ts).isoformat()


def in_order(steps: list[dict]) -> list[dict]:
    """Steps by day. One without a day keeps its place behind the step it was written after."""
    keyed, last = [], ""
    for s in steps:
        last = s["due"] or last
        keyed.append((last, s))
    return [s for _, s in sorted(keyed, key=lambda k: k[0])]  # stable


def view(rows, today: str | None = None) -> dict:
    """{today, goals: [{n, text, due, look, done, all, top, steps, trail: [step numbers], next, due_today, late}]} for the rows of
    one goal list. steps: by day. trail: the ones behind the marker, then the ones ahead. Dropped goals and steps are left out."""
    today = today or _today()
    tree = L.tree(rows)
    under: dict = {}
    for r in tree:
        under.setdefault(r["parent_id"], []).append(r)
    tops = sorted((r for r in tree if r["depth"] == 0), key=lambda r: r["id"])
    out = []
    for look, g in enumerate(tops):
        if g["status"] == "dropped":
            continue
        steps = in_order([s for s in under.get(g["id"], []) if s["status"] != "dropped"])
        done = [s for s in steps if s["status"] in L.CLOSED]
        ahead = [s for s in steps if s["status"] not in L.CLOSED]
        live = ahead + [x for s in steps for x in under.get(s["id"], []) if x["status"] not in L.CLOSED]
        brief = lambda s: {"n": s["n"], "text": L._cut(s["text"], 90), "due": s["due"], "milestone": bool(s["milestone"])}  # noqa: E731
        out.append({"n": g["n"], "text": g["text"], "due": g["due"], "look": look % LOOKS, "done": len(done), "all": len(steps),
                    "top": not ahead and (bool(steps) or g["status"] in L.CLOSED), "steps": [s["n"] for s in steps], "trail": [s["n"] for s in done + ahead],
                    "next": brief(ahead[0]) if ahead else None, "due_today": [brief(s) for s in live if s["due"] == today],
                    "late": sum(1 for s in live if s["due"] and s["due"] < today)})
    out.sort(key=lambda g: (g["top"], g["due"] or "9999", g["n"]))  # the nearest end date first, the finished ones last
    return {"today": today, "goals": out}


def _views(con, today: str | None = None) -> list[tuple]:
    L.sync(con)
    return [(lst, view(con.execute("SELECT * FROM list_items WHERE list_id=?", (lst["id"],)).fetchall(), today))
            for lst in con.execute("SELECT * FROM lists WHERE goals=1 AND archived=0 ORDER BY id").fetchall()]


def strip(con, today: str | None = None) -> dict:
    """The Docket's strip: {today, list: the first goal list's short name or None, goals: at most STRIP_MAX still being
    climbed, total: how many those are, top: how many are finished, due_today: [{list, goal, goal_n, n, text}]}."""
    today = today or _today()
    vs = _views(con, today)
    goals = [{"list": lst["slug"], **g} for lst, v in vs for g in v["goals"]]
    up = sorted((g for g in goals if not g["top"]), key=lambda g: g["due"] or "9999")
    return {"today": today, "list": vs[0][0]["slug"] if vs else None, "goals": [{**g, "text": L._cut(g["text"], 60)} for g in up[:STRIP_MAX]],
            "total": len(up), "top": len(goals) - len(up), "due_today": _due(vs)}


def _due(vs) -> list[dict]:
    """What is due today: the steps, and a goal whose end date it is while no step of it is due."""
    out = []
    for lst, v in vs:
        for g in v["goals"]:
            if g["top"]:
                continue
            out += [{"list": lst["slug"], "goal": L._cut(g["text"], 60), "goal_n": g["n"], "n": s["n"], "text": s["text"]} for s in g["due_today"]]
            if g["due"] == v["today"] and not g["due_today"]:
                out.append({"list": lst["slug"], "goal": L._cut(g["text"], 60), "goal_n": g["n"], "n": g["n"], "text": "its end date"})
    return out


def goal_lines(rows) -> list[str]:
    """Varys's snapshot, a line a goal: '1 Pass the test [2/7], ends 27 Dec · next: 5 Practice paper (24 Dec) · due today: 5 …'."""
    out = []
    for g in view(rows)["goals"]:
        if g["top"]:
            continue
        s = f"{g['n']} {L._cut(g['text'], 44)} [{g['done']}/{g['all']}]" + (f", ends {L.due_label(g['due'])}" if g["due"] else "")
        if g["next"]:
            s += f" · next: {g['next']['n']} {L._cut(g['next']['text'], 44)}" + (f" ({L.due_label(g['next']['due'])})" if g["next"]["due"] else "")
        else:
            s += " · no steps yet"
        if g["due_today"]:
            s += " · due today: " + ", ".join(f"{x['n']} {L._cut(x['text'], 30)}" for x in g["due_today"][:3])
        if g["late"]:
            s += f" · {g['late']} late"
        out.append(s)
    return out


# ── the morning ───────────────────────────────────────────────────────────────────────────────

def due_text(con, today: str | None = None) -> str:
    """What Varys is asked to say, or ''."""
    due = _due(_views(con, today))
    if not due:
        return ""
    said = "; ".join(f"{d['text']} ({d['goal']})" for d in due[:4]) + (f"; and {len(due) - 4} more" if len(due) > 4 else "")
    return f"due today on the operator's own goals, tell them in one line: {said}"


def morning(con, ts: float | None = None, cfg: dict | None = None) -> str | None:
    """Once a day, from the morning line's time (MONITOR_MORNING, 09:30; off: never) and for 6 hours: the steps due today
    go on the "for you" list as one item. A step dated later that day isn't announced: whoever dated it knows."""
    ts = opq.now() if ts is None else ts
    at = str((cfg or opq.config()).get("MONITOR_MORNING") or "09:30").strip().lower()
    try:
        hh, mm = map(int, at.split(":"))
    except ValueError:
        return None  # off, or a value that isn't a time
    day = _today(ts)
    due = time.mktime(dt.date.fromisoformat(day).timetuple()) + (hh * 60 + mm) * 60
    if not due <= ts < due + 6 * 3600 or opq.kv_get(con, MORNING_KV) == day:
        return None
    opq.kv_set(con, MORNING_KV, day)
    text = due_text(con, day)
    import opq_brief
    if not text or opq_brief.holding(ts, cfg):  # the chief of staff's morning brief has them
        return None
    opq.front_add(con, text, source="lists", kind="climb", ref=day)
    return "climb: the steps due today are on the for-you list"


def still_due(con, day: str | None) -> str:
    """What the morning's item says now: the steps still open, or '' when they are done or the day is over."""
    return due_text(con, day) if day == _today() else ""
