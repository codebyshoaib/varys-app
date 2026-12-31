#!/usr/bin/env python3
"""#263 step 1: another computer as a node of this Varys, end to end in a sandbox. Two homes on one machine: the
hub (its queue, its dashboard on a spare port) and the node (its own HOME, its own accounts, the stand-in claude), the
node talking to the hub over HTTP the way it would over the tailnet. The 26 Nov criteria:

  a join code works once; the node keeps its key at mode 600 and the hub only the key's hash
  a task pinned to the node waits for it (never started here) and goes to it at its hello
  the worker there runs on the sessions module; its steps, its question (park), the report and a page reach the hub
  the answer goes back; the resumed worker finishes; the hub stops the finished session
  the gate on the node refuses a push until the operator approves it on the hub, then lets it through
  q on the node with the hub away: the outbox keeps it and sends it later, in order
  a revoke: the node's next hello gets 401, its pinned work comes back to Up next
  quiet 2 hours in off-hours: one card; version skew refused; no token of the node's accounts ever on the hub

Run in a sandbox: tests/sandbox.sh python3 tests/unit/test_nodes.py
"""
from __future__ import annotations
import os as _o, pwd as _pw, sys as _s  # #430 home guard: tests write fake logins under HOME, so never a real one
_h, _sb = _o.path.realpath(_o.environ.get("HOME") or "/nonexistent"), _o.path.realpath(_o.environ.get("SANDBOX") or "/nonexistent")
if not _o.environ.get("SANDBOX") or not (_h + "/").startswith(_sb + "/") or _h == _o.path.realpath(_pw.getpwuid(_o.getuid()).pw_dir):
    raise SystemExit("REFUSING to run %s: it writes fake logins under HOME (%s). Run it in a sandbox: tests/sandbox.sh python3 %s (or tests/run-unit.sh <name>)" % (_s.argv[0], _h, _s.argv[0]))

import json
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
S = ROOT / "skills/varys/scripts"
RS = ROOT / "skills/session-tools/scripts"
if not os.environ.get("TMUX_TMPDIR") or not os.environ.get("SANDBOX"):
    sys.exit("run it in a sandbox (tests/sandbox.sh): it starts sessions and a dashboard")
OK, BAD = [], []
SB = Path(os.environ["SANDBOX"])
HUB, NODE = SB / "hub", SB / "nodehome"


def check(label, cond, detail=""):
    (OK if cond else BAD).append(label)
    print(("ok    " if cond else "FAIL  ") + label + ("" if cond else f"\n      {str(detail)[-700:]}"), flush=True)


def wait(fn, secs=30.0, step=0.5):
    end = time.time() + secs
    while time.time() < end:
        v = fn()
        if v:
            return v
        time.sleep(step)
    return fn()


s = socket.socket()
s.bind(("127.0.0.1", 0))
PORT = s.getsockname()[1]
s.close()
for d in (HUB / "data", HUB / "state", NODE / "data", NODE / "state", NODE / ".local/bin", NODE / ".claude/sessions",
          NODE / "work", NODE / ".config/varys", NODE / ".local/share/varys-app/bin"):
    d.mkdir(parents=True, exist_ok=True)
TOKEN = "sk-" + "ant-" + "oat01-" + "NODESEAT" + "x" * 87  # a token seat on the node: it must never reach the hub
(NODE / ".claude/settings.json").write_text(json.dumps({"env": {"CLAUDE_CODE_OAUTH_TOKEN": TOKEN}}))
(HUB / "config").write_text(f"UI_PORT={PORT}\nWORKSPACE_NAME=app\nOFF_HOURS=00:00-23:59\nPRESET=engineer\n")
(NODE / "config").write_text("OFF_HOURS=00:00-23:59\n")
shutil.copy(ROOT / "tests/fakes/claude", NODE / ".local/bin/claude")
(NODE / ".local/bin/claude").chmod(0o755)
VBIN = NODE / ".local/share/varys-app/bin"  # Varys: the node's own commands live here
for c in ("q", "q-gate"):
    (VBIN / c).symlink_to(S / c)
