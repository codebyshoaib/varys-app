#!/usr/bin/env python3
"""#389: back-office monitors. A monitor can be marked not visible (`q mon add/change --visible no`): it is read and kept
like any other, and Varys can read it (q mon ls/show/item/seen <id>, its snapshot), but the operator sees nothing of
it: no for-you line (a new item, red, paused), nothing on Home (tiles, red cards, inbox, inbox count), no lamp on the
scene's console, no count in the header or the phone's "N new" chip, no line in the morning summary, no row on Schedules,
and "mark all seen" leaves its items alone. Settings › Monitors lists it, greyed, as "back office". Against a throwaway
queue with the clock stubbed and sources faked, then a real dashboard on a port of its own for the state the pages read.
Run: tests/run-unit.sh monitor_backoffice"""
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
import urllib.request
from pathlib import Path

T = Path(tempfile.mkdtemp())
(T / "main").mkdir()
with socket.socket() as s:
    s.bind(("127.0.0.1", 0))
    PORT = s.getsockname()[1]
Path(f"{T}/config").write_text(f"ACCOUNTS=main={T}/main\nGODFATHER_ACCOUNT=main\nUI_PORT={PORT}\nMONITOR_MORNING=off\nMONITOR_EXPLAIN_MAX=2\nMONITOR_MAX_PER_TICK=20\n")
ENV = {**os.environ, "OPQ_DB": f"{T}/q.db", "OPQ_STATE": f"{T}/state", "OPQ_CONFIG": f"{T}/config", "OPQ_DATA": str(T), "OPQ_NO_KICK": "1"}
for k in ("OPQ_ROLE", "OPQ_TASK", "OPQ_SESSION", "OPQ_UNATTENDED"):
    ENV.pop(k, None)
os.environ.update({k: v for k, v in ENV.items() if k.startswith("OPQ_")})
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
    return subprocess.run([sys.executable, str(HERE / "q"), *args], capture_output=True, text=True, env={**ENV, **(env or {})})


def at(day, hh, mm=0):  # Nov 2026
    return time.mktime((2026, 11, day, hh, mm, 0, 0, 0, -1))


CLOCK = [at(10, 12)]
opq.now = lambda: CLOCK[0]
con = opq.db()

# ── an older queue gets the column, and every monitor it had stays visible ────────────────────
old = sqlite3.connect(":memory:")
old.row_factory = sqlite3.Row
old.executescript(mon.MONITORS.replace("  visible INTEGER NOT NULL DEFAULT 1,\n", ""))
old.execute("INSERT INTO monitors(name, source, query, created_at) VALUES ('Old one', 'command', 'x', 1)")
check("the old table has no visible column", "visible" not in {r["name"] for r in old.execute("PRAGMA table_info(monitors)")})
mon.ensure(old)
check("ensure adds it, the monitor it had stays visible", old.execute("SELECT visible FROM monitors").fetchone()[0] == 1)
check("… and opq.db() has it on the real queue", "visible" in {r["name"] for r in con.execute("PRAGMA table_info(monitors)")})

# ── what a back-office monitor is, set up through the engine ─────────────────────────────────
ROWS_V = [{"id": "v0", "created_at": "2026-11-01T00:00:00Z", "text": "old shown report"}]
ROWS_B = [{"id": "b0", "created_at": "2026-11-01T00:00:00Z", "text": "old back-office report"}]
vis = mon.set_status(con, mon.add(con, "Reports", "command", "x", kind="inbox", group="Reports", when="every 15m", tell="new")["id"], "on")
bo = mon.add(con, "Bug DMs", "command", "x", kind="inbox", group="Slack", when="every 15m", tell="new", visible=False)
check("visible is on by default", vis["visible"] == 1, vis.get("visible"))
check("add --visible no: a back-office monitor, still a draft until approved", bo["visible"] == 0 and bo["status"] == "draft", (bo["visible"], bo["status"]))
bo = mon.set_status(con, bo["id"], "on")
nm = mon.set_status(con, mon.add(con, "Errors", "command", "x", group="Slack", when="every 15m", rule={"red_above": 100, "confirm": 1},
                                 visible=False)["id"], "on")
