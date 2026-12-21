#!/usr/bin/env python3
"""#134, readable reports and needs: what planners and workers write for the operator is short fields that q checks
against word caps (opq.CARD_CAPS), against a throwaway queue (OPQ_NO_KICK: nothing is launched).

  Caps: every capped field of q done, q need, q park, q plan and q progress is refused one word (or one line) over its
  cap, and the refusal names the count, the cap and where the rest goes (the details file); at the cap it passes.
  Several problems come back in one refusal.
  Kinds: q need asks for --ask and --risk always, and by kind: production and data --touches --yes --undo; send and
  share --to --draft; credential --can --goes-in; delete --what --undo; the rest nothing more.
  Stages: a workspace names none by default (then --where is refused); q ws set … --stages sets them; --where is checked
  against them and kept in their order; --live still works.
  Old flags: --report / --report-file become the details; q plan --summary works up to 60 words.
  Details: a --details-file is kept (a need's in its card, a question's in its card, a report as the report), q show
  prints the cards, and an approval hands the worker the need's --cmd.
  Pages: q page copies a file or a folder into the task's folder (20 MB at most), the same name replaces it, page:<name>
  links it from a step; page_file serves only files inside it (no "..", no dot-file, no symlink, no other task's).
  Slack: the DM is built from the card fields alone: no need text, command or path reaches it.
  Settings: a row at its default nobody changed in 30 days folds under More; a pinned or recently changed one doesn't;
  read-only rows fold; "New sessions only." becomes a tag.

Run: tests/sandbox.sh python3 tests/test_cards.py"""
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
Path(f"{T}/config").write_text(f"ACCOUNTS=main={T}/main,second={T}/second\nGODFATHER_ACCOUNT=main\nPRESET=engineer\nDONE_APPROVAL=off\n")
HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
import opq  # noqa: E402
import opq_pages  # noqa: E402

fails = 0


def check(name, ok, got=None):
    global fails
    if not ok:
        fails += 1
        print(f"FAIL {name}" + (f": got {got!r}" if got is not None else ""))


def q(*args, task=None, ok=True, role="worker"):
    env = dict(os.environ, **({"OPQ_ROLE": role, "OPQ_TASK": str(task), "OPQ_SESSION": f"q{task}-x"} if task else {}))
    r = subprocess.run([sys.executable, str(HERE / "q"), *args], capture_output=True, text=True, env=env)
    if ok and r.returncode != 0:
        print(f"FAIL q {' '.join(args)}: {r.stderr.strip() or r.stdout.strip()}")
        globals()["fails"] += 1
    return r


def w(n):
    return " ".join(f"w{i}" for i in range(n))


con = opq.db()
check("tasks and needs gain a card column", "card" in {r["name"] for r in con.execute("PRAGMA table_info(tasks)")}
      and "card" in {r["name"] for r in con.execute("PRAGMA table_info(needs)")})
check("workspaces gain stages, empty by default", opq.ws_stages(opq.default_workspace(con)) == [])


def add(title="a task"):
    q("add", title, "--go")
    tid = con.execute("SELECT max(id) FROM tasks").fetchone()[0]
    con.execute("UPDATE tasks SET status='running' WHERE id=?", (tid,))
    return tid


def refused(r, *words):
    out = (r.stderr + r.stdout)
    return r.returncode != 0 and all(x in out for x in words), out[-500:]


# ── q done: the report card's caps ────────────────────────────────────────────────────────────
t = add("report caps")
ok, out = refused(q("done", "--report", "old style, no outcome", task=t, ok=False), "--outcome", "15 words")
check("q done without --outcome is refused, saying what to give", ok, out)
for flag, n_ok, n_bad, cap, lines in (("--outcome", 15, 16, "15", 1), ("--changed", 15, 16, "15", 3), ("--note", 15, 16, "15", 3),
                                      ("--next", 10, 11, "10", 3)):
    extra = [] if flag == "--outcome" else ["--outcome", "x"]
    ok, out = refused(q("done", *extra, flag, w(n_bad), task=t, ok=False), f"is {n_bad} words", f"keep it to {cap}", "--details-file")
    check(f"q done {flag} one word over its cap is refused with the count, the cap and the details file", ok, out)
    if lines > 1:
        many = [x for i in range(lines + 1) for x in (flag, f"line {i}")]
        ok, out = refused(q("done", *extra, *many, task=t, ok=False), f"has {lines + 1} lines", f"keep it to {lines}")
        check(f"q done {lines + 1} × {flag} is refused", ok, out)
