#!/usr/bin/env python3
"""#453: what Varys is doing now, for the chat's live line (opq_activity). The operator, 10 Dec: at the terminal he sees
"Sending Ali a message" while a step runs and it goes when the answer comes; on the dashboard he saw only "Varys is working".

  label        a step in words: a shell command's description, Reading <file>, Searching for <pattern>, an MCP tool with its first
               short argument; secrets masked; never a whole command or a long argument
  current      the open step (a tool_use with no tool_result yet) in the end of a conversation file: label, how long, how many are
               open together; none once its result is in; a new message ends the turn (an interrupted step isn't open for ever);
               a subagent's own steps are not counted
  the payload  /api/chat carries activity while Varys is busy (and not when idle); the terminal's own label wins when the
               screen shows one
Run: tests/sandbox.sh python3 tests/test_activity.py (tests/run-unit.sh runs it in a sandbox)."""
from __future__ import annotations
import os as _o, pwd as _pw, sys as _s  # #430 home guard: tests write fake logins under HOME, so never a real one
_h, _sb = _o.path.realpath(_o.environ.get("HOME") or "/nonexistent"), _o.path.realpath(_o.environ.get("SANDBOX") or "/nonexistent")
if not _o.environ.get("SANDBOX") or not (_h + "/").startswith(_sb + "/") or _h == _o.path.realpath(_pw.getpwuid(_o.getuid()).pw_dir):
    raise SystemExit("REFUSING to run %s: it writes fake logins under HOME (%s). Run it in a sandbox: tests/sandbox.sh python3 %s (or tests/run-unit.sh <name>)" % (_s.argv[0], _h, _s.argv[0]))

import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

T = Path(tempfile.mkdtemp())
GF = T / "godfather"
GF.mkdir()
os.environ.update(OPQ_DB=f"{T}/q.db", OPQ_STATE=f"{T}/state", OPQ_CONFIG=f"{T}/config", OPQ_DATA=str(T), OPQ_NO_KICK="1", OPQ_NO_PUSH="1")
for k in ("OPQ_ROLE", "OPQ_TASK", "OPQ_SESSION", "OPQ_UNATTENDED"):
    os.environ.pop(k, None)
Path(f"{T}/config").write_text(f"ACCOUNTS=main={T}/main\nGODFATHER_ACCOUNT=main\nPRESET=engineer\n")
TX_DIR = T / "main/projects" / re.sub(r"[^A-Za-z0-9]", "-", str(GF))
TX_DIR.mkdir(parents=True)
(T / "main/sessions").mkdir(parents=True)
TX = TX_DIR / "S1.jsonl"
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))
import cc_rows as cc  # noqa: E402
import opq  # noqa: E402
import opq_activity as A  # noqa: E402

fails = 0


def check(name, ok, detail=None):
    global fails
    if ok:
        print(f"ok   {name}")
    else:
        fails += 1
        print(f"FAIL {name}: {detail!r}")


def use(name, inp, at=None, side=False):
    r = cc.tool_use("x", at, str(GF), name=name)
    r["message"]["content"][0]["input"] = inp
    r["isSidechain"] = side
    return r, r["message"]["content"][0]["id"]


def result(tid, at=None):
    r = cc.tool_result("done", at, str(GF))
    r["message"]["content"][0]["tool_use_id"] = tid
    return r


# ── label ──
check("a shell command: its own description", A.label("Bash", {"command": "q status --all", "description": "Check the queue"}) == "Check the queue")
check("… no description: the first line of the command, cut", A.label("Bash", {"command": "x" * 200 + "\nsecond"}).endswith("…") and len(A.label("Bash", {"command": "x" * 200})) <= 70)
check("Read: the file's name, not its path", A.label("Read", {"file_path": "/a/b/c/notes.md"}) == "Reading notes.md")
check("Edit / Write / Grep / Glob", [A.label("Edit", {"file_path": "/a/x.py"}), A.label("Write", {"file_path": "/a/y.py"}), A.label("Grep", {"pattern": "def foo"}), A.label("Glob", {"pattern": "**/*.py"})]
      == ["Editing x.py", "Writing y.py", "Searching for def foo", "Searching for **/*.py"])
check("a page and a web search", [A.label("WebFetch", {"url": "https://example.com/a/b?c=1"}), A.label("WebSearch", {"query": "tmux send-keys"})]
      == ["Fetching example.com", "Searching the web for tmux send-keys"])
check("an agent: its description", A.label("Agent", {"description": "Find the stream code", "prompt": "long…"}) == "Agent: Find the stream code")
check("an MCP tool: the tool and its server, with a short argument", A.label("mcp__chat__send_message", {"channel": "ali", "text": "hello there", "other": 3}) == "Send message (chat): ali", A.label("mcp__chat__send_message", {"channel": "ali"}))
check("a tool we don't know: its name in words", A.label("SomethingNew", {}) == "SomethingNew")
check("an MCP tool with no argument we know: just the tool", A.label("mcp__x__list_things", {}) == "List things (x)")

