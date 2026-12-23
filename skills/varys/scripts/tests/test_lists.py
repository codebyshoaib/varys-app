#!/usr/bin/env python3
"""#276: running lists, off the board. opq_lists keeps named checklists in queue.db (lists, list_items, list_events);
`q list` adds, ticks, waits, decides, links and promotes items; a linked item follows its task live (done → it ticks
itself, dropped → back to open); `q list import` turns a Markdown checklist file (and a numbered file of full texts) into
lists; Varys's snapshot carries OPEN LISTS (at most 40 lines, what waits on the operator first) and "since you last
looked"; "since you last wrote" counts the operator's ticks; the dashboard reads /api/lists and changes items with POST
/api/lists/item as the operator; /api/state and the phone's state carry only two counts. Every name here is made up.

Against a throwaway queue and a real dashboard on a port of its own. Run: tests/run-unit.sh lists"""
from __future__ import annotations
import os as _o, pwd as _pw, sys as _s  # #430 home guard: tests write fake logins under HOME, so never a real one
_h, _sb = _o.path.realpath(_o.environ.get("HOME") or "/nonexistent"), _o.path.realpath(_o.environ.get("SANDBOX") or "/nonexistent")
if not _o.environ.get("SANDBOX") or not (_h + "/").startswith(_sb + "/") or _h == _o.path.realpath(_pw.getpwuid(_o.getuid()).pw_dir):
    raise SystemExit("REFUSING to run %s: it writes fake logins under HOME (%s). Run it in a sandbox: tests/sandbox.sh python3 %s (or tests/run-unit.sh <name>)" % (_s.argv[0], _h, _s.argv[0]))

import json
import os
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

T = Path(tempfile.mkdtemp())
(T / "main").mkdir()
with socket.socket() as s:
    s.bind(("127.0.0.1", 0))
    PORT = s.getsockname()[1]
(T / "config").write_text(f"ACCOUNTS=main={T}/main\nGODFATHER_ACCOUNT=main\nUI_PORT={PORT}\nPRESET=engineer\n")
ENV = {**os.environ, "OPQ_DB": f"{T}/q.db", "OPQ_STATE": f"{T}/state", "OPQ_CONFIG": f"{T}/config", "OPQ_DATA": str(T), "OPQ_NO_KICK": "1"}
for k in ("OPQ_TASK", "OPQ_ROLE", "OPQ_SESSION", "OPQ_UNATTENDED"):
    ENV.pop(k, None)
os.environ.update({k: v for k, v in ENV.items() if k.startswith("OPQ_")})
for k in ("OPQ_TASK", "OPQ_ROLE", "OPQ_SESSION", "OPQ_UNATTENDED"):
    os.environ.pop(k, None)
HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
sys.argv = ["q-dispatch"]
import opq  # noqa: E402

fails = 0


def check(name, ok, got=None):
    global fails
    if ok:
        print("ok  ", name)
    else:
        fails += 1
        print(f"FAIL {name}" + (f": {got!r}"[:700] if got is not None else ""))


def q(*args, env=None, stdin=None):
    e = {**ENV, **(env or {})}
    return subprocess.run([sys.executable, str(HERE / "q"), *args], capture_output=True, text=True, env=e, input=stdin)


GF = {"OPQ_ROLE": "godfather"}

# ── an older queue gets the tables ────────────────────────────────────────────────────────────
old = sqlite3.connect(f"{T}/q.db")
old.executescript(opq.SCHEMA)
old.close()
con = opq.db()
have = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
check("opq.db() makes lists, list_items and list_events on an older queue", {"lists", "list_items", "list_events"} <= have, sorted(have))
import opq_lists as L  # noqa: E402

# ── q list: new, add, the defaults from the chat ──────────────────────────────────────────────
r = q("list", env=GF)
check("q list with no lists says how to start one", r.returncode == 0 and "no lists yet" in r.stdout, r.stdout + r.stderr)
r = q("list", "new", "Issues from Tuesday's talk", "--slug", "tuesday", "--about", "Collect first; tasks only when asked", env=GF)
check("q list new makes a list with its short name", r.returncode == 0 and "[tuesday]" in r.stdout, r.stdout + r.stderr)
r = q("list", "new", "Issues from Tuesday's talk", "--slug", "tuesday", env=GF)
check("… a second list with the same short name is refused", r.returncode != 0 and "already a list" in r.stderr, r.stderr)
r = q("list", "add", "tuesday", "Lesson-plan link only opens online", "--who", "the field lead", "--said-at", "24 Nov 14:50",
      "--source", "support sheet", "--detail", "Teachers can't open a downloaded plan offline.", env=GF)
check("q list add says the item's number", r.returncode == 0 and "as 1 (open)" in r.stdout, r.stdout + r.stderr)
for text in ("Visits booked by message should show in the portal", "Raise the photo limit", "Plan fidelity by plan quality",
             "Pilot QA before the start", "A report without scores"):
    q("list", "add", "tues", text, env=GF)  # a unique start of the short name finds it
it = dict(con.execute("SELECT * FROM list_items WHERE n=1").fetchone())
check("an item keeps who said it, when, where and its full text",
      it["who"] == "the field lead" and it["source"] == "support sheet" and it["detail"].startswith("Teachers") and
      time.strftime("%d %b %H:%M", time.localtime(it["said_at"])) == "24 Nov 14:50", it)
