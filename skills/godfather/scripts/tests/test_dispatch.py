#!/usr/bin/env python3
"""The dispatcher's schedule and reminders, against a throwaway queue with the clock and the launcher
stubbed: what starts at noon, what starts at night and in which order, and that Varys hears
about a waiting plan once. Run: tests/sandbox.sh python3 tests/test_dispatch.py"""
import os as _o, pwd as _pw, sys as _s  # #430 home guard: tests write fake logins under HOME, so never a real one
_h, _sb = _o.path.realpath(_o.environ.get("HOME") or "/nonexistent"), _o.path.realpath(_o.environ.get("SANDBOX") or "/nonexistent")
if not _o.environ.get("SANDBOX") or not (_h + "/").startswith(_sb + "/") or _h == _o.path.realpath(_pw.getpwuid(_o.getuid()).pw_dir):
    raise SystemExit("REFUSING to run %s: it writes fake logins under HOME (%s). Run it in a sandbox: tests/sandbox.sh python3 %s (or tests/run-unit.sh <name>)" % (_s.argv[0], _h, _s.argv[0]))
import os
import sys
import tempfile
import time
from importlib.machinery import SourceFileLoader
from pathlib import Path

TMP = tempfile.mkdtemp()
os.environ.update(OPQ_DB=f"{TMP}/q.db", OPQ_STATE=f"{TMP}/state", OPQ_CONFIG=f"{TMP}/config", OPQ_DATA=TMP)
HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
sys.argv = ["q-dispatch"]
import opq  # noqa: E402

qd = SourceFileLoader("qdispatch", str(HERE / "q-dispatch")).load_module()
fails = 0


def check(name, got, want):
    global fails
    if got != want:
        fails += 1
        print(f"FAIL {name}: got {got!r}, want {want!r}")


def has(name, text, part):
    """A check that a text holds a part; shows the whole text when it doesn't."""
    check(name, part if part in (text or "") else text, part)


def at(day, hh, mm=0):
    return time.mktime((2026, 11, day, hh, mm, 0, 0, 0, -1))


CLOCK = [at(3, 12)]
opq.now = lambda: CLOCK[0]
launched, typed = [], []
qd.launch = lambda con, cfg, t, acct: launched.append(t["id"]) or True
qd.type_message = lambda session, text: typed.append(text)
qd.log = lambda msg: None
CFG = {**opq.config(), "MAX_LAUNCH_PER_TICK": "10"}


def fresh():
    con = opq.db()
    con.execute("DELETE FROM tasks")
    return con


def add(con, i, status="ready", **kw):
    t = opq.now() - 3600
    cols = {**dict(id=i, title=f"task {i}", status=status, stake="build", hands="solo", size="S", created_at=t, updated_at=t), **kw}
    con.execute(f"INSERT INTO tasks({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", tuple(cols.values()))


def view(cap):
    return [{"name": "second", "policy": {"launch": True, "why": ""}, "cap": cap}]


# ── noon (on-hours): plans, "now" and resumes start; approved work waits, even with your priority ──
con = fresh()
add(con, 1, status="inbox")
add(con, 2)                                                    # auto: waits for 19:00
add(con, 3, sched_order=1)                                     # your priority 1: still waits for 19:00
add(con, 4, now_flag=1)
add(con, 5, resume_prompt="carry on", session="q5-x", carry_on=1)  # the machine paused it: carries on any time
add(con, 6, resume_prompt="answer", session="q6-x")            # answered by the operator: waits in Up next for 19:00
launched.clear()
qd.dispatch(con, CFG, view(2), [])
check("noon starts now, then the plan", launched, [4, 1])
launched.clear()
qd.dispatch(con, CFG, view(5), [])
check("noon with room: what the machine paused too, never approved or answered work", sorted(launched), [1, 4, 5])

# ── 22:00: auto work starts, the operator's order first, then by score ──
CLOCK[0] = at(3, 22)
con = fresh()
add(con, 10)
add(con, 11, sched_order=2)
add(con, 12, sched_order=1)
add(con, 13, stake="fire")
add(con, 14, held=1, sched_order=1)                            # on hold: never, even first in your list
add(con, 15, status="inbox", held=1)                           # on hold before its plan: no planner either
add(con, 16, status="inbox", hands="mine")                     # the operator's own: never
add(con, 17, prio=0)                                           # P0: right after your order (13, a fire, is P0 too: score breaks the tie)
add(con, 18, prio=1, resume_prompt="answer", session="q18-x")  # answered in the day, P1: its turn by priority
add(con, 19, prio=4, stake="fire")                             # P4 goes last, whatever its stake
launched.clear()
qd.dispatch(con, CFG, view(9), [])
check("night: your order, then by priority (then score); nothing on hold or yours", launched, [12, 11, 13, 17, 18, 10, 19])
check("nothing held while there is room", opq.kv_get(con, "launch_hold"), "")

