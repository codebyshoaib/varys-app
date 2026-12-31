#!/usr/bin/env python3
"""opq_vet: a session's fact is provisional until its task is approved: seen by that task and the ones that wait on it, settled before a
sent-back task can finish, permanent on approval whichever way it comes. Every fact is made up.
Run: tests/run-unit.sh kb_vet"""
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
import opq_pickup  # noqa: E402
import opq_recall as rec  # noqa: E402
import opq_replace as rep  # noqa: E402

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


def row(fid):
    return dict(con.execute("SELECT * FROM kb_facts WHERE id=?", (fid,)).fetchone())


def brief(tid, picked=None):
    return kb.brief_block(con, opq.get_task(con, tid), picked)


def short(tid):
    return {f["id"] for f in rec.shortlist(con, opq.get_task(con, tid))}


def note(text, tid, role="worker"):
    return kb.note(con, "Garden shed", text, who=f"{role}#{tid}")["id"]


a, follower, second, other = task("Paint the garden shed"), task("Hang the garden shed door", "ready"), task("Oil the garden shed hinges", "ready"), task("Sweep the garden shed", "ready")
opq_pickup.set_after(con, follower, [a])
opq_pickup.set_after(con, second, [follower])
f1 = note("The garden shed paint is oil based", a)
f2 = note("The garden shed key is in the loft", a, "planner")
own = kb.note(con, "Garden shed", "The garden shed is to be green", who="operator")["id"]
gf = kb.note(con, "Garden shed", "The garden shed belongs to Ana", who="godfather")["id"]
check("a worker's and a planner's fact wait on their task", [row(f1)["held"], row(f2)["held"]] == [a, a])
check("the operator's and Varys's do not", [row(own)["held"], row(gf)["held"]] == [None, None])

# who sees it
check("its own task sees it, with the label", "oil based" in brief(a, [f1]) and "not approved yet" in brief(a), brief(a))
check("so does a task that waits on it", "oil based" in brief(follower, [f1]))
check("and one further down the chain", "oil based" in brief(second, [f1]))
check("another task does not, even when it is picked", "oil based" not in brief(other, [f1, own]) and "green" in brief(other, [f1, own]), brief(other, [f1, own]))
check("nor without a pick", "oil based" not in brief(other) and "oil based" not in "\n".join(kb.snapshot_lines(con)))
check("the shortlist goes by the same rule", f1 in short(a) and f1 in short(follower) and f1 not in short(other) and own in short(other), short(other))
check("the picker is told it isn't approved", "not approved yet" in rec.prompt(opq.get_task(con, a), kb.with_marks(con, [{**row(f1), "page": "Garden shed"}])))
check("the page shows it with its label", "not approved yet" in q("kb", "Garden shed")[1])
check("so does a search", "not approved yet" in q("kb", "search", "oil", "based")[1], q("kb", "search", "oil", "based"))
check("it is not held against older facts yet", f1 not in {f["id"] for f in rep._live(con)})
kb.set_now(con, "Garden shed", "Half painted", who=f"worker#{a}")
check("a page's now line from unapproved work says so", "not approved yet" in brief(other).split("Now:")[1].splitlines()[0], brief(other))

# sent back: each one is looked at again
opq.update(con, a, status="done_check")
rc, out = q("send-back", str(a), "the colour is wrong")
prompt = opq.get_task(con, a)["resume_prompt"]
check("the words it gets back list the facts", rc == 0 and f"[{f1}]" in prompt and f"[{f2}]" in prompt and str(own) not in [w.strip("[]") for w in prompt.split()], prompt)
opq.update(con, a, status="running")
f3 = note("The garden shed roof is felt", a)
rc, out = q("done", str(a), "--outcome", "Painted", role="worker", task=a)
check("q done waits until they are settled", rc != 0 and f"[{f1}]" in out and f"[{f3}]" not in out and opq.get_task(con, a)["status"] == "running", out)
check("a worker can't settle another task's fact", q("kb", "drop", str(f1), role="worker", task=other)[0] != 0 and not row(f1)["forgotten"])
check("nor the operator's", q("kb", "drop", str(own), role="worker", task=a)[0] != 0 and not row(own)["forgotten"])
check("nor anyone without a task", q("kb", "keep", str(f1))[0] != 0)
rc, out = q("kb", "fix", str(f1), "The garden shed paint is water based", role="worker", task=a)
new = con.execute("SELECT * FROM kb_facts WHERE text LIKE '%water based%'").fetchone()
check("a fix replaces the words and still waits", rc == 0 and row(f1)["forgotten"] == 1 and new and new["held"] == a and not new["recheck"], out)
check("one left still stops it", q("done", str(a), "--outcome", "Painted", role="worker", task=a)[0] != 0)
check("keep settles it", q("kb", "keep", str(f2), role="worker", task=a)[0] == 0)
rc, out = q("done", str(a), "--outcome", "Painted", role="worker", task=a)
check("then it finishes", rc == 0 and opq.get_task(con, a)["status"] == "done_check", out)
check("finished is not approved: still provisional", row(f2)["held"] == a)

