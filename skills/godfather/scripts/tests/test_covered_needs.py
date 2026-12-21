#!/usr/bin/env python3
"""#337, covered needs get approved: the replay of 30 Nov 19:00 -> 1 Dec 09:30.

The queue sat
idle all night with 8 needs "waiting on the operator"; 3 were already covered by his words (#274 need 892: its brief says
Varys approves prod; #331 need 893: OPERATOR.md's NR exception names Ali; #331 need 894: its card says "NR exception:
Varys may approve"); 5 were his (320, 334, 300, 298, 325). Now: `q need N --covered`, `q needs --triage`, the heartbeat's
`covered: approve` line (any hour, any category but money and credentials), a card line on the dashboard.
Run: tests/sandbox.sh python3 tests/test_covered_needs.py"""
import os as _o, pwd as _pw, sys as _s  # #430 home guard: tests write fake logins under HOME, so never a real one
_h, _sb = _o.path.realpath(_o.environ.get("HOME") or "/nonexistent"), _o.path.realpath(_o.environ.get("SANDBOX") or "/nonexistent")
if not _o.environ.get("SANDBOX") or not (_h + "/").startswith(_sb + "/") or _h == _o.path.realpath(_pw.getpwuid(_o.getuid()).pw_dir):
    raise SystemExit("REFUSING to run %s: it writes fake logins under HOME (%s). Run it in a sandbox: tests/sandbox.sh python3 %s (or tests/run-unit.sh <name>)" % (_s.argv[0], _h, _s.argv[0]))
import json
import os
import subprocess
import sys
import tempfile
import time
from importlib.machinery import SourceFileLoader
from pathlib import Path

TMP = tempfile.mkdtemp()
Path(f"{TMP}/main").mkdir()
Path(f"{TMP}/config").write_text(f"ACCOUNTS=main={TMP}/main\nGODFATHER_ACCOUNT=main\n")
for k, v in {"OPQ_DB": f"{TMP}/q.db", "OPQ_STATE": f"{TMP}/state", "OPQ_CONFIG": f"{TMP}/config", "OPQ_DATA": TMP, "OPQ_NO_KICK": "1"}.items():
    os.environ[k] = v
for k in ("OPQ_TASK", "OPQ_ROLE", "OPQ_SESSION", "OPQ_UNATTENDED", "CLAUDE_CONFIG_DIR"):
    os.environ.pop(k, None)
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


con = opq.db()
CLOCK = [time.mktime((2026, 11, 28, 14, 0, 0, 0, 0, -1))]  # a Saturday afternoon
opq.now = lambda: CLOCK[0]
opq.last_prompt_at = lambda: 0.0
import opq_act  # noqa: E402
qd = SourceFileLoader("qdispatch", str(HERE / "q-dispatch")).load_module()
typed, logged = [], []
BOX = [""]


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


def task(title, status="parked", **kw):
    cols = {"title": title, "status": status, "created_at": CLOCK[0], "updated_at": CLOCK[0], "hands": "solo", **kw}
    cur = con.execute(f"INSERT INTO tasks({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", tuple(cols.values()))
    return cur.lastrowid


def need(tid, category, action, kind=None, risk="low", **kw):
    cols = {"task_id": tid, "session": "q", "category": category, "action": action, "created_at": CLOCK[0],
            "ask": action[:40], "kind": kind or category, "risk": risk, **kw}
    cur = con.execute(f"INSERT INTO needs({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", tuple(cols.values()))
    return cur.lastrowid


def wrote(ago):
    opq.kv_set(con, "front_last_prompt", CLOCK[0] - ago)


def tick(**kw):
    qd.LAST_TICK.clear()
    qd.LAST_TICK.update({"free": {"main": 2}, "hold": "", "waiting": {}, "todo": [], "launched": [], "not_started": {}, **kw})


def clear():
    con.execute("DELETE FROM needs")
    con.execute("DELETE FROM tasks")
    con.execute("DELETE FROM kv WHERE k LIKE 'act:%' OR k='heartbeat_act_at'")
    typed.clear()


def keys():
    return sorted(i["key"] for i in opq_act.signals(con, BASE, qd.LAST_TICK))



