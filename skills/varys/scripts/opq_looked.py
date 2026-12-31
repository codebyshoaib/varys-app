"""opq_looked — before a task that made something to look at is finished, its worker opens the finished thing and says what it saw.

Work can be called done when nobody has looked at it: a planting list with an empty table, say. So `q done` asks a worker for

  --checked "<what was asked>: <what you saw in the finished thing>"    one for each thing asked for, 8 at most
  --proof <file>                                                       a screenshot, a frame, a transcript … 6 at most

whenever the task has a page (q page) or a published page (q artifact) its worker made. They become one page on the task, "Checked
before finishing". --no-look "<why>" when there is nothing to look at after all: the operator reads the reason in the report.
q can see that a proof is there and new. It can't see that it is right: that is the worker's word.
"""
from __future__ import annotations

import html
import json
import os
import shutil
import tempfile
from pathlib import Path

import opq

SLUG = "checked"
CHECKS_MAX, WORDS_MAX, PROOFS_MAX, WHY_MAX = 8, 40, 6, 25
PICTURES = (".png", ".jpg", ".jpeg", ".webp", ".gif")
KINDS = PICTURES + (".pdf", ".txt", ".md", ".html", ".csv", ".json", ".mp4", ".webm", ".mp3", ".wav", ".ogg", ".log")


def made(con, tid) -> list[str]:
    """The things to look at this task's worker made, by title. A planner's mockups and the proof page don't count."""
    out = {}
    for e in con.execute("SELECT actor, text FROM events WHERE task_id=? AND kind='page' ORDER BY id", (tid,)):
        try:
            d = json.loads(e["text"] or "{}")
        except ValueError:
            continue
        if not str(e["actor"]).startswith("planner") and d.get("slug") != SLUG:
            out[d.get("slug")] = str(d.get("title") or d.get("slug"))
    pub = con.execute("SELECT title, path FROM artifacts WHERE task_id=? ORDER BY id", (tid,)).fetchall()
    return list(out.values()) + [r["title"] or r["path"] for r in pub]


def _started(con, tid) -> float:
    r = con.execute("SELECT max(at) FROM events WHERE task_id=? AND kind IN ('worker-started','worker-resumed')", (tid,)).fetchone()
    return r[0] or 0


def parse(con, tid, checked, proof, no_look) -> dict:
    """The check, read and valid; {} when none is needed or given. ValueError says what is missing."""
    checked, proof, why = [" ".join(c.split()) for c in checked or []], list(proof or []), " ".join((no_look or "").split())
    if why:
        if checked or proof:
            raise ValueError("--no-look goes without --checked and --proof")
        if not 3 <= len(why.split()) <= WHY_MAX:
            raise ValueError(f"--no-look: say why there is nothing to look at, in 3 to {WHY_MAX} words")
        return {"why": why}
    if not checked and not proof:
        things = made(con, tid)
        if not things:
            return {}
        raise ValueError(
            f"this task made something to look at ({'; '.join(things[:4])}). Open the finished version the way the operator will (the page in a "
            "browser, the picture at full size, the video played through, every row and every copy), go through each thing they asked for, "
            "fix what is wrong, then add:\n"
            '  --checked "<what was asked>: <what you saw>"   one for each, 8 at most\n'
            "  --proof <a screenshot or other file made from the finished version>   1 to 6\n"
            '  or --no-look "<why there is nothing to look at>"')
    if not checked or not proof:
        raise ValueError("--checked and --proof go together: what you saw, and a file that shows it")
    if len(checked) > CHECKS_MAX or len(proof) > PROOFS_MAX:
        raise ValueError(f"{CHECKS_MAX} --checked and {PROOFS_MAX} --proof at most")
    pairs = []
    for c in checked:
        ask, sep, saw = c.partition(": ")
        if not sep or not ask.strip() or len(saw.split()) < 2:
            raise ValueError(f'--checked "{c[:80]}": write it as "<what was asked>: <what you saw>"')
        if len(c.split()) > WORDS_MAX:
            raise ValueError(f'--checked "{c[:60]}…" is {len(c.split())} words: {WORDS_MAX} at most')
        pairs.append((ask.strip(), saw.strip()))
    files, since = [], _started(con, tid)
    for p in proof:
        f = Path(p).expanduser()
        if not f.is_file() or f.is_symlink() or not f.stat().st_size:
            raise ValueError(f"--proof {p}: no such file, or an empty one")
        if f.suffix.lower() not in KINDS:
            raise ValueError(f"--proof {p}: a picture, sound, video, PDF or text file")
        if f.stat().st_mtime < since:
            raise ValueError(f"--proof {p} is older than this run: make it from the version you are handing over")
        files.append(f)
    return {"pairs": pairs, "files": files}


def keep(con, tid, look: dict) -> str:
    """Put the check on the task as a page; the lines for the report. ValueError when a file can't go on a page."""
    if not look:
        return ""
    if look.get("why"):
        return f"## Not looked at\n{look['why']}"
    import opq_pages
    tmp = Path(tempfile.mkdtemp(prefix="looked-"))
    try:
        shown = []
        for i, f in enumerate(look["files"], 1):
            name = f"{i}{f.suffix.lower()}"
            shutil.copyfile(f, tmp / name)
            cap = html.escape(f.name)
            shown.append(f'<figure><img src="{name}" alt="{cap}"><figcaption>{cap}</figcaption></figure>' if f.suffix.lower() in PICTURES
                         else f'<p><a href="{name}">{cap}</a></p>')
        rows = "".join(f"<tr><td>{html.escape(a)}</td><td>{html.escape(s)}</td></tr>" for a, s in look["pairs"])
        (tmp / "index.html").write_text(
            '<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>Checked before finishing</title>'
            "<style>body{font:16px/1.5 system-ui,sans-serif;margin:24px;max-width:900px;color-scheme:light dark}table{border-collapse:collapse;"
            "width:100%}td,th{text-align:left;vertical-align:top;padding:8px;border-bottom:1px solid #8886}img{max-width:100%}figure{margin:24px 0}"
            f"</style><h1>Checked before finishing</h1><table><tr><th>Asked for</th><th>Seen in the finished version</th></tr>{rows}</table>"
            + "".join(shown))
        opq_pages.add_page(con, tid, tmp, "Checked before finishing", SLUG, os.environ.get("OPQ_ROLE") and opq.actor())
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return "## Checked in the finished version (page:checked)\n" + "\n".join(f"- {a}: {s}" for a, s in look["pairs"])
