#!/usr/bin/env python3
"""A task's own chat: every planner and worker session it had, found from its events and the
transcripts' names, oldest first, with secrets masked. Against a throwaway queue and two fake
accounts. Run: tests/sandbox.sh python3 tests/test_task_chat.py"""
import os as _o, pwd as _pw, sys as _s  # #430 home guard: tests write fake logins under HOME, so never a real one
_h, _sb = _o.path.realpath(_o.environ.get("HOME") or "/nonexistent"), _o.path.realpath(_o.environ.get("SANDBOX") or "/nonexistent")
if not _o.environ.get("SANDBOX") or not (_h + "/").startswith(_sb + "/") or _h == _o.path.realpath(_pw.getpwuid(_o.getuid()).pw_dir):
    raise SystemExit("REFUSING to run %s: it writes fake logins under HOME (%s). Run it in a sandbox: tests/sandbox.sh python3 %s (or tests/run-unit.sh <name>)" % (_s.argv[0], _h, _s.argv[0]))
import json
import os
import sys
import tempfile
import time
from pathlib import Path

T = Path(tempfile.mkdtemp())
os.environ.update(OPQ_DB=f"{T}/q.db", OPQ_STATE=f"{T}/state", OPQ_CONFIG=f"{T}/config", OPQ_DATA=str(T), OPQ_NO_KICK="1")
Path(f"{T}/config").write_text(f"ACCOUNTS=main={T}/main,second={T}/second\nGODFATHER_ACCOUNT=main\n")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import opq  # noqa: E402

fails = 0


def check(name, ok, got=None):
    global fails
    if not ok:
        fails += 1
        print(f"FAIL {name}" + (f": got {got!r}" if got is not None else ""))


WORK = "/srv/x/main workspace"
NOW = time.time()


def iso(ago_min):
    return time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(NOW - ago_min * 60))


def transcript(acct, sid, title, rows, cwd=WORK, age_min=0):
    d = T / acct / "projects" / opq.re.sub(r"[^A-Za-z0-9]", "-", cwd)
    d.mkdir(parents=True, exist_ok=True)
    p = d / f"{sid}.jsonl"
    out = [{"type": "custom-title", "customTitle": title, "sessionId": sid}]
    for i, (kind, ago, content) in enumerate(rows):
        base = {"uuid": f"{sid}-{i}", "timestamp": iso(ago), "sessionId": sid, "isSidechain": False}
        if kind == "user":
            out.append({**base, "type": "user", "message": {"role": "user", "content": content}})
        elif kind == "said":
            out.append({**base, "type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": content}]}})
        elif kind == "ran":
            out.append({**base, "type": "assistant", "message": {"role": "assistant", "content": [{"type": "tool_use", "name": "Bash", "input": {"command": content}}]}})
        elif kind == "result":
            out.append({**base, "type": "user", "message": {"role": "user", "content": [{"type": "tool_result", "content": content}]}})
    p.write_text("".join(json.dumps(r) + "\n" for r in out))
    os.utime(p, (NOW - age_min * 60, NOW - age_min * 60))
    return p


con = opq.db()
for tid, title in ((9, "Report Layout Improvement"), (19, "Something else"), (20, "Not started")):
    con.execute("INSERT INTO tasks(id, title, status, created_at, updated_at) VALUES (?,?,?,?,?)", (tid, title, "inbox", NOW - 9000, NOW - 9000))
con.execute("UPDATE tasks SET status='running', session='q9-report', session_account='second' WHERE id=9")
for at, kind, text in ((180, "planner-started", "p9-report on main (opus)"), (150, "planner-started", "p9-report on main (opus)"),
                       (120, "worker-started", "q9-report on second (opus)"), (30, "worker-resumed", "q9-report on second (opus)")):
    con.execute("INSERT INTO events(task_id, at, kind, actor, text) VALUES (9,?,?,?,?)", (NOW - at * 60, kind, "dispatcher", text))
con.execute("INSERT INTO events(task_id, at, kind, actor, text) VALUES (19,?,?,?,?)", (NOW - 100 * 60, "worker-started", "dispatcher", "q19-other on main (opus)"))
con.commit()

KEY = "sk-or-v1-0123456789abcdef0123456789abcdef"
transcript("main", "plan-a", "p9-report", [
    ("user", 179, "[Queue task #9 · PLANNING] You are an unattended planner. " + "x" * 3000),
    ("ran", 178, "bd show bd-x1y2z3"),
    ("result", 178, "bead text"),
    ("said", 170, "First plan: three phases."),
], age_min=170)
transcript("main", "plan-b", "p9-report", [
    ("user", 149, "[Queue task #9 · PLANNING] You are an unattended planner (revised)."),
    ("said", 140, "Smaller plan: two phases."),
], age_min=140)
transcript("second", "work", "q9-report", [
    ("user", 119, "[Queue task #9 · promise · size L · solo] You are an unattended worker."),
    ("said", 110, "Phase 1 is on sandbox."),
    ("ran", 100, f"OPENROUTER_API_KEY={KEY} python3 replay.py"),
    ("user", 29, "The operator approved these steps: go ahead with OpenRouter."),
    ("said", 25, "Replay done: cut-off rate 2.1%, no worse. Auth: Bearer abcdefghijklmnopqrstuvwx1234"),
], age_min=1)
transcript("main", "other", "q19-other", [("user", 99, "[Queue task #19] other"), ("said", 98, "not #9's")], age_min=98)
transcript("main", "old", "p9-report", [("user", 600, "[Queue task #9] a session from before this task's first start"), ("said", 599, "stale")], age_min=599)
transcript("main", "longer", "p9-report-2", [("user", 90, "[Queue task #9] a different name that starts the same"), ("said", 89, "nope")], age_min=89)

