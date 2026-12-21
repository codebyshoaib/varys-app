#!/usr/bin/env python3
"""A task's timeline (the work-log principle): one short line per step, oldest first, each detail one
click away. The queue's own steps (asked, planned, approved, parked, answered, done) become lines by
themselves; planners and workers write theirs with `q step`, capped like /work-log (title 6 words, why 12,
link label 3, premise 35) so a line can't sprawl. Old progress notes, written for Varys, are cut to a
line. Plumbing (dashboard clicks, run-now flags, settings, retries) is hidden or folded into one line.
Against a throwaway queue. Run: tests/sandbox.sh python3 tests/test_timeline.py"""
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
from pathlib import Path

T = Path(tempfile.mkdtemp())
os.environ.update(OPQ_DB=f"{T}/q.db", OPQ_STATE=f"{T}/state", OPQ_CONFIG=f"{T}/config", OPQ_DATA=str(T), OPQ_NO_KICK="1")
os.environ.pop("OPQ_ROLE", None); os.environ.pop("OPQ_TASK", None)
Path(f"{T}/config").write_text(f"ACCOUNTS=main={T}/main,second={T}/second\nGODFATHER_ACCOUNT=main\n")
HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
import opq  # noqa: E402

fails = 0


def check(name, ok, got=None):
    global fails
    if not ok:
        fails += 1
        print(f"FAIL {name}" + (f": got {got!r}" if got is not None else ""))


def q(*args, task=None, role="worker"):
    env = dict(os.environ)
    if task:
        env.update(OPQ_TASK=str(task), OPQ_ROLE=role)
    return subprocess.run([sys.executable, str(HERE / "q"), *args], env=env, capture_output=True, text=True)


