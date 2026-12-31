#!/usr/bin/env python3
"""#43 Phase 3: workspaces. A task belongs to one: a folder plus its defaults (what goes there, a preferred account,
a tracker, how changes are made, a colour). The first is made on upgrade from the session tools' PROJECT_DIR and
every task joins it; a task in another workspace launches in that folder with that workspace's tracker text and
change rule, preferring its account; adding one checks the folder and trusts it on every account.
Against a throwaway queue, with the launcher stubbed. Run: tests/sandbox.sh python3 tests/test_workspaces.py"""
import os as _o, pwd as _pw, sys as _s  # #430 home guard: tests write fake logins under HOME, so never a real one
_h, _sb = _o.path.realpath(_o.environ.get("HOME") or "/nonexistent"), _o.path.realpath(_o.environ.get("SANDBOX") or "/nonexistent")
if not _o.environ.get("SANDBOX") or not (_h + "/").startswith(_sb + "/") or _h == _o.path.realpath(_pw.getpwuid(_o.getuid()).pw_dir):
    raise SystemExit("REFUSING to run %s: it writes fake logins under HOME (%s). Run it in a sandbox: tests/sandbox.sh python3 %s (or tests/run-unit.sh <name>)" % (_s.argv[0], _h, _s.argv[0]))
import os
import sqlite3
import subprocess
import sys
import tempfile
import time
from importlib.machinery import SourceFileLoader
from pathlib import Path

T = Path(tempfile.mkdtemp())
HOME = T / "home"
(HOME / ".config/varys-sessions").mkdir(parents=True)
PROJ = HOME / "work" / "agent-home"
PROJ.mkdir(parents=True)
(PROJ / "CLAUDE.md").write_text("# rules\n")
(HOME / ".config/varys-sessions/config").write_text(f"PROJECT_DIR={PROJ}\n")
os.environ.update(HOME=str(HOME), OPQ_DB=f"{T}/q.db", OPQ_STATE=f"{T}/state", OPQ_CONFIG=f"{T}/config", OPQ_DATA=str(T / "data"),
                  OPQ_NO_KICK="1")
for k in ("OPQ_ROLE", "OPQ_TASK", "OPQ_SESSION", "OPQ_UNATTENDED"):
    os.environ.pop(k, None)
Path(f"{T}/config").write_text(f"ACCOUNTS=main={HOME}/.claude,second={HOME}/.claude2\nPROJECT_TRACKER=beads\n"
                               f"WORKSPACE_NAME=Agent home\nTRUST_DIRS={PROJ}\n")
HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
sys.argv = ["q-dispatch"]
import opq  # noqa: E402

fails = 0


def check(name, ok, got=None):
    global fails
    if not ok:
        fails += 1
        print(f"FAIL {name}" + (f": got {got!r}" if got is not None else ""))


def q(*args, env=None):
    return subprocess.run([sys.executable, str(HERE / "q"), *args], capture_output=True, text=True, env={**os.environ, **(env or {})})


# ── the upgrade: one default workspace, every task in it ─────────────────────────────────────
Path(T / "data").mkdir()
old = sqlite3.connect(f"{T}/q.db")
old.executescript(opq.SCHEMA)
now = time.time()
for i, (title, d, st) in enumerate((("plain one", None, "done"), ("typed folder", str(HOME / "elsewhere"), "done"), ("open one", None, "ready")), 1):
    old.execute("INSERT INTO tasks(id, title, status, dir, created_at, updated_at) VALUES (?,?,?,?,?,?)", (i, title, st, d, now, now))
old.commit()
old.close()
con = opq.db()
ws = opq.workspaces(con)
check("the upgrade makes one workspace", len(ws) == 1, ws)
d = ws[0]
check("… named by WORKSPACE_NAME, in PROJECT_DIR", (d["name"], d["folder"]) == ("Agent home", str(PROJ)), d)
check("… the default, with the queue's tracker", d["is_default"] == 1 and d["tracker"] == "beads" and d["changes"] == "worktree", d)
rows = con.execute("SELECT id, workspace, dir FROM tasks ORDER BY id").fetchall()
check("every task joins it", all(r["workspace"] == d["id"] for r in rows), [tuple(r) for r in rows])
check("a typed folder stays an override", rows[1]["dir"] == str(HOME / "elsewhere"))
con2 = opq.db()
check("a second open makes no second default", len(opq.workspaces(con2)) == 1)

