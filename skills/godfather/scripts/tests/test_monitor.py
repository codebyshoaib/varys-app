#!/usr/bin/env python3
"""#125: monitors. A monitor is a source, a query, how often, what normal is and where it shows; the tick runs it as a
plain query (no model), keeps every reading and judges it against the same hour over the last 7 days, fixed lines and
silent rules. Red only after 2 readings in a row (silent at once), told once per red spell (urgent, on the for-you
list), a small model's why capped a day; three failures pause it; keys by name only, never kept or shown; inbox items
(phone numbers masked) open, become tasks or are dismissed; one plain morning line. Against a throwaway queue with the
clock stubbed, sources faked, a local HTTP server standing in for Axiom / a web address / a sheet / Slack, and a fake
psql. Run: tests/sandbox.sh python3 tests/test_monitor.py"""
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
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

T = Path(tempfile.mkdtemp())
os.environ.update(OPQ_DB=f"{T}/q.db", OPQ_STATE=f"{T}/state", OPQ_CONFIG=f"{T}/config", OPQ_DATA=str(T), OPQ_NO_KICK="1")
for k in ("OPQ_ROLE", "OPQ_TASK", "OPQ_SESSION", "OPQ_UNATTENDED"):
    os.environ.pop(k, None)
ENV = T / "monitors.env"
SECRET = "tok-very-secret-123456"
ENV.write_text(f"AXIOM_TOKEN={SECRET}\nexport PG_URL='postgresql://ro_user:pg-pass-987654@example.com:6543/app?sslmode=require'\n"
               f"SLACK_TOKEN={SECRET}\nAPI_KEY={SECRET}\n")
os.chmod(ENV, 0o600)
Path(f"{T}/config").write_text(f"ACCOUNTS=main={T}/main\nMONITOR_ENV={ENV}\nMONITOR_MORNING=off\nMONITOR_EXPLAIN_MAX=2\n")
HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
import opq  # noqa: E402
import opq_monitor as mon  # noqa: E402

fails = 0


def check(name, ok, got=None):
    global fails
    if not ok:
        fails += 1
        print(f"FAIL {name}" + (f": got {got!r}" if got is not None else ""))


def q(*args, env=None):
    return subprocess.run([sys.executable, str(HERE / "q"), *args], capture_output=True, text=True, env={**os.environ, **(env or {})})


def at(day, hh, mm=0):  # Nov 2026
    return time.mktime((2026, 11, day, hh, mm, 0, 0, 0, -1))


CLOCK = [at(1, 12)]
opq.now = lambda: CLOCK[0]
con = opq.db()

# ── judging (pure) ────────────────────────────────────────────────────────────────────────────
J = mon.judge
week = [10, 20, 30, 25, 15, 22, 18]
v = J(22, at(8, 12), week, {}, True, [])
check("within the usual: normal, band = the week's range", v["level"] == "normal" and v["lo"] == 10 and v["hi"] == 30 and v["med"] == 20, v)
v = J(35, at(8, 12), week, {}, True, [])
check("above the range, under 2x: high (amber)", v["level"] == "high" and not v["red"] and v["state"] == "high", v)
v = J(45, at(8, 12), week, {}, True, [])
check("over 2x the median and the range: red level, but one reading is only amber", v["level"] == "red-high" and not v["red"]
      and v["state"] == "high · red if it stays", v)
v = J(45, at(8, 12), week, {}, True, ["red-high"])
check("… two in a row: red, very high", v["red"] and v["state"] == "very high", v)
v = J(45, at(8, 12), week, {"floor": 50}, True, ["red-high"])
check("the floor: under it, never red", v["level"] == "high" and not v["red"], v)
v = J(45, at(8, 12), week, {"bad": "down"}, True, ["red-high"])
check("bad=down: high isn't bad", v["level"] == "normal", v)
v = J(5, at(8, 12), week, {"bad": "up"}, True, [])
check("bad=up: low isn't bad", v["level"] == "normal", v)
v = J(5, at(8, 12), week, {}, True, ["red-low"])
check("both ways: very low after two", v["red"] and v["state"] == "very low", v)
v = J(5, at(8, 12), [], {}, False, [])
check("learning: no band", v["level"] == "learning" and v["lo"] is None, v)
v = J(120, at(8, 12), [], {"red_above": 100}, False, ["red-high"])
check("a fixed line applies while learning", v["red"] and "over the line" in v["why"], v)
v = J(120, at(8, 12), [], {"red_above": 100, "confirm": 1}, False, [])
check("confirm 1: red at once", v["red"], v)
v = J(120, at(8, 12), [], {"red_above": 100}, False, [], daily=True)
check("a daily monitor: one reading is enough", v["red"], v)
v = J(0, at(8, 15), week, {}, True, [], quiet_since=at(8, 12))
check("silent: red at once, with how long", v["red"] and v["level"] == "silent" and v["state"] == "silent 3 h", v)

