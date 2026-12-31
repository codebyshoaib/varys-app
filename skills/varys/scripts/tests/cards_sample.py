#!/usr/bin/env python3
"""#134: a throwaway queue with every kind of card, written through q itself (so each one passed the caps).

  python3 tests/cards_sample.py            with OPQ_DB / OPQ_DATA / OPQ_CONFIG … set to a throwaway queue

Sample data only (no real people or numbers). Tasks, by number:
  1  parked: a production need, the full card (approve after, evidence, the command, a details file)
  2  parked: a data write and a send on one task (two steps, one Approve)
  3  parked: a credential need and a delete need on one task
  4  parked: a question with three answers, and its details file
  5  plan_ready: a plan card (what, why, needs you, mockups)
  6  done: a report card (outcome, where on its workspace's stages, changed, worth knowing, next, evidence, a page)
  7  parked: written before #134 (no card): a long need and a long park reason
  8  done: written before #134 (no card): a long report
  9  done, with its work done except one step: a report card and a need card together
"""
import os
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
ENV = {k: v for k, v in os.environ.items() if k not in ("OPQ_ROLE", "OPQ_TASK", "OPQ_SESSION", "OPQ_UNATTENDED")}
LONG = ("Rollout of rubric v6 (grades 1-5) and the annex (grades 6-12) to ALL reviewers in both regions, on the web form and the "
        "portal. APPROVE ONLY AFTER THE PROGRAM LEAD SAYS OK. Command, no deploy (30 s cache), from any app checkout: set -a; . "
        "app/.env.prod; set +a; node scripts/set_reviewer_switches.js <repo> data/switches-before.json --apply. It adds a wildcard to "
        "the two reviewer switches, keeping the existing keys. Dry run done 14 Nov. Who flips: region A 425 of 427, region B 29 of 30, "
        "no region 150, other regions 6. Total 610 accounts, 67 active. ") * 2


def q(*args, task=None, ok=True):
    env = dict(ENV, **({"OPQ_ROLE": "worker", "OPQ_TASK": str(task), "OPQ_SESSION": f"q{task}-sample"} if task else {}))
    r = subprocess.run([sys.executable, str(HERE / "q"), *args], capture_output=True, text=True, env=env)
    if ok and r.returncode != 0:
        raise SystemExit(f"q {' '.join(args)}: {r.stderr.strip() or r.stdout.strip()}")
    return r


