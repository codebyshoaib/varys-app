"""opq_act — #328, the heartbeat that wakes Varys for work it can act on.

The heartbeat
(#198) only spoke up for what Varys should TELL the operator; work Varys could do itself sat (a covered staging
merge, installs, parks that only looked stuck). The tick (no model) now also looks for four kinds of it:

  a  needs   open steps of a kind Varys may approve (a release, an install, a cleanup, a staging or sandbox merge
             on a task whose approved plan says so), never a send, a share, money, a sign-in or data
  b  parks   tasks parked "kept stopping" (a CI run or other background job may have been running)
  c  slots   a free slot, nothing else to start, while parked tasks wait only on a read-only or sandbox step
  d  hours   approved work held back only by on-hours, with free slots

and sends Varys ONE `[queue] heartbeat: N for you to act on: …` line (q-dispatch.deliver_act), separate from the
operator's items. #337 adds a fifth, (e) covered needs: open steps of ANY kind (production and sends included, never
money or credentials) whose card, brief, notes, plan or an OPERATOR.md scoped exception carries the operator's own words
approving that step. They come as `covered: approve` lines at once, desk or away, on-hours or off, idle queue or not.
A sixth, (g): its own notebook has too much In flight (opq_inflight).
What Varys may do is its OPERATOR.md's to say, so the tick only points: it never approves,
answers, releases or starts anything. Each item is named once, then again only after ACT_AGAIN_H hours if it still
stands, so a rule that says "not this" isn't asked about every few minutes.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import opq
import opq_inflight

ACT_AGAIN_H = 3          # hours before an item still standing is named again
ACT_AGAIN_COVERED_H = 0.5  # a covered step still open is named again after this: it is not left for hours
ACT_SHOWN = 4            # items one line names; the rest come on the next one
PARK_DAYS = 3            # a "kept stopping" park older than this is the operator's, not an oversight
# Kinds of need Varys may be allowed to approve. A send, share, payment, credential or data step, and a question or
# a plan, are the operator's whatever OPERATOR.md says: never listed, even when asked for.
ACT_KINDS = ("machine", "production", "delete")
NEVER_KINDS = ("send", "share", "payment", "credential", "data", "question", "plan")
RISK_OK = ("none", "low", "contained")      # a "wide" step is never pointed at Varys
STAGE_WORDS = re.compile(r"\b(staging|sandbox)\b", re.I)
STAGE_ACTION = re.compile(r"\b(merge|push|cherry-pick|deploy|promote)\b", re.I)   # a staging step that acts, not one that reads
RELEASE_ACTION = re.compile(r"git\s+push|setup\.sh|\binstall\b|\brelease\b", re.I)
NEVER_CATEGORIES = ("send", "share", "payment", "money", "credential", "credentials", "data", "question", "plan", "sheet-edit", "merge")
# the operator's whatever the category: going public, or a step that asks them to read, check or decide
OWN_WORDS = re.compile(r"go[- ]?public|going public|open[- ]?source|oss[- ]ready|make (?:it|the repo) public", re.I)
OWN_ASK = re.compile(r"^\s*(read|review|look|check|decide|choose|pick|confirm|sign|answer|tell|approve the copy)\b", re.I)


def _plan_text(t) -> str:
    """What the approved plan says: its summary, its card, and its file (the first 20 KB)."""
    parts = [t["plan_summary"] or ""]
    try:
        parts.append(json.dumps(opq.get_card(t).get("plan") or {}))
    except (TypeError, ValueError):
        pass
    p = opq._get(t, "plan_path")
    if p:
        try:
            with open(p, errors="replace") as f:
                parts.append(f.read(20000))
        except OSError:
            pass
    return "\n".join(parts)


def _need_text(n) -> str:
    c = opq.get_card(n)
    return " ".join(x for x in (opq._get(n, "action"), opq._get(n, "ask"), c.get("cmd"), c.get("what")) if x)


def is_godfather_repo(path) -> bool:
    """Is this folder (or a parent, or a worktree of it) the Varys source: skills/varys/SKILL.md and setup.sh?
    'Release' and 'install' mean something to Varys only there; anywhere else they are the operator's."""
    if not path:
        return False
    p = Path(str(path)).expanduser()
    for d in (p, *p.parents)[:8]:
        if (d / "skills" / "varys" / "SKILL.md").is_file() and (d / "setup.sh").is_file():
            return True
    return False


