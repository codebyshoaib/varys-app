"""opq_slash.py — the dashboard's slash commands (#80).

Typing "/" in a Varys box on the
dashboard (the chat, the classic view's box under the card, a task's box) opens a menu of these. They run on this PC
through the same q commands the buttons run, as the operator, and answer in the chat as a Dashboard row: no Varys
turn, nothing in its context. Anything else goes to Varys as text (typed with opq.CHAT_TAG in front, so a first
"/" is never one of Claude Code's own commands).

One table (COMMANDS) serves the menu (GET /api/slash), the parser and the help. godfather-ui runs them: a do-command
through run_action, the code behind /api/act, so a command does exactly what its button does, with the same checks
and the same "dashboard" event. Each answer is kept as an event (kind "slash", the words masked) and comes back with
/api/chat as a Dashboard row where it happened, so a reload, the app window and another device show it too.
"""
from __future__ import annotations

import json
import re

import opq

COMMANDS = (
    # name, args ("" none · "N" a task · "N [x]" a task, then optional words · "text" words), group (look | do),
    # what (the menu's line), task (offered in a task's box, where N is that task), pick (which tasks the menu lists for N)
    {"name": "needs", "args": "", "group": "look", "what": "What waits on you, with the same buttons as Needs you"},
    {"name": "status", "args": "", "group": "look", "what": "Accounts, the machine, what's running"},
    {"name": "plan", "args": "N", "group": "look", "what": "Open a task's plan", "task": "Read the plan (Details › Plan)", "pick": "plan"},
    {"name": "stats", "args": "", "group": "look", "what": "Today in one line, and Open Stats"},
    {"name": "offhours", "args": "", "group": "look", "what": "When work starts by itself; change it in Settings"},
    {"name": "pins", "args": "", "group": "look", "what": "Your pinned links, and open the Pins page"},
    {"name": "settings", "args": "", "group": "look", "what": "Open Settings"},
    {"name": "help", "args": "", "group": "look", "what": "This list"},
    {"name": "approve", "args": "N [note]", "group": "do", "what": "The same as its Approve button", "task": "Approve, as its button does",
     "pick": "approve"},
    # #374: a finished task waits at Done? for the operator's OK. Several numbers close several (a release train): /done-approve 196 197 198
    {"name": "done-approve", "args": "N [note]", "group": "do", "what": "Approve a finished task as done (Done?)",
     "task": "Approve it as done", "pick": "done"},
    {"name": "send-back", "args": "N text", "group": "do", "what": "Send a finished task back with your words",
     "task": "Send it back with your words", "pick": "done"},
    {"name": "now", "args": "N", "group": "do", "what": "Plan it or start it now (usage and memory still rule)", "task": "Plan it or start it now",
     "pick": "now"},
    {"name": "hold", "args": "N [why]", "group": "do", "what": "Nothing starts it until you release it", "task": "Nothing starts it until released",
     "pick": "hold"},
    {"name": "release", "args": "N", "group": "do", "what": "Back in the queue", "task": "Back in the queue", "pick": "release"},
    {"name": "add", "args": "text", "group": "do", "what": "A new task; a planner writes its plan first"},
)
BY_NAME = {c["name"]: c for c in COMMANDS}
# a step of these kinds asks once more before /approve runs it: a typed number can be a typo, and these can't be taken back
RISKY = ("production", "data", "send", "share", "credential", "payment", "delete")
KEEP_DAYS = 7  # how far back the chat's Dashboard rows go
_NUM = re.compile(r"^#?\s*(\d+)\b\s*(.*)$", re.S)
_NEED = re.compile(r"^(?:need\s*#?\s*|n)(\d+)\b\s*(.*)$", re.S | re.I)


def menu() -> list[dict]:
    """The commands for the page's menu: name, args, group, what, and for a task's box its words there (task)."""
    return [{k: c.get(k) for k in ("name", "args", "group", "what", "task", "pick")} for c in COMMANDS]


