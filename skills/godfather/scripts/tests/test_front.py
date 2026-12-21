#!/usr/bin/env python3
"""#62, the quiet chat: queue lines out of the operator's chat.

Each item the tick finds goes, once, onto a list: "for you" (Varys says it, on the operator's next
message through its UserPromptSubmit hook, or in one short line after FRONT_QUIET_MIN quiet minutes; urgent ones at the
next pause, never into a half-typed prompt) or the back office's (varys-back: reviews, Slack watch checks, scheduled asks,
misses, out of sight). Against a throwaway queue: the routing, the hook, the timing, the half-typed prompt (a real tmux
pane in the sandbox), the back office's start, hand-offs and recovery, the role guard, and the snapshot after a restart.
Run: tests/sandbox.sh python3 tests/test_front.py"""
import os as _o, pwd as _pw, sys as _s  # #430 home guard: tests write fake logins under HOME, so never a real one
_h, _sb = _o.path.realpath(_o.environ.get("HOME") or "/nonexistent"), _o.path.realpath(_o.environ.get("SANDBOX") or "/nonexistent")
if not _o.environ.get("SANDBOX") or not (_h + "/").startswith(_sb + "/") or _h == _o.path.realpath(_pw.getpwuid(_o.getuid()).pw_dir):
    raise SystemExit("REFUSING to run %s: it writes fake logins under HOME (%s). Run it in a sandbox: tests/sandbox.sh python3 %s (or tests/run-unit.sh <name>)" % (_s.argv[0], _h, _s.argv[0]))
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from importlib.machinery import SourceFileLoader
from pathlib import Path

TMP = tempfile.mkdtemp()
Path(f"{TMP}/main").mkdir()
Path(f"{TMP}/config").write_text(f"ACCOUNTS=main={TMP}/main\nGODFATHER_ACCOUNT=main\n")
ENV = {**os.environ, "OPQ_DB": f"{TMP}/q.db", "OPQ_STATE": f"{TMP}/state", "OPQ_CONFIG": f"{TMP}/config", "OPQ_DATA": TMP, "OPQ_NO_KICK": "1"}
for k in ("OPQ_TASK", "OPQ_ROLE", "OPQ_SESSION", "OPQ_UNATTENDED", "CLAUDE_CONFIG_DIR"):
    ENV.pop(k, None)
os.environ.update({k: v for k, v in ENV.items() if k.startswith("OPQ_")})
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


def q(*args, env=None, stdin=None):
    r = subprocess.run([sys.executable, str(HERE / "q"), *args], capture_output=True, text=True, timeout=60,
                       env={**ENV, **(env or {})}, input=stdin)
    return r


con = opq.db()
REAL = {k: getattr(opq, k) for k in ("now", "open_sessions", "claude_in", "prompt_box", "last_prompt_at", "tell_operator")}
CLOCK = [time.mktime((2026, 11, 9, 11, 0, 0, 0, 0, -1))]
opq.now = lambda: CLOCK[0]
opq.last_prompt_at = lambda: 0.0
qd = SourceFileLoader("qdispatch", str(HERE / "q-dispatch")).load_module()
typed, ran, closed, logged, SESS = [], [], [], [], {}
BOX = [""]  # what is half-typed in Varys's prompt box


def fake_type(session, text):
    if session == opq.GODFATHER and BOX[0]:
        return False
    typed.append((session, text))
    return True


qd.type_message = fake_type
qd.rc = lambda cmd, account=None, extra_env=None, timeout=180: (ran.append((cmd, account, extra_env)), subprocess.CompletedProcess(cmd, 0, "", ""))[1]
qd.close = lambda name, account, now_flag=False: closed.append(name)
qd.log = lambda m: logged.append(m)
opq.prompt_box = lambda session: BOX[0]
opq.open_sessions = lambda: dict(SESS)
STATUS = {}  # session → (status, since)
opq.claude_in = lambda name: ({"status": STATUS.get(name, ("idle", 0))[0], "statusUpdatedAt": STATUS.get(name, ("idle", 0))[1] * 1000,
                                     "pid": 1} if name in SESS else None)
# #62's quiet line, at the desk only, is what HEARTBEAT=off keeps; the heartbeat (#198, on by default: the line away too,
# a gap between lines, quiet hours) is tests/test_heartbeat.py's
CFG = {**opq.config(), "FRONT_QUIET_MIN": "4", "HEARTBEAT": "off"}


