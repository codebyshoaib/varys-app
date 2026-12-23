"""opq_lists — running lists (#276): named checklists Varys keeps from the chat, off the board.

The operator, 25 Nov ~11:00: the rant items, a support sheet's issues, a daily brief's updates and a reshuffle of the
queue "need to be stored somewhere… not fully hidden, but not on the main board"; ~11:05: "make sure to remember these
tasks somewhere recorded". A list is a title and checklist items; each item says who said it, when, where (the chat,
Slack, a task) and where it stands: open, a task (#N, followed live), waiting on someone ("you" is the operator),
decided, done or dropped. Every change is a row in list_events (who, what, when): an item's history, "since you last
wrote" and the snapshot's "since you last looked" read it.

Written by: Varys from the chat (`q list …`); the operator on the dashboard's Lists page and on the phone (tick,
reopen, drop, wait, decide, add, make a task: POST /api/lists/item, recorded as the operator's); the queue itself when a
linked task finishes (the item ticks itself, "done via #N") or is dropped (back to open). Workers and planners may add
items and look; the rest is the operator's word (Varys acts on it).
Read by: Varys's snapshot (OPEN LISTS, at most SNAP_LINES lines), `q list`, the Lists page (/api/lists) and the
phone (/api/m/lists, kept offline by the service worker). Never in /api/state beyond two counts (the buttons' badge),
never on the board, the table or the lock screen.

The tables live in queue.db beside the tasks (opq.db() creates them). `q list import <file.md>` turns a Markdown
checklist file (## headings, "- [ ]" / "- [x]" lines) into lists, once.

#313: an item can sit under another (parent_id, pos: order among its siblings), three levels deep. Numbers stay flat and
never change ("tick 10" is always item 10); reads give the tree order. The parent rule (A, roll up): a parent ticks itself
when the last item under it closes and one of them is done; an item under it opening again reopens it; ticking or dropping
a parent with open work under it needs --all (all in the API).

#38, The Climb: a list can hold goals (lists.goals). Its top-level items are goals, what is under them the steps; an item
there can carry a day (due, YYYY-MM-DD: a goal's is its end date) and a step can be a milestone. Nothing else is stored:
opq_climb works out the trail, the Docket's strip and the morning line from these rows.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import opq

SCHEMA = """
CREATE TABLE IF NOT EXISTS lists (
  id INTEGER PRIMARY KEY,
  slug TEXT NOT NULL UNIQUE,
  title TEXT NOT NULL,
  about TEXT,
  archived INTEGER NOT NULL DEFAULT 0,
  created_at REAL NOT NULL, created_by TEXT,
  updated_at REAL NOT NULL,
  archived_at REAL,
  goals INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS list_items (
  id INTEGER PRIMARY KEY,
  list_id INTEGER NOT NULL,
  n INTEGER NOT NULL,
  text TEXT NOT NULL,
  detail TEXT,
  who TEXT,
  said_at REAL,
  source TEXT,
  status TEXT NOT NULL DEFAULT 'open',
  waiting_on TEXT,
  decided TEXT,
  task_id INTEGER,
  created_at REAL NOT NULL, created_by TEXT,
  updated_at REAL NOT NULL,
  closed_at REAL,
  parent_id INTEGER,
  pos INTEGER,
  due TEXT,
  milestone INTEGER NOT NULL DEFAULT 0,
  UNIQUE (list_id, n)
);
CREATE INDEX IF NOT EXISTS list_items_task ON list_items(task_id);
CREATE TABLE IF NOT EXISTS list_events (
  id INTEGER PRIMARY KEY,
  list_id INTEGER NOT NULL,
  item_id INTEGER,
  at REAL NOT NULL,
  actor TEXT NOT NULL,
  action TEXT NOT NULL,
  text TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS list_events_at ON list_events(at);
CREATE INDEX IF NOT EXISTS list_events_item ON list_events(item_id);
"""

MAX_DEPTH = 2            # root = 0: three levels
STATUSES = ("open", "task", "waiting", "decided", "done", "dropped")
CLOSED = ("done", "dropped", "decided")      # off the open view; Closed on the page
TITLE_MAX = 80
TEXT_MAX = 300           # an item, one line
DETAIL_MAX = 6000        # its full text (an ISSUES line, a Slack message summarised)
WHO_MAX = 80
SNAP_LINES = 40          # the snapshot's OPEN LISTS section, at most
KEEPERS = ("worker", "planner", "publisher", "schedule", "backoffice")  # roles that may add and look, nothing else
TASK_WORDS = {"inbox": "inbox", "planning": "planning", "plan_ready": "plan ready", "ready": "up next", "running": "running",
              "parked": "waits on you", "done": "done", "dropped": "dropped"}
TOLD_KV = "lists_told_at"  # when Varys last saw the lists (a snapshot it was given, or q list): "since you last looked"


class Refused(ValueError):
    """Something a list won't keep or can't do (a secret, no such list, a closed item ticked twice is fine)."""


class OpenUnder(Refused):
    """Ticking or dropping a parent that has open work under it, without --all. .open: those items' numbers."""

    def __init__(self, msg, open_ns):
        super().__init__(msg)
        self.open = open_ns


LATER = {"list_items": {"parent_id": "INTEGER", "pos": "INTEGER", "due": "TEXT", "milestone": "INTEGER NOT NULL DEFAULT 0"},
         "lists": {"goals": "INTEGER NOT NULL DEFAULT 0"}}


def _missing(con) -> list[tuple]:
    out = []
    for table, cols in LATER.items():
        have = {r[1] for r in con.execute(f"PRAGMA table_info({table})")}
        out += [(table, c, decl) for c, decl in cols.items() if c not in have]
    return out


def _backup(con) -> Path | None:
    """The whole queue, as it is before its tables change: backups/<name>-before-<version>-<when>.db beside it, for this
    user only. Read through a connection of its own, so it is what was last committed. None: a queue in memory."""
    f = next((r[2] for r in con.execute("PRAGMA database_list") if r[1] == "main"), "")
    if not f:
        return None
    d = Path(f).parent / "backups"
    d.mkdir(mode=0o700, exist_ok=True)
    to = d / f"{Path(f).stem}-before-climb-{time.strftime('%Y%m%d-%H%M%S')}.db"
    to.touch(mode=0o600)
    src, dst = sqlite3.connect(f, timeout=30), sqlite3.connect(to)
    try:
        src.backup(dst)
    finally:
        src.close()
        dst.close()
    return to


def ensure(con):
    """A queue from before gets the later columns: #313's parent_id and pos (pos = n, so the order is what it was), #38's
    due, milestone and goals. The queue is backed up first. One process does it; others opening the queue wait for it."""
    if _missing(con):
        con.execute("BEGIN IMMEDIATE")
        try:
            todo = _missing(con)  # another process may have done it while this one waited
            if todo:
                _backup(con)
            for table, col, decl in todo:
                con.execute(f"ALTER TABLE {table} ADD COLUMN {col} {decl}")
            con.execute("COMMIT")
        except BaseException:
            con.execute("ROLLBACK")
            raise
    con.execute("UPDATE list_items SET pos=n WHERE pos IS NULL")
    con.execute("CREATE INDEX IF NOT EXISTS list_items_parent ON list_items(parent_id)")


# ── small helpers ─────────────────────────────────────────────────────────────────────────────

def now() -> float:
    return opq.now()


def _cut(s, n: int) -> str:
    s = re.sub(r"\s+", " ", str(s or "")).strip()
    return s if len(s) <= n else s[: n - 1].rstrip() + "…"


def _check(*texts):
    import opq_kb
    for t in texts:
        if t and opq_kb.credential_in(str(t)):
            raise Refused("that looks like a secret (a token, key or password): lists never keep one")


def day(ts) -> str:
    return time.strftime("%-d %b", time.localtime(ts)) if ts else ""


def when(ts) -> str:
    return time.strftime("%-d %b %H:%M", time.localtime(ts)) if ts else ""


_YOU_WORDS = re.compile(r"(?i)^(?:the\s+)?(?:operator|me|myself|you|yourself|him\s*\(the operator\))$")


def norm_who(s) -> str | None:
    """'operator + data lead' → 'you + data lead': the operator is always "you" in a list."""
    s = _cut(s, WHO_MAX).strip(" \"'")
    if not s:
        return None
    parts = [p.strip(" \"'") for p in re.split(r"\s*(?:\+|,|&|\band\b)\s*", s) if p.strip(" \"'")]
    parts = ["you" if _YOU_WORDS.match(p) else p for p in parts]
    out = []
    for p in parts:
        if p not in out:
            out.append(p)
    if "you" in out:  # you first
        out.remove("you")
        out.insert(0, "you")
    return " + ".join(out) or None


def waits_on_you(waiting_on) -> bool:
    return bool(waiting_on) and bool(re.search(r"(?i)(?:^|\+\s*)you\b", waiting_on))


_MON = {m: i for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}


def parse_when(s, year: int | None = None) -> float | None:
    """'2026-11-24 14:55', '24 Nov 14:55', '24 Nov ~14:55', 'Nov 24', '14:55' (today), an epoch. None: unreadable."""
    if s is None or s == "":
        return None
    if isinstance(s, (int, float)):
        return float(s)
    s = str(s).strip().replace("~", "")
    if re.fullmatch(r"\d{9,11}(\.\d+)?", s):
        return float(s)
    lt = time.localtime()
    y = year or lt.tm_year
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})(?:[ T](\d{1,2}):(\d{2}))?", s)
    if m:
        return time.mktime((int(m[1]), int(m[2]), int(m[3]), int(m[4] or 0), int(m[5] or 0), 0, 0, 0, -1))
    m = re.fullmatch(r"(?i)(\d{1,2})\s+([a-z]{3})[a-z]*\.?(?:\s+(\d{4}))?(?:,?\s+(\d{1,2}):(\d{2}))?", s)
    if m and m[2].lower() in _MON:
        return time.mktime((int(m[3] or y), _MON[m[2].lower()], int(m[1]), int(m[4] or 0), int(m[5] or 0), 0, 0, 0, -1))
    m = re.fullmatch(r"(?i)([a-z]{3})[a-z]*\.?\s+(\d{1,2})(?:,?\s+(\d{1,2}):(\d{2}))?", s)
    if m and m[1].lower() in _MON:
        return time.mktime((y, _MON[m[1].lower()], int(m[2]), int(m[3] or 0), int(m[4] or 0), 0, 0, 0, -1))
    m = re.fullmatch(r"(\d{1,2}):(\d{2})", s)
    if m:
        return time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, int(m[1]), int(m[2]), 0, 0, 0, -1))
    return None


