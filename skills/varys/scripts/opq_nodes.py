"""opq_nodes — other computers as nodes of this Varys (#263, Varys 1.0 step 1). Standard library only.

This PC
stays the hub: the queue, the dashboard, Varys, the needs and approvals live here. Another computer of the
operator's joins once with a one-time code and then pulls the work pinned to it (`q add … --node NAME`):

  hub   q node add NAME          a join code (works once, for 15 minutes), shown on this screen only
        q node ls | pause | resume | revoke NAME
  node  ./setup.sh --node        q, the gate, rc-new and a timer that runs `q node tick` every minute
        q node join HUB CODE     the node's key (32 random bytes) goes to ~/.config/varys/node.json (mode
                                 600); the hub keeps only its sha256
        q node ws add NAME PATH  a workspace this computer may work in (by the hub's workspace name)
        q node status

How they talk (mockup 7): the node asks, the hub answers; the hub has no way into the node. Every minute the node
says hello (POST /api/node/hello: its health, its accounts' 5-hour and weekly %, its workspaces, its sessions) and
the reply carries what to start (the task, its brief, model and workspace), lines to type into its sessions, and
what to stop. A worker's q commands on the node (step, need, done, park, page, kb …: an
allow-list) go to the hub as that task (POST /api/node/q) and run there; when the hub can't be reached they wait in
an outbox and go in order later. The gate runs on the node and asks the hub for each approval it needs (POST
/api/node/approved): a step whose approval it can't check is refused, never let through.

What never leaves the node: its accounts' tokens and logins, the sessions and their transcripts, the code (it goes
out only by an approved push). The hub sees names, kinds, end dates and usage %.

Quiet (mockup 5): no hello for 3 minutes, nothing new is sent; 15 minutes, shown offline; 2 hours in off-hours, one
card on the operator's list. Revoke: its key stops working at once (401), its running tasks go back to Up next.
Version skew is refused (409): hub and node run the same major.minor.

Requests reach the hub the way the phone does (opq_remote.classify: this computer, or the private link as the owner's
own login) and must carry the node's key: Authorization: Bearer <key>.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import opq
import portable  # noqa: E402  (the session tools' own: opq_platform puts their folder on the path)
import sessions  # noqa: E402

SCHEMA = """
CREATE TABLE IF NOT EXISTS nodes (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL UNIQUE,
  key_hash TEXT,                 -- sha256 of its key (the key itself never stays here)
  os TEXT, version TEXT,
  joined_at REAL, last_seen REAL, revoked_at REAL,
  paused INTEGER NOT NULL DEFAULT 0,
  info TEXT,                     -- its last hello (JSON): health, accounts, workspaces, sessions
  quiet_card_at REAL             -- the 2-hour card, once per quiet spell
);
CREATE TABLE IF NOT EXISTS node_codes (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL,
  code_hash TEXT NOT NULL,
  created_at REAL NOT NULL,
  expires_at REAL NOT NULL,
  used_at REAL
);
CREATE TABLE IF NOT EXISTS node_msgs (
  id INTEGER PRIMARY KEY,
  node TEXT NOT NULL,
  session TEXT NOT NULL,
  text TEXT NOT NULL,
  at REAL NOT NULL,
  sent_at REAL
);
"""

NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,30}$")
CODE_TTL = 900          # a join code lasts 15 minutes and works once
NO_NEW = 180            # quiet this long: nothing new is sent to it
OFFLINE = 900           # quiet this long: offline
CARD_AFTER = 7200       # quiet this long in off-hours: one card
START_GRACE = 300       # a task sent this long ago that the node still doesn't report has died there
NODE_SLOTS = 2          # tasks one node runs at once (NODE_SLOTS setting)
# What a worker on a node may ask the hub, flag by flag (exact names: no --flag=value, no abbreviations): v takes a
# value, f a file (sent along; the hub never reads a path a node names), b nothing. The second part says what the
# words after the command may be: id_text (the task's own number, or none, then text), id (its number or none),
# id_only (its number), file (one file, sent along), kb (note | now | search, then text).
SPEC = {
    "step": ({"--why": "v", "--doc": "v", "--label": "v"}, "id_text"),
    "progress": ({}, "id_text"),
    "premise": ({}, "id_text"),
    "park": ({"--ask": "v", "--details-file": "f", "--evidence": "v", "--why": "v", "--option": "v", "--open": "b"}, "id_text"),
    "need": ({**{f"--{k}": "v" for k in ("ask", "evidence", "category", "kind", "risk", "touches", "yes", "preview", "undo",
                                         "after", "to", "draft", "can", "goes-in", "what", "cmd", "replaces")},
              "--details-file": "f"}, "id_text"),
    "done": ({**{f"--{k}": "v" for k in ("report", "live", "outcome", "where", "changed", "note", "next", "evidence",
                                         "helped", "wrong", "checked", "no-look")},
              "--report-file": "f", "--details-file": "f", "--proof": "f"}, "id"),
    "page": ({"--title": "v", "--name": "v"}, "file"),
    "artifact": ({"--title": "v", "--icon": "v"}, "file"),
    "kb": ({"--alias": "v", "--about": "v", "--said": "v", "--source": "v"}, "kb"),
    "show": ({}, "id_only"),
}
FORWARD = tuple(SPEC)
KB_VERBS = ("note", "now", "search")
MAX_UPLOAD = 20 * 1024 * 1024
MAX_BODY = 30 * 1024 * 1024     # a /api/node/q body (base64 of 20 MB); hello and join are far smaller
JOIN_TRIES = 5                  # wrong codes for one name before its code stops working
WORDS = ("PLUM RIVER KITE OTTER MAPLE CEDAR HONEY LEMON TIGER CORAL AMBER FROST RAVEN STONE MANGO OLIVE "
         "CLOUD EMBER LOTUS PIANO QUILL ROBIN SAGE TULIP").split()


def _h(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


def version_line(v: str | None) -> str:
    """major.minor of a version ("0.8.0" → "0.8")."""
    return ".".join((v or "").split(".")[:2])


# ── the hub: joining, the key, revoking ──────────────────────────────────────────────────────

def add(con, name: str) -> dict:
    """A one-time join code for a new computer called <name>: {name, code, expires_at}. Earlier unused codes for that
    name stop working."""
    name = (name or "").strip().lower()
    if not NAME_RE.match(name):
        raise ValueError("a computer's name is lowercase letters, digits and -, up to 31 (like mac-mini)")
    if name == "here":
        raise ValueError("'here' means this PC: pick another name")
    row = con.execute("SELECT * FROM nodes WHERE name=?", (name,)).fetchone()
    if row and not row["revoked_at"]:
        raise ValueError(f"{name} has joined already (q node revoke {name} first to join it again)")
    code = "-".join([secrets.choice(WORDS), secrets.choice(WORDS), f"{secrets.randbelow(90) + 10}", secrets.choice(WORDS)])
    t = opq.now()
    con.execute("UPDATE node_codes SET used_at=? WHERE name=? AND used_at IS NULL", (t, name))
    con.execute("INSERT INTO node_codes(name, code_hash, created_at, expires_at) VALUES (?,?,?,?)",
                (name, _h(code), t, t + CODE_TTL))
    opq.event(con, None, "node", f"join code made for {name} (15 minutes, once)")
    return {"name": name, "code": code, "expires_at": t + CODE_TTL}


def join(con, name: str, code: str, info: dict | None = None) -> str:
    """The node's half: a valid unused code for <name> → its key (returned once; only the hash is kept)."""
    name = (name or "").strip().lower()
    code = (code or "").strip().upper()
    t = opq.now()
    row = con.execute("SELECT * FROM node_codes WHERE name=? AND used_at IS NULL AND expires_at>? ORDER BY id DESC LIMIT 1",
                      (name, t)).fetchone()
    if not row or not hmac.compare_digest(row["code_hash"], _h(code)):
        if row:  # a wrong guess: after JOIN_TRIES of them the code stops working
            k = f"node_join_tries:{row['id']}"
            n = int(opq.kv_get(con, k, 0) or 0) + 1
            opq.kv_set(con, k, n)
            if n >= JOIN_TRIES:
                con.execute("UPDATE node_codes SET used_at=? WHERE id=?", (t, row["id"]))
                opq.event(con, None, "node", f"join code for {name} stopped after {n} wrong tries")
        raise PermissionError("that code isn't valid for this name (codes work once, for 15 minutes)")
    if con.execute("UPDATE node_codes SET used_at=? WHERE id=? AND used_at IS NULL", (t, row["id"])).rowcount != 1:
        raise PermissionError("that code was just used")
    key = secrets.token_urlsafe(32)
    info = info or {}
    con.execute("INSERT INTO nodes(name, key_hash, os, version, joined_at, last_seen) VALUES (?,?,?,?,?,?) "
                "ON CONFLICT(name) DO UPDATE SET key_hash=excluded.key_hash, os=excluded.os, version=excluded.version, "
                "joined_at=excluded.joined_at, last_seen=excluded.last_seen, revoked_at=NULL, paused=0, info=NULL, quiet_card_at=NULL",
                (name, _h(key), str(info.get("os") or "")[:40], str(info.get("version") or "")[:20], t, t))
    opq.event(con, None, "node", f"{name} joined ({info.get('os') or '?'}, {info.get('version') or '?'})", "node")
    return key


