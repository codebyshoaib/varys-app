#!/usr/bin/env python3
"""#43 Phase 6: personalise. One theme file every page loads (/theme.css): five templates, each with a light and a dark
side, plus the operator's own; nothing below 4.5:1 contrast. Varys's name, icon and voice, and how the operator and
Varys address each other, as settings written into a generated block of OPERATOR.md (replaced, never duplicated).
Against a throwaway config. Run: tests/sandbox.sh python3 tests/test_personalise.py"""
import os as _o, pwd as _pw, sys as _s  # #430 home guard: tests write fake logins under HOME, so never a real one
_h, _sb = _o.path.realpath(_o.environ.get("HOME") or "/nonexistent"), _o.path.realpath(_o.environ.get("SANDBOX") or "/nonexistent")
if not _o.environ.get("SANDBOX") or not (_h + "/").startswith(_sb + "/") or _h == _o.path.realpath(_pw.getpwuid(_o.getuid()).pw_dir):
    raise SystemExit("REFUSING to run %s: it writes fake logins under HOME (%s). Run it in a sandbox: tests/sandbox.sh python3 %s (or tests/run-unit.sh <name>)" % (_s.argv[0], _h, _s.argv[0]))
import os
import subprocess
import sys
import tempfile
from pathlib import Path

T = Path(tempfile.mkdtemp())
os.environ.update(OPQ_DB=f"{T}/q.db", OPQ_STATE=f"{T}/state", OPQ_CONFIG=f"{T}/config", OPQ_DATA=str(T), OPQ_NO_KICK="1")
for k in ("OPQ_ROLE", "OPQ_TASK", "OPQ_SESSION", "OPQ_UNATTENDED"):
    os.environ.pop(k, None)
Path(f"{T}/config").write_text(f"ACCOUNTS=main={T}/main\n")
(T / "godfather").mkdir()
OP = T / "godfather" / "OPERATOR.md"
OP.write_text("# The operator: standing rules\n\n## Who they are\n- Sam.\n\n## Their rules\n- never deploy on Fridays\n")
HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
import opq  # noqa: E402

fails = 0


def check(name, ok, got=None):
    global fails
    if not ok:
        fails += 1
        print(f"FAIL {name}" + (f": got {got!r}" if got is not None else ""))


def q(*args, env=None):
    return subprocess.run([sys.executable, str(HERE / "q"), *args], capture_output=True, text=True, env={**os.environ, **(env or {})})


# contrast, WCAG 2
check("black on white is 21:1", round(opq.contrast("#000000", "#ffffff"), 1) == 21.0, opq.contrast("#000000", "#ffffff"))
check("#777 on white is under 4.5", opq.contrast("#777777", "#ffffff") < 4.5, opq.contrast("#777777", "#ffffff"))
check("the same colour is 1:1", round(opq.contrast("#3860c1", "#3860c1"), 2) == 1.0)

# the templates
names = [t["key"] for t in opq.THEMES]
check("five templates", len(names) == 5 and names[0] == "paper", names)
for t in opq.THEMES:
    for side in ("light", "dark"):
        bad = opq.theme_problems(t[side])
        check(f"{t['key']} {side} passes 4.5:1", not bad, bad)
check("the default looks as today: no overrides", opq.theme_css(opq.config()).strip() == "", opq.theme_css(opq.config())[:200])

# your own
low = {"bg": "#ffffff", "panel": "#ffffff", "ink": "#1d1f24", "accent": "#7ab8ff", "accent_ink": "#ffffff", "muted": "#6b7079"}
bad = opq.theme_problems(low)
check("an own theme below 4.5:1 is refused, naming the pair", any("button text on the accent" in b for b in bad), bad)
r = q("personalise", "--theme", "own", "--own", ",".join(f"{k}={v}" for k, v in low.items()))
check("q personalise refuses it", r.returncode != 0 and "4.5" in (r.stdout + r.stderr), r.stdout + r.stderr)
good = {**low, "accent": "#1f5bb5"}
r = q("personalise", "--theme", "own", "--own", ",".join(f"{k}={v}" for k, v in good.items()))
check("a good own theme is taken", r.returncode == 0 and opq.config().get("THEME") == "own", r.stdout + r.stderr)
css = opq.theme_css(opq.config())
check("… and the theme file sets its tokens", "--accent: #1f5bb5" in css and "--bg: #ffffff" in css, css[:300])
r = q("personalise", "--theme", "harbour")
css = opq.theme_css(opq.config())
check("a template: a light side and a dark side", "prefers-color-scheme: dark" in css and "--bg: #e8eef3" in css, css[:400])
r = q("personalise", "--theme", "nope")
check("an unknown template is refused", r.returncode != 0)

