#!/usr/bin/env python3
"""#198, the heartbeat: Varys speaks up when there is news, and stays quiet when there isn't.



The tick (no model) looks at the "for you" list. Anything new, and the operator not mid-conversation: ONE line into
Varys, at the desk or away (the phone), at most once every HEARTBEAT_MIN minutes; a phone push asked for when they're
away (HEARTBEAT_PUSH); quiet hours (HEARTBEAT_QUIET) keep it to the desk. Urgent items keep coming at once. HEARTBEAT=off
is #62's quiet line, at the desk only. Against a throwaway queue, with the clock, Varys's state and the prompt box
faked. Run: tests/sandbox.sh python3 tests/test_heartbeat.py"""
import os as _o, pwd as _pw, sys as _s  # #430 home guard: tests write fake logins under HOME, so never a real one
_h, _sb = _o.path.realpath(_o.environ.get("HOME") or "/nonexistent"), _o.path.realpath(_o.environ.get("SANDBOX") or "/nonexistent")
if not _o.environ.get("SANDBOX") or not (_h + "/").startswith(_sb + "/") or _h == _o.path.realpath(_pw.getpwuid(_o.getuid()).pw_dir):
    raise SystemExit("REFUSING to run %s: it writes fake logins under HOME (%s). Run it in a sandbox: tests/sandbox.sh python3 %s (or tests/run-unit.sh <name>)" % (_s.argv[0], _h, _s.argv[0]))
import os
import shutil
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


def q(*args):
    return subprocess.run([sys.executable, str(HERE / "q"), *args], capture_output=True, text=True, timeout=60, env=ENV)


con = opq.db()
CLOCK = [time.mktime((2026, 11, 19, 14, 0, 0, 0, 0, -1))]  # a Thursday afternoon, local time
opq.now = lambda: CLOCK[0]
opq.last_prompt_at = lambda: 0.0
qd = SourceFileLoader("qdispatch", str(HERE / "q-dispatch")).load_module()
REAL_TYPE, REAL_BOX = qd.type_message, opq.prompt_box
typed, logged = [], []
BOX = [""]  # what is half-typed in Varys's prompt box


def fake_type(session, text):
    if session == opq.GODFATHER and BOX[0]:
        return False
    typed.append((session, text))
    return True


qd.type_message = fake_type
qd.log = lambda m: logged.append(m)
opq.prompt_box = lambda session: BOX[0]
BASE = {**opq.config(), "FRONT_QUIET_MIN": "4"}


def cfg(**kw):
    return {**BASE, **{k: str(v) for k, v in kw.items()}}


def gf(idle_for=600, status="idle"):
    return {"status": status, "statusUpdatedAt": (CLOCK[0] - idle_for) * 1000, "name": "varys"}


def lines():
    out = [t for s, t in typed if s == opq.GODFATHER]
    typed.clear()
    return out


def item(text, **kw):
    return opq.front_add(con, text, **kw)


def pending():
    return [m["text"] for m in opq.front_pending(con)]


def wrote(ago):
    """The operator's last line to Varys, `ago` seconds back (its hook stamps it)."""
    opq.kv_set(con, "front_last_prompt", CLOCK[0] - ago)


def at(h, m=0):
    """The clock to today's hh:mm, local time."""
    lt = time.localtime(CLOCK[0])
    CLOCK[0] = time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, h, m, 0, 0, 0, -1))


C = cfg()
check("on by default", (C["HEARTBEAT"], C["HEARTBEAT_MIN"], C["HEARTBEAT_QUIET"], C["HEARTBEAT_PUSH"]), ("on", "8", "", "on"))

# ── nothing to say: nothing typed ─────────────────────────────────────────────────────────────────────────
wrote(3600)
qd.deliver_front(con, gf(), "away", C)
check("an empty list: nothing typed", lines(), [])