it2 = dict(con.execute("SELECT * FROM list_items WHERE n=2").fetchone())
check("from the chat, who is 'you' and the source 'chat' by default", it2["who"] == "you" and it2["source"] == "chat", it2)
check("… recorded as Varys's", it2["created_by"] == "godfather", it2["created_by"])
r = q("list", "add", "tuesday", "the key is " + "sk-" + "ant-api03-abcdefghijklmnopqrstuvwxyz0123", env=GF)
check("a secret is refused", r.returncode != 0 and "secret" in r.stderr, r.stderr)
r = q("list", "add", "nowhere", "x", env=GF)
check("an unknown list is refused, naming the lists there are", r.returncode != 0 and "tuesday" in r.stderr, r.stderr)

# ── statuses ──────────────────────────────────────────────────────────────────────────────────
r = q("list", "tick", "tuesday", "5", "6", env=GF)
check("q list tick takes several numbers", r.returncode == 0 and "Ticked 5, 6" in r.stdout, r.stdout + r.stderr)
r = q("list", "reopen", "tuesday", "6", env=GF)
r = q("list", "drop", "tuesday", "6", env=GF)
r = q("list", "wait", "tuesday", "4", "operator + data lead", env=GF)
check("waiting on the operator is 'you', first", r.returncode == 0 and "waiting on you + data lead" in r.stdout, r.stdout + r.stderr)
r = q("list", "decide", "tuesday", "3", "ten photos and multi-select", env=GF)
check("q list decide keeps the words", "decided: ten photos" in r.stdout, r.stdout + r.stderr)
st = {x["n"]: x["status"] for x in con.execute("SELECT n, status FROM list_items")}
check("ticked, dropped, waiting and decided as said", st == {1: "open", 2: "open", 3: "decided", 4: "waiting", 5: "done", 6: "dropped"}, st)
check("waits_on_you sees 'you + data lead' and not 'a trainer'", L.waits_on_you("you + data lead") and not L.waits_on_you("a trainer")
      and not L.waits_on_you("young lead"), None)
r = q("list", "note", "tuesday", "1", "proposed: a task, P1 (no answer yet)", env=GF)
hist = [e["action"] for e in con.execute("SELECT action FROM list_events e JOIN list_items i ON i.id=e.item_id WHERE i.n=1 ORDER BY e.id")]
check("q list note adds a line to the item's history", hist == ["add", "note"], hist)

# ── a worker may add and look, nothing else ───────────────────────────────────────────────────
W = {"OPQ_ROLE": "worker", "OPQ_TASK": "9"}
r = q("list", "tick", "tuesday", "1", env=W)
check("a worker can't tick", r.returncode != 0 and "Varys keeps the lists" in r.stderr, r.stderr)
r = q("list", "add", "tuesday", "Found while working: the sweep times out", "--source", "task:9", env=W)
check("… but can add (no 'you' for its own findings)", r.returncode == 0 and
      dict(con.execute("SELECT who, created_by FROM list_items WHERE n=7").fetchone()) == {"who": None, "created_by": "worker#9"},
      r.stdout + r.stderr)
r = q("list", "add", "tuesday", "x", env={"OPQ_ROLE": "backoffice"})
check("the back office may add too", r.returncode == 0, r.stderr)
q("list", "drop", "tuesday", "8", env=GF)

# ── #392: the board's Lists lane ──────────────────────────────────────────────────────────────
ln = L.lane(con)
check("lane(): {top, total}", set(ln) == {"top", "total"} and isinstance(ln["top"], list), ln)
_cn = sqlite3.connect(f"{T}/q.db")
_cn.row_factory = sqlite3.Row
_t0 = time.time()
q("list", "new", "Lane demo", "--slug", "lanedemo", env=GF)
_texts = ("old open", "mid open", "new open", "ask a lead", "ask you", "linked one")
for text in _texts:
    q("list", "add", "lanedemo", text, env=GF)
for i, text in enumerate(_texts):  # the writes come after the adds: an open write here would lock the queue against q
    _cn.execute("UPDATE list_items SET created_at=? WHERE text=?", (_t0 - 600 + i * 10, text))
_cn.commit()
q("list", "wait", "lanedemo", "4", "a lead", env=GF)
q("list", "wait", "lanedemo", "5", "operator", env=GF)
_cn2 = sqlite3.connect(f"{T}/q.db")  # linked to a task, without making one (the checks after this count the tasks)
_cn2.execute("UPDATE list_items SET status='task', task_id=9999 WHERE text='linked one'")
_cn2.commit()
_cn2.close()
con2 = opq.db()
ln = L.lane(con2, n=50)
mine = [x["text"] for x in ln["top"] if x["list"] == "lanedemo"]
check("lane(): you first, then open (newest first), then waiting on others", mine == ["ask you", "new open", "mid open", "old open", "ask a lead"], mine)
check("lane(): an item linked to a task is left out (its cube shows it)", "linked one" not in mine, mine)
youfirst = [x["you"] for x in ln["top"]]
check("lane(): every waiting-on-you item stands before any other", youfirst == sorted(youfirst, reverse=True), youfirst)
check("lane(): total counts every one that qualifies", ln["total"] == len(ln["top"]) and ln["total"] >= 5, ln["total"])
ln3 = L.lane(con2, n=3)
check("lane(): n caps the top, total stays whole", len(ln3["top"]) == 3 and ln3["total"] == ln["total"], (len(ln3["top"]), ln3["total"]))
check("lane(): an item says its list, number, words, who it waits on", {"list", "title", "n", "text", "you", "wait"} <= set(ln["top"][0]), ln["top"][0])
q("list", "archive", "lanedemo", env=GF)
check("lane(): an archived list is not on it", not [x for x in L.lane(con2, n=50)["top"] if x["list"] == "lanedemo"], None)

