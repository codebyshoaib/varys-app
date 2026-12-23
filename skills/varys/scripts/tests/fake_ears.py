#!/usr/bin/env python3
"""fake_ears.py — a stand-in for the listening session's Claude Code (#36, opq_dictate): draws the screens Claude Code
2.1.357 drew in a terminal of 200 columns (recorded 23 Dec) and takes the same keys. No mic, no network.

  OPQ_EARS_CMD="python3 fake_ears.py <control dir>"

<control dir>/say.json, read when a recording starts (then removed): {"live": ["Move", "Move the task"], one every "step" s
(0.15); "final": "…" (default: the last of live); "after": 0.2 s of "Transcribing…"; "note": what it prints instead of
words; "ends": it stops by itself after the last live words; "deaf": Space does nothing; "stuck": Escape doesn't stop it}.
<control dir>/mic holds this process's id while it records (tests/fake_pactl reads it); keys.log has every key. "trust" in
<control dir>: it asks to trust the folder first, as the real one does.
Three words or more run the settings' UserPromptSubmit hook and come back into the prompt; fewer stay in the prompt."""
import json
import os
import select
import subprocess
import sys
import termios
import time
import tty
from pathlib import Path

CTL = Path(sys.argv[1])
SETTINGS = json.loads(Path(sys.argv[sys.argv.index("--settings") + 1]).read_text())
assert SETTINGS["voice"] == {"enabled": True, "mode": "tap"}, SETTINGS
HOOK = SETTINGS["hooks"]["UserPromptSubmit"][0]["hooks"][0]["command"]
(CTL / "argv.json").write_text(json.dumps(sys.argv[2:]))
RULE = "─" * 200
prompt, note, history, rec, job, t0, stopping = "", "", [], False, {}, 0.0, 0.0
last = None


def draw():
    global last
    above = "● REC · tap to send" if rec and not stopping else "Transcribing…" if stopping else note
    cur = "▅" if rec and not stopping else ""
    text = prompt or ("" if rec or history or note else 'Try "write a test for <filepath>"')
    s = "\r\n".join(["", " ▐▛███▛█   Claude Code v2.1.357", "  ✉ You've got mail", "", *history, "", above.rjust(198), RULE,
                     "❯ " + text + cur, RULE, "  ⏵⏵ auto mode on (shift+tab to cycle)"])
    if s != last:
        last = s
        sys.stdout.write("\x1b[2J\x1b[H" + s)
        sys.stdout.flush()


def mic(on: bool):
    if on:
        (CTL / "mic").write_text(str(os.getpid()))
    else:
        (CTL / "mic").unlink(missing_ok=True)


def trust():
    at = 0
    while True:
        rows = [("❯ " if i == at else "  ") + w for i, w in enumerate(("No, exit", "Yes, I trust this folder"))]
        sys.stdout.write("\x1b[2J\x1b[H" + "\r\n".join([RULE, " Trust this folder?", "", *(" " + r for r in rows), "", " enter to confirm · esc to cancel"]))
        sys.stdout.flush()
        k = os.read(0, 16)
        if k == b"\r":
            if at == 0:
                sys.exit(1)
            return
        if k in (b"\x1b[B", b"\x1bOB"):
            at = 1


fd = sys.stdin.fileno()
old = termios.tcgetattr(fd)
tty.setraw(fd)
try:
    if (CTL / "trust").exists():
        trust()
        (CTL / "trust").unlink()
    while True:
        draw()
        if select.select([fd], [], [], 0.03)[0]:
            for k in os.read(fd, 64).decode("utf-8", "replace"):
                with open(CTL / "keys.log", "a") as f:
                    f.write(json.dumps([round(time.time(), 2), k]) + "\n")
                if k == " " and rec and not stopping:
                    stopping = time.time()
                elif k == " " and not rec and not prompt:
                    f = CTL / "say.json"
                    job = json.loads(f.read_text()) if f.exists() else {}
                    f.unlink(missing_ok=True)
                    if not job.get("deaf"):
                        rec, t0, stopping, note = True, time.time(), 0.0, ""
                        mic(True)
                elif k == "\x1b":
                    if rec and not job.get("stuck"):
                        rec, stopping, prompt = False, 0.0, ""
                        mic(False)
                elif k == "\x15":
                    prompt = ""
                elif not rec:
                    prompt += k
        if not rec:
            continue
        live = job.get("live") or []
        n = int((time.time() - t0) / job.get("step", 0.15))
        if not stopping:
            prompt = live[min(n, len(live)) - 1] if n and live else ""
            if job.get("ends") and n > len(live) + 1:
                stopping = time.time()
        elif time.time() - stopping > job.get("after", 0.2):
            rec, stopping = False, 0.0
            mic(False)
            note = job.get("note") or ""
            prompt = job.get("final", prompt)
            if not prompt and not note:
                note = "No audio detected from microphone. Check that the correct input device is selected."
            if len(prompt.split()) >= 3 and not job.get("ends"):
                r = subprocess.run(HOOK, shell=True, input=json.dumps({"hook_event_name": "UserPromptSubmit", "prompt": prompt}), capture_output=True, text=True)
                assert json.loads(r.stdout)["decision"] == "block", r
                history = ["∷ UserPromptSubmit operation blocked by hook:", "  heard", "  Original prompt: " + prompt]
finally:
    termios.tcsetattr(fd, termios.TCSADRAIN, old)
