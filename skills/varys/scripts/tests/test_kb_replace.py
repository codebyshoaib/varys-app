#!/usr/bin/env python3
"""opq_replace: a new fact marks the older ones it makes wrong, hides one only when nothing true is left in it, and never overrules
the operator with a session's word: that asks one question. Every fact is made up; the model is a stand-in.
Run: tests/run-unit.sh kb_replace"""
import os as _o, pwd as _pw, sys as _s  # #430 home guard: tests write fake logins under HOME, so never a real one
_h, _sb = _o.path.realpath(_o.environ.get("HOME") or "/nonexistent"), _o.path.realpath(_o.environ.get("SANDBOX") or "/nonexistent")
if not _o.environ.get("SANDBOX") or not (_h + "/").startswith(_sb + "/") or _h == _o.path.realpath(_pw.getpwuid(_o.getuid()).pw_dir):
    raise SystemExit("REFUSING to run %s: it writes fake logins under HOME (%s). Run it in a sandbox: tests/sandbox.sh python3 %s (or tests/run-unit.sh <name>)" % (_s.argv[0], _h, _s.argv[0]))
import json
import os
import sqlite3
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
FAKE = T / "claude"
FAKE.write_text(f"#!/bin/sh\necho x >> {T}/calls\ncat > /dev/null\ncat {T}/answer\n")
FAKE.chmod(0o755)


def config(*more):
    Path(f"{T}/config").write_text("\n".join([f"ACCOUNTS=main={HOME}/.claude", "GODFATHER_ACCOUNT=main", "PRESET=engineer", f"CLAUDE_BIN={FAKE}", *more]) + "\n")


config()
HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
import opq  # noqa: E402
import opq_kb as kb  # noqa: E402
import opq_recall  # noqa: E402
import opq_replace as rep  # noqa: E402

fails = 0


def check(name, ok, got=None):
    global fails
    if not ok:
        fails += 1
        print(f"FAIL {name}" + (f": got {got!r}" if got is not None else ""))


def q(*args, role=None):
    e = {**os.environ, **({"OPQ_ROLE": role} if role else {})}
    return subprocess.run([sys.executable, str(HERE / "q"), *args], capture_output=True, text=True, env=e)


# a queue from before this: its facts count as looked at
old = sqlite3.connect(f"{T}/old.db")
old.row_factory = sqlite3.Row
old.executescript(opq.KB)
old.execute("INSERT INTO kb_facts(page_id,text,actor,at) VALUES (1,'x','worker',1)")
rep.ensure(old); rep.ensure(old)
old.execute("INSERT INTO kb_facts(page_id,text,actor,at) VALUES (1,'y','worker',2)")
check("facts from before are taken as looked at, new ones are not", [r["checked"] for r in old.execute("SELECT checked FROM kb_facts ORDER BY id")] == [1, 0])

con = opq.db()
kb.add_page(con, "project", "Garden shed")
kb.add_page(con, "project", "Film night")
N = 0


def fact(text, who="worker#1", said=None, page="Garden shed"):
    global N
    N += 1
    return kb.note(con, page, text, said=said, who=who, source="chat")["id"]


def pair(o, n, how="later", still="", why="it changed"):
    return {"old": o, "new": n, "how": how, "still": still, "why": why}


def hidden(i):
    return con.execute("SELECT forgotten FROM kb_facts WHERE id=?", (i,)).fetchone()[0]


def mark(i):
    return " ".join(rep.marks(con, [i]).get(i, []))


def asks():
    return [m for m in opq.front_pending(con) if m["kind"] == "kb-ask"]


# session over session
a, b = fact("The shed roof leaks by the north window"), fact("The shed roof by the north window was mended")
check("nothing left in it: replaced", rep.apply(con, [pair(a, b, why="the leak was mended")]) == [(a, b, "replaced")])
check("… hidden, not deleted", hidden(a) == 2 and hidden(b) == 0)
v = kb.page_view(con, "Garden shed")
check("… off the page, and counted", a not in [f["id"] for f in v["facts"]] and v["replaced"] == 1 and v["forgotten"] == 0, v["facts"])
r = q("kb", "show", "Garden shed", "--all")
check("… and in --all, with why and by which", "REPLACED" in r.stdout and f"the leak was mended (fact {b})" in r.stdout, r.stdout + r.stderr)
check("the event names numbers, never words", con.execute("SELECT count(*) FROM events WHERE text LIKE '%leak%'").fetchone()[0] == 0
      and con.execute("SELECT count(*) FROM events WHERE text LIKE ?", (f"%fact {b} against fact {a}%",)).fetchone()[0] == 1)

