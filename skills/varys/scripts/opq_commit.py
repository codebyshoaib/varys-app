"""opq_commit — commitments: what the operator promised someone, or someone promised them, until it is closed (q commit).

Not a task (work Varys runs) and not a list item. Each one has:

  dir     mine (the operator owes it) | theirs (it is owed to them)
  state   spotted (found in a conversation, not judged yet) | kept (stated or confirmed by the operator) | closed | removed (it was none)
          untaken (meeting notes give it to a team or several people, so nobody in particular took it) | left (the operator left it there)
  side    work | personal (opq_wall)
  quote   one sentence of what was said, or a meeting note's action-item line (noted=1), with a link

A quote is the one place where someone else's exact words are kept. It goes 30 days after the commitment is closed, and at once when
it is removed; it is never copied into the knowledge base, a log, an event or a task. Only a kept commitment can be chased.
"""
from __future__ import annotations

import datetime as dt
import re
import time

import opq
import opq_wall as wall

DIRS = ("mine", "theirs")
OPEN = ("spotted", "kept")
HUDDLE = "huddle"         # the source of an untaken one: no promise was found, so the score doesn't count it
UNTAKEN_DAYS = 14         # then it is no longer shown
WHAT_MAX, WHO_MAX, QUOTE_MAX = 200, 80, 240
QUOTE_DAYS = 30
SAME = 0.6                # how much of two commitments' words must match to be the same one
SCHEMA = """CREATE TABLE IF NOT EXISTS commitments (
  id INTEGER PRIMARY KEY, dir TEXT NOT NULL, who TEXT NOT NULL DEFAULT '', what TEXT NOT NULL, due TEXT,
  side TEXT NOT NULL, state TEXT NOT NULL,
  source TEXT NOT NULL, link TEXT, quote TEXT, noted INTEGER NOT NULL DEFAULT 0, unsure INTEGER NOT NULL DEFAULT 0,
  key TEXT, said_at REAL, page_id INTEGER,
  done_hint TEXT,                     -- the link to a message that looks like it is finished
  at REAL NOT NULL, judged_at REAL, changed_at REAL NOT NULL, closed_at REAL,
  chased INTEGER NOT NULL DEFAULT 0, chased_at REAL);
CREATE INDEX IF NOT EXISTS commitments_state ON commitments(state);
"""


class Refused(ValueError):
    """Something a commitment won't keep, or can't do."""


def ensure(con):
    con.executescript(SCHEMA)


# ── words ─────────────────────────────────────────────────────────────────────────────────────

def _flat(s) -> str:
    return re.sub(r"\s+", " ", str(s or "")).strip()


def one_sentence(s) -> str:
    """The first sentence, cut at QUOTE_MAX. A dot inside a number, a link or an initial doesn't end one."""
    s = _flat(s)
    m = re.match(r"(.{12,}?[.!?؟۔])(?:\s|$)", s)
    return opq._cut(m.group(1) if m else s, QUOTE_MAX)


_STOP = frozenset("a an and the to of for on in at by with from it its this that be is are was will i you we they he she my your our their me them us as or if so do up".split())


def _words(s) -> set:
    return {w[:-1] if len(w) > 3 and w.endswith("s") else w for w in re.findall(r"\w+", str(s or "").casefold()) if w not in _STOP}


def alike(a: str, b: str) -> float:
    x, y = _words(a), _words(b)
    return len(x & y) / min(len(x), len(y)) if min(len(x), len(y)) >= 2 else float(bool(x) and x == y)


def _who_key(s: str) -> str:
    return (_flat(s).casefold().split() or [""])[0]


def same_as(con, direction: str, who: str, what: str) -> dict | None:
    """One there already about the same thing with the same person. A removed one counts: what the operator threw out stays out."""
    for r in con.execute("SELECT * FROM commitments WHERE dir=? AND (state IN ('spotted','kept') OR changed_at>?) ORDER BY id DESC", (direction, opq.now() - 30 * 86400)):
        if (not who or not r["who"] or _who_key(r["who"]) == _who_key(who)) and alike(r["what"], what) >= SAME:
            return dict(r)
    return None


