"""opq_merge — "Merge into main?" (#102): how work lands in a repo that has no remote, so no pull request. No model.

When a task finishes (q done) with commits in its own work folder that main doesn't hold, and the repo has no remote, one card
asks the operator: a need of category "merge" with the exact commit on it, how many commits and files, whether it conflicts,
which commits come from another branch, and what isn't committed.

  Merge             that commit, and nothing newer, is merged by a merge commit, here and at once; the task goes to Done? and the
                    clean-up takes the folder (opq_worktrees). It is worked out beside the repo first: with a conflict, or changes
                    in the way in the folder main is checked out in, main stays as it was and the task's worker goes on.
  Keep the branch   kept for that commit: asked again only when the task finishes with a new one.

Never asked for a repo in WORKTREE_LIST_ONLY, one with a remote, or a branch with no history in common with main. The yes is the
operator's: refused to the sessions the queue starts, and never covered by words found elsewhere (opq_act).
"""
from __future__ import annotations

import json
import os
import re

import opq
import opq_worktrees as wt

CATEGORY = "merge"
NOT_THEIRS = ("worker", "planner", "backoffice", "publisher")
SHOWN = 40  # commits and files listed in the details


# ── asking ────────────────────────────────────────────────────────────────────────────────────

def _others(repo: str, ref: str, w: dict) -> tuple[int, str]:
    """How many of the commits another branch has too (this one was cut from it), and that branch: (0, "") for none. A branch that
    holds the last commit itself was cut from this one, or is a copy of it, so nothing comes from there."""
    total = int(wt.git(repo, "rev-list", "--count", f"{ref}..{w['head']}") or 0)
    best = (0, "")
    for b in (wt.git(repo, "for-each-ref", "--format=%(refname)", "--no-contains", w["head"], "refs/heads") or "").splitlines():
        if b == ref or b == f"refs/heads/{w['branch']}":
            continue
        own = wt.git(repo, "rev-list", "--count", w["head"], f"^{ref}", f"^{b}")
        if own is not None and total - int(own) > best[0]:
            best = (total - int(own), b.removeprefix("refs/heads/"))
    return best


def facts(repo: str, w: dict, cfg: dict) -> dict | None:
    """What a merge of this folder's last commit would bring, or None when there is nothing to ask."""
    if wt.git(repo, "remote") != "" or wt.list_only(repo, w["path"], cfg):  # None: git can't say, so nothing is asked
        return None
    ref, name, _ = wt.main_ref(repo, cfg)
    if not ref or w["branch"] == name or wt.git(repo, "merge-base", ref, w["head"]) is None:
        return None
    if wt.merged(repo, w, cfg, wt.Hub(None))[0]:  # no remote, so GitHub is never asked
        return None
    files = [x for x in (wt.git(repo, "diff", "--name-only", "-z", f"{ref}...{w['head']}") or "").split("\0") if x]
    log = (wt.git(repo, "log", "--format=%h %s", f"{ref}..{w['head']}") or "").splitlines()
    _, conflicts = wt.try_merge(repo, ref, w["head"])
    n, frm = _others(repo, ref, w)
    loose = [rel for xy, rel in wt.status(w["path"]) or [] if xy != "!!"]
    return {"repo": repo, "path": w["path"], "branch": w["branch"], "head": w["head"], "ref": ref, "main": name, "files": files, "log": log,
            "conflicts": conflicts, "others": n, "from": frm, "loose": loose}


def _line(f: dict) -> str:
    c = f["conflicts"]
    out = f"{wt._n(len(f['log']), 'commit')}, {wt._n(len(f['files']), 'file')}, " + (
        "no conflicts" if c == [] else f"conflicts with {f['main']} in {wt._n(len(c), 'file')}" if c else "conflicts not known") + "."
    if f["others"]:
        out += f" {f['others']} of the commits come{'s' if f['others'] == 1 else ''} from {f['from']}."
    if f["loose"]:
        out += f" {wt._n(len(f['loose']), 'change')} in the folder {'isn' if len(f['loose']) == 1 else 'aren'}'t committed."
    return out


def _details(f: dict) -> str:
    def block(title, xs):
        return [f"**{title}**", *(f"- {wt._shown(x)}" for x in xs[:SHOWN]), *([f"- and {len(xs) - SHOWN} more"] if len(xs) > SHOWN else []), ""] if xs else []
    return "\n".join([f"{f['branch'] or 'No branch'}, commit {f['head'][:9]}, into {f['main']} of {wt.tilde(f['repo'])}.", "",
                      *block("Conflicts", f["conflicts"] or []), *block("Commits, the newest first", f["log"]), *block("Files", f["files"]),
                      *block("Not committed, so not part of this", f["loose"])]).strip()


