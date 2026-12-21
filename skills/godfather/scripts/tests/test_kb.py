#!/usr/bin/env python3
"""#69 Phase 1: Varys's knowledge base (KB) of people, projects and decisions, in queue.db (option C: the queue is
the one truth, Varys's memory folder is read one way as an inbox). `q kb` reads and writes it with guards (no
secrets, a fact is at most 280 characters, no phone numbers or emails unless asked); the tick links tasks to pages by
alias, logs the operator's decisions from their events and imports the memory folder; the snapshot carries a KNOWLEDGE
digest (at most 30 lines) and every brief the pages its task mentions (at most 25 lines). Every name here is made up.
Against a throwaway queue. Run: tests/sandbox.sh python3 tests/test_kb.py"""
import os as _o, pwd as _pw, sys as _s  # #430 home guard: tests write fake logins under HOME, so never a real one
_h, _sb = _o.path.realpath(_o.environ.get("HOME") or "/nonexistent"), _o.path.realpath(_o.environ.get("SANDBOX") or "/nonexistent")
if not _o.environ.get("SANDBOX") or not (_h + "/").startswith(_sb + "/") or _h == _o.path.realpath(_pw.getpwuid(_o.getuid()).pw_dir):
    raise SystemExit("REFUSING to run %s: it writes fake logins under HOME (%s). Run it in a sandbox: tests/sandbox.sh python3 %s (or tests/run-unit.sh <name>)" % (_s.argv[0], _h, _s.argv[0]))
import hashlib
import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
import time
from importlib.machinery import SourceFileLoader
from pathlib import Path

T = Path(tempfile.mkdtemp())
HOME = T / "home"
(HOME / ".claude").mkdir(parents=True)
os.environ.update(HOME=str(HOME), OPQ_DB=f"{T}/q.db", OPQ_STATE=f"{T}/state", OPQ_CONFIG=f"{T}/config", OPQ_DATA=str(T / "data"),
                  OPQ_NO_KICK="1")
for k in ("OPQ_ROLE", "OPQ_TASK", "OPQ_SESSION", "OPQ_UNATTENDED"):
    os.environ.pop(k, None)
FAKE = T / "fake-claude"  # the weekly tidy's small model: says two facts disagree
FAKE.write_text("#!/bin/sh\necho 'Sana Ilyas: [3] vs [4], one says she is the contact, the other that she left'\n")
FAKE.chmod(0o755)
Path(f"{T}/config").write_text(f"ACCOUNTS=main={HOME}/.claude\nGODFATHER_ACCOUNT=main\nPRESET=engineer\nCLAUDE_BIN={FAKE}\n")
HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
sys.argv = ["q-dispatch"]
import opq  # noqa: E402

fails = 0


def check(name, ok, got=None):
    global fails
    if not ok:
        fails += 1
        print(f"FAIL {name}" + (f": got {got!r}" if got is not None else ""))


def q(*args, env=None):
    e = {**os.environ, **(env or {})}
    for k, v in (env or {}).items():
        if v is None:
            e.pop(k, None)
    return subprocess.run([sys.executable, str(HERE / "q"), *args], capture_output=True, text=True, env=e)


GF = {"OPQ_ROLE": "godfather"}
W5 = {"OPQ_ROLE": "worker", "OPQ_TASK": "5"}

# ── the migration: an older queue gets the tables ─────────────────────────────────────────────
Path(T / "data").mkdir()
old = sqlite3.connect(f"{T}/q.db")
old.executescript(opq.SCHEMA)
NOW = time.time()


def task(con, tid, title, body="", status="inbox", **kw):
    cols = {"id": tid, "title": title, "body": body, "status": status, "created_at": kw.pop("created_at", NOW - 3600),
            "updated_at": kw.pop("updated_at", NOW - 3600), **kw}
    con.execute(f"INSERT INTO tasks({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", tuple(cols.values()))


task(old, 1, "Old work from before the KB", "nothing about anyone", status="done")
old.commit()
old.close()
con = opq.db()
tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
check("the migration makes kb_pages, kb_facts, kb_links", {"kb_pages", "kb_facts", "kb_links"} <= tables, tables)
import opq_kb  # noqa: E402

