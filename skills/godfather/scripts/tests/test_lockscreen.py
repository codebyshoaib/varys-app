#!/usr/bin/env python3
"""#52: Varys on the lock screen. The dashboard draws a calm, read-only picture of the queue while the PC is locked;
a KDE wallpaper plugin shows it. Checked here: nothing private reaches the picture (a planted name, phone number, Slack
text, plan text, path, link and workspace never do; titles stay hidden unless LOCK_TITLES=short, then cut to 28
characters), the SVG stays inside what QtSvg draws (SVG Tiny: no filters, CSS, classes or dominant-baseline), frames
are written only while locked, every 30 s, atomically, and never while LOCK_VIEW=off; the settings, the dashboard's
preview and the plugin's own files. Against a throwaway queue. Run: tests/sandbox.sh python3 tests/test_lockscreen.py"""
import os as _o, pwd as _pw, sys as _s  # #430 home guard: tests write fake logins under HOME, so never a real one
_h, _sb = _o.path.realpath(_o.environ.get("HOME") or "/nonexistent"), _o.path.realpath(_o.environ.get("SANDBOX") or "/nonexistent")
if not _o.environ.get("SANDBOX") or not (_h + "/").startswith(_sb + "/") or _h == _o.path.realpath(_pw.getpwuid(_o.getuid()).pw_dir):
    raise SystemExit("REFUSING to run %s: it writes fake logins under HOME (%s). Run it in a sandbox: tests/sandbox.sh python3 %s (or tests/run-unit.sh <name>)" % (_s.argv[0], _h, _s.argv[0]))
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
import xml.etree.ElementTree as ET
from importlib.machinery import SourceFileLoader
from pathlib import Path

T = Path(tempfile.mkdtemp())
os.environ.update(OPQ_DB=f"{T}/q.db", OPQ_STATE=f"{T}/state", OPQ_CONFIG=f"{T}/config", OPQ_DATA=str(T), OPQ_NO_KICK="1",
                  XDG_RUNTIME_DIR=str(T / "run"))
for k in ("OPQ_ROLE", "OPQ_TASK", "OPQ_SESSION", "OPQ_UNATTENDED"):
    os.environ.pop(k, None)
(T / "run").mkdir(mode=0o700)
PORT = 8796
Path(f"{T}/config").write_text(f"ACCOUNTS=main={T}/main,second={T}/second\nUI_PORT={PORT}\n")
HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
import opq  # noqa: E402
import godfather_lock as gl  # noqa: E402

fails = 0


def check(name, ok, got=None):
    global fails
    if not ok:
        fails += 1
        print(f"FAIL {name}" + (f": got {got!r}" if got is not None else ""))
    else:
        print(f"ok   {name}")


# ── a state shaped like godfather-ui's, with private things planted in every text field ──────────
NAME, PHONE, SLACK = "Ayesha Siddiqui", "0300 5550142", "ship the hotfix tonight before Bilal wakes"
WS, PATH, LINK, PLAN, ASK, ME = "Client-Acme", "/home/user/samwise-secret-project", "https://example.com/private/42", \
    "SECRETPLAN rewrite billing", "Should I email Zubair about the contract", "Samwise"
TITLE_LONG = "Call Ayesha Siddiqui on 0300 5550142 about the refund"
TITLE_RUN = "Fix flaky checkout test"
NOW = time.time()


def task(i, status, title, size="M", acct=None, **kw):
    return {"id": i, "title": title, "status": status, "size": size, "stake": "build", "hands": "solo", "due": None,
            "account": acct, "session": f"q{i}-{NAME.split()[0].lower()}", "session_account": acct,
            "progress": SLACK, "progress_at": NOW, "plan_summary": PLAN, "plan_path": PATH + "/plan.md", "hold": None,
            "now_flag": 0, "created_at": NOW - 9000, "updated_at": kw.get("updated_at", NOW - 600),
            "started_at": NOW - 3000, "finished_at": kw.get("finished_at"), "reviewed": None, "bead": None,
            "source": PATH, "seen_at": None, "live": None, "workspace": {"id": 2, "name": WS, "colour": "#ff0000"},
            "score": 40, "prio": kw.get("prio", 2), "wake": f"when {NAME} replies", "account_line": f"Running on {acct}",
            "line": None, "line_label": "by priority", "line_others": 0, "held": 0, "sched_why": SLACK,
            "park_reason": ASK if status == "parked" else None, "report": f"{SLACK} {LINK}" if status == "done" else None,
            "needs": [{"id": 1, "category": "slack", "action": SLACK, "status": "open"}] if status == "parked" else None}


TASKS = [task(61, "inbox", f"Ask {NAME} for the logo", "S"), task(62, "inbox", "Inbox thing", "M"),
         task(58, "planning", "Planning thing", "M", "main"), task(54, "plan_ready", TITLE_LONG, "M", updated_at=NOW - 60),
         task(57, "parked", f"{ASK}?", "L", updated_at=NOW - 9000), task(55, "ready", "Next one", "S"), task(56, "ready", "Next two", "M"),
         task(47, "running", TITLE_RUN, "L", "main"), task(51, "running", f"Reply to {NAME}", "M", "second"),
         task(53, "running", "Release notes", "S", "main"),
         task(40, "done", f"Done for {NAME}", "M", "main", finished_at=NOW - 120),
         task(41, "done", "Done earlier", "S", "main", finished_at=NOW - 20000)]