def _folders(con, t) -> list[tuple[str, dict]]:
    out = []
    for p in dict.fromkeys(wt.made_records().get(t["id"], {}).get("paths", [])):
        ws = wt.worktrees_of(p) if os.path.isdir(p) else []
        w = next((x for x in ws[1:] if x["path"] == p), None)
        if w and w["head"].strip("0"):
            out.append((ws[0]["path"], w))
    return out


def _said_no(con, f: dict) -> bool:
    """The operator chose Keep the branch for this very commit."""
    for n in con.execute("SELECT * FROM needs WHERE category=? AND status='declined'", (CATEGORY,)):
        m = opq.get_card(n).get("merge") or {}
        if m.get("head") == f["head"] and m.get("repo") == f["repo"] and m.get("ref") == f["ref"]:
            return True
    return False


def ask(con, t) -> list[int]:
    """Called by q done, before the task's status is set: the cards this task leaves (their need numbers). An older card of the
    task that nobody answered is replaced. Something odd in a repo never stops a task from finishing."""
    try:
        con.execute("UPDATE needs SET status='replaced', closed_why='the task finished again', decided_at=? WHERE task_id=? AND category=? AND status='open'",
                    (opq.now(), t["id"], CATEGORY))
        cfg, out = opq.config(), []
        for repo, w in _folders(con, t):
            f = facts(repo, w, cfg)
            if not f or _said_no(con, f):
                continue
            card = {"yes_label": "Merge", "details": _details(f),
                    "merge": {k: f[k] for k in ("repo", "path", "branch", "head", "ref", "main")}}
            cur = con.execute("INSERT INTO needs(task_id, session, category, action, created_at, ask, risk, touches, yes_does, undo, card) "
                              "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                              (t["id"], os.environ.get("OPQ_SESSION"), CATEGORY, _line(f), opq.now(), f"Merge into {f['main']}?", "contained",
                               f"{f['main']} of {wt.tilde(repo)}, on this computer only", "Varys merges it now; the task goes to Done?",
                               "git revert -m 1 of the merge commit; the branch stays", json.dumps(card)))
            opq.event(con, t["id"], "need", f"{CATEGORY}: {_line(f)}")
            out.append(cur.lastrowid)
        return out
    except Exception as e:  # noqa: BLE001
        opq.event(con, t["id"], "note", f"couldn't look for work to merge: {type(e).__name__}: {e}"[:300], "dispatcher")
        return []


# ── merging ───────────────────────────────────────────────────────────────────────────────────

_IN_THE_WAY = re.compile(r"would be overwritten|unmerged files|not concluded your merge|needs merge|resolve your current index", re.I)


class NotNow(Exception):
    """Nothing was merged and nothing changed; the card stays."""


def _message(m: dict, t) -> str:
    return f"Merge {m['branch'] or m['head'][:9]}: {' '.join((t['title'] or '').split())[:80]} (#{t['id']})"


def merge_now(m: dict, t) -> tuple[str, list[str], str]:
    """Merge the card's commit: (what happened: merged | conflict | in the way, the files that stopped it, main's folder)."""
    repo, ref, head = m["repo"], m["ref"], m["head"]
    if not os.path.isdir(repo) or wt.git(repo, "remote") != "":
        raise NotNow("the repo has a remote now, so its work goes in by a pull request" if os.path.isdir(repo) else f"{wt.tilde(repo)} isn't there")
    old = wt.git(repo, "rev-parse", "-q", "--verify", ref + "^{commit}")
    if not old or wt.git(repo, "cat-file", "-e", head + "^{commit}") is None:
        raise NotNow(f"{m['main']} or the commit can't be found any more")
    if wt.run_git(repo, "merge-base", "--is-ancestor", head, old).returncode == 0:
        return "merged", [], ""  # somebody merged it meanwhile
    tree, conflicts = wt.try_merge(repo, old, head)
    if conflicts:
        return "conflict", conflicts, ""
    if not tree:
        raise NotNow("git couldn't work the merge out")
    r = wt.run_git(repo, "merge-tree", "--write-tree", "--no-messages", old, head)  # the same again, kept in the repo this time
    if r.returncode != 0 or r.stdout.strip() != tree:
        raise NotNow("git couldn't work the merge out")
    r = wt.run_git(repo, "commit-tree", tree, "-p", old, "-p", head, "-m", _message(m, t))
    new = r.stdout.strip()
    if r.returncode != 0 or not new:
        raise NotNow(f"git couldn't make the merge commit: {(r.stderr.strip().splitlines() or ['no reason given'])[-1][:160]}")
    at = next((w["path"] for w in wt.worktrees_of(repo) if w["branch"] == m["main"] and not w["bare"] and os.path.isdir(w["path"])), "")
    if at:  # its files move with it; git refuses, and changes nothing, when that would lose a change there
        r = wt.run_git(at, "merge", "--ff-only", "--no-autostash", "--quiet", new, timeout=600)
        if wt.git(repo, "rev-parse", ref) != new:
            if _IN_THE_WAY.search(r.stderr):
                return "in the way", [x.strip() for x in r.stderr.splitlines() if x.startswith("\t")], at
            raise NotNow(f"git wouldn't move {m['main']}: {(r.stderr.strip().splitlines() or ['no reason given'])[0][:160]}")
    else:
        r = wt.run_git(repo, "update-ref", "-m", _message(m, t), ref, new, old)
        if r.returncode != 0:
            raise NotNow(f"{m['main']} moved at the same moment; press Merge again")
    return "merged", [], at


