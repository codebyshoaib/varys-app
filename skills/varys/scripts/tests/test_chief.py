#!/usr/bin/env python3
"""The chief of staff as a whole: the focus, stalled goals, the day's plan, meetings, drafts, the two briefs, what may interrupt, and the wall between work and
personal in every place something leaves by. A stand-in Slack, calendar, Gmail and model; made-up people. Nothing may be sent: each test run ends by checking
that no message, mail or invite went out. Run: tests/run-unit.sh test_chief"""
import os as _o, pwd as _pw, sys as _s  # #430 home guard: tests write fake logins under HOME, so never a real one
_h, _sb = _o.path.realpath(_o.environ.get("HOME") or "/nonexistent"), _o.path.realpath(_o.environ.get("SANDBOX") or "/nonexistent")
if not _o.environ.get("SANDBOX") or not (_h + "/").startswith(_sb + "/") or _h == _o.path.realpath(_pw.getpwuid(_o.getuid()).pw_dir):
    raise SystemExit("REFUSING to run %s: it writes fake logins under HOME (%s). Run it in a sandbox: tests/sandbox.sh python3 %s (or tests/run-unit.sh <name>)" % (_s.argv[0], _h, _s.argv[0]))
import contextlib
import importlib.machinery
import importlib.util
import io
import json
import os
import re
import sys
import tempfile
import time
from pathlib import Path

T = Path(tempfile.mkdtemp())
for k in ("OPQ_ROLE", "OPQ_TASK", "OPQ_SESSION", "OPQ_UNATTENDED", "SLACK_TOKEN_FILE"):
    os.environ.pop(k, None)
os.environ.update(OPQ_DB=f"{T}/q.db", OPQ_STATE=f"{T}/state", OPQ_CONFIG=f"{T}/config", OPQ_DATA=str(T), OPQ_NO_KICK="1", SLACK_TOKEN_FILE=f"{T}/slack.env", OPQ_ACTOR="operator")
HERE = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(HERE), str(HERE / "tests")]
CONFIG = Path(f"{T}/config")
BASE = (f"ACCOUNTS=main={T}/main\nGODFATHER_ACCOUNT=main\nPRESET=engineer\nCOS=on\nCOS_ME=Pat Operator,Pat\nOFF_HOURS=19:00-09:30\nOFF_DAYS=Sat,Sun\n"
        "COS_FOCUS=Focus Time\nCOS_EXPLORE=Exploring\nCOS_VIP=Kim Example\nCOS_CAREFUL=client.example.org\n")
CONFIG.write_text(BASE)
import opq  # noqa: E402
import opq_brief as brief  # noqa: E402
import opq_cal as cal  # noqa: E402
import opq_climb as climb  # noqa: E402
import opq_commit as com  # noqa: E402
import opq_cos as cos  # noqa: E402
import opq_draft  # noqa: E402
import opq_focus as focus  # noqa: E402
import opq_gather as ga  # noqa: E402
import opq_lists as L  # noqa: E402
import opq_meet as meet  # noqa: E402
import opq_prep as prep  # noqa: E402
import opq_push as push  # noqa: E402
import opq_reply as reply  # noqa: E402
import opq_slack  # noqa: E402
import opq_wall as wall  # noqa: E402
from fake_slack import FakeSlack  # noqa: E402

fails = n_checks = 0


def check(name, ok, got=None):
    global fails, n_checks
    n_checks += 1
    if not ok:
        fails += 1
        print(f"FAIL {name}" + (f": got {got!r}" if got is not None else ""))


def refused(f, *a, **k):
    try:
        f(*a, **k)
    except ValueError as e:
        return str(e)
    return ""


CLOCK = [0.0]
opq.now = lambda: CLOCK[0]


def at(day, hhmm="12:00"):
    """A time on that day, and the clock there."""
    CLOCK[0] = time.mktime(time.strptime(f"{day} {hhmm}", "%Y-%m-%d %H:%M"))
    return CLOCK[0]


MON, TUE, WED, THU, FRI, SAT = (f"2027-02-{d:02}" for d in (8, 9, 10, 11, 12, 13))
fs = FakeSlack()
fs.user_scopes += ["im:history"]
fs.start()
Path(f"{T}/slack.env").write_text(f"SLACK_USER_TOKEN={fs.user_token}\nSLACK_BOT_TOKEN={fs.bot_token}\n")
os.chmod(f"{T}/slack.env", 0o600)
os.environ["OPQ_SLACK_API"] = fs.base
ME, SAM, KIM, OTHER = "UOPERATOR1", "UEXAMPLE01", "UEXAMPLE02", "UEXAMPLE03"
con = opq.db()

# stand-ins for every way out
pushed, gmail, calls, told = [], [], [], []
push.notify = lambda c, kind, title, body="", *a, **k: pushed.append((kind, title, body)) or 1
opq_draft.new = lambda c, body, reply=None, account="work": gmail.append(("new", body["text"], reply, account)) or {"draft": f"g{len(gmail)}"}
opq_draft.edit = lambda c, i, body, account="work": gmail.append(("edit", body["text"], i, account)) or {"draft": i}
opq.tell_operator = lambda text, *a, **k: told.append(text) or True
EVENTS = {}


def google(method, path, params=None, body=None):
    calls.append((method, path, params, body))
    if method == "GET" and "/events/" in path:
        return EVENTS.get(path.rsplit("/", 1)[1], {"id": "x"})
    return {"items": []}


cal.call = google
cal.logged_in = lambda: True
cal.pull = lambda c, now=None: 0


def event(i, title, day, a, b, guests=0, kind=""):
    s, e = (time.mktime(time.strptime(f"{day} {x}", "%Y-%m-%d %H:%M")) for x in (a, b))
    con.execute("INSERT OR REPLACE INTO cal_events VALUES (?,?,?,?,?,?,?,?,?)", (i, title, s, e, 0, 0, guests, kind, opq.now()))
    opq.kv_set(con, "cal_pulled_at", opq.now())


asked = []


def model(**answers):
    """Answers by what is asked: full, lead, write, pattern, own, around. A value, or a function of the prompt."""
    def run(text, name):
        kind = ("full" if text.startswith("Prepare ") else "lead" if "leads the project" in text else "write" if text.startswith("Write a short message") else "pattern" if "ONE bigger thing" in text
                else "around" if "isn't part of" in text else "own")
        asked.append((kind, name, text))
        a = answers.get(kind, {"own": {"commitments": [], "done": [], "incoming": []}, "around": {"openings": [], "topics": []}, "write": {"text": "Hi, how is it going with this?", "missing": None, "promise": None, "due": None},
                               "full": {"last": [], "ask": []}, "lead": {"people": [], "decisions": [], "clear": []}, "pattern": {"opening": None}}[kind])
        a = a(text) if callable(a) else a
        return {"result": json.dumps(a), "total_cost_usd": 0.001, "usage": {"input_tokens": 10, "output_tokens": 5}}
    return run


