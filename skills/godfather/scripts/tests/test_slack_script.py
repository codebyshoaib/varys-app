#!/usr/bin/env python3
"""#222: Slack without a model. `q slack` and opq_slack against a stand-in Slack on localhost (tests/fake_slack.py):
the key file (600, two lines read, never printed), the user token's read-only allowlist, search with every page, read,
dms, who, send (a dry run unless --send) and tell-owner, errors with the token masked, the Slack watcher in the tick
(the operator's DM to Varys, anyone else's to the for-you list), and `q mon --source slack` with no monitors.env.
No model is called anywhere here: a stand-in `claude` counts any call.
Run: tests/sandbox.sh python3 tests/test_slack_script.py"""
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

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from fake_slack import FakeSlack  # noqa: E402

TMP = Path(tempfile.mkdtemp())
fs = FakeSlack().start()
for d in ("main", "home/.config/varys-sessions", "home/.config/varys", "bin"):
    (TMP / d).mkdir(parents=True, exist_ok=True)
CALLS = TMP / "claude-calls.txt"
(TMP / "bin/claude").write_text(f"#!/bin/sh\necho call >> {CALLS}\necho '1 yes: it is'\n")
(TMP / "bin/claude").chmod(0o755)
(TMP / "config").write_text(f"ACCOUNTS=main={TMP}/main\nGODFATHER_ACCOUNT=main\nCLAUDE_BIN={TMP}/bin/claude\n")
KEYS = TMP / "home/.config/varys/slack.env"   # the default place: no SLACK_TOKEN_FILE set
RS = TMP / "home/.config/varys-sessions/config"
RS.write_text("SLACK_OWNER_ID=UOPERATOR1\nSLACK_EVERY=10\n")
ENV = {**os.environ, "OPQ_DB": f"{TMP}/q.db", "OPQ_STATE": f"{TMP}/state", "OPQ_CONFIG": f"{TMP}/config", "OPQ_DATA": str(TMP),
       "OPQ_NO_KICK": "1", "HOME": f"{TMP}/home", "OPQ_SLACK_API": fs.base}
for k in ("OPQ_TASK", "OPQ_ROLE", "OPQ_SESSION", "OPQ_UNATTENDED", "CLAUDE_CONFIG_DIR", "SLACK_TOKEN_FILE", "SLACK_OWNER_ID"):
    ENV.pop(k, None)
os.environ.clear()
os.environ.update(ENV)
import opq  # noqa: E402
import opq_slack  # noqa: E402

fails = 0


def check(name, got, want=True):
    global fails
    if got != want:
        fails += 1
        print(f"FAIL {name}: got {got!r}, want {want!r}")


def q(*args, env=None):
    return subprocess.run([sys.executable, str(HERE / "q"), *args], capture_output=True, text=True, timeout=60, env={**ENV, **(env or {})})


def tokens_in(*texts) -> bool:
    return any(t in x for x in texts for t in (fs.user_token, fs.bot_token, "1111-2222", "3333-4444"))


def model_calls() -> int:
    return len(CALLS.read_text().splitlines()) if CALLS.exists() else 0


NOW = time.time()

