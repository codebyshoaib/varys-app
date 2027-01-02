"""opq_brief — the morning brief and the evening close, and what may interrupt between them (q brief).

Two set times on working days (COS_MORNING, COS_EVENING) replace a day of separate lines. What a brief says is put together from what is stored, with
no model; only the meetings and the drafts in it were written beforehand. Between briefs, news waits for the next one. Five things don't:

  1 a kept commitment due today that hasn't moved, a few hours before the evening close     2 a meeting today that was added, moved or cancelled
  3 a message from someone on the short list (COS_VIP; mail: MAIL_ALERTS)                 4 a red monitor     5 an urgent task that waits for them

Work is written out. Personal things are one line with counts (opq_wall), until the operator opens them. A phone gets counts only.
On days off nothing changes: no brief, and the heartbeat as it is without this.
"""
from __future__ import annotations

import json
import re
import time

import opq
import opq_commit as com
import opq_focus as focus
import opq_gather as ga
import opq_meet as meet
import opq_prep as prep
import opq_reply as reply
import opq_wall as wall

KINDS = ("morning", "evening")
LEAD = 900                # the reading and preparing starts this long before a brief
LATE = 1200               # after this long past its time, a brief goes out with what is there
WINDOW = 6 * 3600         # a computer that was off gives a brief up to this late
NUDGE = 3 * 3600          # before the evening close: what is due today and hasn't moved
VIP_EVERY = 600
OPENINGS_A_DAY = 2
PASSES = ("brief", "mail", "cos-now")   # not urgent by flag, and still not held
SCHEMA = """CREATE TABLE IF NOT EXISTS briefs (day TEXT NOT NULL, kind TEXT NOT NULL, json TEXT NOT NULL, at REAL NOT NULL, posted_at REAL, PRIMARY KEY (day, kind));
"""


def ensure(con):
    con.executescript(SCHEMA)


# ── days ──────────────────────────────────────────────────────────────────────────────────────

def working(ts: float | None = None, cfg=None) -> bool:
    lt = time.localtime(opq.now() if ts is None else ts)
    _, _, days, dates = opq._off_rule(cfg)
    return lt.tm_wday not in days and (lt.tm_year, lt.tm_mon, lt.tm_mday) not in dates


def workdays(a: float, b: float) -> int:
    """Working days after a's day, up to and with b's day."""
    d, n, end, cfg = prep._midnight(a) + 43200, 0, prep._midnight(b) + 43200, opq.config()
    while d < end - 3600 and n < 400:
        d += 86400
        n += working(d, cfg)
    return n


def last_day(ts: float) -> bool:
    """The week's last working day?"""
    left = range(1, 7 - time.localtime(ts).tm_wday)
    return working(ts) and not any(working(prep._midnight(ts) + 43200 + d * 86400) for d in left)


def at(kind: str, ts: float, cfg=None) -> float:
    key = "COS_" + kind.upper()
    for v in (prep.setting(key, cfg), opq.OTHER_KEYS[key]):
        m = re.fullmatch(r"([01]?\d|2[0-3]):([0-5]\d)", v)
        if m:
            break
    return prep._midnight(ts) + (int(m[1]) * 60 + int(m[2])) * 60


def holding(ts: float | None = None, cfg=None) -> bool:
    """Does news wait for a brief now? On working days, when the chief of staff is on."""
    cfg = cfg or opq.config()
    return ga.on(cfg) and working(ts, cfg)


def held(m, cfg=None) -> bool:
    return not m["urgent"] and (m["kind"] or "") not in PASSES and holding(cfg=cfg)


# ── what a brief says ─────────────────────────────────────────────────────────────────────────

def _it(text: str, side: str = wall.WORK, **kw) -> dict:
    return {"text": text, "side": side, **{k: v for k, v in kw.items() if v}}


def _com(x: dict, **kw) -> dict:
    return _it(com.words(x), x["side"], ref=f"C{x['id']}", link=x["link"], late=x["late"], due_today=x["due_today"], **kw)