# ── a plan waiting for the operator reaches Varys once ──
CLOCK[0] = at(3, 12)
con = fresh()
add(con, 20, status="plan_ready")
gf = {"status": "idle", "updatedAt": (opq.now() - 600) * 1000}
typed.clear()
for step in range(4):  # two hours of ticks, 31 minutes apart
    CLOCK[0] += 31 * 60
    gf["updatedAt"] = (CLOCK[0] - 600) * 1000
    qd.poke_godfather(con, gf, "present")
check("one reminder for one waiting plan", sum("plan ready" in x for x in typed), 1)
con.execute("UPDATE tasks SET poked_at=NULL WHERE id=20")  # the planner revised it: a new plan
qd.poke_godfather(con, gf, "present")
check("a new plan is a new reminder", sum("plan ready" in x for x in typed), 2)

# ── Fix A (#11): an approved task whose hands were never set (NULL) still starts ──
# On 3 Nov #7/#8/#10 sat approved with hands NULL; the dispatcher only took hands solo/review and said nothing.
CLOCK[0] = at(3, 17, 17)
con = fresh()
add(con, 30, hands=None, now_flag=1)                           # approved, "now", hands never set
add(con, 31, hands="mine", now_flag=1)                         # the operator's own: still never
launched.clear()
qd.dispatch(con, CFG, view(5), [])
check("hands NULL starts like solo; the operator's own never", launched, [30])
qq = SourceFileLoader("qcmd", str(HERE / "q")).load_module()
add(con, 32, status="plan_ready", hands=None)
add(con, 33, status="plan_ready", hands="review")
for i in (32, 33):
    qq.approve_plan(con, opq.get_task(con, i), "")
check("approving a plan gives NULL hands to the queue", opq.get_task(con, 32)["hands"], "solo")
check("approving a plan keeps review", opq.get_task(con, 33)["hands"], "review")

# ── Fix B (#11): a long brief (or resume prompt) goes through a file, not the command line ──
# On 3 Nov #9 failed 3 times and #10 once with "command too long": the 11-12k plan was in the brief.
qd2 = SourceFileLoader("qdispatch2", str(HERE / "q-dispatch")).load_module()
ran = []
qd2.rc = lambda cmd, account=None, extra_env=None, timeout=180: ran.append(cmd) or __import__("subprocess").CompletedProcess(cmd, 0, "", "")
qd2.log = lambda msg: None
real_tmux = opq.open_sessions
opq.open_sessions = lambda: {}
con = fresh()
long_brief = "The operator approved this plan. Carry it out.\n" + ("plan line with detail. " * 700)   # ~16k characters
add(con, 40, brief=long_brief, now_flag=1)
add(con, 41, brief="short brief", now_flag=1)
add(con, 42, resume_prompt="Answer to your question: " + "x" * 9000, session="q42-task-42", session_account="second")
add(con, 43, brief="It's the operator's call. " * 230, now_flag=1)   # #263: ~6k characters, 690 apostrophes
add(con, 44, resume_prompt="Answer to your question: carry on.", session="q44-task-44", session_account="second")
for i in (40, 41, 42, 43, 44):
    qd2.launch(con, CFG, opq.get_task(con, i), "second")
opq.open_sessions = real_tmux
prompts = [cmd[cmd.index("--prompt") + 1] for cmd in ran]
check("five launches ran", len(ran), 5)
if len(prompts) == 5:
    check("#263: a short brief full of apostrophes goes through a file (quoted, it would pass tmux's limit)",
          len(prompts[3]) < 1000 and prompts[3].startswith("[Queue task #43"), True)
    check("a 16k brief is passed as a short pointer", len(prompts[0]) < 1000, True)
    check("the pointer keeps the queue header (the dashboard finds the brief by it)", prompts[0].startswith("[Queue task #40"), True)
    import re as _re
    files = _re.findall(r"(/\S+?\.md)\b", prompts[0])
    check("the pointer names a file under DATA_DIR/briefs", bool(files) and files[0].startswith(f"{TMP}/briefs/40-worker-"), True)
    check("the file holds the whole brief", bool(files) and long_brief.strip() in Path(files[0]).read_text(), True)
    # (the worker brief's own text is over the limit since #263's q wait line, so a "short" brief goes by file too: what
    # matters is that its words reach the session, in the prompt or in the file it names)
    f41 = _re.findall(r"(/\S+?\.md)\b", prompts[1])
    check("a short brief reaches the session, inline or by file", "short brief" in prompts[1] or (bool(f41) and "short brief" in Path(f41[0]).read_text()), True)
    check("a short resume prompt still goes inline", prompts[4].endswith("carry on.") and "briefs/" not in prompts[4], True)
    check("a long resume prompt goes through a file too", len(prompts[2]) < 1000 and "/briefs/42-worker-" in prompts[2], True)
check("the long-brief task is running", opq.get_task(con, 40)["status"], "running")

