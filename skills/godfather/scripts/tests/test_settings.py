#!/usr/bin/env python3
"""#58: one Settings surface. A registry (opq.SETTINGS) gives every setting a group, a label, a line on what it does
and the config key it writes; settings_view() draws the groups from it with the values, and any key of opq.DEFAULTS
without a row of its own lands, read-only, in "Set in the file", so every key shows exactly once. Rows for keys
this version doesn't know yet (#57's memory percentages, #52's lock screen) stay hidden until those keys exist.
Edits go through validate_settings / set_settings: checked, written to the config, one audit line each; gate and
trust keys are refused. settings_audit() merges the limits, personalise, off-hours and settings lines.
`q settings` and /api/settings are the two doors. Against a throwaway config. Run: tests/sandbox.sh python3 tests/test_settings.py"""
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
from pathlib import Path

T = Path(tempfile.mkdtemp())
os.environ.update(OPQ_DB=f"{T}/q.db", OPQ_STATE=f"{T}/state", OPQ_CONFIG=f"{T}/config", OPQ_DATA=str(T), OPQ_NO_KICK="1")
for k in ("OPQ_ROLE", "OPQ_TASK", "OPQ_SESSION", "OPQ_UNATTENDED"):
    os.environ.pop(k, None)
Path(f"{T}/config").write_text(f"ACCOUNTS=main={T}/main,second={T}/second\n")
(T / "godfather").mkdir()
HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
import opq  # noqa: E402

fails = 0


def check(name, ok, got=None):
    global fails
    if not ok:
        fails += 1
        print(f"FAIL {name}" + (f": got {got!r}" if got is not None else ""))


def q(*args, env=None):
    return subprocess.run([sys.executable, str(HERE / "q"), *args], capture_output=True, text=True, env={**os.environ, **(env or {})})


def rows_of(view):
    return [r for g in view["groups"] for r in g["rows"]]


def keys_shown(view):
    return [k for r in rows_of(view) for k in r["keys"]]


# ── the registry against DEFAULTS ──
v = opq.settings_view()
gids = [g["id"] for g in v["groups"]]
check("seven groups, then Set in the file", gids == ["appearance", "accounts", "machine", "schedule", "phone", "workspaces", "queue", "file"], gids)  # #197: Phone
shown = keys_shown(v)
for k in opq.DEFAULTS:
    check(f"{k} shows exactly once", shown.count(k) == 1, shown.count(k))
for r in rows_of(v):
    check(f"row {r['id']} has a label and a line on what it does", bool(r["label"]) and bool(r["help"]) and len(r["help"]) < 200, r)
    for f in r.get("fields") or []:
        check(f"{r['id']}: field {f['key']} carries its value", "value" in f and f["value"] is not None, f)
file_keys = [k for r in next(g for g in v["groups"] if g["id"] == "file")["rows"] for k in r["keys"]]
for k in ("GATE_STAGING_OK_REPOS", "GATE_PRECIOUS_DIRS", "GATE_DB_CLIENTS", "TRUST_DIRS", "ACCOUNTS", "UI_PORT", "CLAUDE_BIN"):
    check(f"{k} is shown read-only in Set in the file", k in file_keys, file_keys)
for r in next(g for g in v["groups"] if g["id"] == "file")["rows"]:
    check(f"Set in the file: {r['id']} is read-only", r.get("ro") and not r.get("fields"), r)
by_id = {r["id"]: r for r in rows_of(v)}
check("CPU load is in Machine with its default", by_id["load"]["group"] == "machine" and by_id["load"]["fields"][0]["value"] == "1.5"
      and by_id["load"]["fields"][0]["default"] == "1.5", by_id.get("load"))
check("the models are in Queue", all(by_id[i]["group"] == "queue" for i in ("planner_model", "worker_model", "godfather_model")))
check("the editors are mounted, not rebuilt", {by_id[i]["editor"] for i in ("theme", "persona", "offhours", "sessions", "schedules", "workspaces", "accounts", "addaccount")}
      == {"theme", "persona", "offhours", "sessions", "schedules", "workspaces", "accounts", "addaccount"}, [by_id[i].get("editor") for i in ("theme", "persona", "offhours")])
check("one row of account cards, one card per account", by_id["accounts"]["accounts"] == ["main", "second"]
      and {"LAUNCH_CAP", "HARD_CAP_7D", "MAIN_RESERVE", "ACCOUNT_COLOURS"} <= set(by_id["accounts"]["keys"]), by_id.get("accounts"))
