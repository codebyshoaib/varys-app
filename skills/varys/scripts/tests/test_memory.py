#!/usr/bin/env python3
"""#57: memory as a share of installed RAM. The settings (two guard lines, each queue session's cap, all queue sessions'
shared cap), what they come to in bytes on this machine (with floors for small ones), the checks the editor and
`q memory` share, the audit lines, `q health`'s machine line, and each session's cap read from its cgroup.
Against a throwaway queue, config, /proc/meminfo and cgroup tree. Run: tests/sandbox.sh python3 tests/test_memory.py"""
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
MEMINFO = T / "meminfo"
MEMINFO.write_text("MemTotal:       32529620 kB\nMemFree:         1000000 kB\nMemAvailable:   11744051 kB\n"
                   "SwapTotal:       8388604 kB\nSwapFree:          65536 kB\n")
os.environ.update(OPQ_DB=f"{T}/q.db", OPQ_STATE=f"{T}/state", OPQ_CONFIG=f"{T}/config", OPQ_DATA=str(T), OPQ_NO_KICK="1",
                  OPQ_MEMINFO=str(MEMINFO), OPQ_CAPS="off")
for k in ("OPQ_ROLE", "OPQ_TASK", "OPQ_SESSION", "OPQ_UNATTENDED"):
    os.environ.pop(k, None)
CFG = Path(f"{T}/config")
CFG.write_text("# my settings\nACCOUNTS=main=/x/.claude\n# MEM_LAUNCH_PCT=18\n# a comment that stays\n")
HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
import opq  # noqa: E402

fails = 0
GIB = 1024 ** 3


def check(name, ok, got=None):
    global fails
    if not ok:
        fails += 1
        print(f"FAIL {name}" + (f": got {got!r}" if got is not None else ""))


def q(*args, env=None):
    return subprocess.run([sys.executable, str(HERE / "q"), *args], capture_output=True, text=True, env={**os.environ, **(env or {})})


# ── the settings, in % of RAM ──
m = opq.memory_settings()
check("defaults (#70: sessions 16 / 24, the queue 60 / 70)", m == {"hold": 18, "pause": 12, "session_high": 16, "session_max": 24, "session_swap": 5,
                        "pool_high": 60, "pool_max": 70, "from_gb": False}, m)
check("the machine is read from /proc/meminfo (here a stand-in: 31 GB)", opq.resources()["mem_total_gb"] == 31.0, opq.resources())