def operators_own(n, t) -> bool:
    """A step that is the operator's whatever the tick finds: marked operator-only (a card's "Needs you"), a read or a
    decision (a copy to read, a thing to choose or confirm), or about going public / open-sourcing."""
    ask = (opq._get(n, "ask") or opq._get(n, "action") or "").strip()
    return bool((n["category"] or "").strip().lower() == "operator-only" or OWN_ASK.match(ask)
                or OWN_WORDS.search(_need_text(n) + " " + (t["title"] if t is not None else "")))


def needs_for_godfather(con, cfg=None) -> list[dict]:
    """a: open steps Varys may be allowed to approve, narrowly:
      - a push or install of Varys's own release (the task's folder is the Varys source), even though the step
        is marked operator-only: that is the "Varys release" the operator's OPERATOR.md hands to Varys;
      - a staging or sandbox merge, push or deploy on a task whose approved plan names staging or sandbox too;
      - a delete that isn't a run's own scratch.
    Never what is the operator's: a step marked operator-only (except that release), going public, a read or a
    decision, a send, share, payment, credential or data step; nor a "wide" one, a task of the operator's own, a dropped
    task, a step waiting on someone else's OK (`--after`), or a run's scratch cleanup."""
    out = []
    for n in con.execute("SELECT * FROM needs WHERE status='open' ORDER BY id").fetchall():
        k = opq.need_kind(n)
        t = opq.get_task(con, n["task_id"]) if n["task_id"] else None
        if k in NEVER_KINDS or (cat := (n["category"] or "").strip().lower()) in NEVER_CATEGORIES:
            continue
        if t is not None and (t["status"] == "dropped" or t["hands"] == "mine" or opq.scratch_cleanup(n)):
            continue
        if opq.get_card(n).get("after") or ((n["risk"] or "") and n["risk"] not in RISK_OK):
            continue
        text = _need_text(n)
        if OWN_WORDS.search(text + " " + (t["title"] if t is not None else "")):
            continue
        release = bool(t is not None and RELEASE_ACTION.search(text) and is_godfather_repo(opq.task_folder(con, t)))
        if cat == "operator-only" and not release:
            continue
        if not release and operators_own(n, t):
            continue
        stage = STAGE_WORDS.search(text)
        covered = bool(stage and t is not None and STAGE_ACTION.search(text) and STAGE_WORDS.search(_plan_text(t)))
        if not (release or covered or k == "delete"):
            continue
        what = ("Varys's own release/install" if release else
                "a " + stage.group(1).lower() + " step its plan covers" if covered else "a delete (not scratch)")
        out.append({"key": f"a:{n['id']}", "kind": "a",
                    "text": f"need {n['id']}" + (f" on #{t['id']}" if t is not None else "") + f" ({k}, {n['risk'] or 'no risk word'}): "
                            f"{what}: {opq.ask_line(n['ask'] or n['action'] or '', 10)}"})
    return out