# ── pages and facts, through q kb ─────────────────────────────────────────────────────────────
r = q("kb", "add", "person", "Sana Ilyas", "--alias", "Sana", "--about", "Point of contact, North Valley · Hillside Trust", env=GF)
check("q kb add person", r.returncode == 0, r.stderr)
r = q("kb", "add", "project", "North Valley rollout", "--alias", "North Valley", "--alias", "NV", "--about", "The region on the partner's number", env=GF)
check("q kb add project with two aliases", r.returncode == 0, r.stderr)
r = q("kb", "add", "person", "Jo", "--alias", "Jo", env=GF)
check("an alias under 3 characters is refused", r.returncode != 0 and "3" in (r.stderr + r.stdout), r.stderr)
r = q("kb", "note", "sana", "Point of contact for the region since 29 Oct; takes over from the earlier coordinator.",
      "--source", str(T / "work/41/HANDOFF.md"), env={"OPQ_ROLE": "planner", "OPQ_TASK": "41"})
check("a planner notes a fact with a work-folder source", r.returncode == 0, r.stderr)
r = q("kb", "Sana Ilyas")
check("q kb <name> shows the page", r.returncode == 0 and "Sana Ilyas" in r.stdout and "person" in r.stdout, r.stdout + r.stderr)
check("… with the fact and its source", "Point of contact for the region" in r.stdout and "HANDOFF.md" in r.stdout, r.stdout)
check("… and who said it", "planner #41" in r.stdout, r.stdout)
r = q("kb", "sana")
check("q kb <alias>, any case for a long alias", r.returncode == 0 and "Sana Ilyas" in r.stdout, r.stdout + r.stderr)
r = q("kb", "note", "Sana", "The operator wants her told once the prod check is green", "--said",
      "once done, we figure out how to inform her", "--source", "chat", env=GF)
check("Varys notes the operator's words", r.returncode == 0, r.stderr)
f = con.execute("SELECT * FROM kb_facts WHERE said IS NOT NULL").fetchone()
check("… said is kept apart from the fact", f and f["said"] == "once done, we figure out how to inform her" and f["actor"] == "godfather", f and dict(f))
check("… from chat: not confirmed", f and f["confirmed"] == 0 and f["source_kind"] == "chat", f and dict(f))

# the actor and the task come from the environment, like events
task(con, 5, "Draft the switch-date message for the NV contact", "Tell the region the switch date", status="running")
r = q("kb", "note", "North Valley", "Three gaps block go-live: sign-up, billing, reports.", env=W5)
check("a worker notes a fact without --source", r.returncode == 0, r.stderr)
f = con.execute("SELECT * FROM kb_facts WHERE text LIKE 'Three gaps%'").fetchone()
check("… actor worker#5, source its task", f and f["actor"] == "worker#5" and f["source_kind"] == "task" and f["task_id"] == 5, f and dict(f))
link = con.execute("SELECT * FROM kb_links l JOIN kb_pages p ON p.id=l.page_id WHERE l.task_id=5 AND p.slug='north-valley-rollout'").fetchone()
check("… and links the page to #5", bool(link))
r = q("kb", "now", "NV", "3 gaps block go-live; 2 running", env=W5)
check("q kb now on a short alias (exact case)", r.returncode == 0, r.stderr)
p = con.execute("SELECT * FROM kb_pages WHERE slug='north-valley-rollout'").fetchone()
check("… sets the page's now line", p["now_line"] == "3 gaps block go-live; 2 running" and p["now_by"] == "worker#5", dict(p))
r = q("kb", "nv")
check("typed by a person, any case finds a short alias (the tick's links stay case-sensitive)", r.stdout.startswith("North Valley rollout"), r.stdout)
r = q("kb", "add", "project", "Hilltop schools", "--alias", "ht", env=GF)
check("a 2-letter alias must be capitals (an acronym)", r.returncode != 0, r.stdout)

