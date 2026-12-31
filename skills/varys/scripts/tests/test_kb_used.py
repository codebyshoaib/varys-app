#!/usr/bin/env python3
"""opq_used: what briefs carried and what helped; a fact called wrong says so, an unused one is only suggested for the archive; and the weekly
look keeps two things with names alike apart. Every fact is made up.
Run: tests/run-unit.sh kb_used"""
import os as _o, pwd as _pw, sys as _s  # #430 home guard: tests write fake logins under HOME, so never a real one
_h, _sb = _o.path.realpath(_o.environ.get("HOME") or "/nonexistent"), _o.path.realpath(_o.environ.get("SANDBOX") or "/nonexistent")
if not _o.environ.get("SANDBOX") or not (_h + "/").startswith(_sb + "/") or _h == _o.path.realpath(_pw.getpwuid(_o.getuid()).pw_dir):
    raise SystemExit("REFUSING to run %s: it writes fake logins under HOME (%s). Run it in a sandbox: tests/sandbox.sh python3 %s (or tests/run-unit.sh <name>)" % (_s.argv[0], _h, _s.argv[0]))
import os
import subprocess
import sys
import tempfile
from pathlib import Path

T = Path(tempfile.mkdtemp())
HOME = T / "home"
(HOME / ".claude").mkdir(parents=True)
(T / "data").mkdir()
os.environ.update(HOME=str(HOME), OPQ_DB=f"{T}/q.db", OPQ_STATE=f"{T}/state", OPQ_CONFIG=f"{T}/config", OPQ_DATA=str(T / "data"), OPQ_NO_KICK="1")
for k in ("OPQ_ROLE", "OPQ_TASK", "OPQ_SESSION", "OPQ_UNATTENDED"):
    os.environ.pop(k, None)
Path(f"{T}/config").write_text(f"ACCOUNTS=main={HOME}/.claude\nGODFATHER_ACCOUNT=main\nPRESET=engineer\nKB_PICK_MODEL=off\n")
HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
import opq  # noqa: E402
import opq_kb as kb  # noqa: E402
import opq_used as used  # noqa: E402

fails = 0


def check(name, ok, got=None):
    global fails
    if not ok:
        fails += 1
        print(f"FAIL {name}" + (f": got {got!r}" if got is not None else ""))


def q(*args, role=None, task=None):
    e = {**os.environ, **({"OPQ_ROLE": role} if role else {}), **({"OPQ_TASK": str(task)} if task else {})}
    r = subprocess.run([sys.executable, str(HERE / "q"), *args], capture_output=True, text=True, env=e)
    return r.returncode, r.stdout + r.stderr


con = opq.db()
kb.add_page(con, "project", "Garden shed")


def task(title, status="running"):
    return con.execute("INSERT INTO tasks(title, body, status, created_at, updated_at) VALUES (?,?,?,?,?)", (title, title, status, opq.now(), opq.now())).lastrowid


def fact(text, who="worker"):
    return kb.note(con, "Garden shed", text, who=who, source="chat")["id"]


def use(fid, tid):
    r = con.execute("SELECT * FROM kb_used WHERE fact_id=? AND task_id=?", (fid, tid)).fetchone()
    return dict(r) if r else None


def fronts(kind):
    return [m for m in opq.front_pending(con) if m["kind"] == kind]


t = task("Paint the garden shed")
a, b, c = fact("The garden shed paint is oil based"), fact("The garden shed key is in the loft (fact 999, they say)"), fact("The garden shed roof is felt")
mine = fact("The garden shed is to be green", who="operator")
block = kb.brief_block(con, opq.get_task(con, t), [a, b, mine])
check("a brief gives each fact its number", f"(fact {a}, " in block and f"(fact {mine}, " in block, block)
check("what it carried is noted, by the queue's number and not one in the words", sorted(used.carried(con, t, block)) == sorted([a, b, mine]) and use(a, t) and not use(c, t))

# what the session says
n = len(fronts("kb-wrong"))
for bad in (["--helped", "lots"], ["--wrong", "17"], ["--wrong", "9999: nope"], ["--helped", str(a), "--wrong", f"{a}: both"]):
    rc, out = q("done", str(t), "--outcome", "Painted", *bad, role="worker", task=t)
    check(f"refused, and nothing saved: {bad}", rc != 0 and opq.get_task(con, t)["status"] == "running" and use(a, t)["said_at"] is None, out)