def parse(text: str, task: int | None = None) -> dict:
    """What a line typed in a Varys box asks for. {"pass": True}: not one of these commands (the page sends it to
    Varys as text). {"error": words}: one of them, written so it can't run. Else {"name", "id", "rest"}: id is a
    task number as a string, or "n<need>" for a need with no task (/approve need 31); rest the note, the why or the
    task's words. In a task's box (task), N is that task and only its commands count; anything else is said about it.
    An argless command with words after it ("/help me read the plan") is a sentence: it goes to Varys."""
    s = (text or "").strip()
    typed = re.match(r"^q\s+(done-approve|send-back)\b\s*(.*)$", s, re.S | re.I)  # #374: `q done-approve 12` typed in a box runs as /done-approve
    if typed:
        s = f"/{typed.group(1).lower()} {typed.group(2).strip()}".strip()
        s = re.sub(r"\s+(['\"])(.*)\1$", lambda mm: " " + mm.group(2), s, flags=re.S)  # q send-back 12 "words"
    m = re.match(r"^/([A-Za-z][\w-]*)(?:\s+(.*))?$", s, re.S)
    if not m:
        return {"pass": True}
    name, rest = m.group(1).lower(), (m.group(2) or "").strip()
    c = BY_NAME.get(name)
    if not c or (task is not None and not c.get("task")):
        return {"pass": True}
    args = c["args"]
    if not args:
        return {"pass": True} if rest else {"name": name, "id": None, "rest": ""}
    if args == "text":
        return {"name": name, "id": None, "rest": rest} if rest else {"error": f"/{name} needs the task's words: /{name} check the backups"}
    if task is not None:  # a task's box: N is the task; its own number may be typed, another one may not
        n = _NUM.match(rest)
        if n and n.group(1) != str(task):
            return {"error": f"In #{task}'s box /{name} is for #{task}. For #{n.group(1)}, use the chat."}
        tid, rest = str(task), (n.group(2).strip() if n else rest)
    else:
        nd = _NEED.match(rest) if name == "approve" else None
        n = _NUM.match(rest)
        if nd:
            tid, rest = "n" + nd.group(1), nd.group(2).strip()
        elif n:
            tid, rest = n.group(1), n.group(2).strip()
        else:
            return {"pass": True}  # "/approve the search plan": words for Varys, not a number
    if args == "N" and rest:
        return {"error": f"/{name} takes a task number only: /{name} {tid.lstrip('n')}"}
    if args == "N text" and not rest:
        return {"error": f"/{name} needs your words: /{name} {tid.lstrip('n')} ship it to production"}
    if name in ("done-approve", "send-back") and tid.startswith("n"):
        return {"error": f"/{name} is for a task waiting at Done?, not a need"}
    return {"name": name, "id": tid, "rest": rest}


def risky_steps(con, tid: str) -> list[dict]:
    """The open steps /approve <tid> would approve that ask once more first (RISKY kinds, a run's own scratch cleanup
    aside), as cards; [] for a plan (plans approve on Enter, like one click today) or anything q will refuse anyway."""
    if tid.startswith("n"):
        rows = con.execute("SELECT * FROM needs WHERE id=? AND status='open' AND task_id IS NULL", (int(tid[1:]),)).fetchall()
    else:
        t = con.execute("SELECT status FROM tasks WHERE id=?", (int(tid),)).fetchone()
        if not t or t["status"] == "plan_ready":
            return []
        rows = con.execute("SELECT * FROM needs WHERE task_id=? AND status='open' ORDER BY id", (int(tid),)).fetchall()
    return [opq.need_card(n) for n in rows if opq.need_kind(n) in RISKY and not opq.scratch_cleanup(n)]


def confirm_card(con, tid: str, steps: list[dict]) -> dict:
    """The question /approve asks first: "Approve #17's production step?", each step's words, who it touches, the undo."""
    kinds = list(dict.fromkeys(s["kind"] for s in steps))
    if tid.startswith("n"):
        n = con.execute("SELECT session FROM needs WHERE id=?", (int(tid[1:]),)).fetchone()
        whose, title = f"need {tid[1:]}'s", (n["session"] if n and n["session"] else "")
    else:
        t = con.execute("SELECT title FROM tasks WHERE id=?", (int(tid),)).fetchone()
        whose, title = f"#{tid}'s", (t["title"] if t else "")
    what = f"{kinds[0]} step" if len(steps) == 1 else f"{len(steps)} steps ({', '.join(kinds)})"
    return {"ask": f"Approve {whose} {what}?", "title": opq.mask(title or ""), "target": tid, "need_ids": [s["id"] for s in steps],
            "steps": [{k: s.get(k) for k in ("kind", "ask", "text", "touches", "yes_does", "undo", "risk")} for s in steps]}


