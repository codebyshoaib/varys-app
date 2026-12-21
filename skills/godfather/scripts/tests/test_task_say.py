#!/usr/bin/env python3
"""#64, the task pane's box and `q steer`.

The operator, 9 Nov: a box on every task, "except that does not go to that agent itself, instead goes to you and you
can guide that agent going forward". So the box goes to Varys, tagged with the task: POST /api/task/N/say (the
same as `q say --task N`) records a to-godfather event, puts an urgent "message via task #N" on Varys's list and
runs a tick at once. Varys passes it on with `q steer N "<text>"`: typed into the task's live session, tagged
"[from the operator, via Varys]", only for a planning or running task whose session is at its prompt, and only by
Varys or the operator. Pictures (the 9 Nov note: paste, drag or attach) go up as files under the data dir, their
EXIF and text chunks stripped, capped in size. Against a throwaway queue and a dashboard on its own port; the steer
checks type into real tmux panes (the sandbox's own server).
Run: tests/sandbox.sh python3 tests/test_task_say.py"""
import os as _o, pwd as _pw, sys as _s  # #430 home guard: tests write fake logins under HOME, so never a real one
_h, _sb = _o.path.realpath(_o.environ.get("HOME") or "/nonexistent"), _o.path.realpath(_o.environ.get("SANDBOX") or "/nonexistent")
if not _o.environ.get("SANDBOX") or not (_h + "/").startswith(_sb + "/") or _h == _o.path.realpath(_pw.getpwuid(_o.getuid()).pw_dir):
    raise SystemExit("REFUSING to run %s: it writes fake logins under HOME (%s). Run it in a sandbox: tests/sandbox.sh python3 %s (or tests/run-unit.sh <name>)" % (_s.argv[0], _h, _s.argv[0]))
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import zlib
from pathlib import Path

TMP = tempfile.mkdtemp()
PORT = 8813
Path(f"{TMP}/main").mkdir()
Path(f"{TMP}/second").mkdir()
Path(f"{TMP}/config").write_text(f"ACCOUNTS=main={TMP}/main,second={TMP}/second\nGODFATHER_ACCOUNT=main\nUI_PORT={PORT}\n")
KICKS = Path(TMP, "kicks.log")
ENV = {**os.environ, "OPQ_DB": f"{TMP}/q.db", "OPQ_STATE": f"{TMP}/state", "OPQ_CONFIG": f"{TMP}/config", "OPQ_DATA": TMP,
       "OPQ_NO_KICK": "1", "OPQ_KICK_LOG": str(KICKS)}
for k in ("OPQ_TASK", "OPQ_ROLE", "OPQ_SESSION", "OPQ_UNATTENDED", "CLAUDE_CONFIG_DIR"):
    ENV.pop(k, None)
os.environ.update({k: v for k, v in ENV.items() if k.startswith("OPQ_")})
HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
import opq  # noqa: E402

fails = 0


def check(name, got, want=True):
    global fails
    if got != want:
        fails += 1
        print(f"FAIL {name}: got {got!r}, want {want!r}")


def q(*args, role=None):
    env = {**ENV, **({"OPQ_ROLE": role} if role else {})}
    return subprocess.run([sys.executable, str(HERE / "q"), *args], capture_output=True, text=True, timeout=60, env=env)


con = opq.db()
for title in ("alpha: search speed", "beta: docs move", "gamma: being planned", "delta: up next", "eps: finished", "zeta: plan ready"):
    q("add", title)
con.execute("UPDATE tasks SET status='running', session='q1-alpha', session_account='second' WHERE id=1")
con.execute("UPDATE tasks SET status='parked', park_reason='Keep the old host page until March, or drop it?' WHERE id=2")
con.execute("UPDATE tasks SET status='planning', session='p3-gamma', session_account='main' WHERE id=3")
con.execute("UPDATE tasks SET status='ready' WHERE id=4")
con.execute("UPDATE tasks SET status='done', report='done' WHERE id=5")
con.execute("UPDATE tasks SET status='plan_ready' WHERE id=6")
con.commit()


def front(task_id):
    return [dict(m) for m in con.execute("SELECT * FROM messages WHERE task_id=? AND COALESCE(audience,'front')='front' ORDER BY id", (task_id,))]


