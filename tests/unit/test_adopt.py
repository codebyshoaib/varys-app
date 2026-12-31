#!/usr/bin/env python3
"""setup.sh --adopt on a computer that ran Varys before the package: an varys skill folder whose
commands, hooks and units point into it, two accounts, a queue with work in it, a notebook and OPERATOR.md, a settings
file that sets only a few lines, and the session tools from a separate skill.

After the adopt: the queue, the notebook, OPERATOR.md are byte-identical; the settings file only gained the lines the
answers file gave that it didn't set (and, its OPERATOR.md being hand-written, PRESET=own and REGISTER=technical: #59);
commands, hooks and units point into the package; the old skill folder is in the
backup with a rollback script beside it, and its scripts path still works (sessions started before the switch keep
their hooks). Run in a sandbox (tests/run-unit.sh)."""
from __future__ import annotations
import os as _o, pwd as _pw, sys as _s  # #430 home guard: tests write fake logins under HOME, so never a real one
_h, _sb = _o.path.realpath(_o.environ.get("HOME") or "/nonexistent"), _o.path.realpath(_o.environ.get("SANDBOX") or "/nonexistent")
if not _o.environ.get("SANDBOX") or not (_h + "/").startswith(_sb + "/") or _h == _o.path.realpath(_pw.getpwuid(_o.getuid()).pw_dir):
    raise SystemExit("REFUSING to run %s: it writes fake logins under HOME (%s). Run it in a sandbox: tests/sandbox.sh python3 %s (or tests/run-unit.sh <name>)" % (_s.argv[0], _h, _s.argv[0]))

import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

HOME = Path.home()
ROOT = Path(__file__).resolve().parents[2]
assert "godfather-tests" in str(HOME) or os.environ.get("SANDBOX"), "run me through tests/run-unit.sh (a throwaway HOME)"
fails = 0


def check(name, got, want=True):
    global fails
    if got != want:
        fails += 1
        print(f"FAIL {name}: got {got!r}, want {want!r}")
    else:
        print(f"ok   {name}")


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


BIN = HOME / ".local/bin"
LEGACY = HOME / ".claude/skills/varys"
OLD_RS = HOME / ".claude/skills/remote-sessions/scripts"
DATA = HOME / ".local/share/varys"
CONF = HOME / ".config/varys/config"

# ── the computer before the package ──
for d in (".claude", ".claude2", "work"):
    (HOME / d).mkdir(parents=True, exist_ok=True)
(HOME / ".claude/.credentials.json").write_text(json.dumps({"claudeAiOauth": {"accessToken": "x", "expiresAt": 9e12}}))
(HOME / ".claude2/.claude.json").write_text(json.dumps({"oauthAccount": {"emailAddress": "b@example.com"}}))
shutil.copytree(ROOT / "skills/varys/scripts", LEGACY / "scripts", ignore=shutil.ignore_patterns("tests", "__pycache__"))
(LEGACY / "SKILL.md").write_text("---\nname: varys\ndescription: the old one\n---\n")
(LEGACY / "scripts/install.sh").write_text("#!/usr/bin/env bash\necho old install ran >> \"$HOME/old-install.log\"\n")
shutil.copytree(ROOT / "skills/session-tools/scripts", OLD_RS, ignore=shutil.ignore_patterns("tests"))
BIN.mkdir(parents=True)
for c in ("q", "q-dispatch", "q-gate", "varys-ui", "godfather"):
    (BIN / c).symlink_to(LEGACY / "scripts" / c)
for c in ("rc-new", "rc-close", "rc-ensure"):
    (BIN / c).symlink_to(OLD_RS / c)
