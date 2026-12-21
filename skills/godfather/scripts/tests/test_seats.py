#!/usr/bin/env python3
"""#163: one-year-token seats (opq_seats, ported from the original's seat_tokens.py with its tests) and a token seat's usage.

Pinning puts the token in the seat's settings.json env (merged, mode 600) with a date record beside it; unpin takes it
out. A sign-in ends at its refresh token's date, a token a year after it was made; the alert state says each level
once per credential. The token is read off a terminal's text through colour codes and a wrap. A token seat's usage
comes from the headers of a one-token request (a stand-in server here): a 429 still reads, a 401 or 403 is a refused
token. No network, no real claude. Run: tests/sandbox.sh python3 tests/test_seats.py"""
import os as _o, pwd as _pw, sys as _s  # #430 home guard: tests write fake logins under HOME, so never a real one
_h, _sb = _o.path.realpath(_o.environ.get("HOME") or "/nonexistent"), _o.path.realpath(_o.environ.get("SANDBOX") or "/nonexistent")
if not _o.environ.get("SANDBOX") or not (_h + "/").startswith(_sb + "/") or _h == _o.path.realpath(_pw.getpwuid(_o.getuid()).pw_dir):
    raise SystemExit("REFUSING to run %s: it writes fake logins under HOME (%s). Run it in a sandbox: tests/sandbox.sh python3 %s (or tests/run-unit.sh <name>)" % (_s.argv[0], _h, _s.argv[0]))
import http.server
import json
import os
import stat
import sys
import tempfile
import threading
import time
from pathlib import Path

T = Path(tempfile.mkdtemp())
HOME = Path(os.environ.get("HOME", T))
HERE = Path(__file__).resolve().parent.parent
os.environ.update(OPQ_DB=f"{T}/q.db", OPQ_STATE=f"{T}/state", OPQ_CONFIG=f"{T}/config", OPQ_DATA=str(T), OPQ_NO_KICK="1")
for k in ("OPQ_ROLE", "OPQ_TASK", "OPQ_SESSION", "OPQ_UNATTENDED", "CLAUDE_CODE_OAUTH_TOKEN"):
    os.environ.pop(k, None)
sys.path.insert(0, str(HERE))
import opq_seats as ST  # noqa: E402

DAY = 86400
NOW = 1_790_000_000.0
# composed, never a literal: scrub_check (and the original's porter) flag sk-ant-… strings
PREFIX = "sk-" + "ant-" + "oat01-"
TOKEN = PREFIX + "A" * 95
fails = 0


def check(name, ok, got=None):
    global fails
    if not ok:
        fails += 1
        print(f"FAIL {name}" + (f": got {got!r}" if got is not None else ""))


def raises(fn, exc=ValueError):
    try:
        fn()
    except exc:
        return True
    return False


def make_seat(name, rt_days=None, wiped=False, settings=None, email="drone@example.com"):
    d = T / "seats" / name
    d.mkdir(parents=True)
    (d / ".claude.json").write_text(json.dumps({"oauthAccount": {"emailAddress": email, "organizationName": "An Org"}}))
    if rt_days is not None or wiped:
        oauth = {"accessToken": "" if wiped else "at", "refreshToken": "" if wiped else "rt",
                 "expiresAt": 0 if wiped else int((NOW + 3600) * 1000),
                 "refreshTokenExpiresAt": int((NOW + (rt_days or -1) * DAY) * 1000)}
        (d / ".credentials.json").write_text(json.dumps({"claudeAiOauth": oauth}))
    (d / "settings.json").write_text(json.dumps(settings if settings is not None else {"theme": "dark"}, indent=2))
    return str(d)


check("the fake token has a real token's length", len(TOKEN) == ST.TOKEN_LEN, len(TOKEN))

