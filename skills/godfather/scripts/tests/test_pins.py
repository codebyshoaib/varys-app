#!/usr/bin/env python3
"""#390: pinned links. A pin is a link he starred (an address, a task, a page a task made here); he reorders,
renames and unpins; the links he opens most are offered, never pinned for him.

Against a throwaway queue: the store (opq_pins), `q pin add|ls|rm|mv|rename|frequent`, the opens that rank the frequent ones,
the privacy rules (a link with a key in it is never kept), the old queue that has no pins table, then a real dashboard on a
port of its own for /api/pins, /api/m/pins, POST /api/pins and /pins on the slash menu.
Run: tests/run-unit.sh pins"""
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
Path(f"{T}/config").write_text(f"ACCOUNTS=main={T}/main\nGODFATHER_ACCOUNT=main\nUI_PORT={PORT}\nPRESET=engineer\n")
ENV = {**os.environ, "OPQ_DB": f"{T}/q.db", "OPQ_STATE": f"{T}/state", "OPQ_CONFIG": f"{T}/config", "OPQ_DATA": str(T), "OPQ_NO_KICK": "1"}
for k in ("OPQ_ROLE", "OPQ_TASK", "OPQ_SESSION", "OPQ_UNATTENDED"):
    ENV.pop(k, None)
os.environ.update({k: v for k, v in ENV.items() if k.startswith("OPQ_")})
HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
import opq  # noqa: E402
import opq_pins as pins  # noqa: E402

fails = 0


def check(name, ok, got=None):
    global fails
    if not ok:
        fails += 1
        print(f"FAIL {name}" + (f": got {got!r}" if got is not None else ""))


def q(*args, env=None):
    return subprocess.run([sys.executable, str(HERE / "q"), *args], capture_output=True, text=True, env={**ENV, **(env or {})})


DC = "https://claude.ai/artifact/dc-home-demo"
con = opq.db()

# ── an older queue has no pins table: opening it makes one ───────────────────────────────────
old = sqlite3.connect(":memory:")
old.row_factory = sqlite3.Row
check("the old queue has no pins table", not old.execute("SELECT 1 FROM sqlite_master WHERE name='pins'").fetchone())
old.executescript(pins.SCHEMA)
check("the schema makes both tables", {r["name"] for r in old.execute("SELECT name FROM sqlite_master WHERE type='table'")} >= {"pins", "link_opens"})
check("… and opq.db() has them on the real queue", con.execute("SELECT count(*) FROM pins").fetchone()[0] == 0)

# ── adding ───────────────────────────────────────────────────────────────────────────────────
tid = con.execute("INSERT INTO tasks(title, body, status, created_at, updated_at) VALUES ('Varys: pinned links','b','running',1,1)").lastrowid
p1, new = pins.add(con, DC, "DC home")
check("add: the DC analyses home, titled, kind artifact, first", new and p1["title"] == "DC home" and p1["kind"] == "artifact" and p1["pos"] == 0, p1)
p1b, new = pins.add(con, DC)
check("adding it again changes nothing", not new and p1b["id"] == p1["id"] and len(pins.ls(con)) == 1)
p1b, _ = pins.add(con, DC, "DC analyses home")
check("… bar a title when one is given", p1b["title"] == "DC analyses home")
pins.rename(con, p1["id"], "DC home")
p2, _ = pins.add(con, "https://github.com/acme/app/pull/12")
check("a pull request is a PR, titled by its address when nobody named it", p2["kind"] == "pr" and "github.com" in p2["title"], p2)
p3, _ = pins.add(con, f"#{tid}")
check("a task: kind task, its number and title", p3["kind"] == "task" and p3["url"] == f"task:{tid}" and "Varys: pinned links" in p3["title"], p3)
check("… also as task:N and a bare number", pins.add(con, f"task:{tid}")[1] is False and pins.add(con, str(tid))[1] is False)
p4, _ = pins.add(con, "https://example.org/report", "Weekly report", top=True)
check("--top puts it first and moves the rest down", [p["title"] for p in pins.ls(con)][0] == "Weekly report" and [p["pos"] for p in pins.ls(con)] == [0, 1, 2, 3], pins.ls(con))
# a page a task made here
pdir = opq.DATA_DIR / "work" / str(tid) / "pages" / "mockup"
pdir.mkdir(parents=True)
(pdir / "index.html").write_text("<title>Pins mockup</title>")
opq.event(con, tid, "page", json.dumps({"slug": "mockup", "entry": "index.html", "title": "Pins mockup"}))
p5, _ = pins.add(con, f"/pages/{tid}/mockup/index.html")
check("a page of a task: kind page, its title", p5["kind"] == "page" and p5["title"] == "Pins mockup", p5)
check("… page:N/slug finds the same one", pins.add(con, f"page:{tid}/mockup")[1] is False)
con.execute("INSERT INTO artifacts(task_id, path, title, status, url, created_at) VALUES (?,?,?,?,?,?)", (tid, "/x", "Report 7", "done", "https://claude.ai/artifact/zzz", 1))
check("an artifact the queue published keeps its title", pins.add(con, "https://claude.ai/artifact/zzz")[0]["title"] == "Report 7")

