"""opq_wall — work or personal: every thing the chief of staff keeps has a side, and personal details stay off the work side.

One table says whose side something is on, and one function, fold(), decides what may be shown in a place. Everything that leaves
the dashboard's own page goes through it: the briefs, phone pushes, the lock screen, a spoken line, the Slack DM, a work draft.

  side      work | personal. Not known counts as personal: a detail held back costs a tap, one let out can't be taken back.
  place     open   the operator asked, or opened it: everything, each with its side
            work   a draft or an answer for the work side: personal things are left out, without a word that they exist
            any other (brief, push, lock, voice, slack): work in full, personal as one neutral line with counts
"""
from __future__ import annotations

import opq

WORK, PERSONAL = "work", "personal"
SIDES = (WORK, PERSONAL)
KINDS = ("goal", "task", "workspace")
SCHEMA = """CREATE TABLE IF NOT EXISTS sides (
  kind TEXT NOT NULL, ref TEXT NOT NULL, side TEXT NOT NULL, at REAL NOT NULL, PRIMARY KEY (kind, ref));
"""


def ensure(con):
    con.executescript(SCHEMA)


def parse(s) -> str:
    s = str(s or "").strip().lower()
    if s not in SIDES:
        raise ValueError("the side is work or personal")
    return s


def put(con, kind: str, ref, side: str):
    if kind not in KINDS:
        raise ValueError(f"a side is set on a {', a '.join(KINDS)}")
    con.execute("INSERT OR REPLACE INTO sides(kind, ref, side, at) VALUES (?,?,?,?)", (kind, str(ref), parse(side), opq.now()))


def get(con, kind: str, ref) -> str | None:
    """The side set for it, or None when nobody said."""
    r = con.execute("SELECT side FROM sides WHERE kind=? AND ref=?", (kind, str(ref))).fetchone()
    return r["side"] if r else None


def of_task(con, t) -> str:
    """A task's own side, else its workspace's, else personal."""
    ws = t["workspace"] if "workspace" in t.keys() else None
    return get(con, "task", t["id"]) or (get(con, "workspace", ws) if ws else None) or PERSONAL


def of_goal(con, slug: str, n) -> str:
    return get(con, "goal", f"{slug}:{n}") or PERSONAL


def is_work(x: dict) -> bool:
    return x.get("side") == WORK


def line(items: list[dict]) -> str:
    """'Personal: 2 items, 1 due today', and nothing that says what they are."""
    if not items:
        return ""
    due, late = (sum(1 for x in items if x.get(k)) for k in ("due_today", "late"))
    return (f"Personal: {len(items)} item{'s' if len(items) != 1 else ''}" + (f", {due} due today" if due else "") + (f", {late} late" if late else ""))


def fold(items: list[dict], place: str) -> tuple[list[dict], str]:
    """(what may be shown in this place, the one line that stands for the rest)."""
    if place == "open":
        return list(items), ""
    mine = [x for x in items if not is_work(x)]
    return [x for x in items if is_work(x)], "" if place == "work" else line(mine)