# ── a task, followed live ─────────────────────────────────────────────────────────────────────
r = q("list", "task", "tuesday", "2", "--priority", "P1", env=GF)
tid = con.execute("SELECT task_id FROM list_items WHERE n=2").fetchone()[0]
t = opq.get_task(con, tid) if tid else None
check("q list task queues it with the item's words and links it", r.returncode == 0 and t and t["title"].startswith("Visits booked")
      and "From the list \"Issues from Tuesday's talk\", item 2" in t["body"] and opq.prio_of(t) == 1, (r.stdout, r.stderr, dict(t) if t else None))
check("… the item says the task's stage", "#%d inbox" % tid in "\n".join(L.show_text(con, "tuesday")), L.show_text(con, "tuesday"))
r = q("list", "task", "tuesday", "2", env=GF)
check("… a second time it says it already follows the task (no second task)", "already follows" in r.stdout and
      con.execute("SELECT COUNT(*) FROM tasks").fetchone()[0] == 1, r.stdout)
q("add", "Fix the offline link", "--go")
tid2 = con.execute("SELECT MAX(id) FROM tasks").fetchone()[0]
r = q("list", "link", "tuesday", "1", str(tid2), env=GF)
check("q list link follows an existing task", r.returncode == 0 and f"#{tid2}" in r.stdout, r.stdout + r.stderr)
opq.update(con, tid2, status="done", finished_at=time.time(), report="fixed")  # its worker finished it
q("drop", str(tid), "not needed")
v = {x["n"]: x for x in L.overview(con)["lists"][0]["items"]}
check("a done task ticks its item ('done via #N', by its task)", v[1]["status"] == "done" and any(
    h["text"] == f"done via #{tid2}" and h["who"] == "its task" for h in v[1]["history"]), v[1])
check("a dropped task puts its item back to open", v[2]["status"] == "open" and v[2]["task_id"] is None, v[2])

# ── the snapshot: OPEN LISTS, what waits on the operator first, at most 40 lines ─────────────
snap = q("snapshot").stdout
sec = snap[snap.index("OPEN LISTS"):].split("\n\n")[0].splitlines()
check("the snapshot has OPEN LISTS with the list and the item waiting on the operator", any("Issues from Tuesday's talk [tuesday]" in x for x in sec)
      and any("operator: 4 Plan fidelity" in x and "(+ data lead)" in x for x in sec), sec)
check("… and says where running lists go", "never NOTEBOOK" in sec[0], sec[0])
for i in range(12):
    lst = L.new_list(con, f"Made-up list {i}", who="godfather")
    for j in range(30):
        L.add_item(con, lst, f"Made-up item {j} on list {i} with some words to fill the line", actor="godfather")
    L.wait(con, lst, 1, "you", who="godfather")
    L.wait(con, lst, 2, "a trainer", who="godfather")
lines = L.snapshot_lines(con)
check("OPEN LISTS stays within 40 lines with 13 lists and 360 items", len(lines) - 1 <= 40, len(lines))
check("… and says what it couldn't fit", "more open" in lines[-1], lines[-1])
check("… the lists waiting on the operator come first", "[tuesday]" not in lines[2] or "wait on the operator" in lines[2], lines[:4])
for i in range(12):
    L.archive(con, f"made-up-list-{i}", who="godfather")

# ── since you last looked / since you last wrote ──────────────────────────────────────────────
q("snapshot", "--hook", "SessionStart")  # Varys was handed the snapshot: the mark moves
time.sleep(0.05)
q("list", "tick", "tuesday", "4")  # the operator, in their own shell
L.add_item(con, "tuesday", "Something added on the phone", who="you", source="phone", actor="operator")
lines = L.snapshot_lines(con)
check("'since you last looked' names the operator's tick and add", any("since you last looked" in x and "ticked 4" in x and "added 9" in x
                                                                        for x in lines), lines[:3])
q("snapshot", "--hook", "SessionStart")
check("… and starts again once Varys has seen it", not any("since you last looked" in x for x in L.snapshot_lines(con)), L.snapshot_lines(con)[:3])
import opq_since  # noqa: E402
v = opq_since.view(con, {"at": time.time() - 3600, "via": "chat"})
ps = dict(opq_since.parts(v))
check("since you last wrote: 'on lists' names the ticks and adds", "ticked 4" in ps.get("on lists", "") and "Issues from Tuesday" in ps.get("on lists", ""), ps)
check("… and counts them for the dashboard's line", opq_since.list_changes(v) >= 2 and "list change" in opq_since.counts(v), opq_since.counts(v))