DUE_HOW = "say the day as '24 Dec', '15 Jan 2027', '2026-12-24', 'today' or 'tomorrow' ('none' clears it)"


def parse_due(s, today: dt.date | None = None) -> str | None:
    """A day as YYYY-MM-DD: '24 Dec', 'Dec 24', '15 Jan 2027', '2026-12-24', 'today', 'tomorrow'; 'none' or empty: None.
    With no year it is the nearest one to come, except a day up to 30 days back, which stays in the past (it is overdue)."""
    s = re.sub(r"\s+", " ", str(s or "")).strip().lower()
    today = today or dt.date.fromtimestamp(now())
    if s in ("", "none", "off", "clear", "-"):
        return None
    if s in ("today", "tomorrow"):
        return (today + dt.timedelta(days=s == "tomorrow")).isoformat()
    try:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
            return dt.date.fromisoformat(s).isoformat()
        m = re.fullmatch(r"(\d{1,2}) ([a-z]{3})[a-z]*\.?(?:,? (\d{4}))?", s)
        d, mon, y = (m[1], m[2], m[3]) if m else (None, None, None)
        if not m:
            m = re.fullmatch(r"([a-z]{3})[a-z]*\.? (\d{1,2})(?:,? (\d{4}))?", s)
            if m:
                d, mon, y = m[2], m[1], m[3]
        if m and mon in _MON:
            out = dt.date(int(y or today.year), _MON[mon], int(d))
            if not y and out < today - dt.timedelta(days=30):
                out = dt.date(today.year + 1, out.month, out.day)
            return out.isoformat()
    except ValueError:
        pass
    raise Refused(f"{s!r} isn't a day I can read: {DUE_HOW}")


def due_label(due: str | None) -> str:
    """'24 Dec', with the year when it isn't this one."""
    if not due:
        return ""
    d = dt.date.fromisoformat(due)
    return f"{d.day} {d.strftime('%b')}" + (f" {d.year}" if d.year != dt.date.fromtimestamp(now()).year else "")


def _slugify(title: str) -> str:
    words = re.sub(r"[^a-z0-9]+", " ", (title or "").lower().replace("'", "")).split()
    out = ""
    for w in words:
        nxt = (out + "-" + w) if out else w
        if len(nxt) > 24:
            break
        out = nxt
    return out or "list"


def _unique_slug(con, base: str) -> str:
    s, i = base, 2
    while con.execute("SELECT 1 FROM lists WHERE slug=?", (s,)).fetchone():
        s, i = f"{base}-{i}", i + 1
    return s


def event(con, list_id, item_id, action: str, text: str = "", who: str | None = None, at: float | None = None):
    con.execute("INSERT INTO list_events(list_id, item_id, at, actor, action, text) VALUES (?,?,?,?,?,?)",
                (list_id, item_id, at or now(), who or opq.actor(), action, text or ""))


def actor_label(a: str | None) -> str:
    """Who made a change, in words: you, Varys, worker #12, its task."""
    a = a or ""
    if a == "operator":
        return "you"
    if a == "godfather":
        return "Varys"
    if a == "task":
        return "its task"
    if a == "kids":
        return "its sub-items"
    m = re.match(r"^(worker|planner|publisher|backoffice|schedule)#?(\d+)?$", a)
    if m:
        return {"backoffice": "the back office"}.get(m[1], m[1]) + (f" #{m[2]}" if m[2] else "")
    return a or "?"


# ── finding things ────────────────────────────────────────────────────────────────────────────

def find_list(con, key, archived: bool = True):
    """A list by its short name (slug), its title, or a unique start of either. Open lists win over archived ones."""
    k = str(key or "").strip().lower()
    if not k:
        return None
    rows = con.execute("SELECT * FROM lists ORDER BY archived, id").fetchall()
    rows = [r for r in rows if archived or not r["archived"]]
    for test in (lambda r: r["slug"] == k, lambda r: r["title"].lower() == k):
        hit = [r for r in rows if test(r)]
        if hit:
            return hit[0]
    kk = re.sub(r"[^a-z0-9]+", " ", k).strip()
    for test in (lambda r: r["slug"].startswith(k) or r["title"].lower().startswith(k),
                 lambda r: all(w in re.sub(r"[^a-z0-9]+", " ", (r["slug"] + " " + r["title"]).lower()).split() for w in kk.split())
                 if kk else False):
        hit = [r for r in rows if test(r)]
        live = [r for r in hit if not r["archived"]]
        if len(live) == 1 or (not live and len(hit) == 1):
            return (live or hit)[0]
        if len(hit) > 1:
            raise Refused(f"{key!r} could be " + ", ".join(f"{r['slug']} ({r['title']})" for r in hit[:6]) + ": say which")
    return None


def need_list(con, key):
    if hasattr(key, "keys"):  # a list row already
        return key
    r = find_list(con, key)
    if not r:
        names = [x["slug"] for x in con.execute("SELECT slug FROM lists WHERE archived=0 ORDER BY id")]
        raise Refused(f"no list {key!r}" + (f" (the lists: {', '.join(names)})" if names else " (none yet: q list new \"<title>\")"))
    return r


def get_item(con, lst, n):
    try:
        n = int(str(n).lstrip("#"))
    except ValueError:
        raise Refused(f"{n!r} isn't an item number")
    r = con.execute("SELECT * FROM list_items WHERE list_id=? AND n=?", (lst["id"], n)).fetchone()
    if not r:
        raise Refused(f"{lst['title']} has no item {n}")
    return r


def _numbers(ns) -> list[int]:
    out = []
    for x in ns:
        for p in re.split(r"[,\s]+", str(x)):
            if not p:
                continue
            m = re.fullmatch(r"#?(\d+)(?:-(\d+))?", p)
            if not m:
                raise Refused(f"{p!r} isn't an item number")
            a, b = int(m[1]), int(m[2] or m[1])
            out += list(range(a, b + 1)) if b >= a and b - a < 200 else [a]
    if not out:
        raise Refused("which item? give its number")
    return out


# ── the tree (#313) ───────────────────────────────────────────────────────────────────────────

def _kids_of(con, lst_id, parent_id):
    if parent_id is None:  # the top level
        return con.execute("SELECT * FROM list_items WHERE list_id=? AND parent_id IS NULL ORDER BY pos, n", (lst_id,)).fetchall()
    return con.execute("SELECT * FROM list_items WHERE list_id=? AND parent_id=? ORDER BY pos, n", (lst_id, parent_id)).fetchall()


def _ancestors(con, it) -> list:
    out, seen, pid = [], {it["id"]}, it["parent_id"]
    while pid and pid not in seen:
        r = con.execute("SELECT * FROM list_items WHERE id=?", (pid,)).fetchone()
        if not r:
            break
        out.append(r)
        seen.add(pid)
        pid = r["parent_id"]
    return out


def _descendants(con, it) -> list:
    """Everything under an item, in tree order."""
    out = []
    for k in _kids_of(con, it["list_id"], it["id"]):
        out.append(k)
        out += _descendants(con, k)
    return out


def _height(con, it) -> int:
    """How many levels sit below an item (0: no children)."""
    ks = _kids_of(con, it["list_id"], it["id"])
    return 1 + max(_height(con, k) for k in ks) if ks else 0


def tree(rows) -> list[dict]:
    """Rows (dicts or sqlite rows of one list) in tree order, each as a dict plus depth, parent_n and kids {closed, all}
    (its direct children). An item whose parent isn't in the rows counts as top level."""
    rows = [dict(r) for r in rows]
    by_id = {r["id"]: r for r in rows}
    kids: dict = {}
    for r in sorted(rows, key=lambda r: (r.get("pos") if r.get("pos") is not None else r["n"], r["n"])):
        pid = r.get("parent_id")
        kids.setdefault(pid if pid in by_id else None, []).append(r)
    out = []

    def walk(pid, depth):
        for r in kids.get(pid, []):
            ks = kids.get(r["id"], [])
            r["depth"] = depth
            r["parent_n"] = by_id[pid]["n"] if pid in by_id else None
            r["kids"] = {"closed": sum(1 for k in ks if k["status"] in CLOSED), "all": len(ks)}
            out.append(r)
            walk(r["id"], depth + 1)
    walk(None, 0)
    return out


def _resequence(con, lst_id, parent_id, ids):
    for i, iid in enumerate(ids, 1):
        con.execute("UPDATE list_items SET pos=? WHERE id=?", (i, iid))


def _next_pos(con, lst_id, parent_id) -> int:
    if parent_id is None:
        r = con.execute("SELECT MAX(pos) FROM list_items WHERE list_id=? AND parent_id IS NULL", (lst_id,)).fetchone()
    else:
        r = con.execute("SELECT MAX(pos) FROM list_items WHERE list_id=? AND parent_id=?", (lst_id, parent_id)).fetchone()
    return (r[0] or 0) + 1


def settle(con, parent_id, at: float | None = None):
    """The parent rule (A, roll up), from a parent upward: it ticks itself when nothing under it is open and one is done
    (its sub-items' word, 'done: all 5 under it closed'); it reopens when something under it is open again."""
    seen = set()
    while parent_id and parent_id not in seen:
        seen.add(parent_id)
        p = con.execute("SELECT * FROM list_items WHERE id=?", (parent_id,)).fetchone()
        if not p:
            return
        ks = _kids_of(con, p["list_id"], p["id"])
        if not ks:
            return
        live = [k for k in ks if k["status"] not in CLOSED]
        t = at or now()
        if p["status"] in ("done", "dropped") and live:
            con.execute("UPDATE list_items SET status='open', closed_at=NULL, task_id=NULL, updated_at=? WHERE id=?", (t, p["id"]))
            event(con, p["list_id"], p["id"], "reopen", "an item under it is open again", who="kids", at=t)
        elif p["status"] in ("open", "waiting") and not live and any(k["status"] == "done" for k in ks):
            con.execute("UPDATE list_items SET status='done', closed_at=?, updated_at=? WHERE id=?", (t, t, p["id"]))
            event(con, p["list_id"], p["id"], "done", f"done: all {len(ks)} under it closed", who="kids", at=t)
        else:
            return
        _touch(con, p["list_id"])
        parent_id = p["parent_id"]


