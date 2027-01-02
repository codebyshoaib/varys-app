#!/usr/bin/env python3
"""opq_commit and opq_wall: commitments, their quotes and how long those stay, and personal things kept off the work side. Made-up people.
Run: tests/run-unit.sh test_commit"""
import os as _o, pwd as _pw, sys as _s  # #430 home guard: tests write fake logins under HOME, so never a real one
_h, _sb = _o.path.realpath(_o.environ.get("HOME") or "/nonexistent"), _o.path.realpath(_o.environ.get("SANDBOX") or "/nonexistent")
if not _o.environ.get("SANDBOX") or not (_h + "/").startswith(_sb + "/") or _h == _o.path.realpath(_pw.getpwuid(_o.getuid()).pw_dir):
    raise SystemExit("REFUSING to run %s: it writes fake logins under HOME (%s). Run it in a sandbox: tests/sandbox.sh python3 %s (or tests/run-unit.sh <name>)" % (_s.argv[0], _h, _s.argv[0]))
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

T = Path(tempfile.mkdtemp())
os.environ.update(OPQ_DB=f"{T}/q.db", OPQ_STATE=f"{T}/state", OPQ_CONFIG=f"{T}/config", OPQ_DATA=str(T), OPQ_NO_KICK="1")
for k in ("OPQ_ROLE", "OPQ_TASK", "OPQ_SESSION", "OPQ_UNATTENDED"):
    os.environ.pop(k, None)
Path(f"{T}/config").write_text(f"ACCOUNTS=main={T}/main\nPRESET=engineer\n")
HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
import opq  # noqa: E402
import opq_commit as com  # noqa: E402
import opq_kb  # noqa: E402
import opq_wall as wall  # noqa: E402

fails = 0


def check(name, ok, got=None):
    global fails
    if not ok:
        fails += 1
        print(f"FAIL {name}" + (f": got {got!r}" if got is not None else ""))


def q(*args, role=None):
    e = {**os.environ, **({"OPQ_ROLE": role} if role else {})}
    r = subprocess.run([sys.executable, str(HERE / "q"), *args], capture_output=True, text=True, env=e)
    return r.returncode, r.stdout + r.stderr


def refused(f, *a, **k):
    try:
        f(*a, **k)
    except ValueError:
        return True
    return False


con = opq.db()
DAY = 86400

# ── stated by the operator ──
rc, out = q("commit", "add", "mine", "send the draft", "--who", "Sam", "--due", "tomorrow", "--side", "work")
check("one they told Varys is kept from the start", rc == 0 and "kept: C1 You owe Sam: send the draft, due" in out, out)
rc, out = q("commit", "add", "theirs", "the budget numbers", "--who", "Kim", role="godfather")
check("Varys adds one on their word; no side said counts as personal", rc == 0 and "Kim owes you" in out and "personal" in out, out)
for role in ("worker", "planner", "backoffice"):
    rc, out = q("commit", "remove", "1", role=role)
    check(f"a {role} changes none", rc != 0 and com.get(con, 1)["state"] == "kept", out)
check("a worker may look", q("commit", role="worker")[0] == 0)
check("no secret is kept", refused(com.add, con, "mine", "give Sam the password: hunter2secret9 and api_key=" + "sk-" + "a" * 40))
check("an unknown way round is refused", q("commit", "add", "both", "x")[0] == 1)

# ── spotted ──
LONG = "I'll get you the slides by Thursday, v2.1 of them. And I saw your mail about the trip, which was nice."
i, new = com.add(con, "mine", "get Lee the slides", "Lee Example", None, "work", "spotted", "slack", "https://example.slack.com/archives/C1/p1", LONG)
x = com.get(con, i)
check("a quote is one sentence, and a dot in a number doesn't end it", x["quote"] == "I'll get you the slides by Thursday, v2.1 of them.", x["quote"])
check("a long one is cut", len(com.one_sentence("word " * 200)) <= com.QUOTE_MAX)
j, new2 = com.add(con, "mine", "slides for Lee, to get done", "Lee", "2027-01-08", "work", "spotted", "meeting", None, "ACTION: slides", noted=True)
check("the same promise found twice is one", (j, new2) == (i, False))
check("and it takes the day it lacked", com.get(con, i)["due"] == "2027-01-08")
check("another person's is another", com.add(con, "mine", "get the slides", "Ana", None, "work", "spotted")[1])
check("the other way round is another", com.add(con, "theirs", "get Lee the slides", "Lee", None, "work", "spotted")[1])
k, new3 = com.add(con, "mine", "get the slides to Lee", "Lee")
check("stating a spotted one keeps it", (k, new3, com.get(con, i)["state"]) == (i, False, "kept"))