# ── import: a Markdown checklist file and its full texts ──────────────────────────────────────
md = T / "LISTS.md"
md.write_text("""# Running lists (made up)

Status codes: open · task #N · waiting <who> · decided · done · dropped

## 1. Rant items (24 Nov), full text in ISSUES-2026-11-24.md
Proposal given 25 Nov ~10:55, no answer yet.
- [ ] 2  Message bookings show in the portal: open (proposed task, P1)
- [ ] 3  Photo limit + multi-select: #%(t)d call 10 = ten photos (his go)
- [ ] 7  Plan fidelity by plan quality: waiting operator + data lead
- [ ] 9  Report without scores, A/B: waiting the training lead
- [x] 12 Pilot QA: done (all live 25 Nov)
- [ ] 16 Brief: plans mandatory? + one forgotten item: decision operator; see list 3
- [ ] 1  Plan link online-only (sheet row 98): in #%(t)d

## 2. Support sheet issues
- [x] #%(t)d batch 1 (4 simple fixes) LIVE 25 Nov
- [ ] #%(t)d: calls 1-5 answered; building 1, 2 and 5
- [ ] Telling the reporters the rows are fixed: the operator's send

## 3. Brief updates
- [ ] Possible double count: recording day 1, form day 2 (rant 4): not confirmed, investigate

## 4. Queue reshuffle (proposal 25 Nov ~10:58, items 1-18, no answer yet)
- [ ] Close: #41 #42 #43 (shipped), #44 (built in)
- [ ] Keep: #45 P0, #46 P1
- (the earlier proposal is superseded by this one)

## 5. Today's follow-ups
- [ ] #%(t)d the made-up lists task (P2, plan ready): import this file when built
- [x] #%(t)d re-run done: all recovered
- 20:27 check: approved two steps; freed some memory
- 20:47 check: a task resumed after the memory hold
""" % {"t": tid2})
(T / "ISSUES-2026-11-24.md").write_text("""# Operator's issue list (made up)

1. Sheet row 98: the plan link opens the portal, not the plan; it only works online.
2. Visits booked by message should also show in the portal, not only ones booked there. (24 Nov ~14:55)
3. Raise the photo limit and allow picking several at once. (24 Nov ~14:57)
7. Can we separate plan fidelity by plan quality, so following a weak plan isn't read like a good one. (24 Nov ~16:30)
12. Pilot QA before the start, end to end, as a test trainer. (24 Nov ~16:55)
""")
r = q("list", "import", str(md), "--dry-run", env=GF)
check("import --dry-run says what it would make and writes nothing", r.returncode == 0 and "Would import 5 lists, 18 items" in r.stdout
      and con.execute("SELECT COUNT(*) FROM lists WHERE slug='rant-items-24-nov'").fetchone()[0] == 0, r.stdout + r.stderr)
r = q("list", "import", str(md), env=GF)
check("import makes the five lists", r.returncode == 0 and "Imported 5 lists, 18 items" in r.stdout, r.stdout + r.stderr)
print(r.stdout)
rant = L.find_list(con, "rant items")
items = {x["n"]: dict(x) for x in con.execute("SELECT * FROM list_items WHERE list_id=?", (rant["id"],))}
check("the first list keeps its title without the file note, and the line under it as its about",
      rant["title"] == "Rant items (24 Nov)" and "Proposal given" in (rant["about"] or ""), dict(rant))
check("… every item under its own number", sorted(items) == [1, 2, 3, 7, 9, 12, 16], sorted(items))
check("… 'open (proposed task, P1)': open, the words before it the item", items[2]["status"] == "open" and items[2]["text"] == "Message bookings show in the portal",
      items[2])
check("… '#N call 10 …': follows that task (done, so it ticked itself)", items[3]["status"] == "done" and items[3]["task_id"] == tid2, items[3])
check("… 'waiting operator + data lead': waiting on you + data lead", items[7]["status"] == "waiting" and items[7]["waiting_on"] == "you + data lead", items[7])
check("… 'waiting the training lead'", items[9]["waiting_on"] == "the training lead", items[9])
check("… '[x]': done", items[12]["status"] == "done" and items[12]["text"] == "Pilot QA", items[12])
check("… 'decision operator': waiting on you", items[16]["status"] == "waiting" and items[16]["waiting_on"] == "you", items[16])
check("… the full texts by number, with when they were said", items[7]["detail"].startswith("Can we separate") and
      time.strftime("%d %b %H:%M", time.localtime(items[7]["said_at"])) == "24 Nov 16:30" and items[1]["detail"].startswith("Sheet row 98"), items[7])
imp = con.execute("SELECT text FROM list_events WHERE item_id=? AND action='add'", (items[2]["id"],)).fetchone()[0]
check("… each item's history keeps the line as it was", "open (proposed task, P1)" in imp, imp)
resh = L.find_list(con, "queue reshuffle")
ri = [dict(x) for x in con.execute("SELECT * FROM list_items WHERE list_id=? ORDER BY n", (resh["id"],))]
check("'Close: #41 #42 …' names several tasks: a proposal, not a link", ri[0]["status"] == "open" and ri[0]["task_id"] is None, ri[0])
check("a long aside in the heading goes to the about", resh["title"] == "Queue reshuffle" and resh["about"].startswith("proposal 25 Nov"), dict(resh))
check("a plain bullet (no box) is kept, closed", ri[2]["status"] == "done" and "superseded" in ri[2]["text"], ri[2])
sup = [dict(x) for x in con.execute("SELECT * FROM list_items i JOIN lists l ON l.id=i.list_id WHERE l.title='Support sheet issues' ORDER BY n")]
check("'- [ ] #N: …' follows task N and keeps its words", sup[1]["task_id"] == tid2 and sup[1]["text"].startswith(f"#{tid2}: calls"), sup[1])
fol = [dict(x) for x in con.execute("SELECT * FROM list_items i JOIN lists l ON l.id=i.list_id WHERE l.title=\"Today's follow-ups\" ORDER BY n")]
check("plain log lines are kept as closed items", [x["status"] for x in fol][-2:] == ["done", "done"] and fol[-1]["text"].startswith("20:47"), fol)
r = q("list", "import", str(md), env=GF)
check("importing the same file again is refused, nothing written", r.returncode != 0 and "already a list" in r.stderr
      and con.execute("SELECT COUNT(*) FROM lists").fetchone()[0] == 19, r.stderr)  # 18 + the lane demo
