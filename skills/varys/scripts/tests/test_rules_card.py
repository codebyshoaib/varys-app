#!/usr/bin/env python3
"""The rules card: the operator's standing rules, 10 lines at most, in every planner's and worker's brief. A draft reaches no
session until the operator approves it; each rule names the passage of OPERATOR.md that holds its full text. Every rule here is
made up. Against a throwaway queue. Run: tests/sandbox.sh python3 tests/test_rules_card.py"""
import os as _o, pwd as _pw, sys as _s  # #430 home guard: tests write fake logins under HOME, so never a real one
_h, _sb = _o.path.realpath(_o.environ.get("HOME") or "/nonexistent"), _o.path.realpath(_o.environ.get("SANDBOX") or "/nonexistent")
if not _o.environ.get("SANDBOX") or not (_h + "/").startswith(_sb + "/") or _h == _o.path.realpath(_pw.getpwuid(_o.getuid()).pw_dir):
    raise SystemExit("REFUSING to run %s: it writes fake logins under HOME (%s). Run it in a sandbox: tests/sandbox.sh python3 %s (or tests/run-unit.sh <name>)" % (_s.argv[0], _h, _s.argv[0]))
import os
import subprocess
import sys
import tempfile
from importlib.machinery import SourceFileLoader
from pathlib import Path

T = Path(tempfile.mkdtemp())
HOME = T / "home"
(HOME / ".claude").mkdir(parents=True)
os.environ.update(HOME=str(HOME), OPQ_DB=f"{T}/q.db", OPQ_STATE=f"{T}/state", OPQ_CONFIG=f"{T}/config", OPQ_DATA=str(T / "data"),
                  OPQ_NO_KICK="1")
for k in ("OPQ_ROLE", "OPQ_TASK", "OPQ_SESSION", "OPQ_UNATTENDED"):
    os.environ.pop(k, None)
Path(f"{T}/config").write_text(f"ACCOUNTS=main={HOME}/.claude\nGODFATHER_ACCOUNT=main\nPRESET=engineer\n")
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


def q(*args, role=None, stdin=None):
    e = {**os.environ, **({"OPQ_ROLE": role} if role else {})}
    return subprocess.run([sys.executable, str(HERE / "q"), *args], capture_output=True, text=True, env=e, input=stdin)


con = opq.db()
opq.GODFATHER_DIR.mkdir(parents=True, exist_ok=True)
(opq.GODFATHER_DIR / "OPERATOR.md").write_text(
    "# Rules\n\n## Their rules\n- **Reports come back as\n  pages** (their words: \"pages\"). Long text.\n- **Boards go in the board app**. More.\n")
con.execute("INSERT INTO tasks(id,title,body,status,created_at,updated_at) VALUES (1,'Tidy the shed','Tidy it','inbox',1,1)")
con.commit()
qd = SourceFileLoader("qdispatch", str(HERE / "q-dispatch")).load_module()


def briefs():
    t = opq.get_task(con, 1)
    return [qd.fill(b, t, con) for b in ("planner-brief.md", "worker-brief.md")]


HEAD = "THE OPERATOR'S STANDING RULES"
GOOD = "- Build a page for every report [Reports come back as pages]\n- Draw in the board app [Boards go in the board app]\n"
f = T / "card.md"

check("no card: nothing in a brief, no placeholder left", all(HEAD not in b and "@@RULES@@" not in b for b in briefs()))
r = q("rules")
check("q rules with none says so", r.returncode == 0 and "no rules card" in r.stdout, r.stdout + r.stderr)
r = q("rules", "approve")
check("nothing to approve is an error", r.returncode != 0, r.stdout)

f.write_text(GOOD)
r = q("rules", "draft", str(f), role="godfather")
check("Varys drafts", r.returncode == 0, r.stderr)
check("a draft reaches no brief", all(HEAD not in b for b in briefs()))
check("q rules shows the draft as waiting", "waiting for the operator" in q("rules").stdout, q("rules").stdout)

for role in ("worker", "planner", "publisher", "backoffice", "schedule"):
    check(f"a {role} can't approve", q("rules", "approve", role=role).returncode != 0)
    check(f"a {role} can't draft", q("rules", "draft", str(f), role=role).returncode != 0)
check("Varys can't approve without the operator's words", q("rules", "approve", role="godfather").returncode != 0)
check("still in no brief", all(HEAD not in b for b in briefs()))

r = q("rules", "approve", "--said", "yes, use that card", role="godfather")
check("Varys approves, quoting the operator", r.returncode == 0, r.stderr)
for b in briefs():
    check("the card is in the brief", HEAD in b and "- Build a page for every report" in b and "OPERATOR.md" in b, b[:900])
    check("no placeholder left", "@@RULES@@" not in b)
check("approving is on record, with the words", con.execute("SELECT 1 FROM events WHERE kind='rules' AND text LIKE '%yes, use that card%'").fetchone() is not None)

f.write_text("- Something new [Boards go in the board app]\n")
check("a new draft", q("rules", "draft", str(f)).returncode == 0)
check("… leaves the approved card in force", all("- Build a page" in b and "Something new" not in b for b in briefs()))
check("the operator approves with no quote", q("rules", "approve").returncode == 0)
check("… and it replaces the old card", all("Something new" in b and "- Build a page" not in b for b in briefs()))

for name, text in (("11 rules", "".join(f"- Rule {i} [Boards go in the board app]\n" for i in range(11))),
                   ("a rule over the cap", "- " + "x" * 200 + " [Boards go in the board app]\n"),
                   ("a rule with no source", "- Build a page\n"),
                   ("a source OPERATOR.md doesn't hold", "- Build a page [Nothing like this]\n"),
                   ("a line that isn't a rule", "Build a page [Boards go in the board app]\n"),
                   ("a secret", "- Use token=abcdef123456 [Boards go in the board app]\n"),
                   ("an empty file", "\n")):
    f.write_text(text)
    r = q("rules", "draft", str(f))
    check(f"refused: {name}", r.returncode != 0 and "q rules" in r.stderr, r.stdout + r.stderr)
check("a refused draft changes nothing", all("Something new" in b for b in briefs()))

import gate_rules  # noqa: E402
os.environ["OPQ_ROLE"] = "worker"
v = gate_rules.bash_rule("OPQ_ROLE= q rules approve", str(T))
check("the gate stops a session that drops its role to approve", v != gate_rules.ALLOW and v is not None, v)
print(f"{'FAILED ' + str(fails) if fails else 'ok'}")
sys.exit(bool(fails))
