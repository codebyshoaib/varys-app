#!/usr/bin/env python3
"""fake_godfather.py — a stand-in for Varys's Claude session, for chat_send_ui.mjs (#65). Runs in a tmux pane:
takes what the dashboard types into it (a bracketed paste, then Enter, as opq.type_into sends it) and appends to its
transcript the rows Claude Code 2.1.319 would write (cc_rows.py), the way the test asked for that message.

  python3 fake_godfather.py <transcript.jsonl> <control dir> <cwd>

What to do with a message is in <control dir>/jobs/<sha1 of its text, whitespace squashed>.json, written by the test
before it sends it: a list, one job each time that text arrives (a resend arrives twice), oldest first:
  {"do": "turn"}  read as a new turn (enqueue, dequeue, a user row)
  {"do": "mid"}   read in the middle of a turn (enqueue; the step ends; remove; a queued_command row)
  {"do": "none"}  never shows (the session was in a menu, say)
plus "wrap": true (Claude Code wraps it in <pasted_content> tags), "hold": true (it stays queued until
<control dir>/release appears), "tools": N (N steps after it), "reply": "…" (what Varys says back).
No file, or an empty list, means "turn". Keyed by text, not order: a message the dashboard held in its outbox and
sent later still gets its own job. Every message received is logged to <control dir>/got.jsonl; so is an Escape on its own (an interrupt, #197)."""
import hashlib
import json
import os
import re
import queue
import sys
import termios
import threading
import time
import tty
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import cc_rows as cc  # noqa: E402

TX, CTL, CWD = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
START, END = b"\x1b[200~", b"\x1b[201~"
jobs: queue.Queue = queue.Queue()


def job_for(text: str) -> dict:
    f = CTL / "jobs" / (hashlib.sha1(re.sub(r"\s+", " ", text).strip().encode()).hexdigest() + ".json")
    try:
        todo = json.loads(f.read_text())
    except (OSError, ValueError):
        todo = []
    job = todo.pop(0) if todo else {"do": "turn"}
    if todo or f.exists():
        f.write_text(json.dumps(todo))
    return job


def work():
    while True:
        text, sent = jobs.get()
        job = job_for(text)
        content = cc.wrap(text) if job.get("wrap") else text
        do = job.get("do", "turn")
        if do != "none":
            cc.append(TX, cc.queue_op("enqueue", content, sent + 0.15))
            if job.get("hold"):
                rel = CTL / "release"
                while not rel.exists():
                    time.sleep(0.1)
                rel.unlink()
            rows = ([cc.tool_result("ok", None, CWD), cc.queue_op("remove", content), cc.queued_command(content, sent, CWD)] if do == "mid"
                    else [cc.queue_op("dequeue"), cc.user_turn(content, sent, CWD)])
            for i in range(int(job.get("tools") or 0)):
                rows += [cc.tool_use(f"q status --step {i + 1}", None, CWD), cc.tool_result("ok", None, CWD)]
            if job.get("reply"):
                rows.append(cc.said(job["reply"], None, CWD))
            cc.append(TX, *rows)  # in one write: the steps after it land together
        with open(CTL / "got.jsonl", "a") as g:  # after its rows: the test reads "got it" as "done with it"
            g.write(json.dumps({"text": text, "job": job, "at": cc.iso(sent)}) + "\n")


def take(data: bytes):
    """(the message, the rest) once Enter was pressed outside a paste, else None."""
    out, i = b"", 0
    while i < len(data):
        if data.startswith(START, i):
            j = data.find(END, i)
            if j < 0:
                return None
            out += data[i + len(START):j].replace(b"\r\n", b"\n").replace(b"\r", b"\n")
            i = j + len(END)
            continue
        if data[i:i + 1] == b"\r":
            return out, data[i + 1:]
        out += data[i:i + 1]
        i += 1
    return None


def main():
    threading.Thread(target=work, daemon=True).start()
    fd = sys.stdin.fileno()
    old = termios.tcgetattr(fd)
    tty.setraw(fd)
    os.write(sys.stdout.fileno(), b"\x1b[?2004h fake Varys: waiting for messages\r\n")  # bracketed paste, as Claude Code asks for
    data = b""
    try:
        while True:
            chunk = os.read(fd, 65536)
            if not chunk:
                break
            if chunk == b"\x1b":  # Escape alone: Claude Code stops its turn (#197's "stop"); logged, never part of a message
                with open(CTL / "got.jsonl", "a") as g:
                    g.write(json.dumps({"text": None, "interrupt": True, "at": cc.iso()}) + "\n")
                continue
            data += chunk
            while (got := take(data)) is not None:
                msg, data = got
                text = msg.decode("utf-8", "replace").strip()
                if text:
                    jobs.put((text, time.time()))
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old)


if __name__ == "__main__":
    main()