# ── the guards ────────────────────────────────────────────────────────────────────────────────
BAD = {"a Slack token": "token " + "xo" + "xb-123456789012-1234567890123-abcdefghijklmnop",
       "an API key": "the key is " + "sk-" + "ant-api03-abcdefghijklmnopqrstuvwxyz0123",
       "a JWT": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PlFUP0THsR8U",
       "password=": "db login: password=hunter2hunter2",
       "a long hex string": "secret 9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08",
       "a long base64 string": "cert QUJDREVGR0hJSktMTU5PUFFSU1RVVldYWVphYmNkZWZnaGlqa2xtbm9wcXJzdHV2d3h5eg==",
       "an AWS key": "AKIAIOSFODNN7EXAMPLE is the key", "a GitHub token": "gh" + "p_abcdefghijklmnopqrstuvwxyz0123456789"}
for what, text in BAD.items():
    r = q("kb", "note", "sana", text, env=GF)
    check(f"{what} is refused", r.returncode != 0 and "credential" in (r.stderr + r.stdout).lower(), (r.returncode, r.stderr))
r = q("kb", "note", "sana", "fine", "--source", "https://example.org/x?token=abcdef123456", env=GF)
check("a credential in the source is refused too", r.returncode != 0, r.stderr)
r = q("kb", "note", "sana", "x" * 281, env=GF)
check("a fact over 280 characters is refused", r.returncode != 0 and "280" in (r.stderr + r.stdout), r.stderr)
r = q("kb", "note", "sana", "y" * 280, env=GF)
check("280 characters is fine", r.returncode == 0, r.stderr)
r = q("kb", "note", "sana", "Her email is sana.ilyas@example.org", env=GF)
check("an email is refused", r.returncode != 0 and "contact" in (r.stderr + r.stdout).lower(), r.stderr)
r = q("kb", "note", "sana", "Her number is +92 300 " + "1234567", env=GF)
check("a full phone number is refused", r.returncode != 0 and "contact" in (r.stderr + r.stdout).lower(), r.stderr)
r = q("kb", "note", "sana", "Her email is sana.ilyas@example.org", "--allow-contact", env=GF)
check("… unless --allow-contact", r.returncode == 0, r.stderr)
OK = ["The plan is in https://docs.google.com/document/d/1AbCdEfGhIjKlMnOpQrStUvWxYz0123456789abcdEF/edit",
      "Thread: https://example.slack.com/archives/C0123ABCD/p1699999999000123", "Slack ID " + "U0" + "ABCDEF12 · DM linked",
      "Live since 2 Nov 2026, 141 people, 15 schools; ticket 2026-11-09", "Commit 747cffc on main, version 0.3.0"]
for text in OK:
    r = q("kb", "note", "nv", text, env=GF) if False else q("kb", "note", "North Valley", text, env=GF)
    check(f"not refused: {text[:40]}", r.returncode == 0, r.stderr)
check("guards: the function too", opq_kb.credential_in("xo" + "xp-1234567890-abcdefghij") and not opq_kb.credential_in("Point of contact"))

# ── forget, confirm, who may ──────────────────────────────────────────────────────────────────
fid = con.execute("SELECT id FROM kb_facts WHERE text LIKE 'The operator wants her told%'").fetchone()[0]
r = q("kb", "forget", str(fid), env=W5)
check("a worker can't forget a fact", r.returncode != 0, r.stdout)
r = q("kb", "confirm", str(fid), env=GF)
check("Varys confirms on the operator's word", r.returncode == 0 and con.execute("SELECT confirmed FROM kb_facts WHERE id=?", (fid,)).fetchone()[0] == 1, r.stderr)
yid = con.execute("SELECT id FROM kb_facts WHERE text=?", ("y" * 280,)).fetchone()[0]
r = q("kb", "forget", str(yid), env=GF)
check("forget", r.returncode == 0 and con.execute("SELECT forgotten FROM kb_facts WHERE id=?", (yid,)).fetchone()[0] == 1, r.stderr)
r = q("kb", "sana")
check("a forgotten fact isn't shown", "y" * 50 not in r.stdout and "1 forgotten" in r.stdout, r.stdout)
check("… nor kept in the event log's words", not con.execute("SELECT 1 FROM events WHERE text LIKE '%yyyyyyyyyy%'").fetchone())

