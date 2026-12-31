"""opq_kb — Varys's knowledge base (#69): pages for the people, projects and decisions the queue works with.

Each fact on a page says who recorded it (the actor, as events do), when, and where it came from (a task, a need, a
Slack permalink, a page, a work folder, the chat), with the operator's own words kept apart (`said`). The queue is the
one truth (option C): the tables live in queue.db beside the tasks; Varys's Claude Code memory folder is read into
them one way, each tick, and never written; `q kb export` writes Markdown on demand.

Written by: the tick, with no model (tasks linked to pages by name or alias, the operator's decisions from their events
and from the quoted asks in task bodies, the memory folder); planners and workers (`q kb note`, up to 3 facts before
`q plan` / `q done`, and `q kb now` on the project); Varys from chat (`q kb note … --said "<their words>"`).
Read by: Varys's snapshot (KNOWLEDGE, at most 30 lines), every planner's and worker's brief (the pages its task
mentions, at most 25 lines), `q kb`, and the dashboard's People page.

Privacy: no secrets (refused by pattern), a fact is at most 280 characters and a summary in our words, colleagues'
messages are linked and summarised, never pasted, and only the operator is quoted. Phone numbers and emails are refused
unless asked for (--allow-contact); what the tick reads in on its own has them withheld instead. Forget hides a fact
from the page, the snapshot and the briefs. Nothing here reaches the lock screen.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import time
from pathlib import Path

import opq

KINDS = ("person", "project", "decision")
FACT_MAX = 280            # a fact, in our words
SAID_MAX = 400            # the operator's own words on it
LINE_MAX = 200            # a page's one-line summary and its "now" line
NAME_MAX = 120
ALIAS_MIN = 3             # shorter names would link everything
SHORT = 3                 # a name or alias this short matches tasks only in its own case ("NV" isn't "nv" or "Envy")
ACRONYM = re.compile(r"^[A-Z0-9]{2}$")   # the one exception to ALIAS_MIN: a 2-letter acronym in capitals ("GB", "NV")
STALE_DAYS = 30           # an unconfirmed fact older than this is flagged: confirm or forget
SNAP_LINES = 30           # the snapshot's KNOWLEDGE section, at most
BRIEF_LINES = 25          # a brief's block, at most
FACTS_PER_FILE = 15       # what one memory file brings in, at most
TIDY_EVERY_MIN = 7 * 24 * 60
DECIDERS = ("operator", "godfather")      # whose events are the operator's decisions (Varys acts on their word)
KEEPERS = ("worker", "planner", "publisher", "schedule")  # roles that may not forget, confirm, unlink or merge
EVIDENCE = ("task", "need", "folder", "file", "slack", "artifact", "url", "event", "doc")  # sources that point at something (#91: a doc)
DECISION_EVENTS = {"approved-plan": "Plan approved", "just-do-it": "Approved without a plan", "approved": "Approved",
                   "revise": "Changes asked for", "declined-plan": "Plan declined", "declined": "Declined", "dropped": "Dropped",
                   "answered": "Answered"}
TYPE_KIND = {"user": "person", "project": "project", "feedback": "decision", "reference": "project"}  # memory types


class Refused(ValueError):
    """A fact the KB won't keep (a secret, too long, contact details)."""


# ── guards ────────────────────────────────────────────────────────────────────────────────────

