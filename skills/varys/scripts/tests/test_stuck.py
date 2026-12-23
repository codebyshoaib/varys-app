#!/usr/bin/env python3
"""#453: Varys's own session stopped on a dialog (a permission prompt, a question) or busy a long while, shown in the chat.


  parse          a dialog on a session's screen: Claude Code's permission prompt (a question, a numbered list, a footer), the same
                 in a box, a question with descriptions under its options, a confirm with only Enter / Esc; never a numbered list
                 in a reply, one typed into the prompt box, or the ordinary screen of a working session
  working        what a busy session is doing and for how long, from its tool line and spinner line
  look           {waiting} with how long it has stood; {working} only past STUCK_WORK_MIN; nothing when idle
  a real pane    a session on a dialog: the chat's payload says so (stuck.waiting), POST /api/chat/answer presses the option (a
                 sig of another dialog is refused, 409), the stream sends "stuck", a typed message is NOT typed into it
  the phone      one notification per prompt, at once, unless a page on a screen shows it; not again for the rest of a batch
Run: tests/sandbox.sh python3 tests/test_stuck.py (tests/run-unit.sh runs it in a sandbox)."""
from __future__ import annotations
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
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

T = Path(tempfile.mkdtemp())
GF = T / "godfather"
GF.mkdir()
s = socket.socket()
s.bind(("127.0.0.1", 0))
PORT = s.getsockname()[1]
s.close()
os.environ.update(OPQ_DB=f"{T}/q.db", OPQ_STATE=f"{T}/state", OPQ_CONFIG=f"{T}/config", OPQ_DATA=str(T), OPQ_NO_KICK="1", OPQ_NO_PUSH="1")
for k in ("OPQ_ROLE", "OPQ_TASK", "OPQ_SESSION", "OPQ_UNATTENDED"):
    os.environ.pop(k, None)
Path(f"{T}/config").write_text(f"ACCOUNTS=main={T}/main\nGODFATHER_ACCOUNT=main\nUI_PORT={PORT}\nPRESET=engineer\n")
(T / "main/sessions").mkdir(parents=True)
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))
import opq  # noqa: E402
import opq_chat  # noqa: E402
import opq_push  # noqa: E402
import opq_stuck as S  # noqa: E402

fails = 0


def check(name, ok, detail=None):
    global fails
    if ok:
        print(f"ok   {name}")
    else:
        fails += 1
        print(f"FAIL {name}: {detail!r}")


PERMISSION = """\
● Reading the comments…

 Tool use

   mcp__claude-artifacts__read_all_comments(slug: "abc") (MCP)
   Read every comment on an artifact

 Do you want to proceed?
 ❯ 1. Yes
   2. Yes, and don't ask again for claude-artifacts - read_all_comments (MCP) commands
   3. No, and tell Claude what to do differently (esc)

 Esc to cancel · Tab to amend
"""
BOXED = """\
╭──────────────────────────────────────╮
│ Do you want to proceed?              │
│ ❯ 1. Yes                             │
│   2. No                              │
╰──────────────────────────────────────╯
"""
QUESTION = """\
 Which account should the planner use?

 ❯ 1. main
      The one with most room this week
   2. second
      Keeps the rest free for builds
   3. Type something else

 Enter to select · ↑/↓ to navigate · Esc to cancel
"""
CONFIRM = """\
 Do you trust the files in this folder?

 /srv/new-project

 Enter to confirm · Esc to cancel
"""
IDLE = """\
● Done. Three things:
  1. the first
  2. the second
  3. the third

✻ Worked for 21s · done 11:39 AM

────────────────────────────────────────────────────────────────────── godfather ─
❯
────────────────────────────────────────────────────────────────────────────────
  Opus 5.5 │ ✍️ 10% │ varys
  ⏵⏵ bypass permissions on (shift+tab to cycle)
"""
TYPED = """\
────────────────────────────────────────────────────────────────────── godfather ─
❯ 1. first
  2. second
────────────────────────────────────────────────────────────────────────────────
  Opus 5.5 │ ✍️ 10% │ varys
"""
BUSY = """\
● Reading v6 what-changed doc for v3->v6 crosswalk · 8s
  ⎿  $ cd "/srv/work"; cat > power.py

✽ Fluttering… (7m 7s · ↓ 28.6k tokens)

────────────────────────────────────────────────────────────────────── godfather ─
❯
────────────────────────────────────────────────────────────────────────────────
  Sonnet 5.5 │ ✍️ 29% │ workbench (main*) │ ◑ default
  ⏵⏵ bypass permissions on (shift+tab to cycle) · esc to interrupt
"""

