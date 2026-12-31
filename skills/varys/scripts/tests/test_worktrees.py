#!/usr/bin/env python3
"""#52: finished tasks' git worktrees (opq_worktrees), on throwaway repos with real git and a stand-in for gh.

What may go (merged, squash-merged with and without GitHub), what never may (untracked, .env, not merged, reverted, an open
task, a program in it, a detached commit, a repo that is off limits, a folder Varys didn't make), build files, the list the
operator approves, Python environments and tool caches (#76), the daily check, putting back, the records of folders gone, the gate.
Run: tests/sandbox.sh python3 tests/test_worktrees.py"""
import os as _o, pwd as _pw, sys as _s  # #430 home guard: tests write fake logins under HOME, so never a real one
_h, _sb = _o.path.realpath(_o.environ.get("HOME") or "/nonexistent"), _o.path.realpath(_o.environ.get("SANDBOX") or "/nonexistent")
if not _o.environ.get("SANDBOX") or not (_h + "/").startswith(_sb + "/") or _h == _o.path.realpath(_pw.getpwuid(_o.getuid()).pw_dir):
    raise SystemExit("REFUSING to run %s: it writes fake logins under HOME (%s). Run it in a sandbox: tests/sandbox.sh python3 %s (or tests/run-unit.sh <name>)" % (_s.argv[0], _h, _s.argv[0]))
import base64
import contextlib
import hashlib
import importlib.machinery
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

T = Path(os.path.realpath(tempfile.mkdtemp(prefix="wt-")))
HERE = Path(__file__).resolve().parent.parent
SRC, STATE, CONFIG = T / "src", T / "state", T / "config"
for k in ("OPQ_ROLE", "OPQ_TASK", "OPQ_SESSION", "OPQ_UNATTENDED"):
    os.environ.pop(k, None)
GH = T / "gh"
GH.write_text(f"#!/bin/sh\necho \"$*\" >> {T}/gh.log\n[ -f {T}/gh.json ] && cat {T}/gh.json || exit 1\n")
GH.chmod(0o755)
os.environ.update(OPQ_DB=str(T / "q.db"), OPQ_STATE=str(STATE), OPQ_CONFIG=str(CONFIG), OPQ_DATA=str(T / "data"), OPQ_NO_KICK="1",
                  OPQ_GH=str(GH), GIT_CONFIG_GLOBAL=str(T / "gitconfig"), GIT_CONFIG_NOSYSTEM="1")
(T / "gitconfig").write_text("[user]\n name = t\n email = t@t\n[init]\n defaultBranch = main\n[advice]\n detachedHead = false\n")
(STATE / "made").mkdir(parents=True)
SRC.mkdir()


def config(**kw):
    base = {"ACCOUNTS": f"main={T}/main", "WORKTREE_CLEAN": "on", "WORKTREE_LIST_ONLY": "bigco", "WORKTREE_MAIN": "trunky=work"}
    CONFIG.write_text("".join(f"{k}={v}\n" for k, v in {**base, **kw}.items()))


config()
sys.path.insert(0, str(HERE))
import gate_rules  # noqa: E402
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


def commit(at, name, text="x\n", msg=None):
    p = Path(at, name)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    g(at, "add", "-f", name)
    g(at, "commit", "-qm", msg or f"add {name}")