# ── pinning ──
cfg = make_seat("p1", settings={"theme": "dark", "env": {"FOO": "1"}})
meta = ST.pin(cfg, TOKEN, email="drone@example.com", now=NOW, owner="Field team")
s = json.loads(Path(cfg, "settings.json").read_text())
check("pin merges into settings env and keeps the other keys", s["theme"] == "dark" and s["env"]["FOO"] == "1" and s["env"][ST.ENV_KEY] == TOKEN, s)
check("… the date record says a year", abs(meta["expires_at"] - (NOW + 365 * DAY)) < 1 and meta["owner"] == "Field team", meta)
check("… and never holds the token", TOKEN not in Path(cfg, ST.META_FILE).read_text())
for f in ("settings.json", ST.META_FILE):
    mode = stat.S_IMODE(os.stat(os.path.join(cfg, f)).st_mode)
    check(f"pin makes {f} private (600)", mode == 0o600, oct(mode))
check("pinned_token reads it", ST.pinned_token(cfg) == TOKEN)
check("is_token_seat", ST.is_token_seat(cfg))

cfg = make_seat("p2")
before = Path(cfg, "settings.json").read_text()
bogus = "sk-" + "ant-api03-" + "notanoauthtoken"
check("pin refuses what isn't a setup-token", raises(lambda: ST.pin(cfg, bogus, now=NOW)))
check("… and leaves settings.json alone", Path(cfg, "settings.json").read_text() == before)
try:
    ST.valid_token(bogus)
except ValueError as e:
    check("… the refusal never repeats what was given", bogus not in str(e) and "notanoauth" not in str(e), str(e))

cfg = make_seat("p3")
Path(cfg, "settings.json").write_text("{ not json")
check("pin never clobbers a settings file it can't read", raises(lambda: ST.pin(cfg, TOKEN, now=NOW)))
check("… it stays as it was", Path(cfg, "settings.json").read_text() == "{ not json")

cfg = make_seat("p4")
check("no token on a fresh seat", ST.pinned_token(cfg) is None and not ST.is_token_seat(cfg))
Path(cfg, ".oauth-token").write_text(PREFIX + "legacy\n")
check("the original's older file counts", ST.pinned_token(cfg) == PREFIX + "legacy")
ST.pin(cfg, TOKEN, now=NOW)
check("settings.json comes first", ST.pinned_token(cfg) == TOKEN)

cfg = make_seat("p5", settings={"theme": "dark"})
ST.pin(cfg, TOKEN, now=NOW)
check("unpin says it changed something", ST.unpin(cfg) is True)
check("… settings.json is back as it was", json.loads(Path(cfg, "settings.json").read_text()) == {"theme": "dark"})
check("… the date record is gone", not Path(cfg, ST.META_FILE).exists() and ST.pinned_token(cfg) is None)
check("… and a second unpin changes nothing", ST.unpin(cfg) is False)

# ── expiry ──
e = ST.credential_expiry(make_seat("e1", rt_days=22), now=NOW)
check("a live sign-in ends at its refresh token's date", e["kind"] == "login" and not e["dead"] and abs(e["days_left"] - 22) < 0.01, e)
e = ST.credential_expiry(make_seat("e2", rt_days=21, wiped=True), now=NOW)
check("a wiped sign-in is dead though its date survives", e["kind"] == "login" and e["dead"], e)
e = ST.credential_expiry(make_seat("e3"), now=NOW, login_blob_=None)
check("no credential at all is dead", e["kind"] == "none" and e["dead"], e)
cfg = make_seat("e4", rt_days=-3, wiped=True)
ST.pin(cfg, TOKEN, now=NOW - 300 * DAY)
e = ST.credential_expiry(cfg, now=NOW)
check("a pinned token's end comes from its record (the dead sign-in doesn't matter)",
      e["kind"] == "setup-token" and not e["dead"] and not e["estimated"] and abs(e["days_left"] - 65) < 0.01, e)