_URL = re.compile(r"https?://[^\s<>\"'`]+")
_PATH = re.compile(r"(?<![\w])(?:~|\.{0,2})/[^\s'\"`<>]+")
_CRED = (
    ("a token", re.compile(r"\b(?:sk-[A-Za-z0-9_-]{16,}|xox[abposre]-[A-Za-z0-9-]{10,}|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}"
                           r"|AKIA[0-9A-Z]{16}|ASIA[0-9A-Z]{16}|glpat-[A-Za-z0-9_-]{20,}|AIza[0-9A-Za-z_-]{30,}|npm_[A-Za-z0-9]{30,}"
                           r"|hf_[A-Za-z0-9]{30,}|sk_live_[A-Za-z0-9]{16,}|rk_live_[A-Za-z0-9]{16,})")),
    ("a JWT", re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}")),
    ("a private key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("a bearer header", re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{12,}")),
    ("a password or key", re.compile(r"(?i)\b(?:password|passwd|pwd|passphrase|secret|api[_-]?key|access[_-]?key|private[_-]?key|"
                                     r"client[_-]?secret|token|auth)\s*[=:]\s*[\"']?[^\s\"']{4,}")),
    ("a secret in a link", re.compile(r"(?i)[?&](?:token|key|apikey|api_key|access_token|secret|sig|signature|password|auth|code)=[^&\s#]{6,}")),
)
_HEX = re.compile(r"(?<![A-Za-z0-9])[0-9a-fA-F]{32,}(?![A-Za-z0-9])")
_B64 = re.compile(r"(?<![A-Za-z0-9+/=_-])[A-Za-z0-9+/_-]{40,}={0,2}(?![A-Za-z0-9+/=_-])")
_EMAIL = re.compile(r"(?<![\w.+-])[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
_PHONE = re.compile(r"(?<![\w.#/])\+?\(?\d[\d \-().]{7,}\d(?![\w.])")
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
_WA = re.compile(r"(?i)\b(?:wa\.me/|tel:)\+?\d{8,}")


def _b64_like(s: str) -> bool:
    return (bool(re.search(r"[A-Z]", s)) and bool(re.search(r"[a-z]", s)) and len(re.findall(r"\d", s)) >= 2
            and s.count("/") + s.count("-") + s.count("_") <= 3)


def credential_in(text: str) -> str | None:
    """What kind of secret the text seems to hold, or None."""
    text = text or ""
    for what, rx in _CRED:
        if rx.search(text):
            return what
    bare = _PATH.sub(" ", _URL.sub(" ", text))  # a long id inside a link or a path is the link's, not a secret
    if _HEX.search(bare):
        return "a long hex string"
    if any(_b64_like(m.group()) for m in _B64.finditer(bare)):
        return "a long base64 string"
    return None


def _phones(text: str) -> list:
    out = []
    for m in _PHONE.finditer(_URL.sub(" ", text or "")):
        s = m.group()
        if _DATE.search(s):
            continue
        groups = [g for g in re.split(r"\D+", s) if g]
        digits = "".join(groups)
        if 10 <= len(digits) <= 15 and len(groups) <= 5 and max(len(g) for g in groups) >= 3:
            out.append(s)
    return out


def contact_in(text: str) -> str | None:
    if _EMAIL.search(text or ""):
        return "an email address"
    if _phones(text) or _WA.search(text or ""):
        return "a phone number"
    return None


def check_text(*texts, allow_contact: bool = False):
    """Refuse what the KB never keeps. Raises Refused with the reason, in words."""
    for t in texts:
        if not t:
            continue
        what = credential_in(t)
        if what:
            raise Refused(f"that looks like a credential ({what}). The KB keeps no secrets: leave it out, or say where it "
                          "lives without the value")
        if not allow_contact:
            what = contact_in(t)
            if what:
                raise Refused(f"that has contact details ({what}). The KB keeps no phone numbers or emails by default: leave "
                              "it out, or add --allow-contact if the operator wants it kept")


def scrub(text: str) -> str:
    """What the tick reads in on its own: secrets masked, contact details withheld (never refused: nobody to ask)."""
    text = opq.mask(text or "")
    for _, rx in _CRED:
        text = rx.sub("•••", text)
    text = _EMAIL.sub("(email withheld)", text)
    for p in sorted(set(_phones(text)), key=len, reverse=True):
        text = text.replace(p, "(number withheld)")
    text = _WA.sub("(number withheld)", text)
    return text


def _cut(s: str, n: int) -> str:
    s = re.sub(r"\s+", " ", (s or "").strip())
    return s if len(s) <= n else s[: n - 1].rstrip() + "…"


# ── words for people ──────────────────────────────────────────────────────────────────────────

def day(ts) -> str:
    if not ts:
        return ""
    lt = time.localtime(ts)
    return f"{lt.tm_mday} {time.strftime('%b', lt)}" + ("" if lt.tm_year == time.localtime().tm_year else f" {lt.tm_year}")


def actor_label(a: str | None) -> str:
    a = a or ""
    m = re.fullmatch(r"(planner|worker|publisher)#(\d+)", a)
    if m:
        return f"{m.group(1)} #{m.group(2)}"
    return {"operator": "the operator", "godfather": "Varys", "dispatcher": "the queue", "kb": "the queue"}.get(a, a or "?")


def source_label(kind: str | None, ref: str | None) -> str:
    ref = ref or ""
    if kind == "task":
        return f"#{ref}"
    if kind == "need":
        return f"need {ref}"
    if kind == "slack":
        return "Slack thread"
    if kind == "artifact":
        return "page"
    if kind == "url":
        m = re.match(r"https?://([^/]+)", ref)
        return m.group(1) if m else "link"
    if kind in ("folder", "file"):
        return Path(ref.rstrip("/")).name or "work folder"
    if kind == "memory":
        return "memory file"
    if kind == "chat":
        return "from chat"
    if kind == "doc":  # #91: a doc in the library
        return f"doc {ref}"
    if kind == "event":
        return "the queue"
    return ref


def source_url(kind: str | None, ref: str | None) -> str | None:
    return ref if ref and re.match(r"https?://", ref) else None


def parse_source(s: str | None, task: int | None = None, who: str = "") -> tuple:
    """--source: task:N / #N / N, need:N, slack:<permalink>, chat, a link, a path, or a few words. None: the session's
    task (planners and workers), else the chat (Varys) or the command line."""
    s = (s or "").strip()
    if not s:
        if task:
            return "task", str(task), task
        return ("chat" if who.startswith("godfather") else "cli"), None, None
    m = re.fullmatch(r"(?:task:?\s*|#)?(\d+)", s)
    if m:
        return "task", m.group(1), int(m.group(1))
    m = re.fullmatch(r"need:?\s*#?(\d+)", s, re.I)
    if m:
        return "need", m.group(1), task
    if s.lower() in ("chat", "from chat", "the chat"):
        return "chat", None, task
    if s.lower().startswith("slack:"):
        return "slack", s[6:].strip(), task
    if re.match(r"https?://", s):
        if re.search(r"\.slack\.com/(archives|team)/", s):
            return "slack", s, task
        if re.search(r"claude\.ai/(?:code/)?artifact/", s):
            return "artifact", s, task
        return "url", s, task
    if s.startswith(("/", "~", "./", "../")):
        return "folder", os.path.expanduser(s), task
    return "note", _cut(s, 200), task


# ── pages ─────────────────────────────────────────────────────────────────────────────────────

def _slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")[:48].strip("-") or "page"


def _unique_slug(con, base: str) -> str:
    s, i = base, 2
    while con.execute("SELECT 1 FROM kb_pages WHERE slug=?", (s,)).fetchone():
        s, i = f"{base}-{i}", i + 1
    return s


def _page(row) -> dict | None:
    if row is None:
        return None
    d = dict(row)
    d["aliases"] = json.loads(d.get("aliases") or "[]")
    d["fields"] = json.loads(d.get("fields") or "{}")
    return d


def _same(a: str, b: str) -> bool:
    """A name or alias against one on file: exact case when short, any case otherwise (as the tick matches tasks)."""
    a, b = (a or "").strip(), (b or "").strip()
    return a == b if len(b) <= SHORT else a.lower() == b.lower()


def _usable(n: str) -> bool:
    n = (n or "").strip()
    return len(n) >= ALIAS_MIN or bool(ACRONYM.match(n))


def find_page(con, key, kinds=None, archived: bool = False) -> dict | None:
    """The page a name, alias, slug or id names exactly (a merged page leads to the one it went into)."""
    key = str(key or "").strip().strip('"')
    if not key:
        return None
    rows = [_page(r) for r in con.execute("SELECT * FROM kb_pages" + ("" if archived else " WHERE archived=0") + " ORDER BY archived, id")]
    if kinds:
        rows = [p for p in rows if p["kind"] in kinds]
    low = key.lower()
    for test in (lambda p: p["slug"] == low,
                 lambda p: _same(key, p["name"]),
                 lambda p: any(_same(key, a) for a in p["aliases"]),
                 # typed by a person: any case will do once nothing matches exactly ("q kb gb")
                 lambda p: p["name"].lower() == low or any(a.lower() == low for a in p["aliases"])):
        for p in rows:
            if test(p):
                return p
    if not archived:  # merged away: follow it
        old = find_page(con, key, kinds, archived=True)
        if old and old["archived"] and old["fields"].get("merged_into"):
            return find_page(con, old["fields"]["merged_into"], kinds)
    return None


def page_by_id(con, pid) -> dict | None:
    return _page(con.execute("SELECT * FROM kb_pages WHERE id=?", (pid,)).fetchone())


def lookup(con, key) -> list[dict]:
    """The page named exactly, else every page whose name or alias contains the words (3 characters or more)."""
    p = find_page(con, key)
    if p:
        return [p]
    k = str(key or "").strip().lower()
    if len(k) < ALIAS_MIN:
        return []
    return [p for p in (_page(r) for r in con.execute("SELECT * FROM kb_pages WHERE archived=0 AND kind!='decision' ORDER BY name"))
            if k in p["name"].lower() or any(k in a.lower() for a in p["aliases"])]


def _need_page(con, key, kinds=None) -> dict:
    p = find_page(con, key, kinds)
    if not p:
        some = lookup(con, key)
        hint = f" Did you mean: {', '.join(x['name'] for x in some[:5])}?" if some else " Add it first: q kb add person|project \"<name>\"."
        raise ValueError(f"no page called {key!r}.{hint}")
    return p


def _check_names(names):
    for n in names:
        if not _usable(n):
            raise Refused(f"{n!r} is too short: a name or alias needs at least {ALIAS_MIN} characters, or two capitals for an "
                          "acronym such as GB (shorter ones would match words that aren't about it)")


def add_page(con, kind: str, name: str, aliases=(), about: str | None = None, fields: dict | None = None, who: str | None = None,
             said: str | None = None, source: str | None = None, task: int | None = None, allow_contact: bool = False,
             source_kind: str | None = None, source_ref: str | None = None, at: float | None = None) -> dict:
    """A new page, or more on an existing one of the same kind and name (aliases added, the summary replaced when given).
    A decision is always new; its about and said become its first fact."""
    kind = (kind or "").strip().lower()
    if kind not in KINDS:
        raise ValueError(f"the kind is one of {', '.join(KINDS)}")
    name = re.sub(r"\s+", " ", (name or "").strip())
    if not name:
        raise ValueError("give it a name")
    if len(name) > NAME_MAX:
        raise Refused(f"a name is at most {NAME_MAX} characters")
    aliases = [re.sub(r"\s+", " ", a.strip()) for a in (aliases or []) if a and a.strip()]
    if kind != "decision":
        _check_names([name, *aliases])
    if about and len(about) > LINE_MAX and kind != "decision":
        raise Refused(f"the one-line about is at most {LINE_MAX} characters; put the rest in facts (q kb note)")
    check_text(name, *aliases, about, said, allow_contact=allow_contact)
    who = who or opq.actor()
    ts = at or opq.now()
    fields = {k: v for k, v in (fields or {}).items() if v not in (None, "")}
    p = None if kind == "decision" else find_page(con, name, (kind,))
    if p:
        al = p["aliases"] + [a for a in aliases if not any(_same(a, x) for x in [p["name"], *p["aliases"]])]
        con.execute("UPDATE kb_pages SET aliases=?, summary=COALESCE(?, summary), fields=?, updated_at=? WHERE id=?",
                    (json.dumps(al), _cut(about, LINE_MAX) if about else None, json.dumps({**p["fields"], **fields}), ts, p["id"]))
        p = page_by_id(con, p["id"])
    else:
        cur = con.execute("INSERT INTO kb_pages(kind, slug, name, aliases, summary, fields, source_kind, source_ref, created_at, created_by, "
                          "updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                          (kind, _unique_slug(con, _slugify(name)), name, json.dumps(aliases), _cut(about, LINE_MAX) if about else None,
                           json.dumps(fields), source_kind, source_ref, ts, who, ts))
        p = page_by_id(con, cur.lastrowid)
        if kind == "decision" and (about or said):
            note(con, p["id"], _cut(about or name, FACT_MAX), said=said, source=source, who=who, task=task, allow_contact=allow_contact, at=ts)
        elif kind == "decision" and task:
            link(con, p["id"], task, "decision")
    return p


