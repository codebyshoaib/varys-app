#!/usr/bin/env python3
"""#263 step 2: the bg sessions backend (sessions_bg.py: Claude Code's own background sessions, what native Windows runs on)
driven through sessions.py with SESSIONS_BACKEND=bg against the stand-in claude's bg verbs (tests/fakes/claude), and the
Job Object arithmetic (winjob.py). What Varys and the rc commands rely on:

  start (claude's command as a list, a command line or a shell wrapper; anything else refused with the reason; an untrusted
  folder's message surfaced; a name already taken refused), alive / names / panes / pid / created / cwd, a person's own
  (interactive) session never ours, type + keys + paste reaching the session, read (plain, with faint text as ESC[2m, the
  prompt box's draft), exited and close, an exact name (q7 is not q7-bg), the key table, the caps arithmetic, and that
  sessions.py is still tmux unless asked. The screen reader needs pyte: without it (look in $GODFATHER_PYTE, or
  ~/.local/share/godfather-tests/pyte-lib) the read checks are skipped with a line saying so.
Run in a sandbox: tests/sandbox.sh python3 tests/unit/test_sessions_bg.py
"""
from __future__ import annotations
import os as _o, pwd as _pw, sys as _s  # #430 home guard: tests write fake logins under HOME, so never a real one
_h, _sb = _o.path.realpath(_o.environ.get("HOME") or "/nonexistent"), _o.path.realpath(_o.environ.get("SANDBOX") or "/nonexistent")
if not _o.environ.get("SANDBOX") or not (_h + "/").startswith(_sb + "/") or _h == _o.path.realpath(_pw.getpwuid(_o.getuid()).pw_dir):
    raise SystemExit("REFUSING to run %s: it writes fake logins under HOME (%s). Run it in a sandbox: tests/sandbox.sh python3 %s (or tests/run-unit.sh <name>)" % (_s.argv[0], _h, _s.argv[0]))

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RS = ROOT / "skills/session-tools/scripts"
sys.path.insert(0, str(RS))
HOME = Path(os.environ["HOME"])
BIN = HOME / "bin"
WORK = HOME / "work"
for d in (BIN, WORK, HOME / ".claude"):
    d.mkdir(parents=True, exist_ok=True)
shutil.copy(ROOT / "tests/fakes/claude", BIN / "claude")
(BIN / "claude").chmod(0o755)
os.environ["PATH"] = f"{BIN}:{os.environ['PATH']}"
os.environ["SESSIONS_BACKEND"] = "bg"
os.environ["FAKE_CLAUDE_QUIET"] = "1"

# pyte lives in Varys's own venv on Windows; here a tests-only copy outside the repo (the sandbox's HOME is not the real one)
real_home = Path(_pw.getpwuid(os.getuid()).pw_dir)
for cand in (os.environ.get("GODFATHER_PYTE"), str(real_home / ".local/share/godfather-tests/pyte-lib")):
    if cand and Path(cand).is_dir():
        sys.path.append(cand)
try:
    import pyte  # noqa: F401
    HAVE_PYTE = True
except ImportError:
    HAVE_PYTE = False

import portable  # noqa: E402
import sessions  # noqa: E402
import sessions_bg as bg  # noqa: E402
import winjob  # noqa: E402

OK, BAD = [], []


def check(label, cond, detail=""):
    (OK if cond else BAD).append(label)
    print(("ok    " if cond else "FAIL  ") + label + ("" if cond else f"\n      {detail!r}"))


def skip(label):
    print(f"skip  {label} (no pyte: pip install pyte, or set GODFATHER_PYTE)")


def wait(fn, secs=10.0):
    end = time.time() + secs
    while time.time() < end:
        v = fn()
        if v:
            return v
        time.sleep(0.1)
    return fn()


def log() -> str:
    try:
        return (HOME / ".fake-claude/log").read_text()
    except OSError:
        return ""


# ── the backend is chosen, not assumed ────────────────────────────────────────────────────────
env = {k: v for k, v in os.environ.items() if k != "SESSIONS_BACKEND"}
r = subprocess.run([sys.executable, "-c", f"import sys; sys.path.insert(0, {str(RS)!r}); import sessions; print(sessions.BACKEND, sessions.alive.__module__)"],
                   capture_output=True, text=True, env=env)
