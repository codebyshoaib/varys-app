#!/usr/bin/env python3
"""#43: prompts reach the app and are answered there, end to end over HTTP: a throwaway dashboard, Varys and a worker each in a
tmux pane on a prompt (fake_prompt.py: the keys of the real one).

  Needs you      /api/state has a row for each session on a prompt, first, in plain words, with its options and batch
  answering      /api/prompt/answer for the worker, /api/chat/answer for Varys; a stale tap and a stranger's session are refused
  typed          yes / no answers the prompt the page showed; an unclear one says "Pick one above" and is not queued; another
                 message says it waits for the answer, and goes right after it
  presence       a message in the app counts as being here; the gate's words follow, its decision never does
  the queue      a worker on a prompt is not nudged, parked, stopped for time or paused for a limit, and its hours stand still
  the gate       no session may press a key in another, or post to the dashboard as the operator
Run: tests/sandbox.sh python3 skills/varys/scripts/tests/test_prompts_app.py"""
from __future__ import annotations
import os as _o, pwd as _pw, sys as _s  # #430 home guard: tests write fake logins under HOME, so never a real one
_h, _sb = _o.path.realpath(_o.environ.get("HOME") or "/nonexistent"), _o.path.realpath(_o.environ.get("SANDBOX") or "/nonexistent")
if not _o.environ.get("SANDBOX") or not (_h + "/").startswith(_sb + "/") or _h == _o.path.realpath(_pw.getpwuid(_o.getuid()).pw_dir):
    raise SystemExit("REFUSING to run %s: it writes fake logins under HOME (%s). Run it in a sandbox: tests/sandbox.sh python3 %s (or tests/run-unit.sh <name>)" % (_s.argv[0], _h, _s.argv[0]))

import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from importlib.machinery import SourceFileLoader
from pathlib import Path

T = Path(tempfile.mkdtemp())
s = socket.socket()
s.bind(("127.0.0.1", 0))
PORT = s.getsockname()[1]
s.close()
os.environ.update(OPQ_DB=f"{T}/q.db", OPQ_STATE=f"{T}/state", OPQ_CONFIG=f"{T}/config", OPQ_DATA=str(T), OPQ_NO_KICK="1", OPQ_NO_PUSH="1")
for k in ("OPQ_ROLE", "OPQ_TASK", "OPQ_SESSION", "OPQ_UNATTENDED"):
    os.environ.pop(k, None)
(T / "main/sessions").mkdir(parents=True)
(T / "godfather").mkdir()
(T / "config").write_text(f"ACCOUNTS=main={T}/main\nGODFATHER_ACCOUNT=main\nUI_PORT={PORT}\nPRESET=engineer\nDISPLAY_NAME=Varys\n")
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.argv = ["q-dispatch"]
import opq  # noqa: E402
import opq_stuck as S  # noqa: E402

fails = 0


def check(name, ok, detail=None):
    global fails
    if ok:
        print(f"ok   {name}")
    else:
        fails += 1
        print(f"FAIL {name}: {detail!r}")


W = "q7-tidy-pages"
HEAD = ' Tool use\n pages — Delete this page Tool: (MCP)\n' + "╌" * 100 + '\n slug: "{i}"\n title: "{t}"\n' + "╌" * 100 + "\n About the pages — Delete this page Tool:\n │ Permanently delete a page\n"
n_up = 0