STATE = {
    "now": NOW, "presence": {"state": "away", "why": "screen locked"}, "paused": False, "last_tick": NOW - 60,
    "off_hours": {"window": "19:00-07:00", "start": "19:00", "end": "07:00", "always": False, "on": True, "next": NOW + 3600},
    "godfather": {"session": {"name": "varys", "role": "godfather", "account": "main", "state": "busy", "since": NOW - 30,
                              "mem_gb": 0.4, "claude": True}, "context": {"used": 1, "size": 2, "pct": 40, "at": NOW}},
    "accounts": [{"name": "main", "usage": {"ok": True, "five_hour": 52.0, "seven_day": 61.0, "error": None},
                  "caps": {"five_hour": {"launch": 85, "hard": 90}, "seven_day": {"launch": 90, "hard": 95}}, "colour": "#4fb6ee",
                  "policy": {"why": SLACK}, "limits": {"note": NAME}},
                 {"name": "second", "usage": {"ok": False, "error": f"HTTPError for {NAME}"},
                  "caps": {"five_hour": {"launch": 90, "hard": 95}, "seven_day": {"launch": 90, "hard": 95}}, "colour": None}],
    "machine": {"mem_total_gb": 15.3, "mem_avail_gb": 6.7, "swap_total_gb": 8, "swap_used_pct": 3, "psi_some60": 0.1,
                "psi_full10": 0, "load1": 2.1, "cores": 8, "disk_free_gb": 90, "level": "ok", "why": "", "os": "linux"},
    "sessions": [{"name": f"q47-{NAME.split()[0].lower()}", "role": "worker", "account": "main", "state": "busy", "claude": True, "task": 47},
                 {"name": "p58-plan", "role": "planner", "account": "main", "state": "busy", "claude": True, "task": 58},
                 {"name": "varys", "role": "godfather", "account": "main", "state": "busy", "claude": True},
                 {"name": "my-own", "role": "yours", "account": "main", "state": "idle", "claude": True}],
    "tasks": TASKS,
    "archive": {"today": 7, "week": 20, "earlier": 8, "recent": {"today": [{"id": 40, "title": f"Done for {NAME}"}]}},
    "loose_needs": [{"id": 9, "session": "x", "category": "slack", "action": SLACK, "created_at": NOW}],
    "needs_view": {"rows": [{"task": 54, "title": TITLE_LONG, "ask": ASK, "text": PLAN, "ws": {"name": WS}, "preview": [LINK]},
                            {"task": 57, "title": ASK, "ask": ASK, "text": SLACK, "ws": {"name": WS}, "preview": [LINK]},
                            {"task": None, "need": 9, "title": SLACK, "ask": SLACK, "text": SLACK, "preview": []}],
                   "links": {LINK: "a title"}},
    "events": [{"id": 1, "task_id": 47, "at": NOW, "kind": "slack", "actor": NAME, "text": SLACK}],
    "messages": [{"id": 1, "text": f"{NAME}: {SLACK} {PHONE}"}],
    "persona": {"name": "Varys", "icon": "G", "call_user": ME, "pronouns": "she/her", "call_gf": "Vito"},
    "workspaces": [{"id": 2, "name": WS, "folder": PATH}],
    "away": {"rows": [{"title": TITLE_LONG}]},
    "slack_watch": {"on": True}, "timer": "active",
    "lists": {"you": 4, "open": 36, "total": 30, "top": [{"id": 1, "list": "secretlist", "title": "SECRETLISTTITLE", "n": 1, "text": "SECRETLISTITEM words", "you": True, "wait": "you"}]},
}
PRIVATE = [NAME, "Ayesha", "Siddiqui", PHONE, "5550142", SLACK, "hotfix", "Bilal", WS, "Acme", PATH, "samwise", "Samwise",
           LINK, "example.com", PLAN, "SECRETPLAN", ASK, "Zubair", "she/her", "Vito", "q47-", "p58-", "my-own", "SECRETLISTITEM", "SECRETLISTTITLE", "secretlist"]
TITLES = ["Fix flaky", "Inbox thing", "Planning thing", "Next one", "Release notes", "Done earlier", "logo"]


def _track(label: str) -> str:
    return gl._track(label)


def leaks(text: str, words) -> list:
    low = text.lower()
    return [w for w in words if w.lower() in low]


since = NOW - (72 * 60)
cfg = {**opq.config(), "LOCK_VIEW": "ambient", "LOCK_TITLES": "off"}
v = gl.view(STATE, cfg, since=since, now=NOW)
s = gl.svg(v)
blob = json.dumps(v)

# ── privacy ─────────────────────────────────────────────────────────────────────────────────
check("the view carries no name, phone, Slack text, plan, path, link, workspace or your name", not leaks(blob, PRIVATE), leaks(blob, PRIVATE))
check("…nor does the picture", not leaks(s, PRIVATE), leaks(s, PRIVATE))
check("titles are hidden by default (view)", not leaks(blob, TITLES + [TITLE_LONG]), leaks(blob, TITLES))
check("…and in the picture", not leaks(s, TITLES), leaks(s, TITLES))
check("only the allowed keys at the top of the view", set(v) <= gl.VIEW_KEYS, sorted(set(v) - gl.VIEW_KEYS))
check("a block is a number, a size, whether it waits on you, an account: nothing else",
      all(set(b) <= {"id", "size", "you", "acct"} for ln in v["lanes"] for b in ln["blocks"]),
      [b for ln in v["lanes"] for b in ln["blocks"]][:2])