def add(i, status="ready", **kw):
    t = CLOCK[0] - 3600
    cols = {**dict(id=i, title=f"task {i}", status=status, stake="build", hands="solo", size="S", created_at=t, updated_at=t), **kw}
    con.execute(f"INSERT INTO tasks({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", tuple(cols.values()))


def gf(idle_for=600, status="idle"):
    return {"status": status, "statusUpdatedAt": (CLOCK[0] - idle_for) * 1000, "name": "varys"}


def front(**where):
    rows = opq.front_pending(con)
    return [m for m in rows if all(m[k] == v for k, v in where.items())]


def back(**where):
    return [m for m in opq.back_open(con) if all(m[k] == v for k, v in where.items())]


def gf_lines():
    return [t for s, t in typed if s == opq.GODFATHER]


# ── routing: each item, once, onto the operator's list or the back office's ───────────────────────────────
add(1, "plan_ready", plan_summary="Do the thing.")
add(2, "done", report="Finished: the file is there.")
add(3, "parked", park_reason="Which colour?", ask="Which colour for the button?")
add(4, "parked", prio=0, park_reason="Waiting on the operator to approve: deploy")       # P0, a step waiting on their yes
add(5, "parked", park_reason="Waiting on the operator to approve: push")                 # P2: no urgent line
add(6, "ready", hold="usage: main over its cap")                                          # paused: dropped from the chat
for tid, action in ((4, "deploy to production"), (5, "git push origin staging")):
    con.execute("INSERT INTO needs(task_id, category, action, created_at, ask) VALUES (?,?,?,?,?)",
                (tid, "production", action, CLOCK[0], f"Deploy #{tid}?"))
add(7, "parked", park_reason="waits for Sam")
opq.set_wake(con, 7, {"slack": {"from": "Sam", "about": "the sandbox test", "since": CLOCK[0] - 3600, "until": CLOCK[0] + 86400},
                      "set_at": CLOCK[0] - 3600})
con.execute("INSERT INTO messages(at, source, text) VALUES (?,?,?)", (CLOCK[0], "slack", "message via slack: are you there?"))  # before #62
opq.kv_set(con, "presence", "present")
qd.route(con, "present")
check("a plan is for the operator", [m["task_id"] for m in front(kind="plan")], [1])
check("… not urgent", front(kind="plan")[0]["urgent"] if front(kind="plan") else None, 0)
check("finished work goes to the back office to review", [m["task_id"] for m in back(kind="review")], [2])
check("… with q ok / q redo and q front in its line", all(w in back(kind="review")[0]["text"] for w in ("q ok 2", "q redo 2", "q front")), True)
check("a parked question is for the operator (only they or Varys answer)", [m["task_id"] for m in front(kind="question")], [3])
check("… not one waiting on someone's Slack message (the back office watches it)", [m for m in front() if m["task_id"] == 7], [])
check("… with its short ask", "Which colour for the button?" in front(kind="question", task_id=3)[0]["text"], True)
check("a step on a P0 task waiting on their yes is urgent", [(m["task_id"], m["urgent"]) for m in front(kind="need")], [(4, 1)])
check("a step on an ordinary task isn't in the chat at all (Needs you, the Slack DM)", [m for m in front() if m["task_id"] == 5], [])
check("a pause isn't in the chat at all", [m for m in opq.front_pending(con) if m["task_id"] == 6] + [m for m in opq.back_open(con) if m["task_id"] == 6], [])
check("a Slack watch due a look goes to the back office", [m["task_id"] for m in back(kind="slack-watch")], [7])
check("… asking for one search, q woke and q wake --checked", all(w in back(kind="slack-watch")[0]["text"] for w in ("Sam", "q woke 7", "q wake 7 --checked")), True)
check("an older message (before #62) is the operator's; their own Slack DM urgent", [(m["source"], m["urgent"]) for m in front(source="slack")], [("slack", 1)])
check("nothing is typed by routing", typed, [])
n_front, n_back = len(opq.front_pending(con)), len(opq.back_open(con))
qd.route(con, "present")
check("each item once: a second tick adds nothing", (len(opq.front_pending(con)), len(opq.back_open(con))), (n_front, n_back))
opq.kv_set(con, "presence", "away")
qd.route(con, "present")
check("the operator back: a welcome rides on their first message", len(front(kind="welcome")), 1)
check("… never typed in by itself", "welcome" in opq.HOOK_ONLY, True)

