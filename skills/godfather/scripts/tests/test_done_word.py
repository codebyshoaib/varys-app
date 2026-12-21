#!/usr/bin/env python3
"""#440: Varys marks a task done on the operator's word. Against a throwaway queue:

  - `q done-approve N --on-their-word` (Varys only) closes ONE task waiting at Done? when the operator's own latest
    message — as the queue recorded it, never as Varys quotes it — names that task and asks for it to be done
  - operator-authored only: the queue's own lines ("[queue] …", "[Queue task …]", "[from the operator, via Varys] …"),
    slash commands, `q say` typed by Varys, a heartbeat or back-office item write no word; no word on record → refused
  - the task is named: another task's number, no number, or a message about something else → refused
  - no bulk: two ids, two numbers in the message, "all / every / both", a note after the id → refused
  - holds, questions, old (an hour) and used words → refused; the quote lands on the task's timeline; one word, one task
  - a worker / planner / backoffice / publisher / schedule never gets through (the flag included); the gate lets only
    Varys's exact one-id form and still denies the bare one, and a role cleared on the line to forge the word

0.9.17 (loosened, 10 Dec: "it should not be that stringent"):
  - only the line/sentence that names the task is read: another line about something else (even with "not" in it) is ignored
  - a bare yes ("lgtm", "ok", "done", "go", "ship it", 👍) counts for the ONE task Varys's last Done? line put to them
    (q done-ask N, or q front "Done? #N: …" --task N), asked before the word; a reply to that line counts too
  - the gate tolerates redirects/pipes after `q done-approve N --on-their-word` (2>&1, > file, | tail)
  - kept: one task, their own words only, under an hour, single use, never a heartbeat/back office/worker's Done? line

0.10.6 (the operator, 11 Dec): several tasks in one message when each is named with its own done ("447 done 377 done"); their last
hour of messages all count, each once per task (mid-turn "449 done" then "423 done"); a newer hold cancels an older ask; "mark 447 and
377 done" (one done, two tasks) and "all of them" are refused; a plain yes is for the newest message after exactly one Done? line.

Run: tests/sandbox.sh python3 tests/test_done_word.py"""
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

T = tempfile.mkdtemp(prefix="dword-")
HERE = Path(__file__).resolve().parent.parent
os.environ.update(OPQ_DB=f"{T}/q.db", OPQ_STATE=f"{T}/state", OPQ_CONFIG=f"{T}/config", OPQ_DATA=T, OPQ_NO_KICK="1")
for k in ("OPQ_ROLE", "OPQ_TASK", "OPQ_SESSION", "OPQ_UNATTENDED"):
    os.environ.pop(k, None)
Path(T, "config").write_text("")
sys.path.insert(0, str(HERE))
import opq  # noqa: E402
import opq_doneword as dw  # noqa: E402

fails = 0


def check(name, got, want=True):
    global fails
    if got != want:
        fails += 1
        print(f"FAIL {name}: got {got!r}, want {want!r}")


def q(*args, role=None, task=None):
    env = {k: v for k, v in os.environ.items() if k not in ("OPQ_ROLE", "OPQ_TASK")}
    if role:
        env["OPQ_ROLE"] = role
    if task:
        env["OPQ_TASK"] = str(task)
    r = subprocess.run([sys.executable, str(HERE / "q"), *args], capture_output=True, text=True, env=env)
    return r.returncode, (r.stdout + r.stderr).strip()


con = opq.db()


def add(i, status="done_check"):
    t = opq.now() - 3600
    cols = dict(id=i, title=f"task {i}", status=status, stake="build", hands="solo", size="S", created_at=t, updated_at=t,
                session=f"q{i}-s", session_account="main")
    con.execute(f"INSERT INTO tasks({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", tuple(cols.values()))
    con.commit()


def status(i):
    return con.execute("SELECT status FROM tasks WHERE id=?", (i,)).fetchone()[0]


def events(i, kind):
    return con.execute("SELECT actor, text FROM events WHERE task_id=? AND kind=? ORDER BY id", (i, kind)).fetchall()


def hook(prompt):
    """What Varys's UserPromptSubmit hook does with a prompt (q front --hook)."""
    subprocess.run([sys.executable, str(HERE / "q"), "front", "--hook"], input=json.dumps({"prompt": prompt}), text=True,
                   capture_output=True, env={k: v for k, v in os.environ.items() if k != "OPQ_ROLE"})