cfg_t = {**cfg, "LOCK_TITLES": "short"}
vt = gl.view(STATE, cfg_t, since=since, now=NOW)
st = gl.svg(vt)
check("LOCK_TITLES=short shows the running task's title", TITLE_RUN in st, [x["t"] for x in vt.get("titles", [])])
check("…every title cut to 28 characters", all(len(x["t"]) <= 28 for x in vt["titles"]) and vt["titles"], vt["titles"])
check("…three at most, what waits on you first", [x["id"] for x in vt["titles"]] == [54, 57, 47], vt["titles"])
check("…and the long one is cut", any(x["t"].startswith("Call Ayesha") and len(x["t"]) <= 28 for x in vt["titles"]), vt["titles"])
rest = [w for w in PRIVATE if w not in ("Ayesha", "Siddiqui", NAME, "Zubair", ASK)]  # the opted-in titles name them
check("…and still no Slack text, plan, path, link, workspace or your name", not leaks(json.dumps(vt), rest), leaks(json.dumps(vt), rest))
check("LOCK_TITLES with a bad value hides them", not gl.view(STATE, {**cfg, "LOCK_TITLES": "all"}, since=since, now=NOW).get("titles"))

# ── what the picture says ───────────────────────────────────────────────────────────────────
c = v["counts"]
check("counts: 3 need you (plan, parked, a loose need), 3 running, 2 up next, 7 done today",
      (c["need"], c["running"], c["next"], c["done_today"]) == (3, 3, 2, 7), c)
check("since you locked: 1 h 12 m", "1 h 12 m" in s, re.findall(r">([^<]*\bm)<", s)[:3])
check("…1 finished since, 1 new for you", (v["finished"], v["new_for_you"]) == (1, 1), (v["finished"], v["new_for_you"]))
check("accounts by name with their use", [a["name"] for a in v["accounts"]] == ["main", "second"] and v["accounts"][0]["five"] == 52.0, v["accounts"])
check("an account whose use is unknown says so", v["accounts"][1]["five"] is None and "–" in s)
check("the lanes, in the 3D view's order", [ln["key"] for ln in v["lanes"]] == ["lists", "planning", "plan_ready", "ready", "running", "parked"],
      [ln["key"] for ln in v["lanes"]])
lists_lane = v["lanes"][0]
check("#392: the first lane is your lists: counts only, no blocks, nothing of what is on them", lists_lane["n"] == 36 and lists_lane["you"] == 4 and not lists_lane["blocks"], lists_lane)
check("#392: Inbox is merged into Planning (the two inbox tasks and the planning one)", next(ln for ln in v["lanes"] if ln["key"] == "planning")["n"] == 3, v["lanes"][1])
check("#392: the picture says how many wait on you", "4 WAIT ON YOU" in s, None)
run_lane = next(ln for ln in v["lanes"] if ln["key"] == "running")
check("a running block carries its account", sorted(b["acct"] for b in run_lane["blocks"]) == [0, 0, 1], run_lane)
check("plan_ready and parked wait on you", all(b["you"] for ln in v["lanes"] if ln["key"] in ("plan_ready", "parked") for b in ln["blocks"]))
check("Varys working, two queue sessions (yours not counted)", (v["gf"], v["sessions"]) == ("busy", 2), (v["gf"], v["sessions"]))
check("the machine", "8 cores" in s and "6.7 GB free" in s and v["machine"]["level"] == "ok")
check("titles-hidden note in the corner", "titles hidden" in s and "short titles" in st)
for i, n in enumerate((61, 54, 47)):
    check(f"block #{n} is drawn", f">{n}<" in s)

# an odd account name or colour can't break the picture
odd = {**STATE, "accounts": [{**STATE["accounts"][0], "name": "<b>&x", "colour": "red;fill:url(#x)"}]}
so = gl.svg(gl.view(odd, cfg, since=since, now=NOW))
check("an odd account name is replaced, an odd colour ignored", "<b>" not in so and "url(" not in so and "&x" not in so)
check("…and it still parses", ET.fromstring(so) is not None)
many = {**STATE, "tasks": [task(100 + i, "ready", "x", "S") for i in range(20)]}
vm = gl.view(many, cfg, since=since, now=NOW)
nl = next(ln for ln in vm["lanes"] if ln["key"] == "ready")
check("a full lane shows six blocks and how many more", len(nl["blocks"]) <= 6 and nl["more"] == 20 - len(nl["blocks"]), (len(nl["blocks"]), nl.get("more")))
check("…drawn as +n", f"+{nl['more']}" in gl.svg(vm))
gone = {**STATE, "godfather": {"session": None, "context": None}}
check("Varys down shows as down", gl.view(gone, cfg, since=since, now=NOW)["gf"] == "down")

# ── what QtSvg draws (SVG Tiny) ─────────────────────────────────────────────────────────────
root = ET.fromstring(s)
NS = "{http://www.w3.org/2000/svg}"
tags = {e.tag.replace(NS, "") for e in root.iter()}
check("the SVG parses, 1920×1080", root.get("viewBox") == "0 0 1920 1080" and root.get("width") == "1920", root.attrib)
check("only plain shapes and text", tags <= gl.ALLOWED_TAGS, sorted(tags - gl.ALLOWED_TAGS))
attrs = {a for e in root.iter() for a in e.attrib}
for bad in ("style", "class", "filter", "dominant-baseline", "letter-spacing", "href", "{http://www.w3.org/1999/xlink}href", "mask", "clip-path"):
    check(f"no {bad}", bad not in attrs)
fams = {e.get("font-family") for e in root.iter() if e.get("font-family")}
check("one local font family per text (QtSvg ignores fallback lists)", fams <= {"Inter", "Noto Sans Mono"} and all("," not in f for f in fams), fams)
check("no script, image, style or foreignObject", not ({"script", "image", "style", "foreignObject", "filter", "use"} & tags))
check("no gradient or url() fill (the scrim is the plugin's)", "url(" not in s)