def check_key(con, key: str | None):
    """The node a key belongs to (a row), None for an unknown or revoked key."""
    if not key:
        return None
    row = con.execute("SELECT * FROM nodes WHERE key_hash=?", (_h(key),)).fetchone()
    return row if row and not row["revoked_at"] else None


def revoke(con, name: str) -> list[str]:
    """Its key stops working now; its running tasks go back to Up next (to run here unless pinned elsewhere)."""
    row = con.execute("SELECT * FROM nodes WHERE name=?", (name,)).fetchone()
    if not row or row["revoked_at"]:
        raise ValueError(f"no joined computer called {name!r}")
    con.execute("UPDATE nodes SET revoked_at=?, key_hash=NULL WHERE id=?", (opq.now(), row["id"]))
    back = []
    for t in con.execute("SELECT * FROM tasks WHERE node=? AND status NOT IN ('done','dropped')", (name,)).fetchall():
        if t["status"] == "running":  # it was running there: back in Up next, a fresh start here
            opq.update(con, t["id"], status="ready", node=None, session=None, resume_prompt=None, carry_on=None)
            opq.event(con, t["id"], "requeued", f"{name} was revoked: back in Up next, to run on this PC", "operator")
            back.append(t["id"])
        else:  # planned, waiting or parked: it just isn't pinned any more
            opq.update(con, t["id"], node=None)
            opq.event(con, t["id"], "set", f"node={name} cleared ({name} was revoked): it runs on this PC", "operator")
    opq.event(con, None, "node", f"{name} revoked" + (f"; back in Up next: {', '.join(f'#{i}' for i in back)}" if back else ""))
    return [f"{name} revoked: its key no longer works.",
            *([f"Back in Up next, to run on this PC: {', '.join(f'#{i}' for i in back)}"] if back else []),
            "Its accounts' tokens stay on that computer: their owners revoke them.",
            "Also remove it from your tailnet in Tailscale's admin console."]


def set_paused(con, name: str, on: bool):
    if not con.execute("UPDATE nodes SET paused=? WHERE name=? AND revoked_at IS NULL", (1 if on else 0, name)).rowcount:
        raise ValueError(f"no joined computer called {name!r}")
    opq.event(con, None, "node", f"{name} {'paused: nothing new goes to it' if on else 'resumed'}")


# ── the hub: state ───────────────────────────────────────────────────────────────────────────

def state_of(row, t: float | None = None) -> str:
    """ok, quiet (no hello for 3 min: nothing new goes to it), offline (15 min), paused, revoked."""
    if row["revoked_at"]:
        return "revoked"
    quiet = (t or opq.now()) - (row["last_seen"] or 0)
    if quiet > OFFLINE:
        return "offline"
    if quiet > NO_NEW:
        return "quiet"
    return "paused" if row["paused"] else "ok"


def _info(row) -> dict:
    try:
        return json.loads(row["info"] or "{}") or {}
    except ValueError:
        return {}