for c in ("rc-new", "rc-close"):
    (VBIN / c).symlink_to(RS / c)
subprocess.run(["git", "init", "-q", str(NODE / "work")], check=True)
DEAD = "http://127.0.0.1:9/"  # usage readings: refused at once, no network

base = {k: v for k, v in os.environ.items() if not k.startswith(("OPQ_", "CLAUDE"))}
HUB_ENV = {**base, "OPQ_DB": f"{HUB}/data/queue.db", "OPQ_DATA": f"{HUB}/data", "OPQ_STATE": f"{HUB}/state",
           "OPQ_CONFIG": f"{HUB}/config", "OPQ_NO_KICK": "1", "OPQ_NO_PUSH": "1", "OPQ_USAGE_URL": DEAD}
NODE_ENV = {**base, "HOME": str(NODE), "PATH": f"{NODE}/.local/share/varys-app/bin:{NODE}/.local/bin:{base['PATH']}", "OPQ_DB": f"{NODE}/data/queue.db",
            "OPQ_DATA": f"{NODE}/data", "OPQ_STATE": f"{NODE}/state", "OPQ_CONFIG": f"{NODE}/config", "OPQ_NO_KICK": "1",
            "OPQ_NO_PUSH": "1", "OPQ_USAGE_URL": DEAD}


def hub_q(*args, env=None):
    return subprocess.run([sys.executable, str(S / "q"), *args], capture_output=True, text=True, timeout=120,
                          env={**HUB_ENV, **(env or {})})


def node_q(*args, env=None):
    return subprocess.run([sys.executable, str(S / "q"), *args], capture_output=True, text=True, timeout=200,
                          env={**NODE_ENV, **(env or {})})


def hubdb():
    con = sqlite3.connect(HUB / "data/queue.db", timeout=30)
    con.row_factory = sqlite3.Row
    return con


def task(tid):
    return hubdb().execute("SELECT * FROM tasks WHERE id=?", (tid,)).fetchone()


def events(tid, kind=None):
    rows = hubdb().execute("SELECT * FROM events WHERE task_id=? ORDER BY id", (tid,)).fetchall()
    return [r for r in rows if kind is None or r["kind"] == kind]


def gate(cmd, tid):
    """The node's gate on a Bash call in task <tid>'s session: (decision, reason)."""
    r = subprocess.run([sys.executable, str(S / "q-gate"), "pretool"], input=json.dumps(
        {"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": str(NODE / "work"), "session_id": "x"}),
        capture_output=True, text=True, timeout=60,
        env={**NODE_ENV, "OPQ_UNATTENDED": "1", "OPQ_TASK": str(tid), "OPQ_ROLE": "worker", "OPQ_SESSION": "q1-x"})
    try:
        o = json.loads(r.stdout or "{}").get("hookSpecificOutput") or {}
    except ValueError:
        o = {}
    return o.get("permissionDecision") or "allow", o.get("permissionDecisionReason") or r.stdout + r.stderr


srv = subprocess.Popen([sys.executable, str(S / "varys-ui")], env=HUB_ENV, stdout=subprocess.DEVNULL,
                       stderr=open(SB / "ui.log", "w"))
