#!/usr/bin/env python3
"""#163: a token seat joins in one browser trip. `q account add <name> --token` runs `claude setup-token` in tmux under a
throwaway folder, hands over the link, takes the code back, reads the token off the screen, checks it, pins it into the
new folder (mode 600) and sets the seat up; the token is nowhere else. `--token-file` takes one made elsewhere; `renew`
gives a token seat a new token and signs a sign-in account in again. The watch says 5 days, 1 day and dead once each;
q accounts lists kind, owner and end; a login_only task never starts on a token seat; a token seat can't publish or run
Varys; the worker brief on one says what it can't do. Against the stand-in claude (tests/fakes/claude) in the
sandbox's own tmux, and a stand-in usage server. Run: tests/sandbox.sh python3 tests/test_token_accounts.py"""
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
DAY = 86400
for d in (".claude", ".claude2"):
    (HOME / d).mkdir(parents=True, exist_ok=True)
rte = int((time.time() + 12 * DAY) * 1000)
(HOME / ".claude" / ".credentials.json").write_text(json.dumps({"claudeAiOauth": {"accessToken": "x", "refreshToken": "y",
                                                                                  "expiresAt": 9999999999999, "refreshTokenExpiresAt": rte}}))
(HOME / ".claude2" / ".credentials.json").write_text(json.dumps({"claudeAiOauth": {"accessToken": "x", "refreshToken": "y",
                                                                                   "expiresAt": 9999999999999,
                                                                                   "refreshTokenExpiresAt": int((time.time() + 40 * DAY) * 1000)}}))
(HOME / ".claude" / "settings.json").write_text(json.dumps({"skipDangerousModePermissionPrompt": True}))
H = {"anthropic-ratelimit-unified-5h-utilization": "0.04", "anthropic-ratelimit-unified-5h-reset": str(int(time.time()) + 9000),
     "anthropic-ratelimit-unified-7d-utilization": "0.12", "anthropic-ratelimit-unified-7d-reset": str(int(time.time()) + 9 * 3600)}


class Probe(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        self.send_response(200)
        for k, v in H.items():
            self.send_header(k, v)
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"{}")

    def do_GET(self):  # the usage endpoint, for the sign-in accounts
        body = json.dumps({"five_hour": {"utilization": 30}, "seven_day": {"utilization": 88,
                           "resets_at": time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(time.time() + DAY))}}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


srv = http.server.HTTPServer(("127.0.0.1", 0), Probe)
threading.Thread(target=srv.serve_forever, daemon=True).start()
os.environ.update(OPQ_DB=f"{T}/q.db", OPQ_STATE=f"{T}/state", OPQ_CONFIG=f"{T}/config", OPQ_DATA=str(T), OPQ_NO_KICK="1", OPQ_LOGIN_WAIT="8",
                  OPQ_PROBE_URL=f"http://127.0.0.1:{srv.server_port}/v1/messages", OPQ_USAGE_URL=f"http://127.0.0.1:{srv.server_port}/usage")
for k in ("OPQ_ROLE", "OPQ_TASK", "OPQ_SESSION", "OPQ_UNATTENDED", "CLAUDE_CODE_OAUTH_TOKEN", "CLAUDE_CONFIG_DIR"):
    os.environ.pop(k, None)
Path(f"{T}/config").write_text(f"ACCOUNTS=main={HOME}/.claude,second={HOME}/.claude2\nTARGET_PRESENT=main=1,second=2\nTARGET_AWAY=main=2,second=3\n"
                               f"CLAUDE_BIN={FAKE}\nTRUST_DIRS={T}\nOFF_HOURS=00:00-00:00\n")
sys.path.insert(0, str(HERE))
import opq  # noqa: E402
import opq_seats  # noqa: E402

fails = 0


def check(name, ok, got=None):
    global fails
    if not ok:
        fails += 1
        print(f"FAIL {name}" + (f": got {got!r}" if got is not None else ""))


def q(*args, env=None):
    return subprocess.run([sys.executable, str(HERE / "q"), *args], capture_output=True, text=True, env={**os.environ, **(env or {})}, timeout=180)


def tmux_ls() -> str:
    return subprocess.run(["tmux", "ls"], capture_output=True, text=True).stdout


