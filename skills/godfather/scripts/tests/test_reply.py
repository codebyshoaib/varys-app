#!/usr/bin/env python3
"""#297: a reply to a message, like WhatsApp's. 

A message that answers an earlier one carries it as one header line before the words, written by the PC
(opq_chat.reply_header), so Varys reads what is being answered and the conversation file keeps it:

  [replying to Varys 13:52: "the first 300 characters of it, on one line…"]
  <the words>

  the header       who (Varys by its display name, "my message" for the operator's own, the queue, the back office,
                   the worker or planner of a task, the bot on Slack, a person by name), when (HH:MM today, else the day
                   too), the quote squashed to one line and cut at 300 characters with "…"; a quoted reply quotes only its
                   words, a quoted poke loses its [queue] tag; a reply it can't read adds nothing
  split_reply      the header read back: who, when, the quote and the words, with a line break or (a task's message, on
                   one line) a space after it; anything else is plain words
  POST /api/chat   {text, reply}: the words go with the header (here into the outbox: Varys is shut down); the
                   8,000-character cap counts the words; a reply that isn't an object is refused
  a task's box     POST /api/task/N/say {text, reply}: the header (a shorter quote, 120) before the words, on Varys's
                   list and in the task's history; its timeline line quotes the words, not the header
Run: tests/sandbox.sh python3 tests/test_reply.py"""
from __future__ import annotations
import os as _o, pwd as _pw, sys as _s  # #430 home guard: tests write fake logins under HOME, so never a real one
_h, _sb = _o.path.realpath(_o.environ.get("HOME") or "/nonexistent"), _o.path.realpath(_o.environ.get("SANDBOX") or "/nonexistent")
if not _o.environ.get("SANDBOX") or not (_h + "/").startswith(_sb + "/") or _h == _o.path.realpath(_pw.getpwuid(_o.getuid()).pw_dir):
    raise SystemExit("REFUSING to run %s: it writes fake logins under HOME (%s). Run it in a sandbox: tests/sandbox.sh python3 %s (or tests/run-unit.sh <name>)" % (_s.argv[0], _h, _s.argv[0]))

import datetime as dt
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

T = Path(tempfile.mkdtemp())
s = socket.socket()
s.bind(("127.0.0.1", 0))
PORT = s.getsockname()[1]
s.close()
(T / "main").mkdir()
(T / "config").write_text(f"ACCOUNTS=main={T}/main\nGODFATHER_ACCOUNT=main\nUI_PORT={PORT}\nPRESET=engineer\nDISPLAY_NAME=Varys\n")
os.environ.update(OPQ_DB=f"{T}/q.db", OPQ_STATE=f"{T}/state", OPQ_CONFIG=f"{T}/config", OPQ_DATA=str(T), OPQ_NO_KICK="1", OPQ_NO_PUSH="1")
for k in ("OPQ_ROLE", "OPQ_TASK", "OPQ_SESSION", "OPQ_UNATTENDED", "CLAUDE_CONFIG_DIR"):
    os.environ.pop(k, None)
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import opq  # noqa: E402
import opq_chat  # noqa: E402

fails = 0


def check(name, got, want=True):
    global fails
    if got == want:
        print(f"ok   {name}")
    else:
        fails += 1
        print(f"FAIL {name}: got {got!r}, want {want!r}")


