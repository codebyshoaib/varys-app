"""opq_since — "since you last wrote" (#196).



The queue keeps the times of the operator's last messages to Varys (kv operator_writes, the last KEEP), from every
way in: its chat at the desk, on the phone (Remote Control) or in the dashboard's chat, which all reach its prompt hook
(q front --hook); their Slack DM (q say --source slack, when the watcher passes it on); a task's box on the dashboard
(q say --task N). The queue's own lines ("[queue] …") and slash commands are not messages.

The mark is when they last wrote before the message being answered: their newest message, unless that one is under
BURST old (it is the "status" itself), then the newest one at least BURST before it ("hi", then "status" a minute later,
is one return). What happened since the mark comes from the queue's own rows: the transitions table (finished, started,
parked, plan ready, dropped; each task once, under where it stands now), the report cards (went live: production, or
the workspace's last stage) and the gate's log (production steps and sends the operator's approval let through; counted,
their commands never shown). q status and q snapshot lead with it, the dashboard shows it as one line by the side's
buttons (brief), and the welcome-back covers the same window (digest, seen_ids).
"""
from __future__ import annotations

import json
import os
import time

import opq

BURST = 300          # seconds: messages this close to the newest one are the same return ("hi", then "status")
KEEP = 40            # how many of their last messages are kept
KV = "operator_writes"
GATE_TAIL = 4_000_000  # bytes of the gate's log read from its end: weeks of steps
SHOWN = 8            # tasks named per kind; the rest are counted
GATE_KINDS = ("production", "send", "share")


# ── the mark ──────────────────────────────────────────────────────────────────────────────────

def writes(con) -> list[tuple[float, str]]:
    """The operator's last messages to Varys, oldest first: [(time, via)], via chat, slack, "task #N", "q say"."""
    try:
        raw = json.loads(opq.kv_get(con, KV) or "[]")
    except ValueError:
        raw = []
    out = []
    for x in raw if isinstance(raw, list) else []:
        try:
            out.append((float(x[0]), str(x[1])))
        except (TypeError, ValueError, IndexError):
            continue
    return sorted(out)


def wrote(con, via: str = "chat", at: float | None = None):
    """The operator just wrote to Varys (via: chat, slack, "task #N"). A queue from before #196 has no list yet: the
    hook's last stamp (front_last_prompt, read before the hook moves it) is the one earlier message on record."""
    ts = opq.now() if at is None else float(at)
    w = writes(con)
    if not w:
        try:
            old = float(opq.kv_get(con, "front_last_prompt") or 0)
        except ValueError:
            old = 0.0
        if 0 < old < ts - 1:
            w = [(old, "chat")]
    w.append((ts, via))
    w.sort()
    opq.kv_set(con, KV, json.dumps([[t, v] for t, v in w[-KEEP:]]))


def mark(con, at: float | None = None) -> dict | None:
    """{at, via}: when the operator last wrote, as "since you last wrote" means it. Their newest message, unless it is
    under BURST old (the one being answered): then the newest one at least BURST before it. None: nothing on record."""
    at = opq.now() if at is None else at
    w = [x for x in writes(con) if x[0] <= at + 1]
    if not w:
        return None
    t0 = w[-1][0]
    if at - t0 >= BURST:
        t, via = w[-1]
    else:
        prev = [x for x in w if t0 - x[0] >= BURST]
        if not prev:
            return None
        t, via = prev[-1]
    return {"at": t, "via": via}


# ── what happened since ───────────────────────────────────────────────────────────────────────

_GATE: dict = {"key": None, "pos": 0, "rows": []}  # the gate log read so far (the dashboard asks every few seconds)


