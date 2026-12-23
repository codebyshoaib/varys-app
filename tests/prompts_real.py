#!/usr/bin/env python3
"""The live half of tests/prompts-real.sh: real Claude Code sessions on real prompts, answered through a throwaway dashboard."""
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

HOME, SB = Path(os.environ["HOME"]).resolve(), os.environ.get("SANDBOX") or "/nonexistent"
if not str(HOME).startswith(str(Path(SB).resolve()) + "/"):
    raise SystemExit("REFUSING to run outside a sandbox: tests/prompts-real.sh")
CLAUDE, HERE = sys.argv[1], Path(__file__).resolve().parent
S = HERE.parent / "skills/varys/scripts"
UI, API, T, W = 8861, 8862, Path(SB) / "t", "q7-real-test"
for d in (T / "godfather", HOME / ".claude"):
    d.mkdir(parents=True)
(T / "config").write_text(f"ACCOUNTS=main={HOME}/.claude\nGODFATHER_ACCOUNT=main\nUI_PORT={UI}\nPRESET=engineer\nDISPLAY_NAME=Varys\n")
HERDR = os.environ.get("SESSIONS_BACKEND") == "herdr"
if HERDR:  # a server of its own; a short name: its socket's path must stay within 108 bytes
    os.environ.update(VARYS_HERDR_SESSION=f"vt{os.getpid() % 100000}", VARYS_HERDR_STATE=str(T / "herdr"))
os.environ.update(OPQ_DB=f"{T}/q.db", OPQ_STATE=f"{T}/state", OPQ_CONFIG=f"{T}/config", OPQ_DATA=str(T), OPQ_NO_KICK="1", OPQ_NO_PUSH="1")
sys.path.insert(0, str(S))
import opq  # noqa: E402
sessions = opq.sessions

fails = 0


def check(name, ok, detail=None):
    global fails
    fails += not ok
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f": {str(detail)[:900]}"), flush=True)


def until(f, secs=30):
    end = time.time() + secs
    while time.time() < end:
        try:
            if f():
                return True
        except Exception:  # noqa: BLE001
            pass
        time.sleep(0.2)
    return False


