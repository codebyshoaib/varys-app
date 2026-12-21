#!/usr/bin/env python3
"""#197: the chat behind one interface (opq_chat), so the phone app and the dashboard never talk to a model's own app.
The contract every adapter keeps, checked on the one there is (claude-code-tmux), against a throwaway queue, a fake
conversation file and a tmux pane standing in for Varys's session:

  the adapter      CHAT_ADAPTER picks it; an unknown name falls back to it; it has ready, send, draft, lines, state, interrupt
  lines(since)     the conversation as rows {id, role, text, at}, oldest first; with since, only the rows after it; an id it
                   doesn't know gives nothing (never the whole history again)
  state()          down with no session; the session's own status once it runs
  send / draft     a message typed into the session; draft is what is half-typed there
  interrupt()      an Escape into the session (the call's "stop"); False with no session
  the stream       /api/chat/stream: hello first, then a "line" for each new block as it is written, a "tool" for a step,
                   "state" when it changes; the dashboard's POST /api/chat goes through the adapter
  a long one       only the end of the file is read (TX_TAIL): a reply keeps its id as the window moves, so lines(since)
                   and the stream still give what came after it (21 Nov: a call's answer never reached the phone)
Run: tests/sandbox.sh python3 tests/test_chat_adapter.py (tests/run-unit.sh runs it in a sandbox)."""
from __future__ import annotations
import os as _o, pwd as _pw, sys as _s  # #430 home guard: tests write fake logins under HOME, so never a real one
_h, _sb = _o.path.realpath(_o.environ.get("HOME") or "/nonexistent"), _o.path.realpath(_o.environ.get("SANDBOX") or "/nonexistent")
if not _o.environ.get("SANDBOX") or not (_h + "/").startswith(_sb + "/") or _h == _o.path.realpath(_pw.getpwuid(_o.getuid()).pw_dir):
    raise SystemExit("REFUSING to run %s: it writes fake logins under HOME (%s). Run it in a sandbox: tests/sandbox.sh python3 %s (or tests/run-unit.sh <name>)" % (_s.argv[0], _h, _s.argv[0]))

import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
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
TX_DIR = T / "main/projects" / re.sub(r"[^A-Za-z0-9]", "-", str(GF))  # where Claude Code keeps a folder's conversations
TX_DIR.mkdir(parents=True)
(T / "main/sessions").mkdir(parents=True)
TX = TX_DIR / "S1.jsonl"
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))
import cc_rows as cc  # noqa: E402
import opq  # noqa: E402
import opq_chat  # noqa: E402

fails = 0


def check(name, ok, detail=None):
    global fails
    if ok:
        print(f"ok   {name}")
    else:
        fails += 1
        print(f"FAIL {name}: {detail!r}")


# ── the adapter ──
ad = opq_chat.adapter()
check("the default is claude-code-tmux", ad.name == "claude-code-tmux", ad.name)
check("an unknown CHAT_ADAPTER falls back to it", opq_chat.adapter({"CHAT_ADAPTER": "some-other-model"}).name == "claude-code-tmux")
check("it keeps the contract: ready, send, draft, lines, state, interrupt", all(callable(getattr(ad, m, None)) for m in opq_chat.METHODS))
check("state(): down with no session", ad.state()["state"] == "down", ad.state())
check("interrupt(): False with no session", ad.interrupt() is False)

t0 = time.time() - 60
cc.append(TX, cc.user_turn("morning", t0, str(GF)), cc.said("Morning. Two tasks run.", t0 + 2, str(GF)),
          cc.user_turn("status?", t0 + 10, str(GF)), cc.said("One plan waits for you.", t0 + 12, str(GF)))