m = {"nonzero_at": at(8, 9), "approved_at": at(1, 0), "created_at": at(1, 0)}
r = {"silent_h": 3, "silent_window": "08:00-20:00"}
check("silent rule: 3 h since the last message, inside the window", mon.silent_since(m, r, 0, at(8, 12, 30)) == at(8, 9))
check("… not yet at 2 h", mon.silent_since(m, r, 0, at(8, 11)) is None)
check("… never outside the window", mon.silent_since({**m, "nonzero_at": at(7, 21)}, r, 0, at(8, 7)) is None)
check("… counted from the window's start, not the quiet night", mon.silent_since({**m, "nonzero_at": at(7, 21)}, r, 0, at(8, 10)) is None
      and mon.silent_since({**m, "nonzero_at": at(7, 21)}, r, 0, at(8, 11, 5)) == at(8, 8))
check("… a message ends it", mon.silent_since(m, r, 4, at(8, 13)) is None)

# ── adding: checked ───────────────────────────────────────────────────────────────────────────
for args, why in ((dict(name="x", source="command", query="git push origin main"), "gate"),
                  (dict(name="x", source="postgres", query="delete from users", opts={"key": "PG_URL"}), "SELECT"),
                  (dict(name="x", source="postgres", query="select 1; drop table users", opts={"key": "PG_URL"}), "one statement"),
                  (dict(name="x", source="postgres", query="select pg_terminate_backend(1)", opts={"key": "PG_URL"}), "writes"),
                  (dict(name="x", source="postgres", query="select * from t for update", opts={"key": "PG_URL"}), "writes"),
                  (dict(name="x", source="postgres", query="select 1"), "--key"),
                  (dict(name="x", source="url", query="https://example.com", opts={"headers": [f"Authorization: Bearer {SECRET}xxxx"]}), "credential"),
                  (dict(name="x", source="postgres", query="select 1", opts={"key": "postgresql://u:p@h/d"}), "NAME"),
                  (dict(name="x", source="command", query="echo 1", when="in 2h"), "again and again"),
                  (dict(name="", source="command", query="echo 1"), "name"),
                  (dict(name="x", source="nowhere", query="echo 1"), "source")):
    try:
        mon.add(con, **args)
        check(f"refused: {args}", False)
    except ValueError as e:
        check(f"refusal says why ({why})", why.lower() in str(e).lower(), str(e))
check("select with a string holding ';' and a column named updated_at is fine",
      mon.check_sql("select count(*) from t where note <> 'a;b' and updated_at > now() - interval '1 hour';").startswith("select"))

# ── a command monitor through the tick: readings, learning, red once per spell ─────────────────
VAL = [20.0]
RUN = {"command": lambda ctx: VAL[0]}
EXPL = []
explain = lambda mid, rid: EXPL.append((mid, rid))  # noqa: E731
m = mon.add(con, "Errors, last hour", "command", "echo 1", group="Bot", when="every 1h")
check("a new monitor is a draft, not due", m["status"] == "draft" and m["next_at"] is None, m)
check("the tick leaves a draft alone", mon.tick(con, now=CLOCK[0], runners=RUN, explain=explain) == [])
r = mon.run_once(con, m, at=CLOCK[0], runners=RUN, try_=True)
check("--try reads it once, as a try", r["value"] == 20 and con.execute("SELECT try FROM monitor_readings WHERE id=?", (r["id"],)).fetchone()[0] == 1, r)
m = mon.set_status(con, m["id"], "on")
check("approve: on, due now, approved_at set", m["status"] == "on" and m["next_at"] <= CLOCK[0] and m["approved_at"], m)
log = []
for day in range(1, 9):  # a week of hourly readings, 10-30 by hour of day
    for hh in range(24):
        CLOCK[0] = at(day, hh, 2)
        VAL[0] = 20 + (hh % 5) * 2 + (day % 3)
        log += mon.tick(con, now=CLOCK[0], runners=RUN, explain=explain)
m = mon.get(con, m["id"])
n = con.execute("SELECT count(*) FROM monitor_readings WHERE monitor_id=? AND try=0", (m["id"],)).fetchone()[0]
check("one reading an hour from approval on, every one kept", n == 8 * 24 - 12, n)
check("next_at moves on an hour at a time (no drift)", m["next_at"] == at(1, 12) + 8 * 24 * 3600 - 12 * 3600 + 23 * 3600 + 3600 or abs((m["next_at"] - CLOCK[0]) - 3600) < 300, m["next_at"] - CLOCK[0])
first_days = con.execute("SELECT state FROM monitor_readings WHERE monitor_id=? AND try=0 ORDER BY at LIMIT 30", (m["id"],)).fetchall()
check("the first days say learning, day k of 7", first_days[0][0].startswith("learning · day 1 of 7") and first_days[-1][0].startswith("learning · day 2"), first_days[-1][0])
check("after 7 days it knows normal", m["last_state"] == "normal", m["last_state"])
check("every run's log line says no model", all("no model" in ln for ln in log if ln.startswith("monitor #")) and not EXPL, [ln for ln in log if "no model" not in ln][:3])
check("no for-you item while all is normal", not opq.front_pending(con))

