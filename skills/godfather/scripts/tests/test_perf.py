#!/usr/bin/env python3
"""q perf / q misses (opq_perf), against a throwaway queue that replays what went wrong on 2–3 Nov 2026:
approved tasks skipped with hands NULL (#7/#8/#10), "command too long" (#9 ×3, #10), "still running" (#9 ×2),
the same poke 42 times (#7), #10 held "until #8" for an hour after #8 stopped, a planner stuck at the
folder-trust prompt (#11), a worker started onto an expired login (#12), the gate stopping `q` commands and
Varys, loose needs, nudges. Plus: the transitions trigger, the tick record (a task skipped silently
with slots free), the once-only poke into Varys, the snapshot's MISSES block, and /api/misses being
`q misses --json`. Run: tests/sandbox.sh python3 tests/test_perf.py"""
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
import urllib.request
from importlib.machinery import SourceFileLoader
from pathlib import Path

T = tempfile.mkdtemp(prefix="perf-")
PORT = 8797
Path(T, "config").write_text(f"ACCOUNTS=main={T}/main,second={T}/second\nGODFATHER_ACCOUNT=main\nOFF_HOURS=19:00-07:00\nUI_PORT={PORT}\n")
ENV = dict(OPQ_DB=f"{T}/q.db", OPQ_STATE=f"{T}/state", OPQ_CONFIG=f"{T}/config", OPQ_DATA=T, OPQ_NO_KICK="1")
os.environ.update(ENV)
for k in ("OPQ_ROLE", "OPQ_TASK"):
    os.environ.pop(k, None)
HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
sys.argv = ["q-dispatch"]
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


NOW = [at(4, "11:00")]
opq.now = lambda: NOW[0]
STATE = Path(T, "state")
STATE.mkdir(parents=True, exist_ok=True)
for a in ("main", "second"):
    Path(T, a, "projects", "-work").mkdir(parents=True, exist_ok=True)

con = opq.db()
TASKS = {  # id: (title, status, hands, created, extra)
    7: ("Release notes recap", "done", "solo", (2, "13:29:51"), dict(reviewed=1)),
    8: ("Settings page cleanup", "done", "solo", (3, "12:22:45"), dict(reviewed=1)),
    9: ("Report Layout Improvement", "parked", "solo", (3, "12:30:14"), {}),
    10: ("Team Slack status sync", "done", "solo", (3, "12:33:58"), dict(reviewed=1)),
    11: ("Agent performance tracking", "plan_ready", "solo", (3, "20:17:25"), {}),
    12: ("Feature flag: add testers on prod", "done", "solo", (3, "21:46:26"), dict(reviewed=1)),
    1: ("an old dropped task", "dropped", "solo", (1, "10:00"), {}),
}
for i, (title, st, hands, (d, hms), extra) in TASKS.items():
    cols = dict(id=i, title=title, status=st, hands=hands, stake="build", size="M", created_at=at(d, hms), updated_at=at(d, hms), **extra)
    con.execute(f"INSERT INTO tasks({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", tuple(cols.values()))
# these rows were written before the transitions table existed: the history is in the events
con.execute("DELETE FROM transitions")