# ── quotes go ──
n0 = com.add(con, "theirs", "review the contract text", "Omar", None, "work", "spotted", "mail", "m:1", "I will review the contract text tomorrow.")[0]
com.remove(con, n0)
check("removed: the quote goes at once", com.get(con, n0)["quote"] is None)
check("what was thrown out is not spotted again", com.add(con, "theirs", "review contract text", "Omar", None, "work", "spotted")[1] is False and com.get(con, n0)["state"] == "removed")
com.close(con, i)
now = opq.now()
com.tidy(con, now + 29 * DAY)
check("closed 29 days: the quote is there", com.get(con, i)["quote"])
com.tidy(con, now + 30 * DAY + 60)
check("closed 30 days: gone", com.get(con, i)["quote"] is None)
opq_kb_rows = [r[0] for r in con.execute("SELECT text FROM kb_facts")] + [r[0] or "" for r in con.execute("SELECT text FROM events")] + [r[0] or "" for r in con.execute("SELECT body FROM tasks")]
check("no quote is anywhere else", not any("slides by Thursday" in t for t in opq_kb_rows))

# ── changes ──
check("a day is cleared", com.edit(con, 1, due="none")["due"] is None)
check("moved to the other side", com.edit(con, 2, side="work")["side"] == "work" and refused(com.edit, con, 2, side="home"))
com.looks_done(con, 2, "https://example.slack.com/x")
check("looks done is a question, not a close", com.get(con, 2)["state"] == "kept" and "looks done" in com.line(com.view(com.get(con, 2))))
page = con.execute("INSERT INTO kb_pages(kind, name, slug, created_at, updated_at) VALUES ('person','Rita Example','rita',?,?)", (now, now)).lastrowid
check("a person's page is linked", com.get(con, com.add(con, "theirs", "the floor plan", "Rita")[0])["page_id"] == page)

# ── the wall ──
t0 = time.strftime("%Y-%m-%d")
items = [{"text": "Report to Kim", "side": "work", "due_today": True}, {"text": "ZEBRA clinic", "side": "personal", "due_today": True}, {"text": "ZEBRA visa", "side": None, "late": True}]
for place in ("brief", "push", "lock", "voice", "slack"):
    shown, line = wall.fold(items, place)
    check(f"{place}: work in full, personal as counts", [x["text"] for x in shown] == ["Report to Kim"] and line == "Personal: 2 items, 1 due today, 1 late", line)
check("a work draft hears nothing of it", wall.fold(items, "work") == (items[:1], ""))
check("opened: everything", wall.fold(items, "open") == (items, ""))
com.add(con, "mine", "ZEBRA vet visit", "", t0, "personal")
com.add(con, "mine", "weekly numbers", "Kim", t0, "work")
snap = opq.snapshot(con)
check("the snapshot counts a personal one and names a work one", "COMMITMENTS:" in snap and "weekly numbers" in snap and "ZEBRA" not in snap, snap[snap.find("COMMITMENTS"):][:400])
ws = con.execute("SELECT id FROM workspaces").fetchone()["id"]
tid = con.execute("INSERT INTO tasks(title, body, status, workspace, created_at, updated_at) VALUES ('a','a','ready',?,?,?)", (ws, now, now)).lastrowid
row = lambda: con.execute("SELECT * FROM tasks WHERE id=?", (tid,)).fetchone()  # noqa: E731
check("a task nobody placed is personal", wall.of_task(con, row()) == "personal")
wall.put(con, "workspace", ws, "work")
check("its workspace places it", wall.of_task(con, row()) == "work")
wall.put(con, "task", tid, "personal")
check("its own side wins", wall.of_task(con, row()) == "personal")
con2 = opq.db()
check("opening the queue again changes nothing", con2.execute("SELECT count(*) FROM commitments").fetchone()[0] == con.execute("SELECT count(*) FROM commitments").fetchone()[0])
print("commitments: all passed" if not fails else f"{fails} failed")
sys.exit(1 if fails else 0)