# ── adding a workspace: the folder is checked, then trusted on every account ──────────────────
PKG = HOME / "src" / "pkg"
PKG.mkdir(parents=True)
subprocess.run(["git", "init", "-q", "-b", "main", str(PKG)], check=True)
subprocess.run(["git", "-C", str(PKG), "remote", "add", "origin", "https://github.com/example-org/pkg.git"], check=True)
c = opq.workspace_check(str(PKG))
check("check: the folder is fine", c["ok"] and c["git"] and c["git"]["branch"] == "main" and "example-org/pkg" in c["git"]["origin"], c)
check("check: no CLAUDE.md is said, not refused", c["ok"] and c["claude_md"] is False, c)
for bad, why in ((str(T / "nope"), "exist"), ("/", "/"), (str(HOME), "home"), (str(PROJ / "sub"), "inside"), ("/usr", "own")):
    if bad == "/usr" and os.getuid() == 0:
        continue  # root owns it
    if bad.endswith("sub"):
        (PROJ / "sub").mkdir(exist_ok=True)
    r = opq.workspace_check(bad)
    check(f"check refuses {bad}", not r["ok"] and why in r["why"].lower(), r)
r = q("ws", "add", "Pkg", str(PKG), "--about", "the package: its queue and dashboard", "--account", "second", "--tracker", "none",
      "--changes", "branch", "--colour", "#5b6cd9")
check("q ws add", r.returncode == 0, r.stderr + r.stdout)
check("… says what it found", "CLAUDE.md" in r.stdout and "main" in r.stdout, r.stdout)
pkg = next(w for w in opq.workspaces(con) if w["name"] == "Pkg")
check("… stored with its defaults", (pkg["folder"], pkg["account"], pkg["tracker"], pkg["changes"], pkg["colour"], pkg["is_default"]) ==
      (str(PKG), "second", "none", "branch", "#5b6cd9", 0), pkg)
check("… trusted on every account", opq.under_trust_dirs(str(PKG / "deep")), opq.config().get("TRUST_DIRS"))
r = q("ws", "add", "Pkg", str(HOME / "src"))
check("a taken name is refused", r.returncode != 0, r.stdout)
r = q("ws", "add", "Twice", str(PKG))
check("a folder already a workspace is refused", r.returncode != 0, r.stdout)
r = q("ws", "add", "Bad", "/", env={})
check("q ws add refuses /", r.returncode != 0, r.stdout)
r = q("ws", "add", "X", str(PKG), env={"OPQ_ROLE": "worker", "OPQ_TASK": "3"})
check("a worker can't add a workspace", r.returncode != 0, r.stdout)
r = q("ws", "ls")
check("q ws ls lists both, the default marked", "Agent home" in r.stdout and "Pkg" in r.stdout and "default" in r.stdout, r.stdout)

# ── tasks pick a workspace ────────────────────────────────────────────────────────────────────
r = q("add", "fix the dashboard links", "--go", "--workspace", "pkg")
t4 = con.execute("SELECT * FROM tasks ORDER BY id DESC").fetchone()
check("q add --workspace (by name, any case)", t4["workspace"] == pkg["id"], dict(t4))
check("… and says where", "Pkg" in r.stdout, r.stdout)
q("add", "a home thing", "--go")
t5 = con.execute("SELECT * FROM tasks ORDER BY id DESC").fetchone()
check("no --workspace: the default", t5["workspace"] == d["id"])
r = q("add", "x", "--workspace", "nowhere")
check("an unknown workspace is refused", r.returncode != 0, r.stdout)
q("set", str(t5["id"]), "workspace=Pkg")
check("q set workspace=<name>", con.execute("SELECT workspace FROM tasks WHERE id=?", (t5["id"],)).fetchone()[0] == pkg["id"])
q("set", str(t5["id"]), "workspace=Agent home")