def _tasks_waiting(con) -> list[dict]:
    """Plans, questions and finished work that wait for the operator."""
    words = {"plan_ready": "a plan to approve", "parked": "waits for your answer", "done_check": "finished, waits for your OK"}
    return [_it(f"#{t['id']} {opq._cut(t['title'], 70)}: {words[t['status']]}", wall.of_task(con, t), ref=f"#{t['id']}") for t in
            con.execute("SELECT * FROM tasks WHERE status IN ('plan_ready','parked','done_check') ORDER BY COALESCE(prio,9), id").fetchall() if not (opq.get_wake(t) or {}).get("slack")]


def _waiting(con) -> list[dict]:
    """Drafts to read and messages to answer: the newest by name, the rest as a number."""
    out = []
    ds = reply.rows(con, ("open",))
    for side in wall.SIDES:
        some = [d for d in ds if d["side"] == side]
        for d in some[:5]:
            out.append(_it({"reply": f"a reply to {d['who']}: {d['about']}", "chaser": f"a reminder to {d['who']}: {d['about']}", "update": f"a question to {d['who']}: {d['about']}"}[d["kind"]]
                           + (f" ({d['careful']})" if d["careful"] else ""), side, ref=f"D{d['id']}", link=d["link"], sub=f"missing: {d['missing']}" if d["missing"] else None))
        if len(some) > 5:
            out.append(_it(f"{len(some) - 5} more draft{'s' if len(some) > 6 else ''}", side, n=len(some) - 5))
    for grp, word in (("reply", "to answer, with no draft yet"), ("do", "asks you to do something")):
        for side in wall.SIDES:
            rs = [r for r in reply.waiting(con, grp, opq.now() - 7 * 86400) if r["side"] == side]
            out += [_it(f"{r['who']}: {r['about']}", side, ref=f"M{r['id']}", link=r["link"], sub=word) for r in rs[:4]]
            if len(rs) > 4:
                out.append(_it(f"{len(rs) - 4} more {word}".replace("asks you", "ask you"), side, n=len(rs) - 4))
    return out


def _since_morning(con, day: str, items: list[dict]) -> list[dict]:
    """The evening names what came since the morning; what was named then is a number."""
    r = con.execute("SELECT json FROM briefs WHERE day=? AND kind='morning' AND posted_at IS NOT NULL", (day,)).fetchone()
    had = {x.get("ref") for s in json.loads(r["json"])["sections"] for x in s["items"]} - {None} if r else set()
    out = [x for x in items if x.get("ref") not in had]
    for side in wall.SIDES:
        n = sum(x.get("n", 1) for x in items if x["side"] == side and x.get("ref") in had)
        out += [_it(f"{n} from this morning still {'waits' if n == 1 else 'wait'}", side, n=n)] if n else []
    return out


def _finished(con, since: float) -> list[dict]:
    return [_it(f"#{t['id']} {opq._cut(t['title'], 80)}", wall.of_task(con, t), ref=f"#{t['id']}") for t in
            con.execute("SELECT * FROM tasks WHERE status IN ('done','done_check') AND finished_at>? ORDER BY finished_at", (since,)).fetchall()]


def _notes(con, ts: float) -> list[dict]:
    return [_it(x) for x in (ga.errors(con), prep.not_read(con, ts - 86400)) if x]


def prepared(con, ts: float) -> list[dict]:
    try:
        d = json.loads(opq.kv_get(con, "cos_meetings") or "{}")
    except ValueError:
        d = {}
    return d.get("list", []) if d.get("day") == com.today(ts) else []


def _last(con, before: float) -> float:
    """When the last brief went out, at most three days back."""
    r = con.execute("SELECT max(posted_at) FROM briefs WHERE posted_at<?", (before,)).fetchone()[0]
    return max(r or 0, before - 3 * 86400)


def openings(con, n: int = OPENINGS_A_DAY, kind: str = "day") -> list[dict]:
    q = "kind='pattern'" if kind == "pattern" else "kind!='pattern'"
    return [dict(r) for r in con.execute(f"SELECT * FROM openings WHERE state='new' AND {q} AND at>? ORDER BY score DESC, at DESC LIMIT ?", (opq.now() - 7 * 86400, n))]