cfg = make_seat("e5")
Path(cfg, ".oauth-token").write_text(PREFIX + "legacy")
os.utime(Path(cfg, ".oauth-token"), (NOW - 10 * DAY, NOW - 10 * DAY))
e = ST.credential_expiry(cfg, now=NOW)
check("a token with no record is estimated from the file's date", e["estimated"] and abs(e["days_left"] - 355) < 0.01, e)
mcp_only = make_seat("e6")
Path(mcp_only, ".credentials.json").write_text(json.dumps({"mcpOAuth": {"canva|x": {"serverName": "canva", "accessToken": ""}}}))
e = ST.credential_expiry(mcp_only, now=NOW)
check("a credentials file holding only connector state isn't a sign-in (Linux: none)", e["kind"] == "none", e)


bare = T / "seats" / "bare"
bare.mkdir()
e = ST.watch_expiries([{"name": "bare", "dir": str(bare)}], now=NOW)["bare"]
check("a folder never signed in (no record, no token) is no seat: nothing to warn", e.get("unknown") and not e["dead"]
      and ST.level_of(e) is None and ST.alerts_due({"bare": e}, {}, now=NOW)[0] == [], e)
gone = make_seat("e7")  # signed in once (a record), its login gone
e = ST.watch_expiries([{"name": "gone", "dir": gone}], now=NOW)["gone"]
check("… one that was signed in and lost it is dead", e["dead"] and ST.level_of(e) == "dead", e)

# ── alerting ──
def _exp(days=None, dead=False, kind="login", expires_at=None):
    return {"kind": kind, "dead": dead, "days_left": days, "estimated": False,
            "expires_at": expires_at if expires_at is not None else NOW + (days or 0) * DAY}


a, _ = ST.alerts_due({"s": _exp(20)}, {}, now=NOW)
check("no alert while there are weeks left", a == [], a)
at = NOW + 4.5 * DAY
a1, st = ST.alerts_due({"s": _exp(4.5, expires_at=at)}, {}, now=NOW)
a2, st = ST.alerts_due({"s": _exp(4.4, expires_at=at)}, st, now=NOW)
a3, st = ST.alerts_due({"s": _exp(0.8, expires_at=at)}, st, now=NOW)
a4, st = ST.alerts_due({"s": _exp(-0.1, dead=True, expires_at=at)}, st, now=NOW)
a5, st = ST.alerts_due({"s": _exp(-0.2, dead=True, expires_at=at)}, st, now=NOW)
check("each level fires exactly once: 5 days, 1 day, dead",
      [[x["level"] for x in y] for y in (a1, a2, a3, a4, a5)] == [["warn5"], [], ["warn1"], ["dead"], []], (a1, a2, a3, a4, a5))
a, st = ST.alerts_due({"s": _exp(0.5)}, {}, now=NOW)
again, _ = ST.alerts_due({"s": _exp(0.4, expires_at=a[0]["expires_at"])}, st, now=NOW)
check("jumping past a level sends only the most urgent one", [x["level"] for x in a] == ["warn1"] and again == [], (a, again))
_, st = ST.alerts_due({"s": _exp(-1, dead=True, expires_at=NOW - DAY)}, {}, now=NOW)
a, _ = ST.alerts_due({"s": _exp(4, expires_at=NOW + 4 * DAY)}, st, now=NOW)
check("a fresh sign-in re-arms the alerts", [x["level"] for x in a] == ["warn5"], a)
check("level_of", [ST.level_of(_exp(d, dead=d < 0)) for d in (20, 4, 0.5, -1)] == [None, "warn5", "warn1", "dead"])

# ── reading the token off the screen ──
t = ("\x1b[32m✓\x1b[39m Long-lived authentication token created successfully!\r\n\r\n"
     "Your OAuth token (valid for 1 year):\r\n\r\n"
     "\x1b[1m" + TOKEN[:60] + "\r\n" + TOKEN[60:] + "\x1b[22m\r\n\r\n"
     "Store this token securely. You won't be able to see it again.\r\n")