shown_n = mon.set_status(con, mon.add(con, "Signups", "command", "x", group="Reports", when="every 15m")["id"], "on")
VAL = {"n": 5, "s": 5}
RUN = {"command": lambda c: ROWS_V if c.m["name"] == "Reports" else ROWS_B if c.m["name"] == "Bug DMs" else VAL["n"] if c.m["name"] == "Errors" else VAL["s"]}
mon.tick(con, now=CLOCK[0], runners=RUN)
check("the first read keeps the older ones as seen", not mon.items(con, vis["id"]) and not mon.items(con, bo["id"], status="new"))

ROWS_V.append({"id": "v1", "created_at": "2026-11-10T12:30:00Z", "text": "a new shown report"})
ROWS_B.append({"id": "b1", "created_at": "2026-11-10T12:30:00Z", "title": "broken", "text": "a new bug in a DM"})
ROWS_B.append({"id": "b2", "created_at": "2026-11-10T12:31:00Z", "text": "another bug in a DM"})
VAL["n"] = 500  # the hidden number goes red (confirm 1)
CLOCK[0] += 900
lines = mon.tick(con, now=CLOCK[0], runners=RUN, explain=lambda *a, **k: "a why")
told = [i["text"] for i in opq.front_pending(con)]
check("a new item of a shown monitor: a for-you line", any("1 new in Reports" in t for t in told), told)
check("… none for the back-office inbox (tell=new)", not any("Bug DMs" in t for t in told), told)
check("… none when the back-office number goes red", not any("Errors" in t for t in told) and mon.get(con, nm["id"])["last_level"] == "red", told)
check("… it still judged it red and kept the reading (Varys can read it)", mon.get(con, nm["id"])["red_since"]
      and con.execute("SELECT count(*) FROM monitor_readings WHERE monitor_id=?", (nm["id"],)).fetchone()[0] >= 2)
check("… and no small model was asked why (nothing for the operator to read)",
      not con.execute("SELECT 1 FROM monitor_readings WHERE monitor_id=? AND why IS NOT NULL", (nm["id"],)).fetchone())
check("… the tick's own line says it was read", any("Bug DMs" in ln for ln in lines), lines)
check("the back-office items are kept, new", len(mon.items(con, bo["id"])) == 2 and mon.items(con, bo["id"])[0]["status"] == "new")

# ── paused after three failures: no line either ──────────────────────────────────────────────
bad = mon.set_status(con, mon.add(con, "Flaky back office", "command", "x", kind="inbox", when="every 15m", visible=False)["id"], "on")
shown_bad = mon.set_status(con, mon.add(con, "Flaky shown", "command", "x", kind="inbox", when="every 15m")["id"], "on")


def boom(c):
    raise mon.MonitorError("down")


before = {i["id"] for i in opq.front_pending(con)}
for _ in range(3):
    CLOCK[0] += 900
    mon.tick(con, now=CLOCK[0], runners={"command": lambda c: boom(c) if c.m["name"].startswith("Flaky") else RUN["command"](c)})
told = [i["text"] for i in opq.front_pending(con) if i["id"] not in before]
check("paused after 3 failures: the shown one says so", any("Flaky shown" in t and "paused" in t for t in told), told)
check("… the back-office one doesn't", not any("Flaky back office" in t for t in told), told)
check("… but it is paused all the same", mon.get(con, bad["id"])["status"] == "paused" and mon.get(con, shown_bad["id"])["status"] == "paused")
mon.set_status(con, bad["id"], "removed")
mon.set_status(con, shown_bad["id"], "removed")