ok, out = refused(q("done", "--outcome", "x", *[a for i in range(7) for a in ("--evidence", f"check {i}")], task=t, ok=False), "7 chips", "6")
check("q done 7 × --evidence is refused", ok, out)
ok, out = refused(q("done", "--outcome", "x", "--evidence", w(7), task=t, ok=False), "is 7 words", "6")
check("an evidence label of 7 words is refused", ok, out)
r = q("done", "--outcome", w(16), "--changed", w(16), "--next", w(11), task=t, ok=False)
out = r.stderr + r.stdout
check("several problems come back in one refusal", out.count("words; keep it to") == 3, out)
check("… and a refused q done changes nothing", con.execute("SELECT status, card FROM tasks WHERE id=?", (t,)).fetchone()[:] == ("running", None))
ok, out = refused(q("done", "--outcome", "x", "--where", "staging", task=t, ok=False), "names no stages", "q ws set")
check("--where with no stages on the workspace is refused, saying who sets them", ok, out)

# stages: set per workspace, checked, kept in their order
r = q("ws", "set", "1", "--stages", "Sandbox, staging,production")
check("q ws set --stages keeps them in order, lower-case", opq.ws_stages(opq.find_workspace(con, 1)) == ["sandbox", "staging", "production"], r.stdout)
r = q("ws", "set", "1", "--stages", "a,b,c,d,e,f,g", ok=False)
check("more than 6 stages is refused", r.returncode != 0, r.stdout)
r = q("ws", "set", "1", "--stages", "sand box!", ok=False)
check("a stage is one short word", r.returncode != 0, r.stdout)
r = q("ws", "set", "1", "--stages", "x", task=t, ok=False)
check("a worker can't set stages", r.returncode != 0, r.stdout)
ok, out = refused(q("done", "--outcome", "x", "--where", "prod", task=t, ok=False), "one of this workspace's stages", "sandbox, staging, production")
check("an unknown stage is refused, naming the stages", ok, out)
details = T / "report.md"
details.write_text("# The report\n\n" + w(400))
q("done", "--outcome", w(15), "--where", "staging", "--where", "sandbox", "--changed", w(15), "--changed", "two", "--changed", "three",
  "--note", w(15), "--next", w(10), "--evidence", "tests 212/212", "--evidence", "!browser 28/29, same as main",
  "--evidence", "https://github.com/o/r/pull/12", "--evidence", "before/after PDFs https://example.org/pdfs", "--details-file", str(details), task=t)
row = con.execute("SELECT * FROM tasks WHERE id=?", (t,)).fetchone()
c = opq.get_card(row)["report"]
check("at the caps it passes: the card is kept", (row["status"], c["outcome"], len(c["changed"])) == ("done", w(15), 3), dict(row))
check("… where in the workspace's order, with the stages", (c["where"], c["stages"]) == (["sandbox", "staging"], ["sandbox", "staging", "production"]), c)
ev = c["evidence"]
check("… evidence: a check, a warning, a link, a label with a link", (ev[0], ev[1].get("warn"), ev[2]["url"], ev[3]) ==
      ({"label": "tests 212/212"}, True, "https://github.com/o/r/pull/12", {"label": "before/after PDFs", "url": "https://example.org/pdfs"}), ev)