# an item whose task moved on before it was said (the plan approved on the dashboard) is closed, not said
add(9, "plan_ready", plan_summary="x")
opq.front_add(con, "plan ready #9 (task 9): …", task_id=9, kind="plan")
con.execute("UPDATE tasks SET status='ready' WHERE id=9")
check("a plan approved before Varys said it: not said", [m for m in opq.front_pending(con) if m["task_id"] == 9], [])
check("… closed, with why", con.execute("SELECT via FROM messages WHERE task_id=9").fetchone()["via"], "not said: #9 moved on")

# ── the operator's own Slack DM through q say: urgent; anything else said: their next message ──────────────
r = q("say", "can you check #12?", "--source", "slack")
check("q say --source slack: urgent", (r.returncode, [m["urgent"] for m in front(kind="slack")]), (0, [1]))
r = q("say", "the watcher saw a mention", "--source", "slack-watch")
check("q say from anything else: the next message", (r.returncode, [m["urgent"] for m in front(kind="message")]), (0, [0]))

# ── delivery: urgent at the next pause; the rest only after quiet minutes, never into a half-typed prompt ──
opq.kv_set(con, "front_last_prompt", CLOCK[0] - 10)  # the operator wrote 10 s ago
qd.deliver_front(con, gf(), "present", CFG)
check("urgent, but they wrote 10 s ago: wait", gf_lines(), [])
CLOCK[0] += 15
BOX[0] = "half typed messa"
qd.deliver_front(con, gf(), "present", CFG)
check("urgent, 25 s on, but something is half-typed: wait", gf_lines(), [])
BOX[0] = ""
qd.deliver_front(con, gf(10), "present", CFG)
check("urgent, but Varys's turn only just ended: wait", gf_lines(), [])
qd.deliver_front(con, gf(status="busy"), "present", CFG)
check("urgent, but Varys is busy: wait", gf_lines(), [])
qd.deliver_front(con, gf(), "present", CFG)
lines = gf_lines()
check("urgent at the pause: one line", len(lines), 1)
check("… with every urgent item and nothing else", lines and "Deploy #4?" in lines[0] and "are you there?" in lines[0] and "plan ready" not in lines[0], True)
check("… marked delivered, urgent", [m["kind"] for m in front() if m["urgent"]], [])
typed.clear()
qd.deliver_front(con, gf(), "present", CFG)
check("the rest: they wrote 35 s ago, under the quiet minutes: wait", gf_lines(), [])

# The operator talks with Varys for 20 minutes, a message every 2-3 minutes, while items keep coming each tick:
# no queue line lands between two of their messages less than FRONT_QUIET_MIN apart.
said = []
for k in range(10):
    CLOCK[0] += 150 if k % 2 else 120
    opq.kv_set(con, "front_last_prompt", CLOCK[0])       # they write (the hook stamps it)
    said.append(CLOCK[0])
    opq.front_add(con, f"plan ready #{100 + k}: …", kind="plan")
    CLOCK[0] += 60                                       # Varys answers; a tick comes
    qd.deliver_front(con, gf(5), "present", CFG)
    CLOCK[0] += 30
    qd.deliver_front(con, gf(35), "present", CFG)
check("talking: no queue line lands between their messages", gf_lines(), [])
CLOCK[0] += 4 * 60
qd.deliver_front(con, gf(5 * 60), "away", CFG)
check("away: nothing typed (the Slack DM tells them; it waits for their next message)", gf_lines(), [])
BOX[0] = "half"
qd.deliver_front(con, gf(5 * 60), "present", CFG)
check("quiet, but something half-typed: nothing", gf_lines(), [])
BOX[0] = ""
waiting = [m for m in opq.front_pending(con) if (m["kind"] or "") not in opq.HOOK_ONLY]
qd.deliver_front(con, gf(5 * 60), "present", CFG)
lines = gf_lines()
check("quiet minutes, here, nothing typed: one short line", len(lines), 1)
check("… '[queue] for you:' naming three, the rest on the dashboard", lines and lines[0].startswith("[queue] for you:")
      and f"and {len(waiting) - 3} more, on the dashboard" in lines[0], True)
check("… and every item it covers is delivered; the welcome waits for their message",
      [m["kind"] for m in opq.front_pending(con)], ["welcome"])
typed.clear()
qd.deliver_front(con, gf(5 * 60), "present", CFG)
check("nothing left to say: nothing typed", gf_lines(), [])
opq.front_add(con, "plan ready #200: …", kind="plan")
BOX[0] = "x"
qd.type_front(con, front(kind="plan"), "quiet", "[queue] for you: plan ready #200")
check("a line that couldn't be typed (a draft appeared) stays on the list", len(front(kind="plan")), 1)
BOX[0] = ""

