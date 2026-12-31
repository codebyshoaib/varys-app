#!/usr/bin/env python3
"""#43 Phase 1, the queue side: Needs you as one decision per task, finished work the operator hasn't seen,
and titles for the links in the chats. Against a throwaway queue (OPQ_NO_KICK: nothing is launched).

  Needs you: a step carries short fields (ask ≤10 words, kind, risk, touches, what yes does, a preview link,
  undo, replaces); 30 stacked steps show as at most one row per task; steps on dropped tasks and replaced
  steps close themselves; a run's own scratch cleanups are kept from the operator, one tap away; a task
  waiting on someone else's Slack message is "waiting on others", not a decision.
  Seen: tasks.seen_at is stamped only by the operator (q seen, the dashboard); a finished task stays new
  until then; Varys's own check (reviewed) doesn't count; work finished before the upgrade isn't new.
  Links: every http(s) address in a chat gets a kind and a short label; an artifact published in the same
  conversation is titled from that publish; a step's --doc label titles its link; nothing is fetched.

Run: tests/sandbox.sh python3 tests/test_needs_away_links.py"""
import os as _o, pwd as _pw, sys as _s  # #430 home guard: tests write fake logins under HOME, so never a real one
_h, _sb = _o.path.realpath(_o.environ.get("HOME") or "/nonexistent"), _o.path.realpath(_o.environ.get("SANDBOX") or "/nonexistent")
if not _o.environ.get("SANDBOX") or not (_h + "/").startswith(_sb + "/") or _h == _o.path.realpath(_pw.getpwuid(_o.getuid()).pw_dir):
    raise SystemExit("REFUSING to run %s: it writes fake logins under HOME (%s). Run it in a sandbox: tests/sandbox.sh python3 %s (or tests/run-unit.sh <name>)" % (_s.argv[0], _h, _s.argv[0]))
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path

T = Path(tempfile.mkdtemp())
os.environ.update(OPQ_DB=f"{T}/q.db", OPQ_STATE=f"{T}/state", OPQ_CONFIG=f"{T}/config", OPQ_DATA=str(T), OPQ_NO_KICK="1")
for k in ("OPQ_ROLE", "OPQ_TASK", "OPQ_SESSION", "OPQ_UNATTENDED"):
    os.environ.pop(k, None)
# PRESET=engineer: today's (technical) words; #59's other levels are tested in test_personalise.py
Path(f"{T}/config").write_text(f"ACCOUNTS=main={T}/main,second={T}/second\nGODFATHER_ACCOUNT=main\nPRESET=engineer\nDONE_APPROVAL=off\n")
HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
import opq  # noqa: E402

fails = 0


def check(name, ok, got=None):
    global fails
    if not ok:
        fails += 1
        print(f"FAIL {name}" + (f": got {got!r}" if got is not None else ""))


def q(*args, env=None, ok=True):
    e = {**os.environ, **(env or {})}
    r = subprocess.run([sys.executable, str(HERE / "q"), *args], capture_output=True, text=True, env=e)
    if ok and r.returncode != 0:
        print(f"FAIL q {' '.join(args)}: {r.stderr.strip() or r.stdout.strip()}")
        globals()["fails"] += 1
    return r


def worker(tid):
    return {"OPQ_ROLE": "worker", "OPQ_TASK": str(tid), "OPQ_SESSION": f"q{tid}-x"}


NOW = time.time()
GF = {"OPQ_ROLE": "godfather", "OPQ_SESSION": "godfather"}

# ── the upgrade: work finished before it is not "new" ─────────────────────────────────────────
# an older queue.db: tasks without seen_at, needs without the short fields
old = sqlite3.connect(f"{T}/q.db")
old.executescript(opq.SCHEMA)
old.execute("INSERT INTO tasks(id, title, status, created_at, updated_at, finished_at, reviewed) VALUES (1, 'old finished', 'done', ?, ?, ?, 1)",
            (NOW - 9000, NOW - 8000, NOW - 8000))