# ── #57: each queue session gets a kernel cap, in the queue's own slice; Varys and the publisher never do ──
GIB = 1024 ** 3
CAPS = {"high": 3276 * 1048576, "max": 5242 * 1048576, "swap": 1638 * 1048576, "high_gb": 3.2, "max_gb": 5.1, "swap_gb": 1.6, "floored": False}
real_caps_state, real_session_caps = opq.caps_state, opq.session_caps
opq.caps_state = lambda: {"available": True, "why": ""}
opq.session_caps = lambda cfg=None, total_gb=None, task=None: dict(CAPS)
qd3 = SourceFileLoader("qdispatch3", str(HERE / "q-dispatch")).load_module()
ran3 = []
qd3.rc = lambda cmd, account=None, extra_env=None, timeout=180: ran3.append(cmd) or __import__("subprocess").CompletedProcess(cmd, 0, "", "")
qd3.log = lambda msg: None
opq.open_sessions = lambda: {}
con = fresh()
add(con, 50, now_flag=1)                                                  # a worker
add(con, 51, status="inbox")                                              # a planner
add(con, 52, resume_prompt="carry on", session="q52-task-52", session_account="second", carry_on=1)   # a resume
for i in (50, 51, 52):
    qd3.launch(con, CFG, opq.get_task(con, i), "second")


def flags(cmd):
    return {k: cmd[cmd.index(k) + 1] for k in ("--slice", "--mem-high", "--mem-max", "--swap-max") if k in cmd}


want = {"--slice": "varys-queue.slice", "--mem-high": "3276M", "--mem-max": "5242M", "--swap-max": "1638M"}
check("a worker starts capped, in the queue's slice", flags(ran3[0]) if ran3 else None, want)
check("a planner too", flags(ran3[1]) if len(ran3) > 1 else None, want)
check("a resumed session too", flags(ran3[2]) if len(ran3) > 2 else None, want)
ran3.clear()
opq.GODFATHER_DIR.mkdir(parents=True, exist_ok=True)
opq.claude_in = lambda name: None
qd3.ensure_godfather(con, CFG)
check("Varys is never capped", bool(ran3) and not flags(ran3[0]), True)
ran3.clear()
con.execute("INSERT INTO artifacts(path, status, created_at) VALUES ('x.html', 'pending', 0)")
qd3.tend_publisher(con, CFG, "ok")
check("the publisher is never capped", bool(ran3) and not flags(ran3[0]), True)
opq.caps_state = lambda: {"available": False, "why": "macOS has no cgroups"}
ran3.clear()
con = fresh()
add(con, 53, now_flag=1)
qd3.launch(con, CFG, opq.get_task(con, 53), "second")
check("no cgroups here: no cap flags (the guards are the protection)", flags(ran3[0]) if ran3 else None, {})

# ── each tick re-caps a session whose cap differs from the settings, and caps the pool; also one started before #57 ──
opq.caps_state = lambda: {"available": True, "why": ""}
opq.queue_scopes = lambda: [
    {"name": "q60-a", "unit": "vyq-q60-a.scope", "high": CAPS["high"], "max": CAPS["max"], "swap": CAPS["swap"]},     # as set: left alone
    {"name": "q61-b", "unit": "vyq-q61-b.scope", "high": 2 * GIB, "max": 3 * GIB, "swap": None},                    # the settings changed
    {"name": "p62-c", "unit": "tmux-spawn-123.scope", "high": None, "max": None, "swap": None},                    # started before #57
    {"name": "q63-d", "unit": None, "high": None, "max": None, "swap": None}]                                     # no scope found
opq.pool_state = lambda cfg=None: {"high": None, "max": None, "used": 0, "used_gb": 0.0}
opq.pool_caps = lambda cfg=None, total_gb=None: {"high": 16 * GIB, "max": 19 * GIB, "high_gb": 16.0, "max_gb": 19.0}
ran3.clear()
qd3.apply_caps(con, CFG)
sp = [c for c in ran3 if c[:4] == ["systemctl", "--user", "set-property", "--runtime"]]
units = [c[4] for c in sp]
check("re-capped: the changed one and the old one, not the one already right", units, ["vyq-q61-b.scope", "tmux-spawn-123.scope", "varys-queue.slice"])
check("a session's three values", sp[0][5:] if sp else None, ["MemoryHigh=3276M", "MemoryMax=5242M", "MemorySwapMax=1638M"])
check("the pool's two", sp[-1][5:] if sp else None, ["MemoryHigh=16384M", "MemoryMax=19456M"])
opq.pool_state = lambda cfg=None: {"high": 16 * GIB, "max": 19 * GIB, "used": 0, "used_gb": 0.0}
opq.queue_scopes = lambda: []
ran3.clear()
qd3.apply_caps(con, CFG)
check("nothing to change: no calls", ran3, [])
opq.caps_state = lambda: {"available": False, "why": "x"}
qd3.apply_caps(con, CFG)
check("no cgroups: apply_caps does nothing", ran3, [])

