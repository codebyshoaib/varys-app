#!/usr/bin/env python3
"""The stats timeline's data (#29): opq_perf.stats(), the one JSON /api/stats serves, against a throwaway queue.

  - tokens count sub-agent work too (a session's subagents/ transcripts and inline side threads), shown
    apart from the main thread, per account and per hour (so per day and per range)
  - one utilisation sample a tick (samples.jsonl: each account's 5-hour and weekly %, sessions, the
    machine's load and free memory), pruned past 14 days; the history before it, backfilled from
    ticks.jsonl and dispatch.log
  - the shared time axis: off-hours in the range, each task's spans clipped to it, markers (approvals,
    nudges, gate blocks, parks, redos, failed launches), sessions per account from the spans, the account
    each planning / running span ran on (#42)
  - totals: tokens per task (and Varys), per account, per day; time waiting on the operator vs running;
    machine waits
  - `q perf`'s one-line daily summary; /api/stats = opq_perf.stats

Run: tests/sandbox.sh python3 tests/test_stats.py"""
import os as _o, pwd as _pw, sys as _s  # #430 home guard: tests write fake logins under HOME, so never a real one
_h, _sb = _o.path.realpath(_o.environ.get("HOME") or "/nonexistent"), _o.path.realpath(_o.environ.get("SANDBOX") or "/nonexistent")
if not _o.environ.get("SANDBOX") or not (_h + "/").startswith(_sb + "/") or _h == _o.path.realpath(_pw.getpwuid(_o.getuid()).pw_dir):
    raise SystemExit("REFUSING to run %s: it writes fake logins under HOME (%s). Run it in a sandbox: tests/sandbox.sh python3 %s (or tests/run-unit.sh <name>)" % (_s.argv[0], _h, _s.argv[0]))
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

T = tempfile.mkdtemp(prefix="stats-")
PORT = 8798
Path(T, "config").write_text(f"ACCOUNTS=main={T}/main,second={T}/second\nGODFATHER_ACCOUNT=main\nOFF_HOURS=19:00-07:00\nUI_PORT={PORT}\n")
ENV = dict(OPQ_DB=f"{T}/q.db", OPQ_STATE=f"{T}/state", OPQ_CONFIG=f"{T}/config", OPQ_DATA=T, OPQ_NO_KICK="1")
os.environ.update(ENV)
for k in ("OPQ_ROLE", "OPQ_TASK"):
    os.environ.pop(k, None)
HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
import opq  # noqa: E402
import opq_perf as P  # noqa: E402

fails = 0


def check(name, got, want):
    global fails
    if got != want:
        fails += 1
        print(f"FAIL {name}: got {got!r}, want {want!r}")


def at(day, hms):
    h, m, *s = (int(x) for x in hms.split(":"))
    return time.mktime((2026, 11, day, h, m, s[0] if s else 0, 0, 0, -1))


def utc(day, hms):
    return time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(at(day, hms)))


NOW = [at(3, "11:00")]
opq.now = lambda: NOW[0]
STATE = Path(T, "state")
STATE.mkdir(parents=True, exist_ok=True)
for a in ("main", "second"):
    Path(T, a, "projects", "-work").mkdir(parents=True, exist_ok=True)

con = opq.db()
TASKS = {  # id: (title, status, created, finished)
    1: ("Alpha with scouts", "done", (2, "20:00"), (3, "10:00")),
    2: ("Beta running", "running", (3, "07:00"), None),
    3: ("Old one", "done", (1, "09:00"), (1, "10:00")),
}
for i, (title, st, (d, hms), fin) in TASKS.items():
    cols = dict(id=i, title=title, status=st, hands="solo", stake="build", size="M", created_at=at(d, hms),
                updated_at=at(*fin) if fin else at(d, hms), finished_at=at(*fin) if fin else None, reviewed=1 if st == "done" else 0)
    con.execute(f"INSERT INTO tasks({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", tuple(cols.values()))
con.execute("DELETE FROM transitions")  # the history is in the events, as for tasks from before 4 Nov

