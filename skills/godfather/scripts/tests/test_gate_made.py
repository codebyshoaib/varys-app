#!/usr/bin/env python3
"""#263 quick win 5: a run may remove the worktrees and branches it added itself.

q-gate records the paths and branches of the `git worktree add` an unattended run is let through with; later
`git worktree remove <that path>` (no --force), `git branch -d <that branch>` (no -D) and `rm -rf <that path>` are the
run's own business. Anything else, another task's, and any session that isn't unattended, stays the operator's.

Run: tests/sandbox.sh python3 tests/test_gate_made.py"""
import os as _o, pwd as _pw, sys as _s  # #430 home guard: tests write fake logins under HOME, so never a real one
_h, _sb = _o.path.realpath(_o.environ.get("HOME") or "/nonexistent"), _o.path.realpath(_o.environ.get("SANDBOX") or "/nonexistent")
if not _o.environ.get("SANDBOX") or not (_h + "/").startswith(_sb + "/") or _h == _o.path.realpath(_pw.getpwuid(_o.getuid()).pw_dir):
    raise SystemExit("REFUSING to run %s: it writes fake logins under HOME (%s). Run it in a sandbox: tests/sandbox.sh python3 %s (or tests/run-unit.sh <name>)" % (_s.argv[0], _h, _s.argv[0]))
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

S = Path(__file__).resolve().parent.parent
HOME = Path.home()
FIX = HOME / f".opq-gate-made-{os.getpid()}"
STATE = Path(tempfile.mkdtemp(prefix="gatemade-"))
fails = 0


def check(name, got, want):
    global fails
    if got != want:
        fails += 1
        print(f"FAIL {name}: got {got!r}, want {want!r}")


def gate(cmd, task="9", unattended=True):
    env = {**os.environ, "OPQ_STATE": str(STATE), "OPQ_CONFIG": str(STATE / "none"), "OPQ_TASK": task, "OPQ_ROLE": "worker",
           "OPQ_UNATTENDED": "1" if unattended else ""}
    r = subprocess.run([sys.executable, str(S / "q-gate"), "pretool"], capture_output=True, text=True, env=env, timeout=60,
                       input=json.dumps({"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": str(FIX / "repo")}))
    if not unattended and not r.stdout.strip():
        return "allow"
    return "deny" if '"deny"' in r.stdout else "allow"


try:
    repo = FIX / "repo"
    repo.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
    (repo / "a.txt").write_text("a")
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "x"], check=True)
    mine, theirs = FIX / "wt-mine", FIX / "wt-theirs"
    R = f"git -C {repo}"

    check("nothing recorded: remove is the operator's", gate(f"{R} worktree remove {mine}"), "deny")
    check("adding a worktree is let through", gate(f"{R} worktree add -b gf9-x {mine}"), "allow")
    rec = json.loads((STATE / "made" / "9.json").read_text())
    check("…and recorded", (rec["paths"], rec["branches"]), ([str(mine)], ["gf9-x"]))
    check("remove that worktree: allowed", gate(f"{R} worktree remove {mine}"), "allow")
    check("…with --force: still the operator's", gate(f"{R} worktree remove --force {mine}"), "deny")
    check("another worktree: the operator's", gate(f"{R} worktree remove {theirs}"), "deny")
    check("prune: the operator's", gate(f"{R} worktree prune"), "deny")
    check("delete that branch with -d", gate(f"{R} branch -d gf9-x"), "allow")
    check("…with -D: the operator's", gate(f"{R} branch -D gf9-x"), "deny")
    check("another branch: the operator's", gate(f"{R} branch -d someone-elses"), "deny")
    check("a made and an unmade branch together: the operator's", gate(f"{R} branch -d gf9-x someone-elses"), "deny")

    mine.mkdir()
    old = mine / "old.txt"
    old.write_text("x")
    t = time.time() - 30 * 86400
    os.utime(old, (t, t))
    check("rm -rf the worktree it added, old files and all", gate(f"rm -rf {mine}"), "allow")
    check("rm -rf inside it", gate(f"rm -rf {mine}/old.txt"), "allow")
    theirs.mkdir()
    (theirs / "old.txt").write_text("x")
    os.utime(theirs / "old.txt", (t, t))
    check("rm -rf another folder with old files: the operator's", gate(f"rm -rf {theirs}"), "deny")

    check("task 10 can't use task 9's record", gate(f"{R} worktree remove {mine}", task="10"), "deny")
    check("two segments, one command", gate(f"cd {repo} && git worktree add ../wt-two -b gf9-two && echo ok"), "allow")
    rec = json.loads((STATE / "made" / "9.json").read_text())
    check("…the relative path is recorded in full", str(FIX / "wt-two") in rec["paths"] and "gf9-two" in rec["branches"], True)
    check("a path with a shell variable isn't recorded", gate(f"{R} worktree add $X"), "allow")
    check("…", json.loads((STATE / "made" / "9.json").read_text())["paths"].count("$X"), 0)
    check("a session that isn't unattended records nothing", (gate(f"{R} worktree add {FIX}/wt-op", task="11", unattended=False),
                                                              (STATE / "made" / "11.json").exists()), ("allow", False))
finally:
    shutil.rmtree(FIX, ignore_errors=True)
    shutil.rmtree(STATE, ignore_errors=True)

print("gate made ok" if not fails else f"{fails} FAILED")
sys.exit(1 if fails else 0)