def view(con) -> list[dict]:
    """Every joined computer for the Nodes page, q node ls and the phone: name, state, os, version, health, accounts
    (names, kinds, usage %: never a token), workspaces, its tasks."""
    t = opq.now()
    out = []
    for row in con.execute("SELECT * FROM nodes WHERE revoked_at IS NULL ORDER BY name").fetchall():
        info = _info(row)
        tasks = [{"id": x["id"], "title": x["title"], "status": x["status"], "account": x["session_account"],
                  "started_at": x["started_at"], "prio": opq.prio_of(x)}
                 for x in con.execute("SELECT * FROM tasks WHERE node=? AND status IN ('running','planning','ready','parked') "
                                      "ORDER BY id", (row["name"],)).fetchall()]
        out.append({"name": row["name"], "state": state_of(row, t), "os": row["os"], "version": row["version"],
                    "joined_at": row["joined_at"], "last_seen": row["last_seen"], "paused": bool(row["paused"]),
                    "health": info.get("health") or {}, "accounts": info.get("accounts") or [],
                    "workspaces": info.get("workspaces") or [], "slots": info.get("slots") or NODE_SLOTS,
                    "running": sum(1 for x in tasks if x["status"] in ("running", "planning")), "tasks": tasks})
    return out


def pending_codes(con) -> list[dict]:
    return [{"name": r["name"], "expires_at": r["expires_at"]}
            for r in con.execute("SELECT * FROM node_codes WHERE used_at IS NULL AND expires_at>? ORDER BY id",
                                 (opq.now(),)).fetchall()]


def node_names(con, live_only: bool = False) -> list[str]:
    rows = con.execute("SELECT * FROM nodes WHERE revoked_at IS NULL ORDER BY name").fetchall()
    return [r["name"] for r in rows if not live_only or state_of(r) in ("ok", "paused")]


def for_session(con, session: str) -> str | None:
    """The computer a queue session runs on (None: this PC)."""
    r = con.execute("SELECT node FROM tasks WHERE session=? AND node IS NOT NULL ORDER BY updated_at DESC LIMIT 1",
                    (session,)).fetchone()
    return r["node"] if r else None


def queue_message(con, node: str, session: str, text: str):
    """A line to type into a session on that computer: it goes with the next hello's reply."""
    con.execute("INSERT INTO node_msgs(node, session, text, at) VALUES (?,?,?,?)", (node, session, text, opq.now()))


# ── the hub: a hello ─────────────────────────────────────────────────────────────────────────

def _qd():
    """q-dispatch as a module (its brief, its launch name)."""
    mod = sys.modules.get("q_dispatch")
    if mod is None:
        import importlib.machinery
        import importlib.util
        path = str(Path(__file__).resolve().parent / "q-dispatch")
        loader = importlib.machinery.SourceFileLoader("q_dispatch", path)
        spec = importlib.util.spec_from_loader("q_dispatch", loader)
        mod = importlib.util.module_from_spec(spec)
        sys.modules["q_dispatch"] = mod
        loader.exec_module(mod)
    return mod


def _ws_name(con, t) -> str | None:
    if not t["workspace"]:
        return None
    r = con.execute("SELECT name FROM workspaces WHERE id=?", (t["workspace"],)).fetchone()
    return r["name"] if r else None


def assignable(con, name: str, cfg: dict | None = None) -> list:
    """The tasks pinned to <name> that may start now as far as the queue goes (the line's own rules: approved, not
    held, its turn, its time, "after #M"): the pick-up line's rows pinned there."""
    import opq_pickup
    ids = [r["id"] for r in opq_pickup.line(con, cfg) if r.get("node") == name and r.get("node_go")]
    return [opq.get_task(con, i) for i in ids]


def hello(con, row, payload: dict, cfg: dict | None = None, assign: bool = True) -> dict:
    """A node's hello: keep what it says, settle its tasks against what it runs, and answer with what to start, the
    lines to type and what to stop."""
    cfg = cfg or opq.config()
    t = opq.now()
    name = row["name"]
    info = {k: payload.get(k) for k in ("health", "accounts", "workspaces", "sessions", "slots", "failed")}
    con.execute("UPDATE nodes SET last_seen=?, info=?, os=COALESCE(?, os), version=COALESCE(?, version), quiet_card_at=NULL "
                "WHERE id=?", (t, json.dumps(info), (payload.get("os") or None), (payload.get("version") or None), row["id"]))
    running = {}
    for s in payload.get("sessions") or []:
        try:
            running[int(s.get("task"))] = s
        except (TypeError, ValueError):
            continue
    reply = {"assign": [], "say": [], "stop": [], "paused": bool(row["paused"]), "hub_version": opq_version()}

    # what it runs, against the queue
    # (only 'running' is a node's: a pinned task is planned here, by a planner session on this PC)
    for x in con.execute("SELECT * FROM tasks WHERE node=? AND status='running'", (name,)).fetchall():
        s = running.get(x["id"])
        if s:
            acct = str(s.get("account") or "")[:40]
            if acct and acct != x["session_account"]:
                opq.update(con, x["id"], session_account=acct)  # the session's name stays the hub's own
            _watch(con, cfg, x, s, name, reply)
            continue
        if t - (x["started_at"] or 0) < START_GRACE:
            continue  # sent; it has a minute or two to come up
        why = next((f.get("error") for f in (payload.get("failed") or []) if f.get("task") == x["id"]), None)
        if x["attempts"] >= 3:
            opq.update(con, x["id"], status="parked", park_reason=f"Its session on {name} ended {x['attempts']} times without "
                       f"reporting{': ' + why if why else ''}. Its transcript stays on {name}.")
            opq.event(con, x["id"], "parked", f"kept dying on {name}", "dispatcher")
        else:
            opq.update(con, x["id"], status="ready", carry_on=1, resume_prompt=None if why else
                       "Your session ended before you reported (a crash or a restart). Check where you were, carry on, "
                       "and finish as your brief says.")
            opq.event(con, x["id"], "requeued", f"its session on {name} " + (f"didn't start: {why}" if why else
                                                                               "ended without reporting"), "dispatcher")
    # what it runs that the queue no longer wants running there: stop it
    for tid, s in running.items():
        x = con.execute("SELECT * FROM tasks WHERE id=?", (tid,)).fetchone()
        if not x or x["node"] != name or x["status"] != "running":
            reply["stop"].append({"task": tid, "now": bool(not x or x["status"] == "dropped" or x["node"] != name)})

    # what to start
    if assign and not row["paused"] and version_line(payload.get("version")) == version_line(opq_version()):
        slots = int(payload.get("slots") or cfg.get("NODE_SLOTS") or NODE_SLOTS)
        busy = con.execute("SELECT COUNT(*) FROM tasks WHERE node=? AND status='running'", (name,)).fetchone()[0]
        have = set(payload.get("workspaces") or [])
        for x in assignable(con, name, cfg):
            if busy >= slots:
                break
            ws = _ws_name(con, x)
            if ws and ws not in have:
                continue
            reply["assign"].append(_assignment(con, x, name, ws))
            busy += 1

    # the lines to type (approvals aren't sent: the gate there asks for each one, opq_nodes.approved)
    for m in con.execute("SELECT * FROM node_msgs WHERE node=? AND sent_at IS NULL ORDER BY id", (name,)).fetchall():
        reply["say"].append({"session": m["session"], "text": m["text"]})
        con.execute("UPDATE node_msgs SET sent_at=? WHERE id=?", (t, m["id"]))
    return reply


