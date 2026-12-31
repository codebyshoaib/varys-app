"""opq_inflight — NOTEBOOK.md's "In flight" stays what Varys is in the middle of: at most CAP entries.

The notebook loads at every start, resume and compaction. Ten days in, "In flight" had 55 entries, most of them closed: 20 KB of
a 24 KB file. The queue, the knowledge base and the lists hold the history, so an entry that is over can leave. Over CAP, the
tick puts one item on Varys's "for you to act on" line (opq_act); which entries are over is Varys's to judge, never a rule's.

  q inflight                  the entries, numbered
  q inflight close 4 7-12     moves those, word for word, to NOTEBOOK-ARCHIVE.md beside it (never loaded; read it when asked)
"""
from __future__ import annotations

import os
import re
import time

import opq

CAP = 15
HEAD = "## In flight"


def notebook():
    return opq.GODFATHER_DIR / "NOTEBOOK.md"


def archive():
    return opq.GODFATHER_DIR / "NOTEBOOK-ARCHIVE.md"


def _spans(lines: list[str]) -> list[tuple[int, int]]:
    """Where each entry is: from its "- " to the next one, a blank line or the next heading."""
    out, inside, start = [], False, None
    for i, ln in enumerate([*lines, "## "]):
        if ln.startswith("## "):
            if start is not None:
                out.append((start, i))
            inside, start = ln.strip() == HEAD, None
        elif inside and (ln.startswith("- ") or not ln.strip()):
            if start is not None:
                out.append((start, i))
            start = i if ln.startswith("- ") else None
    return out


def entries() -> list[str]:
    try:
        lines = notebook().read_text().split("\n")
    except OSError:
        return []
    return ["\n".join(lines[a:b]) for a, b in _spans(lines)]


def numbers(args: list[str], n: int) -> list[int]:
    out = set()
    for w in (x for a in args for x in re.split(r"[,\s]+", a) if x):
        m = re.fullmatch(r"(\d+)(?:-(\d+))?", w)
        if not m or not 1 <= int(m[1]) <= int(m[2] or m[1]) <= n:
            raise ValueError(f"{w}: entries are 1 to {n} (q inflight lists them)")
        out |= set(range(int(m[1]), int(m[2] or m[1]) + 1))
    if not out:
        raise ValueError("which entries? q inflight close 4 7-12")
    return sorted(out)


def close(args: list[str]) -> int:
    """Move entries to the archive: written there first, so a stop halfway leaves one twice and never loses it."""
    lines = notebook().read_text().split("\n")
    spans = _spans(lines)
    gone = [spans[i - 1] for i in numbers(args, len(spans))]
    text = "\n".join("\n".join(lines[a:b]) for a, b in gone)
    new = not archive().exists()
    with open(archive(), "a") as f:
        f.write(("# Notebook archive\n\nEntries that left NOTEBOOK.md's In flight (q inflight close), oldest move first. Not loaded.\n" if new else "")
                + f"\n## Closed {time.strftime('%Y-%m-%d %H:%M')}\n{text}\n")
    drop = {i for a, b in gone for i in range(a, b)}
    tmp = notebook().with_suffix(".md.tmp")
    tmp.write_text("\n".join(ln for i, ln in enumerate(lines) if i not in drop))
    os.replace(tmp, notebook())
    return len(gone)


def signal() -> list[dict]:
    """The tick's item for Varys when there are too many (opq_act.signals)."""
    n = len(entries())
    if n <= CAP:
        return []
    return [{"key": "g:inflight", "kind": "g", "text": f"your NOTEBOOK.md has {n} entries In flight, {CAP} at most (yours to do, no yes needed): q inflight lists them; "
             "a promise or an open question first goes where it belongs (q list, q kb note, q sched), then q inflight close <n>… moves what is over to the archive"}]


def cli(args: list[str]):
    if os.environ.get("OPQ_ROLE") not in (None, "", "godfather"):
        raise SystemExit("q inflight: Varys's own notebook, and only Varys tidies it")
    try:
        if not args:
            es = entries()
            for i, e in enumerate(es, 1):
                print(f"{i:>3}  {opq._cut(' '.join(e[2:].split()), 200)}")
            print(f"{len(es)} in flight ({CAP} at most)")
        elif args[0] == "close":
            n = close(args[1:])
            print(f"moved {n} to {archive().name}; {len(entries())} left in flight")
        else:
            raise ValueError("use: q inflight · q inflight close 4 7-12")
    except (ValueError, OSError) as e:
        raise SystemExit(f"q inflight: {e}")
