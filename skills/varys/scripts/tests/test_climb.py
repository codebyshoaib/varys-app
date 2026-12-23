#!/usr/bin/env python3
"""#38, The Climb: the operator's goals on Varys's Lists. A goal is a top-level item of a goal list, its steps are the
items under it; the only new things in the store are a due date, a milestone mark and "this list holds goals". An older
queue is backed up before it gets the three columns, once. `q list goal|due|milestone|climb` and `add --due --milestone`
set them; q list show and the snapshot's OPEN LISTS say them. The trail is in date order, done steps first; a step made a
task follows it. Undo puts back exactly what was. Steps due today go on Varys's "for you" list once in the morning.
Every name here is made up.

Run: tests/run-unit.sh climb"""
from __future__ import annotations
import os as _o, pwd as _pw, sys as _s  # #430 home guard: tests write fake logins under HOME, so never a real one
_h, _sb = _o.path.realpath(_o.environ.get("HOME") or "/nonexistent"), _o.path.realpath(_o.environ.get("SANDBOX") or "/nonexistent")
if not _o.environ.get("SANDBOX") or not (_h + "/").startswith(_sb + "/") or _h == _o.path.realpath(_pw.getpwuid(_o.getuid()).pw_dir):
    raise SystemExit("REFUSING to run %s: it writes fake logins under HOME (%s). Run it in a sandbox: tests/sandbox.sh python3 %s (or tests/run-unit.sh <name>)" % (_s.argv[0], _h, _s.argv[0]))

import datetime as dt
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
    os.environ.pop(k, None)
os.environ.update({k: v for k, v in ENV.items() if k.startswith("OPQ_")})
HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
sys.argv = ["q-dispatch"]
import opq  # noqa: E402
import opq_lists as L  # noqa: E402

fails = 0


def check(name, ok, got=None):
    global fails
    if ok:
        print("ok  ", name)
    else:
        fails += 1
        print(f"FAIL {name}" + (f": {got!r}"[:700] if got is not None else ""))


def q(*args, env=None):
    return subprocess.run([sys.executable, str(HERE / "q"), *args], capture_output=True, text=True, env={**ENV, **(env or {})})


GF = {"OPQ_ROLE": "godfather"}
today = dt.date.today()
iso = lambda n: (today + dt.timedelta(days=n)).isoformat()  # noqa: E731
cols = lambda c, t: {r[1] for r in c.execute(f"PRAGMA table_info({t})")}  # noqa: E731

# ── an older queue: backed up first, then the three columns, nothing else changed ─────────────
OLD = """CREATE TABLE lists (id INTEGER PRIMARY KEY, slug TEXT NOT NULL UNIQUE, title TEXT NOT NULL, about TEXT, archived INTEGER NOT NULL DEFAULT 0,
  created_at REAL NOT NULL, created_by TEXT, updated_at REAL NOT NULL, archived_at REAL);
CREATE TABLE list_items (id INTEGER PRIMARY KEY, list_id INTEGER NOT NULL, n INTEGER NOT NULL, text TEXT NOT NULL, detail TEXT, who TEXT, said_at REAL,
  source TEXT, status TEXT NOT NULL DEFAULT 'open', waiting_on TEXT, decided TEXT, task_id INTEGER, created_at REAL NOT NULL, created_by TEXT,
  updated_at REAL NOT NULL, closed_at REAL, parent_id INTEGER, pos INTEGER, UNIQUE (list_id, n));
INSERT INTO lists VALUES (1,'old','Old list',NULL,0,1,'godfather',1,NULL);
INSERT INTO list_items(list_id,n,text,created_at,updated_at,pos) VALUES (1,1,'keep me',1,1,1),(1,2,'and me',1,1,2);"""
old = sqlite3.connect(f"{T}/q.db")
old.executescript(opq.SCHEMA + OLD)
before = old.execute("SELECT * FROM list_items ORDER BY id").fetchall()
old.close()
con = opq.db()
check("an older queue gets due and milestone on items, goals on lists", {"due", "milestone"} <= cols(con, "list_items") and "goals" in cols(con, "lists"),
      (cols(con, "list_items"), cols(con, "lists")))