# ── #337: covered needs ───────────────────────────────────────────────────────────────────────────────────
# 30 Nov 19:00 -> 1 Dec
# 09:30 the queue sat idle with 8 needs waiting on him; 3 were already covered by his words. A need is COVERED when the
# operator's words approve that exact step: its card (`q need … --covered`), its task's brief, notes, answers or approved
# plan, or an OPERATOR.md scoped exception naming the task or the person. `q needs --triage` lists each open need with the
# words found and a verdict (mine | his | unclear); the heartbeat names the covered ones at once.
NO_COVER_CATEGORIES = ("payment", "money", "credential", "credentials", "sheet-edit", "merge")   # never covered by words found, or set (#51, #102: an edit or a merge is approved on its own card)
_SAYS = r"(?:varys|godfather|the\s+orchestrator|gf)"  # Varys: its own name, and upstream's
APPROVAL_RES = [re.compile(x, re.I) for x in (
    _SAYS + r"\s+(?:may|can|could|will|should|is\s+allowed\s+to|is\s+to)\s+(?:also\s+)?approv\w*",
    _SAYS + r"\s+approv\w*",
    r"\bpre-?approved\b",
    r"\bapproved\s+in\s+advance\b",
    r"\b(?:standing|blanket)\s+(?:approval|ok|permission)\b",
    r"\bapprove\s+(?:its|their|these|those|the|my\s+own)?\s*(?:send\s+|prod\w*\s+)?needs?\s+quoting\b",
    r"\b(?:you|i|he)\s+(?:may|can)\s+approve\b",
    r"\bgb\s+exception\b.*\bapprove\b",
)]
NEGATED = re.compile(r"\b(?:may\s+not|cannot|can't|never|don't|do\s+not|must\s+not|not\s+allowed|isn't|is\s+not)\b", re.I)
BLOCK_APPROVAL = re.compile(r"approv|resolve\s+those\s+yourself|yourself", re.I)
SCOPE_TERMS = {
    "prod": re.compile(r"\bprod(?:uction)?\b", re.I),
    "send": re.compile(r"\b(?:sends?|repl(?:y|ies)|slack|messages?|dms?|post)\b", re.I),
    "data": re.compile(r"\b(?:data|database|db)\b", re.I),
    "staging": re.compile(r"\bstaging\b", re.I),
    "sandbox": re.compile(r"\bsandbox\b", re.I),
    "merge": re.compile(r"\bmerge[sd]?\b", re.I),
}
NAME_STOP = {"Slack", "Varys", "Claude", "Production", "Schedule", "Fixes", "Reading", "Only", "The", "Task", "Scoped",
             "Thread", "Nov", "Dec", "Never", "Reply", "Start", "Watcher", "Robin", "Acme", "Prod", "Staging"}
# "Varys approves the plan on the off-hours rule" approves a PLAN (or a question), not a step: no cover for steps
PLAN_ONLY = re.compile(r"approv\w*\s+(?:the\s+|its\s+|this\s+|my\s+|their\s+)?(?:plans?|questions?|answers?)\b", re.I)
STEP_WORDS = re.compile(r"\b(?:prod\w*|merge[sd]?|deploy\w*|sends?|steps?|needs?|data|ship\w*|release[sd]?|push\w*|install\w*)\b", re.I)
DECISION = re.compile(r"\b(?:or|which|whether|should)\b.*\?\s*$", re.I)   # an ask that offers options is a decision: his
_SPLIT = re.compile(r"(?<=[.;!?])\s+|\n+")


def covered_by(n) -> dict | None:
    """The need's recorded covering words, {words, said_at, source, scope, by}, or None."""
    c = opq.get_card(n).get("covered_by")
    return c if isinstance(c, dict) and (c.get("words") or "").strip() else None


def set_covered(con, nid: int, words: str, source: str = "note", scope: str = "", said_at: str = "", by: str = "") -> dict:
    """Record on an open need the operator's words that cover it. Returns the record."""
    n = con.execute("SELECT * FROM needs WHERE id=?", (nid,)).fetchone()
    if not n:
        raise ValueError(f"no need {nid}")
    rec = {"words": " ".join(words.split())[:400], "source": source, "scope": (scope or "").strip()[:80],
           "said_at": (said_at or "").strip()[:40], "by": by}
    card = opq.get_card(n)
    card["covered_by"] = {k: v for k, v in rec.items() if v}
    con.execute("UPDATE needs SET card=? WHERE id=?", (json.dumps(card), nid))
    return card["covered_by"]


def clear_covered(con, nid: int):
    """Varys looked and the words don't fit this step: it stays the operator's (the triage and the heartbeat leave it)."""
    n = con.execute("SELECT * FROM needs WHERE id=?", (nid,)).fetchone()
    if n:
        card = opq.get_card(n)
        card.pop("covered_by", None)
        card["not_covered"] = True
        con.execute("UPDATE needs SET card=? WHERE id=?", (json.dumps(card), nid))