def iso(ts: float) -> str:
    return dt.datetime.fromtimestamp(ts, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


NOW = time.time()
today = dt.datetime.fromtimestamp(NOW).replace(hour=13, minute=52, second=0, microsecond=0).timestamp()
if today > NOW:  # before 13:52 here: the morning's own time
    today = dt.datetime.fromtimestamp(NOW).replace(hour=0, minute=7, second=0, microsecond=0).timestamp()
hm = dt.datetime.fromtimestamp(today).strftime("%H:%M")
yday = today - 86400
yd = dt.datetime.fromtimestamp(yday)
yday_words = f"{yd:%a} {yd.day} {yd:%b} {yd:%H:%M}"

# ── the header ──
H = opq_chat.reply_header
check("Varys's message, today: its name and the time",
      H({"role": "godfather", "at": iso(today), "text": "Two plans wait for you."}, now=NOW),
      f'[replying to Varys {hm}: "Two plans wait for you."]')
check("… by its display name", H({"role": "godfather", "at": iso(today), "text": "x"}, cfg={"DISPLAY_NAME": "Don"}, now=NOW),
      f'[replying to Don {hm}: "x"]')
check("the operator's own: my message", H({"role": "you", "at": iso(today), "text": "add the export fix"}, now=NOW),
      f'[replying to my message {hm}: "add the export fix"]')
check("a heartbeat line: the queue's, its tag gone", H({"role": "queue", "at": iso(today), "text": "[queue] heartbeat: 2 new for the operator"}, now=NOW),
      f'[replying to the queue {hm}: "heartbeat: 2 new for the operator"]')
check("the back office", H({"role": "office", "at": iso(today), "text": "#46 is live and checked"}, now=NOW),
      f'[replying to the back office {hm}: "#46 is live and checked"]')
check("a task's worker", H({"role": "worker", "at": iso(today), "text": "Tests pass."}, now=NOW), f'[replying to the worker {hm}: "Tests pass."]')
check("a task's planner", H({"role": "planner", "at": iso(today), "text": "Plan ready."}, now=NOW), f'[replying to the planner {hm}: "Plan ready."]')
check("a person by name (Slack), brackets and quotes kept out of it",
      H({"role": "person", "who": 'Sam "the" [Example]', "at": iso(today), "text": "ok"}, now=NOW), f'[replying to Sam the Example {hm}: "ok"]')
check("yesterday's: the day too", H({"role": "godfather", "at": iso(yday), "text": "Done."}, now=NOW),
      f'[replying to Varys {yday_words}: "Done."]')
check("a time as seconds works too", H({"role": "godfather", "at": today, "text": "Done."}, now=NOW), f'[replying to Varys {hm}: "Done."]')
long = "First line.\n\n- one\n- two\n" + "word " * 120
h = H({"role": "godfather", "at": iso(today), "text": long}, now=NOW)
quote = h.split(': "', 1)[1][:-2]
check("a long one: on one line", "\n" not in h, True)
check("… squashed", quote.startswith("First line. - one - two word word"), True)
check("… cut at 300 characters, with …", (290 <= len(quote) <= 300, quote.endswith("…")), (True, True))
check("… a shorter cut when asked", 110 <= len(H({"role": "godfather", "at": iso(today), "text": long}, limit=120, now=NOW).split(': "', 1)[1][:-2]) <= 120)
inner = f'[replying to Varys {hm}: "Two plans wait."]\nApprove the first'
check("a quoted reply quotes only its words", H({"role": "you", "at": iso(today), "text": inner}, now=NOW),
      f'[replying to my message {hm}: "Approve the first"]')
check("a quoted call message loses its [voice] tag", H({"role": "you", "at": iso(today), "text": "[voice] what's up"}, now=NOW),
      f'[replying to my message {hm}: "what\'s up"]')
check("a key in it is masked", "sk-" not in H({"role": "godfather", "at": iso(today), "text": "API_KEY=sk-abcdefghijklmnopqrstu"}, now=NOW), True)
check("not an object: nothing", H("Varys 13:52", now=NOW), "")
check("no words to quote: nothing", H({"role": "godfather", "at": iso(today), "text": "   "}, now=NOW), "")
check("an unknown role: nothing", H({"role": "nobody", "at": iso(today), "text": "x"}, now=NOW), "")
check("no time: the header without one", H({"role": "godfather", "text": "Done."}, now=NOW), '[replying to Varys: "Done."]')
check("with_reply: the header, a line break, the words",
      opq_chat.with_reply("approve the first", {"role": "godfather", "at": iso(today), "text": "Two plans wait."}, now=NOW),
      f'[replying to Varys {hm}: "Two plans wait."]\napprove the first')
check("with_reply with no reply: the words alone", opq_chat.with_reply("hello", None), "hello")

# ── read back ──
q, rest = opq_chat.split_reply(f'[replying to Varys {hm}: "Two "plans" wait."]\napprove the first\nand the second')
check("split_reply: who, when, the quote (quotes inside kept) and the words",
      (q, rest), ({"who": "Varys", "when": hm, "text": 'Two "plans" wait.'}, "approve the first\nand the second"))
q, rest = opq_chat.split_reply(f'[replying to the worker {yday_words}: "Tests pass."] go ahead')
check("… on one line (a task's message), with the day", (q, rest), ({"who": "the worker", "when": yday_words, "text": "Tests pass."}, "go ahead"))
q, rest = opq_chat.split_reply('[replying to Varys: "Done."]\nthanks')
check("… with no time", (q, rest), ({"who": "Varys", "when": "", "text": "Done."}, "thanks"))
check("plain words: no quote", opq_chat.split_reply("[queue] heartbeat: 2 new"), (None, "[queue] heartbeat: 2 new"))
check("a header with nothing after it is still read", opq_chat.split_reply(f'[replying to my message {hm}: "x"]'),
      ({"who": "my message", "when": hm, "text": "x"}, ""))

# ── the dashboard: POST /api/chat and a task's box ──
con = opq.db()
opq.kv_set(con, "shutdown", json.dumps({"at": NOW, "by": "test"}))  # shut down: a message waits in the outbox, nothing is started
r = subprocess.run([sys.executable, str(HERE.parent / "q"), "add", "fix the export", "--source", "operator"], capture_output=True, text=True,
                   env={**os.environ})
tid = int(r.stdout.split("#", 1)[1].split()[0]) if r.returncode == 0 else 0
check("a task to talk about", tid > 0, True)
ui = subprocess.Popen([sys.executable, str(HERE.parent / "godfather-ui")], env=dict(os.environ), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
try:
    for _ in range(80):
        try:
            urllib.request.urlopen(f"http://localhost:{PORT}/api/health", timeout=2)
            break
        except OSError:
            time.sleep(0.25)
    tok = opq.UI_TOKEN_FILE.read_text().strip()

    def post(path, body):
        req = urllib.request.Request(f"http://localhost:{PORT}{path}", data=json.dumps(body).encode(), method="POST",
                                     headers={"Content-Type": "application/json", "X-Varys-Token": tok})
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                return resp.status, json.loads(resp.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")

    quoted = {"role": "godfather", "at": iso(today), "text": "Two plans wait for you: #12 and #14."}
    code, j = post("/api/chat", {"text": "approve the first", "reply": quoted})
    box = [m["text"] for m in __import__("opq_app").outbox_list(opq.db())]
    check("POST /api/chat with a reply: it waits (shut down)", (code, j.get("queued")), (202, True))
    check("… with the header before the words", box[-1:], [f'[replying to Varys {hm}: "Two plans wait for you: #12 and #14."]\napprove the first'])
    code, j = post("/api/chat", {"text": "just this"})
    check("… and without one, the words alone", __import__("opq_app").outbox_list(opq.db())[-1]["text"], "just this")
    code, j = post("/api/chat", {"text": "x", "reply": "Varys 13:52"})
    check("a reply that isn't an object is refused", (code, "reply" in (j.get("error") or "")), (400, True))
    code, j = post("/api/chat", {"text": "y" * 7990, "reply": {**quoted, "text": "z" * 2000}})
    check("the 8,000-character cap counts the words, not the quote", code, 202)

    worker = {"role": "worker", "at": iso(today), "text": "I can keep the old export or drop it. " + "Detail " * 40}
    code, j = post(f"/api/task/{tid}/say", {"text": "keep the old one", "reply": worker})
    check("a task's box with a reply: sent", (code, j.get("ok")), (200, True))
    front = [m["text"] for m in opq.front_pending(opq.db()) if m["task_id"] == tid]
    check("… on Varys's list: the header, then the words", bool(front) and front[-1].startswith(f'message via task #{tid}: [replying to the worker {hm}: "I can keep')
          and front[-1].endswith('…"] keep the old one'))
    head = front[-1].split(': [replying', 1)[1] if front else ""
    check("… its quote cut shorter (120)", 110 <= (len(head.split(': "', 1)[1].split('"]', 1)[0]) if head else 0) <= 120)
    ev = opq.db().execute("SELECT text FROM events WHERE task_id=? AND kind='to-godfather' ORDER BY id DESC LIMIT 1", (tid,)).fetchone()
    check("… and in the task's history, whole", bool(ev) and ev["text"].startswith("[replying to the worker") and ev["text"].endswith("\nkeep the old one"))
    tl = opq.task_timeline(opq.db(), tid)
    told = [e for e in tl["entries"] if e.get("title") == "You told Varys"]
    check("its timeline line quotes the words, not the header", [e.get("why") for e in told][-1:], ["“keep the old one”"])
    code, j = post(f"/api/task/{tid}/say", {"text": "x", "reply": ["no"]})
    check("a task's box: a reply that isn't an object is refused", code, 400)
finally:
    ui.terminate()
    ui.wait(5)

if fails:
    print(f"{fails} check(s) failed")
    sys.exit(1)
print("reply ok")