c, d = fact("The shed key is under the blue pot; the door sticks in rain"), fact("The shed key is on the hook now")
check("something true is left: marked, not hidden", rep.apply(con, [pair(c, d, still="the door sticks in rain", why="the key moved to the hook")]) == [(c, d, "part")] and hidden(c) == 0)
check("… and says what changed", "the key moved to the hook" in mark(c) and f"fact {d}" in mark(c), mark(c))
con.execute("INSERT INTO tasks(id,title,body,status,created_at,updated_at) VALUES (1,'Open the garden shed','Get the shed key','inbox',9,9)")
t = opq.get_task(con, 1)
line = next((x for x in kb.brief_block(con, t, [c]).splitlines() if "blue pot" in x), "")
check("… in a brief, on the same line", "the key moved to the hook" in line, line)
check("… and where the picker reads it", "the key moved to the hook" in opq_recall.prompt(t, kb.with_marks(con, opq_recall.shortlist(con, t))))
r = q("kb", "show", "Garden shed")
check("… and in q kb", "the key moved to the hook" in r.stdout, r.stdout)

# restore
r = q("kb", "unforget", str(a))
check("unforget brings it back", r.returncode == 0 and hidden(a) == 0 and not mark(a), r.stderr)
check("… and the same fact never takes it again", rep.apply(con, [pair(a, b)]) == [] and hidden(a) == 0)
q("kb", "confirm", str(c))
check("confirming a marked one takes the mark off", not mark(c), mark(c))

# the newer one goes: what it hid comes back
e, f = fact("Paint tins are in the loft"), fact("Paint tins are in the garage")
rep.apply(con, [pair(e, f, "against")])
kb.set_fact(con, f, "forget")
check("the newer one forgotten: the older is back, unmarked", hidden(e) == 0 and not mark(e))
kb.set_fact(con, f, "unforget")
check("… and an undo hides it again", hidden(e) == 2)

# session against operator
g = fact("Shed is to be painted green", who="godfather", said="paint it green")
h = fact("Shed was painted blue", who="worker#2")
check("against the operator's words: asked", rep.apply(con, [pair(g, h, "against", why="blue, not green")]) == [(g, h, "asked")])
check("… theirs stays, unmarked; the new one says so", hidden(g) == 0 and hidden(h) == 0 and not mark(g) and f"theirs holds: fact {g}" in mark(h), mark(h))
one = asks()
check("… one question, with both facts", len(one) == 1 and "painted green" in one[0]["text"] and "painted blue" in one[0]["text"], one and one[0]["text"])
check("… whose stored text holds numbers only", "painted" not in con.execute("SELECT text FROM messages WHERE kind='kb-ask'").fetchone()[0])
i = fact("Shed paint in the garage is blue", who="worker#3")
rep.apply(con, [pair(g, i, "against")])
check("a second fact against the same one asks nothing more", len(asks()) == 1)
for role in ("worker", "planner", "schedule", "backoffice"):
    check(f"a {role} can't settle it", q("kb", "confirm", str(h), role=role).returncode != 0 and mark(h))
q("kb", "confirm", str(g), role="godfather")
check("the operator's is right: kept, no question left", not asks() and hidden(g) == 0 and "theirs holds" in mark(h))
q("kb", "confirm", str(h), role="godfather")
check("the new one is right after all: it takes its place", hidden(g) == 2 and not mark(h), (hidden(g), mark(h)))

j = fact("Shed shelf: build it from oak", who="operator")
k = fact("Shed shelf is built, from oak", who="worker#4")
check("the operator's, and things moved on: a mark and no question", rep.apply(con, [pair(j, k, "later", why="the shelf is built")]) == [(j, k, "part")] and not asks() and hidden(j) == 0)
l = fact("Shed shelf is of pine, they said", who="worker#4", said="pine then")
check("a session quoting the operator still asks", rep.apply(con, [pair(j, l, "against")]) == [(j, l, "asked")])
check("no 'how' in the answer: asked, never decided", rep.verdict({"confirmed": 1, "said": None, "actor": "worker"}, {"confirmed": 0, "said": None, "actor": "worker"}, {"how": "", "still": ""}) == "asked")
kb.set_fact(con, l, "forget")
check("a question about a forgotten fact isn't said", not asks())