# before the hook has ever run (an install whose setup hasn't run again), nothing waits for it forever
saved = opq.kv_get(con, "front_last_prompt")
con.execute("DELETE FROM kv WHERE k='front_last_prompt'")
typed.clear()
qd.deliver_front(con, gf(5 * 60), "present", CFG)
check("no hook yet: the welcome goes in the quiet line too", any("the operator is back" in t for t in gf_lines()), True)
con.execute("UPDATE messages SET delivered_at=NULL, via=NULL WHERE kind='welcome'")
opq.kv_set(con, "front_last_prompt", saved)
typed.clear()

# ── the hook: the list rides on the operator's message, unseen; never on the queue's own lines ─────────────
for i in range(10):
    opq.front_add(con, f"item {i}", kind="note")
r = q("front", "--hook", stdin=json.dumps({"prompt": "[queue] for you: something", "hook_event_name": "UserPromptSubmit"}))
check("a [queue] line carries nothing", (r.returncode, r.stdout.strip()), (0, ""))
before = len(opq.front_pending(con))
r = q("front", "--hook", stdin=json.dumps({"prompt": "/compact", "hook_event_name": "UserPromptSubmit"}))
check("a command (/compact) carries nothing either", (r.returncode, r.stdout.strip(), len(opq.front_pending(con))), (0, "", before))
r = q("front", "--hook", stdin=json.dumps({"prompt": "what's the status?", "hook_event_name": "UserPromptSubmit"}))
out = json.loads(r.stdout) if r.stdout.strip() else {}
ctx = (out.get("hookSpecificOutput") or {}).get("additionalContext", "")
check("the operator's message: UserPromptSubmit context", (r.returncode, (out.get("hookSpecificOutput") or {}).get("hookEventName")), (0, "UserPromptSubmit"))
check("… the welcome, the plan and the notes, at most 8, the rest next time", ctx.count("\n  ") <= 9 and "the operator is back" in ctx and "more come with their next message" in ctx, True)
check("… with the one-'Also:'-line rule", "at most ONE line starting \"Also:\"" in ctx and "three" in ctx, True)
check("… marks what it carried delivered", len(opq.front_pending(con)), before - opq.FRONT_HOOK_MAX)
check("… and stamps the operator's last line", abs(float(opq.kv_get(con, "front_last_prompt")) - time.time()) < 60, True)
r = q("front", "--hook", stdin="not json")
check("a broken input never stops their message", (r.returncode, r.stdout.strip()), (0, ""))
held = con.execute("SELECT id FROM messages WHERE via='hook' ORDER BY id LIMIT 2").fetchall()
r = q("front", "--later", *[str(m["id"]) for m in held])
check("q front --later: offered again with the next message", (r.returncode, all(m["id"] in [x["id"] for x in opq.front_pending(con)] for m in held)), (0, True))
r = q("front", "--list")
check("q front --list shows what waits", r.returncode == 0 and "item(s) for the operator" in r.stdout, True)
r = q("front", "#7: Sam wrote: looks good", "--task", "7", env={"OPQ_ROLE": "backoffice"})
check("the back office puts a line on the list", (r.returncode, [m["source"] for m in front(task_id=7, kind="note")]), (0, ["backoffice"]))

# a watch that fires: q woke by the back office puts one item on the operator's list by itself
add(10, "parked", park_reason="waits for Alex")
opq.set_wake(con, 10, {"slack": {"from": "Alex", "about": "the invoice", "since": CLOCK[0] - 60, "until": CLOCK[0] + 86400}})
r = q("woke", "10", "--slack", "Invoice approved, go ahead", "--link", "https://example.slack.com/archives/D1/p2", env={"OPQ_ROLE": "backoffice"})
check("a hit: the task resumes, and one item is on the operator's list", (r.returncode, opq.get_task(con, 10)["status"],
      [m["kind"] for m in front(task_id=10)]), (0, "ready", ["watch-fired"]))
check("… with their words", "Invoice approved" in front(task_id=10)[0]["text"], True)

# ── nothing is lost to a restart: the snapshot lists what waits, from the queue ────────────────────────────
con.close()
con = opq.db()
snap = opq.snapshot(con)
check("after a restart the snapshot lists the operator's list", "FOR THE OPERATOR, NOT YET TOLD" in snap and "#7: Sam wrote" in snap, True)
check("… and the back office's", "WITH THE BACK OFFICE" in snap and "review finished #2" in snap, True)
r = q("snapshot")
check("q snapshot too", "FOR THE OPERATOR, NOT YET TOLD" in r.stdout, True)

