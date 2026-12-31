#!/usr/bin/env python3
"""#102: merged means cleaned up, on throwaway repos with real git and a stand-in for gh.

A merge is noticed within ten minutes, whoever made it (before or after Done, by a later task, squashed, by hand on GitHub, a
stacked PR, a PR updated on GitHub), with one gh call a repo and none when nothing waits; what still keeps a folder; folders
with no files in them; a folder put back by hand; a task sent back.
Run: tests/sandbox.sh python3 tests/test_merged_cleanup.py"""
import os as _o, pwd as _pw, sys as _s  # #430 home guard: tests write fake logins under HOME, so never a real one
_h, _sb = _o.path.realpath(_o.environ.get("HOME") or "/nonexistent"), _o.path.realpath(_o.environ.get("SANDBOX") or "/nonexistent")
if not _o.environ.get("SANDBOX") or not (_h + "/").startswith(_sb + "/") or _h == _o.path.realpath(_pw.getpwuid(_o.getuid()).pw_dir):
    raise SystemExit("REFUSING to run %s: it writes fake logins under HOME (%s). Run it in a sandbox: tests/sandbox.sh python3 %s (or tests/run-unit.sh <name>)" % (_s.argv[0], _h, _s.argv[0]))
import importlib.machinery
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

T = Path(os.path.realpath(tempfile.mkdtemp(prefix="mc-")))
HERE = Path(__file__).resolve().parent.parent
SRC, STATE, CONFIG = T / "src", T / "state", T / "config"
for k in ("OPQ_ROLE", "OPQ_TASK", "OPQ_SESSION", "OPQ_UNATTENDED"):
    os.environ.pop(k, None)
GH = T / "gh"
GH.write_text(f"""#!/usr/bin/env python3
import json, sys
a = sys.argv[1:]
open({str(T / 'gh.log')!r}, "a").write(" ".join(a) + "\\n")
d = json.load(open({str(T / 'gh.json')!r}))
if d.get("fail"): sys.exit("gh: error connecting to api.github.com")
if a[:2] == ["pr", "list"]:
    rows = d["prs"]
    if "--head" in a: rows = [p for p in rows if p["headRefName"] == a[a.index("--head") + 1]]
    print(json.dumps(rows[:int(a[a.index("--limit") + 1])]))
elif a[0] == "api" and "/compare/" in a[1]:
    st = d.get("compare", {{}}).get(a[1].split("/compare/")[1])
    if not st: sys.exit("gh: Not Found (HTTP 404)")
    print(st)
else: sys.exit("unexpected: " + " ".join(a))
""")
GH.chmod(0o755)
os.environ.update(OPQ_DB=str(T / "q.db"), OPQ_STATE=str(STATE), OPQ_CONFIG=str(CONFIG), OPQ_DATA=str(T / "data"), OPQ_NO_KICK="1",
                  OPQ_GH=str(GH), GIT_CONFIG_GLOBAL=str(T / "gitconfig"), GIT_CONFIG_NOSYSTEM="1")
(T / "gitconfig").write_text("[user]\n name = t\n email = t@t\n[init]\n defaultBranch = main\n[advice]\n detachedHead = false\n")
(STATE / "made").mkdir(parents=True)
SRC.mkdir()


def config(**kw):
    CONFIG.write_text("".join(f"{k}={v}\n" for k, v in {"ACCOUNTS": f"main={T}/main", "WORKTREE_CLEAN": "on", "WORKTREE_LIST_ONLY": "bigco", **kw}.items()))


def github(prs=(), compare=None, fail=False):
    (T / "gh.json").write_text(json.dumps({"prs": list(prs), "compare": compare or {}, "fail": fail}))


def asked():
    """What gh was asked since the last look."""
    f = T / "gh.log"
    out = f.read_text().splitlines() if f.exists() else []
    f.write_text("")
    return out