def _opening(o: dict) -> dict:
    return _it(o["what"], o["side"], ref=f"O{o['id']}", link=o["link"], sub=f"Why you: {o['why']} First step: {o['step']}" + (f" Also seen: {o['also']}" if o["also"] else ""))


def morning(con, ts: float) -> dict:
    day, secs = com.today(ts), []
    add = lambda head, items: secs.append({"head": head, "items": items}) if items else None  # noqa: E731
    ms, ready = meet.today(con, ts), {(m["title"], m["start"]): m for m in prepared(con, ts)}
    today = []
    for m in ms:
        if m["own"]:
            today += [_it(f"{focus._hm(m['start'])} Busy"), _it(f"  {m['title']}", wall.PERSONAL)]
            continue
        today.append(_it(f"{focus._hm(m['start'])} {m['title']}" + (f", {m['guests']} guests" if m["guests"] > 1 else "") + (" (as it usually runs; not on your calendar)" if m["known"] else "")))
        b = ready.get((m["title"], m["start"]))
        today += [{**x, "text": "  " + x["text"]} for x in (b or {}).get("lines", [])]
    import opq_cal
    if not ms:
        today.append(_it("No meeting on your calendar. One that isn't on it, I can't see." if opq_cal.logged_in() else "Your calendar isn't connected, so meetings aren't here."))
    add("Meetings", today)
    top = (openings(con, 1) or [None])[0] if any(b["what"] == "explore" for b in focus.blocks(con, ts)) else None
    nothing = [_it("Nothing is picked for this week, so this goes by due dates.")] if not focus.rows(con, focus.week_of(ts)) and not focus.ask_now(con, ts) else []
    add("Your day", nothing + focus.plan(con, ts, top)["lines"])
    xs = [x for x in com.rows(con, ("kept",), ts=ts) if x["due"] and x["due"] <= day]
    add("You owe", [_com(x) for x in xs if x["dir"] == "mine"])
    add("Owed to you", [_com(x) for x in xs if x["dir"] == "theirs"])
    decide = [x for x in com.rows(con, ("kept",), "theirs", ts=ts) if reply.chase_due(x, ts) == "decide"]
    add("Two reminders, no answer: call, ask someone else, or let it go?", [_com(x) for x in decide])
    f = focus.view(con, ts)
    add("This week", [_it(("reached: " if r["state"] == "reached" else "") + r["text"], r["side"], ref=f"F{r['id']}") for r in f["chosen"]])
    if focus.ask_now(con, ts):
        add("Pick this week's focus, three at most", [_it(f"{r['text']} ({r['why']})", r["side"], ref=f"F{r['id']}") for r in focus.propose(con, ts)]
            + ([_it("None of your goals is a work one. What should this week reach at work?")] if f["no_work_goal"] else []))
        add("A bigger opening", [_opening(o) for o in openings(con, 1, "pattern")] or ([_it("None this week: nothing seen in two places was worth it.")] if focus.first_day(ts) and opq.kv_get(con, "cos_profile") else []))
    gs = focus.goals(con, ts)
    add("Goals", [_it(f"{s['text']} ({opq._cut(g['text'], 50)})", g["side"], due_today=True, ref=f"goal:{g['ref']}") for g in gs for s in g["due_today"]])
    g = focus.stalled(con, ts)
    add("A goal stands still", [_it(focus.stalled_words(g), g["side"], ref=f"goal:{g['ref']}")] if g else [])
    add("Waiting for you", _tasks_waiting(con) + _waiting(con))
    add("Finished since the last brief", _finished(con, _last(con, ts)))
    import opq_monitor
    try:
        mon = opq_monitor.morning_text(con, ts) if con.execute("SELECT 1 FROM monitors WHERE status='on' AND visible=1 LIMIT 1").fetchone() else ""
    except Exception as e:  # noqa: BLE001 — the brief goes out without it
        mon = f"The monitors' line couldn't be made ({type(e).__name__})."
    add("Monitors", [_it(mon)] if mon else [])
    add("Is this right?", [_it(f"“{k['title']}” seems to run at about {k['hhmm']} and isn't on your calendar. Count it in?", ref=f"meeting:{k['title']}") for k in meet.missing(con, ts)[:2]])
    add("Not in here", _notes(con, ts))
    return {"kind": "morning", "day": day, "at": ts, "sections": secs, "stalled": g["ref"] if g else None}