EV = [  # (task, day, time, actor, kind, text)
    (7, 2, "13:29:51", "godfather", "added", "What release notes did we send out"),
    (7, 2, "13:48:38", "dispatcher", "planner-started", "p7-release-notes-reca on second (opus)"),
    (7, 2, "13:55:57", "planner#7", "planned", "What: a dated list"),
    (7, 2, "14:42:33", "operator", "revise", "We only care about the partner app"),
    (7, 2, "14:47:53", "dispatcher", "planner-started", "p7-release-notes-reca on second (opus)"),
    (7, 2, "14:49:37", "planner#7", "planned", "Partner-only v2"),
    (7, 3, "17:17:12", "godfather", "approved-plan", ""),
    (7, 3, "17:17:13", "godfather", "now", ""),
    (7, 3, "17:21:39", "godfather", "set", "hands=solo"),
    (7, 3, "17:21:45", "dispatcher", "worker-started", "q7-release-notes-reca on main (opus)"),
    (7, 3, "21:07:34", "worker#7", "done", "DONE"),
    (7, 3, "21:09:45", "godfather", "reviewed", ""),
    (8, 3, "12:22:45", "operator", "added", "Settings page cleanup Not to start yet"),
    (8, 3, "12:22:48", "operator", "set", "hands=mine"),
    (8, 3, "14:00:07", "operator", "hold", "was marked the operator's own only to hold it; now a plain hold (release to plan it)"),
    (8, 3, "14:13:28", "operator", "release", ""),
    (8, 3, "14:13:36", "dispatcher", "planner-started", "p8-settings-page-clea on second (opus)"),
    (8, 3, "14:30:42", "planner#8", "planned", "What: an allowlisted switch"),
    (8, 3, "16:46:44", "operator", "approved-plan", ""),
    (8, 3, "17:17:13", "godfather", "now", ""),
    (8, 3, "17:21:39", "godfather", "set", "hands=solo"),
    (8, 3, "17:21:50", "dispatcher", "worker-started", "q8-settings-page-clea on second (opus)"),
    (8, 3, "18:13:33", "dispatcher", "nudged", "idle 17m"),
    (8, 3, "19:06:08", "worker#8", "parked", "done except 3 operator-only step(s)"),
    (8, 3, "20:13:51", "godfather", "approved", "3 step(s)"),
    (8, 3, "20:14:07", "dispatcher", "worker-resumed", "q8-settings-page-clea on second (opus)"),
    (8, 3, "21:12:26", "dispatcher", "nudged", "idle 16m"),
    (8, 3, "21:19:58", "worker#8", "done", "DONE and live"),
    (9, 3, "12:30:14", "operator", "added", "Report Layout Improvement"),
    (9, 3, "12:30:21", "dispatcher", "planner-started", "p9-report-layout-impr on main (opus)"),
    (9, 3, "12:37:54", "planner#9", "planned", "What: three changes"),
    (9, 3, "13:02:20", "operator", "just-do-it", ""),
    (9, 3, "13:03:51", "operator", "now", ""),
    (9, 3, "13:03:58", "operator", "approved-plan", ""),
    (9, 3, "13:03:58", "dispatcher", "launch-failed", "command too long"),
    (9, 3, "13:06:34", "dispatcher", "launch-failed", "command too long"),
    (9, 3, "13:09:35", "dispatcher", "launch-failed", "command too long"),
    (9, 3, "13:10:30", "godfather", "set", "brief=The operator approved this plan (v4; it , status=ready, park_reason=None"),
    (9, 3, "13:10:31", "godfather", "now", ""),
    (9, 3, "13:10:38", "dispatcher", "worker-started", "q9-report-layout-impr on main (opus)"),
    (9, 3, "15:40:24", "worker#9", "parked", "done except 3 operator-only step(s)"),
    (9, 3, "16:16:21", "godfather", "answered", "The operator chose option (a)"),
    (9, 3, "16:17:56", "dispatcher", "launch-failed", "rc-new: 'q9-report-layout-impr' is still running (pid 1861687). Close it first"),
    (9, 3, "16:21:17", "dispatcher", "launch-failed", "rc-new: 'q9-report-layout-impr' is still running (pid 1861687). Close it first"),
    (9, 3, "16:25:30", "godfather", "set", "status=ready, park_reason=None"),
    (9, 3, "16:25:39", "dispatcher", "worker-resumed", "q9-report-layout-impr on main (opus)"),
    (9, 3, "17:04:13", "dispatcher", "nudged", "idle 17m"),
    (9, 3, "17:06:04", "worker#9", "parked", "done except 1 operator-only step(s)"),
    (10, 3, "12:33:58", "operator", "added", "Team Slack status sync"),
    (10, 3, "12:35:25", "operator", "set", "hands=mine"),
    (10, 3, "14:00:07", "operator", "hold", "was marked the operator's own only to hold it; now a plain hold (release to plan it)"),
    (10, 3, "16:47:24", "operator", "release", ""),
    (10, 3, "16:47:31", "dispatcher", "planner-started", "p10-team-slack-status on second (opus)"),
    (10, 3, "16:53:54", "planner#10", "planned", "What: Slack status"),
    (10, 3, "17:17:12", "godfather", "approved-plan", "Option A"),
    (10, 3, "17:17:13", "godfather", "now", ""),
    (10, 3, "17:21:39", "godfather", "set", "hands=solo"),
    (10, 3, "17:23:22", "dispatcher", "launch-failed", "command too long"),
    (10, 3, "17:23:45", "godfather", "hold", "operator: start with #8; #10 after it"),
    (10, 3, "20:10:45", "godfather", "release", ""),
    (10, 3, "20:14:13", "dispatcher", "worker-started", "q10-team-slack-status on second (opus)"),
    (10, 3, "21:07:21", "worker#10", "done", "done"),
    (11, 3, "20:17:25", "godfather", "added", "Agent performance tracking"),
    (11, 3, "20:17:26", "godfather", "set", "hands=solo"),
    (11, 3, "20:49:35", "dispatcher", "launch-failed", "/you/.claude/skills/varys\n Quick safety check: Is this a project you created or one you trust?"),
    (11, 3, "21:50:42", "planner#11", "planned", "What: q perf"),
    (12, 3, "21:46:26", "godfather", "added", "Feature flag"),
    (12, 3, "21:47:37", "dispatcher", "planner-started", "p12-feature-flag-add-t on second (opus)"),
    (12, 3, "21:55:00", "planner#12", "planned", "What: add testers"),
    (12, 4, "10:30:34", "operator", "approved-plan", ""),
    (12, 4, "10:30:41", "dispatcher", "worker-started", "q12-feature-flag-add-t on second (opus)"),
    (12, 4, "10:54:01", "worker#12", "done", "DONE"),
    (1, 1, "10:00", "operator", "added", "old"),
    (1, 1, "11:00", "operator", "dropped", ""),
]
for tid, d, hms, who, kind, text in EV:
    con.execute("INSERT INTO events(task_id, at, kind, actor, text) VALUES (?,?,?,?,?)", (tid, at(d, hms), kind, who, text))
