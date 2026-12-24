"""opq_canvas — the door between the goals and Varys Canvas (#47): one note per goal, with its live steps inside.

Steps live only in the goals list (opq_lists); a note in Varys Canvas names its goal and shows them.

How the two talk: browser → Canvas's own server → this dashboard, both servers on this computer. link() writes
canvas-link.json beside Varys's config, readable by the operator only: this dashboard's address and a key. The key does three
things and nothing else: read one goal, tick or reopen a step right under it, undo that. It is not the dashboard's token
(which opens everything, approvals included), and it is taken from this computer only, never through the phone link. It
limits mistakes; it is not a wall: a program that runs as the operator can read the file, and could run `q list` anyway.

goal() is what a note shows, change() a tick from it, door() the two as the dashboard serves them, opens() whether a Canvas
that can open goals answers (The Climb's "Open note" button)."""
from __future__ import annotations

import http.client
import json
import os
import re
import secrets
import tempfile
import threading
import time
from collections import OrderedDict

import opq
import opq_climb
import opq_lists as L

LINK_FILE = opq.CONFIG_FILE.parent / "canvas-link.json"
HEADER = "X-Varys-Canvas-Key"
ROUTE = "/api/canvas/goal/"
FRESH = 3.0                  # seconds the answer to "is Canvas there" is kept
SEEN_KV = "canvas_goals"     # a Canvas that can open goals has answered: from then on the button says why it can't
UNDO_MAX = 50


def port(cfg: dict) -> int:
    """Where Canvas answers on this computer (CANVAS_PORT, else its own default), or 0 with CANVAS=off."""
    if (cfg.get("CANVAS") or "on").strip().lower() == "off":
        return 0
    p = (cfg.get("CANVAS_PORT") or "").strip()
    return int(p) if p.isdigit() and 0 < int(p) < 65536 else 8776


# ── the key ───────────────────────────────────────────────────────────────────────────────────

def _read() -> dict:
    try:
        d = json.loads(LINK_FILE.read_text())
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) and re.fullmatch(r"[A-Za-z0-9_-]{24,100}", str(d.get("key") or "")) else {}


def link(cfg: dict) -> dict | None:
    """Writes the link file (the key is kept): when the dashboard starts, and when CANVAS is turned on again. CANVAS=off
    takes it away."""
    if not port(cfg):
        LINK_FILE.unlink(missing_ok=True)
        return None
    d = {"url": f"http://127.0.0.1:{int(cfg['UI_PORT'])}", "key": _read().get("key") or secrets.token_urlsafe(32)}
    LINK_FILE.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=LINK_FILE.parent, prefix=".canvas-link")  # made 0600
    with os.fdopen(fd, "w") as f:
        f.write(json.dumps(d) + "\n")
    os.replace(tmp, LINK_FILE)
    return d


def allowed(key: str | None) -> bool:
    want = _read().get("key")
    return bool(want) and port(opq.config()) > 0 and secrets.compare_digest((key or "").encode(), want.encode())


# ── one goal ──────────────────────────────────────────────────────────────────────────────────

class Gone(ValueError):
    """There is no such goal (any more), or that isn't one of its steps."""


def _goal(con, slug: str, n: int):
    lst = con.execute("SELECT * FROM lists WHERE slug=? AND goals=1 AND archived=0", (slug,)).fetchone()
    it = lst and con.execute("SELECT * FROM list_items WHERE list_id=? AND n=? AND parent_id IS NULL AND status!='dropped'", (lst["id"], n)).fetchone()
    if not it:
        raise Gone("that goal isn't in The Climb")
    return lst, it


def goal(con, slug: str, n: int) -> dict:
    """{list, n, text, due, today, done, all, top, steps: [{n, text, due, milestone, closed, note}]}, the steps by day."""
    L.sync(con)
    lst, _ = _goal(con, slug, n)
    rows = con.execute("SELECT * FROM list_items WHERE list_id=?", (lst["id"],)).fetchall()
    v = opq_climb.view(rows)
    g = next(x for x in v["goals"] if x["n"] == n)
    by = {r["n"]: r for r in rows}

    def step(r):
        note = L.label(r, L._task_of(con, r["task_id"])) if r["status"] in ("task", "waiting", "decided") else ""
        return {"n": r["n"], "text": r["text"], "due": r["due"], "milestone": bool(r["milestone"]), "closed": r["status"] in L.CLOSED, "note": note}
    return {"list": lst["slug"], "n": n, "text": g["text"], "due": g["due"], "today": v["today"], "done": g["done"], "all": g["all"],
            "top": g["top"], "steps": [step(by[k]) for k in g["steps"]]}