CLOCK[0] += 3600
VAL[0] = 200
mon.tick(con, now=CLOCK[0], runners=RUN, explain=explain)
m = mon.get(con, m["id"])
check("one red-level reading: amber, red if it stays; not told", m["last_state"] == "high · red if it stays" and not opq.front_pending(con), m["last_state"])
CLOCK[0] += 3600
lines = mon.tick(con, now=CLOCK[0], runners=RUN, explain=explain)
m = mon.get(con, m["id"])
items = opq.front_pending(con)
check("two in a row: red, on the for-you list, urgent, once", m["last_level"] == "red" and len(items) == 1 and items[0]["urgent"] == 1, [dict(i) for i in items])
check("… the line says what and the usual", "RED · Bot · Errors, last hour: 200" in items[0]["text"] and "usually" in items[0]["text"], items[0]["text"])
check("… a small model is asked once for the why", len(EXPL) == 1 and "small model" in " ".join(lines), (EXPL, lines))
check("… the red spell started", m["red_since"] == CLOCK[0])
for _ in range(3):
    CLOCK[0] += 3600
    mon.tick(con, now=CLOCK[0], runners=RUN, explain=explain)
check("still red: told once only", len(opq.front_pending(con)) == 1 and len(EXPL) == 1, len(opq.front_pending(con)))
CLOCK[0] += 3600
VAL[0] = 22
lines = mon.tick(con, now=CLOCK[0], runners=RUN, explain=explain)
m = mon.get(con, m["id"])
check("back to normal: the spell ends, nothing told", m["red_since"] is None and "red spell over" in lines[0] and len(opq.front_pending(con)) == 1, lines)
opq.mark_delivered(con, [i["id"] for i in opq.front_pending(con)], "test")
for _ in range(2):
    CLOCK[0] += 3600
    VAL[0] = 300
    mon.tick(con, now=CLOCK[0], runners=RUN, explain=explain)
check("a new spell is told again", len(opq.front_pending(con)) == 1 and len(EXPL) == 2, len(opq.front_pending(con)))
opq.mark_delivered(con, [i["id"] for i in opq.front_pending(con)], "test")
VAL[0] = 22
CLOCK[0] += 3600
mon.tick(con, now=CLOCK[0], runners=RUN, explain=explain)
for _ in range(2):
    CLOCK[0] += 3600
    VAL[0] = 300
    lines = mon.tick(con, now=CLOCK[0], runners=RUN, explain=explain)
check("a third spell is told, but the why is capped (2 a day here)", len(opq.front_pending(con)) == 1 and len(EXPL) == 2
      and "no why line: 2 of 2" in lines[0], (lines, EXPL))
opq.mark_delivered(con, [i["id"] for i in opq.front_pending(con)], "test")

# quiet for today
VAL[0] = 22
CLOCK[0] += 3600
mon.tick(con, now=CLOCK[0], runners=RUN, explain=explain)
mon.quiet_today(con, m["id"])
for _ in range(2):
    CLOCK[0] += 3600
    VAL[0] = 300
    lines = mon.tick(con, now=CLOCK[0], runners=RUN, explain=explain)
check("quiet for today: red on Home, nothing on the list", not opq.front_pending(con) and mon.get(con, m["id"])["last_level"] == "red"
      and "quiet" in lines[0], lines)

# the explain step itself: kept on the reading, added to the item that hasn't gone out
con.execute("UPDATE monitors SET quiet_until=NULL, red_since=NULL WHERE id=?", (m["id"],))
CLOCK[0] += 3600
mon.tick(con, now=CLOCK[0], runners=RUN, explain=explain)
it = opq.front_pending(con)[0]
mid, rid = EXPL[-1] if len(EXPL) > 2 else (m["id"], con.execute("SELECT max(id) FROM monitor_readings").fetchone()[0])
prompt_seen = []
why = mon.explain_now(con, m["id"], rid, run=lambda p: prompt_seen.append(p) or "A deploy at 11:58 lines up with the jump; check the release.")
check("explain: the prompt carries the numbers", prompt_seen and "Recent readings" in prompt_seen[0] and "usual" in prompt_seen[0], prompt_seen)
check("… the why is kept on the reading", con.execute("SELECT why FROM monitor_readings WHERE id=?", (rid,)).fetchone()[0] == why and why)
check("… and joins the for-you line not yet said", "Why, as far as the numbers show" in opq.front_pending(con)[0]["text"], opq.front_pending(con)[0]["text"])
opq.mark_delivered(con, [i["id"] for i in opq.front_pending(con)], "test")
ERR_ID = m["id"]
con.execute("UPDATE monitors SET status='paused' WHERE id=?", (ERR_ID,))  # kept red, out of the later ticks' way

# ── three failures pause it; secrets never shown ──────────────────────────────────────────────
def boom(ctx):
    ctx.secret("API_KEY")
    raise mon.MonitorError(ctx.scrub(f"HTTP 401: bad token {SECRET}"))


fm = mon.set_status(con, mon.add(con, "Flaky", "command", "echo 1", when="every 15m")["id"], "on")
for i in range(3):
    CLOCK[0] += 900
    lines = mon.tick(con, now=CLOCK[0], runners={"command": boom}, explain=explain)