# ── the back office: started on main when items wait, handed new ones, closed when idle ───────────────────
Path(TMP, "godfather").mkdir(exist_ok=True)
Path(TMP, "godfather", "NOTEBOOK.md").write_text("# Notebook\nSam is the QA lead.\n")
Path(TMP, "godfather", "OPERATOR.md").write_text("# Operator\n")
CFG = {**CFG, "BACKOFFICE_MODEL": "sonnet", "BACKOFFICE_IDLE_MIN": "20"}
qd.tend_backoffice(con, CFG, "critical")
check("the machine critical: no back office", ran, [])
qd.tend_backoffice(con, CFG, "ok")
cmd, acct, env = ran[-1] if ran else ([], None, {})
check("routine work waits: varys-back starts, on Varys's account", (len(ran), cmd[1] if len(cmd) > 1 else None, acct), (1, opq.BACKOFFICE, "main"))
check("… on sonnet, in its own folder, under the gate", (cmd[cmd.index("--model") + 1], cmd[cmd.index("--dir") + 1], "--settings" in cmd),
      ("sonnet", str(opq.BACKOFFICE_DIR), True))
check("… unattended, as the back office", (env.get("OPQ_ROLE"), env.get("OPQ_UNATTENDED")), ("backoffice", "1"))
prompt = cmd[cmd.index("--prompt") + 1]
check("… its first message is its items", "review finished #2" in prompt and "slack watch #7" in prompt, True)
brief = (opq.BACKOFFICE_DIR / "CLAUDE.md").read_text()
check("its brief imports copies of Varys's notebook and OPERATOR.md", "@NOTEBOOK.md" in brief and "@OPERATOR.md" in brief
      and "Sam is the QA lead" in (opq.BACKOFFICE_DIR / "NOTEBOOK.md").read_text(), True)
check("… copies, marked read-only", "read-only copy" in (opq.BACKOFFICE_DIR / "NOTEBOOK.md").read_text(), True)
check("handed: nothing waiting", back(handed_at=None), [])
check("nothing went to Varys", gf_lines(), [])
SESS[opq.BACKOFFICE] = "%2"
STATUS[opq.BACKOFFICE] = ("idle", CLOCK[0])
qd.tend_backoffice(con, CFG, "ok")
check("running, nothing new: not started again, nothing typed", (len(ran), [s for s, _ in typed]), (1, []))

# the back office does its work: the review (as itself), the Slack check
r = q("ok", "2", "report checked", env={"OPQ_ROLE": "backoffice", "OPQ_UNATTENDED": "1"})
check("q ok as the back office", r.returncode, 0)
check("… the review shows the back office as the actor", con.execute("SELECT actor FROM events WHERE task_id=2 AND kind='reviewed'").fetchone()["actor"], "backoffice")
r = q("wake", "7", "--checked", env={"OPQ_ROLE": "backoffice", "OPQ_UNATTENDED": "1"})
check("q wake --checked as the back office", r.returncode, 0)
CLOCK[0] += 60
qd.tend_backoffice(con, CFG, "ok")
done = {m["kind"]: m["via"] for m in con.execute("SELECT * FROM messages WHERE audience='back' AND delivered_at IS NOT NULL AND handed_at IS NOT NULL")}
check("the queue shows them done: the review closed with what happened", (done.get("review") or "").startswith("Reviewed #2"), True)
check("… the Slack check: nothing new, and nobody hears of it", (done.get("slack-watch"), [m for m in front() if "nothing new" in m["text"]]),
      ("Slack: nothing new from Sam (#7 task 7)", []))
rows = opq.backoffice_rows(con)
check("the chat's Back office fold lists both", sorted(r_["what"] for r_ in rows), ["review", "slack-watch"])

# a new item while it runs: handed by typing into varys-back, never into Varys
add(8, "done", report="Done.")
qd.route(con, "present")
qd.tend_backoffice(con, CFG, "ok")
check("a new item: typed into varys-back", [s for s, _ in typed], [opq.BACKOFFICE])
check("… numbered, for q office done", typed and "review finished #8" in typed[-1][1] and typed[-1][1].startswith("[queue] 1 item(s) for the back office"), True)
typed.clear()
# not done in 30 minutes: back on its list; the second time, Varys's
CLOCK[0] += 31 * 60
qd.tend_backoffice(con, CFG, "ok")
check("not done 30 min after it was handed: back on the list, and handed again", (len(typed), back(task_id=8)[0]["tries"]), (1, 1))
typed.clear()
CLOCK[0] += 31 * 60
qd.tend_backoffice(con, CFG, "ok")
check("… the second time: Varys's, on the operator's list", ([m["task_id"] for m in front(task_id=8)], back(task_id=8)), ([8], []))
# a miss: nothing in the queue shows it done, so it is done once handed
con.execute("DELETE FROM messages WHERE task_id=8")
opq.back_add(con, "miss: #9 stuck (q misses …)", "miss")
qd.tend_backoffice(con, CFG, "ok")
check("a miss is closed once handed", back(kind="miss"), [])
r = q("office", "done", str(con.execute("SELECT id FROM messages WHERE kind='miss'").fetchone()["id"]), "cleared the stale hold on #9",
      env={"OPQ_ROLE": "backoffice"})
