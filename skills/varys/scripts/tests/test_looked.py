#!/usr/bin/env python3
"""A worker whose task made something to look at opens the finished thing before q done, and shows it.

Run: tests/sandbox.sh python3 tests/test_looked.py"""
import os as _o, pwd as _pw, sys as _s  # #430 home guard: tests write fake logins under HOME, so never a real one
_h, _sb = _o.path.realpath(_o.environ.get("HOME") or "/nonexistent"), _o.path.realpath(_o.environ.get("SANDBOX") or "/nonexistent")
if not _o.environ.get("SANDBOX") or not (_h + "/").startswith(_sb + "/") or _h == _o.path.realpath(_pw.getpwuid(_o.getuid()).pw_dir):
    raise SystemExit("REFUSING to run %s: it writes fake logins under HOME (%s). Run it in a sandbox: tests/sandbox.sh python3 %s (or tests/run-unit.sh <name>)" % (_s.argv[0], _h, _s.argv[0]))
import os
import subprocess
import sys
import tempfile
import time
from importlib.machinery import SourceFileLoader
from pathlib import Path

T = tempfile.mkdtemp(prefix="learn-")
HERE = Path(__file__).resolve().parent.parent
os.environ.update(OPQ_DB=f"{T}/q.db", OPQ_STATE=f"{T}/state", OPQ_CONFIG=f"{T}/config", OPQ_DATA=T, OPQ_NO_KICK="1")
for k in ("OPQ_ROLE", "OPQ_TASK", "OPQ_SESSION", "OPQ_UNATTENDED"):
    os.environ.pop(k, None)
Path(T, "main").mkdir()
Path(T, "config").write_text(f"ACCOUNTS=main={T}/main\nGODFATHER_ACCOUNT=main\nCLAUDE_BIN={T}/fake-claude\nWORKTREE_CLEAN=off\n")
sys.path.insert(0, str(HERE))
sys.argv = ["q-dispatch"]
import opq  # noqa: E402

fails = 0


def check(name, got, detail=""):
    global fails
    if not got:
        fails += 1
        print(f"FAIL {name}", detail if detail != "" else "")


def q(*args, role=None, task=None):
    env = {k: v for k, v in os.environ.items() if k not in ("OPQ_ROLE", "OPQ_TASK")}
    if role:
        env["OPQ_ROLE"] = role
    if task:
        env["OPQ_TASK"] = str(task)
    r = subprocess.run([sys.executable, str(HERE / "q"), *map(str, args)], capture_output=True, text=True, env=env)
    return r.returncode, (r.stdout + r.stderr).strip()


con = opq.db()


def add(i):
    t = opq.now() - 600
    con.execute("INSERT INTO tasks(id, title, status, stake, hands, size, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?)",
                (i, f"task {i}", "running", "build", "solo", "S", t, t))
    con.execute("INSERT INTO events(task_id, at, kind, actor, text) VALUES (?,?,'worker-started','dispatcher','')", (i, t))


def done(i, *more, role="worker"):
    return q("done", i, "--outcome", "Twenty plants listed", *more, role=role, task=i)


page, shot, old, empty = (Path(T, n) for n in ("report.html", "shot.png", "old.png", "empty.png"))
page.write_text("<title>Planting list</title><table></table>")
shot.write_bytes(b"\x89PNG new")
old.write_bytes(b"\x89PNG old")
os.utime(old, (time.time() - 9000,) * 2)
empty.write_bytes(b"")
SAW = "Twenty plants: twenty rows, first is beans"

add(1)
rc, out = done(1)
check("nothing to look at: as before", rc == 0, out)

add(31)
q("page", page, role="worker", task=31)
rc, out = done(31)
check("a page nobody looked at stops q done", rc != 0 and "Planting list" in out and "--checked" in out, out)
check("…and nothing changed", opq.get_task(con, 31)["status"] == "running" and not opq.get_task(con, 31)["report"])
for name, args in {"no proof": ["--checked", SAW], "no words": ["--proof", shot], "not ask: saw": ["--checked", "looks good", "--proof", shot],
                   "a proof from before this run": ["--checked", SAW, "--proof", old], "an empty proof": ["--checked", SAW, "--proof", empty],
                   "a missing proof": ["--checked", SAW, "--proof", f"{T}/none.png"], "a bare --no-look": ["--no-look", "ok"],
                   "both": ["--no-look", "it is only a log file", "--checked", SAW, "--proof", shot]}.items():
    rc, out = done(31, *args)
    check(f"refused: {name}", rc != 0 and opq.get_task(con, 31)["status"] == "running", out)
rc, out = done(31, "--checked", SAW, "--checked", "Shade plants: <b>four</b> rows", "--proof", shot)
t = opq.get_task(con, 31)
check("looked at, with proof: it goes through", rc == 0 and t["status"] == "done_check", out)
check("the report says what was seen", "Checked in the finished version" in t["report"] and SAW in t["report"], t["report"])
import opq_pages  # noqa: E402
pages = {p["slug"]: p for p in opq_pages.task_pages(con, 31)}
check("the operator can open it on the task", "checked" in pages and pages["checked"]["files"] == 2, pages)
body = (opq_pages.pages_dir(31) / "checked" / "index.html").read_text()
check("with the picture, and its words escaped", 'src="1.png"' in body and "&lt;b&gt;four" in body and "<b>four" not in body, body)

add(3)
q("page", page, role="worker", task=3)
rc, out = done(3, "--no-look", "The page is only a log for the record")
check("nothing to look at after all: the reason is in the report", rc == 0 and "only a log for the record" in opq.get_task(con, 3)["report"], out)

add(4)
q("page", page, role="planner", task=4)
check("a planner's mockup doesn't ask for it", done(4)[0] == 0)
add(5)
q("page", page, role="worker", task=5)
check("only a worker is asked", done(5, role=None)[0] == 0)

import opq_nodes  # noqa: E402
argv = ["done", "5", "--checked", SAW, "--proof", "x.png", "--helped", "none"]
check("a worker on another computer can say it too, its file sent along", opq_nodes.check_argv(argv, 5, {"5"}) == "", opq_nodes.check_argv(argv, 5, {"5"}))
check("…never a path it only names", opq_nodes.check_argv(argv, 5, set()) != "")

print(f"looked: {'all passed' if not fails else str(fails) + ' failed'}")
sys.exit(1 if fails else 0)