check("Slack watcher: shown, set in the session tools' config", by_id["slack_watch"]["ro"] and "SLACK_EVERY" in by_id["slack_watch"]["keys"], by_id.get("slack_watch"))
# what this tree has of #57, #52 and #53 (the test holds whichever of them has merged first)
PCT, LOCK = "MEM_LAUNCH_PCT" in opq.DEFAULTS, "LOCK_VIEW" in opq.DEFAULTS
if PCT:
    check("#57 merged: the memory lines in percentages", "mem_pct" in by_id and "mem_gb" not in by_id, sorted(by_id))
else:
    check("the memory lines in GB until #57", "mem_gb" in by_id and "mem_pct" not in by_id, sorted(by_id))
    check("checks travel with the view (a pause line below the hold line)",
          any(p["a"] == "MEM_CRITICAL_GB" and p["b"] == "MEM_LAUNCH_GB" for p in v["pairs"]), v.get("pairs"))
check("a lock screen row only with #52", ("lock" in by_id) == LOCK)
check("off-hours shows #53's keys only once they exist", by_id["offhours"]["keys"] == [k for k in ("OFF_HOURS", "OFF_DAYS", "OFF_DATES") if k in opq.DEFAULTS],
      by_id["offhours"]["keys"])

# a key a newer version adds, with no row: never invisible
opq.DEFAULTS["SOMETHING_NEW"] = "x"
v2 = opq.settings_view()
check("an unregistered DEFAULTS key lands in Set in the file", "SOMETHING_NEW" in [k for r in v2["groups"][-1]["rows"] for k in r["keys"]])
del opq.DEFAULTS["SOMETHING_NEW"]
# #57 and #53 land: their rows appear, the GB row goes (its key, if still in DEFAULTS, goes to the file group)
SAVED = dict(opq.DEFAULTS)
for k, d in (("MEM_LAUNCH_PCT", "18"), ("MEM_CRITICAL_PCT", "12"), ("SESSION_MEM_HIGH_PCT", "16"), ("SESSION_MEM_MAX_PCT", "24"),
             ("QUEUE_MEM_HIGH_PCT", "60"), ("QUEUE_MEM_MAX_PCT", "70"), ("SESSION_SWAP_MAX_PCT", "5"), ("OFF_DAYS", "")):  # #70's defaults
    opq.DEFAULTS[k] = d
v3 = opq.settings_view()
b3 = {r["id"]: r for r in rows_of(v3)}
check("#57: the percentage rows appear", {"mem_pct", "session_mem", "queue_mem"} <= set(b3), sorted(b3))
check("#57: the GB row goes", "mem_gb" not in b3)
s3 = keys_shown(v3)
# #57 itself drops the GB keys from DEFAULTS (an older config's value still counts, and the memory editor says so)
check("#57: MEM_LAUNCH_GB shows once (read-only in the file) while DEFAULTS has it, else not at all",
      s3.count("MEM_LAUNCH_GB") == (1 if "MEM_LAUNCH_GB" in SAVED else 0), s3.count("MEM_LAUNCH_GB"))
check("#53: off-hours shows OFF_DAYS too", b3["offhours"]["keys"][:2] == ["OFF_HOURS", "OFF_DAYS"], b3["offhours"]["keys"])
for k in opq.DEFAULTS:
    check(f"with #57/#53: {k} shows exactly once", s3.count(k) == 1, s3.count(k))
errs = opq.validate_settings({"MEM_CRITICAL_PCT": "20"}, {**opq.config(), "MEM_LAUNCH_PCT": "18"})
check("#57: pause above hold is refused", "MEM_CRITICAL_PCT" in errs, errs)
errs = opq.validate_settings({"SESSION_MEM_MAX_PCT": "75"}, opq.config())
check("#57: one session can't be allowed more than all of them together", "SESSION_MEM_MAX_PCT" in errs, errs)
opq.DEFAULTS.clear()
opq.DEFAULTS.update(SAVED)