# ── the tick: links by alias, word-bounded, short aliases case-sensitive ──────────────────────
task(con, 10, "North Valley: finalize the region", "Move the region's people to the partner's number. The contact is Sana.", status="running")
task(con, 11, "Envy of the nv team", "Sanaullah's spreadsheet; nothing else", status="inbox")
task(con, 12, "Billing app tweaks", "No names here", status="ready", report="Spoke to Sana about NV.")
task(con, 13, "Plan only", "", status="plan_ready", plan_summary="Touches the North Valley rollout")
task(con, 14, "Brief only", "", status="ready", brief="The operator approved this plan with this note: NV first.\nDo the NV work.")
out = opq_kb.tick(con)
links = {(r[0], r[1]) for r in con.execute("SELECT p.slug, l.task_id FROM kb_links l JOIN kb_pages p ON p.id=l.page_id WHERE l.removed=0")}
check("title + body link #10 to both pages", {("north-valley-rollout", 10), ("sana-ilyas", 10)} <= links, links)
check("'nv' and 'Envy' aren't NV; 'Sanaullah' isn't Sana", not any(t == 11 for _, t in links), links)
check("the report links #12", {("north-valley-rollout", 12), ("sana-ilyas", 12)} <= links, links)
check("the plan summary links #13", ("north-valley-rollout", 13) in links, links)
check("the brief links #14, not by its approval line alone", ("north-valley-rollout", 14) in links, links)
how = con.execute("SELECT how FROM kb_links l JOIN kb_pages p ON p.id=l.page_id WHERE p.slug='sana-ilyas' AND l.task_id=10").fetchone()[0]
check("a link says how it was made", how.startswith("alias"), how)
r = q("kb", "unlink", "sana", "12", env=GF)
check("q kb unlink", r.returncode == 0, r.stderr)
opq_kb.tick(con)
check("an unlinked task stays unlinked after a tick", not con.execute("SELECT 1 FROM kb_links l JOIN kb_pages p ON p.id=l.page_id "
                                                                      "WHERE p.slug='sana-ilyas' AND l.task_id=12 AND l.removed=0").fetchone())
con.execute("UPDATE tasks SET title='Envy and NV', updated_at=? WHERE id=11", (time.time() + 5,))
opq_kb.tick(con)
check("a task that changes is linked on the next tick", con.execute("SELECT 1 FROM kb_links l JOIN kb_pages p ON p.id=l.page_id "
                                                                    "WHERE p.slug='north-valley-rollout' AND l.task_id=11").fetchone() is not None)

