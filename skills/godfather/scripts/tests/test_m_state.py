#!/usr/bin/env python3
"""#215: the phone reads little. /api/m/state is only what the phone draws (each task's stage, priority, size and account;
the bars; Varys's lamp; the decisions with their cards, long text cut, no commands; the piles), a fraction of
/api/state; text answers go gzip-compressed to a browser that asks (and plain to one that doesn't); the chat stream says
"queue" when a task or a decision changes, so the phone reads its state then instead of every 8 s; /m carries the
accounts' names for the table; /scene.js (the scene's layout, moved out of the desk page) is served.

Against a throwaway queue (tests/scene_sample.py) and a real dashboard on a port of its own. Run: tests/run-unit.sh m_state"""
from __future__ import annotations
import os as _o, pwd as _pw, sys as _s  # #430 home guard: tests write fake logins under HOME, so never a real one
_h, _sb = _o.path.realpath(_o.environ.get("HOME") or "/nonexistent"), _o.path.realpath(_o.environ.get("SANDBOX") or "/nonexistent")
if not _o.environ.get("SANDBOX") or not (_h + "/").startswith(_sb + "/") or _h == _o.path.realpath(_pw.getpwuid(_o.getuid()).pw_dir):
    raise SystemExit("REFUSING to run %s: it writes fake logins under HOME (%s). Run it in a sandbox: tests/sandbox.sh python3 %s (or tests/run-unit.sh <name>)" % (_s.argv[0], _h, _s.argv[0]))

import gzip
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

TMP = Path(tempfile.mkdtemp())
for d in ("main", "second"):
    (TMP / d).mkdir()
with socket.socket() as s:
    s.bind(("127.0.0.1", 0))
    PORT = s.getsockname()[1]
(TMP / "config").write_text(f"ACCOUNTS=main={TMP}/main,second={TMP}/second\nGODFATHER_ACCOUNT=main\nUI_PORT={PORT}\nPRESET=engineer\n")
ENV = {**os.environ, "OPQ_DB": f"{TMP}/q.db", "OPQ_STATE": f"{TMP}/state", "OPQ_CONFIG": f"{TMP}/config", "OPQ_DATA": str(TMP),
       "OPQ_NO_KICK": "1", "OPQ_STREAM_SECONDS": "30"}
for k in ("OPQ_TASK", "OPQ_ROLE", "OPQ_SESSION", "OPQ_UNATTENDED"):
    ENV.pop(k, None)
os.environ.update({k: v for k, v in ENV.items() if k.startswith("OPQ_")})
HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
import opq  # noqa: E402

fails = 0


def check(name, ok, detail=""):
    global fails
    if ok:
        print("ok  ", name)
    else:
        fails += 1
        print(f"FAIL {name}: {detail!r}"[:600])


def get(path, gz=False):
    req = urllib.request.Request(f"http://localhost:{PORT}{path}", headers={"Accept-Encoding": "gzip"} if gz else {})
    with urllib.request.urlopen(req, timeout=10) as r:
        return r.status, dict(r.headers), r.read()


subprocess.run([sys.executable, str(HERE / "tests" / "scene_sample.py")], env=ENV, check=True, capture_output=True)
# a decision with a long text and a command: the phone gets the words cut and no command
con = opq.db()
tid = con.execute("SELECT id FROM tasks WHERE status='parked' ORDER BY id LIMIT 1").fetchone()[0]
con.execute("INSERT INTO needs(task_id, session, category, action, status, created_at, kind, ask, risk, card) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (tid, "w", "production", "production: " + "a very long step " * 60, "open", time.time(), "production", "Ship it", "low",
             json.dumps({"cmd": "git push origin main && ./setup.sh --yes"})))
con.commit()

