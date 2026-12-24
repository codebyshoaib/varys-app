#!/usr/bin/env python3
"""#47, goal notes: the small door Varys Canvas uses. canvas-link.json (readable by the operator only) holds the
dashboard's own address and a key that can do three things: read one goal, tick or reopen a step right under it, undo that.
The key opens nothing else, nothing but this computer may use it, a step of another goal is refused, a step with open items
under it asks first, and the dashboard says whether a Canvas that can open goals answers. A list change is news for the
stream. Every name here is made up.

Run: tests/run-unit.sh canvas_link"""
from __future__ import annotations
import os as _o, pwd as _pw, sys as _s  # #430 home guard: tests write fake logins under HOME, so never a real one
_h, _sb = _o.path.realpath(_o.environ.get("HOME") or "/nonexistent"), _o.path.realpath(_o.environ.get("SANDBOX") or "/nonexistent")
if not _o.environ.get("SANDBOX") or not (_h + "/").startswith(_sb + "/") or _h == _o.path.realpath(_pw.getpwuid(_o.getuid()).pw_dir):
    raise SystemExit("REFUSING to run %s: it writes fake logins under HOME (%s). Run it in a sandbox: tests/sandbox.sh python3 %s (or tests/run-unit.sh <name>)" % (_s.argv[0], _h, _s.argv[0]))

import http.server
import json
import os
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


T = Path(tempfile.mkdtemp())
(T / "main").mkdir()
PORT, CANVAS = free_port(), free_port()
(T / "config").write_text(f"ACCOUNTS=main={T}/main\nGODFATHER_ACCOUNT=main\nUI_PORT={PORT}\nCANVAS_PORT={CANVAS}\nPRESET=engineer\n")
ENV = {**os.environ, "OPQ_DB": f"{T}/q.db", "OPQ_STATE": f"{T}/state", "OPQ_CONFIG": f"{T}/config", "OPQ_DATA": str(T), "OPQ_NO_KICK": "1"}
for k in ("OPQ_TASK", "OPQ_ROLE", "OPQ_SESSION", "OPQ_UNATTENDED"):
    ENV.pop(k, None)
    os.environ.pop(k, None)
os.environ.update({k: v for k, v in ENV.items() if k.startswith("OPQ_")})
HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
sys.argv = ["q-dispatch"]
import opq  # noqa: E402
import opq_canvas as X  # noqa: E402
import opq_lists as L  # noqa: E402

fails = 0


def check(name, ok, got=None):
    global fails
    if ok:
        print("ok  ", name)
    else:
        fails += 1
        print(f"FAIL {name}" + (f": {got!r}"[:700] if got is not None else ""))


con = opq.db()
plain = L.new_list(con, "Errands", who="godfather")
L.add_item(con, plain, "Buy printer paper", who="you", actor="godfather")
g1 = L.add_goal(con, "Open the spring fair stall", due="2099-01-15", who="you", actor="godfather")["n"]
s1 = L.add_item(con, "goals", "Print the price list", who="you", actor="godfather", under=g1, due="2099-01-02")["n"]
s2 = L.add_item(con, "goals", "Paint the sign", who="you", actor="godfather", under=g1, due="2099-01-01", milestone=True)["n"]
k1 = L.add_item(con, "goals", "The front", who="you", actor="godfather", under=s2)["n"]
k2 = L.add_item(con, "goals", "The back", who="you", actor="godfather", under=s2)["n"]
g2 = L.add_goal(con, "Learn the ukulele", who="you", actor="godfather")["n"]
o1 = L.add_item(con, "goals", "First lesson", who="you", actor="godfather", under=g2)["n"]
row = lambda n: dict(opq.db().execute("SELECT i.* FROM list_items i JOIN lists l ON l.id=i.list_id WHERE l.slug='goals' AND i.n=?", (n,)).fetchone())  # noqa: E731

