#!/usr/bin/env python3
"""recall_replay — does a task's brief carry the saved facts the task needed? Replays past tasks against today's code.

  tools/recall_replay.py freeze <dir>            copy the live queue into <dir>/queue.db (read-only on the live one)
  tools/recall_replay.py order <dir> [--seed N]  the finished tasks in a fixed random order, to pick cases from
  tools/recall_replay.py facts <dir> <task>      the facts that existed when that task was created
  tools/recall_replay.py score <dir> [--json] [--pick [MODEL]] [--cases FILE]
                                                 <dir>/cases.json against opq_kb.brief_block; --pick: with the facts a small
                                                 model chooses (opq_recall), asked for real on this computer's Claude login

cases.json: {"cases": [{"task": 12, "needs": [3, 40]}]}, needs = ids in kb_facts, written before any scoring.

Each case runs on its own copy of the frozen queue, rewound to the task's creation: later facts, links, pages, docs and
"now" lines are gone, and the task has only its title and request (its brief, plan and report would give the answers away).
What can't be rewound, because the queue keeps no date for it: a fact confirmed or forgotten since, a page's aliases and
summary, a request edited after it was added. The folder holds private data: keep it out of the repository.
"""
from __future__ import annotations

import argparse
import json
import os
import random
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LINES = 25


def ro(path) -> sqlite3.Connection:
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    return con


def freeze(folder: Path, live: Path):
    folder.mkdir(parents=True, exist_ok=True)
    folder.chmod(0o700)
    out = folder / "queue.db"
    if out.exists():
        raise SystemExit(f"{out} exists: a frozen copy is never overwritten")
    src, dst = ro(live), sqlite3.connect(out)
    src.backup(dst)
    dst.execute("PRAGMA journal_mode=DELETE")
    dst.close()
    out.chmod(0o400)
    print(out)


def facts_before(con, tid: int) -> list:
    at = con.execute("SELECT created_at FROM tasks WHERE id=?", (tid,)).fetchone()[0]
    return con.execute("SELECT f.id, p.name AS page, f.text FROM kb_facts f JOIN kb_pages p ON p.id=f.page_id WHERE f.at<? AND f.forgotten=0 "
                       "AND p.archived=0 AND p.kind IN ('person','project') ORDER BY p.id, f.id", (at,)).fetchall()


def rewind(con, tid: int):
    """Make this copy what the queue was when the task was created."""
    at = con.execute("SELECT created_at FROM tasks WHERE id=?", (tid,)).fetchone()[0]
    con.execute("DELETE FROM kb_facts WHERE at>=?", (at,))
    con.execute("DELETE FROM kb_links WHERE at>=? OR task_id=?", (at, tid))
    con.execute("DELETE FROM kb_pages WHERE created_at>=?", (at,))
    con.execute("UPDATE kb_pages SET now_line=NULL, now_at=NULL, now_by=NULL WHERE now_at>=?", (at,))
    con.execute("DELETE FROM docs WHERE created_at>=?", (at,))
    con.execute("DELETE FROM doc_links WHERE at>=? OR task_id=?", (at, tid))
    con.execute("UPDATE tasks SET brief=NULL, plan_summary=NULL, report=NULL WHERE id=?", (tid,))
    con.execute("DELETE FROM tasks WHERE created_at>?", (at,))
    con.commit()