# ── every place the operator looks ───────────────────────────────────────────────────────────
ts = CLOCK[0]
h = mon.home_view(con, ts)
ids = lambda xs: {x["id"] for x in xs}  # noqa: E731
check("Home: tiles only of the shown monitors", {t["id"] for g in h["groups"] for t in g["tiles"]} == {vis["id"], shown_n["id"]},
      {t["name"] for g in h["groups"] for t in g["tiles"]})
check("… no group of its own for them", [g["name"] for g in h["groups"]] == ["Reports"], [g["name"] for g in h["groups"]])
check("… no red card for the red back-office number", not h["red"], [r["name"] for r in h["red"]])
check("… the inbox: only the shown monitor's items", {i["monitor_id"] for i in h["inbox"]} == {vis["id"]} and h["inbox_count"] == 1,
      ({i["monitor_id"] for i in h["inbox"]}, h["inbox_count"]))
check("… the blocks: only the shown monitor's", [b["id"] for b in h["inbox_blocks"]] == [vis["id"]], [b["id"] for b in h["inbox_blocks"]])
check("… the header counts leave them out", h["counts"]["on"] == 2 and h["counts"]["red"] == 0 and h["counts"]["new"] == 1, h["counts"])
check("… no mention anywhere in Home's data", "Bug DMs" not in json.dumps(h) and "Errors" not in json.dumps(h).replace("Errors, last", ""), None)
check("the scene's console: a lamp per shown monitor only", {x["id"] for x in mon.lamps(con, ts)} == {vis["id"], shown_n["id"]},
      [x["name"] for x in mon.lamps(con, ts)])
c = mon.counts(con)
check("counts (header, state): on, red and new leave them out", c["on"] == 2 and c["red"] == 0 and c["new"] == 1, c)
mt = mon.morning_text(con, ts)
check("the morning line leaves them out (no red, no 'new in Bug DMs')", "Bug DMs" not in mt and "Red now" not in mt and "Errors" not in mt, mt)
check("Schedules lists none of them", {r["id"] for r in mon.timed_rows(con)} == {vis["id"], shown_n["id"]}, [r["what"] for r in mon.timed_rows(con)])
check("the item list (what mark-seen and the lists use) leaves them out", {i["monitor_id"] for i in mon.items(con)} == {vis["id"]})
check("… but one asked for by id (Varys's triage) has its items", [i["key"] for i in mon.items(con, bo["id"])] == ["b2", "b1"],
      [i["key"] for i in mon.items(con, bo["id"])])
check("a tile says it is back office (for Varys's views)", mon.tile(con, mon.get(con, bo["id"]), ts)["back_office"] is True
      and mon.tile(con, mon.get(con, vis["id"]), ts)["back_office"] is False)
check("detail of one, by id, still works (its readings and items)", len(mon.detail(con, bo["id"])["items"]) >= 2)
n = mon.mark_seen(con)
check("mark all seen leaves the back-office items alone", n == 1 and len(mon.items(con, bo["id"], status="new")) == 2, n)

# ── Varys's snapshot says them, apart ────────────────────────────────────────────────────
snap = "\n".join(mon.snapshot_lines(con))
check("Varys's snapshot: the shown numbers leave them out", "2 on · 0 red" in snap, snap)
check("… and lists them apart, with what is new and red, 'back office'",
      "back office" in snap.lower() and "#%d" % bo["id"] in snap and "2 new" in snap and "#%d" % nm["id"] in snap and "red" in snap.split("ack office", 1)[1], snap)

# ── the settings list ────────────────────────────────────────────────────────────────────────
lst = mon.monitor_list(con)
by = {x["id"]: x for x in lst}
check("Settings › Monitors lists every monitor, with its visibility", set(by) == {vis["id"], bo["id"], nm["id"], shown_n["id"]}
      and by[bo["id"]]["back_office"] and not by[vis["id"]]["back_office"], [(x["id"], x["back_office"]) for x in lst])