def everything_but_the_seat(token: str) -> list[str]:
    """Files outside the seat's own settings.json that hold the token (the queue's database, its state, the logs). grep
    runs in a child process: opening the database's files here would drop this process's SQLite locks on them."""
    r = subprocess.run(["grep", "-rlF", token, str(T), str(HOME / ".fake-claude")], capture_output=True, text=True)
    return [x for x in r.stdout.splitlines() if x]


con = opq.db()

# ── add a token seat: one browser trip ──
r = q("account", "add", "fourth", "--token", "--owner", "Spare seat")
out = r.stdout + r.stderr
check("q account add --token starts setup-token", r.returncode == 0 and "one-year-token seat" in out, out)
check("… hands over the whole sign-in link", "state=fake-token-state-123" in out and "seat's account" in out, out)
check("… the folder isn't made until the token works", not (HOME / ".claude3").exists())
st = json.loads(opq.kv_get(con, "account_add") or "{}")
tmp = Path(st.get("tmp") or "/nonexistent")
check("… under a throwaway folder at mode 700", tmp.is_dir() and stat.S_IMODE(tmp.stat().st_mode) == 0o700, st)
check("… in its own tmux session", "gf-token-fourth" in tmux_ls(), tmux_ls())

r = q("account", "code", "notacode")
check("a wrong code is refused", r.returncode != 0 and "no token" in (r.stdout + r.stderr), r.stdout + r.stderr)
check("… nothing added", "fourth" not in opq.config()["ACCOUNTS"])

r = q("account", "code", "FAKE-CODE-123#abcd")
out = r.stdout + r.stderr
check("the right code makes and checks the token", r.returncode == 0 and "The token works" in out, out)
seat = HOME / ".claude3"
s = json.loads((seat / "settings.json").read_text())
token = (s.get("env") or {}).get("CLAUDE_CODE_OAUTH_TOKEN") or ""
check("… pinned in the new folder's settings.json", token.startswith("sk-" + "ant-oat01-") and len(token) == 108, len(token))
check("… settings.json is mode 600, the folder 700", stat.S_IMODE((seat / "settings.json").stat().st_mode) == 0o600
      and stat.S_IMODE(seat.stat().st_mode) == 0o700)
check("… the gate hook is in it", "q-gate" in json.dumps(s.get("hooks", {})), s.get("hooks"))
check("… the first-run screens are filled in", json.loads((seat / ".claude.json").read_text()).get("hasCompletedOnboarding") is True)
check("… a date record a year out", abs(opq_seats.token_meta(str(seat))["expires_at"] - (time.time() + 365 * DAY)) < 120)
check("… in ACCOUNTS with its owner", opq.kv_list(opq.config()["ACCOUNTS"]).get("fourth", "").endswith(".claude3")
      and opq.owners().get("fourth") == "Spare seat", (opq.config()["ACCOUNTS"], opq.owners()))
check("… says what it runs", "never Varys" in out and "good until" in out, out)
check("… the token is never printed", token not in out)
check("… the session and its folder are gone", "gf-token-fourth" not in tmux_ls() and not tmp.exists(), tmux_ls())
check("… nothing half-done", opq.kv_get(con, "account_add") in (None, ""))
check("… the token is nowhere else (queue, state, logs, a backup)", everything_but_the_seat(token) == []
      and not list(seat.glob("settings.json.*")), (everything_but_the_seat(token), list(seat.glob("settings.json.*"))))
check("opq.is_token_account", opq.is_token_account("fourth"))

# ── its usage, from the probe ──
u = opq.usage(str(seat), max_age=0)
check("its usage reads off the probe", u.get("ok") and u["seven_day"] == 12.0 and u.get("via") == "probe", u)
r = q("accounts")
out = r.stdout
row = next((x for x in out.splitlines() if x.startswith("fourth")), "")
check("q accounts: kind, owner, end, spare and reset", "1-year token" in row and "Spare seat" in row and "73 of 85" in row, out)
check("… an end date next year isn't cut short", "365 days)" in row, row)
check("… main is a sign-in with its real end date", any(x.startswith("main") and "sign-in" in x and "12 days" in x for x in out.splitlines()), out)
rows = json.loads(q("accounts", "--json").stdout)
check("q accounts --json", {x["name"]: x["kind"] for x in rows} == {"main": "login", "second": "login", "fourth": "token"}, rows)