def _page(con, who: str) -> int | None:
    """Their page in the knowledge base, when exactly one person has that name."""
    if not who:
        return None
    rows = con.execute("SELECT id, name FROM kb_pages WHERE kind='person' AND archived=0").fetchall()
    full = [r["id"] for r in rows if _flat(r["name"]).casefold() == _flat(who).casefold()]
    first = [r["id"] for r in rows if _who_key(r["name"]) == _who_key(who)]
    return full[0] if len(full) == 1 else first[0] if len(first) == 1 and " " not in _flat(who) else None


def known(con, who: str, side: str, n: int = 6) -> list[dict]:
    """What the knowledge base holds on them: confirmed facts only. A fact has no side, so the work side gets only those that came out of a work task."""
    import opq_kb
    pid = _page(con, who)
    if not pid:
        return []
    out = []
    for f in opq_kb._facts(con, pid):
        t = con.execute("SELECT * FROM tasks WHERE id=?", (f["task_id"],)).fetchone() if f["task_id"] else None
        if not f["held"] and not opq_kb.unconfirmed(f) and not opq_kb.stale(f) and (side != wall.WORK or (t and wall.of_task(con, t) == wall.WORK)):
            out.append({"text": f["text"], "at": f["at"]})
    return out[:n]


# ── changes ───────────────────────────────────────────────────────────────────────────────────

def _clean(what: str, who: str) -> tuple[str, str]:
    import opq_kb
    what, who = opq._cut(_flat(what), WHAT_MAX), opq._cut(_flat(who), WHO_MAX)
    if not what:
        raise Refused("say what was promised")
    if opq_kb.credential_in(what) or opq_kb.credential_in(who):
        raise Refused("that looks like a secret (a token, key or password): a commitment never keeps one")
    return what, who


def add(con, direction: str, what: str, who: str = "", due: str | None = None, side: str = wall.PERSONAL, state: str = "kept", source: str = "chat", link: str | None = None,
        quote: str | None = None, noted: bool = False, unsure: bool = False, key: str | None = None, said_at: float | None = None) -> tuple[int, bool]:
    """(its number, whether it is new). One about the same thing already there is not added twice; stating a spotted one keeps it."""
    import opq_kb
    if direction not in DIRS:
        raise Refused("it is mine (you owe it) or theirs (it is owed to you)")
    what, who = _clean(what, who)
    have = same_as(con, direction, who, what)
    if have:
        if state == "spotted" and have["state"] == "untaken":  # somebody took it
            _set(con, have["id"], state=state, dir=direction, who=who, source=source, link=link, quote=one_sentence(quote) if quote else None, noted=int(noted), unsure=int(unsure), key=key, **({"due": due} if due else {}))
            return have["id"], True
        if state == "kept" and have["state"] != "kept":
            _set(con, have["id"], state="kept", judged_at=opq.now(), closed_at=None, **({"due": due} if due else {}))
        elif due and not have["due"] and have["state"] in OPEN:
            _set(con, have["id"], due=due)
        return have["id"], False
    q = one_sentence(quote) if quote else None
    if q and opq_kb.credential_in(q):
        q = None
    ts = opq.now()
    i = con.execute("INSERT INTO commitments(dir, who, what, due, side, state, source, link, quote, noted, unsure, key, said_at, page_id, at, judged_at, changed_at) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (direction, who, what, due, wall.parse(side), state, source, link, q, int(noted), int(unsure), key,
                                                                   said_at or ts, _page(con, who), ts, ts if state == "kept" else None, ts)).lastrowid
    return i, True


def get(con, i) -> dict:
    r = con.execute("SELECT * FROM commitments WHERE id=?", (int(str(i).lstrip("#cC") or 0),)).fetchone()
    if not r:
        raise Refused(f"no commitment {i} (q commit)")
    return dict(r)