# approval
later = kb.note(con, "Garden shed", "The garden shed key moved to the porch", who="godfather")["id"]
kb.add_page(con, "project", "Film night")
film = kb.note(con, "Film night", "Film night is on Friday", who="godfather")["id"]
con.execute("UPDATE kb_facts SET checked=1")
con.execute("UPDATE kb_facts SET checked=0 WHERE held IS NOT NULL")
rc, out = q("done-approve", str(a))
check("the operator's OK makes them permanent", rc == 0 and row(f2)["held"] is None and row(new["id"])["held"] is None and "water based" in brief(other, [new["id"]]), out)
check("the dropped one stays out", row(f1)["forgotten"] == 1)
check("they are held against the others from now on", row(f2)["checked"] == 0 and f2 in {f["id"] for f in rep._live(con)})
check("and so is a newer one that was live before them, on their page only", row(later)["checked"] == 0 and row(film)["checked"] == 1, (row(later)["checked"], row(film)["checked"]))
check("a fact added after approval is permanent", row(note("The garden shed floor is oak", a))["held"] is None)
other_way = task("Fix the garden shed lamp")
f5 = note("The garden shed lamp needs a small bulb", other_way)
opq.update(con, other_way, status="done")
check("any way of closing a task counts", row(f5)["held"] is None)

# dropped
gone = task("Move the garden shed")
f6 = note("The garden shed can be lifted by four people", gone)
opq_pickup.set_after(con, other, [gone])
check("a follower sees it while the work is live", "four people" in brief(other, [f6]))
opq.update(con, gone, status="dropped")
check("a dropped task's fact is in no other brief", "four people" not in brief(other, [f6]) and f6 not in short(other))
check("the operator can still keep it", q("kb", "confirm", str(f6))[0] == 0 and row(f6)["held"] is None and "four people" in brief(other, [f6]))

# said twice
c, d = task("Measure the garden shed"), task("Draw the garden shed")
f7 = note("The garden shed is three metres wide", c)
check("the same words from another task wait on that one", note("The garden shed is three metres wide", d) == f7 and row(f7)["held"] == d)
kb.note(con, "Garden shed", "The garden shed is three metres wide", who="operator")
check("from the operator: permanent", row(f7)["held"] is None)

# facts from before all this, on a task that was sent back: one recheck
import opq_used  # noqa: E402
import opq_vet as vet  # noqa: E402
old = task("Oil the garden gate")
o1, o2, o3 = note("The garden gate is oiled with olive oil", old), note("The garden gate has two hinges", old), note("The garden gate stays shut at night", old)
q("kb", "confirm", str(o3))
con.execute("INSERT INTO events(task_id, at, kind, actor, text) VALUES (?,?,'redo','operator','not olive oil: use grease')", (old, opq.now() + 1))
opq.update(con, old, status="done")
o4 = note("The garden gate was greased", old)
con.execute("UPDATE kb_facts SET at=? WHERE id=?", (opq.now() + 5, o4))
check("only the session's own from before it came back", [f["id"] for f in vet.old_facts(con).get(old, [])] == [o1, o2], vet.old_facts(con))
asked = []
r = vet.recheck_old(con, run=lambda text: asked.append(text) or "no idea")
check("no usable answer: nothing marked, asked again next time", r["failed"] >= 2 and not r["wrong"] and old in vet.old_facts(con), r)
r = vet.recheck_old(con, run=lambda text: '{"wrong": [{"fact": %d, "why": "grease, not olive oil"}, {"fact": %d, "why": "x"}]}' % (o1, o4))
check("it read the words it came back with", any("not olive oil: use grease" in t for t in asked))
check("the wrong one is marked, only one it was asked about, and still there", [w[0] for w in r["wrong"]] == [o1] and row(o1)["forgotten"] == 0
      and "grease, not olive oil" in str(opq_used.marks(con, [o1])), r)
check("once is enough", old not in vet.old_facts(con) and vet.recheck_old(con, run=lambda t: 1 / 0)["facts"] == 0)
check("not a session's to start", q("kb", "recheck-old", role="worker")[0] != 0)

print(f"kb_vet: {'all passed' if not fails else str(fails) + ' failed'}")
sys.exit(1 if fails else 0)