def _terms(text: str) -> set:
    return {k for k, rx in SCOPE_TERMS.items() if rx.search(text or "")}


def _need_terms(n) -> set:
    """What kind of step this is, in the words rules use: a data write on production also counts as prod."""
    kind, cat = opq.need_kind(n), (opq._get(n, "category") or "").lower()
    t = _terms(_need_text(n))
    if "production" in (kind, cat):
        t.add("prod")
    if kind in ("send", "share") or cat in ("send", "share"):
        t.add("send")
    if kind == "data" or cat == "data":
        t |= {"data", "prod"}
    if "data" in t and ("prod" in t or kind == "data"):
        t.add("prod")
    return t


def _scope_ok(said_terms: set, need_terms: set) -> bool:
    return not said_terms or bool(said_terms & need_terms) or ("prod" in said_terms and "data" in need_terms)


def _approval_sentences(text: str) -> list[str]:
    out = []
    for s in _SPLIT.split(text or ""):
        s = " ".join(s.split())
        if s and not NEGATED.search(s) and any(rx.search(s) for rx in APPROVAL_RES) \
                and not (PLAN_ONLY.search(s) and not STEP_WORDS.search(PLAN_ONLY.sub("", s))):
            out.append(s)
    return out


def _quote(s: str, n: int = 220) -> str:
    s = " ".join((s or "").split())
    return s if len(s) <= n else s[: n - 1].rstrip() + "…"


def operator_blocks(path=None) -> list[str]:
    """OPERATOR.md as its bullet blocks ('- …' and the indented lines under it)."""
    path = path or opq.GODFATHER_DIR / "OPERATOR.md"
    try:
        text = Path(path).read_text(errors="replace")
    except OSError:
        return []
    blocks, cur = [], []
    for ln in text.splitlines():
        if ln.startswith("- "):
            if cur:
                blocks.append("\n".join(cur))
            cur = [ln]
        elif cur and (ln.startswith((" ", "\t")) or not ln.strip()):
            cur.append(ln)
        else:
            if cur:
                blocks.append("\n".join(cur))
            cur = []
    if cur:
        blocks.append("\n".join(cur))
    return [b.strip() for b in blocks if b.strip()]


def _block_names(b: str) -> set:
    names = set()
    for rx in (r"\b([A-Z][a-z]{2,})(?:\s+(?:Ud\s+|Bin\s+|Ul\s+)?[A-Z][a-z]+)*\s*\((?:U0|D0|DM)",
               r"\b(?:for|to|from|with|answer|and)\s+([A-Z][a-z]{2,})\b"):
        names |= set(re.findall(rx, b))
    return {x for x in names if x not in NAME_STOP}


def _block_hit(b: str, tid, context: str) -> str:
    """'task' or 'person' when this OPERATOR.md block is a scoped approval for the task or a person the step names."""
    if not BLOCK_APPROVAL.search(b):
        return ""
    if not re.search(r"exception|pre-?approved|approve|on\s+their\s+words|resolve", b, re.I):
        return ""
    if tid is not None and re.search(rf"(?<![\w#])#{tid}\b", b[:240]):
        return "task"
    if re.search(r"\bonly\s+#\d+|task-scoped|thread\s+exception", b, re.I):
        return ""   # scoped to other tasks: a name in it doesn't reach this one
    if re.search(r"exception", b[:160], re.I):
        for nm in _block_names(b):
            if re.search(rf"\b{re.escape(nm)}\b", context):
                return "person"
    return ""