# ── decisions from the operator's events ──────────────────────────────────────────────────────
opq.event(con, 10, "approved-plan", "Operator 9 Nov ~12:40: 'Lets continue?' after my recommendation. Option A, behind an off switch.", "godfather")
opq.event(con, 13, "revise", "The operator, 9 Nov ~13:15: \"it needs to be cleared, but later. Keep this structure for now\"", "godfather")
opq.event(con, 12, "approved", "3 step(s)", "operator")
opq.event(con, 12, "dropped", "not needed any more", "operator")
opq.event(con, 11, "declined-plan", "", "operator")
opq.event(con, 14, "step", "Wrote the thing", "worker#14")
task(con, 20, "Board the region's books", "The operator, 2 Nov ~10:00: 'the author's sheet is the source of truth for the books.' Context: …", status="done")
opq_kb.tick(con)
dec = {r["source_ref"]: dict(r) for r in con.execute("SELECT * FROM kb_pages WHERE kind='decision'")}
said = {r["text"]: r["said"] for r in con.execute("SELECT f.text, f.said FROM kb_facts f JOIN kb_pages p ON p.id=f.page_id WHERE p.kind='decision'")}
check("an approval with words is a decision", any("Lets continue?" == s for s in said.values()), said)
check("… a revise's quoted words are its said", any(s and s.startswith("it needs to be cleared") for s in said.values()), said)
check("a drop reason is a decision", any("not needed any more" in t for t in said), said)
check("'3 step(s)' and an empty decline are not", not any("3 step(s)" in t for t in said) and len([d for d in dec.values() if "declined" in (d["name"] or "").lower()]) == 0, said)
check("a worker's step is not a decision", not any("Wrote the thing" in t for t in said))
check("a quoted ask in a task body is one", any(s and s.startswith("the author's sheet is the source of truth") for s in said.values()), said)
d10 = [d for d in dec.values() if "#10" in d["name"]]
check("a decision is named for its task", d10 and "North Valley: finalize the region" in d10[0]["name"], d10)
check("… and linked to it", d10 and con.execute("SELECT 1 FROM kb_links WHERE page_id=? AND task_id=10", (d10[0]["id"],)).fetchone() is not None)
n = con.execute("SELECT count(*) FROM kb_pages WHERE kind='decision'").fetchone()[0]
opq_kb.tick(con)
check("decisions are logged once", con.execute("SELECT count(*) FROM kb_pages WHERE kind='decision'").fetchone()[0] == n)
opq.event(con, 10, "approved", "Operator 9 Nov: 'Make my account 3001234567 a teacher', the two writes", "godfather")
opq_kb.tick(con)
ph = con.execute("SELECT f.text, f.said FROM kb_facts f JOIN kb_pages p ON p.id=f.page_id WHERE p.kind='decision' AND f.text LIKE '%teacher%'").fetchone()
check("a phone number in a decision is withheld, not stored", ph and "3001234567" not in (ph[0] + (ph[1] or "")), ph and tuple(ph))
r = q("kb", "decisions")
check("q kb decisions lists them", r.returncode == 0 and "Lets continue?" in r.stdout, r.stdout + r.stderr)
r = q("kb", "add", "decision", "Old number: point people to the new one", "--about", "Option A, behind an off switch", "--said", "Lets continue?",
      "--task", "10", env=GF)
check("Varys records a decision by hand", r.returncode == 0, r.stderr)

# ── the memory folder: imported one way ───────────────────────────────────────────────────────
mem = opq_kb.memory_dir()
check("the memory folder is Varys's own project folder", str(mem).startswith(str(HOME / ".claude/projects/")) and mem.name == "memory", mem)
mem.mkdir(parents=True, exist_ok=True)
(mem / "MEMORY.md").write_text("- [North Valley contact](nv-contact.md) — who to ask\n")
note = mem / "nv-contact.md"
note.write_text("---\nname: nv-contact\ndescription: Who the North Valley contact is\nmetadata:\n  type: reference\n---\n\n"
                "Sana is the North Valley point of contact since 29 Oct (HANDOFF.md).\n\n- Prefers one message with the date.\n"
                "- api token: " + "xo" + "xb-123456789012-1234567890123-abcdefghijklmnop\n\nRelated: [[nv-switch]]\n")
newp = mem / "omar-farooq.md"
newp.write_text("---\nname: omar-farooq\ndescription: Omar Farooq, billing product owner; tests on sandbox\nkb: person\n---\n\n"
                "Omar Farooq owns the billing product. Ask him before changing billing screens.\n")
before = {p.name: (p.stat().st_mtime, hashlib.sha256(p.read_bytes()).hexdigest()) for p in mem.iterdir()}
out = opq_kb.tick(con)
after = {p.name: (p.stat().st_mtime, hashlib.sha256(p.read_bytes()).hexdigest()) for p in mem.iterdir()}
check("the memory folder is unchanged on disk after a tick", before == after, (before, after))
facts = [r["text"] for r in con.execute("SELECT f.text FROM kb_facts f JOIN kb_pages p ON p.id=f.page_id WHERE p.slug='sana-ilyas'")]
check("a memory file about a known page lands on it", any("point of contact since 29 Oct" in t for t in facts), facts)
check("… its bullets are facts", "Prefers one message with the date." in facts, facts)
check("… a credential line is dropped", not any("xoxb" in t for t in facts), facts)
check("… the Related line too", not any("[[" in t for t in facts), facts)
src = con.execute("SELECT source_kind, source_ref, actor FROM kb_facts WHERE text='Prefers one message with the date.'").fetchone()
check("… from the memory file", src and src[0] == "memory" and src[1].endswith("nv-contact.md") and src[2] == "godfather", src and tuple(src))
op = con.execute("SELECT * FROM kb_pages WHERE kind='person' AND name='Omar Farooq'").fetchone()
check("a memory file with kb: person makes a person page, named from its description", op is not None,
      [tuple(r) for r in con.execute("SELECT kind, name FROM kb_pages WHERE kind!='decision'")])