old.execute("INSERT INTO tasks(id, title, status, created_at, updated_at) VALUES (2, 'old dropped', 'dropped', ?, ?)", (NOW - 9000, NOW - 8000))
old.execute("INSERT INTO needs(task_id, session, category, action, created_at) VALUES (2, 'q2', 'production', 'git push origin main', ?)", (NOW - 8500,))
old.commit()
old.close()
con = opq.db()
cols = {r["name"] for r in con.execute("PRAGMA table_info(needs)")}
check("needs gain the short fields", {"ask", "kind", "risk", "touches", "yes_does", "preview", "undo", "replaces"} <= cols, sorted(cols))
check("tasks gain seen_at", "seen_at" in {r["name"] for r in con.execute("PRAGMA table_info(tasks)")})
check("work finished before the upgrade counts as seen", con.execute("SELECT seen_at FROM tasks WHERE id=1").fetchone()[0] is not None)
check("… so nothing is new", opq.away_view(con)["items"] == [], opq.away_view(con)["items"])

# ── q need: the short fields, checked ─────────────────────────────────────────────────────────
r = q("add", "Books and lesson plans", "--go")
tid = 3
r = q("need", str(tid), "git push origin main for the books sync; the developer's PR goes first; commands below",
      "--category", "production", "--ask", "this ask is far too long to read in a second, more than ten words",
      env=worker(tid), ok=False)
check("an ask over 10 words is refused", r.returncode != 0 and "10" in (r.stderr + r.stdout), r.stderr)
r = q("need", str(tid), "--category", "production", "--risk", "huge", "push it", env=worker(tid), ok=False)
check("an unknown risk word is refused", r.returncode != 0 and "risk" in (r.stderr + r.stdout).lower(), r.stderr)
r = q("need", str(tid), "--category", "production", "--preview", "javascript:alert(1)", "push it", env=worker(tid), ok=False)
check("a preview must be a web address", r.returncode != 0 and "preview" in (r.stderr + r.stdout).lower() and "unrecognized" not in r.stderr, r.stderr)
r = q("need", str(tid), "--category", "production", "--no-such-option", "push it", env=worker(tid), ok=False)
check("an unknown option is still refused", r.returncode != 0 and "unrecognized arguments" in r.stderr, r.stderr)
q("need", str(tid), "STEP 3: merge the books sync into staging; 412 rows; commands: git merge …", "--category", "production",
  "--ask", "Books sync: staging, then main", "--risk", "contained", "--touches", "the books table on staging",
  "--yes", "merges to staging now; main after the check", "--preview", "https://claude.ai/artifact/AbCdEf123",
  "--undo", "revert PR is ready", env=worker(tid))
n1 = con.execute("SELECT * FROM needs WHERE task_id=? ORDER BY id DESC", (tid,)).fetchone()
check("the fields are kept", (n1["ask"], opq.need_kind(n1), n1["risk"], n1["touches"], n1["undo"]) ==
      ("Books sync: staging, then main", "production", "contained", "the books table on staging", "revert PR is ready"), dict(n1))
q("need", str(tid), "STEP 4 (replaces the last): the same for main", "--category", "production", "--ask", "Books sync: main too",
  "--touches", "the books table on main", "--yes", "merges to main", "--undo", "revert PR is ready",
  "--risk", "wide", "--replaces", str(n1["id"]), env=worker(tid))
check("--replaces closes the older step", con.execute("SELECT status FROM needs WHERE id=?", (n1["id"],)).fetchone()[0] == "replaced")
r = q("need", str(tid), "--replaces", "99999", "x", env=worker(tid), ok=False)
check("--replaces must name an open step of the same task", r.returncode != 0, r.stdout)
q("done", str(tid), "--outcome", "Done except the push.", "--report", "Done except the push.", env=worker(tid))

# ── 30 stacked steps → at most one row per task ───────────────────────────────────────────────
# the 5 Nov peak, rewritten: 6 tasks waiting on the operator, 10 steps on dropped tasks, 6 scratch cleanups,
# 2 older versions, plus a plan, a question, a send, a to-do, a Slack wait and a loose need
def add(title, *flags):
    q("add", title, *flags)
    return con.execute("SELECT max(id) FROM tasks").fetchone()[0]


FILL = {"production": ["--touches", "the app's users", "--yes", "it goes live", "--undo", "revert it"],  # #134: what each kind needs
        "send": ["--to", "the reviewer, Slack DM", "--draft", "the words to send"], "delete": ["--undo", "none: our scratch"]}