fake = BIN / "claude"
fake.write_text((ROOT / "tests/fakes/claude").read_text())
fake.chmod(0o755)
os.environ["PATH"] = f"{BIN}:{os.environ['PATH']}"
legacy_hook = {"type": "command", "command": f'python3 "{LEGACY}/scripts/q-gate" permission', "timeout": 30, "_managedBy": "varys"}
for acct in (".claude", ".claude2"):
    (HOME / acct / "settings.json").write_text(json.dumps({"model": "opus", "hooks": {"PermissionRequest": [
        {"matcher": "*", "hooks": [legacy_hook]}]}}, indent=2))
CONF.parent.mkdir(parents=True)
CONF.write_text("# my settings\nOFF_HOURS=20:00-06:00\nTARGET_AWAY=main=2,second=3\n")
rs_conf = HOME / ".config/varys-sessions/config"
rs_conf.parent.mkdir(parents=True)
rs_conf.write_text(f"PROJECT_DIR='{HOME}/work'\nOWNER='Sam'\nLAUNCHER='off'\nSLACK_TOKEN_FILE=''\n")
units = HOME / ".config/systemd/user"
units.mkdir(parents=True)
(units / "varys.service").write_text(f"[Service]\nExecStart=/usr/bin/python3 {LEGACY}/scripts/q-dispatch\n")
(units / "varys.timer").write_text("[Timer]\nOnUnitInactiveSec=3min\n")
gf = DATA / "godfather"
(gf / ".claude").mkdir(parents=True)
(gf / "CLAUDE.md").write_text("old CLAUDE.md\n")
(gf / "NOTEBOOK.md").write_text("# Notebook\n## In flight\n- talking with the operator about #1\n")
(gf / "OPERATOR.md").write_text("# The operator\n- formal, always\n")
r = subprocess.run([str(BIN / "q"), "add", "Something that matters", "--priority", "P1"], capture_output=True, text=True)
check("the old q made a task", r.returncode, 0)
db = DATA / "queue.db"
con = sqlite3.connect(db)
con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
con.close()
before = {"queue.db": sha(db), "NOTEBOOK.md": sha(gf / "NOTEBOOK.md"), "OPERATOR.md": sha(gf / "OPERATOR.md")}
conf_before = CONF.read_text()

answers = HOME / "adopt.conf"
answers.write_text("ACCOUNTS=main=~/.claude,second=~/.claude2\nPROJECTS=~/work\nTRACKER=beads\n"
                   "GATE_STAGING_OK_REPOS=example-bot\nOFF_HOURS=19:00-07:00\nSTART=off\nSERVICES=off\n")

# ── --adopt --plan changes nothing ──
r = subprocess.run([str(ROOT / "setup.sh"), "--adopt", "--plan", "--answers", str(answers)], capture_output=True, text=True, timeout=300)
check("adopt --plan exits 0", r.returncode, 0)
if r.returncode:
    print(r.stdout[-3000:], r.stderr[-2000:])
check("adopt --plan: the old skill is still there", (LEGACY / "SKILL.md").exists(), True)
check("adopt --plan: q still the old one", str(LEGACY) in os.readlink(BIN / "q"), True)

# ── --adopt ──
r = subprocess.run([str(ROOT / "setup.sh"), "--adopt", "--answers", str(answers)], capture_output=True, text=True, timeout=300)
check("adopt exits 0", r.returncode, 0)
if r.returncode:
    print(r.stdout[-3000:], r.stderr[-2000:])
check("queue.db byte-identical", sha(db), before["queue.db"])
check("NOTEBOOK.md byte-identical", sha(gf / "NOTEBOOK.md"), before["NOTEBOOK.md"])
check("OPERATOR.md byte-identical", sha(gf / "OPERATOR.md"), before["OPERATOR.md"])
conf_after = CONF.read_text()
check("settings: everything that was there is still there, unchanged", conf_after.startswith(conf_before), True)
added = [ln for ln in conf_after[len(conf_before):].splitlines() if ln and not ln.startswith("#")]
check("settings: only what the file didn't set was added (not OFF_HOURS, which it sets)",
      sorted(x.split("=", 1)[0] for x in added),
      sorted(["ACCOUNTS", "GODFATHER_ACCOUNT", "TARGET_PRESENT", "LAUNCH_CAP", "HARD_CAP", "TRUST_DIRS", "PROJECT_TRACKER",
              "GATE_STAGING_OK_REPOS", "PRESET", "REGISTER"]))
