#!/usr/bin/env python3
"""#263 quick win 9 and 7: a brief's KB block never repeats a decision or fact; park text doesn't suggest /resume;
old briefs go; finished work new for a week counts as seen.

Run: tests/sandbox.sh python3 tests/test_brief_tidy.py"""
import os as _o, pwd as _pw, sys as _s  # #430 home guard: tests write fake logins under HOME, so never a real one
_h, _sb = _o.path.realpath(_o.environ.get("HOME") or "/nonexistent"), _o.path.realpath(_o.environ.get("SANDBOX") or "/nonexistent")
if not _o.environ.get("SANDBOX") or not (_h + "/").startswith(_sb + "/") or _h == _o.path.realpath(_pw.getpwuid(_o.getuid()).pw_dir):
    raise SystemExit("REFUSING to run %s: it writes fake logins under HOME (%s). Run it in a sandbox: tests/sandbox.sh python3 %s (or tests/run-unit.sh <name>)" % (_s.argv[0], _h, _s.argv[0]))
import os
import sys
import tempfile
import time
from pathlib import Path

T = tempfile.mkdtemp(prefix="brieftidy-")
HERE = Path(__file__).resolve().parent.parent
os.environ.update(OPQ_DB=f"{T}/q.db", OPQ_STATE=f"{T}/state", OPQ_CONFIG=f"{T}/config", OPQ_DATA=T, OPQ_NO_KICK="1")
Path(T, "config").write_text("")
sys.path.insert(0, str(HERE))
import opq  # noqa: E402
import opq_kb  # noqa: E402
import opq_tidy as tidy  # noqa: E402

fails = 0


def check(name, got, want):
    global fails
    if got != want:
        fails += 1
        print(f"FAIL {name}: got {got!r}, want {want!r}")


con = opq.db()
now = opq.now()


def task(i, status="running", **kw):
    cols = {**dict(id=i, title=f"task {i}", status=status, stake="build", hands="solo", size="S", created_at=now - 9e5, updated_at=now - 9e5), **kw}
    con.execute(f"INSERT INTO tasks({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", tuple(cols.values()))


# ── the KB block ──────────────────────────────────────────────────────────────────────────────
for i in (1, 2, 3, 4):
    task(i)
A = opq_kb.add_page(con, "project", "Alpha", about="the first")
B = opq_kb.add_page(con, "project", "Beta", about="the second")
for page in (A, B):
    for i in (1, 2, 3, 4):
        opq_kb.link(con, page["id"], i, "test")
for n, (tid, said) in enumerate([(2, "do it yourself, nobody else uses it"), (3, "do it yourself, nobody else uses it"), (4, "go ahead with the plan")]):
    opq_kb._decision(con, "Decided", tid, f"decision {n}", said, "operator", now - 100 * n, f"ev{n}")
opq_kb.note(con, "Alpha", "Alpha runs on the second account", source="task:1")
opq_kb.note(con, "Beta", "Alpha runs on the second account", source="task:1")  # the same words on another page
opq_kb.note(con, "Beta", "Beta is the newer one", source="task:1")
b = opq_kb.brief_block(con, con.execute("SELECT * FROM tasks WHERE id=1").fetchone())
decided = [x for x in b.splitlines() if x.strip().startswith("Decided")]
check("each operator decision is shown once, across all the pages", len(decided), 2)
check("…and no two of them are the same words", len({x.split(':', 1)[1].split('(#')[0] for x in decided}), 2)
check("the same fact on two pages is shown once", b.count("Alpha runs on the second account"), 1)
check("a fact only on the second page still shows", "Beta is the newer one" in b, True)
check("still inside the cap", len(b.splitlines()) <= opq_kb.BRIEF_LINES, True)

# ── park text ─────────────────────────────────────────────────────────────────────────────────
src = (HERE / "q-dispatch").read_text()
check("no park text suggests claude --resume", "claude --resume" in src, False)
check("…they point at q show", src.count("Its steps"), 2)

# ── briefs ────────────────────────────────────────────────────────────────────────────────────
bd = Path(T, "briefs")
bd.mkdir()
for name, age in (("5-worker-20261101-010101.md", 20), ("6-worker-20261125-010101.md", 3), ("notes.txt", 40)):
    f = bd / name
    f.write_text("x")
    os.utime(f, (now - age * 86400, now - age * 86400))
check("dry run counts, removes nothing", (tidy.prune_briefs(14, bd, now, dry=True), (bd / "5-worker-20261101-010101.md").exists()), (1, True))
check("a brief older than 14 days goes", tidy.prune_briefs(14, bd, now), 1)
check("…a newer one and a stranger's file stay", ((bd / "6-worker-20261125-010101.md").exists(), (bd / "notes.txt").exists()), (True, True))
check("0 keeps them all", tidy.prune_briefs(0, bd, now + 10**8), 0)

# ── the Finished list ─────────────────────────────────────────────────────────────────────────
task(10, "done", finished_at=now - 10 * 86400)
task(11, "done", finished_at=now - 2 * 86400)
task(12, "dropped", finished_at=now - 9 * 86400)
task(13, "done", finished_at=now - 30 * 86400, seen_at=now - 29 * 86400)
check("unseen before", opq.unseen_ids(con), [10, 11, 12])
check("dry run counts", tidy.age_out_unseen(con, 7, dry=True), 2)
check("two older than a week are counted seen", tidy.age_out_unseen(con, 7), 2)
check("…the recent one stays new", opq.unseen_ids(con), [11])
check("…and an event says the queue did it", con.execute("SELECT actor FROM events WHERE kind='seen' ORDER BY id DESC").fetchone()[0], "queue")
check("0 days: never", tidy.age_out_unseen(con, 0), 0)
check("defaults", (opq.DEFAULTS["BRIEF_KEEP_DAYS"], opq.DEFAULTS["AWAY_AGE_DAYS"]), ("14", "7"))

print("brief tidy ok" if not fails else f"{fails} FAILED")
sys.exit(1 if fails else 0)