def find_covering(con, n, t) -> list[dict]:
    """Every place the operator's words approve this step: [{source, words, said_at, scope}], strongest first. The step's own
    card (covered_by), then its own text, the task's brief, notes and answers, the approved plan, OPERATOR.md exceptions."""
    out, nt = [], _need_terms(n)
    import opq_lesson
    cb = covered_by(n)
    if cb and not opq_lesson.is_lesson(con, cb["words"]):
        out.append({"source": cb.get("source") or "note", "words": cb["words"], "said_at": cb.get("said_at") or "",
                    "scope": cb.get("scope") or "", "set": True})
    tid = t["id"] if t is not None else None

    def scan(source, text, label=""):
        for s in _approval_sentences(text):
            if opq_lesson.is_lesson(con, s):
                continue   # a lesson is advice, never the operator's word
            ids = re.findall(r"(?<![\w#])#(\d+)\b", s)
            if tid is not None and ids and str(tid) not in ids and source != "need":
                continue   # "for #299 his 14:30 '…' covers it (Varys approves)": words about another task
            if _scope_ok(_terms(s), nt):
                out.append({"source": source, "words": _quote(s), "said_at": "", "scope": label})
            else:
                out.append({"source": source, "words": _quote(s), "said_at": "", "scope": label, "off_scope": True})
    c = opq.get_card(n)
    scan("need", " ".join(x for x in (opq._get(n, "action"), opq._get(n, "ask"), c.get("text"), c.get("details")) if isinstance(x, str) and x))
    if t is not None:
        scan("brief", "\n".join(x for x in (t["brief"], t["body"]) if x))
        for e in con.execute("SELECT text FROM events WHERE task_id=? AND kind IN ('note','steered','answered','redo','approved-plan') "
                             "ORDER BY id", (t["id"],)).fetchall():
            scan("note", e["text"] or "")
        scan("plan", _plan_text(t))
    ctx = _need_text(n) + " " + (t["title"] if t is not None else "") + " " + ((t["brief"] or "")[:1500] if t is not None else "")
    for b in operator_blocks():
        hit = _block_hit(b, tid, ctx)
        if not hit:
            continue
        head = re.sub(r"^-\s*", "", " ".join(b.split()))
        m = re.match(r"(?:[\w\-\s]+?)\((\d{1,2}\s+[A-Z][a-z]{2})", head)
        rec = {"source": "standing-rule", "words": _quote(head, 260), "said_at": m.group(1) if m else "",
               "scope": "task #%s" % tid if hit == "task" else "names a person this step is about"}
        if not _scope_ok(_terms(b), nt):
            rec["off_scope"] = True
        out.append(rec)
    return out


def triage_need(con, n) -> dict:
    """One open need: {need, task, category, kind, risk, verdict mine|his|unclear, why, found, covering}. `mine`: the
    operator's words cover this exact step and nothing in it is the operator's own. `his`: no words cover it. `unclear`:
    words exist but the scope, a wait condition, a wide reach or another step of the task needs a look."""
    t = opq.get_task(con, n["task_id"]) if n["task_id"] else None
    k = opq.need_kind(n)
    cat = (n["category"] or "").strip().lower()
    base = {"need": n["id"], "task": n["task_id"], "category": cat or k, "kind": k, "risk": n["risk"] or "",
            "ask": opq.ask_line(n["ask"] or n["action"] or "", 14), "found": [], "covering": None}

    def done(v, why, **kw):
        return {**base, "verdict": v, "why": why, **kw}
    if k in ("plan", "question", "to-do"):
        return done("his", f"a {k}, not a step Varys can take")
    if opq.get_card(n).get("not_covered"):
        return done("his", "Varys checked: the words found don't fit this step")
    if cat in NO_COVER_CATEGORIES or k in ("payment", "credential"):
        return done("his", "money and credentials are never covered by words found")
    if t is not None and t["hands"] == "mine":
        return done("his", "the task is the operator's own")
    if OWN_WORDS.search(_need_text(n) + " " + (t["title"] if t is not None else "")):
        return done("his", "going public is the operator's")
    if OWN_ASK.match((n["ask"] or n["action"] or "")) or DECISION.search((n["ask"] or "").strip()):
        return done("his", "the step asks him to read, check or decide")
    found = find_covering(con, n, t)
    base["found"] = found
    good = [f for f in found if not f.get("off_scope")]
    if not good:
        if found:
            return done("unclear", "his words exist but name a different kind of step: " + found[0]["words"][:90])
        return done("his", "no brief, note, plan or OPERATOR.md exception of his covers it")
    f = good[0]
    base["covering"] = f
    explicit = bool(f.get("set"))
    if t is not None and t["status"] == "dropped":
        return done("his", "the task was dropped")
    if opq.get_card(n).get("after"):
        return done("unclear", f"covered, but it waits on: {opq.get_card(n)['after'][:80]}")
    if (n["risk"] or "") not in RISK_OK and (n["risk"] or "") and not explicit:
        return done("unclear", f"covered, but risk {n['risk']}: reach beyond what his words name")
    if n["task_id"]:
        others = [m for m in con.execute("SELECT * FROM needs WHERE task_id=? AND status='open' AND id!=?", (n["task_id"], n["id"])).fetchall()
                  if not opq.scratch_cleanup(m)]
        loose = [m["id"] for m in others if not (covered_by(m) or (find_cached(con, m)))]
        if loose:
            return done("unclear", "covered, but q approve takes all of the task's steps and need "
                        + ", ".join(map(str, loose)) + " is not covered")
    return done("mine", f"his words ({f['source']}) cover it")