rc, out = q("done", str(t), "--outcome", "Painted", "--helped", f"{a},{c}", "--wrong", f"{b}: it moved to the porch", role="worker", task=t)
check("q done takes both", rc == 0 and use(a, t)["verdict"] == "helped" and use(b, t)["verdict"] == "wrong", out)
check("one it looked up itself counts too", use(c, t)["verdict"] == "helped")
check("one it had and didn't name: spoken of, no verdict", use(mine, t)["said_at"] and use(mine, t)["verdict"] is None)
page = q("kb", "Garden shed")[1]
check("the wrong one says so where it is shown", f"#{t} says this is wrong: it moved to the porch" in page, page)
check("… also in the next brief", "says this is wrong" in kb.brief_block(con, opq.get_task(con, t), [b]))
check("a session's own wrong fact bothers nobody at once", len(fronts("kb-wrong")) == n)
t2 = task("Paint the garden shed again")
used.said(con, t2, [], {mine: "they said blue"})
check("the operator's own: one line to them, and theirs stays", len(fronts("kb-wrong")) == 1 and not kb._fact(con, mine)["forgotten"])
q("kb", "confirm", str(mine)); q("kb", "confirm", str(b))
check("a confirm settles it, line and label", not fronts("kb-wrong") and "says this is wrong" not in q("kb", "Garden shed")[1])
t3 = task("Say nothing")
used.carried(con, t3, kb.brief_block(con, opq.get_task(con, t3), [a]))
q("done", str(t3), "--outcome", "Done", role="worker", task=t3)
check("a session that says nothing doesn't count against a fact", use(a, t3) and use(a, t3)["said_at"] is None)

# idle: only after a month of use, never the operator's, never one that helped
DAY = 86400
d, e = fact("The garden shed faces west"), fact("The garden shed has two windows")
con.execute("UPDATE kb_facts SET at=at-?", (40 * DAY,))
check("nothing is idle before a month of use is on record", used.idle(con) == [])
opq.kv_set(con, "kb_used_since", opq.now() - 31 * DAY)
check("then: the ones no brief carried, not the operator's nor one that helped", [f["id"] for f in used.idle(con)] == [d, e], [f["id"] for f in used.idle(con)])
for i in range(3):
    con.execute("INSERT INTO kb_used(fact_id, task_id, at, said_at) VALUES (?,?,?,?)", (d, 500 + i, 1, None if i == 2 else 1))
check("carried 3 times, spoken of twice: too early to say", [f["id"] for f in used.idle(con)] == [e])
con.execute("UPDATE kb_used SET said_at=1 WHERE fact_id=?", (d,))
check("spoken of 3 times and never of help: idle", [f["id"] for f in used.idle(con)] == [d, e])
used.said(con, t2, [], {a: "it is water based"})
line = used.weekly(con)
check("the weekly line names both, once", line and "found wrong" in line and "2 fact(s) no work has used" in line and len(fronts("kb-weekly")) == 1, line)
check("… not again while it waits", used.weekly(con) is None and len(fronts("kb-weekly")) == 1)
con.execute("UPDATE messages SET delivered_at=1")
check("… and the archive only every 4 weeks", "no work has used" not in (used.weekly(con) or ""))
check("a worker can't archive", q("kb", "archive", "idle", role="worker", task=t)[0] != 0 and q("kb", "archive", str(d), role="backoffice")[0] != 0)
rc, out = q("kb", "archive", "idle")
check("the operator can: hidden, kept", rc == 0 and [kb._fact(con, i)["forgotten"] for i in (d, e, a)] == [3, 3, 0] and "ARCHIVED" in q("kb", "show", "Garden shed", "--all")[1], out)
q("kb", "unforget", str(e))
check("brought back, it isn't suggested again", kb._fact(con, e)["forgotten"] == 0 and used.idle(con) == [])

# the weekly look
kb.add_page(con, "project", "Garden"); kb.add_page(con, "project", "Garden wall")
pairs = kb.tidy(con)["duplicates"]
rc, out = q("kb", "apart", "Garden", "Garden wall", role="backoffice")
left = kb.tidy(con)["duplicates"]
check("two things with names alike are named once, then left alone", rc == 0 and len(pairs) - len(left) == 1 and not any("Garden wall" in p and "Garden" in p for p in left), (pairs, left, out))
check("a worker can't say so", q("kb", "apart", "Garden", "Garden shed", role="worker", task=t)[0] != 0)

print(f"kb_used: {'all passed' if not fails else str(fails) + ' failed'}")
sys.exit(1 if fails else 0)