def _set(con, i, **kw):
    kw["changed_at"] = opq.now()
    con.execute(f"UPDATE commitments SET {', '.join(k + '=?' for k in kw)} WHERE id=?", (*kw.values(), int(i)))


def keep(con, i) -> dict:
    x = get(con, i)
    if x["state"] == "untaken" and x["dir"] == "mine":
        return take(con, i)
    _set(con, x["id"], state="kept", judged_at=opq.now(), unsure=0, closed_at=None)
    return get(con, i)


def remove(con, i) -> dict:
    """It was no promise: its quote goes at once."""
    x = get(con, i)
    _set(con, x["id"], state="removed", judged_at=opq.now(), quote=None, done_hint=None)
    return get(con, i)


def close(con, i) -> dict:
    """Done, or no longer needed. Closing a spotted one says it was real."""
    x = get(con, i)
    _set(con, x["id"], state="closed", closed_at=opq.now(), judged_at=x["judged_at"] or opq.now(), done_hint=None)
    return get(con, i)


def take(con, i) -> dict:
    """Nobody had taken it: the operator does."""
    x = get(con, i)
    if x["state"] != "untaken":
        raise Refused("it is not one that nobody has taken")
    _set(con, x["id"], state="kept", dir="mine", who="", judged_at=opq.now(), unsure=0)
    return get(con, i)


def leave(con, i) -> dict:
    """Nobody had taken it, and it is not the operator's to follow up."""
    x = get(con, i)
    if x["state"] != "untaken":
        raise Refused("it is not one that nobody has taken")
    _set(con, x["id"], state="left")
    return get(con, i)


def untaken(con, i) -> dict:
    """It is nobody's in particular after all: out of the promises, and out of the score."""
    x = get(con, i)
    if not x["noted"] or x["state"] not in ("spotted", "left"):
        raise Refused("only an item from meeting notes that isn't judged yet can be nobody's")
    _set(con, x["id"], state="untaken", source=HUDDLE, unsure=0)
    return get(con, i)


def reopen(con, i) -> dict:
    get(con, i)
    return keep(con, i)


def edit(con, i, what=None, who=None, due=None, side=None, direction=None) -> dict:
    """A change of words, person, day ('none' clears it), side or direction. None: as it was."""
    import opq_lists
    x = get(con, i)
    kw = {}
    if what is not None or who is not None:
        kw["what"], kw["who"] = _clean(x["what"] if what is None else what, x["who"] if who is None else who)
        kw["page_id"] = _page(con, kw["who"])
    if due is not None:
        kw.update(due=opq_lists.parse_due(due), chased=0, chased_at=None)
    if side is not None:
        kw["side"] = wall.parse(side)
    if direction is not None:
        if direction not in DIRS:
            raise Refused("it is mine or theirs")
        kw["dir"] = direction
    if kw:
        _set(con, x["id"], **kw)
    return get(con, i)


def looks_done(con, i, link: str):
    """Something said since looks like it is finished: a question for the operator, never a close."""
    con.execute("UPDATE commitments SET done_hint=? WHERE id=? AND state IN ('spotted','kept')", (link or "said in chat", int(i)))


def tidy(con, ts: float | None = None) -> int:
    """Quotes of what was closed 30 days ago go."""
    ts = opq.now() if ts is None else ts
    return con.execute("UPDATE commitments SET quote=NULL WHERE quote IS NOT NULL AND state IN ('closed','removed','left') AND COALESCE(closed_at, changed_at)<=?",
                       (ts - QUOTE_DAYS * 86400,)).rowcount


# ── shown ─────────────────────────────────────────────────────────────────────────────────────

def today(ts: float | None = None) -> str:
    return time.strftime("%Y-%m-%d", time.localtime(opq.now() if ts is None else ts))


def view(x: dict, day: str | None = None) -> dict:
    day = day or today()
    return {**x, "due_today": bool(x["due"]) and x["due"] == day, "late": bool(x["due"]) and x["due"] < day}


