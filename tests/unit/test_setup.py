#!/usr/bin/env python3
"""setup.sh's pieces, without services or a real claude: answers → settings, the settings file (written once, never
overwriting a set line), the gate hook (added once, the unpackaged install's one replaced, removed cleanly, backups),
templates (no placeholder left, notebook and OPERATOR.md never rewritten), --plan writing nothing, adopt detection,
and the install / uninstall cycle with SERVICES=off and START=off. Run in a sandbox (tests/run-unit.sh): HOME is a
throwaway folder."""
from __future__ import annotations
import os as _o, pwd as _pw, sys as _s  # #430 home guard: tests write fake logins under HOME, so never a real one
_h, _sb = _o.path.realpath(_o.environ.get("HOME") or "/nonexistent"), _o.path.realpath(_o.environ.get("SANDBOX") or "/nonexistent")
if not _o.environ.get("SANDBOX") or not (_h + "/").startswith(_sb + "/") or _h == _o.path.realpath(_pw.getpwuid(_o.getuid()).pw_dir):
    raise SystemExit("REFUSING to run %s: it writes fake logins under HOME (%s). Run it in a sandbox: tests/sandbox.sh python3 %s (or tests/run-unit.sh <name>)" % (_s.argv[0], _h, _s.argv[0]))

import json
import os
import re
import subprocess
import sys
from pathlib import Path

HOME = Path.home()
ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "skills/varys/scripts"
assert "godfather-tests" in str(HOME) or os.environ.get("SANDBOX"), "run me through tests/run-unit.sh (a throwaway HOME)"
sys.path.insert(0, str(SCRIPTS))
fails = 0


def check(name, got, want=True):
    global fails
    if got != want:
        fails += 1
        print(f"FAIL {name}: got {got!r}, want {want!r}")
    else:
        print(f"ok   {name}")


# A machine: two Claude accounts with a login, one without; a project folder; a stand-in claude on the PATH.
for d in (".claude", ".claude2", ".claude-old"):
    (HOME / d).mkdir(parents=True, exist_ok=True)
(HOME / ".claude/.credentials.json").write_text(json.dumps({"claudeAiOauth": {"accessToken": "x", "expiresAt": 9e12}}))
(HOME / ".claude2/.claude.json").write_text(json.dumps({"oauthAccount": {"emailAddress": "a@example.com"}}))
(HOME / "src").mkdir()
(HOME / ".local/bin").mkdir(parents=True)
fake = HOME / ".local/bin/claude"
fake.write_text((ROOT / "tests/fakes/claude").read_text())
fake.chmod(0o755)
os.environ["PATH"] = f"{HOME / '.local/share/varys-app/bin'}:{HOME / '.local/bin'}:{os.environ['PATH']}"  # Varys: its bin first
(HOME / ".claude/settings.json").write_text(json.dumps({"theme": "dark", "hooks": {"PermissionRequest": [
    {"matcher": "*", "hooks": [{"type": "command", "command": 'python3 "/x/.claude/skills/varys/scripts/q-gate" permission',
                                "_managedBy": "varys"}]},
    {"matcher": "Bash", "hooks": [{"type": "command", "command": "my-own-hook"}]}]}}, indent=2))

import varys_setup as gs  # noqa: E402
import opq  # noqa: E402

# ── answers → settings ──
found = gs.find_accounts()
check("accounts with a login are found, ~/.claude first", found, [str(HOME / ".claude"), str(HOME / ".claude2")])
d = gs.defaults()
check("default ACCOUNTS names them main, second", d["ACCOUNTS"], "main=~/.claude,second=~/.claude2")
check("default project folder is ~/src", d["PROJECTS"], "~/src")
st = gs.settings_from({**d, "PROJECTS": "~/src,~/other"})
check("the first account keeps its last 10%", (st["LAUNCH_CAP"], st["HARD_CAP"]), ("main=85,second=90", "main=90,second=95"))
check("TRUST_DIRS = the projects + the queue's folder", st["TRUST_DIRS"], "~/src,~/other,~/.local/share/varys")
check("Varys runs on the first account", st["GODFATHER_ACCOUNT"], "main")
check("no days off by default (#53)", d.get("OFF_DAYS"), "")
check("days off are asked, Sat,Sun suggested", any(k == "OFF_DAYS" and "Sat,Sun" in q for k, q in gs.QUESTIONS), True)
check("days off are written as names", gs.settings_from({**d, "OFF_DAYS": "sat sun"})["OFF_DAYS"], "Sat,Sun")
check("blank days off: none", gs.settings_from({**d, "OFF_DAYS": ""})["OFF_DAYS"], "")
# ── #59 Who are you?: one question in place of the manner question; a preset, or your own words ──
qs = dict(gs.QUESTIONS)
check("setup asks who you are, naming the three presets", "WHO" in qs and all(x in qs["WHO"] for x in ("Engineer", "Product person", "Productivity")), True)
check("… and no longer asks the manner on its own", "PERSONA" in qs, False)
for who, want in (("productivity", ("productivity", "saffron", "warm", "plainest")), ("Product person", ("product", "harbour", "plain", "plain")),
                  ("engineer", ("engineer", "paper", "terse", "technical"))):
    st = gs.settings_from({**d, "WHO": who})
    check(f"WHO={who}: preset, theme, voice, language", tuple(st.get(k) for k in ("PRESET", "THEME", "VOICE", "REGISTER")), want)