def evening(con, ts: float) -> dict:
    day, secs = com.today(ts), []
    a = prep._midnight(ts)
    add = lambda head, items: secs.append({"head": head, "items": items}) if items else None  # noqa: E731
    closed = [com.view(dict(r), day) for r in con.execute("SELECT * FROM commitments WHERE state='closed' AND closed_at>=? ORDER BY closed_at", (a,))]
    steps = [_it(r["text"], wall.of_goal(con, r["slug"], r["gn"])) for r in con.execute(
        "SELECT i.text, l.slug, COALESCE(p.n, i.n) AS gn FROM list_items i JOIN lists l ON l.id=i.list_id LEFT JOIN list_items p ON p.id=i.parent_id WHERE l.goals=1 AND i.status='done' AND i.closed_at>=?", (a,))]
    add("Moved today", [_it(("done: " if x["dir"] == "mine" else "received: ") + x["what"], x["side"], ref=f"C{x['id']}") for x in closed] + steps + _finished(con, a))
    slipped = [x for x in com.rows(con, ("kept",), ts=ts) if x["due"] == day]
    add("Slipped: due today and still open", [_com(x) for x in slipped])
    add("Looks done. Close it?", [_com(x) for x in com.rows(con, ts=ts) if x["done_hint"]])
    new = com.rows(con, ("spotted",), ts=ts)
    told = con.execute("SELECT max(posted_at) FROM briefs WHERE kind='evening' AND day<?", (day,)).fetchone()[0] or 0  # in full once; what you didn't judge is a number after that
    fresh = sorted((x for x in new if x["at"] > told), key=lambda x: -x["at"])[:8]
    rest = [x for x in new if x["id"] not in {y["id"] for y in fresh}]
    add("Commitments I found. Keep, already done, or remove?", [_com(x, quote=True, sub="not sure" if x["unsure"] else None) for x in fresh]
        + [_it(f"{k} older one{'s' if k != 1 else ''} you haven't judged, on the page", side, n=k) for side in wall.SIDES for k in [sum(1 for x in rest if x["side"] == side)] if k])
    add("From meetings: nobody has taken it", [_com(x) for x in com.nobodys(con, ts) if x["at"] > told][:5])
    add("Waiting for you", _since_morning(con, day, _tasks_waiting(con) + _waiting(con)))
    add("Where you could add value", [_opening(o) for o in openings(con)])
    if last_day(ts):
        add("This week's focus", [_it(f"{'reached' if r['state'] == 'reached' else 'not reached, or not marked yet'}: {r['text']}", r["side"], ref=f"F{r['id']}") for r in focus.rows(con, focus.week_of(ts))])
    tomorrow = ts + 86400
    nxt = meet.today(con, tomorrow)
    add("Tomorrow", ([_it(f"first: {focus._hm(nxt[0]['start'])} {'Busy' if nxt[0]['own'] else nxt[0]['title']}")] if nxt else []) + [_com(x) for x in com.rows(con, ("kept",), ts=ts) if x["due"] == com.today(tomorrow)])
    add("Not in here", _notes(con, ts))
    return {"kind": "evening", "day": day, "at": ts, "sections": secs}


def _quote(con, ref: str) -> str:
    r = con.execute("SELECT quote FROM commitments WHERE id=?", (int(ref[1:]),)).fetchone()
    return opq.mask(r["quote"]) if r and r["quote"] else ""