for nid, tid, sess, cat, text, d, hms in [
        (17, None, "godfather", "production", 'q add "Agent performance tracking ..."', 3, "20:15:55"),
        (19, None, "godfather", "production", "q ok 7 2>&1; sed -i ...", 3, "21:09:37"),
        (20, None, "godfather", "delete", "rm -f ~/.local/state/varys/usage-.claude2.json", 4, "10:36:57"),
        (1, 1, "q1-x", "push", "PUSH + merge", 1, "10:30")]:
    con.execute("INSERT INTO needs(id, task_id, session, category, action, created_at) VALUES (?,?,?,?,?,?)",
                (nid, tid, sess, cat, text, at(d, hms)))

log = []
t0 = at(2, "13:58:11")
for i in range(42):  # "plan ready #7", every ~32 minutes, overnight
    ts = t0 + i * 32 * 60
    log.append(f"{time.strftime('%F %T', time.localtime(ts))} poke godfather: [queue] plan ready #7: q show <id>, then put the summary to the operator for approval.")
log.append(time.strftime("%F %T", time.localtime(at(3, "20:49:35"))) + " #11: launch on second failed: /you/.claude/skills/varys")
log.append(" Quick safety check: Is this a project you created or one you trust?")
for i in range(16):
    ts = at(3, "20:53:33") + i * 200
    log.append(f"{time.strftime('%F %T', time.localtime(ts))} #11: p11-agent-performance is still open; waiting for it to close")
