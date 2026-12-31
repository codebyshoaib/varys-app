#!/usr/bin/env python3
"""#102: "Merge into main?", the card a finishing task leaves in a repo with no remote. On throwaway repos, through the real q.

Who is asked and who isn't; what the card says; Merge (exactly the commit shown, then Done? and the folder goes); a conflict or
changes in main's folder (main stays as it was, the worker goes on); Keep the branch (not asked again for that commit); a merge
beside other steps; who may answer.
Run: tests/sandbox.sh python3 tests/test_merge_card.py"""
import os as _o, pwd as _pw, sys as _s  # #430 home guard: tests write fake logins under HOME, so never a real one
_h, _sb = _o.path.realpath(_o.environ.get("HOME") or "/nonexistent"), _o.path.realpath(_o.environ.get("SANDBOX") or "/nonexistent")
if not _o.environ.get("SANDBOX") or not (_h + "/").startswith(_sb + "/") or _h == _o.path.realpath(_pw.getpwuid(_o.getuid()).pw_dir):
    raise SystemExit("REFUSING to run %s: it writes fake logins under HOME (%s). Run it in a sandbox: tests/sandbox.sh python3 %s (or tests/run-unit.sh <name>)" % (_s.argv[0], _h, _s.argv[0]))
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

T = Path(os.path.realpath(tempfile.mkdtemp(prefix="card-")))
HERE = Path(__file__).resolve().parent.parent
SRC, STATE, CONFIG = T / "src", T / "state", T / "config"
for k in ("OPQ_ROLE", "OPQ_TASK", "OPQ_SESSION", "OPQ_UNATTENDED"):
    os.environ.pop(k, None)
os.environ.update(OPQ_DB=str(T / "q.db"), OPQ_STATE=str(STATE), OPQ_CONFIG=str(CONFIG), OPQ_DATA=str(T / "data"), OPQ_NO_KICK="1", OPQ_GH="/bin/false")
Path.home().joinpath(".gitconfig").write_text("[user]\n name = t\n email = t@t\n[init]\n defaultBranch = main\n")  # the sandbox's own home
(STATE / "made").mkdir(parents=True)
SRC.mkdir()


def config(**kw):
    CONFIG.write_text("".join(f"{k}={v}\n" for k, v in {"ACCOUNTS": f"main={T}/main", "WORKTREE_CLEAN": "on", "WORKTREE_LIST_ONLY": "bigco", **kw}.items()))


config()
sys.path.insert(0, str(HERE))
import opq  # noqa: E402
import opq_worktrees as wt  # noqa: E402

wt.processes = lambda: []
fails = 0


def check(name, got, want=True):
    global fails
    if got != want:
        fails += 1
        print(f"FAIL {name}: got {got!r}, want {want!r}")


def g(at, *a):
    r = subprocess.run(["git", "-C", str(at), *a], capture_output=True, text=True)
    assert r.returncode == 0, (a, r.stderr)
    return r.stdout.strip()


def commit(at, name, text="x\n"):
    p = Path(at, name)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    g(at, "add", "-f", name)
    g(at, "commit", "-qm", f"add {name}")
    return g(at, "rev-parse", "HEAD")


def repo(name):
    r = SRC / name
    r.mkdir()
    g(r, "init", "-q")
    commit(r, "app.txt", "one\n")
    return r


con = opq.db()
con.execute("UPDATE workspaces SET folder=?", (str(SRC),))
N = [0]


def work(r, name, files=("a.txt",), base="main", title="Recipe app: shopping list"):
    N[0] += 1
    t, p = N[0], Path(f"{r}-wt-{name}")
    con.execute("INSERT INTO tasks(id, title, status, session, session_account, created_at, updated_at) VALUES (?,?,'running',?,'main',?,?)",
                (t, title, f"q{t}-x", opq.now() - 50, opq.now() - 50))
    g(r, "worktree", "add", "-q", "-b", name, str(p), base)
    for f in files:
        commit(p, f, name + "\n")
    (STATE / "made" / f"{t}.json").write_text(json.dumps({"paths": [str(p)], "branches": [name]}))
    return p, t


def q(*args, role=None, task=None):
    env = {**os.environ, **({"OPQ_ROLE": role} if role else {}), **({"OPQ_TASK": str(task)} if task else {})}
    r = subprocess.run([sys.executable, str(HERE / "q"), *map(str, args)], capture_output=True, text=True, env=env)
    return r.returncode, (r.stdout + r.stderr).strip()


def done(t, *more):
    return q("done", t, "--outcome", "The shopping list works", *more, role="worker", task=t)