# ── #73: P0 and "now" sessions' factor in Settings › Machine; the CPU weights and the quota shown, set in the file ──
v73 = opq.settings_view({**opq.config(), "SESSION_MEM_HIGH_PCT": "24", "SESSION_MEM_MAX_PCT": "32", "SESSION_SWAP_MAX_PCT": "10"})
b73 = {r["id"]: r for r in rows_of(v73)}
p0r = b73.get("session_p0") or {}
check("#73: a row for P0 and \"now\" sessions in Machine", p0r.get("group") == "machine" and p0r.get("label") == 'P0 and "now" sessions', p0r)
f0 = (p0r.get("fields") or [{}])[0]
check("… its factor: 1 to 3, default 1.5", (f0.get("key"), f0.get("min"), f0.get("max"), f0.get("value"), f0.get("default")) == ("SESSION_P0_MEM_X", 1, 3, "1.5", "1.5"), f0)
check("… with a hint: what it comes to here", (p0r.get("note") or "").startswith("→ slowed at 36% (") and "stopped at 48% (" in (p0r.get("note") or ""), p0r.get("note"))
cpur = b73.get("session_cpu") or {}
check("#73: CPU by priority, read-only (set in the file)", cpur.get("group") == "machine" and cpur.get("ro") and
      cpur.get("keys") == ["SESSION_CPU_WEIGHTS", "SESSION_CPU_QUOTA"], cpur)
check("… in words", cpur.get("value") == 'P0 and "now" 400, P1 200, P2 100, P3 50, P4 25 · no hard quota', cpur.get("value"))
order = [r["id"] for r in rows_of(v73) if r["group"] == "machine"]
check("… beside the per-session lines", order.index("session_p0") == order.index("session_mem") + 1, order)
cfg73 = opq.config()
check("the factor: 2 is fine", opq.validate_settings({"SESSION_P0_MEM_X": "2"}, cfg73) == {}, opq.validate_settings({"SESSION_P0_MEM_X": "2"}, cfg73))
check("… 1 is fine (off)", opq.validate_settings({"SESSION_P0_MEM_X": "1"}, cfg73) == {})
for bad in ("0.5", "3.5", "x"):
    e = opq.validate_settings({"SESSION_P0_MEM_X": bad}, cfg73)
    check(f"… {bad} is refused", "SESSION_P0_MEM_X" in e and "from 1 to 3" in e["SESSION_P0_MEM_X"], e)
check("the CPU weights aren't changed from here", "SESSION_CPU_WEIGHTS" in opq.validate_settings({"SESSION_CPU_WEIGHTS": "P0=900"}, cfg73))
check("… nor the quota", "SESSION_CPU_QUOTA" in opq.validate_settings({"SESSION_CPU_QUOTA": "P4=50%"}, cfg73))
v74 = opq.settings_view({**opq.config(), "SESSION_P0_MEM_X": "1", "SESSION_CPU_WEIGHTS": "", "SESSION_CPU_QUOTA": "P3=200%,P4=100%"})
b74 = {r["id"]: r for r in rows_of(v74)}
check("factor 1: the hint says off", b74["session_p0"].get("note") == "→ off: P0 and \"now\" sessions get the usual lines", b74["session_p0"].get("note"))
check("weights off, a quota: in words", b74["session_cpu"].get("value") == "off: every session shares the CPU alike · quota P3 200%, P4 100%",
      b74["session_cpu"].get("value"))

# ── checks ──
cfg = opq.config()
check("a good value passes", opq.validate_settings({"LOAD_LAUNCH": "2.5"}, cfg) == {})
check("a word for a number is refused", "LOAD_LAUNCH" in opq.validate_settings({"LOAD_LAUNCH": "lots"}, cfg))
check("out of range is refused, naming the range", "0.1" in opq.validate_settings({"LOAD_LAUNCH": "40"}, cfg).get("LOAD_LAUNCH", ""),
      opq.validate_settings({"LOAD_LAUNCH": "40"}, cfg))
check("a whole number where it must be", "MAX_LAUNCH_PER_TICK" in opq.validate_settings({"MAX_LAUNCH_PER_TICK": "1.5"}, cfg))
LO, HI, BAD, UP = ("MEM_CRITICAL_PCT", "MEM_LAUNCH_PCT", "30", "35") if PCT else ("MEM_CRITICAL_GB", "MEM_LAUNCH_GB", "5", "8")
e = opq.validate_settings({LO: BAD}, cfg)
check("pause (critical) at or above hold (launch) is refused", LO in e and "below" in e[LO], e)
check("… unless hold moves up with it", opq.validate_settings({LO: BAD, HI: UP}, cfg) == {})
check("memory pressure: pause above hold", "PSI_CRITICAL" in opq.validate_settings({"PSI_CRITICAL": "5"}, cfg))
check("a choice outside its list is refused", "SLEEP_INHIBIT" in opq.validate_settings({"SLEEP_INHIBIT": "maybe"}, cfg))
check("a model: a word, not a sentence", "WORKER_MODEL" in opq.validate_settings({"WORKER_MODEL": "opus; rm -rf"}, cfg))
check("a model: a full model id is fine", opq.validate_settings({"WORKER_MODEL": "claude-sonnet-5-5"}, cfg) == {})
check("pages published on: an account or Varys's", opq.validate_settings({"PUBLISHER_ACCOUNT": "second"}, cfg) == {}
      and "PUBLISHER_ACCOUNT" in opq.validate_settings({"PUBLISHER_ACCOUNT": "nobody"}, cfg))