def up(name, titles, cwd):
    global n_up
    n_up += 1
    log, spec, sid = T / f"log{n_up}", T / f"spec{n_up}.json", f"SID{n_up}"
    p = T / "main/projects" / __import__("re").sub(r"[^A-Za-z0-9]", "-", cwd) / f"{sid}.jsonl"
    p.parent.mkdir(parents=True, exist_ok=True)
    calls = [(f"{name[:2]}{n_up}c{i}", t) for i, t in enumerate(titles)]
    p.write_text("".join(json.dumps(r) + "\n" for r in [{"type": "user", "timestamp": "2026-12-24T00:00:00.000Z", "uuid": f"u{n_up}", "message": {"role": "user", "content": "tidy up"}}] + [
        {"type": "assistant", "uuid": f"a{n_up}{i}", "timestamp": "2026-12-24T00:00:01.000Z", "message": {"role": "assistant", "content": [{"type": "tool_use", "id": i, "name": "mcp__pages__delete_page", "input": {"slug": i, "title": t}}]}} for i, t in calls]))
    spec.write_text(json.dumps({"name": name, "session": str(T / "main/sessions/PID.json"), "sid": sid, "cwd": cwd, "tx": str(p), "gap": 0.3, "prompts": [
        {"head": HEAD.format(i=i, t=t), "question": "Do you want to proceed?", "options": ["No", "Yes"], "id": i} for i, t in calls]}))
    subprocess.run(["tmux", "kill-session", "-t", f"={name}"], capture_output=True)
    subprocess.run(["tmux", "new-session", "-d", "-s", name, "-x", "110", "-y", "45", f"{sys.executable} {HERE}/fake_prompt.py {spec} {log}"], check=True)
    wait_for(lambda: S.forget() or S.waiting(name))
    return log


def read(log):
    return log.read_text().splitlines() if log.exists() else []


def wait_for(f, secs=8):
    end = time.time() + secs
    while time.time() < end:
        if f():
            return True
        time.sleep(0.1)
    return False


con = opq.db()
now = opq.now()
con.execute("INSERT INTO tasks(id, title, status, stake, hands, size, created_at, updated_at, session, session_account, attempts, started_at) "
            "VALUES (7,'Tidy the pages','running','build','solo','S',?,?,?,'main',1,?)", (now, now, W, now - 3600))