def merges(t, status="open"):
    return con.execute("SELECT * FROM needs WHERE task_id=? AND category='merge' AND status=? ORDER BY id", (t, status)).fetchall()


def st(t):
    return con.execute("SELECT status FROM tasks WHERE id=?", (t,)).fetchone()[0]


def look():
    opq.kv_set(con, "worktrees_merge_at", 0); opq.kv_set(con, "worktrees_daily_at", opq.now())
    return wt.tick(con)


# ── asked, and what it says ──────────────────────────────────────────────────────────────────
app = repo("app")
p, t = work(app, "list", ("a.txt", "b/c.txt", "d.txt"))
before = (g(app, "rev-parse", "main"), g(app, "count-objects", "-v"))
code, out = done(t)
check("a finishing task asks", (code, len(merges(t)), st(t)), (0, 1, "parked"))
check("… and touches nothing yet", ((g(app, "rev-parse", "main"), g(app, "count-objects", "-v")), look(), p.exists()), (before, [], True))
n = merges(t)[0]
check("the card: commits, files, no conflicts", (n["ask"], n["action"]), ("Merge into main?", "3 commits, 3 files, no conflicts."))
v = opq.needs_view(con)
row = next(r for r in v["rows"] if r["task"] == t)
check("one row for the task, with its button", (row["kind"], row["ask"], row["primary"], len([r for r in v["rows"] if r["task"] == t])),
      ("merge", "Merge into main?", {"label": "Merge", "action": "approve"}, 1))
check("… its line names the task, then the numbers", row["card"]["why"], "Recipe app: shopping list. 3 commits, 3 files, no conflicts.")
det = opq.get_card(n)["details"]
check("the details list the commits and the files", all(x in det for x in ("add a.txt", "add d.txt", "b/c.txt")))
check("it is never one of the steps approved together", t in v["low_risk"], False)

# ── Merge ────────────────────────────────────────────────────────────────────────────────────
for role in ("worker", "planner", "backoffice", "publisher"):
    code, out = q("approve", t, role=role)
    check(f"a {role} may not say yes", (code != 0, len(merges(t))), (True, 1))
    check(f"… nor by the need's number ({role})", (q("approve", "--need", n["id"], role=role)[0] != 0, len(merges(t))), (True, 1))
import opq_act  # noqa: E402
check("Varys isn't pointed at it, and no words found cover it", ("merge" in opq_act.NEVER_CATEGORIES, "merge" in opq_act.NO_COVER_CATEGORIES), (True, True))
shown = g(p, "rev-parse", "HEAD")
(app / "mine.txt").write_text("the operator's own, not in the way")
code, out = q("approve", t)
check("Merge: done at once, and it says so", (code, out.splitlines()[0]), (0, f"#{t}: merged list into main"))
check("main holds exactly the commit shown, by a merge commit", (g(app, "rev-parse", "main^2"), g(app, "rev-parse", "main^1")), (shown, before[0]))
check("its message names the branch and the task", g(app, "log", "-1", "--format=%s", "main"), f"Merge list: Recipe app: shopping list (#{t})")
check("main's folder has the files, and what was there stays", ((app / "a.txt").exists(), (app / "mine.txt").exists(), g(app, "status", "--porcelain")), (True, True, "?? mine.txt"))
(app / "mine.txt").unlink()
check("the task goes to Done?, no session started", (st(t), con.execute("SELECT resume_prompt FROM tasks WHERE id=?", (t,)).fetchone()[0]), ("done_check", None))
check("the next look takes the folder; the branch stays", (len(look()), p.exists(), g(app, "rev-parse", "list")), (1, False, shown))
check("a second yes finds nothing to approve", q("approve", t)[0] != 0)

# exactly the commit shown, though the branch has a newer one; main moved on meanwhile
p, t = work(app, "exact"); done(t)
shown = g(p, "rev-parse", "HEAD"); extra = commit(p, "after.txt"); commit(app, "moved.txt")
q("approve", t)
check("only the commit on the card is merged", (g(app, "rev-parse", "main^2"), (app / "after.txt").exists(), (app / "moved.txt").exists()), (shown, False, True))
look()
check("… and the folder with the newer one stays", p.exists())

# main checked out nowhere
g(app, "checkout", "-q", "-b", "elsewhere")
p, t = work(app, "away"); done(t); q("approve", t)
check("main checked out nowhere: merged, the folder on another branch untouched", (g(app, "log", "-1", "--format=%s", "main").startswith("Merge away"), (app / "a.txt").exists(),
      g(app, "status", "--porcelain")), (True, True, ""))
