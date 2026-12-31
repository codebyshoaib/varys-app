#!/usr/bin/env python3
"""opq_learn: every send-back is kept in full and labelled point by point; the operator's label wins. The model is a stand-in.
Run: tests/run-unit.sh test_learn"""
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
import opq_learn as learn  # noqa: E402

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
CFG = opq.config()


def task(title, status="done_check", report="Painted it red."):
    return con.execute("INSERT INTO tasks(title, body, status, report, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                       (title, title, status, report, opq.now(), opq.now())).lastrowid


def backs(t):
    return [dict(r) for r in con.execute("SELECT * FROM sendbacks WHERE task_id=? ORDER BY id", (t,))]


def points(t):
    return [dict(r) for r in con.execute("SELECT p.* FROM sendback_points p JOIN sendbacks s ON s.id=p.sendback_id WHERE s.task_id=? ORDER BY p.id", (t,))]


def ans(*pts):
    return "Here: " + json.dumps({"points": [{"label": a, "quote": b, "what": c} for a, b, c in pts]})


# kept in full, whoever sends it back
long = "The door is still red, I asked for blue. " + "x" * 400 + " Also paint the fence."
shed = task("Paint the shed door blue")
rc, out = q("send-back", str(shed), long)
b = backs(shed)
check("a send-back is kept in full, with the report it was about", rc == 0 and len(b) == 1 and b[0]["text"] == long and b[0]["report"] == "Painted it red."
      and b[0]["who"] == "operator" and b[0]["state"] == "waiting", (out, b))
rc, out = q("redo", str(shed), "and the handle", role="godfather")
b = backs(shed)
check("sent back twice before the worker is back: one send-back, both texts", len(b) == 1 and long in b[0]["text"] and "and the handle" in b[0]["text"], b)
opq.event(con, shed, "worker-resumed", "", "dispatcher")
q("redo", str(shed), "the handle fell off", role="backoffice")
b = backs(shed)
check("after the worker was back it is a new one", len(b) == 2 and b[1]["who"] == "backoffice", b)

# labels
seen = []
GOOD = ans(("wrong", "The door is still red", "The door was painted red, not blue"), ("new request", "Also paint the fence", "Paint the fence too"))
check("labelled point by point", learn.label(con, b[0]["id"], lambda p: seen.append(p) or GOOD) == "labelled" and [p["label"] for p in points(shed)] == ["wrong", "new request"], points(shed))
check("the model sees the request, the report and all the words", all(x in seen[0] for x in ("Paint the shed door blue", "Painted it red.", "Also paint the fence")), seen)
con.execute("UPDATE tasks SET resume_prompt=NULL WHERE id=?", (shed,))
check("the send-back itself never waited", opq.get_task(con, shed)["status"] == "ready")
TXT = "The door is red and the bell is broken"
P = lambda *a: learn.parse(ans(*a), TXT)  # noqa: E731
check("a quote that isn't theirs is refused", P(("wrong", "The door is green", "x")) is None)
check("a label we don't have is refused", P(("bad", "The door is red", "x")) is None)
check("no points is no answer", learn.parse('{"points": []}', TXT) is None and learn.parse("sorry", TXT) is None)
check("three points at most", len(P(*[("wrong", w, f"{w} fault") for w in ("door", "red", "bell", "broken")])) == 3)
check("a quote may differ in spaces and case", P(("wrong", "the  DOOR is red", "x")) is not None)
check("a secret in the answer is refused", P(("wrong", "door", "use ghp_" + "a1B2" * 9)) is None)

# it fails: kept waiting, tried again later, then left for the operator
two = b[1]["id"]
check("no usable answer: it waits", learn.label(con, two, lambda p: "sorry") == "waiting" and len(points(shed)) == 2)
check("and isn't due at once", two not in learn.due(con))
con.execute("UPDATE sendbacks SET next_at=0 WHERE id=?", (two,))
check("but later it is", two in learn.due(con))
def boom(p):
    raise OSError("limit")
for _ in range(learn.TRIES):
    st = learn.label(con, two, boom)
check("after the last try it says so", st == "failed" and two not in learn.due(con))

# the operator's word
pid = points(shed)[0]["id"]
check("a worker can't change a label", q("learn", "label", str(pid), "new request", role="worker", task=shed)[0] != 0)
check("nor the back office", q("learn", "label", str(pid), "new request", role="backoffice")[0] != 0)
check("Varys only with their words", q("learn", "label", str(pid), "new request", role="godfather")[0] != 0)
rc, out = q("learn", "label", str(pid), "new", "request", "--said", "that was my new idea", role="godfather")
p = points(shed)[0]
check("their label wins, and what it was is kept", rc == 0 and p["label"] == "new request" and p["was"] == "wrong" and p["set_by"] == "operator" and p["said"] == "that was my new idea", (out, p))
con.execute("UPDATE sendbacks SET state='waiting', next_at=0 WHERE id=?", (b[0]["id"],))
learn.label(con, b[0]["id"], lambda p: GOOD)
check("labelled again, theirs still stands", points(shed)[0]["label"] == "new request" and len(points(shed)) == 2, points(shed))
check("a label for one the model couldn't do", q("learn", "point", str(two), "wrong", "The handle fell off")[0] == 0 and backs(shed)[1]["state"] == "labelled" and points(shed)[-1]["set_by"] == "operator", points(shed))
check("q learn lists them", "handle fell off" in q("learn")[1].lower() and "new request" in q("learn")[1])

# from before this: the event log's 300 characters, the rest from the conversation
old = task("Old one", status="done", report="The newest report")
cv = T / "c.jsonl"
one, two_ = "The logo is upside down. " + "y" * 400, "Now add a footer"
cv.write_text("".join(json.dumps({"type": "user", "message": {"content": c}}) + "\n" for c in (
    f"Review of your work: {one}\n\nFix that, then finish with q done again.", [{"type": "text", "text": f"The operator sent this back from Done?: {two_}\n\nDo that, then finish with q done again."}])))
for k, tx in (("worker-started", ""), ("step", '{"title": "Drew the logo", "why": "as asked"}'), ("done-check", "Logo done"), ("redo", one[:300]), ("redo", "and twice"), ("worker-resumed", ""), ("done-check", "Logo turned"), ("redo", two_)):
    opq.event(con, old, k, tx, "operator")
    con.execute("UPDATE events SET at=at+? WHERE id=(SELECT max(id) FROM events)", (-90000 + 100 * con.execute("SELECT count(*) FROM events WHERE task_id=?", (old,)).fetchone()[0],))
n = con.execute("SELECT count(*) FROM sendbacks").fetchone()[0]
st = learn.past(con, lambda c, t: [str(cv)] if t == old else [])
b = backs(old)
check("past send-backs, in full, once a trip", len(b) == 2 and b[0]["text"].startswith(one) and "and twice" in b[0]["text"] and b[1]["text"] == two_, (st, b))
check("with what the worker had done by then, not the newest report", "Drew the logo" in b[0]["report"] and "Logo turned" not in b[0]["report"] and "Logo turned" in b[1]["report"], b)
check("the ones kept already aren't kept twice, nor on a second run", con.execute("SELECT count(*) FROM sendbacks").fetchone()[0] == n + 2 and learn.past(con, lambda c, t: [])["kept"] == 0)
con.execute("DELETE FROM sendbacks WHERE task_id=?", (old,))

# the tick, and the switch
started = []
t3 = task("Third")
q("redo", str(t3), "no", role="godfather")
con.execute("DELETE FROM kv WHERE k LIKE 'learn_%'")
check("the tick starts one background run", learn.tick(con, CFG, lambda: started.append(1)) != [] and started == [1])
check("and not a second beside it", learn.tick(con, CFG, lambda: started.append(1)) == [] and started == [1])
con.execute("DELETE FROM kv WHERE k LIKE 'learn_%'")
check("switched off: no run", learn.tick(con, {**CFG, "LEARN": "off"}, lambda: started.append(1)) == [] and started == [1])
with open(f"{T}/config", "a") as f:
    f.write("LEARN=off\n")
t4 = task("Fourth")
rc, out = q("redo", str(t4), "no", role="godfather")
check("switched off: nothing is kept, the send-back still works", rc == 0 and not backs(t4), out)
check("the switch is in Settings", any(f["key"] == "LEARN" for r in opq.SETTINGS_ROWS for f in r["fields"]) if hasattr(opq, "SETTINGS_ROWS") else '"LEARN"' in json.dumps(opq.settings_view(CFG, con), default=str))

print(f"learn: {'all passed' if not fails else str(fails) + ' failed'}")
sys.exit(1 if fails else 0)
