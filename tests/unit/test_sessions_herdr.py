#!/usr/bin/env python3
"""sessions.py on the herdr backend (Varys): the same contract test_sessions.py checks on tmux, in a herdr session of
its own (VARYS_HERDR_SESSION=vtest-<pid>) that is stopped and deleted at the end. Needs herdr installed.
Run: tests/sandbox.sh python3 tests/unit/test_sessions_herdr.py"""
from __future__ import annotations
import os as _o, pwd as _pw, sys as _s  # #430 home guard: tests write fake logins under HOME, so never a real one
_h, _sb = _o.path.realpath(_o.environ.get("HOME") or "/nonexistent"), _o.path.realpath(_o.environ.get("SANDBOX") or "/nonexistent")
if not _o.environ.get("SANDBOX") or not (_h + "/").startswith(_sb + "/") or _h == _o.path.realpath(_pw.getpwuid(_o.getuid()).pw_dir):
    raise SystemExit("REFUSING to run %s: it writes fake logins under HOME (%s). Run it in a sandbox: tests/sandbox.sh python3 %s (or tests/run-unit.sh <name>)" % (_s.argv[0], _h, _s.argv[0]))

import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

if not shutil.which("herdr"):
    print("skip: herdr is not installed")
    sys.exit(0)
ROOT = Path(__file__).resolve().parents[2]
RS = ROOT / "skills/session-tools/scripts"
T = Path(tempfile.mkdtemp(prefix="herdr-test-"))
# a short session name: herdr's socket path (under the sandbox's long HOME) must stay within 108 bytes
os.environ.update(SESSIONS_BACKEND="herdr", VARYS_HERDR_SESSION=f"vt{os.getpid() % 100000}", VARYS_HERDR_STATE=str(T / "state"))
sys.path.insert(0, str(RS))
import sessions  # noqa: E402
import sessions_herdr  # noqa: E402

OK, BAD = [], []


def check(label, cond, detail=""):
    (OK if cond else BAD).append(label)
    print(("ok    " if cond else "FAIL  ") + label + ("" if cond else f"\n      {detail!r}"))


def wait(fn, secs=8.0):
    end = time.time() + secs
    while time.time() < end:
        v = fn()
        if v:
            return v
        time.sleep(0.1)
    return fn()