# how we address each other
p = opq.persona()
check("defaults: the Operator, they/them, Varys", (p["call_user"], p["pronouns"], p["call_gf"], p["name"]) == ("the Operator", "they/them", "Varys", "Varys"), p)
r = q("personalise", "--call-me", "sir", "--pronouns", "he/him", "--call-you", "Don", "--name", "Don", "--icon", "D", "--voice", "warm")
check("q personalise sets the forms of address", r.returncode == 0, r.stdout + r.stderr)
text = OP.read_text()
check("… into a generated block of OPERATOR.md", "godfather:personalise:begin" in text and "Call the operator: sir" in text and "he/him" in text
      and "They call you: Don" in text, text)
check("… keeping the rest of it", "never deploy on Fridays" in text and "- Sam." in text, text)
q("personalise", "--call-me", "Sam")
text = OP.read_text()
check("a change replaces the block, never a second one", text.count("godfather:personalise:begin") == 1 and "Call the operator: Sam" in text
      and "Call the operator: sir" not in text, text)
check("the dashboard name follows", opq.config().get("DISPLAY_NAME") == "Don" and opq.persona()["icon"] == "D")
r = q("personalise", "--icon", "TOOLONG")
check("an icon is one or two characters", r.returncode != 0, r.stdout)
r = q("personalise", "--call-me", "x", env={"OPQ_ROLE": "worker", "OPQ_TASK": "1"})
check("a worker can't change it", r.returncode != 0, r.stdout)
r = q("personalise")
check("q personalise alone shows it all", "Don" in r.stdout and "harbour" in r.stdout and "Sam" in r.stdout, r.stdout)

# ── #59 Who are you? presets: a costume (theme), a personality (voice) and a language level ─────────────────────
# A fresh install: the settings say nothing about it, OPERATOR.md is the one setup writes.
Path(f"{T}/config").write_text(f"ACCOUNTS=main={T}/main\n")
TPL = (HERE / "godfather-OPERATOR.md").read_text()


def setup_operator_md(talk: str) -> str:
    return TPL.replace("@@DATE@@", "2026-11-07").replace("@@NAME@@", "Sam").replace("@@PERSONA@@", talk)


OP.write_text(setup_operator_md(opq.TALK_LINES["block"]))
check("three presets, in order", list(opq.PRESETS) == ["engineer", "product", "productivity"], list(opq.PRESETS))
check("engineer: paper, terse, technical", [opq.PRESETS["engineer"][k] for k in ("theme", "voice", "register")] == ["paper", "terse", "technical"])
check("product person: harbour, plain, plain", [opq.PRESETS["product"][k] for k in ("theme", "voice", "register")] == ["harbour", "plain", "plain"])
check("productivity: saffron, warm, plainest", [opq.PRESETS["productivity"][k] for k in ("theme", "voice", "register")] == ["saffron", "warm", "plainest"])
check("three language levels", list(opq.REGISTERS) == ["technical", "plain", "plainest"], list(opq.REGISTERS))
w = opq.who()
check("never asked: no preset, plain words, the dashboard asks", (w["preset"], w["register"], w["ask"], w["adopted"]) == (None, "plain", True, False), w)