def word():
    return (dw.latest(opq.db()) or {}).get("text")


# ── the judge, as a table: (message, task, why-not or None) ──
ASK = None
for msg, tid, want in [
    ("mark #440 done", 440, ASK),
    ("yes, #440 is done", 440, ASK),
    ("Please mark task 440 as done", 440, ASK),
    ("can you close #440? it is finished", 440, ASK),
    ("440 is done, thanks", 440, ASK),
    ("you should be able to mark #440 done if i ask you to. do it", 440, ASK),
    ("done-approve 440", 440, ASK),
    ("mark #441 done", 440, "their message doesn't name #440"),
    ("mark it done", 440, "their message doesn't name #440"),
    ("approve it as done please", 440, "their message doesn't name #440"),
    ("mark #440 and #441 done", 440, dw._SEVERAL),
    ("mark 440 441 442 done", 440, dw._SEVERAL),
    ("mark all of them done, starting with #440", 440, "their message speaks of several tasks (no bulk)"),
    ("every task that finished is done, #440 too", 440, "their message speaks of several tasks (no bulk)"),
    ("#440 looks fine", 440, "their message doesn't ask for it to be done"),
    ("approve #440", 440, "their message doesn't ask for it to be done"),  # a plan approval, not done
    ("don't mark #440 done yet", 440, "their message holds it back (not / wait / hold …)"),
    ("#440 is not done", 440, "their message holds it back (not / wait / hold …)"),
    ("wait, hold off on closing #440", 440, "their message holds it back (not / wait / hold …)"),
    ("is #440 done?", 440, "their message asks whether it is done; it doesn't tell Varys to mark it"),
    ("what is left on #440 before it is done", 440, "their message holds it back (not / wait / hold …)"),
    ("see you at 5 pm, #440 done", 440, ASK),
    # 0.9.17: only the lines that name the task are read
    ("it should not be that stringent.\n\n440 done", 440, ASK),
    ("not now, I am busy. mark #440 done", 440, ASK),
    ("#440 done\n#441 looks odd, wait for it", 440, ASK),
    ("fix the footer, don't forget the wait state.\nmark #440 done please", 440, ASK),
    # 0.10.6: several tasks, each with its own done
    ("mark #440 done\nmark #441 done", 440, ASK),
    ("mark #440 done\nmark #441 done", 441, ASK),
    ("mark #440 done. and #441 is finished too", 440, ASK),
    ("mark #440 done. and #441 is finished too", 441, ASK),
    ("447 done 377 done", 447, ASK),
    ("447 done 377 done", 377, ASK),
    ("447 done, 377 done.", 377, ASK),
    ("#447 done #377 done #12 done", 12, ASK),
    ("447 done 377 not done", 447, ASK),
    ("447 done 377 not done", 377, "their message holds it back (not / wait / hold …)"),
    ("don't: 447 done 377 done", 447, "their message holds it back (not / wait / hold …)"),
    ("mark 447 and 377 done", 447, dw._SEVERAL),
    ("mark 447 and 377 done", 377, dw._SEVERAL),
    ("447 done 377 and 12 done", 447, dw._SEVERAL),
    ("447 done 377 done all of them", 447, "their message speaks of several tasks (no bulk)"),
    ("447 done 377 done", 12, "their message doesn't name #12"),
    ("#440 done.\nactually wait, hold #440", 440, "their message holds it back (not / wait / hold …)"),
    ("is #440 done?\n#440 done", 440, ASK),
    ("good morning\nhow is the weather", 440, "their message doesn't name #440"),
]:
    check(f"judge: {msg!r}", dw.asks_done(msg, tid), want)

# ── what writes the operator's word, and what never does ──
for text in ("[queue] heartbeat: 3 for you to act on", "[Queue task #440 · build] mark #440 done", "[from the operator, via Varys] mark #440 done",
             "/done-approve 440", "[chat] /done-approve 440", "[backoffice] #440 is done", "   "):
    hook(text)
    check(f"hook: not their word: {text[:40]!r}", word(), None)
hook("mark #440 done")
check("hook: their chat writes the word", word(), "mark #440 done")
hook("[chat] mark #7 done")  # the dashboard's tag is on slash words only, but is taken off if it is there
check("hook: the dashboard tag is taken off", word(), "mark #7 done")