try:
    check("backend is herdr", sessions.BACKEND == "herdr")
    check("…a missing session reads None, its pid None, alive False",
          (sessions.read("nope"), sessions.pid("nope"), sessions.alive("nope")) == (None, None, False))
    ok = sessions.start("q7-cat", ["cat"], cwd=str(T), size=(100, 20))
    check("start: a list of words", ok and wait(lambda: sessions.alive("q7-cat")), sessions.LAST_ERROR)
    check("…names() and panes() have it", "q7-cat" in sessions.names() and "q7-cat" in sessions.panes())
    check("…and nothing else: the new server's default workspace was closed", sessions.names() == ["q7-cat"], sessions.names())
    check("…its pid is a live process", (sessions.pid("q7-cat") or "").isdigit() and os.path.exists(f"/proc/{sessions.pid('q7-cat')}"))
    check("…created is about now", abs((sessions.created("q7-cat") or 0) - time.time()) < 30, sessions.created("q7-cat"))
    check("…its folder", os.path.realpath(sessions.cwd("q7-cat") or "") == os.path.realpath(str(T)), sessions.cwd("q7-cat"))
    _p = sessions_herdr._pane("q7-cat")
    _r = ((sessions_herdr._json("pane", "get", _p) or {}).get("pane") or {}) if _p else {}
    check("size: a headless pane is wide (the hidden client), not herdr's 80 columns",
          (_r.get("scroll") or {}).get("viewport_rows", 0) >= 45, _r)
    check("…an exact name: q7 is not q7-cat", not sessions.alive("q7") and sessions.read("q7") is None)
    check("start: a duplicate name is refused", not sessions.start("q7-cat", ["cat"]) and "duplicate" in sessions.LAST_ERROR)

    time.sleep(0.5)
    sessions.type("q7-cat", "hello there")
    sessions.keys("q7-cat", "Enter")
    check("type + keys: the line reaches the program (cat echoes it)",
          wait(lambda: (sessions.read("q7-cat") or "").count("hello there") >= 2), sessions.read("q7-cat"))
    sessions.type("q7-cat", "one\ntwo", paste=True)
    sessions.keys("q7-cat", "C-m")
    check("type(paste=True) + C-m: newlines arrive inside one paste", wait(lambda: "two" in (sessions.read("q7-cat") or "")),
          sessions.read("q7-cat"))
    check("keys: tmux names map to herdr's (C-c, Escape)", sessions.keys("q7-cat", "Escape") and sessions.keys("q7-cat", "C-c"))
    check("…C-c ended cat, so the session closed", wait(lambda: not sessions.alive("q7-cat")))

    script = T / "colour.sh"
    script.write_text("printf '\\033[2mdim words\\033[0m\\n'; for i in $(seq 1 60); do echo line$i; done; "
                      "printf 'https://example.com/%0200d\\n' 0; sleep 60\n")
    sessions.start("q8-screen", f"sh {script}")
    wait(lambda: "example.com" in (sessions.read("q8-screen") or ""))
    plain = sessions.read("q8-screen") or ""
    check("read: plain text has no escape codes", "\x1b[" not in plain and "line60" in plain, plain[-200:])
    check("read(colours=True): the escape codes stay", "\x1b[" in (sessions.read("q8-screen", colours=True, history="all") or ""))
    check("read(history=…): lines above the screen too", "line1\n" in (sessions.read("q8-screen", history=100) or "")
          and "line1\n" not in plain)
    check("read(join=True): a wrapped line comes back whole", "0" * 200 in (sessions.read("q8-screen", join=True) or ""))

    os.environ["LEAKY"] = "1"
    sessions.start("q9-env", f"env > {T}/env.txt; sleep 60", env={"HOME": os.environ["HOME"], "PATH": os.environ["PATH"], "MINE": "yes"})
    env = wait(lambda: (T / "env.txt").exists() and (T / "env.txt").read_text())
    check("start(env=…): the session's whole environment", env and "MINE=yes" in env and "LEAKY" not in env
          and "HERDR_ENV" not in env, env)
    sessions.start("q9-inherit", f"env > {T}/env2.txt; sleep 60")
    env2 = wait(lambda: (T / "env2.txt").exists() and (T / "env2.txt").read_text())
    check("start(env=None): the caller's environment, not the herdr server's", env2 and "LEAKY=1" in env2, env2)

    sessions.start("q10-dies", "echo bye; sleep 1; exit 3", keep_on_exit=True)
    check("keep_on_exit: the session stays with its last screen",
          wait(lambda: sessions.exited("q10-dies")) and "bye" in (sessions.read("q10-dies", history="all") or ""))
    sessions.keep_on_exit("q10-dies", False)
    check("…and goes when let go", wait(lambda: not sessions.alive("q10-dies")))
    sessions.start("q11-ends", "true")
    check("without keep_on_exit: gone when its program ends", wait(lambda: not sessions.alive("q11-ends")))

    hist = Path(os.environ.get("HISTFILE") or Path.home() / ".bash_history")
    check("the command never reaches shell history", not hist.exists() or "q9-env" not in hist.read_text(errors="ignore"))
    check("close", sessions.close("q8-screen") and sessions.wait_gone("q8-screen", 5))
    check("close of a missing session: False, no error", sessions.close("q8-screen") is False)
    check("attach_hint names the herdr session", sessions.attach_hint("w3").startswith(f"herdr session attach {sessions_herdr.SERVER}"))
    check("missing(): herdr is here", sessions.missing() == [])
    check("version(): herdr N", sessions.version().startswith("herdr "), sessions.version())

    cli = [sys.executable, str(RS / "sessions.py")]
    check("sessions.py alive", subprocess.run(cli + ["alive", "q9-env"]).returncode == 0
          and subprocess.run(cli + ["alive", "nope"]).returncode == 1)
    check("your default herdr session never sees these", "q9-env" not in subprocess.run(
        ["herdr", "workspace", "list"], capture_output=True, text=True).stdout)
finally:
    for n in list(sessions.names()):
        sessions.close(n)
    subprocess.run(["herdr", "session", "stop", sessions_herdr.SERVER], capture_output=True)
    time.sleep(1)
    subprocess.run(["herdr", "session", "delete", sessions_herdr.SERVER], capture_output=True)
    shutil.rmtree(T, ignore_errors=True)

print(f"\n{len(OK)} passed, {len(BAD)} failed")
sys.exit(1 if BAD else 0)
