#!/usr/bin/env python3
"""#334: a seat of the Vampire pool as an account. `q account add <name> --vampire <seat>` sets it up with no token in its
folder; its usage reads from the broker's /status; a lease is taken when a session is about to start there (the token goes
into the folder's settings.json at mode 600), kept alive by the tick while sessions run, given back after 10 idle minutes
(the token taken out); the broker down, or the seat paused or dead there, skips the seat and nothing else changes (main and
second still take the work). Against a stand-in broker. Run: tests/sandbox.sh python3 tests/test_vampire.py"""
import os as _o, pwd as _pw, sys as _s  # #430 home guard: tests write fake logins under HOME, so never a real one
_h, _sb = _o.path.realpath(_o.environ.get("HOME") or "/nonexistent"), _o.path.realpath(_o.environ.get("SANDBOX") or "/nonexistent")
if not _o.environ.get("SANDBOX") or not (_h + "/").startswith(_sb + "/") or _h == _o.path.realpath(_pw.getpwuid(_o.getuid()).pw_dir):
    raise SystemExit("REFUSING to run %s: it writes fake logins under HOME (%s). Run it in a sandbox: tests/sandbox.sh python3 %s (or tests/run-unit.sh <name>)" % (_s.argv[0], _h, _s.argv[0]))
import http.server
import json
import os
import stat
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

T = Path(tempfile.mkdtemp())
HOME = Path(os.environ.get("HOME", T))
HERE = Path(__file__).resolve().parent.parent
FAKE = HERE.parent.parent.parent / "tests" / "fakes" / "claude"
TOKEN = "sk-" + "ant-oat01-" + "Z" * 95   # the seat's token: design B, the broker never sends it, so it is in no file here
KEY = "vl_" + "k" * 43                 # the lease key the stand-in broker hands out
for d in (".claude", ".claude2"):
    (HOME / d).mkdir(parents=True, exist_ok=True)
    (HOME / d / ".credentials.json").write_text(json.dumps({"claudeAiOauth": {"accessToken": "x", "refreshToken": "y", "expiresAt": 9999999999999,
                                                                              "refreshTokenExpiresAt": int((time.time() + 40 * 86400) * 1000)}}))
(HOME / ".claude" / "settings.json").write_text(json.dumps({"skipDangerousModePermissionPrompt": True}))


class Broker(http.server.BaseHTTPRequestHandler):
    """A stand-in for the pool's broker. B holds what it says and what it was asked."""
    B = {"up": True, "state": "active", "usage_ok": True, "calls": [], "lease_n": 0, "refuse": None, "old_design": False}

    def _go(self):
        b = Broker.B
        n = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(n) or b"{}") if n else {}
        b["calls"].append((self.command, self.path, body, self.headers.get("authorization")))
        if not b["up"]:
            self.close_connection = True
            self.connection.close()
            return
        if self.headers.get("authorization") != "Bearer vk_test":
            return self._send(401, {"ok": False})
        if self.path == "/status":
            return self._send(200, {"seats": [{"name": "acme28", "state": b["state"], "usage_ok": b["usage_ok"], "five_hour": 9.0, "seven_day": 54.0,
                                               "five_hour_resets": "2026-12-01T05:00:00+00:00", "seven_day_resets": "2026-12-02T19:00:00+00:00",
                                               "locked": False, "window": "19:00-09:30 PKT", "in_window": True}]})
        if self.path == "/lease":
            if b["refuse"]:
                return self._send(423, {"ok": False, "reason": b["refuse"]})
            b["lease_n"] += 1
            if b["old_design"]:
                return self._send(200, {"ok": True, "seat": body.get("seat") or "acme28", "token": TOKEN, "lease": "ls_old", "ttl": 7200})
            return self._send(200, {"ok": True, "seat": body.get("seat") or "acme28", "key": KEY, "lease": f"ls_{b['lease_n']:04x}", "ttl": 7200})
        if self.path.startswith("/lease/"):
            return self._send(200, {"ok": True})
        self._send(404, {})

    do_GET = do_POST = _go

    def _send(self, code, d):
        raw = json.dumps(d).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, *a):
        pass


srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Broker)
threading.Thread(target=srv.serve_forever, daemon=True).start()
os.environ.update(OPQ_DB=f"{T}/q.db", OPQ_STATE=f"{T}/state", OPQ_CONFIG=f"{T}/config", OPQ_DATA=str(T), OPQ_NO_KICK="1")
os.environ["VAMPIRE_URL"] = f"http://127.0.0.1:{srv.server_port}"
os.environ["VAMPIRE_KEY"] = "vk_test"
for k in ("OPQ_ROLE", "OPQ_TASK", "OPQ_SESSION", "OPQ_UNATTENDED", "CLAUDE_CODE_OAUTH_TOKEN", "CLAUDE_CONFIG_DIR"):
    os.environ.pop(k, None)