def need(t, text, cat="production", *extra):
    args = list(extra)
    if "--ask" not in args:
        args += ["--ask", " ".join(text.split()[:8])]
    if "--risk" not in args:
        args += ["--risk", "contained"]
    for i in range(0, len(FILL.get(cat, [])), 2):
        if FILL[cat][i] not in args:
            args += FILL[cat][i:i + 2]
    if cat == "delete" and "--what" not in args:
        args += ["--what", text.split()[-1]]
    q("need", str(t), text, "--category", cat, *args, env=worker(t))
    return con.execute("SELECT max(id) FROM needs").fetchone()[0]


lead = add("Team lead's Calendar + Review", "--go")
for i in range(5):
    need(lead, f"step {i}: merge PR {i} into staging", "production")
need(lead, "push main", "production", "--ask", "Calendar + Review: staging, then main", "--risk", "wide")
q("done", str(lead), "--outcome", "built; steps wait", "--report", "built; steps wait", env=worker(lead))
for d in range(2):  # 10 steps on two tasks that get dropped
    t = add(f"dropped task {d}", "--go")
    for i in range(5):
        need(t, f"deploy {d}.{i}")
    q("done", str(t), "--outcome", "x", "--report", "x", env=worker(t))
    q("drop", str(t), "superseded")
clean = add("tidy scratch", "--go")
for i in range(6):  # a run's own scratch cleanups
    need(clean, f"rm -rf {T}/work/{clean}/tmp{i}", "delete")
q("done", str(clean), "--outcome", "x", "--report", "x", env=worker(clean))
share = add("Share the review page", "--go")
need(share, "Slack DM the review page to the reviewer", "send", "--kind", "share", "--ask", "Share the review page with the reviewer", "--risk", "low")
q("done", str(share), "--outcome", "x", "--report", "x", env=worker(share))
send = add("Reply to the outside developer", "--go")
need(send, "Reply: the region column is in; your mock…", "send", "--ask", "Reply to the outside developer: mock fixed", "--risk", "low")
q("done", str(send), "--outcome", "x", "--report", "x", env=worker(send))
todo = add("Report example lines", "--go")
need(todo, "Ask the reviewer for 7 example lines", "operator-only", "--kind", "to-do", "--ask", "Ask the reviewer for 7 example lines", "--risk", "none")
q("done", str(todo), "--outcome", "x", "--report", "x", env=worker(todo))
ask = add("Which goes first", "--go")
q("park", str(ask), "The developer's PR or the books sync first? Long context follows …", "--ask", "The developer's PR first, or books first?",
  "--option", "The developer's PR first", "--option", "Books first", env=worker(ask))
need(ask, "push the books to staging once the order is settled", "production")
plan = add("Limit main merges to a mergers team")
con.execute("UPDATE tasks SET status='plan_ready', plan_summary='a team that may merge', size='M' WHERE id=?", (plan,))
wait = add("The reviewer's doc review", "--go")
q("park", str(wait), "Waiting for the reviewer's comments on the doc", "--ask", "Wait for the reviewer's comments?", "--open", env=worker(wait))
q("wake", str(wait), "--slack-from", "Rev Iewer", "--about", "the doc review")
con.execute("INSERT INTO needs(task_id, session, category, action, created_at) VALUES (NULL, 'varys', 'production', 'railway up --service bot', ?)", (NOW,))
opq.tidy_needs(con)
total = con.execute("SELECT count(*) FROM needs").fetchone()[0]
check("the test set has 30+ steps", total >= 30, total)
check("steps on dropped tasks close themselves",
      con.execute("SELECT count(*) FROM needs n JOIN tasks t ON t.id=n.task_id WHERE t.status='dropped' AND n.status='open'").fetchone()[0] == 0)
check("… marked why", con.execute("SELECT count(*) FROM needs WHERE status='closed'").fetchone()[0] >= 10)
v = opq.needs_view(con)
rows = v["rows"]
per_task = {}
for row in rows:
    if row.get("task"):
        per_task[row["task"]] = per_task.get(row["task"], 0) + 1