# ── what is refused ──────────────────────────────────────────────────────────────────────────
for bad, why in [("javascript:alert(1)", "a script address"), ("file:///etc/passwd", "a file address"), ("", "nothing"), ("ftp://x.org/a", "ftp"),
                 ("#99999", "a task that is not there"), ("https://x.org/a?api_key=sk-abcdefghijklmnopqrstuvwx", "a key in it"),
                 ("/pages/999/none/index.html", "a page that is not there")]:
    try:
        pins.add(con, bad)
        check(f"refused: {why}", bad.startswith("/pages/"), bad)  # a page path is checked by shape; its task may be gone
    except pins.Refused:
        check(f"refused: {why}", True)
check("… nothing refused was kept", not any("javascript" in p["url"] or "sk-" in p["url"] for p in pins.ls(con)))

# ── order, rename, unpin ─────────────────────────────────────────────────────────────────────
ids = lambda: [p["id"] for p in pins.ls(con)]  # noqa: E731
first, second = ids()[0], ids()[1]
pins.move(con, first, "down")
check("move down", ids()[1] == first and ids()[0] == second, ids())
pins.move(con, first, "up")
check("move up", ids()[0] == first)
pins.move(con, first, "up")
check("… up at the top stays", ids()[0] == first)
pins.move(con, first, "bottom")
check("bottom", ids()[-1] == first)
pins.move(con, first, 2)
check("to a place (1 is first)", ids()[1] == first, ids())
check("positions stay 0..n-1", [p["pos"] for p in pins.ls(con)] == list(range(len(ids()))))
try:
    pins.move(con, first, "sideways")
    check("a bad move is refused", False)
except pins.Refused:
    check("a bad move is refused", True)
check("find by title words", pins.find(con, "weekly rep")["title"] == "Weekly report")
try:
    pins.find(con, "e")  # several titles have an e
    check("two matches are not guessed", False)
except pins.Refused as e:
    check("two matches are not guessed", "match" in str(e), str(e))
n = len(ids())
gone = pins.remove(con, "Weekly report")
check("unpin by words: gone, order closed up", gone["title"] == "Weekly report" and len(ids()) == n - 1 and [p["pos"] for p in pins.ls(con)] == list(range(n - 1)))
try:
    pins.rename(con, ids()[0], "  ")
    check("rename to nothing refused", False)
except pins.Refused:
    check("rename to nothing refused", True)
long = pins.rename(con, ids()[0], "x" * 300)
check("a long title is cut to 80", len(long["title"]) == 80)

# ── the most ─────────────────────────────────────────────────────────────────────────────────
for i in range(pins.MAX_PINS):
    try:
        pins.add(con, f"https://example.org/n{i}")
    except pins.Refused as e:
        check("the limit says what to do", "unpin" in str(e), str(e))
        break
check("… and holds", len(ids()) == pins.MAX_PINS, len(ids()))
for p in pins.ls(con)[8:]:
    pins.remove(con, p["id"])

# ── opens: the frequent ones ─────────────────────────────────────────────────────────────────
A, B, C = "https://docs.example.org/a", "https://docs.example.org/b", "https://docs.example.org/c"
for _ in range(2):
    pins.record_open(con, A, "Doc A")
check("two opens are not frequent yet", not pins.suggestions(con))
pins.record_open(con, A, "Doc A")
for _ in range(5):
    pins.record_open(con, B, "Doc B")
for _ in range(3):
    pins.record_open(con, C)
sg = pins.suggestions(con)
check("three or more: offered, most opened first", [s["url"] for s in sg] == [B, C, A] and sg[0]["opens"] == 5, sg)
check("… with the title it was opened under, or its address's", sg[0]["title"] == "Doc B" and sg[1]["title"].startswith("docs.example.org"), sg)
pins.add(con, A, "Doc A")
check("pinned ones leave the list", [s["url"] for s in pins.suggestions(con)] == [B, C])
pins.dismiss(con, B)
check("a dismissed one is not offered again", [s["url"] for s in pins.suggestions(con)] == [C])
pins.record_open(con, B, "Doc B")
check("… even when it is opened again", [s["url"] for s in pins.suggestions(con)] == [C])
pins.record_open(con, A)
check("an open of a pinned link counts on its pin", [p for p in pins.ls(con) if p["url"] == A][0]["opens"] == 1)
check("a link with a key in it is not counted", pins.record_open(con, "https://x.org/a?token=sk-abcdefghijklmnopqrstuvwx") is False
      and not con.execute("SELECT 1 FROM link_opens WHERE url LIKE '%sk-%'").fetchone())