# picking a preset sets the theme, the voice and the language; the name and the forms of address stay
q("personalise", "--call-me", "Sam", "--name", "Don")
OP_BEFORE = OP.read_text()
r = q("personalise", "--who", "productivity")
cfg = opq.config()
check("q personalise --who productivity", r.returncode == 0, r.stdout + r.stderr)
check("… sets Saffron, warm, plainest and the preset", (cfg.get("PRESET"), cfg.get("THEME"), cfg.get("VOICE"), cfg.get("REGISTER"))
      == ("productivity", "saffron", "warm", "plainest"), {k: cfg.get(k) for k in ("PRESET", "THEME", "VOICE", "REGISTER")})
check("… keeps the name and how you address each other", (opq.persona()["name"], opq.persona()["call_user"]) == ("Don", "Sam"), opq.persona())
check("… and the dashboard stops asking", opq.who()["ask"] is False, opq.who())
text = OP.read_text()
check("the block gains a Language line, plainest", "- Language: Plainest" in text and "What you need to do" in text, text[-1200:])
check("… and says who they are", "Productivity" in text, text[-1200:])
check("still one block, the rest kept", text.count("godfather:personalise:begin") == 1 and "## Their rules" in text, text)
blk = opq.persona_block(opq.persona())
for lvl in opq.REGISTERS:
    b = opq.persona_block({**opq.persona(), "register": lvl})
    check(f"the block's Language line follows the level: {lvl}", f"- Language: {opq.REGISTERS[lvl]['name']}" in b, b)

# a message tells the running Varys to read the block again (it reads OPERATOR.md only at its start)
con = opq.db()
msgs = [m["text"] for m in con.execute("SELECT text FROM messages WHERE source='personalise' AND delivered_at IS NULL")]
check("a message for Varys to re-read the block", msgs and "OPERATOR.md" in msgs[-1] and "Plainest" in msgs[-1], msgs)
con.execute("UPDATE messages SET delivered_at=1")
q("personalise", "--language", "plain", env={"OPQ_ROLE": "godfather"})
check("… but not when Varys made the change itself",
      not con.execute("SELECT count(*) FROM messages WHERE source='personalise' AND delivered_at IS NULL").fetchone()[0])

# one edit to the theme, the voice or the language makes it your own
cfg = opq.config()
check("--language alone is taken and the preset becomes own", (cfg.get("REGISTER"), cfg.get("PRESET")) == ("plain", "own"),
      {k: cfg.get(k) for k in ("PRESET", "REGISTER")})
q("personalise", "--who", "engineer")
check("--who engineer: paper, terse, technical", tuple(opq.config().get(k) for k in ("PRESET", "THEME", "VOICE", "REGISTER"))
      == ("engineer", "paper", "terse", "technical"))
q("personalise", "--call-me", "Sammy")
check("a name or form of address keeps the preset", opq.config().get("PRESET") == "engineer", opq.config().get("PRESET"))
q("personalise", "--theme", "dusk")
check("a theme edit makes it own", opq.config().get("PRESET") == "own", opq.config().get("PRESET"))
q("personalise", "--who", "product")
q("personalise", "--voice", "formal")
check("a voice edit makes it own", opq.config().get("PRESET") == "own")
r = q("personalise", "--who", "wizard")
check("an unknown preset is refused, naming them", r.returncode != 0 and "productivity" in (r.stdout + r.stderr), r.stdout + r.stderr)
r = q("personalise", "--language", "loud")
check("an unknown language is refused", r.returncode != 0 and "plainest" in (r.stdout + r.stderr), r.stdout + r.stderr)
r = q("personalise", "--who", "engineer", env={"OPQ_ROLE": "worker", "OPQ_TASK": "1"})
check("a worker can't pick one", r.returncode != 0)
r = q("personalise")
check("q personalise alone names the preset and the language", "own" in r.stdout and "language" in r.stdout.lower(), r.stdout)

