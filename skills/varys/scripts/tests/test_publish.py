#!/usr/bin/env python3
"""Pages (Artifacts) made on another account are published on main, by a cheap helper (GF-29).

A queue session on the second account
can't publish an Artifact (the gate stops it and says what to do); it runs `q artifact <file>`, which records a
request. The dispatcher starts a small publisher session on main (Haiku, the cheapest model) while requests wait,
tells it about new ones, and closes it after an idle hour. The publisher reads and publishes each page, then
`q artifact-done <n> <url>` puts the link on the request and on the task (its Made list); an update of the same
page keeps its link. Run: tests/sandbox.sh python3 tests/test_publish.py"""
import os as _o, pwd as _pw, sys as _s  # #430 home guard: tests write fake logins under HOME, so never a real one
_h, _sb = _o.path.realpath(_o.environ.get("HOME") or "/nonexistent"), _o.path.realpath(_o.environ.get("SANDBOX") or "/nonexistent")
if not _o.environ.get("SANDBOX") or not (_h + "/").startswith(_sb + "/") or _h == _o.path.realpath(_pw.getpwuid(_o.getuid()).pw_dir):
    raise SystemExit("REFUSING to run %s: it writes fake logins under HOME (%s). Run it in a sandbox: tests/sandbox.sh python3 %s (or tests/run-unit.sh <name>)" % (_s.argv[0], _h, _s.argv[0]))
import json
import os
import subprocess
import sys
import tempfile
import time
from importlib.machinery import SourceFileLoader
from pathlib import Path

TMP = tempfile.mkdtemp()
Path(f"{TMP}/main").mkdir(); Path(f"{TMP}/second").mkdir()
Path(f"{TMP}/config").write_text(f"ACCOUNTS=main={TMP}/main,second={TMP}/second\nGODFATHER_ACCOUNT=main\n")
ENV = {**os.environ, "OPQ_DB": f"{TMP}/q.db", "OPQ_STATE": f"{TMP}/state", "OPQ_CONFIG": f"{TMP}/config", "OPQ_DATA": TMP, "OPQ_NO_KICK": "1"}
for k in ("OPQ_TASK", "OPQ_ROLE", "OPQ_SESSION", "OPQ_UNATTENDED", "CLAUDE_CONFIG_DIR"):
    ENV.pop(k, None)
os.environ.update({k: v for k, v in ENV.items() if k.startswith("OPQ_")})
HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
import opq  # noqa: E402

fails = 0


def check(name, got, want):
    global fails
    if got != want:
        fails += 1
        print(f"FAIL {name}: got {got!r}, want {want!r}")


def q(*a, env=None):
    r = subprocess.run([sys.executable, str(HERE / "q"), *a], env={**ENV, **(env or {})}, capture_output=True, text=True)
    return r.returncode, r.stdout + r.stderr


def gate(tool, inp, account_dir=None):
    env = {**ENV, "OPQ_UNATTENDED": "1", "OPQ_TASK": "1", "OPQ_SESSION": "q1-page"}
    if account_dir:
        env["CLAUDE_CONFIG_DIR"] = account_dir
    r = subprocess.run([sys.executable, str(HERE / "q-gate"), "pretool"], input=json.dumps({"tool_name": tool, "tool_input": inp, "cwd": TMP}),
                       env=env, capture_output=True, text=True)
    return json.loads(r.stdout) if r.stdout.strip() else None


page = Path(TMP) / "report.html"
page.write_text("<title>Weekly report</title><h1>hi</h1>")
q("add", "a page for the team", "--go")

# ── the gate: on second, publishing is stopped and redirected; reads and main are untouched ──
d = gate("Artifact", {"file_path": str(page)}, f"{TMP}/second")
reason = (d or {}).get("hookSpecificOutput", {}).get("permissionDecisionReason", "")
check("second can't publish", (d or {}).get("hookSpecificOutput", {}).get("permissionDecision"), "deny")
check("… and is told to run q artifact", "q artifact " in reason and "main" in reason, True)
check("an update (url) on second is stopped too", (gate("Artifact", {"file_path": str(page), "url": "https://claude.ai/artifact/x"}, f"{TMP}/second") or {})
      .get("hookSpecificOutput", {}).get("permissionDecision"), "deny")
check("reading an artifact on second is fine", gate("Artifact", {"action": "read", "url": "https://claude.ai/artifact/x"}, f"{TMP}/second"), None)
check("main publishes as before", gate("Artifact", {"file_path": str(page)}), None)

# ── q artifact: a request ──
code, out = q("artifact", str(page), env={"OPQ_TASK": "1", "OPQ_SESSION": "q1-page"})
check("q artifact queues it", (code, "queued" in out and "main" in out), (0, True))
con = opq.db()
r = con.execute("SELECT * FROM artifacts").fetchone()
check("the request: task, path, title from <title>, a default icon, pending", (r["task_id"], r["path"], r["title"], r["icon"], r["status"], r["url"]),
      (1, str(page), "Weekly report", "page", "pending", None))