NOW = time.time()
con = opq.db()
for tid, title in ((1, "Report Layout Improvement"), (2, "Worker steps"), (3, "No plan yet"), (4, "Finished one")):
    con.execute("INSERT INTO tasks(id, title, body, status, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                (tid, title, f"{title} REQUEST-BODY: the operator's long request, " + "word " * 80, "inbox", NOW - 9000, NOW - 9000))
con.commit()

# ── q step / q premise: the worker's own lines, capped ─────────────────────────────────────────
r = q("step", "Opened the fix PR", "--why", "to sandbox, tests green", "--doc", "https://github.com/o/r/pull/42", task=2)
check("q step takes a short line with a why and a link", r.returncode == 0, r.stderr)
e = con.execute("SELECT * FROM events WHERE task_id=2 AND kind='step'").fetchone()
d = json.loads(e["text"]) if e else {}
check("it's recorded as a step with its words", d.get("title") == "Opened the fix PR" and d.get("why") == "to sandbox, tests green", d)
check("a GitHub PR link is labelled PR #n", d.get("doc") == {"label": "PR #42", "url": "https://github.com/o/r/pull/42"}, d.get("doc"))
check("the actor is the worker", e and e["actor"] == "worker#2", e and e["actor"])
t2 = opq.get_task(con, 2)
check("the card's latest line is the step", t2["progress"] == "Opened the fix PR — to sandbox, tests green" and t2["progress_at"], t2["progress"])

def refused(name, *args, word=None):
    before = con.execute("SELECT count(*) FROM events WHERE task_id=2").fetchone()[0]
    r = q(*args, task=2)
    after = con.execute("SELECT count(*) FROM events WHERE task_id=2").fetchone()[0]
    check(f"{name}: refused", r.returncode != 0 and before == after, (r.returncode, r.stdout, r.stderr))
    if word:
        check(f"{name}: says why", word in (r.stderr + r.stdout), r.stderr + r.stdout)

refused("a 7-word title", "step", "Opened the pull request for the fix", word="6")
refused("a 13-word why", "step", "Opened the fix PR", "--why", " ".join(["w"] * 13), word="12")
refused("a 4-word link label", "step", "Wrote the doc", "--doc", "https://x.org/a", "--label", "the long doc label", word="3")
refused("a link that isn't a web address", "step", "Wrote the doc", "--doc", "outputs/doc.md", word="http")
refused("no title", "step", word="title")

r = q("step", "Wrote the test sheet", "--doc", "https://claude.ai/artifact/AbC123", task=2)
d = json.loads(con.execute("SELECT text FROM events WHERE task_id=2 AND kind='step' ORDER BY id DESC").fetchone()[0])
check("a claude.ai artifact is labelled Doc", r.returncode == 0 and d.get("doc", {}).get("label") == "Doc", (r.stderr, d))
r = q("step", "Shared the sheet", "--doc", "https://docs.google.com/spreadsheets/d/x", "--label", "Test sheet", task=2)
d = json.loads(con.execute("SELECT text FROM events WHERE task_id=2 AND kind='step' ORDER BY id DESC").fetchone()[0])
check("a label given is kept", r.returncode == 0 and d.get("doc", {}).get("label") == "Test sheet", (r.stderr, d))
check("q step works with the task number too", q("step", "2", "Checked the deploy").returncode == 0)

r = q("premise", " ".join(["w"] * 36), task=2, role="planner")
check("a 36-word premise is refused", r.returncode != 0 and "35" in r.stderr + r.stdout, (r.stdout, r.stderr))
check("a premise is taken", q("premise", "Sam's ask: reports follow the template. Three changes on sandbox; you test first.", task=2, role="planner").returncode == 0)
q("premise", "PREMISE-2: the later one wins.", task=2, role="planner")
tl = opq.task_timeline(con, 2)
check("the latest premise is shown", tl["premise"] == "PREMISE-2: the later one wins.", tl["premise"])
check("steps keep their words and links", [x["title"] for x in tl["entries"] if x["who"] == "work"][:3] == ["Opened the fix PR", "Wrote the test sheet", "Shared the sheet"],
      [x["title"] for x in tl["entries"]])
check("Made lists every link, in order", [m["label"] for m in tl["made"]] == ["PR #42", "Doc", "Test sheet"], tl["made"])

# ── the queue's own steps, from a #9-like history ────────────────────────────────────────────────
def ev(mins_ago, kind, actor, text="", tid=1):
    con.execute("INSERT INTO events(task_id, at, kind, actor, text) VALUES (?,?,?,?,?)", (tid, NOW - mins_ago * 60, kind, actor, text))

KEY = "sk-or-v1-0123456789abcdef0123456789abcdef"
H = [
    (600, "added", "operator", "Report Layout Improvement Read the last Slack message Sam sent"),
    (600, "triaged", "chief", "fire/review/M"),
    (599, "planner-started", "dispatcher", "p1-report on main (opus)"),
    (598, "progress", "planner#1", "starting · reading Sam's Slack message + bead bd-x1y2z3"),
    (590, "planned", "planner#1", "What: first plan, three phases."),
    (585, "revise", "operator", "It looks good for the most part. Just want to make it a little smaller for the first pass."),
    (585, "dashboard", "operator", "revise: It looks good"),
    (585, "now", "operator", ""),
    (584, "planner-started", "dispatcher", "p1-report on main (opus)"),
    (580, "note", "operator", "operator scope (via Varys): 3 phases only"),
    (575, "planned", "planner#1", "What: smaller plan."),
    (570, "planned", "planner#1", "What: v4 with the sandbox stop."),
    (569, "approved-plan", "operator", ""),
    (569, "just-do-it", "operator", ""),
    (568, "launch-failed", "dispatcher", "command too long"),
    (565, "launch-failed", "dispatcher", "command too long"),
    (562, "launch-failed", "dispatcher", "command too long"),
    (561, "set", "godfather", "brief=…, status=ready"),
    (560, "note", "godfather", "godfather: launch failed 3x; saved the brief to a file"),
    (560, "worker-started", "dispatcher", "q1-report on main (opus)"),
    (559, "set", "worker#1", "bead=bd-x1y2z3"),
    (540, "need", "worker#1", "operator-only: operator-only: Phase 1 replay needs a working LLM key. Every key in .env returns 401 so far today"),
    (530, "progress", "worker#1", f"P1+P2 merged to sandbox · P3 PR #1234 open, CI running OPENROUTER_API_KEY={KEY} · next: merge P3, verify deploy"),
    (520, "need", "worker#1", "production: Merge Phase 3 to PARTNER SANDBOX (not main): gh pr merge 1234"),
    (519, "parked", "worker#1", "done except 3 operator-only step(s)"),
    (500, "answered", "godfather", "The operator chose option (a): OpenRouter. Run the Phase 1 replay with a current key."),
    (499, "answered", "godfather", "The operator says the OpenRouter key is on Railway."),
    (499, "launch-failed", "dispatcher", "rc-new: 'q1-report' is still running (pid 1). Close it first (rc-close); a second copy would split the conversation."),
    (496, "approved", "operator", "3 step(s)"),
    (495, "worker-resumed", "dispatcher", "q1-report on main (opus)"),
    (480, "nudged", "dispatcher", "idle 17m"),
    (470, "progress", "worker#1", "operator doc ready: what changed + what to test · https://claude.ai/artifact/FakeDocId0000000000000"),
    (460, "weird-kind", "dispatcher", "something new the queue started writing"),
    (455, "requeued", "dispatcher", "worker session ended without reporting"),
    (450, "step", "worker#1", json.dumps({"title": "Checked sandbox holds P1-P3", "why": "all three live"})),
    (449, "progress", "worker#1", "HIDDEN-PROGRESS: written after the first step line, for Varys"),
    (440, "answered", "operator", "Ship it after Sam's OK"),
]
for row in H:
    ev(*row)
con.execute("UPDATE tasks SET status='running', plan_summary='What: Sam''s 3 Nov ask, built in 3 phases in partner-app only. P1: notes follow the template.' WHERE id=1")
con.commit()

tl = opq.task_timeline(con, 1)
E = tl["entries"]
titles = [x["title"] for x in E]
blob = json.dumps(tl)
check("plumbing is hidden: no dashboard, run-now, settings, planner starts, resumes, nudges, triage",
      not any(k in blob for k in ("revise: It looks", "bead=bd-x1y2z3", "p1-report on main", "idle 17m", "fire/review/M", "brief=")), titles)
check("it opens with your ask", E[0]["who"] == "you" and E[0]["title"] == "You asked for this", E[0])
plans = [x for x in E if x["title"] in ("Wrote the plan", "Revised the plan")]
check("plans: written once, then revised, with the version", [(x["title"], x.get("why")) for x in plans] ==
      [("Wrote the plan", ""), ("Revised the plan", "version 2"), ("Revised the plan", "version 3")], [(x["title"], x.get("why")) for x in plans])
check("only the latest plan links to the plan", [bool(x.get("doc")) for x in plans] == [False, False, True] and plans[-1]["doc"].get("target") == "plan",
      [x.get("doc") for x in plans])
rv = next((x for x in E if x["title"] == "You asked for changes"), {})
check("your changes, in your words, cut to 12 words", rv.get("who") == "you" and rv.get("why", "").startswith("“It looks good") and len(rv["why"].split()) <= 13,
      rv)
check("your note shows as yours", any(x["who"] == "you" and x["title"] == "Your note" and "3 phases only" in x["why"] for x in E), titles)
check("you approved the plan", "You approved the plan" in titles, titles)
fails3 = [x for x in E if x["title"].startswith("Couldn't start")]
check("3 failed launches in a row are one line", len(fails3) == 2 and fails3[0]["title"] == "Couldn't start (3 tries)" and fails3[0]["who"] == "queue", fails3)
check("… that says why in plain words", "too long" in fails3[0]["why"] and "still open" in fails3[1]["why"], [x["why"] for x in fails3])
check("Varys's own note is a queue line", any(x["who"] == "queue" and x["title"] == "Varys's note" for x in E), titles)
check("work starting is a line", "Started work" in titles, titles)
needs = [x for x in E if x["title"].startswith("Needs")]
check("a step only you can do", needs and needs[0]["title"] == "Needs you" and needs[0]["why"].startswith("Phase 1 replay needs"), needs[:1])
check("… its kind isn't repeated, and it's cut to 12 words", needs and "operator-only" not in needs[0]["why"] and len(needs[0]["why"].split()) <= 13, needs[:1])
check("a production step asks for your OK", len(needs) == 2 and needs[1]["title"] == "Needs your OK: production", needs)
old = next((x for x in E if x["title"].startswith("P1+P2")), {})
check("a planner's old notes are left out: its plan holds that detail", not any(x["title"].startswith("Starting") for x in E), titles)
check("an old progress note becomes a line: what's done, then the detail", old.get("title") == "P1+P2 merged to sandbox" and old.get("why", "").startswith("P3 PR #1234 open"), old)
check("… without its 'next:' part", "next:" not in json.dumps(old) or "next:" in old.get("full", ""), old)
check("… with the whole note kept for a hover", "merge P3" in old.get("full", ""), old.get("full"))
check("secrets are masked everywhere in the timeline", KEY not in blob and "sk-or-v1-0123" not in blob)
pk = next((x for x in E if x["title"] == "Stopped, waiting on you"), {})
check("a park is a line that says how many steps wait", pk.get("why") == "3 steps need you", pk)
ga = next((x for x in E if x["title"] == "Varys answered"), {})
check("Varys's answer, in your terms", ga.get("who") == "you" and ga.get("why") == "You chose option (a): OpenRouter.", ga)
check("your own answer", any(x["title"] == "You answered" and x["why"] == "Ship it after Sam's OK" for x in E), titles)
check("you approved n steps", "You approved 3 steps" in titles, titles)
doc = next((x for x in E if x["title"].startswith("Operator doc ready")), {})
check("a link in an old note becomes the line's link", doc.get("doc") == {"label": "Doc", "url": "https://claude.ai/artifact/FakeDocId0000000000000"} and "https://" not in doc.get("title", "") + doc.get("why", ""), doc)
check("… and is listed under Made", [m["url"] for m in tl["made"]] == ["https://claude.ai/artifact/FakeDocId0000000000000"], tl["made"])
check("a session that ended early is a queue line", any(x["who"] == "queue" and x["title"] == "Its session ended early" for x in E), titles)
check("an event kind nobody mapped still shows, as a queue line", any(x["who"] == "queue" and x["title"] == "weird-kind" for x in E), titles)
check("the worker's step line is there", "Checked sandbox holds P1-P3" in titles, titles)
check("progress notes after its first step line are left to Varys", "HIDDEN-PROGRESS" not in blob)
check("oldest first", [x["at"] for x in E] == sorted(x["at"] for x in E))
check("a running task's latest work line is now", [x["title"] for x in E if x.get("state") == "now"] == ["Checked sandbox holds P1-P3"], [(x["title"], x.get("state")) for x in E])
check("every line is short: titles ≤ 70 characters, reasons ≤ 120", all(len(x["title"]) <= 70 and len(x.get("why", "")) <= 120 for x in E),
      [x for x in E if len(x["title"]) > 70 or len(x.get("why", "")) > 120][:2])
check("about one line per real step (23 here from 38 events)", len(E) == 23, [(x["title"]) for x in E])
check("no premise written: the plan summary's first sentence stands in", tl["premise"] == "Sam's 3 Nov ask, built in 3 phases in partner-app only.", tl["premise"])

ev(10, "added", "operator", "x", tid=3)
con.commit()
tl3 = opq.task_timeline(con, 3)
check("no premise, no plan: the request, cut to 35 words", tl3["premise"].startswith("No plan yet REQUEST-BODY") and len(tl3["premise"].split()) <= 36, tl3["premise"])
check("a task not running has no now line", not any(x.get("state") == "now" for x in tl3["entries"]))

con.execute("INSERT INTO tasks(id, title, body, status, plan_summary, created_at, updated_at) VALUES (5, 'Planning one', 'body', 'planning', 'v4 of the approved plan; the only change is the stop.', ?, ?)", (NOW, NOW))
ev(40, "planner-started", "dispatcher", "p5 on main", tid=5)
ev(39, "progress", "planner#5", "OLD-PLANNER-NOTE · reading", tid=5)
ev(30, "planned", "planner#5", "What: REAL-WHAT premise. More.", tid=5)
ev(20, "planned", "planner#5", "v4 of the approved plan; the only change is the stop.", tid=5)
ev(12, "revise", "operator", "smaller", tid=5)
ev(11, "planner-started", "dispatcher", "p5 on main", tid=5)
ev(10, "progress", "planner#5", "re-reading the code · next: cut it down", tid=5)
con.commit()
tl5 = opq.task_timeline(con, 5)
check("the premise is the plan's What, even when the latest summary isn't", tl5["premise"] == "REAL-WHAT premise.", tl5["premise"])
check("a planner at work shows its latest note as now", [(x["title"], x.get("state")) for x in tl5["entries"] if x["who"] == "work"][-1] == ("Re-reading the code", "now"),
      [(x["title"], x.get("state")) for x in tl5["entries"]])
check("… but not its earlier ones", not any("OLD-PLANNER-NOTE" in x["title"] for x in tl5["entries"]), [x["title"] for x in tl5["entries"]])
check("an answer starts with a capital", all(x["why"][:1] == x["why"][:1].upper() for x in E if x["title"].endswith("answered")), [x["why"] for x in E if x["title"].endswith("answered")])

ev(30, "worker-started", "dispatcher", "q4 on main", tid=4)
ev(5, "done", "worker#4", "DONE. The fix is live on staging; checked with a replay.\nMore detail.", tid=4)
con.execute("UPDATE tasks SET status='done', report='DONE. The fix is live on staging; checked with a replay.' WHERE id=4")
con.commit()
last = opq.task_timeline(con, 4)["entries"][-1]
check("a done task ends with Finished, linking the report", last["title"] == "Finished" and last.get("doc", {}).get("target") == "report"
      and last["why"].startswith("DONE. The fix is live on staging"), last)

con.execute("INSERT INTO tasks(id, title, body, status, park_reason, created_at, updated_at) VALUES (6, 'Parked one', 'b', 'parked', 'Which branch?', ?, ?)", (NOW, NOW))
ev(30, "parked", "worker#6", "An earlier stop", tid=6)
ev(20, "answered", "operator", "main", tid=6)
ev(10, "parked", "worker#6", "Which branch?", tid=6)
con.commit()
e6 = [x["title"] for x in opq.task_timeline(con, 6)["entries"]]
check("a parked task's latest stop isn't repeated (its window ends with where it stopped)", e6 == ["Stopped, waiting on you", "You answered"], e6)

check("a step reads as words in event lists (the feed, the last-event line, q log)",
      opq.event_text({"kind": "step", "text": json.dumps({"title": "Opened the PR", "why": "tests green", "doc": {"label": "PR #4", "url": "https://x"}})}) == "Opened the PR — tests green (PR #4)"
      and opq.event_text({"kind": "progress", "text": f"key {KEY}"}) == "key " + opq.mask(KEY), None)
ui = (HERE / "godfather-ui").read_text()
check("the dashboard sends event text through it", "opq.event_text(" in ui)

# ── the briefs ask for these lines, in the operator's words ──────────────────────────────────────
wb, pb = (HERE / "worker-brief.md").read_text(), (HERE / "planner-brief.md").read_text()
check("the worker brief asks for q step lines, with the caps and links", "q step @@ID@@" in wb and "6 words" in wb and "12" in wb and "--doc" in wb, wb[:0])
check("… written for the operator", "for the operator" in next((l for l in wb.splitlines() if "q step" in l), ""))
check("… and no longer asks for q progress", "q progress" not in wb)
check("the planner brief asks for a premise and step lines", "q premise @@ID@@" in pb and "35 words" in pb and "q step @@ID@@" in pb and "q progress" not in pb)

print("timeline ok" if not fails else f"{fails} failure(s)")
sys.exit(1 if fails else 0)
