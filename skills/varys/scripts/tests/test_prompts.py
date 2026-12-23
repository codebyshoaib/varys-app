#!/usr/bin/env python3
"""#43: every prompt Claude Code can stop on is seen, said in plain words and answered from the app. The operator, 24 Dec:
"when varys need my approval it should come on the app here". Real screens of 2.1.357 (screens-2.1.357/).

  screens        numbered and unnumbered lists, No first, a rule with the session's name under the footer, narrow panes
  one of many    eleven deletes in a row: each has a sig of its own, so a late tap never answers the next one
  answering      by the arrow keys, with the marked line checked before Enter; digits are never typed; a stale tap is refused
  a batch        allow all: the same tool's calls that were listed, no others; "No" stops them all and the session is told
  unknown        a session that waits on something nobody can parse still shows, with its masked last lines
Run: tests/sandbox.sh python3 skills/varys/scripts/tests/test_prompts.py"""
from __future__ import annotations
import os as _o, pwd as _pw, sys as _s  # #430 home guard: tests write fake logins under HOME, so never a real one
_h, _sb = _o.path.realpath(_o.environ.get("HOME") or "/nonexistent"), _o.path.realpath(_o.environ.get("SANDBOX") or "/nonexistent")
if not _o.environ.get("SANDBOX") or not (_h + "/").startswith(_sb + "/") or _h == _o.path.realpath(_pw.getpwuid(_o.getuid()).pw_dir):
    raise SystemExit("REFUSING to run %s: it writes fake logins under HOME (%s). Run it in a sandbox: tests/sandbox.sh python3 %s (or tests/run-unit.sh <name>)" % (_s.argv[0], _h, _s.argv[0]))

import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

T = Path(tempfile.mkdtemp())
os.environ.update(OPQ_DB=f"{T}/q.db", OPQ_STATE=f"{T}/state", OPQ_CONFIG=f"{T}/config", OPQ_DATA=str(T), OPQ_NO_KICK="1", OPQ_NO_PUSH="1")
for k in ("OPQ_ROLE", "OPQ_TASK", "OPQ_SESSION", "OPQ_UNATTENDED"):
    os.environ.pop(k, None)
(T / "main/sessions").mkdir(parents=True)
(T / "config").write_text(f"ACCOUNTS=main={T}/main\nGODFATHER_ACCOUNT=main\nPRESET=engineer\n")
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import opq  # noqa: E402
import opq_stuck as S  # noqa: E402

fails = 0


def check(name, ok, detail=None):
    global fails
    if ok:
        print(f"ok   {name}")
    else:
        fails += 1
        print(f"FAIL {name}: {detail!r}")


def shot(name):
    return (HERE / "screens-2.1.357" / f"{name}.txt").read_text()


# ── the real screens ──
WANT = {  # name: (question, [labels start with], marked option's number)
    "delete-no-first": ("Do you want to proceed?", ["No", "Yes"], 1),
    "delete-named": ("Do you want to proceed?", ["Yes", "No"], 1),
    "delete-unnamed": ("Do you want to proceed?", ["Yes", "No"], 1),
    "delete-hook": ("Do you want to proceed?", ["Yes", "No"], 1),
    "delete-narrow": ("Do you want to proceed?", ["Yes", "No"], 1),
    "bash": ("Do you want to proceed?", ["Yes", "Yes, and don't ask again for touch /", "Yes, and switch to auto", "No"], 1),
    "bash-narrow": ("Do you want to proceed?", ["Yes", "Yes, and don't ask again for touch /", "Yes, and switch to auto mode · auto mode handles", "No"], 1),
    "bash-hook-ask": ("Do you want to proceed?", ["Yes", "No"], 1),
    "edit": ("Do you want to make this edit to notes.txt?", ["Yes", "Yes, and switch to accept edits", "No"], 1),
    "write": ("Do you want to create hello.txt?", ["Yes", "Yes, and switch to accept edits", "No"], 1),
    "fetch": ("Do you want to allow Claude to fetch this content?", ["Yes", "Yes, and don't ask again", "No, and tell Claude"], 1),
    "mcp-read": ("Do you want to proceed?", ["Yes", "Yes, and don't ask again", "No"], 1),
    "trust": ("Trust this folder?", ["No, exit", "Yes, I trust this folder"], 1),
    "bypass": ("WARNING: Claude Code running in Bypass Permissions mode", ["No, exit", "Yes, I accept"], 1),
    "mcp-new": ("New MCP server found in this project: extra", ["Use this MCP server", "Use this and all future", "Continue without"], 3),
    "apikey": ("Do you want to use this API key?", ["Yes", "No (recommended)"], 2),
    "question": ("Which account should the planner use?", ["main", "second", "Type something else"], 1),
    "multi": ("Which pages go?", ["[ ] Plan", "[ ] Status", "[ ] Type something else", "Next"], 1),
    "submit": ("Send these answers?", ["Submit answers", "Cancel"], 1),
    "theme": (None, ["Auto", "Dark mode", "Light mode", "Dark mode (", "Light mode (", "Dark mode (ANSI", "Light mode (ANSI"], 1),
}
for name, (question, labels, marked) in WANT.items():
    d = S.parse(shot(name))
    got = d and (d["question"], [o["label"] for o in d["options"]], d["selected"])
    check(f"screen {name}", d and (question is None or d["question"] == question) and len(d["options"]) == len(labels)
          and all(o["label"].startswith(w) for o, w in zip(d["options"], labels)) and d["selected"] == marked
          and [o["n"] for o in d["options"]] == list(range(1, len(labels) + 1)), got)