import opq_act  # noqa: E402,F811
GFD = Path(TMP) / "godfather"
GFD.mkdir(exist_ok=True)
(GFD / "OPERATOR.md").write_text("""# The operator: standing rules
- STANDING PERMISSION (5 Nov 00:20): "Small, safe calls are yours to make." Still theirs: production, credentials/secrets, money.
- Task-scoped exception (5 Nov 12:55, #38 review documentation): "answer in that chat". So #38's worker may
  reply to Jules in a thread. I approve its send needs quoting this. Only #38, only Jules, only that thread; prod stays theirs.
- Scoped exception (11 Nov ~11:55, NR rollout): "Lee Park and Robin may write about NR or a bug.
  Answer those yourself." So I may answer Lee Park (U0FAKE0001) and
  Robin Doe (U0FAKE0002) myself on NR questions and bugs; approve my own send needs quoting this. Fixes: simple + blocking ->
  prod (as the cutover rule); anything large/risky -> ask the operator first.
- Production: only on their words. When the gate parks a step their words already cover, approve it quoting them, and say so.
""")

# ── the night of 30 Nov, replayed ────────────────────────────────────────────────────────────────────────────
t274 = task("North sheet calls: 5 at a time", brief="Acme North issue sheet. (2) When he answers: build each answered call (sandbox -> staging -> prod; "
            "Varys approves prod on his answers + his 25 Nov ~09:00 'Ship it to prod once the recordings restart'; "
            "prove in-flight recordings finish after each prod deploy)")
t331 = task("Lee's NR follow-ups (30 Nov)", brief="Lee Park (NR, Slack DM, 30 Nov 12:11) asks: (1) review PR #101 ... prod = one need for the operator. "
            "(2) Dana Reed: set region Northern Region. (3) Name typos: Theo Marsh, Nolan. (4) Mina Cole's empty name and certificates.")
t99 = task("North sheet: Primary + Middle teacher", brief="Fix the teacher's band selection on staging, prove it, then prod.")
t115 = task("ORION scores fix", brief="Plan #3: ship the My scores fix. Staging, then production.")
t118 = task("Acme main PR 103", brief="Merge the certificate level label to production after staging.")
t101 = task("Reports tile", brief="Sandbox, then staging, then production.")
t102 = task("Tobin's DELTA observation", brief="Copy the 10 Oct in-review observation to Acme prod.")
n892 = need(t274, "production", "Ship three small sheet fixes to prod: exam part named; observe lists show every level and Principal. Display only.",
            kind="production", risk="contained", ask="Merge main PR #102 to production", id=892)
n893 = need(t331, "operator-only", "Set Mina Cole's empty name and reissue her 2 certificates, as Lee asked at 14:06. Backup first, undo script restores.",
            kind="data", risk="contained", ask="Run the Mina Cole name and certificate fix", id=893)
n894 = need(t331, "operator-only", "Reply to Lee's 15:17 question about Nolan's name: stored name is correct, no cache. NR exception: Varys may approve.",
            kind="send", risk="low", ask="Send the 2-line reply to Lee in Slack", id=894,
            card=json.dumps({"to": "Lee Park (Slack, as the bot)", "draft": "The operator's assistant (Claude): the stored name is correct."}))
n320 = need(t99, "production", "#2 (plan page; North sheet), your yes 13 Nov. PROVEN on a staging test teacher: the new selection adds the assignment.",
            kind="production", risk="low", ask="Set #2 teacher to Primary + Middle on production", id=320)
n325 = need(t115, "production", "Ship plan #3 to PRODUCTION, after need 324's staging step is verified. Your words, 13 Nov: 'ship the scores fix'.",
            kind="production", risk="contained", ask="Ship ORION's My scores fix to production?", id=325)
n334 = need(t118, "operator-only", "Merge Acme main PR #103 to production, AFTER need 333 (staging) has landed (operator: '9 is a go').",
            kind="production", risk="wide", ask="Merge main PR 103 (certificate level label) to production?", id=334)
n298 = need(t101, "production", "Merge the Reports tile up the Acme ladder: sandbox, then staging, then PRODUCTION (your words 12 Nov: 'make it a button').",
            kind="production", risk="contained", ask="Ship the Reports tile?", id=298)