def note(con, key, text: str, said: str | None = None, source: str | None = None, who: str | None = None, task: int | None = None,
         allow_contact: bool = False, at: float | None = None, source_kind: str | None = None, source_ref: str | None = None) -> dict:
    """One fact on a page. Checked: no secrets, at most 280 characters, no contact details unless allowed. The same
    words twice on one page are kept once."""
    p = page_by_id(con, key) if isinstance(key, int) else _need_page(con, key)
    text = re.sub(r"\s+", " ", (text or "").strip())
    said = re.sub(r"\s+", " ", said.strip()) if said else None
    if not text:
        raise ValueError("the fact is empty")
    if len(text) > FACT_MAX:
        raise Refused(f"a fact is at most {FACT_MAX} characters (this one is {len(text)}): say it shorter, in our words; "
                      "link the long version (--source) instead of pasting it")
    if said and len(said) > SAID_MAX:
        raise Refused(f"the operator's words on a fact are at most {SAID_MAX} characters: the part that decides it")
    check_text(text, said, source, allow_contact=allow_contact)
    who = who or opq.actor()
    env_task = int(os.environ["OPQ_TASK"]) if os.environ.get("OPQ_TASK", "").isdigit() and not who.startswith(("godfather", "operator")) else None
    if source_kind:
        kind, ref, tid = source_kind, source_ref, task
    else:
        kind, ref, tid = parse_source(source, task or env_task, who)
    tid = tid or task or env_task
    import opq_vet
    held = opq_vet.holder(con, who)
    old = con.execute("SELECT * FROM kb_facts WHERE page_id=? AND text=? AND forgotten=0", (p["id"], text)).fetchone()
    if old:
        if old["held"] and old["held"] != held:  # said again by someone else: it waits on them now, or on nobody
            con.execute("UPDATE kb_facts SET held=?, recheck=0 WHERE id=?", (held, old["id"]))
        return {**dict(old), "page": p, "existing": True}
    ts = at or opq.now()
    cur = con.execute("INSERT INTO kb_facts(page_id, text, said, actor, source_kind, source_ref, task_id, at, held) VALUES (?,?,?,?,?,?,?,?,?)",
                      (p["id"], text, said, who, kind, ref, tid, ts, held))
    con.execute("UPDATE kb_pages SET updated_at=MAX(updated_at, ?) WHERE id=?", (ts, p["id"]))
    if tid:
        link(con, p["id"], tid, "note" if p["kind"] != "decision" else "decision")
    return {**dict(con.execute("SELECT * FROM kb_facts WHERE id=?", (cur.lastrowid,)).fetchone()), "page": p}


def set_now(con, key, line: str, who: str | None = None, allow_contact: bool = False) -> dict:
    """Where it stands now, in one line (a worker sets it on its project before q done)."""
    p = _need_page(con, key)
    line = re.sub(r"\s+", " ", (line or "").strip())
    if not line:
        raise ValueError("say where it stands, in one line")
    if len(line) > LINE_MAX:
        raise Refused(f"the now line is at most {LINE_MAX} characters")
    check_text(line, allow_contact=allow_contact)
    who = who or opq.actor()
    con.execute("UPDATE kb_pages SET now_line=?, now_at=?, now_by=?, updated_at=? WHERE id=?", (line, opq.now(), who, opq.now(), p["id"]))
    if os.environ.get("OPQ_TASK", "").isdigit() and not who.startswith(("godfather", "operator")):
        link(con, p["id"], int(os.environ["OPQ_TASK"]), "note")
    return page_by_id(con, p["id"])


def _fact(con, fid) -> dict:
    r = con.execute("SELECT f.*, p.name AS page_name, p.slug FROM kb_facts f JOIN kb_pages p ON p.id=f.page_id WHERE f.id=?",
                    (int(str(fid).lstrip("#")),)).fetchone()
    if not r:
        raise ValueError(f"no fact {fid}")
    return dict(r)


def set_fact(con, fid, action: str, who: str | None = None) -> dict:
    """forget (hidden from the page, the snapshot and the briefs) or confirm (the operator says it's right)."""
    f = _fact(con, fid)
    if action == "forget":
        con.execute("UPDATE kb_facts SET forgotten=1 WHERE id=?", (f["id"],))
    elif action == "confirm":
        con.execute("UPDATE kb_facts SET confirmed=1, forgotten=0, held=NULL, recheck=0 WHERE id=?", (f["id"],))
    elif action == "unforget":
        con.execute("UPDATE kb_facts SET forgotten=0 WHERE id=?", (f["id"],))
    else:
        raise ValueError("forget, confirm or unforget")
    import opq_replace
    opq_replace.settled(con, f["id"], action)
    import opq_used
    opq_used.settled(con, f["id"], action)
    # the audit line names the fact, never its words: a forgotten fact must not live on in the event log (or the snapshot)
    opq.event(con, f["task_id"], "kb", f"{action} fact {f['id']} on {f['page_name']}", who)
    return _fact(con, f["id"])


def link(con, page_id, task_id, how: str):
    con.execute("INSERT OR IGNORE INTO kb_links(page_id, task_id, how, at) VALUES (?,?,?,?)", (page_id, int(task_id), how, opq.now()))


def unlink(con, key, task_id, who: str | None = None) -> dict:
    p = _need_page(con, key)
    tid = int(str(task_id).lstrip("#"))
    con.execute("INSERT INTO kb_links(page_id, task_id, how, at, removed) VALUES (?,?,?,?,1) "
                "ON CONFLICT(page_id, task_id) DO UPDATE SET removed=1", (p["id"], tid, "unlinked", opq.now()))
    opq.event(con, tid, "kb", f"unlinked {p['name']}", who)
    return p


def merge(con, src, dst, who: str | None = None) -> dict:
    """src goes into dst: its facts, its task links, its name and aliases (as dst's aliases); src is archived and leads
    to dst from then on."""
    a, b = _need_page(con, src), _need_page(con, dst)
    if a["id"] == b["id"]:
        raise ValueError("that's the same page")
    if a["kind"] != b["kind"]:
        raise ValueError(f"{a['name']} is a {a['kind']} and {b['name']} a {b['kind']}: merge pages of one kind")
    con.execute("UPDATE kb_facts SET page_id=? WHERE page_id=?", (b["id"], a["id"]))
    for r in con.execute("SELECT * FROM kb_links WHERE page_id=?", (a["id"],)).fetchall():
        con.execute("INSERT OR IGNORE INTO kb_links(page_id, task_id, how, at, removed) VALUES (?,?,?,?,?)",
                    (b["id"], r["task_id"], r["how"], r["at"], r["removed"]))
    con.execute("DELETE FROM kb_links WHERE page_id=?", (a["id"],))
    al = b["aliases"] + [x for x in [a["name"], *a["aliases"]] if not any(_same(x, y) for y in [b["name"], *b["aliases"]])
                         and _usable(x)]
    con.execute("UPDATE kb_pages SET aliases=?, summary=COALESCE(summary, ?), now_line=COALESCE(now_line, ?), updated_at=? WHERE id=?",
                (json.dumps(al), a["summary"], a["now_line"], opq.now(), b["id"]))
    con.execute("UPDATE kb_pages SET archived=1, fields=? WHERE id=?", (json.dumps({**a["fields"], "merged_into": b["slug"]}), a["id"]))
    con.execute("UPDATE kb_imports SET page_id=? WHERE page_id=?", (b["id"], a["id"]))
    opq.event(con, None, "kb", f"merged {a['name']} into {b['name']}", who)
    return page_by_id(con, b["id"])


# ── the tick: links, decisions, the memory folder ─────────────────────────────────────────────

def _alias_rx(alias: str):
    body = r"\s+".join(re.escape(w) for w in alias.split())
    return re.compile(r"(?<!\w)" + body + r"(?!\w)", 0 if len(alias) <= SHORT else re.I)


def _matchers(con) -> list:
    out = []
    for r in con.execute("SELECT * FROM kb_pages WHERE archived=0 AND kind IN ('person','project') ORDER BY id"):
        p = _page(r)
        names = [n for n in [p["name"], *p["aliases"]] if _usable(n)]
        out.append((p, [(n, _alias_rx(n)) for n in names]))
    return out


def task_text(t) -> str:
    """What a task says about itself: title, request, brief (not its approval line: Varys's note, read as the
    decision), plan summary and report."""
    g = (lambda k: (t[k] if k in t.keys() else None) or "") if hasattr(t, "keys") else (lambda k: t.get(k) or "")
    brief = g("brief")
    if brief.startswith("The operator approved this plan"):
        brief = brief.split("\n", 1)[1] if "\n" in brief else ""
    return "\n".join((g("title"), g("body"), brief, g("plan_summary"), g("report")))


def link_task(con, t, matchers=None) -> list[str]:
    """Link one task to every person and project page its words name. A link the operator removed stays removed."""
    text = task_text(t)
    made = []
    for p, rxs in matchers if matchers is not None else _matchers(con):
        for n, rx in rxs:
            if rx.search(text):
                cur = con.execute("INSERT OR IGNORE INTO kb_links(page_id, task_id, how, at) VALUES (?,?,?,?)",
                                  (p["id"], t["id"], f"alias:{n}", opq.now()))
                if cur.rowcount:
                    made.append(p["slug"])
                break
    return made