check("MEMORY.md is the index, not a page", not con.execute("SELECT 1 FROM kb_facts WHERE source_ref LIKE '%MEMORY.md'").fetchone())
nf = con.execute("SELECT count(*) FROM kb_facts").fetchone()[0]
opq_kb.tick(con)
check("an unchanged file isn't imported twice", con.execute("SELECT count(*) FROM kb_facts").fetchone()[0] == nf)
time.sleep(0.01)
note.write_text(note.read_text().replace("- Prefers one message with the date.\n", "- Prefers one message with the date and what changes.\n"))
os.utime(note, (time.time() + 2, time.time() + 2))
opq_kb.tick(con)
facts = [r["text"] for r in con.execute("SELECT f.text FROM kb_facts f JOIN kb_pages p ON p.id=f.page_id WHERE p.slug='sana-ilyas' AND f.forgotten=0")]
check("an edited file replaces its facts", "Prefers one message with the date and what changes." in facts and "Prefers one message with the date." not in facts, facts)
newp.unlink()
opq_kb.tick(con)
check("a deleted file leaves its page", con.execute("SELECT 1 FROM kb_pages WHERE name='Omar Farooq' AND archived=0").fetchone() is not None)
r = q("kb", "Omar Farooq")
check("q kb finds the imported page", r.returncode == 0 and "Ask him before changing billing screens" in r.stdout, r.stdout + r.stderr)

# ── search, lists ─────────────────────────────────────────────────────────────────────────────
r = q("kb", "search", "prod", "check")
check("q kb search over facts", r.returncode == 0 and "Sana Ilyas" in r.stdout, r.stdout + r.stderr)
r = q("kb", "people")
check("q kb people", r.returncode == 0 and "Sana Ilyas" in r.stdout and "Omar Farooq" in r.stdout and "North Valley rollout" not in r.stdout, r.stdout)
r = q("kb", "projects")
check("q kb projects", r.returncode == 0 and "North Valley rollout" in r.stdout and "3 gaps block" in r.stdout, r.stdout)
r = q("kb")
check("q kb alone: counts and how to use it", r.returncode == 0 and "people" in r.stdout and "q kb search" in r.stdout, r.stdout)

# ── the snapshot: KNOWLEDGE, at most 30 lines ─────────────────────────────────────────────────
for i in range(40):
    opq_kb.add_page(con, "person", f"Person Number{i:02d}", about=f"made-up person {i}", who="godfather")
    opq_kb.add_page(con, "decision", f"Decision number {i}", about=f"why {i}", said=f"go with {i}", who="godfather")
old_fact = opq_kb.note(con, "Omar Farooq", "Was on leave in early October", who="godfather", source="chat")
con.execute("UPDATE kb_facts SET at=? WHERE id=?", (NOW - 40 * 86400, old_fact["id"]))
snap = opq.snapshot(con)
k = snap.split("\nKNOWLEDGE", 1)
check("the snapshot has a KNOWLEDGE section", len(k) == 2, snap[-800:])
sect = ("KNOWLEDGE" + k[1]).split("\n\n", 1)[0].splitlines() if len(k) == 2 else []
check("… at most 30 lines", 0 < len(sect) <= 30, len(sect))
check("… people ranked by recent links first", any("Sana Ilyas" in ln for ln in sect[:4]), sect[:6])
check("… a project with live tasks", any("North Valley rollout" in ln for ln in sect), sect)
check("… the last decisions", any("Decision number 39" in ln for ln in sect), sect)
check("… stale facts to confirm or forget", any("stale" in ln and "Was on leave" in ln for ln in sect), sect)
check("… a forgotten fact never", not any("y" * 30 in ln for ln in sect))
check("… '+N more' when there are more", any("more" in ln and "q kb people" in ln for ln in sect), sect)

