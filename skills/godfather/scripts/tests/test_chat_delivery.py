#!/usr/bin/env python3
"""Chat messages stuck on "sending…" (#65): every message Varys was sent shows in its chat, in file order —
those it read as a new turn, those it read in the middle of a turn (Claude Code's queued_command rows), and those
Claude Code wrapped in <pasted_content> tags — and /api/chat says which ones Claude Code holds but hasn't read yet.
Against a fake Varys transcript built from rows shaped like Claude Code 2.1.319's (cc_rows.py).
Run: tests/sandbox.sh python3 tests/test_chat_delivery.py"""
import os as _o, pwd as _pw, sys as _s  # #430 home guard: tests write fake logins under HOME, so never a real one
_h, _sb = _o.path.realpath(_o.environ.get("HOME") or "/nonexistent"), _o.path.realpath(_o.environ.get("SANDBOX") or "/nonexistent")
if not _o.environ.get("SANDBOX") or not (_h + "/").startswith(_sb + "/") or _h == _o.path.realpath(_pw.getpwuid(_o.getuid()).pw_dir):
    raise SystemExit("REFUSING to run %s: it writes fake logins under HOME (%s). Run it in a sandbox: tests/sandbox.sh python3 %s (or tests/run-unit.sh <name>)" % (_s.argv[0], _h, _s.argv[0]))
import json
import os
import sys
import tempfile
import time
from pathlib import Path

T = Path(tempfile.mkdtemp())
os.environ.update(OPQ_DB=f"{T}/q.db", OPQ_STATE=f"{T}/state", OPQ_CONFIG=f"{T}/config", OPQ_DATA=str(T), OPQ_NO_KICK="1")
Path(f"{T}/config").write_text(f"ACCOUNTS=main={T}/main\nGODFATHER_ACCOUNT=main\n")
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
import opq  # noqa: E402
import cc_rows as cc  # noqa: E402

fails = 0


def check(name, ok, got=None):
    global fails
    if not ok:
        fails += 1
        print(f"FAIL {name}" + (f": got {got!r}" if got is not None else ""))


cwd = str(opq.GODFATHER_DIR)
gd = T / "main" / "projects" / opq.re.sub(r"[^A-Za-z0-9]", "-", cwd)
gd.mkdir(parents=True, exist_ok=True)
P = gd / "S1.jsonl"
t0 = time.time() - 3600
at = lambda m: t0 + m * 60  # noqa: E731 — minutes into the conversation

LOG = "That's great. Log these as improvements, lower priority:\n\nThe lock screen should work on a Mac too. "
POKE = "[queue] plan ready #64: q show <id>, then put the summary to the operator for approval."
WRAPPED_POKE = "[queue] review finished #52 (q show, then q ok / q redo)"
SECRET = "use OPENAI_API_KEY=sk-abcdefghijklmnop0123456789 for the replay"
rows = [
    # 1. idle: read as a new turn
    cc.queue_op("enqueue", "what's on today?", at(0)), cc.queue_op("dequeue", None, at(0)),
    cc.user_turn("what's on today?", at(0), cwd),
    cc.tool_use("q status", at(1), cwd), cc.tool_result("2 running", at(1), cwd),
    cc.said("Two tasks are running.", at(2), cwd),
    # 2. a turn Claude Code wrapped in <pasted_content> tags (a [queue] poke typed by the timer)
    cc.queue_op("enqueue", cc.wrap(WRAPPED_POKE), at(5)), cc.queue_op("dequeue", None, at(5)),
    cc.user_turn("\n\n" + cc.wrap(WRAPPED_POKE), at(5), cwd),
    cc.tool_use("q show 52", at(6), cwd), cc.tool_result("…", at(6), cwd),
    # 3. sent while it works: enqueued, the step ends, removed, then read in the middle of the turn (wrapped too)
    cc.queue_op("enqueue", cc.wrap(LOG), at(9) + 0.2),
    cc.tool_use("q review 52 --ok", at(9) + 1, cwd), cc.tool_result("#52 reviewed", at(9) + 4, cwd),
    cc.queue_op("remove", cc.wrap(LOG), at(9) + 4.1),
    cc.queued_command(cc.wrap(LOG), at(9), cwd),
    cc.tool_use('q add "lock screen on a Mac" --priority P3', at(9) + 10, cwd), cc.tool_result("#63 queued", at(9) + 11, cwd),
    cc.said("Logged as #63, low priority: the lock screen on a Mac.", at(10), cwd),
    # 4. a timer poke read mid-turn, and a background task's notice (not a message: left out)
    cc.tool_use("q status", at(12), cwd),
    cc.queue_op("enqueue", POKE, at(12) + 1), cc.queue_op("remove", POKE, at(12) + 3),
    cc.tool_result("ok", at(12) + 3, cwd),
    cc.queued_command(POKE, at(12) + 1, cwd),
    cc.queued_command("<task-notification>\n<status>completed</status>\n</task-notification>", at(12) + 2, cwd, mode="task-notification"),
    cc.said("Plan #64 is ready for you.", at(13), cwd),
    # 5. taken back into the prompt box (popAll): not waiting any more
    cc.tool_use("sleep 600", at(14), cwd),
    cc.queue_op("enqueue", "never mind that", at(14) + 5), cc.queue_op("popAll", "never mind that", at(14) + 9),
    # 6. accepted, not read yet: the "Queued" state
    cc.queue_op("enqueue", SECRET, at(15)),
    cc.queue_op("enqueue", cc.wrap("still waiting?"), at(15) + 4),
]
cc.append(P, *rows)