check("… the details file is the report", row["report"].startswith("# The report") and c["details"] is True, row["report"][:40])
a = [i for i in opq.away_view(con)["items"] if i["id"] == t][0]
check("While you were away shows the card's outcome and where", (a["outcome"], a["where"]) == (w(15), ["sandbox", "staging"]), a)
check("the report card for the views counts the report's words", opq.report_card(con, row)["report_words"] == 403, opq.report_card(con, row))

t2 = add("old flags")
q("done", "--outcome", "Shipped the fix", "--report", "the long report, as before", "--live", "staging", task=t2)
row = con.execute("SELECT * FROM tasks WHERE id=?", (t2,)).fetchone()
check("--report and --live still work for a release: the report is the details, --live a stage", (row["report"], row["live"],
      opq.get_card(row)["report"]["where"]) == ("the long report, as before", "staging", ["staging"]), dict(row))
t3 = add("no details")
q("done", "--outcome", "Fixed the export", "--changed", "CSV has the region column", "--note", "the old export kept", task=t3)
rep = con.execute("SELECT report FROM tasks WHERE id=?", (t3,)).fetchone()[0]
check("without details the report is the card in lines (q show, the back office)", rep.startswith("Fixed the export\n- CSV has") and "Worth knowing" in rep, rep)
check("… and the card says there are no details", opq.get_card(con.execute("SELECT card FROM tasks WHERE id=?", (t3,)).fetchone())["report"]["details"] is False)

# ── q need: caps and the kinds ────────────────────────────────────────────────────────────────
t = add("needs")
base = ["--ask", "Push the fix to production?", "--risk", "low"]
prod = ["--touches", "the bot's users", "--yes", "the fix goes live", "--undo", "revert the PR"]
ok, out = refused(q("need", w(31), "--category", "production", *base, *prod, task=t, ok=False), "the text is 31 words", "keep it to 30", "--cmd", "--details-file")
check("the need text over 30 words is refused: put the command in --cmd, the rest in --details-file", ok, out)
for flag, cap in (("--ask", 10), ("--after", 8), ("--touches", 12), ("--yes", 15), ("--undo", 12)):
    args = [x for x in ["--category", "production", *base, *prod] ]
    i = args.index(flag) if flag in args else None
    if i is not None:
        args[i + 1] = w(cap + 1)
    else:
        args += [flag, w(cap + 1)]
    ok, out = refused(q("need", "why", *args, task=t, ok=False), f"is {cap + 1} words", f"keep it to {cap}")
    check(f"q need {flag} over {cap} words is refused", ok, out)
ok, out = refused(q("need", "why", "--category", "production", task=t, ok=False), "--ask", "--risk", "--touches", "--yes", "--undo",
                  "a production need needs")
check("a production need without its fields is refused, naming each", ok, out)
ok, out = refused(q("need", "why", "--category", "data", *base, task=t, ok=False), "--touches", "--yes", "--undo")
check("a data need needs --touches --yes --undo", ok, out)
ok, out = refused(q("need", "why", "--category", "send", *base, task=t, ok=False), "--to", "--draft")
check("a send needs --to and --draft", ok, out)
ok, out = refused(q("need", "why", "--category", "send", "--kind", "share", *base, "--to", w(11), "--draft", "x", task=t, ok=False), "keep it to 10")
check("--to over 10 words is refused", ok, out)
ok, out = refused(q("need", "why", "--category", "credentials", *base, task=t, ok=False), "--can", "--goes-in")
check("a credential needs --can and --goes-in", ok, out)
ok, out = refused(q("need", "why", "--category", "credentials", *base, "--can", w(13), "--goes-in", w(9), task=t, ok=False),
                  "--can is 13 words", "--goes-in is 9 words")