# ── the live link to a task ───────────────────────────────────────────────────────────────────

def sync(con) -> int:
    """A linked item follows its task: done → the item ticks itself ("done via #N"); dropped → back to open. Run before
    every read, so nobody sees an item behind its task. Returns how many changed."""
    n = 0
    parents = []
    for r in con.execute("SELECT i.id, i.list_id, i.task_id, i.parent_id, t.status AS ts, t.finished_at AS tf, t.updated_at AS tu FROM list_items i "
                         "JOIN tasks t ON t.id=i.task_id WHERE i.status='task' AND t.status IN ('done','dropped')").fetchall():
        at = r["tf"] or r["tu"] or now()
        # only the reader whose UPDATE takes it writes the event (the dashboard and q may sync at the same moment)
        if r["ts"] == "done":
            if con.execute("UPDATE list_items SET status='done', closed_at=?, updated_at=? WHERE id=? AND status='task' AND task_id=?",
                           (at, now(), r["id"], r["task_id"])).rowcount:
                event(con, r["list_id"], r["id"], "done", f"done via #{r['task_id']}", who="task", at=at)
                parents.append((r["parent_id"], at))
                n += 1
        elif con.execute("UPDATE list_items SET status='open', task_id=NULL, updated_at=? WHERE id=? AND status='task' AND task_id=?",
                         (now(), r["id"], r["task_id"])).rowcount:
            event(con, r["list_id"], r["id"], "reopen", f"#{r['task_id']} was dropped: back to open", who="task", at=at)
            parents.append((r["parent_id"], at))
            n += 1
    for pid, at in parents:  # #313: an item that ticked itself rolls up too
        if pid:
            settle(con, pid, at)
    return n


# ── changing things ───────────────────────────────────────────────────────────────────────────

def _touch(con, list_id):
    con.execute("UPDATE lists SET updated_at=? WHERE id=?", (now(), list_id))


def new_list(con, title: str, about: str | None = None, slug: str | None = None, who: str | None = None, goals: bool = False) -> dict:
    title = _cut(title, TITLE_MAX)
    if not title:
        raise Refused("a list needs a title")
    _check(title, about)
    if slug:
        slug = _slugify(slug)
        if con.execute("SELECT 1 FROM lists WHERE slug=?", (slug,)).fetchone():
            raise Refused(f"there is already a list called {slug!r}")
    else:
        slug = _unique_slug(con, _slugify(title))
    t = now()
    cur = con.execute("INSERT INTO lists(slug, title, about, created_at, created_by, updated_at, goals) VALUES (?,?,?,?,?,?,?)",
                      (slug, title, _cut(about, 400) or None, t, who or opq.actor(), t, int(goals)))
    event(con, cur.lastrowid, None, "new", title, who=who)
    return dict(con.execute("SELECT * FROM lists WHERE id=?", (cur.lastrowid,)).fetchone())


def add_item(con, key, text: str, who: str | None = None, said_at=None, source: str | None = None, detail: str | None = None,
             actor: str | None = None, n: int | None = None, status: str = "open", waiting_on: str | None = None,
             task_id: int | None = None, decided: str | None = None, note: str = "", at: float | None = None,
             under=None, roll: bool = True, due=None, milestone: bool = False) -> dict:
    """One item on a list. who: who said it ("you" = the operator, the default from the chat); said_at: when they said it;
    source: where (chat, slack, a task, a link); due (a day) and milestone: on a list of goals only (#38)."""
    lst = need_list(con, key)
    text = _cut(text, TEXT_MAX)
    if not text:
        raise Refused("nothing to add")
    _check(text, detail, who, source)
    if status not in STATUSES:
        raise Refused(f"status is one of {', '.join(STATUSES)}")
    if n is None or con.execute("SELECT 1 FROM list_items WHERE list_id=? AND n=?", (lst["id"], n)).fetchone():
        n = (con.execute("SELECT MAX(n) FROM list_items WHERE list_id=?", (lst["id"],)).fetchone()[0] or 0) + 1
    parent = None
    if under not in (None, ""):
        parent = get_item(con, lst, under)
        if len(_ancestors(con, parent)) >= MAX_DEPTH:
            raise Refused(f"item {parent['n']} is already on the third level: lists go three levels deep")
    due = parse_due(due)
    if due or milestone:
        _need_goals(lst)
    if milestone:
        _need_step(parent, None)
    t = at or now()
    sa = parse_when(said_at) if said_at not in (None, "") else None
    if said_at not in (None, "") and sa is None:
        raise Refused(f"--said-at {said_at!r}: say it as '24 Nov 14:55', '2026-11-24 14:55' or '14:55'")
    cur = con.execute(
        "INSERT INTO list_items(list_id, n, text, detail, who, said_at, source, status, waiting_on, decided, task_id, created_at, created_by,"
        " updated_at, closed_at, parent_id, pos, due, milestone) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (lst["id"], n, text, (str(detail).strip()[:DETAIL_MAX] or None) if detail else None, norm_who(who), sa, _cut(source, 120) or None,
         status, norm_who(waiting_on) if status == "waiting" else None, _cut(decided, 300) or None if status == "decided" else None,
         task_id if status == "task" else None, t, actor or opq.actor(), t, t if status in CLOSED else None,
         parent["id"] if parent else None, _next_pos(con, lst["id"], parent["id"] if parent else None), due, int(bool(milestone))))
    event(con, lst["id"], cur.lastrowid, "add", note or text, who=actor, at=t)
    _touch(con, lst["id"])
    if parent and roll:  # (an import adds every item first, then settles)
        settle(con, parent["id"], t)
    return dict(con.execute("SELECT * FROM list_items WHERE id=?", (cur.lastrowid,)).fetchone())


def _set(con, it, who, action: str, text: str = "", /, **fields) -> dict:
    fields["updated_at"] = now()
    cols = ", ".join(f"{k}=?" for k in fields)
    con.execute(f"UPDATE list_items SET {cols} WHERE id=?", (*fields.values(), it["id"]))
    event(con, it["list_id"], it["id"], action, text, who=who)
    _touch(con, it["list_id"])
    if "status" in fields and it["parent_id"]:
        settle(con, it["parent_id"])
    return dict(con.execute("SELECT * FROM list_items WHERE id=?", (it["id"],)).fetchone())


def set_status(con, key, ns, action: str, who: str | None = None, all_: bool = False) -> list[dict]:
    """tick (done), reopen (open), drop (dropped), one item or several. A parent with open work under it is refused
    unless every open item under it is named too, or all_: then they go with it (#313)."""
    lst = need_list(con, key)
    out = []
    want = {"tick": "done", "reopen": "open", "drop": "dropped"}[action]
    asked = _numbers(ns)
    for n in asked:
        it = get_item(con, lst, n)
        if want != "open":
            openn = [d for d in _descendants(con, it) if d["status"] not in CLOSED]
            if openn and not all_ and not {d["n"] for d in openn} <= set(asked):
                ns_ = [d["n"] for d in openn]
                raise OpenUnder(f"{n} has {len(ns_)} open item{'s' if len(ns_) != 1 else ''} under it "
                                f"({', '.join(str(x) for x in ns_[:12])}{'…' if len(ns_) > 12 else ''}): "
                                f"q list {action} <list> {n} --all {action}s {'them' if len(ns_) != 1 else 'it'} too", ns_)
            if openn and all_:
                for d in reversed(openn):  # the deepest first
                    _set(con, d, who, action, f"with {n}", status=want, closed_at=now())
                it = con.execute("SELECT * FROM list_items WHERE id=?", (it["id"],)).fetchone()
        if it["status"] == want:
            out.append(dict(it))
            continue
        extra = {"closed_at": now() if want in CLOSED else None}
        if want == "open":
            extra.update(waiting_on=None, decided=None)
        out.append(_set(con, it, who, action, "", status=want, **extra))
    return out


def move(con, key, n, under=None, who: str | None = None, after=None) -> dict:
    """Put an item (with what is under it) under another item of the same list, or at the top level (under None), last
    among its new siblings. Refuses an item under itself or its own sub-items, and a fourth level."""
    lst = need_list(con, key)
    it = get_item(con, lst, n)
    parent = None
    if under not in (None, ""):
        parent = get_item(con, lst, under)
        if parent["id"] == it["id"] or parent["id"] in {d["id"] for d in _descendants(con, it)}:
            raise Refused(f"item {it['n']} can't go under itself or its own sub-items")
        if len(_ancestors(con, parent)) + 1 + _height(con, it) > MAX_DEPTH:
            raise Refused(f"that would be a fourth level: lists go three levels deep (item {it['n']} has "
                          f"{_height(con, it)} level{'s' if _height(con, it) != 1 else ''} of its own under it)")
    old_pid = it["parent_id"]
    new_pid = parent["id"] if parent else None
    if old_pid == new_pid and after is None:
        return dict(it)
    if after is not None:  # right after another item at the new level (outdent)
        ids = [k["id"] for k in _kids_of(con, lst["id"], new_pid) if k["id"] != it["id"]]
        at = ids.index(after["id"]) + 1 if after["id"] in ids else len(ids)
        ids.insert(at, it["id"])
        con.execute("UPDATE list_items SET parent_id=?, updated_at=? WHERE id=?", (new_pid, now(), it["id"]))
        _resequence(con, lst["id"], new_pid, ids)
    else:
        con.execute("UPDATE list_items SET parent_id=?, pos=?, updated_at=? WHERE id=?",
                    (new_pid, _next_pos(con, lst["id"], new_pid), now(), it["id"]))
    event(con, lst["id"], it["id"], "move", f"under {parent['n']}" if parent else "to the top level", who=who)
    _touch(con, lst["id"])
    if old_pid:
        settle(con, old_pid)
    if new_pid:
        settle(con, new_pid)
    return dict(con.execute("SELECT * FROM list_items WHERE id=?", (it["id"],)).fetchone())