# ── parse ──
d = S.parse(PERMISSION)
check("a permission prompt: the question, three options, the marked one, Esc", d and d["question"] == "Do you want to proceed?"
      and [(o["n"], o["selected"]) for o in d["options"]] == [(1, True), (2, False), (3, False)] and "Escape" in d["keys"], d)
check("… its words carry the tool it asks about", d and "read_all_comments" in d["prompt"], d and d["prompt"])
check("… and Yes is the first button's label", d and d["options"][0]["label"] == "Yes")
check("the same in a box", S.parse(BOXED) and [o["n"] for o in S.parse(BOXED)["options"]] == [1, 2], S.parse(BOXED))
q = S.parse(QUESTION)
check("a question with descriptions under its options: three options", q and [o["label"] for o in q["options"]] == ["main", "second", "Type something else"], q)
c = S.parse(CONFIRM)
check("a confirm with only Enter / Esc: no options, those keys", c and c["kind"] == "keys" and c["options"] == [] and c["keys"] == ["Enter", "Escape"], c)
check("a numbered list in a reply, prompt box under it: no dialog", S.parse(IDLE) is None, S.parse(IDLE))
check("a list typed into the prompt box: no dialog", S.parse(TYPED) is None, S.parse(TYPED))
check("a working session's screen: no dialog", S.parse(BUSY) is None, S.parse(BUSY))
check("no screen: no dialog", S.parse(None) is None and S.parse("") is None)
check("the sig changes with the dialog and stays for the same", S.parse(PERMISSION)["sig"] == d["sig"] != S.parse(BOXED)["sig"])
secret = S.parse(PERMISSION.replace('slug: "abc"', 'token: "sk-ant-api03-' + "A" * 40 + '"'))
check("a secret in the prompt is masked", secret and "A" * 40 not in secret["prompt"], secret and secret["prompt"])

# ── working ──
w = S.working(BUSY)
check("working: the tool, its time and the turn's", w == {"doing": "Reading v6 what-changed doc for v3->v6 crosswalk", "tool_s": 8, "turn_s": 427}, w)
check("working: no spinner, no tool: nothing", S.working(IDLE) == {"doing": "", "tool_s": 0, "turn_s": 0}, S.working(IDLE))

# ── look ──
t = 1000.0
lk = S.look("varys", status="busy", screen=BUSY, now=t)
check("look: busy 7m on this turn: working, said with what and how long", lk and lk["working"]["secs"] == 427 and "Reading v6" in lk["working"]["doing"], lk)
short = BUSY.replace("7m 7s", "40s")
check("look: busy only 40 s: nothing yet", S.look("varys", status="busy", screen=short, now=t) is None)
check("look: idle: nothing", S.look("varys", status="idle", screen=IDLE, now=t) is None)
S._busy_since.clear()
a = S.look("varys", status="idle", screen=PERMISSION, now=t)
b = S.look("varys", status="idle", screen=PERMISSION, now=t + 45)
check("look: a dialog, however the session reads (idle): waiting, since 0 then 45 s", a and b and a["waiting"]["since"] == 0 and b["waiting"]["since"] == 45, (a, b))
c2 = S.look("varys", status="idle", screen=BOXED, now=t + 50)
check("look: another dialog starts the count again", c2 and c2["waiting"]["since"] == 0, c2)
check("look: a dialog and a long tool: the dialog says it", "waiting" in S.look("varys", status="busy", screen=PERMISSION, now=t))

# ── a session on a real dialog ──
OUT = T / "pressed"
SPEC = T / "prompt.json"
SPEC.write_text(json.dumps({"name": "varys", "prompts": [{"numbered": True, "question": "Do you want to proceed?",
    "head": " Tool use\n\n   mcp__claude-artifacts__read_all_comments(slug: \"abc\") (MCP)\n   Read every comment on an artifact",
    "options": ["Yes", "Yes, and don't ask again for claude-artifacts - read_all_comments (MCP) commands", "No"]}]}))