chat = opq.godfather_chat()
said_by = [(ln["role"], ln["text"]) for ln in chat if ln["role"] != "tool"]
yours = [ln for ln in chat if ln["role"] in ("you", "queue")]

check("the message read as a new turn is there", ("you", "what's on today?") in said_by, said_by)
check("a wrapped turn is there, without its tags", ("queue", WRAPPED_POKE) in said_by, said_by)
check("the message read mid-turn is there, without its tags", ("you", LOG.strip()) in said_by, said_by)
check("no <pasted_content> tag reaches the chat", not any("pasted_content" in ln["text"] for ln in chat), [ln["text"] for ln in chat])
check("a [queue] poke read mid-turn is the queue's", ("queue", POKE) in said_by, said_by)
check("a background task's notice is not a message", not any("task-notification" in ln["text"] for ln in chat))
check("in file order: every message Varys was sent",
      [ln["text"] for ln in yours] == ["what's on today?", WRAPPED_POKE, LOG.strip(), POKE], [ln["text"] for ln in yours])

mid = next((ln for ln in chat if ln["text"] == LOG.strip()), {})
check("…marked as read while working", mid.get("mid_turn") is True, mid)
check("…a new turn isn't", not any(ln.get("mid_turn") for ln in yours[:2]), yours[:2])
check("…with the time it was sent", mid.get("at") == cc.iso(at(9)), mid.get("at"))
texts = [ln["text"] for ln in chat]
i = texts.index(LOG.strip()) if LOG.strip() in texts else -1
check("…where Varys read it: after the step it was busy with", i > texts.index("Bash: q review 52 --ok"), texts)
check("…and before its reply", 0 <= i < texts.index("Logged as #63, low priority: the lock screen on a Mac."), texts)

# what /api/chat returns: the messages Claude Code holds and hasn't read yet
pay = opq.godfather_chat_payload(150)
check("/api/chat lists the messages accepted but not read yet, tags removed, secrets masked",
      pay.get("queued") == [opq.mask(SECRET), "still waiting?"], pay.get("queued"))
check("…a secret never reaches it", "sk-abcdefghijklmnop0123456789" not in json.dumps(pay))
check("…read ones and taken-back ones aren't waiting", not any(t in json.dumps(pay.get("queued")) for t in ("what's on today", "never mind", "lock screen", "plan ready")))

# a message older than the lines /api/chat returns is still found, for a tab that was hidden a long time
small = opq.godfather_chat_payload(2, since=cc.iso(at(8)))  # the lines: its last reply and step
heard = [h["text"] for h in small.get("heard") or []]
check("since=…: the messages from then on that the lines don't reach", LOG.strip() in heard and POKE in heard, small.get("heard"))
check("…and none from before then", "what's on today?" not in heard and WRAPPED_POKE not in heard, heard)
check("…nothing extra without since", "heard" not in opq.godfather_chat_payload(3), opq.godfather_chat_payload(3).keys())

# a task's chat reads the same rows: a brief Claude Code wrapped is still the brief, a mid-turn line the queue's
wp = gd / "worker.jsonl"
cc.append(wp, cc.user_turn(cc.wrap("[Queue task #9 · size S] You are an unattended worker."), at(0), cwd),
          cc.tool_use("make test", at(1), cwd),
          cc.queued_command("The operator approved these steps: go ahead.", at(2), cwd), cc.tool_result("ok", at(2), cwd))
first = opq.first_prompt(wp) or {}
check("a wrapped brief is still the brief", first.get("text", "").startswith("[Queue task #9"), first)
tr = opq.transcript_rows(wp)
check("a mid-turn answer to a worker is in its chat", any(r["role"] == "user" and r["text"].startswith("The operator approved") for r in tr), tr)

print("chat delivery ok" if not fails else f"{fails} failure(s)")
sys.exit(1 if fails else 0)