ui = subprocess.Popen([sys.executable, str(HERE / "varys-ui")], env=ENV, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
BASE = f"http://127.0.0.1:{PORT}"


def call(path, body=None, headers=None):
    rq = urllib.request.Request(BASE + path, None if body is None else json.dumps(body).encode(), {"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(rq, timeout=15) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            return e.code, json.loads(raw)
        except ValueError:
            return e.code, raw.decode(errors="replace")


fake = None
try:
    for _ in range(60):
        try:
            call("/api/build")
            break
        except Exception:  # noqa: BLE001
            time.sleep(0.25)

    # ── the link file ─────────────────────────────────────────────────────────────────────────
    f = T / "canvas-link.json"
    link = json.loads(f.read_text())
    check("the dashboard writes the link file beside its config", link.get("url") == BASE and len(link.get("key") or "") >= 24, link)
    check("… readable by the operator only", stat.S_IMODE(f.stat().st_mode) == 0o600, oct(f.stat().st_mode))
    tok = (T / "ui-token").read_text().strip()
    check("… with a key that isn't the dashboard's own", link["key"] != tok and set(link) == {"url", "key"})
    f.chmod(0o644)
    again = X.link(opq.config())
    check("a second start keeps the key and closes the file again", again == link and stat.S_IMODE(f.stat().st_mode) == 0o600, again)
    f.write_text("not json")
    check("a broken file is written new", len(X.link(opq.config())["key"]) >= 24)
    link = json.loads(f.read_text())
    KEY = {"X-Varys-Canvas-Key": link["key"]}
    A = f"/api/canvas/goal/goals/{g1}"

    # ── who may ask ───────────────────────────────────────────────────────────────────────────
    check("no key: refused", call(A)[0] == 403)
    check("a wrong key: refused", call(A, headers={"X-Varys-Canvas-Key": "x" * 32})[0] == 403)
    check("the dashboard's own token isn't the key", call(A, headers={"X-Varys-Token": tok, "X-Varys-Canvas-Key": tok})[0] == 403)
    check("a wrong key can't tick", call(A, {"action": "tick", "n": s1}, {"X-Varys-Canvas-Key": "nope"})[0] == 403 and row(s1)["status"] == "open")
    check("a request that came through the phone link is refused, key or not", call(A, headers={**KEY, "X-Forwarded-For": "100.64.0.9"})[0] == 403
          and call(A, headers={**KEY, "Tailscale-User-Login": "someone@example.com"})[0] == 403)
    for path, body in (("/api/lists/item", {"action": "tick", "list": "goals", "n": s1}), ("/api/act", {"action": "approve", "id": 1}),
                       ("/api/chat", {"text": "hello"}), ("/api/config", {}), ("/api/slash", {"text": "/pause"})):
        code, j = call(path, body, {**KEY, "X-Varys-Token": link["key"]})
        check(f"the key opens nothing else: {path}", code == 403, (code, j))
    check("… and ticked nothing", row(s1)["status"] == "open")

    # ── reading a goal ────────────────────────────────────────────────────────────────────────
    code, j = call(A, headers=KEY)
    check("a goal with its steps, by day", code == 200 and (j["list"], j["n"], j["text"], j["due"]) == ("goals", g1, "Open the spring fair stall", "2099-01-15")
          and [s["n"] for s in j["steps"]] == [s2, s1] and (j["done"], j["all"], j["top"]) == (0, 2, False), (code, j))
    check("… each with its words, day, camp and whether it is closed", j["steps"][0] == {"n": s2, "text": "Paint the sign", "due": "2099-01-01",
          "milestone": True, "closed": False, "note": ""}, j["steps"][0])
    check("… and no other goal's", "First lesson" not in json.dumps(j) and "Learn the ukulele" not in json.dumps(j))
    for bad in ("goals/999", f"goals/{s1}", "errands/1", "nothing/1", "goals/x", "goals", f"goals/{g1}/more"):
        code, j = call("/api/canvas/goal/" + bad, headers=KEY)
        check(f"not a goal: {bad}", code == 404 and j.get("gone") is True, (code, j))

    # ── ticking ───────────────────────────────────────────────────────────────────────────────
    code, j = call(A, {"action": "tick", "n": s1}, KEY)
    check("a tick ticks the list and answers with the goal", code == 200 and row(s1)["status"] == "done" and j["goal"]["done"] == 1 and j["undo"], (code, j))
    ev = opq.db().execute("SELECT * FROM list_events WHERE item_id=? ORDER BY id DESC", (row(s1)["id"],)).fetchone()
    check("… recorded as the operator's", ev["action"] == "tick" and ev["actor"] == "operator", dict(ev))
    undo = j["undo"]
    code, j = call(f"/api/canvas/goal/goals/{g2}", {"action": "undo", "undo": undo}, KEY)
    check("another goal can't undo it", code == 400 and row(s1)["status"] == "done", (code, j))
    code, j = call(A, {"action": "undo", "undo": undo}, KEY)
    check("Undo puts it back", code == 200 and row(s1)["status"] == "open" and j["goal"]["done"] == 0, (code, j))
    check("… once", call(A, {"action": "undo", "undo": undo}, KEY)[0] == 400)
    check("… and only what was ticked here", call(A, {"action": "undo", "was": [{"n": s1, "status": "dropped"}]}, KEY)[0] == 400 and row(s1)["status"] == "open")
    code, j = call(A, {"action": "tick", "n": s2}, KEY)
    check("open items under a step: it asks, with their numbers", code == 409 and sorted(j["open"]) == sorted([k1, k2]) and row(s2)["status"] == "open", (code, j))
    code, j = call(A, {"action": "tick", "n": s2, "all": True}, KEY)
    check("… all: they go with it", code == 200 and {row(n)["status"] for n in (s2, k1, k2)} == {"done"}, (code, j))
    code, j = call(A, {"action": "undo", "undo": j["undo"]}, KEY)
    check("… and Undo brings them all back", code == 200 and {row(n)["status"] for n in (s2, k1, k2)} == {"open"}, (code, j))
    L.set_status(con, "goals", [s1], "tick", who="operator")
    code, j = call(A, {"action": "reopen", "n": s1}, KEY)
    check("reopen", code == 200 and row(s1)["status"] == "open", (code, j))
    for what, body in (("a step of another goal", {"action": "tick", "n": o1}), ("the goal itself", {"action": "tick", "n": g1, "all": True}),
                       ("an item two levels down", {"action": "tick", "n": k1}), ("no such item", {"action": "tick", "n": 999}), ("no number", {"action": "tick"})):
        code, j = call(A, body, KEY)
        check(f"refused: {what}", code == 404 and "goal" not in j, (code, j))
    check("… nothing moved", {row(n)["status"] for n in (o1, g1, k1)} == {"open"})
    for act in ("drop", "task", "add", "decide", "edit", ""):
        check(f"no other action: {act or 'none'}", call(A, {"action": act, "n": s1, "text": "x"}, KEY)[0] == 400 and row(s1)["status"] == "open")
    L.wait(con, "goals", s1, "the school", who="operator")
    check("a step that waits says on whom", next(s for s in call(A, headers=KEY)[1]["steps"] if s["n"] == s1)["note"].lower().startswith("waiting on the school"))

    # ── a goal that changes ───────────────────────────────────────────────────────────────────
    L.rename(con, "goals", "Big goals", who="operator")
    L.edit(con, "goals", g1, text="The big fair", who="operator")
    check("the address holds after the list and the goal are renamed", call(A, headers=KEY)[1]["text"] == "The big fair")
    L.set_status(con, "goals", [g2], "drop", who="operator", all_=True)
    code, j = call(f"/api/canvas/goal/goals/{g2}", headers=KEY)
    check("a dropped goal is gone", code == 404 and j["gone"] is True, (code, j))

    # ── the stream hears of a list change ─────────────────────────────────────────────────────
    import importlib.machinery, importlib.util  # noqa: E401
    ld = importlib.machinery.SourceFileLoader("varys_ui", str(HERE / "varys-ui"))
    ui_mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("varys_ui", ld))
    ld.exec_module(ui_mod)
    a = ui_mod.queue_sig(con)
    check("nothing changed: the same word", ui_mod.queue_sig(con) == a)
    L.set_status(con, "goals", [s1], "reopen", who="operator")
    check("a list change is news", ui_mod.queue_sig(con) != a)

    # ── is there a Canvas that can open goals? ────────────────────────────────────────────────
    st = lambda: call("/api/canvas")[1]  # noqa: E731
    check("no Canvas has ever answered: none", st() == {"goals": "none", "port": CANVAS}, st())

    class Fake(http.server.BaseHTTPRequestHandler):
        old = True

        def log_message(self, *a):
            pass

        def do_GET(self):
            ok = self.path == "/api/goals" and not Fake.old
            b = b'{"goals": true}' if ok else b"not found\n"
            self.send_response(200 if ok else 404)
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)

    def up():
        s = http.server.ThreadingHTTPServer(("127.0.0.1", CANVAS), Fake)
        threading.Thread(target=s.serve_forever, daemon=True).start()
        return s

    fake = up()
    time.sleep(X.FRESH + 0.2)
    check("an old Canvas that can't open goals: none", st()["goals"] == "none")
    Fake.old = False
    time.sleep(X.FRESH + 0.2)
    check("one that can: on", st() == {"goals": "on", "port": CANVAS}, st())
    fake.shutdown(); fake.server_close(); fake = None
    time.sleep(X.FRESH + 0.2)
    check("it stopped: off, so the button can say why", st()["goals"] == "off", st())
    Fake.old = True
    fake = up()
    time.sleep(X.FRESH + 0.2)
    check("an old one came back: none again", st()["goals"] == "none")
    conf = (T / "config").read_text()
    key = {X.HEADER: X._read()["key"]}
    check("the key still opens the goal", call(A, headers=key)[0] == 200)
    (T / "config").write_text(conf + "CANVAS=off\n")
    check("CANVAS=off in the settings: the key opens nothing at once", call(A, headers=key)[0] == 403)
    check("… no button, and the link file goes", st() == {"goals": "none", "port": 0} and not f.exists(), st())
    (T / "config").write_text(conf)
    check("on again: a new link file, without a restart", st()["port"] == CANVAS and f.exists() and call(A, headers={X.HEADER: X._read()["key"]})[0] == 200)
    check("CANVAS=off: no port, no link file", X.port({"CANVAS": "off"}) == 0 and X.link({"CANVAS": "off", "UI_PORT": "1"}) is None and not f.exists())
finally:
    ui.kill()
    if fake:
        fake.shutdown()
log = ui.stdout.read() if ui.stdout else ""
check("the key is never printed", link["key"] not in log, log[-300:])
print("FAILED" if fails else "all ok", fails)
sys.exit(1 if fails else 0)