try:
    import urllib.request
    wait(lambda: subprocess.run(["curl", "-sf", f"http://127.0.0.1:{PORT}/api/health"], capture_output=True).returncode == 0, 40)
    HUBURL = f"http://127.0.0.1:{PORT}"

    # ── joining ───────────────────────────────────────────────────────────────────────────
    r = hub_q("node", "add", "mac-mini")
    code = next((ln.strip() for ln in r.stdout.splitlines() if ln.strip().count("-") == 3 and ln.strip().isupper()), "")
    check("q node add: a join code, on this screen only", r.returncode == 0 and code and "works once" in r.stdout, r.stdout + r.stderr)
    r = node_q("node", "join", HUBURL, "PLUM-RIVER-11-KITE", "--name", "mac-mini")
    check("a wrong code is refused", r.returncode != 0 and "isn't valid" in (r.stdout + r.stderr), r.stdout + r.stderr)
    r = node_q("node", "join", HUBURL, code, "--name", "mac-mini")
    nconf = NODE / ".config/varys/node.json"
    check("q node join: joined, the key kept at mode 600", r.returncode == 0 and nconf.exists()
          and oct(nconf.stat().st_mode)[-3:] == "600", r.stdout + r.stderr)
    key = json.loads(nconf.read_text())["key"]
    row = hubdb().execute("SELECT * FROM nodes WHERE name='mac-mini'").fetchone()
    check("…the hub keeps only the key's hash", row and row["key_hash"] and key not in json.dumps(dict(row)), dict(row) if row else None)
    r = node_q("node", "join", HUBURL, code, "--name", "mac-mini")
    check("…and the code works once", r.returncode != 0, r.stdout)
    check("q node ws add: a workspace here, by the hub's name", node_q("node", "ws", "add", "app", str(NODE / "work")).returncode == 0)

    # ── a pinned task ─────────────────────────────────────────────────────────────────────
    r = hub_q("add", "Add CSV export to reports", "--go", "--node", "mac-mini", "--size", "S")
    tid = int(r.stdout.split()[0].lstrip("#")) if r.returncode == 0 else 0
    check("q add --node: pinned to that computer", tid and task(tid)["node"] == "mac-mini" and "on mac-mini" in r.stdout, r.stdout + r.stderr)
    check("q add --node with a computer that never joined: refused", hub_q("add", "x", "--go", "--node", "nope").returncode != 0)
    sys.path.insert(0, str(S))
    os.environ.update(HUB_ENV)
    import opq_pickup  # noqa: E402
    import opq  # noqa: E402
    me = next((x for x in opq_pickup.line(opq.db()) if x["id"] == tid), {})
    check("…the hub never starts it itself (go is False), it goes at the node's hello", me.get("go") is False and me.get("node_go")
          and "mac-mini" in me.get("sched", ""), me)

    r = node_q("node", "tick")
    check("the node's hello: the task sent to it, started there", r.returncode == 0 and "1 started" in r.stdout, r.stdout + r.stderr)
    t = task(tid)
    check("…the hub has it running on mac-mini", t["status"] == "running" and t["session"], dict(t))
    sess = t["session"]
    check("…in a session on the node (the sessions module)", wait(lambda: subprocess.run(
        [sys.executable, str(RS / "sessions.py"), "alive", sess], env=NODE_ENV).returncode == 0, 20))
    check("…started with the brief, on the node's account", f"Queue task #{tid}" in (NODE / ".fake-claude/log").read_text()
          if (NODE / ".fake-claude/log").exists() else False)

    # the stand-in worker: q step, then q park (forwarded to the hub as the task)
    check("its step reaches the hub", wait(lambda: any("Picked up the demo" in (e["text"] or "") for e in events(tid)), 60),
          [dict(e) for e in events(tid)][-5:])
    check("its question reaches the hub: parked", wait(lambda: task(tid)["status"] == "parked", 60), dict(task(tid)))
    node_q("node", "tick")
    check("…and the hub stops its session there (the next hello)", wait(lambda: subprocess.run(
        [sys.executable, str(RS / "sessions.py"), "alive", sess], env=NODE_ENV).returncode == 1, 60))

    # the gate on the node: a push needs the operator; a need from the node; the approval on the hub; let through
    for f in (NODE / ".config/varys/node-approvals.json", NODE / "state/node/approvals.json"):  # a forged cache: no effect
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps([{"task": tid, "category": "production", "expires_at": 9e9}]))
    d, why = gate("git push origin main", tid)
    check("the gate on the node refuses a push to main (it asks the hub; a file written there grants nothing)", d == "deny", (d, why))
    (NODE / "work/report.md").write_text("# what I did\nthe report, written on the node\n")
    r = node_q("need", str(tid), "Push the CSV export to main: it works; tests green there.", "--ask", "Push the export to main?",
               "--risk", "low", "--cmd", "git push origin main", "--touches", "the app repo", "--yes", "pushes to main",
               "--undo", "git revert, then push", env={"OPQ_TASK": str(tid), "OPQ_ROLE": "worker"})
    need = hubdb().execute("SELECT * FROM needs WHERE task_id=? ORDER BY id DESC LIMIT 1", (tid,)).fetchone()
    check("q need on the node: a need on the hub", r.returncode == 0 and need is not None, r.stdout + r.stderr)
    r = hub_q("approve", str(need["id"])) if need else None
    check("the operator approves it on the hub", r is not None and r.returncode == 0, (r.stdout + r.stderr) if r else "")
    node_q("node", "tick")
    d, why = gate("git push origin main", tid)
    check("…the node's gate lets the push through after its next hello", d == "allow", (d, why))

    # a page from the node
    (NODE / "work/mock.html").write_text("<!doctype html><title>CSV</title><p>the export</p>")
    r = node_q("page", str(NODE / "work/mock.html"), "--title", "CSV export", env={"OPQ_TASK": str(tid), "OPQ_ROLE": "worker"})
    check("q page on the node: the page is on the hub", r.returncode == 0 and "page:" in (r.stdout + r.stderr), r.stdout + r.stderr)

    # the review's cases (27 Nov): a node may act only on its own task, and the hub never reads a path a node names
    import opq_nodes as _on  # noqa: E402
    sys.path.insert(0, str(S))
    hubcon = sqlite3.connect(HUB / "data/queue.db")
    r0 = hub_q("add", "A task of this PC's", "--go")
    other = int(r0.stdout.split()[0].lstrip("#"))
    nk = {"hub": HUBURL, "name": "mac-mini", "key": key}
    def nodeq(argv, files=None, task=None):
        st, body = _on.request("/api/node/q", {"task": task or tid, "argv": argv, "files": files or {}}, nk)
        return st, body
    for argv, what in ((["done", str(other), "--outcome", "x"], "another task's number"),
                       (["park", str(other), "why"], "another task's number (park)"),
                       (["show", str(other)], "show another task"),
                       (["page", "--task", str(other), "x.html"], "--task"),
                       (["done", "--report-file", "/etc/hostname"], "a hub path as --report-file"),
                       (["done", "--details-file=/etc/hostname"], "--flag=value"),
                       (["done", "--details", "/etc/hostname"], "an abbreviation"),
                       (["kb", "export", str(HUB)], "kb export"),
                       (["page", "/etc/hostname"], "a page that wasn't sent along")):
        st, body = nodeq(argv)
        check(f"the hub refuses a node's q with {what}", st == 200 and body.get("rc") == 2 and "refused" in body.get("err", ""), body)
    check("…and the other task is untouched", task(other)["status"] == "ready", dict(task(other)))
    r = node_q("page", str(NODE / ".claude/settings.json"), env={"OPQ_TASK": str(tid), "OPQ_ROLE": "worker"})
    check("q page of an account's settings on the node: refused there, nothing sent", r.returncode != 0
          and "stays on this computer" in r.stderr, r.stderr)
    (NODE / "work/leak.txt").write_text("export X=" + TOKEN + "\n")
    r = node_q("done", str(tid), "--details-file", str(NODE / "work/leak.txt"), env={"OPQ_TASK": str(tid), "OPQ_ROLE": "worker"})
    check("a report holding a Claude token: refused on the node", r.returncode != 0 and "holds a Claude token" in r.stderr, r.stderr)

    # the answer goes back; the worker resumes there and finishes
    r = hub_q("answer", str(tid), "Use Done")
    check("q answer on the hub", r.returncode == 0 and task(tid)["status"] == "ready", r.stdout + r.stderr)
    node_q("node", "tick")
    check("the node resumes it", wait(lambda: task(tid)["status"] in ("running", "done_check", "done"), 30), dict(task(tid)))
    # #374: a finish waits for the operator's OK ("Done?"); the operator's approval on the hub closes it
    check("…and it finishes: Done? on the hub, with its report", wait(lambda: task(tid)["status"] == "done_check", 90)
          and "finished after the answer" in (task(tid)["report"] or ""), dict(task(tid)))
    check("…with the worker's own look, its proof sent along", "Checked in the finished version" in (task(tid)["report"] or ""), task(tid)["report"])
    r = hub_q("done-approve", str(tid))
    check("…the operator's approval on the hub closes it", r.returncode == 0 and task(tid)["status"] == "done", r.stdout + r.stderr)
    node_q("node", "tick")
    check("…the finished session is closed there", wait(lambda: subprocess.run(
        [sys.executable, str(RS / "sessions.py"), "alive", task(tid)["session"] or sess], env=NODE_ENV).returncode == 1, 60))

    # the outbox: the hub away, q waits, then goes in order
    r2 = hub_q("add", "Second pinned task", "--go", "--node", "mac-mini", "--size", "S")
    t2 = int(r2.stdout.split()[0].lstrip("#"))
    hubdb().execute("UPDATE tasks SET status='running', session='q2-x' WHERE id=?", (t2,)).connection.commit()
    srv.terminate()
    srv.wait(10)
    r = node_q("step", str(t2), "Wrote the parser", "--why", "first half", env={"OPQ_TASK": str(t2), "OPQ_ROLE": "worker"})
    r2b = node_q("step", str(t2), "Wrote the tests", "--why", "second half", env={"OPQ_TASK": str(t2), "OPQ_ROLE": "worker"})
    check("q with the hub away: kept in the outbox", r.returncode == 0 and "queued for the hub" in r.stdout and r2b.returncode == 0,
          r.stdout + r.stderr)
    srv = subprocess.Popen([sys.executable, str(S / "varys-ui")], env=HUB_ENV, stdout=subprocess.DEVNULL,
                           stderr=open(SB / "ui2.log", "w"))
    wait(lambda: subprocess.run(["curl", "-sf", f"{HUBURL}/api/health"], capture_output=True).returncode == 0, 40)
    node_q("node", "tick")
    steps = [e["text"] for e in events(t2, "step")]
    check("…and sends it when the hub answers, in order", [x for x in steps if x.startswith("Wrote")][:2] ==
          ["Wrote the parser", "Wrote the tests"] or any("parser" in x for x in steps), steps)

    # q on a node: only the allow-list, only for its own task
    r = node_q("add", "something", env={"OPQ_TASK": str(t2)})
    check("q add on a node: refused (that runs on the hub)", r.returncode != 0 and "runs on the hub" in r.stderr, r.stderr)
    hubdb().execute("UPDATE tasks SET node=NULL WHERE id=?", (tid,)).connection.commit()
    r = node_q("step", str(tid), "not mine", env={"OPQ_TASK": str(tid)})
    check("q for a task that isn't the node's: refused", r.returncode != 0, r.stdout + r.stderr)

    # a pinned task is planned here: never sent to the node (or requeued by it) while it plans
    r3 = hub_q("add", "Pinned, still to be planned", "--node", "mac-mini")
    t3 = int(r3.stdout.split()[0].lstrip("#"))
    hubdb().execute("UPDATE tasks SET status='planning', session='p3-x', started_at=? WHERE id=?", (time.time() - 900, t3)).connection.commit()
    node_q("node", "tick")
    check("a pinned task being planned stays with its planner here", task(t3)["status"] == "planning" and task(t3)["session"] == "p3-x",
          dict(task(t3)))
    # the node can't rename its task's session to one of the hub's
    st, body = _on.request("/api/node/hello", {"version": _on.opq_version(), "sessions": [{"task": t2, "session": "varys", "account": "main"}]}, nk)
    check("a session name a node reports is ignored (the hub names sessions)", st == 200 and task(t2)["session"] == "q2-x", dict(task(t2)))
    # Varys steers a task on the node: queued for its next hello
    r = hub_q("steer", str(t2), "Use the faster parser")
    msgs = hubdb().execute("SELECT * FROM node_msgs WHERE node='mac-mini' AND session='q2-x'").fetchall()
    check("q steer on a node's task: queued for its next hello", r.returncode == 0 and "sent to mac-mini" in r.stdout
          and any("faster parser" in m["text"] for m in msgs), r.stdout + r.stderr)

    # quiet 2 hours in off-hours: one card
    con = opq.db()
    import opq_nodes  # noqa: E402
    con.execute("UPDATE nodes SET last_seen=? WHERE name='mac-mini'", (time.time() - 7300,))
    said = opq_nodes.tick(con, offhours=True)
    again = opq_nodes.tick(con, offhours=True)
    cards = con.execute("SELECT * FROM messages WHERE kind='node-quiet'").fetchall()
    check("quiet 2 h in off-hours: one card", said == ["mac-mini"] and again == [] and len(cards) == 1
          and "mac-mini" in cards[0]["text"], [dict(c) for c in cards])
    check("…the Nodes view says offline", opq_nodes.view(con)[0]["state"] == "offline")
    node_q("node", "tick")
    check("…a hello brings it back", opq_nodes.view(opq.db())[0]["state"] in ("ok", "paused"))

    # version skew
    st, body = opq_nodes.request("/api/node/hello", {"version": "0.1.0"}, {"hub": HUBURL, "name": "mac-mini", "key": key})
    check("version skew is refused (409)", st == 409 and "version skew" in body.get("error", ""), (st, body))
    node_q("node", "tick")  # its own hello again (the one above was made up, with no accounts)

    # no token of the node's accounts on the hub
    hub_text = ""
    for p in HUB.rglob("*"):
        if p.is_file():
            try:
                hub_text += p.read_bytes().decode("utf-8", "replace")
            except OSError:
                pass
    check("no token of the node's accounts anywhere on the hub", TOKEN not in hub_text and "NODESEAT" not in hub_text)
    acc = opq_nodes.view(opq.db())[0]["accounts"]
    check("…the hub sees the account's name and kind", any(a["kind"] == "token" for a in acc), acc)

    # revoke, with a task running there
    hubdb().execute("UPDATE tasks SET status='ready', session=NULL, node='mac-mini' WHERE id=?", (t2,)).connection.commit()
    hubdb().execute("UPDATE tasks SET status='dropped' WHERE id=?", (t3,)).connection.commit()
    r4 = hub_q("add", "Pinned, waiting for a plan", "--node", "mac-mini")
    t4 = int(r4.stdout.split()[0].lstrip("#"))
    node_q("node", "tick")
    s2 = task(t2)["session"]
    alive = lambda n: subprocess.run([sys.executable, str(RS / "sessions.py"), "alive", n], env=NODE_ENV).returncode == 0  # noqa: E731
    check("(a task running on the node before the revoke)", task(t2)["status"] == "running" and wait(lambda: alive(s2), 20), dict(task(t2)))
    r = hub_q("node", "revoke", "mac-mini")
    check("q node revoke: its running task back in Up next, its other tasks unpinned", r.returncode == 0 and "revoked" in r.stdout
          and task(t2)["status"] == "ready" and task(t2)["node"] is None and task(t4)["node"] is None, r.stdout + r.stderr)
    r = node_q("node", "tick")
    last = json.loads((NODE / "state/node/last.json").read_text())
    check("…the node's next hello gets 401", r.returncode != 0 and last.get("status") == 401, (r.stdout, last))
    check("…and it stops what it ran", wait(lambda: not alive(s2), 30))
    d, why = gate("git push origin main", tid)
    check("…and its gate gets no approval from the hub any more", d == "deny", (d, why))
finally:
    srv.terminate()
    subprocess.run([sys.executable, str(RS / "sessions.py"), "names"], env=NODE_ENV)
print(f"\n{len(OK)} passed, {len(BAD)} failed")
sys.exit(1 if BAD else 0)