def _watch(con, cfg: dict, x, s: dict, name: str, reply: dict):
    """What the tick does for a session here, for one on a node: past its size's hours, park it and stop it; idle past
    IDLE_NUDGE_MIN without reporting, one nudge (typed with the next hello); no reaction in IDLE_GIVEUP_MIN, park it."""
    if s.get("status") == "waiting":
        return  # #43: on a prompt only the operator can answer (on that computer): not idle, not over its time
    t = opq.now()
    limit = {k: float(v) for k, v in opq.kv_list(cfg.get("MAX_HOURS") or "S=1.5,M=4,L=12").items()}.get(x["size"] or "M", 4)
    hours = (t - (x["started_at"] or t)) / 3600
    if hours > limit:
        opq.update(con, x["id"], status="parked", park_reason=f"The worker ran {hours:.1f}h on {name}, past its {limit:g}h limit, "
                   f"so it was stopped. Resume: q answer {x['id']} \"carry on\" (or q redo / q drop).")
        opq.event(con, x["id"], "parked", f"over time ({hours:.1f}h) on {name}", "dispatcher")
        reply["stop"].append({"task": x["id"], "now": True})
        return
    if s.get("status") == "busy" or not s.get("since"):
        return
    idle = t - float(s["since"])
    nudge, giveup = float(cfg.get("IDLE_NUDGE_MIN") or 20) * 60, float(cfg.get("IDLE_GIVEUP_MIN") or 60) * 60
    if idle <= nudge:
        return
    if not x["nudged_at"]:
        opq.update(con, x["id"], nudged_at=t)
        opq.event(con, x["id"], "nudged", f"idle {int(idle / 60)}m on {name}", "dispatcher")
        reply["say"].append({"session": x["session"], "text":
                             f"[queue] You've stopped without reporting task #{x['id']}. If it's finished: q done {x['id']} "
                             "--outcome \"<15 words>\" --details-file <your report>. If you're blocked: q park "
                             f"{x['id']} \"<why, 30 words>\" --ask \"<the question>\" --option \"…\" --option \"…\". Otherwise "
                             "carry on — nobody is watching this session to answer."})
    elif float(s["since"]) <= x["nudged_at"] and t - x["nudged_at"] > giveup:
        opq.update(con, x["id"], status="parked", park_reason=f"The worker on {name} didn't react to a nudge. Its transcript "
                   f"stays on {name}. Then q answer {x['id']} \"…\" to resume it, or q drop {x['id']}.")
        opq.event(con, x["id"], "parked", "didn't react to a nudge", "dispatcher")


def _assignment(con, x, name: str, ws: str | None) -> dict:
    """Mark a pinned task as sent to <name> and say what to start: its session name, brief (or resume line), model."""
    qd = _qd()
    cfg = opq.config()
    resuming = bool(x["resume_prompt"] and x["session"])
    session = qd.launch_name(x)
    model = x["model"] or cfg["WORKER_MODEL"]
    import opq_late
    late, mark = opq_late.with_message(con, x, fresh=not resuming)  # notes and plan changes it hasn't read
    text = (x["resume_prompt"] if resuming else qd.fill("worker-brief.md", x, con, None)) + late
    opq_late.read(con, x["id"], mark)
    first = (x["run_started_at"] or x["started_at"]) if resuming else None
    opq.update(con, x["id"], status="running", session=session, session_account=None, started_at=opq.now(),
               attempts=x["attempts"] + 1, nudged_at=None, resume_prompt=None, carry_on=None, poked_at=None, hold=None,
               now_flag=0, run_started_at=first or opq.now(), started_now=1 if x["now_flag"] else 0)
    if resuming:
        opq.refresh_approvals(con, x)
    opq.event(con, x["id"], "worker-resumed" if resuming else "worker-started",
              f"sent to {name}{' (' + ws + ')' if ws else ''} as {session} ({model})", "dispatcher")
    return {"task": x["id"], "title": x["title"], "session": session, "workspace": ws, "model": model,
            "resume": resuming, "prompt": text, "size": x["size"], "login_only": bool(x["login_only"])}


# ── the hub: a node's q, run here as its task ────────────────────────────────────────────────

