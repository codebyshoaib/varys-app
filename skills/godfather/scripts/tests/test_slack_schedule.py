#!/usr/bin/env python3
"""#109: a Slack-watch schedule's finding reaches Varys's "for you" list.

12 Nov: a watch on three people (every 5 minutes) never got one of their messages onto Varys's list. Three breaks:
varys-back sat for 32 hours with a shell question in its pane and no Claude in it, and the tick never replaced it (for a
pane with no Claude, claude_in says "starting", never None); the look's window moved on at every run, even when
nobody looked; and q sched result sent a finding to the operator's bot DM, after keeping the first one as a silent
baseline. This replays the day with the real claude_in: only tmux, the processes' children and Claude's session
files are faked. The operator's Slack bot is set up and its DM works, as it was that day.
#222: with the Slack key (a stand-in Slack on localhost), the tick looks itself: one search, no back office, no model
for "any message" or a reply in the watched thread, one small-model call to judge the rest; the same for a task's
wake-up; a refused key falls back to the back office, and Varys hears why once.
Run: tests/sandbox.sh python3 tests/test_slack_schedule.py"""
from __future__ import annotations
import os as _o, pwd as _pw, sys as _s  # #430 home guard: tests write fake logins under HOME, so never a real one
_h, _sb = _o.path.realpath(_o.environ.get("HOME") or "/nonexistent"), _o.path.realpath(_o.environ.get("SANDBOX") or "/nonexistent")
if not _o.environ.get("SANDBOX") or not (_h + "/").startswith(_sb + "/") or _h == _o.path.realpath(_pw.getpwuid(_o.getuid()).pw_dir):
    raise SystemExit("REFUSING to run %s: it writes fake logins under HOME (%s). Run it in a sandbox: tests/sandbox.sh python3 %s (or tests/run-unit.sh <name>)" % (_s.argv[0], _h, _s.argv[0]))

import os
import re
import subprocess
import sys
import tempfile
import time
from importlib.machinery import SourceFileLoader
from pathlib import Path

TMP = tempfile.mkdtemp()
for d in ("main", "home/.config/varys-sessions", "rs"):
    Path(TMP, d).mkdir(parents=True)
Path(f"{TMP}/config").write_text(f"ACCOUNTS=main={TMP}/main\nGODFATHER_ACCOUNT=main\n")
DMS = Path(TMP, "dms.txt")  # what the operator's Slack bot sent them
Path(TMP, "token").write_text("not-a-token\n")
Path(TMP, "home/.config/varys-sessions/config").write_text(f"SLACK_TOKEN_FILE={TMP}/token\n")
Path(TMP, "rs/slack-watch.py").write_text(f"import sys\nopen({str(DMS)!r}, 'a').write(' '.join(sys.argv[1:]) + '\\n')\n")
ENV = {**os.environ, "OPQ_DB": f"{TMP}/q.db", "OPQ_STATE": f"{TMP}/state", "OPQ_CONFIG": f"{TMP}/config", "OPQ_DATA": TMP,
       "OPQ_NO_KICK": "1", "OPQ_RS_SCRIPTS": f"{TMP}/rs", "HOME": f"{TMP}/home"}
for k in ("OPQ_TASK", "OPQ_ROLE", "OPQ_SESSION", "OPQ_UNATTENDED", "CLAUDE_CONFIG_DIR"):
    ENV.pop(k, None)
os.environ.clear()
os.environ.update(ENV)
HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
sys.argv = ["q-dispatch"]
import opq  # noqa: E402

fails = 0


def check(name, got, want=True):
    global fails
    if got != want:
        fails += 1
        print(f"FAIL {name}: got {got!r}, want {want!r}")


def q(*args, env=None):
    return subprocess.run([sys.executable, str(HERE / "q"), *args], capture_output=True, text=True, timeout=60, env={**ENV, **(env or {})})


con = opq.db()
CLOCK = [float(int(time.time()))]
opq.now = lambda: CLOCK[0]
qd = SourceFileLoader("qdispatch", str(HERE / "q-dispatch")).load_module()
BACK = opq.BACKOFFICE