# ── the key file: where it is, 600 or refused, only two lines read, never printed ──────────────────────────────
r = q("slack", "doctor")
check("no key file: doctor says where it goes", (r.returncode, "no Slack key file at ~/.config/varys/slack.env" in r.stdout), (1, True))
KEYS.write_text(f"OTHER_API_KEY=keep-this-out-0000\nSLACK_USER_TOKEN={fs.user_token}\nexport SLACK_BOT_TOKEN=\"{fs.bot_token}\"\n")
KEYS.chmod(0o644)
r = q("slack", "doctor")
check("a key file others can read is refused", (r.returncode, "chmod 600" in r.stdout), (1, True))
check("… and nothing reached Slack", fs.log, [])
KEYS.chmod(0o600)
r = q("slack", "doctor")
check("600: doctor works", r.returncode, 0)
check("… names both identities and the workspace", all(w in r.stdout for w in ("Pat Operator", "Helper Bot", "Example Team")), True)
check("… the scopes held and what each enables", "[x] search:read" in r.stdout and "[ ] im:history" in r.stdout, True)
check("… the user token's write scopes nothing uses", "nothing here uses: files:write, reactions:write" in r.stdout, True)
check("… the owner", "owner       Pat Operator (UOPERATOR1)" in r.stdout, True)
check("… no token printed, nor the other key in the file", tokens_in(r.stdout, r.stderr) or "keep-this-out" in r.stdout + r.stderr, False)
check("… each token used for itself", sorted({w for m, w, _ in fs.calls("auth.test")}), ["bot", "user"])
fs.user_scopes.remove("search:read")
r = q("slack", "doctor")
check("a user token without search:read: doctor says it's missing", (r.returncode, "missing search:read" in r.stdout), (1, True))
fs.user_scopes.append("search:read")
r = q("slack", "doctor", "--json")
check("--json: data, no token", (json.loads(r.stdout)["user"]["id"], tokens_in(r.stdout)), ("UOPERATOR1", False))

# ── the user token only reads: write methods are refused before any request ───────────────────────────────
c = opq_slack.Client()
before = len(fs.log)
for method in ("chat.postMessage", "reactions.add", "users.profile.set", "chat.delete", "files.upload", "conversations.invite"):
    try:
        c.call(method, {"channel": "CGENERAL01", "text": "hi"}, as_="user", post=True)
        check(f"the user token refuses {method}", "called", "refused")
    except opq_slack.SlackError as e:
        check(f"the user token refuses {method}", (e.error, "isn't a read" in str(e)), ("refused", True))
try:
    c.call("reactions.add", {"channel": "CGENERAL01"}, as_="bot", post=True)
    check("the bot posts messages, nothing else", "called", "refused")
except opq_slack.SlackError as e:
    check("the bot posts messages, nothing else", e.error, "refused")
check("… no request reached Slack", len(fs.log), before)

# ── search: every page, from: each person (a name looked up), to the second ───────────────────────────────────
for i in range(130):
    fs.post("CGENERAL01", "UEXAMPLE01", f"status line {i}", NOW - 3000 + i)
fs.post("CGENERAL01", "UEXAMPLE01", "an old status line", NOW - 3 * 3600)
fs.post("CGENERAL01", "UEXAMPLE02", "kim's status line", NOW - 1000)
r = q("slack", "search", "status", "--from", "Sam Example", "--after", "2h", "--json")
rows = json.loads(r.stdout or "[]")
check("search: all 130 of Sam's in the window, past the first page", (r.returncode, len(rows)), (0, 130))
check("… oldest first", rows[0]["text"] if rows else "", "status line 0")
check("… none older than --after", any("old status" in m["text"] for m in rows), False)
check("… each with who, where and its link", (rows[0]["who"], rows[0]["where"], rows[0]["link"].startswith(fs.url + "archives/CGENERAL01/p")) if rows else (),
      ("Sam Example", "#general", True))
sq = [p for m, w, p in fs.calls("search.messages", "user")]
check("… one from:<@id> in the query, read as the operator", "from:<@UEXAMPLE01>" in sq[-1]["query"], True)
check("… two pages", sorted(int(p["page"]) for p in sq[-2:]), [1, 2])
check("… the name came from the bot's directory", bool(fs.calls("users.list", "bot")), True)
r = q("slack", "search", "status", "--from", "Sam", "--after", "2h")
check("a name that is two people: refused, with the way out", (r.returncode, "2 people" in r.stderr, "q slack who Sam" in r.stderr), (1, True, True))
r = q("slack", "search", "kim's", "--after", "1h")
check("one line a message: who · where · time · words · link", r.stdout.strip().startswith("Kim Example · #general · ") and fs.url in r.stdout, True)

