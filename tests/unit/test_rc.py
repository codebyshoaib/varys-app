#!/usr/bin/env python3
"""#263: rc-new, rc-close, rc-ensure and rc-prune in Python (rc.py, on the sessions module), end to end in a sandbox:
the sandbox's own tmux server, a stand-in claude (tests/fakes/claude) and a stand-in systemd-run that logs its
arguments. What the bash versions did, kept:

  rc-new     starts a named Remote Control session and returns once Claude is up; refuses a name in use, a bad name,
             a half set of caps and a second copy of a running conversation (--resume); its cap flags reach the scope
             (slice, memory, CPU weight); --list
  rc-close   types /exit, closes the session, says what it freed; a missing name; never the launcher; --dry-run; --all
  rc-ensure  LAUNCHER=off stops the launcher; on, it starts it and reads its link; --status
  rc-prune   a dry run names what goes and what would be archived; --apply archives the gitignored files that can't
             be rebuilt, then lets the repo's script remove the worktree
  the config file: KEY='value' lines, the file over the environment over the defaults

Run in a sandbox: tests/sandbox.sh python3 tests/unit/test_rc.py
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
if not os.environ.get("TMUX_TMPDIR") or not os.environ.get("SANDBOX"):
    sys.exit("run it in a sandbox (tests/sandbox.sh): it starts sessions")
sys.path.insert(0, str(RS))
import rc  # noqa: E402
import sessions  # noqa: E402

OK, BAD = [], []
HOME = Path(os.environ["HOME"])
SB = Path(os.environ["SANDBOX"])
WORK = HOME / "work"
BIN = HOME / ".local/share/varys-app/bin"  # Varys: its commands live here (rc.py launches from it)


def check(label, cond, detail=""):
    (OK if cond else BAD).append(label)
    print(("ok    " if cond else "FAIL  ") + label + ("" if cond else f"\n      {str(detail)[-600:]}"))


def wait(fn, secs=10.0):
    end = time.time() + secs
    while time.time() < end:
        v = fn()
        if v:
            return v
        time.sleep(0.2)
    return fn()


def run(cmd, *args, env=None, timeout=120):
    return subprocess.run([str(RS / cmd), *args], capture_output=True, text=True, timeout=timeout,
                          env={**os.environ, **(env or {})})


def calls() -> str:
    try:
        return (SB / "calls.log").read_text()
    except OSError:
        return ""


def fake_log() -> str:
    try:
        return (HOME / ".fake-claude/log").read_text()
    except OSError:
        return ""


for d in (WORK, BIN, HOME / ".claude/sessions", HOME / ".config/varys-sessions"):
    d.mkdir(parents=True, exist_ok=True)
shutil.copy(ROOT / "tests/fakes/claude", BIN / "claude")
(BIN / "claude").chmod(0o755)
CONFIG = HOME / ".config/varys-sessions/config"
CONFIG.write_text(f"# test\nPROJECT_DIR='{WORK}'\nLAUNCHER='off'\nLAUNCHER_NAME='test launcher'\nCLAUDE_BIN='{BIN}/claude'\n"
                  "LOGIN_SHELL='/bin/sh'\nexport SLACK_EVERY=15  # a comment\nRS_PATH=\"$HOME/.local/bin\"\n")
for c in ("rc-new", "rc-close", "rc-ensure", "rc-prune"):  # the commands as install.sh links them
    (BIN / c).symlink_to(RS / c)
os.environ.pop("CLAUDE_CONFIG_DIR", None)

# ── the config ────────────────────────────────────────────────────────────────────────────────
cfg = rc.read_config(CONFIG)
check("config: 'quoted' values, export, a comment after a value, $HOME in double quotes",
      cfg.get("LAUNCHER_NAME") == "test launcher" and cfg.get("SLACK_EVERY") == "15" and cfg.get("RS_PATH") == f"{HOME}/.local/bin", cfg)
os.environ["PERMISSION_MODE"] = "plan"
c = rc.Config()
check("config: the file over the environment over the defaults",
      c.project_dir == str(WORK) and c.permission_mode == "plan" and c.slack_watch_in == "session" and c.launcher == "off",
      vars(c))
saved = CONFIG.read_text()
CONFIG.write_text(saved + "PERMISSION_MODE=''\n")
check("config: an empty value in the file still beats the environment (as sourcing it did)", rc.Config().permission_mode == "")
CONFIG.write_text(saved)
os.environ.pop("PERMISSION_MODE")

# ── rc-new ────────────────────────────────────────────────────────────────────────────────────
r = run("rc-new", "t1", "--prompt", "first words")
check("rc-new: starts and returns once Claude is up", r.returncode == 0 and "started 't1'" in r.stdout and sessions.alive("t1"),
      r.stdout + r.stderr)
check("…as a Remote Control session with that name, the prompt passed", "session t1 started" in fake_log()
      and "first words" in fake_log(), fake_log())
check("…in the folder from the config", rc.session_cwd(rc.claude_pid("t1") or "") == str(WORK))
check("…and its process is found under the session", (rc.claude_pid("t1") or "").isdigit())
check("…in a scope of its own (the tmux client goes in rc-t1-…)", "--unit rc-t1-" in calls(), calls()[-400:])
r = run("rc-new", "t1")
check("rc-new: a name in use is refused", r.returncode == 1 and "already exists" in r.stderr and "tmux attach -t t1" in r.stderr, r.stderr)
r = run("rc-new", "bad name!")
check("rc-new: a bad name is refused", r.returncode == 1 and "letters, digits" in r.stderr)
r = run("rc-new", "t9", "--slice", "x.slice")
check("rc-new: half a set of caps is refused", r.returncode == 1 and "--slice needs --mem-high" in r.stderr)
r = run("rc-new", "--list")
check("rc-new --list", "t1" in r.stdout, r.stdout)
r = run("rc-new", "t2", "--resume", "t1")
check("rc-new --resume: refused while that conversation runs", r.returncode == 1 and "still running" in r.stderr and "session t1" in r.stderr,
      r.stderr)
r = run("rc-new", "t3", "--slice", "varys-queue.slice", "--mem-high", "1G", "--mem-max", "2G", "--swap-max", "0",
        "--cpu-weight", "400", "--cpu-quota", "150%")
line = next((ln for ln in calls().splitlines() if "--slice=varys-queue.slice" in ln), "")
check("rc-new with caps: the session's command runs in a capped scope",
      r.returncode == 0 and all(w in line for w in ("--unit=vyq-t3", "MemoryHigh=1G", "MemoryMax=2G", "MemorySwapMax=0",
                                                     "CPUWeight=400", "CPUQuota=150%", "OOMPolicy=continue")), line or calls()[-400:])
check("…and still comes up", sessions.alive("t3") and rc.claude_pid("t3"))
r = run("rc-new", "--help")
check("rc-new --help names its flags", r.returncode == 0 and "--mem-high" in r.stdout and "--cpu-weight" in r.stdout)

# a prompt full of quotes and shell characters arrives as it was typed (quoted for the login shell, then for tmux)
tricky = ("it's \"quoted\" $HOME ${USER} `date` \\ back\\slash; !bang & | > < * ? [x] ~ é ü — "
          + "don't " * 300 + "\nsecond line\n'")
r = run("rc-new", "t7", "--prompt", tricky)
import glob as _glob  # noqa: E402
def _said():
    for f in _glob.glob(str(HOME / ".claude/projects/*/*.jsonl")):
        for ln in Path(f).read_text().splitlines():
            if '"user"' in ln and "second line" in ln:
                import json as _json
                return _json.loads(ln)["message"]["content"]
    return None
check("rc-new: a prompt with quotes, $, backticks, newlines and 300 apostrophes arrives intact",
      r.returncode == 0 and wait(_said, 20) == tricky, (r.stderr[-300:], (_said() or "")[:200]))
run("rc-close", "t7", "--now")

# a start the backend refuses: said, exit 1 (the bash version stopped under set -e)
real_tmux = shutil.which("tmux")
fake = HOME / "faketmux"
fake.mkdir(exist_ok=True)
(fake / "tmux").write_text(f'#!/bin/sh\ncase "$1" in new-session) echo "command too long" >&2; exit 1 ;; esac\nexec {real_tmux} "$@"\n')
(fake / "tmux").chmod(0o755)
r = run("rc-new", "t8", env={"PATH": f"{fake}:{os.environ['PATH']}"})
check("rc-new: a start the backend refuses says why and exits 1", r.returncode == 1 and "couldn't start 't8'" in r.stderr
      and "command too long" in r.stderr and not sessions.alive("t8"), (r.returncode, r.stdout, r.stderr))

# a question at startup (folder trust) without --trust: exit 2, the screen shown (q-dispatch parks on it)
asker = BIN / "asker"
asker.write_text("#!/bin/sh\nprintf 'Quick safety check: Is this a project you created or one you trust?\\n\\n'\n"
                 "printf ' \\342\\235\\257 1. Yes, I trust this folder\\n   2. No, exit\\n'\nexec sleep 120\n")
asker.chmod(0o755)
saved = CONFIG.read_text()
CONFIG.write_text(saved.replace(f"CLAUDE_BIN='{BIN}/claude'", f"CLAUDE_BIN='{asker}'"))
r = run("rc-new", "t9")
CONFIG.write_text(saved)
check("rc-new: a question at startup (no --trust): exit 2, the screen shown", r.returncode == 2
      and "waiting on a question" in r.stderr and "trust" in r.stderr and sessions.alive("t9"), (r.returncode, r.stderr[-400:]))
sessions.close("t9")

# ── rc-close ──────────────────────────────────────────────────────────────────────────────────
pid = rc.claude_pid("t1")
r = run("rc-close", "t1", "--dry-run")
check("rc-close --dry-run: says, changes nothing", "would close claude pid" in r.stdout and sessions.alive("t1"), r.stdout)
r = run("rc-close", "t1")
check("rc-close: /exit typed, the session closed", r.returncode == 0 and "t1: closed" in r.stdout and not sessions.alive("t1"),
      r.stdout + r.stderr)
check("…Claude ended itself on /exit (not killed)", "/exit" in fake_log() and not rc.portable.pid_alive(pid), fake_log()[-300:])
r = run("rc-close", "nope")
check("rc-close: a missing session", r.returncode == 1 and "no such session" in r.stdout, r.stdout)
sessions.start("rc-launcher", "sleep 300")
r = run("rc-close", "rc-launcher")
check("rc-close: never the launcher", r.returncode == 1 and "that's the launcher" in r.stdout and sessions.alive("rc-launcher"))
r = run("rc-new", "t4")
r = run("rc-close", "--all")
check("rc-close --all: every Claude session but the launcher", not sessions.alive("t3") and not sessions.alive("t4")
      and sessions.alive("rc-launcher"), r.stdout)

sessions.start("t5", f"{BIN}/rc-close > {HOME}/self-close.txt 2>&1; sleep 300", env={"HOME": str(HOME), "PATH": os.environ["PATH"],
               "TMUX_TMPDIR": os.environ["TMUX_TMPDIR"], "SESSIONS_BACKEND": sessions.BACKEND})
check("rc-close with no name, inside a session: a detached copy closes that session",
      wait(lambda: not sessions.alive("t5"), 20) and "t5 will close as soon as this reply finishes" in (HOME / "self-close.txt").read_text(),
      (HOME / "self-close.txt").read_text() if (HOME / "self-close.txt").exists() else "no output")

# rc-close with no name from a second window of a session a person opened: still that session
run("rc-new", "t6")
subprocess.run(["tmux", "new-window", "-t", "=t6:", f"{BIN}/rc-close > {HOME}/second.txt 2>&1; sleep 300"], check=True)
check("rc-close with no name in a second window: that session closes",
      wait(lambda: not sessions.alive("t6"), 40) and "t6 will close" in (HOME / "second.txt").read_text(),
      (HOME / "second.txt").read_text() if (HOME / "second.txt").exists() else "no output")

# ── rc-ensure ─────────────────────────────────────────────────────────────────────────────────
r = run("rc-ensure", "--status")
check("rc-ensure --status: the launcher running, Slack off, the other sessions",
      "launcher     off (LAUNCHER=off" not in r.stdout and "launcher     running" in r.stdout and "slack-watch  off" in r.stdout
      and r.stdout.rstrip().splitlines()[-1].startswith("sessions"), r.stdout)
r = run("rc-ensure")
check("rc-ensure with LAUNCHER=off: stops a launcher that runs", r.returncode == 0 and not sessions.alive("rc-launcher"),
      r.stdout + r.stderr)
r = run("rc-ensure", "--status")
check("…and --status says it is off", "launcher     off (LAUNCHER=off" in r.stdout, r.stdout)
CONFIG.write_text(CONFIG.read_text().replace("LAUNCHER='off'", "LAUNCHER='on'"))
(HOME / ".local/share/varys-rc-launcher").mkdir(parents=True, exist_ok=True)
(BIN / "claude-rc-launcher").write_text("#!/bin/sh\necho 'Remote Control: https://claude.ai/code/session_TEST123'\nexec sleep 300\n")
(BIN / "claude-rc-launcher").chmod(0o755)
r = run("rc-ensure")
check("rc-ensure with LAUNCHER=on: starts it and reads its link",
      r.returncode == 0 and "launcher connected: https://claude.ai/code/session_TEST123" in r.stdout and sessions.alive("rc-launcher"),
      r.stdout + r.stderr)
r = run("rc-ensure", "--status")
check("…--status shows the link", "running as \"test launcher\"  https://claude.ai/code/session_TEST123" in r.stdout, r.stdout)
r = run("rc-ensure", "--stop")
check("rc-ensure --stop", r.returncode == 0 and not sessions.alive("rc-launcher"), r.stdout)
r = run("rc-ensure", "--bogus")
check("rc-ensure: an unknown option", r.returncode == 2 and "unknown option" in r.stderr)

# ── rc-prune ──────────────────────────────────────────────────────────────────────────────────
proj = WORK
subprocess.run(["git", "init", "-q", str(proj)], check=True)
wt = proj / ".claude/worktrees/bd-1"
wt.mkdir(parents=True)
subprocess.run(["git", "init", "-q", str(wt)], check=True)
(wt / ".gitignore").write_text("logs/\nnode_modules/\n")
(wt / "logs").mkdir()
(wt / "logs/run.log").write_text("what happened\n")
(wt / "node_modules").mkdir()
(wt / "node_modules/x.js").write_text("rebuildable\n")
(proj / ".claude/scripts").mkdir(parents=True)
(proj / ".claude/scripts/worktree-prune.sh").write_text(
    '#!/bin/bash\n# stand-in: bd-1 goes, bd-2 stays\nif [ "${1:-}" = --apply ] || [ "${3:-}" = --apply ]; then\n'
    '  rm -rf "$CLAUDE_PROJECT_DIR/.claude/worktrees/bd-1"; echo "REMOVE bd-1"; echo "removed bd-1"; exit 0\nfi\n'
    'echo "REMOVE bd-1"; echo "KEEP bd-2 (uncommitted)"; echo "VERDICT 1 to remove"\n')
r = run("rc-prune")
check("rc-prune: a dry run names the worktree and the files it would archive",
      r.returncode == 0 and "REMOVE bd-1" in r.stdout and "KEEP bd-2" in r.stdout and "logs/" in r.stdout
      and "node_modules" not in r.stdout and "Dry run: nothing changed" in r.stdout and wt.exists(), r.stdout + r.stderr)
r = run("rc-prune", "--apply")
arch = list((HOME / ".local/share/worktree-prune-archive").glob("*/bd-1/logs/run.log"))
check("rc-prune --apply: archives what can't be rebuilt, then removes",
      r.returncode == 0 and arch and arch[0].read_text() == "what happened\n" and not wt.exists() and "removed bd-1" in r.stdout
      and "REMOVE" not in r.stdout, r.stdout + r.stderr)
check("…the archive is private (it may hold keys)", arch and oct(arch[0].parents[2].stat().st_mode)[-3:] == "700")

for n in list(sessions.panes()):
    sessions.close(n)
print(f"\n{len(OK)} passed, {len(BAD)} failed")
sys.exit(1 if BAD else 0)