check("the token survives colour codes and a hard wrap", TOKEN in ST.extract_setup_tokens(t), ST.extract_setup_tokens(t))
t = "Your OAuth token (valid for 1 year):\n\n" + TOKEN + "\n\nStore this token securely.\n"
check("one line doesn't swallow the next", ST.extract_setup_tokens(t)[0] == TOKEN)
check("nothing on a screen without one", ST.extract_setup_tokens("Paste code here if prompted >") == [])

# ── first-run screens ──
d = T / "fresh"
d.mkdir()
check("skip_first_run writes the onboarding keys", ST.skip_first_run(str(d), "2.1.0"))
j = json.loads((d / ".claude.json").read_text())
check("… done onboarding, a theme, the version", j.get("hasCompletedOnboarding") is True and j.get("theme") and j.get("lastOnboardingVersion") == "2.1.0", j)
check("… mode 600", stat.S_IMODE(os.stat(d / ".claude.json").st_mode) == 0o600)
(d / ".claude.json").write_text(json.dumps({"theme": "light", "oauthAccount": {"emailAddress": "x"}}))
ST.skip_first_run(str(d))
j = json.loads((d / ".claude.json").read_text())
check("… keeps what's there", j["theme"] == "light" and j["oauthAccount"] == {"emailAddress": "x"} and j["hasCompletedOnboarding"] is True, j)

# ── usage off the headers ──
H = {"anthropic-ratelimit-unified-5h-utilization": "0.04", "anthropic-ratelimit-unified-5h-reset": "1790790000",
     "anthropic-ratelimit-unified-5h-status": "allowed", "anthropic-ratelimit-unified-7d-utilization": "0.27",
     "anthropic-ratelimit-unified-7d-reset": "1790848800", "anthropic-ratelimit-unified-7d-status": "allowed_warning"}
u = ST.usage_from_headers(H)
check("headers as percentages", (u["five_hour"], u["seven_day"]) == (4.0, 27.0) and u["ok"], u)
check("… resets as ISO times", u["seven_day_resets"].startswith("2026-10-01T10:00") and u["five_hour_resets"].startswith("2026-09-30T17:40"), u)
check("… not locked", u["locked"] is False)
full = {**H, "anthropic-ratelimit-unified-5h-utilization": "1.0", "anthropic-ratelimit-unified-5h-status": "rejected",
        "anthropic-ratelimit-unified-7d_oi-utilization": "0.81", "anthropic-ratelimit-unified-overage-status": "rejected",
        "anthropic-ratelimit-unified-overage-disabled-reason": "out_of_credits"}
u = ST.usage_from_headers(full)
check("a rejected window locks it", u["locked"] and u["five_hour"] == 100.0, u)
check("… a model's own weekly limit and extra usage come along", u["scoped"][0]["code"] == "oi" and u["scoped"][0]["pct"] == 81.0
      and u["overage"]["reason"] == "out_of_credits", u)
check("no usage headers is an error", raises(lambda: ST.usage_from_headers({"content-type": "x"})))

# ── the probe, against a stand-in server ──
SEEN = []
MODE = {"status": 200, "by_model": {}}


class Probe(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)))
        SEEN.append({"model": body["model"], "auth": self.headers.get("Authorization"), "max_tokens": body["max_tokens"]})
        status, headers = MODE["by_model"].get(body["model"], (MODE["status"], H))
        self.send_response(status)
        for k, v in headers.items():
            self.send_header(k, v)
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"{}")

    def log_message(self, *a):
        pass