SECRET = "zebrafish"   # every personal thing below carries this word: it may never show on the work side

# ── working days ──
at(WED)
check("a working day, and a day off", brief.working() and not brief.working(at(SAT)))
check("working days are counted over a weekend", brief.workdays(at(FRI), at("2027-02-15")) == 1 and brief.workdays(at(MON), at(FRI)) == 4, brief.workdays(at(FRI), at("2027-02-15")))
check("the brief's times", brief.at("morning", at(WED)) == at(WED, "09:30") and brief.at("evening", at(WED)) == at(WED, "18:00"))

# ── goals and the week ──
at("2027-01-04", "10:00")
L.add_goal(con, f"Finish the {SECRET} course", due="2027-03-20")
L.add_goal(con, "Launch the reading pilot", due="2027-06-30")
slug = con.execute("SELECT slug FROM lists WHERE goals=1").fetchone()["slug"]
lst = con.execute("SELECT * FROM lists WHERE goals=1").fetchone()
L.add_item(con, lst, f"Read the {SECRET} book", due="2027-02-10", under=1)
L.add_item(con, lst, "Choose the schools", due="2027-02-12", under=2)
at(MON, "09:00")
check("a goal nobody gave a side counts as personal", all(g["side"] == "personal" for g in focus.goals(con)))
wall.put(con, "goal", f"{slug}:2", "work")
gs = {g["n"]: g for g in focus.goals(con)}
check("nothing done for a month: both stand still", gs[1]["stalled"] and gs[2]["stalled"], gs)
g = focus.stalled(con)
check("one is asked about, the nearest end first", g and g["n"] == 1)
i1, _ = com.add(con, "mine", "send the budget sheet", "Sam Example", "2027-02-10", "work", "kept")
ps = focus.propose(con)
check("three proposals at most, both sides among them, each with a reason", 2 <= len(ps) <= 3 and {p["side"] for p in ps} == {"work", "personal"} and all(p["why"] for p in ps), ps)
check("proposals are made once a week", [p["id"] for p in focus.propose(con)] == [p["id"] for p in ps])
check("nothing picked: asked on the first working day, and on the next, then no more", focus.ask_now(con, at(MON, "09:30")) and focus.ask_now(con, at(TUE, "09:30")) and not focus.ask_now(con, at(WED, "09:30")))
at(MON, "10:00")
focus.choose(con, [next(p["id"] for p in ps if p["ref"] == f"C{i1}")])
focus.choose(con, text="Agree the pilot's schools", side="work")
focus.choose(con, text=f"Two {SECRET} evenings", side="personal")
check("a fourth is refused", "at most" in refused(focus.choose, con, text="one more"))
check("once picked, not asked again", not focus.ask_now(con, at(TUE, "09:30")))
at("2027-02-15", "09:30")
check("last week's unreached ones come first next week", focus.candidates(con)[0]["why"].startswith("picked last week"))
at(WED, "09:30")
check("starting again gives the next step a day", "11 Feb" in focus.answer(con, slug, 1, "start") and next(g for g in focus.goals(con) if g["n"] == 1)["next"]["due"] == THU)
check("its end can be moved", "1 May" in focus.answer(con, slug, 1, "move", "1 May"))
check("asked about, a goal is left alone for a week", (focus.stalled(con) or {}).get("n") != 1)
check("moving needs a day", "which day" in refused(focus.answer, con, slug, 1, "move"))
L.add_goal(con, "Learn to sail", due="2027-02-20")
sail = con.execute("SELECT n FROM list_items WHERE text='Learn to sail'").fetchone()[0]
L.set_status(con, slug, [sail], "drop")
check("a goal dropped for good isn't asked about", not focus.aside(con))
note = lambda w: con.execute("UPDATE list_items SET waiting_on=? WHERE n=? AND list_id=(SELECT id FROM lists WHERE slug=?)", (w, sail, slug))  # noqa: E731
note("you (set aside 9 Feb, restart 1 March 2027)")
check("nor one set aside until a day", not focus.aside(con))
note("you (set aside 9 Feb + no restart date)")
g = focus.stalled(con)
check("one set aside with no day to start again is, though it isn't open", g and g["n"] == sail and "set aside since" in focus.stalled_words(g) and not [x for x in focus.goals(con) if x["n"] == sail], g)
check("… and is no proposal for the week", not any(c["ref"] == f"goal:{slug}:{sail}" or "sail" in c["text"] for c in focus.candidates(con)))
check("moving it needs a day, and changes nothing without one", "which day" in refused(focus.answer, con, slug, sail, "move") and focus.aside(con))
focus.answer(con, slug, sail, "start")
check("started again, it is open with a day", not focus.aside(con) and next(x for x in focus.goals(con) if x["n"] == sail)["due"] == THU)
L.set_status(con, slug, [sail], "drop")
note("you (paused)")
focus.answer(con, slug, sail, "drop")
check("dropped for good, it isn't asked about again", not focus.aside(con) and not any(x["n"] == sail for x in focus.goals(con)))

# ── the day's plan ──
event("e1", "Focus Time", WED, "10:00", "12:00")
event("e2", "Exploring", WED, "14:00", "15:00")
event("e3", "Reading sync", WED, "11:00", "11:30", 3)
con.execute("INSERT INTO openings(key, kind, what, why, step, link, place, side, score, at) VALUES ('o1','manual','The import is run by hand each night.','You wrote it.','Look at the script.','https://example.slack.com/archives/CGENERAL01/p1','#general','work',5,?)", (opq.now(),))
op = dict(con.execute("SELECT * FROM openings").fetchone())
pl = focus.plan(con, at(WED, "09:30"), op)
words = "\n".join(x["text"] for x in pl["lines"])
check("the focus block holds the promise due today first, then the week's focus", re.search(r"10:00–12:00 focus: send the budget sheet.*; Agree the pilot", words), words)
check("the exploring block holds the opening", "14:00–15:00 exploring: The import" in words)
check("what is personal is for the evening, and marked so", any(SECRET in x["text"] and x["side"] == "personal" and "evening" in x["text"] for x in pl["lines"]))
for k in range(3):
    com.add(con, "mine", ["write the training outline", "review the partner contract", "order the tablets"][k], "Kim Example", WED, "work", "kept")