r = q("list", env=GF)
check("q list shows the open lists with counts", "rant-items-24-nov" in r.stdout and "wait on the operator" in r.stdout and "archived:" in r.stdout, r.stdout)

# ── #313: items under items ───────────────────────────────────────────────────────────────────
old13 = sqlite3.connect(":memory:")
old13.row_factory = sqlite3.Row
old13.executescript("""CREATE TABLE lists (id INTEGER PRIMARY KEY, slug TEXT, title TEXT, about TEXT, archived INTEGER DEFAULT 0, created_at REAL, created_by TEXT, updated_at REAL, archived_at REAL);
CREATE TABLE list_items (id INTEGER PRIMARY KEY, list_id INTEGER NOT NULL, n INTEGER NOT NULL, text TEXT NOT NULL, detail TEXT, who TEXT, said_at REAL, source TEXT,
  status TEXT NOT NULL DEFAULT 'open', waiting_on TEXT, decided TEXT, task_id INTEGER, created_at REAL NOT NULL, created_by TEXT, updated_at REAL NOT NULL, closed_at REAL, UNIQUE (list_id, n));
INSERT INTO lists VALUES (1,'old','Old',NULL,0,1,'x',1,NULL);
INSERT INTO list_items(list_id,n,text,created_at,updated_at) VALUES (1,3,'c',1,1),(1,1,'a',1,1),(1,2,'b',1,1);""")
L.ensure(old13)
L.ensure(old13)  # twice is fine
rows13 = old13.execute("SELECT n, parent_id, pos FROM list_items ORDER BY n").fetchall()
check("#313: a queue from before gets parent_id and pos on open, its lists unchanged (pos = n, no parent)",
      [(r[0], r[1], r[2]) for r in rows13] == [(1, None, 1), (2, None, 2), (3, None, 3)], [tuple(r) for r in rows13])
check("… and reads in the same order", [x["n"] for x in L.tree(old13.execute("SELECT * FROM list_items").fetchall())] == [1, 2, 3], None)

r = q("list", "new", "Nest", "--slug", "nest", env=GF)
for t in ("Alpha", "Beta"):
    q("list", "add", "nest", t, env=GF)                                       # 1, 2
r = q("list", "add", "nest", "Alpha one", "--under", "1", env=GF)             # 3
check("q list add --under nests, and the item takes the next number", r.returncode == 0 and "as 3 under 1" in r.stdout, r.stdout + r.stderr)
q("list", "add", "nest", "Alpha two", "--under", "1", env=GF)                 # 4
q("list", "add", "nest", "Alpha one a", "--under", "3", env=GF)               # 5
r = q("list", "add", "nest", "Too deep", "--under", "5", env=GF)
check("a fourth level is refused", r.returncode != 0 and "three levels" in r.stderr, r.stderr)
r = q("list", "add", "nest", "x", "--under", "99", env=GF)
check("--under an item that isn't there is refused", r.returncode != 0 and "no item 99" in r.stderr, r.stderr)
r = q("list", "show", "nest", "--json", env=GF)
v = json.loads(r.stdout)
check("the JSON carries parent, depth and kids, in tree order",
      [(i["n"], i["parent"], i["depth"]) for i in v["items"]] == [(1, None, 0), (3, 1, 1), (5, 3, 2), (4, 1, 1), (2, None, 0)]
      and v["items"][0]["kids"] == {"closed": 0, "all": 2}, [(i["n"], i["parent"], i["depth"]) for i in v["items"]])
r = q("list", "show", "nest", env=GF)
check("show prints a tree with each parent's count", "[open · 0/2 closed]" in r.stdout and r.stdout.index("Alpha one a") > r.stdout.index("Alpha one ") , r.stdout)