def asked_ids(con, eid) -> set | None:
    """The steps a confirm card asked about (its need ids), while it is unanswered; None for no such card. /approve runs
    without asking again only when every risky step still open was on the card the operator pressed."""
    m = re.match(r"^(?:sl-)?(\d+)$", str(eid if eid is not None else ""))
    e = con.execute("SELECT text FROM events WHERE id=? AND kind='slash'", (int(m.group(1)),)).fetchone() if m else None
    try:
        d = json.loads(e["text"]) if e else {}
    except ValueError:
        d = {}
    return set(d.get("need_ids") or []) if d.get("kind") == "confirm" and not d.get("done") else None


def needs_rows(con) -> dict:
    """/needs: what waits on the operator, as the Needs rows have it (opq.needs_view), with the same primary button."""
    v = opq.needs_view(con)
    rows = [{"task": r["task"], "need": r["need"], "kind": r["kind"], "ask": opq.mask(r["ask"] or ""), "title": opq.mask(r["title"] or ""),
             "risk": r["risk"], "prio": r["prio"], "primary": r["primary"]} for r in v["rows"]]
    n = len(rows)
    head = "Nothing waits on you." if not n else f"{n} wait{'s' if n == 1 else ''} on you."
    if v["waiting"]:
        head += f" {len(v['waiting'])} more wait on someone else."
    return {"out": head, "rows": rows}


def help_rows() -> list[dict]:
    return [{"name": c["name"], "args": c["args"], "group": c["group"], "what": c["what"]} for c in COMMANDS]


def tidy(out: str) -> str:
    """q's words for the chat: its "q approve: " prefix off, secrets masked, at most 4000 characters."""
    out = re.sub(r"^q(?: [a-z-]+(?: --[a-z]+)?)?: ", "", (out or "").strip())
    return opq.mask(out)[:4000]


def save(con, said: str, kind: str, ok: bool, out: str = "", ran: str | None = None, **data) -> dict:
    """Keep one answer (an event, kind "slash", task-less) and return it as the chat's row."""
    rec = {"said": opq.mask(said)[:2000], "ran": ran, "ok": bool(ok), "kind": kind, "out": out, **data}
    cur = con.execute("INSERT INTO events(task_id, at, kind, actor, text) VALUES (?,?,?,?,?)",
                      (None, opq.now(), "slash", "operator", json.dumps(rec)))
    return row(con.execute("SELECT * FROM events WHERE id=?", (cur.lastrowid,)).fetchone())


def row(e) -> dict:
    try:
        d = json.loads(e["text"] or "{}")
    except ValueError:
        d = {}
    return {**(d if isinstance(d, dict) else {}), "id": f"sl-{e['id']}", "at": opq._iso(e["at"])}


def resolve(con, eid, done: str) -> bool:
    """A confirm card answered (approved, not now): it keeps its words and loses its buttons, here and on every device."""
    m = re.match(r"^(?:sl-)?(\d+)$", str(eid or ""))
    if not m:
        return False
    e = con.execute("SELECT * FROM events WHERE id=? AND kind='slash'", (int(m.group(1)),)).fetchone()
    if not e:
        return False
    d = json.loads(e["text"] or "{}")
    if d.get("kind") != "confirm" or d.get("done"):
        return False
    d["done"] = done
    con.execute("UPDATE events SET text=? WHERE id=?", (json.dumps(d), e["id"]))
    return True


def chat_rows(con, days: float = KEEP_DAYS, limit: int = 80) -> list[dict]:
    """The Dashboard rows for /api/chat: the last week's answers, oldest first."""
    rows = con.execute("SELECT * FROM events WHERE kind='slash' AND at>? ORDER BY id DESC LIMIT ?",
                       (opq.now() - days * 86400, limit)).fetchall()
    return [row(e) for e in reversed(rows)]


def event_line(text: str) -> str:
    """A slash event in a list of events (the feed, q log): what was typed and the first line of the answer."""
    try:
        d = json.loads(text or "{}")
        first = (d.get("out") or (d.get("ask") if d.get("kind") == "confirm" else "") or "").strip().splitlines()
        return f"{d.get('said', '')} → {first[0] if first else d.get('kind', '')}"
    except (ValueError, AttributeError):
        return text or ""
