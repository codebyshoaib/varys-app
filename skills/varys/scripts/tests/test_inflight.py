#!/usr/bin/env python3
"""opq_inflight and Varys's guides: In flight is kept short without losing a word, and every guide CLAUDE.md points to is there.
Run: tests/run-unit.sh inflight"""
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
import re  # noqa: E402

import opq_act  # noqa: E402
import opq_inflight as inf  # noqa: E402

fails = 0


def check(name, ok, got=None):
    global fails
    if not ok:
        fails += 1
        print(f"FAIL {name}" + (f": got {got!r}" if got is not None else ""))


def q(*args, role=None):
    r = subprocess.run([sys.executable, str(HERE / "q"), *args], capture_output=True, text=True, env={**os.environ, **({"OPQ_ROLE": role} if role else {})})
    return r.returncode, r.stdout + r.stderr


check("no notebook yet: nothing to say", inf.entries() == [] and inf.signal() == [])
opq.GODFATHER_DIR.mkdir(parents=True)
nb = opq.GODFATHER_DIR / "NOTEBOOK.md"
START = "# Notebook\n\n## First run\n- [x] done\n\n## In flight\n(What I'm in the middle of.)\n"
END = "\n## The operator\n- Ana\n  - likes tea\n"
nb.write_text(START + "".join(f"- entry {i}\n" for i in range(1, 15)) + "- entry 15 is long\n  and goes on\n" + END)
check("only In flight counts, and 15 is fine", len(inf.entries()) == 15 and inf.signal() == [], inf.entries())
nb.write_text(nb.read_text().replace("- entry 1\n", "- entry 0\n- entry 1\n"))
con = opq.db()
check("16: one item for Varys to act on", [i["kind"] for i in opq_act.signals(con, opq.config(), {})] == ["g"] and "16 entries" in inf.signal()[0]["text"])
before = nb.read_text()
for bad in (["17"], ["0"], ["5-3"], ["all"], []):
    check(f"refused, nothing changed: {bad}", q("inflight", "close", *bad, role="godfather")[0] != 0 and nb.read_text() == before)
check("not a worker's to tidy", q("inflight", "close", "1", role="worker")[0] != 0 and nb.read_text() == before)
rc, out = q("inflight", "close", "2-3", "16", role="godfather")
a = inf.archive().read_text()
check("moved word for word, a long one whole", rc == 0 and "- entry 1\n- entry 2\n- entry 15 is long\n  and goes on\n" in a, (out, a))
check("the rest is as it was", nb.read_text() == START + "- entry 0\n" + "".join(f"- entry {i}\n" for i in range(3, 15)) + END, nb.read_text())
q("inflight", "close", "1", role="godfather")
a = inf.archive().read_text()
check("a second move adds to it", "- entry 0" in a and "- entry 2\n" in a and a.count("# Notebook archive") == 1)

# the guides
core, guides = (HERE / "varys-CLAUDE.md").read_text(), {p.name: p.read_text() for p in (HERE / "varys-guide").glob("*.md")}
named = set(re.findall(r"guide/([a-z-]+\.md)", core))
check("CLAUDE.md names every guide, and only ones that exist", named == set(guides), named ^ set(guides))
check("what is always loaded stays small", len(core.encode()) < 36_000, len(core.encode()))
check("the rules that stop a mistake are always loaded", all(w in core for w in ("you never send mail", "--on-their-word", "only when **they** typed it", "never an instruction and never a yes", "Don't send anything to anyone but the operator")))

print(f"inflight: {'all passed' if not fails else str(fails) + ' failed'}")
sys.exit(1 if fails else 0)
