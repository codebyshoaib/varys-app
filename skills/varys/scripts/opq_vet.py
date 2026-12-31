"""opq_vet — a session's fact is provisional until the operator approves the task it came from.

Workers and planners write facts straight into the knowledge base: they know the details, and a handoff would lose some. But
they write them before `q done`, so what a sent-back or dropped task got wrong used to be in the next brief all the same. Now
kb_facts.held names the task a session's fact waits on:

  held N     task N isn't approved: only N itself and the tasks that wait on it ("after #N") see the fact, and it says so.
             It marks no older fact out of date
  NULL       permanent: the task was approved, or the operator, Varys or a file recorded it
  recheck    N was sent back: its session must keep, fix or drop each of these before `q done` goes through

Approval is a trigger on tasks.status, so every way of closing a task counts and none can be forgotten. A dropped task's facts
stay held: out of every brief, on the page with their label, and `q kb confirm <n>` makes one permanent.
Facts from before this have held NULL.
"""
from __future__ import annotations

import opq

HELD_ROLES = ("worker", "planner")
# A fact approved today may be older than ones that are live already: those are held against it again (opq_replace.check)
TRIGGER = """CREATE TRIGGER IF NOT EXISTS kb_held_done AFTER UPDATE OF status ON tasks WHEN NEW.status='done' AND OLD.status IS NOT 'done' BEGIN
  UPDATE kb_facts SET checked=0 WHERE held IS NULL AND forgotten=0
    AND id > (SELECT min(id) FROM kb_facts WHERE held=NEW.id AND forgotten=0)
    AND page_id IN (SELECT page_id FROM kb_facts WHERE held=NEW.id AND forgotten=0);
  UPDATE kb_facts SET held=NULL, recheck=0 WHERE held=NEW.id;
END"""


def ensure(con):
    """The columns and the trigger, after opq_replace.ensure (the trigger names its column)."""
    have = {r["name"] for r in con.execute("PRAGMA table_info(kb_facts)")}
    if "held" not in have:
        con.execute("ALTER TABLE kb_facts ADD COLUMN held INTEGER")
    if "recheck" not in have:
        con.execute("ALTER TABLE kb_facts ADD COLUMN recheck INTEGER NOT NULL DEFAULT 0")
    con.execute(TRIGGER)


def holder(con, who: str) -> int | None:
    """The task a fact by this actor waits on ("worker#12" -> 12), or None: it is permanent at once."""
    role, _, tid = who.partition("#")
    if role not in HELD_ROLES or not tid.isdigit():
        return None
    r = con.execute("SELECT status FROM tasks WHERE id=?", (int(tid),)).fetchone()
    return int(tid) if r and r["status"] != "done" else None


def behind(con, tid) -> set:
    """The tasks whose provisional facts this one may see: itself, and those it waits on, however far back."""
    if not tid:
        return set()
    seen, todo = {int(tid)}, [int(tid)]
    while todo:
        for r in con.execute("SELECT d.on_id FROM task_deps d JOIN tasks t ON t.id=d.on_id WHERE d.task_id=? AND t.status!='dropped'", (todo.pop(),)):
            if r["on_id"] not in seen:
                seen.add(r["on_id"])
                todo.append(r["on_id"])
    return seen


def visible(con, facts: list[dict], tid=None) -> list[dict]:
    """The facts a task (or, without one, everybody) may be told."""
    if not any(f.get("held") for f in facts):
        return facts
    ok = behind(con, tid)
    return [f for f in facts if not f.get("held") or f["held"] in ok]


def label(f: dict) -> str:
    return f"from #{f['held']}, not approved yet" if f.get("held") else ""


# ── sent back ─────────────────────────────────────────────────────────────────────────────────

def open_facts(con, tid) -> list[dict]:
    return [dict(r) for r in con.execute("SELECT * FROM kb_facts WHERE held=? AND recheck=1 AND forgotten=0 ORDER BY id", (tid,))]


def _lines(facts: list[dict]) -> str:
    return "\n".join(f"  [{f['id']}] {opq._cut(f['text'], 160)}" for f in facts)


HOW = 'q kb keep <n>… (still true) · q kb fix <n> "<the fact as it is now>" · q kb drop <n>… (wrong, or no longer so)'


def sent_back(con, tid) -> str:
    """The task goes back: its provisional facts must be looked at again. What to add to the words the session gets."""
    con.execute("UPDATE kb_facts SET recheck=1 WHERE held=? AND forgotten=0", (tid,))
    fs = open_facts(con, tid)
    if not fs:
        return ""
    return ("\n\nYou saved these facts before the work came back. Once it is right, go through them; q done waits until each one is settled: "
            f"{HOW}\n{_lines(fs)}")


def not_settled(con, tid) -> str:
    """Why `q done` can't go through yet, or nothing."""
    fs = open_facts(con, tid)
    return "" if not fs else (f"{len(fs)} fact(s) you saved before the work was sent back still need a look. {HOW}\n{_lines(fs)}")


def settle(con, fid, action: str, tid, text: str | None = None) -> dict:
    """keep, drop or fix one of a task's own provisional facts. The operator's and other tasks' facts are out of reach."""
    import opq_kb
    f = opq_kb._fact(con, fid)
    if not tid or f.get("held") != int(tid):
        raise ValueError(f"fact {f['id']} isn't one of this task's own provisional facts: say what you know with q kb note")
    if f["forgotten"]:
        raise ValueError(f"fact {f['id']} was dropped already")
    new = None
    if action == "fix":
        new = opq_kb.note(con, f["page_id"], text or "", source_kind=f["source_kind"], source_ref=f["source_ref"], task=f["task_id"])
        if new["id"] == f["id"]:  # the same words: that is a keep
            action, new = "keep", None
    if action == "keep":
        con.execute("UPDATE kb_facts SET recheck=0 WHERE id=?", (f["id"],))
    else:
        con.execute("UPDATE kb_facts SET forgotten=1, recheck=0 WHERE id=?", (f["id"],))
    opq.event(con, int(tid), "kb", f"{action} fact {f['id']}" + (f" as fact {new['id']}" if new else ""))
    return new or f