ui = None
try:
    wl = up(W, ["CV drafts", "Roadmap", "Garden plan"], "/srv/p7")
    vl = up("varys", ["Old notes", "Older notes"], str(T / "godfather"))
    ui = subprocess.Popen([sys.executable, str(HERE.parent / "varys-ui")], env=dict(os.environ), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def get(path):
        with urllib.request.urlopen(f"http://localhost:{PORT}{path}", timeout=20) as r:
            return json.loads(r.read())

    def post(path, body):
        req = urllib.request.Request(f"http://localhost:{PORT}{path}", data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json", "X-Varys-Token": opq.UI_TOKEN_FILE.read_text().strip()}, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def alive():
        try:
            return get("/api/health")
        except OSError:
            return None
    wait_for(alive, 20)

    def row(session):
        return next((r for r in get("/api/state")["needs_view"]["rows"] if r["kind"] == "prompt" and r["prompt"]["session"] == session), None)

    # ── Needs you ──
    st = get("/api/state")
    rows = st["needs_view"]["rows"]
    check("Needs you starts with the two sessions on a prompt", [r["kind"] for r in rows[:2]] == ["prompt", "prompt"] and {r["prompt"]["session"] for r in rows[:2]} == {"varys", W}, rows)
    r = row(W)
    check("the worker's: its task, plain words, how many more", r and r["task"] == 7 and r["title"] == "Tidy the pages" and r["ask"] == "Delete the page “CV drafts” from pages. Can't be undone."
          and r["prompt"]["more"] == 2 and [o["role"] for o in r["prompt"]["options"]] == ["no", "yes"], r)
    m = get("/api/m/state")
    check("the phone's state has them too", any(x["kind"] == "prompt" and x.get("prompt", {}).get("session") == W for x in m["needs_view"]["rows"]), m["needs_view"]["rows"])

    # ── the queue leaves it alone ──
    qd = SourceFileLoader("qdispatch", str(HERE.parent / "q-dispatch")).load_module()
    typed = []
    qd.type_message = lambda session, text: typed.append(text)
    qd.log = lambda msg: None
    con.execute("UPDATE tasks SET started_at=? WHERE id=7", (now - 9 * 3600,))  # far past an S task's hours
    f = next((T / "main/sessions").glob("*.json"))
    for f in (T / "main/sessions").glob("*.json"):
        d = json.loads(f.read_text())
        f.write_text(json.dumps({**d, "statusUpdatedAt": (time.time() - 7200) * 1000}))  # two hours on the prompt
    cfg = opq.config()
    for _ in range(3):
        qd.tend_sessions(con, cfg, {})
    t = opq.get_task(con, 7)
    check("two hours on a prompt, nine hours old: not nudged, not parked, not stopped", t["status"] == "running" and not t["nudged_at"] and not typed and W in opq.open_sessions(), (t["status"], typed))
    opq.kv_set(con, "prompt_wait:7", opq.now() - 1000)
    before = opq.get_task(con, 7)["started_at"]
    qd.tend_sessions(con, cfg, {})
    check("the time it waits doesn't count against its hours", 990 < opq.get_task(con, 7)["started_at"] - before < 1010, opq.get_task(con, 7)["started_at"] - before)
    paused = []
    qd.pause = lambda con, t, why, detail=None: paused.append(t["id"])
    opq_policy, opq.usage_policy = opq.usage_policy, lambda *a, **k: {"hard": True, "why": "past the cap"}
    qd.enforce_limits(con, cfg, {})
    check("an account past its stop line: not paused while it waits (that would press Esc)", paused == [], paused)
    opq.usage_policy = opq_policy
    con.execute("UPDATE tasks SET started_at=? WHERE id=7", (opq.now(),))

    # ── answering the worker's ──
    p = row(W)["prompt"]
    code, j = post("/api/prompt/answer", {"session": "someone-else", "sig": p["sig"], "n": 2})
    check("a session that isn't Varys's is refused", code == 409 and "not a session" in j["error"], (code, j))
    code, j = post("/api/prompt/answer", {"session": W, "sig": p["sig"], "call": p["call"], "n": 2})
    check("Yes on the task's card: pressed", code == 200 and j["out"].startswith("Yes: Delete the page “CV drafts”") and wait_for(lambda: read(wl) == ["0 Yes"]), (code, j, read(wl)))
    code, j = post("/api/prompt/answer", {"session": W, "sig": p["sig"], "call": p["call"], "n": 2})
    check("the same tap twice: refused, the next page isn't touched", code == 409 and read(wl) == ["0 Yes"], (code, j, read(wl)))
    ev = con.execute("SELECT actor, text FROM events WHERE kind='answered-prompt' AND task_id=7").fetchone()
    check("it is on the task's record, as the operator's", ev and ev["actor"] == "operator" and "CV drafts" in ev["text"], ev and dict(ev))
    wait_for(lambda: (row(W) or {}).get("ask", "").startswith("Delete the page “Roadmap”"))
    p = row(W)["prompt"]
    code, j = post("/api/task/7/say", {"text": "yes", "prompt": p["sig"]})
    check("yes typed in the task's own box answers it", code == 200 and j.get("answered") == "yes" and wait_for(lambda: read(wl) == ["0 Yes", "1 Yes"]), (code, j, read(wl)))
    wait_for(lambda: (row(W) or {}).get("ask", "").startswith("Delete the page “Garden"))
    p = row(W)["prompt"]
    code, j = post("/api/prompt/answer", {"session": W, "sig": p["sig"], "n": 1})
    check("No: pressed, and the worker is told to carry on without it", code == 200 and wait_for(lambda: any("said No" in x for x in read(wl)), 12), (code, j, read(wl)))
    check("… and the row is gone", wait_for(lambda: row(W) is None), row(W))

    # ── typed into Varys's chat ──
    sig = get("/api/chat")["stuck"]["waiting"]["sig"]
    con.execute("DELETE FROM kv WHERE k=?", (opq.APP_KEY,))
    check("nobody wrote: away", opq.here()[0] is False, opq.here())
    code, j = post("/api/chat", {"text": "YES"})
    check("yes, but the page hadn't shown the prompt: pick one above", code == 409 and j.get("pick") and "Pick one above" in j["error"], (code, j))
    check("… and it isn't queued", not con.execute("SELECT 1 FROM outbox").fetchone() and not read(vl))
    check("the app counts as being here (#43)", opq.here()[0] is True and opq.presence()[0] == "present", (opq.here(), opq.presence()))
    code, j = post("/api/chat", {"text": "keep the last one please"})
    check("another message while it waits: said, not silently queued", code == 202 and j.get("prompt") and "waiting on your answer" in j["why"] and not read(vl), (code, j))
    code, j = post("/api/chat", {"text": "YES", "prompt": sig})
    check("YES in the chat answers it, and says what still waits", code == 200 and j.get("answered") == "yes" and "1 more like it waits" in j["out"] and wait_for(lambda: read(vl) == ["0 Yes"]), (code, j, read(vl)))
    wait_for(lambda: (get("/api/chat").get("stuck") or {}).get("waiting", {}).get("sig") not in (None, sig))
    sig = get("/api/chat")["stuck"]["waiting"]["sig"]
    code, j = post("/api/chat", {"text": "yes", "prompt": sig})
    check("the last one", code == 200 and wait_for(lambda: read(vl)[:2] == ["0 Yes", "1 Yes"]), (code, j, read(vl)))
    check("the message that waited goes right after, once", wait_for(lambda: read(vl)[2:] == ["typed: keep the last one please"], 12), read(vl))

    # ── allow all ──
    vl = up("varys", ["A", "B", "C"], str(T / "godfather"))
    wait_for(lambda: (get("/api/chat").get("stuck") or {}).get("waiting", {}).get("more") == 2)
    w = get("/api/chat")["stuck"]["waiting"]
    code, j = post("/api/chat/answer", {"sig": w["sig"], "all": [b["id"] for b in w["batch"]]})
    check("allow all 3: each on its own prompt", code == 200 and "all 3" in j["out"] and wait_for(lambda: read(vl) == ["0 Yes", "1 Yes", "2 Yes"], 15), (code, j, read(vl)))
finally:
    if ui:
        ui.terminate()
        ui.wait(5)
    for n in (W, "varys"):
        subprocess.run(["tmux", "kill-session", "-t", f"={n}"], capture_output=True)


# ── the gate ──
def gate(tool, inp, **env):
    r = subprocess.run([sys.executable, str(HERE.parent / "q-gate"), "pretool"], input=json.dumps({"tool_name": tool, "tool_input": inp, "cwd": str(T)}),
                       capture_output=True, text=True, env={**os.environ, "OPQ_UNATTENDED": "1", "OPQ_ROLE": "godfather", "OPQ_SESSION": "varys", **env})
    return ((json.loads(r.stdout or "{}").get("hookSpecificOutput") or {}).get("permissionDecision"), r.stdout + r.stderr)


DEL = ("mcp__claude-artifacts__delete_artifact", {"slug": "x", "artifact_title": "Plan"})
opq.app_used(con)
d, out = gate(*DEL)
check("the operator is in the app: still blocked, and it says they are here", d == "deny" and "they are here" in out and "is away" not in out, out)
con.execute("DELETE FROM kv WHERE k=?", (opq.APP_KEY,))
d, out = gate(*DEL)
check("nobody there: still blocked, says away", d == "deny" and "operator is away" in out, out)
for name, cmd in {"tmux keys into a worker": "tmux send-keys -t =q7-tidy-pages: Enter", "herdr keys": "herdr --session varys pane send-keys p1 Enter",
                  "a post to the dashboard": f"curl -s -X POST http://localhost:{PORT}/api/prompt/answer -d '{{}}'",
                  "python": "python3 -c 'import opq_stuck; opq_stuck.answer(\"varys\", \"x\", 1)'"}.items():
    d, out = gate("Bash", {"command": cmd})
    check(f"no session answers a prompt: {name}", d == "deny" and "own tap" in out, out)
con.execute("INSERT INTO approvals(task_id, category, created_at, expires_at) VALUES (7,'operator-only',?,?)", (time.time(), time.time() + 999))
d, out = gate("Bash", {"command": "tmux send-keys -t =varys: Enter"}, OPQ_ROLE="worker", OPQ_TASK="7", OPQ_SESSION=W)
check("… not even with an approval for everything on its task", d == "deny" and "own tap" in out, out)
for name, cmd in {"a test's own pane": "tmux send-keys -t =three3: Down", "a throwaway dashboard": "curl -s -X POST http://localhost:18999/api/prompt/answer -d '{}'",
                  "reading the state": f"curl -s http://localhost:{PORT}/api/state", "a sandboxed test": "tests/sandbox.sh python3 -c 'import sessions; sessions.keys(1)'"}.items():
    d, out = gate("Bash", {"command": cmd})
    check(f"… but {name} is fine", d is None, out)

print("FAILED" if fails else "all ok", fails or "")
sys.exit(1 if fails else 0)