st = gs.settings_from({**d, "WHO": "I write curricula; keep it simple"})
check("WHO in your own words: own, with them as the voice; the language left plain",
      (st.get("PRESET"), st.get("VOICE"), st.get("VOICE_OWN"), st.get("REGISTER")), ("own", "own", "I write curricula; keep it simple", None))
st = gs.settings_from(d)
check("no answer: no preset (the dashboard asks)", [k for k in ("PRESET", "THEME", "VOICE", "REGISTER") if k in st], [])
a_yes, given_yes = gs.gather(None, True)
check("--yes leaves WHO unanswered", (a_yes["WHO"], "WHO" in given_yes), ("", False))
st = gs.settings_from({**d, "PERSONA": "formal"})
check("an older answers file's PERSONA still works (the voice)", (st.get("VOICE"), st.get("PRESET")), ("formal", None))
try:
    gs.validate({**d, "WHO": "two\nlines"})
    check("WHO on two lines is refused", False)
except SystemExit:
    check("WHO on two lines is refused", True)
for bad in ({"OFF_HOURS": "7pm"}, {"TRACKER": "jira"}, {"OFF_DAYS": "funday"}):
    try:
        gs.validate({**d, **bad})
        check(f"{bad} is refused", False)
    except SystemExit:
        check(f"{bad} is refused", True)

# ── #133: Tailscale is gone; an older answers file that still says TAILSCALE=… is taken quietly, the key dropped ──
check("no TAILSCALE answer any more", "TAILSCALE" in gs.defaults(), False)
check("… and none asked", any(k == "TAILSCALE" for k, _ in gs.QUESTIONS), False)
old_ans = HOME / "old-answers.conf"
old_ans.write_text("NAME=Robin\nTAILSCALE=on\n")
try:
    a_old, given_old = gs.gather(str(old_ans), True)
    check("an older answers file with TAILSCALE=on is taken (#133)", True)
    check("… the key dropped, quietly", ("TAILSCALE" in a_old, "TAILSCALE" in given_old, a_old["NAME"]), (False, False, "Robin"))
except SystemExit as e:
    check(f"an older answers file with TAILSCALE=on is taken (#133): {e}", False)


def setup(*args, answers: dict | None = None) -> subprocess.CompletedProcess:
    cmd = [str(ROOT / "setup.sh"), *args]
    if answers is not None:
        f = HOME / "answers.conf"
        f.write_text("".join(f"{k}={v}\n" for k, v in answers.items()))
        cmd += ["--answers", str(f), "--any-branch"]  # updates here run from whatever branch is checked out (#35)
    return subprocess.run(cmd, capture_output=True, text=True, timeout=300, stdin=subprocess.DEVNULL)


ANS = {"NAME": "Robin", "PROJECTS": "~/src", "WHO": "productivity", "OFF_HOURS": "20:00-06:00", "OFF_DAYS": "Sat,Sun", "SERVICES": "off",
       "START": "off", "UI_PORT": "28771", "BYPASS_ACCEPTED": "on", "APP_ICON": "on"}
DESKTOP = HOME / ".local/share/applications/varys.desktop"   # the desktop app (#51)
AUTOSTART = HOME / ".config/autostart/varys.desktop"
check("no desktop in the sandbox: the icon is off by default", gs.defaults()["APP_ICON"], "off")
check("the window at login is off by default", gs.defaults()["APP_AUTOSTART"], "off")
try:
    gs.validate({**d, "APP_ICON": "yes"})
    check("APP_ICON=yes is refused", False)