want = ["herdr", "sessions_herdr"] if shutil.which("herdr") else ["tmux", "sessions"]  # Varys: herdr when installed
check("sessions.py: herdr when installed, else tmux, unless asked", r.stdout.split() == want, r.stdout + r.stderr)
check("SESSIONS_BACKEND=bg: the public calls are sessions_bg's", sessions.BACKEND == "bg" and sessions.alive.__module__ == "sessions_bg"
      and sessions.read.__module__ == "sessions_bg" and sessions.quote("a b") == "'a b'")
r = subprocess.run([sys.executable, "-c", f"import sys; sys.path.insert(0, {str(RS)!r}); import sessions"], capture_output=True, text=True,
                   env={**env, "SESSIONS_BACKEND": "nonsense"})
check("an unknown backend is refused", r.returncode != 0 and "no backend called" in r.stderr, r.stderr[-200:])

# ── keys, caps ────────────────────────────────────────────────────────────────────────────────
check("keys: Enter, C-m, Escape, arrows, C-c, Tab, BSpace", [bg.key_bytes(k) for k in ("Enter", "C-m", "Escape", "Up", "Down", "Right", "Left", "C-c", "Tab", "BSpace")]
      == ["\r", "\r", "\x1b", "\x1b[A", "\x1b[B", "\x1b[C", "\x1b[D", "\x03", "\t", "\x7f"])
check("keys: a character goes as it is; Alt, F-keys", (bg.key_bytes("y"), bg.key_bytes("M-b"), bg.key_bytes("F1"), bg.key_bytes("F5"))
      == ("y", "\x1bb", "\x1bOP", "\x1b[15~"))
check("winjob.parse_size: systemd's sizes", (winjob.parse_size("3276M"), winjob.parse_size("2G"), winjob.parse_size("512K"), winjob.parse_size("1048576"),
                                             winjob.parse_size("lots")) == (3276 << 20, 2 << 30, 512 << 10, 1048576, None))
check("winjob.cpu_rate: 200% of 8 cores is 25% of the machine", winjob.cpu_rate("200%", 8) == 2500 and winjob.cpu_rate("50%", 1) == 5000
      and winjob.cpu_rate("900%", 2) == 10000 and winjob.cpu_rate("x", 4) is None)
check("winjob.cpu_weight_9: 100 is the middle, the ends are 1 and 9", (winjob.cpu_weight_9(100), winjob.cpu_weight_9(1), winjob.cpu_weight_9(10000)) == (5, 1, 9))
check("winjob.plan: a quota wins over a weight; high and swap are not a job's", winjob.plan({"max": "2G", "high": "1G", "swap": "0", "cpu_weight": "400",
      "cpu_quota": "100%"}, 4) == {"memory": 2 << 30, "rate": 2500, "weight": None}
      and winjob.plan({"max": "1G", "cpu_weight": "400"}, 4)["weight"] == 6)
check("winjob.apply: not Windows says so, touches nothing", winjob.apply("x", os.getpid(), {"max": "1G"}) == (False, "Job Object caps are Windows-only"))

# ── the screen reader, on bytes ───────────────────────────────────────────────────────────────
if HAVE_PYTE:
    raw = ("\x1b[?1049h\x1b[2J\x1b[H first line\r\n\x1b[38;2;215;119;87mcoloured\x1b[39m plain\r\n"
           "\x1b[2mdim words\x1b[0m after\r\n\x1b[1;31mbold red\x1b[0m\r\n❯ \x1b[2mTry \"x\"\x1b[0m").encode()
    plain, col = bg.render(raw), bg.render(raw, colours=True)
    check("render: plain rows, trailing blanks dropped", plain.splitlines()[:3] == [" first line", "coloured plain", "dim words after"] and "\x1b" not in plain, plain)
    check("render(colours): faint is ESC[2m … ESC[0m, as the prompt-box reader looks for it", "\x1b[2mdim words\x1b[0m after" in col, col)
    check("render(colours): truecolor and named colours come back as SGR", "\x1b[38;2;215;119;87mcoloured\x1b[0m plain" in col and "\x1b[1;31mbold red\x1b[0m" in col, col)
    check("render: a faint placeholder is not mistaken for typed text", "❯ \x1b[2mTry" in col)
    tail = ("\x1b[?1049h\x1b[2J\x1b[H\r\n❯ \x1b[2mTry \"x\"\x1b[0m\x1b[1;3H\x1b[?25h\x1b[>0q\x1b[c\x1b[?2026l\x1b[<u\x1b[?1049l\x1b[>4m"
            "\x1b[<u\x1b[?u").encode()  # what attach really writes around the screen (2.1.341): printed as "uu" by a reader that doesn't know it
    check("render: the keyboard-protocol sequences around the screen print nothing", bg.render(tail).splitlines()[1:] == ['❯ Try "x"'], bg.render(tail))
    many = ("".join(f"line{i}\r\n" for i in range(80))).encode()
    check("render(history): lines that scrolled off the screen", "line0\n" not in bg.render(many) and "line0\n" in bg.render(many, history="all")
          and "line20\n" in bg.render(many, history=60), bg.render(many)[:80])
    wrapped = ("x" * 200 + "tail\r\nnext").encode()
    check("render(join): a line the screen wrapped comes back whole", ("x" * 200 + "tail") in bg.render(wrapped, join=True).splitlines()
          and ("x" * 200 + "tail") not in bg.render(wrapped).splitlines())
