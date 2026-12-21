#!/usr/bin/env python3
"""#80, slash commands in Varys's chat.

typed to Varys ran Claude Code's own /feedback,
which cancelled it; Varys never read it and the dashboard showed nothing. Then: "godfather UI should also have
slash commands over there".

Part 1, the guard: the dashboard never types a first "/" into Varys's session. /api/chat and the outbox type
"[chat] /…" (opq.chat_text); the chat hides the tag again; the front hook treats it as the operator's message. A
command Claude Code ran itself (at the desk, in the Claude app) shows in the chat as a quiet line.

Against a throwaway queue, a dashboard on its own port and a stand-in Varys in a tmux pane (fake_godfather.py),
in the sandbox's own tmux server. Run: tests/sandbox.sh python3 tests/test_slash.py"""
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

TMP = tempfile.mkdtemp()
with socket.socket() as _s:
    _s.bind(("127.0.0.1", 0))
    PORT = _s.getsockname()[1]
Path(f"{TMP}/main/sessions").mkdir(parents=True)
Path(f"{TMP}/config").write_text(f"ACCOUNTS=main={TMP}/main\nGODFATHER_ACCOUNT=main\nUI_PORT={PORT}\nPRESET=engineer\n")
ENV = {**os.environ, "OPQ_DB": f"{TMP}/q.db", "OPQ_STATE": f"{TMP}/state", "OPQ_CONFIG": f"{TMP}/config", "OPQ_DATA": TMP,
       "OPQ_NO_KICK": "1"}
for k in ("OPQ_TASK", "OPQ_ROLE", "OPQ_SESSION", "OPQ_UNATTENDED", "CLAUDE_CONFIG_DIR"):
    ENV.pop(k, None)
os.environ.update({k: v for k, v in ENV.items() if k.startswith("OPQ_")})
for k in ("OPQ_TASK", "OPQ_ROLE"):
    os.environ.pop(k, None)
HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "tests"))
import opq  # noqa: E402
import opq_app  # noqa: E402
import cc_rows as cc  # noqa: E402

fails = checks = 0


def check(name, got, want=True):
    global fails, checks
    checks += 1
    if got != want:
        fails += 1
        print(f"FAIL {name}: got {got!r}, want {want!r}")


def q(*args, role=None):
    env = {**ENV, **({"OPQ_ROLE": role} if role else {})}
    return subprocess.run([sys.executable, str(HERE / "q"), *args], capture_output=True, text=True, timeout=60, env=env)


# ── opq.chat_text: what is typed for the operator's words ─────────────────────────────────────────────────
check("a first / is tagged", opq.chat_text("/feedback or /bug, did we make an artifact?"), "[chat] /feedback or /bug, did we make an artifact?")
check("… after spaces too (Claude Code 2.1.329 runs ' /cost')", opq.chat_text("   /cost"), "[chat] /cost")
check("… and after a newline", opq.chat_text("\n/model"), "[chat] /model")
check("words with a / later are typed as written", opq.chat_text("see a/b and /etc"), "see a/b and /etc")
check("the queue's own lines are left alone", opq.chat_text("[queue] for you: 2 items"), "[queue] for you: 2 items")
check("the tag never starts with /", opq.chat_text("/x")[0] != "/", True)
check("untag_chat takes the tag off", opq.untag_chat("[chat] /feedback x"), "/feedback x")
check("… and leaves other words alone", opq.untag_chat("[chatty] hi"), "[chatty] hi")

# ── the outbox: what waits while Varys is down goes out tagged ───────────────────────────────────────
con = opq.db()
opq_app.outbox_add(con, "/feedback while you were down")
opq_app.outbox_add(con, "plain words")
typed = []
real_ready = opq_app.godfather_ready
opq_app.godfather_ready = lambda: True
check("the outbox sends both", opq_app.flush_outbox(con, typer=lambda s, t: typed.append(t) or True), 2)
opq_app.godfather_ready = real_ready
check("… the slash one tagged, the other as written", typed, ["[chat] /feedback while you were down", "plain words"])
check("… and the outbox keeps what the operator wrote", [r["text"] for r in con.execute("SELECT text FROM outbox ORDER BY id")],
      ["/feedback while you were down", "plain words"])