EV = [  # (task, day, time, actor, kind, text)
    (1, 2, "20:00", "godfather", "added", "Alpha"),
    (1, 2, "20:01", "dispatcher", "planner-started", "p1-alpha-with-scouts on second (opus)"),
    (1, 2, "20:10", "planner#1", "planned", "What: alpha"),
    (1, 2, "22:00", "godfather", "approved-plan", ""),
    (1, 2, "22:05", "dispatcher", "worker-started", "q1-alpha-with-scouts on main (opus)"),
    (1, 2, "23:00", "dispatcher", "nudged", "idle 20m without reporting"),
    (1, 2, "23:30", "worker#1", "parked", "which branch?"),
    (1, 3, "08:00", "godfather", "answered", "the sandbox one"),
    (1, 3, "08:01", "dispatcher", "worker-resumed", "q1-alpha-with-scouts on main (opus)"),
    (1, 3, "09:00", "worker#1", "done", "shipped"),
    (1, 3, "09:30", "godfather", "redo", "add the chart"),
    (1, 3, "09:35", "dispatcher", "worker-resumed", "q1-alpha-with-scouts on second (opus)"),
    (1, 3, "10:00", "worker#1", "done", "shipped with the chart"),
    (2, 3, "07:00", "godfather", "added", "[just do it] Beta"),
    (2, 3, "07:03", "dispatcher", "launch-failed", "launch on second failed: command too long"),
    (2, 3, "07:06", "dispatcher", "worker-started", "q2-beta-running on second (opus)"),
    (3, 1, "09:00", "godfather", "added", "[just do it] Old"),
    (3, 1, "09:01", "dispatcher", "worker-started", "q3-old-one on main (opus)"),
    (3, 1, "10:00", "worker#3", "done", "ok"),
]
for tid, d, hms, actor, kind, text in EV:
    con.execute("INSERT INTO events(task_id, at, kind, actor, text) VALUES (?,?,?,?,?)", (tid, at(d, hms), kind, actor, text))

STATE.joinpath("gate.jsonl").write_text(json.dumps({"at": at(3, "08:30"), "decision": "deny", "task": "1", "category": "production",
                                                    "reason": "a deploy", "what": "railway up", "session": "q1-alpha-with-scouts"}) + "\n")
# the tick record from 02:00, and the dispatch log before it
TICKS = [
    {"at": at(3, "02:00"), "free": {"main": 1}, "hold": "machine tight: CPU load 12.5 on 8 cores", "level": "tight",
     "accounts": {"main": {"launch": True, "why": "main at 42%"},
                  "second": {"launch": False, "why": "second 5-hour usage at 88% (no new work from 85%)"}},
     "waiting": {}, "todo": [], "launched": [], "not_started": {}},
    {"at": at(3, "07:01"), "free": {}, "hold": "", "level": "tight", "accounts": {}, "waiting": {}, "todo": [2], "launched": [],
     "not_started": {"2": "machine tight: CPU load 12.5 on 8 cores"}},
    {"at": at(3, "07:04"), "free": {}, "hold": "", "level": "tight", "accounts": {}, "waiting": {}, "todo": [2], "launched": [],
     "not_started": {"2": "machine tight: CPU load 13.1 on 8 cores"}},
]
STATE.joinpath("ticks.jsonl").write_text("".join(json.dumps(x) + "\n" for x in TICKS))
STATE.joinpath("dispatch.log").write_text(
    "2026-11-02 21:00:00 holding 1 task(s): machine tight: 3.2 GB memory left (need 4)\n"
    "2026-11-03 02:00:05 holding 1 task(s): machine tight: CPU load 12.5 on 8 cores\n")


def reply(day, hms, mid, out, side=False, cache_read=0, inp=10):
    d = {"type": "assistant", "timestamp": utc(day, hms),
         "message": {"id": mid, "content": [{"type": "text", "text": "x"}],
                     "usage": {"input_tokens": inp, "output_tokens": out, "cache_read_input_tokens": cache_read}}}
    if side:
        d["isSidechain"] = True
    return d


def transcript(acct, name, rows, sid=None, folder="-work"):
    sid = sid or name
    p = Path(T, acct, "projects", folder, f"{sid}.jsonl")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("".join(json.dumps(r) + "\n" for r in [{"type": "custom-title", "customTitle": name, "sessionId": sid}] + rows))
    return p