def indent(con, key, n, who: str | None = None) -> dict:
    """Under the item just above it (its older sibling)."""
    lst = need_list(con, key)
    it = get_item(con, lst, n)
    sib = [k for k in _kids_of(con, lst["id"], it["parent_id"]) if k["id"] != it["id"]]
    before = [k for k in sib if (k["pos"], k["n"]) < (it["pos"], it["n"])]
    if not before:
        raise Refused(f"item {it['n']} has nothing above it at its level to go under")
    return move(con, lst, it["n"], under=before[-1]["n"], who=who)


def outdent(con, key, n, who: str | None = None) -> dict:
    """Out one level, right after the item it was under."""
    lst = need_list(con, key)
    it = get_item(con, lst, n)
    if not it["parent_id"]:
        raise Refused(f"item {it['n']} is already at the top level")
    par = con.execute("SELECT * FROM list_items WHERE id=?", (it["parent_id"],)).fetchone()
    gp = con.execute("SELECT n FROM list_items WHERE id=?", (par["parent_id"],)).fetchone() if par["parent_id"] else None
    return move(con, lst, it["n"], under=gp["n"] if gp else None, who=who, after=par)


def wait(con, key, n, on: str, who: str | None = None) -> dict:
    lst = need_list(con, key)
    it = get_item(con, lst, n)
    w = norm_who(on)
    if not w:
        raise Refused("waiting on whom? (\"you\" is the operator)")
    _check(w)
    return _set(con, it, who, "wait", w, status="waiting", waiting_on=w, closed_at=None)


def decide(con, key, n, what: str, who: str | None = None) -> dict:
    lst = need_list(con, key)
    it = get_item(con, lst, n)
    what = _cut(what, 300)
    if not what:
        raise Refused("decided what? (the words)")
    _check(what)
    return _set(con, it, who, "decide", what, status="decided", decided=what, waiting_on=None, closed_at=now())


def link(con, key, n, task, who: str | None = None) -> dict:
    lst = need_list(con, key)
    it = get_item(con, lst, n)
    try:
        tid = int(str(task).lstrip("#"))
    except ValueError:
        raise Refused(f"{task!r} isn't a task number")
    t = con.execute("SELECT id, status, title FROM tasks WHERE id=?", (tid,)).fetchone()
    if not t:
        raise Refused(f"there is no task #{tid}")
    it = _set(con, it, who, "link", f"#{tid}", status="task", task_id=tid, waiting_on=None, closed_at=None)
    sync(con)  # an already finished task ticks it at once
    return dict(con.execute("SELECT * FROM list_items WHERE id=?", (it["id"],)).fetchone())


def edit(con, key, n, text: str | None = None, detail: str | None = None, who_said: str | None = None, source: str | None = None,
         said_at=None, who: str | None = None) -> dict:
    lst = need_list(con, key)
    it = get_item(con, lst, n)
    fields, said = {}, []
    if text is not None:
        fields["text"] = _cut(text, TEXT_MAX)
        if not fields["text"]:
            raise Refused("an item needs its words")
        said.append("text")
    if detail is not None:
        fields["detail"] = str(detail).strip()[:DETAIL_MAX] or None
        said.append("full text")
    if who_said is not None:
        fields["who"] = norm_who(who_said)
        said.append("who")
    if source is not None:
        fields["source"] = _cut(source, 120) or None
        said.append("source")
    if said_at is not None:
        fields["said_at"] = parse_when(said_at)
        said.append("when")
    if not fields:
        raise Refused("nothing to change (--text, --detail, --who, --source, --said-at)")
    _check(*[v for v in fields.values() if isinstance(v, str)])
    return _set(con, it, who, "edit", ", ".join(said), **fields)


# ── goals (#38, The Climb) ────────────────────────────────────────────────────────────────────

def _need_goals(lst):
    if not lst["goals"]:
        raise Refused(f"{lst['title']} is a plain list: days and milestones go on a list of goals "
                      f"(q list climb {lst['slug']} makes it one)")


def _need_step(parent, n):
    if parent is None or parent["parent_id"]:
        raise Refused(("a milestone" if n is None else f"item {n}") + " has to be a step right under a goal: the goal itself is the top")


def set_goals(con, key, on: bool = True, who: str | None = None) -> dict:
    """A list becomes a list of goals (its top-level items the goals, what is under them the steps), or a plain one again."""
    lst = need_list(con, key)
    con.execute("UPDATE lists SET goals=?, updated_at=? WHERE id=?", (int(on), now(), lst["id"]))
    event(con, lst["id"], None, "goals", "a list of goals" if on else "a plain list", who=who)
    return dict(con.execute("SELECT * FROM lists WHERE id=?", (lst["id"],)).fetchone())


def add_goal(con, text: str, due=None, key=None, **kw) -> dict:
    """A goal on the list of goals: the one named, else the first open one, else a new one called Goals."""
    if not _cut(text, TEXT_MAX):
        raise Refused("a goal needs its words")
    _check(text)
    due = parse_due(due)
    lst = need_list(con, key) if key else con.execute("SELECT * FROM lists WHERE goals=1 AND archived=0 ORDER BY id LIMIT 1").fetchone()
    if lst is None:
        lst = new_list(con, "Goals", about="Your goals. Each one is a mountain, each step under it takes you up.", who=kw.get("actor"), goals=True)
        lst = con.execute("SELECT * FROM lists WHERE id=?", (lst["id"],)).fetchone()
    _need_goals(lst)
    return add_item(con, lst, text, due=due, **kw)


def set_due(con, key, n, due, who: str | None = None) -> dict:
    """The day of a step, or a goal's end date. None, '' or 'none' clears it."""
    lst = need_list(con, key)
    it = get_item(con, lst, n)
    due = parse_due(due)
    if due:
        _need_goals(lst)
    return _set(con, it, who, "due", due_label(due) or "no date", due=due)


def set_milestone(con, key, n, on: bool = True, who: str | None = None) -> dict:
    """A step becomes a camp on the trail, or an ordinary step again."""
    lst = need_list(con, key)
    it = get_item(con, lst, n)
    if on:
        _need_goals(lst)
        _need_step(con.execute("SELECT * FROM list_items WHERE id=?", (it["parent_id"],)).fetchone() if it["parent_id"] else None, it["n"])
    return _set(con, it, who, "milestone", "" if on else "no longer", milestone=int(on))


_WAS = ("n", "status", "waiting_on", "decided", "task_id", "closed_at")


def was(con, key, n) -> list[dict]:
    """How an item, everything under it and every item above it stand now, deepest first: what undo() puts back."""
    lst = need_list(con, key)
    it = get_item(con, lst, n)
    return [{k: r[k] for k in _WAS} for r in [*reversed(_descendants(con, it)), it, *_ancestors(con, it)]]


def undo(con, key, before: list[dict], who: str | None = None) -> list[dict]:
    """Put items back as was() had them. An item that already stands so is left alone; a parent that rolled up or
    reopened meanwhile is put back too."""
    lst = need_list(con, key)
    if not isinstance(before, list) or not before or len(before) > 400:
        raise Refused("nothing to undo")
    todo = []
    for b in before:
        b = b if isinstance(b, dict) else {}
        if b.get("status") not in STATUSES:
            raise Refused("undo: that isn't how an item can stand")
        tid = b.get("task_id")
        if tid is not None and (not isinstance(tid, int) or not con.execute("SELECT 1 FROM tasks WHERE id=?", (tid,)).fetchone()):
            raise Refused(f"there is no task #{tid}")
        if b["status"] == "task" and tid is None:
            raise Refused("undo: which task?")
        todo.append((get_item(con, lst, b.get("n")), b))
    out = []
    for it, b in todo:
        it = con.execute("SELECT * FROM list_items WHERE id=?", (it["id"],)).fetchone()  # settle() may have moved it since
        if it["status"] == b["status"] and it["task_id"] == b.get("task_id"):
            continue
        st, closed = b["status"], b.get("closed_at")
        at = (float(closed) if isinstance(closed, (int, float)) and 0 < closed <= now() else now()) if st in CLOSED else None
        out.append(_set(con, it, who, "undo", f"back to {st}", status=st, waiting_on=norm_who(b.get("waiting_on")) if st == "waiting" else None,
                        decided=_cut(b.get("decided"), 300) or None if st == "decided" else None, task_id=b.get("task_id"), closed_at=at))
    sync(con)
    return out


def rename(con, key, title: str, who: str | None = None) -> dict:
    lst = need_list(con, key)
    title = _cut(title, TITLE_MAX)
    if not title:
        raise Refused("a list needs a title")
    _check(title)
    con.execute("UPDATE lists SET title=?, updated_at=? WHERE id=?", (title, now(), lst["id"]))
    event(con, lst["id"], None, "rename", f"{lst['title']} → {title}", who=who)
    return dict(con.execute("SELECT * FROM lists WHERE id=?", (lst["id"],)).fetchone())


def set_about(con, key, about: str, who: str | None = None) -> dict:
    lst = need_list(con, key)
    _check(about)
    con.execute("UPDATE lists SET about=?, updated_at=? WHERE id=?", (_cut(about, 400) or None, now(), lst["id"]))
    event(con, lst["id"], None, "about", _cut(about, 400), who=who)
    return dict(con.execute("SELECT * FROM lists WHERE id=?", (lst["id"],)).fetchone())


def archive(con, key, who: str | None = None, undo: bool = False) -> dict:
    lst = need_list(con, key)
    con.execute("UPDATE lists SET archived=?, archived_at=?, updated_at=? WHERE id=?", (0 if undo else 1, None if undo else now(), now(), lst["id"]))
    event(con, lst["id"], None, "unarchive" if undo else "archive", lst["title"], who=who)
    return dict(con.execute("SELECT * FROM lists WHERE id=?", (lst["id"],)).fetchone())


def task_text(lst, it) -> str:
    """What `q add` gets for an item made a task: its words, then where it came from."""
    who = "the operator" if it["who"] == "you" else it["who"]  # a planner reads this: "you" would be it
    said = ", ".join(x for x in (f"said by {who}" if who else "", when(it["said_at"]) if it["said_at"] else "",
                                 f"in {it['source']}" if it["source"] else "") if x)
    body = [it["text"], "", f"From the list \"{lst['title']}\", item {it['n']}" + (f" ({said})" if said else "") + "."]
    if it["due"]:
        body.append(f"Due {due_label(it['due'])}.")
    if it["detail"]:
        body += ["", it["detail"]]
    body += ["", f"When it is done the item ticks itself on the list (q list show {lst['slug']})."]
    return "\n".join(body)