def run_q(con, row, task_id: int, argv: list[str], files: dict | None = None) -> dict:
    """A q command a worker on <row> ran: allow-listed, for a task that is that node's, run here as that task. Files it
    named (a report, a page) came with it; they are written under the state folder and their paths swapped in."""
    files = {str(k): v for k, v in (files or {}).items()}
    t = con.execute("SELECT * FROM tasks WHERE id=?", (int(task_id),)).fetchone()
    if not t or t["node"] != row["name"] or t["status"] in ("done_check", "done", "dropped"):
        return {"rc": 2, "out": "", "err": f"#{task_id} isn't {row['name']}'s task\n"}
    why = check_argv(argv, int(task_id), set(files))
    if why:
        return {"rc": 2, "out": "", "err": f"q {argv[0] if argv else ''}: refused on the hub: {why}\n"}
    argv = list(argv)
    if files:
        root = opq.STATE_DIR / "node-files"
        drop = root / row["name"] / str(task_id) / secrets.token_hex(6)
        old = os.umask(0o077)
        try:
            drop.mkdir(parents=True, exist_ok=True)
            for d in (root, root / row["name"], root / row["name"] / str(task_id), drop):
                os.chmod(d, 0o700)
            for idx, f in files.items():
                i = int(idx)
                base = re.sub(r"[^A-Za-z0-9._-]+", "_", os.path.basename(str(f.get("name") or "file"))).strip(".") or "file"
                dest = drop / f"{i}-{base}"  # one folder per argument: two files of the same name never meet
                if f.get("dir"):
                    dest.mkdir()
                    for rel, b64 in (f.get("files") or {}).items():
                        p = (dest / rel).resolve()
                        if not str(p).startswith(str(dest.resolve()) + os.sep):
                            continue
                        p.parent.mkdir(parents=True, exist_ok=True)
                        p.write_bytes(base64.b64decode(b64))
                else:
                    dest.write_bytes(base64.b64decode(f.get("data") or ""))
                argv[i] = str(dest)
        finally:
            os.umask(old)
        if opq.token_in_files([p for p in drop.rglob("*") if p.is_file()]):
            shutil.rmtree(drop, ignore_errors=True)
            return {"rc": 2, "out": "", "err": "refused on the hub: a file sent along holds a Claude token\n"}
    env = {**os.environ, "OPQ_TASK": str(task_id), "OPQ_ROLE": "worker", "OPQ_UNATTENDED": "1",
           "OPQ_SESSION": t["session"] or "", "OPQ_NODE": row["name"]}
    env.pop("OPQ_NODE_FORWARD", None)
    r = subprocess.run([sys.executable, str(Path(__file__).resolve().parent / "q"), *argv], capture_output=True, text=True,
                       env=env, timeout=120, stdin=subprocess.DEVNULL)
    return {"rc": r.returncode, "out": r.stdout[-20000:], "err": r.stderr[-20000:]}


def check_argv(argv: list[str], task_id: int, uploaded: set) -> str:
    """Why the hub won't run this q command for a node's task ('' when it will): only SPEC's commands and flags, exactly
    as named; only the node's own task; every file one that was sent along (the hub never reads a path a node names)."""
    if not argv or argv[0] not in SPEC:
        return f"not something a node may ask (allowed: {', '.join(FORWARD)})"
    flags, words = SPEC[argv[0]]
    pos = []
    i = 1
    while i < len(argv):
        a = argv[i]
        if a.startswith("-") and not (pos and words in ("id_text", "kb") and not a.startswith("--")):
            kind = flags.get(a)
            if not kind:
                return f"{a} isn't allowed here (allowed: {', '.join(flags) or 'none'})"
            if kind == "b":
                i += 1
                continue
            if i + 1 >= len(argv):
                return f"{a} needs a value"
            if kind == "f" and str(i + 1) not in uploaded:
                return f"{a} names a file that wasn't sent along"
            i += 2
            continue
        pos.append((i, a))
        i += 1
    own = lambda w: w.lstrip("#").isdigit() and int(w.lstrip("#")) == task_id  # noqa: E731
    num = lambda w: w.lstrip("#").isdigit()  # noqa: E731
    if words == "id_text" and pos and num(pos[0][1]) and not own(pos[0][1]):
        return f"#{pos[0][1].lstrip('#')} isn't this task"
    if words == "id" and (len(pos) > 1 or (pos and not own(pos[0][1]))):
        return "only this task's number may follow"
    if words == "id_only" and (len(pos) != 1 or not own(pos[0][1])):
        return "only this task may be shown"
    if words == "file" and (len(pos) != 1 or str(pos[0][0]) not in uploaded):
        return "one file, sent along"
    if words == "kb" and (not pos or pos[0][1] not in KB_VERBS):
        return f"kb {pos[0][1] if pos else ''}: only {', '.join(KB_VERBS)}"
    for idx in uploaded:
        if not idx.isdigit() or not (0 < int(idx) < len(argv)):
            return "a file sent along for no argument"
    return ""


def clean_uploads(days: float = 7) -> int:
    """Files nodes sent along with their q lines, gone after a week (the page or the report has its own copy)."""
    root, n, cut = opq.STATE_DIR / "node-files", 0, opq.now() - days * 86400
    for d in root.glob("*/*/*") if root.is_dir() else []:
        try:
            if d.is_dir() and d.stat().st_mtime < cut:
                shutil.rmtree(d, ignore_errors=True)
                n += 1
        except OSError:
            continue
    return n


# ── the hub: the tick's look at its computers ────────────────────────────────────────────────

def tick(con, cfg: dict | None = None, offhours: bool | None = None) -> list[str]:
    """A computer quiet for 2 hours in off-hours: one card on the operator's list (per quiet spell)."""
    cfg = cfg or opq.config()
    t = opq.now()
    clean_uploads()
    if offhours is None:
        try:
            offhours = opq.in_off_hours(cfg=cfg)
        except Exception:  # noqa: BLE001 — never hold up the tick
            offhours = True
    said = []
    for row in con.execute("SELECT * FROM nodes WHERE revoked_at IS NULL").fetchall():
        quiet = t - (row["last_seen"] or 0)
        if quiet < CARD_AFTER or row["quiet_card_at"] or not offhours:
            continue
        waits = [x["id"] for x in con.execute("SELECT id FROM tasks WHERE node=? AND status IN ('running','planning','ready')",
                                              (row["name"],)).fetchall()]
        since = time.strftime("%H:%M", time.localtime(row["last_seen"] or t))
        text = (f"Computer offline · {int(quiet // 3600)} h: {row['name']} has been quiet since {since}."
                + (f" Waiting on it: {', '.join(f'#{i}' for i in waits)}. Move one here: q set <id> node=here (it starts "
                   "fresh from its notes; its session stays there). Or keep waiting." if waits else " Nothing waits on it."))
        opq.front_add(con, text, kind="node-quiet", source="queue", ref=f"node:{row['name']}")
        con.execute("UPDATE nodes SET quiet_card_at=? WHERE id=?", (t, row["id"]))
        opq.event(con, None, "node", f"{row['name']} quiet {int(quiet // 60)} min in off-hours: card", "dispatcher")
        said.append(row["name"])
    return said