# ── what they come to here: each queue session and the pool, in bytes (MiB steps), floors on a small machine ──
c = opq.session_caps(total_gb=32)
check("a session on 32 GB: slow at 5.12 GB, stop at 7.68 GB, 1.6 GB of swap",
      (c["high_gb"], c["max_gb"], c["swap_gb"]) == (5.1, 7.7, 1.6) and c["high"] % (1024 * 1024) == 0 and c["high"] == int(32 * GIB * 0.16) // 1048576 * 1048576, c)
c8 = opq.session_caps(total_gb=8)
check("a session on 8 GB: floors of 1.5 GB (slow) and 2 GB (stop)", (c8["high_gb"], c8["max_gb"], c8["floored"]) == (1.5, 2.0, True), c8)
p = opq.pool_caps(total_gb=32)
check("all queue sessions on 32 GB: slow at 19.2 GB, stop at 22.4 GB", (p["high_gb"], p["max_gb"]) == (19.2, 22.4), p)
c2 = opq.session_caps(total_gb=2)
check("a tiny machine: a session's cap never passes the pool's", c2["max"] <= opq.pool_caps(total_gb=2)["max"] and c2["high"] < c2["max"], c2)
check("as systemd values", opq.systemd_size(3435134976) == "3276M", opq.systemd_size(3435134976))

# ── the checks (the editor's and q memory's) ──
e = opq.validate_memory({"hold": 18, "pause": 20})
check("pause has to be under hold", e.get("pause", "").startswith('"Pause a session" has to be under "hold new sessions" (18%)'), e)
e = opq.validate_memory({"session_high": 10, "session_max": 8})
check("a session's stop line has to be above its slow line", "session_max" in e and "(10%)" in e["session_max"], e)
e = opq.validate_memory({"session_max": 75})
check("a session's stop line can't pass the pool's", "session_max" in e and "(70%)" in e["session_max"], e)
e = opq.validate_memory({"pool_high": 60, "pool_max": 55})
check("the pool's stop line has to be above its slow line", "pool_max" in e, e)
e = opq.validate_memory({"hold": 0, "pool_max": 101, "session_high": "x"})
check("numbers in range", set(e) == {"hold", "pool_max", "session_high"}, e)
e = opq.validate_memory({"hold": 70})
check("hold at most 60% (raised by half when swap is full, that is 90%)", "hold" in e and "60" in e["hold"], e)
check("a good change", opq.validate_memory({"hold": 20, "pause": 14, "session_high": 12, "session_max": 18, "pool_high": 50, "pool_max": 60}) == {})

# ── saved with an audit line each; the old GB keys give way to the % ones ──
CFG.write_text(CFG.read_text() + "MEM_LAUNCH_GB=6\nMEM_CRITICAL_GB=4\n")
m = opq.memory_settings()
check("old GB keys read as %", (m["hold"], m["pause"], m["from_gb"]) == (19.3, 12.9, True), m)
con = opq.db()
lines = opq.set_memory(con, {"hold": 20, "pause": 12.9, "session_high": 12, "session_max": 24, "pool_high": 60, "pool_max": 70}, "operator")
check("what changed, in words", lines == ["memory · hold new sessions under 19.3% → 20%", "memory · each session: slow down at 16% → 12%"], lines)
text = CFG.read_text()
check("written as MEM_LAUNCH_PCT", "\nMEM_LAUNCH_PCT=20\n" in text and "SESSION_MEM_HIGH_PCT=12" in text, text)
check("… the old GB line it replaces is commented out", "\n# MEM_LAUNCH_GB=6" in text and "\nMEM_LAUNCH_GB=6" not in text, text)
check("… the other old line stays (its value didn't change)", "\nMEM_CRITICAL_GB=4\n" in text, text)
check("… and the file's own lines stay", text.startswith("# my settings\n") and "# a comment that stays" in text, text)
aud = [e["text"] for e in opq.limits_audit(con)]
check("audit lines", "memory · hold new sessions under 19.3% → 20%" in aud, aud)
try:
    opq.set_memory(con, {"pause": 25}, "operator")
    check("a refused change raises", False)
except ValueError as e:
    check("a refused change says why", "under" in str(e), str(e))
check("nothing saved", opq.memory_settings()["pause"] == 12.9, opq.memory_settings())

# ── q memory: Varys sets them from chat; a worker can't ──
r = q("memory")
check("q memory shows the line and the caps", r.returncode == 0 and "memory: 11.2 of 31 GB free (36%) · hold under 30% · pause under " in r.stdout
      and "each queue session" in r.stdout and "together" in r.stdout, r.stdout + r.stderr)
check("… says when swap raised the lines", "swap is full" in r.stdout, r.stdout)
check("… and that this computer can't cap sessions (OPQ_CAPS=off)", "no session caps" in r.stdout, r.stdout)
r = q("memory", "--pause", "12", "--session", "10/16", env={"OPQ_ROLE": "godfather"})
check("q memory sets", r.returncode == 0 and "pause a session under 12.9% → 12%" in r.stdout, r.stdout + r.stderr)
check("… saved", opq.memory_settings()["pause"] == 12 and "\n# MEM_CRITICAL_GB=4" in CFG.read_text(), CFG.read_text())
r = q("memory", "--pause", "30")
check("q memory refuses a bad value", r.returncode != 0 and "under" in (r.stderr + r.stdout), r.stdout + r.stderr)
r = q("memory", "--hold", "25", env={"OPQ_ROLE": "worker"})
check("a worker can't change them", r.returncode != 0 and "only the operator" in r.stderr, r.stdout + r.stderr)
r = q("memory", "--pool", "40/50", env={"OPQ_ROLE": "godfather"})
check("q memory --pool", r.returncode == 0 and opq.memory_settings()["pool_high"] == 40, r.stdout + r.stderr)

# ── q health: one line a person reads ──
CFG.write_text("# my settings\nACCOUNTS=main=/x/.claude\n")
r = q("health")
check("q health's memory line", "memory: 11.2 of 31 GB free (36%) · hold under 27% · pause under 18%" in r.stdout, r.stdout + r.stderr)
check("… and swap, zram or disk", "swap" in r.stdout and "99%" in r.stdout, r.stdout)

# ── a session's cap, read from its cgroup (memory.current / high / max / events) ──
CG = T / "cgroup"
sc = CG / "user.slice/user-1000.slice/user@1000.service/varys.slice/varys-queue.slice/vyq-q7-x.scope"
sc.mkdir(parents=True)
(sc / "memory.current").write_text(str(int(3.0 * GIB)) + "\n")
(sc / "memory.high").write_text(str(int(3.2 * GIB)) + "\n")
(sc / "memory.max").write_text(str(int(5.1 * GIB)) + "\n")
(sc / "memory.swap.max").write_text(str(int(1.6 * GIB)) + "\n")
(sc / "memory.stat").write_text("anon 2000000000\ninactive_file 100000000\n")
(sc / "memory.events").write_text("low 0\nhigh 52\nmax 3\noom 1\noom_kill 1\noom_group_kill 0\n")
os.environ["OPQ_CGROUP_ROOT"] = str(CG)
cap = opq.cgroup_cap("/user.slice/user-1000.slice/user@1000.service/varys.slice/varys-queue.slice/vyq-q7-x.scope")
check("cap read", cap and (cap["unit"], cap["high_gb"], cap["max_gb"], cap["swap_gb"], cap["kills"]) == ("vyq-q7-x.scope", 3.2, 5.1, 1.6, 1), cap)
check("… memory in use leaves out cache it can drop", cap and cap["used_gb"] == round((3.0 * GIB - 100000000) / GIB, 2), cap)
check("… a tick hasn't seen it yet: slowed when its slow line held it back and it's near it", cap and cap["slowed"] is True, cap)
# #70: "slowed" means the kernel is holding it back now: its memory.events high count went up since the last tick
SC = "/user.slice/user-1000.slice/user@1000.service/varys.slice/varys-queue.slice/vyq-q7-x.scope"
(sc / "memory.pressure").write_text("some avg10=55.00 avg60=40.00 avg300=20.00 total=1\nfull avg10=41.00 avg60=30.00 avg300=10.00 total=1\n")
cap = opq.cgroup_cap(SC, {"high": 52, "rose": False})
check("not slowed when the count hasn't moved since the last tick", cap and cap["slowed"] is False, cap)
cap = opq.cgroup_cap(SC, {"high": 40, "rose": False})
check("slowed when it went up since the last tick", cap and cap["slowed"] is True, cap)
cap = opq.cgroup_cap(SC, {"high": 52, "rose": True})
check("slowed when the last tick saw it go up", cap and cap["slowed"] is True, cap)
check("… with its own stalls", cap and cap["stalled"] == 41.0, cap)
check("… in words", opq.slowed_text(cap), "slowed by its cap · stalled 41%")
con = opq.db()
seen = opq.note_throttle(con, {"vyq-q7-x.scope": 52, "vyq-q8-y.scope": 0})
check("the tick's record: first sight", seen, {"vyq-q7-x.scope": {"high": 52, "rose": True}, "vyq-q8-y.scope": {"high": 0, "rose": False}})
seen = opq.note_throttle(con, {"vyq-q7-x.scope": 52, "vyq-q8-y.scope": 9})
check("the tick's record: q7 stopped, q8 started", seen, {"vyq-q7-x.scope": {"high": 52, "rose": False}, "vyq-q8-y.scope": {"high": 9, "rose": True}})
check("… read back for the dashboard", opq.throttle_seen(con), seen)
seen = opq.note_throttle(con, {"vyq-q8-y.scope": 9})
check("… a closed session drops out", list(seen), ["vyq-q8-y.scope"])
nc = T / "cgroup/user.slice/user-1000.slice/user@1000.service/app.slice/tmux-spawn-1.scope"
nc.mkdir(parents=True)
(nc / "memory.current").write_text("1000\n")
(nc / "memory.high").write_text("max\n")
(nc / "memory.max").write_text("max\n")
check("an uncapped scope has no cap", opq.cgroup_cap("/user.slice/user-1000.slice/user@1000.service/app.slice/tmux-spawn-1.scope") is None)
check("the pool's folder", str(opq.plat.slice_dir("varys-queue.slice", "/user.slice/user-1000.slice/user@1000.service/app.slice/x.scope"))
      == str(CG / "user.slice/user-1000.slice/user@1000.service/varys.slice/varys-queue.slice"))

# ── #70: the queue slice's own stalls, read with the machine's; q health splits them and names the rule ──
sl = CG / "user.slice/user-1000.slice/user@1000.service/varys.slice/varys-queue.slice"
(sl / "memory.current").write_text(str(int(6.0 * GIB)) + "\n")
(sl / "memory.pressure").write_text("some avg10=40.00 avg60=50.50 avg300=17.60 total=1\nfull avg10=29.00 avg60=20.00 avg300=6.00 total=1\n")
PROC = T / "proc"
(PROC / "self").mkdir(parents=True)
(PROC / "self/cgroup").write_text("0::/user.slice/user-1000.slice/user@1000.service/app.slice/varys-ui.service\n")
PSI = T / "psi"
PSI.write_text("some avg10=45.00 avg60=52.50 avg300=16.00 total=1\nfull avg10=30.00 avg60=21.00 avg300=6.00 total=1\n")
os.environ.update(OPQ_CGROUP_PROC=str(PROC), OPQ_PSI=str(PSI), OPQ_LOADAVG="420")
res = opq.resources()
check("resources: the machine's stalls and the queue slice's own",
      (res["psi_full10"], res["slice_full10"], res["psi_some60"], res["slice_some60"]) == (30.0, 29.0, 52.5, 50.5), res)
check("… outside the queue", opq.outside_pressure(res) == {"some60": 2.0, "full10": 1.0}, opq.outside_pressure(res))
check("… the load stand-in (tests)", res["load1"] == 420.0, res)
r = q("health")
out = r.stdout
check("q health names the rule that fired", "machine    tight · rule: CPU load 420.0 on" in out and 'P0 and "now" go past' in out, out + r.stderr)
check("q health splits the pressure", "pressure   stalls 30% (full, 10s): the queue's own 29%, the rest 1%" in out, out)
check("… and says when it pauses", "pause at 25% of the rest, and only under 27% free · hold at 10% of the rest (some, 60s)" in out, out)
check("q health lists the pause order (none running here)", "pause order (no queue session running)" in out, out)

# ── #73: P0 and "now" work get bigger limits; CPU weights by priority ──
# This PC's live settings (24 / 32 / 10%, the queue 60 / 70) on the stand-in 31 GB (MemTotal 32529620 kB)
CFG.write_text("# my settings\nACCOUNTS=main=/x/.claude\nSESSION_MEM_HIGH_PCT=24\nSESSION_MEM_MAX_PCT=32\nSESSION_SWAP_MAX_PCT=10\n")
cfg = opq.config()
check("#73 defaults", tuple(opq.DEFAULTS.get(k) for k in ("SESSION_P0_MEM_X", "SESSION_CPU_WEIGHTS", "SESSION_CPU_QUOTA"))
      == ("1.5", "P0=400,P1=200,P2=100,P3=50,P4=25", ""), [opq.DEFAULTS.get(k) for k in ("SESSION_P0_MEM_X", "SESSION_CPU_WEIGHTS", "SESSION_CPU_QUOTA")])
P0, NOW, P1, P2, P3, P4 = ({"id": 81, "prio": 0}, {"id": 85, "prio": 2, "started_now": 1}, {"id": 84, "prio": 1}, {"id": 82, "prio": 2},
                           {"id": 86, "prio": 3}, {"id": 83, "prio": 4})
u = opq.session_caps(cfg)
c0 = opq.session_caps(cfg, None, P0)
check("the usual session here: 7.4 / 9.9 GB, swap 3.1 GB", (u["high_gb"], u["max_gb"], u["swap_gb"], u.get("factor")) == (7.4, 9.9, 3.1, 1), u)
check("P0: ×1.5 → 11.2 / 14.9 GB, swap 4.7 GB", (c0["high_gb"], c0["max_gb"], c0["swap_gb"], c0.get("factor")) == (11.2, 14.9, 4.7, 1.5), c0)
check("… as shares: 36% / 48% (the usual 24% / 32%)", (c0["high_pct"], c0["max_pct"], c0.get("usual_high_pct"), c0.get("usual_max_pct")) == (36, 48, 24, 32), c0)
check('"now" counts as P0', opq.session_caps(cfg, None, NOW)["high"] == c0["high"] and opq.session_caps(cfg, None, {"id": 1, "prio": 3, "now_flag": 1})["max"] == c0["max"])
for name, t in (("P1", P1), ("P2", P2), ("P4", P4), ("no task", None)):
    c = opq.session_caps(cfg, None, t)
    check(f"{name}: the usual lines", (c["high"], c["max"], c["swap"], c.get("factor")) == (u["high"], u["max"], u["swap"], 1), c)
big = {**cfg, "SESSION_MEM_HIGH_PCT": "50", "SESSION_MEM_MAX_PCT": "60"}
cb, pb = opq.session_caps(big, None, P0), opq.pool_caps(big)
check("never over the pool's lines (50 / 60% × 1.5 against 60 / 70%)", (cb["high"], cb["max"]) == (pb["high"], pb["max"]), (cb, pb))
check("… the swap still grows", cb["swap"] == opq.session_caps(big, None, P0)["swap"] and cb["swap"] > opq.session_caps(big)["swap"], cb)
for v, want in (("1", 1), ("2", 2), ("5", 3), ("0.5", 1), ("x", 1.5), ("", 1.5)):
    check(f"SESSION_P0_MEM_X={v!r} → ×{want}", opq.p0_factor({**cfg, "SESSION_P0_MEM_X": v}) == want, opq.p0_factor({**cfg, "SESSION_P0_MEM_X": v}))
off = opq.session_caps({**cfg, "SESSION_P0_MEM_X": "1"}, None, P0)
check("factor 1 = off: P0 gets the usual lines", (off["high"], off["max"], off["swap"], off["factor"]) == (u["high"], u["max"], u["swap"], 1), off)

# the CPU: a weight by priority ("now" counts as P0); a quota only when set
for t, w in ((P0, 400), (NOW, 400), (P1, 200), (P2, 100), (P3, 50), (P4, 25), (None, 100)):
    c = opq.session_cpu(cfg, t)
    check(f"CPU weight of {'P' + str(t['prio']) if t else 'no task'}{' now' if t is NOW else ''}: {w}", (c["weight"], c["quota"]) == (w, None), c)
check("the words against a P2 (the usual)", [opq.session_cpu(cfg, t)["word"] for t in (P0, P1, P2, P3, P4)] == ["first", "×2", "usual", "×½", "×¼"],
      [opq.session_cpu(cfg, t)["word"] for t in (P0, P1, P2, P3, P4)])
q3 = {**cfg, "SESSION_CPU_QUOTA": "P3=200%,P4=100%"}
check("a quota for P3 / P4 when set", [opq.session_cpu(q3, t)["quota"] for t in (P0, P2, P3, P4)] == [None, None, "200%", "100%"],
      [opq.session_cpu(q3, t)["quota"] for t in (P0, P2, P3, P4)])
check("weights empty = off", opq.session_cpu({**cfg, "SESSION_CPU_WEIGHTS": ""}, P0)["weight"] is None, opq.session_cpu({**cfg, "SESSION_CPU_WEIGHTS": ""}, P0))
part = {**cfg, "SESSION_CPU_WEIGHTS": "P0=800,P4=abc,P3=0"}
check("a partial list: the rest keep their defaults, a bad value too", [opq.session_cpu(part, t)["weight"] for t in (P0, P1, P3, P4)] == [800, 200, 50, 25],
      [opq.session_cpu(part, t)["weight"] for t in (P0, P1, P3, P4)])
bq = {**cfg, "SESSION_CPU_QUOTA": "P4=lots,P3=150"}
check("a quota that isn't N% is ignored", [opq.session_cpu(bq, t)["quota"] for t in (P3, P4)] == [None, None], [opq.session_cpu(bq, t)["quota"] for t in (P3, P4)])

# what a session's row says (the dashboard's memory cell, option A) and its hover; the live CPU share among the queue's
con = opq.db()
con.execute("DELETE FROM tasks")
for i, p, st, sess in ((81, 0, "running", "q81-export-report"), (84, 1, "planning", "p84-search-plan"), (82, 2, "running", "q82-lint-sweep"),
                       (83, 4, "running", "q83-docs-tidy")):
    con.execute("INSERT INTO tasks(id, title, status, stake, hands, size, prio, session, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,0,0)",
                (i, f"task {i}", st, "build", "solo", "S", p, sess))
con.commit()
rows = [{"name": "varys", "role": "godfather", "cap": None},
        {"name": "q81-export-report", "role": "worker", "cap": {"high_gb": 11.2, "max_gb": 14.9, "cpu_weight": 400}},
        {"name": "p84-search-plan", "role": "planner", "cap": {"high_gb": 7.4, "max_gb": 9.9, "cpu_weight": None}},
        {"name": "q82-lint-sweep", "role": "worker", "cap": {"high_gb": 7.4, "max_gb": 9.9, "cpu_weight": 100}},
        {"name": "q83-docs-tidy", "role": "worker", "cap": {"high_gb": 7.4, "max_gb": 9.9, "cpu_weight": 25}},
        {"name": "notes", "role": "yours", "cap": None}]
os.environ.update(OPQ_CAPS="on", OPQ_CAPS_CPU="on")
opq._CAPS_CACHE.clear()
opq.attach_limits(con, cfg, rows)
L = {r["name"]: r.get("limits") for r in rows}
check("Varys's and your own rows get no limits", (L["varys"], L["notes"]) == (None, None), L)
check("each queue row: its priority", [L[n]["prio"] for n in ("q81-export-report", "p84-search-plan", "q82-lint-sweep", "q83-docs-tidy")] == [0, 1, 2, 4], L)
check("the chips (option A)", [L[n]["chip"] for n in ("q81-export-report", "p84-search-plan", "q82-lint-sweep", "q83-docs-tidy")]
      == ["memory ×1.5 · CPU first", "CPU ×2", "usual", "CPU ×¼"], [L[n]["chip"] for n in L if L[n]])
check("the live CPU share: its weight over the queue's (400 + 200 + 100 + 25)", [L[n]["share"] for n in ("q81-export-report", "p84-search-plan", "q82-lint-sweep", "q83-docs-tidy")]
      == [55, 28, 14, 3], [L[n]["share"] for n in L if L[n]])
has = lambda name, text, part: check(name, part in (text or ""), text)  # noqa: E731
has("the hover: the exact lines", L["q81-export-report"]["text"], "P0 work: slowed at 11.2 GB (36% of RAM, 1.5× the usual 24%), its biggest process "
    "stopped at 14.9 GB, swap at most 4.7 GB.")
has("… the CPU", L["q81-export-report"]["text"], "CPU weight 400 (usual 100): when the CPU is busy it gets 55% of what the queue gets.")
has("… and the pool", L["q81-export-report"]["text"], "All queue sessions together still stop at 21.7 GB.")
has("a usual one's hover", L["q82-lint-sweep"]["text"], "P2 work: slowed at 7.4 GB (24% of RAM), its biggest process stopped at 9.9 GB, swap at most 3.1 GB.")
check("q health's running line", opq.limits_running_text(rows), "running: q81 P0 ×1.5 CPU 400 · p84 P1 CPU 200 (next tick) · q82 P2 CPU 100 · q83 P4 CPU 25")
os.environ["OPQ_CAPS_CPU"] = "off"
opq._CAPS_CACHE.clear()
opq.attach_limits(con, cfg, rows)
check("no cpu controller here: memory only", rows[1]["limits"]["chip"] == "memory ×1.5" and rows[2]["limits"]["chip"] == "usual", [r.get("limits") for r in rows])
has("… and the hover says why", rows[1]["limits"]["text"], "CPU: not limited here")

# a session's CPU, read from its cgroup (cpu.weight, cpu.max)
(sc / "cpu.weight").write_text("400\n")
(sc / "cpu.max").write_text("200000 100000\n")
cap = opq.cgroup_cap(SC)
check("cpu.weight and cpu.max read", cap and (cap.get("cpu_weight"), cap.get("cpu_quota")) == (400, 200.0), cap)
(sc / "cpu.max").write_text("max 100000\n")
check("no quota: None", opq.cgroup_cap(SC).get("cpu_quota", "?") is None, opq.cgroup_cap(SC))
check("no cpu files (no controller): None", opq.plat.read_cgroup("/user.slice/user-1000.slice/user@1000.service/varys.slice/varys-queue.slice")
      .get("cpu_weight", "?") is None)

# can this computer weight the CPU? The user manager has to delegate the cpu controller.
os.environ.pop("OPQ_CAPS", None)
os.environ.pop("OPQ_CAPS_CPU", None)
RUN = T / "run"
(RUN / "systemd").mkdir(parents=True)
(RUN / "systemd/private").write_text("")
os.environ["XDG_RUNTIME_DIR"] = str(RUN)
UM = CG / "user.slice/user-1000.slice/user@1000.service"
(UM / "cgroup.subtree_control").write_text("memory pids\n")
cs = opq.plat.cgroup_caps()
check("memory only: caps yes, CPU no, and why", (cs["available"], cs.get("cpu")) == (True, False) and "cpu controller" in cs.get("cpu_why", ""), cs)
(UM / "cgroup.subtree_control").write_text("cpu io memory pids\n")
cs = opq.plat.cgroup_caps()
check("cpu delegated: CPU yes", (cs["available"], cs.get("cpu")) == (True, True), cs)
os.environ["OPQ_CAPS"] = "off"
check("OPQ_CAPS=off: neither", (opq.plat.cgroup_caps()["available"], opq.plat.cgroup_caps().get("cpu")) == (False, False), opq.plat.cgroup_caps())

# q health: the factor, the weights, and why CPU limits are skipped
r = q("health", env={"OPQ_CAPS": "on", "OPQ_CAPS_CPU": "on"})
out = r.stdout
has("q health: the usual lines", out, "caps       each queue session: slowed at 24% (7.4 GB), its biggest process stopped at 32% (9.9 GB)")
has("… P0's", out, '           P0 and "now": ×1.5 → slowed at 36% (11.2 GB), stopped at 48% (14.9 GB), swap 4.7 GB')
has("… the CPU weights", out, "           CPU weight: P0/now 400 · P1 200 · P2 100 · P3 50 · P4 25 · no CPU quota")
r = q("health", env={"OPQ_CAPS": "on", "OPQ_CAPS_CPU": "off"})
has("… CPU skipped, and why", r.stdout, "           CPU limits skipped here (")
CFG.write_text(CFG.read_text() + "SESSION_P0_MEM_X=1\nSESSION_CPU_WEIGHTS=\nSESSION_CPU_QUOTA=P4=100%\n")
r = q("health", env={"OPQ_CAPS": "on", "OPQ_CAPS_CPU": "on"})
has("factor 1: q health says P0 gets the usual lines", r.stdout, '           P0 and "now": the usual lines (SESSION_P0_MEM_X=1)')
has("… weights off, a quota", r.stdout, "           CPU weight: off (every session shares the CPU alike) · CPU quota P4 100%")

print("memory ok" if not fails else f"{fails} failure(s)")
sys.exit(1 if fails else 0)