def text(con, b: dict, place: str = "brief") -> str:
    """The brief in words. Any place but "open" gets personal things as one line of counts."""
    name = {"morning": "Morning brief", "evening": "Evening close"}[b["kind"]]
    out, folded, seen = [f"{name}, {time.strftime('%a %-d %b', time.localtime(b['at']))}"], [], set()
    for s in b["sections"]:
        shown, _ = wall.fold(s["items"], place)
        if place != "open":
            for x in s["items"]:
                if not wall.is_work(x) and (x.get("ref") or x["text"]) not in seen:
                    seen.add(x.get("ref") or x["text"])
                    folded.append(x)
        if shown:
            out.append(f"\n{s['head']}")
            for x in shown:
                out.append(f"- {x['text']}" + (f" [{x['ref']}]" if re.match(r"[CDFMO]\d", x.get("ref") or "") else "") + (" (personal)" if place == "open" and not wall.is_work(x) else ""))
                q = _quote(con, x["ref"]) if x.get("quote") else ""
                out += ([f"    “{q}”"] if q else []) + ([f"    {x['sub']}"] if x.get("sub") else []) + ([f"    {x['link']}"] if x.get("link") and not re.match(r"[DM]\d", x.get("ref") or "") else [])
    if folded and place != "work":
        out.append("\n" + wall.line(folded) + " (open the brief to see them)")
    if len(out) == 1:
        out.append("\nNothing needs you.")
    return opq.mask("\n".join(out))


def counts(b: dict) -> str:
    """What a lock screen gets: numbers, never a name or a title."""
    n = lambda *heads: sum(sum(x.get("n", 1) for x in s["items"] if not x["text"].startswith("  ")) for s in b["sections"] if s["head"].startswith(heads))  # noqa: E731
    has_meeting = sum(1 for s in b["sections"] if s["head"] == "Meetings" for x in s["items"] if re.match(r"\d\d:\d\d ", x["text"]))
    bits = [(has_meeting, "meeting", "meetings"), (n("You owe", "Slipped"), "commitment due", "commitments due"), (n("Commitments I found"), "commitment to check", "commitments to check"),
            (n("Waiting for you"), "thing waiting", "things waiting"), (n("Where you could"), "opening", "openings")]
    return ", ".join(f"{k} {one if k == 1 else many}" for k, one, many in bits if k) or "nothing needs you"


# ── made, and given ───────────────────────────────────────────────────────────────────────────

def get(con, kind: str | None = None, day: str | None = None) -> dict | None:
    r = con.execute("SELECT * FROM briefs WHERE (? IS NULL OR kind=?) AND (? IS NULL OR day=?) ORDER BY at DESC LIMIT 1", (kind, kind, day, day)).fetchone()
    return {**json.loads(r["json"]), "posted_at": r["posted_at"]} if r else None


def build(con, kind: str, ts: float | None = None) -> dict:
    ts = opq.now() if ts is None else ts
    b = (morning if kind == "morning" else evening)(con, ts)
    con.execute("INSERT INTO briefs(day, kind, json, at) VALUES (?,?,?,?) ON CONFLICT(day, kind) DO UPDATE SET json=excluded.json, at=excluded.at", (b["day"], kind, json.dumps(b), ts))
    con.execute("DELETE FROM briefs WHERE at<?", (ts - 30 * 86400,))
    return b


def prepare(con, kind: str, run=None, c=None) -> dict:
    """Everything that takes a model or the network, then the brief itself. A part that fails is left out and said; it never stops the brief."""
    ts = opq.now()

    def part(name, f):
        try:
            r = f()
            opq.kv_set(con, f"cos_error:{name}", "")
            return r
        except prep.Full as e:  # the limit, not a fault
            prep.skipped(con, {"pattern": "bigger opening not looked for"}.get(name, f"{name} not done"), 1, str(e))
        except Exception as e:  # noqa: BLE001
            opq.kv_set(con, f"cos_error:{name}", type(e).__name__)
    part("look", lambda: ga.run_all(con, run))
    opq.kv_set(con, "cos_looked_at", ts)
    if kind == "morning":
        if focus.ask_now(con, ts):
            part("pattern", lambda: ga.pattern(con, run))
        part("meetings", lambda: opq.kv_set(con, "cos_meetings", json.dumps({"day": com.today(ts), "list": [meet.prepare(con, m, run, c) for m in meet.today(con, ts) if not m["own"]]})))
    else:
        part("huddles", lambda: after_huddles(con, ts, run, c))
        part("openings", lambda: ga.still_open(con, c))
    part("drafts", lambda: reply.replies(con, run, c))
    part("drafts", lambda: reply.chasers(con, run, c))
    if kind == "morning" and focus.plan(con, ts)["left"]:
        part("block", lambda: focus.add_block(con, ts, at("evening", ts)))
    return build(con, kind)