check("at most one row per task", all(n == 1 for n in per_task.values()), per_task)
check("one row for each waiting decision", set(per_task) == {tid, lead, share, send, todo, ask, plan}, sorted(per_task))
check("the loose need is its own row", any(r.get("need") and not r.get("task") for r in rows), rows)
row = {r["task"]: r for r in rows if r.get("task")}
check("a row's ask is its newest step's short ask", row[lead]["ask"] == "Calendar + Review: staging, then main", row[lead]["ask"])
check("… with how many more wait inside", any("6 steps" in m for m in row[lead]["meta"]), row[lead]["meta"])
check("a row's risk is the widest inside", row[lead]["risk"] == "wide", row[lead]["risk"])
check("a step without --ask gets a short one", all(len(r["ask"].split()) <= 11 for r in rows), [r["ask"] for r in rows])
check("kinds: question, plan, share, send, to-do", (row[ask]["kind"], row[plan]["kind"], row[share]["kind"], row[send]["kind"], row[todo]["kind"])
      == ("question", "plan", "share", "send", "to-do"), [row[x]["kind"] for x in (ask, plan, share, send, todo)])
check("a question is answered, a share shared, a send sent, a to-do done",
      (row[ask]["primary"]["label"], row[share]["primary"]["label"], row[send]["primary"]["label"], row[todo]["primary"]["label"])
      == ("Answer…", "Share", "Send", "Done"), [row[x]["primary"] for x in (ask, share, send, todo)])
check("a question's ask is its short ask", row[ask]["ask"] == "The developer's PR first, or books first?", row[ask]["ask"])
check("a question says the steps it blocks", row[ask]["meta"] == ["blocks 1 step inside"], row[ask]["meta"])
check("a question carries no risk", row[ask]["risk"] == "none", row[ask]["risk"])
check("the facts behind a tap", (row[tid]["touches"], row[tid]["yes_does"], row[tid]["undo"]) == (None, None, None) or row[tid]["ask"] == "Books sync: main too",
      row[tid])
check("the short fields reach the row", row[tid]["ask"] == "Books sync: main too" and row[tid]["risk"] == "wide", row[tid])
check("the scratch cleanups are kept from the operator", clean not in per_task and v["kept"]["cleanup"] == 6, v["kept"])
check("… as are the older versions and dropped tasks' steps", v["kept"]["replaced"] >= 1 and v["kept"]["dropped"] >= 10, v["kept"])
check("… one tap away, with their task", any(k.get("task") == clean for k in v["kept"]["items"]), v["kept"]["items"])
check("a Slack wait is waiting on others", [w["task"] for w in v["waiting"]] == [wait] and wait not in per_task, v["waiting"])
check("low-risk rows can be approved together", set(v["low_risk"]) == {share, send}, v["low_risk"])
out = q("needs").stdout
check("q needs names a loose need as need N [session]", "[varys]" in out, out[:800])
check("q needs prints one line per decision", out.count(f"#{lead} ") == 1 and "Kept from you" in out and "Waiting on others" in out, out[:600])

# a to-do the operator did isn't handed back to the worker to do
q("approve", str(todo), "done")
rp = con.execute("SELECT resume_prompt FROM tasks WHERE id=?", (todo,)).fetchone()[0]
check("approving a to-do tells the worker the operator did it", "did" in rp and "Do exactly those" not in rp, rp)