fm = mon.get(con, fm["id"])
check("three failures in a row pause it", fm["status"] == "paused" and "paused after 3" in " ".join(lines), (fm["status"], lines))
check("… and say so once (not urgent)", len([i for i in opq.front_pending(con) if "Flaky" in i["text"]]) == 1
      and not any(i["urgent"] for i in opq.front_pending(con) if "Flaky" in i["text"]))
dump = "\n".join(con.iterdump())
check("the secret is never in the queue", SECRET not in dump and "pg-pass-987654" not in dump)
check("… the error is kept, masked", "•••" in (fm["last_note"] or ""), fm["last_note"])
opq.mark_delivered(con, [i["id"] for i in opq.front_pending(con)], "test")

# ── max per tick ──────────────────────────────────────────────────────────────────────────────
many = [mon.set_status(con, mon.add(con, f"M{i}", "command", "echo 1", when="every 1h")["id"], "on")["id"] for i in range(6)]
lines = mon.tick(con, now=CLOCK[0], runners={"command": lambda c: 1.0}, explain=explain, max_runs=4)
check("at most N a tick; the rest wait for the next", sum(ln.startswith("monitor #") for ln in lines) == 4 and "more are due" in lines[-1], lines)
lines = mon.tick(con, now=CLOCK[0], runners={"command": lambda c: 1.0}, explain=explain, max_runs=4)
check("… and run then", sum(ln.startswith("monitor #") for ln in lines) == 2, lines)
for i in many:
    mon.set_status(con, i, "removed")

# ── real sources against a local server ──────────────────────────────────────────────────────
SEEN = []


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _out(self, code, body, ctype="application/json"):
        b = body.encode() if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        SEEN.append(("POST", self.path, dict(self.headers), body))
        if self.headers.get("Authorization") != f"Bearer {SECRET}":
            return self._out(401, '{"message": "bad token ' + SECRET + '"}')
        if "items" in body["apl"]:
            return self._out(200, json.dumps({"tables": [{"fields": [{"name": "_time"}, {"name": "id"}, {"name": "message"}],
                                                          "columns": [["2026-11-14T02:00:00Z", "2026-11-14T02:05:00Z"], ["a1", "a2"],
                                                                      ["send failed for 0300-7654321", "timeout"]]}]}))
        self._out(200, json.dumps({"tables": [{"fields": [{"name": "count_"}], "columns": [[37]]}]}))

    def do_GET(self):
        SEEN.append(("GET", self.path, dict(self.headers), None))
        if self.path.startswith("/down"):
            return self._out(503, "down")
        if self.path.startswith("/json"):
            return self._out(200, json.dumps({"data": {"pending": 7, "rows": [{"id": 1, "topic": "broken", "body": "white page"}]}}))
        if self.path.startswith("/list"):
            return self._out(200, json.dumps([{"id": 9, "created_at": "2026-11-14T05:00:00+00:00", "topic": "idea", "text": "show answers",
                                               "role": "teacher"}]))
        if self.path.startswith("/sheet"):
            return self._out(200, "day,count,note\n2026-11-12,4,x\n2026-11-13,6,y\n", "text/csv")
        if self.path.startswith("/search.messages"):
            if self.headers.get("Authorization") != f"Bearer {SECRET}":
                return self._out(200, '{"ok": false, "error": "invalid_auth"}')
            return self._out(200, json.dumps({"ok": True, "messages": {"total": 2, "matches": [
                {"ts": "1763100000.000100", "text": "the observe link expired", "username": "field lead", "channel": {"id": "C1", "name": "region"},
                 "permalink": "https://example.slack.com/archives/C1/p1"}]}}))
        self._out(404, "{}")


srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
BASE = f"http://127.0.0.1:{srv.server_address[1]}"
CLOCK[0] = at(14, 10)

ax = mon.add(con, "Bot errors", "axiom", "['logs'] | where level == 'error' | summarize count()", when="every 1h", opts={"base": BASE})
r = mon.run_once(con, ax, at=CLOCK[0], try_=True)
post = SEEN[-1]
check("Axiom: the count from the tabular answer", r.get("value") == 37, r)
check("… the token from the env file, in a header", post[2].get("Authorization") == f"Bearer {SECRET}")
check("… the window as startTime / endTime (the last hour)", post[3]["endTime"] == mon.iso(CLOCK[0]) and post[3]["startTime"] == mon.iso(CLOCK[0] - 3600), post[3])
bad = mon.add(con, "Bot errors 2", "axiom", "x | count", when="every 1h", opts={"base": BASE, "key": "API_KEY_MISSING"})
r = mon.run_once(con, bad, at=CLOCK[0], try_=True)
check("a missing key says which, from where", "no API_KEY_MISSING in" in r.get("error", ""), r)
ENV.write_text(ENV.read_text().replace(f"AXIOM_TOKEN={SECRET}", "AXIOM_TOKEN=wrong-token-value-77777"))
r = mon.run_once(con, ax, at=CLOCK[0], try_=True)
check("a refused token: the error, the server's echo of our secret masked", "HTTP 401" in r.get("error", "") and "wrong-token-value-77777" not in r["error"], r)
ENV.write_text(ENV.read_text().replace("AXIOM_TOKEN=wrong-token-value-77777", f"AXIOM_TOKEN={SECRET}"))
axi = mon.add(con, "Error lines", "axiom", "['logs'] | where level == 'error' | project _time, id, message // items", kind="inbox",
              when="every 15m", opts={"base": BASE})