chat = opq.task_chat(con, 9)
heads = [line for line in chat["lines"] if line["role"] == "session"]
check("three sessions, oldest first: two planner runs then the worker",
      [(h["text"], h["account"]) for h in heads] == [("Planner", "main"), ("Planner", "main"), ("Worker", "second")],
      [(h["text"], h.get("account")) for h in heads])
texts = [line["text"] for line in chat["lines"]]
check("nothing from another task, an older run or a look-alike name",
      not any(s in t for t in texts for s in ("not #9's", "stale", "nope")), texts)
roles = [(line["role"], line.get("who")) for line in chat["lines"] if line["role"] != "session"]
check("each session opens with the queue's brief", [r for r in roles if r[0] == "brief"] == [("brief", None)] * 3, roles)
check("tool results are left out", not any("bead text" in t for t in texts))
said = [line for line in chat["lines"] if line["role"] == "agent"]
check("replies are labelled planner or worker", [s["who"] for s in said] == ["Planner", "Planner", "Worker", "Worker"], [s.get("who") for s in said])
check("a later prompt is the queue speaking", any(line["role"] == "queue" and "approved these steps" in line["text"] for line in chat["lines"]))
check("the order inside a session is kept", texts.index("Phase 1 is on sandbox.") < [i for i, t in enumerate(texts) if t.startswith("Replay done")][0])
blob = json.dumps(chat)
check("an API key in a command is masked", KEY not in blob and "sk-or-v1-0123" not in blob, [t for t in texts if "OPENROUTER" in t])
check("a bearer token in a reply is masked", "abcdefghijklmnopqrstuvwx1234" not in blob)
check("the masked command still says what ran", any("OPENROUTER_API_KEY=" in t and "replay.py" in t for t in texts), texts)
check("not live: state is the task's", chat["state"] == "idle" and not heads[-1]["live"], (chat["state"], heads[-1].get("live")))

# the worker is live: its file comes from sessions/<pid>.json, and it's busy
(T / "second" / "sessions").mkdir(parents=True, exist_ok=True)
(T / "second" / "sessions" / f"{os.getpid()}.json").write_text(json.dumps(
    {"pid": os.getpid(), "sessionId": "work", "cwd": WORK, "name": "q9-report", "status": "busy"}))
chat = opq.task_chat(con, 9)
heads = [line for line in chat["lines"] if line["role"] == "session"]
check("a live session says so", heads[-1]["live"] and chat["state"] == "busy", (heads[-1].get("live"), chat["state"]))
check("still one worker header when it's live", len(heads) == 3, len(heads))
# #453: the step the busy worker is in (an open tool call), for the line under the chat
wf = T / "second" / "projects" / opq.re.sub(r"[^A-Za-z0-9]", "-", WORK) / "work.jsonl"
check("no step open: no activity", chat.get("activity") is None, chat.get("activity"))
with open(wf, "a") as f:
    f.write(json.dumps({"type": "assistant", "uuid": "w-open", "timestamp": iso(0.1), "sessionId": "work", "isSidechain": False, "message": {
        "role": "assistant", "content": [{"type": "tool_use", "id": "toolu_open1", "name": "Bash", "input": {"command": "pytest -q", "description": "Run the tests"}}]}}) + "\n")
act = opq.task_chat(con, 9).get("activity")
check("a step open in the busy worker: its label and seconds", act and act["label"] == "Run the tests" and 3 <= act["secs"] <= 30, act)

check("a task with no session yet has no chat", opq.task_chat(con, 20) == {"state": "none", "lines": [], "links": {}}, opq.task_chat(con, 20))

# Varys's chat is masked the same way
gd = T / "main" / "projects" / opq.re.sub(r"[^A-Za-z0-9]", "-", str(opq.GODFATHER_DIR))
gd.mkdir(parents=True, exist_ok=True)
(gd / "gf.jsonl").write_text(json.dumps({"type": "assistant", "uuid": "g1", "timestamp": iso(1), "message": {"role": "assistant", "content": [
    {"type": "tool_use", "name": "Bash", "input": {"command": f"curl -H 'Authorization: Bearer {KEY}' x"}}]}}) + "\n")
check("Varys's chat masks secrets too", KEY not in json.dumps(opq.godfather_chat()), opq.godfather_chat())

print("task chat ok" if not fails else f"{fails} failure(s)")
sys.exit(1 if fails else 0)
