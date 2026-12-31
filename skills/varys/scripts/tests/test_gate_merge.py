#!/usr/bin/env python3
"""#102: a local merge into main needs the operator's yes (gate_rules.git_rule): `git merge` with main checked out, and the other
ways one command puts a branch into it (update-ref, branch -f, fetch or pull into it). Work on a branch, taking main into it,
updating main from its own remote and scratch repos pass. Throwaway repos.
Run: tests/sandbox.sh python3 tests/test_gate_merge.py"""
import os as _o, pwd as _pw, sys as _s  # #430 home guard: tests write fake logins under HOME, so never a real one
_h, _sb = _o.path.realpath(_o.environ.get("HOME") or "/nonexistent"), _o.path.realpath(_o.environ.get("SANDBOX") or "/nonexistent")
if not _o.environ.get("SANDBOX") or not (_h + "/").startswith(_sb + "/") or _h == _o.path.realpath(_pw.getpwuid(_o.getuid()).pw_dir):
    raise SystemExit("REFUSING to run %s: it writes fake logins under HOME (%s). Run it in a sandbox: tests/sandbox.sh python3 %s (or tests/run-unit.sh <name>)" % (_s.argv[0], _h, _s.argv[0]))
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HOME = Path.home()
HERE = Path(__file__).resolve().parent.parent
os.environ.update(OPQ_CONFIG=str(HOME / "varys.config"), OPQ_DATA=str(HOME / "data"), OPQ_STATE=str(HOME / "state"), OPQ_UNATTENDED="1", OPQ_TASK="7")
(HOME / "varys.config").write_text("WORKTREE_MAIN=trunky=phase1\n")
(HOME / ".gitconfig").write_text("[user]\n name = t\n email = t@t\n[init]\n defaultBranch = main\n")
sys.path.insert(0, str(HERE))
import gate_rules as gr  # noqa: E402

fails = 0


def g(at, *a):
    r = subprocess.run(["git", "-C", str(at), *a], capture_output=True, text=True)
    assert r.returncode == 0, (a, r.stderr)


def repo(at):
    at.mkdir(parents=True)
    g(at, "init", "-q"); g(at, "commit", "-q", "--allow-empty", "-m", "one"); g(at, "branch", "feat"); g(at, "branch", "phase1")
    g(at, "worktree", "add", "-q", f"{at}-wt", "feat")
    return at


def want(decision, cwd, *cmds):
    global fails
    for c in cmds:
        v = gr.classify("Bash", {"command": c}, str(cwd))
        got = (v.decision, v.category if v.decision == "operator" else "")
        if got != (decision, "production" if decision == "operator" else ""):
            fails += 1
            print(f"FAIL {c} (in {Path(cwd).name}): got {got} {v.reason if hasattr(v, 'reason') else ''}, want {decision}")


app = repo(HOME / "code" / "app"); wt = Path(f"{app}-wt")
g(app, "remote", "add", "origin", "https://example.org/app.git")
want("operator", app, "git merge feat", "git merge --no-ff -m 'x' feat", "git merge --squash feat", "git merge --continue", "timeout 60 git merge feat",
     "git update-ref refs/heads/main feat", "git update-ref -m why refs/heads/main feat", "git update-ref --stdin < refs.txt", "git branch -f main feat",
     "git branch --force main feat", "git branch -M feat main", "git fetch . feat:main", "git fetch . +feat:refs/heads/main", "git pull . feat", "git pull origin feat",
     "git symbolic-ref refs/heads/main refs/heads/feat")
want("operator", wt, f"cd {app} && git merge feat", f"git -C {app} merge feat", "git update-ref refs/heads/main HEAD", "git fetch . feat:main",
     "git switch main && git merge feat", "git checkout main && git merge feat", f"(cd {app} && git merge feat)", f"bash -c 'cd {app} && git merge feat'")
want("allow", wt, "git merge main", "git merge origin/main", "git merge --no-edit main && git push -u origin feat", "git update-ref refs/heads/feat HEAD", "git branch -f mine feat",
     "git fetch origin main", "git fetch origin", "git pull", "git pull origin main", "git merge-base main feat", "git merge-tree --write-tree main feat", "git log main",
     "git switch -c mine && git merge main", "git symbolic-ref HEAD")
want("allow", app, "git pull", "git pull --ff-only", "git pull origin main", "git merge --abort", "git merge --quit", "git merge --ff-only origin/main", "git merge origin/main",
     "git fetch origin main:main", "git commit -m x", "git branch new main", "echo 'git merge feat'", "q step 7 'git merge feat' --why x")

trunk = repo(HOME / "code" / "trunky")
want("operator", trunk, "git update-ref refs/heads/phase1 feat", "git branch -f phase1 feat")
g(trunk, "switch", "-q", "phase1")
want("operator", trunk, "git merge feat")
want("allow", app, "git update-ref refs/heads/phase1 feat")

# a scratch repo is the run's own
scratch = Path(tempfile.mkdtemp(prefix="gate-merge-", dir="/tmp"))
try:
    s = repo(scratch / "r")
    want("allow", s, "git merge feat", "git update-ref refs/heads/main feat")
    want("allow", app, f"cd {s} && git merge feat")
finally:
    shutil.rmtree(scratch)

print("gate, merges: " + ("all passed" if not fails else f"{fails} failed"))
sys.exit(1 if fails else 0)