check("longest run per size", opq.validate_settings({"MAX_HOURS:M": "6"}, cfg) == {} and "MAX_HOURS:M" in opq.validate_settings({"MAX_HOURS:M": "0"}, cfg))
for k in ("GATE_STAGING_OK_REPOS", "GATE_PRECIOUS_DIRS", "GATE_DB_CLIENTS", "TRUST_DIRS", "ACCOUNTS", "UI_PORT", "CLAUDE_BIN"):
    e = opq.validate_settings({k: "x"}, cfg)
    check(f"{k} is refused", k in e, e)
e = opq.validate_settings({"GATE_STAGING_OK_REPOS": "x"}, cfg)
check("the gate refusal says why", "by hand" in e["GATE_STAGING_OK_REPOS"], e)
e = opq.validate_settings({"THEME": "harbour", "LAUNCH_CAP": "main=50", "TARGET_PRESENT": "main=3", "OFF_HOURS": "20:00-06:00"}, cfg)
check("keys with an editor of their own point to it", all(k in e for k in ("THEME", "LAUNCH_CAP", "TARGET_PRESENT", "OFF_HOURS"))
      and "q personalise" in e["THEME"] and "q limits" in e["LAUNCH_CAP"] and "q offhours" in e["OFF_HOURS"], e)
check("an unknown key is refused", "NOPE" in opq.validate_settings({"NOPE": "1"}, cfg))
check("a row only shown is refused (#57's swap cap is file-only)", "SESSION_SWAP_MAX_PCT" in opq.validate_settings({"SESSION_SWAP_MAX_PCT": "5"}, cfg))

# ── the write path ──
con = opq.db()
try:
    opq.set_settings(con, {"LOAD_LAUNCH": "40"}, "operator")
    check("set_settings refuses a bad value", False)
except ValueError as e:
    check("… with the reason", "0.1" in str(e), str(e))
check("nothing written when refused", "LOAD_LAUNCH" not in opq._read_kv(opq.CONFIG_FILE))
lines = opq.set_settings(con, {"LOAD_LAUNCH": "2.50", "SLEEP_INHIBIT": "off", "MAX_HOURS:M": "6"}, "operator")
cf = opq._read_kv(opq.CONFIG_FILE)
check("written to the config", cf.get("LOAD_LAUNCH") == "2.5" and cf.get("SLEEP_INHIBIT") == "off" and cf.get("MAX_HOURS") == "S=1.5,M=6,L=12", cf)
check("an audit line per change, in words", "Machine · CPU load 1.5 → 2.5 per core" in lines and "Machine · Keep the PC awake on → off" in lines
      and "Queue · Longest run M 4 → 6 h" in lines, lines)
ev = [r["text"] for r in con.execute("SELECT text FROM events WHERE kind='settings' ORDER BY id")]
check("one settings event each", ev == lines, ev)
check("the same value again: nothing changes, nothing logged", opq.set_settings(con, {"LOAD_LAUNCH": "2.5"}, "operator") == []
      and con.execute("SELECT count(*) FROM events WHERE kind='settings'").fetchone()[0] == 3)
check("the view reads it back", {r["id"]: r for r in rows_of(opq.settings_view())}["load"]["fields"][0]["value"] == "2.5")

# Recent changes: limits, personalise, off-hours and settings together, newest first
opq.set_limits(con, "second", {"present": 1, "away": 3}, "operator")
opq.set_personalise(con, {"theme": "harbour"}, "operator")
opq.event(con, None, "offhours", "20:00-06:00", "operator")
opq.event(con, None, "workspace", "added Site", "operator")
au = opq.settings_audit(con, 20)
texts = [a["text"] for a in au]
check("Recent changes: newest first", texts[0] == "Schedule · off-hours 20:00-06:00", texts[:3])
# (#59: a theme edit also makes who you are "your own", so the line may go on)
check("Recent changes: personalise under Appearance", any(x.startswith("Appearance · theme paper → harbour") for x in texts), texts)
check("Recent changes: an account's limits", any(t.startswith("second · sessions while you're away") for t in texts), texts)
check("Recent changes: the settings lines", "Machine · CPU load 1.5 → 2.5 per core" in texts, texts)
check("Recent changes: not other events", not any("Site" in t for t in texts), texts)
check("Recent changes carry who and when", all(a["actor"] and a["at"] for a in au), au[:2])