def make_task(con, key, ns, priority: str | None = None, who: str | None = None, env: dict | None = None) -> list[dict]:
    """Promote items to tasks: `q add` with the item's words and "from the list X, item n" (P2 unless said), then link."""
    lst = need_list(con, key)
    prio = priority or "P2"
    if not re.fullmatch(r"(?i)P[0-4]", prio):
        raise Refused("--priority is P0 to P4")
    out = []
    for n in _numbers(ns):
        it = get_item(con, lst, n)
        if it["status"] == "task" and it["task_id"]:
            out.append({**dict(it), "made": False})
            continue
        r = subprocess.run([sys.executable, str(Path(__file__).with_name("q")), "add", "-", "--priority", prio.upper(), "--source",
                            "list"], input=task_text(lst, it), capture_output=True, text=True, timeout=60, env=env)
        m = re.search(r"#(\d+) queued", r.stdout or "")
        if r.returncode != 0 or not m:
            raise Refused(f"q add didn't take item {n}: " + _cut((r.stderr or r.stdout or "?").strip(), 200))
        tid = int(m[1])
        it = _set(con, it, who, "task", f"#{tid} ({prio.upper()})", status="task", task_id=tid, waiting_on=None, closed_at=None)
        out.append({**it, "made": True, "out": (r.stdout or "").strip().splitlines()[-1]})
    return out


# ── reading ───────────────────────────────────────────────────────────────────────────────────

def _task_of(con, tid):
    if not tid:
        return None
    t = con.execute("SELECT id, title, status FROM tasks WHERE id=?", (tid,)).fetchone()
    return {"id": t["id"], "title": t["title"], "status": t["status"], "words": TASK_WORDS.get(t["status"], t["status"])} if t else \
        {"id": tid, "title": "", "status": "gone", "words": "not in the queue"}


def label(it, task=None) -> str:
    """Where an item stands, in a few words: open · #274 running · waiting on you + data lead · decided: yes · done via #12."""
    s = it["status"]
    if s == "task":
        return f"#{it['task_id']} " + (task["words"] if task else "?")
    if s == "waiting":
        return "waiting on " + (it["waiting_on"] or "?")
    if s == "decided":
        return "decided: " + (it["decided"] or "")
    return s


def item_view(con, it, history: bool = True, meta: dict | None = None) -> dict:
    it = dict(it)
    task = _task_of(con, it["task_id"]) if it["status"] == "task" or it["task_id"] else None
    d = {k: it[k] for k in ("id", "list_id", "n", "text", "detail", "who", "said_at", "source", "status", "waiting_on", "decided",
                            "task_id", "created_at", "updated_at", "closed_at", "due")}
    d.update(task=task, label=label(it, task), you=it["status"] == "waiting" and waits_on_you(it["waiting_on"]),
             milestone=bool(it["milestone"]), closed=it["status"] in CLOSED, added_by=actor_label(it["created_by"]))
    if meta is None:  # one item on its own (the API's answer): worked out here
        ks = _kids_of(con, it["list_id"], it["id"])
        par = con.execute("SELECT n FROM list_items WHERE id=?", (it["parent_id"],)).fetchone() if it.get("parent_id") else None
        meta = {"parent_n": par["n"] if par else None, "depth": len(_ancestors(con, it)),
                "kids": {"closed": sum(1 for k in ks if k["status"] in CLOSED), "all": len(ks)}}
    d.update(parent=meta["parent_n"], depth=meta["depth"], kids=meta["kids"])
    if history:
        d["history"] = [{"at": e["at"], "who": actor_label(e["actor"]), "action": e["action"], "text": e["text"]}
                        for e in con.execute("SELECT * FROM list_events WHERE item_id=? ORDER BY at, id", (it["id"],))]
    return d


def counts(items) -> dict:
    c = {"all": len(items), "open": 0, "you": 0, "others": 0, "tasks": 0, "closed": 0, "done": 0}
    for x in items:
        s = x["status"]
        if s in CLOSED:
            c["closed"] += 1
            c["done"] += s == "done"
            continue
        c["open"] += 1
        if s == "task":
            c["tasks"] += 1
        elif s == "waiting":
            c["you" if waits_on_you(x["waiting_on"]) else "others"] += 1
    return c


def badge(con) -> dict:
    """The Lists buttons' badge, for /api/state and the phone's state: items waiting on the operator, items open."""
    try:
        r = con.execute("SELECT i.status, i.waiting_on FROM list_items i JOIN lists l ON l.id=i.list_id WHERE l.archived=0 AND "
                        "i.status NOT IN ('done','dropped','decided')").fetchall()
    except Exception:  # noqa: BLE001  (a queue from before #276, read without opq.db())
        return {"you": 0, "open": 0}
    return {"you": sum(1 for x in r if x["status"] == "waiting" and waits_on_you(x["waiting_on"])), "open": len(r)}


def lane(con, n: int = 8) -> dict:
    """#392: what the board's Lists lane draws: {top, total}. top: at most n open items, what waits on the operator first, then
    the rest that is open, then what waits on others; newest first within each group. An item linked to a task is left out (its
    cube on the board already shows it). total: how many items qualify, so the lane can say "+N more"."""
    try:
        rows = con.execute(
            "SELECT i.id, i.n, i.text, i.status, i.waiting_on, i.created_at, l.slug, l.title FROM list_items i JOIN lists l ON l.id=i.list_id "
            "WHERE l.archived=0 AND i.status NOT IN ('done','dropped','decided','task') AND i.task_id IS NULL "
            "ORDER BY i.created_at DESC, i.id DESC").fetchall()
    except Exception:  # noqa: BLE001  (a queue from before #276, read without opq.db())
        return {"top": [], "total": 0}

    def group(r) -> int:
        if r["status"] != "waiting":
            return 1
        return 0 if waits_on_you(r["waiting_on"]) else 2
    rows = sorted(rows, key=group)  # stable: newest first stays within a group
    top = [{"id": r["id"], "list": r["slug"], "title": r["title"], "n": r["n"], "text": _cut(r["text"], 90), "you": group(r) == 0,
            "wait": r["waiting_on"] if r["status"] == "waiting" else None} for r in rows[:max(0, n)]]
    return {"top": top, "total": len(rows)}


def list_summary(con, lst, items) -> dict:
    c = counts(items)
    last = max([lst["updated_at"] or 0] + [x["updated_at"] or 0 for x in items])
    return {"id": lst["id"], "slug": lst["slug"], "title": lst["title"], "about": lst["about"], "archived": bool(lst["archived"]),
            "created_at": lst["created_at"], "started": day(lst["created_at"]), "updated_at": last, "counts": c,
            "created_by": actor_label(lst["created_by"]), "goals": bool(lst["goals"])}


def overview(con, history: bool = True) -> dict:
    """Everything the Lists page and the phone draw: every list with its items (and each item's history)."""
    sync(con)
    out, you, opn = [], 0, 0
    for lst in con.execute("SELECT * FROM lists ORDER BY archived, id").fetchall():
        rows = con.execute("SELECT * FROM list_items WHERE list_id=? ORDER BY n", (lst["id"],)).fetchall()
        items = [item_view(con, r, history, meta={"parent_n": r["parent_n"], "depth": r["depth"], "kids": r["kids"]}) for r in tree(rows)]
        s = list_summary(con, lst, rows)
        s["items"] = items
        if lst["goals"]:
            import opq_climb
            s["climb"] = opq_climb.view(rows)
        if not lst["archived"]:
            you += s["counts"]["you"]
            opn += s["counts"]["open"]
        out.append(s)
    cal = None
    try:  # #346: today's and tomorrow's calendar events, read-only, above the Today list (opq_cal: no network here)
        import opq_cal
        cal = opq_cal.view(con)
    except Exception:  # noqa: BLE001
        pass
    return {"lists": out, "you": you, "open": opn, "now": now(), **({"calendar": cal} if cal and cal["on"] else {})}


# ── since ─────────────────────────────────────────────────────────────────────────────────────

def changes(con, since: float, until: float | None = None, actors=("operator", "task", "kids")) -> list[dict]:
    """What the operator (and the tasks, ticking their items) changed on the lists in a window, by list, the list changed
    last first: [{list, slug, by: {action: [n…]}, at}], each action's item numbers in order."""
    until = now() if until is None else until
    qs = ",".join("?" * len(actors))
    rows = con.execute(f"SELECT e.*, l.title, l.slug, i.n FROM list_events e JOIN lists l ON l.id=e.list_id LEFT JOIN list_items i ON i.id=e.item_id "
                       f"WHERE e.at>? AND e.at<=? AND e.actor IN ({qs}) ORDER BY e.at, e.id", (since, until, *actors)).fetchall()
    by: dict = {}
    for e in rows:
        d = by.setdefault(e["list_id"], {"list": e["title"], "slug": e["slug"], "by": {}, "at": e["at"]})
        k = ("ticked itself" if e["action"] == "done" else "reopened itself") if e["actor"] in ("task", "kids") else e["action"]
        lst = d["by"].setdefault(k, [])
        if e["n"] is not None and e["n"] not in lst:
            lst.append(e["n"])
        d["at"] = e["at"]
    return sorted(by.values(), key=lambda d: -d["at"])  # the newest first: a cut drops the oldest


VERB = {"tick": "ticked", "reopen": "reopened", "drop": "dropped", "wait": "set waiting", "decide": "decided", "add": "added",
        "task": "made a task of", "link": "linked", "edit": "edited", "move": "moved", "due": "dated", "milestone": "changed the milestone",
        "undo": "undid", "goals": "changed what it holds"}


def changes_text(ch: list[dict], n: int = 4) -> str:
    """'ticked 12, 14 on Issues from Tuesday's talk · added 3 on Follow-ups' (the operator's own words: "you …" goes first)."""
    bits = []
    for d in ch[:n]:
        acts = [f"{VERB.get(k, k)} {', '.join(str(x) for x in ns)}" if ns else VERB.get(k, k) for k, ns in d["by"].items()]
        bits.append("; ".join(acts) + f" on {_cut(d['list'], 40)}")
    return " · ".join(bits) + (f" · and {len(ch) - n} more list{'s' if len(ch) - n != 1 else ''}" if len(ch) > n else "")