except SystemExit:
    check("APP_ICON=yes is refused", True)

# ── macOS: the launchd agents are valid property lists (plutil -lint checks them again on a real Mac in CI) ──
import plistlib  # noqa: E402
for label, (script, interval) in gs.LAUNCHD.items():
    pl = plistlib.loads(gs.plist(label, script, interval).encode())
    check(f"{label}: a valid plist naming its script", pl["Label"] == label and pl["ProgramArguments"][1].endswith(script), True)
    check(f"{label}: {'every 3 minutes' if interval else 'kept alive'}", pl.get("StartInterval") == interval if interval else pl.get("KeepAlive") is True, True)
    check(f"{label}: its sessions outlive it", pl.get("AbandonProcessGroup"), True)
units = gs.systemd_units("28771")
check("systemd: the tick and the dashboard run from app/current", all("app/current/skills/varys/scripts/" in units[u]
      for u in ("varys.service", "varys-ui.service")), True)
check("systemd: the tick never takes the sessions down with it", "KillMode=process" in units["varys.service"], True)

# ── --plan writes nothing ──
r = setup("--plan", answers=ANS)
check("--plan exits 0", r.returncode, 0)
check("--plan wrote no settings", opq.CONFIG_FILE.exists(), False)
VBIN = HOME / ".local/share/varys-app/bin"  # Varys: its own commands; you type vq and varys from ~/.local/bin
check("--plan linked no command", (VBIN / "q").exists() or (HOME / ".local/bin/vq").exists(), False)
check("--plan left the hooks alone", "varys" in (HOME / ".claude/settings.json").read_text(), True)
check("--plan names the desktop app step", "Desktop app: a Varys icon in your app launcher" in r.stdout, True)
check("--plan wrote no launcher entry", DESKTOP.exists(), False)
r = setup("--plan", answers={**ANS, "TAILSCALE": "on"})
check("--plan with an older TAILSCALE=on answer: exits 0, the old key not echoed (#133; the phone link is REMOTE now, #197)",
      (r.returncode, "TAILSCALE" in (r.stdout + r.stderr)), (0, False))

# ── #197: REMOTE=tailscale (the phone link), the default: the one forward, never Funnel, nothing done in a plan; logged out,
# it names the operator's one login step and changes nothing. A stand-in tailscale (this computer's own is never asked;
# tests/sandbox.sh has one more, logged out, for every other test).
import json as _json  # noqa: E402
fakebin = HOME / "fakebin"
fakebin.mkdir(exist_ok=True)
(fakebin / "tailscale").write_text(f'#!/bin/sh\necho "$*" >> {HOME}/ts.log\ncase "$1 $2" in\n  "status --json") cat {HOME}/ts.json ;;\n'
                                   '  "serve status") echo "{}" ;;\nesac\n')
os.chmod(fakebin / "tailscale", 0o755)
(HOME / "ts.json").write_text(_json.dumps({"BackendState": "Running", "CertDomains": ["pc.tail9.ts.net"], "Self": {"DNSName": "pc.tail9.ts.net.", "UserID": 1},
                                           "User": {"1": {"LoginName": "robin@example.com"}}}))
_path = os.environ["PATH"]
os.environ["PATH"] = f"{fakebin}:{_path}"
try:
    check("REMOTE is tailscale by default (on wherever Tailscale is logged in)", gs.defaults()["REMOTE"], "tailscale")
    r = setup("--plan", answers=ANS)
    out = r.stdout + r.stderr
    check("--plan, no REMOTE answer: the phone link step, the one forward on 443 to the dashboard, no code (#197)",
          (r.returncode, "Phone link: your tailnet name" in out, "would have started the forward: tailscale serve --bg --https=443 http://127.0.0.1:28771" in out,
           "would be on: https://pc.tail9.ts.net" in out, "signed in as robin@example.com: no code" in out), (0, True, True, True, True))
    r = setup("--plan", answers={**ANS, "REMOTE": "off"})
    check("--plan with REMOTE=off: the step says off, no forward", ("Phone link: off (REMOTE=off)" in r.stdout, "serve --bg" in r.stdout), (True, False))
    check("… never Funnel, and a plan runs no serve", ("funnel" in out.lower(), "serve --bg" in ((HOME / "ts.log").read_text() if (HOME / "ts.log").exists() else "")),
          (False, False))
    (HOME / "ts.json").write_text(_json.dumps({"BackendState": "NeedsLogin", "Self": {}, "User": None}))
    r = setup("--plan", answers={**ANS, "REMOTE": "tailscale"})
    check("… logged out: it names the operator's one login step", "sudo tailscale up --operator=$USER" in r.stdout, True)
    try:
        gs.validate({**d, "REMOTE": "wireguard"})
        check("REMOTE=wireguard is refused", False)
    except SystemExit:
        check("REMOTE=wireguard is refused", True)