# the parent rule: roll up
q("list", "tick", "nest", "5", env=GF)
st = lambda n: con.execute("SELECT status FROM list_items i JOIN lists l ON l.id=i.list_id WHERE l.slug='nest' AND n=?", (n,)).fetchone()[0]
check("an only child ticked ticks the item above it too", st(5) == "done" and st(3) == "done" and st(1) == "open", [st(n) for n in (1, 3, 5)])
hist3 = [(e["action"], e["text"], e["actor"]) for e in con.execute("SELECT * FROM list_events e JOIN list_items i ON i.id=e.item_id JOIN lists l ON l.id=i.list_id WHERE l.slug='nest' AND i.n=3 ORDER BY e.id")]
check("… its history says 'done: all 1 under it closed', by its sub-items", ("done", "done: all 1 under it closed", "kids") in hist3 and L.actor_label("kids") == "its sub-items", hist3)
q("list", "tick", "nest", "4", env=GF)
check("the last item under 1 closing ticks 1", st(1) == "done", st(1))
q("list", "reopen", "nest", "5", env=GF)
check("reopening an item under it reopens its parents, all the way up", st(5) == "open" and st(3) == "open" and st(1) == "open", [st(n) for n in (1, 3, 5)])
r = q("list", "add", "nest", "Alpha three", "--under", "1", env=GF)
q("list", "tick", "nest", "5", "4", env=GF)
q("list", "tick", "nest", "6", env=GF)
check("adding an open item under a done parent reopens it, and it ticks again when that closes", st(1) == "done", st(1))
q("list", "add", "nest", "Alpha four", "--under", "1", env=GF)  # 7
check("… a new open item reopens a done parent", st(1) == "open", st(1))

# refuse without --all
r = q("list", "tick", "nest", "1", env=GF)
check("tick on a parent with open work is refused, naming the numbers", r.returncode != 0 and "has 1 open item under it (7)" in r.stderr and "--all" in r.stderr and st(1) == "open", r.stderr)
r = q("list", "drop", "nest", "1", env=GF)
check("drop too", r.returncode != 0 and "--all" in r.stderr, r.stderr)
r = q("list", "tick", "nest", "1", "7", env=GF)
check("naming the open items with it is enough", r.returncode == 0 and st(1) == "done" and st(7) == "done", r.stdout + r.stderr)
q("list", "reopen", "nest", "7", env=GF)
r = q("list", "drop", "nest", "1", "--all", env=GF)
check("--all takes everything open under it too", r.returncode == 0 and st(1) == "dropped" and st(7) == "dropped", [st(n) for n in (1, 7)])
q("list", "reopen", "nest", "1", env=GF)
q("list", "reopen", "nest", "7", env=GF)
r = q("list", "tick", "nest", "1", "--all", env=GF)
check("tick --all", r.returncode == 0 and st(1) == "done" and st(7) == "done", [st(n) for n in (1, 7)])

# every sub-item dropped: the parent stays open (nothing was done)
q("list", "add", "nest", "Gamma", env=GF)                          # 8
q("list", "add", "nest", "g1", "--under", "8", env=GF)             # 9
q("list", "drop", "nest", "9", env=GF)
check("every sub-item dropped: the parent stays open", st(8) == "open", st(8))

# a decided parent with open sub-items is allowed
q("list", "decide", "nest", "8", "go", env=GF)
q("list", "add", "nest", "g2", "--under", "8", env=GF)             # 10
check("a decided parent with open sub-items is allowed", st(8) == "decided" and st(10) == "open", [st(8), st(10)])
r = q("list", "show", "nest", env=GF)
check("… and shows under Open while anything under it is open", "Gamma" in r.stdout and "g2" in r.stdout, r.stdout)
q("list", "drop", "nest", "10", env=GF)

# move, indent, outdent
r = q("list", "move", "nest", "2", "--under", "8", env=GF)
check("move --under puts an item (last) under another", r.returncode == 0 and "under 8 (" in r.stdout, r.stdout + r.stderr)
r = q("list", "move", "nest", "8", "--under", "2", env=GF)
check("an item can't go under its own sub-item", r.returncode != 0 and "under itself or its own" in r.stderr, r.stderr)
r = q("list", "move", "nest", "8", "--under", "8", env=GF)
check("… or under itself", r.returncode != 0, r.stderr)
r = q("list", "move", "nest", "1", "--under", "2", env=GF)  # 1 has 2 levels under it; 2 is at level 1 → would be 4 levels
check("a move that makes a fourth level is refused", r.returncode != 0 and "fourth level" in r.stderr, r.stderr)
r = q("list", "move", "nest", "2", "--top", env=GF)
check("move --top", r.returncode == 0 and "top level" in r.stdout, r.stdout + r.stderr)
q("list", "outdent", "nest", "3", env=GF)
v = json.loads(q("list", "show", "nest", "--json", env=GF).stdout)
order = [(i["n"], i["depth"]) for i in v["items"]]
check("… with what was under it still under it", [i for i in v["items"] if i["n"] == 5][0]["parent"] == 3 and [i for i in v["items"] if i["n"] == 3][0]["parent"] is None, order)
tops = [i["n"] for i in v["items"] if i["depth"] == 0]
check("… and right after item 1 among the top level", tops.index(3) == tops.index(1) + 1, tops)
r = q("list", "outdent", "nest", "3", env=GF)
check("outdent at the top level is refused", r.returncode != 0 and "top level" in r.stderr, r.stderr)
q("list", "indent", "nest", "3", env=GF)
ind = json.loads(q("list", "show", "nest", "--json", env=GF).stdout)["items"]
check("indent goes under the item above", [i for i in ind if i["n"] == 3][0]["parent"] == 1, [(i["n"], i["parent"], i["depth"]) for i in ind])
r = q("list", "indent", "nest", "1", env=GF)
check("indent with nothing above it is refused", r.returncode != 0 and "nothing above" in r.stderr, r.stderr)
r = q("list", "move", "nest", "3", env=GF)
check("move needs --under or --top", r.returncode != 0, r.stderr)
r = q("list", "move", "nest", "3", "--top", env={**W})
check("a worker can't move", r.returncode != 0 and "Varys keeps the lists" in r.stderr, r.stderr)
r = q("list", "add", "nest", "found under 1", "--under", "1", "--source", "task:9", env=W)
check("… but can add a sub-item", r.returncode == 0, r.stderr)