# ── the fakes: tmux, the processes under a pane, and Claude's session files; claude_in itself is the real one ──
PANES, CHILDREN, LIVE, CREATED, SCREEN = {}, {}, [], {}, {}
opq.open_sessions = lambda: dict(PANES)
opq.plat.children = lambda pid: list(CHILDREN.get(str(pid), []))
opq.live_sessions = lambda account_dir: [dict(s) for s in LIVE]
killed, started, typed, logged, closed = [], [], [], [], []
RC_FAIL = [""]


def kill(name):
    killed.append(name)
    PANES.pop(name, None)


def rc(cmd, account=None, extra_env=None, timeout=180):
    """rc-new: a pane with Claude up in it, idle; or, with RC_FAIL, the error rc-new gave on 11 Nov."""
    started.append(cmd)
    if RC_FAIL[0]:
        return subprocess.CompletedProcess(cmd, 1, "", RC_FAIL[0])
    pid = 600 + 10 * len(started)
    PANES[cmd[1]], CHILDREN[str(pid)], CREATED[cmd[1]] = str(pid), [str(pid + 1)], CLOCK[0]
    LIVE[:] = [{"pid": pid + 1, "status": "idle", "statusUpdatedAt": CLOCK[0] * 1000}]
    return subprocess.CompletedProcess(cmd, 0, "", "")


qd.kill_session = kill
qd.session_age = lambda name: CLOCK[0] - CREATED[name] if name in PANES else 0
qd.pane_tail = lambda name, n=12: SCREEN.get(name, "")
qd.rc = rc
qd.type_message = lambda session, text: typed.append((session, text)) or True
qd.close = lambda name, account, now_flag=False: closed.append(name)
qd.log = logged.append
CFG = {**opq.config(), "BACKOFFICE_IDLE_MIN": "600"}


def tick(minutes=0):
    """The tick's part: the schedules, then the back office."""
    CLOCK[0] += minutes * 60
    opq.run_schedules(con, now=CLOCK[0])
    qd.tend_backoffice(con, CFG, "ok")


def items(sid):
    return [dict(m) for m in opq.back_open(con) if m["kind"] == "schedule" and m["ref"] == str(sid)]


def after(m) -> int | None:
    found = re.search(r"after=(\d+)", m["text"])
    return int(found.group(1)) if found else None


def front(words):
    return [m["text"] for m in opq.front_pending(con) if words in m["text"]]


def dms():
    return DMS.read_text() if DMS.exists() else ""


# ── 11 Nov: varys-back is made, and its shell stops at a question: a pane, no Claude in it ─────────────────────
PANES[BACK], CHILDREN["500"], CREATED[BACK] = "500", ["501"], CLOCK[0]
SCREEN[BACK] = "[oh-my-zsh] Would you like to update? [Y/n]"
check("a pane with no Claude: the real claude_in says it is starting", (opq.claude_in(BACK) or {}).get("status"), "starting")
s = opq.add_schedule(con, "watch three people", "slack", "Sam Example (UEXAMPLE01), Kim Example (UEXAMPLE02), Jo Example (UEXAMPLE03)"
                     "|any message to the operator", "every 5m")
SID, T0 = s["id"], int(s["created_at"])
tick(2)
check("2 minutes after it was made: a slow start is left alone", killed, [])

# ── break 1: the tick replaces a varys-back stuck at startup ─────────────────────────────────────────────────
tick(3)  # 5 minutes: the watch's first look is due
check("still no Claude 3+ minutes after it was made: closed", killed, [BACK])
check("… its screen in the log", any("Would you like to update" in line for line in logged), True)
check("… and a fresh back office starts with the look", [c[1] for c in started], [BACK])
first = items(SID)
check("… the look is handed to it", [bool(m["handed_at"]) for m in first], [True])
check("… in its first words", bool(first and started) and first[0]["text"] in started[-1][-1], True)

# ── break 2: one search for the three of them, from the schedule's start, to the second ───────────────────
text = first[0]["text"] if first else ""
check("the look names each person's member id as from: (Slack ORs them)",
      "from:<@UEXAMPLE01> from:<@UEXAMPLE02> from:<@UEXAMPLE03>" in text, True)