# ── q settings ──
r = q("settings")
check("q settings lists the groups with values and keys", r.returncode == 0 and "Machine" in r.stdout and "CPU load" in r.stdout
      and "LOAD_LAUNCH" in r.stdout and "2.5" in r.stdout, r.stdout[:600] + r.stderr)
r = q("settings", "--json")
try:
    j = json.loads(r.stdout)
    check("q settings --json is the view", [g["id"] for g in j["groups"]][0] == "appearance")
except ValueError:
    check("q settings --json parses", False, r.stdout[:200])
r = q("settings", "DISK_MIN_GB=20", "IDLE_NUDGE_MIN=25")
check("q settings KEY=VALUE sets them", r.returncode == 0 and opq.config()["DISK_MIN_GB"] == "20" and opq.config()["IDLE_NUDGE_MIN"] == "25", r.stdout + r.stderr)
check("… and prints the audit lines", "Machine · Free disk 10 → 20 GB" in r.stdout, r.stdout)
r = q("settings", "TRUST_DIRS=/")
check("q settings refuses trust", r.returncode != 0 and "by hand" in (r.stdout + r.stderr) and opq.config()["TRUST_DIRS"] != "/", r.stdout + r.stderr)
r = q("settings", "DISK_MIN_GB")
check("q settings: KEY=VALUE or nothing", r.returncode != 0)
r = q("settings", "DISK_MIN_GB=30", env={"OPQ_ROLE": "worker", "OPQ_TASK": "9"})
check("a worker can't change settings", r.returncode != 0 and opq.config()["DISK_MIN_GB"] == "20", r.stdout + r.stderr)
r = q("settings", "PLANNER_MODEL=sonnet", env={"OPQ_ROLE": "godfather"})
check("Varys can (on the operator's word), and it's logged as Varys", r.returncode == 0 and con.execute(
    "SELECT actor FROM events WHERE kind='settings' ORDER BY id DESC LIMIT 1").fetchone()[0] == "godfather", r.stdout + r.stderr)

# ── /api/settings ──
s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
with open(opq.CONFIG_FILE, "a") as fh:
    fh.write(f"UI_PORT={port}\n")
srv = subprocess.Popen([sys.executable, str(HERE / "godfather-ui")], env=os.environ.copy(), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
base = f"http://127.0.0.1:{port}"


def call(path, body=None, token=True):
    hdr = {"Content-Type": "application/json"}
    if token and body is not None:
        hdr["X-Varys-Token"] = opq.UI_TOKEN_FILE.read_text().strip()
    req = urllib.request.Request(base + path, data=json.dumps(body).encode() if body is not None else None, headers=hdr,
                                 method="POST" if body is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


try:
    for _ in range(60):
        try:
            code, j = call("/api/settings")
            break
        except (urllib.error.URLError, ConnectionError):
            time.sleep(0.25)
    check("GET /api/settings: the groups and Recent changes", code == 200 and [g["id"] for g in j["groups"]][-1] == "file" and j["audit"], (code, list(j)))
    code, j = call("/api/settings", {"change": {"LOAD_LAUNCH": "3"}}, token=False)
    check("a POST needs the token", code == 403, code)
    code, j = call("/api/settings", {"change": {"GATE_DB_CLIENTS": "none"}})
    check("the API refuses gate keys with a 400", code == 400 and "GATE_DB_CLIENTS" in j.get("errors", {}), (code, j))
    code, j = call("/api/settings", {"change": {LO: "39" if PCT else "9"}})
    check("the API refuses a bad pair with a 400", code == 400 and LO in j.get("errors", {}), (code, j))
    code, j = call("/api/settings", {"change": {"LOAD_LAUNCH": "3"}})
    check("the API writes a good change", code == 200 and j.get("ok") and opq.config()["LOAD_LAUNCH"] == "3"
          and "Machine · CPU load 2.5 → 3 per core" in j.get("changes", []), (code, j))
    actor = con.execute("SELECT actor FROM events WHERE kind='settings' ORDER BY id DESC LIMIT 1").fetchone()[0]
    check("… logged as the operator", actor == "operator", actor)
    code, j = call("/api/settings", {"change": "LOAD_LAUNCH=3"})
    check("a change is an object", code == 400, code)
finally:
    srv.terminate()
    srv.wait(5)

print("settings: FAIL" if fails else "settings: ok (registry vs DEFAULTS, rows for #53/#57 keys, checks, refused keys, audit, q settings, /api/settings)")
sys.exit(1 if fails else 0)