r = mon.run_once(con, axi, at=CLOCK[0], try_=True)
check("Axiom inbox: rows become items, phone masked", len(r["items"]) == 2 and "[phone]" in r["items"][0]["text"], r.get("items"))

up = mon.add(con, "Portal up", "url", f"{BASE}/ok", when="every 15m")
r = mon.run_once(con, up, at=CLOCK[0], try_=True)
check("URL health: 404 counts as up? no: 4xx is down", r.get("value") == 0.0 and mon.get(con, up["id"])["last_state"].startswith("down"), (r, mon.get(con, up["id"])["last_state"]))
up2 = mon.add(con, "Portal json", "url", f"{BASE}/json", when="every 15m", opts={"pick": "json:data.pending", "headers": ["apikey: ${API_KEY}"]})
r = mon.run_once(con, up2, at=CLOCK[0], try_=True)
check("URL json:<path>: the number there; a header key from the env file", r.get("value") == 7
      and {k.lower(): v for k, v in SEEN[-1][2].items()}.get("apikey") == SECRET, r)
check("… the header is stored as written, never resolved", "${API_KEY}" in mon.get(con, up2["id"])["opts"] and SECRET not in mon.get(con, up2["id"])["opts"])
dn = mon.add(con, "Down", "url", f"{BASE}/down", when="every 15m")
mon.set_status(con, dn["id"], "on")
for _ in range(2):
    CLOCK[0] += 900
    mon.tick(con, now=CLOCK[0], explain=explain)
check("a web address down twice: red, told", mon.get(con, dn["id"])["last_state"] == "down" and any("Down" in i["text"] for i in opq.front_pending(con)),
      mon.get(con, dn["id"])["last_state"])
mon.set_status(con, dn["id"], "removed")
opq.mark_delivered(con, [i["id"] for i in opq.front_pending(con)], "test")

li = mon.add(con, "Reports", "url", f"{BASE}/list", kind="inbox", group="Reports", when="every 15m")
sh = mon.add(con, "Sheet count", "sheet", f"{BASE}/sheet", when="daily 07:00", opts={"pick": "sum:B"})
r = mon.run_once(con, sh, at=CLOCK[0], try_=True)
check("sheet: sum of a column", r.get("value") == 10, r)
sh2 = mon.add(con, "Sheet rows", "sheet", f"{BASE}/sheet", when="daily 07:00")
check("sheet: rows under the header by default", mon.run_once(con, sh2, at=CLOCK[0], try_=True).get("value") == 2)
check("sheet: an edit link becomes the CSV export", mon.sheet_csv_url("https://docs.google.com/spreadsheets/d/AbC123/edit#gid=42")
      == "https://docs.google.com/spreadsheets/d/AbC123/export?format=csv&gid=42")
sl = mon.add(con, "Slack watch", "slack", "from:@someone after:yesterday", kind="inbox", when="every 15m", opts={"base": BASE})
r = mon.run_once(con, sl, at=CLOCK[0], try_=True)
check("Slack search: matches become items with their link", r.get("items") and r["items"][0]["url"].startswith("https://example.slack.com"), r)

# postgres with a fake psql: read-only transaction, statement timeout, password never on the command line
fake = T / "psql"
fake.write_text("#!/bin/sh\nprintf '%s\\n' \"$@\" > \"$(dirname \"$0\")/psql.args\"\nenv | grep '^PG' > \"$(dirname \"$0\")/psql.env\"\n"
                "printf 'active_teachers\\n41\\n'\n")
fake.chmod(0o755)
pg = mon.add(con, "Active teachers", "postgres", "select count(distinct user_id) as active_teachers from events where at >= '{start}' and at < '{end}'",
             group="Region A", when="daily 07:00", opts={"key": "PG_URL", "psql": str(fake)})
r = mon.run_once(con, pg, at=CLOCK[0], try_=True)
args = (T / "psql.args").read_text()
penv = (T / "psql.env").read_text()
check("Postgres: the number from the CSV", r.get("value") == 41, r)
check("… inside BEGIN READ ONLY with its own statement timeout, then ROLLBACK", "BEGIN READ ONLY" in args and "SET LOCAL statement_timeout = 15000" in args
      and args.strip().endswith("ROLLBACK"), args)
check("… the password never on the command line, only in libpq's environment", "pg-pass-987654" not in args and "PGPASSWORD=pg-pass-987654" in penv
      and "PGHOST=example.com" in penv and "PGPORT=6543" in penv and "PGSSLMODE=require" in penv, penv)