def events(task_id, kind):
    return [dict(e) for e in con.execute("SELECT * FROM events WHERE task_id=? AND kind=? ORDER BY id", (task_id, kind))]


# ── q say --task: the box's path, from the command line ───────────────────────────────────────────────────
r = q("say", "--task", "1", "keep the admin page's sort order")
check("q say --task: ok", (r.returncode, r.stderr), (0, ""))
check("… it says it went to Varys", "Varys" in r.stdout, True)
ev = events(1, "to-godfather")
check("… a to-godfather event, the operator's, with their words", [(e["actor"], e["text"]) for e in ev], [("operator", "keep the admin page's sort order")])
m = front(1)
check("… one urgent item on Varys's list, tagged with the task",
      [(x["audience"], x["urgent"], x["source"], x["kind"]) for x in m], [("front", 1, "task #1", "task-message")])
check("… it reads 'message via task #1'", m[0]["text"].startswith("message via task #1: keep the admin page's sort order") if m else None, True)
check("… and a tick runs at once", KICKS.exists() and KICKS.read_text().count("kick") >= 1, True)
check("q say --task: a task that isn't there", q("say", "--task", "99", "x").returncode != 0, True)
r = q("say", "--task", "1", "line one\n\nline two " + "word " * 120)
long_item = (front(1) or [{"text": ""}])[-1]["text"]
check("a long message still reaches Varys whole in one line, or says where the rest is",
      "\n" not in long_item and ("line two" in long_item) and ("q show 1" in long_item or len(long_item) < 400), True)

# ── the timeline says it ──────────────────────────────────────────────────────────────────────────────────
tl = opq.task_timeline(con, 1)["entries"]
told = [x for x in tl if x["title"] == "You told Varys"]
check("the timeline: You told Varys, with the words", (len(told) >= 1, told[0]["who"] if told else None,
                                                           "sort order" in (told[0]["why"] if told else "")), (True, "you", True))

# ── q steer: who may, and when ─────────────────────────────────────────────────────────────────────────────
for role in ("worker", "planner", "backoffice", "publisher"):
    r = q("steer", "1", "x", role=role)
    check(f"OPQ_ROLE={role} q steer refuses", r.returncode != 0, True)
r = q("steer", "1", "x", role="worker")
check("… and says who passes words on", "Varys" in (r.stderr + r.stdout), True)
for tid, word in ((2, "q answer"), (6, "q revise"), (5, "q redo"), (4, "not running")):
    r = q("steer", str(tid), "x", role="godfather")
    check(f"#{tid} isn't live: refused, naming {word}", (r.returncode != 0, word in (r.stderr + r.stdout)), (True, True))
r = q("steer", "1", "x", role="godfather")
check("a running task whose session isn't open: refused", r.returncode != 0, True)
check("… nothing recorded", events(1, "steered"), [])

# ── q steer types into the live session (real tmux panes: the sandbox's own server) ──────────────────────
RULE = "\x1b[38;2;136;136;136m" + "─" * 80 + "\x1b[39m"
STATUSL = "  \x1b[38;2;0;153;255mOpus 5.5\x1b[38;2;153;153;153m \x1b[2m│\x1b[0m 35%"


def screen(box):
    return "\n".join(["● Working on it.", "", RULE] + box + [RULE, STATUSL])


def pane(name, text):
    f = Path(TMP, f"{name}.screen")
    f.write_text(text + "\n")
    subprocess.run(["tmux", "kill-session", "-t", f"={name}"], capture_output=True)
    subprocess.run(["tmux", "new-session", "-d", "-s", name, "-x", "120", "-y", "20", f"cat {f}; exec cat > {TMP}/{name}.typed"], check=True)
    time.sleep(0.6)


def typed(name):
    p = Path(TMP, f"{name}.typed")
    return p.read_text() if p.exists() else ""