# a task's box on the dashboard (q say --task, as the operator) writes it; Varys's own q say never does
add(440, "running")
rc, _ = q("say", "mark #440 done", "--task", "440")
check("task box as the operator writes the word", (rc, word()), (0, "mark #440 done"))
q("say", "mark #440 done, I mean it", "--task", "440", role="godfather")
check("task box typed by Varys writes nothing", word(), "mark #440 done")
q("say", "mark #440 done", "--source", "slack", role="godfather")
check("q say --source slack typed by Varys writes nothing", word(), "mark #440 done")
q("front", "Done? #440: mark #440 done", "--task", "440", role="godfather")
check("a front item (heartbeat, back office) writes nothing", word(), "mark #440 done")
q("front", "heartbeat: mark #440 done", role="backoffice")
check("the back office writes nothing", word(), "mark #440 done")

# ── q done-approve --on-their-word ──
for i in (440, 441, 442, 443):
    con.execute("DELETE FROM tasks WHERE id=?", (i,))
    add(i)
con.commit()


def say(text):  # their chat, through the hook
    hook(text)


def reset():
    """No recorded messages and no Done? asks (scenarios that must not see each other's words: the last hour counts)."""
    con.execute("DELETE FROM kv WHERE k IN (?,?,?)", (dw.KV, dw.OLD_KV, dw.ASK_KV))
    con.commit()


def done_word(*ids, role="godfather", extra=()):
    return q("done-approve", *[str(i) for i in ids], "--on-their-word", *extra, role=role)


# no word on record at all (a fresh queue)
con.execute("DELETE FROM kv WHERE k=?", (dw.KV,))
con.commit()
rc, out = done_word(440)
check("no word on record → refused", (rc != 0, status(440)), (True, "done_check"))
check("…and says why", "no message of the operator's" in out, True)

say("how is it going?")
rc, out = done_word(440)
check("their latest message doesn't ask → refused", (rc != 0, status(440)), (True, "done_check"))

say("mark #441 done")
rc, out = done_word(440)
check("the word names another task → refused", (rc != 0, status(440)), (True, "done_check"))
check("…says it doesn't name #440", "doesn't name #440" in out, True)

reset()
say("mark #440 and #441 done")
for ids in ((440,), (441,)):
    rc, out = done_word(*ids)
    check(f"two tasks named: refused for #{ids[0]}", (rc != 0, status(ids[0])), (True, "done_check"))

reset()
say("mark #440 done")
rc, out = done_word(440, 441)
check("two ids given → refused, none closed", (rc != 0, status(440), status(441)), (True, "done_check", "done_check"))
rc, out = done_word(440, extra=("shipped",))
check("a note after the id → refused", (rc != 0, status(440)), (True, "done_check"))
rc, out = q("done-approve", "--on-their-word", role="godfather")
check("no id → refused", (rc != 0, status(440)), (True, "done_check"))
rc, out = done_word(440, role="worker")
check("a worker with the flag → refused", (rc != 0, status(440)), (True, "done_check"))
for role in ("planner", "backoffice", "publisher", "schedule"):
    rc, out = done_word(440, role=role)
    check(f"{role} with the flag → refused", (rc != 0, status(440)), (True, "done_check"))
rc, out = q("done-approve", "440", "--on-their-word")
check("no role (a person) with the flag → refused, they just run q done-approve", (rc != 0, status(440)), (True, "done_check"))
add(450, "running")
reset()
say("mark #450 done")
rc, out = done_word(450)
check("a task not at Done? → refused", (rc != 0, status(450)), (True, "running"))
check("…says where it is", "running" in out, True)

# a word older than an hour
reset()
say("mark #440 done")
d = dw.latest(opq.db())
d["at"] = opq.now() - 2 * 3600
dw.put_latest(con, d)
rc, out = done_word(440)
check("a word over an hour old → refused", (rc != 0, status(440)), (True, "done_check"))

# the real thing
reset()
say("mark #440 done")
rc, out = done_word(440)
check("their word names #440 and asks → done", (rc, status(440)), (0, "done"))
ev = events(440, "done-approved")
check("the quote is on the timeline, by Varys", [(a, "mark #440 done" in t and "on the operator's word" in t) for a, t in ev],
      [("godfather", True)])