finally:
    os.environ["PATH"] = _path

# ── install ──
r = setup(answers=ANS)
check("install exits 0", r.returncode, 0)
if r.returncode:
    print(r.stdout[-2000:], r.stderr[-2000:])
cfg = opq.CONFIG_FILE.read_text()
check("settings: the answers are set", all(x in cfg for x in ("ACCOUNTS=main=~/.claude,second=~/.claude2", "OFF_HOURS=20:00-06:00", "\nOFF_DAYS=Sat,Sun",
                                                               "UI_PORT=28771", "TRUST_DIRS=~/src,")), True)
check("settings: every other default listed, commented", "# MEM_LAUNCH_PCT=18" in cfg and "# GATE_STAGING_OK_REPOS=" in cfg, True)
check("settings: memory in % of RAM (#57), no GB lines", all(f"# {k}=" in cfg for k in ("MEM_CRITICAL_PCT", "SESSION_MEM_HIGH_PCT",
      "SESSION_MEM_MAX_PCT", "SESSION_SWAP_MAX_PCT", "QUEUE_MEM_HIGH_PCT", "QUEUE_MEM_MAX_PCT")) and "MEM_LAUNCH_GB" not in cfg, True)
gf = opq.GODFATHER_DIR
check("no placeholder left in Varys's files", any("@@" in (gf / f).read_text() for f in ("CLAUDE.md", "NOTEBOOK.md", "OPERATOR.md")), False)
op = (gf / "OPERATOR.md").read_text()
check("WHO=productivity: OPERATOR.md has the block, its Language line plainest", "godfather:personalise:begin" in op and "- Language: Plainest" in op, True)
check("… and its manner section points at the block", opq.TALK_LINES["block"] in op, True)
setcfg = opq._read_kv(opq.CONFIG_FILE)
check("WHO=productivity: Saffron, warm, plainest", tuple(setcfg.get(k) for k in ("PRESET", "THEME", "VOICE", "REGISTER")),
      ("productivity", "saffron", "warm", "plainest"))
check("… so the dashboard doesn't ask", opq.who()["ask"], False)
import importlib.util  # noqa: E402
from importlib.machinery import SourceFileLoader  # noqa: E402
sys.argv = ["q-dispatch"]
_ld = SourceFileLoader("qdispatch", str(SCRIPTS / "q-dispatch"))
qd = importlib.util.module_from_spec(importlib.util.spec_from_loader("qdispatch", _ld))
_ld.exec_module(qd)
_con = opq.db()
_con.execute("INSERT INTO tasks(title, body, status, created_at, updated_at) VALUES ('Demo', 'Demo', 'inbox', 1, 1)")
_t = opq.get_task(_con, _con.execute("SELECT max(id) FROM tasks").fetchone()[0])
for b in ("planner-brief.md", "worker-brief.md"):
    s = qd.fill(b, _t, _con)
    check(f"a new {b} carries the plainest instruction", opq.REGISTERS["plainest"]["brief"] in s and "@@" not in s, True)
_con.execute("DELETE FROM tasks")
gfs = json.loads((gf / ".claude/settings.json").read_text())
md = gfs["hooks"].get("MessageDisplay") or [{"hooks": [{}]}]
check("#312: Varys's own settings carry the live-reply hook, async", md[0]["hooks"][0].get("async") is True and "varys-live-hook" in md[0]["hooks"][0].get("command", ""), True)
check("… and a task's (worker) settings never do", "MessageDisplay" not in opq.WORKER_SETTINGS.read_text(), True)
check("the notebook starts with an unticked first run", "- [ ] First run" in (gf / "NOTEBOOK.md").read_text(), True)
check("the notebook names the days off", "20:00–06:00, all day Sat, Sun" in (gf / "NOTEBOOK.md").read_text(), True)
check("Varys's files say nothing of Tailscale (#133)",
      [f for f in ("CLAUDE.md", "NOTEBOOK.md", "OPERATOR.md") if "tailscale" in (gf / f).read_text().lower()], [])