# ── a token file ──
tf = T / "tok.txt"
tf.write_text("sk-" + "ant-oat01-" + "F" * 95 + "\n")
r = q("account", "add", "fifth", "--token-file", str(tf), "--owner", "Content team")
out = r.stdout + r.stderr
check("--token-file adds a seat", r.returncode == 0 and "fifth" in opq.config()["ACCOUNTS"], out)
check("… and says to delete the file", f"rm {tf}" in out, out)
bad = T / "bad.txt"
bad.write_text("sk-" + "ant-oat01-" + "BAD" + "x" * 92)
r = q("account", "add", "sixth", "--token-file", str(bad))
check("a token that doesn't work is refused, nothing pinned", r.returncode != 0 and "sixth" not in opq.config()["ACCOUNTS"]
      and "BADx" not in r.stdout + r.stderr, r.stdout + r.stderr)
nottok = T / "nottok.txt"
nottok.write_text("hello")
check("a file without a token is refused", q("account", "add", "sixth", "--token-file", str(nottok)).returncode != 0)

# ── renew: a new token; a new sign-in ──
before = opq_seats.token_meta(str(seat))["minted_at"]
r = q("account", "renew", "fourth")
check("renew on a token seat starts setup-token", r.returncode == 0 and "new one-year token" in r.stdout and "fake-token-state" in r.stdout, r.stdout + r.stderr)
r = q("account", "code", "FAKE-CODE-9#zzzz")
out = r.stdout + r.stderr
new_tok = json.loads((seat / "settings.json").read_text())["env"]["CLAUDE_CODE_OAUTH_TOKEN"]
check("… the code pins the new token in place", r.returncode == 0 and "has a new one-year token" in out and new_tok != token
      and opq_seats.token_meta(str(seat))["minted_at"] > before, out)
check("… still one account called fourth", list(opq.kv_list(opq.config()["ACCOUNTS"])).count("fourth") == 1)

r = q("account", "renew", "main")
check("renew on a sign-in account opens /login in a session", r.returncode == 0 and "Signing main in again" in r.stdout
      and "fake-relogin-123" in r.stdout, r.stdout + r.stderr)
r = q("account", "code", "FAKE-CODE-5#yyyy")
out = r.stdout + r.stderr
new_rte = (opq._creds(str(HOME / ".claude")) or {}).get("refreshTokenExpiresAt")
check("… the code signs it in again with a new end date", r.returncode == 0 and "signed in again" in out and new_rte and new_rte > rte, out)
check("… and the session is closed", "gf-login-main" not in tmux_ls(), tmux_ls())

# ── the watch with stand-in dates ──
(HOME / ".claude2" / ".credentials.json").write_text(json.dumps({"claudeAiOauth": {
    "accessToken": "x", "refreshToken": "y", "refreshTokenExpiresAt": int((time.time() + 10 * DAY) * 1000)}}))
d = lambda n: time.strftime("%Y-%m-%d", time.localtime(time.time() + n * DAY))  # noqa: E731
r = q("account", "watch", "--at", d(6), "--at", d(7), "--at", d(9), "--at", d(10), "--at", d(11), "--at", d(12))
out = r.stdout
said = [x for x in out.splitlines() if "would say" in x and "second's" in x]
check("a dry run over stand-in dates: second's 5 days, 1 day and dead, once each", len(said) == 3
      and "ends in" in said[0] and ("1 day" in said[1] or "hours" in said[1]) and "has ended" in said[2], out)
check("… urgent from the last warning on", "(urgent)" not in said[0] and all("(urgent)" in x for x in said[1:]), said)
check("… a dry run changes nothing", not (opq.STATE_DIR / opq_seats.ALERTS_FILE).exists())
r = q("account", "watch")
check("the watch for real: nothing due today", r.returncode == 0 and "nothing new to say" in r.stdout, r.stdout + r.stderr)
(HOME / ".claude2" / ".credentials.json").write_text(json.dumps({"claudeAiOauth": {
    "accessToken": "x", "refreshToken": "y", "refreshTokenExpiresAt": int((time.time() + 3 * DAY) * 1000)}}))
r = q("account", "watch")
check("… 3 days left: said once, on the for-you list", "said" in r.stdout and "second's sign-in ends in 3 days" in r.stdout, r.stdout)
front = [m["text"] for m in con.execute("SELECT text FROM messages WHERE kind='credential'")]
check("… one for-you line with the renew command", len(front) == 1 and "q account renew second" in front[0], front)
q("account", "watch")
check("… not twice", con.execute("SELECT count(*) FROM messages WHERE kind='credential'").fetchone()[0] == 1)
nv = opq.needs_view(con)
card = next((c for c in nv["accounts"] if c["account"] == "second"), None)
check("Needs you carries a card for it", card and card["head"].startswith("Sign-in · 3 days") and card["primary"]["label"] == "Sign in again", nv["accounts"])
check("… only for what's due", [c["account"] for c in nv["accounts"]] == ["second"], nv["accounts"])
opq.kv_set(con, "cred_later:second", card["mark"])
check("… Later hides it until the next level", not opq.credential_cards(con))