def _gate_rows() -> list[dict]:
    """Every step the operator's approval let through, production and sends, from the gate's log: [{at, task, session,
    category}]. Read once from its last GATE_TAIL bytes, then only what was appended since (a new or shorter file: again)."""
    p = opq.STATE_DIR / "gate.jsonl"
    try:
        st = os.stat(p)
    except OSError:
        return []
    c = _GATE
    if c["key"] != (str(p), st.st_ino) or st.st_size < c["pos"]:
        c.update(key=(str(p), st.st_ino), pos=max(0, st.st_size - GATE_TAIL), rows=[])
    if st.st_size > c["pos"]:
        try:
            with open(p, "rb") as f:
                f.seek(c["pos"])
                data = f.read(st.st_size - c["pos"])
        except OSError:
            return c["rows"]
        end = data.rfind(b"\n") + 1  # whole lines only: a line still being written waits for the next read
        c["pos"] += end
        for line in data[:end].splitlines():
            if b'"approved' not in line:  # most lines are plain allows and denials: skip them unparsed
                continue
            try:
                d = json.loads(line)
                ts = float(d.get("at"))
            except (ValueError, TypeError, AttributeError):
                continue
            if d.get("decision") != "allow" or d.get("category") not in GATE_KINDS or not str(d.get("reason") or "").startswith("approved"):
                continue
            task = str(d.get("task") or "")
            c["rows"].append({"at": ts, "task": int(task) if task.isdigit() else None, "session": d.get("session") or "",
                              "category": d["category"]})
        del c["rows"][:-5000]
    return c["rows"]


def gate_steps(since: float, until: float) -> list[dict]:
    """Steps only the operator decides that their approval let through (the gate's log: decision allow, reason
    "approved by the operator …"), production and sends, in (since, until]: [{at, task, session, category}]."""
    return sorted((g for g in _gate_rows() if since < g["at"] <= until), key=lambda g: g["at"])


def live_where(t) -> str | None:
    """Where a finished task went live, from its report card: the workspace's last stage when it reached it, or
    production (its card, or q done --live). None: not live (a branch, the test site, nothing said)."""
    rc = opq.get_card(t).get("report") or {}
    where = [str(w).lower() for w in rc.get("where") or []]
    stages = [str(s).lower() for s in rc.get("stages") or []]
    if where and len(stages) > 1 and where[-1] == stages[-1]:
        return where[-1]
    if "production" in where or (t["live"] or "") == "production":
        return "production"
    return None


def _outcome(t) -> str:
    rc = opq.get_card(t).get("report") or {}
    if rc.get("outcome"):
        return opq.mask(rc["outcome"])
    rep = (t["report"] or "").strip()
    return opq._cut_words(opq.mask(opq._URL.sub("", opq._plain_part(rep.splitlines()[0])).strip(" :·-")), 16) if rep else ""


def _need_bit(con, t) -> tuple[str, str]:
    """(what, ask) for a task that waits on the operator: a plan, a question, or N steps to approve."""
    if t["status"] == "done_check":  # #374
        return "done?", opq.mask((opq.get_card(t).get("report") or {}).get("outcome") or t["title"])
    if t["status"] == "plan_ready":
        pc = opq.plan_card(t) or {}
        return "plan", opq.mask(pc.get("what") or t["title"])
    ns = [n for n in con.execute("SELECT * FROM needs WHERE task_id=? AND status='open' ORDER BY id", (t["id"],)).fetchall()
          if not opq.scratch_cleanup(n)]
    if ns:
        return f"{len(ns)} step{'s' if len(ns) != 1 else ''} to approve", opq.mask(ns[0]["ask"] or opq._first_line(ns[0]["action"], 80))
    qc = opq.get_card(t).get("question") or {}
    return "question", opq.mask(qc.get("ask") or t["ask"] or opq._first_line(t["park_reason"], 80))