check("… with its new count, status and words", by[bo["id"]]["new"] == 2 and by[bo["id"]]["status"] == "on" and by[bo["id"]]["name"] == "Bug DMs"
      and "back office" in by[bo["id"]]["tell"], by[bo["id"]])
check("… a removed monitor isn't listed", all(x["status"] != "removed" for x in lst))

# ── changing it, through the engine ──────────────────────────────────────────────────────────
for word, want in (("no", 0), ("yes", 1), ("back office", 0), ("back-office", 0), ("shown", 1), ("hidden", 0), ("visible", 1), ("off", 0), ("on", 1)):
    check(f"visible={word!r} → {want}", mon.change(con, bo["id"], visible=word)["visible"] == want)
try:
    mon.change(con, bo["id"], visible="maybe")
    check("a word it doesn't know is refused", False)
except ValueError as e:
    check("a word it doesn't know is refused, saying the words", "yes or no" in str(e), str(e))
mon.change(con, bo["id"], visible="no")
check("changing it leaves the monitor on and its readings alone", mon.get(con, bo["id"])["status"] == "on")
mon.change(con, bo["id"], visible="yes")
h2 = mon.home_view(con, ts)
check("visible again: it is on Home (its 2 new items, a block of its own, a lamp, a tile)", {b["id"] for b in h2["inbox_blocks"]} == {bo["id"]}
      and h2["inbox_count"] == 2 and bo["id"] in {x["id"] for x in mon.lamps(con, ts)}
      and bo["id"] in {t["id"] for g in h2["groups"] for t in g["tiles"]}, ([b["id"] for b in h2["inbox_blocks"]], h2["inbox_count"]))
mon.change(con, bo["id"], visible="no")
HIDDEN_AT = con.execute("SELECT max(id) FROM events").fetchone()[0]  # from here on it has been back office all along
mon.set_status(con, bo["id"], "paused")
mon.set_status(con, bo["id"], "on")

# ── q mon ─────────────────────────────────────────────────────────────────────────────────────
out = q("mon", "add", "CLI hidden", "--source", "command", "--query", "echo 'rows: 3'", "--group", "Slack", "--every", "30m", "--visible", "no")
check("q mon add --visible no: says it is back office", out.returncode == 0 and "back office" in out.stdout.lower(), out.stdout + out.stderr)
cid = con.execute("SELECT max(id) FROM monitors").fetchone()[0]
check("… and made it so", mon.get(con, cid)["visible"] == 0)
out = q("mon", "add", "CLI wrong", "--source", "command", "--query", "echo 1", "--visible", "perhaps")
check("q mon add --visible perhaps: refused", out.returncode != 0 and "yes or no" in out.stderr, out.stdout + out.stderr)
out = q("mon", "ls", env={"OPQ_ROLE": "backoffice"})
check("q mon ls: Varys sees them, marked, and the totals are the shown ones", out.returncode == 0 and "Bug DMs" in out.stdout
      and any("Bug DMs" in ln and "back office" in ln for ln in out.stdout.splitlines()) and not any("Reports" in ln and "back office" in ln
                                                                                                  for ln in out.stdout.splitlines()), out.stdout)
out = q("mon", "show", str(bo["id"]))
check("q mon show: 'Shows on' says nowhere, back office; Varys reads the items", out.returncode == 0 and "back office" in out.stdout.lower()
      and "Home ›" not in out.stdout and "another bug in a DM" in out.stdout, out.stdout)
out = q("mon", "show", str(vis["id"]))
check("… a shown one still says Home", "Home › Reports" in out.stdout, out.stdout)
out = q("mon", "item", str(mon.items(con, bo["id"])[0]["id"]), "open")
check("q mon item <n> open works on a back-office item (and marks it seen)", out.returncode == 0 and "another bug" in out.stdout
      and len(mon.items(con, bo["id"], status="new")) == 1, out.stdout + out.stderr)