check("… a daily monitor's window is yesterday", f"'{mon.iso(mon._midnight(CLOCK[0], -1))}'" in args and f"'{mon.iso(mon._midnight(CLOCK[0]))}'" in args, args)
check("key=value connection strings too", mon.pg_env("host=h port=5 user=u password='p w' dbname=d")["PGPASSWORD"] == "p w")

# ── inbox: new vs backlog, tasks, dismiss, seen ──────────────────────────────────────────────
ib = mon.add(con, "Reports", "command", "x", kind="inbox", group="Reports", when="every 15m")
ROWS = [{"id": "old", "created_at": "2026-11-01T00:00:00Z", "text": "an old one"},
        {"id": "r1", "created_at": "2026-11-14T03:00:00Z", "topic": "broken", "text": "Next leaves a white page; my number is 0300-1234567",
         "role": "Teacher · Region A"}]
ib = mon.set_status(con, ib["id"], "on")
lines = mon.tick(con, now=CLOCK[0], runners={"command": lambda c: ROWS}, explain=explain)
new = mon.items(con, ib["id"])
check("inbox: the backlog from before approval counts as seen; the recent one is new", [i["key"] for i in new] == ["r1"], [i["key"] for i in new])
check("… text masked (phone), title from its topic, who is the role", "[phone]" in new[0]["text"] and new[0]["title"] == "broken" and new[0]["who"] == "Teacher · Region A", new[0])
check("… no for-you line (tells: never)", not opq.front_pending(con))
ROWS.append({"id": "r2", "created_at": "2026-11-14T04:00:00Z", "text": "quiz answers please"})
CLOCK[0] += 900
mon.tick(con, now=CLOCK[0], runners={"command": lambda c: ROWS}, explain=explain)
check("… only new keys are added", len(mon.items(con, ib["id"])) == 2)
mon.change(con, ib["id"], tell="new")
ROWS.append({"id": "r3", "created_at": "2026-11-14T04:30:00Z", "text": "voice note"})
CLOCK[0] += 900
mon.tick(con, now=CLOCK[0], runners={"command": lambda c: ROWS}, explain=explain)
check("tell=new: a for-you line for new items, not urgent", any("1 new in Reports" in i["text"] and not i["urgent"] for i in opq.front_pending(con)),
      [i["text"] for i in opq.front_pending(con)])
opq.mark_delivered(con, [i["id"] for i in opq.front_pending(con)], "test")
r1 = next(i for i in mon.items(con, ib["id"]) if i["key"] == "r1")
out = q("mon", "item", str(r1["id"]), "task", "--priority", "P1")
tid = con.execute("SELECT max(id) FROM tasks").fetchone()[0]
t = opq.get_task(con, tid) if tid else None
check("Make a task: a queued task with the report in it", out.returncode == 0 and t and "white page" in t["body"] and opq.prio_of(t) == 1
      and t["status"] == "inbox", (out.stdout, out.stderr))
check("… the item says which task", mon.get_item(con, r1["id"])["status"] == "task" and mon.get_item(con, r1["id"])["task_id"] == tid)
r2 = next(i for i in mon.items(con, ib["id"]) if i["key"] == "r2")
q("mon", "item", str(r2["id"]), "dismiss")
check("Dismiss", mon.get_item(con, r2["id"])["status"] == "dismissed")
out = q("mon", "seen", "--all")
check("seen --all: nothing new left", out.returncode == 0 and not mon.items(con), out.stdout)

# ── the morning line ─────────────────────────────────────────────────────────────────────────
con.execute("UPDATE monitors SET status='on', next_at=? WHERE id=?", (at(30, 0), ERR_ID))  # red, on, not due
Path(f"{T}/config").write_text(Path(f"{T}/config").read_text().replace("MONITOR_MORNING=off", "MONITOR_MORNING=09:30"))
cfg = opq.config()
CLOCK[0] = at(15, 9, 0)
check("not before 09:30", mon.morning(con, CLOCK[0], cfg) is None)
CLOCK[0] = at(15, 9, 33)
line = mon.morning(con, CLOCK[0], cfg)
item = [i for i in opq.front_pending(con) if i["kind"] == "morning"]
check("at 09:30: one plain line on the for-you list, no model", line and "no model" in line and len(item) == 1 and not item[0]["urgent"], line)
check("… it names what is red now", "Red now" in item[0]["text"] and "Errors, last hour" in item[0]["text"].replace("Bot errors, last hour", "Errors, last hour"), item[0]["text"])
check("… once a day", mon.morning(con, at(15, 10), cfg) is None and mon.morning(con, at(16, 9, 31), cfg))
check("… not in the late afternoon if the PC was off all morning", mon.morning(con, at(17, 16), cfg) is None)
Path(f"{T}/config").write_text(Path(f"{T}/config").read_text().replace("MONITOR_MORNING=09:30", "MONITOR_MORNING=off"))
check("… MONITOR_MORNING=off: none", mon.morning(con, at(18, 9, 35), opq.config()) is None)