# a linked sub-item that finishes rolls its parent up in sync()
q("list", "new", "Sync", "--slug", "syn", env=GF)
q("list", "add", "syn", "Parent", env=GF)
q("list", "add", "syn", "Child", "--under", "1", env=GF)
tk = con.execute("INSERT INTO tasks(title, body, status, created_at, updated_at, size, prio) VALUES ('t','t','running',1,1,'M',2)").lastrowid
q("list", "link", "syn", "2", str(tk), env=GF)
con.execute("UPDATE tasks SET status='done', finished_at=? WHERE id=?", (time.time(), tk))
L.sync(con)
sst = {r["n"]: r["status"] for r in con.execute("SELECT n, status FROM list_items i JOIN lists l ON l.id=i.list_id WHERE l.slug='syn'")}
check("an item that ticks itself when its task finishes rolls its parent up (sync)", sst == {1: "done", 2: "done"}, sst)

# nested import
md2 = T / "NEST.md"
md2.write_text("""## Imported nest
- [ ] Top A
  - [ ] A1
    - [ ] A1a
      - [ ] A1a-deeper
  - [x] A2
- [ ] Top B
\t- [ ] B1
""")
r = q("list", "import", str(md2), "--dry-run", env=GF)
check("import --dry-run counts the sub-items", r.returncode == 0 and "under others" in r.stdout, r.stdout + r.stderr)
r = q("list", "import", str(md2), env=GF)
imp2 = L.find_list(con, "imported nest")
ir = {x["text"]: x for x in L.tree(con.execute("SELECT * FROM list_items WHERE list_id=?", (imp2["id"],)).fetchall())}
check("import reads indented lines as sub-items (a tab counts)", r.returncode == 0 and ir["A1"]["parent_n"] == ir["Top A"]["n"] and ir["A1a"]["parent_n"] == ir["A1"]["n"]
      and ir["B1"]["parent_n"] == ir["Top B"]["n"] and ir["A2"]["parent_n"] == ir["Top A"]["n"], {k: v["parent_n"] for k, v in ir.items()})
check("… a fourth level in a file stays on the third", ir["A1a-deeper"]["depth"] == 2 and ir["A1a-deeper"]["parent_n"] == ir["A1"]["n"], ir["A1a-deeper"])

# the snapshot: ↳ and the cap
q("list", "new", "Big", "--slug", "big", env=GF)
bigl = L.find_list(con, "big")
for i in range(8):
    top = L.add_item(con, bigl, f"Improvement {i + 1}", who="you")
    for j in range(5):
        L.add_item(con, bigl, f"Step {i + 1}.{j + 1}", who="you", under=top["n"])
L.wait(con, bigl, 5, "you")  # a sub-item waits on the operator
L.link(con, bigl, 6, tk)
lines = L.snapshot_lines(con)
check("OPEN LISTS marks a sub-item '↳' and a parent's [closed/all]", any("↳" in x for x in lines) and any("[0/5]" in x for x in lines), [x for x in lines if "Big" in x or "↳" in x])
check("… open sub-items count inside their parent and aren't listed one by one", not any("Step 2.3" in x for x in lines), lines)
check("… at most 40 lines", len(lines) <= 40, len(lines))
check("… the sub-item waiting on the operator is still named", any("operator: 5↳" in x for x in lines), lines)

# ── the dashboard ─────────────────────────────────────────────────────────────────────────────
ui = subprocess.Popen([sys.executable, str(HERE / "varys-ui")], env=ENV, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def get(path):
    with urllib.request.urlopen(f"http://localhost:{PORT}{path}", timeout=15) as r:
        return json.loads(r.read())


def post(path, body, token=True):
    tok = (T / "ui-token").read_text().strip() if token else "nope"
    req = urllib.request.Request(f"http://localhost:{PORT}{path}", data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "X-Varys-Token": tok})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