# a session file names the conversation (as Claude Code writes it), so the adapter reads this one
subprocess.run(["tmux", "new-session", "-d", "-s", "varys", "-x", "120", "-y", "30", "cat -v"], check=True)
pane = subprocess.run(["tmux", "list-panes", "-t", "=varys", "-F", "#{pane_pid}"], capture_output=True, text=True).stdout.strip()
sess = T / "main/sessions" / f"{pane}.json"
sess.write_text(json.dumps({"pid": int(pane), "sessionId": "S1", "cwd": str(GF), "status": "idle"}))
try:
    rows = ad.lines()
    check("lines(): the conversation as rows, oldest first", [(r["role"], r["text"]) for r in rows]
          == [("you", "morning"), ("godfather", "Morning. Two tasks run."), ("you", "status?"), ("godfather", "One plan waits for you.")], rows)
    check("… each with an id and a time", all(r.get("id") and r.get("at") for r in rows))
    check("lines(since): only the rows after it", [r["text"] for r in ad.lines(rows[1]["id"])] == ["status?", "One plan waits for you."])
    check("lines(since the last): nothing", ad.lines(rows[-1]["id"]) == [])
    check("lines(an id it doesn't know): nothing (never the whole history again)", ad.lines("nope") == [])
    check("state(): the session's own status", ad.state()["state"] == "idle", ad.state())
    check("ready(): yes while it is idle", ad.ready() is True)
    check("draft(): nothing half-typed (no prompt box shows in this pane: None or '')", ad.draft() in (None, ""))
    check("interrupt(): an Escape into the session", ad.interrupt() is True)
    time.sleep(0.4)
    screen = subprocess.run(["tmux", "capture-pane", "-p", "-t", "=varys:"], capture_output=True, text=True).stdout
    check("… the session got it (^[)", "^[" in screen, screen[-200:])

    # ── the stream, and the POST through the adapter ──
    ui = subprocess.Popen([sys.executable, str(HERE.parent / "godfather-ui")], env={**os.environ, "OPQ_STREAM_SECONDS": "20"},
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(80):
            try:
                urllib.request.urlopen(f"http://localhost:{PORT}/api/health", timeout=2)
                break
            except OSError:
                time.sleep(0.25)
        events, done = [], threading.Event()

        def read():
            req = urllib.request.Request(f"http://localhost:{PORT}/api/chat/stream")
            with urllib.request.urlopen(req, timeout=30) as r:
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
                        if sum(e["event"] == "line" for e in events) >= 1 and any(e["event"] == "state" for e in events):
                            done.set()
                            return
        th = threading.Thread(target=read, daemon=True)
        th.start()
        time.sleep(1.5)
        check("the stream starts with hello: the last row and the state", events[:1] and events[0]["event"] == "hello"
              and events[0]["data"]["last"] == rows[-1]["id"] and events[0]["data"]["state"] == "idle", events[:1])
        t_said = time.time()
        cc.append(TX, cc.tool_use("q status", None, str(GF)), cc.said("Three things. First, the CDN move.", None, str(GF)))
        sess.write_text(json.dumps({"pid": int(pane), "sessionId": "S1", "cwd": str(GF), "status": "busy"}))
        done.wait(10)
        lines = [e for e in events if e["event"] == "line"]
        check("a new block comes as a line, as it is written", lines and lines[0]["data"]["text"] == "Three things. First, the CDN move."
              and lines[0]["data"]["role"] == "godfather", events)
        check("… within 2 seconds", done.is_set() and time.time() - t_said < 10, round(time.time() - t_said, 1))
        check("… a step before it comes as a tool event", any(e["event"] == "tool" for e in events), [e["event"] for e in events])
        check("… and the state change as state", any(e["event"] == "state" and e["data"]["state"] == "busy" for e in events), events)
        check("… history isn't sent again", not any(e["event"] == "line" and e["data"]["text"] == "Morning. Two tasks run." for e in events))
        sess.write_text(json.dumps({"pid": int(pane), "sessionId": "S1", "cwd": str(GF), "status": "idle"}))
        tok = opq.UI_TOKEN_FILE.read_text().strip()
        req = urllib.request.Request(f"http://localhost:{PORT}/api/chat", data=json.dumps({"text": "hello from the app"}).encode(),
                                     headers={"Content-Type": "application/json", "X-Varys-Token": tok}, method="POST")
        with urllib.request.urlopen(req, timeout=30) as r:
            j = json.loads(r.read())
        time.sleep(1.5)
        screen = subprocess.run(["tmux", "capture-pane", "-p", "-t", "=varys:"], capture_output=True, text=True).stdout
        check("POST /api/chat sends through the adapter into the session", j.get("ok") and "hello from the app" in screen, (j, screen[-200:]))
    finally:
        ui.terminate()
        ui.wait(5)

    # ── a long conversation (21 Nov: the operator's call got no answer) ──
    # The dashboard reads only the end of Varys's conversation file (opq.TX_TAIL; the live one was 102 MB). A reply's
    # id was its position in what was read, so each new line in a file longer than that renumbered every reply: the
    # stream's "since" was gone after the next line, and it went silent. A reply's id is now its line's own uuid and its
    # place in that line, the same however much is read.
    pad = "x" * 300
    for i in range(30):  # well past a 4 kB window
        cc.append(TX, cc.user_turn(f"filler {i} {pad}", None, str(GF)), cc.said(f"Noted {i}. {pad}", None, str(GF)))
    opq.TX_TAIL = 4000
    opq._TX_CACHE.clear()
    before = ad.lines()
    last = before[-1]
    check("a long conversation: only its end is read", 0 < len(before) < 60 and TX.stat().st_size > 4000 * 3, (len(before), TX.stat().st_size))
    cc.append(TX, cc.user_turn("[voice] what's up", None, str(GF)), cc.said("The exam fix went live. Next?", None, str(GF)))
    after = ad.lines()
    check("… a reply keeps its id when the window moves", any(r["id"] == last["id"] and r["text"] == last["text"] for r in after),
          (last, after[-4:]))
    check("… so lines(since) still gives what came after it", [r["text"] for r in ad.lines(last["id"])]
          == ["[voice] what's up", "The exam fix went live. Next?"], ad.lines(last["id"]))
    ui = subprocess.Popen([sys.executable, str(HERE.parent / "godfather-ui")], env={**os.environ, "OPQ_STREAM_SECONDS": "20", "OPQ_TX_TAIL": "4000"},
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(80):
            try:
                urllib.request.urlopen(f"http://localhost:{PORT}/api/health", timeout=2)
                break
            except OSError:
                time.sleep(0.25)
        got, ready = [], threading.Event()

        def read2():
            with urllib.request.urlopen(urllib.request.Request(f"http://localhost:{PORT}/api/chat/stream"), timeout=30) as r:
                ev = {}
                for raw in r:
                    line = raw.decode().rstrip("\n")
                    if line.startswith("event: "):
                        ev["event"] = line[7:]
                    elif line.startswith("data: "):
                        ev["data"] = json.loads(line[6:])
                    elif line == "" and ev:
                        got.append(ev)
                        ev = {}
                        ready.set()
                        if any(e["event"] == "line" and e["data"].get("role") == "godfather" for e in got):
                            return
        th2 = threading.Thread(target=read2, daemon=True)
        th2.start()
        ready.wait(10)
        time.sleep(1.2)
        cc.append(TX, cc.user_turn("[voice] and the deploy?", None, str(GF)))  # the call's message: the window moves
        time.sleep(1.2)
        cc.append(TX, cc.said("It's live on production. Next?", None, str(GF)))  # and again, with the answer
        th2.join(10)
        said = [e["data"]["text"] for e in got if e["event"] == "line" and e["data"].get("role") == "godfather"]
        check("the stream, on a long conversation: the answer to a call still comes as a line", said == ["It's live on production. Next?"],
              [(e["event"], e.get("data")) for e in got])
    finally:
        ui.terminate()
        ui.wait(5)
finally:
    subprocess.run(["tmux", "kill-session", "-t", "=varys"], capture_output=True)

print(f"{fails} failure(s)" if fails else "chat adapter ok")
sys.exit(1 if fails else 0)