# ── read: a thread by link; a DM the token can't read says why ─────────────────────────────────────────────────
parent = fs.post("CGENERAL01", "UOPERATOR1", "the mockups are up", NOW - 900)
fs.post("CGENERAL01", "UEXAMPLE02", "looks good <@UOPERATOR1>", NOW - 800, thread_ts=parent)
fs.post("CGENERAL01", "UEXAMPLE01", "one change: the <https://example.com/x|header>", NOW - 700, thread_ts=parent)
link = f"{fs.url}archives/CGENERAL01/p{parent.replace('.', '')}"
r = q("slack", "read", link)
lines = r.stdout.strip().splitlines()
check("read a thread by its link: the parent and both replies", (r.returncode, len(lines)), (0, 3))
check("… names and links in plain words", ("looks good @Pat Operator" in r.stdout, "one change: the header (https://example.com/x)" in r.stdout), (True, True))
check("… read as the operator", [w for m, w, p in fs.calls("conversations.replies")][-1:], ["user"])
dm = fs.post("DOPSAM0001", "UEXAMPLE01", "can you look at my sheet?", NOW - 600)
fs.post("DOPSAM0001", "UOPERATOR1", "on it", NOW - 500)
r = q("slack", "read", f"{fs.url}archives/DOPSAM0001/p{dm.replace('.', '')}")
check("a DM without im:history: says the scope", (r.returncode, "missing_scope" in r.stderr, "im:history" in r.stderr), (2, True, True))
check("… no token in the error", tokens_in(r.stderr), False)

# ── dms: messages to the operator from others, by search (no im:history needed) ─────────────────────────────────
r = q("slack", "dms", "--since", "1d", "--json")
rows = json.loads(r.stdout or "[]")
check("dms: Sam's, not the operator's own reply", [m["text"] for m in rows], ["can you look at my sheet?"])
check("… an is:dm search", "is:dm" in [p for m, w, p in fs.calls("search.messages")][-1]["query"], True)

# ── which messages a watch counts with no model ─────────────────────────────────────────────────────────────
look = opq_slack.look(None, c, "Sam Example (UEXAMPLE01)", "any message in DM DOPSAM0001 about the sheet", NOW - 1200, set(), time.time(),
                      judge_ok=False)
check("'any message in DM …': the DM's count with no model, one elsewhere would be judged",
      (sorted({k.split(":")[0] for k in look["seen"]} - {k.split(":")[0] for k in look["judged"]}), sorted({k.split(":")[0] for k in look["judged"]})),
      (["DOPSAM0001"], ["CGENERAL01"]))
look = opq_slack.look(None, c, "Sam Example (UEXAMPLE01)", "any message to the operator", NOW - 1200, set(), time.time(), judge_ok=False)
check("'any message' alone: all count, none judged", (bool(look["hits"]), look["judged"]), (True, []))
check("a thread ts and a channel in a watch are read from its words",
      (opq_slack.watched_threads("replies in DM D0EXAMPLE1 thread ts 1700000000.000100"), opq_slack.watched_channels("replies in DM D0EXAMPLE1 thread")),
      ({"1700000000.000100"}, {"D0EXAMPLE1"}))
check("… a word in capitals is not a channel", opq_slack.watched_channels("see the CHANGELOG and NORTHERNREGION"), set())

# ── who ──
r = q("slack", "who", "kim@example.com")
check("who by email", r.stdout.strip(), "Kim Example · @kim · UEXAMPLE02")
r = q("slack", "who", "sam", "--json")
check("who by a name: both Sams", sorted(u["id"] for u in json.loads(r.stdout)), ["UEXAMPLE01", "UEXAMPLE03"])

# ── send: a dry run unless --send; only ever the bot; tell-owner goes to the owner ────────────────────────────────
r = q("slack", "send", "--to", "Kim Example", "--text", "the export is done")
check("send without --send: a dry run, nothing posted", (r.returncode, "dry run" in r.stdout, fs.posted), (0, True, []))
r = q("slack", "send", "--to", link, "--text", "thanks both", "--send")
check("send --send: as the bot, in the thread the link names",
      [(p["channel"], p.get("thread_ts"), p["text"]) for p in fs.posted], [("CGENERAL01", parent, "thanks both")])