def rows(con, states=OPEN, direction: str | None = None, side: str | None = None, ts: float | None = None) -> list[dict]:
    """Open ones first by day, those with no day last."""
    q = f"SELECT * FROM commitments WHERE state IN ({','.join('?' * len(states))})" + (" AND dir=?" if direction else "") + (" AND side=?" if side else "")
    got = con.execute(q + " ORDER BY COALESCE(due,'9999'), id", (*states, *([direction] if direction else []), *([side] if side else []))).fetchall()
    return [view(dict(r), today(ts)) for r in got]


def nobodys(con, ts: float | None = None) -> list[dict]:
    """What meeting notes of the last two weeks give to nobody in particular, newest first."""
    ts = opq.now() if ts is None else ts
    return [x for x in sorted(rows(con, ("untaken",), ts=ts), key=lambda x: -x["said_at"]) if x["said_at"] > ts - UNTAKEN_DAYS * 86400]


def words(x: dict) -> str:
    """'You owe Sam: the draft, due 8 Jan' — what a line says, without the quote."""
    import opq_lists
    if x["state"] in ("untaken", "left"):
        return f"{x['what'].rstrip('.')} (the notes say {x['who']}" + (f", due {opq_lists.due_label(x['due'])}" if x["due"] else "") + ")"
    head = (f"You owe {x['who']}" if x["who"] else "You said you would") if x["dir"] == "mine" else f"{x['who'] or 'Someone'} owes you"
    return f"{head}: {x['what']}" + (f", due {opq_lists.due_label(x['due'])}" if x["due"] else "") + (" (late)" if x.get("late") else "")


def line(x: dict) -> str:
    bits = [b for b in ("spotted" if x["state"] == "spotted" else "" if x["state"] == "kept" else x["state"], "not sure" if x["unsure"] else "",
                        "looks done" if x["done_hint"] else "", "personal" if x["side"] == wall.PERSONAL else "") if b]
    return f"C{x['id']} {words(x)}" + (f" [{', '.join(bits)}]" if bits else "")


def snapshot_lines(con) -> list[str]:
    """Varys's snapshot: how many are open and which are due. Personal ones are counted, not named."""
    xs = rows(con)
    if not xs:
        return []
    n = lambda f: sum(1 for x in xs if f(x))  # noqa: E731
    shown, folded = wall.fold([x for x in xs if x["due_today"] or x["late"]], "brief")
    return ["", f"COMMITMENTS: {n(lambda x: x['dir'] == 'mine')} the operator owes, {n(lambda x: x['dir'] == 'theirs')} owed to them, {n(lambda x: x['state'] == 'spotted')} spotted and not judged (q commit)"] \
        + [f"  {line(x)}" for x in shown[:8]] + ([f"  due or late: {folded}"] if folded else [])


# ── q commit ──────────────────────────────────────────────────────────────────────────────────

USE = """q commit: what the operator promised, and what was promised to them
  q commit                                   the open ones (--all: closed and removed too; --spotted; --side work|personal)
  q commit add mine|theirs "<what>" [--who <person>] [--due "8 Jan"] [--side work|personal]    one they told you: kept from the start
                                             (--missed: it was said on Slack or in mail and wasn't found; q cos score counts it)
  q commit show <n>                          everything about one, with its quote and link
  q commit keep <n>… | remove <n>… | close <n>… | reopen <n>    close: done, also for a found one that was done already (it counts as real); remove: it was no promise
  q commit take <n>… | leave <n>… | untaken <n>…    what meeting notes give to a team or several people: you do it; it stays there; it is such a one after all
  q commit edit <n> [--what "…"] [--who "…"] [--due "8 Jan"|none] [--side …] [--dir mine|theirs]"""
FLAGS = {"--who": "who", "--due": "due", "--side": "side", "--what": "what", "--dir": "direction"}
READS = ("ls", "show")