check("… and the dashboard is named on this computer", "Dashboard http://localhost:28771." in (gf / "NOTEBOOK.md").read_text(), True)
s1 = json.loads((HOME / ".claude/settings.json").read_text())
hooks = [h for g in s1["hooks"]["PermissionRequest"] for h in g["hooks"]]
check("the old install's gate hook is replaced, the user's own kept",
      sorted(h.get("_managedBy", h["command"]) for h in hooks), ["godfather", "my-own-hook"])
check("the gate hook goes through app/current", "varys-app/app/current/" in next(h["command"] for h in hooks if h.get("_managedBy")), True)
check("their other settings are kept", s1.get("theme"), "dark")
check("bypass accepted (they said yes)", s1.get("skipDangerousModePermissionPrompt"), True)
check("a backup beside it", any(p.name.startswith("settings.json.bak-varys-") for p in (HOME / ".claude").iterdir()), True)
check("the second account has the hook too", "q-gate" in (HOME / ".claude2/settings.json").read_text(), True)
check("q links through app/current", "varys-app/app/current/" in os.readlink(VBIN / "q"), True)
check("vq (yours) links to q through app/current", os.readlink(HOME / ".local/bin/vq").endswith("varys-app/app/current/skills/varys/scripts/q"), True)
check("varys (yours) links to the godfather command", os.readlink(HOME / ".local/bin/varys").endswith("/scripts/varys"), True)
check("never q or godfather in ~/.local/bin (upstream's names)", (HOME / ".local/bin/q").exists() or (HOME / ".local/bin/godfather").exists(), False)
check("the skills are linked into the account", (HOME / ".claude/skills/varys/SKILL.md").exists(), True)
check("the queue exists", opq.DB_PATH.exists(), True)
check("q runs", subprocess.run(["q", "status"], capture_output=True, text=True).returncode, 0)
check("the launcher entry runs varys open", f"Exec={VBIN}/varys open" in DESKTOP.read_text(), True)
check("…with its icon in hicolor", (HOME / ".local/share/icons/hicolor/256x256/apps/varys.png").exists(), True)
check("…and no window at login (not asked)", AUTOSTART.exists(), False)
check("the answer is kept in the settings", "APP_ICON=on" in opq.CONFIG_FILE.read_text(), True)

# ── a re-run with other answers changes nothing that is set ──
(gf / "NOTEBOOK.md").write_text("my notes\n")
before = opq.CONFIG_FILE.read_text()
r = setup(answers={**ANS, "OFF_HOURS": "21:00-05:00", "WHO": "engineer"})
check("re-run exits 0", r.returncode, 0)
check("re-run: the notebook is untouched", (gf / "NOTEBOOK.md").read_text(), "my notes\n")
check("re-run: a set line isn't changed", opq.CONFIG_FILE.read_text(), before)
check("re-run: still one gate hook", (HOME / ".claude/settings.json").read_text().count("q-gate"), 1)
check("re-run: OPERATOR.md untouched (still plainest)", (gf / "OPERATOR.md").read_text(), op)
# an install from before #133 whose notebook says the dashboard is on their devices over Tailscale: the update drops
# just those words (setup wrote them), and nothing else in the notebook changes
OLD_NB = ("# Notebook\n- Computer: Linux, systemd services. Dashboard http://localhost:28771 (and on their devices over Tailscale).\n"
          "- my own line about Tailscale stays\n")
(gf / "NOTEBOOK.md").write_text(OLD_NB)
r = setup("--plan", answers=ANS)
check("plan: the old words are named, the notebook not yet changed",
      ("NOTEBOOK.md: drop \" (and on their devices over Tailscale)\"" in r.stdout, (gf / "NOTEBOOK.md").read_text()), (True, OLD_NB))
r = setup(answers=ANS)
check("update: the setup-written Tailscale words dropped, the rest kept (#133)", (r.returncode, (gf / "NOTEBOOK.md").read_text()),
      (0, OLD_NB.replace(" (and on their devices over Tailscale)", "")))