# ── current ──
t0 = time.time() - 100
check("no file: none", A.current(None) is None and A.current(T / "nope.jsonl") is None)
cc.append(TX, cc.user_turn("check the queue", t0, str(GF)))
check("a turn with no step yet: none", A.current(TX) is None)
r1, id1 = use("Bash", {"command": "q status", "description": "Check the queue"}, t0 + 5)
cc.append(TX, r1)
cur = A.current(TX)
check("a step with no result: it is open, with its label and how long", cur and cur["label"] == "Check the queue" and cur["name"] == "Bash" and cur["n"] == 1 and 90 <= cur["secs"] <= 100, cur)
cc.append(TX, result(id1, t0 + 8))
check("its result comes: none again", A.current(TX) is None)
r2, id2 = use("mcp__chat__send_message", {"channel": "ali", "text": "hi"}, t0 + 10)
r3, id3 = use("Read", {"file_path": "/x/notes.md"}, t0 + 11)
cc.append(TX, r2, r3)
cur = A.current(TX)
check("two steps open together: the newest, and a count", cur and cur["label"] == "Reading notes.md" and cur["n"] == 2, cur)
cc.append(TX, result(id3, t0 + 12))
cur = A.current(TX)
check("one of them done: the other is the one", cur and cur["label"].startswith("Send message") and cur["n"] == 1, cur)
sub, _ = use("Bash", {"command": "ls", "description": "A subagent's step"}, t0 + 13, side=True)
cc.append(TX, sub)
check("a subagent's own step is not counted", A.current(TX)["n"] == 1)
cc.append(TX, cc.user_turn("never mind, stop", t0 + 14, str(GF)))
check("a new message ends the turn: a step an interrupt left open is not running", A.current(TX) is None)
rs, ids = use("Bash", {"command": "echo " + "A" * 5 + " token=sk-ant-api03-" + "B" * 40}, t0 + 15)
cc.append(TX, rs)
check("a secret in a step is masked", "B" * 40 not in A.current(TX)["label"], A.current(TX))
cc.append(TX, result(ids, t0 + 16))

# ── the payload ──
subprocess.run(["tmux", "new-session", "-d", "-s", "varys", "-x", "120", "-y", "30", "cat -v"], check=True)
pane = subprocess.run(["tmux", "list-panes", "-t", "=varys", "-F", "#{pane_pid}"], capture_output=True, text=True).stdout.strip()
sess = T / "main/sessions" / f"{pane}.json"
sess.write_text(json.dumps({"pid": int(pane), "sessionId": "S1", "cwd": str(GF), "status": "busy"}))
try:
    r4, id4 = use("Bash", {"command": "q slack send", "description": "Send the message"}, time.time() - 12)
    cc.append(TX, r4)
    pl = opq.godfather_chat_payload(20)
    a = pl.get("activity")
    check("/api/chat's payload: busy with an open step: its label and seconds", a and a["label"] == "Send the message" and 10 <= a["secs"] <= 20, pl.get("activity"))
    # the terminal's own words win when the screen shows them
    subprocess.run(["tmux", "send-keys", "-t", "=varys:", "-l", "● Sending Ali a message… · 12s\n"], check=True)
    time.sleep(0.5)
    import opq_stuck
    opq_stuck.forget()
    pl = opq.godfather_chat_payload(20)
    check("… the terminal's own label wins when its screen shows one", (pl.get("activity") or {}).get("label") == "Sending Ali a message", pl.get("activity"))
    check("… no 'run in background' hint on the screen: no background button (bg false)", pl["activity"]["bg"] is False, pl["activity"])
    # "Move to background": offered only while the screen offers it; presses Ctrl+B as its hint says
    import opq_chat
    ok, why = opq_chat.adapter().background()
    check("background(): nothing pressed when the screen doesn't offer it", ok is False and "nothing that is running" in why, (ok, why))
    time.sleep(0.3)
    scr = subprocess.run(["tmux", "capture-pane", "-p", "-t", "=varys:"], capture_output=True, text=True).stdout
    check("… and no key reached the session", "^B" not in scr, scr[-200:])
    subprocess.run(["tmux", "send-keys", "-t", "=varys:", "-l", "  (ctrl+b ctrl+b (twice) to run in background)\n"], check=True)
    time.sleep(0.5)
    opq_stuck.forget()
    pl = opq.godfather_chat_payload(20)
    check("the screen offers it (tmux's twice): the activity says bg", pl["activity"]["bg"] is True, pl["activity"])
    check("background_hint: twice in tmux, once elsewhere, none without", opq_stuck.background_hint("x\n(ctrl+b ctrl+b (twice) to run in background)") == 2
          and opq_stuck.background_hint("x\n (ctrl+b to run in background)") == 1 and opq_stuck.background_hint("x\nesc to interrupt") is None)
    ok, why = opq_chat.adapter().background()
    time.sleep(0.4)
    scr = subprocess.run(["tmux", "capture-pane", "-p", "-t", "=varys:"], capture_output=True, text=True).stdout
    check("background(): Ctrl+B pressed twice, as the hint says", ok and scr.count("^B") == 2, (ok, why, scr[-200:]))
    sess.write_text(json.dumps({"pid": int(pane), "sessionId": "S1", "cwd": str(GF), "status": "idle"}))
    pl = opq.godfather_chat_payload(20)
    check("idle: no activity", pl.get("activity") is None, pl.get("activity"))
    cc.append(TX, result(id4))
    sess.write_text(json.dumps({"pid": int(pane), "sessionId": "S1", "cwd": str(GF), "status": "busy"}))
    opq_stuck.forget()
    check("busy with nothing open (thinking): no activity", opq.godfather_chat_payload(20).get("activity") is None)
finally:
    subprocess.run(["tmux", "kill-session", "-t", "=varys"], capture_output=True)

print("FAILED" if fails else "all ok", fails or "")
sys.exit(1 if fails else 0)