# ── the brief: the pages its task mentions, at most 25 lines ──────────────────────────────────
qd = SourceFileLoader("qdispatch", str(HERE / "q-dispatch")).load_module()
t = opq.get_task(con, 10)
brief = qd.fill("planner-brief.md", t, con)
check("a planner's brief for a task naming the region shows the contact", "WHAT GODFATHER KNOWS" in brief and "Sana Ilyas" in brief, brief[:2000])
check("… the fact from the hand-off, with its source", "Point of contact for the region since 29 Oct" in brief and "HANDOFF.md" in brief, brief)
check("… 'check before relying on it' and 'add what you learn'", "check before relying" in brief and "q kb note" in brief, brief)
block = brief.split("WHAT GODFATHER KNOWS", 1)[1].split("\n\n", 1)[0] if "WHAT GODFATHER KNOWS" in brief else ""
check("… at most 25 lines", 0 < len(("WHAT GODFATHER KNOWS" + block).splitlines()) <= 25, len(block.splitlines()))
check("… no @@KB@@ left", "@@KB@@" not in brief)
check("… a forgotten fact never", "y" * 30 not in brief)
wb = qd.fill("worker-brief.md", opq.get_task(con, 14), con)
check("a worker's brief carries it too", "WHAT GODFATHER KNOWS" in wb and "North Valley rollout" in wb, wb[:1500])
check("the worker brief asks for facts before q done and q kb now", "q kb note" in wb and "q kb now" in wb, wb)
pb = qd.fill("planner-brief.md", t, con)
check("the planner brief asks for facts before q plan", "q kb note" in pb and re.search(r"q kb note.*q plan|before .*q plan", pb, re.S), pb[-1500:])
task(con, 30, "Nothing known", "a task with no names in it", status="inbox")
nb = qd.fill("planner-brief.md", opq.get_task(con, 30), con)
check("a task naming nothing gets no block", "WHAT GODFATHER KNOWS" not in nb and "@@KB@@" not in nb, nb[:600])
task(con, 31, "Brand new: NV follow-up", "", status="inbox")
nb = qd.fill("planner-brief.md", opq.get_task(con, 31), con)
check("a task not yet linked by a tick is linked when its brief is made", "North Valley rollout" in nb, nb[:600])
many = opq.get_task(con, 10)
for i in range(30):
    opq_kb.note(con, "Sana Ilyas", f"Extra fact {i} about the contact", who="godfather", source="task:10")
brief = qd.fill("worker-brief.md", many, con)
block = brief.split("WHAT GODFATHER KNOWS", 1)[1].split("\n\n", 1)[0]
check("a long page still fits 25 lines", len(("WHAT GODFATHER KNOWS" + block).splitlines()) <= 25, len(block.splitlines()))

# ── merge, export, import, tidy ───────────────────────────────────────────────────────────────
opq_kb.add_page(con, "person", "S. Ilyas", about="the contact", who="godfather")
opq_kb.note(con, "S. Ilyas", "Back from leave on 12 Nov", who="godfather", source="chat")
r = q("kb", "tidy")
check("q kb tidy lists likely duplicates and stale facts", r.returncode == 0 and "S. Ilyas" in r.stdout and "stale" in r.stdout.lower(), r.stdout + r.stderr)
r = q("kb", "forget", "1", env={"OPQ_ROLE": "backoffice"})
check("the back office (#62) can't forget a fact", r.returncode != 0, r.stdout)
r = q("kb", "tidy", "--check", env=GF)
check("the weekly check leaves one item for the back office (#62)", r.returncode == 0 and con.execute(
    "SELECT 1 FROM messages WHERE source='kb tidy' AND audience='back' AND kind='kb-tidy' AND text LIKE '%S. Ilyas%'").fetchone() is not None,
    r.stdout + r.stderr)
check("… with what the small model says may contradict", con.execute(
    "SELECT 1 FROM messages WHERE source='kb tidy' AND text LIKE '%may contradict: Sana Ilyas: [3] vs [4]%'").fetchone() is not None,
    [m[0] for m in con.execute("SELECT text FROM messages")])
