#!/usr/bin/env python3
"""setup.sh refuses an install that would drop work this computer already has (#35).

On 22 Dec #17 and #23 were copied straight into the installed app and never merged into `varys`; the next install, from
`varys`, took them out again and nobody was told. varys_setup.install_losses names what an install would lose: installed
files that no commit on `varys` holds, branches of approved tasks that aren't merged, a checkout that isn't `varys`, and
changes that aren't committed. Here with small repositories of its own, in a sandbox.

Run: tests/run-unit.sh install_guard"""
from __future__ import annotations
import os as _o, pwd as _pw, sys as _s  # #430 home guard: tests write fake logins under HOME, so never a real one
_h, _sb = _o.path.realpath(_o.environ.get("HOME") or "/nonexistent"), _o.path.realpath(_o.environ.get("SANDBOX") or "/nonexistent")
if not _o.environ.get("SANDBOX") or not (_h + "/").startswith(_sb + "/") or _h == _o.path.realpath(_pw.getpwuid(_o.getuid()).pw_dir):
    raise SystemExit("REFUSING to run %s: it writes fake logins under HOME (%s). Run it in a sandbox: tests/sandbox.sh python3 %s (or tests/run-unit.sh <name>)" % (_s.argv[0], _h, _s.argv[0]))

import contextlib
import io
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

HOME = Path.home()
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills/varys/scripts"))
import varys_setup as gs  # noqa: E402

fails = 0


def check(name, got, want=True):
    global fails
    if got != want:
        fails += 1
        print(f"FAIL {name}: got {got!r}, want {want!r}")
    else:
        print(f"ok   {name}")


REPO, APP, DB = HOME / "varys", HOME / "app/current", HOME / "queue.db"


def git(*args):
    r = subprocess.run(["git", "-C", str(REPO), "-c", "user.name=T", "-c", "user.email=t@example.com", *args], capture_output=True, text=True)
    assert r.returncode == 0, (args, r.stderr)
    return r.stdout.strip()


def write(rel, text, base=REPO):
    (base / rel).parent.mkdir(parents=True, exist_ok=True)
    (base / rel).write_text(text)


def commit(rel, text, msg):
    write(rel, text)
    git("add", "-A")
    git("commit", "-qm", msg)


def install():
    shutil.rmtree(APP, ignore_errors=True)
    shutil.copytree(REPO / "skills", APP / "skills", ignore=shutil.ignore_patterns("tests"))


def lost(**kw):
    return [(x["kind"], x["what"]) for x in gs.install_losses(REPO, APP, DB, **kw)]


APPJS, NAV = "skills/varys/ui/app.js", "skills/varys/ui/nav.js"
REPO.mkdir()
git("init", "-q", "-b", "varys")
commit(APPJS, "one\n", "first")
commit(NAV, "Docket\n", "nav")
con = sqlite3.connect(DB)
con.execute("CREATE TABLE tasks (id INTEGER PRIMARY KEY, title TEXT, status TEXT)")
con.executemany("INSERT INTO tasks VALUES (?,?,?)", [(23, "Canvases in the sidebar", "done"), (31, "Mirror the seat", "done"), (36, "A mic button", "running")])
con.commit()

check("a first install has nothing to lose", lost(), [])
install()
commit(APPJS, "two\n", "second")
check("an update from varys: the installed files are older commits, nothing is lost", lost(), [])

# what happened to #17 and #23: patched straight into the installed copy
write(NAV, "Docket\nCanvases\n", APP)
check("an installed file no commit on varys holds is named", lost(), [("file", NAV)])
write("skills/varys/ui/extra.js", "only here\n", APP)
check("… and one that is only in the installed copy", lost(), [("file", "skills/varys/ui/extra.js"), ("file", NAV)])
(APP / "skills/varys/ui/__pycache__").mkdir()
write("skills/varys/ui/__pycache__/x.pyc", "x", APP)
check("Python's caches don't count", len(lost()), 2)
check("--leave-out lets the named one go, and only that", lost(leave_out={NAV}), [("file", "skills/varys/ui/extra.js")])
(APP / "skills/varys/ui/extra.js").unlink()

# an approved task's branch that was never merged
git("checkout", "-qb", "task23-canvases")
commit(NAV, "Docket\nCanvases\n", "canvases")
git("checkout", "-q", "varys")
check("the branch of an approved task that isn't merged is named", lost(), [("file", NAV), ("branch", "task23-canvases")])
check("… with the task's title", "Canvases in the sidebar" in gs.install_losses(REPO, APP, DB)[1]["why"])
git("checkout", "-qb", "task36-mic")
commit("skills/varys/ui/mic.js", "mic\n", "mic")
git("checkout", "-q", "varys")
check("a task still running doesn't block", ("branch", "task36-mic") in lost(), False)
git("checkout", "-qb", "seat-mirror-31")
commit("skills/varys/mirror.py", "m\n", "mirror")
git("checkout", "-q", "varys")
check("a branch with its number at the end counts too", ("branch", "seat-mirror-31") in lost())
git("merge", "-q", "--no-edit", "task23-canvases")
check("once merged, the file and the branch are both safe", lost(), [("branch", "seat-mirror-31")])
git("cherry-pick", "seat-mirror-31")
check("a branch whose changes were cherry-picked is merged", lost(), [])

# only from varys, committed
write(APPJS, "three\n")
check("a change that isn't committed is named", lost(), [("uncommitted", APPJS)])
git("checkout", "-q", "--", APPJS)
write("skills/varys/tests/t.py", "t\n")
check("… a test isn't: tests are not installed", lost(), [])
git("checkout", "-q", "task36-mic")
check("another branch than varys is refused", ("checkout", "task36-mic") in lost())
check("… unless asked for (--any-branch), which still names lost files", [k for k, _ in lost(any_branch=True) if k in ("checkout", "uncommitted")], [])
git("checkout", "-q", "varys")

# a package without git (a download) can't tell, and says nothing
shutil.copytree(REPO, HOME / "plain", ignore=shutil.ignore_patterns(".git"))
check("a package that isn't a git checkout is not checked", gs.install_losses(HOME / "plain", APP, DB), [])
check("no queue yet: branches are skipped", gs.install_losses(REPO, APP, HOME / "none.db"), [])
check("… and none is made", (HOME / "none.db").exists(), False)

# what the operator sees
write(NAV, "patched\n", APP)
gs.REPO, gs.CURRENT, gs.opq.DB_PATH = REPO, APP, DB
out = io.StringIO()
with contextlib.redirect_stdout(out):
    ok = gs.guard_install(set(), False)
check("the install is refused", ok, False)
check("… naming the file and the way on", NAV in out.getvalue() and "Nothing was changed" in out.getvalue() and "--leave-out" in out.getvalue(), True)
with contextlib.redirect_stdout(io.StringIO()):
    check("… and goes on once nothing would be lost", gs.guard_install({NAV}, False))
print("all passed" if not fails else f"{fails} failed")
sys.exit(1 if fails else 0)