g(app, "checkout", "-q", "main")

# ── a conflict, or changes in the way: main stays, the worker goes on ─────────────────────────
p, t = work(app, "clash", ("app.txt",)); commit(app, "app.txt", "other\n"); done(t)
check("the card says it conflicts", merges(t)[0]["action"], "1 commit, 1 file, conflicts with main in 1 file.")
main = g(app, "rev-parse", "main")
code, out = q("approve", t)
r = con.execute("SELECT * FROM tasks WHERE id=?", (t,)).fetchone()
check("Merge with a conflict: main is as it was", (code, g(app, "rev-parse", "main"), g(app, "status", "--porcelain"), p.exists()), (0, main, "", True))
check("… the worker goes on, told which file", (r["status"], "app.txt" in r["resume_prompt"], "git merge main" in r["resume_prompt"]), ("ready", True, True))
check("… and it says so", "conflict" in out and "main is as it was" in out)
con.execute("UPDATE tasks SET status='running' WHERE id=?", (t,))
subprocess.run(["git", "-C", str(p), "merge", "-q", "main"], capture_output=True)
(p / "app.txt").write_text("both\n"); g(p, "commit", "-qam", "sorted out")
done(t)
check("… then it asks again, with no conflict", [x["action"] for x in merges(t)], ["2 commits, 1 file, no conflicts."])
q("approve", t)
check("… and Merge works", ((app / "app.txt").read_text(), st(t)), ("both\n", "done_check"))

p, t = work(app, "way", ("app.txt",)); done(t)
(app / "app.txt").write_text("the operator is editing this\n")
main = g(app, "rev-parse", "main")
q("approve", t)
r = con.execute("SELECT * FROM tasks WHERE id=?", (t,)).fetchone()
check("changes in main's folder in the way: all as it was", (g(app, "rev-parse", "main"), (app / "app.txt").read_text()), (main, "the operator is editing this\n"))
check("… the worker goes on, told not to throw them away", (r["status"], "app.txt" in r["resume_prompt"], "don't throw" in r["resume_prompt"].lower()), ("ready", True, True))
g(app, "checkout", "-q", "app.txt")

# ── Keep the branch ──────────────────────────────────────────────────────────────────────────
p, t = work(app, "keep"); done(t)
main = g(app, "rev-parse", "main")
code, out = q("decline", t); look()
check("Keep the branch: nothing merged or removed, the task goes to Done?", (code, g(app, "rev-parse", "main"), st(t), p.exists()), (0, main, "done_check", True))
q("send-back", t, "one more word")
con.execute("UPDATE tasks SET status='running' WHERE id=?", (t,))
done(t)
check("sent back with no new commit: not asked again", (len(merges(t)), st(t)), (0, "done_check"))
con.execute("UPDATE tasks SET status='running' WHERE id=?", (t,))
commit(p, "new.txt"); done(t)
check("a new commit: asked again", [x["action"] for x in merges(t)], ["2 commits, 2 files, no conflicts."])
nid = merges(t)[0]["id"]
con.execute("UPDATE tasks SET status='running' WHERE id=?", (t,)); done(t)
check("finished twice: one card, the older one replaced", (len(merges(t)), con.execute("SELECT status FROM needs WHERE id=?", (nid,)).fetchone()[0]), (1, "replaced"))
code, out = q("decline", "--need", merges(t)[0]["id"])
check("Keep the branch by the need's number: the same", (code, st(t), len(merges(t, "declined"))), (0, "done_check", 2))

# ── who isn't asked ──────────────────────────────────────────────────────────────────────────
hub = repo("hub"); g(hub, "remote", "add", "origin", "git@github.com:someone/hub.git")
big = repo("bigco-site")
for r, name, why in ((hub, "r", "a repo with a remote"), (big, "b", "a repo in WORKTREE_LIST_ONLY")):
    p, t = work(r, name); done(t)
    check(f"{why}: not asked", (len(merges(t)), st(t)), (0, "done_check"))
p, t = work(app, "none", ()); done(t)
check("no commits: not asked", (len(merges(t)), st(t)), (0, "done_check"))
p, t = work(app, "by-hand"); g(app, "merge", "-q", "by-hand"); done(t)
check("merged already: not asked", (len(merges(t)), st(t)), (0, "done_check"))
N[0] += 1
con.execute("INSERT INTO tasks(id, title, status, created_at, updated_at) VALUES (?,'no folder','running',1,1)", (N[0],)); done(N[0])
check("a task with no folder: not asked", st(N[0]), "done_check")
orph, t = work(app, "orphan", ()); g(orph, "checkout", "-q", "--orphan", "apart"); commit(orph, "alone.txt"); done(t)
check("no history in common with main: not asked", (len(merges(t)), st(t)), (0, "done_check"))