# image retention: the layout moves a few pixels each hour
shifts = {gl.view(STATE, cfg, since=since, now=NOW + h * 3600)["shift"] for h in range(6)}
check("the layout shifts each hour, by 8 px at most", len(shifts) > 2 and all(abs(x) <= 8 and abs(y) <= 8 for x, y in shifts), shifts)

# ── the writer: only while locked, every 30 s, atomic ──────────────────────────────────────────
frame = gl.frame_path()
check("the frame lives in XDG_RUNTIME_DIR (memory, not disk)", str(frame) == f"{T}/run/godfather/lock.svg", str(frame))
clock = [1000.0]
locks = []
seq = iter([False, True, True, True, True, False, True])
drawn = []


def lock_fn():
    v_ = next(seq)
    locks.append(v_)
    return v_


w = gl.Writer(state_fn=lambda: STATE, locked_fn=lock_fn, cfg_fn=lambda: {**cfg}, clock=lambda: clock[0])
r = [w.step()]                         # unlocked
check("unlocked: nothing drawn", r[-1] == "unlocked" and not frame.exists(), (r, frame.exists()))
clock[0] += 15; r.append(w.step())     # locked: a frame at once
check("locked: a frame at once", r[-1] == "drawn" and frame.exists(), r)
m1 = frame.stat().st_mtime_ns
check("the frame is the user's alone (0600, its folder 0700)", (frame.stat().st_mode & 0o777, frame.parent.stat().st_mode & 0o777) == (0o600, 0o700),
      (oct(frame.stat().st_mode & 0o777), oct(frame.parent.stat().st_mode & 0o777)))
clock[0] += 15; r.append(w.step())     # 15 s later: not yet
check("15 s later: not redrawn (every 30 s)", r[-1] == "waiting", r)
clock[0] += 15; r.append(w.step())     # 30 s: again
check("30 s later: redrawn", r[-1] == "drawn", r)
check("since you locked counts from the first locked check", w.since == 1015.0 and "finished" in frame.read_text(), w.since)
clock[0] += 15
w.state_fn = lambda: (_ for _ in ()).throw(RuntimeError("db locked"))
before = frame.read_bytes()
clock[0] += 30; r.append(w.step())
check("a failed read keeps the last frame and the thread", r[-1] == "error" and frame.read_bytes() == before, r)
w.state_fn = lambda: STATE
clock[0] += 15; r.append(w.step())     # unlocked again
check("unlocked again: nothing drawn, the lock time forgotten", r[-1] == "unlocked" and w.since is None, (r, w.since))
leftover = [p.name for p in frame.parent.iterdir() if p.name not in ("lock.svg",)]
check("no temporary file left behind", not leftover, leftover)

# atomic: the frame is replaced in one step, never written in place
calls = []
real_replace = os.replace
os.replace = lambda a, b: (calls.append((Path(a).parent, Path(b))), real_replace(a, b))[1]
try:
    gl.write_frame("<svg/>", frame)
finally:
    os.replace = real_replace
check("written beside it and renamed over it (os.replace)", calls == [(frame.parent, frame)], calls)

# the lock check: logind's graphical session, found once; then one loginctl call a check (cheap while unlocked)
fb = T / "fakebin"
fb.mkdir()
(fb / "loginctl").write_text(f"""#!/bin/sh
echo "$*" >> "{T}/loginctl.log"
case "$1 $2" in
  "show-user "*) cat "{T}/display" ;;
  "show-session "*) [ "$2" = "$(cat "{T}/display")" ] && cat "{T}/locked" || {{ echo "No session '$2' known" >&2; exit 1; }} ;;
esac
""")
(fb / "loginctl").chmod(0o755)
(T / "display").write_text("3\n")
(T / "locked").write_text("no\n")
path0 = os.environ["PATH"]
os.environ["PATH"] = f"{fb}:{path0}"
probe = gl.LockProbe()
calls = lambda: (T / "loginctl.log").read_text().splitlines() if (T / "loginctl.log").exists() else []  # noqa: E731
check("probe: unlocked", probe() is False)
check("…finding the graphical session once", [c.split()[0] for c in calls()] == ["show-user", "show-session"], calls())
(T / "locked").write_text("yes\n")
check("probe: locked", probe() is True)
check("…one call a check after that", len(calls()) == 3 and calls()[-1].startswith("show-session 3 -p LockedHint"), calls())
(T / "display").write_text("7\n")
check("a new login: unknown once, then found again", (probe(), probe()) == (None, True) and calls()[-2].startswith("show-user"), calls())
(T / "display").write_text("\n")
check("no graphical session: unknown (never drawn)", gl.LockProbe()() is None)
os.environ["PATH"] = path0

# off: no lock check, the frame removed so the plugin falls back at once
locks.clear()
w2 = gl.Writer(state_fn=lambda: STATE, locked_fn=lock_fn, cfg_fn=lambda: {**cfg, "LOCK_VIEW": "off"}, clock=lambda: clock[0])
check("LOCK_VIEW=off: no lock check at all", w2.step() == "off" and not locks, locks)
check("…and the old frame is removed", not frame.exists())
check("LOCK_VIEW is off by default; titles hidden by default", (opq.DEFAULTS.get("LOCK_VIEW"), opq.DEFAULTS.get("LOCK_TITLES")) == ("off", "off"))

# cost: one frame (the dashboard's whole state, the view, the SVG, the write) against a real queue
ui = SourceFileLoader("gfui", str(HERE / "godfather-ui")).load_module()
con = opq.db()
for i, stt in enumerate(["inbox", "planning", "plan_ready", "ready", "ready", "running", "running", "parked", "done", "done", "done", "ready"]):
    con.execute("INSERT INTO tasks(title, body, status, stake, hands, size, created_at, updated_at, finished_at) VALUES (?,?,?,?,?,?,?,?,?)",
                (f"task {i}", "body", stt, "build", "solo", "SML"[i % 3], NOW - 5000, NOW - 100, NOW - 100 if stt == "done" else None))