else:
    skip("render checks")

# ── start ─────────────────────────────────────────────────────────────────────────────────────
check("nothing running: panes() is {}, a missing session reads None, pid None, alive False", (sessions.panes(), sessions.read("nope"), sessions.pid("nope"),
      sessions.alive("nope")) == ({}, None, None, False))
check("start: not claude is refused, with the reason", sessions.start("q9-sh", ["cat"], cwd=str(WORK)) is False
      and sessions.LAST_ERROR == "the bg backend runs claude only", sessions.LAST_ERROR)
check("start: a bead wrapper is claude-less too", sessions.start("q9-sh", ["bash", ".claude/scripts/claude-on-bead.sh", "bd-1", "--", "--model", "haiku"]) is False
      and "claude only" in sessions.LAST_ERROR)
os.environ["FAKE_CLAUDE_UNTRUSTED"] = "1"
check("start: an untrusted folder's message is the error", sessions.start("q9-untrusted", ["claude", "--model", "haiku"], cwd=str(WORK)) is False
      and "Workspace not trusted" in sessions.LAST_ERROR, sessions.LAST_ERROR)
del os.environ["FAKE_CLAUDE_UNTRUSTED"]

window = {"HOME": str(HOME), "PATH": os.environ["PATH"], "FAKE_CLAUDE_QUIET": "1", "LANG": "C.UTF-8"}
ok = sessions.start("q7-bg", ["claude", "--remote-control", "q7-bg", "--model", "haiku", "--effort", "low", "hello there"], cwd=str(WORK), env=window,
                    size=(200, 50), keep_on_exit=True, own_scope=True)
check("start: claude's command; listed the moment it returns", ok and sessions.alive("q7-bg"), sessions.LAST_ERROR)
check("…names() and panes() have it", "q7-bg" in sessions.names() and "q7-bg" in sessions.panes())
check("…its pid is a running process", (sessions.pid("q7-bg") or "").isdigit() and portable.pid_alive(sessions.pid("q7-bg")))
check("…created is about now", abs((sessions.created("q7-bg") or 0) - time.time()) < 30, sessions.created("q7-bg"))
check("…its folder", os.path.realpath(sessions.cwd("q7-bg") or "") == os.path.realpath(str(WORK)), sessions.cwd("q7-bg"))
check("…an exact name: q7 is not q7-bg", not sessions.alive("q7") and sessions.read("q7") is None and sessions.pid("q7") is None)
check("…the flags and the prompt reached it, --effort's value was not taken for the prompt", "prompt: 'hello there'" in log() and "started in" in log(), log()[-300:])
check("…a name already running is refused", sessions.start("q7-bg", ["claude", "-n", "q7-bg"], cwd=str(WORK)) is False and "duplicate session" in sessions.LAST_ERROR)
check("…the shell wrapper rc.py gives the other backend is looked through", sessions.start("q8-wrap", [os.environ.get("SHELL", "/bin/bash"), "-ic",
      "claude -n q8-wrap --model haiku 'a b'"], cwd=str(WORK), env=window) and sessions.alive("q8-wrap"), sessions.LAST_ERROR)
(HOME / ".fake-claude/bg/interactive.json").write_text('{"pid": 1, "cwd": "/", "kind": "interactive", "startedAt": 1, "sessionId": "s", "name": "q-person", "status": "busy"}')
check("a person's own (interactive) session is never ours", "q-person" not in sessions.names() and not sessions.alive("q-person") and "q-person" not in sessions.panes())
check("…the 'claude' it was given is the one it keeps using", bg.claude().endswith("claude"))

