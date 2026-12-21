#!/usr/bin/env python3
"""#312: Varys's reply as it is written. A Claude Code `MessageDisplay` hook (godfather-live-hook) appends each batch of
newly finished lines to a live file; the chat adapter's live() joins them; the stream sends them as a "live" event.

  the hook         appends {mid, idx, final, delta, at}, mode 600, in a folder only this user can open; prints nothing; starts a
                   new file at 1 MB; does nothing with CHAT_LIVE=off; never fails the session (bad input, no folder)
  live()           the pieces of the latest message joined in idx order (also when they arrive out of order), nothing past a
                   missing piece, masked, `final` only when complete; a new file (rotation) loses nothing that matters; nothing
                   when it is old, when the file is missing, or with CHAT_LIVE=off
  the stream       a "live" event with everything so far (a reconnect catches up by itself; a new connection gets the current
                   reply at once), at most 5 a second; "line" still comes when the finished block lands
  settings         Varys's own session settings carry the hook (async); a task's never do
Run: tests/sandbox.sh python3 tests/test_chat_live.py (tests/run-unit.sh runs it in a sandbox)."""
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
import urllib.request
from pathlib import Path

T = Path(tempfile.mkdtemp())
RUN = T / "run"
RUN.mkdir()
s = socket.socket()
s.bind(("127.0.0.1", 0))
PORT = s.getsockname()[1]
s.close()
os.environ.update(OPQ_DB=f"{T}/q.db", OPQ_STATE=f"{T}/state", OPQ_CONFIG=f"{T}/config", OPQ_DATA=str(T), OPQ_NO_KICK="1", OPQ_NO_PUSH="1",
                  XDG_RUNTIME_DIR=str(RUN))
for k in ("OPQ_ROLE", "OPQ_TASK", "OPQ_SESSION", "OPQ_UNATTENDED"):
    os.environ.pop(k, None)
GF = T / "godfather"
GF.mkdir()
BASE = f"ACCOUNTS=main={T}/main\nGODFATHER_ACCOUNT=main\nUI_PORT={PORT}\nPRESET=engineer\n"


def setcfg(extra=""):
    Path(f"{T}/config").write_text(BASE + extra)


setcfg()
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))
import opq  # noqa: E402
import opq_chat  # noqa: E402

HOOK = HERE.parent / "godfather-live-hook"
LIVE = RUN / "godfather" / "live.jsonl"
fails = 0


def check(name, ok, detail=None):
    global fails
    if ok:
        print(f"ok   {name}")
    else:
        fails += 1
        print(f"FAIL {name}: {detail!r}")


def hook(delta, mid="m1", idx=0, final=False, raw=None, env=None):
    payload = raw if raw is not None else json.dumps({"hook_event_name": "MessageDisplay", "session_id": "s", "turn_id": "t",
                                                     "message_id": mid, "index": idx, "final": final, "delta": delta})
    return subprocess.run([sys.executable, str(HOOK)], input=payload, capture_output=True, text=True, env={**os.environ, **(env or {})})


# ── the hook ──
r = hook("Soft drums on the roof,\n\n", idx=0)
check("the hook prints nothing and exits 0 (the terminal doesn't change)", r.returncode == 0 and r.stdout == "" and r.stderr == "", (r.stdout, r.stderr))
rows = [json.loads(x) for x in LIVE.read_text().splitlines()]
check("… and appends {mid, idx, final, delta, at}", len(rows) == 1 and rows[0]["mid"] == "m1" and rows[0]["idx"] == 0 and rows[0]["final"] is False
      and rows[0]["delta"] == "Soft drums on the roof,\n\n" and abs(rows[0]["at"] - time.time()) < 10, rows)
check("… the file is mode 600, in a folder only this user opens", oct(LIVE.stat().st_mode & 0o777) == "0o600"
      and oct(LIVE.parent.stat().st_mode & 0o777) == "0o700", (oct(LIVE.stat().st_mode), oct(LIVE.parent.stat().st_mode)))
check("the file is where the adapter looks for it", Path(opq_chat.live_path()) == LIVE, opq_chat.live_path())
before = LIVE.read_text()
for bad in ("", "not json", "[]", json.dumps({"message_id": "m1"}), json.dumps({"delta": "x"})):
    hook(None, raw=bad)