def link_tasks(con) -> int:
    """Every task changed since the last tick; all of them when a page or an alias changed (the first tick: all)."""
    sig = "{}:{}".format(*con.execute("SELECT count(*), COALESCE(max(updated_at), 0) FROM kb_pages WHERE kind IN ('person','project')").fetchone())
    since = float(opq.kv_get(con, "kb_link_at") or 0)
    full = opq.kv_get(con, "kb_link_sig") != sig
    started = opq.now()
    rows = con.execute("SELECT * FROM tasks" + ("" if full else " WHERE updated_at>=?"), () if full else (since - 5,)).fetchall()
    m = _matchers(con)
    n = sum(len(link_task(con, t, m)) for t in rows) if m else 0
    opq.kv_set(con, "kb_link_at", started)
    opq.kv_set(con, "kb_link_sig", sig)
    return n


_Q = (r"'((?:[^'\n]|'(?=[A-Za-z]))+?)'(?![A-Za-z])", r"\"([^\"\n]+?)\"", r"“([^”\n]+?)”")
_QUOTES = re.compile(r"(?<![A-Za-z])" + _Q[0] + "|" + _Q[1] + "|" + _Q[2])
_ASK = re.compile(r"\b[Oo]perator\b[^\n'\"“]{0,60}?:\s*(?:" + "|".join(_Q) + ")")


def operator_words(text: str) -> str | None:
    """The quoted words in a note: what the operator said (Varys quotes them when it acts on their word)."""
    qs = [next(g for g in m.groups() if g) for m in _QUOTES.finditer(text or "")]
    qs = [q.strip() for q in qs if len(q.strip()) >= 2]
    return _cut(" … ".join(dict.fromkeys(qs)), SAID_MAX) if qs else None


def standing_quotes(con) -> set:
    """Words the operator's decisions quote again and again (a standing rule such as "your recommendations"): on their
    own they don't say what this decision was."""
    from collections import Counter
    c: Counter = Counter()
    for (s,) in con.execute("SELECT f.said FROM kb_facts f JOIN kb_pages p ON p.id=f.page_id WHERE p.kind='decision' AND f.said IS NOT NULL"):
        c.update({q.strip().lower() for q in s.split(" … ")})
    return {q for q, n in c.items() if n >= 3}


def main_quote(said: str | None, standing=()) -> str | None:
    """The part of the operator's words that says what this decision was: the longest quote that isn't a standing one."""
    if not said:
        return said
    parts = said.split(" … ")
    return max([x for x in parts if x.strip().lower() not in standing] or parts, key=len)


def _task_title(con, tid) -> str:
    r = con.execute("SELECT title FROM tasks WHERE id=?", (tid,)).fetchone() if tid else None
    return r[0] if r else ""


def _decision(con, verb: str, tid, text: str, said: str | None, actor: str, at: float, ref: str) -> bool:
    if con.execute("SELECT 1 FROM kb_pages WHERE kind='decision' AND source_kind='event' AND source_ref=?", (ref,)).fetchone():
        return False
    title = _task_title(con, tid)
    name = _cut(f"{verb} · #{tid} {title}" if tid else f"{verb}: {text}", 90)
    text, said = _cut(scrub(text), FACT_MAX), (_cut(scrub(said), SAID_MAX) if said else None)
    cur = con.execute("INSERT INTO kb_pages(kind, slug, name, aliases, summary, fields, source_kind, source_ref, created_at, created_by, updated_at) "
                      "VALUES ('decision',?,?,'[]',?,?,'event',?,?,?,?)",
                      (_unique_slug(con, _slugify(f"{verb} {tid or ''} {title}")), name, text,
                       json.dumps({"verb": verb, "task": tid}), ref, at, actor, at))
    con.execute("INSERT INTO kb_facts(page_id, text, said, actor, source_kind, source_ref, task_id, at) VALUES (?,?,?,?,?,?,?,?)",
                (cur.lastrowid, text, said, actor, "task" if tid else "event", str(tid) if tid else ref, tid, at))
    if tid:
        link(con, cur.lastrowid, tid, "decision")
    return True


def log_decisions(con) -> int:
    """The operator's decisions, from their events (approve notes, revise text, decline and drop reasons, answers) and
    from the quoted ask in each new task's request. Once each; the first tick reads the whole history."""
    n = 0
    last = int(opq.kv_get(con, "kb_event_id") or 0)
    top = con.execute("SELECT COALESCE(max(id), 0) FROM events").fetchone()[0]  # first: one written meanwhile waits for the next tick
    rows = con.execute(f"SELECT * FROM events WHERE id>? AND id<=? AND kind IN ({','.join('?' * len(DECISION_EVENTS))}) ORDER BY id",
                       (last, top, *DECISION_EVENTS)).fetchall()
    for e in rows:
        last = e["id"]
        text = (e["text"] or "").strip()
        if not text or re.fullmatch(r"\d+ step\(s\)", text) or not (e["actor"] or "").split("#")[0] in DECIDERS:
            continue
        n += _decision(con, DECISION_EVENTS[e["kind"]], e["task_id"], text, operator_words(text), e["actor"], e["at"], f"e{e['id']}")
    opq.kv_set(con, "kb_event_id", max(last, top))
    upto = int(opq.kv_get(con, "kb_ask_task") or 0)
    for t in con.execute("SELECT * FROM tasks WHERE id>? ORDER BY id", (upto,)).fetchall():
        upto = t["id"]
        m = _ASK.search(t["body"] or "")
        if m:
            ask = next(g for g in m.groups() if g).strip()
            n += _decision(con, "Asked", t["id"], ask, ask, "godfather", t["created_at"], f"t{t['id']}")
    opq.kv_set(con, "kb_ask_task", upto)
    return n


def memory_dir(cfg: dict | None = None) -> Path | None:
    """Varys's Claude Code memory folder: <its account>/projects/<its folder, dashed>/memory."""
    cfg = cfg or opq.config()
    try:
        acct = cfg.get("GODFATHER_ACCOUNT") or opq.accounts()[0]["name"]
        return Path(opq.account_dir(acct), "projects", re.sub(r"[^A-Za-z0-9]", "-", str(opq.GODFATHER_DIR)), "memory")
    except (SystemExit, IndexError, KeyError):
        return None


def _front(text: str) -> tuple[dict, str]:
    """A memory file's frontmatter (the simple YAML Claude Code writes: key: value, one level of nesting) and body."""
    if not text.startswith("---"):
        return {}, text
    end = text.find("\n---", 3)
    if end < 0:
        return {}, text
    meta: dict = {}
    for line in text[3:end].splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        k, sep, v = line.strip().partition(":")
        if not sep:
            continue
        k, v = k.strip().lower(), v.strip().strip("\"'")
        if v and k not in meta:
            meta[k] = v
    body = text[end + 4:]
    return meta, body.split("\n", 1)[1] if body.startswith(("-", "\r")) else body.lstrip("\n")


def _list(v) -> list[str]:
    v = (v or "").strip().strip("[]")
    return [x.strip().strip("\"'") for x in v.split(",") if x.strip().strip("\"'")]


def _body_facts(body: str) -> list[str]:
    out, para = [], []

    def flush():
        if para:
            out.append(" ".join(para))
            para.clear()

    for line in body.splitlines():
        s = line.strip()
        if not s or s.startswith("#") or re.match(r"(?i)^related\s*:", s) or re.fullmatch(r"(\[\[[^\]]+\]\][\s,;]*)+", s):
            flush()
            continue
        m = re.match(r"^(?:[-*+]|\d+[.)])\s+(.*)", s)
        if m:
            flush()
            out.append(m.group(1))
            continue
        para.append(s)
    flush()
    facts = []
    for f in out:
        f = re.sub(r"\[\[([^\]]+)\]\]", r"\1", f).strip()
        if not f:
            continue
        if len(f) <= FACT_MAX:
            facts.append(f)
            continue
        cur = ""
        for sent in re.split(r"(?<=[.!?])\s+", f):
            if cur and len(cur) + 1 + len(sent) > FACT_MAX:
                facts.append(_cut(cur, FACT_MAX))
                cur = sent
            else:
                cur = f"{cur} {sent}".strip()
        if cur:
            facts.append(_cut(cur, FACT_MAX))
    return facts[:FACTS_PER_FILE]


def _name_from(meta: dict, body: str, kind: str) -> str:
    if meta.get("title"):
        return meta["title"]
    m = re.search(r"^#\s+(.+)$", body, re.M)
    if m:
        return m.group(1).strip()
    desc = meta.get("description") or ""
    head = re.split(r"\s*[,;:(—–]\s*|\s+-\s+", desc)[0].strip()
    if head and len(head.split()) <= 6 and len(head) >= ALIAS_MIN:
        return head
    return (meta.get("name") or "note").replace("-", " ").replace("_", " ").strip().capitalize()