check("a missing file is refused", q("artifact", f"{TMP}/nope.html")[0] != 0, True)
(Path(TMP) / "x.png").write_bytes(b"x")
check("only a page (.html, .md) is taken", q("artifact", f"{TMP}/x.png")[0] != 0, True)
big = Path(TMP) / "big.html"; big.write_text("<title>Big</title>" + "x" * (310 * 1024))
code, out = q("artifact", str(big))
check("a page too big to read whole is refused, with what to do", (code != 0, "embedding" in out), (True, True))
code, out = q("artifacts", "--pending")
check("the publisher's list names it, with its icon", str(page) in out and "page" in out and f"#{r['id']}" in out, True)

# ── published: the link goes on the request and the task ──
code, out = q("artifact-done", str(r["id"]), "https://claude.ai/artifact/abc123", env={"OPQ_ROLE": "publisher"})
r = con.execute("SELECT * FROM artifacts WHERE id=?", (r["id"],)).fetchone()
check("done: the link is kept", (code, r["status"], r["url"]), (0, "done", "https://claude.ai/artifact/abc123"))
made = [m.get("url") for m in opq.task_timeline(con, 1)["made"]]
check("… and shows on the task's Made list", "https://claude.ai/artifact/abc123" in made, True)
check("… and q artifacts shows it", "abc123" in q("artifacts")[1], True)

# ── an update of the same page keeps its link ──
code, out = q("artifact", str(page), "--title", "Weekly report v2", env={"OPQ_TASK": "1"})
r2 = con.execute("SELECT * FROM artifacts ORDER BY id DESC").fetchone()
check("an update is a new request to the same link", (r2["status"], r2["url"], r2["title"]), ("pending", "https://claude.ai/artifact/abc123", "Weekly report v2"))
code, out = q("artifact-fail", str(r2["id"]), "the tool refused it")
r2 = con.execute("SELECT * FROM artifacts WHERE id=?", (r2["id"],)).fetchone()
check("a failure is recorded with why", (r2["status"], r2["note"]), ("failed", "the tool refused it"))
check("a failure shows on the task's timeline", any("publish" in (e["text"] or "").lower() for e in con.execute("SELECT * FROM events WHERE task_id=1 AND kind='artifact'")), True)

# ── the dispatcher keeps a publisher on main while pages wait ──
sys.argv = ["q-dispatch"]
qd = SourceFileLoader("qdispatch", str(HERE / "q-dispatch")).load_module()
CLOCK = [time.time()]
opq.now = lambda: CLOCK[0]
ran, typed, closed, SESS = [], [], [], {}
qd.rc = lambda cmd, account=None, extra_env=None, timeout=180: (ran.append((cmd, account, extra_env)), subprocess.CompletedProcess(cmd, 0, "", ""))[1]
qd.type_message = lambda s, text: typed.append((s, text))
qd.close = lambda name, account, now_flag=False: closed.append(name)
qd.log = lambda m: None
opq.open_sessions = lambda: dict(SESS)
IDLE_SINCE = CLOCK[0] - 120  # the publisher went idle two minutes before the first tick
opq.claude_in = lambda name: {"status": "idle", "updatedAt": IDLE_SINCE * 1000, "pid": 1} if name in SESS else None
cfg = opq.config()
q("artifact", str(page), env={"OPQ_TASK": "1"})                      # one waiting
qd.tend_publisher(con, cfg, "ok")
cmd = ran[-1][0] if ran else []
check("a page waits: a publisher starts on main", (len(ran), ran[0][1] if ran else None), (1, "main"))
check("… on Haiku, the cheapest model", cmd[cmd.index("--model") + 1] if "--model" in cmd else None, "haiku")
check("… under the gate, with its brief", "--settings" in cmd and any("q artifacts --pending" in c for c in cmd), True)
check("… as the publisher", (ran[0][2] or {}).get("OPQ_ROLE"), "publisher")
SESS[qd.PUB] = "%1"
qd.tend_publisher(con, cfg, "ok")
check("running: not started twice, not told about what it was started for", (len(ran), len(typed)), (1, 0))
q("artifact", str(page), env={"OPQ_TASK": "1"})                      # a new one while it runs
qd.tend_publisher(con, cfg, "ok")
qd.tend_publisher(con, cfg, "ok")
check("a new page: it is told, once", (len(typed), "q artifacts --pending" in (typed[0][1] if typed else "")), (1, True))
con.execute("UPDATE artifacts SET status='done', url='https://claude.ai/artifact/abc123'")
CLOCK[0] += 30 * 60
qd.tend_publisher(con, cfg, "ok")
check("nothing left, idle half an hour: still open", closed, [])
CLOCK[0] += 40 * 60
qd.tend_publisher(con, cfg, "ok")
check("nothing left, idle an hour: closed", closed, [qd.PUB])
SESS.clear()
q("artifact", str(page), env={"OPQ_TASK": "1"})
n = len(ran)
qd.tend_publisher(con, cfg, "critical")
check("the machine critical: no publisher started", len(ran), n)

print("publish ok" if not fails else f"{fails} failure(s)")
sys.exit(1 if fails else 0)