check("reviewed, and not marked as the operator having seen it", con.execute("SELECT reviewed, seen_at FROM tasks WHERE id=440").fetchone()[0], 1)
tl = opq.task_timeline(con, 440)
check("the timeline says Varys did it on their word", [e["title"] for e in tl["entries"]][-1:], ["Varys marked it done, on your word"])

# one word, one task: the same message doesn't close a second one
say("mark #440 done")
add(444)
rc, out = done_word(444)
check("same word, another task → refused", (rc != 0, status(444)), (True, "done_check"))
say("mark #441 done")
rc, out = done_word(441)
check("a new word closes its task", (rc, status(441)), (0, "done"))
rc, out = done_word(442)
check("…and nothing else after it (442 not named, 443 untouched)", (rc != 0, status(442), status(443)), (True, "done_check", "done_check"))
rc, out = done_word(441)
check("a task already done → refused", rc != 0, True)

# a hold, a question, a heartbeat after their word
say("mark #443 done")
say("[queue] heartbeat: 4 for you to act on")  # the queue's line is not a message: their word stands
rc, out = done_word(443)
check("a heartbeat after their word doesn't spoil or replace it", (rc, status(443)), (0, "done"))
say("mark #442 done")
say("actually wait, hold #442")
rc, out = done_word(442)
check("their later hold replaces the word → refused", (rc != 0, status(442)), (True, "done_check"))

# the bare commands are still the operator's alone
add(445)
for role in ("godfather", "worker", "backoffice"):
    rc, out = q("done-approve", "445", role=role)
    check(f"bare q done-approve still refused to {role}", (rc != 0, status(445)), (True, "done_check"))
rc, out = q("done-approve", "445")
check("the operator's own q done-approve is as before", (rc, status(445)), (0, "done"))


# ── 0.9.17: a bare yes, answering the one Done? line Varys put to them ──
for msg, want in [("lgtm", True), ("LGTM!", True), ("yes", True), ("Yes, ship it", True), ("ok", True), ("okay done", True), ("done", True),
                  ("approve", True), ("go", True), ("go ahead", True), ("ship it", True), ("👍", True), ("✅", True), ("looks good", True),
                  ("yes please", True), ("sure, thanks", True),
                  ("no", False), ("not yet", False), ("yes but wait", False), ("is it done?", False), ("lgtm, also fix the footer", False),
                  ("ok let me think about the rest", False), ("please", False), ("", False), ("yes\nno", False), ("hold on", False)]:
    check(f"bare affirmative: {msg!r}", dw.bare_affirmative(msg), want)

for i in (460, 461, 462, 463, 464, 465, 466, 467, 468, 469, 470, 480, 481):
    con.execute("DELETE FROM tasks WHERE id=?", (i,))
    add(i)
con.execute("DELETE FROM kv WHERE k IN (?,?)", (dw.KV, dw.ASK_KV))
con.commit()

# Varys's Done? line is recorded; no one else's is
rc, out = q("done-ask", "460", "shipped the export", role="worker")
check("a worker can't q done-ask", (rc != 0, dw.asks(opq.db())), (True, []))
rc, out = q("done-ask", "460", "shipped the export", role="backoffice")
check("the back office can't q done-ask", (rc != 0, dw.asks(opq.db())), (True, []))
rc, out = q("done-ask", "460", "shipped the export")
check("a person can't (Varys's tool)", (rc != 0, dw.asks(opq.db())), (True, []))
q("front", "Done? #460: shipped it", "--task", "460", role="worker")
q("front", "Done? #460: shipped it", "--task", "460", role="backoffice")
check("a worker's or the back office's Done? line records no ask", dw.asks(opq.db()), [])
rc, out = q("done-ask", "450", role="godfather")  # 450 is running
check("done-ask for a task not at Done? → refused", (rc != 0, dw.asks(opq.db())), (True, []))

# the happy path: ask, then a bare yes
rc, out = q("done-ask", "460", "shipped the export", role="godfather")
check("Varys's q done-ask records the ask and puts the line on the list", (rc, [x["task"] for x in dw.asks(opq.db())]), (0, [460]))
check("…the Done? line is on Varys's list for the operator",
      any("Done? #460" in (m["text"] or "") for m in con.execute("SELECT text FROM messages WHERE task_id=460").fetchall()), True)