def _target(con, meta: dict, body: str, path: Path, who: str, src_kind: str) -> dict:
    """The page a memory file is about: the one its frontmatter names (page:), else the person (then the project) its
    description, title or text names first, else a new page of the kind it says (kb:) or its memory type implies."""
    hint = (meta.get("kb") or meta.get("kind") or "").lower()
    hint = hint if hint in KINDS else None
    kinds = (hint,) if hint else ("person", "project")
    key = meta.get("page") or meta.get("kb_page")
    if key:
        p = find_page(con, key, kinds if hint else None)
        if p:
            return p
    else:
        hay = "\n".join((meta.get("title") or "", meta.get("description") or "", body))
        best = None
        for p, rxs in _matchers(con):
            if p["kind"] not in kinds:
                continue
            at = min((m.start() for _, rx in rxs for m in [rx.search(hay)] if m), default=None)
            if at is not None:
                rank = (0 if p["kind"] == "person" else 1, at)
                if best is None or rank < best[0]:
                    best = (rank, p)
        if best:
            return best[1]
    kind = hint or TYPE_KIND.get((meta.get("type") or "").lower(), "project")
    name = key or _name_from(meta, body, kind)
    p = find_page(con, name, (kind,))
    if p:
        return p
    try:
        return add_page(con, kind, _cut(name, NAME_MAX), aliases=[a for a in _list(meta.get("aliases")) if _usable(a)],
                        about=_cut(scrub(meta.get("description") or ""), LINE_MAX) or None, who=who, source_kind=src_kind,
                        source_ref=str(path), allow_contact=True)
    except Refused:
        return add_page(con, kind, _cut(_slugify(name).replace("-", " ").capitalize() or "Imported note", NAME_MAX), who=who,
                        source_kind=src_kind, source_ref=str(path))


def import_dir(con, folder, who: str | None = None, memory: bool = False) -> dict:
    """Read a folder of Markdown notes into the KB, one way: a new or changed file's facts land on its page (an edit
    replaces that file's facts; confirmed and forgotten ones stay as they are); a deleted file leaves its page. The
    files are only read. MEMORY.md (the index) and `q kb export` files are skipped."""
    folder = Path(os.path.expanduser(str(folder)))
    st = {"files": 0, "changed": 0, "pages": 0, "facts": 0, "dropped": 0, "names": []}
    if not folder.is_dir():
        return st
    who = who or ("godfather" if memory else opq.actor())
    kind = "memory" if memory else "file"
    for f in sorted(folder.glob("*.md")):
        if f.name == "MEMORY.md" or f.name.startswith("."):
            continue
        st["files"] += 1
        try:
            mtime = f.stat().st_mtime
            seen = con.execute("SELECT * FROM kb_imports WHERE path=?", (str(f),)).fetchone()
            if seen and seen["mtime"] == mtime:
                continue
            raw = f.read_bytes()
        except OSError:
            continue
        sha = hashlib.sha256(raw).hexdigest()
        if seen and seen["sha"] == sha:
            con.execute("UPDATE kb_imports SET mtime=? WHERE path=?", (mtime, str(f)))
            continue
        meta, body = _front(raw.decode("utf-8", "replace"))
        if str(meta.get("kb_export", "")).lower() in ("true", "yes", "1"):
            con.execute("INSERT OR REPLACE INTO kb_imports(path, sha, mtime, page_id, at) VALUES (?,?,?,?,?)", (str(f), sha, mtime, None, opq.now()))
            continue
        before = con.execute("SELECT count(*) FROM kb_pages").fetchone()[0]
        p = _target(con, meta, body, f, who, kind)
        st["pages"] += con.execute("SELECT count(*) FROM kb_pages").fetchone()[0] - before
        facts = []
        for x in _body_facts(body):
            if credential_in(x):
                st["dropped"] += 1
                continue
            facts.append(_cut(scrub(x), FACT_MAX))
        old = {r["text"]: r for r in con.execute("SELECT * FROM kb_facts WHERE source_kind=? AND source_ref=?", (kind, str(f)))}
        for text, r in old.items():
            if text not in facts and not r["confirmed"] and not r["forgotten"]:
                import opq_replace
                opq_replace.deleted(con, r["id"])
                con.execute("DELETE FROM kb_facts WHERE id=?", (r["id"],))
        for text in facts:
            if text in old or con.execute("SELECT 1 FROM kb_facts WHERE page_id=? AND text=?", (p["id"], text)).fetchone():
                continue
            con.execute("INSERT INTO kb_facts(page_id, text, actor, source_kind, source_ref, at) VALUES (?,?,?,?,?,?)",
                        (p["id"], text, who, kind, str(f), mtime))
            st["facts"] += 1
        con.execute("UPDATE kb_pages SET updated_at=MAX(updated_at, ?) WHERE id=?", (mtime, p["id"]))
        con.execute("INSERT OR REPLACE INTO kb_imports(path, sha, mtime, page_id, at) VALUES (?,?,?,?,?)", (str(f), sha, mtime, p["id"], opq.now()))
        st["changed"] += 1
        st["names"].append(f.name)
    return st


def ensure_tidy(con) -> str | None:
    """The weekly tidy (merge duplicates, flag contradictions, list stale facts): a schedule made once; the operator
    may pause or delete it on the Schedules page, and it isn't made again."""
    if opq.kv_get(con, "kb_tidy_sched"):
        return None
    q = opq.BIN / "q"
    s = opq.add_schedule(con, "Tidy the knowledge base", "command", f"{q if q.exists() else 'q'} kb tidy --check", "every 168h",
                         tell="never", who="dispatcher")
    opq.kv_set(con, "kb_tidy_sched", str(s["id"]))
    return f"kb: the weekly tidy is schedule #{s['id']}"


def tick(con) -> list[str]:
    """The tick's part, no model: link tasks to pages, log the operator's decisions, read the memory folder in."""
    out = []
    first = not opq.kv_get(con, "kb_event_id")
    d = log_decisions(con)
    n = link_tasks(con)
    mem = memory_dir()
    st = import_dir(con, mem, memory=True) if mem else {"changed": 0}
    if st["changed"]:
        n += link_tasks(con)  # a page that came in links its tasks now
        out.append(f"kb: read {st['changed']} memory file(s) ({', '.join(st['names'][:4])}): {st['facts']} fact(s), {st['pages']} new page(s)"
                   + (f", {st['dropped']} line(s) with a secret left out" if st["dropped"] else ""))
    if d or n:
        out.append(f"kb: {'back-filled: ' if first else ''}{d} decision(s), {n} task link(s)")
    try:
        line = ensure_tidy(con)
        if line:
            out.append(line)
    except ValueError as e:  # the gate refused it, or schedules aren't there: the tidy can be set by hand
        out.append(f"kb: no weekly tidy ({e})")
    try:
        import opq_replace
        line = opq_replace.ensure_schedule(con)
        if line:
            out.append(line)
    except ValueError as e:
        out.append(f"kb: no hourly look for outdated facts ({e})")
    return out


# ── reading it ────────────────────────────────────────────────────────────────────────────────

def _facts(con, pid, all_: bool = False) -> list[dict]:
    return [dict(r) for r in con.execute("SELECT * FROM kb_facts WHERE page_id=?" + ("" if all_ else " AND forgotten=0")
                                         + " ORDER BY at DESC, id DESC", (pid,))]


def unconfirmed(f: dict) -> bool:
    return not f["confirmed"] and (f["source_kind"] or "") not in EVIDENCE


def stale(f: dict, ts: float | None = None) -> bool:
    return not f["confirmed"] and not f["forgotten"] and (ts or opq.now()) - f["at"] > STALE_DAYS * 86400


def with_marks(con, facts: list[dict]) -> list[dict]:
    """The facts, each with what a newer one changed about it ("marks")."""
    import opq_replace
    import opq_used
    import opq_vet
    ids = [f["id"] for f in facts]
    m, w = opq_replace.marks(con, ids), opq_used.marks(con, ids)
    return [{**f, "marks": [x for x in [opq_vet.label(f)] if x] + w.get(f["id"], [])[:1] + m.get(f["id"], [])} for f in facts]


def fact_view(f: dict, ts: float | None = None) -> dict:
    return {"id": f["id"], "text": f["text"], "said": f["said"], "actor": f["actor"], "by": actor_label(f["actor"]), "at": f["at"],
            "day": day(f["at"]), "task": f["task_id"], "source": {"kind": f["source_kind"], "ref": f["source_ref"],
            "label": source_label(f["source_kind"], f["source_ref"]), "url": source_url(f["source_kind"], f["source_ref"])},
            "confirmed": bool(f["confirmed"]), "unconfirmed": unconfirmed(f), "stale": stale(f, ts), "forgotten": bool(f["forgotten"]),
            "held": f.get("held"), "replaced": f["forgotten"] == 2, "archived": f["forgotten"] == 3, "marks": f.get("marks") or []}