check("a session at work, its prompt box up: no prompt", S.parse(shot("busy-plan")) is None, S.parse(shot("busy-plan")))
roles = {n: [o.get("role") for o in (S.parse(shot(n)) or {"options": []})["options"]] for n in ("delete-no-first", "delete-named", "bash", "trust", "question")}
check("which option is the yes and which the no", roles["delete-no-first"] == ["no", "yes"] and roles["delete-named"] == ["yes", "no"]
      and roles["trust"] == ["no", "yes"] and roles["question"] == [None] * 3, roles)
check("an option that stops the asking for good is marked, and is no plain yes", [bool(o.get("forever")) for o in (S.parse(shot("bash")) or {"options": []})["options"]]
      == [False, True, True, False] and roles["bash"] == ["yes", None, None, "no"], roles["bash"])
q = S.parse(shot("question"))
check("a question's options carry their descriptions", q and q["options"][0].get("desc") == "Most room this week", q and q["options"])

# ── one of many ──
a = S.parse(shot("delete-named"))
b = S.parse(shot("delete-named").replace("Kitchen plan v04", "Old and unused drafts"))
long_about = shot("delete-no-first")
c1, c2 = S.parse(long_about), S.parse(long_about.replace("Garden plan, May", "Another page"))
check("the next delete in a row has another sig", a and b and a["sig"] != b["sig"])
check("… also when the tool's long description is what stands nearest the options", c1 and c2 and c1["sig"] != c2["sig"])
moved = shot("delete-named").replace(" ❯ 1. Yes\n   2. No", "   1. Yes\n ❯ 2. No")
check("moving the marker changes which is marked, not the sig", a and S.parse(moved)["sig"] == a["sig"] and S.parse(moved)["selected"] == 2)

# ── plain words ──
P = S.plain
check("a page delete in plain words", P("mcp__claude-artifacts__delete_artifact", {"slug": "x", "artifact_title": "Kitchen plan v04"})
      == "Delete the page “Kitchen plan v04” from claude.ai. Can't be undone.", P("mcp__claude-artifacts__delete_artifact", {"slug": "x", "artifact_title": "Kitchen plan v04"}))
check("another tool's delete", P("mcp__pages__delete_page", {"slug": "44", "title": "Plan"}) == "Delete the page “Plan” from pages. Can't be undone.", P("mcp__pages__delete_page", {"slug": "44", "title": "Plan"}))
check("a command by its own description", P("Bash", {"command": "rm -rf x", "description": "Delete the junk folder"}) == "Run a command: Delete the junk folder", P("Bash", {"command": "rm -rf x", "description": "Delete the junk folder"}))
check("a new file, an edit, a web page", [P("Write", {"file_path": "/a/b.txt"}), P("Edit", {"file_path": "/a/b.txt"}), P("WebFetch", {"url": "http://example.com/x"})]
      == ["Write the file b.txt", "Change the file b.txt", "Open a page on example.com"], [P("Write", {"file_path": "/a/b.txt"}), P("Edit", {"file_path": "/a/b.txt"}), P("WebFetch", {"url": "http://example.com/x"})])
check("a secret in a call is masked", "A" * 30 not in P("Bash", {"command": "curl -H 'Authorization: Bearer " + "A" * 40 + "'"}))

# ── yes and no, typed ──
Y = S.typed
check("typed: yes in its usual shapes", all(Y(x) == "yes" for x in ("yes", "YES", "Yes.", "y", "yep", "ok", "yes please", "go ahead", "approve", "haan")), [x for x in ("yes", "YES", "Yes.", "y", "yep", "ok", "yes please", "go ahead", "approve", "haan") if Y(x) != "yes"])
check("typed: no", all(Y(x) == "no" for x in ("no", "NO!", "n", "nope", "don't", "deny", "no thanks")))
check("typed: anything else is a message", all(Y(x) is None for x in ("yes but keep the last one", "??", "yes merge", "now", "no 3", "")), [x for x in ("yes but keep the last one", "??", "yes merge", "now", "no 3", "") if Y(x)])