STATE.joinpath("dispatch.log").write_text("\n".join(log) + "\n")  # already in time order (a launch error runs over two lines)

GATE = [
    dict(at=at(3, "17:23:28"), task="7", session="q7-release-notes-reca", tool="Bash", decision="deny", category="production",
         reason="a Railway deploy or service change", what='cd "/x" && q progress 7 "22 merges listed"'),
    dict(at=at(3, "20:15:54"), task=None, session="varys", tool="Bash", decision="deny", category="production",
         reason="a Railway deploy or service change", what='q add "Agent performance tracking ..."'),
    dict(at=at(3, "21:09:37"), task=None, session="varys", tool="Bash", decision="deny", category="production",
         reason="a Railway deploy or service change", what="q ok 7 2>&1; cd /x && sed -i 's/a/b/' NOTEBOOK.md"),
    dict(at=at(4, "10:36:57"), task=None, session="varys", tool="Bash", decision="deny", category="delete",
         reason="usage-.claude2.json is Claude's or this machine's own configuration/state", what="rm -f ~/.local/state/varys/usage-.claude2.json"),
    dict(at=at(3, "13:50:00"), task="9", session="q9-report-layout-impr", tool="Bash", decision="deny", category="delete",
         reason="rm names its targets with shell variables", what='W="/x"; rm -rf "$W/tmp"'),
]
STATE.joinpath("gate.jsonl").write_text("".join(json.dumps(g) + "\n" for g in GATE))
STATE.joinpath("usage-second.json").write_text(json.dumps({"ok": False, "at": at(4, "10:58"), "error": "HTTPError: HTTP Error 401: Unauthorized"}))


def transcript(acct, name, rows):
    p = Path(T, acct, "projects", "-work", f"{name}.jsonl")
    p.write_text("".join(json.dumps(r) + "\n" for r in [{"type": "custom-title", "customTitle": name, "sessionId": name}] + rows))
    return p


def utc(day, hms):
    return time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(at(day, hms)))


transcript("main", "q9-report-layout-impr", [
    {"type": "user", "timestamp": utc(3, "13:10:40"), "message": {"role": "user", "content": "[Queue task #9 · promise] brief"}},
    {"type": "assistant", "timestamp": utc(3, "13:11:00"), "message": {"id": "m1", "content": [{"type": "text", "text": "a"}],
                                                                      "usage": {"input_tokens": 10, "output_tokens": 100, "cache_read_input_tokens": 1000}}},
    {"type": "assistant", "timestamp": utc(3, "13:11:00"), "message": {"id": "m1", "content": [{"type": "tool_use", "name": "Bash"}],
                                                                      "usage": {"input_tokens": 10, "output_tokens": 100, "cache_read_input_tokens": 1000}}},
    {"type": "assistant", "timestamp": utc(3, "13:12:00"), "message": {"id": "m2", "content": [{"type": "text", "text": "b"}],
                                                                      "usage": {"input_tokens": 5, "output_tokens": 242, "cache_creation_input_tokens": 50}}},
    {"type": "assistant", "isSidechain": True, "timestamp": utc(3, "13:13:00"), "message": {"id": "m3", "usage": {"output_tokens": 9999}}},
])
transcript("second", "q12-feature-flag-add-t", [
    {"type": "user", "timestamp": utc(4, "10:30:43"), "message": {"role": "user", "content": "[Queue task #12 · tend] brief"}},
    {"type": "assistant", "isApiErrorMessage": True, "timestamp": utc(4, "10:30:45"),
     "message": {"id": "e1", "content": [{"type": "text", "text": "Login expired · Please run /login"}]}},
])
transcript("second", "p11-agent-performance", [
    {"type": "user", "timestamp": utc(3, "21:44:00"), "message": {"role": "user", "content": "[Queue task #11 · PLANNING] brief"}},
    {"type": "user", "timestamp": utc(3, "21:44:30"), "message": {"role": "user", "content": "[Queue task #11 · PLANNING] brief"}},
])