def _links(con, pid) -> list[dict]:
    return [dict(r) for r in con.execute("SELECT l.task_id AS id, l.how, t.title, t.status, t.updated_at FROM kb_links l "
                                         "JOIN tasks t ON t.id=l.task_id WHERE l.page_id=? AND l.removed=0 "
                                         "ORDER BY t.updated_at DESC", (pid,))]


OPEN = ("inbox", "planning", "plan_ready", "ready", "running", "parked")


def _activity(con, p: dict) -> tuple:
    """How a page ranks: one with a live task first, then by its tasks' latest change, then by its own."""
    r = con.execute("SELECT max(t.updated_at), sum(t.status IN ('inbox','planning','plan_ready','ready','running','parked')) FROM kb_links l "
                    "JOIN tasks t ON t.id=l.task_id WHERE l.page_id=? AND l.removed=0", (p["id"],)).fetchone()
    return (1 if (r[1] or 0) else 0, r[0] or 0, p["updated_at"] or 0)


def pages(con, kind: str | None = None) -> list[dict]:
    rows = [_page(r) for r in con.execute("SELECT * FROM kb_pages WHERE archived=0" + (" AND kind=?" if kind else ""), (kind,) if kind else ())]
    if kind == "decision":
        return sorted(rows, key=lambda p: -(p["created_at"] or 0))
    return sorted(rows, key=lambda p: _activity(con, p), reverse=True)


def _decision_said(con, p) -> tuple:
    f = con.execute("SELECT * FROM kb_facts WHERE page_id=? AND forgotten=0 ORDER BY at, id LIMIT 1", (p["id"],)).fetchone()
    return (f["said"] if f else None), (f["text"] if f else p["summary"]), (f["actor"] if f else p["created_by"])


def _decisions_for(con, task_ids, exclude_task=None, n: int = 20) -> list[dict]:
    ids = [i for i in task_ids if i != exclude_task]
    if not ids:
        return []
    rows = con.execute(f"SELECT DISTINCT p.* FROM kb_pages p JOIN kb_links l ON l.page_id=p.id WHERE p.kind='decision' AND p.archived=0 "
                       f"AND l.removed=0 AND l.task_id IN ({','.join('?' * len(ids))}) ORDER BY p.created_at DESC LIMIT ?", (*ids, n)).fetchall()
    out, standing = [], standing_quotes(con) if rows else set()
    for r in rows:
        p = _page(r)
        said, text, who = _decision_said(con, p)
        tasks = [x["id"] for x in _links(con, p["id"])]
        # a decision is the operator's (Varys records it on their word): "by" says so; "recorded" says who wrote it down
        out.append({"slug": p["slug"], "name": p["name"], "said": said, "quote": main_quote(said, standing), "text": text, "by": "the operator",
                    "recorded": actor_label(who), "at": p["created_at"],
                    "day": day(p["created_at"]), "tasks": tasks, "verb": p["fields"].get("verb")})
    return out


def related(con, p: dict, mentions: bool = True) -> list[dict]:
    """Pages that share a task with this one, or (mentions) that its words name."""
    out = {}
    for r in con.execute("SELECT p.*, count(*) AS n FROM kb_links a JOIN kb_links b ON a.task_id=b.task_id AND b.page_id!=a.page_id "
                         "JOIN kb_pages p ON p.id=b.page_id WHERE a.page_id=? AND a.removed=0 AND b.removed=0 AND p.archived=0 "
                         "AND p.kind!='decision' GROUP BY p.id ORDER BY n DESC", (p["id"],)):
        out[r["id"]] = {"slug": r["slug"], "name": r["name"], "kind": r["kind"], "summary": r["summary"], "shared": r["n"]}
    if not mentions:
        return list(out.values())
    mine = "\n".join([p["summary"] or "", p["now_line"] or ""] + [f["text"] for f in _facts(con, p["id"])])
    for q, rxs in _matchers(con):
        if q["id"] == p["id"] or q["id"] in out:
            continue
        if any(rx.search(mine) for _, rx in rxs):
            out[q["id"]] = {"slug": q["slug"], "name": q["name"], "kind": q["kind"], "summary": q["summary"], "shared": 0}
    return list(out.values())


def page_view(con, key) -> dict | None:
    p = find_page(con, key)
    if not p:
        return None
    ts = opq.now()
    facts = _facts(con, p["id"])
    tasks = _links(con, p["id"])
    v = {**{k: p[k] for k in ("id", "kind", "slug", "name", "aliases", "summary", "fields", "created_at", "updated_at", "created_by")},
         "now": {"line": p["now_line"], "at": p["now_at"], "day": day(p["now_at"]), "by": actor_label(p["now_by"])} if p["now_line"] else None,
         "facts": [fact_view(f, ts) for f in with_marks(con, facts)],
         "replaced": con.execute("SELECT count(*) FROM kb_facts WHERE page_id=? AND forgotten=2", (p["id"],)).fetchone()[0],
         "forgotten": con.execute("SELECT count(*) FROM kb_facts WHERE page_id=? AND forgotten=1", (p["id"],)).fetchone()[0],
         "tasks": [{"id": t["id"], "title": t["title"] or "", "status": t["status"] or "?", "how": t["how"]} for t in tasks],
         "related": related(con, p), "first_seen": day(p["created_at"])}
    v["decisions"] = [] if p["kind"] == "decision" else _decisions_for(con, [t["id"] for t in tasks])
    try:  # #91: the docs about it (titles only; the text is /api/docs/<n>)
        import opq_docs
        v["docs"] = [{k: d[k] for k in ("id", "slug", "title", "kind_label", "shared_by", "saved_day", "status")}
                     for d in opq_docs.items(con, about=p["id"])]
    except Exception:  # noqa: BLE001
        v["docs"] = []
    if p["kind"] == "decision":
        said, text, who = _decision_said(con, p)
        v.update(said=said, quote=main_quote(said, standing_quotes(con)), text=text, by="the operator", recorded=actor_label(who),
                 day=day(p["created_at"]))
    return v


def _brief_line(con, p: dict, standing=()) -> dict:
    tasks = _links(con, p["id"])
    live = [t for t in tasks if t["status"] in OPEN]
    fs = _facts(con, p["id"])
    d = {"slug": p["slug"], "kind": p["kind"], "name": p["name"], "summary": p["summary"], "aliases": p["aliases"],
         "now": p["now_line"], "now_day": day(p["now_at"]), "facts": len(fs), "last_at": max([p["updated_at"] or 0] + [t["updated_at"] or 0 for t in tasks]),
         "tasks": [{"id": t["id"], "status": t["status"]} for t in tasks[:8]], "live": len(live),
         "stale": any(stale(f) for f in fs) and p["kind"] != "decision"}
    if p["kind"] == "decision":
        said, text, who = _decision_said(con, p)
        d.update(said=said, quote=main_quote(said, standing), text=text, by="the operator", recorded=actor_label(who), at=p["created_at"],
                 day=day(p["created_at"]), verb=p["fields"].get("verb"),
                 projects=[x["name"] for x in related(con, p, mentions=False) if x["kind"] == "project"][:3])
    return d


def lists(con) -> dict:
    """The People page's three lists."""
    out = {"counts": {k: 0 for k in KINDS}, "people": [], "projects": [], "decisions": []}
    standing = standing_quotes(con)
    for k, key in (("person", "people"), ("project", "projects"), ("decision", "decisions")):
        ps = pages(con, k)
        out["counts"][k] = len(ps)
        out[key] = [_brief_line(con, p, standing) for p in ps]
    out["updated_at"] = con.execute("SELECT max(updated_at) FROM kb_pages").fetchone()[0]
    try:  # #91: the Docs tab (never the text: that's /api/docs/<n>)
        import opq_docs
        out["docs"] = opq_docs.items(con)
    except Exception:  # noqa: BLE001 — the People page opens without its Docs
        out["docs"] = []
    out["counts"]["doc"] = len(out["docs"])
    import opq_lesson  # the Lessons tab's number; the lessons themselves are /api/lessons
    out["counts"]["lesson"] = opq_lesson.count(con)
    return out


def search(con, words: str, n: int = 20) -> list[dict]:
    import opq_vet
    ws = [w.lower() for w in re.findall(r"[\w'.@-]{2,}", words or "")]
    if not ws:
        return []
    out = []
    for p in pages(con):
        head = " ".join([p["name"], *p["aliases"], p["summary"] or "", p["now_line"] or ""]).lower()
        fs = _facts(con, p["id"])
        body = [((f["text"] or "") + " " + (f["said"] or "")).lower() for f in fs]
        if not all(w in head or any(w in b for b in body) for w in ws):
            continue
        score = sum(2 for w in ws if w in head) + sum(1 for b in body for w in ws if w in b)
        hits = [fs[i]["text"] + (f" ({opq_vet.label(fs[i])})" if fs[i].get("held") else "") for i, b in enumerate(body) if any(w in b for w in ws)][:3]
        out.append({"slug": p["slug"], "kind": p["kind"], "name": p["name"], "summary": p["summary"], "hits": hits, "score": score})
    return sorted(out, key=lambda x: -x["score"])[:n]