# ── the operator on the phone (the PC counts as away): a task finished, a plan came. One line, with a push ──
item("#12 (Fix the login) is done: the login works on staging", task_id=None, kind="note")
item("plan ready #14 (Weekly report): q show 14, then put its summary to the operator", kind="note")
qd.deliver_front(con, gf(), "away", C)
got = lines()
check("away, something new: ONE line into Varys", len(got), 1)
line = got[0] if got else ""
check("… a [queue] heartbeat line", line.startswith("[queue] heartbeat"), True)
check("… naming both items", "#12 (Fix the login) is done" in line and "plan ready #14" in line, True)
check("… asking for one short message", "one short message" in line, True)
check("… and, on voice, one item then \"next?\"", "next?" in line, True)
check("… away: a phone push too", "PushNotification" in line, True)
check("… both delivered", pending(), [])
check("… by the heartbeat", {r["via"] for r in con.execute("SELECT via FROM messages WHERE audience='front'")}, {"heartbeat"})

# ── 3-4 more updates since: batched, at most one line every HEARTBEAT_MIN minutes ──────────────────────────
CLOCK[0] += 60
item("#15 (Sheet fix) is live on production", kind="note")
qd.deliver_front(con, gf(5 * 60), "away", C)
check("a minute after a heartbeat: nothing (at most one every 8 min)", lines(), [])
for k, mins in enumerate((2, 2, 2)):
    CLOCK[0] += mins * 60
    item(f"update {k + 2} of the evening", kind="note")
    qd.deliver_front(con, gf(10 * 60), "away", C)
    check(f"… {mins} min more: still held", lines(), [])
check("… the hold logged once, not every tick", sum("heartbeat: holding" in m for m in logged), 1)
CLOCK[0] += 60  # 8 minutes since the last line
qd.deliver_front(con, gf(10 * 60), "away", C)
got = lines()
check("8 min after the last line: ONE line with all four updates", (len(got), all(w in (got or [""])[0] for w in (
    "#15 (Sheet fix)", "update 2", "update 3", "update 4"))), (1, True))
check("… and it says how many", "4 new" in (got or [""])[0], True)

# ── never mid-conversation: the hook carries news on their next message instead ───────────────────────────
CLOCK[0] += 20 * 60
item("#16 (Docs) is done", kind="note")
wrote(60)
qd.deliver_front(con, gf(30 * 60), "present", C)
check("they wrote a minute ago: nothing (it rides on their next message)", lines(), [])
wrote(10 * 60)
qd.deliver_front(con, gf(2 * 60), "present", C)
check("Varys spoke 2 min ago: nothing", lines(), [])
qd.deliver_front(con, gf(10 * 60, "busy"), "present", C)
check("Varys busy: nothing", lines(), [])
BOX[0] = "half-typed messa"
qd.deliver_front(con, gf(10 * 60), "present", C)
check("something half-typed in its prompt: nothing", lines(), [])
check("… the item still waits", pending(), ["#16 (Docs) is done"])
BOX[0] = ""
qd.deliver_front(con, gf(10 * 60), "present", C)
got = lines()
check("at the desk, quiet: one heartbeat line", (len(got), "#16 (Docs) is done" in (got or [""])[0]), (1, True))
check("… at the desk: no phone push", "PushNotification" in (got or [""])[0], False)

# ── a line that couldn't be typed (a draft appeared in between) stays on the list and doesn't start the gap ──
CLOCK[0] += 20 * 60
item("#17 (Export) is done", kind="note")
before = opq.kv_get(con, "heartbeat_at")
qd.type_message = lambda s, t: False
qd.deliver_front(con, gf(10 * 60), "away", C)
qd.type_message = fake_type
check("not typed: still on the list", pending(), ["#17 (Export) is done"])
check("… and the gap clock didn't move", opq.kv_get(con, "heartbeat_at"), before)
qd.deliver_front(con, gf(10 * 60), "away", C)
check("… the next tick says it", len(lines()), 1)

# ── the push: off means no push asked for ─────────────────────────────────────────────────────────────────
CLOCK[0] += 20 * 60
item("#18 (Backup) is done", kind="note")
qd.deliver_front(con, gf(10 * 60), "away", cfg(HEARTBEAT_PUSH="off"))
got = lines()
check("HEARTBEAT_PUSH=off: the line, no push", (len(got), "PushNotification" in (got or [""])[0]), (1, False))