# ── views ────────────────────────────────────────────────────────────────────────────────────
h = mon.home_view(con, CLOCK[0])
names = [g["name"] for g in h["groups"]]
check("Home: tiles by group, named groups first", names[0] == "Bot" and "Other" in names and names[-1] == "Other", names)
bot = next(g for g in h["groups"] if g["name"] == "Bot")
check("… a group's line counts its states", "red" in bot["sum"], bot["sum"])
red = h["red"]
check("… red cards for what is red", any(t["name"] == "Errors, last hour" for t in red) and "Errors, last hour" in red[0]["red_text"], red)
tile = next(t for g in h["groups"] for t in g["tiles"] if t["name"] == "Errors, last hour")
check("… a tile: value, state, sparkline, the rule in words", tile["value"] == "300" and tile["cls"] == "red" and len(tile["spark"]) == 24
      and "2× the usual" in tile["rule"], tile)
drafts = [t for g in h["groups"] for t in g["tiles"] if t["cls"] == "draft"]
check("… drafts show as drafts", any(t["name"] == "Bot errors" for t in drafts), [t["name"] for t in drafts])
check("… counts for the header", h["counts"]["red"] >= 1 and h["counts"]["draft"] >= 1, h["counts"])
# the scene's console (#139): one lamp per monitor, what Home's tile shows, in Home's order, without the sparklines
lamps = mon.lamps(con, CLOCK[0])
tiles = [t for g in h["groups"] for t in g["tiles"]]
check("lamps: one per monitor Home shows, in Home's order", [x["id"] for x in lamps] == [t["id"] for t in tiles],
      ([x["id"] for x in lamps], [t["id"] for t in tiles]))
check("… each under Home's name for its group", [x["group"] for x in lamps] == [g["name"] for g in h["groups"] for _ in g["tiles"]],
      [x["group"] for x in lamps])
check("… the same class, value, state and usual as its tile",
      all((x["cls"], x["value"], x["state"], x["usual"]) == (t["cls"], t["value"], t["state"], t["usual"]) for x, t in zip(lamps, tiles)),
      [(x["name"], x["cls"], x["value"], x["state"]) for x, t in zip(lamps, tiles) if (x["cls"], x["value"], x["state"], x["usual"]) != (t["cls"], t["value"], t["state"], t["usual"])])
check("… no sparkline, no query text", not any("spark" in x or "query" in x for x in lamps))
lerr = next(x for x in lamps if x["name"] == "Errors, last hour")
check("… a red one: its number, since when", lerr["cls"] == "red" and lerr["short"] == "300" and lerr["red_since"], lerr)
check("… a draft, a paused one, a failed one say so under the lamp",
      all(x["short"] == {"draft": "draft", "paused": "paused", "error": "failed"}[x["cls"]] for x in lamps if x["cls"] in ("draft", "paused", "error"))
      and any(x["cls"] == "draft" for x in lamps), [(x["cls"], x["short"]) for x in lamps])
lib = [x for x in lamps if x["cls"] == "inbox"]
check("… an inbox that is on: its new count", lib and all(x["new"] == con.execute("SELECT count(*) FROM monitor_items WHERE monitor_id=? AND status='new'",
                                                                          (x["id"],)).fetchone()[0] and x["short"] == str(x["new"]) for x in lib), lib)
check("… a big number short enough for a lamp", (mon.short_num(12345), mon.short_num(1450), mon.short_num(2_400_000), mon.short_num(99.5))
      == ("12.3k", "1,450", "2.4M", "99.5"), (mon.short_num(12345), mon.short_num(1450), mon.short_num(2_400_000), mon.short_num(99.5)))
mon.quiet_today(con, lerr["id"])
check("… quiet for today, when the operator said so", next(x for x in mon.lamps(con, CLOCK[0]) if x["id"] == lerr["id"])["quiet"])
sqls = []
con.set_trace_callback(sqls.append)
mon.lamps(con, CLOCK[0])
con.set_trace_callback(None)
sel = [s for s in sqls if s.lstrip().upper().startswith("SELECT")]
check(f"… a few queries in all, not one per monitor ({len(lamps)} monitors)", len(lamps) >= 6 and len(sel) <= 3, sel)
con.execute("UPDATE monitors SET quiet_until=NULL WHERE id=?", (lerr["id"],))
rows = opq.timed(con)
check("the Schedules list carries the monitors", any(r["source"] == "monitor" and "Errors, last hour" in r["what"] for r in rows))
snap = opq.snapshot(con)
check("Varys's snapshot: MONITORS, what's red, what waits for approve", "MONITORS:" in snap and "red  #" in snap and "q mon approve" in snap,
      [ln for ln in snap.splitlines() if "MONITOR" in ln or "draft" in ln][:4])