def find_cached(con, m) -> bool:
    """Is this other step of the same task covered too (without recursing into the siblings check)?"""
    t = opq.get_task(con, m["task_id"]) if m["task_id"] else None
    if opq.need_kind(m) in NEVER_KINDS and opq.need_kind(m) not in ("send", "share", "data") \
            or (m["category"] or "").strip().lower() in NO_COVER_CATEGORIES:
        return False
    if OWN_WORDS.search(_need_text(m)) or OWN_ASK.match(m["ask"] or m["action"] or ""):
        return False
    return any(not f.get("off_scope") for f in find_covering(con, m, t))


def triage(con) -> list[dict]:
    """Every open need, tidy order, as triage_need gives it."""
    return [triage_need(con, n) for n in con.execute("SELECT * FROM needs WHERE status='open' ORDER BY id").fetchall()]


def triage_text(r: dict) -> str:
    who = f"#{r['task']}" if r["task"] else "no task"
    f = r.get("covering") or (r["found"][0] if r["found"] else None)
    head = f"need {r['need']} on {who} · {r['category']}" + (f" · {r['risk']} risk" if r["risk"] else "") + f" · {r['verdict'].upper()} — {r['ask']}"
    lines = [head]
    if f:
        meta = f["source"] + (f", {f['said_at']}" if f.get("said_at") else "") + (f", {f['scope']}" if f.get("scope") else "")
        lines.append(f"   his words ({meta}): \"{f['words']}\"")
    lines.append(f"   why: {r['why']}")
    if r["verdict"] == "mine":
        tgt = f"q approve {r['task']}" if r["task"] else f"q approve --need {r['need']}"
        lines.append(f"   → {tgt} quoting them, then one line in NOTEBOOK.md")
    return "\n".join(lines)


def covered_needs(con) -> list[dict]:
    """e: open needs whose verdict is mine, any kind but money and credentials, as heartbeat items."""
    out = []
    for r in triage(con):
        if r["verdict"] != "mine":
            continue
        f = r["covering"]
        n = con.execute("SELECT * FROM needs WHERE id=?", (r["need"],)).fetchone()
        t = opq.get_task(con, n["task_id"]) if n["task_id"] else None
        if t is not None and t["status"] in ("dropped", "done", "done_check"):  # #374: Done? is the operator's alone
            continue
        meta = f["source"] + (f" {f['said_at']}" if f.get("said_at") else "")
        out.append({"key": f"e:{n['id']}", "kind": "e",
                    "text": f"need {n['id']}" + (f" on #{t['id']}" if t is not None else "") + f" ({r['kind']}, {r['risk'] or 'no risk word'}) "
                            f"COVERED, approve: {opq.ask_line(n['ask'] or n['action'] or '', 12)} — his words ({meta}): \"{_quote(f['words'], 160)}\""})
    return out