# ── a pane on a prompt ──
def tmux(*a):
    return subprocess.run(["tmux", *a], capture_output=True, text=True)


CALLS = [("t1", "CV drafts"), ("t2", "Roadmap"), ("t3", "Garden plan")]
HEAD = ' Tool use\n pages — Delete this page Tool: (MCP)\n' + "╌" * 100 + '\n slug: "{i}"\n title: "{t}"\n' + "╌" * 100 + "\n About the pages — Delete this page Tool:\n │ " + "Permanently delete a page. " * 3 + "\n"
n_up = 0


def up(name, prompts, tx=True, **extra):
    """A session <name> on these prompts, with its session file and its conversation file."""
    global n_up
    n_up += 1
    log, spec, sid, cwd = T / f"log{n_up}", T / f"spec{n_up}.json", f"SID{n_up}", f"/srv/p{n_up}"
    p = T / "main/projects" / cwd.replace("/", "-") / f"{sid}.jsonl"
    p.parent.mkdir(parents=True, exist_ok=True)
    rows = [{"type": "user", "message": {"role": "user", "content": "delete the pages"}}]
    if tx:
        rows += [{"type": "assistant", "message": {"role": "assistant", "content": [{"type": "tool_use", "id": i, "name": "mcp__pages__delete_page", "input": {"slug": "t1" if extra.get("same_slug") else i, "title": t}}]}} for i, t in CALLS]
    p.write_text("".join(json.dumps(r) + "\n" for r in rows))
    spec.write_text(json.dumps({"prompts": prompts, "session": str(T / "main/sessions/PID.json"), "sid": sid, "cwd": cwd, "tx": str(p), "name": name, **extra}))
    tmux("kill-session", "-t", f"={name}")
    subprocess.run(["tmux", "new-session", "-d", "-s", name, "-x", "110", "-y", "45", f"{sys.executable} {HERE}/fake_prompt.py {spec} {log}"], check=True)
    for _ in range(60):
        S.forget()
        if S.waiting(name):
            break
        time.sleep(0.1)
    return log


def read(log):
    return log.read_text().splitlines() if log.exists() else []


def wait_for(f, secs=6):
    end = time.time() + secs
    while time.time() < end:
        if f():
            return True
        time.sleep(0.1)
    return False


def deletes(numbered=False, options=("No", "Yes")):
    return [{"head": HEAD.format(i=i, t=t), "question": "Do you want to proceed?", "options": list(options), "id": i, "numbered": numbered} for i, t in CALLS]


