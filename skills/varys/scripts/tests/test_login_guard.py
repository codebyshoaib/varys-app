#!/usr/bin/env python3
"""#430: a sign-in that sticks, and a usage reading that doesn't go "unknown". Signing in again parks the account's queue sessions
first and holds the account; a sign-in that landed outside the queue (end date a day or more later) parks them once; an older login
written back (a day or more earlier) parks them and tells the operator once; a hold lets go by itself after 45 minutes. Usage: a read
that fails for a passing reason keeps the last good reading (stale) for 30 minutes; a login file that is empty for a moment is read again;
no login at all says so in its error. Run: tests/sandbox.sh python3 tests/test_login_guard.py"""
import os as _o, pwd as _pw, sys as _s  # #430 home guard: tests write fake logins under HOME, so never a real one
_h, _sb = _o.path.realpath(_o.environ.get("HOME") or "/nonexistent"), _o.path.realpath(_o.environ.get("SANDBOX") or "/nonexistent")
if not _o.environ.get("SANDBOX") or not (_h + "/").startswith(_sb + "/") or _h == _o.path.realpath(_pw.getpwuid(_o.getuid()).pw_dir):
    raise SystemExit("REFUSING to run %s: it writes fake logins under HOME (%s). Run it in a sandbox: tests/sandbox.sh python3 %s (or tests/run-unit.sh <name>)" % (_s.argv[0], _h, _s.argv[0]))
import json
import os
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.machinery import SourceFileLoader
from pathlib import Path

T = tempfile.mkdtemp(prefix="lguard-")
HERE = Path(__file__).resolve().parent.parent
os.environ.update(OPQ_DB=f"{T}/q.db", OPQ_STATE=f"{T}/state", OPQ_CONFIG=f"{T}/config", OPQ_DATA=T, OPQ_NO_KICK="1")
for k in ("OPQ_ROLE", "OPQ_TASK", "OPQ_SESSION", "OPQ_UNATTENDED"):
    os.environ.pop(k, None)
for a in ("main", "second"):
    Path(T, a).mkdir()
Path(T, "config").write_text(f"ACCOUNTS=main={T}/main,second={T}/second\nGODFATHER_ACCOUNT=main\n")
sys.path.insert(0, str(HERE))
sys.argv = ["q-dispatch"]
import opq  # noqa: E402
import opq_loginguard as lg  # noqa: E402

fails = 0


def check(name, got, want):
    global fails
    if got != want:
        fails += 1
        print(f"FAIL {name}: got {got!r}, want {want!r}")


DAY = 86400
MODE = {"v": "ok"}