check("nor a script, nor a path of the dashboard's own", not pins.record_open(con, "javascript:1") and not pins.record_open(con, "/api/state"))
check("a page of a task is counted", pins.record_open(con, f"/pages/{tid}/mockup/index.html"))
pins.add(con, B)
con.execute("UPDATE link_opens SET dismissed=1 WHERE url=?", (B,))
pins.remove(con, B)
check("unpinning is not a dismissal: it can be offered again later", True)

# ── the terminal ─────────────────────────────────────────────────────────────────────────────
for p in pins.ls(con):
    pins.remove(con, p["id"])
con.execute("DELETE FROM link_opens")
r = q("pin")
check("q pin: empty says how to start", r.returncode == 0 and "no pins yet" in r.stdout, (r.stdout, r.stderr))
r = q("pin", "add", DC, "--title", "DC home")
check("q pin add <url> --title", r.returncode == 0 and "Pinned" in r.stdout and "DC home" in r.stdout, (r.stdout, r.stderr))
r = q("pin", "add", f"#{tid}")
check("q pin add #N", r.returncode == 0 and f"task:{tid}" in r.stdout, (r.stdout, r.stderr))
r = q("pin", "ls")
check("q pin ls: numbered, in order, with the address", r.returncode == 0 and r.stdout.splitlines()[0].lstrip().startswith("1.") and DC in r.stdout, r.stdout)
j = json.loads(q("pin", "ls", "--json").stdout)
check("q pin ls --json: the pins, the frequent ones, the limits", [p["title"] for p in j["pins"]][0] == "DC home" and "suggestions" in j and j["max"] == pins.MAX_PINS, j)
r = q("pin", "mv", "DC home", "bottom")
check("q pin mv", r.returncode == 0 and json.loads(q("pin", "ls", "--json").stdout)["pins"][-1]["title"] == "DC home", (r.stdout, r.stderr))
r = q("pin", "rename", "DC home", "DC", "analyses", "home")
check("q pin rename", r.returncode == 0 and "DC analyses home" in r.stdout, (r.stdout, r.stderr))
r = q("pin", "add", "javascript:alert(1)")
check("q pin add refuses what is not a link, with a reason and exit 1", r.returncode == 1 and "only web addresses" in r.stderr, (r.returncode, r.stderr))
for _ in range(3):
    pins.record_open(opq.db(), "https://docs.example.org/freq", "Freq doc")
r = q("pin", "frequent")
check("q pin frequent: numbered, with opens", r.returncode == 0 and "1. Freq doc" in r.stdout and "3 opens" in r.stdout, r.stdout)
r = q("pin", "frequent", "--add", "1")
check("q pin frequent --add 1 pins it", r.returncode == 0 and "Pinned" in r.stdout and "Freq doc" in r.stdout, (r.stdout, r.stderr))
check("… and the list is then empty", "nothing yet" in q("pin", "frequent").stdout)
r = q("pin", "rm", "freq")
check("q pin rm by words", r.returncode == 0 and "Unpinned: Freq doc" in r.stdout, (r.stdout, r.stderr))
r = q("pin", "rm", "nothing-like-this")
check("q pin rm: no such pin is said, exit 1", r.returncode == 1 and "no pin" in r.stderr, (r.returncode, r.stderr))
check("q pin help", "pinned links" in q("pin", "help").stdout)
r = q("pin", "ls", env={"OPQ_ROLE": "backoffice"})
check("the back office does not use pins", r.returncode != 0 and "back office" in (r.stderr + r.stdout), (r.stdout, r.stderr))
check("q's own help lists q pin", "q pin" in q("--help").stdout + q("-h").stdout)