def task_kb(con, tid) -> dict:
    """A task's "Who and what" row: the people and projects it names, and how many decisions it holds."""
    rows = con.execute("SELECT p.* FROM kb_links l JOIN kb_pages p ON p.id=l.page_id WHERE l.task_id=? AND l.removed=0 AND p.archived=0 "
                       "ORDER BY p.kind DESC, p.name", (int(tid),)).fetchall()
    ps = [_page(r) for r in rows]
    return {"pages": [{"slug": p["slug"], "name": p["name"], "kind": p["kind"], "summary": p["summary"]} for p in ps if p["kind"] != "decision"],
            "decisions": sum(1 for p in ps if p["kind"] == "decision")}


# ── the snapshot and the briefs ───────────────────────────────────────────────────────────────

def _w(s, n=120) -> str:
    return _cut(s, n)


def snapshot_lines(con) -> list[str]:
    """Varys's KNOWLEDGE digest, at most SNAP_LINES lines: people by recent links, projects with live tasks, the
    last decisions, and stale facts to confirm or forget."""
    ppl, prj, dec = pages(con, "person"), pages(con, "project"), pages(con, "decision")
    try:  # #91: the document library, one line
        import opq_docs
        docs = [x for x in [opq_docs.snapshot_line(con)] if x]
    except Exception:  # noqa: BLE001 — the snapshot never stops for it
        docs = []
    if not (ppl or prj or dec):
        return ["", "KNOWLEDGE: nothing yet. People, projects and the operator's decisions go in with q kb add / q kb note (not NOTEBOOK.md)."] + docs
    lines = ["KNOWLEDGE (q kb <name> for a page · q kb search <words> · q kb note <page> \"<fact>\" --said \"<their words>\")"]

    def tasks_of(p, k=3):
        ts = _links(con, p["id"])
        ts = [t for t in ts if t["status"] in OPEN][:k] or ts[:k]
        return " · " + " ".join(f"#{t['id']}" for t in ts) if ts else ""

    def block(label, items, fmt, k, more):
        if not items:
            return
        for i, p in enumerate(items[:k]):
            lines.append(f"{(label if i == 0 else ''):9}{fmt(p)}")
        if len(items) > k:
            lines.append(f"{'':9}+{len(items) - k} more ({more})")

    def what(p):
        f = con.execute("SELECT text FROM kb_facts WHERE page_id=? AND forgotten=0 AND held IS NULL ORDER BY at DESC LIMIT 1", (p["id"],)).fetchone()
        return p["summary"] or p["now_line"] or (f[0] if f else "")

    block("people", ppl, lambda p: _w(f"{p['name']}: {what(p)}", 100) + tasks_of(p), 6, "q kb people")
    block("projects", [p for p in prj if _activity(con, p)[0]] or prj,
          lambda p: _w(f"{p['name']}: {p['now_line'] or p['summary'] or ''}", 100) + tasks_of(p), 5, "q kb projects")

    standing = standing_quotes(con)

    def dline(p):
        said, text, _ = _decision_said(con, p)
        said = main_quote(said, standing)
        return _w(f"{day(p['created_at'])} {p['name']}" + (f": \"{said}\"" if said else (f": {text}" if text and text != p["name"] else "")), 130)

    worded = [p for p in dec if _decision_said(con, p)[0]]  # the ones in the operator's own words first
    block("decided", worded[:5] + [p for p in dec if p not in worded[:5]] if worded else dec, dline, 5, "q kb decisions")
    ts = opq.now()
    old = [dict(r) for r in con.execute("SELECT f.*, p.name AS page_name FROM kb_facts f JOIN kb_pages p ON p.id=f.page_id "
                                        "WHERE f.forgotten=0 AND f.held IS NULL AND f.confirmed=0 AND p.archived=0 AND p.kind!='decision' AND f.at<? "
                                        "ORDER BY f.at", (ts - STALE_DAYS * 86400,))]
    block("stale", old, lambda f: _w(f"{f['page_name']}: {f['text']}", 90) + f" ({int((ts - f['at']) // 86400)} days; q kb confirm|forget {f['id']})",
          3, "q kb tidy")
    return [""] + lines[:SNAP_LINES] + docs


def _fact_line(f: dict) -> str:
    bits = [f"fact {f['id']}", actor_label(f["actor"]), day(f["at"])]
    bits.append(source_label(f["source_kind"], f["source_ref"]))
    if unconfirmed(f):
        bits.append("not confirmed")
    if stale(f):
        bits.append(f"{STALE_DAYS}+ days old")
    said = f' The operator: "{_cut(f["said"], 160)}"' if f["said"] else ""
    text = f["text"] if not said or f["text"].endswith((".", "!", "?", "…")) else f["text"] + "."
    changed = f" [{'; '.join(f['marks'])}]" if f.get("marks") else ""
    return f"  - {text}{said} ({', '.join(b for b in bits if b)}){changed}"


def brief_block(con, t, picked: list | None = None) -> str:
    """What the KB holds for a task's planner or worker: at most BRIEF_LINES lines. picked: the facts opq_recall chose for
    it, most useful first, whatever page they are on. Without them (None), the pages the task names: evidence first (facts
    that point at a task, a file, a thread), then the newest; nothing when it names none."""
    import opq_vet
    try:
        link_task(con, t)  # a task the tick hasn't read yet
    except Exception:  # noqa: BLE001 — a brief is never held up by the KB
        pass
    rows = con.execute("SELECT p.* FROM kb_links l JOIN kb_pages p ON p.id=l.page_id WHERE l.task_id=? AND l.removed=0 AND p.archived=0 "
                       "AND p.kind IN ('project','person')", (t["id"],)).fetchall()
    ps = [_page(r) for r in rows]
    try:  # #91: the docs on these pages or on the task itself: titles and paths, at most 5 lines of the 25
        import opq_docs
        docs = opq_docs.brief_lines(con, [p["id"] for p in ps], t["id"])
    except Exception:  # noqa: BLE001 — a brief is never held up by the library
        docs = []
    if not ps and not docs and not picked:
        return ""
    ps.sort(key=lambda p: (p["kind"] != "project", -con.execute("SELECT count(*) FROM kb_facts WHERE page_id=? AND forgotten=0", (p["id"],)).fetchone()[0]))
    named = [p["name"] for p in ps]
    chosen: dict = {}  # page id -> its picked facts, in the order they were picked
    if picked is not None:
        for i in picked:
            f = con.execute("SELECT f.* FROM kb_facts f JOIN kb_pages p ON p.id=f.page_id WHERE f.id=? AND f.forgotten=0 AND p.archived=0", (i,)).fetchone()
            if f and opq_vet.visible(con, [dict(f)], t["id"]):
                chosen.setdefault(f["page_id"], []).append(dict(f))
        ps = [page_by_id(con, i) for i in chosen]
        if not ps and not docs and not named:
            return ""
    head = "WHAT GODFATHER KNOWS (from its knowledge base; check before relying on it)"
    foot = ('More: q kb "<name>" · add what you learn: q kb note <page> "<fact>" --source <task|need|url|path> '
            '(no secrets, no phone numbers or emails; summarise colleagues, quote only the operator)')
    if docs:
        foot = foot.replace('More: q kb "<name>" · ', 'More: q kb "<name>" · q doc search <words> · ')
    out, left, skipped = [head], BRIEF_LINES - 2 - len(docs), [n for n in named if n not in {p["name"] for p in ps}]
    standing = standing_quotes(con)
    used = set()  # #263: a decision or fact shown under one page isn't shown again under the next (it linked to several)
    for p in ps:
        if left < 1:
            skipped.append(p["name"])
            continue
        fs = sorted(opq_vet.visible(con, _facts(con, p["id"]), t["id"]), key=lambda f: (not f["confirmed"], (f["source_kind"] or "") not in EVIDENCE, -f["at"]))
        fs = [f for f in fs if ("f", f["id"]) not in used and ("t", " ".join((f["text"] or "").split())) not in used]
        decs, said_here = [], set()
        for d in (_decisions_for(con, [x["id"] for x in _links(con, p["id"])], exclude_task=t["id"], n=12) if p["kind"] == "project" else []):
            if d["said"] and ("d", d["said"]) not in used and d["said"] not in said_here and len(decs) < 2:
                decs.append(d)
                said_here.add(d["said"])
        top = (f"{p['name']} ({p['kind']})" + (f": {p['summary']}" if p["summary"] else "")
               + (f". Now: {p['now_line']} ({actor_label(p['now_by'])}, {day(p['now_at'])}{', not approved yet' if opq_vet.holder(con, p['now_by'] or '') else ''})" if p["now_line"] else ""))
        room = left - 1
        dl = [f"  Decided {d['day']}: " + (f"\"{_cut(main_quote(d['said'], standing), 140)}\"" if d["said"] else _cut(d["text"] or d["name"], 140))
              + (f" (#{d['tasks'][0]})" if d["tasks"] else "") for d in decs][: max(0, min(2, room - 1))]
        if picked is not None:  # the picked facts first; the page's decisions only in what every pick leaves free
            fs = chosen[p["id"]]
            still = sum(1 + len(chosen[q["id"]]) for q in ps[ps.index(p) + 1:])
            dl = dl[: max(0, room - len(fs) - still)]
        fl = [_fact_line(f) for f in with_marks(con, fs)[: max(0, min(3 if picked is None else len(fs), room - len(dl)))]]
        for d in decs:
            used.add(("d", d["said"]))
        for f in fs[:len(fl)]:
            used.add(("f", f["id"])); used.add(("t", " ".join((f["text"] or "").split())))
        more = (len(fs) if picked is None else len(opq_vet.visible(con, _facts(con, p["id"]), t["id"]))) - len(fl)
        out.append(top + (f" [+{more} more: q kb \"{p['name']}\"]" if more > 0 else ""))
        out += fl + dl
        left -= 1 + len(fl) + len(dl)
    if skipped:
        foot = f"Also on file: {', '.join(skipped[:6])}. " + foot
    return "\n".join(out + docs + [foot])