pl = focus.plan(con, at(WED, "09:30"), op)
check("what doesn't fit is named", pl["left"] == 3 and "Doesn't fit today" in pl["lines"][-1]["text"], pl)
check("no block is added unless it is set", focus.add_block(con, at(WED, "09:30"), at(WED, "18:00")) == "" and not [c for c in calls if c[0] == "POST"])
CONFIG.write_text(BASE + "COS_BLOCK_MIN=60\n")
said = focus.add_block(con, at(WED, "09:30"), brief.at("evening", opq.now()))
post = [c for c in calls if c[0] == "POST"]
check("set, one private hour goes in the first free gap, with no guests and nobody told", len(post) == 1 and "12:00–13:00" in said and post[0][3]["visibility"] == "private" and "attendees" not in post[0][3] and post[0][2] == {"sendUpdates": "none"}, (said, post))
check("… once a day", focus.add_block(con, opq.now(), brief.at("evening", opq.now())) == "" and len([c for c in calls if c[0] == "POST"]) == 1)
eid = post[0][3]["id"]
EVENTS[eid] = {"id": eid, "attendees": [{"email": "kim@example.com"}], "extendedProperties": {"private": {"godfather": "1", "godfather_kind": "focus"}}}
check("one that has guests by now isn't removed", "left alone" in refused(focus.rm_block, con) and not [c for c in calls if c[0] == "DELETE"])
EVENTS[eid].pop("attendees")
check("its own block can go", focus.rm_block(con) == "removed" and [c[1] for c in calls if c[0] == "DELETE"] == [f"/calendars/primary/events/{eid}"])
CONFIG.write_text(BASE)

# ── meetings ──
at(WED, "09:15")
check("own blocks aren't meetings", [m["title"] for m in meet.today(con)] == ["Reading sync"])
for d in ("2027-02-03", "2027-02-05", "2027-02-08"):
    con.execute("INSERT INTO meetings(key, title, at, mins, link, items) VALUES (?,?,?,?,?,?)", (f"mail:{d}", "Daily Huddle Pilot", at(d, "11:25"), 20, "https://notes.example.org/1", json.dumps(
        [{"who": "Sam Example", "what": "list the schools without tablets", "due": "2027-02-09", "mine": False}, {"who": "Kim Example", "what": "call the district office", "due": None, "mine": False}])))
at(WED, "09:15")
ask = meet.missing(con)
check("a meeting known only from its notes is asked about, with the time it seems to run", len(ask) == 1 and ask[0]["hhmm"] == "11:00", ask)
check("… and isn't counted before their yes", len(meet.today(con)) == 1)
cos.act(con, {"action": "meeting", "title": "Daily Huddle Pilot", "yes": True, "at": "11:30", "days": "mon-fri"})
check("after their yes it is there, marked as not on the calendar", [m["title"] for m in meet.today(con) if m["known"]] == ["Daily Huddle Pilot"] and not meet.missing(con))
cos.act(con, {"action": "lead", "name": "Reading pilot", "meeting": "Daily Huddle Pilot", "people": ["Sam Example", "Kim Example"]})
check("a project they lead is known by its meeting", (meet.lead_of(con, "Daily huddle: Pilot") or {}).get("name") == "Reading pilot")
fs.post("CPROJECT01", KIM, "The district office asks for a letter first, I'm stuck on that.", at(TUE, "15:00"))
at(WED, "09:15")
c = opq_slack.Client()
m = next(m for m in meet.today(con) if m["known"])
b = meet.prepare(con, m, model(lead={"people": [{"name": "Kim Example", "state": "blocked", "line": "waits for a letter to the district", "ask": "Who should sign it, in your view?"}], "decisions": ["Start with fewer schools?"], "clear": []}), c)
people = {p["name"]: p for p in b["people"]}
check("a leader's brief: each person, with a question", b["size"] == "leader" and people["Kim Example"]["state"] == "blocked" and "your view" in people["Kim Example"]["ask"], b)
check("who has something open and said nothing for two days is quiet, by count and not by the model", people["Sam Example"]["state"] == "quiet" and people["Sam Example"]["important"] and "schools without tablets" in people["Sam Example"]["line"], people["Sam Example"])
check("open decisions ask for their views", any("fewer schools" in x["text"] for x in b["lines"]))
check("the stronger model writes it", asked[-1][:2] == ("lead", "sonnet"))
b0 = meet.leader(con, meet.leads(con)[0], "Daily Huddle Pilot", {}, lambda t, n: "no json")
check("without a model it still says who owes what", len(b0["people"]) == 2 and all(p["ask"] and p["state"] != "quiet" for p in b0["people"]), b0)
com.add(con, "theirs", "share the test results", "Kim Example", None, "work", "kept")
t2 = meet.prepare(con, {"id": "", "title": "Reading sync", "start": opq.now() + 3600}, model(), c, who=[{"name": "Kim Example", "addr": "kim@example.com", "out": False, "new": False}])
check("a regular sync gets two lines", t2["size"] == "two" and len(t2["lines"]) == 2 and "You owe: " in t2["lines"][0]["text"] and "share the test results" in t2["lines"][1]["text"], t2)
src = [{"text": "They want the price by Friday.", "link": "https://mail.example.org/1", "at": at(TUE), "from": "mail from Lee Client"}]
at(WED, "09:15")
who = [{"name": "Lee Client", "addr": "lee@client.example.org", "out": True, "new": True}]
f = meet.full(con, {"id": "", "title": "Client call"}, who, src, model(full={"last": [{"text": "They wait for a price.", "src": 1}, {"text": "They are angry.", "src": 9}], "ask": ["Ask who decides."]}))
ft = "\n".join(x["text"] for x in f["lines"])
check("a full brief: who is new, and facts with source and date", "Lee Client (first time)" in ft and "(mail from Lee Client, 9 Feb)" in ft and "Ask: Ask who decides." in ft, ft)
check("a fact with no source is left out", "angry" not in ft)
check("someone from outside: full", meet.size_of(con, {"title": "Client call"}, who) == "full")
check("nothing found is said", "Nothing found" in meet.full(con, {"id": "", "title": "X"}, who, [], model())["lines"][-1]["text"])