srv = http.server.HTTPServer(("127.0.0.1", 0), Probe)
threading.Thread(target=srv.serve_forever, daemon=True).start()
os.environ["OPQ_PROBE_URL"] = f"http://127.0.0.1:{srv.server_port}/v1/messages"
u = ST.probe_usage(TOKEN, ["claude-haiku-5-5", "claude-haiku-4-5"])
check("the probe reads usage off one request", u["seven_day"] == 27.0 and len(SEEN) == 1 and SEEN[0]["model"] == "claude-haiku-5-5", (u, SEEN))
check("… a one-token request, the token as a bearer", SEEN[0]["max_tokens"] == 1 and SEEN[0]["auth"] == "Bearer " + TOKEN, SEEN)
SEEN.clear()
MODE["by_model"] = {"claude-haiku-5-5": (400, {})}
u = ST.probe_usage(TOKEN, ["claude-haiku-5-5", "claude-haiku-4-5"])
check("a model whose reply has no numbers falls back to the next", [x["model"] for x in SEEN] == ["claude-haiku-5-5", "claude-haiku-4-5"]
      and u["model"] == "claude-haiku-4-5", SEEN)
MODE["by_model"] = {}
MODE["status"] = 429
check("a 429 still reads (the seat is full)", ST.probe_usage(TOKEN, ["m"])["seven_day"] == 27.0)
MODE["status"] = 401
check("a 401 is a refused token", raises(lambda: ST.probe_usage(TOKEN, ["m"]), ST.TokenRefused))
SEEN.clear()
MODE["status"] = 403
check("… so is a 403, and no other model is tried", raises(lambda: ST.probe_usage(TOKEN, ["a", "b"]), ST.TokenRefused) and len(SEEN) == 1, SEEN)
check("the default probe models", ST.probe_models({}) == ["claude-haiku-5-5", "claude-haiku-4-5"]
      and ST.probe_models({"USAGE_PROBE_MODELS": "x, y"}) == ["x", "y"])

# ── opq.usage() on a token seat ──
seat = T / ".claude3"
seat.mkdir()
(seat / "settings.json").write_text("{}")
ST.pin(str(seat), TOKEN)
Path(f"{T}/config").write_text(f"ACCOUNTS=main={HOME}/.claude,fourth={seat}\nUSAGE_PROBE_MODELS=claude-haiku-5-5\n")
import opq  # noqa: E402
MODE["status"] = 200
SEEN.clear()
u = opq.usage(str(seat))
check("opq.usage reads a token seat off the probe", u.get("ok") and u["seven_day"] == 27.0 and u.get("via") == "probe", u)
check("… and keeps it ten minutes", u.get("ttl") == 600, u)
opq.usage(str(seat))
check("… a second read in that time costs no request", len(SEEN) == 1, SEEN)
cache = (opq.STATE_DIR / f"usage-{seat.name}.json").read_text()
check("… the cache never holds the token", TOKEN not in cache and "oat01" not in cache)
check("… and the token seat's policy allows work", opq.usage_policy("fourth", u)["launch"])
MODE["status"] = 401
u = opq.usage(str(seat), max_age=0)
check("a refused token: usage says so", u.get("auth") == "token-refused" and not u.get("ok") and u.get("login_blocked"), u)
pol = opq.usage_policy("fourth", u)
check("… nothing new starts there, and the why says a new token", not pol["launch"] and "token" in pol["why"], pol)
cred = opq.credential("fourth", str(seat), u)
check("… the watch counts it dead (refused)", cred["dead"] and cred["refused"] and cred["level"] == "dead" and cred["kind"] == "token", cred)
check("opq_platform.has_login counts a token seat", opq.plat.has_login(str(seat)))
check("is_token_account", opq.is_token_account("fourth") and not opq.is_token_account("main"))
check("a token seat can't be Varys's or the publisher's", opq.role_refusal("GODFATHER_ACCOUNT", "fourth")
      and opq.role_refusal("PUBLISHER_ACCOUNT", "fourth") and not opq.role_refusal("GODFATHER_ACCOUNT", "main"))
Path(f"{T}/config").write_text(f"ACCOUNTS=main={HOME}/.claude,fourth={seat}\nPUBLISHER_ACCOUNT=fourth\n")
check("… a token seat named publisher falls back to Varys's", opq.publisher_account() == "main", opq.publisher_account())
srv.shutdown()

print("seats: " + ("ok" if not fails else f"{fails} failed"))
sys.exit(1 if fails else 0)