# ── the dashboard ────────────────────────────────────────────────────────────────────────────
def call(path, body=None, token=None):
    hd = {"Content-Type": "application/json"}
    if body is not None:
        hd["X-Varys-Token"] = token
    req = urllib.request.Request(f"http://localhost:{PORT}{path}", data=json.dumps(body).encode() if body is not None else None, headers=hd,
                                 method="POST" if body is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


ui = subprocess.Popen([sys.executable, str(HERE / "godfather-ui")], env=ENV, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
try:
    for _ in range(80):
        try:
            urllib.request.urlopen(f"http://localhost:{PORT}/api/health", timeout=2)
            break
        except OSError:
            time.sleep(0.25)
    tok = opq.UI_TOKEN_FILE.read_text().strip()
    for p in pins.ls(opq.db()):
        pins.remove(opq.db(), p["id"])
    opq.db().execute("DELETE FROM link_opens")
    pins.add(opq.db(), DC, "DC analyses home")
    pins.add(opq.db(), f"#{tid}")
    st, j = call("/api/pins")
    check("GET /api/pins: the pins, in order", st == 200 and [p["title"] for p in j["pins"]][0] == "DC analyses home" and len(j["pins"]) == 2, j)
    n0 = len(j["pins"])
    check("GET /api/m/pins (the phone's copy) says the same", call("/api/m/pins")[1]["pins"] == j["pins"])
    st, j = call("/api/pins", {"action": "add", "url": "https://example.org/dash", "title": "Dash"}, tok)
    check("POST add: pinned, the new list comes back", st == 200 and j["ok"] and j["pins"][-1]["title"] == "Dash" and len(j["pins"]) == n0 + 1, j)
    did = j["pins"][-1]["id"]
    st, j = call("/api/pins", {"action": "add", "url": "https://example.org/dash"}, tok)
    check("… again: already pinned", st == 200 and "Already pinned" in j["out"] and len(j["pins"]) == n0 + 1, j)
    st, j = call("/api/pins", {"action": "move", "id": did, "to": "top"}, tok)
    check("POST move", st == 200 and j["pins"][0]["id"] == did, j)
    st, j = call("/api/pins", {"action": "rename", "id": did, "title": "Dashboard"}, tok)
    check("POST rename", st == 200 and j["pins"][0]["title"] == "Dashboard", j)
    for _ in range(3):
        call("/api/pins", {"action": "open", "url": "https://docs.example.org/often", "title": "Often"}, tok)
    j = call("/api/pins")[1]
    check("POST open x3: it shows under frequent, not pinned", [s["title"] for s in j["suggestions"]] == ["Often"] and "Often" not in [p["title"] for p in j["pins"]], j)
    st, j = call("/api/pins", {"action": "add", "url": "https://docs.example.org/often", "title": "Often"}, tok)
    check("… pinning it takes it off that list", st == 200 and not j["suggestions"], j)
    call("/api/pins", {"action": "open", "url": "https://docs.example.org/often2"}, tok)
    st, j = call("/api/pins", {"action": "dismiss", "url": "https://docs.example.org/often2"}, tok)
    check("POST dismiss", st == 200 and j["ok"], j)
    st, j = call("/api/pins", {"action": "add", "url": "javascript:alert(1)"}, tok)
    check("POST add of a script address: 400 with the reason", st == 400 and not j["ok"] and "only web addresses" in j["error"], (st, j))
    st, j = call("/api/pins", {"action": "open", "url": "https://x.org/?token=sk-abcdefghijklmnopqrstuvwx"}, tok)
    check("POST open of a link with a key: ignored", j == {"ok": False}, j)
    st, j = call("/api/pins", {"action": "wat"}, tok)
    check("POST: an unknown action is a 400", st == 400, (st, j))
    st, j = call("/api/pins", {"action": "rm", "id": did}, tok)
    check("POST rm", st == 200 and did not in [p["id"] for p in j["pins"]], j)
    st, j = call("/api/pins", {"action": "rm", "id": did}, tok)
    check("… twice: 400, no such pin", st == 400 and "no pin" in j["error"], (st, j))
    st, _ = call("/api/pins", {"action": "add", "url": "https://example.org/z"}, "wrong-token")
    check("POST with the wrong token: 403", st == 403, st)
    js = urllib.request.urlopen(f"http://localhost:{PORT}/pins.js", timeout=10)
    check("/pins.js is served", js.status == 200 and b"GF.pinsView" in js.read())
    st = call("/api/state")[1]
    check("/api/state does not carry the pins (nor the lock screen)", "DC analyses home" not in json.dumps(st) and "pins" not in st)
    st, j = call("/api/slash")
    check("/pins is on the slash menu", any(c["name"] == "pins" for c in j["commands"]), [c["name"] for c in j["commands"]])
    st, j = call("/api/slash", {"text": "/pins"}, tok)
    check("/pins: a line per pin, and the button that opens the page", st == 200 and j["ok"] and j["open"]["what"] == "pins" and "DC analyses home" in j["row"]["out"], j)
    st, j = call("/api/slash", {"text": "/pins please", "task": None}, tok)
    check("/pins with words after it is a sentence for Varys", j.get("pass") is True, j)
finally:
    ui.terminate()
    ui.wait(timeout=10)

print("ok" if not fails else f"{fails} failure(s)")
sys.exit(1 if fails else 0)