subprocess.run(["tmux", "new-session", "-d", "-s", "varys", "-x", "120", "-y", "40", f"{sys.executable} {HERE}/fake_prompt.py {SPEC} {OUT}"], check=True)
time.sleep(1.2)
pane = subprocess.run(["tmux", "list-panes", "-t", "=varys", "-F", "#{pane_pid}"], capture_output=True, text=True).stdout.strip()
(T / "main/sessions" / f"{pane}.json").write_text(json.dumps({"pid": int(pane), "sessionId": "S1", "cwd": str(GF), "status": "busy"}))
S.forget()
try:
    ad = opq_chat.adapter()
    check("the adapter's contract has stuck and answer", all(callable(getattr(ad, m, None)) for m in ("stuck", "answer")) and "stuck" in opq_chat.METHODS)
    sk = ad.stuck("busy")
    check("the adapter sees the dialog on the real pane", sk and sk.get("waiting") and sk["waiting"]["question"] == "Do you want to proceed?", sk)
    check("waiting(): True", S.waiting("varys") is True)
    check("opq.type_into: a message is not typed into a dialog", opq.type_into("varys", "hello there") is False)
    time.sleep(0.3)
    check("… nothing reached the session", not OUT.exists())
    pl = opq.godfather_chat_payload(20)
    check("the chat's payload says it: stuck.waiting with the options", pl.get("stuck") and len(pl["stuck"]["waiting"]["options"]) == 3, pl.get("stuck"))
    sig = sk["waiting"]["sig"]

    ui = subprocess.Popen([sys.executable, str(HERE.parent / "varys-ui")], env={**os.environ, "OPQ_STREAM_SECONDS": "20"},
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(80):
            try:
                urllib.request.urlopen(f"http://localhost:{PORT}/api/health", timeout=2)
                break
            except OSError:
                time.sleep(0.25)
        tok = opq.UI_TOKEN_FILE.read_text().strip()

        def post(path, body):
            req = urllib.request.Request(f"http://localhost:{PORT}{path}", data=json.dumps(body).encode(),
                                         headers={"Content-Type": "application/json", "X-Varys-Token": tok}, method="POST")
            try:
                with urllib.request.urlopen(req, timeout=20) as r:
                    return r.status, json.loads(r.read())
            except urllib.error.HTTPError as e:
                return e.code, json.loads(e.read())
        with urllib.request.urlopen(f"http://localhost:{PORT}/api/chat", timeout=20) as r:
            api = json.loads(r.read())
        check("GET /api/chat carries stuck.waiting", api.get("stuck", {}).get("waiting", {}).get("sig") == sig, api.get("stuck"))
        with urllib.request.urlopen(f"http://localhost:{PORT}/api/m/state", timeout=20) as r:
            ms = json.loads(r.read())
        check("the phone's state carries it too (gf_stuck)", (ms.get("gf_stuck") or {}).get("waiting", {}).get("sig") == sig, ms.get("gf_stuck"))

        events = []

        def read():
            with urllib.request.urlopen(urllib.request.Request(f"http://localhost:{PORT}/api/chat/stream"), timeout=30) as r:
                ev = {}
                for raw in r:
                    line = raw.decode().rstrip("\n")
                    if line.startswith("event: "):
                        ev["event"] = line[7:]
                    elif line.startswith("data: "):
                        ev["data"] = json.loads(line[6:])
                    elif line == "" and ev:
                        events.append(ev)
                        ev = {}
        threading.Thread(target=read, daemon=True).start()
        for _ in range(40):
            if any(e["event"] == "stuck" for e in events):
                break
            time.sleep(0.25)
        check("the stream sends a stuck event with the dialog's sig", any(e["event"] == "stuck" and e["data"].get("sig") == sig for e in events), events)

        code, j = post("/api/chat/answer", {"sig": "not-this-one", "n": 2})
        check("an answer for another dialog is refused (409)", code == 409 and not j["ok"] and "changed" in j["error"], (code, j))
        check("… and nothing was pressed", not OUT.exists())
        code, j = post("/api/chat/background", {})
        check("#453: Move to background on a dialog: refused, says to answer the prompt first", code == 409 and "prompt" in j["error"] and not OUT.exists(), (code, j))
        code, j = post("/api/chat/answer", {"sig": sig, "n": 9})
        check("an option the dialog doesn't have is refused", code == 409 and "no option" in j["error"], (code, j))
        code, j = post("/api/chat/answer", {"sig": sig, "key": "Enter"})
        check("Enter is refused where options are to choose from", code == 409, (code, j))
        code, j = post("/api/chat/answer", {"sig": sig, "n": 2})
        check("#43: “don't ask again” is refused, nothing pressed", code == 409 and "for good" in j["error"] and not OUT.exists(), (code, j))
        code, j = post("/api/chat/answer", {"sig": sig, "n": 1})
        check("answering option 1 works", code == 200 and j["ok"] and "Yes" in j["out"], (code, j))
        time.sleep(0.5)
        check("… the session got it", OUT.exists() and OUT.read_text() == "0 Yes\n", OUT.exists() and OUT.read_text())
        con = opq.db()
        check("… it is on the record", con.execute("SELECT 1 FROM events WHERE kind='answered-prompt'").fetchone() is not None)
        S.forget()
        check("… and the dialog is gone from the chat", opq.godfather_chat_payload(20).get("stuck") is None)
        code, j = post("/api/chat/answer", {"sig": sig, "n": 1})
        check("answering when nothing waits: 409, says so", code == 409 and "no longer" in j["error"], (code, j))
    finally:
        ui.terminate()
        ui.wait(5)
finally:
    subprocess.run(["tmux", "kill-session", "-t", "=varys"], capture_output=True)

# ── the phone's notification ──
sent = []
opq_push.notify = lambda con, kind, title, body="", url="/m", tag=None, task=None, actions=None, act=None, urgency="normal": sent.append((kind, title, body, url)) or 1


class Fake:
    def __init__(self):
        self.v = None

    def stuck(self, status=None):
        return self.v


def dlg(sig, since):
    return {"waiting": {"sig": sig, "question": "Do you want to proceed?", "options": [{"n": 1, "label": "Yes"}, {"n": 2, "label": "No"}], "since": since}}


con = opq.db()
opq_push.ensure(con)
fk = Fake()
fk.v = dlg("a", 1)
check("push: a dialog that came up a second ago: not yet", opq_push.stuck_note(con, fk) == 0 and not sent, sent)
fk.v = dlg("a", 5)
check("push: at once after that: one notification that opens the chat", opq_push.stuck_note(con, fk) == 1 and len(sent) == 1
      and sent[0][0] == "stuck" and "waiting on you" in sent[0][1] and "Do you want to proceed?" in sent[0][2] and sent[0][3] == "/#/chat", sent)
check("push: the same prompt later: not again", opq_push.stuck_note(con, fk) == 0 and len(sent) == 1)
fk.v = None
opq_push.stuck_note(con, fk)
fk.v = dlg("b", 40)
check("push: a new prompt: told again", opq_push.stuck_note(con, fk) == 1 and len(sent) == 2, sent)
opq_push.seen("varys", "c")
fk.v = dlg("c", 20)
check("push: a page on their screen shows it (#43): no notification", opq_push.stuck_note(con, fk) == 0 and len(sent) == 2, sent)
fk.v = dlg("c", 99)
check("push: … and nobody answered for a minute: told after all", opq_push.stuck_note(con, fk) == 1 and len(sent) == 3, sent)
fk.v = {"waiting": {**dlg("d", 9)["waiting"], "call": "t1", "batch": [{"id": "t1", "text": "Delete A"}, {"id": "t2", "text": "Delete B"}], "more": 1}}
check("push: one of several says how many more", opq_push.stuck_note(con, fk) == 1 and "1 more like this" in sent[-1][2], sent[-1])
fk.v = {"waiting": {**dlg("e", 9)["waiting"], "call": "t2", "batch": [{"id": "t2", "text": "Delete B"}], "more": 0}}
check("push: … and the next of the same batch doesn't buzz again", opq_push.stuck_note(con, fk) == 0 and len(sent) == 4, sent)
fk.v = {"working": {"doing": "x", "secs": 900}}
check("push: only a long step: no notification", opq_push.stuck_note(con, fk) == 0 and len(sent) == 4)

print("FAILED" if fails else "all ok", fails or "")
sys.exit(1 if fails else 0)