_undo: OrderedDict = OrderedDict()  # what a tick from a note changed, by a one-time id; gone when the dashboard restarts
_undo_lock = threading.Lock()


def change(con, slug: str, n: int, body: dict) -> dict:
    """{action: tick | reopen, n: a step right under the goal, all} or {action: undo, undo: from an earlier answer}. The rules
    are q list's: a step with open items under it is refused (OpenUnder) unless all. Recorded as the operator's."""
    lst, g = _goal(con, slug, n)
    act, out = body.get("action"), {"ok": True}
    if act == "undo":
        with _undo_lock:
            u = _undo.get(str(body.get("undo") or ""))
            if not u or u[0] != g["id"]:
                raise L.Refused("nothing to undo")
            del _undo[body["undo"]]
        L.undo(con, lst, u[1], who="operator")
    elif act in ("tick", "reopen"):
        k = body.get("n")
        if not isinstance(k, int) or not con.execute("SELECT 1 FROM list_items WHERE list_id=? AND n=? AND parent_id=? AND status!='dropped'",
                                                     (lst["id"], k, g["id"])).fetchone():
            raise Gone("that isn't a step of this goal")
        was = L.was(con, lst, k)
        L.set_status(con, lst, [k], act, who="operator", all_=body.get("all") is True)
        out["undo"] = secrets.token_urlsafe(12)
        with _undo_lock:
            _undo[out["undo"]] = (g["id"], was)
            while len(_undo) > UNDO_MAX:
                _undo.popitem(last=False)
    else:
        raise L.Refused("tick, reopen or undo")
    return {**out, "goal": goal(con, slug, n)}


def door(con, path: str, body: dict | None = None) -> tuple[int, dict]:
    """GET (body None) or POST /api/canvas/goal/<list>/<n>, the key already checked."""
    m = re.fullmatch(r"([a-z0-9-]{1,60})/(\d{1,9})", path[len(ROUTE):])
    try:
        if not m:
            raise Gone("that goal isn't in The Climb")
        slug, n = m.group(1), int(m.group(2))
        return 200, goal(con, slug, n) if body is None else change(con, slug, n, body)
    except L.OpenUnder as e:
        return 409, {"error": "there are open items under it", "open": e.open}
    except Gone as e:
        return 404, {"error": str(e), "gone": True}
    except ValueError as e:
        return 400, {"error": str(e)}


# ── is Canvas there? ──────────────────────────────────────────────────────────────────────────

_there: dict = {"at": None, "port": None, "is": None}


def _ask(p: int) -> bool | None:
    """True: a Canvas that can open goals. False: something else answers there (an older Canvas). None: nothing answers."""
    c = http.client.HTTPConnection("127.0.0.1", p, timeout=1.5)
    try:
        c.request("GET", "/api/goals")
        r = c.getresponse()
        return r.status == 200 and json.loads(r.read(1000)).get("goals") is True
    except (ValueError, AttributeError):
        return False
    except (OSError, http.client.HTTPException):
        return None
    finally:
        c.close()


def opens(con, cfg: dict) -> dict:
    """{goals: on | off | none, port}: on, the button opens notes; off, a Canvas that could has stopped; none, no button."""
    p = port(cfg)
    if bool(p) != LINK_FILE.exists():  # the setting changed while this runs
        link(cfg)
    if not p:
        return {"goals": "none", "port": 0}
    if _there["at"] is None or time.monotonic() - _there["at"] > FRESH or _there["port"] != p:
        there = _ask(p)
        _there.update({"port": p, "is": there, "at": time.monotonic()})
    seen, there = opq.kv_get(con, SEEN_KV) == "1", _there["is"]
    if there is not None and there != seen:
        opq.kv_set(con, SEEN_KV, "1" if there else "0")
    return {"goals": "on" if there else "off" if there is None and seen else "none", "port": p}