def score(folder: Path, model: str | None = None, cases_file: str = "cases.json") -> dict:
    cases = json.loads((folder / cases_file).read_text())["cases"]
    with tempfile.TemporaryDirectory() as tmp:
        # opq reads its paths when imported: point it at the temporary folder first, never at the live queue
        os.environ.update(OPQ_DB=f"{tmp}/none.db", OPQ_STATE=f"{tmp}/state", OPQ_DATA=f"{tmp}/data", OPQ_CONFIG=f"{tmp}/config", OPQ_NO_KICK="1")
        sys.path.insert(0, str(ROOT / "skills/varys/scripts"))
        import opq_kb
        import opq_recall
        import opq_replace
        import opq_used
        import opq_vet

        def ask(text):
            r = subprocess.run(["claude", "-p", "--model", model, "--tools", "", "--setting-sources", "", "--strict-mcp-config",
                                "--disable-slash-commands", "--no-session-persistence"], input=text, capture_output=True, text=True, timeout=120, cwd=tmp)
            return r.stdout if r.returncode == 0 else ""

        def one(c):
            path = Path(tmp) / f"{c['task']}.db"
            shutil.copyfile(folder / "queue.db", path)
            path.chmod(0o600)
            con = sqlite3.connect(path)
            con.row_factory = sqlite3.Row
            allowed = {r["id"]: r["text"] for r in facts_before(con, c["task"])}
            bad = [i for i in c["needs"] if i not in allowed]
            if bad or not c["needs"]:
                raise SystemExit(f"case #{c['task']}: " + (f"facts {bad} didn't exist yet (or are forgotten)" if bad else "needs no fact"))
            rewind(con, c["task"])
            for m in (opq_replace, opq_vet, opq_used):  # what the code needs since the copy was frozen
                m.ensure(con)
            t = con.execute("SELECT * FROM tasks WHERE id=?", (c["task"],)).fetchone()
            start = time.time()
            picked = opq_recall.pick(con, t, run=ask) if model else None
            took = time.time() - start
            block = opq_kb.brief_block(con, t, picked)
            con.close()
            path.unlink()
            shown = [i for i, text in allowed.items() if f"- {text}" in block]
            found = [i for i in c["needs"] if i in shown]
            return {"task": c["task"], "needs": len(c["needs"]), "found": len(found), "missed": [i for i in c["needs"] if i not in found],
                    "extra": [i for i in shown if i not in c["needs"]], "shown": len(shown), "lines": len(block.splitlines()), "on_file": len(allowed),
                    "seconds": round(took, 1), "fell_back": bool(model) and picked is None}

        with ThreadPoolExecutor(5 if model else 1) as pool:
            out = list(pool.map(one, cases))
    need, got, shown = (sum(r[k] for r in out) for k in ("needs", "found", "shown"))
    return {"cases": out, "needs": need, "found": got, "recall": got / need, "recall_per_task": sum(r["found"] / r["needs"] for r in out) / len(out),
            "precision": got / shown if shown else 0.0, "over_limit": [r["task"] for r in out if r["lines"] > LINES]}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("act", choices=("freeze", "order", "facts", "score")); p.add_argument("folder", type=Path); p.add_argument("task", type=int, nargs="?")
    p.add_argument("--live", type=Path, default=Path.home() / ".local/share/varys/queue.db")
    p.add_argument("--seed", type=int, default=1); p.add_argument("--json", action="store_true")
    p.add_argument("--pick", nargs="?", const="haiku"); p.add_argument("--cases", default="cases.json")
    a = p.parse_args(argv)
    if a.act == "freeze":
        return freeze(a.folder, a.live)
    if a.act == "score":
        s = score(a.folder, a.pick, a.cases)
        if a.json:
            return print(json.dumps(s, indent=1))
        for r in s["cases"]:
            print(f"#{r['task']:<4} found {r['found']}/{r['needs']}  shown {r['shown']:>2} of {r['on_file']:>3} on file  {r['lines']:>2} lines  missed {r['missed'] or '-'}"
                  + (f"  {r['seconds']}s{' FELL BACK' if r['fell_back'] else ''}" if a.pick else ""))
        print(f"\nfound {s['found']} of {s['needs']} needed facts: {s['recall']:.0%} (mean per task {s['recall_per_task']:.0%}); "
              f"{s['precision']:.0%} of the facts shown were needed" + (f"; OVER {LINES} LINES: {s['over_limit']}" if s["over_limit"] else ""))
        return
    con = ro(a.folder / "queue.db")
    if a.act == "order":
        ids = [r[0] for r in con.execute("SELECT id FROM tasks WHERE status='done' ORDER BY id")]
        random.Random(a.seed).shuffle(ids)
        return print(*ids)
    if not a.task:
        p.error("facts needs a task number")
    for r in facts_before(con, a.task):
        print(f"{r['id']}\t{r['page']}\t{r['text']}")


if __name__ == "__main__":
    main()