config(); github()
sys.path.insert(0, str(HERE))
import opq  # noqa: E402
import opq_worktrees as wt  # noqa: E402

wt.run_git.__globals__["_env"] = lambda _e=wt._env, **m: _e(GIT_CONFIG_GLOBAL=str(T / "gitconfig"), GIT_CONFIG_NOSYSTEM="1", **m)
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


def repo(name, origin=None):
    r = SRC / name
    r.mkdir()
    g(r, "init", "-q")
    commit(r, ".gitignore", "media/\n.env\ndata/\n")
    if origin:
        g(r, "remote", "add", "origin", origin)
        g(r, "update-ref", "refs/remotes/origin/main", "main")
        g(r, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
    return r


con = opq.db()
con.execute("UPDATE workspaces SET folder=?", (str(SRC),))
N = [0]


def task(status="done_check", ago=60, **kw):
    N[0] += 1
    t = opq.now() - ago
    con.execute("INSERT INTO tasks(id, title, status, created_at, updated_at, finished_at) VALUES (?,?,'running',?,?,?)", (N[0], "t", t - 5, t - 5, t))
    if status != "running":
        con.execute("UPDATE tasks SET status=?, updated_at=? WHERE id=?", (status, t, N[0]))
    for k, v in kw.items():
        con.execute(f"UPDATE tasks SET {k}=? WHERE id=?", (v, N[0]))
    return N[0]


def work(r, name, status="done_check", ago=60, base="main", **kw):
    """A work folder with one commit on its own branch: (path, task, its last commit)."""
    p = Path(f"{r}-wt-{name}")
    g(r, "worktree", "add", "-q", "-b", name, str(p), base)
    head = commit(p, f"{name}.txt", name)
    t = task(status, ago, **kw)
    (STATE / "made" / f"{t}.json").write_text(json.dumps({"paths": [str(p)], "branches": [name]}))
    return p, t, head


def pr(n, branch, head, base="main", at="2099-01-01T00:00:00Z"):
    return {"number": n, "headRefName": branch, "headRefOid": head, "baseRefName": base, "mergedAt": at}


def look():
    """The ten-minute check, now."""
    opq.kv_set(con, "worktrees_merge_at", 0)
    opq.kv_set(con, "worktrees_daily_at", opq.now())
    return wt.tick(con)


def verdict(p):
    ws = wt.worktrees_of(p)
    v = wt.judge(wt.Look(con), ws[0]["path"], next(w for w in ws if w["path"] == str(p)))
    return v["verdict"], v["why"], v["wait"]


# the real process list (0.2 s a look here) only where a program is what is tested
real_procs, wt.processes = wt.processes, lambda: []
# ── GitHub: who merged it, when and how doesn't matter ───────────────────────────────────────
hub = repo("hub", "git@github.com:someone/hub.git")
check("nothing waits: gh isn't asked", (look(), asked()), ([], []))
a, ta, ha = work(hub, "before-done", "done_check")
b, tb, hb = work(hub, "after-done", "done", ago=20)
c, tc, hc = work(hub, "earlier", "done", ago=9000)
# a later task's branch carried it, and only the later one had a PR
later, tl, hl = work(hub, "later", "running", base="earlier")
run, tr, hr = work(hub, "running", "running")
look()
got = asked()
check("one gh call for the repo, however many folders wait", (len(got), got[0].startswith("pr list --repo someone/hub --state merged")), (1, True))
check("nothing merged: all there", [x.exists() for x in (a, b, c, later, run)], [True] * 5)
check("not merged and at Done?: not yet, and why", verdict(a), ("keep", f"1 commit not in main; #{ta} waits for your OK", True))
github([pr(1, "before-done", ha), pr(2, "after-done", hb), pr(3, "later", hl), pr(4, "running", hr)]); asked()
lines = look()
check("merged before the Done approval: goes", a.exists(), False)
check("merged minutes after it: goes, with no hour's wait", b.exists(), False)
check("merged by a later task whose branch carried it: goes", c.exists(), False)
check("a task still running keeps its folder, merged or not", (later.exists(), run.exists()), (True, True))
check("one gh call did it, the check just before each removal included", len(asked()), 1)
check("the log line and the reason name the PR", (len(lines), con.execute("SELECT reason FROM worktree_log WHERE path=?", (str(c),)).fetchone()[0]), (3, "PR #3 is merged"))
check("the branches stay", [g(hub, "rev-parse", x) for x in ("before-done", "after-done", "earlier")], [ha, hb, hc])
check("the task's timeline says so", con.execute("SELECT text FROM events WHERE task_id=? AND kind='worktree'", (ta,)).fetchone()[0].split("\n")[0], "Removed 1 work folder")
check("nothing else waits: no gh call", (look(), asked()), ([], []))
opq.kv_set(con, "worktrees_merge_at", opq.now() - 300)
check("not again within ten minutes", (wt.tick(con), opq.kv_get(con, "worktrees_merge_at") != "0"), ([], True))
for st in ("parked", "ready", "planning", "plan_ready"):
    con.execute("UPDATE tasks SET status=? WHERE id=?", (st, tr))
    look()
    check(f"a {st} task keeps its folder", run.exists())
con.execute("UPDATE tasks SET status='dropped' WHERE id=?", (tr,))
look()
check("a dropped task's merged folder goes", run.exists(), False)

# a stacked PR: into another branch it isn't merged; once that branch's PR is in main, it is
low, _, hlow = work(hub, "low")
top, _, htop = work(hub, "top", base="low")
github([pr(5, "top", htop, base="low")]); look()
check("a PR merged into another branch doesn't count", (low.exists(), top.exists()), (True, True))
g(low, "merge", "-q", "--ff-only", "top")
github([pr(5, "top", htop, base="low"), pr(6, "low", htop)]); look()
check("… once that branch is merged into main, both go", (low.exists(), top.exists()), (False, False))

# a PR updated on GitHub before it was merged: its last commit isn't on this computer
up, _, hup = work(hub, "updated")
far = "f" * 40
github([pr(7, "updated", far)]); asked(); look()
check("GitHub's last commit isn't here and doesn't hold ours: stays", (up.exists(), [x.split()[0] for x in asked()]), (True, ["pr", "api"]))
look()
check("… and that PR isn't asked about again", [x.split()[0] for x in asked()], ["pr"])
far = "e" * 40
github([pr(8, "updated", far)], {f"{hup}...{far}": "ahead"}); look()
check("GitHub's last commit holds ours: goes", up.exists(), False)
nu, _, hnu = work(hub, "diverged")
github([pr(9, "diverged", far)], {f"{hnu}...{far}": "diverged"}); look()
check("one that has moved apart: stays", nu.exists())

# GitHub can't be reached, and older PRs than the list holds
github(fail=True)
check("GitHub can't be reached: stays, never a guess", (look(), nu.exists(), "GitHub couldn't be asked" in verdict(nu)[1]), ([], True, True))
wt.PR_LIST = 2
github([pr(20, "x", "a" * 40), pr(21, "y", "b" * 40), pr(9, "diverged", hnu)]); asked(); look()
check("a PR older than the list: not the quick check's", nu.exists())
check("… the full look asks for its branch", verdict(nu)[:2], ("remove", "PR #9 is merged"))
wt.PR_LIST = 100
look()

# merged where git itself can see it: gh isn't asked
seen, _, hs = work(hub, "seen")
g(hub, "update-ref", "refs/remotes/origin/main", hs); asked(); look()
check("already in origin's main here: goes, gh isn't asked", (seen.exists(), asked()), (False, []))
off = repo("bigco", "git@github.com:someone/bigco.git")
o1, _, ho = work(off, "x")
github([pr(1, "x", ho)]); look()
check("a repo off limits is never touched, nor asked about", (o1.exists(), asked()), (True, []))

# ── what still keeps a folder ────────────────────────────────────────────────────────────────
app = repo("app")


def merged_work(name, status="done_check", **kw):
    p, t, h = work(app, name, status, **kw)
    g(app, "merge", "-q", "--no-ff", "-m", f"merge {name}", name)
    return p, t, h


dirty, _, _ = merged_work("dirty"); (dirty / "dirty.txt").write_text("more")
fresh, _, _ = merged_work("fresh"); (fresh / "new.txt").write_text("x")
env_, tenv, _ = merged_work("env"); (env_ / ".env").write_text("K=1")
more, _, _ = merged_work("more"); commit(more, "later.txt")
busy, _, _ = merged_work("busy")
proc = subprocess.Popen(["sleep", "60"], cwd=busy)
wt.processes = real_procs
sess, ts, _ = merged_work("sess", session="q900-sess")
real_open, opq.open_sessions = opq.open_sessions, lambda: {"q900-sess": "1"}
named, _, _ = merged_work("named-one")
other = task("parked", body=f"look at {named.name} again")
plain, _, _ = merged_work("plain")
look()
check("no remote, merged by hand here: goes", plain.exists(), False)
check("uncommitted changes, an untracked file, a .env, a new commit: all stay", [x.exists() for x in (dirty, fresh, env_, more)], [True] * 4)
check("a program in it: stays", busy.exists())
check("its task's session still open: stays, and says so", (sess.exists(), verdict(sess)), (True, ("keep", f"#{ts}'s session is still open", True)))
check("named by a parked task: stays", (named.exists(), verdict(named)[1]), (True, f"#{other} is open and names it"))
check("a .env at Done?: why, and that it isn't settled yet", verdict(env_), ("keep", "merged into main, but it holds .env, which git ignores", True))
proc.kill(); proc.wait(); opq.open_sessions = real_open
con.execute("UPDATE tasks SET status='done_check' WHERE id=?", (other,))
look()
check("the program and the session gone, the other task finished: they go", [x.exists() for x in (busy, sess, named)], [False] * 3)
wt.processes = lambda: []

config(WORKTREE_CLEAN="list")
lo, _, _ = merged_work("list-only")
check("List only: nothing goes", (look(), lo.exists()), ([], True))
config()
late, _, _ = work(app, "late", "done", ago=60)
(late / "x").write_text("1")
check("not merged: kept as before", verdict(late)[0], "keep")
con.execute("UPDATE transitions SET at=? WHERE task_id=(SELECT max(id) FROM tasks)", (opq.now() - 2 * wt.DAY,))
ws = wt.worktrees_of(late)
v = wt.judge(wt.Look(con), ws[0]["path"], next(w for w in ws if w["path"] == str(late)), closed_for=3 * wt.DAY)
check("… closed two days ago: the daily check doesn't put it in the weekly line yet", (v["verdict"], v["wait"]), ("keep", True))
sq, _, _ = work(app, "sq"); g(app, "merge", "-q", "--squash", "sq"); g(app, "commit", "-qm", "sq")
look()
check("squashed into main by hand: goes", (sq.exists(), lo.exists()), (False, False))

# ── folders with no files in them ────────────────────────────────────────────────────────────
em, _, _ = merged_work("empty")
(em / "backend/media/a/b").mkdir(parents=True); (em / "data").mkdir()
check("ignored folders with no files at any depth don't count", verdict(em)[:2], ("remove", "merged into main"))
(em / "backend/media/a/b/x.png").write_text("1")
check("… one real file deep inside does", (verdict(em)[0], "backend/media" in verdict(em)[1]), ("keep", True))
(em / "backend/media/a/b/x.png").unlink()
(em / "data/link").symlink_to(T)
check("… so does a link", (verdict(em)[0], "data" in verdict(em)[1]), ("keep", True))
(em / "data/link").unlink(); (em / "data/dead").symlink_to(T / "nowhere")
check("… also one that leads nowhere", verdict(em)[0], "keep")
(em / "data/dead").unlink(); os.mkfifo(em / "data/pipe")
check("… and anything else that isn't a folder", verdict(em)[0], "keep")
(em / "data/pipe").unlink()
if os.getuid():
    (em / "backend/media/a/b").chmod(0)
    check("… and a part that can't be read", verdict(em)[0], "keep")
    (em / "backend/media/a/b").chmod(0o755)
look()
check("a merged folder with only empty ones goes", em.exists(), False)

# ── put back by hand, and sent back ──────────────────────────────────────────────────────────
back, tb2, hb2 = merged_work("back"); look()
n = con.execute("SELECT id FROM worktree_log WHERE path=?", (str(back),)).fetchone()[0]
check("put back by hand", (back.exists(), wt.restore(con, n)[0], back.exists()), (False, True, True))
look()
check("… left alone", (back.exists(), verdict(back)[2], "put back" in verdict(back)[1]), (True, True, True))
con.execute("UPDATE worktree_log SET restored_at=? WHERE id=?", (opq.now() - 2.9 * wt.DAY, n)); look()
check("… for three days", back.exists())
con.execute("UPDATE worktree_log SET restored_at=? WHERE id=?", (opq.now() - 3.1 * wt.DAY, n)); look()
check("… and then it goes", back.exists(), False)

spec = importlib.util.spec_from_loader("qd", importlib.machinery.SourceFileLoader("qd", str(HERE / "q-dispatch")))
qd = importlib.util.module_from_spec(spec); spec.loader.exec_module(qd)
started = []
qd.rc = lambda cmd, acct, env: (started.append((cmd[cmd.index("--prompt") + 1], redo.exists())), subprocess.CompletedProcess(cmd, 1, "", "stop here"))[1]
qd.log = lambda s: None


def send_back(t):
    started.clear()
    opq.update(con, t, status="ready", resume_prompt="The operator sent this back: fix the title", session=f"q{t}-t")
    qd.launch(con, opq.config(), opq.get_task(con, t), "main")
    return started[0]


redo, tredo, hredo = work(hub, "redo")
github([pr(30, "redo", hredo)]); look()
check("merged: gone before the send-back", redo.exists(), False)
said, there = send_back(tredo)
check("sent back: the folder is there when the session starts, at the same commit", (there, g(redo, "rev-parse", "HEAD")), (True, hredo))
check("… and the worker is told which PR is merged, and to open a new one", ("fix the title" in said, "PR #30 is merged" in said, "new PR" in said), (True,) * 3)
check("the timeline doesn't say it was approved", con.execute("SELECT text FROM events WHERE task_id=? AND text LIKE 'Put back%'", (tredo,)).fetchone()[0],
      "Put back 1 work folder\nit was removed when its work was merged")
opq.update(con, tredo, status="done_check", finished_at=opq.now()); look()
check("finished again with nothing new in it: goes again, the three days are for the operator's own", redo.exists(), False)
said, there = send_back(tredo)
commit(redo, "fix.txt")
opq.update(con, tredo, status="done_check", finished_at=opq.now()); look()
check("finished again with a new commit: stays until that is merged", redo.exists())
redo, tkept, hkept = work(hub, "kept-env")
(redo / ".env").write_text("K=1"); github([pr(31, "kept-env", hkept)]); look()
check("a merged folder that stayed: the worker is told too", (redo.exists(), "PR #31 is merged" in send_back(tkept)[0]), (True, True))
redo, tnone, _ = work(hub, "not-merged")
check("not merged: nothing is added", "merged" in send_back(tnone)[0], False)

print("merged clean-up: " + ("all passed" if not fails else f"{fails} failed"))
sys.exit(1 if fails else 0)
