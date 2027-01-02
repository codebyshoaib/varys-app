"""opq_cos — the chief of staff's command (q cos) and its page: what it found and prepared, and the operator's word on it.

The work is in its own files: opq_gather reads, opq_commit keeps commitments, opq_focus the week and the day, opq_meet meetings, opq_reply drafts,
opq_brief the two briefs, opq_prep the limit, opq_wall the wall. Here: act(), the one place where a change is made (page and command alike), only by
the operator or Varys on their word; and view(), which leaves personal things out unless they are asked for.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import time
from pathlib import Path

import opq
import opq_brief as brief
import opq_commit as com
import opq_focus as focus
import opq_gather as ga
import opq_meet as meet
import opq_prep as prep
import opq_reply as reply
import opq_wall as wall

RIGHT, MISSED, ENOUGH = 0.8, 2, 20     # the bar of the accuracy check: kept of judged, missed in a week, and how many make it count


# ── the accuracy check ────────────────────────────────────────────────────────────────────────

def score(con, days: int = 7) -> dict:
    """Of the promises found in a week and judged by the operator: how many were real, and how many they had to add themselves."""
    since = opq.now() - days * 86400
    f = "source NOT IN ('chat','missed','huddle') AND at>=?"
    n = lambda w: con.execute(f"SELECT count(*) FROM commitments WHERE {f} AND {w}", (since,)).fetchone()[0]  # noqa: E731
    kept, gone, waits = n("state IN ('kept','closed')"), n("state='removed'"), n("state='spotted'")
    missed = con.execute("SELECT count(*) FROM commitments WHERE source='missed' AND at>=?", (since,)).fetchone()[0]
    judged = kept + gone
    right = kept / judged if judged else 0.0
    return {"days": days, "kept": kept, "removed": gone, "waiting": waits, "missed": missed, "right": round(right, 2), "enough": judged >= ENOUGH,
            "pass": judged >= ENOUGH and right >= RIGHT and missed <= MISSED}


def score_words(s: dict) -> str:
    j = s["kept"] + s["removed"]
    return (f"Last {s['days']} days: {s['kept']} of {j} judged were real ({round(100 * s['right'])}%), {s['missed']} missed, {s['waiting']} not judged yet. "
            + ("Passed: 8 in 10 real, 2 missed at most." if s["pass"] else f"Too few to say: {ENOUGH} judged are needed." if not s["enough"] else "Not passed: 8 in 10 must be real and 2 missed at most."))


# ── changes ───────────────────────────────────────────────────────────────────────────────────

def make_task(con, text: str, side: str) -> int:
    """A queue task like any other: a plan is written, and nothing starts before the operator approves it."""
    r = subprocess.run([sys.executable, str(Path(opq.__file__).resolve().parent / "q"), "add", text, "--source", "chief of staff"], capture_output=True, text=True, timeout=60,
                       env={k: v for k, v in os.environ.items() if k not in ("OPQ_TASK", "OPQ_ROLE")})
    m = re.search(r"#(\d+) queued", r.stdout)
    if not m:
        raise ValueError("the task couldn't be added: " + (r.stderr or r.stdout).strip()[:160])
    wall.put(con, "task", int(m[1]), side)
    return int(m[1])


def _row(con, table: str, i) -> dict:
    r = con.execute(f"SELECT * FROM {table} WHERE id=?", (int(re.sub(r"\D", "", str(i)) or 0),)).fetchone()
    if not r:
        raise ValueError(f"no {table} {i}")
    return dict(r)


def act(con, b: dict) -> str:
    """{action, id, …}: one change, said in words. ValueError: why not."""
    a, i = b.get("action") or "", b.get("id")
    s = lambda k: b[k] if isinstance(b.get(k), str) else None  # noqa: E731
    if a in ("keep", "remove", "close", "reopen", "take", "leave", "untaken"):
        x = getattr(com, a)(con, i)
        return {"keep": "Kept", "remove": "Removed, with its quote", "close": "Closed", "reopen": "Open again", "take": "Yours now", "leave": "Left", "untaken": "Nobody has taken it"}[a] + f": {com.words(x)}"
    if a == "commit-add":
        import opq_lists
        n, new = com.add(con, s("dir") or "mine", s("what") or "", s("who") or "", opq_lists.parse_due(s("due")), s("side") or wall.PERSONAL, source="missed" if b.get("missed") else "chat")
        return ("Kept: " if new else "There already: ") + com.words(com.get(con, n))
    if a == "commit-edit":
        return "Changed: " + com.words(com.edit(con, i, s("what"), s("who"), s("due"), s("side"), s("dir")))
    if a == "chase":
        n = reply.chase(con, i, now_=True)
        return f"Drafted: D{n}" if n else "Not drafted: there is one already, they wrote about it since, or they got a message today"
    if a == "draft-edit":
        return f"Changed: D{reply.edit(con, i, s('text') or '')['id']}, waiting for your yes"
    if a == "draft-ok":
        d = reply.approve(con, i, s("text"))
        return "Yours to send: it is a draft in your Gmail" if d["via"] == "mail" else "Yours to send: paste it in the thread"
    if a == "draft-sent":
        return f"Noted as sent: D{reply.sent(con, i)['id']}"
    if a == "draft-drop":
        d = reply.drop(con, i)
        return "Dropped" + (" (the draft stays in your Gmail)" if d["gmail"] else "")
    if a == "group":
        return f"Moved: {ga.regroup(con, i, s('group') or '')['about']}"
    if a == "incoming-done":
        x = _row(con, "incoming", i)
        con.execute("UPDATE incoming SET state='done' WHERE id=?", (x["id"],))
        return "Done with it"
    if a == "incoming-task":
        x = _row(con, "incoming", i)
        if x["task_id"]:
            raise ValueError(f"it is #{x['task_id']} already")
        t = make_task(con, f"{x['about']} (asked by {x['who']})\n\nFrom {x['place']}: {x['link'] or ''}", x["side"])
        con.execute("UPDATE incoming SET state='done', task_id=? WHERE id=?", (t, x["id"]))
        return f"#{t} added: a plan is written, and waits for your yes"
    if a in ("opening-take", "opening-focus", "opening-drop"):
        o = _row(con, "openings", i)
        if a == "opening-drop":
            con.execute("UPDATE openings SET state='dropped' WHERE id=?", (o["id"],))
            return "Dropped: it won't come back"
        if o["state"] == "taken":
            raise ValueError("taken already")
        if a == "opening-focus":
            focus.choose(con, text=o["what"], side=o["side"], ref=f"O{o['id']}")
            out = "In this week's focus"
        else:
            out = f"#{make_task(con, o['what'] + chr(10) + chr(10) + 'First step: ' + o['step'] + chr(10) + (o['link'] or ''), o['side'])} added: a plan is written, and waits for your yes"
        con.execute("UPDATE openings SET state='taken' WHERE id=?", (o["id"],))
        return out
    if a == "focus-pick":
        focus.choose(con, [int(x) for x in (b.get("ids") or [i])])
        return "Picked for this week"
    if a == "focus-add":
        focus.choose(con, text=s("text") or "", side=s("side") or wall.PERSONAL)
        return "Added to this week"
    if a in ("focus-reached", "focus-drop"):
        focus.mark(con, int(re.sub(r"\D", "", str(i)) or 0), "reached" if a == "focus-reached" else "dropped")
        return "Reached" if a == "focus-reached" else "Dropped from this week"
    if a == "goal":
        return focus.answer(con, s("list") or "", b.get("n"), s("what") or "", s("day")).capitalize()
    if a == "side":
        kind, ref = s("kind") or "", str(b.get("ref") or "")
        if kind == "goal" and not any(g["ref"] == ref for g in focus.goals(con) + focus.aside(con)):
            raise ValueError(f"no open goal {ref}")
        wall.put(con, kind, ref, s("side") or "")
        return f"{kind.capitalize()} {ref} is {s('side')}"
    if a == "meeting":
        k = meet.set_known(con, s("title") or "", s("at"), s("size"), b.get("yes") is not False, s("days"))
        return f"{k['title']}: " + (f"counted in at {k['hhmm'] or 'its time on the calendar'}" + (f", brief: {k['size']}" if k["size"] else "") if k["state"] == "yes" else "left out")
    if a == "lead":
        x = meet.set_lead(con, s("name") or "", s("meeting"), b.get("people") if isinstance(b.get("people"), list) else None)
        return f"You lead {x['name']}: " + (", ".join(x["people"]) or "nobody named yet") + (f"; its meeting: {x['meeting']}" if x["meeting"] else "")
    if a == "lead-rm":
        if not con.execute("DELETE FROM leads WHERE name=? COLLATE NOCASE", (s("name") or "",)).rowcount:
            raise ValueError("no such project")
        return "Removed"
    if a == "profile":
        text = com._flat(s("text"))
        if not text:
            raise ValueError("write what you do first: an empty box changes nothing")
        opq.kv_set(con, "cos_profile", opq._cut(text, 2000))
        return "Saved: openings are judged by this"
    if a == "block-rm":
        return focus.rm_block(con).capitalize()
    raise ValueError(f"no action {a!r}")


# ── shown ─────────────────────────────────────────────────────────────────────────────────────

def _draft(d: dict) -> dict:
    return {k: d[k] for k in ("id", "kind", "ref", "via", "who", "link", "side", "text", "about", "missing", "careful", "promise", "state", "at")}


def view(con, open_: bool = False) -> dict:
    """The page. Without open_, personal things come as one line of counts and are not in the answer at all."""
    place, folded = "open" if open_ else "page", []

    def side(items, key=lambda x: x):
        shown, _ = wall.fold(items, place)
        folded.extend(x for x in items if x not in shown)
        return shown
    ts = opq.now()
    words = lambda x: {**{k: x[k] for k in ("id", "dir", "who", "what", "due", "side", "state", "source", "link", "noted", "unsure", "done_hint", "late", "due_today", "chased", "said_at")},  # noqa: E731
                       "words": com.words(x), "quote": opq.mask(x["quote"]) if x["quote"] else None, "decide": reply.chase_due(x, ts) == "decide"}
    f = focus.view(con, ts)
    last = brief.get(con)
    briefs = None
    if last:
        briefs = {"kind": last["kind"], "day": last["day"], "at": last["at"], "sections": [{"head": s["head"], "items": [
            {**x, "quote": brief._quote(con, x["ref"]) if x.get("quote") else None} for x in wall.fold(s["items"], place)[0]]} for s in last["sections"]]}
        briefs["sections"] = [s for s in briefs["sections"] if s["items"]]
    out = {"on": ga.on(), "times": [prep.setting("COS_MORNING"), prep.setting("COS_EVENING")], "brief": briefs,
           "commitments": [words(x) for x in side(com.rows(con))], "nobodys": [words(x) for x in side(com.nobodys(con, ts))],
           "drafts": [_draft(d) for d in side(reply.rows(con))],
           "incoming": side([dict(r) for r in con.execute("SELECT id, source, who, place, link, about, grp, side, at FROM incoming WHERE state='open' AND at>? ORDER BY at DESC LIMIT 200", (ts - 7 * 86400,))]),
           "openings": side([dict(r) for r in con.execute("SELECT id, kind, what, why, step, link, also, place, side, score, state, at FROM openings WHERE state IN ('new','shown') AND at>? ORDER BY kind='pattern' DESC, score DESC, at DESC LIMIT 12", (ts - 14 * 86400,))]),
           "focus": {**f, "chosen": side(f["chosen"]), "proposed": side(f["proposed"])},
           "goals": side([{k: g[k] for k in ("list", "n", "ref", "text", "due", "side", "late", "stalled")} for g in focus.goals(con, ts) + focus.aside(con)]),
           "workspaces": [{"id": w["id"], "name": w["name"], "side": wall.get(con, "workspace", w["id"])} for w in opq.workspaces(con)] if open_ else [],
           "no_side": sum(1 for w in opq.workspaces(con) if not wall.get(con, "workspace", w["id"])),
           "meetings": {"ask": meet.missing(con, ts), "leads": meet.leads(con)}, "profile": opq.kv_get(con, "cos_profile") or "",
           "limit": prep.view(con), "not_read": prep.not_read(con, ts - 86400), "errors": ga.errors(con), "score": score(con)}
    out["personal"] = wall.line(folded)
    out["open"] = open_
    return out


def status(con) -> str:
    p, v = prep.view(con), view(con)
    left = [x for x in (ga.errors(con), prep.not_read(con, opq.now() - 86400)) if x]
    setup = [x for x in ("say what you do and are good at: q cos profile \"…\"" if not v["profile"] else "", f"{v['no_side']} projects have no side, so they count as personal: q cos side" if v["no_side"] else "",
                         "nobody leads to follow: q cos lead add" if not v["meetings"]["leads"] else "", "your name isn't set (COS_ME in the settings file)" if not ga.names(prep.setting("COS_ME")) else "") if x]
    looked = float(opq.kv_get(con, "cos_looked_at") or 0)
    return "\n".join([f"chief of staff: {'on' if v['on'] else 'off'}; briefs at {v['times'][0]} and {v['times'][1]} on working days; last look " + (time.strftime("%a %H:%M", time.localtime(looked)) if looked else "never"),
                      f"  {len(v['commitments'])} work commitments open, {len(v['drafts'])} drafts, {len(v['incoming'])} messages, {len(v['openings'])} openings" + (f". {v['personal']}" if v["personal"] else ""),
                      f"  preparation: ${p['week']:.2f} of ${p['limit']:.2f} this week ({p['pct']}%), ${p['today']:.2f} of ${p['day_limit']:.2f} today, as API prices"]
                     + [f"  {score_words(v['score'])}"] + [f"  {x}" for x in left] + [f"  to set up: {x}" for x in setup])


# ── q cos ─────────────────────────────────────────────────────────────────────────────────────

USE = """q cos: the operator's chief of staff. The briefs: q brief. Commitments: q commit
  q cos                                         how it stands
  q cos drafts | show D3 | edit D3 "<text>" | ok D3 | sent D3 | drop D3 | chase C12     ok never sends: a mail is a Gmail draft, a Slack text is theirs to paste
  q cos inbox [reply|do|know|ignore] | move M4 <group> | task M4 | done M4
  q cos openings | take O2 | week O2 | drop O2
  q cos focus | pick F1 F2 | add "<text>" [--side work] | reached F1 | drop F1
  q cos goal start|move|drop <list> <n> [<day>]
  q cos side [goal <list>:<n> | task <n> | project <name>] work|personal
  q cos lead [add "<project>" [--meeting "<title>"] [--people "A, B"] | rm "<project>"]
  q cos meeting [yes|no "<title>" [--at 11:00] [--days mon-fri] [--size full|two|leader|none] | brief "<title>"]
  q cos profile ["<what the operator does and is good at>"]
  q cos score | look | past <days> | block rm"""
READS = ("status", "drafts", "show", "inbox", "openings", "focus", "goal", "side", "lead", "meeting", "profile", "score", "help")
OPTS = ("--side", "--meeting", "--people", "--at", "--days", "--size")


def _opts(argv: list[str]) -> tuple[list[str], dict]:
    pos, f, i = [], {}, 0
    while i < len(argv):
        if argv[i] in OPTS:
            if i + 1 >= len(argv):
                raise ValueError(f"{argv[i]} needs a value")
            f[argv[i][2:]] = argv[i + 1]
            i += 1
        elif argv[i].startswith("--"):
            raise ValueError(f"no option {argv[i]}\n{USE}")
        else:
            pos.append(argv[i])
        i += 1
    return pos, f


def _num(s: str) -> int:
    return int(re.sub(r"\D", "", s or "") or 0)


def main(argv: list[str], con) -> int:
    what = argv[0] if argv else "status"
    if what in ("help", "-h", "--help") or "-h" in argv or "--help" in argv:
        print(USE)
        return 0
    try:
        p, f = _opts(argv[1:])
        if what not in READS or (p and what not in ("show", "inbox")):
            com.decides(f"q cos {what}")
        print(_run(con, what, p, f))
    except prep.Full as e:
        print(f"q cos: not now: {e}")
        return 1
    except (ValueError, IndexError) as e:
        print(f"q cos: {e or USE}")
        return 1
    return 0


def _run(con, what: str, p: list[str], f: dict) -> str:
    first = p[0] if p else ""
    if what == "status":
        return status(con)
    if what in ("look", "prepare", "past"):
        try:
            if what == "past":
                n = max(1, min(10, _num(first) or 7))
                for src in ("slack", "mail"):
                    ga._save(con, src, {**ga.state(con, src), "since": opq.now() - n * 86400}, opq.now())
            if what == "prepare":
                if first == "added":
                    return f"{brief.prepare_added(con)} briefs for meetings added today"
                if first not in brief.KINDS:
                    raise ValueError("morning or evening")
                brief.prepare(con, first)
                return f"{first} brief prepared"
            out = ga.run_due(con)
            opq.kv_set(con, "cos_looked_at", opq.now())
            return "\n".join(out) or "nothing to read: no Slack key and no Google sign-in"
        finally:
            opq.kv_set(con, "cos_running", 0)
    if what == "drafts":
        ds = reply.rows(con)
        return "\n".join(f"D{d['id']} {d['kind']} to {d['who']} ({d['via']}{', ' + d['careful'] if d['careful'] else ''}{', approved' if d['state'] == 'approved' else ''}): "
                         + (opq._cut(com._flat(d["text"]), 100) if d["side"] == wall.WORK else "personal (q cos show)") for d in ds) or "no drafts"
    if what == "show":
        d = reply.get(con, first)
        return f"D{d['id']} {d['kind']} to {d['who']} ({d['via']}, {d['state']})\n\n{d['text']}\n" + (f"\nmissing: {d['missing']}" if d["missing"] else "") + (f"\nit commits you to: {d['promise']}" if d["promise"] else "") + (f"\n{d['link']}" if d["link"] else "")
    if what == "edit":
        return act(con, {"action": "draft-edit", "id": _num(first), "text": " ".join(p[1:])})
    if what in ("ok", "sent"):
        return act(con, {"action": f"draft-{what}", "id": _num(first)})
    if what == "chase":
        return act(con, {"action": "chase", "id": _num(first)})
    if what in ("drop", "take", "week", "move", "task", "done", "pick", "reached"):  # the letter says what it is
        kind = first[:1].upper()
        name = {("drop", "D"): "draft-drop", ("drop", "O"): "opening-drop", ("drop", "F"): "focus-drop", ("take", "O"): "opening-take", ("week", "O"): "opening-focus", ("move", "M"): "group", ("task", "M"): "incoming-task",
                ("done", "M"): "incoming-done", ("pick", "F"): "focus-pick", ("reached", "F"): "focus-reached"}.get((what, kind))
        if not name:
            raise ValueError(USE)
        return act(con, {"action": name, "id": _num(first), "ids": [_num(x) for x in p], "group": p[1] if len(p) > 1 else ""})
    if what == "inbox":
        if first and first not in ga.GROUPS:
            return _run(con, first, p[1:], f)
        rs = con.execute("SELECT * FROM incoming WHERE state='open' AND grp IN (%s) AND at>? ORDER BY grp='reply' DESC, grp='do' DESC, at DESC LIMIT 60" % ",".join("?" * (1 if first else 2)), (*([first] if first else ["reply", "do"]), opq.now() - 7 * 86400)).fetchall()
        shown, folded = wall.fold([dict(r) for r in rs], "chat")
        return "\n".join([f"M{r['id']} [{r['grp']}] {r['who']}, {r['place']}: {r['about']}  {r['link'] or ''}" for r in shown] + ([folded] if folded else [])) or "nothing waits"
    if what == "openings":
        if first:
            return _run(con, first, p[1:], f)
        return "\n".join(f"O{o['id']} {o['what']}\n    why you: {o['why']}\n    first step: {o['step']}\n    {o['link'] or ''}" for o in view(con)["openings"]) or "no openings"
    if what == "focus":
        if first == "add":
            return act(con, {"action": "focus-add", "text": " ".join(p[1:]), "side": f.get("side")})
        if first:
            return _run(con, first, p[1:], f)
        v = focus.view(con)
        return "\n".join([f"week of {v['week']}"] + [f"  F{x['id']} {x['text']}" + (" (reached)" if x["state"] == "reached" else "") for x in v["chosen"]] + [f"  F{x['id']} proposed: {x['text']} ({x['why']})" for x in v["proposed"]])
    if what == "goal":
        if len(p) >= 3:
            return act(con, {"action": "goal", "what": first, "list": p[1], "n": _num(p[2]), "day": " ".join(p[3:]) or None})
        return "\n".join(f"{g['ref']} [{g['side']}] {g['text']}" + (" (stands still)" if g["stalled"] else "") for g in focus.goals(con) + focus.aside(con)) or "no open goals"
    if what == "side":
        if not p:
            return "\n".join([f"project {w['name']}: {wall.get(con, 'workspace', w['id']) or 'not said (personal)'}" for w in opq.workspaces(con)] + [f"goal {g['ref']}: {wall.get(con, 'goal', g['ref']) or 'not said (personal)'}" for g in focus.goals(con)])
        kind, ref, side = p[0], " ".join(p[1:-1]), p[-1]
        if kind == "project":
            w = opq.find_workspace(con, ref)
            if not w:
                raise ValueError(f"no project {ref}")
            kind, ref = "workspace", w["id"]
        return act(con, {"action": "side", "kind": kind, "ref": str(ref).lstrip("#"), "side": side})
    if what == "lead":
        if first == "rm":
            return act(con, {"action": "lead-rm", "name": " ".join(p[1:])})
        if first == "add":
            return act(con, {"action": "lead", "name": " ".join(p[1:]), "meeting": f.get("meeting"), "people": ga.names(f["people"]) if "people" in f else None})
        return "\n".join(f"{x['name']}: {', '.join(x['people']) or 'nobody named'}" + (f" (meeting: {x['meeting']})" if x["meeting"] else "") for x in meet.leads(con)) or "no project of theirs (q cos lead add)"
    if what == "meeting":
        if first in ("yes", "no"):
            return act(con, {"action": "meeting", "title": " ".join(p[1:]), "yes": first == "yes", "at": f.get("at"), "size": f.get("size"), "days": f.get("days")})
        if first == "brief":
            m = next((m for m in meet.today(con) if meet._same_title(m["title"], " ".join(p[1:]))), None)
            if not m:
                raise ValueError("no such meeting today")
            b = meet.prepare(con, m)
            return f"{focus._hm(m['start'])} {m['title']} ({b['size']})\n" + "\n".join("- " + x["text"] + (f"\n    {x['sub']}" if x.get("sub") else "") for x in b["lines"])
        return "\n".join([f"{focus._hm(m['start'])} {m['title']}" for m in meet.today(con)] + [f"is this right? “{k['title']}” at about {k['hhmm']}: q cos meeting yes|no" for k in meet.missing(con)]) or "no meeting known for today"
    if what == "profile":
        return act(con, {"action": "profile", "text": " ".join(p)}) if p else opq.kv_get(con, "cos_profile") or "not set: openings need it"
    if what == "score":
        return score_words(score(con))
    if what == "block" and first == "rm":
        return act(con, {"action": "block-rm"})
    raise ValueError(USE)