r = q("kb", "merge", "S. Ilyas", "Sana Ilyas", env={"OPQ_ROLE": "backoffice"})
check("q kb merge (the back office may: the weekly tidy)", r.returncode == 0, r.stderr)
check("… moves the facts", con.execute("SELECT 1 FROM kb_facts f JOIN kb_pages p ON p.id=f.page_id WHERE p.slug='sana-ilyas' AND f.text='Back from leave on 12 Nov'").fetchone() is not None)
check("… the old name becomes an alias", "S. Ilyas" in json.loads(con.execute("SELECT aliases FROM kb_pages WHERE slug='sana-ilyas'").fetchone()[0]))
r = q("kb", "S. Ilyas")
check("… and finds the merged page", r.returncode == 0 and r.stdout.startswith("Sana Ilyas"), r.stdout)
exp = T / "export"
r = q("kb", "export", str(exp))
check("q kb export writes Markdown", r.returncode == 0 and (exp / "sana-ilyas.md").is_file() and (exp / "index.md").is_file(), r.stderr)
check("… with the facts", "Point of contact for the region" in (exp / "sana-ilyas.md").read_text())
r = q("kb", "export", str(mem), env=GF)
check("exporting into the memory folder is refused (it would import itself)", r.returncode != 0, r.stdout)
nf = con.execute("SELECT count(*) FROM kb_facts").fetchone()[0]
r = q("kb", "import", str(exp), env=GF)
check("importing an export adds nothing", r.returncode == 0 and con.execute("SELECT count(*) FROM kb_facts").fetchone()[0] == nf, r.stdout + r.stderr)
other = T / "notes"
other.mkdir()
(other / "teacher-portal.md").write_text("---\nname: teacher-portal\ndescription: Teacher portal\nkb: project\naliases: portal\n---\nPrincipal view is on staging.\n")
r = q("kb", "import", str(other), env=GF)
check("q kb import <dir>", r.returncode == 0 and con.execute("SELECT 1 FROM kb_pages WHERE kind='project' AND name='Teacher portal'").fetchone() is not None, r.stdout + r.stderr)

# ── the task window and the dashboard's lists ─────────────────────────────────────────────────
tk = opq_kb.task_kb(con, 10)
check("a task's who and what", {p["name"] for p in tk["pages"]} >= {"Sana Ilyas", "North Valley rollout"} and tk["decisions"] >= 1, tk)
lv = opq_kb.lists(con)
check("the lists count each kind", lv["counts"]["person"] >= 42 and lv["counts"]["project"] >= 2 and lv["counts"]["decision"] >= 40, lv["counts"])
pv = opq_kb.page_view(con, "sana-ilyas")
check("a page view: facts newest first, its tasks, related pages", pv and pv["facts"][0]["at"] >= pv["facts"][-1]["at"] and any(x["id"] == 10 for x in pv["tasks"])
      and any(x["slug"] == "north-valley-rollout" for x in pv["related"]), pv and {k: v for k, v in pv.items() if k != "facts"})
check("… a forgotten fact isn't in it", not any(f["text"] == "y" * 280 for f in pv["facts"]) and pv["forgotten"] >= 1)
check("… the decisions of its tasks", any("#10" in d["name"] for d in pv["decisions"]), pv["decisions"][:3])
check("… each the operator's, recorded by Varys", all(d["by"] == "the operator" for d in pv["decisions"])
      and any(d["recorded"] == "Varys" for d in pv["decisions"]), pv["decisions"][:2])

# ── the weekly tidy is scheduled once ─────────────────────────────────────────────────────────
s = [dict(r) for r in con.execute("SELECT * FROM schedules WHERE what LIKE '%knowledge base%'")]
check("the tick schedules a weekly tidy once", len(s) == 1 and s[0]["every_min"] == 7 * 24 * 60 and "kb tidy" in s[0]["action"], s)

print(f"test_kb: {'ok' if not fails else f'{fails} failed'}")
sys.exit(1 if fails else 0)