check("q office done says what was done", (r.returncode, con.execute("SELECT via FROM messages WHERE kind='miss'").fetchone()["via"]),
      (0, "cleared the stale hold on #9"))
# a quick back office does an item within the second it is handed: still counted as done
add(11, "parked", park_reason="waits for Kim")
opq.set_wake(con, 11, {"slack": {"from": "Kim", "about": "the logo", "since": CLOCK[0] - 60, "until": CLOCK[0] + 86400}})
qd.route(con, "present")
opq.now = time.time  # the real clock here: the back office's q wake --checked stamps real time too
STATUS[opq.BACKOFFICE] = ("idle", time.time() - 60)
qd.type_message = lambda session, text: (q("wake", "11", "--checked", env={"OPQ_ROLE": "backoffice"}), True)[1]
qd.tend_backoffice(con, CFG, "ok")
qd.type_message = fake_type
qd.tend_backoffice(con, CFG, "ok")
check("checked in the same second it was handed: closed as done", back(task_id=11), [])
opq.now = lambda: CLOCK[0]
CLOCK[0] = max(CLOCK[0], time.time()) + 60

# idle with nothing open: closed after BACKOFFICE_IDLE_MIN
closed.clear()
STATUS[opq.BACKOFFICE] = ("idle", CLOCK[0] - 10 * 60)
qd.tend_backoffice(con, CFG, "ok")
check("idle 10 minutes: still open", closed, [])
STATUS[opq.BACKOFFICE] = ("idle", CLOCK[0] - 21 * 60)
qd.tend_backoffice(con, CFG, "ok")
check("idle past BACKOFFICE_IDLE_MIN with nothing open: closed", closed, [opq.BACKOFFICE])
killed = []
qd.kill_session = lambda name: killed.append(name)
qd.session_age = lambda name: 600
SESS[opq.BACKOFFICE] = "%2"
real_sit = opq.claude_in
opq.claude_in = lambda name: {"pid": None, "status": "starting", "account": None}  # its pane is there, its Claude isn't (#109: the real shape)
opq.back_add(con, "miss: #9 again", "miss")
ran.clear()
qd.tend_backoffice(con, CFG, "ok")
check("a varys-back with no Claude in it is closed, and a new one starts", (killed, len(ran)), ([opq.BACKOFFICE], 1))
opq.claude_in = real_sit

# schedules: an ask goes to the back office; its answer closes it and tells the operator by the schedule's rule
SESS.clear()
s = opq.add_schedule(con, "ask about the build", "ask", "is the build green?", "every 10m", tell="always")
opq.run_schedules(con, now=CLOCK[0] + 3600, tell=lambda t: False)
check("an ask schedule's run is the back office's", [m["ref"] for m in back(kind="schedule")], [str(s["id"])])
check("… not Varys's", [m for m in opq.front_pending(con) if "is the build green" in m["text"]], [])
con.execute("UPDATE messages SET handed_at=? WHERE kind='schedule'", (CLOCK[0],))
opq.schedule_result(con, s["id"], "green", tell=lambda t: False)
check("q sched result closes it", back(kind="schedule"), [])
check("… and the answer is on the operator's list (no Slack bot)", any("green" in m["text"] for m in front(kind="schedule")), True)
r_ = opq.add_schedule(con, "stand up", "reminder", "stand up", "in 1m")
opq.run_schedules(con, now=CLOCK[0] + 7200, tell=lambda t: False)
check("a reminder with no Slack bot: urgent", [m["urgent"] for m in front(kind="reminder") if "stand up" in m["text"]], [1])