# ── q perf 9: adds up to its wall time; 3 too-long and 2 still-running failures, a nudge, tokens ──
p9 = P.perf(con, 9)
check("perf 9: the spans add up to the wall time", round(sum(s["secs"] for s in p9["spans"])), round(p9["wall"]))
check("perf 9: the totals add up to the wall time", round(sum(p9["totals"].values())), round(p9["wall"]))
check("perf 9: launch failures by kind", p9["launches"]["failed_by"], {"too-long": 3, "still-running": 2})
check("perf 9: one nudge", len(p9["nudges"]), 1)
check("perf 9: output tokens, each reply once; side threads counted apart (#29)",
      (p9["tokens"]["main"]["output"], p9["tokens"]["subagents"]["output"], p9["tokens"]["output"]), (342, 9999, 10341))
check("perf 9: input tokens with the cache", (p9["tokens"]["main"]["input"], p9["tokens"]["main"]["cache_read"], p9["tokens"]["main"]["cache_write"]), (15, 1000, 50))
check("perf 9: parked now, waiting on the operator since 17:06", (p9["spans"][-1]["state"], round(p9["spans"][-1]["start"])), ("parked", round(at(3, "17:06:04"))))
check("perf 9: two parks", len(p9["parks"]), 2)
check("perf 9: its gate block", len(p9["gate_blocks"]), 1)
check("perf 9: the failing launches named as why it waited", any("too long" in w for w in p9["ready_not_started"]), True)
text = P.perf_text(p9)
check("perf text names the failures", "3 the command was too long" in text and "2 its last session was still running" in text, True)

p8 = P.perf(con, 8)
whys = {s["why"]: round(s["secs"]) for s in p8["spans"] if s["state"] == "ready"}
check("perf 8: waits for off-hours from approval until 'now'", whys.get("waits for off-hours or a 'now'"), round(at(3, "17:17:13") - at(3, "16:46:44")))
check("perf 8: then skipped for hands NULL until hands=solo", whys.get("hands not set: the dispatcher skipped it"), round(at(3, "17:21:39") - at(3, "17:17:13")))

# ── q misses: every 2–3 Nov case ──
ms = P.misses(con, P.parse_since("3d"))
kinds = {}
for m in ms:
    kinds.setdefault(m["kind"], []).append(m)


def has(kind, task=None, words=""):
    return any((task is None or m["task"] == task) and words in m["title"] + " " + m["detail"] for m in kinds.get(kind, []))


for tid in (7, 8, 10):
    check(f"(1) bad hands #{tid}", has("bad-hands", tid), True)
check("(2) too long #9", has("launch-fails", 9, "too long"), True)
check("(2) too long #10, once is enough", has("launch-fails", 10, "too long"), True)
check("(3) still running #9", has("launch-fails", 9, "still running"), True)
check("(4) the same poke 42 times", has("repeat-poke", 7, "42×"), True)
check("(5) #10 held after #8 stopped, an hour", has("hold-after", 10, "1h 04m"), True)
check("(6) the gate stopped #7's q progress", has("gate-block", 7, "q progress"), True)
check("(6) the gate stopped Varys's q add", has("gate-block", None, "`q add`"), True)
check("(6) the gate stopped Varys's q ok", has("gate-block", None, "`q ok`"), True)
check("(6) the gate stopped Varys deleting a usage cache", has("gate-block", None, "stopped Varys (delete)"), True)
check("(6) loose needs 17, 19, 20", sorted(m["key"] for m in kinds.get("loose-need", [])), ["need:17", "need:19", "need:20"])
check("(7) nudges #8 ×2, #9", sorted(m["task"] for m in kinds.get("nudge", [])), [8, 8, 9])
check("new: the trust prompt", has("launch-fails", 11, "trust"), True)
check("new: p11 stuck open 16 ticks, at the trust prompt", has("stuck-session", 11, "16 ticks") and has("stuck-session", 11, "trust"), True)
check("new: a brief sent twice", has("brief-twice", 11), True)
check("Varys: worker on an expired login", has("login-expired", 12, "Login expired"), True)
check("Varys: usage 401 is an account problem, now", any(m["live"] and m["severity"] == "high" for m in kinds.get("account-login", [])), True)
check("waits on the operator over 12h: #7's plan, #9 parked", has("operator-wait", 7) and has("operator-wait", 9), True)
check("the open step on a dropped task", has("orphan-need", 1), True)
check("most severe and live first", ms[0]["live"] and ms[0]["severity"] == "high", True)