check("… after= the schedule's start, as a Unix time (its first look)", after(first[0]) if first else None, T0)
check("… pages past the first 20 and asks for each hit's time and permalink",
      all(w in text for w in ("20", "cursor", "permalink", f"q sched result {SID}")), True)

# ── break 3: the back office's first-ever finding is on Varys's list, not in the bot DM ───────────────
FIND = "Sam 12:49: can you look at the region report? https://example.slack.com/archives/D000000/p1700000000"
r = q("sched", "result", str(SID), FIND, env={"OPQ_ROLE": "backoffice", "OPQ_UNATTENDED": "1"})
check("q sched result from the back office", (r.returncode, r.stderr.strip()), (0, ""))
check("the first finding is on Varys's list, words and link", [FIND in t for t in front("region report")], [True])
check("… not urgent, kind schedule", [(m["urgent"], m["kind"]) for m in opq.front_pending(con) if "region report" in m["text"]], [(0, "schedule")])
check("… and not in the bot DM", "region report" in dms(), False)
check("… the look is closed", items(SID), [])

# the next look starts where that one was handed: nothing between the two is missed
tick(5)
nxt = items(SID)
check("the next look: after= the time the last one was handed", [after(m) for m in nxt], [int(first[0]["handed_at"] or 0)] if first else [])
n = len(opq.front_pending(con))
opq.schedule_result(con, SID, "Nothing new.")
check("nothing new: nothing added", len(opq.front_pending(con)), n)
tick(5)
opq.schedule_result(con, SID, FIND)
check("the same finding again (an overlapping look): told once", len(front("region report")), 1)
tick(5)
opq.schedule_result(con, SID, "Kim 13:20: the dashboard is down https://example.slack.com/archives/C000000/p1700000100")
check("a new finding: told", len(front("the dashboard is down")), 1)
opq.schedule_result(con, SID, "No new messages from Sam or Jo; Kim 13:40: the dashboard is back https://example.slack.com/archives/C000000/p1700000200")
check("… one that starts 'no new messages' but carries a link is a finding", len(front("the dashboard is back")), 1)
check("… none of it went to the bot DM", dms(), "")

# ── a look nobody did keeps its window ─────────────────────────────────────────────────────────────────────
answered = opq.get_schedule(con, SID).get("answered_at")
LIVE[0]["status"] = "busy"  # the back office is busy: the next looks wait
tick(5)
tick(5)
waiting = items(SID)
check("a look waiting unhanded is replaced by the newer one", len(waiting), 1)
check("… which keeps the earlier window", [after(m) for m in waiting], [int(answered or 0)])
LIVE[0]["status"] = "idle"
tick(0)
handed = items(SID)
check("handed once the back office is free", [bool(m["handed_at"]) for m in handed], [True])
tick(5)
check("a look already handed is not replaced: the run is skipped", [m["id"] for m in items(SID)], [m["id"] for m in handed])
opq.schedule_result(con, SID, "nothing new")

# the window is at most 48 hours long
con.execute("UPDATE schedules SET answered_at=? WHERE id=?", (CLOCK[0] - 3 * 86400, SID))
tick(5)
check("a window older than 48 hours starts 48 hours back", [after(m) for m in items(SID)], [int(CLOCK[0] - 48 * 3600)])
opq.schedule_result(con, SID, "nothing new")

# tell=never still means never; other kinds keep their rule (the first result a baseline; a change by the bot DM)
quiet = opq.add_schedule(con, "a quiet watch", "slack", "Lee Example|the budget", "every 5m", tell="never")
opq.schedule_result(con, quiet["id"], "Lee 14:00: the budget is in")
check("tell=never: a finding is recorded, never told", (opq.get_schedule(con, quiet["id"])["last_result"], front("the budget is in"), "budget" in dms()),
      ("Lee 14:00: the budget is in", [], False))