# ── the role guard: the back office never decides for the operator ─────────────────────────────────────────
BO = {"OPQ_ROLE": "backoffice", "OPQ_UNATTENDED": "1"}
for args in (["approve", "1"], ["decline", "1"], ["answer", "3", "blue"], ["seen", "--all"], ["personalise", "--voice", "formal"],
             ["tell", "hi"], ["add", "a new task"], ["drop", "3"], ["go", "1"], ["settings", "WORKER_MODEL=sonnet"],
             ["wake", "7", "--in", "2h"], ["sched", "add", "x", "--kind", "reminder", "--action", "x", "--when", "in 1h"],
             ["approve", "--need", "1"], ["revise", "1", "do it differently"], ["pause"]):
    r = q(*args, env=BO)
    check(f"OPQ_ROLE=backoffice q {' '.join(args)}: refused", (r.returncode != 0, "back office doesn't" in r.stderr), (True, True))
check("… and nothing changed: #1 still waits for the operator", opq.get_task(con, 1)["status"], "plan_ready")
for args in (["show", "1"], ["office"], ["sched", "ls"], ["front", "--list"], ["misses"], ["log", "2"]):
    r = q(*args, env=BO)
    check(f"OPQ_ROLE=backoffice q {' '.join(args)}: allowed", r.returncode, 0)
r = q("approve", "1", env={"OPQ_ROLE": "godfather"})
check("Varys may still approve on their word", r.returncode, 0)

# ── an approved step of Varys's own: on its list, urgent; never typed straight in ─────────────────────
con.execute("INSERT INTO needs(task_id, session, category, action, created_at) VALUES (NULL, 'varys', 'send', 'post the note', ?)", (CLOCK[0],))
nid = con.execute("SELECT max(id) FROM needs").fetchone()[0]
r = q("approve", "--need", str(nid))
check("the operator approves Varys's step from the dashboard: urgent on its list", (r.returncode, [m["urgent"] for m in front(kind="need-approved")]), (0, [1]))

# ── the prompt box: read from the screen (the real one, captured 9 Nov) ───────────────────────────────────
RULE = "\x1b[38;2;136;136;136m" + "─" * 80 + "\x1b[39m"
STATUSL = "  \x1b[38;2;0;153;255mOpus 5.5\x1b[38;2;153;153;153m \x1b[2m│\x1b[0m 35%"
screen = lambda box: "\n".join(["● Done.", "", RULE] + box + [RULE, STATUSL])
check("an empty box", opq.prompt_box_text(screen(["\x1b[39m❯ "])), "")
check("the dim placeholder is not text", opq.prompt_box_text(screen(['\x1b[39m❯ \x1b[2mTry "write a test for <filepath>"\x1b[0m'])), "")
check("half-typed text", opq.prompt_box_text(screen(["\x1b[39m❯ half typed"])), "half typed")
check("two lines typed", opq.prompt_box_text(screen(["❯ line one", "  line two"])), "line one\nline two")
check("a dialog, no prompt box: can't tell", opq.prompt_box_text("Allow external CLAUDE.md file imports?\n❯ No, disable external imports\n  Yes"), None)
# #198: a session with a name (Remote Control's `varys`) carries it in the rule above its box (the real one, captured
# 20 Nov from Claude Code 2.1.329): read as a rule, or the box is never found and the tick types blind
NAMED = "\x1b[38;2;136;136;136m" + "─" * 108 + " godfather ─"
named = lambda box: "\n".join(["\x1b[38;2;153;153;153m✻\x1b[39m Worked for 35s · done 9:36 PM", "", NAMED] + box + [RULE, STATUSL])
check("a named session's rule: an empty box", opq.prompt_box_text(named(["\x1b[39m❯\xa0"])), "")
check("… half-typed text", opq.prompt_box_text(named(["\x1b[39m❯\xa0half typed"])), "half typed")
check("… a long name too", opq.prompt_box_text("\n".join(["x", "─" * 30 + " q198-godfather-heartbea ─", "❯ a draft", "─" * 60])), "a draft")
check("a line of words between dashes isn't a rule", opq.prompt_box_text("\n".join(["── not a rule, a sentence ──", "❯ x", "─" * 60])), None)

# ── type_into never pastes into a half-typed prompt (real tmux panes: the sandbox's own server) ───────────
for k, v in REAL.items():
    if k in ("open_sessions", "claude_in", "prompt_box"):
        setattr(opq, k, v)