def parked_kept_stopping(con) -> list[dict]:
    """b: tasks parked because the session "kept stopping without reporting" or "didn't react", recently, still parked.
    A background job (CI, a long test) may have been running: look at the session, then `q answer N "carry on"`."""
    out = []
    since = opq.now() - PARK_DAYS * 86400
    for t in con.execute("SELECT * FROM tasks WHERE status='parked' AND COALESCE(hands,'solo')!='mine' "
                         "AND updated_at>? ORDER BY id", (since,)).fetchall():
        r = t["park_reason"] or ""
        if "kept stopping without reporting" not in r and "didn't react to a nudge" not in r:
            continue
        bg = "background job" in r
        out.append({"key": f"b:{t['id']}", "kind": "b",
                    "text": f"#{t['id']} parked \"kept stopping\"" + (", a background job was running" if bg else
                                                                       " (check it wasn't waiting on CI)")})
    return out


def backoffice_monitors(con) -> list[dict]:
    """f (#495): a back-office monitor (visible=no, on) with an inbox item nobody has looked at, or a number monitor in a red spell.
    Never shown to the operator, so without this nothing woke Varys for it. The key carries the newest unseen item's id (or the
    red spell's start), so each new item, or a new spell, is named at once; the same items still unseen come again after ACT_AGAIN_H."""
    import opq_monitor as mon
    try:
        mon.ensure(con)
        ms = con.execute("SELECT * FROM monitors WHERE status='on' AND visible=0 ORDER BY id").fetchall()
    except Exception:  # noqa: BLE001 — a queue with no monitors table yet has none
        return []
    out = []
    for m in ms:
        if m["kind"] == "inbox":
            rows = con.execute("SELECT id, title, text, who FROM monitor_items WHERE monitor_id=? AND status='new' ORDER BY id", (m["id"],)).fetchall()
            if not rows:
                continue
            last = rows[-1]
            what = (last["title"] or last["text"] or "").strip().replace("\n", " ")
            by = f" from {last['who']}" if last["who"] else ""
            out.append({"key": f"f:{m['id']}:{last['id']}", "kind": "f", "mon": m["id"],
                        "text": f"back-office monitor #{m['id']} {mon._gname(dict(m))}: {len(rows)} new item(s), newest{by}: "
                                f"\"{opq._cut(what, 100)}\" (q mon show {m['id']})"})
        elif m["last_level"] == "red":
            out.append({"key": f"f:{m['id']}:red{int(m['red_since'] or 0)}", "kind": "f", "mon": m["id"],
                        "text": f"back-office monitor #{m['id']} {mon._gname(dict(m))} is red: {m['last_state'] or ''} (q mon show {m['id']})"})
    return out


def free_slots(tick: dict | None) -> int:
    """Slots left after this tick's launches, 0 when something holds the queue or the tick isn't known."""
    if not tick or tick.get("paused") or tick.get("hold") or tick.get("not_started"):
        return 0
    return max(0, sum((tick.get("free") or {}).values()) - len(tick.get("launched") or []))


def sandbox_waiters(con, cfg, tick) -> list[dict]:
    """c: a free slot, nothing else to start, and a parked task whose every open step is read-only (risk none, not a
    send / share / money / sign-in / data / question step) or a sandbox step: it could run now, if Varys says so."""
    if not free_slots(tick) or (tick.get("todo") or []) and len(tick["todo"]) > len(tick.get("launched") or []):
        return []
    mine = {x["key"] for x in needs_for_godfather(con, cfg)}
    out = []
    for t in con.execute("SELECT * FROM tasks WHERE status='parked' AND COALESCE(hands,'solo')!='mine' ORDER BY id").fetchall():
        ns = [n for n in con.execute("SELECT * FROM needs WHERE task_id=? AND status='open'", (t["id"],)).fetchall()
              if not opq.scratch_cleanup(n)]
        if not ns or any(f"a:{n['id']}" in mine for n in ns) or (t["park_reason"] or "").strip().startswith("The ") or t["ask"]:
            continue
        ok = all(opq.need_kind(n) not in NEVER_KINDS and not operators_own(n, t) and ((n["risk"] or "") == "none" or STAGE_WORDS.search(_need_text(n)) and
                                                           (n["risk"] or "none") in RISK_OK) for n in ns)
        if ok:
            out.append({"key": f"c:{t['id']}", "kind": "c",
                        "text": f"#{t['id']} waits only on read-only/sandbox work (need {ns[0]['id']}), and a slot is idle"})
    return out