n300 = need(t102, "operator-only", "COPY TOBIN'S 10 OCT OBSERVATION TO Acme PROD: READY, BUT HE CAN'T FINISH IT AS IT STANDS.",
            kind="data", risk="low", ask="Tobin's DELTA draft: copy anyway, skip, or build DELTA review?", id=300)
tick(free={"main": 3}, waiting={})
rows = {r["need"]: r for r in opq_act.triage(con)}
check("triage: the 8 open needs", sorted(rows), [298, 300, 320, 325, 334, 892, 893, 894])
check("triage 892 (#274 prod): mine, from the brief", (rows[892]["verdict"], rows[892]["covering"]["source"]), ("mine", "brief"))
check("… with his words quoted", "Varys approves prod on his answers" in rows[892]["covering"]["words"], True)
check("triage 893 (#331 data fix for Lee): mine, from OPERATOR.md's NR exception", (rows[893]["verdict"], rows[893]["covering"]["source"]), ("mine", "standing-rule"))
check("… with its date", rows[893]["covering"]["said_at"], "11 Nov")
check("triage 894 (reply to Lee): mine, its own card says so", (rows[894]["verdict"], rows[894]["covering"]["source"]), ("mine", "need"))
for n in (320, 334, 300, 298, 325):
    check(f"triage {n}: his", rows[n]["verdict"], "his")
got = keys()
check("the heartbeat names exactly the three covered (e), first", [k for k in got if k.startswith("e:")], [f"e:{892}", f"e:{893}", f"e:{894}"])
check("… the covered ones are not also in the (a) list", [k for k in got if k.startswith("a:")], [])
check("… and nothing of the operator's five", [k for k in got if k[2:] in ("298", "300", "320", "325", "334")], [])

# off-hours AND on-hours, idle queue or busy: the line comes at once (Saturday 14:00 and 03:00; no free slot, none running)
for hour, label in ((14, "on-hours"), (3, "off-hours")):
    CLOCK[0] = time.mktime((2026, 11, 28, hour, 0, 0, 0, 0, -1))
    con.execute("DELETE FROM kv WHERE k LIKE 'act:%' OR k='heartbeat_act_at'")
    tick(free={"main": 0} if hour == 3 else {"main": 2})
    wrote(3600)
    qd.deliver_act(con, gf(), BASE)
    got = lines()
    check(f"{label}: ONE act line", len(got), 1)
    line = (got or [""])[0]
    check(f"{label}: it says covered ×3, with his words, first", (line.count("COVERED, approve"), "Varys approves prod on his answers" in line, "for you to act on: need 892" in line), (3, True, True))
    check(f"{label}: it names 892, 893 and 894 and tells Varys to approve, not leave it", (all(f"need {i}" in line for i in (892, 893, 894)), "don't leave it for the operator" in line), (True, True))
    check(f"{label}: and not the operator's five", any(f"need {i} " in line for i in (298, 300, 320, 325, 334)), False)
CLOCK[0] = time.mktime((2026, 11, 28, 14, 0, 0, 0, 0, -1))
# named again after 30 minutes if still open (not 3 hours)
CLOCK[0] = time.mktime((2026, 11, 28, 3, 20, 0, 0, 0, -1))
check("still open 20 min later: not named again yet", [i["key"] for i in opq_act.fresh(con, opq_act.signals(con, BASE, qd.LAST_TICK)) if i["kind"] == "e"], [])
CLOCK[0] += 15 * 60
check("… 35 min later: named again", len([i for i in opq_act.fresh(con, opq_act.signals(con, BASE, qd.LAST_TICK)) if i["kind"] == "e"]), 3)
CLOCK[0] = time.mktime((2026, 11, 28, 14, 0, 0, 0, 0, -1))

# the dashboard's card carries the words
v = opq.needs_view(con)
cards = [c for r in v["rows"] for c in r.get("cards") or []]
check("the card of need 892 carries 'covered_by' only when set (not auto-found): none yet", [c["id"] for c in cards if c.get("covered_by")], [])

# ── q need N --covered: Varys (or a worker) records the words on a need that exists ───────────────────────
Q = str(HERE / "q")
def q(*args, role=None):
    env = {**os.environ}
    if role:
        env["OPQ_ROLE"] = role
    return subprocess.run([sys.executable, Q, *args], capture_output=True, text=True, env=env)