ask = opq.add_schedule(con, "ask about the build", "ask", "is the build green?", "every 10m")
opq.schedule_result(con, ask["id"], "green")
check("an ask's first result is still the baseline", ("green" in dms(), front("ask about the build")), (False, []))
opq.schedule_result(con, ask["id"], "red")
check("… and a change still goes by the bot DM", ("ask about the build: red" in dms(), front("ask about the build")), (True, []))
for x in (quiet, ask):
    opq.set_schedule_status(con, x["id"], "removed")

# ── a dead back office tells Varys, once an outage ─────────────────────────────────────────────────────
check("no 'stuck' line while it worked", front("back office is stuck"), [])
PANES.pop(BACK, None)
LIVE.clear()
RC_FAIL[0] = "rc-new: 'varys-back' is waiting on a question"
opq.back_add(con, "miss: #7 stayed open 4m (q misses)", "miss")
tick(5)
check("rc-new fails: nothing handed", [bool(m["handed_at"]) for m in opq.back_open(con)], [False, False])
for _ in range(4):
    tick(5)
check("25 minutes with nothing handed: not yet", front("back office is stuck"), [])
tick(5)
tick(5)
stuck = [m for m in opq.front_pending(con) if "back office is stuck" in m["text"]]
check("30 minutes with nothing handed: Varys hears it", len(stuck), 1)
check("… how many wait, and since when", bool(stuck) and "2 item(s)" in stuck[0]["text"] and "since" in stuck[0]["text"], True)
for _ in range(4):
    tick(5)
check("… once an outage", len(front("back office is stuck")), 1)
RC_FAIL[0] = ""
tick(5)
check("rc-new works again: it starts and is handed the items", all(m["handed_at"] for m in opq.back_open(con)), True)
check("… and the outage is over", (opq.kv_get(con, "back_waiting_since") or "", opq.kv_get(con, "back_stuck_told") or ""), ("", ""))

# ── the upgrade: a queue whose watches were answered before #109 goes on from the last answered look ─────────────
keep_db = opq.DB_PATH
opq.DB_PATH = Path(TMP, "before-109.db")
old = opq.db()
seen = opq.add_schedule(old, "a watch with answers", "slack", "Sam Example|anything", "every 5m")
never = opq.add_schedule(old, "a watch never answered", "slack", "Jo Example|anything", "every 5m")
T = CLOCK[0]
for text, handed, via in (("answered", T - 900, f"Schedule #{seen['id']} a watch with answers: nothing new"),
                          ("handed, then replaced unread (before #109 back_add did that)", T - 300, "replaced by a newer one"),
                          ("never handed", None, "replaced by a newer one")):
    mid = opq.back_add(old, text, "schedule", ref=seen["id"])
    old.execute("UPDATE messages SET handed_at=?, delivered_at=?, via=? WHERE id=?", (handed, T - 100, via, mid))
old.execute("UPDATE schedules SET last_result='nothing new' WHERE id=?", (seen["id"],))
old.execute("ALTER TABLE schedules DROP COLUMN answered_at")
old.execute("ALTER TABLE schedules DROP COLUMN last_told")
old.close()
new = opq.db()
check("the upgrade: a watch's window starts at its last answered look", opq.get_schedule(new, seen["id"])["answered_at"], T - 900)
check("… its look says so (not 48 hours back)", f"after={int(T - 900)} " in opq.slack_look_text(opq.get_schedule(new, seen["id"]), T), True)
check("… one never answered starts at its start, as before", opq.get_schedule(new, never["id"])["answered_at"], None)
new.execute("UPDATE schedules SET answered_at=? WHERE id=?", (T, seen["id"]))
check("… once: the next open doesn't seed it again", opq.get_schedule(opq.db(), seen["id"])["answered_at"], T)
opq.DB_PATH = keep_db

# ── #222: with the Slack key, the tick looks itself: one search, a model only to judge what isn't plainly it ───────
sys.path.insert(0, str(Path(__file__).resolve().parent))
from fake_slack import FakeSlack  # noqa: E402

warned = [m["text"] for m in opq.front_pending(con) if m["text"].startswith("Slack can't be read without a model here")]
check("before: the key (not 600) was refused, the looks went to the back office, and Varys heard why once",
      (len(warned), bool(warned) and "q slack doctor" in warned[0]), (1, True))