# ── the dispatcher uses the task's workspace ──────────────────────────────────────────────────
qd = SourceFileLoader("qdispatch", str(HERE / "q-dispatch")).load_module()
calls = []
qd.rc = lambda cmd, acct=None, env=None, timeout=180: calls.append((cmd, acct, env)) or subprocess.CompletedProcess(cmd, 0, "", "")
qd.log = lambda m: None
qd.opq.open_sessions = lambda: {}
cfg = opq.config()


def launched(tid, acct="main"):
    calls.clear()
    t = opq.get_task(con, tid)
    qd.launch(con, cfg, t, acct)
    cmd = calls[-1][0]
    prompt = cmd[cmd.index("--prompt") + 1]
    if "in a file:" in prompt:
        prompt = Path(prompt.split("in a file: ")[1].split(" .")[0]).read_text()
    return {"dir": cmd[cmd.index("--dir") + 1], "trust": "--trust" in cmd, "prompt": prompt}


L4 = launched(t4["id"])
check("a task in a second workspace launches in its folder", L4["dir"] == str(PKG), L4["dir"])
check("… trusted", L4["trust"])
check("… with its tracker text (none: no beads)", "bead" not in L4["prompt"], L4["prompt"][:400])
check("… and its change rule", "a branch of your own" in L4["prompt"] and "worktree" not in L4["prompt"].split("Work on")[1][:80], L4["prompt"][:600])
L5 = launched(t5["id"])
check("a task in the default launches in its folder", L5["dir"] == str(PROJ), L5["dir"])
check("… with beads", "a bead at pickup" in L5["prompt"], L5["prompt"][:500])
check("… and a worktree", "worktree" in L5["prompt"], L5["prompt"][:500])
q("set", str(t4["id"]), f"dir={HOME / 'other'}")
check("--dir still overrides", launched(t4["id"])["dir"] == str(HOME / "other"))
con.execute("UPDATE tasks SET dir=NULL WHERE id=?", (t4["id"],))

# a preferred account is soft: first when it has room, never a block
qd.launch = lambda con_, cfg_, t, acct: calls.append(("launch", t["id"], acct)) or True
view = lambda sec_ok: [{"name": "main", "policy": {"launch": True, "why": ""}, "cap": 2},  # noqa: E731
                       {"name": "second", "policy": {"launch": sec_ok, "why": "full" if not sec_ok else ""}, "cap": 2}]
order = qd.prefer_workspace_account(con, opq.get_task(con, t4["id"]), view(True))
check("its workspace's account goes first", [v["name"] for v in order] == ["second", "main"], [v["name"] for v in order])
order = qd.prefer_workspace_account(con, opq.get_task(con, t5["id"]), view(True))
check("no preference: the usual order", [v["name"] for v in order] == ["main", "second"], [v["name"] for v in order])

# ── rename, default, remove ───────────────────────────────────────────────────────────────────
r = q("ws", "rename", "Pkg", "Package")
check("q ws rename", r.returncode == 0 and any(w["name"] == "Package" for w in opq.workspaces(con)), r.stdout + r.stderr)
r = q("ws", "rm", "Package")
check("a workspace with open tasks can't be removed", r.returncode != 0 and "open" in (r.stdout + r.stderr), r.stdout + r.stderr)
r = q("ws", "default", "Package")
check("q ws default", r.returncode == 0 and opq.default_workspace(con)["name"] == "Package", r.stdout + r.stderr)
q("ws", "default", "Agent home")
con.execute("UPDATE tasks SET status='done' WHERE id=?", (t4["id"],))
r = q("ws", "rm", "Package")
check("… once they're finished it can", r.returncode == 0 and not any(w["name"] == "Package" for w in opq.workspaces(con)), r.stdout + r.stderr)
check("… and a finished task keeps its name", opq.task_workspace(con, opq.get_task(con, t4["id"]))["name"] == "Package")
r = q("ws", "rm", "Agent home")
check("the default can't be removed", r.returncode != 0, r.stdout)

# ── Varys sees them, to pick by the task's words ─────────────────────────────────────────
q("ws", "add", "Pkg2", str(PKG), "--about", "the package")
snap = opq.snapshot(con)
check("the snapshot lists the workspaces with what goes there", "Pkg2" in snap and "the package" in snap and "Agent home" in snap, snap[-800:])

print("ok" if not fails else f"{fails} failed")
sys.exit(1 if fails else 0)