# the language reaches the briefs: planner and worker, every level, nothing left unfilled
from importlib.machinery import SourceFileLoader  # noqa: E402
import importlib.util  # noqa: E402
sys.argv = ["q-dispatch"]
_ld = SourceFileLoader("qdispatch", str(HERE / "q-dispatch"))
qd = importlib.util.module_from_spec(importlib.util.spec_from_loader("qdispatch", _ld))
_ld.exec_module(qd)
r = q("add", "Add CSV export to reports")
tid = int(con.execute("SELECT max(id) FROM tasks").fetchone()[0])
t = opq.get_task(con, tid)
briefs = {}
for lvl in opq.REGISTERS:
    opq.set_config("REGISTER", lvl)
    for b in ("planner-brief.md", "worker-brief.md"):
        s = qd.fill(b, t, con)
        briefs[(lvl, b)] = s
        check(f"{b} at {lvl}: nothing left unfilled", "@@" not in s, [x for x in s.split() if "@@" in x])
for b in ("planner-brief.md", "worker-brief.md"):
    check(f"{b}, technical: today's brief, no reader section", "WHO READS WHAT YOU WRITE" not in briefs[("technical", b)])
    for lvl in ("plain", "plainest"):
        s = briefs[(lvl, b)]
        check(f"{b}, {lvl}: says who reads it, with an example", "WHO READS WHAT YOU WRITE" in s and opq.REGISTERS[lvl]["name"].lower() in s.lower()
              and "Example" in s and opq.REGISTERS[lvl]["brief"] in s, s[:600])
# #134: the report is a card (--outcome …) in plain words; the technical record goes in the details file
check("worker, plain: the report card in plain words, the record in the details file", all(x in briefs[("plain", "worker-brief.md")]
      for x in ("--outcome", "--details-file", "--ask", "--touches", "--option")))
check("worker, plainest: what was done, what's wrong, what they do", "what is wrong" in briefs[("plainest", "worker-brief.md")].lower()
      and "--details-file" in briefs[("plainest", "worker-brief.md")])
check("planner, plain: the premise, the steps and the plan card", all(x in briefs[("plain", "planner-brief.md")] for x in ("q premise", "--what", "--why")))
check("planner and worker get different words (what each one writes)",
      opq.register_brief("plain", "planner") != opq.register_brief("plain", "worker") and opq.register_brief("technical", "worker") == "")

# While you were away, in the level's words; the Slack DM says "you"
opq.set_config("REGISTER", "technical")
done = int(con.execute("SELECT max(id) FROM tasks").fetchone()[0])
con.execute("UPDATE tasks SET status='done', live='branch', report=?, finished_at=?, seen_at=NULL WHERE id=?",
            ("Reports can be saved as a spreadsheet; ready to try.\nDetails: branch q7-csv, PR #412.", opq.now() - 60, done))
q("add", "Plan something")
pid = int(con.execute("SELECT max(id) FROM tasks").fetchone()[0])
con.execute("UPDATE tasks SET status='plan_ready', plan_summary='x' WHERE id=?", (pid,))
d = opq.away_digest(con)
check("digest, technical, for Varys: today's words", "while they were away" in d and "live: branch" in d and "Needs them: 1 plan" in d, d)
d = opq.away_digest(con, person="you")
check("digest, technical, to the operator: you", "while you were away" in d and "Needs you: 1 plan" in d, d)
opq.set_config("REGISTER", "plain")
d = opq.away_digest(con, person="you")
check("digest, plain: no branch word, waiting on you", "while you were away" in d and "saved, not live yet" in d and "Waiting on you: 1 plan" in d
      and "live:" not in d and "Details" not in d, d)
sent = []
opq.tell_operator = lambda text: sent.append(text) or True
opq.kv_set(con, "presence", "away")
opq.kv_set(con, "away_since", opq.now() - 5 * 3600)
qd.away_digest_dm(con, {**opq.config(), "AWAY_DIGEST": "slack"}, "present")
check("the Slack DM speaks to you, never 'they'", sent and "you were away" in sent[0] and "they" not in sent[0].split("\n")[0], sent)
# … and the away DM about steps waiting on them: in plain words, the step's short ask instead of the command
q("add", "Put spreadsheet download live")
sid = int(con.execute("SELECT max(id) FROM tasks").fetchone()[0])
con.execute("UPDATE tasks SET status='running' WHERE id=?", (sid,))
WK = {"OPQ_ROLE": "worker", "OPQ_TASK": str(sid), "OPQ_SESSION": f"q{sid}-x"}
q("need", str(sid), "Turns the download on for everyone.", "--category", "production", "--ask", "Let everyone download reports as spreadsheets?",
  "--risk", "low", "--touches", "everyone who uses Reports", "--yes", "the Download button appears", "--undo", "we switch it off",
  "--cmd", "git merge q7-csv && ./deploy prod", env=WK)