# ── seen: only the operator stamps it ─────────────────────────────────────────────────────────
fin = add("Migrate images to the CDN", "--go")
q("step", str(fin), "Opened the move PR", "--why", "on staging", "--doc", "https://github.com/example-org/web/pull/47", env=worker(fin))
q("done", str(fin), "--outcome", "2,400 images moved; old links redirect.", "--report", "2,400 images moved; old links redirect.\nMore detail.", "--live", "production", env=worker(fin))
fin2 = add("Fix flaky checkout test", "--go")
q("done", str(fin2), "--outcome", "A test clock was the cause.", "--report", "A test clock was the cause.", env=worker(fin2))
gone = add("superseded thing")
q("drop", str(gone), "superseded by #" + str(fin), env=GF)  # Varys dropped it: the operator hasn't seen that
a = opq.away_view(con)
ids = [i["id"] for i in a["items"]]
check("finished work is new until the operator sees it", ids[:2] == [fin2, fin] or set(ids) >= {fin, fin2}, ids)
it = next(i for i in a["items"] if i["id"] == fin)
check("… with its one-line outcome", it["outcome"].startswith("2,400 images moved"), it["outcome"])
check("… where it is live", it["live"] == "production", it["live"])
check("… and the links it made", any(l["url"].endswith("/pull/47") and l["label"] == "PR #47" for l in it["links"]), it["links"])
check("a dropped task is mentioned, not listed", gone in a["also"]["dropped"] and gone not in ids, a["also"])
check("the also line counts what waits in Needs you", a["also"]["plans"] == 1 and a["also"]["questions"] >= 1, a["also"])
q("ok", str(fin), env=GF)  # Varys's own check
check("Varys's check doesn't count as seen", fin in [i["id"] for i in opq.away_view(con)["items"]])
r = q("seen", str(fin), env=worker(fin), ok=False)
check("a worker can't mark anything seen", r.returncode != 0, r.stdout)
q("seen", str(fin))
check("q seen stamps that task", fin not in [i["id"] for i in opq.away_view(con)["items"]])
check("… and the others stay new", fin2 in [i["id"] for i in opq.away_view(con)["items"]])
q("redo", str(fin), "one more thing")
time.sleep(0.05)
con.execute("UPDATE tasks SET status='done', finished_at=? WHERE id=?", (time.time(), fin))
check("finishing again makes it new again", fin in [i["id"] for i in opq.away_view(con)["items"]])
q("seen", "--all")
check("q seen --all clears the panel", opq.away_view(con)["items"] == [] and opq.away_view(con)["also"]["dropped"] == [], opq.away_view(con))
check("… and says since when", opq.away_view(con)["seen_at"] is not None)
lst = q("seen").stdout
check("q seen alone lists what's new", "nothing new" in lst.lower(), lst)
# the tick's welcome-back line reads the same rows
fin3 = add("Dark mode for settings", "--go")
q("done", str(fin3), "--outcome", "Both themes done.", "--report", "Both themes done.", "--live", "branch", env=worker(fin3))
dig = opq.away_digest(con)
check("the welcome-back digest names what finished", f"#{fin3}" in dig and "branch" in dig, dig)

# ── links: kinds, labels, titles from what the queue already holds ───────────────────────────
K = {"https://claude.ai/artifact/FakeKx3pTq9wLmN2": ("artifact", "Artifact"),
     "https://claude.ai/code/artifact/Fake0b1c2d3e-aaaa-bbbb": ("artifact", "Artifact"),
     "https://github.com/example-org/web/pull/47": ("pr", "PR #47"),
     "https://github.com/example-org/web/issues/3": ("issue", "Issue #3"),
     "https://docs.google.com/document/d/abc/edit": ("google", "Google Doc"),
     "https://drive.google.com/file/d/xyz/view": ("google", "Drive file"),
     "https://example.com/films/demo.mp4": ("video", "Video"),
     "https://www.loom.com/share/abc": ("video", "Video"),
     "https://example.com/x?y=1": ("link", "example.com")}
for url, want in K.items():
    check(f"kind and label of {url}", (opq.link_kind(url), opq.link_label(url)) == want, (opq.link_kind(url), opq.link_label(url)))