check("bad input is ignored without a sound", LIVE.read_text() == before)
r = hook("x", env={"XDG_RUNTIME_DIR": "/proc/none"})
check("no place to write: still silent and exit 0", r.returncode == 0 and r.stdout == "" and r.stderr == "", (r.returncode, r.stderr))
setcfg("CHAT_LIVE=off\n")
hook("shh", mid="m9")
check("CHAT_LIVE=off: the hook writes nothing", "m9" not in LIVE.read_text())
setcfg("# CHAT_LIVE=off\n")
hook("back on", mid="m9")
check("… a commented-out line is not off", "m9" in LIVE.read_text())
LIVE.write_text("x" * 1100000 + "\n")
hook("after the rotation", mid="m10")
check("a file past 1 MB is started again (the old one kept once)", LIVE.stat().st_size < 1000 and Path(str(LIVE) + ".1").exists(), LIVE.stat().st_size)
LIVE.unlink()
Path(str(LIVE) + ".1").unlink()

# ── live() ──
ad = opq_chat.adapter()
check("live is part of the adapter's contract", "live" in opq_chat.METHODS and callable(ad.live))
check("live(): None with no file", ad.live() is None)
hook("Three things.\n", mid="a1", idx=0)
l1 = ad.live()
check("live(): the reply so far, not final", l1 and l1["mid"] == "a1" and l1["text"] == "Three things.\n" and l1["final"] is False, l1)
hook("First, the CDN move.\nSecond, the exam fix.\n", mid="a1", idx=1)
l2 = ad.live()
check("… grows as pieces come", l2["text"] == "Three things.\nFirst, the CDN move.\nSecond, the exam fix.\n" and not l2["final"], l2)
hook("Third: nothing else.", mid="a1", idx=3, final=True)  # piece 2 is late
l3 = ad.live()
check("a piece that arrives before the one before it waits for it (no words in the wrong place)",
      l3["text"] == l2["text"] and l3["final"] is False, l3)
hook("Then the deploy.\n", mid="a1", idx=2)
l4 = ad.live()
check("… and all of it, in order, once that one is in; final now", l4["text"] == "Three things.\nFirst, the CDN move.\nSecond, the exam fix.\n"
      "Then the deploy.\nThird: nothing else." and l4["final"] is True, l4)
hook("A second reply.\n", mid="a2", idx=0)
check("a newer message takes over", ad.live()["mid"] == "a2" and ad.live()["text"] == "A second reply.\n")
hook("The key is OPENAI_API_KEY=sk-proj-abcdefghijklmnop1234 and Bearer abcdefghijklmnopqrstuv.\n", mid="a3", idx=0)
lt = ad.live()["text"]
check("the text is masked before it leaves", "abcdefghijklmnop1234" not in lt and "•••" in lt, lt)
check("a repeated piece (the same idx twice) is not doubled", (hook("again\n", mid="a4", idx=0), hook("again\n", mid="a4", idx=0), ad.live()["text"])[2] == "again\n")
check("old text is not 'being written' any more", opq_chat.live_read(now=time.time() + opq_chat.LIVE_FRESH + 5) is None)
LIVE.write_text("")
check("an empty file: None", ad.live() is None)
hook("kept", mid="b1", idx=0)
Path(str(LIVE) + ".1").write_text("junk\n")
LIVE.write_text('{"mid":"cut')  # a torn line
check("a torn line is skipped, not fatal", ad.live() is None)
LIVE.unlink()
hook("new file", mid="b2", idx=0)
check("a new file (after a rotation): the reply is there", ad.live()["text"] == "new file")
big = "y" * 300000
LIVE.write_text(json.dumps({"mid": "old", "idx": 0, "final": True, "delta": big, "at": time.time()}) + "\n")
hook("tail", mid="b3", idx=0)
check("a big file: the end is read, the cut first line dropped", ad.live()["mid"] == "b3", ad.live())
setcfg("CHAT_LIVE=off\n")
check("CHAT_LIVE=off: live() is None", opq_chat.adapter().live() is None)
setcfg()
check("live_on() reads the setting (default on)", opq_chat.live_on({}) is True and opq_chat.live_on({"CHAT_LIVE": "off"}) is False)