N = "q9-delete"
try:
    log = up(N, deletes())
    S.forget()
    w = (S.look(N) or {}).get("waiting") or {}
    check("the prompt says what it wants in plain words", w.get("text") == "Delete the page “CV drafts” from pages. Can't be undone.", w)
    check("… and what else waits behind it, by name", [x["text"] for x in w.get("batch") or []][1:] == ["Delete the page “Roadmap” from pages. Can't be undone.", "Delete the page “Garden plan” from pages. Can't be undone."] and w.get("more") == 2, w.get("batch"))
    yes = next((o["n"] for o in w.get("options") or [] if o["role"] == "yes"), None)
    ok, why = S.answer(N, w.get("sig"), yes)
    check("Yes, when No is first and marked: the arrow moves to it, then Enter", ok and wait_for(lambda: read(log)) and read(log) == ["0 Yes"], (ok, why, read(log)))
    wait_for(lambda: (S.forget() or S.dialog(N) or {}).get("sig") not in (None, w.get("sig")))
    ok, why = S.answer(N, w.get("sig"), yes)
    check("the same tap again, with the next delete up: refused, nothing pressed", not ok and "changed" in why and read(log) == ["0 Yes"], (ok, why, read(log)))
    S.forget()
    w2 = (S.look(N) or {}).get("waiting") or {}
    check("the next one is up, one more behind it", w2.get("text", "").startswith("Delete the page “Roadmap”") and w2.get("more") == 1, w2)
    check("a message is never typed into a worker's prompt", opq.type_into(N, "[queue] You've stopped") is False and read(log) == ["0 Yes"], read(log))
    ok, why = S.answer(N, w2.get("sig"), next((o["n"] for o in w2.get("options") or [] if o["role"] == "no"), None))
    check("No: pressed, and it stops the rest (Claude Code's own rule)", ok and wait_for(lambda: "1 No" in read(log)), (ok, why, read(log)))
    check("… and the session is told, so it doesn't sit there", wait_for(lambda: any("said No" in x and "Roadmap" in x for x in read(log)), 8), read(log))

    log = up(N, deletes(numbered=True, options=("Yes", "Yes, and don't ask again for this tool", "No")))
    S.forget()
    w = (S.look(N) or {}).get("waiting") or {}
    ok, why = S.answer(N, w.get("sig"), 2)
    check("“don't ask again” can't be pressed from the app", not ok and not read(log), (ok, why, read(log)))
    ok, why = S.answer(N, w.get("sig"), 3)
    check("numbered, the third option: by the arrows, no digit typed", ok and wait_for(lambda: read(log)) and read(log)[0] == "0 No", (ok, why, read(log)))

    log = up(N, deletes(), gap=0.3)
    S.forget()
    w = (S.look(N) or {}).get("waiting") or {}
    ok, why = S.answer_all(N, w.get("sig"), ["t1", "t2"])
    check("allow all: the listed calls", ok and wait_for(lambda: len(read(log)) >= 2, 10), (ok, why, read(log)))
    time.sleep(1.5)
    check("… and not one that wasn't listed", read(log) == ["0 Yes", "1 Yes"], read(log))

    # keys that land while a prompt is being drawn are lost (2.1.357, seen live): they go again, never into the next prompt
    D = "q9-deaf"
    for lost in (1, 2):
        log = up(D, [{**p, "deaf": lost} for p in deletes()[:1]] + deletes()[1:])
        S.forget()
        w = (S.look(D) or {}).get("waiting") or {}
        ok, why = S.answer(D, w.get("sig"), next((o["n"] for o in w.get("options") or [] if o["role"] == "yes"), None))
        time.sleep(1)
        check(f"{lost} lost key(s): Yes still lands, once", ok and read(log) == ["0 Yes"], (ok, why, read(log)))
    twin = deletes(options=("Yes", "No"))
    twin = [{**twin[0], "id": i} for i in ("t1", "t2")]
    CALLS_WAS, CALLS[:] = list(CALLS), [("t1", "CV drafts"), ("t2", "CV drafts")]
    for t in twin:
        t["head"] = HEAD.replace('"{i}"', '"t1"').format(t="CV drafts")
    log = up(D, twin, same_slug=True)
    CALLS[:] = CALLS_WAS
    S.forget()
    w = (S.look(D) or {}).get("waiting") or {}
    ok, why = S.answer(D, w.get("sig"), next((o["n"] for o in w.get("options") or [] if o["role"] == "yes"), None))
    time.sleep(1)
    check("two prompts that read alike: one tap answers one", ok and read(log) == ["0 Yes"], (ok, why, read(log)))
    tmux("kill-session", "-t", f"={D}")
    check("a question reads as the question, not as its tool", S.plain("AskUserQuestion", {"questions": [{"question": "Which one?"}]}) == "Which one?")

    M = "q9-between"
    # a prompt that comes up between a message being typed and its Enter: that Enter would press the marked option, a Yes
    log = up(M, deletes(options=("Yes", "No"))[:1], trap=True)
    check("a prompt that comes up while a message is typed isn't answered by the message's Enter",
          opq.type_into(M, "carry on") is True and S.waiting(M) and not read(log), read(log))
    S.forget()
    w = (S.look(M) or {}).get("waiting") or {}
    S.answer(M, w.get("sig"), next((o["n"] for o in w.get("options") or [] if o["role"] == "yes"), None))
    con7 = opq.db()
    con7.execute("INSERT INTO tasks(id, title, status, session, created_at, updated_at) VALUES (9,'x','running',?,?,?)", (M, opq.now(), opq.now()))
    con7.commit()
    check("… and the message goes, once, when the prompt is answered",
          wait_for(lambda: S.prompts(con7, fresh=True) is not None and "typed: carry on" in read(log)) and read(log) == ["0 Yes", "typed: carry on"], read(log))

    up(N, deletes(), stubborn=True)
    S.forget()
    w = (S.look(N) or {}).get("waiting") or {}
    ok, why = S.answer(N, w.get("sig"), 2)
    check("a prompt that doesn't take the key: said, not claimed", not ok and "still" in why, (ok, why))

    log = up(N, [{"head": " Something new", "question": "Pick with the mouse", "options": ["◇ one", "◇ two"], "at": 9, "raw": True}])
    S.STILL_WAITING = 0.2
    S.forget(); S.look(N); time.sleep(0.4); S.forget()
    w = (S.look(N) or {}).get("waiting") or {}
    check("an unknown prompt still shows, with its last lines", w.get("kind") == "unknown" and "Pick with the mouse" in w.get("prompt", "") and not w.get("options"), w)
    check("… and nothing is typed into it", opq.type_into(N, "hello") is False and not read(log), read(log))
finally:
    tmux("kill-session", "-t", f"={N}")
    tmux("kill-session", "-t", "=q9-between")

print("FAILED" if fails else "all ok", fails or "")
sys.exit(1 if fails else 0)