# ── a stand-in Varys in tmux, and the dashboard ──────────────────────────────────────────────────────
GF = str(opq.GODFATHER_DIR)
Path(GF).mkdir(parents=True, exist_ok=True)
TXD = Path(TMP, "main", "projects", opq.re.sub(r"[^A-Za-z0-9]", "-", GF))
TXD.mkdir(parents=True, exist_ok=True)
TX, CTL = TXD / "S1.jsonl", Path(TMP, "ctl")
(CTL / "jobs").mkdir(parents=True)
t0 = time.time() - 600
cc.append(TX, cc.user_turn("morning", t0, GF), cc.said("Morning. Two tasks are running.", t0 + 5, GF),
          # the desk ran Claude Code's own /feedback: a quiet line, with what it printed
          cc.local_command("feedback", "or /bug, did we make an artifact on how that looks?", t0 + 60, GF),
          cc.local_output("Feedback / bug report cancelled", "feedback", "", t0 + 60, GF),
          # /login, written as user rows
          cc.user_command("login", "", t0 + 90, GF), cc.user_output("Login successful", t0 + 90, GF),
          # a skill: no output of its own, Varys answers it
          cc.user_command("graphify", "the repo", t0 + 120, GF), cc.said("Graph built.", t0 + 125, GF),
          # a key in a command's args is masked
          cc.local_command("rename", "OPENAI_API_KEY=sk-abcdefghijklmnop0123456789", t0 + 150, GF),
          cc.local_output("", "rename", "", t0 + 150, GF))
subprocess.run(["tmux", "new-session", "-d", "-s", "varys", "-x", "160", "-y", "40",
                f"{sys.executable} {HERE / 'tests' / 'fake_godfather.py'} {TX} {CTL} {GF}"], check=True, env=ENV)
pane = subprocess.run(["tmux", "list-panes", "-t", "=varys", "-F", "#{pane_pid}"], capture_output=True, text=True).stdout.strip()
Path(TMP, "main", "sessions", f"{pane}.json").write_text(json.dumps({"pid": int(pane), "sessionId": "S1", "cwd": GF, "status": "idle"}))