# ── the stream ──
LIVE.unlink()
tx_dir = T / "main/projects" / "".join(c if c.isalnum() else "-" for c in str(GF))
tx_dir.mkdir(parents=True)
(T / "main/sessions").mkdir(parents=True)
subprocess.run(["tmux", "new-session", "-d", "-s", "varys", "-x", "120", "-y", "30", "cat -v"], check=True)
try:
    pane = subprocess.run(["tmux", "list-panes", "-t", "=varys", "-F", "#{pane_pid}"], capture_output=True, text=True).stdout.strip()
    (T / "main/sessions" / f"{pane}.json").write_text(json.dumps({"pid": int(pane), "sessionId": "S1", "cwd": str(GF), "status": "busy"}))
    (tx_dir / "S1.jsonl").write_text("")
    hook("Already writing.\n", mid="c1", idx=0)
    ui = subprocess.Popen([sys.executable, str(HERE.parent / "godfather-ui")], env={**os.environ, "OPQ_STREAM_SECONDS": "20"},
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(80):
            try:
                urllib.request.urlopen(f"http://localhost:{PORT}/api/health", timeout=2)
                break
            except OSError:
                time.sleep(0.25)
        events: list = []

        def read(into, stop_after):
            with urllib.request.urlopen(urllib.request.Request(f"http://localhost:{PORT}/api/chat/stream"), timeout=30) as r:
                ev = {}
                for raw in r:
                    line = raw.decode().rstrip("\n")
                    if line.startswith("event: "):
                        ev["event"] = line[7:]
                    elif line.startswith("data: "):
                        ev["data"] = json.loads(line[6:])
                    elif line == "" and ev:
                        into.append((time.time(), ev))
                        ev = {}
                        if sum(e["event"] == "live" for _, e in into) >= stop_after:
                            return
        th = threading.Thread(target=read, args=(events, 9), daemon=True)
        th.start()
        time.sleep(1.2)
        lives = [e for _, e in events if e["event"] == "live"]
        check("a new connection gets the reply being written at once", lives and lives[0]["data"] == {"mid": "c1", "text": "Already writing.\n", "final": False}, events[:3])
        for i, t in enumerate(["First line.\n", "Second line.\n", "Third line.\n", "Fourth line.\n"], start=1):
            hook(t, mid="c1", idx=i)
            time.sleep(0.05)  # four pieces in 0.2 s: not more than 5 events a second
        time.sleep(0.6)
        hook("Last bit.", mid="c1", idx=5, final=True)
        time.sleep(0.6)
        lives = [(at, e) for at, e in events if e["event"] == "live"]
        texts = [e["data"]["text"] for _, e in lives]
        check("each event carries everything so far", all(texts[i + 1].startswith(texts[i]) for i in range(len(texts) - 1)) and texts[-1].endswith("Last bit."), texts)
        check("… the last one final", lives[-1][1]["data"]["final"] is True and lives[-1][1]["data"]["mid"] == "c1")
        gaps = [lives[i + 1][0] - lives[i][0] for i in range(len(lives) - 1)]
        check("at most 5 a second", all(g >= 0.19 for g in gaps), gaps)
        check("… and not a flood: fewer events than pieces sent", len(lives) <= 6, len(lives))
        # a reconnect: it is sent again in full, so a page that missed some catches up by itself
        again: list = []
        th2 = threading.Thread(target=read, args=(again, 1), daemon=True)
        th2.start()
        th2.join(5)
        got = [e for _, e in again if e["event"] == "live"]
        check("a reconnect gets the whole reply again", got and got[0]["data"]["text"].endswith("Last bit.") and got[0]["data"]["final"], again)
        # the finished block still comes as a line
        row = {"type": "assistant", "uuid": "u-c1", "timestamp": "2026-11-27T10:00:00.000Z", "cwd": str(GF), "sessionId": "S1",
               "message": {"role": "assistant", "content": [{"type": "text", "text": "Already writing.\nFirst line."}]}}
        with open(tx_dir / "S1.jsonl", "a") as f:
            f.write(json.dumps(row) + "\n")
        time.sleep(1.2)
    finally:
        ui.terminate()
        ui.wait(5)
    # with CHAT_LIVE=off the stream sends no live event
    setcfg("CHAT_LIVE=off\n")
    LIVE.write_text(json.dumps({"mid": "d1", "idx": 0, "final": False, "delta": "not sent", "at": time.time()}) + "\n")
    ui = subprocess.Popen([sys.executable, str(HERE.parent / "godfather-ui")], env={**os.environ, "OPQ_STREAM_SECONDS": "3"},
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(80):
            try:
                urllib.request.urlopen(f"http://localhost:{PORT}/api/health", timeout=2)
                break
            except OSError:
                time.sleep(0.25)
        body = urllib.request.urlopen(f"http://localhost:{PORT}/api/chat/stream", timeout=10).read().decode()
        check("CHAT_LIVE=off: the stream sends no live event, and the rest as before", "event: live" not in body and "event: hello" in body, body[:200])
    finally:
        ui.terminate()
        ui.wait(5)
finally:
    subprocess.run(["tmux", "kill-session", "-t", "=varys"], capture_output=True)

# ── the settings ──
sys.argv = ["godfather_setup.py"]
src = (HERE.parent / "godfather_setup.py").read_text()
check("Varys's own settings carry the hook, async", '"MessageDisplay"' in src and '"async": True' in src and "godfather-live-hook" in src)
wk = src[src.index("json.dump({\"hooks\": {\"PreToolUse\""):][:400]
check("… a task's (worker) settings never do", "MessageDisplay" not in wk, wk)

print(f"{fails} failure(s)" if fails else "chat live ok")
sys.exit(1 if fails else 0)