r = q("need", "320", "--covered", "Your yes 13 Nov: ship it to prod", "--covered-source", "note", "--covered-at", "13 Nov")
check("q need 320 --covered records it", (r.returncode, "covered by his words" in r.stdout), (0, True))
con2 = opq.db()
rec = opq_act.covered_by(con2.execute("SELECT * FROM needs WHERE id=320").fetchone())
check("… {words, said_at, source}", (rec["words"], rec["said_at"], rec["source"]), ("Your yes 13 Nov: ship it to prod", "13 Nov", "note"))
check("… the triage now says mine (explicit words)", {r["need"]: r["verdict"] for r in opq_act.triage(con)}[320], "mine")
check("… and the dashboard card carries covered_by",
      [c["covered_by"]["words"] for r2 in opq.needs_view(con)["rows"] for c in r2.get("cards") or [] if c["id"] == 320], ["Your yes 13 Nov: ship it to prod"])
r = q("needs", "--triage")
check("q needs --triage prints verdicts and the quote", (r.returncode, "need 892" in r.stdout, "MINE" in r.stdout and "HIS" in r.stdout, "Varys approves prod" in r.stdout), (0, True, True, True))
check("… and a count line", "mine to approve" in r.stdout, True)
r = q("need", "320", "--covered", "-")
check("q need 320 --covered - : the words don't fit, it stays his", {r["need"]: r["verdict"] for r in opq_act.triage(con)}[320], "his")
r = q("need", "99999", "--covered", "x")
check("--covered on a need that doesn't exist is refused", r.returncode != 0, True)

# a worker's brief pre-approves its step: it parks the step as covered, with the quote
tw = task("Ship the thing", status="running", brief="The operator 30 Nov: 'ship it to prod yourself'. Varys approves prod.")
r = q("need", str(tw), "Merge the PR to production; the site redeploys once.", "--ask", "Merge PR 12 to production", "--risk", "low", "--category", "production",
      "--touches", "the prod site", "--yes", "merges PR 12", "--undo", "revert the merge",
      "--covered", "Varys approves prod", "--covered-source", "brief", role="worker")
check("a worker records a covered step in one call", (r.returncode, "recorded" in r.stdout), (0, True))
wn = con.execute("SELECT * FROM needs WHERE task_id=?", (tw,)).fetchone()
check("… the card holds the quote and its source", (opq_act.covered_by(wn) or {}).get("source"), "brief")
r = q("need", str(tw), "x y", "--ask", "z", "--risk", "low", "--covered", "", role="worker")
check("--covered with no words is refused", r.returncode != 0, True)
check("the worker's step shows as covered in the heartbeat", f"e:{wn['id']}" in keys(), True)

# ── what is never covered ────────────────────────────────────────────────────────────────────────────────────
con.execute("DELETE FROM needs WHERE task_id=?", (tw,))
tp = task("Pay the vendor", brief="Varys approves everything on this task.")
n_pay = need(tp, "payment", "Pay the invoice", kind="payment", risk="low", ask="Pay the invoice")
n_cred = need(tp, "credential", "Use the deploy key", kind="credential", risk="low", ask="Use the deploy key")
n_pub = need(tp, "production", "Make the repo public: go-public merge", kind="production", risk="low", ask="Go public")
n_read = need(tp, "send", "Read the copy before we send", kind="send", risk="low", ask="Read the message copy")
tn = task("No", brief="Varys may not approve any send on this task.")
n_not = need(tn, "send", "send the apology", kind="send", risk="low", ask="Send the apology")
tm = task("My own", hands="mine", brief="Varys approves everything.")
n_my = need(tm, "production", "ship it", kind="production", risk="low", ask="ship")
r2 = {r["need"]: r for r in opq_act.triage(con)}
check("money, a credential, going public, a read: never mine, whatever the brief says",
      [r2[i]["verdict"] for i in (n_pay, n_cred, n_pub, n_read)], ["his"] * 4)
check("'may not approve' is no cover", r2[n_not]["verdict"], "his")
check("the operator's own task is never covered", r2[n_my]["verdict"], "his")
try:
    opq_act.set_covered(con, n_pay, "x")