# ── #132: Problems (going on, and not a repeat of Needs you) and the three groups Stats › What slipped shows ──
d = P.misses_json(con, P.parse_since("3d"))
check("every miss has a group", {m.get("group") for m in d["misses"]} <= {"broke", "routine", "waited"} and all(m.get("group") for m in d["misses"]), True)
check("waits on you (they're in Needs you) are 'waited'", {m["group"] for m in d["misses"] if m["kind"] in ("operator-wait", "loose-need", "stale-need", "park")}, {"waited"})
check("nudges, redos and a brief sent twice are 'routine'", {m["group"] for m in d["misses"] if m["kind"] in ("nudge", "redo", "brief-twice")}, {"routine"})
check("a login, a gate stop, a failed launch, a stuck session 'broke'",
      {m["group"] for m in d["misses"] if m["kind"] in ("account-login", "login-expired", "gate-block", "launch-fails", "stuck-session", "bad-hands")}, {"broke"})
check("problems: going on and not a repeat of Needs you", [m["key"] for m in d["problems"]],
      [m["key"] for m in d["misses"] if m["live"] and m["kind"] not in P.DUPLICATE_KINDS])
check("… the expired login is one", any(m["kind"] == "account-login" for m in d["problems"]), True)
check("… a wait on you never is", [m["kind"] for m in d["problems"] if m["kind"] in P.DUPLICATE_KINDS], [])
check("… nor anything that is over", [m["key"] for m in d["problems"] if not m["live"]], [])
# 14 Nov: all 9 live misses were waits on the operator, so Problems doesn't show at all
waits_only = [P._miss("operator-wait", "medium", 38, NOW[0] - 9000, None, True, "#38 parked, waiting on you 2d"),
              P._miss("stale-need", "low", 38, NOW[0] - 9000, None, True, "need 9 on #38 has waited 2d for you"),
              P._miss("nudge", "low", 40, NOW[0] - 600, None, False, "#40 went quiet; nudged")]
check("only waits on you going on: no problems", P.problems(waits_only), [])
# 14 Nov 20:28: two tasks on an account past its weekly cap "could start but didn't". That is the limits doing their job
# (the Limits panel shows it), not something broken: routine, never a problem. A stall nothing explains still is one.
capped = P._miss("ready-stall", "high", 109, NOW[0] - 2460, None, True,
                 "#109 could start but didn't for 41m: second takes no new work: second weekly usage at 85% (no new work from 85%) (slots free)",
                 why="second takes no new work: second weekly usage at 85% (no new work from 85%) (slots free)")
machine = P._miss("ready-stall", "high", 110, NOW[0] - 2460, None, True, "#110 could start but didn't for 41m: machine tight: memory low (slots free)",
                  why="machine tight: 3.2 GB memory left (need 4) (slots free)")
unknown = P._miss("ready-stall", "high", 111, NOW[0] - 2460, None, True, "#111 could start but didn't for 41m: startable; reason unknown (no tick record)",
                  why="startable; reason unknown (no tick record)")
check("a stall the limits or the machine chose is routine", [P.miss_group(m) for m in (capped, machine, unknown)], ["routine", "routine", "broke"])
check("… so it is never a problem; one nothing explains is", [m["task"] for m in P.problems([capped, machine, unknown])], [111])
check("q misses itself still lists every miss", d["count"], len(P.misses(con, P.parse_since("3d"))))

