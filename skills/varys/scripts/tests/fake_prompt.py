#!/usr/bin/env python3
"""A stand-in for a Claude Code prompt in a terminal pane, with the keys the real one takes (2.1.357, #43): Up and Down move
the marker and wrap at the ends, Enter takes the marked option, Escape cancels, and a digit does nothing.

  fake_prompt.py <spec.json> <log>
spec: {"prompts": [{"head": "…", "question": "…", "options": ["No", "Yes"], "at": 0, "numbered": false, "digits": false, "deaf": 0}],
       "session": <a sessions/<pid>.json to keep "waiting" / "idle" in>, "tx": <the conversation file>, "stubborn": false,
       "trap": true (a prompt box first; the first prompt comes up as soon as something is typed into it)}
Each answer is a line in the log: "<prompt index> <the option's words>". A prompt may carry "id" (its tool call): the answer
writes that call's result to the conversation file. "No" ends the lot, as the real one does. After the last prompt an
empty prompt box is drawn, and what is typed there and sent is logged as "typed: …"."""
import json
import os
import re
import sys
import termios
import time
import tty

spec, LOG = json.load(open(sys.argv[1])), sys.argv[2]
NAME = spec.get("name", "q9-test")
W = 100


def log(s):
    with open(LOG, "a") as f:
        f.write(s + "\n")


def status(st):
    if spec.get("session"):
        rec = {"pid": os.getpid(), "sessionId": spec.get("sid", "S9"), "cwd": spec.get("cwd", "/srv/proj"), "status": st,
               "statusUpdatedAt": int(time.time() * 1000), **({"waitingFor": "permission prompt"} if st == "waiting" else {})}
        tmp = spec["session"].replace("PID", str(os.getpid()))
        open(tmp + ".t", "w").write(json.dumps(rec))
        os.replace(tmp + ".t", tmp)


def draw(p, at):
    out = ["● Calling pages…", "", "─" * W, *p["head"].split("\n"), "", " " + p["question"]]
    for i, o in enumerate(p["options"]):
        out.append((" ❯ " if i == at else "   ") + (f"{i + 1}. " if p.get("numbered") else "") + o)
    if not p.get("raw"):
        out += ["", " tab to amend · ctrl+x r to report unwanted prompt · esc to cancel", "─" * (W - len(NAME) - 3) + f" {NAME} ─"]
    sys.stdout.write("\x1b[2J\x1b[H" + "\r\n".join(out) + "\r\n")
    sys.stdout.flush()


def box(text=""):
    sys.stdout.write("\x1b[2J\x1b[H● All done.\r\n\r\n" + "─" * W + "\r\n❯ " + text + "\r\n" + "─" * W + "\r\n  ⏵⏵ bypass permissions on\r\n")
    sys.stdout.flush()


def key(fd):
    c = os.read(fd, 4096)
    return c


def done(p, words):
    if p.get("id") and spec.get("tx"):
        with open(spec["tx"], "a") as f:
            f.write(json.dumps({"type": "user", "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": p["id"], "content": words}]}}) + "\n")


fd = sys.stdin.fileno()
old = termios.tcgetattr(fd)
tty.setraw(fd)
try:
    stop, held = False, ""
    if spec.get("trap"):
        status("busy")
        box()
        held = key(fd).decode("utf-8", "replace").replace("\x1b[200~", "").replace("\x1b[201~", "")
    for i, p in enumerate(spec["prompts"]):
        if stop:
            done(p, "not run")
            continue
        status("waiting")
        at, deaf = p.get("at", 0), p.get("deaf", 0)
        draw(p, at)
        while True:
            k = key(fd)
            n = len(p["options"])
            if deaf:  # keys that land while it is still being drawn are lost
                deaf -= 1
                continue
            if k in (b"\x1b[A", b"\x1bOA"):
                at = (at - 1) % n
                draw(p, at)
            elif k in (b"\x1b[B", b"\x1bOB"):
                at = (at + 1) % n
                draw(p, at)
            elif k in (b"\r", b"\n"):
                if spec.get("stubborn"):
                    continue
                log(f"{i} {p['options'][at]}")
                done(p, p["options"][at])
                stop = p["options"][at].startswith("No")
                break
            elif k == b"\x1b":
                log(f"{i} esc")
                done(p, "esc")
                stop = True
                break
            elif p.get("digits") and re.fullmatch(rb"\d", k) and 0 < int(k) <= n:
                log(f"{i} {p['options'][int(k) - 1]}")
                break
            else:
                log(f"{i} key {k!r}")
        time.sleep(spec.get("gap", 0.1))
    status("idle")
    text = held
    box(text)
    while True:
        k = key(fd).decode("utf-8", "replace")
        text += k.replace("\x1b[200~", "").replace("\x1b[201~", "")
        if text.endswith("\r"):
            log("typed: " + text.strip())
            text = ""
        box(text[:60])
finally:
    termios.tcsetattr(fd, termios.TCSADRAIN, old)