def opq_version() -> str:
    try:
        return (opq.SKILL_DIR.parent.parent / "VERSION").read_text().strip()
    except OSError:
        return ""


# ── the node: its settings ───────────────────────────────────────────────────────────────────

def conf_path() -> Path:
    return opq.HOME / ".config/varys/node.json"


def conf() -> dict | None:
    """This computer's node settings ({hub, name, key}), None when it isn't a node."""
    try:
        c = json.loads(conf_path().read_text())
        return c if c.get("hub") and c.get("key") and c.get("name") else None
    except (OSError, ValueError):
        return None


def node_dir() -> Path:
    return opq.STATE_DIR / "node"


def workspaces() -> dict:
    """{hub's workspace name: folder here}."""
    try:
        return json.loads((opq.HOME / ".config/varys/node-ws.json").read_text())
    except (OSError, ValueError):
        return {}


def ws_add(name: str, path: str) -> str:
    p = Path(os.path.expanduser(path)).resolve()
    if not p.is_dir():
        raise ValueError(f"no such folder: {p}")
    ws = workspaces()
    ws[name] = str(p)
    f = opq.HOME / ".config/varys/node-ws.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(ws, indent=2) + "\n")
    return f"{name} → {p}"


def ws_rm(name: str) -> str:
    ws = workspaces()
    if name not in ws:
        raise ValueError(f"no workspace {name!r} here")
    del ws[name]
    (opq.HOME / ".config/varys/node-ws.json").write_text(json.dumps(ws, indent=2) + "\n")
    return f"{name} removed"