fs = FakeSlack().start()
os.environ["OPQ_SLACK_API"] = fs.base
CALLS, ANSWER = Path(TMP, "claude-calls.txt"), Path(TMP, "claude-answer.txt")
Path(TMP, "claude").write_text(f"#!/bin/sh\necho \"$4\" >> {CALLS}\nprintf '%s\\n' \"$2\" > {TMP}/claude-prompt.txt\ncat {ANSWER}\n")
Path(TMP, "claude").chmod(0o755)
Path(f"{TMP}/config").write_text(f"ACCOUNTS=main={TMP}/main\nGODFATHER_ACCOUNT=main\nCLAUDE_BIN={TMP}/claude\n")
Path(TMP, "token").write_text(f"SLACK_USER_TOKEN={fs.user_token}\nSLACK_BOT_TOKEN={fs.bot_token}\n")
Path(TMP, "token").chmod(0o600)


def model_calls() -> list:
    return CALLS.read_text().split() if CALLS.exists() else []


for row in opq.schedules(con):
    opq.set_schedule_status(con, row["id"], "removed")
PANES.clear()
LIVE.clear()
n_started = len(started)
anyone = opq.add_schedule(con, "watch Sam", "slack", "Sam Example (UEXAMPLE01)|any message to the operator", "every 5m")
tick(5)
check("with the key: no back-office item", items(anyone["id"]), [])
check("… and no back office started for it", len(started), n_started)
check("… nothing new: recorded, no model", (opq.get_schedule(con, anyone["id"])["last_result"], model_calls()), ("nothing new", []))
check("… one search, as the operator's read-only token", [(w, "from:<@UEXAMPLE01>" in p["query"]) for m, w, p in fs.calls("search.messages")],
      [("user", True)])
row = next(r for r in opq.timed(con) if r["source"] == "schedule" and r["id"] == anyone["id"])
check("Schedules says: a search, no model", row["kind_words"], "Slack watch · a search, no model")
svc = [r for r in opq.timed(con) if r["source"] == "service" and "watched Slack" in r["what"]]
check("… and the wake-ups' look too", [r["kind_words"] for r in svc], ["setting · a search, no model"])
said = fs.post("DOPSAM0001", "UEXAMPLE01", "the region report is up", CLOCK[0] + 5 * 60 - 30)  # 30 s before the next look
tick(5)
found = front("Slack watch #%d (watch Sam) found:" % anyone["id"])
check("Sam wrote: on Varys's list, no model", (len(found), model_calls()), (1, []))
check("… who, where, when, the words and the link", bool(found) and all(w in found[0] for w in (
    "Sam Example · DM · ", "the region report is up", f"{fs.url}archives/DOPSAM0001/p{said.replace('.', '')}")), True)
check("… not in the bot DM", "region report is up" in dms(), False)
tick(5)  # this look's window reaches 2 minutes back: the same message again
check("the overlap finds it again: told once", len(front("the region report is up")), 1)

# a watched thread: a reply in it counts with no model; anything else is judged, once for all of them
parent = fs.post("CGENERAL01", "UOPERATOR1", "where are the budget numbers?", CLOCK[0] - 100)
thread = opq.add_schedule(con, "Kim's budget thread", "slack", f"Kim Example|her replies in our thread ts {parent} about the budget", "every 5m")
fs.post("CGENERAL01", "UEXAMPLE02", "budget is in the sheet", CLOCK[0] + 60, thread_ts=parent)
fs.post("CGENERAL01", "UEXAMPLE02", "lunch at one?", CLOCK[0] + 70)
ANSWER.write_text("1 no: about lunch, not the budget\n")
tick(5)
told = front(f"Slack watch #{thread['id']} (Kim's budget thread) found:")
check("a reply in the watched thread: told", len(told), 1)
check("… the other message judged by one small-model call, and left out", (model_calls(), bool(told) and "lunch" in told[0]), (["haiku"], False))
prompt = Path(TMP, "claude-prompt.txt").read_text()
check("… the model saw only the unclear one, and what the watch is about",
      ("lunch at one?" in prompt, "budget is in the sheet" in prompt, "about the budget" in prompt), (True, False, True))