def main():
    tmp = Path(os.environ.get("OPQ_DATA") or tempfile.mkdtemp()) / "sample-files"
    tmp.mkdir(parents=True, exist_ok=True)
    details = tmp / "details.md"
    details.write_text("# Rollout notes\n\n" + LONG + "\n\n## Checked\n\n- every switch is read when a visit starts\n- 8 forms published, 0 errors\n")
    page = tmp / "mockups"
    page.mkdir()
    (page / "index.html").write_text("<!doctype html><title>Home mockups</title><h1 id=hi>Home mockups</h1><p>today vs after</p>"
                                     "<script>document.title='Home mockups (ran)'</script>")
    (page / "shot.png").write_bytes(bytes.fromhex("89504e470d0a1a0a0000000d4948445200000001000000010806000000"
                                                  "1f15c4890000000d49444154789c6360000002000154a24f5d0000000049454e44ae426082"))
    titles = ["Switch every reviewer to rubric v6", "Lesson lists into the database", "Monitor keys and old worktree",
              "Manual matches the app", "Dashboard sidebar declutter", "Monitors and a Home page",
              "Old style: books sync", "Old style: report export", "Urdu font fix in report PDFs"]
    for t in titles:
        q("add", t, "--go")
    con = sqlite3.connect(os.environ["OPQ_DB"])
    con.execute("UPDATE tasks SET status='running' WHERE id<=9")
    con.commit()
    q("ws", "set", "1", "--stages", "sandbox,staging,production")
    # 1 · production, the whole card
    q("need", "Flips the reviewer switches; open visits finish on the old rubric.", "--category", "production",
      "--ask", "Switch every reviewer to rubric v6 and the annex?", "--risk", "wide", "--touches", "610 reviewer accounts, 67 active",
      "--yes", "new visits use v6 (grades 1-5) and the annex (6-12)", "--undo", "one command restores the saved values",
      "--after", "the program lead's OK in their DM", "--cmd", "set -a; . app/.env.prod; set +a; node scripts/set_reviewer_switches.js --apply",
      "--evidence", "dry run 14 Nov", "--evidence", "8 forms live, 0 errors", "--evidence", "read at visit start",
      "--details-file", str(details), task=1)
    q("done", "--outcome", "The switch is ready; it waits on your OK after the lead's", "--where", "staging", task=1)
    # 2 · a data write and a send
    q("need", "Backs up, writes the rows, checks them, reports back. No past report changes.", "--kind", "data", "--category", "data",
      "--ask", "Load lesson fidelity lists into the database?", "--risk", "contained", "--touches", "lesson visits, 5 active reviewers",
      "--yes", "backs up, writes 1,340 rows, checks them", "--undo", "from its own backup",
      "--evidence", "dry run: 1,340 new, 0 changed", "--evidence", "https://github.com/example/app/pull/4790",
      "--covered", "Varys approves the lesson-list load on the dry run", "--covered-source", "brief", "--covered-at", "12 Nov", task=2)  # #337
    q("need", "So the lead knows the manual is right before Monday.", "--kind", "send", "--category", "send",
      "--ask", "Tell the program lead the manual matches the app?", "--risk", "low", "--to", "the program lead, Slack DM",
      "--draft", "The App and Portal manual now matches production (11 Nov): 4 observation steps, feedback inside the review step. Link inside.",
      "--undo", "delete it within the hour", task=2)
    q("done", "--outcome", "Lists are ready to load; a note to the lead is drafted", task=2)
    # 3 · a credential and a delete
    q("need", "The monitors read logs with it; nothing else uses it.", "--kind", "credential", "--category", "credentials",
      "--ask", "Add a query-only log token for monitors?", "--risk", "contained", "--can", "read logs only, no writes",
      "--goes-in", "monitors.env", task=3)
    q("need", "Its branch is merged; nothing else uses the folder.", "--kind", "delete", "--category", "delete",
      "--ask", "Remove the trial-merge worktree?", "--risk", "low", "--what", "~/src/app-wt/trial", "--undo", "no; 0 unpushed commits",
      "--cmd", "git worktree remove ~/src/app-wt/trial", task=3)
    q("done", "--outcome", "Monitors are drafted; they wait on a token", task=3)
    # 4 · a question
    q("park", "I fixed the manual to match production (11 Nov). Their messages were answered by you, so I didn't reply.",
      "--ask", "Send the lead a note that the manual matches?", "--option", "Send the note", "--option", "Skip it, close the task",
      "--option", "Wait for their review first", "--evidence", "the manual https://claude.ai/artifact/AbCdEf123",
      "--details-file", str(details), task=4)
    # 5 · a plan
    plan = tmp / "plan.md"
    plan.write_text("# Dashboard sidebar declutter\n\nThe plan in full.\n")
    con.execute("UPDATE tasks SET status='planning' WHERE id=5")
    con.commit()
    env5 = dict(ENV, OPQ_ROLE="planner", OPQ_TASK="5")
    r = subprocess.run([sys.executable, str(HERE / "q"), "plan", "--file", str(plan), "--what", "Turn the side's three lists into count buttons that open sheets",
                        "--why", "You said the sidebar is cluttered and you don't use it", "--needs", "pick A, B or C", "--needs", "merge after 0.4.0",
                        "--mockups", "https://claude.ai/artifact/MoCk123", "--size", "L"], capture_output=True, text=True, env=env5)
    if r.returncode:
        raise SystemExit(r.stderr)
    # 6 · a report card with a page
    q("page", str(page), "--title", "Home mockups", task=6)
    q("step", "Drew the Home mockups", "--why", "today vs after, desk", "--doc", "page:home-mockups", task=6)
    rep = tmp / "report.md"
    rep.write_text("# What I did\n\n" + ("Built the engine, q mon and the Home tab. " * 60) + "\n\n## Checks\n\n- unit 41/41\n")
    q("done", "--outcome", "Monitors and a Home page are built; your monitors wait on keys", "--where", "sandbox", "--where", "staging",
      "--changed", "New Home tab: morning line, red cards, reports inbox, tiles", "--changed", "Monitors run on the timer with no model",
      "--changed", "17 monitor drafts, checked offline, waiting on keys",
      "--note", "A test cleanup also stopped the live dashboard; it restarted in seconds",
      "--note", "Logs can't split errors by region yet",
      "--next", "Retire the old feedback watcher", "--evidence", "unit 41/41", "--evidence", "!browser 28/29, same as main",
      "--evidence", "scrub clean", "--evidence", "page:home-mockups", "--evidence", "https://github.com/example/app/pull/4851",
      "--checked", "today vs after, desk: both mockups open side by side", "--proof", str(page / "shot.png"),
      "--details-file", str(rep), task=6)
    # 7, 8 · before #134: written straight into the queue, as the old commands did
    con.execute("UPDATE tasks SET status='parked', park_reason=?, finished_at=strftime('%s','now') WHERE id=7", (LONG[:900],))
    con.execute("INSERT INTO needs(task_id, session, category, action, created_at) VALUES (7, 'q7', 'production', ?, strftime('%s','now'))", (LONG,))
    con.execute("UPDATE tasks SET status='done', report=?, finished_at=strftime('%s','now') WHERE id=8",
                ("LIVE ON PRODUCTION. Plan #16 (export 4, 7), bead closed, claim released. " + LONG,))
    con.commit()
    # 9 · done except one step: the report card and the need card together
    q("need", "Merges the fix; the portal and bot redeploy.", "--category", "production", "--ask", "Merge the Urdu font fix to production?",
      "--risk", "low", "--touches", "report PDFs only, 1 file", "--yes", "merges the PR to main; the portal redeploys",
      "--undo", "revert the PR, about 6 min", "--evidence", "https://github.com/example/app/pull/4851", "--evidence", "tests 212/212", task=9)
    q("done", "--outcome", "The Urdu font fix is on staging; production waits on you", "--where", "sandbox", "--where", "staging",
      "--changed", "Report PDFs use the Urdu font again", "--evidence", "tests 212/212", task=9)
    print(tmp)


if __name__ == "__main__":
    main()