check("… with the bot's token", [w for m, w, p in fs.calls("chat.postMessage")], ["bot"])
r = q("slack", "tell-owner", "--text", "the export is done")
check("tell-owner: to the owner", (r.returncode, fs.posted[-1]["channel"], fs.posted[-1]["text"]), (0, "UOPERATOR1", "the export is done"))

# ── errors: masked, with the hint; Slack away ─────────────────────────────────────────────────────────────────
fs.fail["search.messages"] = "invalid_auth"
r = q("slack", "search", "anything")
check("a refused token: the error word and what to do", (r.returncode, "invalid_auth" in r.stderr, "copy it again" in r.stderr), (2, True, True))
check("… no token", tokens_in(r.stdout, r.stderr), False)
fs.fail.clear()
r = q("slack", "search", "anything", env={"OPQ_SLACK_API": "http://127.0.0.1:9/api"})
check("Slack away: says so", (r.returncode, "can't reach Slack" in r.stderr), (2, True))

# ── the Slack watcher in the tick (SLACK_WATCH_IN=tick) ──────────────────────────────────────────────────────
con = opq.db()
check("not in the tick unless set up so", opq_slack.watch_tick(con), [])
RS.write_text("SLACK_OWNER_ID=UOPERATOR1\nSLACK_EVERY=10\nSLACK_WATCH_IN=tick\n")
opq_slack.save_mark(NOW - 1200)
fs.post("DBOTPAT001", "UOPERATOR1", "add a task: fix the export", NOW - 300)
fs.post("DBOTKIM001", "UEXAMPLE02", "is the report out?", NOW - 200)
mention = fs.post("CGENERAL01", "UEXAMPLE01", "<@UBOTEXAMPL> can you check the region numbers", NOW - 100)
posted = len(fs.posted)
T = time.time()
log = opq_slack.watch_tick(con, now=T)
front = {m["text"]: m for m in opq.front_pending(con)}
mine = [m for t, m in front.items() if t.startswith("message via slack: ")]
check("the operator's DM goes to Varys verbatim, urgent", [(m["text"], m["urgent"], m["source"]) for m in mine],
      [("message via slack: add a task: fix the export", 1, "slack")])
kim = [t for t in front if t.startswith("Slack, to the bot: Kim Example in DM")]
check("someone else's DM: a line for Varys with the reply ids", bool(kim) and "q slack send --to DBOTKIM001 --text" in kim[0], True)
sam = [t for t in front if t.startswith("Slack, to the bot: Sam Example in #general")]
check("a mention: answered in its thread", bool(sam) and f"--to CGENERAL01 --thread-ts {mention}" in sam[0], True)
check("… and its words, the bot named", bool(sam) and "@Helper Bot can you check the region numbers" in sam[0], True)
check("the bot tells the operator: Passed to Varys.", [(p["channel"], p["text"]) for p in fs.posted[posted:]],
      [("UOPERATOR1", "Passed to Varys.")])
check("nothing sent to anyone else", [p for p in fs.posted[posted:] if p["channel"] != "UOPERATOR1"], [])
check("the mark moved to this check", abs((opq_slack.read_mark() or 0) - T) < 1, True)
check("not again within SLACK_EVERY", opq_slack.watch_tick(con, now=T + 60), [])
n = len(opq.front_pending(con))
log = opq_slack.watch_tick(con, now=time.time() + 601)
check("ten minutes on, nothing new: one log line, nothing for you, nothing sent", (len(log), "nothing new" in log[0], len(opq.front_pending(con)),
                                                                                  len(fs.posted)), (1, True, n, posted + 1))
