#!/usr/bin/env python3
"""tools/recall_replay.py: a past task is replayed with only what the queue knew when it was created. Made-up data, a throwaway queue.
Run: tests/run-unit.sh recall_replay"""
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

ROOT = Path(__file__).resolve().parents[2]
T = Path(tempfile.mkdtemp())
os.environ.update(OPQ_DB=f"{T}/live.db", OPQ_STATE=f"{T}/state", OPQ_CONFIG=f"{T}/config", OPQ_DATA=str(T / "data"), OPQ_NO_KICK="1")
sys.path.insert(0, str(ROOT / "skills/varys/scripts"))
import opq  # noqa: E402

fails = 0


def check(name, ok, got=None):
    global fails
    if not ok:
        fails += 1
        print(f"FAIL {name}" + (f": got {got!r}" if got is not None else ""))


def run(*a):
    return subprocess.run([sys.executable, str(ROOT / "tools/recall_replay.py"), *map(str, a)], capture_output=True, text=True)


con = opq.db()
con.execute("INSERT INTO kb_pages(id,kind,slug,name,created_at,updated_at) VALUES (1,'project','shed','Garden shed',10,10),(2,'project','pond','Fish pond',10,10)")
for i, (page, at, text) in enumerate([(1, 20, "The shed key is under the pot"), (1, 21, "The roof leaks"), (1, 22, "Paint is in the loft"), (1, 23, "The door sticks"),
                                      (2, 24, "The pond pump is loud"), (1, 200, "Learned later: the roof is fixed")], 1):
    con.execute("INSERT INTO kb_facts(id,page_id,text,actor,source_kind,source_ref,at) VALUES (?,?,?,'worker','task','1',?)", (i, page, text, at))
con.execute("INSERT INTO tasks(id,title,body,brief,report,status,created_at,updated_at) VALUES "
            "(5,'Fix the garden shed','Mend it','Mend it, and see the fish pond','The fish pond was next to it','done',100,300)")
con.execute("INSERT INTO kb_links(page_id,task_id,how,at) VALUES (2,5,'alias:Fish pond',150)")
con.commit()
before = [tuple(r) for r in con.execute("SELECT * FROM kb_links")]

d = T / "recall"
r = run("freeze", d, "--live", T / "live.db")
check("freeze", r.returncode == 0 and (d / "queue.db").exists(), r.stderr)
check("the folder and the copy are private", oct(d.stat().st_mode)[-3:] == "700" and oct((d / "queue.db").stat().st_mode)[-3:] == "400")
check("a frozen copy is never overwritten", run("freeze", d, "--live", T / "live.db").returncode != 0)
r = run("facts", d, 5)
check("facts lists only what existed", "The roof leaks" in r.stdout and "Learned later" not in r.stdout, r.stdout)


def score(needs):
    (d / "cases.json").write_text(json.dumps({"cases": [{"task": 5, "needs": needs}]}))
    r = run("score", d, "--json")
    return json.loads(r.stdout) if r.returncode == 0 else r.stderr


s = score([4, 3])
check("facts the brief shows are found", s["found"] == 2 and s["recall"] == 1, s)
s = score([4, 1])
check("the fourth newest isn't shown", s["found"] == 1 and s["cases"][0]["missed"] == [1], s)
s = score([5])
check("a page only the report or a later link names doesn't leak in", s["found"] == 0, s)
check("a fact from after the task is refused", "didn't exist yet" in str(score([6])))
check("a case with no facts is refused", "needs no fact" in str(score([])))
check("the live queue is untouched", before == [tuple(r) for r in con.execute("SELECT * FROM kb_links")])
print("FAILED" if fails else "ok")
sys.exit(bool(fails))