class Usage(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        if MODE["v"] == "429":
            self.send_response(429)
            self.end_headers()
            self.wfile.write(b"{}")
            return
        self.send_response(200)
        self.end_headers()
        self.wfile.write(json.dumps({"five_hour": {"utilization": 20}, "seven_day": {"utilization": 30}}).encode())


srv = ThreadingHTTPServer(("127.0.0.1", 0), Usage)
threading.Thread(target=srv.serve_forever, daemon=True).start()
os.environ["OPQ_USAGE_URL"] = f"http://127.0.0.1:{srv.server_address[1]}/usage"
MAIN = f"{T}/main"
CRED = Path(MAIN, ".credentials.json")


def login(rte_days=25, token="a" * 40, rtoken="r" * 40):
    CRED.write_text(json.dumps({"claudeAiOauth": {"accessToken": token, "refreshToken": rtoken,
                                                  "expiresAt": int((time.time() + 8 * 3600) * 1000),
                                                  "refreshTokenExpiresAt": int((time.time() + rte_days * DAY) * 1000)}}))


def fresh_cache():
    Path(T, "state", "usage-main.json").unlink(missing_ok=True)


# ── usage ──────────────────────────────────────────────────────────────────────────────────────
login()
u = opq.usage(MAIN, max_age=0)
check("usage reads", (u["ok"], u["five_hour"], u["seven_day"], u.get("stale")), (True, 20.0, 30.0, None))
MODE["v"] = "429"
u = opq.usage(MAIN, max_age=0)
check("a 429 keeps the last good reading, marked stale (not 'unknown')", (u["ok"], u["five_hour"], u.get("stale")), (True, 20.0, True))
check("… and says why", "429" in (u.get("stale_error") or ""), True)
pol = opq.usage_policy("main", u, opq.config())
check("… so the policy knows the number, not 'usage unknown'", (pol["unknown"], "unknown" in pol["why"]), (False, False))
c = json.loads(Path(T, "state", "usage-main.json").read_text())
c["stale_since"] = time.time() - 31 * 60
Path(T, "state", "usage-main.json").write_text(json.dumps(c))
u = opq.usage(MAIN, max_age=0)
check("after 30 minutes of failing the reading is unknown again, with its error", (u["ok"], "429" in (u.get("error") or "")), (False, True))
check("… and is tried again in two minutes, not five", u.get("ttl"), 120)
MODE["v"] = "ok"
u = opq.usage(MAIN, max_age=0)
check("the next good read replaces it (no stale mark)", (u["ok"], u.get("stale")), (True, None))
fresh_cache()
CRED.write_text("")  # a login file being rewritten, empty at this moment
t0 = time.time()
threading.Timer(0.3, login).start()  # …and whole again 0.3 s later
u = opq.usage(MAIN, max_age=0)
check("a login file that is empty for a moment is read again, not 'unknown'", (u["ok"], u.get("auth")), (True, None))
fresh_cache()
CRED.unlink()
u = opq.usage(MAIN, max_age=0)
check("no login at all stays unknown (as before) but says why, with no request sent", (u["ok"], u.get("auth"), "no login found" in (u.get("error") or "")), (False, None, True))
login()
fresh_cache()

# ── a hold on the account ──────────────────────────────────────────────────────────────────────
CFG = opq.config()
good = {"ok": True, "five_hour": 10, "seven_day": 10}
check("no hold: the account takes work", opq.usage_policy("main", good, CFG)["launch"], True)
lg.hold("main", "signing in again")
pol = opq.usage_policy("main", good, CFG)
check("a hold: nothing starts there, in words", (pol["launch"], pol["hard"], "signing in again" in pol["why"]), (False, False, True))
check("… the other account is untouched", opq.usage_policy("second", good, CFG)["launch"], True)
p = lg._hold_path("main")
h = json.loads(p.read_text())
h["at"] = time.time() - 46 * 60
p.write_text(json.dumps(h))
check("a hold nobody ended lets go after 45 minutes", (lg.held("main"), opq.usage_policy("main", good, CFG)["launch"]), (None, True))
check("… and its file is gone", p.exists(), False)

# ── a sign-in end date that moves ──────────────────────────────────────────────────────────────
for f in Path(T, "state").glob("login-seen-*"):
    f.unlink()
login(25)
check("the first look only remembers", lg.note_login("main", MAIN), None)
login(25.001)
check("a refresh (same end date) is nothing", lg.note_login("main", MAIN), None)
login(29)
check("an end date days later is a new sign-in", lg.note_login("main", MAIN), "new")
check("… once", lg.note_login("main", MAIN), None)
login(2)
check("an end date days earlier is an old login written back", lg.note_login("main", MAIN), "back")
# the same through the refresh token alone: replaced (an ordinary refresh), then the old one comes back (a stale session's write)
for f in Path(T, "state").glob("login-seen-*"):
    f.unlink()
login(25, rtoken="A" * 40)
lg.note_login("main", MAIN)
login(25, rtoken="B" * 40)
check("a refresh token replaced by a new one (rotation) is nothing", lg.note_login("main", MAIN), None)
login(25, rtoken="C" * 40)
check("… again nothing", lg.note_login("main", MAIN), None)
login(25, rtoken="B" * 40)
check("an older refresh token written back over the newer is 'back', though the dates are the same", lg.note_login("main", MAIN), "back")
check("… and the state keeps fingerprints, never the token", ("AAAA" in Path(T, "state", "login-seen-main.json").read_text(), len(json.loads(Path(T, "state", "login-seen-main.json").read_text())["fps"][0])), (False, 6))

# ── the tick parks sessions ────────────────────────────────────────────────────────────────────
con = opq.db()
TMUX = {"q1-a": {}, "q2-b": {}, "q3-c": {}}
closed, keys, logged = [], [], []


def add(i, status="running", **kw):
    t = opq.now() - 3600
    cols = {**dict(id=i, title=f"task {i}", status=status, stake="build", hands="solo", size="S", created_at=t, updated_at=t), **kw}
    con.execute(f"INSERT INTO tasks({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", tuple(cols.values()))


add(1, session="q1-a", session_account="main", started_at=opq.now() - 600)
add(2, session="q2-b", session_account="second", started_at=opq.now() - 500)
add(3, status="planning", session="q3-c", session_account="main", started_at=opq.now() - 400)
opq.open_sessions = lambda: {k: "1" for k in TMUX}
opq.sessions.keys = lambda name, *k: keys.append(name)
opq.sessions.close = lambda name: (closed.append(name), TMUX.pop(name, None))
opq.time.sleep = lambda s: None
qd = SourceFileLoader("qdispatch", str(HERE / "q-dispatch")).load_module()
qd.log = lambda m: logged.append(m)
qd.sessions.keys = opq.sessions.keys
qd.sessions.close = opq.sessions.close
qd.time = opq.time
qd.stop_scope = lambda *a: None


def st(i):
    return opq.get_task(con, i)


for f in Path(T, "state").glob("login-*"):
    f.unlink()
login(25)
qd.tend_login_guard(con, CFG)  # the first tick only remembers
check("nothing to guard: nothing parked", (closed, st(1)["status"]), ([], "running"))
login(29)  # the operator signed in again in a terminal
qd.tend_login_guard(con, CFG)
check("a sign-in outside the queue parks that account's sessions only", (sorted(closed), st(1)["status"], st(3)["status"], st(2)["status"]),
      (["q1-a", "q3-c"], "ready", "inbox", "running"))
check("… to resume (carry on) with words that say why", (st(1)["carry_on"], "signed in again" in (st(1)["hold"] or "")), (1, True))
check("… and the log says so", any("signed in again outside the queue" in l for l in logged), True)
closed.clear()
qd.tend_login_guard(con, CFG)
check("… once: the next tick parks nothing", closed, [])

# an old login written back: parked, and the operator is told once
TMUX.update({"q4-d": {}})
add(4, session="q4-d", session_account="main", started_at=opq.now() - 100)
login(2)
qd.tend_login_guard(con, CFG)
check("an older login written back parks the sessions", (closed, st(4)["status"]), (["q4-d"], "ready"))
msgs = [r["text"] for r in con.execute("SELECT text FROM messages WHERE audience='front'")]
check("… and tells the operator once, naming the safe way", (len(msgs), "q account renew main" in " ".join(msgs)), (1, True))
login(1.5)
TMUX.update({"q5-e": {}})
add(5, session="q5-e", session_account="main", started_at=opq.now() - 50)
lg.note_login("main", MAIN)  # (the tick above saw 2 days; this one is a small step)
closed.clear()
qd.tend_login_guard(con, CFG)
check("a small change is no event", closed, [])

# a hold (q account renew) keeps the sessions parked every tick, and a seat or token account is left alone
lg.hold("main", "signing in again")
qd.tend_login_guard(con, CFG)
check("a hold parks what is running on the account", (closed, st(5)["status"]), (["q5-e"], "ready"))
lg.release("main")
closed.clear()
TMUX.update({"q6-f": {}})
add(6, session="q6-f", session_account="main", started_at=opq.now())
qd.tend_login_guard(con, CFG)
check("the hold released: nothing is parked again", closed, [])

# ── q account renew parks first, then opens the sign-in; cancel and success release ───────────────
import opq_accounts as oa  # noqa: E402

TMUX.update({"q7-g": {}})
add(7, session="q7-g", session_account="main", started_at=opq.now())
opened = []
oa.sessions.start = lambda name, cmd, **kw: opened.append((name, closed[:])) or True
oa.sessions.type = lambda *a, **k: None
oa.sessions.keys = lambda *a, **k: None
oa._walk_to_link = lambda session, login=False: "https://claude.example/login?x=1"
oa.time.sleep = lambda s: None
res = oa.start_relogin("main")
check("renew parks the account's sessions before Claude is opened", (sorted(res["parked"]), "q7-g" in (opened[0][1] if opened else [])),
      (["#6 q6-f", "#7 q7-g"], True))
check("… and holds the account", lg.held("main") is not None, True)
check("… the link comes back", res["url"], "https://claude.example/login?x=1")
oa.cancel()
check("giving up the sign-in releases the hold (its sessions resume on the old login)", lg.held("main"), None)
res = oa.start_relogin("main")
check("renew again holds again", lg.held("main") is not None, True)
before = res["before"]
login(30)
oa._pane = lambda s: ""
opq.kv_set(con, "account_add", json.dumps(res))
out = oa.submit_code("abc123")
check("the new sign-in landing releases the hold", (out["ok"], lg.held("main")), (True, None))
check("… and the tick doesn't park again for it", lg.note_login("main", MAIN), None)

# other Claude sessions of the operator are named (a stand-in process with the folder in its environment)
import subprocess  # noqa: E402

fake = Path(T, "claude")
fake.symlink_to(subprocess.run(["which", "sleep"], capture_output=True, text=True).stdout.strip())  # argv[0] is "claude", as the real one's
pr = subprocess.Popen([str(fake), "30"], env={**os.environ, "CLAUDE_CONFIG_DIR": MAIN})
pq = subprocess.Popen([str(fake), "30"], env={**os.environ, "CLAUDE_CONFIG_DIR": MAIN, "OPQ_TASK": "9"})
po = subprocess.Popen([str(fake), "30"], env={**os.environ, "CLAUDE_CONFIG_DIR": f"{T}/second"})
time.sleep(0.5)
got = lg.other_claudes(MAIN, f"{T}/never-main")
for p_ in (pr, pq, po):
    p_.kill()
check("the operator's own Claude on the folder is named; the queue's and another account's are not", got, [pr.pid])

print("login guard: all passed" if not fails else f"login guard: {fails} FAILED")
sys.exit(1 if fails else 0)