def after_huddles(con, ts: float, run=None, c=None) -> int:
    """For each project they lead: what was asked in the huddle and is still open, or was never asked because there was none."""
    n, ready = 0, [m for m in prepared(con, ts) if m.get("size") == "leader"]
    for lead in meet.leads(con):
        said = meet.said_by(lead["people"], prep._midnight(ts), c)
        b = next((m for m in ready if m.get("project") == lead["name"]), None) or meet.leader(con, lead, (ga.names(lead["meeting"]) or [lead["name"]])[0], said, run)
        words = {p: [m["text"] for m in ms] for p, ms in said.items()}
        for r in con.execute("SELECT * FROM meetings WHERE at>=?", (prep._midnight(ts),)):
            if any(meet._same_title(t, r["title"]) for t in ga.names(lead["meeting"])):
                for i in json.loads(r["items"]):
                    for p in lead["people"]:
                        if meet.same_person(i["who"], p):
                            words.setdefault(p, []).append(i["what"])
        n += reply.updates(con, b, words, run, c)
    return n


def unprepared(con, ts: float) -> list[dict]:
    """Meetings still to come today that were added after the morning's were prepared. Each is tried once."""
    try:
        d = json.loads(opq.kv_get(con, "cos_meetings") or "{}")
    except ValueError:
        d = {}
    if d.get("day") != com.today(ts):
        return []
    have = {m.get("id") or m["title"] for m in d["list"]} | set(d.get("tried") or [])
    return [m for m in meet.today(con, ts) if not m["own"] and m["start"] > ts and (m["id"] or m["title"]) not in have]


def prepare_added(con, run=None, c=None) -> int:
    """A brief for each of them, told before it starts."""
    ts, n = opq.now(), 0
    for m in unprepared(con, ts):
        d = json.loads(opq.kv_get(con, "cos_meetings"))
        d.setdefault("tried", []).append(m["id"] or m["title"])
        opq.kv_set(con, "cos_meetings", json.dumps(d))
        b = meet.prepare(con, m, run, c)
        d["list"].append(b)
        opq.kv_set(con, "cos_meetings", json.dumps(d))
        if b["lines"]:
            opq.front_add(con, f"give the operator the brief for {m['title']} at {focus._hm(m['start'])}, added today: " + opq.mask(" | ".join(x["text"] for x in b["lines"])), urgent=True, source="chief of staff", kind="cos-now",
                          ref=f"brief:{com.today(ts)}:{m['id'] or m['title']}")
            n += 1
    return n


def post(con, b: dict):
    """On Varys's list, to give as it is printed, and counts on the phone. To the operator only."""
    ts = opq.now()
    con.execute("UPDATE briefs SET posted_at=? WHERE day=? AND kind=?", (ts, b["day"], b["kind"]))
    con.execute("UPDATE messages SET delivered_at=?, via='replaced by a newer one' WHERE kind='brief' AND delivered_at IS NULL", (ts,))
    name = {"morning": "morning brief", "evening": "evening close"}[b["kind"]]
    opq.front_add(con, f"the operator's {name} is ready: run q brief and give it to them as it prints, shortened but with nothing added; then ask what to keep, change or drop", source="brief", kind="brief", ref=f"{b['day']}:{b['kind']}")
    for o in [x["ref"] for s in b["sections"] for x in s["items"] if (x.get("ref") or "").startswith("O")]:
        con.execute("UPDATE openings SET state='shown', shown_at=? WHERE id=? AND state='new'", (ts, int(o[1:])))
    if b.get("stalled"):
        opq.kv_set(con, f"cos_stalled:{b['stalled']}", ts)
    import opq_push
    opq_push.notify(con, "brief", name.capitalize(), counts(b), "/#/chief", "cos-brief")