# ── #225: Home's new items, one block per monitor ────────────────────────────────────────────
# a busy inbox with more new items than Home's list holds, and a quiet one whose only item is older than all of them
busy = mon.set_status(con, mon.add(con, "Bug sheet rows", "command", "x", kind="inbox", group="Region A", when="every 15m")["id"], "on")
quiet = mon.set_status(con, mon.add(con, "Pull nudge", "command", "x", kind="inbox", group="Repos", when="every 15m")["id"], "on")
T0 = CLOCK[0]
con.executemany("INSERT INTO monitor_items(monitor_id, key, at, found_at, title, text) VALUES (?,?,?,?,?,?)",
                [(quiet["id"], "q1", T0 - 7200, T0, None, "412 commits to pull")]
                + [(busy["id"], f"b{i}", T0 - 3600 + i, T0, f"row {i}", "a bug") for i in range(mon.INBOX_SHOW + 5)])
h = mon.home_view(con, T0)
blocks = h.get("inbox_blocks") or []
check("Home's new items: one block per monitor with new items, the one with the newest item first",
      [b["id"] for b in blocks] == [busy["id"], quiet["id"]], [(b["id"], b["name"]) for b in blocks])
b0 = blocks[0] if blocks else {}
check("… a block: its name, its group, the exact count (over the list's cap), its own items newest first",
      b0.get("name") == "Bug sheet rows" and b0.get("group") == "Region A" and b0.get("count") == mon.INBOX_SHOW + 5
      and len(b0.get("items") or []) == mon.INBOX_SHOW and b0["items"][0]["key"] == f"b{mon.INBOX_SHOW + 4}"
      and all(i["monitor_id"] == busy["id"] for i in b0["items"]) and b0["items"][0].get("at_text"),
      {k: (v if k != "items" else [(i["key"], i["monitor_id"]) for i in v[:3]]) for k, v in b0.items()})
check("… a quiet monitor keeps its block though a busy one fills the flat list",
      len(blocks) == 2 and blocks[1]["count"] == 1 and [i["key"] for i in blocks[1]["items"]] == ["q1"]
      and not any(i["monitor_id"] == quiet["id"] for i in h["inbox"]), blocks[1:] and blocks[1])
check("… the flat list and the total as before", len(h["inbox"]) == mon.INBOX_SHOW and h["inbox_count"] == mon.INBOX_SHOW + 6,
      (len(h["inbox"]), h["inbox_count"]))
mon.mark_seen(con, quiet["id"])
h = mon.home_view(con, T0)
check("… mark seen on one monitor clears only its block", [b["id"] for b in h["inbox_blocks"]] == [busy["id"]]
      and h["inbox_count"] == mon.INBOX_SHOW + 5, ([b["id"] for b in h["inbox_blocks"]], h["inbox_count"]))
mon.set_status(con, busy["id"], "removed")
check("… a removed monitor's items make no block", not mon.home_view(con, T0)["inbox_blocks"])
mon.mark_seen(con)

# ── q mon from the command line ──────────────────────────────────────────────────────────────
out = q("mon", "add", "Tries once", "--source", "command", "--query", "echo 'rows: 12'", "--group", "CLI", "--every", "30m", "--red-above", "100", "--try")
check("q mon add --try: the tile in words, a draft", out.returncode == 0 and "Draft #" in out.stdout and "12" in out.stdout and "q mon approve" in out.stdout,
      out.stdout + out.stderr)
mid = con.execute("SELECT max(id) FROM monitors").fetchone()[0]
out = q("mon", "approve", str(mid), env={"OPQ_ROLE": "worker", "OPQ_TASK": "1"})
check("a worker can't approve", out.returncode != 0 and "operator" in out.stderr, out.stderr)
out = q("mon", "pause", str(mid), env={"OPQ_ROLE": "backoffice"})
check("the back office can't change one", out.returncode != 0 and "back office" in out.stderr, out.stderr)
out = q("mon", "ls", env={"OPQ_ROLE": "backoffice"})
check("… but may read them", out.returncode == 0 and "Tries once" in out.stdout, out.stderr)
out = q("mon", "approve", str(mid))
check("the operator approves", out.returncode == 0 and mon.get(con, mid)["status"] == "on", out.stdout + out.stderr)
out = q("mon", "change", str(mid), "--query", "echo 13")
check("changing what it reads: back to a draft", out.returncode == 0 and mon.get(con, mid)["status"] == "draft", out.stdout + out.stderr)
out = q("mon", "change", str(mid), "--red-above", "none", "--silent", "2h", "--silent-window", "08:00-20:00")
mm = mon.get(con, mid)
check("change a rule: 'none' clears a line; silent in hours", "red_above" not in mm["rule"] and json.loads(mm["rule"])["silent_h"] == 2, mm["rule"])
out = q("mon", "show", str(mid))
check("q mon show: the readings, newest first, tries marked", out.returncode == 0 and "[try]" in out.stdout and "Query" in out.stdout, out.stdout)
out = q("mon", "rm", str(mid))
check("rm", mon.get(con, mid)["status"] == "removed")
out = q("mon", "morning")
check("q mon morning prints the line", out.returncode == 0 and out.stdout.strip(), out.stderr)
check("env note: a file others can read is flagged", (os.chmod(ENV, 0o644) or True) and "chmod 600" in (mon.env_note(ENV) or ""))

srv.shutdown()
print("ok" if not fails else f"{fails} failure(s)")
sys.exit(1 if fails else 0)
