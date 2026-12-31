"""opq_used — which saved facts are used: what each brief carried, and what the session said of it when it finished.

  carried   the dispatcher notes every fact a brief shows (the "fact N" in its brackets)
  said      `q done … --helped 12,40 --wrong "17: it moved to the loft"` (or --helped none). Without either, nothing is
            assumed: a session that said nothing doesn't count against a fact
  wrong     shown beside the fact at once, wherever it is shown, until the operator confirms or forgets it. One of the
            operator's own facts also gets a line on the "for you" list: theirs holds until they say otherwise
  idle      a month old and no brief ever carried it, or carried and spoken of 3 times or more and never of help. Only once a
            month of use is on record; never the operator's own facts. Suggested, at most every 4 weeks; archiving is theirs

`q kb archive <n>…` (or `idle`: all of those) hides facts from briefs and pages (kb_facts.forgotten=ARCHIVED), keeps them, and
`q kb unforget <n>` brings one back and it isn't suggested again.
"""
from __future__ import annotations

import re

import opq

ARCHIVED = 3              # kb_facts.forgotten: archived as unused (1: forgotten by hand, 2: replaced by a newer fact)
MONTH = 30 * 86400
SPOKEN = 3                # times a fact was carried and spoken of before "never of help" means anything
IDLE_EVERY = 28 * 86400   # between two suggestions to archive
WHY_MAX = 160
SCHEMA = """CREATE TABLE IF NOT EXISTS kb_used (
  fact_id INTEGER NOT NULL, task_id INTEGER NOT NULL,  -- task 0: the operator brought it back
  at REAL NOT NULL, said_at REAL,  -- when a brief carried it; when its session spoke of what helped
  verdict TEXT,                    -- helped | wrong | settled (called wrong, and the operator confirmed it) | checked (opq_vet.recheck_old: no use of it)
  why TEXT, PRIMARY KEY (fact_id, task_id))"""
_SHOWN = re.compile(r"\(fact (\d+), ")


def ensure(con):
    con.execute(SCHEMA)
    if not opq.kv_get(con, "kb_used_since"):
        opq.kv_set(con, "kb_used_since", opq.now())


def carried(con, tid, block: str) -> list[int]:
    """Note the facts a brief shows."""
    ids = [int(_SHOWN.findall(ln)[-1]) for ln in block.splitlines() if ln.startswith("  - ") and _SHOWN.search(ln)]
    for i in ids:
        con.execute("INSERT OR IGNORE INTO kb_used(fact_id, task_id, at) VALUES (?,?,?)", (i, tid, opq.now()))
    return ids


def parse(con, helped, wrong) -> tuple[list[int], dict]:
    """--helped and --wrong as typed: ([12, 40], {17: "why"}). ValueError says what is off, before anything is saved."""
    good = [w for x in helped or [] for w in re.split(r"[,\s]+", x) if w and w.lower() != "none"]
    if any(not re.fullmatch(r"#?\d+", w) for w in good):
        raise ValueError('--helped is fact numbers (--helped 12,40) or none')
    bad = {}
    for x in wrong or []:
        m = re.match(r"\s*#?(\d+)\s*[:,]?\s+(\S.*)$", x, re.S)
        if not m:
            raise ValueError('--wrong is one fact\'s number and what is wrong with it: --wrong "17: it moved to the loft"')
        bad[int(m[1])] = " ".join(m[2].split())[:WHY_MAX]
    ids = [int(w.lstrip("#")) for w in good]
    if set(ids) & set(bad):
        raise ValueError("a fact is either of help or wrong")
    for i in [*ids, *bad]:
        if not con.execute("SELECT 1 FROM kb_facts WHERE id=?", (i,)).fetchone():
            raise ValueError(f"there is no fact {i} (the numbers are in the brief: \"fact 12\")")
    return ids, bad


def said(con, tid, helped: list[int], wrong: dict):
    """What the session says of the facts it had (or looked up itself)."""
    import opq_kb
    import opq_replace
    ts = opq.now()
    con.execute("UPDATE kb_used SET said_at=? WHERE task_id=?", (ts, tid))
    for i in [*helped, *wrong]:
        why = opq_replace._clean(wrong.get(i, ""))
        con.execute("INSERT INTO kb_used(fact_id, task_id, at, said_at, verdict, why) VALUES (?,?,?,?,?,?) ON CONFLICT(fact_id, task_id) DO UPDATE SET "
                    "verdict=excluded.verdict, why=excluded.why", (i, tid, ts, ts, "wrong" if i in wrong else "helped", why or None))
        f = opq_kb._fact(con, i)
        if i in wrong and opq_replace._theirs(f) and not f["forgotten"]:
            opq.front_add(con, f"#{tid} says one of the operator's own saved facts is wrong. Theirs, fact {i} ({f['page_name']}): {f['text']} · What #{tid} found: "
                               f"{why or 'no reason given'}. Ask them which holds, in one short plain question (no fact numbers); then q kb confirm {i}, or q kb "
                               f"forget {i} and q kb note the right one with their words", task_id=tid, source="kb", kind="kb-wrong", ref=str(i))