def settle(con, t):
    """After an answer: a task with nothing else to wait for goes to Done? (or done, where no OK is asked)."""
    t = opq.get_task(con, t["id"])
    reason = (t["park_reason"] or "").strip()
    left = con.execute("SELECT * FROM needs WHERE task_id=? AND status='open' ORDER BY id", (t["id"],)).fetchall()
    if t["status"] != "parked" or (reason and not reason.startswith("Waiting on the operator to approve:")):
        return
    if left:
        opq.update(con, t["id"], park_reason="Waiting on the operator to approve:\n" + "\n".join(f"- {n['category']}: {n['action']}" for n in left))
        return
    to = opq.finish_status()
    opq.update(con, t["id"], status=to, finished_at=opq.now(), reviewed=0, resume_prompt=None, told_at=None, poked_at=None, park_reason=None)
    opq.event(con, t["id"], "done-check" if to == "done_check" else "done", ((opq.get_card(t).get("report") or {}).get("outcome") or t["title"] or "")[:300])


def approve(con, n, note: str = "") -> tuple[str, str | None]:
    """The operator's yes: (what to tell them, the prompt the worker goes on with, or None). SystemExit: nothing was done."""
    if (os.environ.get("OPQ_ROLE") or "") in NOT_THEIRS:
        raise SystemExit("q approve: only the operator approves a merge")
    m, t = opq.get_card(n)["merge"], opq.get_task(con, n["task_id"])
    if not con.execute("UPDATE needs SET status='approved', decided_at=? WHERE id=? AND status='open'", (opq.now(), n["id"])).rowcount:
        raise SystemExit(f"q approve: need {n['id']} has been answered already")
    try:
        how, files, at = merge_now(m, t)
    except Exception as e:  # noqa: BLE001 — whatever stopped it, the card is theirs to press again
        con.execute("UPDATE needs SET status='open', decided_at=NULL WHERE id=?", (n["id"],))
        raise SystemExit(f"q approve: nothing is merged: {e if isinstance(e, NotNow) else f'{type(e).__name__}: {e}'}")
    what = m["branch"] or m["head"][:9]
    if how == "merged":
        opq.event(con, t["id"], "need-approved", f"need {n['id']} merge: {what} into {m['main']}" + (f" — {note}" if note else ""))
        settle(con, t)
        opq.kv_set(con, "worktrees_merge_at", 0)  # the next tick takes the folder
        return f"merged {what} into {m['main']}", None
    names = ", ".join(wt._shown(f) for f in files[:8]) + (f" and {len(files) - 8} more" if len(files) > 8 else "")
    con.execute("UPDATE needs SET status='closed', closed_why=? WHERE id=?", (how, n["id"]))
    opq.event(con, t["id"], "need-approved", f"need {n['id']} merge: not merged, {how}: {names}"[:300])
    if how == "conflict":
        said = f"not merged: a conflict in {names}. {m['main']} is as it was"
        do = (f"it conflicts with {m['main']} in: {names}. {m['main']} is as it was. In {wt.tilde(m['path'])}, merge {m['main']} into your branch "
              f"(git merge {m['main']}), sort the conflicts out so both sides' work is kept, run the tests and commit.")
    else:
        said = f"not merged: changes in {wt.tilde(at)} are in the way ({names}). {m['main']} is as it was"
        do = (f"{wt.tilde(at)}, where {m['main']} is checked out, has changes in the way: {names}. {m['main']} is as it was. Don't throw those changes away and "
              "don't commit them unless this task made them: look whose they are. If they aren't yours, park with the question, naming the files.")
    return said, (f"The operator said yes to merging {what} into {m['main']}, but {do}" + (f"\nNote from the operator: {note}" if note else "")
                  + f"\nDon't merge into {m['main']} yourself. Finish with q done again: the operator is asked again then.")


def declined(con, n) -> str:
    """Keep the branch: said once, kept for this commit (the need stays, declined)."""
    m = opq.get_card(n)["merge"]
    return f"{m['branch'] or m['head'][:9]} is kept and not merged; asked again only if the task makes new commits"