def http(path, body=None):
    req = urllib.request.Request(f"http://localhost:{UI}{path}", data=None if body is None else json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json", "X-Varys-Token": TOKEN})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def start(name, word, mode="default", trust=True):
    """The real claude, named as Varys names its sessions, given a prompt whose answer from the stand-in API is a tool call."""
    d = T / "godfather" if name == "varys" else T / f"proj-{word}"
    d.mkdir(exist_ok=True)
    log = T / f"pages-{name}-{word}.log"
    (HOME / ".claude.json").write_text(json.dumps({
        "hasCompletedOnboarding": True, "theme": "dark", "bypassPermissionsModeAccepted": True,
        "customApiKeyResponses": {"approved": ["00000000-fake-key-00"], "rejected": []},
        "projects": {str(d): {"hasTrustDialogAccepted": trust, "hasCompletedProjectOnboarding": True}},
        "mcpServers": {"pages": {"command": "python3", "args": [str(HERE / "fakes/pages_mcp.py")], "env": {"PAGES_LOG": str(log)}}}}))
    if sessions.alive(name):
        sessions.close(name)
        sessions.wait_gone(name)
    env = {k: os.environ[k] for k in ("HOME", "PATH", "LANG", "TERM") if k in os.environ}
    ok = sessions.start(name, [CLAUDE, "--name", name, "--permission-mode", mode, f"RUN:{word}@{d}"], cwd=str(d), size=(120, 50), env={
        **env, "ANTHROPIC_BASE_URL": f"http://127.0.0.1:{API}", "ANTHROPIC_API_KEY": "sk-ant-api03-00000000000000-fake-key-00",
        "DISABLE_AUTOUPDATER": "1", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1"})
    if not ok:
        raise SystemExit(f"{name} did not start: {sessions.LAST_ERROR}")
    return d, lambda: log.read_text().splitlines() if log.exists() else []


def row(name):
    return next((r["prompt"] for r in http("/api/state")[1]["needs_view"]["rows"] if r["key"] == f"p{name}"), None)


def screen(name):
    return (sessions.read(name) or "").strip()[-1200:]


def pick(w, role):
    return next(o["n"] for o in w["options"] if o["role"] == role)


con = opq.db()
now = opq.now()
con.execute("INSERT INTO tasks(id, title, status, stake, hands, size, created_at, updated_at, session, session_account, attempts, started_at) "
            "VALUES (7,'A live test','running','build','solo','S',?,?,?,'main',1,?)", (now, now, W, now))
con.commit()
procs = [subprocess.Popen([sys.executable, str(HERE / "fakes/messages_api.py"), str(API), str(T / "api.log")], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL),
         subprocess.Popen([sys.executable, str(S / "varys-ui")], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)]
try:
    TOKEN = ""
    print("sessions in", sessions.BACKEND, "· Claude Code", subprocess.run([CLAUDE, "--version"], capture_output=True, text=True).stdout.strip())
    until(lambda: urllib.request.urlopen(f"http://localhost:{UI}/", timeout=5))
    TOKEN = __import__("re").search(r'token: "([^"]+)"', urllib.request.urlopen(f"http://localhost:{UI}/").read().decode())[1]

    # Varys itself, as it runs (bypass mode), on three deletes at once: the case of 24 Dec
    _, pages = start("varys", "three", "bypassPermissions")
    up = until(lambda: "Do you want" in screen("varys"))
    t0 = time.time()
    check("Varys on three deletes: the app shows it", up and until(lambda: row("varys")), screen("varys"))
    print(f"     … {time.time() - t0:.1f} s after it was on the screen")
    w = row("varys") or {}
    check("… by name, two more behind it", "Old and unused drafts" in w.get("text", "") and w.get("more") == 2, w)
    code, j = http("/api/chat", {"text": "yes", "prompt": w.get("sig")})
    check("typed yes: that one page goes, no other", code == 200 and j.get("answered") == "yes" and until(lambda: pages()) and pages() == ["delete_page Old and unused drafts"], (code, j, pages(), screen("varys")))
    code, j = http("/api/prompt/answer", {"session": "varys", "sig": w.get("sig"), "call": w.get("call"), "n": 1})
    check("the first tap again: refused", code == 409 and len(pages()) == 1, (code, j, pages()))
    until(lambda: (row("varys") or {}).get("more") == 1)
    w = row("varys") or {}
    code, j = http("/api/prompt/answer", {"session": "varys", "sig": w.get("sig"), "call": w.get("call"), "all": [b["id"] for b in w.get("batch") or []]})
    check("Yes to all: the other two", code == 200 and until(lambda: len(pages()) == 3), (code, j, pages(), screen("varys")))
    check("… and nothing is left waiting", until(lambda: row("varys") is None), row("varys"))

    # a worker: No to the first of three
    _, pages = start(W, "three", "bypassPermissions")
    check("a worker on three deletes: under Needs you, on its task", until(lambda: row(W)) and row(W)["task"] == 7, screen(W))
    w = row(W) or {}
    code, j = http("/api/prompt/answer", {"session": W, "sig": w.get("sig"), "call": w.get("call"), "n": pick(w, "no")})
    check("No: nothing is deleted", code == 200 and until(lambda: row(W) is None) and pages() == [], (code, j, pages(), screen(W)))
    check("… and the session hears it", until(lambda: "said No to" in screen(W)), screen(W))

    # a command, with "don't ask again" on the screen
    d, _ = start(W, "bash")
    check("a command: shown word for word", until(lambda: "touch" in (row(W) or {}).get("code", "")), (row(W), screen(W)))
    w = row(W) or {}
    ever = [o["n"] for o in w.get("options", []) if o["forever"]]
    code, j = http("/api/prompt/answer", {"session": W, "sig": w.get("sig"), "n": ever[0] if ever else 2})
    check("\"don't ask again\" is refused", bool(ever) and code == 409 and not (d / "made-by-test").exists(), (ever, code, j))
    code, j = http("/api/task/7/say", {"text": "Yes", "prompt": w.get("sig")})
    check("typed yes on its task: it runs", code == 200 and until(lambda: (d / "made-by-test").exists()), (code, j, screen(W)))

    # a file, and the folder question (No first, no session file yet)
    d, _ = start(W, "write")
    until(lambda: row(W))
    w = row(W) or {}
    code, j = http("/api/prompt/answer", {"session": W, "sig": w.get("sig"), "n": pick(w, "yes")})
    check("a new file: Yes writes it", code == 200 and until(lambda: (d / "hello.txt").exists()), (code, j, screen(W)))
    start(W, "one", trust=False)
    check("a folder it doesn't know: the app asks", until(lambda: "rust" in (row(W) or {}).get("text", "")), (row(W), screen(W)))
    w = row(W) or {}
    code, j = http("/api/prompt/answer", {"session": W, "sig": w.get("sig"), "n": pick(w, "yes")})
    check("… Yes, wherever it stands in the list", code == 200 and until(lambda: "Kitchen plan v04" in (row(W) or {}).get("text", "")), (code, j, screen(W)))

    # a question
    start(W, "ask")
    check("a question: its own answers", until(lambda: "Which account" in (row(W) or {}).get("text", "")), (row(W), screen(W)))
    w = row(W) or {}
    n = next(o["n"] for o in w["options"] if o["label"] == "second")
    code, j = http("/api/prompt/answer", {"session": W, "sig": w["sig"], "call": w.get("call"), "n": n})
    check("… the one picked is the one it gets", code == 200 and until(lambda: "second" in (T / "api.log").read_text().splitlines()[-1]), (code, j, screen(W)))
finally:
    for p in procs:
        p.kill()
    for s in ("varys", W):
        sessions.close(s)
    if HERDR:  # the test's own server, by its own name
        import sessions_herdr
        subprocess.run(["herdr", "session", "stop", sessions_herdr.SERVER], capture_output=True)
        time.sleep(1)
        subprocess.run(["herdr", "session", "delete", sessions_herdr.SERVER], capture_output=True)
    time.sleep(2)  # the last of them stops writing before the sandbox is removed
print(f"{fails} FAILED" if fails else "all ok")
sys.exit(1 if fails else 0)