if shutil.which("tmux") and os.environ.get("TMUX_TMPDIR"):
    pane("q1-alpha", "Allow external CLAUDE.md file imports?\n❯ No, disable external imports\n  Yes")
    r = q("steer", "1", "keep the admin sort order", role="godfather")
    check("a session showing a dialog, not its prompt: refused", (r.returncode != 0, typed("q1-alpha")), (True, ""))
    pane("q1-alpha", screen(["\x1b[39m❯ half typed"]))
    r = q("steer", "1", "keep the admin sort order", role="godfather")
    check("something half-typed in its prompt: refused, nothing typed", (r.returncode != 0, typed("q1-alpha")), (True, ""))
    pane("q1-alpha", screen(["\x1b[39m❯ "]))
    r = q("steer", "1", "keep the admin sort order", role="godfather")
    check("Varys steers a running worker", (r.returncode, r.stderr), (0, ""))
    time.sleep(0.5)
    got = typed("q1-alpha")
    check("… typed into its session, tagged", "[from the operator, via Varys] keep the admin sort order" in got, True)
    check("… telling it to fold it in and keep going, and when to park", ("fold this in and keep going" in got, "q park" in got), (True, True))
    check("… a steered event, Varys's", [(e["actor"], e["text"]) for e in events(1, "steered")], [("godfather", "keep the admin sort order")])
    pane("p3-gamma", screen(["\x1b[39m❯ "]))
    r = q("steer", "3", "plan for Windows too")
    check("the operator steers a planner", (r.returncode, r.stderr), (0, ""))
    time.sleep(0.5)
    check("… typed into the planner's session", "[from the operator, via Varys] plan for Windows too" in typed("p3-gamma"), True)
    tl = opq.task_timeline(con, 1)["entries"]
    on = [x for x in tl if x["title"] == "Varys passed it on"]
    check("the timeline: Varys passed it on", (len(on), on[0]["who"] if on else None), (1, "queue"))
    show = q("show", "1").stdout
    check("q show gives the operator's words in full", "line two " + "word " * 30 in show.replace("  ", " "), True)
else:
    print("(no sandbox tmux: the typing checks are skipped; run through tests/sandbox.sh)")