check("--can over 12 and --goes-in over 8 are refused", ok, out)
ok, out = refused(q("need", "why", "--category", "delete", *base, task=t, ok=False), "--what", "--undo")
check("a delete needs --what and --undo", ok, out)
ok, out = refused(q("need", "why", "--category", "delete", *base, "--what", w(21), "--undo", "no", task=t, ok=False), "--what is 21 words")
check("--what over 20 words is refused", ok, out)
ok, out = refused(q("need", "why", "--category", "machine", "--ask", "x", task=t, ok=False), "--risk")
check("every need needs --risk", ok, out)
r = q("need", "why", "--category", "machine", *base, task=t)
check("a machine step needs only --ask and --risk", r.returncode == 0, r.stderr)
q("decline", str(t), "test")
t = add("need card")
nd = T / "need.md"
nd.write_text("Who flips: region A 425 of 427.\n\nThe saved values: /data/switches-before.json")
q("need", "Flips the switches; open visits finish on the old rubric.", "--category", "production", *base, *prod,
  "--after", "the program lead's OK", "--cmd", "node scripts/set_switches.js --apply /data/switches.json",
  "--evidence", "dry run 14 Nov", "--evidence", "https://github.com/o/r/pull/7", "--details-file", str(nd), task=t)
n = con.execute("SELECT * FROM needs WHERE task_id=? ORDER BY id DESC", (t,)).fetchone()
nc = opq.get_card(n)
check("the need card keeps after, the command, evidence and the details", (nc["after"], nc["cmd"][:4], len(nc["evidence"]), nc["details"][:9]) ==
      ("the program lead's OK", "node", 2, "Who flips"), nc)
check("the need's text is its 30-word why", n["action"] == "Flips the switches; open visits finish on the old rubric.", n["action"])
v = opq.need_card(n)
check("need_card: kind, ask, risk, fields, the details' length (not the text)", (v["kind"], v["risk"], v["after"], v["details_words"], "details" in v) ==
      ("production", "low", "the program lead's OK", 11, False), v)
r = q("show", str(t))
check("q show prints the need's command and details", "command: node scripts/set_switches.js" in r.stdout and "Who flips" in r.stdout, r.stdout[-800:])
q("done", "--outcome", "Ready to flip; waits on your OK", task=t)
q("approve", str(t))
resume = con.execute("SELECT resume_prompt FROM tasks WHERE id=?", (t,)).fetchone()[0]
check("approving hands the worker the exact command", "command: node scripts/set_switches.js --apply" in resume, resume)

# ── q park: the question card ─────────────────────────────────────────────────────────────────
t = add("question")
ok, out = refused(q("park", "Why I ask.", task=t, ok=False), "--ask", "--option")
check("q park without --ask and options is refused, saying what to give", ok, out)
ok, out = refused(q("park", w(31), "--ask", "Which first?", "--option", "a", "--option", "b", task=t, ok=False), "the text is 31 words", "30", "--details-file")
check("the park text over 30 words is refused", ok, out)
ok, out = refused(q("park", "why", "--ask", w(11), "--option", "a", "--option", "b", task=t, ok=False), "--ask is 11 words", "10")
check("--ask over 10 words is refused", ok, out)
ok, out = refused(q("park", "why", "--ask", "Which?", "--option", "only one", task=t, ok=False), "2 to 4")
check("one option is refused", ok, out)
ok, out = refused(q("park", "why", "--ask", "Which?", *[x for i in range(5) for x in ("--option", f"o{i}")], task=t, ok=False), "has 5 lines", "keep it to 4")
check("five options are refused", ok, out)
ok, out = refused(q("park", "why", "--ask", "Which?", "--option", w(9), "--option", "b", task=t, ok=False), "line 1 is 9 words", "8")
check("an option over 8 words is refused", ok, out)
pd = T / "park.md"
pd.write_text("The whole context, long.")
q("park", "I fixed the manual; their messages were answered.", "--ask", "Send the lead a note?", "--option", "Send the note",
  "--option", "Skip it", "--details-file", str(pd), task=t)
row = con.execute("SELECT * FROM tasks WHERE id=?", (t,)).fetchone()
qc = opq.get_card(row)["question"]
check("the question card: ask, options in order, details; the reason is the 30-word why", (row["status"], row["ask"], qc["options"], qc["details"], row["park_reason"]) ==
      ("parked", "Send the lead a note?", ["Send the note", "Skip it"], "The whole context, long.", "I fixed the manual; their messages were answered."), dict(row))