# ── #73: each session's limits follow its task's priority: P0 and "now" ×1.5 memory and the CPU first ──
opq.session_caps = real_session_caps
real_ram = opq.ram_gb
opq.ram_gb = lambda: 31.0226   # this PC's 31 GB
LCFG = {**CFG, "SESSION_MEM_HIGH_PCT": "24", "SESSION_MEM_MAX_PCT": "32", "SESSION_SWAP_MAX_PCT": "10"}
U, P0C = opq.session_caps(LCFG), opq.session_caps(LCFG, None, {"prio": 0})
M = 1048576
opq.caps_state = lambda: {"available": True, "why": "", "cpu": True, "cpu_why": ""}
opq.pool_state = lambda cfg=None: {"high": opq.pool_caps(LCFG)["high"], "max": opq.pool_caps(LCFG)["max"], "used": 0, "used_gb": 0.0}
opq.pool_caps = lambda cfg=None, total_gb=None: {"high": int(31.0226 * 0.6 * GIB) // M * M, "max": int(31.0226 * 0.7 * GIB) // M * M}
con = fresh()
add(con, 70, status="running", prio=0, session="q70-urgent")
add(con, 71, status="running", prio=2, session="q71-normal")
add(con, 72, status="running", prio=4, session="q72-someday")
add(con, 73, status="running", prio=2, session="q73-now", started_now=1)
add(con, 74, status="running", prio=2, session="q74-was-p0")


def scope(name, c, use=GIB, w=None, quota=None):
    return {"name": name, "unit": f"vyq-{name}.scope", "path": f"/x/vyq-{name}.scope", "high": c["high"], "max": c["max"], "swap": c["swap"],
            "current": int(use), "cpu_weight": w, "cpu_quota": quota}


SCOPES = [scope("q70-urgent", U), scope("q71-normal", U, w=100), scope("q72-someday", U), scope("q73-now", P0C, w=400),
          scope("q74-was-p0", P0C, use=10.5 * GIB, w=400)]
opq.queue_scopes = lambda: [dict(x) for x in SCOPES]


def props():
    """{unit: [values]} of the tick's set-property calls."""
    return {c[4]: c[5:] for c in ran3 if c[:4] == ["systemctl", "--user", "set-property", "--runtime"]}


logged = []
qd3.log = lambda msg: logged.append(msg)
ran3.clear()
qd3.apply_caps(con, LCFG)
got = props()
sz = opq.systemd_size
check("P0: raised to ×1.5, CPU weight 400, no quota", got.get("vyq-q70-urgent.scope"),
      [f"MemoryHigh={sz(P0C['high'])}", f"MemoryMax={sz(P0C['max'])}", f"MemorySwapMax={sz(P0C['swap'])}", "CPUWeight=400"])
check("… that's 11.2 / 14.9 / 4.7 GB here", (P0C["high_gb"], P0C["max_gb"], P0C["swap_gb"]), (11.2, 14.9, 4.7))
check("a P2 already right: left alone", "vyq-q71-normal.scope" in got, False)
check("a P4: only its weight differs, 25", got.get("vyq-q72-someday.scope"),
      [f"MemoryHigh={sz(U['high'])}", f"MemoryMax={sz(U['max'])}", f"MemorySwapMax={sz(U['swap'])}", "CPUWeight=25"])
check('"now" counts as P0: already right, left alone', "vyq-q73-now.scope" in got, False)
v74 = got.get("vyq-q74-was-p0.scope") or []
check("a demotion (P0 → P2): the slow line and swap drop at once, CPU back to 100",
      [x for x in v74 if not x.startswith("MemoryMax=")], [f"MemoryHigh={sz(U['high'])}", f"MemorySwapMax={sz(U['swap'])}", "CPUWeight=100"])
mx74 = next((int(x.split("=")[1][:-1]) * M for x in v74 if x.startswith("MemoryMax=")), None)
check("… its stop line never under what it uses + 10% (10.5 GB → 11.55 GB), nor above where it was",
      mx74 is not None and 10.5 * GIB * 1.1 <= mx74 <= P0C["max"] and mx74 > U["max"], True)
has("… and the log says so", " | ".join(x for x in logged if "q74" in x), "steps down")
# the next tick: the use went down, so the stop line follows to the usual
SCOPES[4] = scope("q74-was-p0", {"high": U["high"], "max": mx74, "swap": U["swap"]}, use=5 * GIB, w=100)
SCOPES[0] = scope("q70-urgent", P0C, w=400)
SCOPES[2] = scope("q72-someday", U, w=25)
ran3.clear()
qd3.apply_caps(con, LCFG)
got = props()
check("… next tick, 5 GB in use: down to the usual 9.9 GB", got.get("vyq-q74-was-p0.scope"),
      [f"MemoryHigh={sz(U['high'])}", f"MemoryMax={sz(U['max'])}", f"MemorySwapMax={sz(U['swap'])}", "CPUWeight=100"])
check("… and the rest are right: no other call", sorted(got), ["vyq-q74-was-p0.scope"])
# q priority P2 → P0 on a running task: the next tick raises it
con.execute("UPDATE tasks SET prio=0 WHERE id=71")
ran3.clear()
qd3.apply_caps(con, LCFG)
check("P2 → P0: the next tick raises it", props().get("vyq-q71-normal.scope"),
      [f"MemoryHigh={sz(P0C['high'])}", f"MemoryMax={sz(P0C['max'])}", f"MemorySwapMax={sz(P0C['swap'])}", "CPUWeight=400"])
# a quota for P4 when set; taken off again when the setting is emptied
SCOPES[1] = scope("q71-normal", P0C, w=400)
ran3.clear()
qd3.apply_caps(con, {**LCFG, "SESSION_CPU_QUOTA": "P4=100%"})
check("SESSION_CPU_QUOTA=P4=100%: the P4 gets CPUQuota=100%", props().get("vyq-q72-someday.scope", [])[-2:], ["CPUWeight=25", "CPUQuota=100%"])
SCOPES[2] = scope("q72-someday", U, w=25, quota=100.0)
ran3.clear()
qd3.apply_caps(con, LCFG)
check("… emptied: the quota comes off (CPUQuota=)", props().get("vyq-q72-someday.scope", [])[-1:], ["CPUQuota="])
SCOPES[2] = scope("q72-someday", U, w=25)
# no cpu controller here: memory only
opq.caps_state = lambda: {"available": True, "why": "", "cpu": False, "cpu_why": "the cpu controller isn't delegated to the user manager"}
con.execute("UPDATE tasks SET prio=4 WHERE id=70")
ran3.clear()
qd3.apply_caps(con, LCFG)
check("no cpu controller: memory values only", props().get("vyq-q70-urgent.scope"),
      [f"MemoryHigh={sz(U['high'])}", f"MemoryMax={sz(U['max'])}", f"MemorySwapMax={sz(U['swap'])}"])
con.execute("UPDATE tasks SET prio=0 WHERE id=70")
opq.caps_state = lambda: {"available": True, "why": "", "cpu": True, "cpu_why": ""}
# weights off (empty): every session back to the kernel's 100
ran3.clear()
qd3.apply_caps(con, {**LCFG, "SESSION_CPU_WEIGHTS": ""})
check("weights off: a weighted session goes back to 100", props().get("vyq-q70-urgent.scope", [])[-1:], ["CPUWeight=100"])

# at launch: the task's own limits in rc-new's flags
add(con, 75, prio=0, now_flag=1)
add(con, 76, prio=4)
add(con, 77, prio=2)


def cflags(cmd):
    return {k: cmd[cmd.index(k) + 1] for k in ("--mem-high", "--mem-max", "--swap-max", "--cpu-weight", "--cpu-quota") if k in cmd}


check("cap_flags: a P0 / now task", cflags(qd3.cap_flags(LCFG, opq.get_task(con, 75))),
      {"--mem-high": sz(P0C["high"]), "--mem-max": sz(P0C["max"]), "--swap-max": sz(P0C["swap"]), "--cpu-weight": "400"})
check("cap_flags: a P4 with a quota set", cflags(qd3.cap_flags({**LCFG, "SESSION_CPU_QUOTA": "P4=100%"}, opq.get_task(con, 76))),
      {"--mem-high": sz(U["high"]), "--mem-max": sz(U["max"]), "--swap-max": sz(U["swap"]), "--cpu-weight": "25", "--cpu-quota": "100%"})
opq.caps_state = lambda: {"available": True, "why": "", "cpu": False, "cpu_why": "x"}
check("cap_flags: no cpu controller, no CPU flags", sorted(cflags(qd3.cap_flags(LCFG, opq.get_task(con, 75)))), ["--mem-high", "--mem-max", "--swap-max"])
opq.caps_state = lambda: {"available": True, "why": "", "cpu": True, "cpu_why": ""}

# q priority on a running task: its limits move at once, not at the next tick
qq = SourceFileLoader("qcmd73", str(HERE / "q")).load_module()
SCOPES[1] = scope("q71-normal", P0C, w=400)
opq.queue_scopes = lambda: [dict(x) for x in SCOPES]
qran = []
real_run = opq.run_limits
opq.run_limits = lambda cmd: qran.append(cmd) or __import__("subprocess").CompletedProcess(cmd, 0, "", "")
import argparse as _ap
import contextlib as _cl
import io as _io
buf = _io.StringIO()
with _cl.redirect_stdout(buf):
    qq.cmd_priority(_ap.Namespace(id="71", value="P3"), con)
sp = [c for c in qran if c[:4] == ["systemctl", "--user", "set-property", "--runtime"]]
check("q priority P0 → P3 on a running task: set at once, on its scope only", [c[4] for c in sp], ["vyq-q71-normal.scope"])
P3C = opq.session_caps(opq.config(), None, {"prio": 3})  # q reads the settings file
check("… the P3 lines and weight", sp[0][5:] if sp else None,
      [f"MemoryHigh={sz(P3C['high'])}", f"MemoryMax={sz(P3C['max'])}", f"MemorySwapMax={sz(P3C['swap'])}", "CPUWeight=50"])
has("… and it says so", buf.getvalue(), "limits now")
qran.clear()
with _cl.redirect_stdout(_io.StringIO()):
    qq.cmd_priority(_ap.Namespace(id="77", value="P0"), con)
check("q priority on a task that isn't running: nothing to set", qran, [])
opq.run_limits = real_run
opq.ram_gb = real_ram
qd3.log = lambda msg: None

# ── the pool: nothing new starts when the queue's sessions together are near their shared line ──
# (#70: the slice's line is one of the guard's rules, read from the same reading as the others)
opq.caps_state = lambda: {"available": True, "why": ""}


def reading(**kw):
    """A tick's reading on a 31 GB PC (opq.resources' shape): 17.7 GB free, calm, unless told otherwise."""
    base = {"mem_avail_gb": 17.7, "mem_total_gb": 31.0, "swap_used_pct": 20, "swap_total_gb": 8, "psi_some60": 0.0, "psi_full10": 0.0,
            "slice_some60": 0.0, "slice_full10": 0.0, "load1": 1.0, "cores": 8, "disk_free_gb": 100}
    return {**base, **kw}


def rules(**kw):
    return opq.guard_rules(reading(**kw), CFG)


POOL_FULL = dict(pool_used=int(13.5 * GIB), pool_high=16 * GIB, session_high=int(3.2 * GIB))
CLOCK[0] = at(3, 22)
con = fresh()
add(con, 70)
launched.clear()
qd.dispatch(con, CFG, view(3), rules(**POOL_FULL))
check("pool near its line: nothing starts", launched, [])
check("… and the hold says why", opq.kv_get(con, "launch_hold"), "machine tight: queue sessions use 13.5 of 16.0 GB together; one more could pass it")
qd.dispatch(con, CFG, view(3), rules(pool_used=9 * GIB, pool_high=16 * GIB, session_high=int(3.2 * GIB)))
check("room in the pool: it starts", launched, [70])

# ── #70: who the machine pauses. Lowest priority first (P4 … P0), then the newest by its FIRST start (a resume
# doesn't make it newer). P0 and "now" work only when nothing lower runs; the stall rule never pauses them.
# The 13:29 scene: #55 P2, #61 P0, #62 P2 (resumed a minute ago), #67 P2, #68 P0 started "now".
paused = []
qd.pause = lambda con, t, why, detail=None: paused.append(t["session"]) or DETAILS.append(detail)
DETAILS = []
real_live = qd.live_tasks
T0 = opq.now()


def scene(*ids):
    con = fresh()
    rows = {55: dict(prio=2, run_started_at=T0 - 5000, started_at=T0 - 5000),
            61: dict(prio=0, run_started_at=T0 - 4000, started_at=T0 - 4000),
            62: dict(prio=2, run_started_at=T0 - 3000, started_at=T0 - 60),      # paused once, resumed a minute ago
            67: dict(prio=2, run_started_at=T0 - 2000, started_at=T0 - 2000),
            68: dict(prio=0, run_started_at=T0 - 1000, started_at=T0 - 1000, started_now=1),
            69: dict(prio=2, run_started_at=T0 - 500, started_at=T0 - 500, started_now=1)}   # P2, but started "now"
    for i in ids:
        add(con, i, status="running", session=f"q{i}-x", **rows[i])
    paused.clear()
    DETAILS.clear()
    return con


MEMS = {"q55-x": 1.0, "q61-x": 1.0, "q62-x": 1.0, "q67-x": 3.0, "q68-x": 1.0, "q69-x": 1.0}
opq.session_mem_gb = lambda name: MEMS.get(name, 0.0)
qd.live_tasks = lambda con: con.execute("SELECT * FROM tasks WHERE status='running' ORDER BY started_at DESC").fetchall()
SHORT = reading(mem_avail_gb=3.5)                   # 11% of 31 GB: under the 12% pause line

con = scene(55, 61, 62, 67, 68)
qd.enforce_machine(con, CFG, SHORT)                 # 3.5 + 3.0 (q67) = 6.5 GB = 21%: one is enough
check("short of memory: the lowest priority, newest by first start (not the P0 started last)", paused, ["q67-x"])
d = DETAILS[0] or ""
has("the pause names the rule", d, "Rule: free memory 11% is under the 12% pause line.")
has("… the choice", d, "Chosen: the lowest priority running (P2), the newest of 3.")
has("… and what was left alone", d, 'Not touched: #61 P0, #68 P0 "now".')
MEMS["q67-x"] = 0.2
con = scene(55, 61, 62, 67, 68)
qd.enforce_machine(con, CFG, reading(mem_avail_gb=1.0))
check("at most two a tick; a resume doesn't make it newest", paused, ["q67-x", "q62-x"])
con = scene(61, 68)
qd.enforce_machine(con, CFG, SHORT)
check("only P0 work left: the newest P0 goes", paused, ["q68-x"])
has("… and the event says why", DETAILS[0] if DETAILS else "", "Chosen: P0 work, since nothing lower runs")
con = scene(61, 69, 55)
qd.enforce_machine(con, CFG, SHORT)
check('"now" work is kept while lower work runs', paused, ["q55-x"])
con = scene(61, 62, 67, 68)
STALL = reading(mem_avail_gb=5.0, psi_full10=35.0, slice_full10=5.0)   # 16% free, the machine stalls 30% outside the queue
qd.enforce_machine(con, CFG, STALL)
check("the stall rule: one, the lowest priority newest", paused, ["q67-x"])
has("… its event names the rule", DETAILS[0] if DETAILS else "", "Rule: the machine stalls 30% outside the queue with only 16% free")
con = scene(61, 68)
qd.enforce_machine(con, CFG, STALL)
check("the stall rule never pauses P0 or now work", paused, [])
con = scene(55, 61, 62, 67, 68)
qd.enforce_machine(con, CFG, reading(mem_avail_gb=17.7, psi_full10=30.0, slice_full10=29.0, load1=42.9))
check("9 Nov 13:29 replayed: nothing paused", paused, [])
qd.enforce_machine(con, CFG, reading(mem_avail_gb=18.0, psi_full10=32.0, slice_full10=30.5, load1=20.0))
check("9 Nov 14:13 replayed: nothing paused", paused, [])
qd.enforce_machine(con, CFG, reading(mem_avail_gb=4.8))
check("under the hold line only: nobody paused", paused, [])
qd.enforce_machine(con, CFG, reading(mem_avail_gb=1.3, swap_used_pct=100, psi_full10=40.0, slice_full10=1.0))
check("7 Nov 11:33 replayed (1.3 GB free): still pauses", paused, ["q67-x", "q62-x"])
check("the pause order, for the dashboard and q health", [t["id"] for t in opq.pause_order(qd.live_tasks(con))], [67, 62, 55, 68, 61])

# ── #70: holds. P0 and "now" work (and resumes of paused P0 work) go past the soft rules (CPU load, pressure outside
# the queue), never past free memory or the queue's slice. The hold names the rule.
CLOCK[0] = at(3, 22)
T1 = opq.now()


def waiting():
    con = fresh()
    add(con, 100)                                                                   # P2, auto
    add(con, 101, prio=0)                                                           # P0
    add(con, 102, now_flag=1)                                                       # "now"
    add(con, 103, prio=0, resume_prompt="carry on", session="q103-x", carry_on=1)  # P0 the machine paused
    add(con, 104, prio=2, resume_prompt="carry on", session="q104-x", carry_on=1)  # P2 the machine paused
    launched.clear()
    return con


con = waiting()
qd.dispatch(con, CFG, view(9), rules(load1=42.9))
check("CPU load: P0, now and paused P0 work start; the rest waits", sorted(launched), [101, 102, 103])
check("… the hold names the rule and who goes past", opq.kv_get(con, "launch_hold"), 'machine tight: CPU load 42.9 on 8 cores (P0 and "now" still start)')
con = waiting()
qd.dispatch(con, CFG, view(9), rules(psi_some60=40.0, slice_some60=20.0))
check("pressure outside the queue: the same", sorted(launched), [101, 102, 103])
con = waiting()
qd.dispatch(con, CFG, view(9), rules(mem_avail_gb=4.8))
check("free memory under the hold line: nothing starts, P0 neither", launched, [])
con = waiting()
qd.dispatch(con, CFG, view(9), rules(**POOL_FULL))
check("the queue's slice full: nothing starts, P0 neither", launched, [])
con = waiting()
qd.dispatch(con, CFG, view(9), rules(mem_avail_gb=3.5))
check("short of memory: nothing starts, and the hold gives the pause rule's reason once",
      (launched, opq.kv_get(con, "launch_hold")), ([], "machine critical: only 3.5 GB (11%) memory free (pause under 12%)"))

# ── #70 option 1, approved: make room for P0 / "now" work a memory or slice line holds, by pausing the lowest-priority
# newest session (one a tick); never for a soft hold (they go past it), never a P0 / now session for it ──
con = scene(55, 62, 67)
add(con, 110, now_flag=1, prio=0)
launched.clear()
qd.dispatch(con, CFG, view(9), rules(**POOL_FULL))
check("P0 'now' held by the slice: one P2 paused to make room", (launched, paused), ([], ["q67-x"]))
has("… and the event says for whom", DETAILS[0] if DETAILS else "", 'To make room for #110 P0 "now"')
con = scene(61, 68)
add(con, 111, prio=0)
qd.dispatch(con, CFG, view(9), rules(mem_avail_gb=4.8))
check("nothing lower running: nobody paused for it", paused, [])
con = scene(55, 67)
add(con, 112)                                                   # P2 waiting: no room is made for it
qd.dispatch(con, CFG, view(9), rules(**POOL_FULL))
check("ordinary work held: nobody paused for it", paused, [])
con = scene(55, 67)
add(con, 113, prio=0)
launched.clear()
qd.dispatch(con, CFG, view(9), rules(load1=42.9))
check("a soft hold: P0 starts, nobody paused", (launched, paused), ([113], []))

# ── #70: launch() keeps the first start and "started now" across a resume ──
qd4 = SourceFileLoader("qdispatch4", str(HERE / "q-dispatch")).load_module()
qd4.rc = lambda cmd, account=None, extra_env=None, timeout=180: __import__("subprocess").CompletedProcess(cmd, 0, "", "")
qd4.log = lambda msg: None
qd4.cap_flags = lambda cfg, t=None: []
opq.open_sessions = lambda: {}
con = fresh()
add(con, 120, now_flag=1, prio=0)
CLOCK[0] = at(3, 22)
qd4.launch(con, CFG, opq.get_task(con, 120), "second")
t = opq.get_task(con, 120)
check("a start records 'started now' and its first start", (t["started_now"], t["run_started_at"], t["now_flag"]), (1, CLOCK[0], 0))
con.execute("UPDATE tasks SET status='ready', resume_prompt='carry on', carry_on=1 WHERE id=120")
CLOCK[0] += 600
qd4.launch(con, CFG, opq.get_task(con, 120), "second")
t = opq.get_task(con, 120)
check("a resume keeps both", (t["started_now"], t["run_started_at"], t["started_at"]), (1, CLOCK[0] - 600, CLOCK[0]))
add(con, 121)
qd4.launch(con, CFG, opq.get_task(con, 121), "second")
check("an ordinary start: not 'now'", opq.get_task(con, 121)["started_now"], 0)

# ── #70 option 2, approved: a memory pause also stops what the session left running, in its own scope only ──
import subprocess as _sp
import types as _types
ran3.clear()
UMP = "/user.slice/user-1000.slice/user@1000.service"
qd3.stop_scope("q67-x", f"{UMP}/varys.slice/varys-queue.slice/vyq-q67-x.scope")
check("its own scope in the queue's slice is stopped, without waiting", ran3, [["systemctl", "--user", "stop", "--no-block", "vyq-q67-x.scope"]])
ran3.clear()
for other in (f"{UMP}/app.slice/tmux-spawn-1.scope", f"{UMP}/app.slice/vyq-q67-x.scope", f"{UMP}/varys.slice/varys-queue.slice", ""):
    qd3.stop_scope("q67-x", other)
check("never a scope it doesn't own alone (tmux's, one outside the queue's slice, the slice itself)", ran3, [])
qd3.time = _types.SimpleNamespace(sleep=lambda s: None, strftime=time.strftime)
qd3.subprocess = _types.SimpleNamespace(run=lambda *a, **k: _sp.CompletedProcess(a, 0, "", ""), CompletedProcess=_sp.CompletedProcess,
                                        SubprocessError=_sp.SubprocessError)
opq.pane_cgroup = lambda name: f"{UMP}/varys.slice/varys-queue.slice/vyq-{name}.scope"
con = fresh()
add(con, 130, status="running", session="q130-x", session_account="second")
add(con, 131, status="running", session="q131-x", session_account="second")
ran3.clear()
qd3.pause(con, opq.get_task(con, 130), "machine: only 3.5 GB (11%) memory free (pause under 12%)", "Rule: free memory 11% is under the 12% pause line.")
check("a memory pause stops the session's scope", ran3, [["systemctl", "--user", "stop", "--no-block", "vyq-q130-x.scope"]])
check("… its event is the detail, its hold the rule's reason", (opq.get_task(con, 130)["hold"],
      con.execute("SELECT text FROM events WHERE task_id=130 AND kind='paused'").fetchone()["text"]),
      ("machine: only 3.5 GB (11%) memory free (pause under 12%)", "Rule: free memory 11% is under the 12% pause line."))
ran3.clear()
qd3.pause(con, opq.get_task(con, 131), "second at 91% of its 5-hour window")
check("a pause for usage limits leaves the scope alone", ran3, [])
opq.open_sessions = real_tmux
qd.live_tasks = real_live
opq.caps_state, opq.session_caps = real_caps_state, real_session_caps

print("dispatch ok" if not fails else f"{fails} failure(s)")
sys.exit(1 if fails else 0)