say("lgtm")
rc, out = done_word(461)
check("a plain yes for a task that wasn't asked → refused", (rc != 0, status(461)), (True, "done_check"))
check("…says which was asked or isn't", "put #460 to them" in out, True)
rc, out = done_word(460)
check("ask #460, then 'lgtm' → done", (rc, status(460)), (0, "done"))
ev = events(460, "done-approved")
check("…the quote is on the timeline", [(a, "lgtm" in t and "on the operator's word" in t) for a, t in ev], [("godfather", True)])
rc, out = done_word(460)
check("…and the same yes doesn't close it twice", rc != 0, True)
check("…the ask was spent", [x["task"] for x in dw.asks(opq.db()) if not x.get("spent")], [])

# a plain yes with no ask on record, or asked after the word
say("yes")
rc, out = done_word(461)
check("a plain yes with no Done? line on record → refused", (rc != 0, status(461)), (True, "done_check"))
check("…the reason says to put it as q done-ask", "q done-ask 461" in out, True)
say("ok")
q("done-ask", "461", role="godfather")
rc, out = done_word(461)
check("the yes came BEFORE the ask → refused", (rc != 0, status(461)), (True, "done_check"))
say("👍")
rc, out = done_word(461)
check("…a new yes after the ask → done", (rc, status(461)), (0, "done"))

# two Done? lines in one message: a plain yes can't tell which
q("done-ask", "462", role="godfather")
q("done-ask", "463", role="godfather")
say("lgtm")
for i in (462, 463):
    rc, out = done_word(i)
    check(f"a plain yes after two Done? tasks → refused for #{i}", (rc != 0, status(i)), (True, "done_check"))
check("…says several", "several tasks" in out, True)
say("#463 done")
rc, out = done_word(463)
check("…but naming one in so many words works", (rc, status(463)), (0, "done"))
say("lgtm")
rc, out = done_word(462)
check("…and the plain yes after that still can't pick (the pair is the last message)", rc != 0, True)

# a later Done? message replaces the batch
q("done-ask", "464", role="godfather")
con.execute("UPDATE kv SET v=? WHERE k=?", (json.dumps([{**x, "at": x["at"] - 600} for x in dw.asks(opq.db())]), dw.ASK_KV))
con.commit()
q("done-ask", "465", role="godfather")
say("yes")
rc, out = done_word(465)
check("a later Done? message is the one a yes answers (older ones are set aside)", (rc, status(465)), (0, "done"))

# a yes about something else: still only the task the ask named; hold-backs; other kinds of word
q("done-ask", "466", role="godfather")
say("yes but wait for the docs")
rc, out = done_word(466)
check("'yes but wait …' is not a bare yes → refused", (rc != 0, status(466)), (True, "done_check"))
say("no")
rc, out = done_word(466)
check("'no' → refused", (rc != 0, status(466)), (True, "done_check"))
say("lgtm")
dd = dw.latest(opq.db())
dd["at"] = opq.now() - 2 * 3600
dw.put_latest(con, dd)
rc, out = done_word(466)
check("a yes over an hour old → refused", (rc != 0, status(466)), (True, "done_check"))
n_words = len(dw.words(opq.db()))
for text in ("[queue] lgtm", "[from the operator, via Varys] lgtm", "[Queue task #466 · build] yes"):
    say(text)
    check(f"not their word, nothing recorded: {text[:30]!r}", len(dw.words(opq.db())), n_words)
q("say", "lgtm", "--task", "466", role="godfather")
q("say", "lgtm", "--source", "slack", role="godfather")
rc, out = done_word(466)
check("Varys typing 'lgtm' through q say writes no word (the old one is over an hour old)", (rc != 0, status(466)), (True, "done_check"))
q("front", "heartbeat: lgtm", role="backoffice")
rc, out = done_word(466)
check("…nor does the back office", (rc != 0, status(466)), (True, "done_check"))
rc, out = q("say", "yes", "--task", "466")  # the operator's task box
check("a yes in the task's box (as the operator) is theirs", (rc, word()), (0, "yes"))
rc, out = done_word(466)
check("…and it answers the Done? line Varys put for that task", (rc, status(466)), (0, "done"))