# ── the transitions trigger: every writer's change, at the row's own time ──
NOW[0] = at(4, "12:00")
con.execute("INSERT INTO tasks(id, title, status, created_at, updated_at) VALUES (20, 'new one', 'inbox', ?, ?)", (NOW[0], NOW[0]))
NOW[0] = at(4, "12:05")
opq.update(con, 20, status="ready", hands="solo")
NOW[0] = at(4, "12:06")
opq.update(con, 20, now_flag=1)
opq.update(con, 20, progress="not watched")       # no watched column: no row
NOW[0] += 1
opq.update(con, 20, held=1)
rows = con.execute("SELECT old_status, status, hands, now_flag, held, at FROM transitions WHERE task_id=20 ORDER BY id").fetchall()
check("transitions: insert, status, now, held", [(r["old_status"], r["status"], r["now_flag"], r["held"]) for r in rows],
      [(None, "inbox", 0, 0), ("inbox", "ready", 0, 0), ("ready", "ready", 1, 0), ("ready", "ready", 1, 1)])
check("transitions: at the row's updated_at", [round(r["at"]) for r in rows], [round(at(4, x)) for x in ("12:00", "12:05", "12:06", "12:06:01")])
check("perf of a new task comes from recorded changes", P.perf(con, 20, deep=False)["source"], "transitions")
con.execute("INSERT INTO tasks(id, title, status, created_at, updated_at) VALUES (21, 'raw', 'inbox', ?, ?)", (NOW[0], NOW[0]))
con.execute("UPDATE tasks SET status='ready' WHERE id=21")  # a hand-typed write, no updated_at: the clock's time
r = con.execute("SELECT at FROM transitions WHERE task_id=21 ORDER BY id DESC LIMIT 1").fetchone()
check("transitions: a raw write gets the clock", abs(r["at"] - time.time()) < 60, True)
con.execute("DELETE FROM tasks WHERE id=21")
con.execute("DELETE FROM transitions WHERE task_id=21")

# ── the tick record: a startable task the tick skipped with slots free is a high miss ──
NOW[0] += 1
opq.update(con, 20, held=0, hands="Solo")  # an odd value the tick won't take
ticks = [{"at": at(4, "12:06") + i * 180, "free": {"second": 2}, "hold": "", "level": "ok", "accounts": {},
          "waiting": {}, "todo": [], "launched": [], "not_started": {}} for i in range(8)]
STATE.joinpath("ticks.jsonl").write_text("".join(json.dumps(x) + "\n" for x in ticks))
NOW[0] = at(4, "12:30")
ms = P.misses(con, P.parse_since("1d"))
stall = [m for m in ms if m["kind"] == "ready-stall" and m["task"] == 20]
if not stall:
    print([(s["state"], s["why"], P.dur(s["secs"])) for s in P.spans(con, opq.get_task(con, 20))[0]])
check("a silent skip with slots free: a live, high miss", bool(stall) and stall[0]["live"] and stall[0]["severity"] == "high", True)
check("…and says why", bool(stall) and "skipped by the tick" in stall[0]["title"], True)
check("…and keeps the reason on its own (#132: Problems leaves out the limits' holds)", bool(stall) and "skipped by the tick" in stall[0].get("why", ""), True)
check("…a stall nothing chose is a problem", bool(stall) and P.miss_group(stall[0]) == "broke" and stall[0] in P.problems(stall), True)

# ── the tick gives the back office one item per new high miss still going on (#62: not Varys's chat) ──
qd = SourceFileLoader("qdispatch", str(HERE / "q-dispatch")).load_module()
typed = []
qd.type_message = lambda session, text: typed.append(text)
qd.log = lambda msg: None
gf = {"status": "idle", "updatedAt": (NOW[0] - 600) * 1000}
qd.poke_godfather(con, gf, "present")
misses = [m["text"] for m in opq.back_open(con) if m["kind"] == "miss"]
check("one back-office item names the new high misses", len(misses), 1)
check("…the silent skip among them", any("skipped by the tick" in x for x in misses), True)
check("…and nothing of it is typed into Varys", sum("miss:" in x for x in typed), 0)
NOW[0] += 600
gf["updatedAt"] = (NOW[0] - 600) * 1000
qd.poke_godfather(con, gf, "present")
check("…and not again", len([m for m in opq.back_open(con) if m["kind"] == "miss"]), 1)

