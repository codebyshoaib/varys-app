#!/usr/bin/env python3
"""opq_recall: a brief carries the saved facts that fit the task, chosen by a small model from a shortlist made by words. Any
failure falls back to the newest facts of the pages the task names. Every fact is made up; the model is a stand-in.
Run: tests/run-unit.sh recall_pick"""
import os as _o, pwd as _pw, sys as _s  # #430 home guard: tests write fake logins under HOME, so never a real one
_h, _sb = _o.path.realpath(_o.environ.get("HOME") or "/nonexistent"), _o.path.realpath(_o.environ.get("SANDBOX") or "/nonexistent")
if not _o.environ.get("SANDBOX") or not (_h + "/").startswith(_sb + "/") or _h == _o.path.realpath(_pw.getpwuid(_o.getuid()).pw_dir):
    raise SystemExit("REFUSING to run %s: it writes fake logins under HOME (%s). Run it in a sandbox: tests/sandbox.sh python3 %s (or tests/run-unit.sh <name>)" % (_s.argv[0], _h, _s.argv[0]))
import os
import sys
import tempfile
from importlib.machinery import SourceFileLoader
from pathlib import Path

T = Path(tempfile.mkdtemp())
HOME = T / "home"
(HOME / ".claude").mkdir(parents=True)
(T / "data").mkdir()
os.environ.update(HOME=str(HOME), OPQ_DB=f"{T}/q.db", OPQ_STATE=f"{T}/state", OPQ_CONFIG=f"{T}/config", OPQ_DATA=str(T / "data"), OPQ_NO_KICK="1")
for k in ("OPQ_ROLE", "OPQ_TASK", "OPQ_SESSION", "OPQ_UNATTENDED"):
    os.environ.pop(k, None)
FAKE = T / "claude"


def config(*more):
    Path(f"{T}/config").write_text("\n".join([f"ACCOUNTS=main={HOME}/.claude", "GODFATHER_ACCOUNT=main", "PRESET=engineer", f"CLAUDE_BIN={FAKE}", *more]) + "\n")


def fake(body):
    FAKE.write_text("#!/bin/sh\necho \"$@\" > %s/args\ncat > %s/stdin\n%s\n" % (T, T, body))
    FAKE.chmod(0o755)


config()
HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
sys.argv = ["q-dispatch"]
import opq  # noqa: E402
import opq_kb  # noqa: E402
import opq_recall as rec  # noqa: E402

fails = 0


def check(name, ok, got=None):
    global fails
    if not ok:
        fails += 1
        print(f"FAIL {name}" + (f": got {got!r}" if got is not None else ""))


con = opq.db()
con.execute("INSERT INTO kb_pages(id,kind,slug,name,created_at,updated_at) VALUES (1,'project','shed','Garden shed',1,1),(2,'project','film','Film night',1,1)")
facts = {1: (1, "The shed key is under the blue pot"), 2: (1, "Paint tins are in the loft"), 3: (1, "The roof was mended in May"), 4: (1, "The door sticks in rain"),
         5: (2, "A video attached to a page needs a folder with a player around it"), 6: (1, "A forgotten thing about the shed video")}
for i, (page, text) in facts.items():
    con.execute("INSERT INTO kb_facts(id,page_id,text,actor,source_kind,source_ref,at,forgotten) VALUES (?,?,?,'worker','task','1',?,?)", (i, page, text, 100 + i, i == 6))
con.execute("INSERT INTO tasks(id,title,body,report,status,created_at,updated_at) VALUES (1,'Record a video of the garden shed','Attach the video','SECRETREPORT','inbox',9,9)")
con.execute("INSERT INTO tasks(id,title,body,status,created_at,updated_at) VALUES (2,'Attach the video','Put it on','inbox',9,9)")
con.commit()
t = opq.get_task(con, 1)