# ── the gap is a setting ──────────────────────────────────────────────────────────────────────────────────
CLOCK[0] += 10 * 60
item("#19 (Cache) is done", kind="note")
qd.deliver_front(con, gf(10 * 60), "away", cfg(HEARTBEAT_MIN=15))
check("HEARTBEAT_MIN=15: 10 min after the last line, held", lines(), [])
CLOCK[0] += 5 * 60
qd.deliver_front(con, gf(10 * 60), "away", cfg(HEARTBEAT_MIN=15))
check("… at 15 min, said", len(lines()), 1)
CLOCK[0] += 3 * 60
item("#20 (Fonts) is done", kind="note")
qd.deliver_front(con, gf(10 * 60), "away", cfg(HEARTBEAT_MIN="bogus"))
check("a bad hand-typed gap: the default 8 min, the tick goes on", lines(), [])

# ── quiet hours: only at the desk; urgent still at once ──────────────────────────────────────────────────
Q = cfg(HEARTBEAT_QUIET="22:00-07:00")
at(23, 30)
qd.deliver_front(con, gf(30 * 60), "away", Q)
check("quiet hours, away: nothing", lines(), [])
check("… it waits", pending(), ["#20 (Fonts) is done"])
qd.deliver_front(con, gf(30 * 60), "present", Q)
got = lines()
check("quiet hours, at the desk: the line, no push", (len(got), "PushNotification" in (got or [""])[0]), (1, False))
CLOCK[0] += 3600
item("#21 (Night job) is done", kind="note")
qd.deliver_front(con, gf(30 * 60), "away", cfg(HEARTBEAT_QUIET="nonsense"))
check("a bad quiet-hours value counts as none (the tick goes on)", len(lines()), 1)
CLOCK[0] += 3600
item("#22 (Overnight) is done", kind="note")
item("a reminder: call the bank", urgent=True, kind="reminder", source="reminder")
wrote(3 * 3600)
qd.deliver_front(con, gf(30 * 60), "away", Q)
got = lines()
check("quiet hours, an urgent item: at once, alone", (len(got), "call the bank" in (got or [""])[0], "#22" in (got or [""])[0]), (1, True, False))
check("… away: with a phone push", "PushNotification" in (got or [""])[0], True)
check("… the rest still waits for the morning", pending(), ["#22 (Overnight) is done"])
at(7, 5)
qd.deliver_front(con, gf(30 * 60), "away", Q)
got = lines()
check("07:05, quiet hours over: the night's news in one line", (len(got), "#22 (Overnight)" in (got or [""])[0]), (1, True))
check("quiet hours that cross midnight", (opq.in_quiet_hours(cfg(HEARTBEAT_QUIET="22:00-07:00"), CLOCK[0]),
                                          opq.in_quiet_hours(cfg(HEARTBEAT_QUIET="22:00-07:00"), CLOCK[0] - 600)), (False, True))
check("none set: never quiet", opq.in_quiet_hours(cfg(HEARTBEAT_QUIET=""), CLOCK[0] - 600), False)

# ── an urgent item ignores the gap, at the desk no push ──────────────────────────────────────────────────
at(14, 0)
qd.deliver_front(con, gf(30 * 60), "away", C)
lines()
CLOCK[0] += 60
item("#23 (urgent) waits on the operator's yes: deploy?", urgent=True, kind="need")
qd.deliver_front(con, gf(30 * 60), "present", C)
got = lines()
check("urgent a minute after a heartbeat: at once", len(got), 1)
check("… at the desk: no push", "PushNotification" in (got or [""])[0], False)

# ── many items: the first few named, the rest on the next line ───────────────────────────────────────────
CLOCK[0] += 30 * 60
for i in range(11):
    item(f"many {i}", kind="note")
qd.deliver_front(con, gf(30 * 60), "away", C)
got = lines()
check("11 new: one line", len(got), 1)
check("… names the first eight, says 3 more", ("many 0" in got[0] and "many 7" in got[0] and "many 8" not in got[0]
                                               and "3 more" in got[0]) if got else None, True)
check("… the 3 left wait for the next line", len(pending()), 3)