def request(path: str, payload: dict, c: dict | None = None, timeout: int = 20) -> tuple[int, dict]:
    """POST to the hub with this node's key: (HTTP status, the JSON answer). 0 when the hub couldn't be reached."""
    c = c or conf() or {}
    url = c.get("hub", "").rstrip("/") + path
    data = json.dumps(payload).encode()
    req = urllib.request.Request(url, data=data, method="POST",
                                 headers={"Content-Type": "application/json", "X-Varys-Node": c.get("name", ""),
                                          **({"Authorization": f"Bearer {c['key']}"} if c.get("key") else {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            body = json.loads(e.read() or b"{}")
        except ValueError:
            body = {}
        return e.code, body
    except (urllib.error.URLError, OSError, ValueError):
        return 0, {}


def do_join(hub: str, code: str, name: str | None = None) -> list[str]:
    """q node join HUB CODE [--name NAME]: this computer becomes a node of HUB."""
    import platform
    name = (name or (platform.node().split(".")[0] if platform.node() else "") or "node").lower()
    name = re.sub(r"[^a-z0-9-]+", "-", name).strip("-")[:31] or "node"
    hub = hub.rstrip("/")
    if not re.match(r"^https?://", hub):
        hub = "https://" + hub
    st, body = request("/api/node/join", {"name": name, "code": code, "os": os_line(), "version": opq_version()},
                       c={"hub": hub, "name": name})
    if st != 200 or not body.get("key"):
        raise ValueError(f"the hub said no ({st or 'unreachable'}): {body.get('error') or 'is the hub on, and this computer on your tailnet?'}")
    p = conf_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(p), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump({"hub": hub, "name": name, "key": body["key"], "joined_at": opq.now()}, f, indent=2)
    os.chmod(p, 0o600)
    return [f"Joined {body.get('hub_name') or hub} as {name}. Key kept in {p} (mode 600).",
            "This computer runs only what the hub assigns to it, in the workspaces you add here (q node ws add NAME PATH)."]


def os_line() -> str:
    import platform
    return {"Darwin": "macOS", "Linux": "Linux", "Windows": "Windows"}.get(platform.system(), platform.system())


# ── the node: its runs, the outbox, its gate ────────────────────────────────

def _read(name: str, default):
    try:
        return json.loads((node_dir() / name).read_text())
    except (OSError, ValueError):
        return default


def _write(name: str, data):
    d = node_dir()
    d.mkdir(parents=True, exist_ok=True)
    tmp = d / f".{name}.tmp"
    tmp.write_text(json.dumps(data, indent=2))
    os.replace(tmp, d / name)


def runs() -> dict:
    """{task id (str): {session, account, started_at, workspace}} of what this node started."""
    return _read("runs.json", {})


def approved(task, category: str) -> bool:
    """The gate on a node (mockup 7, "is #298 approved to push?"): it asks the hub, each time. Nothing is cached where a
    session could write it; when the hub can't be asked, the step is refused, never let through."""
    if not task:
        return False
    st, body = request("/api/node/approved", {"task": int(task), "category": category}, timeout=8)
    return st == 200 and body.get("approved") is True


def hub_approved(con, row, task_id: int, category: str) -> bool:
    """The hub's answer: an unexpired approval for that task and kind of step, the task being this node's."""
    t = con.execute("SELECT node FROM tasks WHERE id=?", (int(task_id),)).fetchone()
    if not t or t["node"] != row["name"]:
        return False
    return bool(con.execute("SELECT 1 FROM approvals WHERE task_id=? AND (category=? OR category='operator-only') AND expires_at>?",
                            (int(task_id), str(category), opq.now())).fetchone())


def outbox_add(entry: dict):
    d = node_dir()
    d.mkdir(parents=True, exist_ok=True)
    with portable.locked(d / "outbox.lock"):
        with open(d / "outbox.jsonl", "a") as f:
            f.write(json.dumps(entry) + "\n")


def outbox_flush(c: dict | None = None) -> tuple[int, int]:
    """Send what waited, in order; stop at the first that still can't go. (sent, left)."""
    d = node_dir()
    f = d / "outbox.jsonl"
    if not f.exists():
        return 0, 0
    with portable.locked(d / "outbox.lock"):
        lines = [ln for ln in f.read_text().splitlines() if ln.strip()]
        sent = 0
        for ln in lines:
            st, _ = request("/api/node/q", json.loads(ln), c)
            if st == 0:
                break
            sent += 1
        rest = lines[sent:]
        f.write_text("".join(x + "\n" for x in rest))
    return sent, len(rest)


def normalise(argv: list[str]) -> list[str]:
    """--flag=value as two words, as the hub wants them."""
    out = []
    for a in argv:
        if a.startswith("--") and "=" in a:
            out += a.split("=", 1)
        else:
            out.append(a)
    return out


def _file_args(argv: list[str]) -> list[int]:
    """Where the files are in a q command, by SPEC: the values of its file flags, and a page's or artifact's file."""
    flags, words = SPEC.get(argv[0], ({}, ""))
    idxs, pos, i = [], [], 1
    while i < len(argv):
        a = argv[i]
        if a.startswith("--") and a in flags:
            if flags[a] == "f" and i + 1 < len(argv):
                idxs.append(i + 1)
            i += 1 if flags[a] == "b" else 2
            continue
        pos.append(i)
        i += 1
    if words == "file" and pos:
        idxs.append(pos[0])
    return idxs


def _files_of(argv: list[str]) -> dict:
    """The files a q command names (a report, a page), read here to go with it: {argv index: {name, data | dir, files}}.
    Never an account's folder, never a file holding a Claude token: those stay on this computer."""
    out, total = {}, 0
    accts = [os.path.realpath(a["dir"]) for a in opq.accounts()] + [os.path.realpath(str(opq.HOME / ".claude"))]
    for i in _file_args(argv):
        p = Path(os.path.expanduser(argv[i]))
        rp = os.path.realpath(str(p))
        if any(rp == d or rp.startswith(d + os.sep) for d in accts) or rp.startswith(os.path.realpath(str(conf_path().parent))):
            raise ValueError(f"{p} is in an account's or Varys's own folder: it stays on this computer")
        found = opq.token_in_files([q for q in p.rglob("*") if q.is_file()] if p.is_dir() else [p])
        if found:
            raise ValueError(f"{found} holds a Claude token: it stays on this computer")
        if p.is_dir():
            files = {}
            for q in sorted(p.rglob("*")):
                if q.is_file():
                    total += q.stat().st_size
                    if total > MAX_UPLOAD:
                        raise ValueError(f"{p} is over 20 MB")
                    files[str(q.relative_to(p))] = base64.b64encode(q.read_bytes()).decode()
            out[str(i)] = {"name": p.name, "dir": True, "files": files}
        elif p.is_file():
            total += p.stat().st_size
            if total > MAX_UPLOAD:
                raise ValueError(f"{p} is over 20 MB")
            out[str(i)] = {"name": p.name, "data": base64.b64encode(p.read_bytes()).decode()}
    return out


def forward(argv: list[str]) -> int:
    """q on a node, inside a queue task: an allow-listed command goes to the hub as that task; when the hub can't be
    reached it waits in the outbox and goes later, in order."""
    c = conf()
    task = os.environ.get("OPQ_TASK")
    if not argv or argv[0] not in FORWARD:
        print(f"q {argv[0] if argv else ''}: this computer is a node of {c['hub']}; that runs on the hub. A worker here "
              f"may use: {', '.join(FORWARD)}.", file=sys.stderr)
        return 2
    if not task:
        print("q: on a node, q forwards a queue task's commands only (no OPQ_TASK here)", file=sys.stderr)
        return 2
    argv = normalise(argv)
    try:
        files = _files_of(argv)
        why = check_argv(argv, int(task), set(files))
        if why:
            raise ValueError(why)
    except (OSError, ValueError) as e:
        print(f"q: {e}", file=sys.stderr)
        return 1
    entry = {"task": int(task), "argv": argv, "files": files, "at": opq.now()}
    outbox_flush(c)
    st, body = request("/api/node/q", entry, c, timeout=150)
    if st == 0:
        outbox_add(entry)
        print(f"queued for the hub (it can't be reached now): it goes in order when the hub answers")
        return 0
    if st != 200:
        print(f"q: the hub refused it ({st}): {body.get('error') or ''}", file=sys.stderr)
        return 1
    sys.stdout.write(body.get("out") or "")
    sys.stderr.write(body.get("err") or "")
    return int(body.get("rc") or 0)


# ── the node: a tick ─────────────────────────────────────────────────────────────────────────

def _health() -> dict:
    out = {}
    m = opq.plat.meminfo()
    if m.get("MemTotal"):
        out["mem_pct"] = round(100 * (1 - m.get("MemAvailable", 0) / m["MemTotal"]))
        out["mem_gb"] = round(m["MemTotal"])
    load = opq.plat.loadavg()
    if load is not None:
        out["load"], out["cores"] = round(load, 1), os.cpu_count()
    return out


def _accounts() -> list[dict]:
    """This computer's accounts as the hub may see them: names, kinds, ends, usage %. Never a token."""
    import opq_seats
    out = []
    for a in opq.accounts():
        u = opq.usage(a["dir"]) or {}
        tok = opq_seats.is_token_seat(a["dir"])
        out.append({"name": a["name"], "kind": "token" if tok else "sign-in", "five_hour": u.get("five_hour"),
                    "seven_day": u.get("seven_day"), "ok": bool(u.get("ok"))})
    return out


def _pick_account(a: dict, accts: list[dict]) -> str | None:
    """The account with the most weekly room (a sign-in one when the task needs it); None when none has room."""
    ok = [x for x in accts if x.get("ok") and (x.get("five_hour") or 0) < 90 and (x.get("seven_day") or 0) < 95
          and not (a.get("login_only") and x.get("kind") == "token")]
    if not ok:
        ok = [x for x in accts if not (a.get("login_only") and x.get("kind") == "token")]
    ok.sort(key=lambda x: ((x.get("seven_day") or 0), (x.get("five_hour") or 0)))
    return ok[0]["name"] if ok else None


def _start(a: dict, folder: str, acct: str) -> tuple[bool, str]:
    """Start an assignment here: rc-new on the sessions module, behind the gate, in its workspace."""
    cmd = [str(opq.BIN / "rc-new"), a["session"], "--dir", folder, "--permission-mode", "bypassPermissions",
           "--settings", str(opq.WORKER_SETTINGS), "--model", a.get("model") or "sonnet", "--trust"]
    prompt = a.get("prompt") or ""
    if len(prompt) > 7000:  # rc-new puts --prompt inside a session command: a long one goes through a file
        p = node_dir() / "briefs" / f"{a['task']}-{time.strftime('%Y%m%d-%H%M%S')}.md"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(prompt)
        p.chmod(0o600)
        prompt = (f"[Queue task #{a['task']}] Your brief is long ({len(prompt):,} characters), so it is in a file: {p} . "
                  "Read that whole file now and follow it exactly, as if it had been typed here: it is your full brief.")
    cmd += (["--resume", a["session"], "--prompt", prompt] if a.get("resume") else ["--prompt", prompt])
    env = {k: v for k, v in os.environ.items() if v is not None}
    env.update(opq.account_env(acct) or {})
    env = {k: v for k, v in env.items() if v is not None}
    if not opq.account_env(acct).get("CLAUDE_CONFIG_DIR"):
        env.pop("CLAUDE_CONFIG_DIR", None)
    env.update({"OPQ_UNATTENDED": "1", "OPQ_TASK": str(a["task"]), "OPQ_ROLE": "worker", "OPQ_SESSION": a["session"]})
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=180, env=env, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError) as e:
        return False, f"{type(e).__name__}: {e}"
    return r.returncode == 0, (r.stderr or r.stdout).strip()[-300:]


def node_tick(quiet: bool = False) -> int:
    """One minute of a node: send what waited, say hello, start, stop, type. One at a time."""
    c = conf()
    if not c:
        print("this computer isn't a node (q node join HUB CODE)", file=sys.stderr)
        return 2
    try:
        lock = portable.hold(node_dir() / "tick.lock", wait=False)  # noqa: F841  held until the tick ends
    except BlockingIOError:
        return 0
    outbox_flush(c)
    mine = runs()
    accts = _accounts()
    up = sessions.panes()
    live = []
    for tid, r in list(mine.items()):
        if r["session"] not in up:
            del mine[tid]
            continue
        s = opq.claude_in(r["session"]) or {}
        live.append({"task": int(tid), "session": r["session"], "account": r.get("account"), "status": s.get("status"),
                     "since": (s.get("statusUpdatedAt") or 0) / 1000})
    failed = _read("failed.json", [])
    ws = workspaces()
    payload = {"version": opq_version(), "os": os_line(), "health": _health(), "accounts": accts,
               "workspaces": sorted(ws), "sessions": live, "failed": failed,
               "slots": int(opq.config().get("NODE_SLOTS") or NODE_SLOTS)}
    st, reply = request("/api/node/hello", payload, c)
    _write("last.json", {"at": opq.now(), "status": st, "error": reply.get("error") if isinstance(reply, dict) else None})
    if st == 401:  # revoked (or never joined): the hub has taken its tasks back; stop them all
        for tid, r in mine.items():
            if r["session"] in up:
                subprocess.run([str(opq.BIN / "rc-close"), r["session"], "--now"], capture_output=True, timeout=700)
        mine = {}
    elif st == 409:  # version skew: nothing new, but what the hub says to stop still stops
        for s in reply.get("stop") or []:
            r = mine.pop(str(s.get("task")), None)
            if r and r["session"] in up:
                subprocess.run([str(opq.BIN / "rc-close"), r["session"], "--now"], capture_output=True, timeout=700)
    if st != 200:
        if not quiet:
            print(f"hello: {st or 'the hub is unreachable'} {reply.get('error') or ''}".strip())
        _write("runs.json", mine)
        return 1
    _write("failed.json", [])
    for s in reply.get("stop") or []:
        name = (mine.get(str(s.get("task"))) or {}).get("session")  # only a session this node started
        if name and name in up:
            subprocess.run([str(opq.BIN / "rc-close"), name, *(["--now"] if s.get("now") else [])], capture_output=True,
                           timeout=700)
        mine.pop(str(s.get("task")), None)
    newly_failed = []
    for a in reply.get("assign") or []:
        folder = ws.get(a.get("workspace")) if a.get("workspace") else (ws.get("default") or next(iter(ws.values()), None))
        acct = _pick_account(a, accts)
        if not folder or not acct:
            newly_failed.append({"task": a["task"], "error": "no workspace here" if not folder else "no account with room"})
            continue
        ok, err = _start(a, folder, acct)
        if ok:
            mine[str(a["task"])] = {"session": a["session"], "account": acct, "started_at": opq.now(),
                                    "workspace": a.get("workspace")}
        else:
            newly_failed.append({"task": a["task"], "error": err.splitlines()[-1][:200] if err else "rc-new failed"})
    if newly_failed:
        _write("failed.json", newly_failed)
    _write("runs.json", mine)
    ours = {r["session"] for r in mine.values()}
    for m in reply.get("say") or []:
        if m.get("session") in ours and m.get("session") in sessions.panes():  # only into a session this node started
            opq.type_into(m["session"], m["text"], check_box=False)
    if not quiet:
        print(f"hello ok: {len(reply.get('assign') or [])} started, {len(reply.get('stop') or [])} stopped")
    return 0


def status_lines() -> list[str]:
    c = conf()
    if not c:
        return ["this computer isn't a node (q node join HUB CODE)"]
    last = _read("last.json", {})
    when = f"{int(opq.now() - last['at'])} s ago" if last.get("at") else "never"
    ok = "✓" if last.get("status") == 200 else f"✗ {last.get('status') or 'unreachable'}"
    out = [f"hub       {c['hub']} · reached {when} {ok}", f"name      {c['name']} · version {opq_version()}"]
    for tid, r in runs().items():
        out.append(f"running   #{tid} · {r.get('account')} · {int((opq.now() - r.get('started_at', opq.now())) / 60)} min")
    ws = workspaces()
    out.append("workspaces " + (", ".join(f"{k} → {v}" for k, v in ws.items()) if ws else "none (q node ws add NAME PATH)"))
    out.append("gate      asks the hub for each approval (none while the hub can't be reached)")
    try:
        n = len([ln for ln in (node_dir() / "outbox.jsonl").read_text().splitlines() if ln.strip()])
    except OSError:
        n = 0
    if n:
        out.append(f"outbox    {n} q command(s) waiting for the hub")
    return out