w3 = gl.Writer(state_fn=ui.state, locked_fn=lambda: True, cfg_fn=lambda: {**cfg}, clock=time.time)
w3.step()  # warm
t0 = time.thread_time()
for _ in range(5):
    w3.last_draw = None
    w3.step()
per = (time.thread_time() - t0) / 5
check(f"one frame costs {per * 1000:.0f} ms of CPU: under 1% of a core at one per 30 s", per / gl.DRAW_EVERY < 0.01, per)

# ── settings: the dashboard's Personalise saves them ───────────────────────────────────────────
lines = opq.set_personalise(con, {"lock_view": "ambient", "lock_titles": "short"}, "operator")
cf = opq.config()
check("Personalise sets LOCK_VIEW and LOCK_TITLES", (cf["LOCK_VIEW"], cf["LOCK_TITLES"]) == ("ambient", "short") and lines, lines)
qenv = {**os.environ}
qenv.pop("OPQ_ROLE", None)
qr = subprocess.run([sys.executable, str(HERE / "q"), "personalise", "--lock-view", "off", "--lock-titles", "off"], capture_output=True, text=True, env=qenv)
check("q personalise --lock-view / --lock-titles (Varys, on the operator's word)",
      qr.returncode == 0 and (opq.config()["LOCK_VIEW"], opq.config()["LOCK_TITLES"]) == ("off", "off"), qr.stdout + qr.stderr)
qr = subprocess.run([sys.executable, str(HERE / "q"), "personalise"], capture_output=True, text=True, env=qenv)
check("q personalise alone says how the lock screen stands", "lock screen: picture off, titles off" in qr.stdout, qr.stdout + qr.stderr)
qr = subprocess.run([sys.executable, str(HERE / "q"), "personalise", "--lock-view", "ambient"], capture_output=True, text=True,
                    env={**qenv, "OPQ_ROLE": "worker"})
check("…a worker can't", qr.returncode != 0 and opq.config()["LOCK_VIEW"] == "off", qr.stderr)
opq.set_personalise(con, {"lock_view": "ambient", "lock_titles": "short"}, "operator")
for bad in ({"lock_view": "fuller"}, {"lock_titles": "all"}):
    try:
        opq.set_personalise(con, bad, "operator")
        check(f"{bad} refused", False)
    except ValueError:
        check(f"{bad} refused", True)