# ── a welcome-back rides only on the operator's message, never in a heartbeat ─────────────────────────────
CLOCK[0] += 30 * 60
con.execute("UPDATE messages SET delivered_at=?, via='test' WHERE delivered_at IS NULL", (CLOCK[0],))
item("the operator is back: welcome them", kind="welcome")
qd.deliver_front(con, gf(30 * 60), "away", C)
check("a welcome alone: nothing typed", lines(), [])

# ── HEARTBEAT=off: #62's quiet line, at the desk only ────────────────────────────────────────────────────
CLOCK[0] += 30 * 60
item("#24 (Old way) is done", kind="note")
OFF = cfg(HEARTBEAT="off")
qd.deliver_front(con, gf(30 * 60), "away", OFF)
check("off, away: nothing typed", lines(), [])
qd.deliver_front(con, gf(30 * 60), "present", OFF)
got = lines()
check("off, at the desk: #62's quiet line", (len(got), (got or [""])[0].startswith("[queue] for you:")), (1, True))

# ── dry run: says what it would type, changes nothing ─────────────────────────────────────────────────────
CLOCK[0] += 30 * 60
item("#25 (Dry) is done", kind="note")
before = opq.kv_get(con, "heartbeat_at")
qd.DRY = True
qd.deliver_front(con, gf(30 * 60), "away", C)
qd.DRY = False
check("dry run: nothing delivered, the gap clock unchanged", (pending()[-1:], opq.kv_get(con, "heartbeat_at")), (["#25 (Dry) is done"], before))
lines()
con.execute("UPDATE messages SET delivered_at=?, via='test' WHERE delivered_at IS NULL", (CLOCK[0],))
con.commit()

# ── no prompt box on Varys's screen (a dialog open, such as /rc's): Enter would land in it and the line be lost.
# Held, 10 min at most, then typed as before, so a screen this version can't read never stops its lines for good ──
CLOCK[0] += 30 * 60
item("#27 (Dialog) is done", kind="note")
BOX[0] = None
qd.deliver_front(con, gf(30 * 60), "away", C)
check("no prompt box showing (a dialog): nothing typed", lines(), [])
check("… it waits", pending(), ["#27 (Dialog) is done"])
CLOCK[0] += 5 * 60
qd.deliver_front(con, gf(30 * 60), "away", C)
check("… 5 min on: still held", lines(), [])
BOX[0] = ""
CLOCK[0] += 3 * 60
qd.deliver_front(con, gf(30 * 60), "away", C)
check("the dialog closed: said", len(lines()), 1)
CLOCK[0] += 30 * 60
item("#28 (Blind) is done", kind="note")
BOX[0] = None
qd.deliver_front(con, gf(30 * 60), "away", C)
check("no box again: held (the clock starts again)", lines(), [])
CLOCK[0] += 11 * 60
qd.deliver_front(con, gf(30 * 60), "away", C)
check("… 11 min of no box: typed as before", len(lines()), 1)
item("#29 (urgent) waits on the operator's yes", urgent=True, kind="need")
wrote(3600)
qd.deliver_front(con, gf(30 * 60), "away", C)
check("… an urgent one too, once that long", len(lines()), 1)
BOX[0] = ""
con.execute("UPDATE messages SET delivered_at=?, via='test' WHERE delivered_at IS NULL", (CLOCK[0],))

# ── settings: the row, the checks, q settings ────────────────────────────────────────────────────────────
v = opq.settings_view({**opq.config()}, con)
row = next((r for g in v["groups"] for r in g["rows"] if r["id"] == "heartbeat"), None)
check("Settings › Schedule has a Heartbeat row", (row or {}).get("group"), "schedule")
check("… with the switch and the gap", [f["key"] for f in (row or {}).get("fields") or []], ["HEARTBEAT", "HEARTBEAT_MIN"])
qrow = next((r for g in v["groups"] for r in g["rows"] if r["id"] == "quiet_hours"), None)
check("… a Quiet hours row, a window field", [(f["key"], f["kind"]) for f in (qrow or {}).get("fields") or []], [("HEARTBEAT_QUIET", "window")])
prow = next((r for g in v["groups"] for r in g["rows"] if r["id"] == "push"), None)
check("… a phone push row", [f["key"] for f in (prow or {}).get("fields") or []], ["HEARTBEAT_PUSH"])
check("none of the heartbeat's keys left under Set in the file",
      [k for r in v["groups"][-1]["rows"] for k in r["keys"] if k.startswith("HEARTBEAT")], [])
