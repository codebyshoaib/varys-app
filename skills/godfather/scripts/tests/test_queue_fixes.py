#!/usr/bin/env python3
"""#20, queue fixes round two, against a throwaway queue (nothing real is launched, closed or typed into):

  (b) a loose need (one with no task, e.g. Varys's) can be approved or closed: `q approve --need N` lets
      that session through the gate for 3 hours (a fake Varys session is blocked, approved, let through);
      `q decline --need N` closes any open need with a note; `q needs` and `q misses` name the commands
  (c) a launch into a folder under TRUST_DIRS passes rc-new --trust; a launch that still stops at a startup
      question (rc-new exit 2) closes the stuck session and parks the task with the reason
  (d) a hold that names #N releases itself once every #N named has stopped (parked, done, dropped) since the
      hold; one named before it stopped, or with no #N, stays
  (e) a usage 401 or an expired token: the tick refreshes the login with a short `claude -p` on that account,
      then a tmux session; if both fail, launches there are blocked ("login expired: /login needed") and
      Varys hears once; at most one try in 30 minutes; a refresh token past its date blocks at once
  (*) a planner left open after `q revise`, or after its plan was approved, is closed by the next tick (and
      the planner relaunches); the operator's own tasks and busy sessions are left alone

Run: tests/sandbox.sh python3 tests/test_queue_fixes.py"""
import os as _o, pwd as _pw, sys as _s  # #430 home guard: tests write fake logins under HOME, so never a real one
_h, _sb = _o.path.realpath(_o.environ.get("HOME") or "/nonexistent"), _o.path.realpath(_o.environ.get("SANDBOX") or "/nonexistent")
if not _o.environ.get("SANDBOX") or not (_h + "/").startswith(_sb + "/") or _h == _o.path.realpath(_pw.getpwuid(_o.getuid()).pw_dir):
    raise SystemExit("REFUSING to run %s: it writes fake logins under HOME (%s). Run it in a sandbox: tests/sandbox.sh python3 %s (or tests/run-unit.sh <name>)" % (_s.argv[0], _h, _s.argv[0]))
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from argparse import Namespace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.machinery import SourceFileLoader
from pathlib import Path

T = tempfile.mkdtemp(prefix="qfix-")
HERE = Path(__file__).resolve().parent.parent
ENV = dict(OPQ_DB=f"{T}/q.db", OPQ_STATE=f"{T}/state", OPQ_CONFIG=f"{T}/config", OPQ_DATA=T, OPQ_NO_KICK="1")
os.environ.update(ENV)
for k in ("OPQ_ROLE", "OPQ_TASK", "OPQ_SESSION", "OPQ_UNATTENDED"):
    os.environ.pop(k, None)
for a in ("main", "second"):
    Path(T, a).mkdir(parents=True, exist_ok=True)
Path(T, "trusted", "proj").mkdir(parents=True)
Path(T, "elsewhere").mkdir()
FAKE_CLAUDE = Path(T, "fake-claude")
Path(T, "config").write_text(
    f"ACCOUNTS=main={T}/main,second={T}/second\nGODFATHER_ACCOUNT=main\nTRUST_DIRS={T}/trusted\nCLAUDE_BIN={FAKE_CLAUDE}\n")
sys.path.insert(0, str(HERE))
sys.argv = ["q-dispatch"]
import opq  # noqa: E402

fails = 0


def check(name, got, want):
    global fails
    if got != want:
        fails += 1
        print(f"FAIL {name}: got {got!r}, want {want!r}")


def q(*args, env=None):
    r = subprocess.run([sys.executable, str(HERE / "q"), *args], capture_output=True, text=True,
                       env={**os.environ, **(env or {})})
    return r.returncode, (r.stdout + r.stderr).strip()