t = add("open question")
r = q("park", "The name is theirs to pick.", "--ask", "What should the bot be called?", "--open", task=t)
check("--open: a typed answer only, no options needed", r.returncode == 0 and opq.get_card(con.execute("SELECT card FROM tasks WHERE id=?", (t,)).fetchone())["question"]["open"], r.stderr)

# ── q plan and q progress ─────────────────────────────────────────────────────────────────────
t = add("plan")
con.execute("UPDATE tasks SET status='planning' WHERE id=?", (t,))
plan = T / "plan.md"
plan.write_text("# Plan\n")
ok, out = refused(q("plan", "--file", str(plan), task=t, role="planner", ok=False), "--what", "--why")
check("q plan with no card is refused, saying what to give", ok, out)
for flag, cap in (("--what", 20), ("--why", 15)):
    args = {"--what": "w", "--why": "w"}
    args[flag] = w(cap + 1)
    ok, out = refused(q("plan", "--file", str(plan), *[x for kv in args.items() for x in kv], task=t, role="planner", ok=False), f"is {cap + 1} words", str(cap), "plan file")
    check(f"q plan {flag} over {cap} words is refused", ok, out)
ok, out = refused(q("plan", "--file", str(plan), "--what", "x", "--why", "y", *[a for i in range(4) for a in ("--needs", f"n{i}")], task=t, role="planner", ok=False), "has 4 lines")
check("4 × --needs is refused", ok, out)
ok, out = refused(q("plan", "--file", str(plan), "--what", "x", "--why", "y", "--needs", w(9), task=t, role="planner", ok=False), "is 9 words")
check("a --needs line over 8 words is refused", ok, out)
ok, out = refused(q("plan", "--file", str(plan), "--summary", w(61), task=t, role="planner", ok=False), "is 61 words", "60")
check("--summary still works, up to 60 words", ok, out)
q("plan", "--file", str(plan), "--what", "Turn the side's lists into count buttons", "--why", "you don't use the sidebar",
  "--needs", "pick A, B or C", "--mockups", "https://claude.ai/artifact/AbC123", "--size", "L", task=t, role="planner")
row = con.execute("SELECT * FROM tasks WHERE id=?", (t,)).fetchone()
check("the plan card is kept, and the summary made from it for older readers", (opq.get_card(row)["plan"]["needs"], row["plan_summary"].splitlines()[0]) ==
      (["pick A, B or C"], "Mockups: https://claude.ai/artifact/AbC123"), dict(row))
pr = [r for r in opq.needs_view(con)["rows"] if r["task"] == t][0]
check("Needs you's plan row carries the card; its ask is the plan's what", (pr["ask"], pr["card"]["why"]) == ("Turn the side's lists into count buttons", "you don't use the sidebar"), pr)
t = add("progress")
ok, out = refused(q("progress", w(13), task=t, ok=False), "13 words", "12")
check("q progress over 12 words is refused", ok, out)
check("q progress at 12 words passes", q("progress", w(12), task=t).returncode == 0)

# ── the Slack DM: the card fields only ────────────────────────────────────────────────────────
con.execute("UPDATE needs SET told_at=1")
con.execute("UPDATE tasks SET told_at=1")
t = add("slack")
q("need", "Writes 1,340 rows to the lesson table on prod; checks them after.", "--category", "data", "--ask", "Load the lesson lists into prod?",
  "--risk", "contained", "--touches", "lesson visits", "--yes", "1,340 rows written", "--undo", "from its backup", "--after", "the lead's OK",
  "--cmd", "psql $PROD_URL -f /srv/load/load.sql", task=t)
q("done", "--outcome", "Lists ready", task=t)
old_t = add("old")
con.execute("UPDATE tasks SET status='parked' WHERE id=?", (old_t,))
con.execute("INSERT INTO needs(task_id, session, category, action, created_at) VALUES (?, 'q', 'production', 'git push origin main from /srv/app; PROD WRITE', ?)",
            (old_t, opq.now()))