def take_held(con) -> list[str]:
    """What waited for this brief, for Varys: it acts on what asks it to, and names the rest in a line. Handed over once."""
    ms = [m for m in opq.front_pending(con) if (m["kind"] or "") not in (*opq.HOOK_ONLY, "brief") and not m["urgent"]]
    opq.mark_delivered(con, [m["id"] for m in ms], "brief")
    return [opq.front_text(m, 300) for m in ms]


# ── the five that don't wait ──────────────────────────────────────────────────────────────────

def _now(con, text_: str, key: str) -> bool:
    """One urgent line, once."""
    if con.execute("SELECT 1 FROM messages WHERE kind='cos-now' AND ref=?", (key,)).fetchone():
        return False
    opq.front_add(con, f"tell the operator in one line: {text_}", urgent=True, source="chief of staff", kind="cos-now", ref=key)
    import opq_push
    opq_push.notify(con, "cos-now", "Varys", text_, "/#/chief", "cos-now")
    return True


def due_soon(con, ts: float) -> int:
    """1: a promise of theirs due today that they haven't moved, a few hours before the close."""
    end = at("evening", ts)
    if not end - NUDGE <= ts < end:
        return 0
    day, n = com.today(ts), 0
    xs = [x for x in com.rows(con, ("kept",), "mine", ts=ts) if x["due"] == day and not x["done_hint"] and x["changed_at"] < ts - 3600]
    work, folded = wall.fold(xs, "push")
    for x in work:
        n += _now(con, f"due today and still open: {com.words(x)}", f"due:{day}:{x['id']}")
    return n + (_now(con, f"due today and still open. {folded}", f"due:{day}:personal") if folded else 0)


def meeting_changes(con, ts: float) -> int:
    """2: today's meetings against the last look. Own blocks, reminders and Varys's own events don't count, nor one that has begun."""
    day = com.today(ts)
    have = {m["id"]: ["something of your own" if m["own"] else m["title"], m["start"]] for m in meet.today(con, ts) if m["id"]}
    try:
        old = json.loads(opq.kv_get(con, "cos_cal") or "{}")
    except ValueError:
        old = {}
    if old.get("day") == day and old.get("m") == have:
        return 0
    pulled = float(opq.kv_get(con, "cal_pulled_at") or 0)
    if not pulled or com.today(pulled) != day:
        return 0  # the table still holds another day
    opq.kv_set(con, "cos_cal", json.dumps({"day": day, "m": have}))
    if old.get("day") != day:
        return 0
    n, was = 0, old.get("m") or {}
    for i, (title, start) in have.items():
        if start <= ts:
            continue
        if i not in was:
            n += _now(con, f"new today: {title} at {focus._hm(start)}", f"cal:{day}:{i}:{start}")
        elif was[i][1] != start:
            n += _now(con, f"moved: {title}, now at {focus._hm(start)} (was {focus._hm(was[i][1])})", f"cal:{day}:{i}:{start}")
    for i, (title, start) in was.items():
        if i not in have and start > ts:
            n += _now(con, f"cancelled, or moved to another day: {title} at {focus._hm(start)}", f"cal:{day}:{i}:gone:{start}")
    return n


def short_list(con, ts: float, cfg: dict, c=None) -> int:
    """3: a Slack message to them from someone on the short list. No model: who, where and the link, not the words."""
    who = ga.names(prep.setting("COS_VIP", cfg))
    last = float(opq.kv_get(con, "cos_vip_at") or 0)
    import opq_slack
    if not who or ts - last < VIP_EVERY or not opq_slack.key_ok():
        return 0
    opq.kv_set(con, "cos_vip_at", ts)
    c = c or opq_slack.Client()
    ids = []
    for w in who:
        if "@" not in w:
            p = c.who(w)
            ids += [p[0]["id"]] if len(p) == 1 else []
    if not ids:
        return 0
    my, n = c.name(c.me("user").get("user_id") or ""), 0
    for m in c.search(froms=ids, after=max(last, ts - 3600)):
        if m.get("im") or m.get("mpim") or f"@{my}" in m["text"]:
            n += _now(con, f"{m['who']} wrote to you on Slack ({m['where']}) at {focus._hm(float(m['ts']))}: {m['link']}", f"vip:{m['key']}")
    return n