# ── the dashboard: POST /api/task/N/say, the task's JSON, pictures ───────────────────────────────────────
srv = subprocess.Popen([sys.executable, str(HERE / "godfather-ui")], env=ENV, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
BASE = f"http://127.0.0.1:{PORT}"


def call(path, body=None, token=True, ctype="application/json", raw=None):
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    req = urllib.request.Request(BASE + path, data=data, method="POST" if data is not None else "GET")
    req.add_header("Content-Type", ctype)
    if token:
        req.add_header("X-Varys-Token", Path(TMP, "ui-token").read_text().strip())
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            b = resp.read()
            return resp.status, (json.loads(b) if resp.headers.get_content_type() == "application/json" else b), resp.headers
    except urllib.error.HTTPError as e:
        b = e.read()
        try:
            return e.code, json.loads(b), e.headers
        except ValueError:
            return e.code, b, e.headers
    except (urllib.error.URLError, OSError) as e:  # the server hung up (a body it wouldn't read)
        return 0, {"error": str(e)}, None


try:
    for _ in range(60):
        try:
            if call("/api/state")[0] == 200:
                break
        except OSError:
            pass
        time.sleep(0.3)
    KICKS.write_text("")
    st, j, _ = call("/api/task/4/say", {"text": "can this wait for Monday?"})
    check("POST /api/task/4/say: ok", (st, j.get("ok")), (200, True))
    check("… a to-godfather event, the operator's", [(e["actor"], e["text"]) for e in events(4, "to-godfather")], [("operator", "can this wait for Monday?")])
    check("… an urgent item for Varys, tagged", [(x["urgent"], x["source"], x["text"]) for x in front(4)],
          [(1, "task #4", "message via task #4: can this wait for Monday?")])
    check("… and a tick runs", KICKS.read_text().count("kick") >= 1, True)
    check("an empty box sends nothing", call("/api/task/4/say", {"text": "  "})[0], 400)
    check("too long for one message", call("/api/task/4/say", {"text": "x" * 8001})[0], 400)
    check("no such task", call("/api/task/99/say", {"text": "hi"})[0], 404)
    check("without the page's token: refused", call("/api/task/4/say", {"text": "hi"}, token=False)[0], 403)
    st, t, _ = call("/api/task/4")
    check("the task's JSON lists what was told Varys, not yet delivered",
          [(x["text"], x["delivered"]) for x in t.get("to_godfather", [])], [("can this wait for Monday?", False)])
    con.execute("INSERT INTO artifacts(task_id, path, title, status, created_at) VALUES (4, '/x/load.html', 'Load test results', 'pending', ?)", (time.time(),))
    con.commit()
    st, t, _ = call("/api/task/4")
    check("… and its pages still being published", [(a["title"], a["status"]) for a in t.get("artifacts", [])], [("Load test results", "pending")])

    # a picture: PNG with a text chunk and EXIF; JPEG with an APP1 Exif segment (GPS in both)
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xffffffff)
    png = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 2, 2, 8, 2, 0, 0, 0))
           + chunk(b"tEXt", b"Comment\x00GPS 31.5204,74.3587") + chunk(b"eXIf", b"MM\x00*GPSLatitude 31.5204")
           + chunk(b"IDAT", zlib.compress(b"\x00" + b"\xff\x00\x00" * 2 + b"\x00" + b"\x00\xff\x00" * 2)) + chunk(b"IEND", b""))
    st, j, _ = call("/api/image", raw=png, ctype="image/png")
    check("a pasted picture is saved", (st, j.get("ok")), (200, True))
    saved = Path(j.get("path", "/nonexistent"))
    check("… under the data dir's images folder", saved.parent == Path(TMP, "images") and saved.exists(), True)
    data = saved.read_bytes() if saved.exists() else b""
    check("… its EXIF and text chunks stripped", (b"GPS" in data, b"eXIf" in data, b"tEXt" in data, data.startswith(b"\x89PNG")), (False, False, False, True))
    check("… readable only by the operator", oct(saved.stat().st_mode & 0o777) if saved.exists() else None, "0o600")
    st, b, h = call(j.get("url", "/api/image/x"))
    check("… and served back for the thumbnail", (st, h.get_content_type() if h else None, b == data), (200, "image/png", True))
    jpg = (b"\xff\xd8" + b"\xff\xe0" + struct.pack(">H", 16) + b"JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
           + b"\xff\xe1" + struct.pack(">H", 2 + 30) + b"Exif\x00\x00MM\x00*GPSLatitude 31.52040"
           + b"\xff\xda" + struct.pack(">H", 8) + b"\x01\x01\x00\x00\x3f\x00" + b"\x12\x34\x56" + b"\xff\xd9")
    st, j, _ = call("/api/image", raw=jpg, ctype="image/jpeg")
    data = Path(j.get("path", "/nonexistent")).read_bytes() if st == 200 else b""
    check("a JPEG: saved without its Exif", (st, b"Exif" in data, b"GPS" in data, data[:2], data[-2:]), (200, False, False, b"\xff\xd8", b"\xff\xd9"))
    check("not a picture: refused", call("/api/image", raw=b"hello", ctype="image/png")[0], 415)
    check("too big: refused", call("/api/image", raw=png + b"\x00" * (10 * 1024 * 1024), ctype="image/png")[0], 413)
    check("a picture without the token: refused", call("/api/image", raw=png, ctype="image/png", token=False)[0], 403)
    check("only the images folder is served", call("/api/image/..%2Fq.db")[0], 404)
finally:
    srv.terminate()
    srv.wait(timeout=10)

# ── the briefs ─────────────────────────────────────────────────────────────────────────────────────────────
gf = (HERE / "godfather-CLAUDE.md").read_text()
check("Varys's brief: what to do with a message via task #N", ("message via task #N" in gf, "q steer" in gf), (True, True))
check("… and an [image: …] in a message is a picture to Read", "[image:" in gf, True)
for f in ("worker-brief.md", "planner-brief.md"):
    check(f"{f}: what a [from the operator, via Varys] line is", "[from the operator, via Varys]" in (HERE / f).read_text(), True)

shutil.rmtree(TMP, ignore_errors=True)
if fails:
    print(f"task say: {fails} failed")
    sys.exit(1)
print("task say ok (q say --task, the timeline, q steer: roles, states, the prompt, typed and recorded; /api/task/N/say, pictures, briefs)")