# operator over operator
m, n = fact("Film night is on Friday", "godfather", "friday", "Film night"), fact("Film night is on Sunday", "godfather", "make it sunday", "Film night")
check("the operator's newer word replaces their older one", rep.apply(con, [pair(m, n, "against")]) == [(m, n, "replaced")] and hidden(m) == 2 and not asks())

# secrets and contacts in the model's words
o, p = fact("The film list is on paper", page="Film night"), fact("The film list is on the fridge", page="Film night")
rep.apply(con, [pair(o, p, still="x", why="ask sam@example.org about it")])
check("no contact details come in through the reason", "example.org" not in mark(o) and mark(o), mark(o))

# a memory file's fact is deleted and its number used again
s1 = fact("The projector is broken", page="Film night"); s2 = fact("The projector works again", page="Film night")
rep.apply(con, [pair(s1, s2)])
rep.deleted(con, s2); con.execute("DELETE FROM kb_facts WHERE id=?", (s2,))
check("the row that hid it is gone: it is back, with no pair left", hidden(s1) == 0 and not con.execute("SELECT 1 FROM kb_replaced WHERE new_id=?", (s2,)).fetchone())

# the model's answer
cands = {9: [{"id": 4}, {"id": 5}]}
check("a plain answer", rep.parse('{"replaced": [{"new": 9, "old": 4, "how": "later", "why": "w", "still": ""}]}', cands) == [pair(4, 9, why="w")])
check("in a code fence", rep.parse('```json\n{"replaced": []}\n```', cands) == [])
check("a pair it wasn't asked about is left out", rep.parse('{"replaced": [{"new": 9, "old": 77}, {"new": 1, "old": 4}, "x", {"new": [1], "old": 4}]}', cands) == [])
for bad in ("", "None of them.", '{"replaced": [{"new": 9,]}', '{"replaced": 3}'):
    check(f"not an answer: {bad!r}", rep.parse(bad, cands) is None)

# the run
con.execute("UPDATE kb_facts SET checked=1")
Path(f"{T}/answer").write_text('{"replaced": []}')
r = q("kb", "check-new", role="schedule")
check("nothing new: no model", r.returncode == 0 and not (T / "calls").exists(), r.stdout + r.stderr)
u, w = fact("The screen for film night is in the attic", page="Film night"), fact("The screen for film night is in the hall", page="Film night")
checked = lambda i: con.execute("SELECT checked FROM kb_facts WHERE id=?", (i,)).fetchone()[0]  # noqa: E731
Path(f"{T}/answer").write_text("Sure, let me look.")
for k in range(rep.TRIES):
    check(f"no usable answer, try {k + 1}: still to look at", checked(w) == -k, checked(w))
    q("kb", "check-new", role="schedule")
check("… given up after the last", checked(w) == 1 and hidden(u) == 0)
con.execute("UPDATE kb_facts SET checked=0 WHERE id=?", (w,))
FAKE.write_text("#!/bin/sh\nexit 1\n")
r = q("kb", "check-new", role="schedule")
check("no login: said, and no try is counted", "stopped" in r.stdout and checked(w) == 0, r.stdout + r.stderr)
FAKE.write_text(f"#!/bin/sh\necho x >> {T}/calls\ncat > /dev/null\ncat {T}/answer\n")
Path(f"{T}/answer").write_text(json.dumps({"replaced": [pair(u, w, "against")]}))
r = q("kb", "check-new", "--check")
check("--check says and changes nothing", f"[{u}] by [{w}]: replaced" in r.stdout and hidden(u) == 0 and checked(w) == 0, r.stdout + r.stderr)
r = q("kb", "check-new", role="schedule")
check("the hourly look applies it", hidden(u) == 2 and checked(w) == 1, r.stdout + r.stderr)
check("a session can't start it", q("kb", "check-new", role="worker").returncode != 0 and q("kb", "check-new", "--all", role="schedule").returncode != 0)
config("KB_REPLACE_MODEL=off")
con.execute("UPDATE kb_facts SET checked=0"); (T / "calls").unlink()
q("kb", "check-new", role="schedule")
check("KB_REPLACE_MODEL=off asks no model", not (T / "calls").exists())
kb.tick(con); kb.tick(con)
s = con.execute("SELECT every_min, tell FROM schedules WHERE action LIKE '%kb check-new%'").fetchall()
check("the tick schedules it once, hourly", len(s) == 1 and tuple(s[0]) == (60, "never"), [tuple(x) for x in s])
print("FAILED" if fails else "ok")
sys.exit(bool(fails))