r = setup(answers=ANS)
check("… and a second update leaves it as it is", (gf / "NOTEBOOK.md").read_text(), OLD_NB.replace(" (and on their devices over Tailscale)", ""))
(gf / "NOTEBOOK.md").write_text("my notes\n")
# an older config's GB lines (#57) stay as they are; the update says what they come to as a share of this machine's RAM
opq.CONFIG_FILE.write_text(opq.CONFIG_FILE.read_text() + "MEM_LAUNCH_GB=6\nMEM_CRITICAL_GB=4\n")
before = opq.CONFIG_FILE.read_text()
r = setup(answers=ANS)
check("re-run with GB lines: kept", (r.returncode, opq.CONFIG_FILE.read_text() == before), (0, True))
check("… and their % shown", bool(re.search(r"MEM_LAUNCH_GB=6 is kept: \d+(\.\d)?% of this computer's [\d.]+ GB", r.stdout))
      and "MEM_CRITICAL_GB=4 is kept" in r.stdout and "MEM_LAUNCH_PCT" in r.stdout, True)
if "is kept:" not in r.stdout:
    print(r.stdout[-1500:])

# ── status ──
r = setup("--status")
check("--status names the installed version", "installed" in r.stdout and "0." in r.stdout, True)
check("--status says the icon is there", "app         icon yes" in r.stdout, True)

# ── adopt needs an unpackaged install ──
r = setup("--adopt", "--plan")
check("--adopt refuses when there's nothing to adopt", r.returncode != 0 and "no unpackaged install" in (r.stdout + r.stderr), True)

# ── uninstall ──
r = setup("--uninstall")
check("uninstall exits 0", r.returncode, 0)
check("uninstall: q gone", (VBIN / "q").exists(), False)
check("uninstall: vq and varys gone", (HOME / ".local/bin/vq").is_symlink() or (HOME / ".local/bin/varys").is_symlink(), False)
check("uninstall: hook gone, the user's own kept", json.loads((HOME / ".claude/settings.json").read_text())["hooks"]["PermissionRequest"][0]["hooks"][0]["command"], "my-own-hook")
check("uninstall: the skill links gone", (HOME / ".claude/skills/varys").is_symlink(), False)
check("uninstall: the launcher entry gone", DESKTOP.exists(), False)
check("uninstall: its icons gone", list((HOME / ".local/share/icons/hicolor").glob("*/apps/varys.png")), [])
check("uninstall: queue, notebook and settings kept", opq.DB_PATH.exists() and (gf / "NOTEBOOK.md").exists() and opq.CONFIG_FILE.exists(), True)

# ── #59: the question skipped (an answers file without WHO): plain words, and the dashboard asks ──
NOWHO = {k: v for k, v in ANS.items() if k != "WHO"}
opq.CONFIG_FILE.unlink()
(gf / "OPERATOR.md").unlink()
r = setup("--yes", answers=NOWHO)
check("skipped: install exits 0", r.returncode, 0)
setcfg = opq._read_kv(opq.CONFIG_FILE)
check("skipped: no preset or language set", [k for k in ("PRESET", "REGISTER") if k in setcfg], [])
w = opq.who()
check("skipped: plain words, and the dashboard asks", (w["register"], w["ask"]), ("plain", True))
op = (gf / "OPERATOR.md").read_text()
check("skipped: OPERATOR.md points at the block, Language: Plain", opq.TALK_LINES["block"] in op and "- Language: Plain" in op, True)

# ── #59: an update where OPERATOR.md was written by hand: own and technical, the file untouched, never asked ──
HAND = ('# The operator: standing rules\n\n## Who they are\n- Robin.\n\n## How I talk to them\n- Address them as "sir". '
        "Varys's manner: a composed, loyal consigliere.\n- Short and decidable.\n")
opq.CONFIG_FILE.unlink()
r = setup("--yes", answers=NOWHO)
(gf / "OPERATOR.md").write_text(HAND)
setcfg = opq._read_kv(opq.CONFIG_FILE)
check("(a fresh one first: unset)", "PRESET" in setcfg, False)
r = setup(answers=NOWHO)
check("hand-written: update exits 0", r.returncode, 0)
setcfg = opq._read_kv(opq.CONFIG_FILE)
check("hand-written: own and technical added", (setcfg.get("PRESET"), setcfg.get("REGISTER")), ("own", "technical"))
check("hand-written: OPERATOR.md byte-identical", (gf / "OPERATOR.md").read_text(), HAND)
check("hand-written: never asked", opq.who()["ask"], False)
r = setup("--uninstall")
check("uninstall again exits 0", r.returncode, 0)

print(f"{fails} failure(s)" if fails else "setup ok")
sys.exit(1 if fails else 0)