check("settings: its hand-written OPERATOR.md makes it 'own', technical: never asked (#59)",
      [ln for ln in added if ln.split("=", 1)[0] in ("PRESET", "REGISTER")], ["PRESET=own", "REGISTER=technical"])
check("settings: TARGET_AWAY (set) kept as it was", "TARGET_AWAY=main=2,second=3" in conf_after and conf_after.count("TARGET_AWAY=") == 1, True)
check("CLAUDE.md is the package's now", "First run" in (gf / "CLAUDE.md").read_text(), True)
guides = {p.name: p.read_text() for p in (gf / "guide").glob("*.md")}
check("… with the guides it points to, filled in", ("google.md" in guides, any("@@" in t for t in guides.values())), (True, False))
check("q points into the package", "varys-app/app/current/" in os.readlink(HOME / ".local/share/varys-app/bin/q"), True)
check("rc-new points into the package", "varys-app/app/current/" in os.readlink(HOME / ".local/share/varys-app/bin/rc-new"), True)
for acct in (".claude", ".claude2"):
    s = (HOME / acct / "settings.json").read_text()
    check(f"{acct}: the old hook replaced by the package's", (f"{LEGACY}/scripts/q-gate" not in s, s.count("q-gate")), (True, 1))
    check(f"{acct}: its other settings kept", json.loads(s).get("model"), "opus")
check("the old timer unit points into the package", "app/current" in (units / "varys.service").read_text()
      if (units / "varys.service").exists() else "removed (SERVICES=off)", "removed (SERVICES=off)")
backups = sorted((DATA / "backups").glob("adopt-*"))
check("a backup folder", len(backups), 1)
b = backups[-1] if backups else HOME
check("the old skill folder is in the backup", (b / "skill-varys/SKILL.md").exists(), True)
check("the backup has both accounts' settings", (b / "settings-main.json").exists() and (b / "settings-second.json").exists(), True)
check("…and the old settings file", (b / "varys.config").read_text() if (b / "varys.config").exists() else None, conf_before)
check("…and a rollback script", os.access(b / "rollback.sh", os.X_OK), True)
check("no second skill answers Varys (no SKILL.md left at the old place)", (LEGACY / "SKILL.md").exists(), False)
check("the old scripts path still works for sessions started before", (LEGACY / "scripts/q-gate").exists(), True)
r = subprocess.run(["python3", str(LEGACY / "scripts/q"), "status"], capture_output=True, text=True)
check("…e.g. the old path's q runs the package's q", r.returncode, 0)
r = subprocess.run([str(BIN / "q"), "show", "1"], capture_output=True, text=True)
check("the task is still there", "Something that matters" in r.stdout, True)

# ── the rollback puts the old skill back ──
r = subprocess.run(["bash", str(b / "rollback.sh")], capture_output=True, text=True, timeout=120)
check("rollback exits 0", r.returncode, 0)
if r.returncode:
    print(r.stdout[-2000:], r.stderr[-2000:])
check("rollback: the old skill folder is back", (LEGACY / "SKILL.md").exists() and not (LEGACY / "scripts").is_symlink(), True)
check("rollback: the accounts' settings restored", "varys/scripts/q-gate" in (HOME / ".claude/settings.json").read_text(), True)
check("rollback: the old install.sh ran", (HOME / "old-install.log").exists(), True)
check("rollback: the old settings file restored", CONF.read_text(), conf_before)
check("rollback: the queue untouched", sha(db), before["queue.db"])

print(f"{fails} failure(s)" if fails else "adopt ok")
sys.exit(1 if fails else 0)