Path(f"{T}/config").write_text(f"ACCOUNTS=main={HOME}/.claude,second={HOME}/.claude2\nTARGET_PRESENT=main=1,second=2\nTARGET_AWAY=main=2,second=3\n"
                               f"CLAUDE_BIN={FAKE}\nTRUST_DIRS={T}\nOFF_HOURS=00:00-00:00\n")
sys.path.insert(0, str(HERE))
import opq  # noqa: E402
import opq_seats  # noqa: E402
import opq_vampire as ov  # noqa: E402

fails = 0


def check(name, ok, got=None):
    global fails
    if not ok:
        fails += 1
        print(f"FAIL {name}" + (f": got {got!r}" if got is not None else ""))


def q(*args):
    return subprocess.run([sys.executable, str(HERE / "q"), *args], capture_output=True, text=True, env=dict(os.environ), timeout=180)


def posts(path_prefix):
    return [c for c in Broker.B["calls"] if c[0] == "POST" and c[1].startswith(path_prefix)]


def leaked(secret=KEY, allow_settings=True) -> list[str]:
    """Files outside the seat's own settings.json that hold the secret (queue database, state, logs, the other accounts)."""
    r = subprocess.run(["grep", "-rlF", secret, str(T), str(HOME)], capture_output=True, text=True)
    return [x for x in r.stdout.splitlines() if x and not (allow_settings and x.endswith(f"{HOME}/.config/varys/vampire/acme28/settings.json"))]


# ── parse and the account ──
check("parse: a seat, the default folder", ov.parse("vampire:acme28") == ("acme28", ov.default_folder("acme28")), ov.parse("vampire:acme28"))
check("parse: a seat and its folder", ov.parse("vampire:acme28@~/.claude3") == ("acme28", os.path.expanduser("~/.claude3")))
check("parse: an ordinary account is none", ov.parse(f"{HOME}/.claude") is None and ov.parse("vampire:") is None)

r = q("account", "add", "acme28", "--vampire", "acme28", "--owner", "Owner 1")
out = r.stdout + r.stderr
check("q account add --vampire", r.returncode == 0 and "The pool has acme28" in out, out)
folder = Path(ov.default_folder("acme28"))
check("… in ACCOUNTS as vampire:<seat>", opq.kv_list(opq.config()["ACCOUNTS"]).get("acme28") == "vampire:acme28", opq.config()["ACCOUNTS"])
check("… its folder, marked, no token in it", (folder / ".vampire-seat").read_text().strip() == "acme28" and ov.pinned_key(str(folder)) is None)
check("… first-run screens filled in", json.loads((folder / ".claude.json").read_text()).get("hasCompletedOnboarding") is True)
check("… the gate hook is in it", "q-gate" in (folder / "settings.json").read_text(), (folder / "settings.json").read_text())
check("… with its owner", opq.owners().get("acme28") == "Owner 1", opq.owners())
check("… the token is nowhere (it was never fetched)", not posts("/lease"), Broker.B["calls"][-3:])
check("… a second name for the same seat is refused", q("account", "add", "again", "--vampire", "acme28").returncode != 0)

accts = {a["name"]: a for a in opq.accounts()}
check("opq.accounts() carries the seat", accts["acme28"].get("seat") == "acme28" and accts["acme28"]["dir"] == str(folder), accts)
check("is a token account, so a login_only task never lands there", opq.is_token_account("acme28") and opq.plat.has_token(str(folder)))
cred = opq.credential("acme28")
check("the dashboard says 'via Vampire'", cred["word"] == "via Vampire" and cred["level"] is None and not cred["dead"], cred)

# ── usage from the broker ──
u = opq.usage(str(folder), max_age=0)
check("usage reads off /status", u.get("ok") and u["seven_day"] == 54.0 and u["five_hour"] == 9.0 and u.get("via") == "vampire", u)
check("… with the client key, and no lease taken to read it", not posts("/lease"), posts("/lease"))
pol = opq.usage_policy("acme28", u)
check("… policy: it may launch (54% is under its lines)", pol["launch"], pol)