# ── export, tidy ──────────────────────────────────────────────────────────────────────────────

def export_dir(con, folder) -> int:
    """Markdown, one file a page and an index: for reading or grepping. Never into the memory folder (it would read
    itself back in)."""
    folder = Path(os.path.expanduser(str(folder))).resolve()
    mem = memory_dir()
    if mem and (folder == mem.resolve() or mem.resolve() in folder.parents):
        raise ValueError("not into Varys's memory folder: it is read into the KB, so the export would come back as new facts")
    folder.mkdir(parents=True, exist_ok=True)
    idx = ["---", "kb_export: true", "---", "", "# Knowledge base", "", f"Exported {time.strftime('%Y-%m-%d %H:%M')} from the queue (q kb export). The queue is the truth; "
           "this is a copy.", ""]
    n = 0
    for kind, title in (("person", "People"), ("project", "Projects"), ("decision", "Decisions")):
        ps = pages(con, kind)
        idx += [f"## {title} ({len(ps)})", ""]
        for p in ps:
            v = page_view(con, p["slug"])
            md = ["---", "kb_export: true", f"kind: {p['kind']}", f"name: {p['name']}", f"slug: {p['slug']}"]
            if p["aliases"]:
                md.append(f"aliases: {', '.join(p['aliases'])}")
            md += ["---", "", f"# {p['name']}", ""]
            if p["summary"]:
                md += [p["summary"], ""]
            if v["now"]:
                md += [f"**Now:** {v['now']['line']} ({v['now']['by']}, {v['now']['day']})", ""]
            if v["facts"]:
                md += ["## What we know", ""]
                for f in v["facts"]:
                    src = f["source"]["url"] or f["source"]["ref"] or f["source"]["label"]
                    md.append(f"- {f['day']} · {f['text']}" + (f" — the operator: “{f['said']}”" if f["said"] else "")
                              + f" ({f['by']}" + (f", {src}" if src else "") + (", not confirmed" if f["unconfirmed"] else "") + ")"
                              + (f" [{'; '.join(f['marks'])}]" if f["marks"] else ""))
                md.append("")
            if v["tasks"]:
                md += ["## Tasks", ""] + [f"- #{t['id']} {t['title']} ({t['status']})" for t in v["tasks"]] + [""]
            if v["related"]:
                md += ["## Related", ""] + [f"- [{r['name']}]({r['slug']}.md) ({r['kind']})" for r in v["related"]] + [""]
            (folder / f"{p['slug']}.md").write_text("\n".join(md))
            idx.append(f"- [{p['name']}]({p['slug']}.md)" + (f" — {p['summary']}" if p["summary"] else ""))
            n += 1
        idx.append("")
    (folder / "index.md").write_text("\n".join(idx))
    return n


def _tokens(name: str) -> list[str]:
    return [w for w in re.split(r"[^a-z0-9]+", name.lower()) if w]


def _dupe(a: str, b: str) -> bool:
    ta, tb = _tokens(a), _tokens(b)
    if not ta or not tb:
        return False
    if ta == tb:
        return True
    short, long_ = (ta, tb) if len(" ".join(ta)) <= len(" ".join(tb)) else (tb, ta)
    if not any(len(w) >= 4 and w in long_ for w in short):
        return False
    return all(w in long_ or (len(w) == 1 and any(x.startswith(w) for x in long_)) for w in short)


def _apart(con) -> set:
    return {tuple(x) for x in json.loads(opq.kv_get(con, "kb_apart") or "[]")}


def set_apart(con, a, b) -> tuple:
    """Two pages with names alike are two things: the weekly look stops naming them as one."""
    p, q = _need_page(con, a), _need_page(con, b)
    if p["id"] == q["id"]:
        raise ValueError(f"that is one page: {p['name']}")
    opq.kv_set(con, "kb_apart", json.dumps(sorted(_apart(con) | {tuple(sorted((p["id"], q["id"])))})))
    return p["name"], q["name"]


def tidy(con, model: bool = False) -> dict:
    """What a weekly look finds: likely duplicate pages, stale facts, empty pages, and (with the model) contradictions."""
    ts, apart = opq.now(), _apart(con)
    out = {"duplicates": [], "stale": [], "empty": [], "contradictions": None}
    for kind in ("person", "project"):
        ps = pages(con, kind)
        for i, a in enumerate(ps):
            for b in ps[i + 1:]:
                if tuple(sorted((a["id"], b["id"]))) not in apart and any(_dupe(x, y) for x in [a["name"], *a["aliases"]] for y in [b["name"], *b["aliases"]]):
                    out["duplicates"].append((a["name"], b["name"]))
        for p in ps:
            if not _facts(con, p["id"]) and not p["now_line"] and not _links(con, p["id"]) and ts - p["created_at"] > 7 * 86400:
                out["empty"].append(p["name"])
    out["stale"] = [{"id": r["id"], "page": r["name"], "text": r["text"], "days": int((ts - r["at"]) // 86400)} for r in
                    con.execute("SELECT f.id, f.text, f.at, p.name FROM kb_facts f JOIN kb_pages p ON p.id=f.page_id WHERE f.forgotten=0 AND f.held IS NULL "
                                "AND f.confirmed=0 AND p.archived=0 AND p.kind!='decision' AND f.at<? ORDER BY f.at", (ts - STALE_DAYS * 86400,))]
    if model:
        out["contradictions"] = _contradictions(con)
    return out


def _contradictions(con) -> str | None:
    """One small-model look for facts on one page that disagree (Varys's account, SCHEDULE_MODEL, haiku by default)."""
    import opq_vet
    pages_ = [p for p in pages(con, "person") + pages(con, "project") if len(opq_vet.visible(con, _facts(con, p["id"]))) >= 2][:40]
    if not pages_:
        return None
    digest = "\n".join(f"{p['name']}:\n" + "\n".join(f"  [{f['id']}] {f['text']}" for f in opq_vet.visible(con, _facts(con, p["id"]))[:12]) for p in pages_)
    cfg = opq.config()
    prompt = ("Below are facts kept about people and projects, grouped by page, each with its id. Name any two facts on the "
              "same page that contradict each other, as 'page: [id] vs [id], why' separated by '; '. If none do, answer exactly "
              "'none'. One line.\n\n" + digest[:24000])
    try:
        env = {**os.environ, **opq.account_env(cfg.get("GODFATHER_ACCOUNT") or opq.accounts()[0]["name"]), "OPQ_ROLE": "schedule"}
        env = {k: v for k, v in env.items() if v is not None}  # None: unset (the default account runs without CLAUDE_CONFIG_DIR)
        r = subprocess.run([opq.claude_bin(cfg), "-p", prompt, "--model", cfg.get("SCHEDULE_MODEL") or "haiku"], capture_output=True,
                           text=True, timeout=180, cwd=str(opq.DATA_DIR), env=env)
    except (OSError, subprocess.TimeoutExpired, SystemExit, IndexError, TypeError, ValueError):
        return None  # no model today: the duplicates and stale facts still go
    line = next((ln.strip() for ln in (r.stdout or "").splitlines() if ln.strip()), "")
    return None if r.returncode != 0 or not line or line.lower().strip(". ") == "none" else _cut(line, 400)