# ── the tick ──────────────────────────────────────────────────────────────────────────────────

def tick(con, ts: float | None = None, start=None) -> list[str]:
    """Every 3 minutes, no model here. start: a stand-in for the background process."""
    ts, cfg = opq.now() if ts is None else ts, opq.config()
    if not holding(ts, cfg):
        return []
    start, out, day = start or ga.background, [], com.today(ts)
    for name, f in (("meetings", lambda: meeting_changes(con, ts)), ("due", lambda: due_soon(con, ts)), ("short list", lambda: short_list(con, ts, cfg))):
        try:
            n = f()
            out += [f"chief of staff: {n} for now ({name})"] if n else []
        except Exception as e:  # noqa: BLE001 — one look never stops another
            out.append(f"chief of staff: {name}: {type(e).__name__}")
    for kind in KINDS:
        due = at(kind, ts, cfg)
        if not due - LEAD <= ts < due + WINDOW:
            continue
        r = con.execute("SELECT at, posted_at FROM briefs WHERE day=? AND kind=?", (day, kind)).fetchone()
        if r and r["posted_at"]:
            continue
        if not r:
            begun = opq.kv_get(con, f"cos_begun:{kind}") or ""
            if not begun.startswith(day):
                if start(con, f"prepare {kind}"):
                    opq.kv_set(con, f"cos_begun:{kind}", f"{day} {ts}")
                    out.append(f"chief of staff: preparing the {kind} brief")
                elif ts < due + LATE:
                    out.append(f"chief of staff: the {kind} brief waits for a look that is running")
                if ts < due + LATE:
                    return out
            elif ts < max(due, float(begun.split()[1])) + LATE:
                return out
            build(con, kind, ts)  # the preparing died or is stuck: the brief goes out with what is there
        if ts >= due:
            post(con, get(con, kind, day))
            out.append(f"chief of staff: the {kind} brief is out")
        return out
    if ts >= at("morning", ts, cfg) and unprepared(con, ts) and start(con, "prepare added"):
        return [*out, "chief of staff: preparing a meeting added today"]
    if at("morning", ts, cfg) <= ts < at("evening", ts, cfg) and ts - float(opq.kv_get(con, "cos_looked_at") or 0) >= ga.EVERY and start(con, "look"):
        opq.kv_set(con, "cos_looked_at", ts)
        out.append("chief of staff: a look at Slack and mail")
    return out


def main(argv: list[str], con) -> int:
    """q brief [morning|evening] [--all] [--new]"""
    if "-h" in argv or "--help" in argv or "help" in argv:
        print("q brief [morning|evening]   the last brief; personal things as counts (--all: everything; --new: put together again now, from what is stored)")
        return 0
    bad = [a for a in argv if a not in (*KINDS, "--all", "--new")]
    if bad:
        print(f"q brief: no {bad[0]} (q brief --help)")
        return 1
    kind = next((a for a in argv if a in KINDS), None)
    if "--new" in argv:
        kind = kind or ("morning" if opq.now() < at("evening", opq.now()) - 3600 else "evening")
        b = (morning if kind == "morning" else evening)(con, opq.now())
    else:
        b = get(con, kind)
    if not b:
        print("no brief yet" + ("" if ga.on() else ": the chief of staff is off (Settings, or COS=on)"))
        return 0
    print(text(con, b, "open" if "--all" in argv else "brief"))
    if opq.actor().partition("#")[0] == "godfather" and "--new" not in argv and "--all" not in argv:
        waited = take_held(con)
        if waited:
            print("\n[for Varys, not part of the brief] Also came in since the last one. Do what each asks of you; name the rest to the operator in a line, work only:\n" + "\n".join(f"  {i}. {w}" for i, w in enumerate(waited, 1)))
    return 0