# an artifact published in a conversation is titled from that publish: the title given, else the page's <title>
page = T / "page.html"
page.write_text("<!doctype html><html><head><title>CDN move: staging report</title></head><body>x</body></html>")
proj = T / "main" / "projects" / opq.re.sub(r"[^A-Za-z0-9]", "-", str(opq.GODFATHER_DIR))
proj.mkdir(parents=True, exist_ok=True)
iso = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime())
rows_ = [
    {"type": "assistant", "uuid": "a1", "timestamp": iso, "message": {"content": [
        {"type": "tool_use", "id": "tu1", "name": "Artifact", "input": {"action": "publish", "file_path": str(page)}}]}},
    {"type": "user", "uuid": "u1", "timestamp": iso, "message": {"content": [
        {"type": "tool_result", "tool_use_id": "tu1", "content": f"Published {page} at https://claude.ai/artifact/FakePm8sQ2wE5rT1 (Version 1)"}]}},
    {"type": "assistant", "uuid": "a2", "timestamp": iso, "message": {"content": [
        {"type": "tool_use", "id": "tu2", "name": "Artifact", "input": {"action": "publish", "file_path": str(T / "gone.html"), "title": "Varys #43 Mockups"}}]}},
    {"type": "user", "uuid": "u2", "timestamp": iso, "message": {"content": [
        {"type": "tool_result", "tool_use_id": "tu2", "content": "Published x at https://claude.ai/artifact/FakeCZUKiKFPMm (Version 2)"}]}},
    {"type": "assistant", "uuid": "a3", "timestamp": iso, "message": {"content": [
        {"type": "tool_use", "id": "tu3", "name": "Artifact", "input": {"action": "read", "url": "https://claude.ai/artifact/FakeRead2PNM"}}]}},
    {"type": "user", "uuid": "u3", "timestamp": iso, "toolUseResult": {"read": {"url": "https://claude.ai/artifact/FakeRead2PNM", "title": "Review Notes: Gaps to Fix"}},
     "message": {"content": [{"type": "tool_result", "tool_use_id": "tu3", "content": "summary …"}]}},
    {"type": "assistant", "uuid": "a4", "timestamp": iso, "message": {"content": [{"type": "text", "text":
        "Report: https://claude.ai/artifact/FakePm8sQ2wE5rT1, mockups https://claude.ai/artifact/FakeCZUKiKFPMm. "
        "Notes https://claude.ai/artifact/FakeRead2PNM; PR https://github.com/example-org/web/pull/47."}]}},
]
(proj / "gf.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows_))
links = opq.godfather_links()
check("a published page is titled from its <title>", links.get("https://claude.ai/artifact/FakePm8sQ2wE5rT1", {}).get("title") == "CDN move: staging report", links)
check("… or the title it was published with", links.get("https://claude.ai/artifact/FakeCZUKiKFPMm", {}).get("title") == "Varys #43 Mockups", links)
check("… a page read in the chat by the title the read gave", links.get("https://claude.ai/artifact/FakeRead2PNM", {}).get("title") == "Review Notes: Gaps to Fix", links)
check("… and a step's --doc label titles a link", links.get("https://github.com/example-org/web/pull/47", {}).get("label") == "PR #47", links)
check("every link has a kind and a label", all(v.get("kind") and v.get("label") for v in links.values()), links)
check("the trailing full stop is not part of an address", not any(u.endswith(".") or u.endswith(",") or u.endswith(";") for u in links), list(links))
chat = opq.godfather_chat_payload() if hasattr(opq, "godfather_chat_payload") else None
check("the Varys chat API carries the titles", chat is not None and "links" in chat, chat and list(chat))

# a task's chat carries them too
con.execute("INSERT INTO events(task_id, at, kind, actor, text) VALUES (?,?,?,?,?)", (fin, NOW - 60, "worker-started", "dispatcher", "q99-cdn on main (opus)"))
wdir = T / "main" / "projects" / "-srv-x"
wdir.mkdir(parents=True, exist_ok=True)
(wdir / "w.jsonl").write_text("".join(json.dumps(r) + "\n" for r in [
    {"type": "custom-title", "customTitle": "q99-cdn", "sessionId": "w"},
    {"type": "user", "uuid": "w0", "timestamp": iso, "message": {"content": "[Queue task #99] You are an unattended worker. See https://docs.google.com/document/d/abc/edit"}},
    {"type": "assistant", "uuid": "w1", "timestamp": iso, "message": {"content": [{"type": "text", "text": "Opened https://github.com/example-org/web/pull/47"}]}},
]))
tc = opq.task_chat(con, fin)
check("a task's chat carries a links map", "links" in tc and "https://github.com/example-org/web/pull/47" in tc["links"], list(tc))
check("… the brief's link too", "https://docs.google.com/document/d/abc/edit" in tc.get("links", {}), list(tc.get("links", {})))

print("ok" if not fails else f"{fails} failed")
sys.exit(1 if fails else 0)