# ── the broker down, the seat paused or dead: skipped ──
Broker.B["up"] = False
u = opq.usage(str(folder), max_age=0)
check("broker down: usage says vampire-down", u.get("auth") == "vampire-down" and not u.get("ok"), u)
pol = opq.usage_policy("acme28", u)
check("… nothing starts there, and it is not a login problem", pol["launch"] is False and not pol.get("login") and "skipped" in pol["why"], pol)
ok, why = ov.ensure("acme28", str(folder), "acme28")
check("… ensure() says no, in words", ok is False and "isn't answering" in why and TOKEN not in why, why)
check("… no token in the folder", ov.pinned_key(str(folder)) is None)
Broker.B["up"] = True
Broker.B["state"] = "paused"
u = opq.usage(str(folder), max_age=0)
check("seat paused at the broker: skipped", u.get("auth") == "vampire-down" and "paused" in u["error"], u)
Broker.B["state"] = "dead"
u = opq.usage(str(folder), max_age=0)
check("seat dead at the broker: a new token is needed", u.get("auth") == "token-refused" and opq.credential("acme28", u=u)["dead"], u)
Broker.B["state"] = "active"

# ── main and second still take the work while the seat is skipped ──
import importlib.machinery  # noqa: E402
import importlib.util  # noqa: E402
spec = importlib.util.spec_from_loader("qd", importlib.machinery.SourceFileLoader("qd", str(HERE / "q-dispatch")))
qd = importlib.util.module_from_spec(spec)
sys.argv = ["q-dispatch", "--dry-run"]
spec.loader.exec_module(qd)
import opq_pickup  # noqa: E402
con = opq.db()
r = q("add", "a vampire job", "--go")
tid = con.execute("SELECT max(id) FROM tasks").fetchone()[0]
usage = {"main": {"ok": True, "five_hour": 10, "seven_day": 20}, "second": {"ok": True, "five_hour": 10, "seven_day": 20},
         "acme28": {"ok": False, "auth": "vampire-down", "error": "the Vampire broker isn't answering (URLError)"}}
view = opq_pickup.accounts_view(con, opq.config(), "away", usage)
p = opq_pickup.pickup(con, opq.config(), view, [], paused=False, shutdown=False)
row = next((x for x in p["line"] if x["id"] == tid), None)
check("broker down: the task goes to main or second", row is not None and row["next"] in ("main", "second"), row)
usage["acme28"] = {"ok": True, "five_hour": 1, "seven_day": 1, "via": "vampire"}
usage["main"] = usage["second"] = {"ok": True, "five_hour": 90, "seven_day": 99}
view = opq_pickup.accounts_view(con, opq.config(), "away", usage)
p = opq_pickup.pickup(con, opq.config(), view, [], paused=False, shutdown=False)
row = next((x for x in p["line"] if x["id"] == tid), None)
check("broker up and the others full: the seat takes it", row is not None and row["next"] == "acme28", row)

# ── launch: the lease comes first, the token is in the folder when the session starts ──
qd.DRY = False
seen = {}


def fake_rc(cmd, account=None, extra_env=None, timeout=180):
    seen["pinned_at_start"] = ov.pinned_key(str(folder))
    seen["env"] = json.loads((folder / "settings.json").read_text()).get("env")
    seen["account"] = account
    return subprocess.CompletedProcess(cmd, 0, "", "")


qd.rc = fake_rc
Broker.B["calls"].clear()
t = opq.get_task(con, tid)
started = qd.launch(con, opq.config(), t, "acme28")
check("launch on the seat goes through", started is True and seen.get("account") == "acme28")
check("… the lease key was in the folder when the session started", seen.get("pinned_at_start") == KEY)
check("… as the gateway and nothing else: base URL + key, no seat token", seen.get("env") == {"ANTHROPIC_BASE_URL": os.environ["VAMPIRE_URL"] + "/relay", "ANTHROPIC_AUTH_TOKEN": KEY}, seen.get("env"))
check("… the seat token is in no file at all", leaked(TOKEN, allow_settings=False) == [], leaked(TOKEN, allow_settings=False))
lease = posts("/lease")[0]
check("… the lease asked for that seat, as this computer's account", lease[2].get("seat") == "acme28" and "godfather" in lease[2].get("session", ""), lease)
check("… settings.json is mode 600", stat.S_IMODE((folder / "settings.json").stat().st_mode) == 0o600)
check("… the key is in no other file (queue, state, logs, other accounts)", leaked() == [], leaked())
st = json.loads((opq.STATE_DIR / "vampire-acme28.json").read_text())
check("… the lease is on record, without the token", st["lease"].startswith("ls_") and KEY not in json.dumps(st) and TOKEN not in json.dumps(st), st)

# a second launch inside the renewal period takes no new lease
Broker.B["calls"].clear()
t2 = opq.get_task(con, tid)
seen.clear()
qd.launch(con, opq.config(), t2, "acme28")
check("a second session shares the lease (no second call)", not posts("/lease"), posts("/lease"))