def view(con, m: dict | None = None, until: float | None = None) -> dict | None:
    """What happened between the mark and now: {since, via, until, finished, live, started, needs, sends, dropped,
    older_waits, seen_ids}. Each task once, under where it stands now (finished, waiting on the operator, running,
    dropped), if it got there in the window; went live and sends add the approved steps that ran. None: no mark."""
    m = mark(con) if m is None else m
    if not m:
        return None
    since = float(m["at"])
    until = opq.now() if until is None else until
    entered: dict[int, dict[str, float]] = {}
    for r in con.execute("SELECT task_id, at, status FROM transitions WHERE at>? AND at<=? AND COALESCE(old_status,'') <> "
                         "COALESCE(status,'') ORDER BY at, id", (since, until)):
        entered.setdefault(r["task_id"], {})[r["status"]] = r["at"]
    steps = gate_steps(since, until)
    ids = set(entered) | {g["task"] for g in steps if g["task"]}
    qs = ",".join("?" * len(ids))
    tasks = {t["id"]: t for t in con.execute(f"SELECT * FROM tasks WHERE id IN ({qs})", sorted(ids))} if ids else {}
    finished, started, needs, dropped = [], [], [], []
    for tid, ent in entered.items():
        t = tasks.get(tid)
        if not t or t["status"] not in ent:
            continue
        base = {"id": tid, "title": t["title"], "at": ent[t["status"]]}
        if t["status"] == "done":
            finished.append({**base, "outcome": _outcome(t), "where": live_where(t)})
        elif t["status"] == "dropped":
            dropped.append(base)
        elif t["status"] in ("parked", "plan_ready", "done_check"):
            what, ask = _need_bit(con, t)
            needs.append({**base, "what": what, "ask": ask})
        elif t["status"] == "running":
            before = con.execute("SELECT 1 FROM transitions WHERE task_id=? AND status='running' AND at<=? LIMIT 1",
                                 (tid, since)).fetchone()
            started.append({**base, "resumed": bool(before)})
    for n in con.execute("SELECT * FROM needs WHERE task_id IS NULL AND status='open' AND created_at>? AND created_at<=? ORDER BY id",
                         (since, until)):  # a step of Varys's own, or of one of the operator's sessions while away
        needs.append({"id": None, "need": n["id"], "title": n["session"] or "a session", "at": n["created_at"],
                      "what": "1 step to approve", "ask": opq.mask(n["ask"] or f"{n['category']}: {opq._first_line(n['action'], 60)}")})
    by_task: dict = {}
    for g in steps:
        by_task.setdefault((g["category"] == "production", g["task"] or g["session"]), []).append(g)
    live = []
    for f in finished:
        if f["where"]:
            n = len(by_task.get((True, f["id"]), []))
            live.append({"id": f["id"], "title": f["title"], "at": f["at"], "where": f["where"], "steps": n, "status": "done"})
    shown = {x["id"] for x in live}
    sends = []
    for (prod, who), gs in sorted(by_task.items(), key=lambda kv: kv[1][-1]["at"]):
        t = tasks.get(who) if isinstance(who, int) else None
        last = gs[-1]["at"]
        if prod:
            if who in shown:
                continue
            live.append({"id": t["id"] if t else None, "title": t["title"] if t else f"session {who}", "at": last, "where": "production",
                         "steps": len(gs), "status": t["status"] if t else None})
            continue
        what, to = "", ""
        if t:
            n = con.execute("SELECT * FROM needs WHERE task_id=? AND status='approved' AND (kind IN ('send','share') OR category IN "
                            "('send','share')) AND COALESCE(decided_at,0)<=? ORDER BY decided_at DESC, id DESC LIMIT 1",
                            (t["id"], last)).fetchone()
            if n:
                what, to = opq.mask(n["ask"] or ""), opq.mask(str(opq.get_card(n).get("to") or ""))
        sends.append({"id": t["id"] if t else None, "title": t["title"] if t else f"session {who}", "at": last, "n": len(gs),
                      "what": what, "to": to})
    live.sort(key=lambda x: x["at"])
    named = {x["id"] for x in needs if x["id"]}
    older = con.execute("SELECT id FROM tasks WHERE status IN ('parked','plan_ready','done_check')").fetchall()
    done_ids = [x["id"] for x in finished + dropped]
    qs = ",".join("?" * len(done_ids))
    seen_ids = [r["id"] for r in con.execute(f"SELECT id FROM tasks WHERE id IN ({qs}) AND {opq.UNSEEN} ORDER BY id", done_ids)] \
        if done_ids else []
    key = lambda x: x["at"]  # noqa: E731
    try:  # #276: what the operator ticked, added or changed on the running lists (and items their tasks ticked)
        import opq_lists
        lists = opq_lists.changes(con, since, until)
    except Exception:  # noqa: BLE001 — a queue without lists, or a bad read: the rest still comes
        lists = []
    return {"since": since, "via": m.get("via") or "chat", "until": until,
            "finished": sorted(finished, key=key), "live": live, "started": sorted(started, key=key),
            "needs": sorted(needs, key=key), "sends": sends, "dropped": sorted(dropped, key=key),
            "older_waits": sum(1 for r in older if r["id"] not in named), "seen_ids": seen_ids, "lists": lists}


