"""opq_late — what was written on a task after its worker last read it: notes, and changes to its plan file.

`q note` only wrote an event, and a resumed worker got the answer that woke it and nothing else: it could
work to a limit the operator had since replaced, or finish without steps added to its plan later. Now, with no model:

  start, resume  everything not read yet goes with the brief or the resume message, oldest first (q-dispatch, opq_nodes)
  q done         refused once if something came while the worker ran: it is shown, and the next q done goes through

Only the operator's and Varys's notes count: another session's note is never an order.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

import opq

ORDERS_FROM = ("operator", "godfather")
STARTS = ("worker-started", "worker-resumed")
WOKE = ("answered", "redo", "approved", "need-approved")   # what a resume message comes from: its time is named
PLAN_LINES = 120


def _key(tid) -> str:
    return f"late_seen:{int(tid)}"


def _last(con, tid, kinds) -> int:
    r = con.execute(f"SELECT max(id) FROM events WHERE task_id=? AND kind IN ({','.join('?' * len(kinds))})", (tid, *kinds)).fetchone()
    return r[0] or 0


def _plan(t) -> str:
    try:
        return Path(t["plan_path"]).read_text(errors="replace") if t["plan_path"] else ""
    except OSError:
        return ""


def pending(con, t, fresh: bool = False) -> tuple[str, dict]:
    """(what the worker hasn't read, '' for nothing; the mark to keep once it has). fresh: a new session, which has read
    only its brief, so notes count from the plan on (its planner read the ones before)."""
    tid = t["id"]
    try:
        seen = json.loads(opq.kv_get(con, _key(tid)) or "{}")
    except ValueError:
        seen = {}
    since = _last(con, tid, ("planned",)) if fresh else seen.get("event")
    if since is None:  # it started before this was kept
        since = _last(con, tid, STARTS)
    top = con.execute("SELECT max(id) FROM events WHERE task_id=?", (tid,)).fetchone()[0] or 0  # first: a note written now waits
    notes = con.execute(f"SELECT id, at, text FROM events WHERE task_id=? AND kind='note' AND id>? AND id<=? AND actor IN "
                        f"({','.join('?' * len(ORDERS_FROM))}) ORDER BY id", (tid, since, top, *ORDERS_FROM)).fetchall()
    plan, brief = _plan(t), t["brief"] or ""
    old = brief if fresh or "plan" not in seen else seen["plan"]
    had = {ln.strip() for ln in old.splitlines()}
    new = [ln.rstrip() for ln in plan.splitlines() if ln.strip() and ln.strip() not in had] if old else []
    gone = 0
    if old and not fresh and "plan" in seen:
        has = {ln.strip() for ln in plan.splitlines()}
        gone = sum(1 for ln in old.splitlines() if ln.strip() and ln.strip() not in has) if plan else 0
    mark = {"event": top, "plan": plan}
    out = []
    if notes:
        out.append("Notes on the task, oldest first:\n" + "\n".join(
            f"[{time.strftime('%d %b %H:%M', time.localtime(n['at']))}] {(n['text'] or '').strip()}" for n in notes))
    if new or gone:
        what = "\n".join(new[:PLAN_LINES]) + (f"\n… and {len(new) - PLAN_LINES} more lines" if len(new) > PLAN_LINES else "")
        out.append(f"The plan file changed ({t['plan_path']})." + (f" Lines that are new:\n{what}" if new else "")
                   + (f"\n{gone} line(s) were taken out or reworded: read the file again." if gone else ""))
    return "\n\n".join(out), mark


def read(con, tid, mark: dict):
    """The worker has it now."""
    opq.kv_set(con, _key(tid), json.dumps(mark))


def with_message(con, t, fresh: bool = False) -> tuple[str, dict]:
    """What to add to a brief or a resume message ('' for nothing), and the mark to keep if the session starts."""
    text, mark = pending(con, t, fresh)
    if not text:
        return "", mark
    when = ""
    if not fresh:
        r = con.execute(f"SELECT at FROM events WHERE task_id=? AND kind IN ({','.join('?' * len(WOKE))}) ORDER BY id DESC LIMIT 1",
                        (t["id"], *WOKE)).fetchone()
        when = f" The message above is from {time.strftime('%d %b %H:%M', time.localtime(r['at']))}." if r else ""
    return ("\n\nALSO WRITTEN ON THIS TASK, AND NOT READ BY YOU YET. These are orders too. Where two things differ, the later one "
            f"holds, also over an earlier answer, limit or approval.{when} A note may only record what you were already told.\n\n{text}"), mark


def before_done(con, t) -> str:
    """Why q done can't go through yet, or ''. What it shows counts as read, so it stops a worker once."""
    text, mark = pending(con, t)
    if not text:
        return ""
    read(con, t["id"], mark)
    return ("this was written on the task while you worked, and you haven't read it. Do what it still asks for, then run q done again "
            f"(straight away if it is done already, or if the change to the plan is your own).\n\n{text}")