def held_by_hours(con, tick) -> list[dict]:
    """d: approved work the queue would start but for on-hours, with free slots and nothing else holding the queue.
    Varys may start it with `q now N` only when its rules say 'now' is fine."""
    if not free_slots(tick):
        return []
    out = []
    for tid, why in sorted((tick.get("waiting") or {}).items(), key=lambda kv: int(kv[0])):
        if not str(why).startswith("waits for off-hours"):
            continue
        t = opq.get_task(con, int(tid))
        if t is None or t["status"] != "ready" or t["held"] or t["hands"] == "mine":
            continue
        out.append({"key": f"d:{t['id']}", "kind": "d", "text": f"#{t['id']} approved, waits only for off-hours (a slot is free)"})
    return out


def signals(con, cfg, tick) -> list[dict]:
    """Everything the tick found for Varys to act on, covered needs (e) first, then a b c d: [{key, kind, text}]."""
    out = []
    for f in (lambda: covered_needs(con), lambda: needs_for_godfather(con, cfg), lambda: parked_kept_stopping(con),
              lambda: sandbox_waiters(con, cfg, tick or {}), lambda: held_by_hours(con, tick or {}),
              lambda: backoffice_monitors(con), opq_inflight.signal):
        out += f()
    covered = {i["key"][2:] for i in out if i["kind"] == "e"}
    return [i for i in out if not (i["kind"] == "a" and i["key"][2:] in covered)]


def fresh(con, items, ts=None) -> list[dict]:
    """The items not named in the last ACT_AGAIN_H hours (kv act:<key> = when they were)."""
    ts = opq.now() if ts is None else ts
    return [i for i in items if ts - float(opq.kv_get(con, "act:" + i["key"], 0) or 0)
            >= (ACT_AGAIN_COVERED_H if i["kind"] == "e" else ACT_AGAIN_H) * 3600]


def forget_gone(con, items):
    """Drop the memory of items that no longer stand, so one that comes back is named at once."""
    live = {"act:" + i["key"] for i in items}
    for r in con.execute("SELECT k FROM kv WHERE k LIKE 'act:%'").fetchall():
        if r["k"] not in live:
            con.execute("DELETE FROM kv WHERE k=?", (r["k"],))


def line(items, total: int) -> str:
    """The one line: '[queue] heartbeat: N for you to act on: …' and what to do with it."""
    shown = items[:ACT_SHOWN]
    more = total - len(shown)
    return (f"[queue] heartbeat: {total} for you to act on: " + " · ".join(i["text"] for i in shown)
            + (f" · and {more} more on the next line" if more > 0 else "")
            + (" COVERED items carry the operator's own words (the quote): check they fit that exact step, then approve it "
               "(`q approve N`, which approves all the task's steps) quoting them and say so in one line; don't leave it for the "
               "operator. A quote that doesn't fit: `q need <id> --covered -` and leave it theirs." if any(i["kind"] == "e" for i in items) else "")
            + (" BACK-OFFICE MONITOR items are yours to triage, never the operator's (they never see these monitors): read each "
               "(`q mon show N`, `q mon item <n> open`) and do what the monitor's own `about` says (a task: `q mon item <n> task`; a line "
               "for the operator only if the about says so or it needs their word: `q front`); then `q mon item <n> dismiss` or `q mon seen N` "
               "so it isn't named again." if any(i["kind"] == "f" for i in items) else "")
            + (" Your NOTEBOOK.md: tidying it needs no rule, do it now." if any(i["kind"] == "g" for i in items) else "")
            + " This is for YOU, not the operator's list: check each other item against OPERATOR.md and do only what its rules allow "
              "(approve/decline the need, q answer a park once you've looked at the session, q now a task). "
              "Nothing allowed: say nothing and do nothing; it won't come again for a few hours.")