# commits that come from another branch, and what isn't committed (the shape of ~/projects/cv)
g(app, "branch", "phase1", "main"); ph = Path(f"{app}-phase1"); g(app, "worktree", "add", "-q", str(ph), "phase1")
commit(ph, "p1.txt"); commit(ph, "p2.txt")
p, t = work(app, "on-phase1", base="phase1"); (p / "loose.txt").write_text("x"); done(t)
check("the card says which commits come from another branch, and what isn't committed", merges(t)[0]["action"],
      "3 commits, 3 files, no conflicts. 2 of the commits come from phase1. 1 change in the folder isn't committed.")
g(app, "branch", "later-work", "on-phase1")
con.execute("UPDATE tasks SET status='running' WHERE id=?", (t,)); done(t)
check("… a branch cut from this one later isn't where they come from", "2 of the commits come from phase1." in merges(t)[0]["action"])
config(WORKTREE_MAIN="app=phase1")
con.execute("UPDATE tasks SET status='running' WHERE id=?", (t,)); done(t)
check("WORKTREE_MAIN: asks about that branch", (merges(t)[0]["ask"], merges(t)[0]["action"].split(".")[0]), ("Merge into phase1?", "1 commit, 1 file, no conflicts"))
q("approve", t)
check("… and merges there, in the folder that has it", (g(app, "rev-parse", "phase1^2"), (ph / "a.txt").exists()), (g(p, "rev-parse", "on-phase1"), True))
config()

# ── beside other steps, and with DONE_APPROVAL off ───────────────────────────────────────────
p, t = work(app, "both", ("both.txt",))
q("need", t, "Installs it; nothing else changes.", "--ask", "Install the app", "--risk", "low", role="worker", task=t)
done(t)
rows = [r for r in opq.needs_view(con)["rows"] if r["task"] == t or r["title"] == "Recipe app: shopping list" and r["need"] in [x["id"] for x in merges(t)]]
check("beside another step: two rows, each with its own yes", sorted((r["kind"], r["primary"]["action"]) for r in rows), [("merge", "need-approve"), ("other", "approve")])
main = g(app, "rev-parse", "main")
code, out = q("approve", t)
check("a yes to the step is no yes to the merge", (g(app, "rev-parse", "main"), len(merges(t)), st(t)), (main, 1, "ready"))
con.execute("UPDATE tasks SET status='parked' WHERE id=?", (t,))
q("need", t, "Installs it again; nothing else changes.", "--ask", "Install it again", "--risk", "low", role="worker", task=t)
q("approve", "--need", merges(t)[0]["id"])
check("Merge first: merged, and the task still waits for the other step", (g(app, "rev-parse", "main") != main, st(t)), (True, "parked"))
config(DONE_APPROVAL="off")
p, t = work(app, "off", ("off.txt",)); done(t); q("approve", t)
check("DONE_APPROVAL off: merged, then done", ((app / "off.txt").exists(), st(t)), (True, "done"))
config()

# ── what can go wrong ────────────────────────────────────────────────────────────────────────
p, t = work(app, "remote-now", ("rn.txt",)); done(t); g(app, "remote", "add", "origin", "git@github.com:someone/app.git")
main = g(app, "rev-parse", "main")
code, out = q("approve", t)
check("the repo got a remote since: refused, the card stays", (code != 0, g(app, "rev-parse", "main"), len(merges(t)), "remote" in out), (True, main, 1, True))
g(app, "remote", "remove", "origin")
lock = app / ".git" / "index.lock"; lock.write_text("")
code, out = q("approve", t)
check("git can't write just now: refused, the card stays", (code != 0, g(app, "rev-parse", "main"), len(merges(t)), st(t)), (True, main, 1, "parked"))
lock.unlink()
check("… and the next yes works", (q("approve", t)[0], (app / "rn.txt").exists()), (0, True))
import opq_worktrees  # noqa: E402
broken, opq_worktrees.made_records = opq_worktrees.made_records, None
import opq_merge  # noqa: E402
check("something odd never stops a task from finishing", opq_merge.ask(con, opq.get_task(con, t)), [])
opq_worktrees.made_records = broken

print("merge card: " + ("all passed" if not fails else f"{fails} failed"))
sys.exit(1 if fails else 0)
