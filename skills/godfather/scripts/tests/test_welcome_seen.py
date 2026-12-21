#!/usr/bin/env python3
"""#132: the welcome-back clears what it told.

Every finished task stayed "new"
until they opened it, and Varys's welcome-back read the same rows and asked to `q seen --all` "when they say
they've read it", which never happened: four welcomes in a row said "28/35/35/45 finished while they were away: #55 …".
From #132 the welcome keeps the ids it covers (messages.ref) and, once it is delivered (on the operator's next message,
the hook; or typed in before the hook was ever installed), those tasks count as seen, so the next welcome says only what
is newer. Against a throwaway queue. Run: tests/sandbox.sh python3 tests/test_welcome_seen.py"""
import os as _o, pwd as _pw, sys as _s  # #430 home guard: tests write fake logins under HOME, so never a real one
_h, _sb = _o.path.realpath(_o.environ.get("HOME") or "/nonexistent"), _o.path.realpath(_o.environ.get("SANDBOX") or "/nonexistent")
if not _o.environ.get("SANDBOX") or not (_h + "/").startswith(_sb + "/") or _h == _o.path.realpath(_pw.getpwuid(_o.getuid()).pw_dir):
    raise SystemExit("REFUSING to run %s: it writes fake logins under HOME (%s). Run it in a sandbox: tests/sandbox.sh python3 %s (or tests/run-unit.sh <name>)" % (_s.argv[0], _h, _s.argv[0]))
import json
import os
import subprocess
import sys
import tempfile
import time
from importlib.machinery import SourceFileLoader
from pathlib import Path

TMP = tempfile.mkdtemp()
Path(f"{TMP}/main").mkdir()
Path(f"{TMP}/config").write_text(f"ACCOUNTS=main={TMP}/main\nGODFATHER_ACCOUNT=main\n")
ENV = {**os.environ, "OPQ_DB": f"{TMP}/q.db", "OPQ_STATE": f"{TMP}/state", "OPQ_CONFIG": f"{TMP}/config", "OPQ_DATA": TMP, "OPQ_NO_KICK": "1"}
for k in ("OPQ_TASK", "OPQ_ROLE", "OPQ_SESSION", "OPQ_UNATTENDED", "CLAUDE_CONFIG_DIR"):
    ENV.pop(k, None)
os.environ.update({k: v for k, v in ENV.items() if k.startswith("OPQ_")})
for k in ("OPQ_TASK", "OPQ_ROLE", "OPQ_SESSION", "OPQ_UNATTENDED"):
    os.environ.pop(k, None)
HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
sys.argv = ["q-dispatch"]
import opq  # noqa: E402

fails = 0


def check(name, got, want=True):
    global fails
    if got != want:
        fails += 1
        print(f"FAIL {name}: got {got!r}, want {want!r}")


def ok(name, cond, info=""):
    global fails
    if not cond:
        fails += 1
        print(f"FAIL {name}: {info!r}")


def q(*args, stdin=None):
    return subprocess.run([sys.executable, str(HERE / "q"), *args], capture_output=True, text=True, timeout=60, env=ENV, input=stdin)


con = opq.db()
CLOCK = [time.time() - 6 * 3600]
opq.now = lambda: CLOCK[0]
opq.last_prompt_at = lambda: 0.0
qd = SourceFileLoader("qdispatch", str(HERE / "q-dispatch")).load_module()
typed = []
qd.type_message = lambda session, text: (typed.append(text), True)[1]
qd.log = lambda m: None
opq.prompt_box = lambda session: ""


def add(i, status="done", **kw):
    t = CLOCK[0] - 3600
    cols = {**dict(id=i, title=f"task {i}", status=status, stake="build", hands="solo", size="S", created_at=t, updated_at=t,
                   finished_at=t if status in ("done", "dropped") else None, reviewed=1, poked_at=t,
                   report=f"Did task {i}." if status == "done" else None), **kw}
    con.execute(f"INSERT INTO tasks({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", tuple(cols.values()))