def mark_told(con):
    """Varys has seen the lists now (it was handed a snapshot, or ran q list)."""
    opq.kv_set(con, TOLD_KV, now())


# ── Varys's snapshot ──────────────────────────────────────────────────────────────────────

def _join(bits: list[str], width: int) -> tuple[str, int]:
    """As many bits as fit in width, joined by ' · '; how many didn't."""
    out = ""
    for i, b in enumerate(bits):
        nxt = (out + " · " + b) if out else b
        if len(nxt) > width and out:
            return out, len(bits) - i
        out = nxt
    return out, 0


def snapshot_lines(con, cap: int = SNAP_LINES) -> list[str]:
    """OPEN LISTS, at most cap lines: what the operator changed since Varys last looked, then each open list: the items
    waiting on the operator one a line, then tasks, waiting, open, and "+N more"."""
    sync(con)
    lists = con.execute("SELECT * FROM lists WHERE archived=0 ORDER BY id").fetchall()
    if not lists:
        return ["", "OPEN LISTS: none yet. Running lists (things to remember, a rant's items, follow-ups) go here: "
                    "q list new \"<title>\", q list add <list> \"<item>\" — never NOTEBOOK or a loose file"]
    out = ["", "OPEN LISTS (q list show <list>; you keep them from the chat: add, tick, wait, decide, link, task; "
               "running lists go here, never NOTEBOOK or a loose file)"]
    told = float(opq.kv_get(con, TOLD_KV, 0) or 0)
    ch = changes(con, told) if told else []
    if ch:
        out.append("  changed since you last looked (by the operator, or \"itself\" when its task finished): " + _cut(changes_text(ch, 3), 200))
    blocks = []
    for lst in lists:
        rows = tree(con.execute("SELECT * FROM list_items WHERE list_id=?", (lst["id"],)).fetchall())
        live = [r for r in rows if r["status"] not in CLOSED]
        c = counts(rows)
        head = f"  {lst['title']} [{lst['slug']}]{' (goals)' if lst['goals'] else ''}: {c['open']} open" + (f", {c['you']} wait on the operator" if c["you"] else "") \
            + ("" if c["open"] else f" (all {c['all']} closed: archive it?)")
        subs = []  # (line, how many items it names)

        def nn(r):  # #313: "20↳19" is item 20 under 19; a parent carries [closed/all]
            return f"{r['n']}↳{r['parent_n']}" if r["parent_n"] else str(r["n"])

        def kidsmark(r):  # after the words: "Evals [2/5]"
            return f" [{r['kids']['closed']}/{r['kids']['all']}]" if r["kids"]["all"] else ""

        you = [r for r in live if r["status"] == "waiting" and waits_on_you(r["waiting_on"])]
        for r in you:
            others = re.sub(r"(?i)^you\s*\+?\s*", "", r["waiting_on"] or "")
            subs.append((f"    operator: {nn(r)} {_cut(r['text'], 90)}{kidsmark(r)}" + (f" (+ {others})" if others else ""), 1))
        # an open sub-item counts inside its parent's [c/t] and isn't listed; waiting ones and tasks still are
        groups = [("tasks", [r for r in live if r["status"] == "task"],
                   lambda r: f"{nn(r)} #{r['task_id']} {(_task_of(con, r['task_id']) or {}).get('words', '')}"),
                  ("waiting", [r for r in live if r["status"] == "waiting" and r not in you],
                   lambda r: f"{nn(r)} {_cut(r['waiting_on'], 30)}"),
                  ("open", [r for r in live if r["status"] == "open" and not r["parent_n"]],
                   lambda r: f"{r['n']} {_cut(r['text'], 44)}{kidsmark(r)}")]
        folded = sum(1 for r in live if r["status"] == "open" and r["parent_n"])
        if lst["goals"]:  # #38: one line a goal: its count, end date, next step and what is due today
            import opq_climb
            groups = [g for g in groups if g[0] != "open"]
            subs += [("    " + x, 1) for x in opq_climb.goal_lines(rows)]
        for word, rs, fmt in groups:
            if rs:
                line, more = _join([fmt(r) for r in rs], 150)
                subs.append((f"    {word}: {line}" + (f" (+{more} more)" if more else ""), len(rs) - more))
        blocks.append((len(you), lst["id"], head, subs, len(live) - folded))
    blocks.sort(key=lambda b: (-b[0], b[1]))  # the lists with something waiting on the operator get the room first
    heads = cap - len(out) - 1  # one line kept for "+N more"
    hidden = []
    if len(blocks) > heads:
        blocks, hidden = blocks[:heads - 1], blocks[heads - 1:]
    room = cap - len(out) - len(blocks) - 1
    unnamed = 0
    for _, _, head, subs, nlive in blocks:
        out.append(head)
        take = subs[:max(0, room)]
        room -= len(take)
        out += [x for x, _ in take]
        unnamed += nlive - sum(k for _, k in take)
    if hidden:
        out.append(f"  (+{len(hidden)} more open list{'s' if len(hidden) != 1 else ''}: " + ", ".join(b[2].split("[", 1)[1].split("]", 1)[0] for b in hidden[:8])
                   + (f" and {unnamed} more items" if unnamed else "") + "; q list)")
    elif unnamed:
        out.append(f"  (+{unnamed} more open item{'s' if unnamed != 1 else ''}: q list show <list>)")
    return out


# ── import: a Markdown checklist file ─────────────────────────────────────────────────────────

_H2 = re.compile(r"^##\s+(?:\d+[.)]\s*)?(.+?)\s*$")
_ITEM = re.compile(r"^\s*[-*]\s+(?:\[( |x|X)\]\s+)?(.*\S)\s*$")
_NUM = re.compile(r"^(\d{1,3})\s+(?=\S)")
_DETAIL_LINE = re.compile(r"^\s*(\d{1,3})[.)]\s+(.+?)\s*$")
_DETAIL_FILE = re.compile(r",?\s*(?:full text|details?|text)\s+in\s+(\S+?\.md)\b", re.I)
_STATUS = [  # (regex on the words after ": ", status)
    (re.compile(r"(?i)^waiting\b\s*(?:on\s+)?(.*)$"), "waiting"),
    (re.compile(r"(?i)^decision\b\s*(.*)$"), "decision"),
    (re.compile(r"(?i)^decided\b[\s:,-]*(.*)$"), "decided"),
    (re.compile(r"(?i)^(?:task\s+|in\s+)?#(\d+)\b"), "task"),
    (re.compile(r"(?i)^open\b"), "open"),
    (re.compile(r"(?i)^blocked\b"), "open"),
    (re.compile(r"(?i)^done\b"), "done"),
    (re.compile(r"(?i)^(?:dropped|closed)\b"), "dropped"),
]


def _status_of(text: str) -> tuple[str, dict]:
    """'WhatsApp visits show in portal: open (proposed task, P1)' → ('WhatsApp visits show in portal', {status: open, note}).
    The first ': ' whose words after it start with a status; else a leading '#N' (a task); else open."""
    for m in re.finditer(r":\s+", text):
        left, right = text[: m.start()].strip(), text[m.end():].strip()
        for rx, st in _STATUS:
            mm = rx.match(right)
            if not mm or not left:
                continue
            if st == "waiting":
                who = re.split(r"[(;]", mm[1] or "")[0].strip(" .\"'")
                return left, {"status": "waiting", "waiting_on": norm_who(who) or "?", "note": right}
            if st == "decision":
                return left, {"status": "waiting", "waiting_on": "you", "note": right}
            if st == "decided":
                return left, {"status": "decided", "decided": mm[1] or right, "note": right}
            if st == "task":
                if len(re.findall(r"#\d+", re.split(r"[(;]", right)[0])) != 1:
                    continue  # "Close: #196 #197 …" names several: a proposal, not a link
                return left, {"status": "task", "task_id": int(mm[1]), "note": right}
            return left, {"status": st, "note": right}
    m = re.match(r"^#(\d+)\b[:,]?\s*(.*)$", text)
    if m and m[2] and len(re.findall(r"#\d+", re.split(r"[(;]", text)[0])) == 1:
        return text, {"status": "task", "task_id": int(m[1]), "note": ""}
    return text, {"status": "open", "note": ""}


def _read_details(path: Path) -> dict[int, dict]:
    """A numbered file of full texts ('7. …(24 Nov ~16:30)'): {7: {detail, said_at}}."""
    out, year = {}, None
    m = re.search(r"(\d{4})-\d{2}-\d{2}", path.name)
    if m:
        year = int(m[1])
    for line in path.read_text(errors="replace").splitlines():
        mm = _DETAIL_LINE.match(line)
        if not mm:
            continue
        text = mm[2]
        sa = None
        w = re.search(r"\((\d{1,2}\s+[A-Z][a-z]{2})\s+~?(\d{1,2}:\d{2})[^)]*\)\s*$", text)
        if w:
            sa = parse_when(f"{w[1]} {w[2]}", year)
        out[int(mm[1])] = {"detail": text, "said_at": sa}
    return out