q("done", str(sid), "--outcome", "The download is ready; it waits on your OK", "--report", "the step waits", env=WK)
opq.kv_set(con, "told_at", 0)
sent.clear()
qd.tell_operator(con, "away")
check("the away DM, plain: the step's plain ask, no command", sent and "Let everyone download reports as spreadsheets?" in sent[0]
      and "git merge" not in sent[0] and "q: approve" not in sent[0], sent)

# never asked: "Not now" waits a day
Path(f"{T}/config").write_text(f"ACCOUNTS=main={T}/main\n")
OP.write_text(setup_operator_md(opq.TALK_LINES["block"]))
opq.set_personalise(con, {"snooze": True}, "operator")
w = opq.who()
check("Not now: the dashboard doesn't ask for a day", w["ask"] is False and w["snooze_until"] and 23 * 3600 < w["snooze_until"] - opq.now() <= 24 * 3600, w)
opq.kv_set(con, "who_snooze_until", opq.now() - 1)
check("… and asks again after it", opq.who()["ask"] is True)

# the upgrade rule: an install whose OPERATOR.md was written by hand, or that set any persona key, is "own" and
# technical (never asked, nothing rewritten); one setup wrote and nobody changed is asked
HAND = ("# The operator: standing rules\n\nHow I work with the operator.\n\n## Who they are\n- Robin. Refer to them as \"the operator\".\n\n"
        "## How I talk to them\n- Address them as \"sir\". Varys's manner: a composed, loyal consigliere; courteous, dry, unhurried.\n"
        "- Short and decidable: what, why, options, my recommendation.\n\n## What they want from the queue\n- Both accounts busy.\n")
OP.write_text(HAND)
before = OP.read_bytes()
w = opq.who()
check("a hand-written OPERATOR.md: own, technical, never asked", (w["preset"], w["register"], w["ask"], w["adopted"]) == ("own", "technical", False, True), w)
check("… and the file is untouched", OP.read_bytes() == before)
for talk, name in ((opq.TALK_LINES["plain"], "plain"), (opq.TALK_LINES["formal"], "formal"), (opq.TALK_LINES["block"], "this version's")):
    OP.write_text(setup_operator_md(talk))
    check(f"setup's own OPERATOR.md ({name}) is not adopted", opq.adopted_own() is False)
OP.write_text(setup_operator_md("- Be brief; I'm a designer."))
check("own words given at setup: adopted", opq.adopted_own() is True)
OP.write_text(setup_operator_md(opq.TALK_LINES["plain"]))
opq.set_config("CALL_USER", "boss")
check("a persona key set on an older install: adopted", opq.adopted_own() is True)
OP.write_text(setup_operator_md(opq.TALK_LINES["block"]))
check("… but not on this version's (setup points at the block)", opq.adopted_own() is False)
Path(f"{T}/config").write_text(f"ACCOUNTS=main={T}/main\nDISPLAY_NAME=Varys\n")
OP.write_text(setup_operator_md(opq.TALK_LINES["plain"]))
check("DISPLAY_NAME=Varys (what setup always writes) isn't a persona key", opq.adopted_own() is False)
OP.unlink()
check("no OPERATOR.md yet: not adopted", opq.adopted_own() is False)
Path(f"{T}/config").write_text(f"ACCOUNTS=main={T}/main\nPRESET=product\n")
OP.write_text(HAND)
check("a preset set wins over the rule", opq.who()["preset"] == "product" and opq.who()["register"] == "plain", opq.who())

print("ok" if not fails else f"{fails} failed")
sys.exit(1 if fails else 0)