# ── type, keys, read ──────────────────────────────────────────────────────────────────────────
if HAVE_PYTE:
    screen = wait(lambda: "hello there" in (sessions.read("q7-bg") or "") and sessions.read("q7-bg"))
    check("read: the screen, with the first message and the prompt box", screen and "❯ hello there" in screen and "q7-bg ─" in screen, screen)
    check("…plain text has no escape codes", "\x1b[" not in (screen or ""))
    colours = sessions.read("q7-bg", colours=True) or ""
    check("…an empty prompt box shows its faint placeholder as ESC[2m", "\x1b[2mTry" in colours and "\x1b[2mTry" not in (screen or ""), colours[-200:])

    sessions.type("q7-bg", "half typed")
    col = wait(lambda: "half typed" in (sessions.read("q7-bg", colours=True) or "") and sessions.read("q7-bg", colours=True)) or ""
    check("type (no Enter): the draft is in the prompt box, not faint", "❯ half typed" in col and "\x1b[2mhalf" not in col and "typed into q7-bg" not in log(), col[-200:])
    sessions.keys("q7-bg", "BSpace", "BSpace")
    check("keys BSpace: the draft loses two characters", wait(lambda: "❯ half typ\n" in (sessions.read("q7-bg") or "") + "\n"), sessions.read("q7-bg"))
    sessions.keys("q7-bg", "C-c")
    sessions.type("q7-bg", "ping the fake")
    sessions.keys("q7-bg", "Enter")
    check("type + keys Enter: the line reaches the session and is answered", wait(lambda: "typed into q7-bg: 'ping the fake'" in log()) and
          wait(lambda: "● Noted." in (sessions.read("q7-bg") or "")), log()[-300:])
    sessions.type("q7-bg", "one\ntwo", paste=True)
    sessions.keys("q7-bg", "C-m")
    check("type(paste=True): newlines arrive inside one message", wait(lambda: "typed into q7-bg: 'one\\ntwo'" in log()), log()[-300:])
    check("clear and keep_on_exit are harmless", sessions.clear("q7-bg") and sessions.keep_on_exit("q7-bg", False))
else:
    skip("read / type / keys checks")
    sessions.type("q7-bg", "ping the fake")
    sessions.keys("q7-bg", "Enter")
    check("type + keys Enter: the line reaches the session", wait(lambda: "typed into q7-bg: 'ping the fake'" in log()), log()[-300:])
    check("read without pyte: the raw tail, not nothing", bool(sessions.read("q7-bg")))

# ── the command line install.sh uses, exited, close ───────────────────────────────────────────
r = subprocess.run([sys.executable, str(RS / "sessions.py"), "alive", "q7-bg"], capture_output=True, text=True)
check("sessions.py alive <name>", r.returncode == 0, r.stderr)
r = subprocess.run([sys.executable, str(RS / "sessions.py"), "hint", "q7-bg"], capture_output=True, text=True)
check("sessions.py hint: claude attach <name>", r.stdout.strip() == "claude attach q7-bg", r.stdout)
check("version and missing", sessions.version().startswith("claude ") and ([w for w, _ in sessions.missing()] == ([] if HAVE_PYTE else ["pyte"])), (sessions.version(), sessions.missing()))

sessions.type("q8-wrap", "/exit")
sessions.keys("q8-wrap", "Enter")
check("exited: its program ended, the session is still listed until closed", wait(lambda: sessions.exited("q8-wrap")) and not sessions.alive("q8-wrap"))
check("close of an ended session removes it", sessions.close("q8-wrap") and not sessions.exited("q8-wrap") and "q8-wrap" not in sessions.names())
pid7 = sessions.pid("q7-bg")
check("close: stop and remove", sessions.close("q7-bg") and sessions.wait_gone("q7-bg", 5) and sessions.names() == [])


def running(p) -> bool:  # an ended process nobody reaps (the sandbox's namespace has no init) stays a zombie: not running
    try:
        return portable.pid_alive(p) and "(zombie)" not in Path(f"/proc/{p}/status").read_text()
    except OSError:
        return portable.pid_alive(p)


check("…the process is gone with it", wait(lambda: not running(pid7)), pid7)
check("close of a session that isn't there is False", sessions.close("q7-bg") is False)

print(f"\n{len(OK)} passed, {len(BAD)} failed")
sys.exit(1 if BAD else 0)