def gate(command, session, task=None):
    env = {**os.environ, "OPQ_UNATTENDED": "1", "OPQ_SESSION": session, "OPQ_ROLE": "godfather"}
    if task:
        env["OPQ_TASK"] = str(task)
    r = subprocess.run([sys.executable, str(HERE / "q-gate"), "pretool"], input=json.dumps(
        {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": T}), capture_output=True, text=True, env=env)
    return "deny" in r.stdout, r.stdout


con = opq.db()


def add(i, status="ready", **kw):
    t = opq.now() - 3600
    cols = {**dict(id=i, title=f"task {i}", status=status, stake="build", hands="solo", size="S", created_at=t, updated_at=t), **kw}
    con.execute(f"INSERT INTO tasks({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", tuple(cols.values()))


def need(status="open"):
    return con.execute("SELECT status FROM needs WHERE id=?", (status,)).fetchone()


# ── (b) loose needs ─────────────────────────────────────────────────────────────────────────────
blocked, out = gate("railway up --service bot", "varys")
check("(b) the gate stops Varys's deploy", blocked, True)
n1 = con.execute("SELECT * FROM needs WHERE task_id IS NULL AND session='varys'").fetchone()
check("(b) …and lists it as a loose need", bool(n1), True)
rc, out = q("needs")
check("(b) q needs names the approve command", f"q approve --need {n1['id']}" in out, True)
check("(b) q needs names the close command", f"q decline --need {n1['id']}" in out, True)
import opq_perf  # noqa: E402
lm = [m for m in opq_perf.misses(con, opq.now() - 86400, deep=False) if m["kind"] == "loose-need"]
check("(b) q misses names the commands too", bool(lm) and f"q approve --need {n1['id']}" in lm[0]["title"] + lm[0]["detail"], True)
rc, out = q("approve", "--need", str(n1["id"]), env={"OPQ_ROLE": "worker", "OPQ_TASK": "99"})
check("(b) a worker can't approve a need", (rc != 0, con.execute("SELECT status FROM needs WHERE id=?", (n1["id"],)).fetchone()[0]), (True, "open"))
rc, out = q("approve", "--need", str(n1["id"]), "go", "ahead")
check("(b) q approve --need works", rc, 0)
row = con.execute("SELECT * FROM needs WHERE id=?", (n1["id"],)).fetchone()
check("(b) the need is approved", row["status"], "approved")
sa = con.execute("SELECT * FROM session_approvals WHERE session='varys'").fetchone()
check("(b) a session approval for 3 hours", bool(sa) and 3 * 3600 - 120 < sa["expires_at"] - opq.now() <= 3 * 3600 + 5, True)
check("(b) Varys is told the step (typing skipped in tests)", "varys" in out.lower() and "railway up" in out, True)
check("(b) an event records it", bool(con.execute("SELECT 1 FROM events WHERE kind='need-approved'").fetchone()), True)
blocked, _ = gate("railway up --service bot", "varys")
check("(b) the approved session goes through the gate", blocked, False)
last = json.loads(Path(T, "state", "gate.jsonl").read_text().splitlines()[-1])
check("(b) …logged as approved by the operator", last.get("decision") == "allow" and "approved" in last.get("reason", ""), True)
blocked, _ = gate("railway up --service bot", "someone-else")
check("(b) another session is still stopped", blocked, True)
n2 = con.execute("SELECT id FROM needs WHERE task_id IS NULL AND session='someone-else'").fetchone()["id"]
rc, out = q("decline", "--need", str(n2), "done", "by", "hand")
check("(b) q decline --need closes a loose need", (rc, con.execute("SELECT status FROM needs WHERE id=?", (n2,)).fetchone()[0]), (0, "declined"))
ev = con.execute("SELECT text FROM events WHERE kind='need-declined' ORDER BY id DESC").fetchone()
check("(b) …with the note in an event", bool(ev) and "done by hand" in ev["text"], True)
add(1, status="dropped")
con.execute("INSERT INTO needs(task_id, session, category, action, created_at) VALUES (1, 'q1-x', 'production', 'git push origin main', ?)", (opq.now(),))
n3 = con.execute("SELECT id FROM needs WHERE task_id=1").fetchone()["id"]
rc, out = q("approve", "--need", str(n3))
check("(b) approving a task's need by number points to q approve <task>", rc != 0 and "q approve 1" in out, True)
rc, out = q("decline", "--need", str(n3), "superseded by #18")
check("(b) a need on a dropped task closes", con.execute("SELECT status FROM needs WHERE id=?", (n3,)).fetchone()[0], "declined")
check("(b) …and the task stays as it was", opq.get_task(con, 1)["status"], "dropped")
check("(b) …the note is on that task's history", bool(con.execute("SELECT 1 FROM events WHERE task_id=1 AND kind='need-declined' AND text LIKE '%#18%'").fetchone()), True)
rc, out = q("needs")
check("(b) no loose needs left", "--need" in out, False)

# ── the tick, in-process, with tmux, rc-new and typing stubbed ─────────────────────────────────
qd = SourceFileLoader("qdispatch", str(HERE / "q-dispatch")).load_module()
qq = SourceFileLoader("qcmd", str(HERE / "q")).load_module()
TMUX = {}           # name → {"status": …, "idle": seconds, "account": …}
ran, typed, closed, killed, logged = [], [], [], [], []


def fake_session(name):
    s = TMUX.get(name)
    if s is None:
        return None
    return {"pid": 1, "status": s["status"], "account": s.get("account", "second"),
            "statusUpdatedAt": (opq.now() - s["idle"]) * 1000, "updatedAt": (opq.now() - s["idle"]) * 1000}


opq.open_sessions = lambda: {k: "1" for k in TMUX}
opq.claude_in = fake_session
RC = {"code": 0, "err": ""}


def fake_rc(cmd, account=None, extra_env=None, timeout=180):
    ran.append(cmd)
    if os.path.basename(cmd[0]) == "rc-close":
        closed.append(cmd[1])
        TMUX.pop(cmd[1], None)
        return subprocess.CompletedProcess(cmd, 0, "closed", "")
    if os.path.basename(cmd[0]) == "rc-new":  # exit 2 leaves the session open at its startup question, as rc-new does
        TMUX[cmd[1]] = {"status": "busy", "idle": 0} if RC["code"] == 0 else {"status": "starting", "idle": 30}
    return subprocess.CompletedProcess(cmd, RC["code"], "", RC["err"])


qd.rc = fake_rc
qd.type_message = lambda session, text: typed.append((session, text))
opq.prompt_box = lambda session: ""  # Varys's prompt box, empty (#198: with none on its screen the tick holds a line)
qd.kill_session = lambda name: killed.append(name) or TMUX.pop(name, None)
qd.log = lambda msg: logged.append(msg)
CFG = {**opq.config(), "MAX_LAUNCH_PER_TICK": "10"}
VIEW = [{"name": "second", "policy": {"launch": True, "why": ""}, "cap": 5}]

# ── (c) trust ───────────────────────────────────────────────────────────────────────────────────
add(50, dir=f"{T}/trusted/proj", now_flag=1)
add(51, dir=f"{T}/elsewhere", now_flag=1)
ran.clear()
qd.launch(con, CFG, opq.get_task(con, 50), "second")
qd.launch(con, CFG, opq.get_task(con, 51), "second")
check("(c) a folder under TRUST_DIRS gets --trust", "--trust" in ran[0], True)
check("(c) a folder outside it doesn't", "--trust" in ran[1], False)
check("(c) the default trusts the queue's own folder (setup.sh adds the project folders)", {"~/.local/share/varys"} <= set(
    x.strip() for x in opq.DEFAULTS.get("TRUST_DIRS", "").split(",")), True)
add(52, dir=f"{T}/elsewhere", now_flag=1)
RC.update(code=2, err="rc-new: 'q52-task-52' is waiting on a question in the terminal — answer it with: tmux attach -t q52-task-52\n Quick safety check: Is this a project you created or one you trust?")
qd.launch(con, CFG, opq.get_task(con, 52), "second")
RC.update(code=0, err="")
check("(c) exit 2 closes the stuck session", killed, ["q52-task-52"])
t52 = opq.get_task(con, 52)
check("(c) …and parks the task", t52["status"], "parked")
check("(c) …saying why and how to fix it", "trust" in (t52["park_reason"] or "") and "TRUST_DIRS" in (t52["park_reason"] or ""), True)

# ── (d) holds that name another task ────────────────────────────────────────────────────────────
add(8, status="running", session="q8-x", session_account="second")
add(10, status="ready")
add(11, status="ready")
add(12, status="ready")
add(13, status="done")
add(14, status="ready")
for tid, why in ((10, "operator: start with #8; #10 after it"), (11, "after #8 and #13"), (12, "not tonight"), (14, "after #8 and #9")):
    rc, out = q("hold", str(tid), why)
check("(d) q hold says when it releases itself", "releases itself when #8 stops" in q("hold", "10", "operator: start with #8; #10 after it")[1], True)
add(9, status="running", session="q9-x", session_account="second")
lines = opq.release_holds(con)
check("(d) nothing released while #8 runs", (lines, opq.get_task(con, 10)["held"]), ([], 1))
time.sleep(0.01)
opq.update(con, 8, status="parked", park_reason="a question")
lines = opq.release_holds(con)
check("(d) #8 parked: #10 is released", opq.get_task(con, 10)["held"], 0)
check("(d) …on the timeline as the queue's release", con.execute(
    "SELECT actor, text FROM events WHERE task_id=10 AND kind='release' ORDER BY id DESC").fetchone()[:], ("dispatcher", "#8 stopped"))
check("(d) #13 finished before the hold: #11 stays held", opq.get_task(con, 11)["held"], 1)
check("(d) no #N: stays held", opq.get_task(con, 12)["held"], 1)
check("(d) two named, one still running: stays held", opq.get_task(con, 14)["held"], 1)
opq.update(con, 9, status="done")
opq.release_holds(con)
check("(d) both stopped: released", opq.get_task(con, 14)["held"], 0)
tl = opq.task_timeline(con, 10)
rel = [x for x in tl["entries"] if "Released" in x["title"]]
check("(d) the timeline says the queue released it, not you", bool(rel) and rel[-1]["who"] == "queue" and "#8" in rel[-1].get("why", ""), True)

# ── (*) leftover planner sessions ───────────────────────────────────────────────────────────────
for i in (8, 9, 10, 11, 12, 13, 14, 50, 51, 52):
    con.execute("DELETE FROM tasks WHERE id=?", (i,))
TMUX.clear()
add(24, status="plan_ready", title="Port feedback to Partner", session="p24-port-feedback-to-p", session_account="second",
    plan_path=f"{T}/plan24.md")
Path(T, "plan24.md").write_text("# plan")
TMUX["p24-port-feedback-to-p"] = {"status": "idle", "idle": 120}
qq.cmd_revise(Namespace(id="24", text=["only", "Partner"]), con)
closed.clear(); ran.clear()
qd.tend_sessions(con, CFG, {})
check("(*) revise, then a tick: the old planner closes", closed, ["p24-port-feedback-to-p"])
qd.dispatch(con, CFG, [dict(v) for v in VIEW], [])
check("(*) …and the planner relaunches", any(c[0].endswith("rc-new") and c[1] == "p24-port-feedback-to-p" for c in ran), True)
check("(*) …so #24 is planning", opq.get_task(con, 24)["status"], "planning")
add(25, status="plan_ready", title="Fifteen", session="p25-fifteen", session_account="second")
TMUX["p25-fifteen"] = {"status": "idle", "idle": 300}
qq.approve_plan(con, opq.get_task(con, 25), "")
add(26, status="ready", title="Sixteen", hands="mine")
TMUX["p26-sixteen"] = {"status": "idle", "idle": 300}
add(27, status="inbox", title="Seventeen", session="p27-seventeen", session_account="second")
TMUX["p27-seventeen"] = {"status": "busy", "idle": 0}
add(28, status="inbox", title="Eighteen", session="p28-eighteen", session_account="second")
TMUX["p28-eighteen"] = {"status": "idle", "idle": 5}
add(29, status="inbox", title="Nineteen", session="p29-nineteen", session_account="second")
TMUX["p29-nineteen"] = {"status": "shell", "idle": 300}
closed.clear()
qd.tend_sessions(con, CFG, {})
check("(*) approve, then a tick: the finished planner closes", "p25-fifteen" in closed, True)
check("(*) the operator's own task's session is left alone", "p26-sixteen" in closed, False)
check("(*) a busy session is left alone", "p27-seventeen" in closed, False)
check("(*) one idle for only 5s is left for now", "p28-eighteen" in closed, False)
check("(*) one running a shell command is left alone", "p29-nineteen" in closed, False)
check("(*) the running planner is untouched", "p24-port-feedback-to-p" in closed, False)

# ── (e) login: 401 → refresh → (still failing) block ────────────────────────────────────────────
HITS = []


class Usage(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        tok = (self.headers.get("Authorization") or "").split()[-1]
        HITS.append(tok)
        if tok != "good":
            self.send_response(401)
            self.end_headers()
            self.wfile.write(b'{"error":"unauthorized"}')
            return
        self.send_response(200)
        self.end_headers()
        self.wfile.write(json.dumps({"five_hour": {"utilization": 10}, "seven_day": {"utilization": 40}}).encode())


srv = ThreadingHTTPServer(("127.0.0.1", 0), Usage)
threading.Thread(target=srv.serve_forever, daemon=True).start()
os.environ["OPQ_USAGE_URL"] = f"http://127.0.0.1:{srv.server_address[1]}/api/oauth/usage"
CRED = Path(T, "second", ".credentials.json")


def creds(token, exp_h=8, refresh_h=24 * 20):
    CRED.write_text(json.dumps({"claudeAiOauth": {"accessToken": token, "refreshToken": "r",
                                                  "expiresAt": int((opq.now() + exp_h * 3600) * 1000),
                                                  "refreshTokenExpiresAt": int((opq.now() + refresh_h * 3600) * 1000)}}))


# the fake claude: logs how it was run; "refreshes" (writes a good token, a later expiry) unless told not to
FAKE_CLAUDE.write_text(f"""#!/usr/bin/env python3
import json, os, sys, time
open({str(Path(T, 'claude-runs'))!r}, 'a').write(json.dumps({{"argv": sys.argv[1:], "cfg": os.environ.get("CLAUDE_CONFIG_DIR"), "cwd": os.getcwd()}}) + "\\n")
if not os.path.exists({str(Path(T, 'claude-broken'))!r}):
    p = os.path.join(os.environ["CLAUDE_CONFIG_DIR"], ".credentials.json")
    d = json.load(open(p)); d["claudeAiOauth"]["accessToken"] = "good"; d["claudeAiOauth"]["expiresAt"] = int((time.time() + 8 * 3600) * 1000)
    json.dump(d, open(p, "w"))
print("ok")
""")
FAKE_CLAUDE.chmod(0o755)
RUNS = Path(T, "claude-runs")
tmux_logins = []
opq._login_session = lambda name, cfg, wait=60: tmux_logins.append(name)


def runs():
    return [json.loads(x) for x in RUNS.read_text().splitlines()] if RUNS.exists() else []


SECOND = f"{T}/second"
creds("stale")
u = opq.usage(SECOND, max_age=0)
check("(e) a 401 is a login problem, not 'unknown'", (u.get("ok"), u.get("auth")), (False, "401"))
pol = opq.usage_policy("second", u, CFG)
check("(e) …no launch there until the tick refreshes it", (pol["launch"], pol["hard"]), (False, False))
ub = {"main": {"ok": True, "five_hour": 1, "seven_day": 1}, "second": u}
qd.tend_logins(con, CFG, ub)
r = runs()
check("(e) the tick ran a short claude on that account", bool(r) and r[0]["argv"][:2] == ["-p", "ok"] and "haiku" in r[0]["argv"] and r[0]["cfg"] == SECOND, True)
check("(e) …from a trusted folder", bool(r) and any(r[0]["cwd"].startswith(os.path.expanduser(d.strip()).replace("~", str(Path.home())))
                                                  for d in CFG["TRUST_DIRS"].split(",")), True)
check("(e) the refreshed login reads usage again", (ub["second"].get("ok"), opq.usage_policy("second", ub["second"], CFG)["launch"]), (True, True))
check("(e) no tmux needed when claude -p refreshed it", tmux_logins, [])
# the refresh doesn't take: blocked, Varys hears once, no retry inside 30 minutes
qd.tend_logins(con, CFG, {"second": opq.usage(SECOND, max_age=0)})
check("(e) a renewed login keeps its try time (30 minutes between tries)", set(opq.login_state(SECOND)), {"tried_at"})
opq.set_login_state(SECOND, None)  # … 30 minutes later
Path(T, "claude-broken").write_text("1")
creds("stale")
RUNS.unlink()
u = opq.usage(SECOND, max_age=0)
ub = {"second": u}
qd.tend_logins(con, CFG, ub)
check("(e) claude -p didn't refresh it: a tmux session tried next", tmux_logins, ["second"])
pol = opq.usage_policy("second", ub["second"], CFG)
check("(e) still 401: launches blocked, login needed", (pol["launch"], pol["hard"], "login expired: /login needed" in pol["why"]), (False, False, True))
gf = {"status": "idle", "updatedAt": (opq.now() - 600) * 1000}
typed.clear()
qd.poke_godfather(con, gf, "present")
qd.poke_godfather(con, gf, "present")
check("(e) Varys hears once", sum("/login" in t for _, t in typed), 1)
n_runs = len(runs())
qd.tend_logins(con, CFG, {"second": opq.usage(SECOND, max_age=0)})
check("(e) no second try within 30 minutes", len(runs()), n_runs)
lm = [m for m in opq_perf.misses(con, opq.now() - 86400, deep=False) if m["kind"] == "account-login"]
check("(e) q misses: the login is the operator's to fix, and launches are blocked", bool(lm) and "blocked" in lm[0]["title"], True)
# an expired access token isn't sent at all; a refresh token past its date blocks at once, with no claude run
Path(T, "claude-broken").unlink()
opq.set_login_state(SECOND, None)
creds("good", exp_h=-1)
HITS.clear()
RUNS.unlink(missing_ok=True)
u = opq.usage(SECOND, max_age=0)
check("(e) an expired token: not sent to the usage endpoint", (HITS, u.get("auth")), ([], "expired"))
ub = {"second": u}
qd.tend_logins(con, CFG, ub)
check("(e) …refreshed by the tick", (len(runs()), ub["second"].get("ok")), (1, True))
creds("stale", exp_h=-1, refresh_h=-1)
RUNS.unlink(missing_ok=True)
opq.set_login_state(SECOND, None)
u = opq.usage(SECOND, max_age=0)
ub = {"second": u}
qd.tend_logins(con, CFG, ub)
check("(e) a refresh token past its date: no claude run", runs(), [])
check("(e) …blocked straight away", "login expired: /login needed" in opq.usage_policy("second", ub["second"], CFG)["why"], True)
srv.shutdown()

print("queue fixes ok" if not fails else f"{fails} failure(s)")
sys.exit(1 if fails else 0)