def unseen():
    a = opq.away_view(con)
    return sorted(i["id"] for i in a["items"]) + sorted(a["also"]["dropped"])


def come_back():
    """The operator was away and is here again: the tick's routing puts a welcome on the list."""
    opq.kv_set(con, "presence", "away")
    qd.route(con, "present")
    opq.kv_set(con, "presence", "present")
    return [m for m in opq.front_pending(con) if m["kind"] == "welcome"]


def hook(prompt="morning, what happened?"):
    r = q("front", "--hook", stdin=json.dumps({"prompt": prompt, "hook_event_name": "UserPromptSubmit"}))
    out = json.loads(r.stdout) if r.stdout.strip() else {}
    return (out.get("hookSpecificOutput") or {}).get("additionalContext", "")


# 12 finished (more than the 8 the line names), one dropped, one still running: none of it seen
for i in range(1, 13):
    add(i)
add(13, "dropped")
add(14, "running", finished_at=None)
check("before: 12 finished and 1 dropped are new", unseen(), list(range(1, 14)))

w = come_back()
check("the operator back: one welcome on the list", len(w), 1)
text = w[0]["text"] if w else ""
ok("… it names what finished", "#1 task 1" in text and "and 4 more" in text, text)
ok("… and no longer asks Varys to q seen --all on their word", "q seen" not in text, text)
check("… it keeps the ids it covers, the 4 it only counted and the dropped one too",
      sorted(int(x) for x in (w[0]["ref"] or "").removeprefix("seen:").split()) if w else None, list(range(1, 14)))
check("queued is not told: nothing is stamped yet", unseen(), list(range(1, 14)))

# a task that finishes after the welcome was written isn't in it, so it stays new
CLOCK[0] += 60
add(15, finished_at=CLOCK[0], updated_at=CLOCK[0])
ctx = hook()
ok("the hook carries the welcome on their next message", "the operator is back" in ctx, ctx[:200])
check("delivered: what it covered is seen; #15, finished after it was written, is still new", unseen(), [15])
ev = con.execute("SELECT actor, text FROM events WHERE kind='seen' ORDER BY id DESC LIMIT 1").fetchone()
check("… recorded as the welcome-back's doing", (ev["actor"], sorted(int(x) for x in ev["text"].replace("#", "").split())) if ev else None,
      ("welcome-back", list(range(1, 14))))

# the next time they come back, the welcome says only what is newer
CLOCK[0] += 3 * 3600
con.execute("UPDATE tasks SET status='done', finished_at=?, updated_at=?, report='Did task 14.' WHERE id=14", (CLOCK[0] - 600, CLOCK[0] - 600))
w = come_back()
text = w[0]["text"] if w else ""
ok("the next welcome names only the newer work", "2 finished" in text and "#14" in text and "#15" in text and "#1 " not in text, text)

# a welcome replaced by a newer one before it was said stamps nothing; the newer one covers the same and more
CLOCK[0] += 3 * 3600
add(16, finished_at=CLOCK[0] - 60, updated_at=CLOCK[0] - 60)
w2 = come_back()
old = con.execute("SELECT via FROM messages WHERE id=?", (w[0]["id"],)).fetchone()["via"] if w else None
check("the older welcome was replaced, not said", old, "replaced by a newer one")
check("… and stamped nothing", unseen(), [14, 15, 16])

# before the hook was ever installed, the welcome is typed in with the quiet line: that delivers it too
con.execute("DELETE FROM kv WHERE k='front_last_prompt'")
qd.type_front(con, w2, "quiet", "[queue] for you: the operator is back")
check("typed in (no hook yet): what it covered is seen", unseen(), [])

# the operator's own q seen, and the dashboard's Undo, still work the same
add(17, finished_at=time.time() - 60, updated_at=time.time() - 60)  # q runs on the real clock
r = q("seen", "--all")
check("q seen --all still marks everything", (r.returncode, unseen()), (0, []))

print("welcome seen ok" if not fails else f"{fails} failure(s)")
sys.exit(1 if fails else 0)