ui = subprocess.Popen([sys.executable, str(HERE / "godfather-ui")], env=ENV, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
try:
    for _ in range(80):
        try:
            urllib.request.urlopen(f"http://localhost:{PORT}/api/health", timeout=2)
            break
        except OSError:
            time.sleep(0.25)
    _, _, full = get("/api/state")
    code, head, body = get("/api/m/state")
    m = json.loads(body)
    check("/api/m/state answers", code == 200 and isinstance(m.get("tasks"), list) and m["tasks"], code)
    check("… only what the phone draws (#453: and whether Varys is stuck; #276: and the Lists badge's two counts)", set(m) == {"now", "paused", "godfather", "gf_stuck", "accounts", "tasks", "archive", "needs_view", "health", "who", "persona",
                                                     "mon_new", "lists", "nodes"}, sorted(m))
    check("#225: nothing new in the monitors' inboxes: the chip's numbers are 0", m.get("mon_new") == {"count": 0, "monitors": 0}, m.get("mon_new"))
    t0 = m["tasks"][0]
    check("… a task: its stage, priority, size and account, no plan or brief", {"id", "status", "prio", "size", "session_account", "pick", "score"} <= set(t0)
          and not {"plan_summary", "brief", "body", "plan_path", "wake", "line_others"} & set(t0), sorted(t0))
    st = json.loads(full)
    check("… every task the table shows", len(m["tasks"]) == len(st["tasks"]), (len(m["tasks"]), len(st["tasks"])))
    check("… the bars: each account's usage and caps", all({"name", "usage", "caps", "launch_cap", "hard_cap"} <= set(a) for a in m["accounts"])
          and len(m["accounts"]) == 2, m["accounts"][:1])
    check("… the piles", m["archive"] == st["archive"], (m["archive"], st["archive"]))
    rows = m["needs_view"]["rows"]
    check("… the decisions, as many as Needs you has", len(rows) == len(st["needs_view"]["rows"]), (len(rows), len(st["needs_view"]["rows"])))
    mine = next(r for r in rows if r["task"] == tid)
    check("… a decision's long text cut, its card without the command (Details has them)", len(mine["text"]) <= 281
          and all("cmd" not in c for c in mine["cards"]) and mine["cards"] and len(mine["cards"][-1].get("text") or "") <= 281,
          (len(mine["text"]), mine["cards"]))
    check(f"… a fraction of /api/state ({len(body)} of {len(full)} bytes)", len(body) * 2 < len(full), (len(body), len(full)))
    code, head, zbody = get("/api/m/state", gz=True)
    check("gzip to a browser that asks: Content-Encoding, Vary, the length on the wire", head.get("Content-Encoding") == "gzip"
          and head.get("Vary") == "Accept-Encoding" and int(head.get("Content-Length")) == len(zbody), head)
    check("… and it unpacks to the same answer's shape", set(json.loads(gzip.decompress(zbody))) == set(m))
    code, head, js = get("/common.js", gz=True)
    check(f"… scripts too (common.js {len(js)} bytes on the wire)", head.get("Content-Encoding") == "gzip" and len(js) < 150_000, (head.get("Content-Encoding"), len(js)))
    code, head, _ = get("/common.js")
    check("… plain to one that doesn't ask", "Content-Encoding" not in head, head)
    # #225: new items in two inboxes (and a third monitor with none): the phone's chip says how many and from how many monitors
    import opq_monitor as mon
    mc = opq.db()
    a_, b_ = (mon.set_status(mc, mon.add(mc, n_, "command", "x", kind="inbox", group="G", when="every 15m")["id"], "on") for n_ in ("Sheet rows", "Pull nudge"))
    mon.set_status(mc, mon.add(mc, "Empty inbox", "command", "x", kind="inbox", when="every 15m")["id"], "on")
    mc.executemany("INSERT INTO monitor_items(monitor_id, key, at, found_at, text) VALUES (?,?,?,?,?)",
                   [(a_["id"], "r1", time.time() - 60, time.time(), "a"), (a_["id"], "r2", time.time() - 50, time.time(), "b"),
                    (b_["id"], "p1", time.time() - 40, time.time(), "c")])
    mc.commit()
    m2 = json.loads(get("/api/m/state")[2])
    check("#225: new items: the chip's numbers, how many and from how many monitors", m2.get("mon_new") == {"count": 3, "monitors": 2}, m2.get("mon_new"))
    mon.mark_seen(mc, a_["id"])
    mc.commit()
    m2 = json.loads(get("/api/m/state")[2])
    check("… one monitor marked seen: the other's", m2.get("mon_new") == {"count": 1, "monitors": 1}, m2.get("mon_new"))
    code, head, js = get("/scene.js")
    check("/scene.js: the scene's layout, served", code == 200 and b"window.SCENE" in js and b"function layout(S)" in js, code)
    code, head, page = get("/m?app")
    check("/m carries the accounts' names for the table", b'name="gf-accounts" content="[&quot;main&quot;, &quot;second&quot;]"' in page, page[:600])

    # the stream: "queue" when a task changes
    events, got = [], threading.Event()

    def read():
        with urllib.request.urlopen(urllib.request.Request(f"http://localhost:{PORT}/api/chat/stream"), timeout=30) as r:
            ev = {}
            for raw in r:
                line = raw.decode().rstrip("\n")
                if line.startswith("event: "):
                    ev["event"] = line[7:]
                elif line == "" and ev:
                    events.append(ev["event"])
                    ev = {}
                    if "queue" in events:
                        got.set()
                        return
    th = threading.Thread(target=read, daemon=True)
    th.start()
    time.sleep(3)
    check("the stream: no \"queue\" while nothing changes", events[:1] == ["hello"] and "queue" not in events, events)
    c2 = opq.db()
    c2.execute("UPDATE tasks SET updated_at=? WHERE id=?", (time.time() + 1, tid))
    c2.commit()
    got.wait(8)
    check("… \"queue\" when a task changes (the phone reads its state then)", "queue" in events, events)
finally:
    ui.terminate()
    ui.wait(timeout=10)

print("all ok" if not fails else f"{fails} failed")
sys.exit(1 if fails else 0)