# ── Varys's snapshot carries a MISSES block ──
snap = opq.snapshot(con)
check("snapshot has MISSES", "MISSES (q misses;" in snap, True)

# ── q misses --json is /api/misses ──
env = {**os.environ, **ENV}
env.pop("OPQ_ROLE", None)
env.pop("OPQ_TASK", None)
cli = json.loads(subprocess.run([sys.executable, str(HERE / "q"), "misses", "--since", "2026-11-01", "--json"],
                                capture_output=True, text=True, env=env, timeout=60).stdout)
srv = subprocess.Popen([sys.executable, str(HERE / "godfather-ui")], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
try:
    for _ in range(50):
        try:
            socket.create_connection(("127.0.0.1", PORT), timeout=0.2).close()
            break
        except OSError:
            time.sleep(0.2)
    api = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{PORT}/api/misses?since=2026-11-01", timeout=30).read())
    perf9 = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{PORT}/api/perf/9", timeout=30).read())
    bad = urllib.request.urlopen(f"http://127.0.0.1:{PORT}/api/perf/999", timeout=30) if False else None
finally:
    srv.terminate()
    srv.wait(5)
check("/api/misses is q misses --json", [(m["key"], m["title"], m["live"]) for m in api["misses"]],
      [(m["key"], m["title"], m["live"]) for m in cli["misses"]])
check("/api/misses found them", api["count"] > 20, True)
check("/api/perf/9 is q perf 9", perf9["launches"]["failed_by"], {"too-long": 3, "still-running": 2})
out = subprocess.run([sys.executable, str(HERE / "q"), "perf", "9"], capture_output=True, text=True, env=env, timeout=60).stdout
check("q perf 9 prints the timeline", "time in each state" in out and "couldn't start" in out, True)
out = subprocess.run([sys.executable, str(HERE / "q"), "misses", "--since", "nonsense"], capture_output=True, text=True, env=env, timeout=60)
check("q misses --since says what it takes", out.returncode != 0 and "--since takes" in out.stderr, True)

# #57: the machine's reasons in GB and %, read the same as the old wording
import opq_perf as _op  # noqa: E402
for old_new in ("machine tight: 3.2 GB memory left (need 4)", "machine tight: 5.4 GB (16%) memory free (hold under 18%)",
                "machine tight: 8.0 GB (25%) memory free (hold under 27%: swap is full)"):
    check(f"why_family: {old_new}", _op.why_family(old_new), "machine tight: memory low")
# #70: the slice's line and the soft holds read as one family each, whatever their numbers
for text, fam in (("machine tight: queue sessions use 13.5 of 16.0 GB together; one more could pass it", "machine tight: queue sessions near their line"),
                  ('machine tight: CPU load 42.9 on 8 cores (P0 and "now" still start)', "machine tight: CPU load"),
                  ("machine tight: memory pressure 20% outside the queue", "machine tight: memory pressure outside the queue")):
    check(f"why_family: {text}", _op.why_family(text), fam)
for text, gb in (("holding 1 task(s): machine tight: 3.2 GB memory left (need 4)", 3.2),
                 ("holding 1 task(s): machine tight: 5.4 GB (16%) memory free (hold under 18%)", 5.4),
                 ("paused (machine: only 3.7 GB (11%) memory free (pause under 12%))", 3.7)):
    check(f"backfill reads free memory: {text}", _op._bf_point(0, text, "log").get("mem_avail_gb"), gb)

print("perf ok" if not fails else f"{fails} failure(s)")
sys.exit(1 if fails else 0)