def repo(name, origin=None):
    r = SRC / name
    r.mkdir()
    g(r, "init", "-q")
    commit(r, ".gitignore", "target/\nnode_modules/\nnode_modules\n.env\n__pycache__/\ndata/\ntest/out/\ndist/\n")
    commit(r, "Cargo.toml")
    commit(r, "package.json", "{}\n")
    if origin:
        g(r, "remote", "add", "origin", origin)
        g(r, "update-ref", "refs/remotes/origin/main", "main")
        g(r, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
    return r


con = opq.db()
con.execute("UPDATE workspaces SET folder=?", (str(SRC),))
N = [0]


def task(status="done", ago=7200, title="t", **kw):
    N[0] += 1
    t = opq.now() - ago
    con.execute("INSERT INTO tasks(id, title, status, created_at, updated_at, finished_at) VALUES (?,?,'running',?,?,?)", (N[0], title, t - 5, t - 5, t))
    if status != "running":
        con.execute("UPDATE tasks SET status=?, updated_at=? WHERE id=?", (status, t, N[0]))
    for k, v in kw.items():
        con.execute(f"UPDATE tasks SET {k}=? WHERE id=?", (v, N[0]))
    return N[0]


def made(tid, *paths, branches=()):
    (STATE / "made" / f"{tid}.json").write_text(json.dumps({"paths": [str(p) for p in paths], "branches": list(branches)}))


def work(r, name, merge="ff", status="done", ago=7200, files=("f.txt",), title="t"):
    """A worktree <repo>-wt-<name> on a branch of that name with a commit, merged as told: (path, task)."""
    p = Path(f"{r}-wt-{name}")
    g(r, "worktree", "add", "-q", "-b", name, str(p))
    for f in files:
        commit(p, f"{name}/{f}", name + "\n")
    if merge == "ff":
        g(r, "merge", "-q", "--no-ff", "-m", f"merge {name}", name)
    elif merge == "squash":
        g(r, "merge", "-q", "--squash", name)
        g(r, "commit", "-qm", f"{name} squashed")
    t = task(status, ago, title)
    made(t, p, branches=[name])
    return p, t


def see(p, **kw):
    """One folder's verdict, as a scan gives it (a whole scan for each check took over a minute; the list and the tick use the real one)."""
    ws = wt.worktrees_of(p)
    look = wt.Look(con)
    look.allow = set(kw.pop("allow", ()))
    v = wt.judge(look, ws[0]["path"], next(w for w in ws if w["path"] == str(p)), **kw)
    v["frees"] = v["kb"] = sum(wt.disk_kb(str(Path(p, b))) for b in v["builds"])
    return v


def verdict(p, **kw):
    return see(p, **kw)["verdict"]


# ── merged, and not ──────────────────────────────────────────────────────────────────────────
app = repo("app")
p, t = work(app, "plain")
check("merged, clean, closed: remove", (see(p)["verdict"], see(p)["why"], see(p)["tasks"]), ("remove", "merged into main", [t]))
p2, _ = work(app, "squashed", "squash")
check("squash merge, no remote: merging again changes nothing", (verdict(p2), see(p2)["why"]), ("remove", "its changes are all in main"))
before = g(app, "count-objects", "-v")
see(p2)
check("… and looking writes nothing into the repo", g(app, "count-objects", "-v"), before)
g(app, "revert", "--no-edit", "HEAD")
check("squash-merged, then reverted in main: kept", (verdict(p2), see(p2)["why"]), ("keep", "1 commit not in main"))
p3, _ = work(app, "ahead", None)
check("not merged: kept, with the count", (verdict(p3), see(p3)["why"]), ("keep", "1 commit not in main"))
trunk = repo("trunky")
g(trunk, "branch", "work")
p4 = Path(f"{trunk}-wt-a")
g(trunk, "worktree", "add", "-q", "-b", "a", str(p4))
commit(p4, "a.txt")
made(task(), p4, branches=["a"])
check("WORKTREE_MAIN: not in that branch yet", (verdict(p4), see(p4)["why"]), ("keep", "1 commit not in work"))
g(trunk, "update-ref", "refs/heads/work", "a")
check("… in it, though not in main", (verdict(p4), see(p4)["why"]), ("remove", "merged into work"))

# GitHub
hub = repo("hub", "git@github.com:someone/hub.git")
p5, _ = work(hub, "pr", None)
head = g(p5, "rev-parse", "HEAD")
check("gh fails: counts as not merged", (verdict(p5), "GitHub couldn't be asked" in see(p5)["why"]), ("keep", True))
(T / "gh.json").write_text(json.dumps([{"number": 7, "headRefOid": "0" * 40, "baseRefName": "main"}]))
check("a merged PR at another commit: kept", verdict(p5), "keep")
(T / "gh.json").write_text(json.dumps([{"number": 7, "headRefOid": head, "baseRefName": "staging"}]))
check("a merged PR into another branch: kept", verdict(p5), "keep")
(T / "gh.json").write_text(json.dumps([{"number": 7, "headRefOid": head, "baseRefName": "main"}]))
check("a PR squash-merged at this commit: remove", (verdict(p5), see(p5)["why"]), ("remove", "PR #7 is merged"))
check("… asked of the right repo", "--repo someone/hub --state merged" in (T / "gh.log").read_text())
g(hub, "merge", "-q", "--squash", "pr"); g(hub, "commit", "-qm", "local only")
(T / "gh.json").write_text("[]")
check("a PR found merged is remembered, not asked about again", verdict(p5), "remove")
con.execute("DELETE FROM kv WHERE k LIKE 'wt_pr:%'")
check("with a remote, a local squash doesn't count", verdict(p5), "keep")

# ── what would be lost ───────────────────────────────────────────────────────────────────────
q, _ = work(app, "loss")
(q / "notes.md").write_text("mine")
check("an untracked file keeps it", (verdict(q), "never saved to git (notes.md)" in see(q)["why"]), ("keep", True))
g(app, "config", "status.showUntrackedFiles", "no")
check("… also where git is told not to show them", verdict(q), "keep")
g(app, "config", "--unset", "status.showUntrackedFiles")
(q / "notes.md").unlink()
(q / "Cargo.toml").write_text("changed")
check("an uncommitted change keeps it", (verdict(q), see(q)["why"]), ("keep", "1 change not committed"))
g(q, "update-index", "--assume-unchanged", "Cargo.toml")
check("… also when git is told to ignore it", (verdict(q), "Cargo.toml" in see(q)["why"]), ("keep", True))
g(q, "update-index", "--no-assume-unchanged", "Cargo.toml"); g(q, "checkout", "-q", "Cargo.toml")
(q / ".env").write_text("KEY=1")
check("a .env keeps it, and says so", (verdict(q), see(q)["why"]), ("keep", "merged into main, but it holds .env, which git ignores"))
(app / ".env").write_text("KEY=1")
check("… and that the main folder has the same", see(q)["why"].endswith("(the main folder has the same)"))
check("… the operator may add that one to a list", verdict(q, allow=[str(q)]), "remove")
(app / ".env").write_text("KEY=2")
check("… not when they differ", verdict(q, allow=[str(q)]), "keep")
(q / ".env").unlink()
(q / "data").mkdir(); (q / "data" / "x.bin").write_text("1")
check("ignored data keeps it", verdict(q), "keep")
subprocess.run(["rm", "-r", str(q / "data")])
(q / "test" / "out").mkdir(parents=True); (q / "test" / "out" / "a.png").write_text("1")
check("an ignored folder it doesn't know keeps it", verdict(q), "keep")
config(WORKTREE_JUNK="app=test/out")
check("… unless WORKTREE_JUNK names it, and the list says so", (verdict(q), see(q)["why"]), ("remove", "merged into main; test/out goes too"))
(q / "test" / "out" / "key.pem").write_text("1")
check("… but never with a key inside", verdict(q), "keep")
config()
subprocess.run(["rm", "-r", str(q / "test")])
(q / "dist").mkdir(); (q / "dist" / "a.js").write_text("1"); (q / "__pycache__").mkdir(); (q / "__pycache__" / "a.pyc").write_text("1")
check("dist beside package.json and __pycache__ are made again", verdict(q), "remove")
g(app, "worktree", "lock", str(q))
check("a locked one stays", (verdict(q), see(q)["why"]), ("keep", "git has it locked"))
g(app, "worktree", "unlock", str(q))
(Path(g(q, "rev-parse", "--absolute-git-dir")) / "MERGE_HEAD").write_text(g(q, "rev-parse", "HEAD") + "\n")
check("a half-done merge stays", (verdict(q), see(q)["why"]), ("keep", "a merge or rebase is half done in it"))
(Path(g(q, "rev-parse", "--absolute-git-dir")) / "MERGE_HEAD").unlink()
det = Path(f"{app}-wt-detached")
g(app, "worktree", "add", "-q", "--detach", str(det))
made(task(), det)
check("detached on a commit main has: remove", verdict(det), "remove")
commit(det, "d.txt")
check("detached on a commit no branch holds: kept", verdict(det), "keep")
g(app, "merge", "-q", "--squash", g(det, "rev-parse", "HEAD")); g(app, "commit", "-qm", "sq")
check("… even when its changes are in main", (verdict(det), see(det)["why"]), ("keep", "its commit is on no branch"))

# ── whose it is, and who is using it ─────────────────────────────────────────────────────────
own = Path(f"{app}-wt-own")
g(app, "worktree", "add", "-q", "-b", "own", str(own))
check("one Varys has no record of: listed only", (verdict(own), see(own)["why"]), ("list", "Varys didn't make it for a task"))
(STATE / "made" / "varys-chat.json").write_text(json.dumps({"paths": [str(own)], "branches": ["own"]}))
check("… a record with no task number is no record", verdict(own), "list")
big = repo("bigco-site")
b1, _ = work(big, "x")
check("a repo in WORKTREE_LIST_ONLY: listed only", (verdict(b1), see(b1)["why"]), ("list", "a bigco repo"))
far = repo("quiet", "https://git.example.org/BigCo/quiet.git")
b2, _ = work(far, "x")
check("… also by its remote", verdict(b2), "list")
tool = app / ".claude" / "worktrees" / "agent-1"
g(app, "worktree", "add", "-q", "-b", "agent-1", str(tool))
made(task(), tool, branches=["agent-1"])
check("under .claude/worktrees: listed only", (verdict(tool), see(tool)["why"]), ("list", "a tool made it"))
for st in ("running", "planning", "plan_ready", "parked", "ready", "inbox"):
    con.execute("UPDATE tasks SET status=? WHERE id=?", (st, t))
    check(f"its task is {st}, with no process in it: kept for now", (verdict(p), see(p)["wait"]), ("keep", True))
con.execute("UPDATE tasks SET status='done_check' WHERE id=?", (t,))
check("merged and at Done?: remove, the OK isn't waited for (#102)", verdict(p), "remove")
con.execute("UPDATE tasks SET status='done', updated_at=? WHERE id=?", (opq.now() - 7200, t))
check("closed again two hours ago: remove", verdict(p), "remove")
con.execute("UPDATE tasks SET status='ready', updated_at=? WHERE id=?", (opq.now() - 7000, t))
con.execute("UPDATE tasks SET status='done', updated_at=? WHERE id=?", (opq.now() - 60, t))
check("approved a minute ago and merged: remove, no hour's wait (#102)", verdict(p), "remove")
con.execute("DELETE FROM transitions WHERE task_id=? AND at>?", (t, opq.now() - 7100))
other = task("ready", title="more work", body=f"look at {p.name} again")
check("an open task that names the folder keeps it", (verdict(p), see(p)["why"]), ("keep", f"#{other} is open and names it"))
os.environ["OPQ_TASK"] = str(other)
check("… but not the task that carries the list out", verdict(p), "remove")
del os.environ["OPQ_TASK"]
con.execute("UPDATE tasks SET body=? WHERE id=?", (f"look at {p.name}er", other))
check("… nor a longer name", verdict(p), "remove")
proc = subprocess.Popen(["sleep", "60"], cwd=p)
time.sleep(0.2)
check("a program in it keeps it", (verdict(p), see(p)["wait"]), ("keep", True))
proc.kill(); proc.wait()
bindir = Path.home() / ".local" / "bin"
bindir.mkdir(parents=True, exist_ok=True)
(bindir / "tool").symlink_to(p / "Cargo.toml")
check("a command linked into it keeps it", (verdict(p), see(p)["why"]), ("keep", "the command tool is a link into it"))
(bindir / "tool").unlink()
real_procs, wt.processes = wt.processes, lambda: None
check("processes can't be read: kept", verdict(p), "keep")
wt.processes = real_procs

# wrong records: moved since (#19), and `--orphan -b <branch>` misread (#24)
m = Path(f"{app}-moved"); m.mkdir()
mv, tm = work(app, "moved")
g(app, "worktree", "move", str(mv), str(m / mv.name))
check("a folder moved since is found by its branch and name", see(m / mv.name)["tasks"], [tm])
orph = Path(f"{app}-wt-public")
g(app, "worktree", "add", "-q", "-b", "public", str(orph))
made(task(), app / "public", branches=["-b"])
check("an old misread --orphan record is matched", see(orph)["tasks"], [N[0]])
clash = Path(f"{app}-other-name")
g(app, "worktree", "add", "-q", "-b", "clash", str(clash))
made(task(), T / "elsewhere", branches=["clash"])
check("the same branch name alone proves nothing", verdict(clash), "list")
got = gate_rules.made_by("cd /r/app && git worktree add --orphan -b pub ../app-pub && git worktree move ../a /x/b", "/x")
check("the gate reads --orphan and move", got, {"paths": ["/r/app-pub"], "branches": ["pub"], "moves": [("/r/a", "/x/b")]})
os.environ.update(OPQ_UNATTENDED="1", OPQ_TASK="900")
gate_rules.record_made("git worktree add -b n ../n", str(app))
gate_rules.record_made(f"git worktree move ../n {T}/n2 && git worktree move ../stranger {T}/s2", str(app))
check("the record follows a move, of its own only", json.loads((STATE / "made" / "900.json").read_text())["paths"], [f"{T}/n2"])
for cmd, want in (("q worktrees", "allow"), ("q worktrees plan --with x", "allow"), ("q worktrees log", "allow"), ("q worktrees restore 3", "allow"),
                  ("q worktrees apply 1", "operator"), ("python3 /a/b/q worktrees apply 1 2>&1", "operator"), ("q worktrees sweep", "operator"),
                  ("q settings WORKTREE_CLEAN=on", "operator"), ("q settings 'WORKTREE_CLEAN=on'", "operator"), ("q settings WORKTREE_CLEAN=off", "allow")):
    v = gate_rules.classify("Bash", {"command": cmd}, str(app))
    check(f"gate: {cmd}", (v.decision, v.category if want == "operator" else ""), (want, "delete" if want == "operator" else ""))
for k in ("OPQ_UNATTENDED", "OPQ_TASK"):
    del os.environ[k]
(STATE / "made" / "900.json").unlink()

# ── build files ──────────────────────────────────────────────────────────────────────────────
b, tb = work(app, "build", None)
(b / "target" / "debug").mkdir(parents=True); (b / "target" / "debug" / "big").write_bytes(b"1" * 300_000)
con.execute("UPDATE tasks SET status='done_check' WHERE id=?", (tb,))
check("not merged and at Done?: its build files stay too", (verdict(b), see(b)["wait"]), ("keep", True))
con.execute("UPDATE tasks SET status='ready', updated_at=? WHERE id=?", (opq.now() - 7000, tb))
con.execute("UPDATE tasks SET status='done', updated_at=? WHERE id=?", (opq.now() - 60, tb))
check("approved a minute ago: they stay a while (the last approval counts)", (verdict(b), see(b)["wait"]), ("keep", True))
con.execute("DELETE FROM transitions WHERE task_id=? AND at>?", (tb, opq.now() - 7100))
con.execute("UPDATE tasks SET updated_at=? WHERE id=?", (opq.now() - 7200, tb))
shared = T / "shared_modules"; shared.mkdir(); (shared / "keep.js").write_text("1")
(b / "node_modules").symlink_to(shared)
v = see(b)
check("not merged: only its build files, a link isn't one", (v["verdict"], v["builds"], v["frees"] >= 290), ("clear", ["target"], True))
check("not idle long enough: left", (verdict(b, idle_for=3 * wt.DAY), "idle 3 days" in see(b, idle_for=3 * wt.DAY)["why"]), ("keep", True))
ok, why = wt.carry_out(con, v, "test")
check("cleared: target gone, the folder, the link and what it leads to stay",
      (ok, (b / "target").exists(), (b / "build" / "f.txt").exists(), (b / "node_modules").is_symlink(), (shared / "keep.js").exists()), (True, False, True, True, True))
(b / "sub" / "target").mkdir(parents=True); (b / "sub" / "target" / "x").write_text("1")
check("a target/ with no Cargo.toml beside it isn't a build folder", (verdict(b), see(b)["builds"]), ("keep", []))
subprocess.run(["rm", "-r", str(b / "sub")])
(b / "node_modules").unlink()
link = work(app, "linked")[0]
(link / "node_modules").symlink_to(shared)
src_, _ = work(app, "source")
(src_ / "node_modules").mkdir(); (src_ / "node_modules" / "m.js").write_text("1")
check("merged with a linked node_modules: remove", verdict(link), "remove")
ok, _ = wt.carry_out(con, see(link), "test")
check("… the link goes, not what it leads to", (ok, link.exists(), (shared / "keep.js").exists()), (True, False, True))
(b / "node_modules").symlink_to(src_ / "node_modules")
check("another folder links to its node_modules: kept", (verdict(src_), see(src_)["why"]), ("keep", "app-wt-build links to its node_modules"))
(b / "node_modules").unlink()

# ── Python environments and tool caches (#76) ────────────────────────────────────────────────
def put(at, rel, text="1"):
    f = Path(at, rel)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(text)
    return f


def rm(*ps):
    subprocess.run(["rm", "-rf", *map(str, ps)], check=True)


def package(site, name, files):
    """A package as pip and uv install it: its files, and a RECORD with the size and hash of each."""
    rows = []
    for rel, text in files.items():
        put(site, rel, text)
        rows.append(f"{rel},sha256={base64.urlsafe_b64encode(hashlib.sha256(text.encode()).digest()).rstrip(b'=').decode()},{len(text.encode())}")
    put(site, f"{name}-1.0.dist-info/RECORD", "\n".join([*rows, f"{name}-1.0.dist-info/RECORD,,"]) + "\n")


ACTIVATE = 'VIRTUAL_ENV="/x/.venv"\nexport VIRTUAL_ENV\n_OLD_VIRTUAL_PATH="$PATH"\nPATH="$VIRTUAL_ENV/bin:$PATH"\nexport PATH\n    PS1="(.venv) ${PS1:-}"\n    export PS1\n'


def venv(at):
    """What uv makes, small: names in it look private (cacert.pem, credentials.py, a .csv), as in every real one."""
    at = Path(at)
    put(at, "pyvenv.cfg", "home = /usr/bin\n"); put(at, "CACHEDIR.TAG"); put(at, ".gitignore", "*"); put(at, ".lock", "")
    put(at, "bin/activate", ACTIVATE); put(at, "bin/activate.fish", 'set -gx VIRTUAL_ENV "/x"\n'); put(at, "bin/activate_this.py")
    (at / "bin/python").symlink_to("/usr/bin/python3")
    site = at / "lib/python3.12/site-packages"
    package(site, "certifi", {"certifi/__init__.py": "x = 1\n", "certifi/cacert.pem": "CERT\n", "../../../bin/tool": "#!/x\n"})
    package(site, "botocore", {"botocore/credentials.py": "y = 1\n", "botocore/data/t.csv": "1,2\n"})
    put(site, "botocore/__pycache__/credentials.cpython-312.pyc"); put(site, "_virtualenv.py"); put(site, "_virtualenv.pth")
    return site


py = repo("py")
commit(py, ".gitignore", ".env\n*.pem\n*.sqlite3\ndata/\nmedia/\nbackend/.venv/\nvenv/\n.venv\n__pycache__/\n.mypy_cache/\n")
commit(py, "backend/pyproject.toml", "[project]\n")
e, _ = work(py, "env")
site = venv(e / "backend/.venv")
check("a real .venv beside a pyproject is made again, and the reason says it goes", (verdict(e), see(e)["why"]), ("remove", "merged into main; backend/.venv goes too"))
check("… when not merged it is no build folder to clear", (see(e)["builds"], see(e)["junk"]), ([], ["backend/.venv"]))
held = lambda *what: "merged into main, but it holds " + ", ".join(what) + ", which git ignores"  # noqa: E731
for rel in (".env", "lib/python3.12/site-packages/certifi/mine.pem", "data/x.bin", "src/mylib/main.py", "notes.txt", "pip.conf", "bin/mine.sh"):
    f = put(e, f"backend/.venv/{rel}")
    check(f".venv with {rel} of its own keeps it, by name", (verdict(e), see(e)["why"]), ("keep", held(f"backend/.venv/{rel}")))
    f.unlink()
check("… and without them it goes again", verdict(e), "remove")
f = put(site, "certifi/cacert.pem", "CERT\nMINE\n")
check("a package's key file that was changed keeps it", (verdict(e), "certifi/cacert.pem" in see(e)["why"]), ("keep", True))
put(site, "certifi/cacert.pem", "CERZ\n")
check("… also at the same size", (verdict(e), "certifi/cacert.pem" in see(e)["why"]), ("keep", True))
put(site, "certifi/cacert.pem", "CERT\n")
put(site, "certifi/__init__.py", "x = 12345\n")
check("a package file someone changed keeps it", (verdict(e), "certifi/__init__.py" in see(e)["why"]), ("keep", True))
put(site, "certifi/__init__.py", "x = 1\n")
for name, line in (("activate", "export STRIPE_KEY=abc\n"), ("activate", "STRIPE_KEY=abc\n"), ("activate.fish", "set -gx STRIPE_KEY abc\n")):
    was = (e / "backend/.venv/bin" / name).read_text()
    put(e, f"backend/.venv/bin/{name}", was + line)
    check(f"a key written into bin/{name} keeps it: {line.strip()}", (verdict(e), f"bin/{name}" in see(e)["why"]), ("keep", True))
    put(e, f"backend/.venv/bin/{name}", was)
if os.getuid():
    shut = put(e, "backend/.venv/lib/closed/x").parent
    shut.chmod(0)
    check("a folder in it that can't be read keeps it", (verdict(e), see(e)["why"]), ("keep", held("backend/.venv (not all of it can be read)")))
    shut.chmod(0o755); rm(shut)
for i in range(9):
    put(e, f"backend/.venv/src/lib/{i}.py")
check("many files of its own: five by name, the rest counted",
      see(e)["why"], held(*(f"backend/.venv/src/lib/{i}.py" for i in range(5)), "4 more in backend/.venv"))
check("… all of them in the list for a program", len(see(e)["blocks"]), 9)
rm(e / "backend/.venv/src")
(e / "backend/.venv/pyvenv.cfg").rename(e / "cfg")
rm(e / "cfg")
check("a .venv with no pyvenv.cfg isn't one", (verdict(e), see(e)["why"]), ("keep", held("backend/.venv (no pyvenv.cfg in it)")))
rm(e / "backend/.venv")
venv(e / "venv")
check("a venv with nothing beside it to make it from", (verdict(e), see(e)["why"]), ("keep", held("venv (no requirements, pyproject or lock file beside it)")))
rm(e / "venv")
for name in ("requirements.txt", "requirements-dev.txt", "uv.lock", "poetry.lock", "Pipfile.lock"):
    w_, _ = work(py, "with-" + name.replace(".", "-"), files=(f"../svc-{name}/{name}",))
    venv(w_ / f"svc-{name}/venv")
    check(f"a venv beside {name} is made again", verdict(w_), "remove")
(e / "backend/.venv").symlink_to(py / "nowhere")
check("a .venv that is a link to nothing keeps it", verdict(e), "keep")
(e / "backend/.venv").unlink()
venv(T / "shared-env")
(e / "backend/.venv").symlink_to(T / "shared-env")
check("a .venv that is a link to a real one: only the link goes", verdict(e), "remove")
(e / "backend/.venv").unlink()

# caches: whole, and file by file (the tool writes its own .gitignore into them, so git lists what is inside)
put(e, ".ruff_cache/.gitignore", "*\n"); put(e, ".ruff_cache/CACHEDIR.TAG"); put(e, ".ruff_cache/0.17.8/12345678901234567")
put(e, "backend/.pytest_cache/.gitignore", "*\n"); put(e, "backend/.pytest_cache/README.md"); put(e, "backend/.pytest_cache/CACHEDIR.TAG")
put(e, "backend/.pytest_cache/v/cache/nodeids"); put(e, "backend/.pytest_cache/v/cache/lastfailed")
put(e, ".mypy_cache/3.12/credentials.data.json"); put(e, ".mypy_cache/3.12/app/secret.meta.json"); put(e, ".mypy_cache/3.12/cache.db")
put(e, "backend/__pycache__/credentials.cpython-312.pyc")
check("git lists some caches file by file", any(rel.startswith(".ruff_cache/") and len(rel) > 12 for _, rel in wt.status(str(e))))
check("tool caches are made again, listed whole or file by file", (verdict(e), see(e)["why"]), ("remove", "merged into main"))
for rel in (".ruff_cache/.env", ".ruff_cache/0.17.8/key.pem", "backend/.pytest_cache/v/dump.sqlite3", ".mypy_cache/data/rows.bin",
            "backend/__pycache__/notes.txt", ".mypy_cache/id_rsa", "backend/.pytest_cache/v/id_rsa"):
    f = put(e, rel)
    check(f"{rel} in a cache keeps it, by name", (verdict(e), see(e)["why"]), ("keep", held(rel)))
    rm(f)
rm(e / ".mypy_cache/data")
check("… and without them it goes again", verdict(e), "remove")

put(q, "dist/a.js"); put(q, ".turbo/.gitignore", "*\n"); put(q, ".turbo/x.log")
check("dist and .turbo are made again", verdict(q), "remove")
for rel in ("dist/key.pem", ".turbo/.env"):
    f = put(q, rel)
    check(f"… not with {rel} in it", (verdict(q), see(q)["why"]), ("keep", held(rel)))
    rm(f)
rm(q / "dist", q / ".turbo")

# every blocker by name; what git doesn't ignore
venv(e / "backend/.venv")
put(e, ".env"); put(e, "media/a.png"); put(e, "backend/db.sqlite3"); put(e, "backend/.venv/token.pem")
check("every ignored thing in the way is named, not what is made again",
      (verdict(e), see(e)["why"]), ("keep", held(".env", "backend/.venv/token.pem", "backend/db.sqlite3", "media")))
for x in (".env", "media/a.png", "backend/db.sqlite3", "backend/.venv/token.pem"):
    put(py, x)
check("the main folder has the same: only for files it can compare", see(e)["why"].endswith("(the main folder has the same)"), False)
rm(e / "media")
check("… said when all of them are", (see(e)["why"].endswith("(the main folder has the same)"), verdict(e, allow=[str(e)])), (True, "remove"))
rm(e / ".env", e / "backend/db.sqlite3", e / "backend/.venv/token.pem")
for i in range(8):
    put(e, f"s{i}/media/x")
check("eight ignored folders: all eight by name", see(e)["why"], held(*(f"s{i}/media" for i in range(8))))
rm(*(e / f"s{i}" for i in range(8)))
commit(py, "tool/.ruff_cache/kept.txt"); g(e, "merge", "-q", "main")
put(e, "tool/.ruff_cache/new.txt")
check("an untracked file in a cache folder keeps it", (verdict(e), "never saved to git" in see(e)["why"]), ("keep", True))
rm(e / "tool/.ruff_cache/new.txt")
put(e, "tool/.ruff_cache/kept.txt", "changed")
check("an uncommitted change in a cache folder keeps it", (verdict(e), see(e)["why"]), ("keep", "1 change not committed"))
g(e, "checkout", "-q", ".")
ahead, _ = work(py, "env-ahead", None)
venv(ahead / "backend/.venv")
check("not merged, with a .venv and caches: kept whole", (verdict(ahead), see(ahead)["why"], see(ahead)["frees"]), ("keep", "1 commit not in main", 0))

# off limits stays off limits
commit(big, "pyproject.toml"); commit(big, ".gitignore", ".venv/\n")
b3, _ = work(big, "env")
venv(b3 / ".venv")
check("a repo off limits, with a .venv: listed only", (verdict(b3), see(b3)["why"]), ("list", "a bigco repo"))
tool2 = py / ".claude" / "worktrees" / "agent-2"
g(py, "worktree", "add", "-q", "-b", "agent-2", str(tool2))
made(task(), tool2, branches=["agent-2"])
venv(tool2 / "backend/.venv")
check("under .claude/worktrees, with a .venv: listed only", (verdict(tool2), see(tool2)["why"]), ("list", "a tool made it"))
for x in (b3, tool2):
    v = see(x)
    check("… and carrying it out does nothing", (wt.carry_out(con, v, "test")[0], x.exists()), (False, True))

# for real: the folder goes with its .venv and caches, the branch stays, nothing is forced
asked, real_git = [], wt.run_git
wt.run_git = lambda at, *a, **k: (asked.append(a), real_git(at, *a, **k))[1]
v, tip = see(e), g(e, "rev-parse", "HEAD")
put(e, "backend/.venv/.env")
check("a .env that came after the look: left alone", (wt.carry_out(con, v, "test")[0], (e / "backend/.venv/.env").exists()), (False, True))
rm(e / "backend/.venv/.env")
check("the folder goes with its .venv", (wt.carry_out(con, v, "test")[0], e.exists()), (True, False))
check("… never forced", ([a for a in asked if a[:2] == ("worktree", "remove")], [a for a in asked if {"--force", "-f"} & set(a)]),
      ([("worktree", "remove", "--", str(e))], []))
check("… its branch stays", g(py, "rev-parse", "env"), tip)
wt.run_git = real_git

# the weekly line
row = lambda name, why, kb=1024, verdict="keep", wait=False, **kw: {"path": f"/r/{name}", "why": why, "kb": kb, "frees": 0, "verdict": verdict, "wait": wait, **kw}  # noqa: E731
rows = [row("a-wt-1", "1 commit not in main"), row("b-wt-2", held(".env", "media", "x", "y"), 2048, short="holds .env, media and 2 more"),
        row("c-wt-3", "2 commits not in main", verdict="clear"), row("d-wt-4", "#9 is still open", wait=True), row("e-wt-5", "a bigco repo", verdict="list")]
check("the weekly line names each finished folder kept, and why", wt.weekly_line(rows, "on"),
      "3 finished work folders are kept, 4 MB: b-wt-2 (holds .env, media and 2 more); a-wt-1 (1 commit not in main); c-wt-3 (2 commits not in main). "
      "More: q worktrees")
many = wt.weekly_line([row(f"x-wt-{i}", "1 commit not in main") for i in range(14)], "on")
check("… ten at most, the rest counted, on one line", (many.count("x-wt-"), "; and 4 more." in many, "\n" in many), (10, True, False))
check("… nothing kept, nothing said", wt.weekly_line(rows[3:], "on"), None)
k_, _ = work(py, "short")
put(k_, ".env"); put(k_, "media/a"); put(k_, "data/b"); put(k_, "x.sqlite3")
check("a folder's short reason, for that line", see(k_)["short"], "holds .env, data and 2 more")

# ── the list, and carrying it out ────────────────────────────────────────────────────────────
con.execute("DELETE FROM worktree_log")


def run(*a):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = wt.main(list(a), con)
    return code, out.getvalue()


late, tl = work(app, "late")
stay, _ = work(app, "stay")
gone_dir, _ = work(app, "vanished")
subprocess.run(["rm", "-rf", str(gone_dir)])
head_p = g(p, "rev-parse", "HEAD")
code, out = run("plan")
check("plan: a numbered list and its page, nothing touched", (code, "list 1: frees about" in out, (T / "data/worktrees/1.html").exists(), p.exists()), (0, True, True, True))
(late / "new.txt").write_text("x")  # after the list was made
code, out = run("apply", "1", "--skip", stay.name)
check("apply: the merged one goes", p.exists(), False)
check("… one that changed since the list is left, and it says so", (late.exists(), "left alone" in out), (True, True))
check("… and one the operator left out", stay.exists())
check("… branches stay", g(app, "rev-parse", "plain"), head_p)
check("… not-merged, listed-only and untracked ones are all there", [x.exists() for x in (p3, own, b1, tool, det)], [True] * 5)
check("the record of a folder gone is dropped", str(gone_dir) in g(app, "worktree", "list"), False)
ev = con.execute("SELECT text FROM events WHERE task_id=? AND kind='worktree'", (t,)).fetchone()
check("its task's timeline says so", (ev["text"].split("\n")[0], [x["title"] for x in opq.task_timeline(con, t)["entries"]][-1]), ("Removed 1 work folder",) * 2)
try:
    run("apply", "99")
    check("a list that isn't there", False)
except SystemExit as e:
    check("a list that isn't there is refused", "no list 99" in str(e))
row = con.execute("SELECT * FROM worktree_log WHERE path=? AND action='removed'", (str(p),)).fetchone()
check("the log keeps branch, commit, reason", (row["branch"], row["head"], row["reason"], row["state"], row["by_"]), ("plain", head_p, "merged into main", "done", "list 1"))
code, out = run("restore", str(row["id"]))
check("restore: back on its branch at the same commit", (code, g(p, "rev-parse", "HEAD"), g(p, "symbolic-ref", "--short", "HEAD")), (0, head_p, "plain"))
check("… twice is refused", wt.restore(con, row["id"])[0], False)
check("… and it isn't taken again at once", (verdict(p), see(p)["wait"]), ("keep", True))
con.execute("UPDATE worktree_log SET restored_at=? WHERE id=?", (opq.now() - 4 * wt.DAY, row["id"]))
check("… after three days it may be", verdict(p), "remove")
wt.carry_out(con, see(p), "test")
g(app, "branch", "-f", "plain", "main")
row = con.execute("SELECT * FROM worktree_log WHERE path=? ORDER BY id DESC", (str(p),)).fetchone()
ok, why = wt.restore(con, row["id"])
check("its branch has moved on: back at the old commit, and it says so", (ok, g(p, "rev-parse", "HEAD"), "has moved on" in why), (True, head_p, True))
check("log prints", run("log")[0], 0)

# gone records: one that isn't safe keeps them all
r2 = repo("norec")
w1, _ = work(r2, "one")
stranger = Path(f"{r2}-x"); g(r2, "worktree", "add", "-q", "-b", "stranger", str(stranger))
subprocess.run(["rm", "-rf", str(w1), str(stranger)])
check("a stranger's gone record in the repo: none are dropped", len(wt.drop_records(con, wt.scan(con), "test")), 0)
check("… both still listed", g(r2, "worktree", "list").count("\n"), 2)

# ── the tick: every ten minutes for a merge, once a day, once a week ──────────────────────────
opq.kv_set(con, "worktrees_daily_at", opq.now())
c1, t1 = work(app, "closing", status="running", ago=9000)
c2, t2 = work(app, "closing2", None, status="running", ago=9000)
opq.update(con, t1, status="done"); opq.update(con, t2, status="done")
lines = wt.tick(con)
check("approved just now: the merged one goes, the other stays", (c1.exists(), c2.exists(), any(c1.name in x for x in lines)), (False, True, True))
check("… and so does older merged work", stay.exists(), False)

# a redo gets its folder back before the session starts
spec = importlib.util.spec_from_loader("qd", importlib.machinery.SourceFileLoader("qd", str(HERE / "q-dispatch")))
qd = importlib.util.module_from_spec(spec); spec.loader.exec_module(qd)
started = []
qd.rc = lambda cmd, acct, env: (started.append(c1.exists()), subprocess.CompletedProcess(cmd, 1, "", "stop here"))[1]
qd.log = lambda s: None
opq.update(con, t1, status="ready", resume_prompt="fix it", session=f"q{t1}-t")
qd.launch(con, opq.config(), opq.get_task(con, t1), "main")
check("a redo: the folder is back when the session starts", (started, g(c1, "symbolic-ref", "--short", "HEAD")), ([True], "closing"))
check("… and the timeline says so", con.execute("SELECT count(*) FROM events WHERE task_id=? AND text LIKE 'Put back 1 work folder%'", (t1,)).fetchone()[0], 1)

old, _ = work(app, "old", ago=4 * wt.DAY)
young, _ = work(app, "young", ago=2 * wt.DAY)
undone, _ = work(app, "undone", None, ago=2 * wt.DAY)
config(WORKTREE_CLEAN="list")
opq.kv_set(con, "worktrees_daily_at", 0); opq.kv_set(con, "worktrees_weekly_at", opq.now() - 8 * wt.DAY)
wt.tick(con)
line = [m["text"] for m in opq.front_pending(con) if m["kind"] == "worktrees"]
check("List only: nothing goes, one weekly line", (old.exists(), len(line), "could be cleaned up" in line[0] and "List only" in line[0]), (True, 1, True))
check("… no off-limits repo in it", "bigco" in line[0].lower(), False)
config(WORKTREE_CLEAN="off")
opq.kv_set(con, "worktrees_daily_at", 0)
check("Off: nothing at all", (wt.tick(con), opq.kv_get(con, "worktrees_daily_at")), ([], "0"))
config(WORKTREE_CLEAN="yes please")
check("a word it doesn't know is List only", wt.mode(), "list")
config()
opq.kv_set(con, "worktrees_merge_at", opq.now())
check("On: the daily check takes what is merged, however lately", (bool(wt.tick(con)), old.exists(), young.exists(), undone.exists()), (True, False, False, True))
check("… and once a day", wt.tick(con), [])
big_b, _ = work(app, "bigbuild", None, ago=9 * wt.DAY)
put(big_b, "target/big", "1" * 3_000_000)
touched, wt.last_touched = wt.last_touched, lambda *a: 0
kb = next(v for v in wt.sweep(con)[1] if v["path"] == str(big_b))["kb"]
wt.last_touched = touched
check("build files cleared by the daily check: the size it reports is what is left", ((big_b / "target").exists(), kb < 1000), (False, True))
opq.kv_set(con, "worktrees_daily_at", 0)
wt.tick(con, dry=True)
check("a dry tick does nothing", opq.kv_get(con, "worktrees_daily_at"), "0")

check("defaults: a new install only lists", (opq.setting_default("WORKTREE_CLEAN"), opq.setting_default("WORKTREE_DAYS")), ("list", "3"))
check("settings: the two in Queue, the rest in the file only", (opq.validate_settings({"WORKTREE_CLEAN": "on", "WORKTREE_DAYS": "5"}),
                                                                 sorted(opq.validate_settings({"WORKTREE_MAIN": "a=b", "WORKTREE_LIST_ONLY": ""}))), ({}, ["WORKTREE_LIST_ONLY", "WORKTREE_MAIN"]))
print("worktrees: " + ("all passed" if not fails else f"{fails} failed"))
sys.exit(1 if fails else 0)