qt = add("asks")
q("park", "Two ways; I recommend the first.", "--ask", "Merge first or test first?", "--option", "Merge first", "--option", "Test first", task=qt)
con.execute("UPDATE tasks SET updated_at=? WHERE id=?", (opq.now() - 1000, qt))
dm = opq.operator_dm(con, "technical")
text = dm["text"]
check("the DM has the ask, the kind, the risk and approve-after", "*Load the lesson lists into prod?*" in text and "DB write · contained · after the lead's OK" in text, text)
check("… no command, path or need text", not any(x in text for x in ("psql", "/srv/", "Writes 1,340", "git push", "/srv/app", "PROD WRITE")), text)
check("… an older need with no ask shows its task's title", f"#{old_t} *old*" in text, text)
check("… a question shows its answers", "*Merge first or test first?*" in text and "Merge first / Test first" in text, text)
check("… and names what it told", (set(dm["needs"]) >= {con.execute("SELECT max(id) FROM needs").fetchone()[0]}, qt in dm["tasks"]) == (True, True), dm)
plain = opq.operator_dm(con, "plain")["text"]
check("in plain words: no kind jargon, no command hint", "changes data" in plain and "can be undone" in plain and "`q:" not in plain, plain)
digest_t = add("digest")
q("done", "--outcome", "Shipped the export to staging", "--where", "staging", task=digest_t)
dig = opq.away_digest(con, person="you", register="technical")
check("the away digest uses the card's outcome and where", f"#{digest_t} digest (staging): Shipped the export to staging" in dig, dig)

# ── pages ─────────────────────────────────────────────────────────────────────────────────────
t = add("pages")
src = T / "mock"
src.mkdir()
(src / "index.html").write_text("<title>Home mockups</title><h1>hi</h1>")
(src / "img").mkdir()
(src / "img" / "a.png").write_bytes(b"\x89PNG\r\n\x1a\n")
(src / ".secret").write_text("not copied")
os.symlink("/etc/passwd", src / "link.txt")
r = q("page", str(src), "--title", "Home mockups", task=t)
pdir = T / "work" / str(t) / "pages" / "home-mockups"
check("q page copies a folder into the task's pages, without dot-files or symlinks", (pdir / "index.html").is_file() and (pdir / "img" / "a.png").is_file()
      and not (pdir / ".secret").exists() and not (pdir / "link.txt").exists(), r.stdout + r.stderr)
check("… and lists it under Made with where it is served", [m.get("page", {}).get("src") for m in opq.task_timeline(con, t)["made"]] ==
      [f"/pages/{t}/home-mockups/index.html"], opq.task_timeline(con, t)["made"])
(src / "index.html").write_text("<title>Home mockups v2</title>")
q("page", str(src), "--title", "Home mockups", task=t)
check("the same name again replaces it", (pdir / "index.html").read_text().endswith("v2</title>") and len(opq_pages.task_pages(con, t)) == 1)
hit = opq_pages.page_file(str(t), "home-mockups", "index.html")
check("page_file serves the entry as active HTML (sandboxed)", hit and hit[1].startswith("text/html") and hit[2] is True, hit)
hit = opq_pages.page_file(str(t), "home-mockups", "img/a.png")
check("… a picture inside it, not active", hit and hit[1] == "image/png" and hit[2] is False, hit)
(T / "work" / str(t) / "pages" / "outside.txt").write_text("x")
for rel in ("../outside.txt", "img/../../outside.txt", "/etc/passwd", ".page", "img/./a.png", "", "img//a.png", "..%2foutside.txt"):
    check(f"page_file refuses {rel!r}", opq_pages.page_file(str(t), "home-mockups", rel) is None)
os.symlink("/etc/hostname", pdir / "planted")
check("page_file refuses a symlink planted inside", opq_pages.page_file(str(t), "home-mockups", "planted") is None)
check("page_file refuses another task's or a bad name", opq_pages.page_file("999", "home-mockups", "index.html") is None
      and opq_pages.page_file(str(t), "../x", "index.html") is None and opq_pages.page_file("1/../2", "home-mockups", "index.html") is None)