# ── roles ──
r = q("settings", "PUBLISHER_ACCOUNT=fourth")
check("a token seat can't be the publisher", r.returncode != 0 and "one-year token" in r.stdout + r.stderr, r.stdout + r.stderr)
check("… nor offered as one", "fourth" not in [c[0] for c in opq._choices({"key": "PUBLISHER_ACCOUNT", "choices": "accounts"}, opq.config())])
r = q("add", "needs Drive", "--go")
check("a task to place", r.returncode == 0, r.stdout + r.stderr)
KEEP = [con]  # connections stay open: closing one drops this process's locks on the file (SQLite on POSIX)
con = opq.db()  # a fresh connection: an unfinished fetchone() above holds an old snapshot
KEEP.append(con)
tid = con.execute("SELECT max(id) FROM tasks").fetchone()[0]
r = q("set", str(tid), "login_only=1")
con = opq.db()
KEEP.append(con)
check("q set N login_only=1", r.returncode == 0 and opq.get_task(con, tid)["login_only"] == 1, r.stdout + r.stderr)
check("… and it can't then be pinned to a token seat", q("set", str(tid), "account=fourth").returncode != 0)
import importlib.machinery  # noqa: E402
import importlib.util  # noqa: E402
spec = importlib.util.spec_from_loader("qd", importlib.machinery.SourceFileLoader("qd", str(HERE / "q-dispatch")))
qd = importlib.util.module_from_spec(spec)
sys.argv = ["q-dispatch", "--dry-run"]
spec.loader.exec_module(qd)
import opq_pickup  # noqa: E402
usage = {"main": {"ok": True, "five_hour": 90, "seven_day": 99}, "second": {"ok": True, "five_hour": 90, "seven_day": 99},
         "fourth": {"ok": True, "five_hour": 1, "seven_day": 5}, "fifth": {"ok": True, "five_hour": 1, "seven_day": 5}}
view = opq_pickup.accounts_view(con, opq.config(), "away", usage)
p = opq_pickup.pickup(con, opq.config(), view, [], paused=False, shutdown=False)
row = next(x for x in p["line"] if x["id"] == tid)
check("a login_only task never starts on a token seat", row["next"] is None and "sign-in" in (row["held_by"] or ""), row)
opq.update(con, tid, login_only=None)
p = opq_pickup.pickup(con, opq.config(), view, [], paused=False, shutdown=False)
row = next(x for x in p["line"] if x["id"] == tid)
check("… without it, a token seat with room takes it", row["next"] in ("fourth", "fifth"), row)
wb = qd.fill("worker-brief.md", opq.get_task(con, tid), con, "fourth")
check("the worker brief on a token seat says what it can't do", "ONE-YEAR-TOKEN SEAT" in wb and "login_only=1" in wb and "@@" not in wb, wb[:400])
wb = qd.fill("worker-brief.md", opq.get_task(con, tid), con, "main")
check("… and nothing on a sign-in account", "ONE-YEAR-TOKEN" not in wb and "@@SEAT@@" not in wb)
pb = qd.fill("planner-brief.md", opq.get_task(con, tid), con, "second")
check("the planner brief asks for login_only when connectors are needed", "login_only=1" in pb and "@@" not in pb)

# ── rename and remove carry the owner ──
r = q("account", "rename", "fifth", "spare5")
check("rename carries the owner", r.returncode == 0 and opq.owners().get("spare5") == "Content team" and "fifth" not in opq.owners(), opq.owners())
q("account", "rm", "spare5")
check("remove drops it", "spare5" not in opq.owners())
page = T / "page.html"
page.write_text("<p>" + tf.read_text() + "</p>")
r = q("artifact", str(page))
check("a page holding a token is refused", r.returncode != 0 and "token" in r.stdout + r.stderr, r.stdout + r.stderr)
srv.shutdown()

print("token accounts: " + ("ok" if not fails else f"{fails} failed"))
sys.exit(1 if fails else 0)