check("quiet hours: a window is fine", opq.validate_settings({"HEARTBEAT_QUIET": "23:00-07:00"}), {})
check("… so is none", opq.validate_settings({"HEARTBEAT_QUIET": ""}), {})
check("… not a bad time", "HEARTBEAT_QUIET" in opq.validate_settings({"HEARTBEAT_QUIET": "25:00-07:00"}), True)
check("… nor words", "HEARTBEAT_QUIET" in opq.validate_settings({"HEARTBEAT_QUIET": "nights"}), True)
check("the gap: a whole number of minutes", "HEARTBEAT_MIN" in opq.validate_settings({"HEARTBEAT_MIN": "0"}), True)
r = q("settings", "HEARTBEAT_MIN=10", "HEARTBEAT_QUIET=23:00 - 7:00")
check("q settings writes them", (r.returncode, opq.config().get("HEARTBEAT_MIN"), opq.config().get("HEARTBEAT_QUIET")),
      (0, "10", "23:00-07:00"))
r = q("front", "--list")
check("q front --list says how the heartbeat stands", ("heartbeat on" in r.stdout and "every 10 min" in r.stdout
                                                        and "23:00–07:00" in r.stdout), True)
r = q("settings", "HEARTBEAT=off")
r = q("front", "--list")
check("… and when it's off", "heartbeat off" in r.stdout, True)
r = q("front", "a line from a session")
check("q front: says the heartbeat may bring it", (r.returncode, "next message" in r.stdout), (0, True))

# ── the real path: the line typed into a real tmux pane named godfather (the sandbox's own tmux server) ──────
if shutil.which("tmux") and os.environ.get("TMUX_TMPDIR"):
    qd.type_message, opq.prompt_box = REAL_TYPE, REAL_BOX
    RULE = "\x1b[38;2;136;136;136m" + "─" * 80 + "\x1b[39m"

    def pane(box_line):
        f = Path(TMP, "gf.screen")
        f.write_text("\n".join(["● Done.", "", RULE, box_line, RULE, "  Opus"]) + "\n")
        subprocess.run(["tmux", "new-session", "-d", "-s", "varys", "-x", "120", "-y", "20", f"cat {f}; exec cat > {TMP}/gf.typed"],
                       check=True)
        time.sleep(0.5)
    CLOCK[0] += 30 * 60
    con.execute("UPDATE messages SET delivered_at=?, via='test' WHERE delivered_at IS NULL", (CLOCK[0],))
    item("#26 (Real pane) is live on production", kind="note")
    pane("\x1b[39m❯ half typed")
    qd.deliver_front(con, gf(30 * 60), "away", C)
    check("a real pane with a draft in its box: nothing typed, still waiting", pending(), ["#26 (Real pane) is live on production"])
    subprocess.run(["tmux", "kill-session", "-t", "=varys"])
    pane("\x1b[39m❯ ")
    qd.deliver_front(con, gf(30 * 60), "away", C)
    time.sleep(0.8)
    got = Path(TMP, "gf.typed").read_text() if Path(TMP, "gf.typed").exists() else ""
    check("a real pane, empty box: the heartbeat line arrives, with the push ask",
          ("[queue] heartbeat: 1 new" in got, "#26 (Real pane)" in got, "PushNotification" in got), (True, True, True))
    check("… and it is delivered", pending(), [])
    subprocess.run(["tmux", "kill-session", "-t", "=varys"])
else:
    print("(no sandbox tmux: the real-pane checks are skipped; run through tests/sandbox.sh)")

print("heartbeat: FAIL" if fails else "heartbeat: ok (news said once a gap, away with a push, never mid-conversation, quiet hours, "
      "urgent at once, batched, off = #62, settings)")
sys.exit(1 if fails else 0)
