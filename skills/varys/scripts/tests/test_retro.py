#!/usr/bin/env python3
"""opq_retro: a look back at finished tasks: every one with friction and one in five of the rest, a few a day, one fix at most, and the
operator decides. The model is a stand-in.
Run: tests/run-unit.sh retro"""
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
import opq_retro as ret  # noqa: E402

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
opq.kv_set(con, "retro_since", 0)
PLUG = HOME / "plug"
for s in ("engineering/retro", "productivity/writing-for-agents"):
    (PLUG / "skills" / s).mkdir(parents=True)
    (PLUG / "skills" / s / "SKILL.md").write_text("x")
INSTALLED = HOME / ".claude/plugins/installed_plugins.json"
started = []


def task(title, *events, status="done", hands="solo"):
    t = con.execute("INSERT INTO tasks(title, body, status, hands, created_at, updated_at) VALUES (?,?,?,?,?,?)", (title, title, status, hands, opq.now(), opq.now())).lastrowid
    opq.event(con, t, "worker-started", f"q{t}-x on main (opus)", "dispatcher")
    for k, text in events:
        opq.event(con, t, k, text)
    return t


def row(t):
    r = con.execute("SELECT * FROM retros WHERE task_id=?", (t,)).fetchone()
    return dict(r) if r else {}


def fronts():
    return [m for m in opq.front_pending(con) if m["kind"] == "retro"]


def go():
    return ret.tick(con, CFG, started.append)


smooth = [task(f"Smooth {i}", ("parked", "done except 1 operator-only step(s)")) for i in range(6)]
hard = task("Paint the shed", ("redo", "the colour is wrong"), ("parked", "Which blue?"))
running, mine = task("Not finished", ("redo", "x"), status="running"), task("Theirs", ("redo", "x"), hands="mine")
check("without the plugin nothing happens", go() == [] and not row(hard))
INSTALLED.parent.mkdir(parents=True)
INSTALLED.write_text(json.dumps({"plugins": {"mattpocock-skills@claude-plugins-official": [{"installPath": str(PLUG)}]}}))
go()
check("friction goes first", started == [hard] and row(hard)["state"] == "running" and row(hard)["kind"] == "friction", started)
check("why, from its events", "the colour is wrong" in row(hard)["why"] and "Which blue?" in row(hard)["why"])
check("waiting for an approval is no friction; one in five of the smooth", [row(t)["kind"] for t in smooth] == ["smooth"] * 4 + ["sample", "smooth"], [row(t) for t in smooth])
check("not an unfinished task, nor the operator's own", not row(running) and not row(mine))
check("one at a time", go() == [] and len(started) == 1)

# a finding
folder = HOME / ".claude/projects/x"
folder.mkdir(parents=True)
(folder / "s.jsonl").write_text(json.dumps({"type": "custom-title", "customTitle": f"q{hard}-x"}) + "\n")
seen = []
GOOD = 'Here: {"moment": "31 Dec: it guessed the colour, call 0301-1234567", "fix": "Put the colour chart in the brief", "where": "worker-brief.md", "category": "Navigation"}'
check("it ends in a finding", ret.look(con, hard, lambda p: seen.append(p) or GOOD) == "found")
check("the prompt points at the skill, the guide and the whole conversation", all(x in seen[0] for x in (str(PLUG / "skills/engineering/retro/SKILL.md"), "writing-for-agents/SKILL.md", str(folder / "s.jsonl"), "the colour is wrong")), seen)
check("one line for the operator, with no phone number", len(fronts()) == 1 and "colour chart" in fronts()[0]["text"] and "1234567" not in fronts()[0]["text"], [m["text"] for m in fronts()])
check("a worker can't answer it", q("retro", "yes", str(hard), role="worker", task=hard)[0] != 0)
check("Varys only with their words", q("retro", "yes", str(hard), role="godfather")[0] != 0 and row(hard)["state"] == "found")
rc, out = q("retro", "yes", str(hard), "--said", "yes, queue it", role="godfather")
new = row(hard)["new_task"]
nt = opq.get_task(con, new) if new else {"status": None, "body": ""}
check("yes: a normal task, with a plan to come and their words", rc == 0 and nt["status"] == "inbox" and "colour chart" in nt["body"] and "yes, queue it" in nt["body"], (out, dict(nt)))
check("the line is gone, and a second answer is refused", not fronts() and q("retro", "no", str(hard))[0] != 0)

# nothing, no answer, no conversation
go()
s = smooth[4]
check("then the sample", started[-1] == s)
(folder / "t.jsonl").write_text(json.dumps({"type": "custom-title", "customTitle": f"q{s}-x"}) + "\n")
check("no usable answer: once more", ret.look(con, s, lambda p: "sorry") == "waiting")
go()
check("nothing to fix is an answer, and says nothing to them", ret.look(con, s, lambda p: '{"nothing": "it went well"}') == "nothing" and not fronts())
third = task("Third", ("redo", "again"))
go()
check("a conversation that is gone: failed, no second try", ret.look(con, third) == "failed")
fourth = task("Fourth", ("redo", "again"))
con.execute("UPDATE retros SET started_at=? WHERE started_at IS NOT NULL", (opq.now(),))
check("three a day", go() == [] and row(fourth)["state"] == "waiting")
con.execute("UPDATE retros SET started_at=started_at-2*86400 WHERE started_at IS NOT NULL")
con.execute("UPDATE retros SET at=at-4*86400 WHERE task_id=?", (fourth,))
check("one that waited too long is let go", go() == [] and row(fourth)["state"] == "passed")
check("a secret in the answer is refused", ret.parse('{"moment": "x", "fix": "use ghp_' + "a1B2" * 9 + '"}') is None)
check("0 a day turns it off", ret.tick(con, {**CFG, "RETRO_PER_DAY": "0"}, started.append) == [])
check("q retro lists them", "colour chart" in q("retro")[1])

print(f"retro: {'all passed' if not fails else str(fails) + ' failed'}")
sys.exit(1 if fails else 0)
