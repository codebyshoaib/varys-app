#!/usr/bin/env python3
"""Reading a growing conversation file (#201): the chat polls Varys's transcript every second while it works, and the
file runs to tens of MB. Each read parses only what was appended since the last (the rows, the queue's replay and the
links' titles), and gives exactly what reading the file's end afresh gives: as it grows line by line, with a line
written in two parts, with its window (TX_TAIL) sliding past old rows and old queue operations, when the file is
rewritten (shorter, the same size, or replaced), and with a line separator (U+2028) inside a message.
Run: tests/sandbox.sh python3 tests/test_transcript_tail.py"""
import os as _o, pwd as _pw, sys as _s  # #430 home guard: tests write fake logins under HOME, so never a real one
_h, _sb = _o.path.realpath(_o.environ.get("HOME") or "/nonexistent"), _o.path.realpath(_o.environ.get("SANDBOX") or "/nonexistent")
if not _o.environ.get("SANDBOX") or not (_h + "/").startswith(_sb + "/") or _h == _o.path.realpath(_pw.getpwuid(_o.getuid()).pw_dir):
    raise SystemExit("REFUSING to run %s: it writes fake logins under HOME (%s). Run it in a sandbox: tests/sandbox.sh python3 %s (or tests/run-unit.sh <name>)" % (_s.argv[0], _h, _s.argv[0]))
import json
import os
import sys
import tempfile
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
    else:
        print(f"ok   {name}")


TX = T / "tx.jsonl"
TAIL = 12000


def fresh(p=TX, tail=TAIL):
    """What a reader that has never seen the file gets: the rows, the queue, the links."""
    keep = (dict(opq._TX_CACHE), dict(opq._TX_LINKS))
    opq._TX_CACHE.clear(); opq._TX_LINKS.clear()
    try:
        rows, queued = opq._read_transcript(p, tail)
        return rows, queued, opq.transcript_links(p, tail)
    finally:
        opq._TX_CACHE.clear(); opq._TX_CACHE.update(keep[0])
        opq._TX_LINKS.clear(); opq._TX_LINKS.update(keep[1])


def polled(p=TX, tail=TAIL):
    rows, queued = opq._read_transcript(p, tail)
    return rows, queued, opq.transcript_links(p, tail)


def write_raw(text):
    with open(TX, "a", encoding="utf-8") as f:
        f.write(text)


def artifact(n):
    """The Artifact tool publishing a page, and its result."""
    uid = f"toolu_art{n:04d}"
    use = {**cc._base(None, "/srv/gf"), "type": "assistant", "message": {"role": "assistant", "content": [
        {"type": "tool_use", "id": uid, "name": "Artifact", "input": {"file_path": f"/tmp/page{n}.html", "title": f"Page {n}"}}]}}
    res = {**cc._base(None, "/srv/gf"), "type": "user", "message": {"role": "user", "content": [
        {"tool_use_id": uid, "type": "tool_result", "content": f"Published https://claude.ai/code/artifact/{n:08d}-aaaa-bbbb-cccc-dddddddddddd"}]}}
    return use, res


pad = "y" * 120
cc.append(TX, cc.user_turn("hello", None))
same = True
steps = 0
for i in range(60):
    k = i % 6
    if k == 0:
        cc.append(TX, cc.user_turn(f"message {i} {pad}"), cc.said(f"Reply {i} with **bold** {pad}"))
    elif k == 1:
        cc.append(TX, cc.tool_use(f"ls {i}"), cc.tool_result(f"out {i}"), cc.queue_op("enqueue", f"queued {i}"))
    elif k == 2:  # two pages: the second call's result first
        (u1, r1), (u2, r2) = artifact(i), artifact(i + 1000)
        cc.append(TX, u1, u2, r2, r1)
    elif k == 3:
        row = json.dumps(cc.said(f"Half-written reply {i} {pad}")) + "\n"
        write_raw(row[:40])  # a line written in two parts: a poll can land between them
        same &= polled() == fresh()
        steps += 1
        write_raw(row[40:])
    elif k == 4:
        cc.append(TX, cc.queue_op("dequeue"), cc.queued_command(f"mid-turn {i}"), cc.queue_op("remove", f"queued {i - 3}"))
    else:
        cc.append(TX, cc.said(f"Plain {i}"), cc.queue_op("popAll") if i % 12 == 5 else cc.tool_use(f"echo {i}"))
    same &= polled() == fresh()
    steps += 1
size = TX.stat().st_size
check(f"a growing file, read at {steps} points: each read gives what a fresh read gives", same)
check("… its window slid past the start (the test reaches what it means to)", size > 3 * TAIL, size)
cc.append(TX, cc.queue_op("enqueue", "still waiting"))
rows, queued, links = polled()
check("… rows, queued messages and published pages are all there", len(rows) > 10 and "still waiting" in queued and len(links) >= 1,
      (len(rows), queued, len(links)))

# a poll after a small append parses only the new lines
calls = []
real = opq.json.loads
opq.json.loads = lambda s, *a, **kw: (calls.append(1), real(s, *a, **kw))[1]
try:
    cc.append(TX, cc.user_turn("one more"), cc.said("And one more reply."))
    rows2, _, _ = polled()
finally:
    opq.json.loads = real
check("a poll after two new lines parses only those (rows and links: at most 4 lines)", len(calls) <= 4, len(calls))
check("… and has them", [r["text"] for r in rows2[-2:]] == ["one more", "And one more reply."], [r["text"] for r in rows2[-2:]])

# rewritten: shorter, the same size with other words, or replaced by a new file
data = TX.read_bytes()
TX.write_bytes(data[: len(data) // 2].rsplit(b"\n", 2)[0] + b"\n")
check("a file cut shorter is read afresh", polled() == fresh())
data = TX.read_bytes()
TX.write_bytes(data.replace(b"Plain", b"Other"))
check("a file rewritten at the same size is read afresh", polled() == fresh() and any(r["text"].startswith("Other") for r in polled()[0]))
tmp = T / "tx.new"
tmp.write_bytes(TX.read_bytes() + (json.dumps(cc.said("after the swap")) + "\n").encode())
os.replace(tmp, TX)
check("a file replaced by another is read afresh", polled() == fresh() and polled()[0][-1]["text"] == "after the swap")

# a line separator inside a message (Claude Code writes U+2028 as it is): the message still shows
write_raw(json.dumps(cc.said("first second"), ensure_ascii=False) + "\n")
rows3 = polled()[0]
check("a message with a line separator (U+2028) in it shows", rows3[-1]["text"] == "first second", rows3[-1]["text"])
check("… the same as a fresh read", polled() == fresh())

# the whole file inside the window (no cut first line), then growing past it
small = T / "small.jsonl"
cc.append(small, cc.user_turn("tiny"))
check("a file smaller than the window: every row", [r["text"] for r in polled(small, 10 ** 6)[0]] == ["tiny"])
for i in range(5):
    cc.append(small, cc.said(f"r{i}"))
    check(f"… growing ({i + 1})", polled(small, 10 ** 6) == fresh(small, 10 ** 6))
print("ok" if not fails else f"{fails} failed")
sys.exit(1 if fails else 0)