def marks(con, ids) -> dict:
    """{fact: ["#12 says this is wrong: …"]} for facts called wrong and not settled since."""
    ids, out = [int(i) for i in ids], {}
    if ids:
        for r in con.execute(f"SELECT * FROM kb_used WHERE verdict='wrong' AND fact_id IN ({','.join('?' * len(ids))}) ORDER BY said_at DESC", ids):
            out.setdefault(r["fact_id"], []).append(f"#{r['task_id']} says this is wrong" + (f": {r['why']}" if r["why"] else ""))
    return out


def settled(con, fid: int, action: str):
    """After confirm, forget or unforget on a fact."""
    con.execute("UPDATE kb_used SET verdict='settled' WHERE fact_id=? AND verdict='wrong'", (fid,))
    con.execute("UPDATE messages SET delivered_at=?, via='not said: settled already' WHERE kind='kb-wrong' AND ref=? AND delivered_at IS NULL", (opq.now(), str(fid)))
    if action == "unforget":
        con.execute("INSERT OR REPLACE INTO kb_used(fact_id, task_id, at, verdict) VALUES (?,0,?,'helped')", (fid, opq.now()))


def deleted(con, fid: int):
    con.execute("DELETE FROM kb_used WHERE fact_id=?", (fid,))


def wrong(con) -> list[dict]:
    return [dict(r) for r in con.execute("SELECT DISTINCT f.id, f.text, p.name AS page FROM kb_used u JOIN kb_facts f ON f.id=u.fact_id JOIN kb_pages p ON "
                                         "p.id=f.page_id WHERE u.verdict='wrong' AND f.forgotten=0 AND p.archived=0 ORDER BY f.id")]


def idle(con, ts: float | None = None) -> list[dict]:
    """Facts no work has used, oldest first; none before a month of use is on record."""
    import opq_replace
    ts = ts or opq.now()
    if ts - float(opq.kv_get(con, "kb_used_since") or ts) < MONTH:
        return []
    rows = con.execute(
        "SELECT f.*, p.name AS page, count(u.fact_id) AS carried, sum(u.said_at IS NOT NULL) AS spoken, sum(u.verdict='helped') AS helped "
        "FROM kb_facts f JOIN kb_pages p ON p.id=f.page_id LEFT JOIN kb_used u ON u.fact_id=f.id AND u.verdict IS NOT 'checked' "
        "WHERE f.forgotten=0 AND f.held IS NULL AND f.at<? AND p.archived=0 AND p.kind IN ('person','project') GROUP BY f.id ORDER BY f.at", (ts - MONTH,))
    return [f for f in map(dict, rows) if not opq_replace._theirs(f) and not f["helped"] and (not f["carried"] or (f["spoken"] or 0) >= SPOKEN)]


def archive(con, ids) -> list[dict]:
    import opq_kb
    fs = [opq_kb._fact(con, i) for i in ids]
    for f in fs:
        if f["forgotten"]:
            raise ValueError(f"fact {f['id']} is hidden already")
        if f["held"]:
            raise ValueError(f"fact {f['id']} still waits for #{f['held']} to be approved")
    for f in fs:
        con.execute("UPDATE kb_facts SET forgotten=? WHERE id=?", (ARCHIVED, f["id"]))
    if fs:
        opq.event(con, None, "kb", f"archived {len(fs)} fact(s): {', '.join(str(f['id']) for f in fs)[:300]}")
    return fs


def weekly(con, ts: float | None = None) -> str | None:
    """The operator's one line from the weekly tidy, or None: put on the "for you" list unless the last one still waits."""
    ts = ts or opq.now()
    bad, old = wrong(con), idle(con, ts)
    if old and ts - float(opq.kv_get(con, "kb_idle_told") or 0) < IDLE_EVERY - 86400:
        old = []
    bits = []
    if bad:
        bits.append(f"{len(bad)} saved fact(s) that work found wrong ({', '.join(str(f['id']) for f in bad[:8])}): forget them? (yes: q kb forget <n>…; still right: q kb confirm <n>)")
    if old:
        bits.append(f"{len(old)} fact(s) no work has used in a month or more: archive them? Nothing is deleted (yes: q kb archive idle; to look first: q kb idle)")
    if not bits or con.execute("SELECT 1 FROM messages WHERE kind='kb-weekly' AND delivered_at IS NULL").fetchone():
        return None
    if old:
        opq.kv_set(con, "kb_idle_told", ts)
    line = "Memory, the weekly look: " + " · ".join(bits)
    opq.front_add(con, line, source="kb", kind="kb-weekly")
    return line