main1 = transcript("main", "q1-alpha-with-scouts", [
    {"type": "user", "timestamp": utc(2, "22:05"), "message": {"role": "user", "content": "[Queue task #1 · build] brief"}},
    reply(2, "22:10", "m1", 100),
    reply(3, "08:10", "m2", 200),
    reply(3, "08:15", "s0", 50, side=True),  # an older Claude Code wrote side threads inline
], sid="sess-a1")
sub = main1.with_suffix("") / "subagents"
sub.mkdir(parents=True)
for aid, desc, rows in (("agent-a1", "Scout A", [reply(3, "08:20", "a1", 1000, side=True, cache_read=5000)]),
                        ("agent-a2", "Scout B", [reply(3, "08:25", "a2", 2000, side=True)])):
    sub.joinpath(f"{aid}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    sub.joinpath(f"{aid}.meta.json").write_text(json.dumps({"agentType": "general-purpose", "description": desc}))
transcript("second", "q1-alpha-with-scouts", [reply(3, "09:40", "m3", 300)], sid="sess-a1b")
transcript("second", "q2-beta-running", [
    reply(3, "07:10", "b1", 400),
    {"type": "assistant", "isApiErrorMessage": True, "timestamp": utc(3, "07:20"),
     "message": {"id": "e1", "content": [{"type": "text", "text": "API Error: Overloaded"}]}},
])
gf_folder = "".join(c if c.isalnum() else "-" for c in str(opq.GODFATHER_DIR))
transcript("main", "godfather", [reply(3, "06:00", "g1", 500)], sid="gf-1", folder=gf_folder)

# ── 1. tokens: sub-agents counted, and shown apart ──
p1 = P.perf(con, 1)
tk = p1["tokens"]
check("tokens: everything, sub-agents included", tk["output"], 3650)
check("tokens: the main thread alone", tk["main"]["output"], 600)
check("tokens: sub-agents apart (two transcripts + the inline side thread)", tk["subagents"]["output"], 3050)
check("tokens: sub-agents named from their meta", sorted(a["name"] for a in tk["subagents"]["agents"] if a["name"].startswith("Scout")), ["Scout A", "Scout B"])
check("tokens: sub-agent cache reads", tk["subagents"]["cache_read"], 5000)
check("tokens: per account", {k: v["output"] for k, v in tk["by_account"].items()}, {"main": 3350, "second": 300})
check("tokens: replies, sub-agents included", tk["replies"], 6)
text = P.perf_text(p1)
check("q perf names the sub-agent tokens apart", "3,050 by 3 sub-agent" in text and "600 main thread" in text, True)
p2 = P.perf(con, 2)
check("tokens: API errors carried", len(p2["tokens"]["api_errors"]), 1)
check("perf: markers' times (approvals, redos)", ([round(x["at"]) for x in p1["approvals"]], [round(x["at"]) for x in p1["redos"]]),
      ([round(at(2, "22:00")), round(at(3, "08:00"))], [round(at(3, "09:30"))]))
check("perf: starts with their account", [(x["kind"], x["account"]) for x in p1["starts"]],
      [("planner-started", "second"), ("worker-started", "main"), ("worker-resumed", "main"), ("worker-resumed", "second")])
# an old cache entry (before #29, no sub-agents) is scanned again
cache = json.loads(STATE.joinpath("perf-transcripts.json").read_text())
check("scan cache entries carry a version", all(v[1].get("v") == P.SCAN_VERSION for k, v in cache.items() if k != "_"), True)

# ── 2. one sample a tick, pruned past 14 days ──
STATE.joinpath("samples.jsonl").write_text(json.dumps({"at": at(3, "11:00") - 20 * 86400, "load": 1}) + "\n"
                                           + json.dumps({"at": at(3, "08:00"), "load": 2.0, "cores": 8, "mem_avail_gb": 9.5,
                                                         "mem_total_gb": 16, "level": "ok",
                                                         "accounts": {"main": {"five_hour": 30, "seven_day": 50, "sessions": 3, "busy": 1, "queue": 1}}}) + "\n")
P.record_sample({"main": {"ok": True, "five_hour": 41.0, "seven_day": 60.0}, "second": {"ok": False}},
                {"load1": 3.5, "cores": 8, "mem_avail_gb": 7.25, "mem_total_gb": 16.0, "swap_used_pct": 10, "psi_some60": 1.0},
                "ok", sessions={"main": [{"name": "varys", "status": "busy"}, {"name": "q1-x", "status": "idle"}], "second": []})
lines = [json.loads(x) for x in STATE.joinpath("samples.jsonl").read_text().splitlines()]
check("sample: the 20-day-old line is pruned", [round(x["at"]) for x in lines], [round(at(3, "08:00")), round(at(3, "11:00"))])
s = lines[-1]
check("sample: the machine", (s["load"], s["cores"], s["mem_avail_gb"], s["level"]), (3.5, 8, 7.25, "ok"))
check("sample: each account's windows and sessions", s["accounts"]["main"], {"five_hour": 41.0, "seven_day": 60.0, "sessions": 2, "busy": 1, "queue": 1})
check("sample: unknown usage is null, not 0", (s["accounts"]["second"]["five_hour"], s["accounts"]["second"]["sessions"]), (None, 0))

# ── 3. the shared axis, 3 Nov 00:00 → 11:00 ──
D = P.stats(con, at(3, "00:00"), at(3, "11:00"))
check("stats: the range", (round(D["since"]), round(D["until"])), (round(at(3, "00:00")), round(at(3, "11:00"))))
check("stats: off-hours inside the range", [[round(a), round(b)] for a, b in D["off_hours"]], [[round(at(3, "00:00")), round(at(3, "07:00"))]])
check("stats: tasks alive in the range (not the one done on 1 Nov)", [t["id"] for t in D["tasks"]], [1, 2])
t1 = next(t for t in D["tasks"] if t["id"] == 1)
check("stats: spans clipped to the range", round(t1["spans"][0]["start"]), round(at(3, "00:00")))
check("stats: #1 parked until the answer, waiting on you", (t1["spans"][0]["state"], round(t1["spans"][0]["end"])), ("parked", round(at(3, "08:00"))))
kinds = sorted({m["kind"] for m in t1["markers"]})
check("stats: #1's markers in the range", kinds, ["approval", "gate", "redo"])
t2 = next(t for t in D["tasks"] if t["id"] == 2)
check("stats: #2's failed launch", [(m["kind"], round(m["at"])) for m in t2["markers"]], [("launch-failed", round(at(3, "07:03")))])
check("stats: #2 still running at the end", (t2["spans"][-1]["state"], t2["ongoing"]), ("running", True))
D2 = P.stats(con, at(2, "12:00"), at(3, "11:00"))
t1b = next(t for t in D2["tasks"] if t["id"] == 1)
check("stats: every marker kind over the longer range", sorted({m["kind"] for m in t1b["markers"]}), ["approval", "gate", "nudge", "park", "redo"])

# sessions per account, from the spans (planner and worker sessions)
def sessions_at(d, acct, ts):
    n = 0
    for x, v in d["sessions"].get(acct, []):
        if x <= ts:
            n = v
    return n


check("sessions: main at 08:30 (#1 resumed there)", sessions_at(D, "main", at(3, "08:30")), 1)
check("sessions: second at 09:40 (#1 again, and #2)", sessions_at(D, "second", at(3, "09:40")), 2)
check("sessions: main at 09:40 (#1 moved to second)", sessions_at(D, "main", at(3, "09:40")), 0)
check("sessions: second's planner on 2 Nov", sessions_at(D2, "second", at(2, "20:05")), 1)

# #42: each planning / running span names the account it ran on (Stats' Play puts a running task on its account)
def span_at(t, ts):
    return next(({"state": x["state"], "account": x.get("account")} for x in t["spans"] if x["start"] <= ts < x["end"]), None)


check("spans: #1 running on main at 08:30", span_at(t1, at(3, "08:30")), {"state": "running", "account": "main"})
check("spans: #1 running on second at 09:40", span_at(t1, at(3, "09:40")), {"state": "running", "account": "second"})
check("spans: #2's worker on second", {x.get("account") for x in t2["spans"] if x["state"] == "running"}, {"second"})
check("spans: a planner names its account too", {x.get("account") for x in t1b["spans"] if x["state"] == "planning"}, {"second"})
check("spans: a state that isn't a session names none", [x for x in t1["spans"] if x["state"] not in ("planning", "running") and "account" in x], [])

# utilisation: samples in the range, and the backfill from the tick record and the log
check("stats: samples in the range", [round(x["at"]) for x in D["samples"]], [round(at(3, "08:00")), round(at(3, "11:00"))])
bf = {round(x["at"]): x for x in D2["backfill"]}
b2 = bf.get(round(at(3, "02:00")), {})
check("backfill: each account's busiest window from the tick", b2.get("worst"), {"main": 42.0, "second": 88.0})
check("backfill: the load the tick held work for", (b2.get("load"), b2.get("cores"), b2.get("level")), (12.5, 8, "tight"))
b1 = bf.get(round(at(2, "21:00")), {})
check("backfill: free memory from the log, before the ticks", (b1.get("mem_avail_gb"), b1.get("level")), (3.2, "tight"))
check("backfill: no log line repeated once ticks exist", round(at(3, "02:00:05")) in bf, False)

# totals
TT = D["totals"]
check("totals: output tokens in the range (Varys too)", TT["tokens"]["output"], 3550 + 400 + 500)
check("totals: sub-agent output apart", TT["tokens"]["subagents_output"], 3050)
check("totals: per task, largest first", [(x["id"], x["output"]) for x in TT["by_task"]], [(1, 3550), ("godfather", 500), (2, 400)])
check("totals: per account", {k: v["output"] for k, v in TT["by_account"].items()}, {"main": 3750, "second": 700})
check("totals: per day", [(x["day"], x["output"]) for x in D2["totals"]["by_day"]], [("2026-11-02", 100), ("2026-11-03", 4450)])
check("totals: waiting on you", round(TT["on_you"]), 8 * 3600)
check("totals: running", round(TT["running"]), (59 + 25 + 234) * 60)
check("totals: machine waits", round(TT["machine_waits"]), 6 * 60)
check("totals: busiest account", TT["busiest_account"], "main")
check("per task: its in-range running and waiting on you", (round(t1["running"]), round(t1["on_you"])), ((59 + 25) * 60, 8 * 3600))

# ── 4. q perf's daily summary ──
line = P.day_summary(con, at(3, "00:00"))
for want in ("4,450 output tokens", "3,050 by sub-agents", "#1 3,550", "Varys 500", "busiest account main", "machine held work 6m"):
    check(f"day summary says {want!r}", want in line, True)
check("day summary is one line", "\n" in line, False)

# ── 5. /api/stats is opq_perf.stats; q perf prints the summary line ──
env = {**os.environ, **ENV}
srv = subprocess.Popen([sys.executable, str(HERE / "godfather-ui")], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
try:
    for _ in range(50):
        try:
            socket.create_connection(("127.0.0.1", PORT), timeout=0.2).close()
            break
        except OSError:
            time.sleep(0.2)
    q = "since=2026-11-02%2012:00&until=2026-11-03%2011:00"
    api = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{PORT}/api/stats?{q}", timeout=30).read())
    try:
        urllib.request.urlopen(f"http://127.0.0.1:{PORT}/api/stats?since=nonsense", timeout=30)
        bad = 200
    except urllib.error.HTTPError as e:
        bad = e.code
finally:
    srv.terminate()
    srv.wait(5)
check("/api/stats: the same tasks and spans", [(t["id"], [(s["state"], round(s["start"]), round(s["end"])) for s in t["spans"]]) for t in api["tasks"]],
      [(t["id"], [(s["state"], round(s["start"]), round(s["end"])) for s in t["spans"]]) for t in D2["tasks"]])
check("/api/stats: the same totals", api["totals"]["tokens"], D2["totals"]["tokens"])
check("/api/stats: the same markers", [[m["kind"] for m in t["markers"]] for t in api["tasks"]], [[m["kind"] for m in t["markers"]] for t in D2["tasks"]])
check("/api/stats: a bad range is a 400", bad, 400)
out = subprocess.run([sys.executable, str(HERE / "q"), "perf"], capture_output=True, text=True, env=env, timeout=60).stdout
check("q perf starts with the day's summary", out.splitlines()[0].startswith("Today"), True)

print("stats ok" if not fails else f"{fails} failure(s)")
sys.exit(1 if fails else 0)