# ── drafts ──
p0 = fs.post("DOPSAM0001", SAM, "Can we start the pilot with five schools?", at(WED, "09:00"))
at(WED, "09:20")
con.execute("INSERT INTO incoming(key, source, who, addr, place, link, thread, about, grp, side, at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (f"DOPSAM0001:{p0}", "slack", "Sam Example", SAM, "DM", "https://example.slack.com/archives/DOPSAM0001/p1", "DOPSAM0001", "asks if five schools are fine", "reply", "work", at(WED, "09:00")))
com.add(con, "mine", f"bring the {SECRET} cake", "Sam Example", WED, "personal", "kept")
at(WED, "09:20")
asked.clear()
n = reply.replies(con, model(write={"text": "Five is fine. I'll send the list by Friday.", "missing": "which five", "promise": "send the list of schools", "due": FRI}), c)
d = reply.rows(con)[0]
check("a reply is drafted, and says what is missing", n == 1 and d["text"].startswith("Five is fine") and d["missing"] == "which five" and d["via"] == "slack", d)
check("the prompt of a work draft has nothing personal", asked and SECRET not in asked[0][2])
check("the message is read again for the draft, not kept", "five schools?" in asked[0][2] and not con.execute("SELECT 1 FROM incoming WHERE about LIKE '%five schools?%'").fetchone())
check("one draft a message", reply.replies(con, model(), c) == 0)
check("whoever writes a message is told today's date", time.strftime("%Y-%m-%d", time.localtime(opq.now())) in next(t for k, _, t in asked if k == "write"))
con.execute("SAVEPOINT talk")
for k, a in (("slack:DTALK:1", 300), ("slack:DTALK:2", 200), ("slack:DTALK:3", 100)):
    con.execute("INSERT INTO incoming(key, source, who, place, thread, about, grp, side, at) VALUES (?,'slack','Sam Talker','a DM','DTALK:',?,'reply','work',?)", (k, k, opq.now() - a))
w = [m["key"] for m in reply.waiting(con, "reply", 0) if m["who"] == "Sam Talker"]
check("three messages in one conversation are one answer, to the newest", w == ["slack:DTALK:3"], w)
i3 = con.execute("SELECT id FROM incoming WHERE key='slack:DTALK:3'").fetchone()[0]
d3 = reply._keep(con, "reply", f"M{i3}", "slack", "Sam Talker", None, None, "work", "asks", {"text": "On it."})
check("… and none waits beside its draft", not [m for m in reply.waiting(con, "reply", 0) if m["who"] == "Sam Talker"])
reply.sent(con, d3)
check("sent, all three are answered", {r[0] for r in con.execute("SELECT state FROM incoming WHERE who='Sam Talker'")} == {"answered"})
con.execute("ROLLBACK TO talk")
con.execute("RELEASE talk")
check("a yes is to the exact text", "changed" in refused(reply.approve, con, d["id"], "Something else"))
reply.approve(con, d["id"], d["text"])
check("an edit after the yes waits for a new one", reply.edit(con, d["id"], "Five is fine. I'll send the list by Friday!")["state"] == "open")
reply.approve(con, d["id"])
check("an approval sends nothing", not fs.posted and not gmail and reply.get(con, d["id"])["state"] == "approved")
at(WED, "09:40")
reply.notice(con, [{"source": "slack", "conv": "DOPSAM0001", "ts": opq.now(), "text": "Five is fine. I'll send the list by Friday!", "peer": "Sam Example"}])
check("seen in their own messages, it counts as sent, and its promise is kept", reply.get(con, d["id"])["state"] == "sent" and any(x["what"] == "send the list of schools" and x["state"] == "kept" and x["due"] == FRI for x in com.rows(con)))
check("the message it answered no longer waits", con.execute("SELECT state FROM incoming WHERE key LIKE 'DOPSAM%'").fetchone()[0] == "answered")
for k, conv in (("CG:1.0", "CG"), ("CG:2.0", "CG"), ("mail:a", "mail:t1"), ("mail:b", "mail:t2")):
    con.execute("INSERT INTO incoming(key, source, who, place, thread, about, grp, side, at) VALUES (?,?,'Sam Example','x',?,'asks','know','work',?)", (k, "mail" if "mail" in k else "slack", conv, opq.now() - 60))
opened_ = lambda: {r[0] for r in con.execute("SELECT key FROM incoming WHERE state='open'")}  # noqa: E731
reply.notice(con, [{"source": "slack", "conv": "CG", "ts": opq.now(), "text": "good morning all", "peer": ""}])
check("a word in an open channel answers nobody in particular", {"CG:1.0", "CG:2.0"} <= opened_())
reply.notice(con, [{"source": "slack", "conv": "CG:1.0", "ts": opq.now(), "text": "yes", "peer": ""}, {"source": "mail", "conv": "mail:t1", "ts": opq.now(), "text": "yes", "peer": "Sam"}])
check("a thread under a message, and the same mail thread, do", opened_() == {"CG:2.0", "mail:b"}, opened_())
con.execute("DELETE FROM incoming WHERE about='asks'")
con.execute("INSERT INTO incoming(key, source, who, addr, place, link, thread, about, grp, side, at) VALUES ('mail:m1','mail','Lee Client','lee@client.example.org','mail','https://mail.example.org/m1','m1','asks for the price','reply','work',?)", (opq.now(),))
reply._said = lambda m, c=None: ("Lee Client, subject Price:\nWhat does it cost?", "m1")
reply.replies(con, model(), c)
d2 = next(x for x in reply.rows(con) if x["via"] == "mail")
check("a mail's draft is a draft in Gmail, as an answer to that mail", gmail[-1][0] == "new" and gmail[-1][2] == "m1" and d2["gmail"] == "g1")
check("a client is marked", d2["careful"] == "a client or senior", d2["careful"])
reply.edit(con, d2["id"], "It is 5 dollars a school.")
check("an edit reaches the Gmail draft", gmail[-1][:3] == ("edit", "It is 5 dollars a school.", "g1"))
check("dropped, the Gmail draft stays", "stays in your Gmail" in cos.act(con, {"action": "draft-drop", "id": d2["id"]}) and len(gmail) == 2)

# ── chasers ──
at(MON, "10:00")
k1, _ = com.add(con, "theirs", "send the signed contract", "Kim Example", TUE, "work", "kept")
k2, _ = com.add(con, "theirs", "fix the login page", "Sam Example", None, "work", "spotted")
x = com.get(con, k1)
check("not before the working day after its day", not reply.chase_due(x, at(TUE, "18:00")) and reply.chase_due(x, at(WED, "09:30")) == "draft")
check("a spotted one is never chased", not reply.chase_due(com.get(con, k2), at("2027-03-10")) and "kept on the list" in refused(reply.chase, con, k2))
com.keep(con, k2)
check("with no day: five working days of silence", not reply.chase_due(com.get(con, k2), at(FRI)) and reply.chase_due(com.get(con, k2), at("2027-02-15")) == "draft")
at(WED, "09:30")
con.execute("UPDATE commitments SET state='removed' WHERE what='share the test results'")
n, decide = reply.chasers(con, model(), c)
ch = [x for x in reply.rows(con) if x["kind"] == "chaser"]
check("one chaser is drafted", n == 1 and len(ch) == 1 and ch[0]["ref"] == f"C{k1}", ch)
check("one message a day to one person", reply.written_today(con, "Kim Example") and reply.chase(con, k1, model(), c) is None)
check("a draft nobody sent doesn't count as a reminder", com.get(con, k1)["chased"] == 0)
reply.sent(con, ch[0]["id"])
check("sent, it does, and the next waits a week", com.get(con, k1)["chased"] == 1 and not reply.chase_due(com.get(con, k1), at("2027-02-16")) and reply.chase_due(com.get(con, k1), at("2027-02-17")) == "draft")
con.execute("UPDATE commitments SET chased=2 WHERE id=?", (k1,))
check("after two, the operator decides", reply.chase_due(com.get(con, k1), at("2027-02-17")) == "decide")
fs.post("DOPSAM0001", SAM, "The login page is fixed now.", at("2027-02-15", "08:00"))
at("2027-02-15", "09:30")
check("an answer since: no chaser, a question instead", reply.chase(con, k2, model(), c) is None and com.get(con, k2)["done_hint"])

# ── after the huddle ──
at(WED, "17:45")
opq.kv_set(con, "cos_meetings", json.dumps({"day": WED, "list": [{"title": "Daily Huddle Pilot", "start": 1, "lines": [], "size": "leader", "project": "Reading pilot", "people": b["people"]}]}))
con.execute("DELETE FROM cos_drafts WHERE kind='chaser'")
con.execute("INSERT INTO meetings(key, title, at, mins, link, items) VALUES ('mail:today','Daily Huddle Pilot',?,20,'x',?)", (at(WED, "11:25"), json.dumps([{"who": "Kim Example", "what": "send the letter and call the district office", "due": None, "mine": False}])))
at(WED, "17:45")
n = brief.after_huddles(con, opq.now(), model(), c)
ups = [x for x in reply.rows(con) if x["kind"] == "update"]
check("still open after the huddle: one request is drafted; what was answered there isn't asked again", n == 1 and [u["who"] for u in ups] == ["Sam Example"], ups)
check("it is worded as a question on their project, not as a promise", "doesn't say they promised" in asked[-1][2] or any("doesn't say they promised" in a[2] for a in asked))
check("… and once a day", brief.after_huddles(con, opq.now(), model(), c) == 0)

# ── the briefs ──
com.add(con, "mine", "book the training room", "Sam Example", None, "work", "spotted", "slack", "https://example.slack.com/archives/DOPSAM0001/p9", "I'll book the room for the training.")
L.set_due(con, slug, next(r["n"] for r in con.execute("SELECT n FROM list_items WHERE text='Choose the schools'")), WED)
ts = at(WED, "09:30")
b = brief.build(con, "morning", ts)
t = brief.text(con, b)
heads = [s["head"] for s in b["sections"]]
check("the morning brief's parts", {"Meetings", "Your day", "You owe", "This week", "Goals", "Waiting for you"} <= set(heads), heads)
check("personal things are one line of counts", SECRET not in t and re.search(r"Personal: \d+ items?", t), t)
check("opened, they are there", SECRET in brief.text(con, b, "open"))
check("for the work side they aren't even counted", "Personal" not in brief.text(con, b, "work") and SECRET not in brief.text(con, b, "work"))
check("a repeated personal thing counts once", int(re.search(r"Personal: (\d+)", t)[1]) <= 5, t)
ts = at(WED, "18:00")
e = brief.build(con, "evening", ts)
t = brief.text(con, e)
check("the evening close asks about what was found, with its one sentence and its link", "I'll book the room for the training." in t and "/p9" in t and "Keep, already done, or remove?" in t, t)
check("what was due today and is open has slipped", "Slipped" in t and "send the budget sheet" in t)
check("an opening: why them, and a first step", "Why you: You wrote it." in t and "First step: Look at the script." in t)
check("the stored brief has no quote in it", "book the room for" not in json.dumps(e))
qid = next(x["id"] for x in com.rows(con, ("spotted",)) if x["what"] == "book the training room")
com.remove(con, qid)
check("removed since: the quote is gone from the brief too", "I'll book the room" not in brief.text(con, e, "open"))
con.execute("UPDATE briefs SET posted_at=? WHERE kind='morning' AND day=?", (ts - 30000, WED))
was = next(s["items"] for s in b["sections"] if s["head"] == "Waiting for you")
now_ = brief._since_morning(con, WED, [*was, brief._it("Kim Test: a new question", ref="M999", link="https://example.org/long")])
check("the evening names what is new and counts what the morning named", now_[0]["ref"] == "M999" and sum(x["n"] for x in now_[1:]) == len([x for x in was if x.get("ref")]) and "from this morning still wait" in now_[1]["text"], now_)
check("a line with a number in it counts for that many on the phone", brief.counts({"sections": [{"head": "Waiting for you", "items": now_ + [brief._it("7 more drafts", n=7)]}]}).startswith(f"{sum(x.get('n', 1) for x in now_) + 7} things"))
check("the operator reads \"you\", never OPERATOR", brief.ga._plain_words("asks the OPERATOR to read OPERATOR's sheet", 99) == "asks you to read your sheet")
pushed.clear()
brief.post(con, brief.get(con, "evening"))
check("the phone gets counts, no names and no titles", len(pushed) == 1 and not re.search(f"{SECRET}|Sam|Kim|budget", " ".join(pushed[0])) and re.search(r"\d", pushed[0][2]), pushed)
check("Varys gets one item", len([m for m in opq.front_pending(con) if m["kind"] == "brief"]) == 1)
check("a shown opening isn't shown twice", not brief.openings(con))

# ── what waits, and what doesn't ──
con.execute("DELETE FROM messages")
opq.front_add(con, "plan ready #900", kind="note")
opq.front_add(con, "a red monitor", urgent=True, kind="monitor")
opq.front_add(con, "1 new mail", kind="mail")
at(WED, "12:00")
ms = {m["text"]: m for m in opq.front_pending(con)}
check("between briefs news waits; an urgent line and a watched sender's mail don't", brief.held(ms["plan ready #900"]) and not brief.held(ms["a red monitor"]) and not brief.held(ms["1 new mail"]))
at(SAT, "12:00")
check("on a day off nothing waits", not brief.held(ms["plan ready #900"]))
CONFIG.write_text(BASE.replace("COS=on", "COS=off"))
at(WED, "12:00")
check("switched off, nothing waits and the tick does nothing", not brief.held(ms["plan ready #900"]) and brief.tick(con, opq.now(), lambda c, w: 1 / 0) == [])
CONFIG.write_text(BASE)
os.environ["OPQ_ACTOR"] = "godfather"
buf = io.StringIO()
opq.actor, real_actor = (lambda: "godfather"), opq.actor
with contextlib.redirect_stdout(buf):
    brief.main([], con)
check("q brief hands Varys what waited, once, and not as part of the brief", "plan ready #900" in buf.getvalue() and "not part of the brief" in buf.getvalue() and not [m for m in opq.front_pending(con) if m["text"] == "plan ready #900"])
opq.actor = lambda: "worker"
with contextlib.redirect_stdout(io.StringIO()) as out:
    rc = cos.main(["ok", "D1"], con)
check("a worker can't approve a draft", rc == 1 and "only the operator" in out.getvalue())
opq.actor = real_actor

con.execute("DELETE FROM messages")
con.execute("UPDATE commitments SET changed_at=? WHERE due=?", (at(WED, "09:00"), WED))
now_ = lambda: [m["text"] for m in opq.front_pending(con) if m["kind"] == "cos-now"]  # noqa: E731
brief.due_soon(con, at(WED, "14:00"))
check("due today isn't said before three hours to the close", not now_())
brief.due_soon(con, at(WED, "15:30"))
brief.due_soon(con, at(WED, "15:33"))
got = now_()
check("… then once each, the personal one without its words", any("send the budget sheet" in x for x in got) and len([x for x in got if "Personal: 1 item" in x]) == 1 and SECRET not in " ".join(got) and len(got) == len(set(got)), got)
con.execute("DELETE FROM messages")
opq.kv_set(con, "cos_cal", "")
at(WED, "09:40")
opq.kv_set(con, "cal_pulled_at", opq.now())
brief.meeting_changes(con, opq.now())
check("the first look only learns the day", not now_())
event("e3", "Reading sync", WED, "16:00", "16:30", 3)
event("e4", "Client call", WED, "15:00", "15:30", 2)
event("e5", "Exploring", WED, "17:00", "17:30")
brief.meeting_changes(con, opq.now())
got = now_()
check("a meeting moved, one added; an own block isn't news", len(got) == 2 and any("moved: Reading sync, now at 16:00 (was 11:00)" in x for x in got) and any("new today: Client call at 15:00" in x for x in got), got)
event("e6", f"{SECRET} dentist", WED, "15:30", "16:00")
brief.meeting_changes(con, opq.now())
check("one with nobody else in it has no title outside", any("new today: something of your own at 15:30" in x for x in now_()) and SECRET not in " ".join(now_()), now_())
bb = brief.morning(con, at(WED, "09:41"))
check("… and is Busy in the brief, its title on the personal side", "15:30 Busy" in brief.text(con, bb) and SECRET not in brief.text(con, bb) and "dentist" in brief.text(con, bb, "open"))
con.execute("DELETE FROM cal_events WHERE event_id='e4'")
brief.meeting_changes(con, opq.now())
check("one cancelled", any("cancelled" in x and "Client call" in x for x in now_()))
con.execute("DELETE FROM messages")
fs.post("DOPSAM0001", SAM, "Are you there? This is for the operator.", at(WED, "12:20"))
fs.channels["DOPKIM0001"] = {"name": KIM, "im": True, "bot_in": False, "seen": True}
fs.post("DOPKIM0001", KIM, f"Call me now about the {SECRET} please.", at(WED, "12:25"))
fs.post("CGENERAL01", KIM, "Lunch is ready for everybody in the room.", at(WED, "12:26"))
brief.short_list(con, at(WED, "12:30"), opq.config(), c)
got = now_()
check("someone on the short list gets through: who and where, not the words", len(got) == 1 and "Kim Example wrote to you" in got[0] and SECRET not in got[0], got)
brief.short_list(con, at(WED, "12:33"), opq.config(), c)
check("… looked at every ten minutes, said once", len(now_()) == 1)

# ── the tick ──
con.execute("DELETE FROM briefs")
con.execute("DELETE FROM messages")
opq.kv_set(con, "cos_cal", "")
started = []
go = lambda c, w: started.append(w) or True  # noqa: E731
brief.tick(con, at(WED, "09:10"), go)
check("nothing before its time", not started)
brief.tick(con, at(WED, "09:16"), go)
brief.tick(con, at(WED, "09:19"), go)
check("preparing starts a quarter of an hour before, once", started == ["prepare morning"], started)
r = brief.prepare(con, "morning", model(), c)
pushed.clear()
brief.tick(con, at(WED, "09:28"), go)
check("prepared early, it waits for its time", not pushed)
brief.tick(con, at(WED, "09:31"), go)
brief.tick(con, at(WED, "09:34"), go)
check("out at its time, once", [p[1] for p in pushed] == ["Morning brief"], pushed)
opq.kv_set(con, "cos_looked_at", at(WED, "09:16"))
brief.tick(con, at(WED, "10:40"), go)
check("a look each hour between the briefs", started[-1] == "look")
pushed.clear()
brief.tick(con, at(THU, "09:20"), go)
brief.tick(con, at(THU, "09:45"), go)
check("the preparing died: not given up at once", not pushed)
brief.tick(con, at(THU, "09:55"), go)
check("… then the brief goes out with what is there", [p[1] for p in pushed] == ["Morning brief"], pushed)
pushed.clear()
started.clear()
brief.tick(con, at(FRI, "13:00"), go)
check("a computer that was off prepares it late", started == ["prepare morning"])
started.clear()
brief.tick(con, at("2027-02-15", "16:30"), go)
check("… but not seven hours late", "prepare morning" not in started)
started.clear()
check("no brief on a day off", brief.tick(con, at(SAT, "09:31"), go) == [] and not started)

# ── Monday's bigger opening ──
at(MON, "09:16")
opq.kv_set(con, "cos_profile", "Pat builds small tools that save teams manual work.")
for i, (p, n_) in enumerate((("#general", "the import is re-run by hand"), ("#general", "the import failed again"), ("#project", "numbers are copied by hand from the import"))):
    con.execute("INSERT INTO topic_notes(note, link, place, at) VALUES (?,?,?,?)", (n_, f"https://example.slack.com/{i}", p, opq.now() - 86400))
big = lambda notes: {"opening": {"what": "Two teams repair the import by hand: one robust import would end both.", "why": "You build such tools.", "step": "Ask both what breaks.", "notes": notes}}  # noqa: E731
check("one place only isn't a pattern", ga.pattern(con, model(pattern=big([1, 2]))) == 0)  # newest first: two of one channel
ids = [r["place"] for r in con.execute("SELECT place FROM topic_notes ORDER BY at DESC")]
check("two places are", ga.pattern(con, model(pattern=big([ids.index("#general") + 1, ids.index("#project") + 1]))) == 1 and "#general, #project" in con.execute("SELECT why FROM openings WHERE kind='pattern'").fetchone()[0])
check("the same one doesn't come back", ga.pattern(con, model(pattern=big([ids.index("#general") + 1, ids.index("#project") + 1]))) == 0)
q0 = fs.post("CGENERAL01", SAM, "Does anyone know how to read the audio files in the browser?", at(MON, "08:00"))
at(MON, "17:45")
con.execute("INSERT INTO openings(key, kind, what, why, step, link, place, side, score, at) VALUES ('q','question','Sam asks how to read audio in the browser.','You did it.','Point to your page.',?,'#general','work',4,?)",
            (f"https://example.slack.com/archives/CGENERAL01/p{q0.replace('.', '')}", opq.now()))
check("nobody answered: still an opening", ga.still_open(con, c) == 0)
fs.post("CGENERAL01", OTHER, "Yes, use the decoder we have.", at(MON, "09:00"), thread_ts=q0)
at(MON, "17:45")
check("answered by someone else since: not shown", ga.still_open(con, c) == 1 and not any(o["kind"] == "question" for o in brief.openings(con)))

# ── the page, and the word on it ──
at(WED, "12:00")
con.execute("INSERT INTO cos_drafts(kind, ref, via, who, side, text, about, at, changed_at) VALUES ('reply','M99','mail','Ann Friend','personal',?,?,?,?)", (f"See you at the {SECRET}", f"the {SECRET} party", opq.now(), opq.now()))
con.execute("INSERT INTO incoming(key, source, who, place, about, grp, side, at) VALUES ('mail:p1','mail','Ann Friend','personal mail',?,'reply','personal',?)", (f"about the {SECRET}", opq.now()))
brief.build(con, "morning")
shut, opened = json.dumps(cos.view(con)), json.dumps(cos.view(con, True))
check("the page's answer holds nothing personal until it is opened", SECRET not in shut and "Ann Friend" not in shut and cos.view(con)["personal"].startswith("Personal: "), [k for k, v in cos.view(con).items() if SECRET in json.dumps(v)])
check("opened, it does", SECRET in opened and "Ann Friend" in opened)
places = {"snapshot": "\n".join(com.snapshot_lines(con)), "status": cos.status(con), "brief": brief.text(con, brief.get(con)), "push": brief.counts(brief.get(con)), "inbox": cos._run(con, "inbox", [], {}),
          "drafts": cos._run(con, "drafts", [], {}), "openings prompt": ga.profile(con)}
check("the wall holds in every place", not [k for k, v in places.items() if SECRET in v], [k for k, v in places.items() if SECRET in v])
check("the goals' own morning line stays quiet while the brief has it", climb.morning(con, at(WED, "09:31")) is None)
at(WED, "12:00")
check("a made-up action is refused", "no action" in refused(cos.act, con, {"action": "send", "id": 1}))
i9, _ = com.add(con, "theirs", "translate the poster", "Sam Example", None, "work", "spotted", "slack")
check("keep and remove from the page", cos.act(con, {"action": "keep", "id": i9}).startswith("Kept") and com.get(con, i9)["state"] == "kept")
i9c, _ = com.add(con, "theirs", "wash the office windows", "Kim & Lee Team", None, "work", "untaken", com.HUDDLE, noted=True, said_at=opq.now())
b4 = cos.score(con)
check("nobody's: on the page apart, and in the evening close", [x["id"] for x in cos.view(con)["nobodys"]] == [i9c] and i9c not in {x["id"] for x in cos.view(con)["commitments"]}
      and any(s["head"].startswith("From meetings") for s in brief.evening(con, opq.now())["sections"]))
cos.act(con, {"action": "leave", "id": i9c})
check("left, and put back", com.get(con, i9c)["state"] == "left" and cos.act(con, {"action": "untaken", "id": i9c}).startswith("Nobody") and com.get(con, i9c)["state"] == "untaken")
cos.act(con, {"action": "keep", "id": i9c})
check("followed up: kept, and the score doesn't move", com.get(con, i9c)["state"] == "kept" and cos.score(con) == b4, cos.score(con))
i9b, _ = com.add(con, "theirs", "print the badges", "Sam Example", None, "work", "spotted", "slack")
was = cos.score(con)
cos.act(con, {"action": "close", "id": i9b})
s = cos.score(con)
check("a found one that was done already counts as real", s["kept"] == was["kept"] + 1 and s["removed"] == was["removed"] and com.get(con, i9b)["state"] == "closed", s)
check("too few judged: the check says so", not s["enough"] and "Too few" in cos.score_words(s))
con.execute("DELETE FROM commitments")
for i in range(20):
    con.execute("INSERT INTO commitments(dir, what, side, state, source, at, changed_at) VALUES ('mine',?,'work',?,'slack',?,?)", (f"thing {i}", "removed" if i < 4 else "kept", opq.now(), opq.now()))
check("16 of 20 real and nothing missed passes", cos.score(con)["pass"])
for i in range(3):
    cos.act(con, {"action": "commit-add", "dir": "mine", "what": ("call the printer", "pay for lunch", "draw a new map")[i], "missed": True})
check("three missed doesn't", cos.score(con)["missed"] == 3 and not cos.score(con)["pass"], cos.score(con))

# ── phone and DM between briefs ──
t1 = con.execute("INSERT INTO tasks(title, body, status, created_at, updated_at, prio) VALUES ('Tidy the docs','x','plan_ready',?,?,3)", (opq.now(), opq.now())).lastrowid
t0 = con.execute("INSERT INTO tasks(title, body, status, created_at, updated_at, prio) VALUES ('Site is down','x','plan_ready',?,?,0)", (opq.now(), opq.now())).lastrowid
check("the Slack note to themselves names only what is urgent", opq.operator_dm(con, urgent_only=True)["tasks"] == [t0] and set(opq.operator_dm(con)["tasks"]) == {t0, t1})
push.subs = lambda c: [{"id": 1}]
opq.kv_set(con, "push_last_event", con.execute("SELECT COALESCE(max(id),0) FROM events").fetchone()[0])
for t_ in (t1, t0):
    opq.event(con, t_, "planned", "a plan")


class Chat:
    def lines(self, *a):
        return []


push.stuck_note = lambda c, ad: 0
pushed.clear()
push.tick(con, Chat())
check("a phone hears of the urgent plan only", [p[0] for p in pushed] == ["plan"] and f"#{t0}" in pushed[0][1], pushed)
CONFIG.write_text(BASE.replace("COS=on", "COS=off"))
for t_ in (t1, t0):
    opq.event(con, t_, "planned", "a plan")
pushed.clear()
push.tick(con, Chat())
check("switched off, the phone is as it was", len(pushed) == 2, pushed)
CONFIG.write_text(BASE)

# ── the dispatcher types what it should ──
sys.argv = ["q-dispatch"]
ld = importlib.machinery.SourceFileLoader("q_dispatch", str(HERE / "q-dispatch"))
qd = importlib.util.module_from_spec(importlib.util.spec_from_loader("q_dispatch", ld))
ld.exec_module(qd)
typed = []
qd.idle_secs, qd.box_clear, qd.last_line_at = (lambda g: 9999), (lambda c: True), (lambda c: opq.now() - 9999)
qd.type_front = lambda c, items, kind, line: typed.append((kind, [m["kind"] for m in items], line)) or opq.mark_delivered(c, [m["id"] for m in items], kind) or True
qd.held = lambda *a: None


def deliver(*items, hhmm="12:00", day=WED, conf=BASE):
    """What is typed with these on the list."""
    CONFIG.write_text(conf)
    con.execute("DELETE FROM messages")
    opq.kv_set(con, "heartbeat_at", at(day, hhmm) - 60)   # a heartbeat went out a minute ago
    if "old" in items:
        opq.kv_set(con, "heartbeat_at", opq.now() - 7200)
    for k in items:
        if k != "old":
            opq.front_add(con, f"a {k} line", kind=k, urgent=k == "cos-now")
    typed.clear()
    qd.deliver_front(con, {"status": "idle"}, "present", opq.config())
    return [k for _, ks, _ in typed for k in ks]


check("between briefs an ordinary line isn't typed", deliver("old", "note", "plan") == [])
check("a watched sender's mail is", deliver("old", "note", "mail") == ["mail"])
check("one of the five is, at once", deliver("note", "cos-now") == ["cos-now"])
check("a brief is typed by itself, without waiting for the heartbeat's gap", deliver("note", "brief", "mail") == ["brief"], typed)
check("a day off is as before", deliver("old", "note", day=SAT) == ["note"])
check("switched off, it is as before", deliver("old", "note", conf=BASE.replace("COS=on", "COS=off")) == ["note"])
CONFIG.write_text(BASE)

# ── nothing went out ──
writes = [m for m, _, _ in fs.log if m not in ("search.messages", "users.info", "users.list", "users.lookupByEmail", "auth.test", "conversations.history", "conversations.replies", "conversations.list", "conversations.info", "team.info", "users.conversations")]
check("no Slack call but reading ones", not fs.posted and not writes, writes)
check("no calendar write but the one private block, added and removed", sorted(c[0] for c in calls if c[0] != "GET") == ["DELETE", "POST"])
check("no DM", not told)
# ── kept to what each part was asked to do ──
check("a bigger opening links to both places", (lambda o: o["also"] and o["also"] != o["link"])(con.execute("SELECT link, also FROM openings WHERE kind='pattern'").fetchone()))
con.execute("UPDATE openings SET state='dropped' WHERE kind='pattern'")
W2 = {d: f"2027-03-{n:02d}" for d, n in zip("mon tue wed thu fri sat".split(), range(8, 14))}
ts = at(W2["mon"], "09:30")
t = brief.text(con, brief.morning(con, ts))
check("no bigger opening: Monday says so", "None this week" in t, t)
check("… and no other day", "None this week" not in brief.text(con, brief.morning(con, at(W2["tue"], "09:30"))))
check("nothing picked after two days: by due dates, and it says so", "goes by due dates" in brief.text(con, brief.morning(con, at(W2["wed"], "09:30"))) and "goes by due dates" not in brief.text(con, brief.morning(con, ts)))
at(W2["wed"], "10:00")
focus.choose(con, text="Agree the schools", side="work")
focus.choose(con, text="Print the cards", side="work")
focus.mark(con, next(r["id"] for r in focus.rows(con) if r["text"] == "Agree the schools"), "reached")
t = brief.text(con, brief.evening(con, at(W2["fri"], "18:00")))
check("the week's last evening says what was reached", "- reached: Agree the schools" in t and "not marked yet: Print the cards" in t and "reached: Agree" not in brief.text(con, brief.evening(con, at(W2["thu"], "18:00"))), t)
ts = at(W2["thu"], "12:00")
old, _ = com.add(con, "theirs", "send the map of the district", "Kim Example", None, "work", "spotted", "slack", "https://example.org/old", "I'll send the map of the district.")
brief.build(con, "evening", at(W2["thu"], "18:00"))
con.execute("UPDATE briefs SET posted_at=? WHERE kind='evening' AND day=?", (opq.now(), W2["thu"]))
at(W2["fri"], "12:00")
com.add(con, "theirs", "book the bus for the visit", "Kim Example", None, "work", "spotted", "slack", "https://example.org/new", "I'll book the bus for the visit.")
ts = at(W2["fri"], "18:00")
t, th = brief.text(con, brief.evening(con, ts)), brief.text(con, brief.get(con, "evening", W2["thu"]))
check("a found commitment is told in full once, then it is a number", "I'll send the map" in th and "I'll send the map" not in t and "I'll book the bus" in t and "you haven't judged" in t, t)
opq.kv_set(con, f"cos_stalled:{slug}:1", at(W2["mon"], "09:30"))
con.execute("UPDATE list_items SET due=? WHERE n=1 AND list_id=(SELECT id FROM lists WHERE slug=?)", ("2027-03-14", slug))
check("a stalled goal whose day is close is asked about again after three days", (focus.stalled(con, at(W2["tue"], "09:30")) or {}).get("n") != 1 and (focus.stalled(con, at(W2["thu"], "09:30")) or {}).get("n") == 1)

ts = at(W2["wed"], "09:40")
opq.kv_set(con, "cos_meetings", json.dumps({"day": W2["wed"], "list": [{"title": "Daily Huddle Pilot", "start": 0, "id": "", "lines": []}]}))
event("n1", "Client call", W2["wed"], "15:00", "15:30", 2)
event("n2", f"{SECRET} dentist", W2["wed"], "16:00", "16:30")
event("n3", "Early call", W2["wed"], "08:00", "08:30", 2)
EVENTS["n1"] = {"id": "n1", "attendees": [{"email": "kim@" + "example.com", "displayName": "Kim Example"}]}
check("a meeting added today still gets its brief; one that began or is their own doesn't", [m["title"] for m in brief.unprepared(con, ts)] == ["Client call"], brief.unprepared(con, ts))
started.clear()
con.execute("UPDATE briefs SET posted_at=1 WHERE day=?", (W2["wed"],))
brief.build(con, "morning", ts)
con.execute("UPDATE briefs SET posted_at=? WHERE day=? AND kind='morning'", (ts, W2["wed"]))
brief.tick(con, ts, go)
check("… the tick has it prepared", started == ["prepare added"], started)
con.execute("DELETE FROM messages")
n = brief.prepare_added(con, model(), c)
got = [m for m in opq.front_pending(con) if m["kind"] == "cos-now"]
check("… and it is told before the meeting, once", n == 1 and len(got) == 1 and "Client call at 15:00" in got[0]["text"] and got[0]["urgent"] and brief.prepare_added(con, model(), c) == 0 and not brief.unprepared(con, ts), got)

import opq_kb  # noqa: E402
kb = opq_kb.add_page(con, "person", "Kim Example")
wt, pt = (con.execute("INSERT INTO tasks(title, body, status, created_at, updated_at) VALUES (?,?,?,?,?)", (x, "", "done", ts, ts)).lastrowid for x in ("work one", "own one"))
wall.put(con, "task", wt, "work")
opq_kb.note(con, kb["id"], "Kim decides on the schools", source_kind="task", source_ref=str(wt), task=wt)
opq_kb.note(con, kb["id"], f"Kim keeps a {SECRET}", source_kind="task", source_ref=str(pt), task=pt)
opq_kb.note(con, kb["id"], f"Kim once said {SECRET} things", source_kind="url", source_ref="https://example.org")
check("the work side gets the facts of work tasks only", [f["text"] for f in com.known(con, "Kim Example", "work")] == ["Kim decides on the schools"] and len(com.known(con, "Kim Example", "personal")) == 3, com.known(con, "Kim Example", "work"))
asked.clear()
reply.write(con, "reply", "It answers.", "slack", "Kim Example", "work", "Kim: who decides?", "", model())
check("a work draft is written with them, and nothing personal", "Kim decides on the schools" in asked[-1][2] and SECRET not in asked[-1][2])
check("so is a meeting brief", any(x["text"] == "Kim decides on the schools" for x in meet.sources(con, "Client call", [{"name": "Kim Example", "addr": "kim@" + "example.com"}], c)))

print(f"{'FAILED' if fails else 'ok'}: {n_checks - fails}/{n_checks}")
sys.exit(1 if fails else 0)