check("… Kim's name found in the bot's directory once, then remembered", opq.kv_get(con, "slack_person:kim example"), "UEXAMPLE02")

# a free-text watch: judged; an answer it can't read counts as yes (a message missed costs more)
words = opq.add_schedule(con, "Sam on the export", "slack", "Sam Example|whether the export job finished", "every 5m")
fs.post("CGENERAL01", "UEXAMPLE01", "export job finished at 3", CLOCK[0] + 60)
ANSWER.write_text("I'm not sure what you mean\n")
tick(5)
check("unsure counts as yes: told", len(front("export job finished at 3")), 2)  # the 'any message' watch and this one
check("… one more model call (the 'any message' watch needed none)", model_calls(), ["haiku", "haiku"])
check("… the look says how it went", opq.get_schedule(con, words["id"])["look_how"], "a search and one small-model call")
for x in (anyone, thread, words):
    opq.set_schedule_status(con, x["id"], "removed")

# ── a task waiting on someone's Slack message (q wake --slack-from): looked for in the tick too ─────────────────
for tid, title, status, held in ((901, "Invoice export", "parked", 0), (902, "Staging check", "inbox", 1)):
    con.execute("INSERT INTO tasks(id, title, body, status, held, park_reason, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?)",
                (tid, title, f"{title} body", status, held, "waiting on Kim" if status == "parked" else None, CLOCK[0], CLOCK[0]))
opq.set_wake(con, 901, {"set_at": CLOCK[0], "slack": {"from": "Kim Example", "about": "any message about the invoice", "since": CLOCK[0],
                                                       "until": CLOCK[0] + 7 * 86400}})
opq.set_wake(con, 902, {"set_at": CLOCK[0], "slack": {"from": "Sam Example", "about": "the staging check", "since": CLOCK[0],
                                                       "until": CLOCK[0] + 7 * 86400}})
fs.post("CGENERAL01", "UEXAMPLE02", "the invoice went out", CLOCK[0] + 30)
CLOCK[0] += 60
qd.route(con, "present")
t901 = opq.get_task(con, 901)
check("Kim wrote: the parked task resumes with her words, no model", (t901["status"], "the invoice went out" in (t901["resume_prompt"] or ""),
                                                                      model_calls()), ("ready", True, ["haiku", "haiku"]))
check("… the operator hears it from Varys", len([m for m in opq.front_pending(con) if m["kind"] == "watch-fired" and "#901" in m["text"]]), 1)
check("… no back-office item", [m["text"] for m in opq.back_open(con) if m["kind"] == "slack-watch"], [])
w902 = opq.get_wake(opq.get_task(con, 902))
check("nothing from Sam yet: checked, still watching, no model", (bool(w902 and w902.get("checked_at")), w902 and w902["slack"]["from"], len(model_calls())),
      (True, "Sam Example", 2))
fs.post("DOPSAM0001", "UEXAMPLE01", "staging check passed, all green", CLOCK[0] + 30)
ANSWER.write_text("1 yes: the staging check passed\n")
CLOCK[0] += opq.slack_check_every() + 60
qd.route(con, "present")
t902 = opq.get_task(con, 902)
check("Sam wrote about it: judged once, the held task released with his words",
      (t902["held"], "staging check passed" in (t902["body"] or ""), len(model_calls())), (0, True, 3))

# ── the key stops working: the back office looks again, as before ───────────────────────────────────────────
fs.fail["search.messages"] = "invalid_auth"
back = opq.add_schedule(con, "watch Kim", "slack", "Kim Example (UEXAMPLE02)|anything", "every 5m")
tick(5)
check("a refused key: the look goes to the back office", len(items(back["id"])), 1)
check("… and Varys hears why, once", len([m for m in opq.front_pending(con) if m["text"].startswith("Slack can't be read") and "invalid_auth" in m["text"]]), 1)
fs.fail.clear()
fs.stop()

if fails:
    print(f"{fails} check(s) failed")
    sys.exit(1)
print("slack schedule ok")