# #297: the operator's reply in a thread, under the bot's message or their own, reaches Varys with what it answers
import opq_chat  # noqa: E402
P0 = time.time() + 1300
opq_slack.save_mark(P0 - 60)
bot_msg = fs.post("DBOTPAT001", "UBOTEXAMPL", "#12 finished: the export works again. Merge it?", P0 - 7200)
fs.post("DBOTPAT001", "UOPERATOR1", "yes, merge it", P0 - 30, thread_ts=bot_msg)
own = fs.post("DBOTPAT001", "UOPERATOR1", "remind me about the invoices", P0 - 5000)
fs.post("DBOTPAT001", "UOPERATOR1", "and the receipts", P0 - 20, thread_ts=own)
opq.kv_set(con, "slack_watch_at", 0)
opq_slack.watch_tick(con, now=P0)
said = [m["text"] for m in opq.front_pending(con) if m["text"].startswith("message via slack: ")]
check("a reply under the bot's message: the bot's words before the operator's",
      said[-2:-1], [f'message via slack: [replying to the bot {opq_chat._when(float(bot_msg), P0)}: "#12 finished: the export works again. Merge it?"] yes, merge it'])
check("… under their own: my message", said[-1:],
      [f'message via slack: [replying to my message {opq_chat._when(float(own), P0)}: "remind me about the invoices"] and the receipts'])
check("… a message that isn't a reply, as it was", said[:1], ["message via slack: add a task: fix the export"])
KEYS.write_text(f"SLACK_USER_TOKEN={fs.user_token}\n")
opq.kv_set(con, "slack_watch_at", 0)
log = opq_slack.watch_tick(con)
warn = [m["text"] for m in opq.front_pending(con) if m["text"].startswith("Slack can't be read without a model here")]
check("no bot token: Varys hears it once, with q slack doctor", (len(warn), bool(warn) and "q slack doctor" in warn[0]), (1, True))
opq.kv_set(con, "slack_watch_at", 0)
opq_slack.watch_tick(con)
check("… once", len([m for m in opq.front_pending(con) if m["text"].startswith("Slack can't be read")]), 1)
KEYS.write_text(f"SLACK_USER_TOKEN={fs.user_token}\nSLACK_BOT_TOKEN={fs.bot_token}\n")
KEYS.chmod(0o600)

# ── q mon --source slack with no monitors.env: the same key file ─────────────────────────────────────────────
r = q("mon", "add", "Kim's words", "--source", "slack", "--query", "from:<@UEXAMPLE02>", "--kind", "inbox", "--every", "1h",
      "--window", "1d", "--try")
check("a Slack monitor with no monitors.env reads the Slack key file", (r.returncode, "couldn't read" in r.stdout), (0, False))
check("… its items found", "kim's status line" in r.stdout or "looks good" in r.stdout, True)
check("… as the operator's read-only token", [w for m, w, p in fs.calls("search.messages")][-1], "user")
check("… no token shown", tokens_in(r.stdout, r.stderr), False)

# ── --thread: a watch on a thread, whose replies need no model ─────────────────────────────────────────────
r = q("sched", "add", "Kim's thread", "--kind", "slack", "--action", "Kim Example|her answer", "--when", "every 10m", "--thread", link)
sid = int(r.stdout.split("#", 1)[1].split(":", 1)[0]) if r.returncode == 0 else 0
act = opq.get_schedule(opq.db(), sid)["action"] if sid else ""
check("q sched add --thread: the link joins the watch", (r.returncode, link in act), (0, True))
check("… and its thread is what counts with no model", opq_slack.watched_threads(opq_slack.watch_parts(act)[1]), {parent})
r = q("sched", "add", "x", "--kind", "slack", "--action", "Kim Example|her answer", "--when", "every 10m", "--thread", "CGENERAL01")
check("… a channel is not a thread", (r.returncode, "not a message" in r.stderr), (1, True))

check("no model was called anywhere", model_calls(), 0)
fs.stop()
if fails:
    print(f"{fails} check(s) failed")
    sys.exit(1)
print("slack script ok")