after = [tuple(r)[:18] for r in con.execute("SELECT * FROM list_items ORDER BY id")]
check("… its items are as they were", after == [tuple(r) for r in before], after)
check("… no list became a goal list", con.execute("SELECT goals FROM lists").fetchone()[0] == 0)
bk = sorted((T / "backups").glob("*.db")) if (T / "backups").exists() else []
check("… and the queue was backed up first, once", len(bk) == 1, bk)
if bk:
    b = sqlite3.connect(bk[0])
    check("… the backup is the queue from before, whole", b.execute("SELECT text FROM list_items ORDER BY n").fetchall() == [("keep me",), ("and me",)]
          and "due" not in cols(b, "list_items") and b.execute("PRAGMA integrity_check").fetchone()[0] == "ok")
    b.close()
    check("… readable by this user only", (bk[0].stat().st_mode & 0o077) == 0, oct(bk[0].stat().st_mode))
opq.db().close()
check("opening it again backs up nothing more", len(list((T / "backups").glob("*.db"))) == 1)
r = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, %r); sys.argv=['q-dispatch']; import opq; opq.db()" % str(HERE)],
                   env={**ENV, "OPQ_DB": f"{T}/new/q.db"}, capture_output=True, text=True)
check("a new queue has nothing to back up", r.returncode == 0 and not (T / "new" / "backups").exists(), r.stderr)
# two processes open the same older queue at the same moment (the dashboard and the tick, right after an install)
race = T / "race"
race.mkdir()
src = sqlite3.connect(f"{T}/q.db")  # today's queue without #38's columns: what an install really meets
c = sqlite3.connect(race / "q.db")
src.backup(c)
src.close()
c.executescript("ALTER TABLE list_items DROP COLUMN due; ALTER TABLE list_items DROP COLUMN milestone; ALTER TABLE lists DROP COLUMN goals;")
c.close()
ps = [subprocess.Popen([sys.executable, "-c", "import sys; sys.path.insert(0, %r); sys.argv=['q-dispatch']; import opq; opq.db()" % str(HERE)],
                       env={**ENV, "OPQ_DB": str(race / "q.db")}, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for _ in range(6)]
errs = [p.communicate()[1] for p in ps]
check("six processes opening an older queue together all succeed", all(p.returncode == 0 for p in ps), [e[-300:] for e in errs if e])
check("… with one backup between them", len(list((race / "backups").glob("*.db"))) == 1)

# ── the words Varys uses in the chat ──────────────────────────────────────────────────────────
r = q("list", "goal", "Open the spring fair stall", "--due", iso(4), env=GF)
check("q list goal makes the goal list the first time, and the goal on it", r.returncode == 0 and "goals" in r.stdout and "1" in r.stdout, r.stdout + r.stderr)
g = L.find_list(con, "goals")
check("… marked as a list of goals", bool(g) and g["goals"] == 1, dict(g) if g else None)
r = q("list", "goal", "Apply for the garden plot", "--due", "15 Jan 2027", env=GF)
check("a second goal goes on the same list", r.returncode == 0 and con.execute("SELECT COUNT(*) FROM lists WHERE goals=1").fetchone()[0] == 1, r.stdout + r.stderr)
r = q("list", "add", "goals", "Practice paper", "--under", "1", "--due", iso(0), env=GF)                     # 3
check("q list add --due dates a step", r.returncode == 0 and "due" in r.stdout, r.stdout + r.stderr)
q("list", "add", "goals", "Papers finished", "--under", "1", "--due", iso(2), "--milestone", env=GF)         # 4
q("list", "add", "goals", "Print the sign", "--under", "1", "--due", iso(-1), env=GF)                        # 5: added last, dated first
row = lambda n: dict(con.execute("SELECT * FROM list_items WHERE list_id=? AND n=?", (g["id"], n)).fetchone())  # noqa: E731
check("--milestone marks it", row(4)["milestone"] == 1 and row(3)["milestone"] == 0, (row(3), row(4)))
r = q("list", "due", "goals", "4", iso(3), env=GF)
check("q list due changes a date", r.returncode == 0 and row(4)["due"] == iso(3), r.stdout + r.stderr)
r = q("list", "due", "goals", "4", "none", env=GF)
check("q list due none clears it", r.returncode == 0 and row(4)["due"] is None, r.stdout + r.stderr)
q("list", "due", "goals", "4", iso(2), env=GF)
r = q("list", "milestone", "goals", "3", env=GF)
r2 = q("list", "milestone", "goals", "3", "--off", env=GF)
check("q list milestone, and --off", r.returncode == 0 and r2.returncode == 0 and row(3)["milestone"] == 0, r.stderr + r2.stderr)
r = q("list", "due", "goals", "4", "the 40th", env=GF)
check("a date it can't read is refused, saying how to write one", r.returncode != 0 and "24 Dec" in r.stderr, r.stderr)
r = q("list", "due", "goals", "4", "31 Feb", env=GF)
check("… and so is a day that isn't there", r.returncode != 0 and row(4)["due"] == iso(2), r.stderr)
r = q("list", "milestone", "goals", "1", env=GF)
check("the goal itself is the top, not a camp", r.returncode != 0 and "top" in r.stderr, r.stderr)
q("list", "new", "Plain", env=GF)
q("list", "add", "plain", "Buy pens", env=GF)
r = q("list", "due", "plain", "1", "tomorrow", env=GF)
check("a plain list takes no dates, and says how to make it a goal list", r.returncode != 0 and "q list climb plain" in r.stderr, r.stderr)
r = q("list", "climb", "plain", env=GF)
r2 = q("list", "climb", "plain", "--off", env=GF)
check("q list climb turns a list into goals, --off back", r.returncode == 0 and r2.returncode == 0 and L.find_list(con, "plain")["goals"] == 0, r.stderr + r2.stderr)
r = q("list", "due", "goals", "3", "tomorrow", env={"OPQ_ROLE": "worker", "OPQ_TASK": "9"})
check("a worker can't change dates", r.returncode != 0 and "Varys keeps the lists" in r.stderr, r.stderr)

ref = dt.date(2026, 12, 23)
for said, want in (("27 Dec", "2026-12-27"), ("15 Jan", "2027-01-15"), ("21 March", "2027-03-21"), ("20 Dec", "2026-12-20"), ("today", "2026-12-23"),
                   ("tomorrow", "2026-12-24"), ("2027-02-13", "2027-02-13"), ("Jan 15", "2027-01-15"), ("15 Jan 2028", "2028-01-15")):
    got = L.parse_due(said, ref)
    check(f"{said!r}, said on 23 Dec 2026, is {want}", got == want, got)

# ── what is shown ─────────────────────────────────────────────────────────────────────────────
r = q("list", "show", "goals", env=GF)
dl = L.due_label(iso(2))
check("q list show says dates and milestones", f"due {dl}" in r.stdout and "milestone" in r.stdout, r.stdout)
snap = q("snapshot").stdout
sec = snap[snap.index("OPEN LISTS"):].split("\n\n")[0]
line = next((x for x in sec.splitlines() if "Open the spring fair stall" in x), "")
check("OPEN LISTS: a goal's count, end date and next step with its date", "[0/3]" in line and L.due_label(iso(4)) in line and "next: 5 Print the sign" in line, sec)
check("… and what is due today", "due today" in line and "3 Practice paper" in line, line)

import opq_climb as C  # noqa: E402

v = C.strip(con)
g1 = v["goals"][0]
check("the trail is in date order, whatever order the steps came in", g1["trail"] == [5, 3, 4], g1)
check("the nearest end date comes first", [x["n"] for x in v["goals"]] == [1, 2], v["goals"])
check("the strip has the next step and what is due today", g1["next"]["n"] == 5 and [t["n"] for t in v["due_today"]] == [3], v)
check("a goal with no steps yet has none next", v["goals"][1]["next"] is None and v["goals"][1]["all"] == 0, v["goals"][1])
q("list", "tick", "goals", "4", env=GF)
g1 = C.strip(con)["goals"][0]
check("a step ticked early goes among the steps behind you", g1["trail"] == [4, 5, 3] and g1["done"] == 1, g1)
q("list", "add", "goals", "Undated extra", "--under", "1", env=GF)  # 6, after 5
q("list", "drop", "goals", "6", env=GF)
g1 = C.strip(con)["goals"][0]
check("a dropped step leaves the trail", 6 not in g1["trail"] and g1["all"] == 3, g1)
rows = [{"n": 1, "due": "2027-01-01"}, {"n": 2, "due": None}, {"n": 3, "due": "2026-12-25"}]
check("a step with no date stays behind the step it was written after", [r["n"] for r in C.in_order(rows)] == [3, 1, 2], [r["n"] for r in C.in_order(rows)])

# ── a step made a task follows it; undo puts back exactly what was ────────────────────────────
tk = con.execute("INSERT INTO tasks(title, body, status, created_at, updated_at, size, prio) VALUES ('t','t','running',1,1,'M',2)").lastrowid
q("list", "link", "goals", "3", str(tk), env=GF)
was = L.was(con, "goals", 3)
L.set_status(con, "goals", [3], "tick", who="operator")
L.undo(con, "goals", was, who="operator")
check("undoing the tick of a step that follows a task links it again", row(3)["status"] == "task" and row(3)["task_id"] == tk, row(3))
con.execute("UPDATE tasks SET status='done', finished_at=? WHERE id=?", (time.time(), tk))
g1 = C.strip(con)["goals"][0]
check("the task finishing moves the marker by itself", g1["done"] == 2 and g1["next"]["n"] == 5, g1)
q("list", "wait", "goals", "5", "the office", env=GF)
was = L.was(con, "goals", 5)
L.set_status(con, "goals", [5], "tick", who="operator")
check("the last step ticks the goal: the top", row(1)["status"] == "done" and C.strip(con)["top"] == 1, row(1))
L.undo(con, "goals", was, who="operator")
check("undo takes the goal back too, and the step waits again", row(1)["status"] == "open" and row(5)["status"] == "waiting" and row(5)["waiting_on"] == "the office",
      (row(1), row(5)))
try:
    L.undo(con, "goals", [{"n": 5, "status": "flying"}], who="operator")
    check("undo takes only a real status", False)
except L.Refused:
    check("undo takes only a real status", True)
q("list", "reopen", "goals", "5", env=GF)

# ── steps due today, once in the morning, on the "for you" list ───────────────────────────────
con.execute("DELETE FROM messages")
con.execute("UPDATE list_items SET due=? WHERE list_id=? AND n=5", (iso(0), g["id"]))
at = lambda hh, mm=0, d=0: time.mktime((today + dt.timedelta(days=d)).timetuple()) + hh * 3600 + mm * 60  # noqa: E731
cfg = dict(opq.config(), MONITOR_MORNING="09:30")
front = lambda: [dict(m) for m in con.execute("SELECT * FROM messages WHERE audience='front' AND kind='climb'")]  # noqa: E731
C.morning(con, at(8), cfg)
check("nothing before the morning line's time", front() == [], front())
C.morning(con, at(9, 31), cfg)
C.morning(con, at(9, 41), cfg)
f = front()
check("once, after it: the step and its goal", len(f) == 1 and "Print the sign" in f[0]["text"] and "Open the spring fair stall" in f[0]["text"], f)
check("… not urgent", f and not f[0]["urgent"], f)
check("it needs no monitor to be set up", con.execute("SELECT COUNT(*) FROM monitors").fetchone()[0] == 0)
q("list", "tick", "goals", "5", env=GF)
opq.front_pending(con)
check("a step ticked before Varys got to say it is not said", front()[0]["delivered_at"] is not None, front())
con.execute("DELETE FROM messages")
opq.kv_set(con, C.MORNING_KV, "")
q("list", "reopen", "goals", "5", env=GF)
C.morning(con, at(9, 31), dict(cfg, MONITOR_MORNING="off"))
check("the morning line turned off: nothing", front() == [], front())
C.morning(con, at(17), cfg)
check("a computer that wakes in the evening says nothing", front() == [], front())
q("list", "drop", "goals", "5", env=GF)
C.morning(con, at(9, 31), cfg)
check("nothing due: nothing said", front() == [], front())
q("list", "reopen", "goals", "5", env=GF)
C.morning(con, at(9, 50), cfg)
check("… and a step dated later that morning isn't announced back", front() == [], front())

# ── the dashboard ─────────────────────────────────────────────────────────────────────────────
ui = subprocess.Popen([sys.executable, str(HERE / "varys-ui")], env=ENV, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def get(path):
    with urllib.request.urlopen(f"http://localhost:{PORT}{path}", timeout=15) as r:
        return json.loads(r.read())


try:
    for _ in range(60):
        try:
            st = get("/api/state")
            break
        except Exception:  # noqa: BLE001
            time.sleep(0.25)
    page = urllib.request.urlopen(f"http://localhost:{PORT}/", timeout=15).read().decode()
    tok = page.split('token: "', 1)[1].split('"', 1)[0]

    def post(**body):
        rq = urllib.request.Request(f"http://localhost:{PORT}/api/lists/item", json.dumps(body).encode(),
                                    {"Content-Type": "application/json", "X-Varys-Token": tok})
        try:
            with urllib.request.urlopen(rq, timeout=15) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    c = st["lists"]["climb"]
    check("/api/state carries the strip", [x["text"] for x in c["goals"]] == ["Open the spring fair stall", "Apply for the garden plot"], c)
    ls = get("/api/lists")["lists"]
    gl = next(x for x in ls if x["slug"] == "goals")
    check("/api/lists: the goal list with its climb, items with their dates", gl["goals"] and gl["climb"]["goals"][0]["trail"] and
          next(i for i in gl["items"] if i["n"] == 4)["milestone"] is True and next(i for i in gl["items"] if i["n"] == 4)["due"] == iso(2), gl)
    check("… a plain list has none", next(x for x in ls if x["slug"] == "plain").get("climb") is None)
    code, j = post(action="goal", text="Run 5 km", due=iso(30))
    check("the page adds a goal", code == 200 and j["list"] == "goals" and j["item"]["due"] == iso(30), (code, j))
    n = j["item"]["n"]
    code, j = post(action="add", list="goals", text="First run", under=n, due=iso(1), milestone=True)
    check("… a dated step that is a camp", code == 200 and j["item"]["due"] == iso(1) and j["item"]["milestone"] is True, (code, j))
    s1 = j["item"]["n"]
    code, j = post(action="due", list="goals", n=s1, text="")
    check("… clears a date", code == 200 and j["item"]["due"] is None, (code, j))
    code, j = post(action="milestone", list="goals", n=s1, on=False)
    check("… takes the camp away", code == 200 and j["item"]["milestone"] is False, (code, j))
    code, j = post(action="tick", list="goals", n=s1)
    check("a tick answers with what was, for Undo", code == 200 and j["was"][0]["n"] == s1 and j["was"][0]["status"] == "open", (code, j))
    check("… and shows in q list", row(s1)["status"] == "done" and "✓ First run" in q("list", "show", "goals", "--all").stdout)
    code, j = post(action="undo", list="goals", was=j["was"])
    check("Undo", code == 200 and row(s1)["status"] == "open" and row(n)["status"] == "open", (code, j))
    code, j = post(action="goal", text="")
    check("a goal needs words", code == 400, (code, j))
finally:
    ui.kill()
print("FAILED" if fails else "all ok", fails)
sys.exit(1 if fails else 0)