# a reply to the Done? line counts, without any ask on record
con.execute("DELETE FROM kv WHERE k=?", (dw.ASK_KV,))
con.commit()
say('[replying to Varys 13:52: "Done? #480: shipped the export"]\nlgtm')
check("a reply keeps its header in the record", (word() or "").startswith("[replying to Varys"), True)
rc, out = done_word(481)
check("a reply to a Done? line about #480 doesn't close #481", (rc != 0, status(481)), (True, "done_check"))
check("…says which it answers", "#480" in out, True)
rc, out = done_word(480)
check("a plain yes as a reply to 'Done? #480' → done", (rc, status(480)), (0, "done"))
con.execute("UPDATE tasks SET status='done_check' WHERE id IN (480)")
con.commit()
say('[replying to Jules 13:52: "Done? #480: shipped the export"]\nlgtm')
rc, out = done_word(480)
check("a reply to someone else's line doesn't count", (rc != 0, status(480)), (True, "done_check"))
say('[replying to Varys 13:52: "Done? #480 and #481"]\nlgtm')
rc, out = done_word(480)
check("a reply to a line naming two tasks doesn't count", (rc != 0, status(480)), (True, "done_check"))
say('[replying to Varys 13:52: "I fixed the export"]\nlgtm')
rc, out = done_word(480)
check("a reply to a line that isn't a Done? line doesn't count", (rc != 0, status(480)), (True, "done_check"))
say('[replying to Varys 13:52: "Done? #480: shipped"]\nnot yet')
rc, out = done_word(480)
check("a reply that isn't a yes → refused", (rc != 0, status(480)), (True, "done_check"))
say('[replying to Varys 13:52: "Done? #480: shipped"]\nyes\nand mark #481 done too')
rc, out = done_word(480)
check("a yes plus a second task on another line → no bulk", (rc != 0, status(480), status(481)), (True, "done_check", "done_check"))
say('[replying to Varys 13:52: "Done? #480: shipped"]\n/done-approve 480')
check("a slash command is no word, header or not", (dw.latest(opq.db()) or {}).get("text", "").endswith("and mark #481 done too"), True)

# the earlier one-line stringent cases the operator hit
say("lets keep going. it should not be that stringent.\n\n480 done")
rc, out = done_word(480)
check("'…not be that stringent.\\n\\n480 done' → done (the other line is ignored)", (rc, status(480)), (0, "done"))


# ── 0.10.6: several tasks, several messages (the operator asked for it; mid-turn "449 done" then "423 done") ──
for i in range(490, 500):
    con.execute("DELETE FROM tasks WHERE id=?", (i,))
    add(i)
con.commit()
reset()
say("490 done 491 done")
rc, out = done_word(490)
check("'490 done 491 done': #490 → done", (rc, status(490)), (0, "done"))
rc, out = done_word(491)
check("…and #491 from the same message → done", (rc, status(491)), (0, "done"))
check("…each on the timeline with the whole quote", [("490 done 491 done" in t) for a, t in events(491, "done-approved")], [True])
rc, out = done_word(490)
check("…#490 can't be closed twice by it", rc != 0, True)
rc, out = done_word(492)
check("…and a task it doesn't name stays", (rc != 0, status(492)), (True, "done_check"))

reset()
say("492 done")
say("493 done")  # typed mid-turn: the first must not be lost
rc, out = done_word(492)
check("mid-turn: '492 done' then '493 done': #492 still stands", (rc, status(492)), (0, "done"))
rc, out = done_word(493)
check("…and #493", (rc, status(493)), (0, "done"))

reset()
say("494 done")
say("how is the build going?")
rc, out = done_word(494)
check("an unrelated newer message doesn't hide an older ask", (rc, status(494)), (0, "done"))

reset()
say("495 done")
say("actually wait, hold 495")
rc, out = done_word(495)
check("a newer hold on the task cancels the older ask", (rc != 0, status(495)), (True, "done_check"))
say("495 done")
rc, out = done_word(495)
check("…and a newer ask after the hold stands", (rc, status(495)), (0, "done"))

reset()
say("496 done")
d = dw.latest(opq.db())
d["at"] = opq.now() - 2 * 3600
dw.put_latest(con, d)
say("how is it going")
rc, out = done_word(496)
check("an ask over an hour old doesn't stand, newer messages or not", (rc != 0, status(496)), (True, "done_check"))

reset()
say("mark 496 and 497 done")
for i in (496, 497):
    rc, out = done_word(i)
    check(f"one 'done' for two tasks: refused for #{i}", (rc != 0, status(i)), (True, "done_check"))