def parse_md(path, details: str | None = None, into: str | None = None) -> list[dict]:
    """The lists a Markdown checklist file holds: [{title, about, details_file, items: [{n, text, status, …}]}]."""
    path = Path(path).expanduser()
    lists, cur = [], None
    for raw in path.read_text(errors="replace").splitlines():
        h2 = _H2.match(raw)
        if h2:
            title = h2[1]
            df = _DETAIL_FILE.search(title)
            if df:
                title = (title[: df.start()] + title[df.end():]).strip(" ,;")
            about = ""
            pm = re.match(r"^(.{3,}?)\s*\(([^()]{13,})\)\s*$", title)
            if pm:  # a long trailing aside goes to the list's about
                title, about = pm[1], pm[2]
            cur = {"title": _cut(title, TITLE_MAX), "about": about, "details_file": df[1] if df else None, "items": [], "log": 0}
            lists.append(cur)
            continue
        if cur is None or not raw.strip() or raw.lstrip().startswith("#"):
            continue
        it = _ITEM.match(raw)
        if not it:
            cur["about"] = (cur["about"] + " " + raw.strip()).strip()
            continue
        box, text = it[1], it[2]
        indent = len(raw) - len(raw.lstrip())
        indent += 3 * raw[:indent].count("\t")  # a tab counts as four
        n = None
        nm = _NUM.match(text)
        if nm and box is not None:
            n, text = int(nm[1]), text[nm.end():]
        if box is None:  # a plain bullet: a log line or a note, not a checklist item: kept, closed
            cur["log"] += 1
            cur["items"].append({"n": n, "text": text, "status": "done", "note": "a plain line in the file (no checkbox): kept as done",
                                 "raw": raw.strip()})
            continue
        words, st = _status_of(text)
        if box.lower() == "x":
            if st["status"] != "done":
                words = text
            st = {"status": "done", "note": st.get("note") or ""}
        # #313: an indented checkbox line goes under the nearest item above it that is indented less (three levels at most)
        stack = cur.setdefault("stack", [])
        while stack and stack[-1][0] >= indent:
            stack.pop()
        parent = stack[-1][1] if stack else None
        if len(stack) > MAX_DEPTH:
            parent = stack[MAX_DEPTH - 1][1]
        cur["items"].append({"n": n, "text": words, **st, "raw": raw.strip(), "parent": parent})
        stack.append((indent, len(cur["items"]) - 1))
    # the full texts, by number
    for i, lst in enumerate(lists):
        f = None
        if details and (into is None or str(into) in (str(i + 1), lst["title"], _slugify(lst["title"]))):
            f = Path(details).expanduser()
        elif lst["details_file"]:
            f = path.with_name(lst["details_file"])
        lst["details_from"] = str(f) if f and f.exists() else None
        if f and f.exists():
            d = _read_details(f)
            for it in lst["items"]:
                if it["n"] in d:
                    it["detail"] = d[it["n"]]["detail"]
                    it["said_at"] = d[it["n"]]["said_at"]
    return lists


def import_md(con, path, who: str | None = None, dry: bool = False, details: str | None = None, into: str | None = None) -> dict:
    """Make the file's lists, once (a list whose short name exists already is refused, nothing written). Every item keeps
    its words, number and status; a status's own words ('open (proposed task, P1)') go in the item's history."""
    path = Path(path).expanduser()
    if not path.exists():
        raise Refused(f"no file {path}")
    parsed = parse_md(path, details, into)
    if not parsed:
        raise Refused(f"{path.name} has no '## ' headings: nothing to import")
    taken = [p["title"] for p in parsed if con.execute("SELECT 1 FROM lists WHERE slug=?", (_slugify(p["title"]),)).fetchone()]
    if taken and not dry:
        raise Refused("already a list called " + ", ".join(repr(t) for t in taken) + ": rename or archive it first (nothing imported)")
    report = {"file": str(path), "lists": [], "items": 0, "dry": dry}
    src = path.name
    for p in parsed:
        c: dict = {}
        for it in p["items"]:
            c[it["status"]] = c.get(it["status"], 0) + 1
        row = {"title": p["title"], "items": len(p["items"]), "by_status": c, "log_lines": p["log"],
               "sub_items": sum(1 for it in p["items"] if it.get("parent") is not None),
               "details": sum(1 for it in p["items"] if it.get("detail")), "details_from": p["details_from"]}
        report["lists"].append(row)
        report["items"] += len(p["items"])
        if dry:
            continue
        lst = new_list(con, p["title"], about=p["about"] or None, who=who)
        row["slug"] = lst["slug"]
        made: dict = {}  # item index in the file → the number it got
        for idx, it in enumerate(p["items"]):
            tid = it.get("task_id")
            st = it["status"]
            if st == "task" and not con.execute("SELECT 1 FROM tasks WHERE id=?", (tid,)).fetchone():
                st, tid = "open", None  # a task this queue doesn't have
            row_ = add_item(con, lst, it["text"], who=None, said_at=it.get("said_at"), source=src, detail=it.get("detail"), actor=who,
                            n=it.get("n"), status=st, waiting_on=it.get("waiting_on"), task_id=tid,
                            note=f"imported from {src}: {it['raw']}", under=made.get(it.get("parent")), roll=False,
                            decided=it.get("decided"))
            made[idx] = row_["n"]
    if not dry:
        for pid in {r["parent_id"] for r in con.execute("SELECT parent_id FROM list_items WHERE parent_id IS NOT NULL")}:
            settle(con, pid)  # #313: a parent whose items all came in closed ticks itself
        sync(con)
    return report


# ── words for q ───────────────────────────────────────────────────────────────────────────────

def _meta(it) -> str:
    bits = [it["who"] or "", when(it["said_at"]) if it["said_at"] else "", it["source"] or ""]
    return " · ".join(b for b in bits if b)


def overview_text(con) -> list[str]:
    v = overview(con, history=False)
    live = [x for x in v["lists"] if not x["archived"]]
    old = [x for x in v["lists"] if x["archived"]]
    if not v["lists"]:
        return ["no lists yet: q list new \"<title>\" [--about \"…\"], then q list add <list> \"<item>\""]
    out = [f"{len(live)} open list{'s' if len(live) != 1 else ''}" + (f" · {v['you']} item{'s wait' if v['you'] != 1 else ' waits'} on the operator"
                                                                      if v["you"] else "") + " (q list show <list>):"]
    w = max([len(x["slug"]) for x in live] + [4])
    for x in live:
        c = x["counts"]
        bits = [f"{c['open']} open"] + ([f"{c['you']} wait on the operator"] if c["you"] else []) + \
            ([f"{c['tasks']} task{'s' if c['tasks'] != 1 else ''}"] if c["tasks"] else []) + \
            ([f"{c['others']} waiting"] if c["others"] else []) + ([f"{c['closed']} closed"] if c["closed"] else [])
        out.append(f"  {x['slug']:<{w}}  {x['title']} — " + " · ".join(bits) + f" · started {x['started']}")
    if old:
        out.append("archived: " + " · ".join(f"{x['slug']} ({x['counts']['all']})" for x in old))
    return out


def show_text(con, key, all_: bool = False) -> list[str]:
    sync(con)
    lst = need_list(con, key)
    rows = tree(con.execute("SELECT * FROM list_items WHERE list_id=?", (lst["id"],)).fetchall())
    c = counts(rows)
    out = [f"{lst['title']} [{lst['slug']}]" + (" (goals)" if lst["goals"] else "") + (" (archived)" if lst["archived"] else "") + f" — {c['open']} open"
           + (f", {c['you']} wait on the operator" if c["you"] else "") + f", {c['closed']} closed · started {when(lst['created_at'])}"]
    if lst["about"]:
        out.append("  " + lst["about"])
    # an item shows when open, or with --all, or when something under it is open (a decided parent)
    live_ids = {r["id"] for r in rows if r["status"] not in CLOSED}
    by_id = {r["id"]: r for r in rows}
    keep = set(live_ids)
    for r in rows:
        if r["id"] in live_ids:
            pid = r["parent_id"]
            while pid in by_id and pid not in keep:
                keep.add(pid)
                pid = by_id[pid]["parent_id"]
    shown = [r for r in rows if all_ or r["id"] in keep]
    if not shown:
        out.append("  nothing open" + ("" if all_ else " (--all shows the closed ones)"))
    for r in shown:
        task = _task_of(con, r["task_id"]) if r["task_id"] else None
        m = _meta(r)
        k = r["kids"]
        out.append(f"  {r['n']:>3}  " + "    " * r["depth"] + f"{'✓' if r['status'] == 'done' else '✗' if r['status'] == 'dropped' else '·'} {r['text']}"
                   + f"  [{label(r, task)}" + (f" · {k['closed']}/{k['all']} closed" if k["all"] else "")
                   + (f" · due {due_label(r['due'])}" if r["due"] else "") + (" · milestone" if r["milestone"] else "") + "]" + (f"  ({m})" if m else ""))
        if r["detail"] and all_:
            out.append("        " + "    " * r["depth"] + _cut(r["detail"], 240))
    hidden = len(rows) - len(shown)
    if hidden:
        out.append(f"  + {hidden} closed (q list show {lst['slug']} --all)")
    return out


HELP = """q list — running lists (#276): checklists Varys keeps from the chat, off the board. (q ls lists tasks.)
  q list                                   the open lists, with counts
  q list show <list> [--all]               one list's items (--all: closed ones and full texts too)
  q list new "<title>" [--about "…"] [--slug <short>]
  q list add <list> "<item>" [--under <n>] [--who "<who said it>"] [--said-at "24 Nov 14:55"] [--source chat|slack|<link>|task:N] [--detail "…"]
                                           --under: a sub-item of item n (three levels at most; it gets the next number)
  q list tick|reopen|drop <list> <n> [<n>…] [--all]   done, open again, dropped (several at once: 3 5 7, or 3-5);
                                           a parent with open sub-items needs --all (they go with it); the last open
                                           sub-item closing ticks its parent (one done among them), reopening one reopens it
  q list move <list> <n> --under <m>|--top   an item (and what is under it) under another, or back to the top level
  q list indent|outdent <list> <n>           under the item above it / out one level, right after its old parent
  q list wait <list> <n> "<who>"           waiting on someone ("you" = the operator)
  q list decide <list> <n> "<what>"        decided, with the words
  q list link <list> <n> <task>            follows an existing task live (done → ticks itself; dropped → open)
  q list task <list> <n>… [--priority P1]  make it a task (q add, P2 unless said) and link it
  q list note <list> <n> "<what happened>"      a line in the item's history (proposed, asked, heard back)
  q list edit <list> <n> [--text …] [--detail …] [--who …] [--source …] [--said-at …]
  Goals (the Climb on the dashboard): a list of goals; what is under a goal are its steps
  q list goal "<goal>" [--due "15 Jan"]    a goal, with its end date (the first one makes the list "Goals")
  q list add <goals> "<step>" --under <goal's n> [--due "24 Dec"] [--milestone]      a step; --milestone: a camp on the trail
  q list due <goals> <n> "24 Dec"|none     a step's day, or a goal's end date
  q list milestone <goals> <n>… [--off]    a step is a milestone, or not any more
  q list climb <list> [--off]              a list you have becomes a list of goals (--off: a plain list again)
  q list rename <list> "<title>" · q list about <list> "<one line>" · q list archive|unarchive <list>
  q list import <file.md> [--dry-run] [--details <numbered.md> --into <n|title>]   a Markdown checklist file becomes lists
<list> is its short name (q list shows them), its title, or a unique start of either. --json prints the JSON."""