try:
    for _ in range(80):
        try:
            urllib.request.urlopen(f"http://localhost:{PORT}/api/health", timeout=2)
            break
        except OSError:
            time.sleep(0.25)
    v = get("/api/lists")
    tue = next(x for x in v["lists"] if x["slug"] == "tuesday")
    check("/api/lists: every list with its counts, items and their history", tue["counts"]["all"] == 9 and tue["items"][0]["history"]
          and any(x["archived"] for x in v["lists"]), tue["counts"])
    check("/api/m/lists is the same, for the phone's offline copy", get("/api/m/lists")["you"] == v["you"], None)
    s = get("/api/state")
    check("/api/state carries the two counts and the lane's top (#392), not the lists", {k: s["lists"].get(k) for k in ("you", "open")} == {"you": v["you"], "open": v["open"]}
          and isinstance(s["lists"].get("top"), list) and len(s["lists"]["top"]) <= 8 and "history" not in json.dumps(s.get("lists")), s.get("lists"))
    check("/api/m/state carries the same", get("/api/m/state").get("lists") == s["lists"], None)
    code, j = post("/api/lists/item", {"action": "tick", "list": "tuesday", "n": 9}, token=False)
    check("a change without the page's token is refused", code == 403, code)
    code, j = post("/api/lists/item", {"action": "tick", "list": "tuesday", "n": 9})
    check("tick from the page: done, as the operator's", code == 200 and j["item"]["status"] == "done" and j["item"]["history"][-1]["who"] == "you", j)
    code, j = post("/api/lists/item", {"action": "reopen", "list": "tuesday", "n": 9})
    check("reopen", code == 200 and j["item"]["status"] == "open", j)
    code, j = post("/api/lists/item", {"action": "wait", "list": "tuesday", "n": 9, "text": "the training lead"})
    check("wait on someone", code == 200 and j["item"]["label"] == "waiting on the training lead", j)
    code, j = post("/api/lists/item", {"action": "decide", "list": "tuesday", "n": 9, "text": "go with the softer format"})
    check("decide", code == 200 and j["item"]["status"] == "decided" and j["item"]["closed"], j)
    code, j = post("/api/lists/item", {"action": "add", "list": "tuesday", "text": "Added at the desk"})
    check("add, as the operator's, from the dashboard", code == 200 and j["item"]["who"] == "you" and j["item"]["source"] == "dashboard", j)
    code, j = post("/api/lists/item", {"action": "task", "list": "tuesday", "n": j["item"]["n"]})
    nt = opq.get_task(con, j["item"]["task_id"]) if code == 200 else None
    check("make a task from the page: queued P2 as the operator's, and linked", code == 200 and nt and opq.prio_of(nt) == 2 and
          con.execute("SELECT actor FROM events WHERE task_id=? AND kind='added'", (nt["id"],)).fetchone()[0] == "operator", j)
    code, j = post("/api/lists/item", {"action": "rename", "list": "tuesday", "text": "x"})
    check("rename and archive are not the page's (Varys's, on their word)", code == 400, j)
    code, j = post("/api/lists/item", {"action": "tick", "list": "tuesday", "n": 99})
    check("an item that isn't there is a 400 with words", code == 400 and "no item 99" in j["error"], j)
    # Home's inbox: a monitor's item onto a list
    import opq_monitor  # noqa: E402
    opq_monitor.ensure(con)
    mid = con.execute("INSERT INTO monitors(name, source, query, created_at, status) VALUES (?,?,?,?,?)",
                      ("Bug reports", "command", "true", time.time(), "on")).lastrowid
    iid = con.execute("INSERT INTO monitor_items(monitor_id, at, found_at, key, title, text, who, status) VALUES (?,?,?,?,?,?,?,?)",
                      (mid, time.time() - 60, time.time(), "k1", "Login fails", "The sign-in page loops on one phone", "a support lead", "new")).lastrowid
    code, j = post("/api/lists/item", {"action": "add", "list": "tuesday", "from_item": iid})
    check("Home's inbox item onto a list: its words, who, and the monitor as the source", code == 200 and j["item"]["text"].startswith("Login fails: The sign-in")
          and j["item"]["who"] == "a support lead" and j["item"]["source"] == "monitor Bug reports", j)
    # #313: sub-items through the API
    code, j = post("/api/lists/item", {"action": "add", "list": "nest", "text": "From the page", "under": 2})
    check("API add takes under", code == 200 and j["item"]["parent"] == 2 and j["item"]["depth"] == 1, j)
    newn = j["item"]["n"]
    code, j = post("/api/lists/item", {"action": "tick", "list": "tuesday", "n": 1})
    code, j = post("/api/lists/item", {"action": "tick", "list": "nest", "n": 2})
    check("API tick on a parent with open work is a 409 naming the open numbers", code == 409 and newn in j["open"], j)
    code, j = post("/api/lists/item", {"action": "tick", "list": "nest", "n": 2, "all": True})
    check("… and with all it ticks them with it", code == 200 and j["item"]["status"] == "done", j)
    code, j = post("/api/lists/item", {"action": "move", "list": "nest", "n": newn, "under": None})
    check("API move to the top level (under null)", code == 200 and j["item"]["parent"] is None, j)
    code, j = post("/api/lists/item", {"action": "move", "list": "nest", "n": newn, "under": newn})
    check("API move refuses a loop with words", code == 400 and "itself" in j["error"], j)
    nv = get("/api/lists")
    nl = next(x for x in nv["lists"] if x["slug"] == "nest")
    check("/api/lists returns items in tree order with parent, depth and kids", all("depth" in i and "kids" in i for i in nl["items"])
          and [i["n"] for i in nl["items"]] == [i["n"] for i in L.tree(con.execute("SELECT * FROM list_items WHERE list_id=?", (nl["id"],)).fetchall())], None)
    check("/api/m/lists is the same tree", [i["n"] for i in get("/api/m/lists")["lists"][[x["slug"] for x in get("/api/m/lists")["lists"]].index("nest")]["items"]]
          == [i["n"] for i in nl["items"]], None)
finally:
    ui.terminate()

q("list", "new", "Words that change", "--slug", "words", env=GF)
q("list", "add", "words", "Old words", env=GF)
r = q("list", "edit", "words", "1", "--text", "New words", env=GF)
check("q list edit --text changes the words", r.returncode == 0 and "New words" in q("list", "show", "words", env=GF).stdout, r.stdout + r.stderr)

if fails:
    print(f"\n{fails} failed")
    sys.exit(1)
print("\nall passed")