except Exception:
    pass
r = q("need", str(n_pay), "--covered", "pay it")
check("q need --covered on a payment is refused", r.returncode != 0, True)
con.execute("DELETE FROM needs WHERE task_id IN (?,?)", (tp, tm))

# scope: a brief that covers 'prod' does not cover a send
ts = task("Ship and tell", brief="Varys approves prod for this one.")
n_prod = need(ts, "production", "merge to prod", kind="production", risk="low", ask="Merge to prod")
n_tell = need(ts, "send", "Tell the team in Slack it shipped", kind="send", risk="low", ask="Post the update")
r2 = {r["need"]: r for r in opq_act.triage(con)}
check("a prod-only cover: the prod step is mine; the send is unclear, so is the prod one (q approve takes both)",
      (r2[n_tell]["verdict"], r2[n_prod]["verdict"]), ("unclear", "unclear"))
check("… why says the other step isn't covered", "not covered" in r2[n_prod]["why"], True)
con.execute("DELETE FROM needs WHERE task_id=?", (ts,))
# a wide step, or one that waits on someone, is unclear, not mine (unless the words are set on that very step)
tx = task("Wide", brief="Varys approves prod.")
n_wide2 = need(tx, "production", "merge to prod", kind="production", risk="wide", ask="Merge to prod")
n_after2 = need(tx, "production", "merge to prod later", kind="production", risk="low", ask="Merge later", card=json.dumps({"after": "the CI run"}))
r2 = {r["need"]: r for r in opq_act.triage(con)}
check("wide / waiting on someone: unclear", (r2[n_wide2]["verdict"], r2[n_after2]["verdict"]), ("unclear", "unclear"))
con.execute("DELETE FROM needs WHERE task_id=?", (tx,))

# words about another task, or about approving a plan, are no cover (seen on the real queue 1 Dec)
t_other = task("Dashboard", brief="Aim for LIVE by morning: for #299 his 14:30 'put this online' covers creating the service (Varys approves); "
               "Off-hours tonight, plan first (Varys approves the plan on the off-hours rule), then build.")
n_oth = need(t_other, "production", "Deploy the tab to the live dashboard", kind="production", risk="low", ask="Deploy the tab to the live dashboard")
n_dec = need(t274, "production", "Copy the observation to prod or skip it", kind="production", risk="low", ask="Copy the draft to prod, skip, or build the review?")
r2 = {r["need"]: r for r in opq_act.triage(con)}
check("a sentence about another task (#299), or approving the plan, covers nothing here", r2[n_oth]["verdict"], "his")
check("an ask that offers options is a decision: his, though the brief covers prod", r2[n_dec]["verdict"], "his")

# a scoped exception for one task doesn't reach another (#38 / Jules)
t38 = task("Review docs", brief="Docs for Jules")
t39 = task("Other Jules thing", brief="Something for Jules too")
n38 = need(t38, "send", "Reply to Jules in the thread", kind="send", risk="low", ask="Reply to Jules")
n39 = need(t39, "send", "Reply to Jules in the thread", kind="send", risk="low", ask="Reply to Jules")
r2 = {r["need"]: r for r in opq_act.triage(con)}
# t38/t39 got ids by autoincrement; only a task numbered 38 matches "#38"
check("a task-scoped exception doesn't reach another task that names the same person", (r2[n39]["verdict"] if t39 != 38 else "his"), "his")

# ── the line, the opposite way: nothing covered -> nothing typed; approved -> gone ──────────────────────────────
con.execute("DELETE FROM needs")
con.execute("DELETE FROM tasks")
con.execute("DELETE FROM kv WHERE k LIKE 'act:%' OR k='heartbeat_act_at'")
tick()
wrote(3600)
qd.deliver_act(con, gf(), BASE)
check("nothing open: nothing typed", lines(), [])
for r in (opq_act.triage(con),):
    check("triage of nothing", r, [])
r = q("needs", "--triage")
check("q needs --triage with none open says so", "no open needs" in r.stdout, True)

print("test_covered_needs:", "ok" if not fails else f"{fails} failed")
sys.exit(1 if fails else 0)