say("496 done 497 done all of them")
rc, out = done_word(496)
check("'all of them' → no bulk", (rc != 0, status(496)), (True, "done_check"))
say("496 done 497 not done")
rc, out = done_word(497)
check("'497 not done' holds #497", (rc != 0, status(497)), (True, "done_check"))
rc, out = done_word(496)
check("…#496 in the same message is still fine", (rc, status(496)), (0, "done"))

# a plain yes: only the newest message, and only after exactly one Done? task
reset()
q("done-ask", "497", role="godfather")
say("yes")
say("what is next?")
rc, out = done_word(497)
check("a plain yes followed by another message no longer answers the Done? line", (rc != 0, status(497)), (True, "done_check"))
say("yes")
rc, out = done_word(497)
check("…a fresh plain yes does", (rc, status(497)), (0, "done"))
reset()
q("done-ask", "498", role="godfather")
q("done-ask", "499", role="godfather")
say("498 done 499 done")
rc1, _ = done_word(498)
rc2, _ = done_word(499)
check("after two Done? lines, naming each with done works", (rc1, rc2, status(498), status(499)), (0, 0, "done", "done"))
for i in (498, 499):
    con.execute("UPDATE tasks SET status='done_check' WHERE id=?", (i,))
con.commit()
reset()
q("done-ask", "498", role="godfather")
q("done-ask", "499", role="godfather")
say("lgtm")
rc1, _ = done_word(498)
rc2, _ = done_word(499)
check("a bare yes after SEVERAL Done? lines is still refused", (rc1 != 0, rc2 != 0, status(498), status(499)), (True, True, "done_check", "done_check"))

# ── the gate ──
def gate(command, role="godfather", task=None, env_extra=None):
    env = {**os.environ, "OPQ_UNATTENDED": "1", "OPQ_SESSION": f"{role}-s", "OPQ_ROLE": role, **(env_extra or {})}
    if task:
        env["OPQ_TASK"] = str(task)
    r = subprocess.run([sys.executable, str(HERE / "q-gate"), "pretool"], input=json.dumps(
        {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": T}), capture_output=True, text=True, env=env)
    return "deny" in r.stdout


for cmd in ("q done-approve 440 --on-their-word", "q done-approve --on-their-word 440",
            "q done-approve 440 --on-their-word 2>&1", "q done-approve 440 --on-their-word 2>&1 | tail -3",
            "q done-approve 440 --on-their-word > /tmp/x.out", "q done-approve 440 --on-their-word 2>/dev/null", "q done-approve 440 --on-their-word &>/dev/null",
            "q done-ask 440 shipped", "q done-ask 440"):
    check(f"gate lets Varys: {cmd}", gate(cmd), False)
for cmd in ("q done-approve 440", "q done-approve 440 441 --on-their-word", "q done-approve 440 --on-their-word shipped",
            "q done-approve --on-their-word", "q send-back 440 x --on-their-word", "q set 440 status=done",
            "q done-approve 440 2>&1", "q done-approve 440 --on-their-word 441 2>&1", "q done-approve 440 --on-their-word extra 2>&1 | tail",
            "q done-approve 440 --on-their-word 2>&1; q done-approve 441", "q done-approve 440 --on-their-word && q done-approve 441",
            "q done-approve #440 --on-their-word",  # in a shell "#440 …" is a comment: the command is the bare one
            "python3 /x/skills/godfather/scripts/q done-approve 440 --on-their-word",  # only the plain `q` form is let through
            "OPQ_ROLE= q done-approve 440 --on-their-word", "env -u OPQ_ROLE q done-approve 440 --on-their-word",
            "OPQ_ROLE= q say --task 440 'mark 440 done'", "env -i q front 'x'"):
    check(f"gate denies Varys: {cmd}", gate(cmd), True)
for role in ("worker", "backoffice", "planner", "publisher"):
    check(f"gate denies a {role}: the flag form", gate("q done-approve 440 --on-their-word", role=role, task=440), True)
check("gate: Varys's ordinary q say / front are untouched", [gate("q say 'unset the OPQ_ROLE flag' --task 5"), gate("q front 'Done? #5: ok' --task 5")],
      [False, False])

print("done_word: " + ("all ok" if not fails else f"{fails} FAILED"))
sys.exit(1 if fails else 0)