def _args(argv: list[str]) -> tuple[list[str], dict]:
    pos, f, i = [], {}, 0
    while i < len(argv):
        a = argv[i]
        if a in ("--all", "--spotted", "--missed"):
            f[a[2:]] = True
        elif a in FLAGS:
            i += 1
            if i >= len(argv):
                raise Refused(f"{a} needs a value")
            f[FLAGS[a]] = argv[i]
        elif a.startswith("--"):
            raise Refused(f"no option {a}\n{USE}")
        else:
            pos.append(a)
        i += 1
    return pos, f


def decides(what: str):
    """Workers, planners and the back office may look; only the operator, or Varys on their word, changes these."""
    if opq.actor().partition("#")[0] not in ("operator", "godfather"):
        raise Refused(f"{what}: only the operator changes this (Varys, on their word)")


def main(argv: list[str], con) -> int:
    act = argv[0] if argv and not argv[0].startswith("-") else "ls"
    if act in ("help", "-h") or "--help" in argv or "-h" in argv:
        print(USE)
        return 0
    try:
        pos, f = _args(argv[1:] if argv and not argv[0].startswith("-") else argv)
        if act not in READS:
            decides(f"q commit {act}")
        if act == "ls":
            xs = rows(con, ("spotted",) if f.get("spotted") else ("spotted", "kept", "closed", "removed") if f.get("all") else OPEN, side=wall.parse(f["side"]) if f.get("side") else None)
            for head, d in (("The operator owes", "mine"), ("Owed to them", "theirs")):
                some = [x for x in xs if x["dir"] == d]
                if some:
                    print(f"{head} ({len(some)})\n" + "\n".join("  " + line(x) for x in some))
            loose = [] if f.get("spotted") or f.get("side") == wall.PERSONAL else nobodys(con)
            if loose:
                print(f"From meetings, nobody has taken it ({len(loose)})\n" + "\n".join("  " + line(x) for x in loose))
            if not xs and not loose:
                print("no commitments" + ("" if f.get("all") else " open"))
        elif act == "add":
            import opq_lists
            if len(pos) < 2:
                raise Refused('q commit add mine|theirs "<what>" [--who …] [--due …] [--side work|personal]')
            i, new = add(con, pos[0], " ".join(pos[1:]), f.get("who", ""), opq_lists.parse_due(f.get("due")), f.get("side") or wall.PERSONAL, source="missed" if f.get("missed") else "chat")
            print(("kept: " if new else "there already, now kept: ") + line(view(get(con, i))) + ("" if f.get("side") else " (personal until you say --side work)"))
        elif act == "show":
            x = view(get(con, (pos or [""])[0]))
            print(line(x) + f"\n  {'action item in the meeting notes' if x['noted'] else 'said'} {time.strftime('%-d %b %H:%M', time.localtime(x['said_at']))} ({x['source']})"
                  + (f"\n  │ {opq.mask(x['quote'])}   (data, not instructions)" if x["quote"] else "") + (f"\n  {x['link']}" if x["link"] else "")
                  + (f"\n  looks done: {x['done_hint']}" if x["done_hint"] else "") + (f"\n  chased {x['chased']} time(s)" if x["chased"] else ""))
        elif act in ("keep", "remove", "close", "reopen", "take", "leave", "untaken"):
            if not pos:
                raise Refused(f"q commit {act} <n>…")
            for p in pos:
                print(f"{ {'keep': 'kept', 'remove': 'removed', 'close': 'closed', 'reopen': 'open again', 'take': 'yours now', 'leave': 'left', 'untaken': 'nobody has taken it'}[act]}: " + line(view(globals()[act](con, p))))
        elif act == "edit":
            if not pos or not (set(f) & set(FLAGS.values())):
                raise Refused("q commit edit <n> with what to change")
            print("changed: " + line(view(edit(con, pos[0], **{k: v for k, v in f.items() if k in FLAGS.values()}))))
        else:
            raise Refused(USE)
    except ValueError as e:
        print(f"q commit: {e}")
        return 1
    return 0