# ── in words ──────────────────────────────────────────────────────────────────────────────────

def when(ts: float) -> str:
    """19:55 within a day (the "3h ago" beside it says which); Wed 19:55 this week; 12 Nov 19:55 before that."""
    lt = time.localtime(ts)
    if opq.now() - ts < 86400:
        return time.strftime("%H:%M", lt)
    if opq.now() - ts < 6 * 86400:
        return time.strftime("%a %H:%M", lt)
    return time.strftime("%-d %b %H:%M", lt)


def ago_words(sec: float) -> str:
    """'just now', '25 min', '3h', '3.5h', '2 days'."""
    if sec < 60:
        return "just now"
    if sec < 90 * 60:
        return f"{int(sec // 60)} min"
    if sec < 48 * 3600:
        h = sec / 3600
        s = f"{h:.1f}" if h < 10 else f"{h:.0f}"
        return (s[:-2] if s.endswith(".0") else s) + "h"
    return f"{int(sec // 86400)} days"


VIA = {"chat": "", "slack": "by Slack", "q say": ""}


def heading(v: dict, head: str = "since you last wrote") -> str:
    """since you last wrote (19:55, 3h ago, by Slack)"""
    ago = ago_words(v["until"] - v["since"])
    via = VIA.get(v["via"], f"in {v['via']}'s box" if v["via"].startswith("task #") else "")
    return f"{head} ({when(v['since'])}, {ago}{'' if ago == 'just now' else ' ago'}{', ' + via if via else ''})"


def _t(x: dict, n: int = 50) -> str:
    return f"#{x['id']} {opq._cut(x['title'], n)}" if x.get("id") else f"need {x['need']} ({x['title']})" if x.get("need") else opq._cut(x["title"], n)


def _join(items: list[str], more: int) -> str:
    return " · ".join(items) + (f" · and {more} more" if more > 0 else "")


def parts(v: dict, them: str = "you") -> list[tuple[str, str]]:
    """[(kind, the words)] for each kind that has something: finished, went live, started, needs you, sends, dropped."""
    out = []

    def add(kind, rows, fmt, tail=""):
        if rows:
            out.append((kind, _join([fmt(x) for x in rows[:SHOWN]], len(rows) - SHOWN) + tail))

    add("finished", v["finished"], lambda x: _t(x) + (f" ({x['where']})" if x["where"] else "") + (f": {x['outcome']}" if x["outcome"] else ""))
    add("went live", v["live"], lambda x: _t(x) + (f": {x['steps']} {x['where']} step{'s' if x['steps'] != 1 else ''} ran"
                                                   + (f", last {when(x['at'])}" if x["steps"] > 1 else f" {when(x['at'])}")
                                                   if x["steps"] else f" ({x['where']})")
        + (", still running" if x.get("status") == "running" else ", waits on " + them if x.get("status") == "parked" else ""))
    add("started", v["started"], lambda x: _t(x) + (" (resumed)" if x["resumed"] else ""))
    older = v["older_waits"]
    add(f"needs {them}", v["needs"], lambda x: f"{_t(x)}, {x['what']}" + (f": {x['ask']}" if x["ask"] else ""),
        f" · and {older} waiting from before" if older else "")
    add("sends", v["sends"], lambda x: _t(x) + f": {x['n']} sent" + (f", last {when(x['at'])}" if x["n"] > 1 else f" {when(x['at'])}")
        + (f" ({x['what']}" + (f", to {x['to']}" if x["to"] else "") + ")" if x["what"] else ""))
    add("dropped", v["dropped"], _t)
    if v.get("lists"):  # #276: "on lists  ticked 12, 14 on Issues from Tuesday's talk · added 3 on Follow-ups"
        import opq_lists
        out.append(("on lists", opq_lists.changes_text(v["lists"])))
    return out