srv = subprocess.Popen([sys.executable, str(HERE / "godfather-ui")], env=ENV, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
BASE = f"http://localhost:{PORT}"
for _ in range(80):
    try:
        urllib.request.urlopen(BASE + "/api/health", timeout=2)
        break
    except OSError:
        time.sleep(0.25)
TOKEN = Path(opq.UI_TOKEN_FILE).read_text().strip()


def call(path, body=None):
    req = urllib.request.Request(BASE + path, data=None if body is None else json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json", "X-Varys-Token": TOKEN})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def got() -> list[str]:
    try:
        return [json.loads(ln)["text"] for ln in (CTL / "got.jsonl").read_text().splitlines() if ln.strip()]
    except OSError:
        return []


def wait(fn, secs=12):
    end = time.time() + secs
    while time.time() < end:
        if fn():
            return True
        time.sleep(0.2)
    return False


try:
    # ── /api/chat: the message that disappeared on 10 Nov ─────────────────────────────────────────────────
    MSG = "/feedback or /bug, did we make an artifact on how that looks?"
    code, j = call("/api/chat", {"text": MSG})
    check("/api/chat types it at once", (code, j.get("ok")), (200, True))
    check("… and answers with the words as the chat shows them (no tag)", j.get("text"), MSG)
    wait(lambda: len(got()) >= 1)
    check("the stand-in received it tagged, never with a first /", got(), ["[chat] " + MSG])
    code, j = call("/api/chat", {"text": "  /model opus"})
    wait(lambda: len(got()) >= 2)
    check("leading spaces don't get a / through", got()[-1], "[chat] /model opus")
    call("/api/chat", {"text": "hello there"})
    wait(lambda: len(got()) >= 3)
    check("plain words go as written", got()[-1], "hello there")
    check("nothing the stand-in received starts with /", [t for t in got() if t.lstrip().startswith("/")], [])

    # ── the chat: the tag hidden, the commands Claude Code ran as quiet lines ─────────────────────────────
    wait(lambda: any(ln["text"] == "hello there" for ln in opq.godfather_chat(None)))
    code, j = call("/api/chat")
    lines = j.get("lines") or []
    you = [ln["text"] for ln in lines if ln["role"] == "you"]
    check("your words show without the tag", MSG in you and "/model opus" in you, True)
    check("… and no line shows [chat]", [t for t in you if t.startswith("[chat]")], [])
    cmds = [ln for ln in lines if ln["role"] == "command"]
    check("the commands Claude Code ran show, in order", [c["text"] for c in cmds], ["/feedback", "/login", "/graphify", "/rename"])
    fb = cmds[0] if cmds else {}
    check("/feedback: local, with what it printed", (fb.get("local"), fb.get("result")), (True, "Feedback / bug report cancelled"))
    check("… and its words", fb.get("args"), "or /bug, did we make an artifact on how that looks?")
    check("/login (a user row): local, with its output", (cmds[1].get("local"), cmds[1].get("result")) if len(cmds) > 1 else None,
          (True, "Login successful"))
    check("a skill with no output of its own isn't called unread", (cmds[2].get("local"), cmds[2].get("result")) if len(cmds) > 2 else None,
          (False, None))
    check("… Varys's answer to it still shows", any(ln["role"] == "godfather" and ln["text"] == "Graph built." for ln in lines), True)
    check("a key in a command's words is masked", "sk-abc" not in json.dumps(cmds) and "•••" in (cmds[3].get("args") if len(cmds) > 3 else ""), True)
    check("a command's output tag never shows as your words", [t for t in you if "local-command" in t or "command-name" in t], [])

    # ── the front hook: "[chat] /…" is a message, so what is on the list rides along ──────────────────────
    opq.front_add(con, "plan ready #7")
    ctx = opq.front_hook(con, "[chat] /feedback or /bug")
    check("the front hook treats [chat] /… as the operator's message", bool(ctx) and "plan ready #7" in ctx, True)
    check("… while a real command still carries nothing", opq.front_hook(con, "/compact"), None)

    # ── part 2: the parser (opq_slash.parse) ─────────────────────────────────────────────────────────────
    import opq_slash as sl
    P = sl.parse
    check("/approve 12", P("/approve 12"), {"name": "approve", "id": "12", "rest": ""})
    check("/approve #12 with a note", P("/approve #12 ship it after lunch"), {"name": "approve", "id": "12", "rest": "ship it after lunch"})
    check("/approve need 31 (a need with no task)", P("/approve need 31"), {"name": "approve", "id": "n31", "rest": ""})
    check("/APPROVE is /approve", P("/APPROVE 3")["name"], "approve")
    check("/hold 15 why", P("/hold 15 waiting on the bucket's owner"), {"name": "hold", "id": "15", "rest": "waiting on the bucket's owner"})
    check("/now 12 and words: refused, with the form", "takes a task number only" in P("/now 12 please").get("error", ""), True)
    check("/add <text>", P("/add Check last night's backup"), {"name": "add", "id": None, "rest": "Check last night's backup"})
    check("/add alone: refused", "needs the task's words" in P("/add").get("error", ""), True)
    check("/needs", P("/needs"), {"name": "needs", "id": None, "rest": ""})
    check("/feedback: not ours, to Varys", P("/feedback or /bug, did we…"), {"pass": True})
    check("/help me read the plan: a sentence, to Varys", P("/help me read the plan"), {"pass": True})
    check("/approve the search plan: words, to Varys", P("/approve the search plan"), {"pass": True})
    check("plain words: to Varys", P("hello /needs"), {"pass": True})
    check("a lone slash: to Varys", P("/"), {"pass": True})
    check("in #12's box /approve is #12", P("/approve", task=12), {"name": "approve", "id": "12", "rest": ""})
    check("… its own number may be typed", P("/hold 12 later", task=12), {"name": "hold", "id": "12", "rest": "later"})
    check("… another one may not", "use the chat" in P("/approve 13", task=12).get("error", ""), True)
    check("… /needs there is said about the task", P("/needs", task=12), {"pass": True})
    check("the menu is the one table", [c["name"] for c in sl.menu()],
          ["needs", "status", "plan", "stats", "offhours", "pins", "settings", "help", "approve", "done-approve", "send-back", "now", "hold", "release", "add"])
    code, j = call("/api/slash")
    check("GET /api/slash serves it", [c["name"] for c in j.get("commands", [])], [c["name"] for c in sl.menu()])

    # ── part 2: the commands, run here ───────────────────────────────────────────────────────────────────
    for title in ("Migrate images to the CDN", "Push release 2.4 to main", "Search speed", "Rename the staging bucket",
                  "Restart the Slack watcher", "Twin plan for the button"):
        q("add", title)
    con.execute("UPDATE tasks SET status='plan_ready', plan_summary='What: move the images.' WHERE id IN (1, 6)")
    con.execute("UPDATE tasks SET status='parked' WHERE id IN (2, 5)")
    con.execute("UPDATE tasks SET status='running', session='q3-search', session_account='main' WHERE id=3")
    con.execute("UPDATE tasks SET status='ready' WHERE id=4")
    cols = {r[1] for r in con.execute("PRAGMA table_info(needs)")}

    def need(task, category, action, **kw):
        kw = {k: v for k, v in kw.items() if k in cols}
        names = ["task_id", "session", "category", "action", "status", "created_at", *kw]
        cur = con.execute(f"INSERT INTO needs({', '.join(names)}) VALUES ({', '.join('?' * len(names))})",
                          (task, None if task else "godfather", category, action, "open", opq.now(), *kw.values()))
        return cur.lastrowid
    prod = need(2, "production", "production: git push origin release-2.4", ask="Push release 2.4 to main", risk="wide",
                touches="everyone who uses it", undo="revert the merge and push again")
    need(5, "machine", "machine: restart the Slack watcher", ask="Restart the Slack watcher", risk="low")
    con.commit()

    def slash(text, **kw):
        code, j = call("/api/slash", {"text": text, **kw})
        return j.get("row") or {}, j

    # look
    r, j = slash("/needs")
    check("/needs: the Needs rows", sorted(x["task"] for x in r.get("rows", [])), [1, 2, 5, 6])
    check("… with the same primary button", next((x["primary"] for x in r["rows"] if x["task"] == 1), None), {"label": "Approve", "action": "approve"})
    check("… a count line, and q needs named", (r.get("out"), r.get("ran"), r.get("said")), ("4 wait on you.", "q needs", "/needs"))
    r, j = slash("/status")
    check("/status: q status's lines", (r.get("kind"), r.get("ran"), "dispatch" in r.get("out", "")), ("lines", "q status", True))
    r, j = slash("/offhours")
    check("/offhours: the window, and a way to Settings", (r.get("out", "").startswith("Off-hours "), (r.get("open") or {}).get("at")), (True, "offhours"))
    r, j = slash("/stats")
    check("/stats: today in one line, and Open Stats", (r.get("ran"), (r.get("open") or {}).get("what")), ("q perf", "stats"))
    r, j = slash("/settings")
    check("/settings opens Settings now", (j.get("open") or {}).get("what"), "settings")
    r, j = slash("/plan 1")
    check("/plan 1 opens #1's plan", j.get("open"), {"what": "task", "id": 1, "at": "plan", "label": "Open #1's plan"})
    r, j = slash("/plan 4")
    check("/plan of a task with no plan: says so, opens nothing", (j.get("ok"), j.get("open"), "has no plan yet" in r.get("out", "")), (False, None, True))
    r, j = slash("/help")
    check("/help lists the table", [x["name"] for x in r.get("rows", [])], [c["name"] for c in sl.menu()])
    r, j = slash("/feedback or /bug")
    check("/feedback: pass, nothing kept", (j, r), ({"pass": True}, {}))

    # do: /approve 1 does what the Approve button does on its twin (#6)
    before = con.execute("SELECT count(*) FROM events WHERE kind='dashboard'").fetchone()[0]
    r, j = slash("/approve 1")
    code_b, jb = call("/api/act", {"action": "approve", "id": "6"})
    st = {t["id"]: t["status"] for t in con.execute("SELECT id, status FROM tasks WHERE id IN (1, 6)")}
    check("/approve 1 approves a plan on Enter (no confirm)", (j.get("ok"), r.get("kind"), st[1]), (True, "text", st[6]))
    check("… the same words as the button's", r.get("out", "").replace("#1", "#N").split(";")[0], jb.get("out", "").replace("#6", "#N").split(";")[0])
    check("… and the same dashboard event as a button", [e["text"] for e in con.execute(
        "SELECT text FROM events WHERE kind='dashboard' ORDER BY id")][before:], ["approve", "approve"])
    check("… naming the q command", r.get("ran"), "q approve 1")
    # a production step asks first; its button approves exactly that
    r, j = slash("/approve 2")
    check("/approve 2 (production): a confirm card first, nothing approved", (r.get("kind"), con.execute(
        "SELECT status FROM needs WHERE id=?", (prod,)).fetchone()[0]), ("confirm", "open"))
    check("… asking in words", (r.get("ask"), r.get("steps", [{}])[0].get("touches"), r.get("steps", [{}])[0].get("undo")),
          ("Approve #2's production step?", "everyone who uses it", "revert the merge and push again"))
    card = r.get("id")
    # a new risky step between the card and the press: asked again, still nothing approved
    later = need(2, "send", "send: the release note to the team", ask="Send the release note", risk="contained")
    con.commit()
    r2, j2 = slash("/approve 2", confirmed=card)
    check("a risky step added since the card: asked again", (r2.get("kind"), con.execute("SELECT status FROM needs WHERE id=?", (prod,)).fetchone()[0]),
          ("confirm", "open"))
    check("… the new card names both", r2.get("ask"), "Approve #2's 2 steps (production, send)?")
    r3, j3 = slash("/approve 2", confirmed=r2.get("id"))
    check("its button approves them", (j3.get("ok"), [x[0] for x in con.execute("SELECT status FROM needs WHERE id IN (?, ?)", (prod, later))]),
          (True, ["approved", "approved"]))
    check("… a Dashboard row with no second 'You' bubble", r3.get("follow"), True)
    rows = {x["id"]: x for x in call("/api/chat")[1].get("dash", [])}
    check("… the card loses its buttons, on every device", rows.get(r2.get("id"), {}).get("done"), "approved")
    # Not now
    need(5, "delete", "delete: the old bucket", ask="Delete the old bucket", risk="wide")
    con.commit()
    r, j = slash("/approve 5")
    check("/approve 5 (a delete): confirm", r.get("kind"), "confirm")
    code, j = call("/api/slash", {"dismiss": r.get("id")})
    check("Not now: the card answered, nothing approved", (j.get("ok"), con.execute(
        "SELECT count(*) FROM needs WHERE task_id=5 AND status='open'").fetchone()[0]), (True, 2))
    # refusals, in q's own words
    r, j = slash("/approve 3")
    check("/approve 3 (running): refused with q's words", (j.get("ok"), r.get("out")),
          (False, "#3 isn't waiting on an approval (it's running). Nothing changed."))
    r, j = slash("/now 3")
    check("/now 3 (running): refused", (j.get("ok"), r.get("out", "").startswith("#3 is running")), (False, True))
    r, j = slash("/hold 4 waiting on the bucket's owner")
    check("/hold 4 why: held", (j.get("ok"), con.execute("SELECT held FROM tasks WHERE id=4").fetchone()[0], r.get("ran")), (True, 1, "q hold 4 …"))
    r, j = slash("/release 4")
    check("/release 4: back in the queue", (j.get("ok"), con.execute("SELECT held FROM tasks WHERE id=4").fetchone()[0]), (True, 0))
    r, j = slash("/now 4")
    check("/now 4: jumps the line", (j.get("ok"), con.execute("SELECT now_flag FROM tasks WHERE id=4").fetchone()[0]), (True, 1))
    r, j = slash("/add Check last night's backup restores cleanly")
    new = con.execute("SELECT * FROM tasks ORDER BY id DESC LIMIT 1").fetchone()
    check("/add: a task with the defaults", (j.get("ok"), new["title"], new["status"], opq.prio_of(new)), (True, "Check last night's backup restores cleanly", "inbox", 2))
    check("… the answer names its number, priority and workspace, with Open", (r.get("out", "").startswith(f"#{new['id']} queued in "),
          "P2" in r.get("out", ""), (r.get("open") or {}).get("id")), (True, True, new["id"]))
    r, j = slash("/add --now rm everything")
    check("/add can't pass q's flags", (con.execute("SELECT title, now_flag FROM tasks ORDER BY id DESC LIMIT 1").fetchone()[:]), ("--now rm everything", 0))
    # a task's box: /approve means that task
    con.execute("UPDATE tasks SET status='plan_ready', plan_summary='x' WHERE id=4")
    con.commit()
    r, j = slash("/approve", task=4)
    check("in #4's box /approve approves #4", (j.get("ok"), con.execute("SELECT status FROM tasks WHERE id=4").fetchone()[0]), (True, "ready"))
    code, j = call("/api/slash", {"text": "/needs", "task": 4})
    check("… /needs there goes to Varys about #4", j, {"pass": True})

    # ── kept: the answers come back with the chat, oldest first, masked ──────────────────────────────────
    slash("/hold 99 OPENAI_API_KEY=sk-abcdefghijklmnop0123456789")
    dash = call("/api/chat")[1].get("dash", [])
    check("/api/chat carries the Dashboard rows, in order", [d["said"] for d in dash][:3], ["/needs", "/status", "/offhours"])
    check("… each with its time", all(d.get("at", "").endswith("Z") for d in dash), True)
    check("… a refusal is kept too", any(d["said"] == "/approve 3" and d["ok"] is False for d in dash), True)
    check("… secrets masked", "sk-abc" not in json.dumps(dash), True)
    check("… q's own prefix off its refusals", dash[-1].get("out"), "no task #99. Nothing changed.")
    check("… nothing typed into Varys by any of them", [t for t in got() if "needs" in t or "approve" in t], [])
    ev = con.execute("SELECT * FROM events WHERE kind='slash' ORDER BY id LIMIT 1").fetchone()
    check("the feed shows a slash event in words", opq.event_text(ev).startswith("/needs → 4 wait on you."), True)
finally:
    srv.terminate()
    subprocess.run(["tmux", "kill-session", "-t", "=varys"], capture_output=True)

print(f"ok ({checks} checks)" if not fails else f"{fails} failure(s) of {checks} checks")
sys.exit(1 if fails else 0)