# ── the tick keeps it alive while sessions run, gives it back when idle ──
sess = folder / "sessions"
sess.mkdir(exist_ok=True)
(sess / f"{os.getpid()}.json").write_text(json.dumps({"pid": os.getpid(), "status": "busy"}))
Broker.B["calls"].clear()
now = time.time()
lines = ov.tend(opq.accounts(), now=now + ov.RENEW_EVERY + 60)
check("tend: sessions running past the renew time → the lease is renewed", len(posts("/lease")) == 1 and any("renewed" in l for l in lines), (lines, Broker.B["calls"]))
check("… the token stays in the folder", ov.pinned_key(str(folder)) == KEY)
(sess / f"{os.getpid()}.json").unlink()
Broker.B["calls"].clear()
st = json.loads((opq.STATE_DIR / "vampire-acme28.json").read_text())
lines = ov.tend(opq.accounts(), now=st["busy"] + 60)
check("tend: idle a minute → the lease is kept", not posts("/lease/") and ov.pinned_key(str(folder)) == KEY, lines)
lines = ov.tend(opq.accounts(), now=st["busy"] + ov.IDLE + 5)
check("tend: idle 10 minutes → released and the token taken out", len(posts("/lease/")) == 1 and posts("/lease/")[0][1].endswith("/release")
      and ov.pinned_key(str(folder)) is None and not (opq.STATE_DIR / "vampire-acme28.json").exists(), (lines, Broker.B["calls"]))

# ── a refusal takes the token out and nothing starts ──
ov.ensure("acme28", str(folder), "acme28", force=True)
check("leased again", ov.pinned_key(str(folder)) == KEY)
Broker.B["refuse"] = "acme28: the owner's week line (60%)"
seen.clear()
ok, why = ov.ensure("acme28", str(folder), "acme28", force=True)
check("the pool refusing a lease: no, with its reason", ok is False and "week line" in why, why)
check("… the token is taken out so nothing new starts", ov.pinned_key(str(folder)) is None)
Broker.B["refuse"] = None

# ── a broker that still hands out a raw token (design A) is refused: no seat token is ever written ──
Broker.B["old_design"] = True
ov.release("acme28", str(folder))
ok, why = ov.ensure("acme28", str(folder), "acme28")
check("an old-design broker: ensure says no, in words, and no key or token is in the folder", ok is False and "relay" in why and ov.pinned_key(str(folder)) is None
      and opq_seats.pinned_token(str(folder)) is None and TOKEN not in why, why)
Broker.B["old_design"] = False

# ── a folder that still holds a design-A token has it replaced by the lease (the token would win over the key) ──
folderA = HOME / ".claude5"
ov.prepare("acme28", str(folderA))
opq_seats.pin(str(folderA), TOKEN)
ok, why = ov.ensure("acme28", str(folderA), "acme28", force=True)
check("a leftover seat token in the folder is replaced by the gateway pin", ok is True and opq_seats.pinned_token(str(folderA)) is None
      and ov.pinned_key(str(folderA)) == KEY, why)
ov.release("acme28", str(folderA))

# ── a seat moved in from an existing folder keeps its token until a lease replaces it ──
old = HOME / ".claude3"
old.mkdir()
opq_seats.pin(str(old), TOKEN)
ov.prepare("moved", str(old))
Broker.B["up"] = False
ok, why = ov.ensure("moved", str(old), "moved")
check("broker down, a token this module never put there: it stays (a seat being moved)", ok is False and opq_seats.pinned_token(str(old)) == TOKEN)
Broker.B["up"] = True

# ── the credential watch doesn't warn about a seat with no token of its own ──
for a in opq.accounts():
    if a["name"] == "acme28":
        e = opq_seats.watch_expiries([a], {"acme28": {"ok": True}})["acme28"]
        check("the watch has nothing to say about an idle seat", e.get("unknown") or not e.get("dead"), e)

# ── #384: removing another account leaves a seat's spec a spec (it was rewritten as its bare folder) ──
opq.set_config("ACCOUNTS", opq.config()["ACCOUNTS"] + ",extra=" + str(HOME / ".claude4"))
import opq_accounts
opq_accounts.remove("extra")
check("removing another account keeps the seat's vampire: spec", opq.kv_list(opq.config()["ACCOUNTS"]).get("acme28") == "vampire:acme28",
      opq.config()["ACCOUNTS"])

srv.shutdown()
print("vampire accounts: " + ("ok" if not fails else f"{fails} failed"))
sys.exit(1 if fails else 0)
