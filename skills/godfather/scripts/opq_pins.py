"""opq_pins.py — Pinned links (#390): the pages the operator opens often, one tap away.

A pin is a link he starred: any web address (a claude.ai artifact, a PR, a doc), a page a task made here
(/pages/<task>/<slug>/<file>) or a task itself (task:<N>, which opens that task's window). The Pins page on the desk (both
views, /#pins, `gb`, /pins), the Home strip and the phone's Pins page show them in the order he set; he can reorder,
rename and unpin. `q pin add|ls|rm|mv|rename|frequent` does the same from a terminal.

Frequent: every link he opens from the dashboard counts (link_opens, kept on this computer only). A link opened three
times or more that is not pinned is offered as a suggestion, ranked by opens; nothing is pinned until he says so, and a
suggestion he dismisses is not offered again.

A link carrying a secret (opq.mask changes it) is never pinned or counted: the pins are shown on every device.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from urllib.parse import urlsplit

import opq

SCHEMA = """
CREATE TABLE IF NOT EXISTS pins (
  id INTEGER PRIMARY KEY,
  url TEXT NOT NULL UNIQUE,
  title TEXT NOT NULL,
  kind TEXT NOT NULL,
  pos INTEGER NOT NULL,
  created_at REAL NOT NULL,
  created_by TEXT,
  opens INTEGER NOT NULL DEFAULT 0,
  last_opened REAL
);
CREATE TABLE IF NOT EXISTS link_opens (
  url TEXT PRIMARY KEY,
  title TEXT,
  n INTEGER NOT NULL DEFAULT 0,
  first_at REAL,
  last_at REAL,
  dismissed INTEGER NOT NULL DEFAULT 0
);
"""
MIN_OPENS = 3  # opens before a link is offered as frequent
MAX_PINS = 60
MAX_SUGGEST = 5
TITLE_MAX = 80
KINDS = ("artifact", "pr", "page", "task", "link")
_PAGE = re.compile(r"^/pages/(\d+)/([a-z0-9][a-z0-9-]{0,59})/([^?#\s]+)$")
_PAGE_REF = re.compile(r"^page:(\d+)[/:]([a-z0-9][a-z0-9-]{0,59})$")
_TASK = re.compile(r"^(?:task:|#)?(\d+)$", re.I)


class Refused(ValueError):
    """Said to the operator as is."""


def kind_of(url: str) -> str:
    if url.startswith("task:"):
        return "task"
    if url.startswith("/pages/"):
        return "page"
    host = (urlsplit(url).hostname or "").lower()
    path = urlsplit(url).path
    if host.endswith("claude.ai") and "/artifact" in path:
        return "artifact"
    if host in ("github.com", "www.github.com") and "/pull/" in path:
        return "pr"
    return "link"


def label_of(url: str) -> str:
    """A title for a link nobody named: its host and the last piece of its path."""
    if url.startswith("task:"):
        return "#" + url[5:]
    s = urlsplit(url)
    last = [p for p in s.path.split("/") if p][-1:] or [""]
    host = (s.hostname or "").removeprefix("www.")
    return (host + ("/" + last[0] if last[0] else ""))[:TITLE_MAX] or url[:TITLE_MAX]


def clean_title(t) -> str:
    return re.sub(r"\s+", " ", str(t or "")).strip()[:TITLE_MAX]


def normalise(con, target: str) -> tuple[str, str, str]:
    """(url, kind, a title found for it) for what was typed: a web address, a task (#N, task:N, N), a page of a task
    (/pages/N/slug/file, page:N/slug). Refused with the reason when it is none of these or carries a secret."""
    t = (target or "").strip()
    if not t:
        raise Refused("pin what? a web address, a task (#390) or a page (/pages/390/mockup/index.html)")
    m = _TASK.match(t)
    if m:
        row = con.execute("SELECT id, title FROM tasks WHERE id=?", (int(m.group(1)),)).fetchone()
        if not row:
            raise Refused(f"no task #{m.group(1)}")
        return f"task:{row['id']}", "task", f"#{row['id']} {row['title']}"
    m = _PAGE_REF.match(t)
    if m:
        import opq_pages
        p = next((x for x in opq_pages.task_pages(con, m.group(1)) if x["slug"] == m.group(2)), None)
        if not p:
            raise Refused(f"task #{m.group(1)} has no page called {m.group(2)}")
        t = opq_pages.page_url(m.group(1), p)
    m = _PAGE.match(t)
    if m:
        import opq_pages
        p = next((x for x in opq_pages.task_pages(con, m.group(1)) if x["slug"] == m.group(2)), None)
        return t, "page", (p["title"] if p else m.group(2))
    s = urlsplit(t)
    if s.scheme not in ("http", "https") or not s.hostname:
        raise Refused("only web addresses (http, https), tasks (#N) and pages of a task (/pages/N/slug/file) can be pinned")
    if opq.mask(t) != t:
        raise Refused("that address carries a secret (a key or a token): it would show on every device, so it is not pinned")
    found = con.execute("SELECT title FROM artifacts WHERE url=? AND title IS NOT NULL ORDER BY id DESC LIMIT 1", (t,)).fetchone()
    return t, kind_of(t), (found["title"] if found else "")


def _view(r) -> dict:
    return {"id": r["id"], "url": r["url"], "title": r["title"], "kind": r["kind"], "pos": r["pos"], "opens": r["opens"],
            "last_opened": r["last_opened"], "created_at": r["created_at"]}


def ls(con) -> list[dict]:
    return [_view(r) for r in con.execute("SELECT * FROM pins ORDER BY pos, id")]


def find(con, ref):
    """A pin by its number, its address or (when only one matches) the words of its title."""
    s = str(ref).strip()
    r = None
    if s.lstrip("#").isdigit():
        r = con.execute("SELECT * FROM pins WHERE id=?", (int(s.lstrip("#")),)).fetchone()
    if not r:
        r = con.execute("SELECT * FROM pins WHERE url=?", (s,)).fetchone()
    if not r and s:
        hits = con.execute("SELECT * FROM pins WHERE lower(title) LIKE ? ORDER BY pos", (f"%{s.lower()}%",)).fetchall()
        if len(hits) > 1:
            raise Refused(f"{len(hits)} pins match {s!r}: " + ", ".join(f"{h['id']} {h['title']}" for h in hits[:5]))
        r = hits[0] if hits else None
    if not r:
        raise Refused(f"no pin {s!r} (q pin ls)")
    return r


def _renumber(con) -> None:
    for i, r in enumerate(con.execute("SELECT id FROM pins ORDER BY pos, id").fetchall()):
        con.execute("UPDATE pins SET pos=? WHERE id=?", (i, r["id"]))


def add(con, target: str, title: str | None = None, who: str | None = None, top: bool = False) -> tuple[dict, bool]:
    """(the pin, whether it is new). Pinning one that is pinned changes nothing, bar the title when one is given."""
    url, kind, found = normalise(con, target)
    t = clean_title(title) or clean_title(found)
    old = con.execute("SELECT * FROM pins WHERE url=?", (url,)).fetchone()
    if old:
        if t and t != old["title"] and title:
            con.execute("UPDATE pins SET title=? WHERE id=?", (t, old["id"]))
        return _view(con.execute("SELECT * FROM pins WHERE id=?", (old["id"],)).fetchone()), False
    if con.execute("SELECT count(*) FROM pins").fetchone()[0] >= MAX_PINS:
        raise Refused(f"{MAX_PINS} pins is the most: unpin one first (q pin rm)")
    if not t:  # a link opened before may have been titled by the page it was opened from
        seen = con.execute("SELECT title FROM link_opens WHERE url=?", (url,)).fetchone()
        t = clean_title(seen["title"]) if seen and seen["title"] else label_of(url)
    if top:
        con.execute("UPDATE pins SET pos=pos+1")
        pos = 0
    else:
        pos = con.execute("SELECT COALESCE(MAX(pos), -1) + 1 FROM pins").fetchone()[0]
    cur = con.execute("INSERT INTO pins(url, title, kind, pos, created_at, created_by) VALUES (?,?,?,?,?,?)",
                      (url, t, kind, pos, opq.now(), who or opq.actor()))
    con.execute("UPDATE link_opens SET dismissed=0 WHERE url=?", (url,))
    return _view(con.execute("SELECT * FROM pins WHERE id=?", (cur.lastrowid,)).fetchone()), True


def remove(con, ref) -> dict:
    r = find(con, ref)
    con.execute("DELETE FROM pins WHERE id=?", (r["id"],))
    _renumber(con)
    return _view(r)


def rename(con, ref, title: str) -> dict:
    r = find(con, ref)
    t = clean_title(title)
    if not t:
        raise Refused("rename it to what?")
    con.execute("UPDATE pins SET title=? WHERE id=?", (t, r["id"]))
    return _view(con.execute("SELECT * FROM pins WHERE id=?", (r["id"],)).fetchone())


def move(con, ref, to) -> dict:
    """to: 'up' | 'down' | 'top' | 'bottom' | a place, 1 = first."""
    r = find(con, ref)
    ids = [x["id"] for x in con.execute("SELECT id FROM pins ORDER BY pos, id")]
    i = ids.index(r["id"])
    w = str(to).strip().lower()
    if w == "up":
        j = max(0, i - 1)
    elif w == "down":
        j = min(len(ids) - 1, i + 1)
    elif w == "top":
        j = 0
    elif w == "bottom":
        j = len(ids) - 1
    elif w.isdigit() and int(w) >= 1:
        j = min(len(ids), int(w)) - 1
    else:
        raise Refused("move it up, down, top, bottom or to a place (1 is first)")
    ids.insert(j, ids.pop(i))
    for k, pid in enumerate(ids):
        con.execute("UPDATE pins SET pos=? WHERE id=?", (k, pid))
    return _view(con.execute("SELECT * FROM pins WHERE id=?", (r["id"],)).fetchone())


def record_open(con, url: str, title: str | None = None) -> bool:
    """One open of a link from the dashboard: counted for the frequent list and, if pinned, on its pin. False when the
    address is not one a pin could be (so nothing odd, or secret, is kept)."""
    u = (url or "").strip()
    if not u or len(u) > 2000:
        return False
    if u.startswith("/pages/"):
        if not _PAGE.match(u):
            return False
    elif not u.startswith("task:"):
        s = urlsplit(u)
        if s.scheme not in ("http", "https") or not s.hostname or opq.mask(u) != u:
            return False
    t, n = clean_title(title), opq.now()
    if con.execute("SELECT 1 FROM link_opens WHERE url=?", (u,)).fetchone():
        con.execute("UPDATE link_opens SET n=n+1, last_at=?, title=COALESCE(NULLIF(?, ''), title) WHERE url=?", (n, t, u))
    else:
        con.execute("INSERT INTO link_opens(url, title, n, first_at, last_at) VALUES (?,?,1,?,?)", (u, t, n, n))
    con.execute("UPDATE pins SET opens=opens+1, last_opened=? WHERE url=?", (n, u))
    return True


def dismiss(con, url: str) -> bool:
    return con.execute("UPDATE link_opens SET dismissed=1 WHERE url=?", (url,)).rowcount > 0


def suggestions(con, limit: int = MAX_SUGGEST) -> list[dict]:
    """Links opened MIN_OPENS times or more that are not pinned and were not dismissed, most opened first."""
    rows = con.execute("SELECT * FROM link_opens WHERE n>=? AND dismissed=0 AND url NOT IN (SELECT url FROM pins) "
                       "ORDER BY n DESC, last_at DESC LIMIT ?", (MIN_OPENS, limit)).fetchall()
    return [{"url": r["url"], "title": r["title"] or label_of(r["url"]), "kind": kind_of(r["url"]), "opens": r["n"], "last_opened": r["last_at"]}
            for r in rows]


def overview(con) -> dict:
    return {"pins": ls(con), "suggestions": suggestions(con), "max": MAX_PINS, "min_opens": MIN_OPENS}


def strip(con, n: int = 8) -> list[dict]:
    """The first pins, for a strip that has room for a few."""
    return [{k: p[k] for k in ("id", "url", "title", "kind")} for p in ls(con)[:n]]


HELP = """q pin: pinned links, one tap away on the dashboard (Pins page, Home strip, the phone) and /pins in a chat box
  q pin                          the pins in order (q pin ls)
  q pin add <address|#task|/pages/N/slug/file> [--title "<name>"] [--top]
  q pin rm <number|address|words of the title>
  q pin mv <number|words> up|down|top|bottom|<place>     (1 is first)
  q pin rename <number|words> "<title>"
  q pin frequent [--add N] [--dismiss N]  links opened often and not pinned; --add pins number N of the list, --dismiss hides it
  q pin ls --json
A web address, a task (#390 opens its window) or a page a task made here. Links opened from the dashboard are counted here only."""


def _line(p: dict) -> str:
    extra = f" · {p['opens']} open{'s' if p['opens'] != 1 else ''}" if p["opens"] else ""
    return f"{p['pos'] + 1:>2}. [{p['id']}] {p['title']}  {p['url']}{extra}"


def cli(con, argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog="q pin", add_help=False)
    p.add_argument("args", nargs="*")
    p.add_argument("--title"); p.add_argument("--top", action="store_true"); p.add_argument("--json", action="store_true")
    p.add_argument("--add", dest="add_n"); p.add_argument("--dismiss", dest="dismiss_n")
    p.add_argument("-h", "--help", action="store_true")
    try:
        a = p.parse_intermixed_args(argv)
    except SystemExit:
        print(HELP, file=sys.stderr)
        return 2
    args = list(a.args)
    if a.help or (args and args[0] == "help"):
        print(HELP)
        return 0
    act = args.pop(0) if args else "ls"
    act = {"list": "ls", "unpin": "rm", "remove": "rm", "delete": "rm", "pin": "add", "star": "add", "move": "mv", "title": "rename",
           "suggest": "frequent", "freq": "frequent"}.get(act, act)
    try:
        if act == "ls":
            rows = ls(con)
            if a.json:
                print(json.dumps(overview(con), default=str))
            else:
                print("\n".join(_line(r) for r in rows) or "no pins yet (q pin add <address> --title \"<name>\")")
            return 0
        if act == "add":
            if not args:
                raise Refused('q pin add <address|#task|/pages/N/slug/file> [--title "<name>"]')
            pin, new = add(con, args[0], a.title or (" ".join(args[1:]) if len(args) > 1 else None), top=a.top)
            print(("Pinned: " if new else "Already pinned: ") + _line(pin))
            return 0
        if act == "rm":
            if not args:
                raise Refused("q pin rm <number|address|words of the title>")
            print("Unpinned: " + remove(con, " ".join(args))["title"])
            return 0
        if act == "mv":
            if len(args) < 2:
                raise Refused("q pin mv <number|words> up|down|top|bottom|<place>")
            print("Moved: " + _line(move(con, " ".join(args[:-1]), args[-1])))
            return 0
        if act == "rename":
            if len(args) < 2:
                raise Refused('q pin rename <number|words> "<title>"')
            print("Renamed: " + _line(rename(con, args[0], " ".join(args[1:]))))
            return 0
        if act == "frequent":
            sg = suggestions(con)
            pick = a.add_n or a.dismiss_n
            if pick:
                if not str(pick).isdigit() or not 1 <= int(pick) <= len(sg):
                    raise Refused(f"no number {pick} in the frequent list (q pin frequent)")
                s = sg[int(pick) - 1]
                if a.add_n:
                    print("Pinned: " + _line(add(con, s["url"], s["title"])[0]))
                else:
                    dismiss(con, s["url"])
                    print("Not offered again: " + s["title"])
                return 0
            if a.json:
                print(json.dumps(sg, default=str))
            else:
                print("\n".join(f"{i}. {s['title']}  {s['url']} · {s['opens']} opens" for i, s in enumerate(sg, 1))
                      or f"nothing yet: a link opened {MIN_OPENS} times from the dashboard and not pinned shows here")
            return 0
        print(HELP, file=sys.stderr)
        return 2
    except Refused as e:
        print(f"q pin {act}: {e}", file=sys.stderr)
        return 1