# the dashboard: the state says how it stands; /lock.svg previews it; /api/personalise saves it
env = {**os.environ}
srv = subprocess.Popen([sys.executable, str(HERE / "godfather-ui")], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
try:
    for _ in range(50):
        try:
            socket.create_connection(("127.0.0.1", PORT), timeout=0.2).close()
            break
        except OSError:
            time.sleep(0.2)
    stj = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{PORT}/api/state", timeout=30).read())
    prev = urllib.request.urlopen(f"http://127.0.0.1:{PORT}/lock.svg", timeout=30)
    body, ctype = prev.read().decode(), prev.headers.get("Content-Type")
    tok = opq.UI_TOKEN_FILE.read_text().strip()
    req = urllib.request.Request(f"http://127.0.0.1:{PORT}/api/personalise", data=json.dumps({"lock_view": "off", "lock_titles": "off"}).encode(),
                                 headers={"X-Varys-Token": tok, "Content-Type": "application/json"}, method="POST")
    saved = json.loads(urllib.request.urlopen(req, timeout=30).read())
finally:
    srv.terminate()
    srv.wait(5)
lk = stj.get("lock") or {}
check("/api/state carries the lock screen's settings and whether KDE has the plugin",
      {"view", "titles", "installed", "in_use", "frame_age", "supported", "why"} <= set(lk), lk)
check("/lock.svg is the picture (image/svg+xml)", body.startswith("<svg") and "image/svg+xml" in (ctype or ""), (ctype, body[:60]))
check("/api/personalise saves the lock screen's settings", saved.get("ok") and opq.config()["LOCK_VIEW"] == "off", saved)

# ── the plugin: a picture, a fallback, nothing to click, no network ──────────────────────────────
PLUG = HERE / "lockscreen" / gl.PLUGIN_ID
meta = json.loads((PLUG / "metadata.json").read_text())
check("metadata: a Plasma/Wallpaper package, id org.godfather.lockscreen",
      meta.get("KPackageStructure") == "Plasma/Wallpaper" and meta["KPlugin"]["Id"] == gl.PLUGIN_ID, meta.get("KPackageStructure"))
kc = ET.parse(PLUG / "contents/config/main.xml").getroot()
entries = {e.get("name") for e in kc.iter() if e.tag.endswith("entry")}
check("config: FallbackImage and FramePath", {"FallbackImage", "FramePath"} <= entries, entries)
qml = (PLUG / "contents/ui/main.qml").read_text()
code = re.sub(r"//[^\n]*", "", qml)
for bad in ("MouseArea", "TapHandler", "DragHandler", "Keys.", "focus: true", "XMLHttpRequest", "http://", "https://", "WebEngine", "Qt.openUrlExternally"):
    check(f"main.qml: no {bad}", bad not in code)
check("main.qml: a WallpaperItem, the fallback image, the frame uncached, its age from FolderListModel",
      all(x in code for x in ("WallpaperItem", "FallbackImage", "cache: false", "FolderListModel", "fileModified")))
check("main.qml: stale after 120 s, reloaded every 15 s", "120" in code and "15000" in code)

# ══ #63: the same picture on a Mac, through a screen saver that asks the dashboard ══════════════════════════════

# ── the lock flag: ioreg's root lists CGSSessionScreenIsLocked in this user's console entry only while locked ──
plat = gl.plat
IOREG = """+-o Root  <class IORegistryEntry, id 0x100000100, retain 31>
    {
      "IOKitBuildVersion" = "Darwin Kernel Version 25.0.0"
      "IOConsoleLocked" = No
      "IOConsoleUsers" = ({"kCGSSessionOnConsoleKey"=Yes,"kSCSecuritySessionID"=100008,"kCGSSessionUserNameKey"="sam",%s"kCGSSessionIDKey"=257,"kCGSSessionUserIDKey"=501,"kCGSessionLoginDoneKey"=Yes},{"kCGSSessionOnConsoleKey"=No,"kCGSSessionUserNameKey"="kim",%s"kCGSSessionUserIDKey"=502})
      "IORegistryPlanes" = {"IOService"="IOService","IOPower"="IOPower"}
    }
"""
LOCKED = '"CGSSessionScreenIsLocked"=Yes,'
check("ioreg: this user's entry with the lock key: locked", plat.console_locked(IOREG % (LOCKED, ""), uid=501) is True)
check("ioreg: without it: not locked", plat.console_locked(IOREG % ("", ""), uid=501) is False)
check("ioreg: another user locked, this one not: not locked", plat.console_locked(IOREG % ("", LOCKED), uid=501) is False)
check("ioreg: …and that other user is locked", plat.console_locked(IOREG % ("", LOCKED), uid=502) is True)
check("ioreg: a user with no console entry: unknown", plat.console_locked(IOREG % (LOCKED, ""), uid=503) is None)
check("ioreg: no IOConsoleUsers (nobody logged in) or no output: unknown",
      (plat.console_locked("+-o Root\n    {\n    }\n", uid=501), plat.console_locked("", uid=501)) == (None, None))
check("ioreg: not on a Mac it isn't even asked", plat.console_locked(uid=501) is None if not plat.DARWIN else True)
check("presence's screen_locked() is unchanged on a Mac (idle time stands in there)",
      "return None  # no reliable lock signal" in Path(plat.__file__).read_text())

# ── the view: "since you left" on a Mac ──
check("since_word is a view key", "since_word" in gl.VIEW_KEYS)
vl = gl.view(STATE, cfg, since=since, now=NOW, since_word="left")
check("…'left' on a Mac, 'locked' on KDE", (vl["since_word"], v["since_word"]) == ("left", "locked"), (vl.get("since_word"), v.get("since_word")))
sl = gl.svg(vl)
check("…the picture says 'Since you left' there", _track("SINCE YOU LEFT") in sl and _track("SINCE YOU LOCKED") not in sl)
check("…and 'Since you locked' on KDE", _track("SINCE YOU LOCKED") in s)
check("a bad since_word reads as locked", gl.view(STATE, cfg, since=since, now=NOW, since_word="<x>")["since_word"] == "locked")

# ── the dashboard's answer to the screen saver: only while you're away, one drawing per 30 s ──
mclock, midle, mlocked, drawn_n = [50000.0], [3.0], [None], [0]
probes = []


def mstate():
    drawn_n[0] += 1
    return STATE


def m_idle():
    probes.append("idle")
    return midle[0]


def m_locked():
    probes.append("locked")
    return mlocked[0]


mcfg = {**cfg}
sv = gl.Saver(state_fn=mstate, idle_fn=m_idle, locked_fn=m_locked, cfg_fn=lambda: mcfg, clock=lambda: mclock[0],
              path=T / "mac" / "saver.json")
mcfg["LOCK_VIEW"] = "off"
r0 = sv.frame()
check("LOCK_VIEW=off: 204 'off', nothing drawn, not even the idle time read", (r0[0], r0[1], r0[2], drawn_n[0], probes) == (204, "", "off", 0, []), (r0, probes))
mcfg["LOCK_VIEW"] = "ambient"
r1 = sv.frame()
check("at the desk (3 s idle, not locked): 204 'here', nothing drawn", (r1[0], r1[1], r1[2], drawn_n[0]) == (204, "", "here", 0), r1[:3])
midle[0] = 9.5
mclock[0] += 6
check("9.5 s idle: still at the desk", sv.frame()[0] == 204)
midle[0] = 10.0
mclock[0] += 6
r2 = sv.frame()
check("10 s idle: the picture (200), drawn once", (r2[0], r2[2], drawn_n[0]) == (200, "drawn", 1), (r2[0], r2[2], drawn_n[0]))
check("…an SVG", r2[1].startswith("<svg"))
mclock[0] += 1
r3 = sv.frame()
check("a second screen asking a second later gets the same drawing", (r3[0], r3[1] == r2[1], r3[2], drawn_n[0]) == (200, True, "cached", 1), (r3[0], r3[2], drawn_n[0]))
mclock[0] += 14
check("15 s later: still the same drawing", (sv.frame()[2], drawn_n[0]) == ("cached", 1), drawn_n[0])
mclock[0] += 15
check("30 s after it: drawn again", (sv.frame()[2], drawn_n[0]) == ("drawn", 2), drawn_n[0])
midle[0], mlocked[0] = 1.0, True
mclock[0] += 30
check("the lock flag counts even with input a second ago (a key at the password box)", sv.frame()[0] == 200)
midle[0], mlocked[0] = None, None
mclock[0] += 30
check("neither signal known: at the desk (204)", sv.frame()[:3:2] == (204, "here"), sv.frame()[:3])
midle[0], mlocked[0] = 2.0, False
r4 = sv.frame()
check("back at the desk: 204, and the drawing is forgotten", (r4[0], sv.cache) == (204, None), (r4[0], sv.cache is None))
midle[0] = 4320.0
mclock[0] += 5
n0 = drawn_n[0]
r5 = sv.frame()
check("away again 5 s later: a fresh drawing, not the old one", (r5[2], drawn_n[0]) == ("drawn", n0 + 1), (r5[2], drawn_n[0]))
check("since you left = now − idle time: 1 h 12 m", "1 h 12 m" in r5[1] and sv.since == mclock[0] - 4320, (sv.since, mclock[0] - 4320))
check("…labelled 'Since you left'", _track("SINCE YOU LEFT") in r5[1])
check("the screen saver's picture: no name, phone, Slack text, plan, path, link, workspace or your name",
      not leaks(r5[1], PRIVATE), leaks(r5[1], PRIVATE))
check("…titles hidden by default", not leaks(r5[1], TITLES), leaks(r5[1], TITLES))
mroot = ET.fromstring(r5[1])
check("…the same SVG Tiny as KDE's (plain shapes and text)", {e.tag.replace(NS, "") for e in mroot.iter()} <= gl.ALLOWED_TAGS)
mclock[0] += 31
sv.state_fn = lambda: (_ for _ in ()).throw(RuntimeError("db locked"))
r6 = sv.frame()
check("a failed read serves the last drawing, never an error page", (r6[0], r6[1] == r5[1]) == (200, True), r6[:1])
sv.cache = None
mclock[0] += 31
check("…and with none: 204", sv.frame()[0] == 204)
sv.state_fn = mstate
seen = gl.saver_seen(T / "mac" / "saver.json")
check("the dashboard notes when the screen saver last asked and what it showed (for the status line)",
      seen.get("asked") == mclock[0] and seen.get("shown_to") and seen.get("shown_from") and seen["shown_to"] >= seen["shown_from"], seen)
check("…in a file only this user can read", (T / "mac" / "saver.json").stat().st_mode & 0o777 == 0o600)
check("…holding times only", set(seen) <= {"asked", "shown_from", "shown_to"} and all(isinstance(x, (int, float)) for x in seen.values()), seen)

# cost: one drawing for the screen saver, against the real queue (con, ui from the cost check above)
sv2 = gl.Saver(state_fn=ui.state, idle_fn=lambda: 600.0, locked_fn=lambda: None, cfg_fn=lambda: {**cfg}, path=T / "mac" / "saver2.json")
sv2.frame()
t0 = time.thread_time()
for _ in range(5):
    sv2.cache = None
    sv2.frame()
per = (time.thread_time() - t0) / 5
check(f"one screen-saver drawing costs {per * 1000:.0f} ms of CPU: under 1% of a core at one per 30 s", per / gl.DRAW_EVERY < 0.01, per)

# ── the page the screen saver shows ──
PAGE = gl.SAVER_SRC / "saver.html"
page = PAGE.read_text()
check("saver.html: in the package beside the screen saver's source", PAGE.exists() and (gl.SAVER_SRC / "GodfatherSaver.m").exists())
pcode = re.sub(r"/\*.*?\*/|(?<!:)//[^\n]*|<!--.*?-->", "", page, flags=re.S)
urls = re.sub(r"http://www\.w3\.org/[\w/.]+", "", pcode)  # the SVG and XML namespaces are names, not addresses
check("saver.html: no address but the dashboard's own (no http:// or https:// to anywhere)", "http://" not in urls and "https://" not in urls)
for bad in ("XMLHttpRequest", "localStorage", "indexedDB", "eval(", "innerHTML", "requestAnimationFrame", "setInterval",
            "@keyframes", "animation:", "<a ", "<form", "<input", "<iframe", "<link", "<img", "@import"):
    check(f"saver.html: no {bad}", bad not in pcode)
check("saver.html: asks /lock/frame.svg every 30 s (the preview /lock.svg), the fallback after 120 s",
      all(x in pcode for x in ("/lock/frame.svg", "/lock.svg", "30000", "120000")))
check("saver.html: draws the SVG it gets as plain shapes and text only (DOMParser, rebuilt element by element)",
      "DOMParser" in pcode and "createElementNS" in pcode and all(f"'{t}'" in pcode for t in gl.ALLOWED_TAGS))
check("saver.html: Inter → SF Pro, Noto Sans Mono → SF Mono", "-apple-system" in pcode and "SF Mono" in pcode)
check("saver.html: nothing private in it", not leaks(page, PRIVATE + TITLES))

# ── the dashboard, as on a Mac (OPQ_PLATFORM=darwin, a stand-in ioreg) ──
MB = T / "macbin"
MB.mkdir()
(MB / "ioreg").write_text(f"""#!/bin/sh
echo "$*" >> "{T}/ioreg.log"
case "$*" in
  *Root*) cat "{T}/ioreg-root" 2>/dev/null ;;
  *IOHIDSystem*) echo '    | |   "HIDIdleTime" = '"$(cat "{T}/idle")"'000000000' ;;
esac
""")
(MB / "ioreg").chmod(0o755)
(T / "idle").write_text("3")
(T / "ioreg-root").write_text(IOREG.replace("=501,", f"={os.getuid()},") % ("", ""))
MPORT = PORT + 1
Path(f"{T}/config-mac").write_text(f"ACCOUNTS=main={T}/main\nUI_PORT={MPORT}\nLOCK_VIEW=ambient\nPRESET=engineer\n")
con.execute("INSERT INTO tasks(title, body, status, stake, hands, size, created_at, updated_at, plan_path) VALUES (?,?,?,?,?,?,?,?,?)",
            (TITLE_LONG, SLACK, "plan_ready", "build", "solo", "M", NOW - 5000, NOW - 100, PATH + "/plan.md"))
con.commit()
menv = {**os.environ, "OPQ_PLATFORM": "darwin", "OPQ_CONFIG": f"{T}/config-mac", "PATH": f"{MB}:{os.environ['PATH']}"}


def get(path):
    try:
        rr = urllib.request.urlopen(f"http://127.0.0.1:{MPORT}{path}", timeout=30)
        return rr.status, rr.read().decode(), dict(rr.headers)
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode(), dict(e.headers)


import urllib.error  # noqa: E402
srv = subprocess.Popen([sys.executable, str(HERE / "godfather-ui")], env=menv, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
try:
    for _ in range(50):
        try:
            socket.create_connection(("127.0.0.1", MPORT), timeout=0.2).close()
            break
        except OSError:
            time.sleep(0.2)
    h1 = get("/lock/frame.svg")
    (T / "idle").write_text("4320")
    time.sleep(gl.PROBE_FOR + 0.2)  # screens asking within PROBE_FOR s share one look at ioreg
    h2 = get("/lock/frame.svg")
    h3 = get("/lock/frame.svg")
    (T / "idle").write_text("1")
    (T / "ioreg-root").write_text(IOREG.replace("=501,", f"={os.getuid()},") % (LOCKED, ""))
    time.sleep(gl.PROBE_FOR + 0.2)
    h4 = get("/lock/frame.svg")
    hp = get("/lock/saver.html")
    hs = get("/api/state")
    hv = get("/lock.svg")
    Path(f"{T}/config-mac").write_text(f"ACCOUNTS=main={T}/main\nUI_PORT={MPORT}\nLOCK_VIEW=off\nPRESET=engineer\n")
    h5 = get("/lock/frame.svg")
finally:
    srv.terminate()
    srv.wait(5)
check("Mac dashboard: at the desk /lock/frame.svg is 204, empty, marked 'here'",
      (h1[0], h1[1], h1[2].get("X-Varys-Lock")) == (204, "", "here"), (h1[0], h1[1][:80], h1[2].get("X-Varys-Lock")))
check("…away (72 min idle): the picture, image/svg+xml", h2[0] == 200 and h2[1].startswith("<svg") and "image/svg+xml" in h2[2].get("Content-Type", ""),
      (h2[0], h2[1][:80]))
check("…'Since you left' 1 h 12 m", _track("SINCE YOU LEFT") in h2[1] and "1 h 12 m" in h2[1])
check("…the same drawing for the next ask", h3[1] == h2[1])
check("…never cached by the web view", "no-store" in h2[2].get("Cache-Control", ""))
check("…nothing private from a real queue (a planted title, plan text and path)", not leaks(h2[1], PRIVATE + [TITLE_LONG[:20]]), leaks(h2[1], PRIVATE))
check("…locked with input a second ago: the picture", h4[0] == 200, h4[0])
check("…LOCK_VIEW=off: 204 'off'", (h5[0], h5[2].get("X-Varys-Lock")) == (204, "off"), (h5[0], h5[2].get("X-Varys-Lock")))
iolog = (T / "ioreg.log").read_text() if (T / "ioreg.log").exists() else ""
check("…the lock flag read from ioreg's root entry, idle time from IOHIDSystem", "-n Root -d1" in iolog and "IOHIDSystem" in iolog, iolog[-200:])
check("/lock/saver.html: the page, text/html, nothing private", hp[0] == 200 and "text/html" in hp[2].get("Content-Type", "")
      and "/lock/frame.svg" in hp[1] and not leaks(hp[1], PRIVATE + TITLES), (hp[0], hp[2].get("Content-Type")))
mlk = json.loads(hs[1]).get("lock") or {} if hs[0] == 200 else {}
check("/api/state on a Mac: the screen saver's status (not installed here), when it last asked",
      mlk.get("platform") == "darwin" and mlk.get("installed") is False and (mlk.get("asked") or 0) > NOW - 600, {k: mlk.get(k) for k in ("platform", "installed", "asked")})
check("/lock.svg (the preview) says 'Since you left' on a Mac", hv[0] == 200 and _track("SINCE YOU LEFT") in hv[1])

# the KDE writer isn't started on a Mac (nothing there reads its file)
wr = subprocess.run([sys.executable, "-c", f"""import sys, threading
from importlib.machinery import SourceFileLoader
ui = SourceFileLoader('gfui', {str(HERE / 'godfather-ui')!r}).load_module()
ui.ThreadingHTTPServer.serve_forever = lambda self: None
ui.main()
print(sorted(t.name for t in threading.enumerate()))"""], capture_output=True, text=True, env={**menv, "OPQ_CONFIG": f"{T}/config-mac"}, timeout=60)
check("Mac: the KDE lock-screen writer thread isn't started", wr.returncode == 0 and "lock-screen" not in wr.stdout, wr.stdout + wr.stderr[-300:])
wr = subprocess.run([sys.executable, "-c", f"""import sys, threading
from importlib.machinery import SourceFileLoader
ui = SourceFileLoader('gfui', {str(HERE / 'godfather-ui')!r}).load_module()
ui.ThreadingHTTPServer.serve_forever = lambda self: None
ui.main()
print(sorted(t.name for t in threading.enumerate()))"""], capture_output=True, text=True, env={**os.environ, "OPQ_CONFIG": f"{T}/config-mac"}, timeout=60)
check("…and on Linux it still is", wr.returncode == 0 and "lock-screen" in wr.stdout, wr.stdout + wr.stderr[-300:])

print("lockscreen ok" if not fails else f"{fails} failure(s)")
sys.exit(1 if fails else 0)