big = T / "big.bin"
with open(big, "wb") as f:
    f.truncate(opq_pages.PAGES_MAX + 1)
ok, out = refused(q("page", str(big), task=t, ok=False), "20 MB")
check("a page over 20 MB is refused", ok, out)
md = T / "notes.md"
md.write_text("# Review notes\n\nText.")
q("page", str(md), task=t)
check("a Markdown file is a page too, titled from its heading", any(p["title"] == "Review notes" and p["entry"] == "notes.md" for p in opq_pages.task_pages(con, t)),
      opq_pages.task_pages(con, t))
r = q("step", "Drew the mockups", "--why", "today vs after", "--doc", "page:home-mockups", task=t)
step = json.loads(con.execute("SELECT text FROM events WHERE task_id=? AND kind='step' ORDER BY id DESC", (t,)).fetchone()[0])
check("q step --doc page:<name> links a page of the task, labelled from its title", step["doc"] == {"label": "Home mockups", "url": "page:home-mockups"}, step)
ok, out = refused(q("step", "Drew it", "--doc", "page:nope", task=t, ok=False), "no such page", "page:home-mockups")
check("… an unknown page is refused, naming the task's pages", ok, out)
ok, out = refused(q("step", "Drew it", "--doc", "file:///etc/passwd", task=t, ok=False), "web address")
check("… and anything else that isn't a web address", ok, out)

# ── the gate's refusal names the new q need ──────────────────────────────────────────────────
tpl = opq.need_template(7, "send")
check("the gate's q need line asks for the kind's fields", all(x in tpl for x in ("--ask", "--risk", "--to", "--draft", "--cmd")), tpl)

# ── Settings: one line a row, untouched rows under More ──────────────────────────────────────
v = opq.settings_view(con=con)
rows = {r["id"]: r for g in v["groups"] for r in g["rows"]}
check("a pinned row stays in view", rows["planner_model"]["fold"] is False and rows["slack_check"]["fold"] is False)
check("… with its note as a tag", (rows["planner_model"]["tag"], rows["godfather_model"]["tag"]) == ("new sessions", "next start"), rows["godfather_model"])
check("a row at its default nobody changed folds", rows["idle"]["fold"] is True and rows["publisher"]["fold"] is True)
check("read-only rows fold; editors never do", rows["slack_watch"]["fold"] is True and rows["theme"]["fold"] is False and rows["accounts"]["fold"] is False)
check("a short line only where the label could mislead", rows["away"].get("short") and not rows["idle"].get("short"))
opq.set_settings(con, {"IDLE_NUDGE_MIN": "16"})
rows = {r["id"]: r for g in opq.settings_view(con=con)["groups"] for r in g["rows"]}
check("a changed row is in view, with when it changed", rows["idle"]["fold"] is False and rows["idle"].get("last"), rows["idle"])
opq.set_settings(con, {"IDLE_NUDGE_MIN": opq.setting_default("IDLE_NUDGE_MIN")})
con.execute("UPDATE events SET at=? WHERE kind='settings'", (opq.now() - 31 * 86400,))
rows = {r["id"]: r for g in opq.settings_view(con=con)["groups"] for r in g["rows"]}
check("back at its default and untouched for 30 days, it folds again", rows["idle"]["fold"] is True, rows["idle"])
opq.set_settings(con, {"IDLE_NUDGE_MIN": "18"})
con.execute("UPDATE events SET at=? WHERE kind='settings'", (opq.now() - 40 * 86400,))
rows = {r["id"]: r for g in opq.settings_view(con=con)["groups"] for r in g["rows"]}
check("off its default, it stays in view however long ago it changed", rows["idle"]["fold"] is False, rows["idle"])

print(f"test_cards: {'ok' if not fails else f'{fails} failed'}")
sys.exit(1 if fails else 0)