ACTS = ("show", "new", "add", "note", "tick", "reopen", "drop", "wait", "decide", "link", "task", "edit", "rename", "about", "archive",
        "unarchive", "import", "move", "indent", "outdent", "goal", "due", "milestone", "climb", "help")


def _who_role() -> str:
    return os.environ.get("OPQ_ROLE") or ""


def _said_day(due: str) -> str:
    """'Sun 27 Dec 2026': the whole day, so a year guessed wrong shows."""
    d = dt.date.fromisoformat(due)
    return f"{d.strftime('%a')} {d.day} {d.strftime('%b %Y')}"


def cli(con, argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog="q list", add_help=False)
    p.add_argument("args", nargs="*")
    for k in ("who", "said-at", "source", "detail", "about", "slug", "priority", "text", "details", "into", "under", "due"):
        p.add_argument(f"--{k}", dest=k.replace("-", "_"))
    p.add_argument("--top", action="store_true")
    p.add_argument("--milestone", action="store_true"); p.add_argument("--off", action="store_true")
    p.add_argument("--all", action="store_true"); p.add_argument("--dry-run", dest="dry", action="store_true")
    p.add_argument("--json", action="store_true"); p.add_argument("-h", "--help", action="store_true")
    try:
        a = p.parse_intermixed_args(argv)
    except SystemExit:
        print(HELP, file=sys.stderr)
        return 2
    args = list(a.args)
    if a.help or (args and args[0] == "help"):
        print(HELP)
        return 0
    act = args.pop(0) if args and args[0] in ACTS else ("show" if args else "")
    role = _who_role()
    if role in KEEPERS and act not in ("", "show", "add"):
        raise SystemExit(f"q list {act}: Varys keeps the lists (on the operator's word); you may add (q list add) and look")
    try:
        if not act:
            if a.json:
                print(json.dumps(overview(con, history=False), default=str))
            else:
                print("\n".join(overview_text(con)))
            if role == "godfather":
                mark_told(con)
            return 0
        if act == "show":
            if not args:
                raise Refused("q list show <list>")
            if a.json:
                v = overview(con)
                lst = need_list(con, " ".join(args))
                print(json.dumps(next(x for x in v["lists"] if x["id"] == lst["id"]), default=str))
            else:
                print("\n".join(show_text(con, " ".join(args), a.all)))
            if role == "godfather":
                mark_told(con)
            return 0
        if act == "new":
            if not args:
                raise Refused('q list new "<title>" [--about "…"] [--slug <short>]')
            lst = new_list(con, " ".join(args), about=a.about, slug=a.slug)
            print(f"New list: {lst['title']} [{lst['slug']}] (q list add {lst['slug']} \"<item>\")")
            return 0
        if act == "add":
            if len(args) < 2:
                raise Refused('q list add <list> "<item>" [--who …] [--said-at …] [--source …] [--detail …]')
            lst = need_list(con, args[0])
            src = a.source if a.source is not None else ("chat" if role in ("godfather", "") else None)
            who = a.who if a.who is not None else ("you" if role in ("godfather", "") and src == "chat" else None)
            it = add_item(con, lst, " ".join(args[1:]), who=who, said_at=a.said_at, source=src, detail=a.detail, under=a.under,
                          due=a.due, milestone=a.milestone)
            print(f"Added to {lst['title']} as {it['n']}" + (f" under {a.under}" if a.under else "")
                  + (f", due {_said_day(it['due'])}" if it["due"] else "") + (", a milestone" if it["milestone"] else "") + " (open).")
            return 0
        if act == "goal":
            if not args:
                raise Refused('q list goal "<goal>" [--due "15 Jan"]')
            mine = role in ("godfather", "")
            it = add_goal(con, " ".join(args), due=a.due, who=a.who if a.who is not None else ("you" if mine else None),
                          source=a.source if a.source is not None else ("chat" if mine else None), detail=a.detail)
            lst = con.execute("SELECT * FROM lists WHERE id=?", (it["list_id"],)).fetchone()
            print(f"Goal {it['n']} on {lst['slug']}" + (f", ends {_said_day(it['due'])}" if it["due"] else ", no end date yet")
                  + f". Its steps: q list add {lst['slug']} \"<step>\" --under {it['n']} --due \"24 Dec\"")
            return 0
        if act == "due":
            if len(args) < 3:
                raise Refused(f"q list due <list> <n> <day>: {DUE_HOW}")
            it = set_due(con, args[0], args[1], " ".join(args[2:]))
            print(f"Item {it['n']}: " + (f"due {_said_day(it['due'])}." if it["due"] else "no date."))
            return 0
        if act == "milestone":
            if len(args) < 2:
                raise Refused("q list milestone <list> <n> [<n>…] [--off]")
            ns = _numbers(args[1:])
            for n in ns:
                set_milestone(con, args[0], n, on=not a.off)
            print(f"{'No longer a milestone' if a.off else 'A milestone'}: {', '.join(map(str, ns))}.")
            return 0
        if act == "climb":
            if len(args) != 1:
                raise Refused("q list climb <list> [--off]")
            lst = set_goals(con, args[0], on=not a.off)
            print(f"{lst['title']} is a " + ("plain list again." if a.off else "list of goals: its top-level items are the goals, what is under them the steps."))
            return 0
        if act in ("tick", "reopen", "drop"):
            if len(args) < 2:
                raise Refused(f"q list {act} <list> <n> [<n>…]")
            lst = need_list(con, args[0])
            done = set_status(con, lst, args[1:], act, all_=a.all)
            word = {"tick": "Ticked", "reopen": "Reopened", "drop": "Dropped"}[act]
            print(f"{word} {', '.join(str(x['n']) for x in done)} on {lst['title']}.")
            return 0
        if act in ("move", "indent", "outdent"):
            if len(args) != 2:
                raise Refused("q list move <list> <n> --under <m>|--top" if act == "move" else f"q list {act} <list> <n>")
            if act == "move":
                if (a.under is None) == (not a.top):
                    raise Refused("q list move <list> <n> --under <m>  or  --top")
                it = move(con, args[0], args[1], under=a.under)
            else:
                it = (indent if act == "indent" else outdent)(con, args[0], args[1])
            par = con.execute("SELECT n, text FROM list_items WHERE id=?", (it["parent_id"],)).fetchone() if it["parent_id"] else None
            print(f"Moved {it['n']} " + (f"under {par['n']} ({par['text']})." if par else "to the top level."))
            return 0
        if act in ("wait", "decide"):
            if len(args) < 3:
                raise Refused(f'q list {act} <list> <n> "<' + ("who" if act == "wait" else "what was decided") + '>"')
            fn = wait if act == "wait" else decide
            it = fn(con, args[0], args[1], " ".join(args[2:]))
            print(f"Item {it['n']}: {label(it)}.")
            return 0
        if act == "link":
            if len(args) != 3:
                raise Refused("q list link <list> <n> <task>")
            it = link(con, args[0], args[1], args[2])
            print(f"Item {it['n']} follows #{args[2].lstrip('#')}: {label(it, _task_of(con, it['task_id']))}.")
            return 0
        if act == "task":
            if len(args) < 2:
                raise Refused("q list task <list> <n> [<n>…] [--priority P1]")
            lst = need_list(con, args[0])
            res = make_task(con, lst, args[1:], a.priority)
            for r in res:
                print(f"Item {r['n']}: " + (f"#{r['task_id']} queued, linked. {r.get('out', '')}" if r["made"] else f"already follows #{r['task_id']}"))
            return 0
        if act == "edit":
            if len(args) != 2:
                raise Refused("q list edit <list> <n> [--text …] [--detail …] [--who …] [--source …] [--said-at …]")
            it = edit(con, args[0], args[1], text=a.text, detail=a.detail, who_said=a.who, source=a.source, said_at=a.said_at)
            print(f"Item {it['n']} changed.")
            return 0
        if act == "note":
            if len(args) < 3:
                raise Refused('q list note <list> <n> "<what happened: proposed, asked, heard back>"')
            lst = need_list(con, args[0])
            it = get_item(con, lst, args[1])
            _check(" ".join(args[2:]))
            event(con, lst["id"], it["id"], "note", _cut(" ".join(args[2:]), 300))
            _touch(con, lst["id"])
            print(f"Noted on item {it['n']}.")
            return 0
        if act in ("rename", "about"):
            if len(args) < 2:
                raise Refused(f'q list {act} <list> "<' + ("title" if act == "rename" else "one line") + '>"')
            lst = (rename if act == "rename" else set_about)(con, args[0], " ".join(args[1:]))
            print(f"{lst['title']} [{lst['slug']}]" + (f": {lst['about']}" if act == "about" else ""))
            return 0
        if act in ("archive", "unarchive"):
            if len(args) != 1:
                raise Refused(f"q list {act} <list>")
            lst = archive(con, args[0], undo=act == "unarchive")
            print(f"{lst['title']}: " + ("archived (off the rail; q list show still finds it)" if act == "archive" else "back on the rail"))
            return 0
        if act == "import":
            if len(args) != 1:
                raise Refused("q list import <file.md> [--dry-run] [--details <file> --into <n|title>]")
            r = import_md(con, args[0], dry=a.dry, details=a.details, into=a.into)
            if a.json:
                print(json.dumps(r, default=str))
                return 0
            print(("Would import" if a.dry else "Imported") + f" {len(r['lists'])} list{'s' if len(r['lists']) != 1 else ''}, {r['items']} items from {Path(r['file']).name}:")
            for x in r["lists"]:
                st = ", ".join(f"{v} {k}" for k, v in sorted(x["by_status"].items())) + (f", {x['sub_items']} under others" if x["sub_items"] else "")
                out = f"  {x['title']}" + (f" [{x['slug']}]" if x.get("slug") else "") + f": {x['items']} items ({st})"
                if x["log_lines"]:
                    out += f"; {x['log_lines']} plain lines kept as done"
                if x["details_from"]:
                    out += f"; {x['details']} full texts from {Path(x['details_from']).name}"
                print(out)
            return 0
    except Refused as e:
        raise SystemExit(f"q list: {e}")
    print(HELP, file=sys.stderr)
    return 2