out = q("mon", "seen", str(bo["id"]))
check("q mon seen <id> clears a back-office monitor's items", out.returncode == 0 and not mon.items(con, bo["id"], status="new"), out.stdout + out.stderr)
out = q("mon", "change", str(cid), "--visible", "yes")
check("q mon change --visible yes brings it back", out.returncode == 0 and mon.get(con, cid)["visible"] == 1, out.stdout + out.stderr)

# ── the pages' state, from a real dashboard ──────────────────────────────────────────────────
mon.set_status(con, cid, "removed")
for i in range(2):  # two fresh back-office items, one shown
    con.execute("INSERT INTO monitor_items(monitor_id, key, at, found_at, text) VALUES (?,?,?,?,?)", (bo["id"], f"z{i}", ts + 60 + i, ts + 60 + i, f"late {i}"))
con.execute("INSERT INTO monitor_items(monitor_id, key, at, found_at, text) VALUES (?,?,?,?,?)", (vis["id"], "zv", ts + 70, ts + 70, "late shown"))
con.commit()


def get(path):
    with urllib.request.urlopen(f"http://localhost:{PORT}{path}", timeout=10) as r:
        return json.loads(r.read())


ui = subprocess.Popen([sys.executable, str(HERE / "godfather-ui")], env=ENV, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
try:
    for _ in range(80):
        try:
            urllib.request.urlopen(f"http://localhost:{PORT}/api/health", timeout=2)
            break
        except OSError:
            time.sleep(0.25)
    st = get("/api/state")
    ms = st["monitors"]
    check("/api/state: monitors' counts leave them out (1 new shown, 2 back-office)", ms["on"] == 2 and ms["red"] == 0 and ms["new"] == 1, {k: ms[k] for k in ("on", "red", "new")})
    check("… the console's lamps too", {x["id"] for x in ms["lamps"]} == {vis["id"], shown_n["id"]}, [x["name"] for x in ms["lamps"]])
    m = get("/api/m/state")
    check("/api/m/state (the phone): the chip counts only shown ones", m["mon_new"] == {"count": 1, "monitors": 1}, m["mon_new"])
    check("/api/home: no back-office name or item in it", "Bug DMs" not in json.dumps(get("/api/home")) and "late 0" not in json.dumps(get("/api/home")))
    lst = st.get("monitor_list") or []
    check("/api/state carries the Settings list, with the back-office ones marked", {x["id"] for x in lst if x["back_office"]} == {bo["id"], nm["id"]}
          and len(lst) == 4, lst)
    check("… no other part of the state names them", "Bug DMs" not in json.dumps({k: v for k, v in st.items() if k not in ("monitor_list", "events")}),
          [k for k, v in st.items() if k not in ("monitor_list", "events") and "Bug DMs" in json.dumps(v)])
    check("… the activity feed has none of what happened to them while back office (paused, on again)",
          not any("Bug DMs" in e["text"] and e["id"] > HIDDEN_AT for e in st["events"]), [e for e in st["events"] if e["id"] > HIDDEN_AT])
    check("… their events are kept, as monitor-bo, for Varys's log", con.execute("SELECT count(*) FROM events WHERE kind='monitor-bo'").fetchone()[0] >= 2
          and not any(e["kind"] == "monitor-bo" for e in st["events"]))
    sett = get("/api/settings")
    rows = {r["id"]: r for g in sett["groups"] for r in g["rows"]}
    check("Settings has a Monitors list row, with a read-only editor of its own", rows.get("monitor_list", {}).get("editor") == "monitors",
          sorted(rows)[:80])
    check("… next to the Monitors row's own settings (the morning line and the rest)", "monitors" in rows and rows["monitors"].get("fields"))
finally:
    ui.terminate()
    ui.wait(timeout=10)

print("ok" if not fails else f"{fails} failure(s)")
sys.exit(1 if fails else 0)