def nothing(v: dict, them: str = "you") -> str:
    older = v["older_waits"]
    return "nothing finished, started, parked, went live or was sent" + (f"; {older} still wait{'s' if older == 1 else ''} on {them} from before" if older else "")


def lines(con, v: dict | None = None, head: str = "since you last wrote", indent: str = "  ") -> list[str]:
    """q status's first lines: the heading, then one line per kind ("finished   #4 …"); one line when nothing happened."""
    v = view(con) if v is None else v
    if v is None:
        return [f"{head}: no message from the operator on record yet"]
    ps = parts(v)
    if not ps:
        return [f"{heading(v, head)}: {nothing(v)}"]
    w = max(len(k) for k, _ in ps)
    return [heading(v, head)] + [f"{indent}{k:<{w}}  {txt}" for k, txt in ps]


def snapshot_lines(con) -> list[str]:
    """Varys's snapshot, right after its first line (#196): what to lead a "status" answer with."""
    v = view(con)
    if v is None:
        return ["", "SINCE THE OPERATOR LAST WROTE: no message from them on record yet (it is kept from #196 on)"]
    head = heading(v, "SINCE THE OPERATOR LAST WROTE")
    ps = parts(v)
    tell = " — lead a \"status\" answer with this, as \"since you last wrote\""
    if not ps:
        return ["", f"{head}: {nothing(v)}{tell}"]
    w = max(len(k) for k, _ in ps)
    return ["", head + tell] + [f"  {k:<{w}}  {txt}" for k, txt in ps]


def counts(v: dict, them: str = "you") -> str:
    """'11 finished, 6 went live, 4 started, 5 need you, 2 sent, 1 dropped': what happened, in numbers ('' for nothing)."""
    n = {"finished": len(v["finished"]), "went live": len(v["live"]), "started": len(v["started"]),
         "need": len(v["needs"]), "sent": sum(x["n"] for x in v["sends"]), "dropped": len(v["dropped"])}
    ln = list_changes(v)
    if ln:
        n["list change" + ("s" if ln != 1 else "")] = ln
    return ", ".join(f"{c} {k}" if k != "need" else f"{c} need{'s' if c == 1 else ''} {them}" for k, c in n.items() if c)


def list_changes(v: dict) -> int:
    """#276: how many list items changed in the window (an item counted once per kind of change)."""
    return sum(len(ns) or 1 for d in v.get("lists") or [] for ns in d["by"].values())


def digest(v: dict) -> str:
    """The welcome-back's facts in one line, about the operator ("them"): the numbers first (the list may cut the line),
    then each kind with the tasks it names."""
    ps = parts(v, them="them")
    if not ps:
        return nothing(v, them="them")
    return f"{counts(v, 'them')} (q status has it all). " + "; ".join(f"{k}: {txt}" for k, txt in ps)


def brief(con) -> dict | None:
    """The dashboard's line by the side's buttons: {at, via, counts: {finished, live, started, needs, sends, dropped},
    older_waits}. None: no message on record."""
    v = view(con)
    if v is None:
        return None
    return {"at": v["since"], "via": v["via"], "older_waits": v["older_waits"],
            "counts": {"finished": len(v["finished"]), "live": len(v["live"]), "started": len(v["started"]),
                       "needs": len(v["needs"]), "sends": sum(x["n"] for x in v["sends"]), "dropped": len(v["dropped"]),
                       "lists": list_changes(v)}}