if shutil.which("tmux") and os.environ.get("TMUX_TMPDIR"):
    def pane(name, box_line):
        f = Path(TMP, f"{name}.screen")
        f.write_text(screen([box_line]) + "\n")
        subprocess.run(["tmux", "new-session", "-d", "-s", name, "-x", "100", "-y", "20", f"cat {f}; exec cat > {TMP}/{name}.typed"], check=True)
        time.sleep(0.5)
    pane("varys", "\x1b[39m❯ half typed message")
    check("Varys's pane with a draft: nothing typed", opq.type_into("varys", "[queue] for you: x"), False)
    subprocess.run(["tmux", "kill-session", "-t", "=varys"])
    pane("varys", "\x1b[39m❯ ")
    check("an empty box: typed", opq.type_into("varys", "[queue] for you: y"), True)
    time.sleep(0.5)
    check("… and it arrived", "for you: y" in Path(TMP, "varys.typed").read_text(), True)
    subprocess.run(["tmux", "kill-session", "-t", "=varys"])
    pane("q9-worker", "\x1b[39m❯ half typed")
    check("another session (a worker) isn't checked: typed as before", opq.type_into("q9-worker", "[queue] nudge"), True)
    subprocess.run(["tmux", "kill-session", "-t", "=q9-worker"])
else:
    print("(no sandbox tmux: the real-pane checks are skipped; run through tests/sandbox.sh)")

# ── presence: the queue's own lines in history.jsonl don't make the operator look present ─────────────────
opq.last_prompt_at = REAL["last_prompt_at"]
now_ms = int(time.time() * 1000)
hist = [{"display": "what's the status?", "timestamp": now_ms - 600_000, "project": f"{TMP}/godfather"},
        {"display": "[queue] for you: plan ready #3", "timestamp": now_ms - 300_000, "project": f"{TMP}/godfather"},
        {"display": "[Queue task #9 · build] Your brief is long", "timestamp": now_ms - 200_000, "project": "/src/app"},
        {"display": "(12) review finished #2", "timestamp": now_ms - 100_000, "project": str(opq.BACKOFFICE_DIR)},
        {"display": "[queue] 1 item(s) for the back office:", "timestamp": now_ms - 10_000, "project": str(opq.BACKOFFICE_DIR)}]
Path(TMP, "main", "history.jsonl").write_text("".join(json.dumps(h) + "\n" for h in hist))
check("the operator's last prompt, not the queue's lines after it", round(opq.last_prompt_at() - (now_ms - 600_000) / 1000), 0)
with open(Path(TMP, "main", "history.jsonl"), "a") as f:
    f.write(json.dumps({"display": "ok move them then", "timestamp": now_ms - 5_000, "project": "/src/app"}) + "\n")
check("… and a new prompt of theirs counts at once", round(opq.last_prompt_at() - (now_ms - 5_000) / 1000), 0)
Path(TMP, "main", "history.jsonl").write_text("not json\n")
check("a history without times: the file's own time, as before", abs(opq.last_prompt_at() - os.path.getmtime(Path(TMP, "main", "history.jsonl"))) < 1, True)

# ── a transcript whose replies are plain strings (the e2e stand-in writes them so) reads, not crashes ─────────
tx = Path(TMP, "tx.jsonl")
tx.write_text(json.dumps({"type": "user", "timestamp": "2026-11-09T08:00:00.000Z", "message": {"role": "user", "content": "hi"}}) + "\n"
              + json.dumps({"type": "assistant", "timestamp": "2026-11-09T08:00:01.000Z", "message": {"role": "assistant", "content": "Ready."}}) + "\n")
check("a plain-string reply reads as one line", [(r_["role"], r_["text"]) for r_ in opq.transcript_rows(tx)], [("user", "hi"), ("assistant", "Ready.")])

# ── settings and the setup's hook ─────────────────────────────────────────────────────────────────────────
keys = {k for r_ in opq.SETTINGS for k in r_["keys"]}
check("the three new keys have Settings rows", {"FRONT_QUIET_MIN", "BACKOFFICE_MODEL", "BACKOFFICE_IDLE_MIN"} <= keys, True)
check("… and are checked", (opq.validate_settings({"FRONT_QUIET_MIN": "0"}, opq.config()) != {},
                            opq.validate_settings({"FRONT_QUIET_MIN": "6", "BACKOFFICE_MODEL": "haiku"}, opq.config())), (True, {}))
setup = (HERE / "godfather_setup.py").read_text()
check("setup writes Varys's UserPromptSubmit hook", '"UserPromptSubmit"' in setup and "front --hook" in setup, True)
check("the gate keeps Varys's files from the back office", "godfather_file_write" in (HERE / "q-gate").read_text(), True)

print("front ok" if not fails else f"{fails} failure(s)")
sys.exit(1 if fails else 0)