ids = [f["id"] for f in rec.shortlist(con, t)]
check("the shortlist reaches another project's fact", 5 in ids, ids)
check("a forgotten fact is never on it", 6 not in ids, ids)
check("words match across endings", rec.words("attaching videos") & rec.words("attach a video"))
p = rec.prompt(t, rec.shortlist(con, t))
check("the model never sees the report", "SECRETREPORT" not in p)
check("it sees the request and the facts by number", "Attach the video" in p and "[5] (Film night)" in p)

ok = {1, 2, 3, 4, 5}
check("a plain answer", rec.parse('{"facts": [5, 1]}', ok) == [5, 1])
check("an answer in a code fence", rec.parse('```json\n{"facts":[5]}\n```', ok) == [5])
check("none is an answer", rec.parse('{"facts": []}', ok) == [])
check("numbers not on the list are left out", rec.parse('{"facts": [5, 99]}', ok) == [5])
check("only made-up numbers is no answer", rec.parse('{"facts": [99]}', ok) is None)
check("prose is no answer", rec.parse("I would pick [3] vs [4]", ok) is None)
check("nothing is no answer", rec.parse("", ok) is None)
check("no more than the cap", len(rec.parse('{"facts": [%s]}' % ",".join(map(str, range(1, 40))), set(range(40)))) == rec.PICK_MAX)

b = opq_kb.brief_block(con, t, [5, 1])
check("picked facts are in the brief, on their pages", "- A video attached" in b and "- The shed key" in b and "Film night (project)" in b, b)
check("facts not picked aren't", "The door sticks" not in b, b)
check("picks reach a task that names no page", "- A video attached" in opq_kb.brief_block(con, opq.get_task(con, 2), [5]))
check("a forgotten fact isn't shown even when picked", "forgotten thing" not in opq_kb.brief_block(con, t, [6, 1]))
check("none picked: the page is only named", "Garden shed" in opq_kb.brief_block(con, t, []) and "- The" not in opq_kb.brief_block(con, t, []))
check("no pick: the newest three, as before", all(x in opq_kb.brief_block(con, t) for x in ("The door sticks", "The roof was", "Paint tins")))
for i in range(10, 60):
    con.execute("INSERT INTO kb_facts(id,page_id,text,actor,source_kind,at) VALUES (?,?,?,'worker','task',200)", (i, 1 + i % 2, f"Filler fact {i}"))
check("never over the line limit", len(opq_kb.brief_block(con, t, list(range(10, 60))).splitlines()) <= opq_kb.BRIEF_LINES)

qd = SourceFileLoader("qdispatch", str(HERE / "q-dispatch")).load_module()
fake("echo '{\"facts\": [5]}'")
b = qd.fill("worker-brief.md", t, con, "main")
check("the dispatcher's brief has the picked fact", "- A video attached" in b and "The door sticks" not in b, b[:1500])
args = (T / "args").read_text()
check("the model gets no tools, settings or MCP servers", "--tools" in args and "--strict-mcp-config" in args and "--setting-sources" in args, args)
for name, body in (("fails", "exit 1"), ("answers with prose", "echo 'Sure! Facts 3 and 4.'"), ("says nothing", "true")):
    fake(body)
    check(f"the model {name}: the old way", "- Paint tins" in opq_kb.brief_block(con, t, rec.pick(con, t, "main")) or rec.pick(con, t, "main") is None)
    check(f"… and the brief is still made ({name})", "WHAT GODFATHER KNOWS" in qd.fill("worker-brief.md", t, con, "main"))
fake("sleep 5"); rec.TIMEOUT = 1
check("a slow model: the old way", rec.pick(con, t, "main") is None)
fake("echo '{\"facts\": [5]}'"); rec.TIMEOUT = 60
(T / "args").unlink(); config("KB_PICK_MODEL=off")
check("KB_PICK_MODEL=off asks no model", rec.pick(con, t, "main") is None and not (T / "args").exists())
print("FAILED" if fails else "ok")
sys.exit(bool(fails))
