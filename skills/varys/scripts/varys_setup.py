#!/usr/bin/env python3
"""varys_setup — install, update, adopt or remove Varys on this computer. Run it through setup.sh.

  setup.sh --plan [--answers FILE]     say what it would do; change nothing
  setup.sh [--answers FILE] [--yes]    install, or update to this version (safe to re-run; keeps your queue,
                                       notebook and settings)
  setup.sh --adopt [--plan] [--answers FILE]
                                       move an install made before the package (the varys skill folder)
                                       onto this package: commands, services and hooks change; the queue, the
                                       notebook, OPERATOR.md and the settings file are never written (an answers
                                       file only adds settings the file doesn't set yet)
  setup.sh --node [--plan] [--answers FILE]
                                       a node of another Varys (#263): q, the gate, rc-new and a timer that says
                                       hello to the hub every minute; no dashboard, no Varys session here. Then:
                                       q node join https://<hub>.<tailnet>.ts.net <CODE>
  setup.sh --uninstall [--plan]        remove the services, hooks, commands and installed copies; keep the queue
  setup.sh --status                    what is installed and running
  setup.sh --preflight                 check what it needs, change nothing

An update from a git checkout is refused when it would drop work this computer has (#35): it installs from the `main` branch
only, with everything committed; every installed file must be in that branch's history; and no approved task's branch may
be unmerged. It names what would be lost. Merge it, or say so:
  --leave-out NAME                     go on without this file or branch, as the refusal names it (may be repeated)
  --any-branch                         install this checkout as it is, though it isn't `main` (a test, a trial)

Questions (asked when run in a terminal; an agent passes them in an answers file, KEY=value a line):
  NAME         what Varys calls you                      (default: your git first name, else $USER)
  ACCOUNTS     Claude accounts the queue may use: name=folder, comma separated; the first is your own
               (default: every ~/.claude* folder that holds a claude.ai login)
  PROJECTS     your project folders, comma separated; sessions open in the first (default: ~/src, ~/code,
               ~/projects, ~/work or ~/dev, whichever exists first)
  WHO          who you are, so Varys talks your language: engineer (technical words), product (plain: what
               changed for people, what's wrong, what you decide), productivity (plainest: what was done, what's
               wrong, what you need to do), or yourself in your own words. It sets a theme, a voice and a language
               level (REGISTER), all changeable later under Settings › Appearance on the dashboard. Not answered: plain words, and the
               dashboard asks. (PERSONA, the manner question before #59, still works: plain, formal or your own words.)
  OFF_HOURS    when approved work starts by itself, HH:MM-HH:MM (default 19:00-07:00)
  OFF_DAYS     whole days that are off-hours too, e.g. Sat,Sun (default: none)
  TRACKER      none (default) or beads
  SLACK_TOKEN_FILE, SLACK_OWNER_EMAIL   optional: a Slack bot of yours, so DMs reach Varys
  UI_PORT      the dashboard's port (default 8775)
  REMOTE       tailscale (default) / off: the phone link (#197). Wherever Tailscale here is logged in with MagicDNS and HTTPS
               on, Tailscale serve forwards https://<this pc>.<tailnet>.ts.net to the dashboard, which lets in your own
               tailnet login only (no code: open it on a phone signed in to Tailscale as you). Without Tailscale, or logged
               out, nothing changes; the tick turns it on by itself once it is (sudo tailscale up --operator=$USER).
               `q remote on|off` does the same later
  DISPLAY_NAME the orchestrator's name on the dashboard (default Varys)
  BYPASS_ACCEPTED  on / off (default off): accept, for the chosen accounts, the one-time question Claude asks before
               its first bypass-permissions session (queue sessions run in that mode, behind the gate). Off: the first
               queue session on each account stops at that question and parks until you answer it once.
  SERVICES     on (default) / off: register the timer and the dashboard with systemd or launchd
  LOCKSCREEN   on / off (default off; asked only on KDE Plasma 6 and macOS): show a calm picture of the queue on the
               lock screen (counts, task numbers, accounts, the machine; no names or text). KDE: installs a wallpaper
               plugin and prints the one command that switches the lock screen to it, and its undo. macOS: builds a
               screen saver with the Command Line Tools into ~/Library/Screen Savers and prints the one step that picks
               it. It never changes the lock screen or picks the screen saver itself
  START        on (default) / off: start Varys when done
  APP_ICON     on / off (default: on when this computer has a desktop): a Varys icon in the app launcher that
               starts whatever is down and opens the dashboard in a window of its own (macOS: ~/Applications)
  APP_AUTOSTART  on / off (default off): also open that window when you log in (Varys itself starts at boot
               either way)

Where things go:
  ~/.local/share/varys-app/app/<version>/   this package's runtime; `current` links to the one in use, and every
                                            command, service and hook points through `current`
  ~/.local/bin/                             q, q-dispatch, q-gate, varys-ui, godfather, rc-new, rc-close, …
  ~/.local/share/varys/            the queue (queue.db), plans, Varys's folder (CLAUDE.md, NOTEBOOK.md,
                                            OPERATOR.md), backups
  ~/.config/varys/config           settings (every default listed, commented)
  <each account>/settings.json              + the permission gate hook (a backup is kept beside it)
  systemd user units / launchd agents       the 3-minute tick and the dashboard
  ~/.local/share/applications/varys.desktop, ~/.local/share/icons/hicolor/*/apps/varys.png
                                            the desktop app's icon (macOS: ~/Applications/Varys.app); with
                                            APP_AUTOSTART=on, ~/.config/autostart/varys.desktop (macOS: a
                                            login agent). The window's own browser profile: ~/.local/share/varys-app/window
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent                 # skills/varys/scripts (in a checkout or an app copy)
REPO = HERE.parents[2]                                 # the package root: setup.sh, VERSION, skills/
sys.path.insert(0, str(HERE))
import opq  # noqa: E402
import opq_app  # noqa: E402
import opq_platform as plat  # noqa: E402
import varys_lock as gl  # noqa: E402  the lock-screen plugin (#52)
import opq_remote  # noqa: E402  the phone link (#197)
import sessions  # noqa: E402  the background sessions (#263; opq puts the session tools' folder on the path)
import varys_setup_win as sw  # noqa: E402  what differs on native Windows (#263 step 2)

HOME = Path.home()
BIN = HOME / ".local/share/varys-app/bin"   # Varys: its own commands, first on its services' and sessions' PATH
USER_BIN = HOME / ".local/bin"
SKILLS = {"varys": "varys", "session-tools": "varys-session-tools"}  # this package's folder: installed name
USER_CMDS = {"vq": "q", "varys": "varys"}  # what you type, in ~/.local/bin: never q (upstream's, if it is installed too)
APP_ROOT = HOME / ".local/share/varys-app/app"
CURRENT = APP_ROOT / "current"
GF_SCRIPTS = CURRENT / "skills/varys/scripts"      # through the link, so an update is one link flip
RS_SCRIPTS = CURRENT / "skills/session-tools/scripts"
UNIT_DIR = HOME / ".config/systemd/user"
AGENTS_DIR = HOME / "Library/LaunchAgents"
CMDS = ["q", "q-dispatch", "q-gate", "varys-ui", "varys"]
OLD_CMDS = ["godfather-ui", "godfather"]               # their names before the rename (kc6.7): taken out of BIN
MARK = "godfather"                                     # _managedBy on the hooks this setup adds
LEGACY_MARK = "varys"                         # … and the one the unpackaged install used
KEEP_VERSIONS = 3
PERSONAS = {k: opq.TALK_LINES[k] for k in ("plain", "formal")}  # what 0.1 and 0.2 wrote; this version writes TALK_LINES["block"]
ORDINALS = ["main", "second", "third", "fourth", "fifth", "sixth"]

PLAN = False


# ── output ────────────────────────────────────────────────────────────────────────────────────

def step(title: str):
    print(f"\n• {title}")


def note(text: str):
    for line in text.splitlines():
        print(f"    {line}")


def act() -> bool:
    return not PLAN


def run(cmd: list[str], check=False, **kw) -> subprocess.CompletedProcess:
    kw.setdefault("capture_output", True)
    kw.setdefault("text", True)
    return subprocess.run(cmd, check=check, **kw)


def version() -> str:
    try:
        return (REPO / "VERSION").read_text().strip()
    except OSError:
        return "0.0.0"


def service_kind() -> str:
    if plat.WINDOWS:
        return "tasks" if shutil.which("schtasks") else "none"
    if plat.DARWIN:
        return "launchd"
    if shutil.which("systemctl") and run(["systemctl", "--user", "show-environment"]).returncode == 0:
        return "systemd"
    return "none"


def pkg_hint(name: str) -> str:
    if name == "pyte":  # a Python package, not an operating-system one
        return "python -m pip install pyte" if plat.WINDOWS else f"{sys.executable} -m pip install pyte"
    if plat.WINDOWS:
        ids = {"python3": "Python.Python.3.12", "git": "Git.Git"}
        return f"winget install -e --id {ids[name]}" if name in ids else f"install {name}"
    if plat.DARWIN:
        return f"brew install {name}" if shutil.which("brew") else f"install Homebrew (https://brew.sh), then: brew install {name}"
    for mgr, cmd in (("dnf", "sudo dnf install -y"), ("apt-get", "sudo apt-get install -y"), ("pacman", "sudo pacman -S --needed"),
                     ("zypper", "sudo zypper install -y")):
        if shutil.which(mgr):
            return f"{cmd} {name}"
    return f"install {name} with your package manager"


# ── answers ───────────────────────────────────────────────────────────────────────────────────

def find_accounts() -> list[str]:
    """Claude config folders here that hold a claude.ai login, ~/.claude first."""
    cands = [HOME / ".claude"] + sorted(HOME.glob(".claude[0-9]*")) + sorted(HOME.glob(".claude-*")) \
        + sorted((HOME / ".claude-profiles").glob("*"))
    out = []
    for d in cands:
        if d.is_dir() and plat.has_login(str(d), HOME) and str(d) not in out:
            out.append(str(d))
    return out


def tilde(p: str) -> str:
    p = str(p)
    return "~" + p[len(str(HOME)):] if p == str(HOME) or p.startswith(str(HOME) + "/") else p


def default_projects() -> list[str]:
    for n in ("src", "code", "projects", "work", "dev"):
        if (HOME / n).is_dir():
            return [str(HOME / n)]
    return [str(HOME)]


def default_name() -> str:
    n = run(["git", "config", "--global", "user.name"]).stdout.strip().split()
    return n[0] if n else os.environ.get("USER", "there")


def defaults() -> dict:
    """What an answer is when nobody gives one: what this computer already has (an earlier install's settings),
    else what setup finds, else the package's defaults. So a re-run, or an adopt, changes nothing by itself."""
    accts = find_accounts() or [str(HOME / ".claude")]
    have = opq._read_kv(opq.CONFIG_FILE)
    rs = opq.rs_config()
    projects = [rs["PROJECT_DIR"]] if rs.get("PROJECT_DIR") else []
    projects += [p for p in opq.csv(have.get("TRUST_DIRS", "")) if os.path.expanduser(p) != str(opq.DATA_DIR)
                 and os.path.expanduser(p) not in [os.path.expanduser(x) for x in projects]]
    return {
        "NAME": rs.get("OWNER") or default_name(),
        "ACCOUNTS": have.get("ACCOUNTS") or ",".join(f"{ORDINALS[i] if i < len(ORDINALS) else f'acct{i + 1}'}={tilde(d)}"
                                                     for i, d in enumerate(accts)),
        "PROJECTS": ",".join(tilde(os.path.expanduser(p)) for p in projects) or ",".join(tilde(p) for p in default_projects()),
        "WHO": "",
        "PERSONA": "",
        "OFF_HOURS": have.get("OFF_HOURS") or opq.DEFAULTS["OFF_HOURS"],
        "OFF_DAYS": have.get("OFF_DAYS", ""),
        "TRACKER": have.get("PROJECT_TRACKER") or "none",
        "SLACK_TOKEN_FILE": rs.get("SLACK_TOKEN_FILE", ""),
        "SLACK_OWNER_EMAIL": "",
        "SLACK_OWNER_ID": rs.get("SLACK_OWNER_ID", ""),
        "UI_PORT": have.get("UI_PORT") or opq.DEFAULTS["UI_PORT"],
        "REMOTE": have.get("REMOTE") or opq.DEFAULTS["REMOTE"],  # #197: the phone link, on where Tailscale is logged in
        "DISPLAY_NAME": have.get("DISPLAY_NAME") or "Varys",
        "BYPASS_ACCEPTED": "off",
        "SERVICES": "on",
        "START": "on",
        # the desktop app (#51): an icon when there's a desktop to put it on; the window at login only if asked
        "APP_ICON": have.get("APP_ICON") or ("on" if plat.graphical() else "off"),
        "APP_AUTOSTART": have.get("APP_AUTOSTART") or "off",
        "LOCKSCREEN": "off" if plat.WINDOWS else "on" if (gl.saver_ours() if plat.DARWIN else (gl.plugin_dir() / "metadata.json").exists()) else "off",
    }


QUESTIONS = [
    ("NAME", "What should Varys call you?"),
    ("ACCOUNTS", "Which Claude accounts may the queue use? (name=folder, comma separated; the first is your own)"),
    ("PROJECTS", "Your project folders (comma separated; sessions open in the first)"),
    ("WHO", "Who are you? It sets how Varys looks and talks to you; change any part later under Settings › Appearance on the dashboard.\n"
            + "".join(f"    {k:13} {p['name']}: {p['blurb']}\n" for k, p in opq.PRESETS.items())
            + "    or describe yourself in your own words (Enter skips it: plain words, and the dashboard asks)"),
    ("OFF_HOURS", "Off-hours, when approved work starts by itself (HH:MM-HH:MM)"),
    ("OFF_DAYS", "Whole days off, off-hours all day (e.g. Sat,Sun; blank: none)"),
]


# Answers an older answers file may still give that this version no longer has (#133): taken quietly and dropped.
RETIRED_ANSWERS = ("TAILSCALE",)


def gather(answers_file: str | None, assume_yes: bool) -> tuple[dict, set]:
    """The answers: defaults, then the answers file, then (in a terminal, without --yes) the questions.
    Returns (answers, the keys someone actually gave)."""
    a = defaults()
    given = set()
    if answers_file:
        got = {k: v for k, v in opq._read_kv(Path(answers_file)).items() if k not in RETIRED_ANSWERS}
        # Besides the answers, any setting in the config's defaults may be given directly (GATE_*, LOAD_LAUNCH, …).
        unknown = sorted(set(got) - set(a) - set(opq.DEFAULTS))
        if unknown:
            raise SystemExit(f"setup: unknown answers {', '.join(unknown)} (answers: {', '.join(a)}; or any setting "
                             f"from the config's defaults)")
        a.update(got)
        given |= set(got)
    elif sys.stdin.isatty() and not assume_yes and not PLAN:
        print("A few questions (Enter keeps the default in brackets).")
        lock_q = [("LOCKSCREEN", "Show the queue in front of your Mac's lock screen (a screen saver)? Counts and task numbers, "
                                 "no names or text (on/off)" if plat.DARWIN else
                   "Show the queue on your KDE lock screen? Counts and task numbers, no names or text (on/off)")]
        for k, q in QUESTIONS + (lock_q if gl.support()[0] else []):
            v = input(f"  {q}\n  [{a[k] or 'skip'}] ").strip()
            if v:
                a[k] = v
                given.add(k)
    return a, given


def parse_accounts(s: str) -> list[tuple[str, str]]:
    """[(name, folder)]. A Vampire seat (#334, `vampire:<seat>[@folder]`) is not a path (#384): its folder is the part after
    @ (~ expanded), or the seat's default; nothing is made here."""
    import opq_vampire
    out = []
    for name, spec in _account_parts(s):
        vp = opq_vampire.parse(spec)
        out.append((name, vp[1] if vp else os.path.expanduser(spec)))
    return out


def _account_parts(s: str) -> list[tuple[str, str]]:
    """[(name, value as written)] from `name=value,…` (a bare value gets an ordinal name)."""
    out = []
    for i, part in enumerate(x.strip() for x in s.split(",") if x.strip()):
        if "=" in part:
            name, d = part.split("=", 1)
        else:
            name, d = (ORDINALS[i] if i < len(ORDINALS) else f"acct{i + 1}"), part
        if not re.fullmatch(r"[A-Za-z0-9_-]+", name.strip()):
            raise SystemExit(f"setup: account name {name!r} must be letters, digits, - or _")
        out.append((name.strip(), d.strip()))
    if not out:
        raise SystemExit("setup: ACCOUNTS is empty; at least your own (~/.claude) is needed")
    return out


def account_specs(s: str) -> dict:
    """{name: value to write back to ACCOUNTS}: a Vampire seat keeps its `vampire:<seat>[@folder]` spec, a folder its path."""
    import opq_vampire
    return {n: (v if opq_vampire.parse(v) else tilde(os.path.expanduser(v))) for n, v in _account_parts(s)}


def validate(a: dict):
    try:
        opq.parse_window(a["OFF_HOURS"])
    except ValueError as e:
        raise SystemExit(f"setup: OFF_HOURS: {e}")
    try:
        opq.parse_days(a.get("OFF_DAYS", ""))
    except ValueError as e:
        raise SystemExit(f"setup: OFF_DAYS: {e}")
    if a["TRACKER"] not in opq.TRACKERS:
        raise SystemExit(f"setup: TRACKER must be one of {', '.join(opq.TRACKERS)}")
    if not str(a["UI_PORT"]).isdigit():
        raise SystemExit("setup: UI_PORT must be a number")
    if str(a.get("REMOTE") or "tailscale").strip().lower() not in (*opq_remote.KINDS, *opq_remote.ALIASES):
        raise SystemExit(f"setup: REMOTE must be one of {', '.join(opq_remote.KINDS)}")
    for k in ("SERVICES", "START", "BYPASS_ACCEPTED", "APP_ICON", "APP_AUTOSTART", "LOCKSCREEN"):
        if a[k] not in ("on", "off"):
            raise SystemExit(f"setup: {k} must be on or off")
    for k in ("WHO", "PERSONA"):
        v = str(a.get(k) or "")
        if "\n" in v.strip() or "<!--" in v or "-->" in v or len(v) > 300:
            raise SystemExit(f"setup: {k}: one line of plain words, at most 300 characters")
    if (a.get("REGISTER") or "") and a["REGISTER"] not in opq.REGISTERS:
        raise SystemExit(f"setup: REGISTER must be one of {', '.join(opq.REGISTERS)}")
    # #163: Varys (and its back office) and the publisher need a sign-in: Remote Control and the claude.ai connectors
    accts = dict(parse_accounts(a["ACCOUNTS"])) if a.get("ACCOUNTS") else {}
    first = next(iter(accts), None)
    for key, name in (("GODFATHER_ACCOUNT", a.get("GODFATHER_ACCOUNT") or first), ("PUBLISHER_ACCOUNT", a.get("PUBLISHER_ACCOUNT"))):
        if name and name in accts and plat.has_token(accts[name]):
            raise SystemExit(f"setup: {key}: {name} ({tilde(accts[name])}) runs on a one-year token, which has no Remote Control and no "
                             "claude.ai connectors; Varys, its back office and the publisher need a sign-in account. Put a "
                             "signed-in account first in ACCOUNTS (token seats run planners and workers)")


def who_settings(a: dict) -> dict:
    """What WHO (who you are, #59) decides: a preset's theme, voice and language, or "own" with their words as the
    voice. Without WHO, an older answers file's PERSONA sets only the voice. Nothing: nothing (the dashboard asks)."""
    who = (a.get("WHO") or "").strip()
    if who:
        key = opq.preset_key(who)
        if key in opq.PRESETS:
            p = opq.PRESETS[key]
            return {"PRESET": key, "THEME": p["theme"], "VOICE": p["voice"], "REGISTER": p["register"]}
        return {"PRESET": "own", "VOICE": "own", "VOICE_OWN": who}
    persona = (a.get("PERSONA") or "").strip()
    if persona.lower() == "formal":
        return {"VOICE": "formal"}
    if persona and persona.lower() != "plain":
        return {"VOICE": "own", "VOICE_OWN": persona}
    return {}


def settings_from(a: dict) -> dict:
    """The config lines an answer set decides (plus any setting given directly)."""
    accts = parse_accounts(a["ACCOUNTS"])
    names = [n for n, _ in accts]
    projects = [tilde(os.path.expanduser(p)) for p in a["PROJECTS"].split(",") if p.strip()]
    trust = projects + ["~/.local/share/varys"]
    return {
        "ACCOUNTS": ",".join(f"{n}={v}" for n, v in account_specs(a["ACCOUNTS"]).items()),
        "GODFATHER_ACCOUNT": names[0],
        # The first account is the operator's own: it keeps its last 10% and takes less queue work while they're here.
        "TARGET_PRESENT": ",".join(f"{n}={1 if i == 0 else 2}" for i, n in enumerate(names)),
        "TARGET_AWAY": ",".join(f"{n}=2" for n in names),
        "LAUNCH_CAP": ",".join(f"{n}={85 if i == 0 else 90}" for i, n in enumerate(names)),
        "HARD_CAP": ",".join(f"{n}={90 if i == 0 else 95}" for i, n in enumerate(names)),
        "TRUST_DIRS": ",".join(dict.fromkeys(trust)),
        "OFF_HOURS": a["OFF_HOURS"],
        "OFF_DAYS": ",".join(opq.DAY_NAMES[i] for i in opq.parse_days(a.get("OFF_DAYS", ""))),
        "UI_PORT": str(a["UI_PORT"]),
        "PROJECT_TRACKER": a["TRACKER"],
        "DISPLAY_NAME": a["DISPLAY_NAME"],
        **who_settings(a),
        **{k: v for k, v in a.items() if k in opq.DEFAULTS and k not in ("UI_PORT", "OFF_HOURS", "OFF_DAYS", "DISPLAY_NAME")},
    }


# ── preflight ─────────────────────────────────────────────────────────────────────────────────

def preflight(quiet=False) -> list[str]:
    """Problems that stop an install, each with the fix."""
    bad = []
    if sys.version_info < (3, 9):
        bad.append(f"python3 is {sys.version.split()[0]}; 3.9 or newer is needed: {pkg_hint('python3')}")
    lacking = sessions.missing() + ([] if shutil.which("git") else [("git", "workers use it")])
    for tool, why in lacking:
        bad.append(f"{tool} isn't installed ({why}): {pkg_hint(tool)}")
    if plat.WINDOWS:
        if not sw.find_claude():
            bad.append("Claude Code isn't installed: irm https://claude.ai/install.ps1 | iex")
        if not sw.git_bash():
            bad.append(f"Git for Windows isn't installed (Claude Code runs its commands in Git Bash): {pkg_hint('git')}")
    else:
        claude = shutil.which("claude") or str(HOME / ".local/bin/claude")
        if not os.access(claude, os.X_OK):
            bad.append("Claude Code isn't installed: curl -fsSL https://claude.ai/install.sh | bash")
    if not find_accounts():
        bad.append("no Claude account here holds a claude.ai login (an API key can't run Remote Control): claude auth login")
    try:
        import sqlite3  # noqa: F401
    except ImportError:
        bad.append(f"python3 has no sqlite3 module: {pkg_hint('python3')}")
    if plat.SYSTEM not in ("linux", "darwin", "windows"):
        bad.append("only Linux, macOS and Windows are supported")
    if not quiet:
        step("What this needs")
        if not bad:
            note(f"python {sys.version.split()[0]}, {sessions.BACKEND}, git, Claude Code with a claude.ai login: all here")
            note(f"background services: {service_kind()}")
        for b in bad:
            note(f"✗ {b}")
    return bad


# ── pieces ────────────────────────────────────────────────────────────────────────────────────

MAIN_BRANCH = "main"                                   # what this computer installs from


def _git(repo: Path, *args: str) -> str | None:
    """git's answer in that checkout, or None when it has none."""
    r = run(["git", "-C", str(repo), *args])
    return r.stdout if r.returncode == 0 else None


def _blobs(f: Path) -> set:
    """The names git would give this file's content: as it is, and with Unix line ends (a Windows checkout's differ)."""
    raw = f.read_bytes()
    return {hashlib.sha1(b"blob %d\0" % len(b) + b).hexdigest() for b in (raw, raw.replace(b"\r\n", b"\n"))}


def _installs(rel: str) -> bool:
    """Whether copy_runtime copies this path of the package."""
    parts = rel.split("/")
    return parts[0] == "skills" and not {"tests", "__pycache__", "node_modules"} & set(parts) and not rel.endswith(".pyc")


def _approved(db: Path) -> dict:
    """{number: title} of the tasks the operator approved as done; {} without a queue. Read only."""
    if not Path(db).is_file():
        return {}
    try:
        with contextlib.closing(sqlite3.connect(f"{Path(db).resolve().as_uri()}?mode=ro", uri=True, timeout=10)) as con:
            return dict(con.execute("SELECT id, title FROM tasks WHERE status='done'").fetchall())
    except sqlite3.Error:
        return {}


def install_losses(repo: Path, current: Path, db: Path, leave_out: set = frozenset(), any_branch: bool = False) -> list[dict]:
    """What installing `repo` over `current` would drop: [{kind, what, why}]. [] on a first install, and for a package that
    isn't a git checkout, which can't tell. #17 and #23 were copied into the installed app, never merged, and the next
    install took them out without a word (22 Dec)."""
    if not (current / "skills").is_dir() or not (repo / ".git").exists() or _git(repo, "rev-parse", "HEAD") is None:
        return []
    out = []
    main = _git(repo, "rev-parse", "--verify", "-q", f"refs/heads/{MAIN_BRANCH}")
    if main and not any_branch:
        if _git(repo, "rev-parse", "HEAD") != main:
            name = (_git(repo, "rev-parse", "--abbrev-ref", "HEAD") or "").strip()
            out.append({"kind": "checkout", "what": name, "why": f"this checkout isn't the `{MAIN_BRANCH}` branch: the next install from `{MAIN_BRANCH}` would drop what only it has"})
        for line in (_git(repo, "status", "--porcelain", "-z", "--no-renames", "--untracked-files=all", "--", "skills") or "").split("\0"):
            if _installs(line[3:]):
                out.append({"kind": "uncommitted", "what": line[3:], "why": "changed here and not committed"})
    known = {x.split(" ", 1)[0] for x in (_git(repo, "rev-list", "--objects", "HEAD") or "").splitlines()}
    for f in sorted((current / "skills").rglob("*")):
        rel = f.relative_to(current).as_posix()
        if f.is_symlink() or not f.is_file() or not _installs(rel):
            continue
        names, src = _blobs(f), repo / rel
        if not names & known and not (src.is_file() and names & _blobs(src)):
            out.append({"kind": "file", "what": rel, "why": "the installed copy has changes that no commit holds"})
    done = _approved(db)
    for b in (_git(repo, "for-each-ref", "--no-merged", "HEAD", "--format=%(refname:short)", "refs/heads") or "").split():
        m = re.match(r"task-?(\d+)(?:-|$)", b) or re.search(r"-(\d+)$", b)
        if not m or int(m.group(1)) not in done:
            continue
        if any(x.startswith("+") for x in (_git(repo, "cherry", "HEAD", b) or "+").splitlines()):  # "-": the same change is in already
            out.append({"kind": "branch", "what": b, "why": f"#{m.group(1)} is approved and this branch isn't merged: {done[int(m.group(1))][:80]}"})
    return [x for x in out if x["what"] not in leave_out]


def guard_install(leave_out: set, any_branch: bool) -> bool:
    """Say what the install would drop; False when it must not go on."""
    lost = install_losses(REPO, CURRENT, opq.DB_PATH, leave_out, any_branch)
    if not lost:
        return True
    step("This install would drop work this computer has")
    for x in lost:
        note(f"✗ {x['what']}: {x['why']}")
    print(f"\nMerge it into `{MAIN_BRANCH}` and install from there, or name what may go: --leave-out NAME (setup.sh --help). Nothing was changed.")
    return False


def copy_runtime() -> Path:
    """This package's files into ~/.local/share/varys-app/app/<version>, then `current` → it."""
    v = version()
    dest = APP_ROOT / v
    step(f"Runtime {tilde(dest)} (version {v}); {tilde(CURRENT)} points at it")
    if REPO.resolve() == dest.resolve():
        note("already running from it")
        return dest
    if act():
        tmp = APP_ROOT / f".{v}.tmp"
        shutil.rmtree(tmp, ignore_errors=True)
        tmp.mkdir(parents=True)
        ignore = shutil.ignore_patterns("tests", "__pycache__", "*.pyc", "node_modules", ".git")
        shutil.copytree(REPO / "skills", tmp / "skills", ignore=ignore, symlinks=True)
        for f in ("setup.sh", "VERSION", "README.md", "CHANGELOG.md", "LICENSE"):
            if (REPO / f).exists():
                shutil.copy2(REPO / f, tmp / f)
        old = APP_ROOT / f".{v}.old"
        shutil.rmtree(old, ignore_errors=True)
        if dest.exists():  # the same version again (a re-run from a changed checkout): swap, then drop the old copy
            dest.rename(old)
        tmp.rename(dest)
        shutil.rmtree(old, ignore_errors=True)
        if plat.WINDOWS:  # a junction (no symlink rights needed); it can't be renamed over, so the old one goes first
            sw.point_junction(CURRENT, dest)
        else:
            link = APP_ROOT / ".current.tmp"
            link.unlink(missing_ok=True)
            link.symlink_to(v)
            os.replace(link, CURRENT)  # atomic: a tick mid-update sees the old or the new, never neither
        # Older copies beyond the last few go; the one `current` named before stays for a rollback.
        olds = sorted((d for d in APP_ROOT.iterdir() if d.is_dir() and not sw.is_junction(d) and not d.name.startswith(".")
                       and d.name != v), key=lambda d: d.stat().st_mtime)
        for d in olds[:-(KEEP_VERSIONS - 1) or None]:
            shutil.rmtree(d, ignore_errors=True)
    return dest


def link_commands():
    step(f"Commands in {tilde(BIN)}: {', '.join(CMDS)}")
    if plat.WINDOWS:
        note("each is a .cmd (cmd, PowerShell) and a shell script (Git Bash) that run it on this Python")
        if act():
            sw.write_launchers(BIN, {c: GF_SCRIPTS / c for c in CMDS})
        if not sw.on_user_path(BIN):
            note(f"{tilde(BIN)} goes on your PATH (your own, no administrator needed); open a new terminal to use it")
            if act():
                sw.add_to_user_path(BIN)
        return
    if act():
        BIN.mkdir(parents=True, exist_ok=True)
        for c in CMDS:
            target = GF_SCRIPTS / c
            os.chmod(target.resolve(), 0o755)
            dst = BIN / c
            if dst.is_symlink() or dst.exists():
                dst.unlink()
            dst.symlink_to(target)
        for c in OLD_CMDS:  # kc6.7: the old names, if this setup made them (a link into the app)
            dst = BIN / c
            if dst.is_symlink() and str(APP_ROOT) in os.readlink(dst):
                dst.unlink()
    step(f"Your commands in {tilde(USER_BIN)}: {', '.join(USER_CMDS)}")
    if act():
        USER_BIN.mkdir(parents=True, exist_ok=True)
        for mine, c in USER_CMDS.items():
            dst = USER_BIN / mine
            if dst.is_symlink() or dst.exists():
                if not (dst.is_symlink() and str(APP_ROOT) in os.readlink(dst)):
                    note(f"! {tilde(dst)} is someone else's: left alone")
                    continue
                dst.unlink()
            dst.symlink_to(GF_SCRIPTS / c)
    if str(USER_BIN) not in os.environ.get("PATH", "").split(":"):
        note(f"! {tilde(USER_BIN)} isn't on your PATH: add it in your shell profile to type `varys` and `vq` yourself")


def session_tools(a: dict, uninstall=False):
    """The bundled session tools (rc-new, rc-close, rc-ensure, slack-watch): their own installer, phone launcher off
    (Varys is the front door)."""
    inst = RS_SCRIPTS / "install.sh"
    # Its commands link to the copy through `current` (so an update moves them too), not to the version folder.
    env = {**os.environ, "RS_LINK_DIR": str(RS_SCRIPTS)} if inst.exists() else dict(os.environ)
    if uninstall and plat.WINDOWS:
        step("Session tools (rc-new, rc-close, rc-ensure): remove the launchers")
        if act():
            note(", ".join(sw.remove_launchers(BIN, sw.SESSION_TOOLS)) or "none of ours there")
        return
    if uninstall:
        step("Session tools (rc-new, rc-close, rc-ensure, the Slack watcher): remove")
        if inst.exists() and act():
            r = run(["bash", str(inst), "--uninstall"], env=env)
            note("\n".join(x for x in r.stdout.splitlines() if x.strip().startswith(("[", "✓", "✗")))[-800:])
        return
    projects = [os.path.expanduser(p.strip()) for p in a["PROJECTS"].split(",") if p.strip()]
    args = ["--project", projects[0], "--owner", a["NAME"], "--launcher", "off"]
    if a.get("SLACK_TOKEN_FILE"):
        # #222: the bot's DMs and @mentions are checked in the queue's tick with no model, not by a watcher session
        args += ["--slack-token-file", os.path.expanduser(a["SLACK_TOKEN_FILE"]), "--slack-watch-in", "tick"]
        if a.get("SLACK_OWNER_EMAIL"):
            args += ["--slack-owner-email", a["SLACK_OWNER_EMAIL"]]
        if a.get("SLACK_OWNER_ID"):
            args += ["--slack-owner-id", a["SLACK_OWNER_ID"]]
    else:
        args += ["--no-slack"]
    if plat.WINDOWS:
        return session_tools_windows(a, projects)
    step("Session tools: rc-new / rc-close / rc-ensure, and the Slack watcher " + ("(on)" if a.get("SLACK_TOKEN_FILE") else "(off)"))
    note(f"their own installer, run as: install.sh {' '.join(args)}{' --plan' if PLAN else ''}")
    src = inst if inst.exists() else REPO / "skills/session-tools/scripts/install.sh"
    r = run(["bash", str(src), *args, *(["--plan"] if PLAN else [])], env=env)
    out = [x for x in r.stdout.splitlines() if x.strip().startswith(("[", "✓", "✗", "!"))]
    note("\n".join(out[-14:]))
    if r.returncode != 0 and not PLAN:
        raise SystemExit("setup: the session tools' installer stopped (above); fix that and run setup again\n" + r.stderr[-600:])


def session_tools_windows(a: dict, projects: list[str]):
    """The session tools on Windows: install.sh is bash, so this writes what it writes (the settings file rc.py reads) and
    the launchers. The phone launcher is off: Varys is the front door; the Slack watch runs in the tick."""
    step("Session tools: rc-new / rc-close / rc-ensure / rc-prune (settings and launchers; the Slack watcher " + ("on, in the tick)" if a.get("SLACK_TOKEN_FILE") else "off)"))
    cfgfile = HOME / ".config/varys-sessions/config"
    note(f"settings in {tilde(cfgfile)}; sessions run on `claude --bg` (Windows has no tmux)")
    if act():
        cfgfile.parent.mkdir(parents=True, exist_ok=True)
        cfgfile.write_text(sw.session_tools_config(HOME, project=projects[0], owner=a["NAME"], claude_bin=sw.find_claude(),
                                                   slack_token_file=os.path.expanduser(a.get("SLACK_TOKEN_FILE") or ""),
                                                   slack_owner_id=a.get("SLACK_OWNER_ID", "")))
        sw.write_launchers(BIN, {c: RS_SCRIPTS / c for c in sw.SESSION_TOOLS})


def slack_check(a: dict):
    """#222: what `q slack doctor` says about the Slack key file: reads without a model, as whom; or what's missing (the
    operator's step: a user token, a scope). Read-only; never a token; never stops setup."""
    if not a.get("SLACK_TOKEN_FILE"):
        return
    import opq_slack
    step("Slack without a model (q slack doctor): watched people, searches and reads on any Claude account")
    try:
        out, data, rc = opq_slack.doctor(opq_slack.Client(os.path.expanduser(a["SLACK_TOKEN_FILE"])))
    except Exception as e:  # noqa: BLE001 — a check, never a stop
        note(f"! couldn't check: {type(e).__name__}")
        return
    you = data.get("user") or {}
    if rc == 0:
        note(f"✓ reads as {you.get('name')} in {you.get('team')}; the user token only ever reads (q slack)")
    else:
        note("! not yet: until then the back office (a model, on a signed-in account) does Slack watches. q slack doctor says:")
        note("\n".join(x.strip() for x in out if x.startswith(("key file", "you ", "  missing"))) or data.get("error") or "")
    if you.get("unused"):
        note(f"  your user token also holds {', '.join(you['unused'])}, which nothing here uses: you may drop them from the app")


def render(text: str, values: dict) -> str:
    for k, v in values.items():
        text = text.replace(f"@@{k}@@", v)
    return text


# Words an older setup wrote into the notebook's Computer line (#133); an update drops them, and only them.
OLD_NOTEBOOK_WORDS = (" (and on their devices over Tailscale)",)


def notebook_words(gf: Path, adopt: bool):
    """#133: the dashboard is on this computer only. A notebook written before may still say it opens on their other
    devices: drop those exact words, which setup wrote. Nothing else in the notebook is touched; an adopt never is."""
    nb = gf / "NOTEBOOK.md"
    if adopt or not nb.exists():
        return
    text = nb.read_text()
    old = [w for w in OLD_NOTEBOOK_WORDS if w in text]
    if not old:
        return
    step("NOTEBOOK.md: drop " + ", ".join(f'"{w}"' for w in old) + " (setup wrote it; the dashboard is on this computer only)")
    if act():
        for w in old:
            text = text.replace(w, "")
        tmp = nb.with_suffix(".tmp")
        tmp.write_text(text)
        os.replace(tmp, nb)


def data_folder(a: dict, adopt: bool):
    gf = opq.GODFATHER_DIR
    step(f"Varys's folder {tilde(gf)}: CLAUDE.md and guide/ (the package's), NOTEBOOK.md and OPERATOR.md (yours: written "
         "once, never again), and its session settings (snapshot and \"for you\" hooks, status line)")
    persona_text = opq.TALK_LINES["block"]  # the manner and the language live in the generated block (#59)
    accts = parse_accounts(a["ACCOUNTS"])
    projects = [tilde(os.path.expanduser(p.strip())) for p in a["PROJECTS"].split(",") if p.strip()]
    values = {
        "UI_PORT": str(a["UI_PORT"]),
        "OFF_HOURS": f"{opq.off_label({'OFF_HOURS': a['OFF_HOURS'], 'OFF_DAYS': a.get('OFF_DAYS', '')})} at setup; `q offhours` shows it now",
        "DATE": time.strftime("%Y-%m-%d"), "NAME": a["NAME"], "PERSONA": persona_text,
        "OS": f"{'macOS' if plat.DARWIN else 'Linux'}, {service_kind()} services",
        "ACCOUNTS_LINES": "\n".join(f"  - `{n}` = {tilde(d)}" for n, d in accts),
        "PROJECT_LINES": "\n".join(f"  - {p}" for p in projects),
        "SLACK_LINE": ("their bot's DMs reach me as `[queue] message via slack: …`" if a.get("SLACK_TOKEN_FILE")
                       else "not set up (setup.sh can add a bot later)"),
        "TRACKER_LINE": {"beads": "beads (`bd`): workers record a bead at pickup", "none": "none"}[a["TRACKER"]],
    }
    notebook_words(gf, adopt)
    if not act():
        return
    (gf / ".claude").mkdir(parents=True, exist_ok=True)
    (opq.DATA_DIR / "plans").mkdir(parents=True, exist_ok=True)
    opq.BACKOFFICE_DIR.mkdir(parents=True, exist_ok=True)  # #62: the back office's folder (the tick writes its brief)
    opq.STATE_DIR.mkdir(parents=True, exist_ok=True)
    (gf / "CLAUDE.md").write_text(render((HERE / "varys-CLAUDE.md").read_text(), values))
    guide = gf / "guide"  # what CLAUDE.md points to and Varys reads when it needs it: the package's too
    guide.mkdir(exist_ok=True)
    fresh = {p.name: render(p.read_text(), values) for p in sorted((HERE / "varys-guide").glob("*.md"))}
    for p in guide.glob("*.md"):
        if p.name not in fresh:
            p.unlink()
    for name, text in fresh.items():
        (guide / name).write_text(text)
    created = False
    for name, tpl in (("NOTEBOOK.md", "varys-NOTEBOOK.md"), ("OPERATOR.md", "varys-OPERATOR.md")):
        if not (gf / name).exists() and not adopt:
            (gf / name).write_text(render((HERE / tpl).read_text(), values))
            created = created or name == "OPERATOR.md"
    q = GF_SCRIPTS / "q"
    save = f'tee "{sw.fwd(opq.STATE_DIR)}/godfather-statusline.json"'
    mine = HOME / ".claude/statusline.sh"  # keep the operator's own status line when there is one
    hooks = {
        "SessionStart": [{"hooks": [{"type": "command", "command": pycmd(q, "snapshot", "--hook", "SessionStart", "--save"), "timeout": 30}]}],
        "PreCompact": [{"hooks": [{"type": "command", "command": pycmd(q, "snapshot", "--save"), "timeout": 30}]}],
        # #62: the "for you" list rides on the operator's message, as context they don't see (q front --hook)
        "UserPromptSubmit": [{"hooks": [{"type": "command", "command": pycmd(q, "front", "--hook"), "timeout": 15}]}],
    }
    # #312: Varys's reply as it is written. Async, prints nothing; Varys's own settings only, never a task's. Always
    # there: CHAT_LIVE=off makes it exit at once (it reads the setting itself), so the switch needs no restart.
    hooks["MessageDisplay"] = [{"hooks": [{"type": "command", "command": pycmd(GF_SCRIPTS / "varys-live-hook"),
                                           "async": True, "timeout": 10}]}]
    json.dump({
        "model": opq.config().get("GODFATHER_MODEL", "opus"),
        # A copy of the status-line input is how the dashboard knows how full Varys's context is.
        "statusLine": {"type": "command", "command": save + (f' | bash "{mine}"' if mine.exists() else " >/dev/null")},
        "hooks": hooks,
    }, open(gf / ".claude/settings.json", "w"), indent=2)
    json.dump({"hooks": {"PreToolUse": [{"matcher": "*", "hooks": [
        {"type": "command", "command": pycmd(GF_SCRIPTS / "q-gate", "pretool"), "timeout": 30}]}]}},
        open(opq.WORKER_SETTINGS, "w"), indent=2)
    if not adopt:
        opq.db().close()  # create the queue (or add any new columns to an existing one)
    return created


# Which config lines an answer decides (on a re-run, a given answer only fills settings the file doesn't set yet).
ANSWER_KEYS = {"ACCOUNTS": ["ACCOUNTS", "GODFATHER_ACCOUNT", "TARGET_PRESENT", "TARGET_AWAY", "LAUNCH_CAP", "HARD_CAP"],
               "PROJECTS": ["TRUST_DIRS"], "OFF_HOURS": ["OFF_HOURS"], "OFF_DAYS": ["OFF_DAYS"], "UI_PORT": ["UI_PORT"],
               "TRACKER": ["PROJECT_TRACKER"], "DISPLAY_NAME": ["DISPLAY_NAME"],
               "WHO": ["PRESET", "THEME", "VOICE", "VOICE_OWN", "REGISTER"], "PERSONA": ["VOICE", "VOICE_OWN"]}
WHO_KEYS = ("PRESET", "THEME", "VOICE", "VOICE_OWN", "REGISTER")


def old_gb_notes(text: str):
    """#57: memory is a share of RAM now. An older config's MEM_LAUNCH_GB / MEM_CRITICAL_GB lines stay (they still count,
    as that share of this machine); say what they come to, and how to move to the % keys."""
    have = opq._read_kv_text(text)
    tot = opq.ram_gb()
    for gb_key, pct_key in (("MEM_LAUNCH_GB", "MEM_LAUNCH_PCT"), ("MEM_CRITICAL_GB", "MEM_CRITICAL_PCT")):
        v = have.get(gb_key)
        try:
            pct = opq._r1(100 * float(v) / tot) if v is not None and tot else None
        except ValueError:
            pct = None
        if pct is None:
            continue
        note(f"{gb_key}={v} is kept: {pct}% of this computer's {opq.fmt_gb(tot)} GB. Memory is set in % now: "
             f"{pct_key}={pct} says the same (the dashboard's Edit memory or `q memory` switches it over)")


def write_config(a: dict, given: set, adopt: bool) -> bool:
    """Write the settings; True when it set who they are or their voice (so the OPERATOR.md block follows)."""
    cf = opq.CONFIG_FILE
    first = not cf.exists()
    decided = settings_from(a)
    text = cf.read_text() if cf.exists() else (
        "# Varys settings. Uncomment a line to change it; the next tick (within 3 minutes) picks it up.\n"
        "# Written by setup.sh, which never changes a line you have set.\n\n")
    have_set = set(re.findall(r"^([A-Z_0-9]+)=", text, re.M))
    have_any = set(re.findall(r"^#?\s*([A-Z_0-9]+)=", text, re.M))
    if first:
        add = dict(decided)
    else:
        keys = {k for g in given for k in ANSWER_KEYS.get(g, [g] if g in opq.DEFAULTS else [])}
        add = {k: v for k, v in decided.items() if k in keys and k not in have_set}
    persona_added = any(k in add for k in WHO_KEYS)
    # The upgrade rule (#59): never asked, but its OPERATOR.md was written by hand (or an older install set a persona
    # key): "own", in technical words, as it always was. Nothing in OPERATOR.md is rewritten.
    adopted = {}
    if "PRESET" not in have_set and "PRESET" not in add and opq.adopted_own({**opq.DEFAULTS, **opq._read_kv(cf), **add}):
        adopted = {"PRESET": "own", **({} if "REGISTER" in have_set or "REGISTER" in add else {"REGISTER": "technical"})}
        add.update(adopted)
    new_defaults = [] if adopt else [f"# {k}={v}" for k, v in opq.DEFAULTS.items() if k not in have_any and k not in add]
    step(f"Settings {tilde(cf)}: " + ("written (every default listed, commented)" if first else
                                      ("kept" + ("; adding what it doesn't set yet" if add else ", unchanged")) if adopt else
                                      "kept; new settings " + ("added" if add or new_defaults else "none")))
    for k, v in add.items():
        note(f"{k}={v}")
    old_gb_notes(text)
    if adopted:
        note("(OPERATOR.md says how to talk to you in its own words: who you are is your own, in technical words, as before; "
             "nothing in it is rewritten, and the dashboard won't ask)")
    if not act() or not (add or new_defaults):
        return persona_added
    cf.parent.mkdir(parents=True, exist_ok=True)
    if cf.exists():
        shutil.copy2(cf, f"{cf}.bak-{time.strftime('%Y%m%d-%H%M%S')}")
    body = text.rstrip("\n") + "\n"
    if add:
        body += ("" if first else "\n# Added by setup.sh " + time.strftime("%Y-%m-%d") + "\n") + "".join(f"{k}={v}\n" for k, v in add.items())
    if new_defaults:
        body += "\n# Defaults (uncomment to change):\n" + "\n".join(new_defaults) + "\n"
    tmp = cf.with_suffix(".tmp")
    tmp.write_text(body)
    os.replace(tmp, cf)
    return persona_added


def ui_token():
    step(f"Dashboard token {tilde(opq.UI_TOKEN_FILE)} (its buttons need it)")
    if act():
        run([sys.executable, str(HERE / "varys-ui"), "--init-token"], check=True)


def _json(path: Path) -> dict:
    try:
        d = json.loads(path.read_text())
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def accept_bypass(accts: list[tuple[str, str]], a: dict):
    if a.get("BYPASS_ACCEPTED") != "on":
        return
    step("Accept bypass-permissions mode once for each chosen account (you said yes: BYPASS_ACCEPTED=on)")
    for name, d in accts:
        path = Path(d) / "settings.json"
        try:
            s = json.loads(path.read_text())
        except FileNotFoundError:
            s = {}
        except ValueError:
            note(f"{name}: skipped, {tilde(path)} isn't valid JSON")
            continue
        if s.get("skipDangerousModePermissionPrompt") is True:
            note(f"{name}: already accepted")
            continue
        note(f"{name}: skipDangerousModePermissionPrompt in {tilde(path)}")
        if act():
            if path.exists():
                shutil.copy2(path, f"{path}.bak-varys-{time.strftime('%Y%m%d-%H%M%S')}")
            s["skipDangerousModePermissionPrompt"] = True
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_name(path.name + ".tmp")
            tmp.write_text(json.dumps(s, indent=2) + "\n")
            os.replace(tmp, path)


def edit_hook(path: Path, add: bool) -> str:
    """The PermissionRequest gate hook in one account's settings.json; a backup beside it when it changes."""
    try:
        s = json.loads(path.read_text())
    except FileNotFoundError:
        s = {}
    except ValueError:
        return "skipped: not valid JSON"
    before = json.dumps(s, sort_keys=True)
    hooks = s.setdefault("hooks", {})
    groups = hooks.get("PermissionRequest", [])
    for g in groups:
        # Match on the command too: some tools rewrite settings.json and drop keys they don't know.
        g["hooks"] = [h for h in g.get("hooks", []) if h.get("_managedBy") not in (MARK, LEGACY_MARK)
                      and not re.search(r"(varys/scripts|varys-app/app/[^/]+/skills/(varys|godfather)/scripts)/q-gate",
                                        h.get("command", ""))]
    groups = [g for g in groups if g.get("hooks")]
    if add:
        groups.append({"matcher": "*", "hooks": [{"type": "command", "command": pycmd(GF_SCRIPTS / "q-gate", "permission"),
                                                  "timeout": 30, "_managedBy": MARK}]})
    if groups:
        hooks["PermissionRequest"] = groups
    else:
        hooks.pop("PermissionRequest", None)
    if not hooks:
        s.pop("hooks", None)
    if json.dumps(s, sort_keys=True) == before:
        return "unchanged"
    if not act():
        return "would change"
    path.parent.mkdir(parents=True, exist_ok=True)
    write_settings(path, s)
    return "updated"


def write_settings(path: Path, s: dict):
    """Write an account's settings.json, its mode kept. #163: a one-year-token seat's holds its token, so it stays 600 and
    gets no backup beside it (a backup would be a second copy of the credential); any other gets one when it changes."""
    mode, token = 0o644, False
    if path.exists():
        mode = os.stat(path).st_mode & 0o777
        token = "CLAUDE_CODE_OAUTH_TOKEN" in path.read_text(errors="replace")
        if not token:
            shutil.copy2(path, f"{path}.bak-varys-{time.strftime('%Y%m%d-%H%M%S')}")
    if token or "CLAUDE_CODE_OAUTH_TOKEN" in json.dumps(s.get("env") or {}):
        mode = 0o600
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    with os.fdopen(fd, "w") as f:
        f.write(json.dumps(s, indent=2) + "\n")
    os.chmod(tmp, mode)
    os.replace(tmp, path)


def hooks(accts: list[tuple[str, str]], add=True):
    step("The permission gate in each account's settings.json: " + (
        "answers permission prompts only when a session runs unattended or you're away, and stops what only you decide"
        if add else "remove"))
    for name, d in accts:
        note(f"{name} ({tilde(d)}): {edit_hook(Path(d) / 'settings.json', add)}")


def link_target(p: Path) -> str:
    """Where a link (a symlink, or a junction on Windows) points; '' when it isn't one."""
    if plat.WINDOWS:
        return sw.read_link(p) or ""
    return os.readlink(p) if p.is_symlink() else ""


def skill_links(accts: list[tuple[str, str]], add=True):
    """Outside a plugin install, each account sees the skills through links (`varys`, `varys-session-tools`: never
    upstream's `varys` and `session-tools`, so both can be installed)."""
    if add and "/plugins/" in str(REPO).replace("\\", "/"):
        return  # installed as a Claude Code plugin: the plugin brings its skills itself
    step("The skills in each account (so any session knows \"add this to my queue\"): " + ("link" if add else "unlink"))
    for _, d in accts:
        for sk, installed in SKILLS.items():
            link = Path(d) / "skills" / installed
            target = CURRENT / "skills" / sk
            ours = str(APP_ROOT).replace("\\", "/") in link_target(link).replace("\\", "/")
            if add:
                if link.exists() and not ours:
                    note(f"! {tilde(link)} exists and isn't this package's: left alone")
                    continue
                note(tilde(link))
                if act():
                    link.parent.mkdir(parents=True, exist_ok=True)
                    if plat.WINDOWS:
                        sw.point_junction(link, target)
                    else:
                        if link.is_symlink():
                            link.unlink()
                        link.symlink_to(target)
            elif ours:
                note(f"remove {tilde(link)}")
                if act():
                    sw.drop_link(link) if plat.WINDOWS else link.unlink()


def pycmd(script: Path, *args: str) -> str:
    """A hook's command line: python3 "<script>" args (Windows: this Python's full path, forward slashes, for Git Bash)."""
    if plat.WINDOWS:
        return sw.hook_command(script, *args)
    return " ".join([f'python3 "{script}"', *args])


def python3() -> str:
    if plat.WINDOWS:
        return sw.python_exe()
    return shutil.which("python3") or sys.executable


def systemd_units(port: str) -> dict:
    path = f"{BIN}:{Path(shutil.which('claude') or BIN / 'claude').parent}:/usr/local/bin:/usr/bin:/bin"
    py = python3()
    return {
        "varys.service": f"""[Unit]
Description=Varys: one tick of the queue (its hands)

[Service]
Type=oneshot
Environment=PATH={path}
Environment=DBUS_SESSION_BUS_ADDRESS=unix:path=%t/bus
# The sessions it starts live in tmux, in scopes of their own: never let systemd clean them up with this unit.
KillMode=process
ExecStart={py} %h/.local/share/varys-app/app/current/skills/varys/scripts/q-dispatch
TimeoutStartSec=900
""",
        "varys.timer": """[Unit]
Description=Varys: a tick every 3 minutes

[Timer]
OnBootSec=2min
OnUnitInactiveSec=3min
Persistent=false

[Install]
WantedBy=timers.target
""",
        "varys-ui.service": f"""[Unit]
Description=Varys dashboard (http://localhost:{port})

[Service]
Environment=PATH={path}
Environment=DBUS_SESSION_BUS_ADDRESS=unix:path=%t/bus
ExecStart={py} %h/.local/share/varys-app/app/current/skills/varys/scripts/varys-ui
Restart=always
RestartSec=5

[Install]
WantedBy=default.target
""",
    }


def plist(label: str, script: str, interval: int | None, args: tuple = ()) -> str:
    path = f"{BIN}:{Path(shutil.which('claude') or BIN / 'claude').parent}:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"
    log = HOME / f"Library/Logs/{label}.log"
    timing = (f"  <key>StartInterval</key><integer>{interval}</integer>\n" if interval
              else "  <key>KeepAlive</key><true/>\n")
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>{label}</string>
  <key>ProgramArguments</key><array><string>{python3()}</string><string>{GF_SCRIPTS / script}</string>{"".join(f"<string>{x}</string>" for x in args)}</array>
  <key>EnvironmentVariables</key><dict><key>PATH</key><string>{path}</string></dict>
  <key>RunAtLoad</key><true/>
{timing}  <key>AbandonProcessGroup</key><true/>
  <key>StandardOutPath</key><string>{log}</string>
  <key>StandardErrorPath</key><string>{log}</string>
</dict>
</plist>
"""


LAUNCHD = {"local.varys.dispatch": ("q-dispatch", 180), "local.varys.ui": ("varys-ui", None)}


def services(a: dict, remove=False):
    kind = service_kind()
    if a.get("SERVICES") == "off" and not remove:
        step("Background services: off (SERVICES=off). Run a tick yourself: q-dispatch (every 3 minutes keeps it going)")
        return
    if kind == "systemd":
        step("systemd user units: varys.timer (a tick every 3 min) and varys-ui.service (the dashboard)"
             + (": remove" if remove else ""))
        if not act():
            return
        if remove:
            run(["systemctl", "--user", "disable", "--now", "varys.timer", "varys-ui.service"])
            run(["systemctl", "--user", "stop", plat.AWAKE_UNIT])
            for u in systemd_units("0"):
                (UNIT_DIR / u).unlink(missing_ok=True)
            run(["systemctl", "--user", "daemon-reload"])
            return
        UNIT_DIR.mkdir(parents=True, exist_ok=True)
        for name, body in systemd_units(str(a["UI_PORT"])).items():
            (UNIT_DIR / name).write_text(body)
        run(["systemctl", "--user", "daemon-reload"])
        run(["systemctl", "--user", "enable", "--now", "varys.timer"])
        run(["systemctl", "--user", "enable", "varys-ui.service"])
        run(["systemctl", "--user", "restart", "varys-ui.service"])
        if run(["loginctl", "show-user", os.environ.get("USER", ""), "-p", "Linger", "--value"]).stdout.strip() != "yes":
            if run(["loginctl", "enable-linger", os.environ.get("USER", "")]).returncode != 0:
                note(f"! couldn't turn on lingering (so it keeps running when you log out): sudo loginctl enable-linger {os.environ.get('USER', '')}")
    elif kind == "launchd":
        step("launchd agents: local.varys.dispatch (a tick every 3 min) and local.varys.ui (the dashboard)"
             + (": remove" if remove else ""))
        if not act():
            return
        uid = str(os.getuid())
        for label, (script, interval) in LAUNCHD.items():
            p = AGENTS_DIR / f"{label}.plist"
            run(["launchctl", "bootout", f"gui/{uid}/{label}"])
            if remove:
                p.unlink(missing_ok=True)
                continue
            AGENTS_DIR.mkdir(parents=True, exist_ok=True)
            (HOME / "Library/Logs").mkdir(parents=True, exist_ok=True)
            p.write_text(plist(label, script, interval))
            if run(["launchctl", "bootstrap", f"gui/{uid}", str(p)]).returncode != 0:
                run(["launchctl", "load", "-w", str(p)])
    elif kind == "tasks":
        step("Task Scheduler tasks, per user: \\Varys\\Dispatch (a tick every 3 min, wakes the PC) and \\Varys\\Dashboard (at sign-in)"
             + (": remove" if remove else ""))
        note("they run while you are signed in (Windows runs a user's tasks no other way without a stored password)")
        if not act():
            return
        if remove:
            plat.awake_stop(opq.STATE_DIR)
            note(", ".join(f"{k}: {'removed' if v else 'not removed'}" for k, v in sw.remove_tasks(["timer", "dashboard"]).items()) or "none there")
            return
        for k, ok in sw.install_tasks(["timer", "dashboard"], GF_SCRIPTS, HOME).items():
            note(f"{plat.win.task_path(k)}: {'registered' if ok else '! schtasks refused it'}")
        plat.service_start("dashboard")
    else:
        step("No systemd user services or launchd here: nothing runs the tick by itself")
        note("Run it in a tmux window: while true; do q-dispatch; sleep 180; done  (and varys-ui for the dashboard)")


# ── a node of another Varys (#263) ────────────────────────────────────────────────────────

NODE_LABEL = "local.varys.node"


def node_units() -> dict:
    path = f"{BIN}:{Path(shutil.which('claude') or BIN / 'claude').parent}:/usr/local/bin:/usr/bin:/bin"
    return {
        "varys-node.service": f"""[Unit]
Description=Varys node: hello to the hub, start and stop what it sends

[Service]
Type=oneshot
Environment=PATH={path}
Environment=DBUS_SESSION_BUS_ADDRESS=unix:path=%t/bus
# The sessions it starts live in tmux, in scopes of their own: never let systemd clean them up with this unit.
KillMode=process
ExecStart={python3()} %h/.local/share/varys-app/app/current/skills/varys/scripts/q node tick --quiet
TimeoutStartSec=600
""",
        "varys-node.timer": """[Unit]
Description=Varys node: a hello every minute

[Timer]
OnBootSec=1min
OnUnitInactiveSec=1min
Persistent=false

[Install]
WantedBy=timers.target
""",
    }


def node_services(remove=False):
    kind = service_kind()
    if kind == "systemd":
        step("systemd user units: varys-node.timer (a hello to the hub every minute)" + (": remove" if remove else ""))
        if not act():
            return
        if remove:
            run(["systemctl", "--user", "disable", "--now", "varys-node.timer"])
            for u in node_units():
                (UNIT_DIR / u).unlink(missing_ok=True)
            run(["systemctl", "--user", "daemon-reload"])
            return
        UNIT_DIR.mkdir(parents=True, exist_ok=True)
        for name, body in node_units().items():
            (UNIT_DIR / name).write_text(body)
        run(["systemctl", "--user", "daemon-reload"])
        run(["systemctl", "--user", "enable", "--now", "varys-node.timer"])
        if run(["loginctl", "show-user", os.environ.get("USER", ""), "-p", "Linger", "--value"]).stdout.strip() != "yes":
            run(["loginctl", "enable-linger", os.environ.get("USER", "")])
    elif kind == "launchd":
        step(f"launchd agent: {NODE_LABEL} (a hello to the hub every minute)" + (": remove" if remove else ""))
        if not act():
            return
        uid, p = str(os.getuid()), AGENTS_DIR / f"{NODE_LABEL}.plist"
        run(["launchctl", "bootout", f"gui/{uid}/{NODE_LABEL}"])
        if remove:
            p.unlink(missing_ok=True)
            return
        AGENTS_DIR.mkdir(parents=True, exist_ok=True)
        (HOME / "Library/Logs").mkdir(parents=True, exist_ok=True)
        p.write_text(plist(NODE_LABEL, "q", 60, ("node", "tick", "--quiet")))
        if run(["launchctl", "bootstrap", f"gui/{uid}", str(p)]).returncode != 0:
            run(["launchctl", "load", "-w", str(p)])
    elif kind == "tasks":
        step("Task Scheduler task: \\Varys\\Node (a hello to the hub every minute)" + (": remove" if remove else ""))
        if not act():
            return
        if remove:
            sw.remove_tasks(["node"])
            return
        for k, ok in sw.install_tasks(["node"], GF_SCRIPTS, HOME).items():
            note(f"{plat.win.task_path(k)}: {'registered' if ok else '! schtasks refused it'}")
    elif not remove:
        step("No systemd user services or launchd here: run the node's minute yourself")
        note("while true; do q node tick; sleep 60; done")


def install_node(a: dict, given: set) -> int:
    """setup.sh --node: this computer becomes a node of another Varys. q, the gate, rc-new and a timer that says
    hello to the hub every minute. Not here: the dashboard, Varys's own session, the publisher, the back office."""
    accts = parse_accounts(a["ACCOUNTS"])
    bad = preflight()
    if bad and not PLAN:
        print("\nFix what's marked ✗, then run setup.sh --node again. Nothing was changed.")
        return 1
    step(f"Varys {version()} · node install: q, the gate, worker settings, rc-new, the node timer (every minute)")
    note("Not installed here: the dashboard, Varys's own session, the publisher, the back office.")
    note(f"accounts  {a['ACCOUNTS']}  (their tokens and logins stay on this computer)")
    copy_runtime()
    session_tools(a)
    link_commands()
    write_config(a, given, False)
    step(f"The gate for the sessions the hub sends here: {tilde(opq.WORKER_SETTINGS)}")
    if act():
        opq.DATA_DIR.mkdir(parents=True, exist_ok=True)
        opq.STATE_DIR.mkdir(parents=True, exist_ok=True)
        json.dump({"hooks": {"PreToolUse": [{"matcher": "*", "hooks": [
            {"type": "command", "command": pycmd(GF_SCRIPTS / "q-gate", "pretool"), "timeout": 30}]}]}},
            open(opq.WORKER_SETTINGS, "w"), indent=2)
        opq.db().close()
    hooks(accts, add=True)
    accept_bypass(accts, a)
    node_services()
    if PLAN:
        print("\nThis was a plan: nothing changed. Run setup.sh --node again without --plan to do it.")
        return 0
    import opq_nodes
    c = opq_nodes.conf()
    print("\nDone: a node install." + (f" Joined {c['hub']} as {c['name']}." if c else """ Next, with the code from the hub's
  + Computer (or q node add <name> there):
    q node join https://<hub>.<tailnet>.ts.net <CODE> --name <name>""") + """
  Then the workspaces this computer may work in, by the hub's names: q node ws add <name> <folder>
  And its accounts (#163's flow, here): q account add <name> --token
  Health: q node status.   Undo: setup.sh --uninstall""")
    return 0


def lockscreen(a: dict, given: set):
    """#52, optional: KDE Plasma's lock screen shows the dashboard's picture of the queue while the PC is locked. Setup
    installs the wallpaper plugin and turns the picture on (LOCK_VIEW=ambient); switching the lock screen to it is the
    operator's one command, printed here with its undo. macOS (#63): lockscreen_mac()."""
    if plat.WINDOWS:
        step("Lock screen: not on Windows (Windows draws its own; Varys's picture is for KDE Plasma and macOS)")
        return
    if plat.DARWIN:
        return lockscreen_mac(a, given)
    step("Lock screen (optional): a picture of the queue on KDE Plasma's lock screen")
    ok, why = gl.support()
    want = a.get("LOCKSCREEN") == "on"
    installed = (gl.plugin_dir() / "metadata.json").exists()
    in_use = gl.read_lockrc("Greeter", "WallpaperPlugin") == gl.PLUGIN_ID
    if not ok:
        note(f"skipped: {why}")
        return
    if not want:
        if not installed:
            note("off (LOCKSCREEN=on adds it: counts, task numbers, accounts and the machine; no names or text)")
        elif in_use:
            note("off, but the lock screen still uses the plugin, so it stays. Switch the lock screen back first:")
            note(f"  {gl.UNDO}")
            note("then run setup.sh again with LOCKSCREEN=off")
        else:
            note(f"off: remove the plugin from {tilde(gl.plugin_dir())}; the dashboard stops drawing (LOCK_VIEW=off)")
            if act():
                r = run(["kpackagetool6", "-t", "Plasma/Wallpaper", "-r", gl.PLUGIN_ID])
                if r.returncode:
                    note(f"! kpackagetool6: {(r.stderr or r.stdout).strip()[-200:]}")
                opq.set_config("LOCK_VIEW", "off")
        return
    image = gl.read_lockrc("Greeter][Wallpaper][org.kde.image][General", "Image")
    image = image[7:] if image.startswith("file://") else image
    frame = gl.frame_path()
    note(f"{'update' if installed else 'install'} the plugin {gl.PLUGIN_ID} in {tilde(gl.plugin_dir())} (kpackagetool6)")
    note(f"over your lock-screen wallpaper: {tilde(image) if image else '(none set: a dark background)'}")
    note(f"the dashboard draws {tilde(str(frame))} every 30 s while locked; nothing while unlocked")
    note("shown: Varys's lamp, counts, task numbers and sizes, accounts' use, the machine, time since you locked")
    note("never: names, Slack or chat text, plan or step text, questions, links, paths, workspaces (titles: LOCK_TITLES=short)")
    if act():
        import tempfile
        from xml.sax.saxutils import escape
        with tempfile.TemporaryDirectory() as tmp:
            pkg = Path(tmp) / gl.PLUGIN_ID
            shutil.copytree(gl.PLUGIN_SRC, pkg)
            xml = pkg / "contents/config/main.xml"
            text = xml.read_text()
            for name, value in (("FallbackImage", image), ("FramePath", str(frame))):
                text = re.sub(rf'(<entry name="{name}"[^>]*>.*?<default>)(</default>)', lambda m: m.group(1) + escape(value) + m.group(2),
                              text, count=1, flags=re.S)
            xml.write_text(text)
            r = run(["kpackagetool6", "-t", "Plasma/Wallpaper", "-u" if installed else "-i", str(pkg)])
        if r.returncode:
            note(f"! kpackagetool6 couldn't {'update' if installed else 'install'} it: {(r.stderr or r.stdout).strip()[-300:]}")
            return
        if not installed or "LOCKSCREEN" in given:  # a plain re-run keeps what Personalise set
            opq.set_config("LOCK_VIEW", "ambient")
    if in_use:
        note("the lock screen already uses it")
        return
    note("Your one step, when you want it (setup never changes the lock screen):")
    note(f"  back up:  {gl.BACKUP}")
    note(f"  switch:   {gl.SWITCH}")
    note("            (or System Settings → Screen Locking → Appearance → Wallpaper type: Varys)")
    note("  check:    lock once (Meta+L)")
    note(f"  undo:     {gl.UNDO}")
    note("            (your wallpaper setting is untouched, so that is all it takes; if the lock screen ever misbehaves,")
    note("            loginctl unlock-session from a text console, Ctrl+Alt+F3)")


def lockscreen_mac(a: dict, given: set):
    """#63, optional: macOS lets no app draw on its lock screen, so the picture is a screen saver in front of it
    (Varys.saver, a web view of the dashboard's /lock/saver.html). Setup builds it here with the Command Line Tools,
    signs it ad hoc, installs it in ~/Library/Screen Savers (over one of ours only) and turns the picture on; picking
    it is the operator's one step, printed here with its undo. Setup never picks the screen saver."""
    step("Lock screen (optional): the queue in front of your Mac's lock screen")
    dest = gl.saver_dir()
    want = a.get("LOCKSCREEN") == "on"
    installed = gl.saver_ours(dest)
    if not want:
        if installed:
            note(f"off: remove the screen saver {tilde(dest)}; the dashboard stops drawing (LOCK_VIEW=off)")
            note("  (if it was your screen saver, macOS goes back to one of its own)")
            if act():
                if not gl.remove_saver():
                    note(f"! couldn't remove {tilde(dest)}")
                opq.set_config("LOCK_VIEW", "off")
        elif dest.exists():
            note(f"off; {tilde(dest)} isn't one setup made: left alone")
        else:
            note("off (LOCKSCREEN=on adds it: counts, task numbers, accounts and the machine; no names or text)")
        return
    ok, why = gl.support()
    if not ok:
        note(f"skipped: {why}")
        return
    if dest.exists() and not installed:
        note(f"! {tilde(dest)} exists and isn't one setup made: left alone (move it away, then run setup.sh again)")
        return
    port = a["UI_PORT"]  # the answer, or the settings file's (defaults() reads it)
    note(f"{'update' if installed else 'install'} the screen saver {tilde(dest)}")
    note("  (built here with the Command Line Tools' clang, signed for this Mac only)")
    note(f"it shows {gl.saver_url(port)}; the dashboard draws a")
    note("  picture only while the screen saver asks and you're away")
    note("shown: Varys's lamp, counts, task numbers and sizes, accounts' use, the machine, time since you left")
    note("never: names, Slack or chat text, plan or step text, questions, links, paths, workspaces (titles: LOCK_TITLES=short)")
    if act():
        built, msg = gl.build_saver(port, version())
        if not built:
            note(f"! {msg}")
            if installed:
                note(f"  the installed one stays as it was: {tilde(dest)}")
            return
        if not installed or "LOCKSCREEN" in given:  # a plain re-run keeps what Settings set
            opq.set_config("LOCK_VIEW", "ambient")
    note("Your one step, when you want it (setup never picks your screen saver):")
    note(f"  pick it:  {gl.SAVER_PICK}")
    note(f"  lock:     {gl.SAVER_LOCK}")
    note(f"  check:    {gl.SAVER_CHECK}   (or a hot corner; Ctrl-Cmd-Q locks without the screen saver)")
    note(f"  undo:     {gl.SAVER_UNDO}")


def remote(a: dict) -> dict:
    """#197: the phone link, on by default (REMOTE=tailscale; the operator asked for it). Wherever Tailscale here is logged in with HTTPS: one forward, https on 443 of this
    computer's tailnet name to the dashboard on 127.0.0.1 (never Funnel), for the owner's own login, no code. Without
    Tailscale, or logged out: nothing changes, it says the one step, and the tick turns the link on by itself once it can.
    REMOTE=off: a forward of ours that is left is taken down. Returns what opq_remote.ensure() said."""
    off = opq_remote.kind({"REMOTE": a.get("REMOTE")}) == "off"
    step("Phone link" + (": off (REMOTE=off)" if off else ": your tailnet name → the dashboard, your own login only (REMOTE=tailscale)"))
    e = opq_remote.ensure(cfg={**opq.config(), "REMOTE": a.get("REMOTE") or "tailscale", "UI_PORT": str(a["UI_PORT"])}, dry=not act())
    if e["did"]:
        note(("would have " if not act() else "") + e["did"])
    if e["state"] == "up":
        note(f"{'on' if act() else 'would be on'}: {e['line'][4:]} · open it on a phone with Tailscale on, signed in as "
             f"{e['user']}: no code to type")
    elif e["state"] in ("off", "absent"):
        note(e["line"][5:] + (" " + e["next"] if e["state"] == "absent" else ""))
    else:
        note(f"! {e['line'][5:]} {e['next']}")
    return e


def desktop_app(a: dict, remove: bool = False):
    """The desktop app (#51): the icon in the app launcher (Linux: a .desktop file and hicolor icons; macOS:
    ~/Applications/Varys.app), and the window at login when asked. Only files it wrote are replaced or removed."""
    if remove:
        step("Desktop app: remove the launcher icon" + (" and the window at login" if opq_app.app_status()["autostart"] else ""))
        for line in opq_app.remove_desktop(plan=PLAN) or ["nothing to remove"]:
            note(line)
        return
    on, auto = a.get("APP_ICON") == "on", a.get("APP_AUTOSTART") == "on"
    step("Desktop app: " + ("a Varys icon in your app launcher" if on else "no launcher icon (APP_ICON=off)"))
    for line in opq_app.install_desktop(icon=on, autostart=auto, plan=PLAN, version=version()):
        note(line)
    if on:
        b = plat.app_browser(a.get("APP_BROWSER") or "")
        note(f"window: {b}, its own profile in {tilde(opq_app.window_profile())}" if b else
             "window: no Chromium-family browser found, so the icon opens a tab in your default browser "
             "(install Chromium, Chrome, Edge or Brave for a window of its own)")
        note("a second click: " + ("brings the window forward" if plat.DARWIN or plat.kwin() else
                                   "opens a second window (this desktop gives no way to bring one forward)"))
        if not plat.graphical():
            note("! no desktop found in this session: the icon shows up in the launcher of your next desktop login")
    note(f"open the window at login: {'yes' if auto else 'no'}  (APP_AUTOSTART={'off' if auto else 'on'} to change)")


def start(a: dict):
    if a["START"] != "on":
        return
    step(f"Start: one tick now (it starts Varys in {sessions.BACKEND}, on your first account)")
    if act():
        env = {k: v for k, v in os.environ.items() if not k.startswith(("OPQ_TASK", "OPQ_ROLE", "OPQ_SESSION", "OPQ_UNATTENDED"))}
        r = run([python3(), str(GF_SCRIPTS / "q-dispatch")], env=env, timeout=600)
        tail = [x for x in r.stdout.splitlines() if x.strip()][-4:]
        note("\n".join(tail) or "ticked")


# ── adopt / rollback ──────────────────────────────────────────────────────────────────────────

def legacy_skill() -> Path | None:
    """The unpackaged install's skill folder, found from where its commands point."""
    q = BIN / "q"
    if q.is_symlink():
        t = Path(os.readlink(q))
        t = t if t.is_absolute() else (BIN / t)
        if t.parent.name == "scripts" and t.parent.parent.name == "varys" and str(APP_ROOT) not in str(t):  # not the app's own (kc6.7)
            return t.parent.parent
    d = HOME / ".claude/skills/varys"
    if d.is_symlink():
        return None  # Varys: this package's own installed skill (a link into the app), never an unpackaged install
    if (d / "scripts").is_symlink():
        return None  # the compatibility link an earlier adopt left: already adopted
    return d if (d / "scripts/q-dispatch").exists() else None


def adopt_backup(accts, legacy: Path) -> Path:
    stamp = time.strftime("%Y%m%d-%H%M%S")
    b = opq.DATA_DIR / "backups" / f"adopt-{stamp}"
    step(f"Backup before the switch: {tilde(b)} (settings files, units, the old skill folder's place, a rollback script)")
    if not act():
        return b
    b.mkdir(parents=True)
    for name, d in accts:
        f = Path(d) / "settings.json"
        if f.exists():
            shutil.copy2(f, b / f"settings-{name}.json")
    for f in ("varys.service", "varys.timer", "varys-ui.service", "varys-sessions.service", "varys-sessions.timer"):
        if (UNIT_DIR / f).exists():
            shutil.copy2(UNIT_DIR / f, b / f)
    for f in (opq.CONFIG_FILE, opq.RS_CONFIG):
        if f.exists():
            shutil.copy2(f, b / f.name.replace("config", f"{f.parent.name}.config"))
    links = {c: os.readlink(BIN / c) for c in CMDS + ["rc-new", "rc-close", "rc-ensure", "rc-prune", "claude-rc-launcher"]
             if (BIN / c).is_symlink()}
    (b / "links.json").write_text(json.dumps(links, indent=2))
    aside = b / "skill-varys"
    rs_old = Path(links.get("rc-new", str(HOME / ".claude/skills/remote-sessions/scripts/rc-new"))).parent
    (b / "rollback.sh").write_text(f"""#!/usr/bin/env bash
# Put this computer back on the install from before {stamp}: the old skill folder, its commands, units and hooks.
# The queue, plans and Varys's notebook were never changed by the switch, so they need nothing.
set -euo pipefail
B="$(cd "$(dirname "$0")" && pwd)"
systemctl --user disable --now varys.timer varys-ui.service 2>/dev/null || true
if [ -L "{legacy}/scripts" ]; then rm "{legacy}/scripts"; rmdir "{legacy}"; fi   # the compatibility link adopt left
[ -e "{legacy}" ] || mv "$B/skill-varys" "{legacy}"
{chr(10).join(f'cp "$B/settings-{n}.json" "{d}/settings.json"' for n, d in accts if (Path(d) / 'settings.json').exists())}
for c in {' '.join(CMDS)}; do rm -f "{BIN}/$c"; done
for l in {' '.join(f'"{l}"' for l in (HOME / ".claude/skills/varys", HOME / ".claude/skills/varys-session-tools"))}; do [ -L "$l" ] && rm -f "$l"; done
bash "{legacy}/scripts/install.sh"
[ -f "{rs_old}/install.sh" ] && bash "{rs_old}/install.sh" --launcher off >/dev/null || true
cp "$B/varys.config" "{opq.CONFIG_FILE}" 2>/dev/null || true
systemctl --user daemon-reload; systemctl --user restart varys.timer varys-ui.service
echo "rolled back: the old skill is live again ({legacy})"
""")
    os.chmod(b / "rollback.sh", 0o755)
    return b


def move_aside(legacy: Path, backup: Path):
    step(f"Move the old skill folder {tilde(legacy)} aside (so only one skill answers \"Varys\")")
    note(f"to {tilde(backup / 'skill-varys')}")
    note(f"and leave {tilde(legacy / 'scripts')} → the package's scripts (no SKILL.md, so not a skill): sessions still")
    note("running were started with hooks at the old paths, and those keep working until they end")
    if act():
        shutil.move(str(legacy), str(backup / "skill-varys"))
        legacy.mkdir()
        (legacy / "scripts").symlink_to(GF_SCRIPTS)


# ── status / uninstall ────────────────────────────────────────────────────────────────────────

def status():
    print(f"package     {REPO}  (version {version()})")
    cur = link_target(CURRENT) or None
    print(f"installed   {tilde(CURRENT)} → {cur}" if cur else "installed   not yet (setup.sh)")
    for c in CMDS:
        p = BIN / c
        if plat.WINDOWS:
            print(f"command     {c:12} {'a launcher (varys)' if sw.is_ours(BIN, c) else 'missing' if not (BIN / (c + '.cmd')).exists() else 'a file, not ours'}")
        else:
            print(f"command     {c:12} {os.readlink(p) if p.is_symlink() else ('missing' if not p.exists() else 'a file, not ours')}")
    for mine in USER_CMDS:
        p = USER_BIN / mine
        print(f"you type    {mine:12} {os.readlink(p) if p.is_symlink() else 'missing'}")
    print(f"services    timer {plat.service_state('timer') or '?'}, dashboard {plat.service_state('dashboard') or '?'} ({service_kind()})")
    alive = sessions.alive(opq.GODFATHER)
    print(f"varys       {f'running in {sessions.BACKEND} (varys to open it)' if alive else 'not running (the next tick starts it)'}")
    app = opq_app.app_status()
    print(f"app         icon {'yes: ' + tilde(app['desktop_file']) if app['icon'] else 'no (APP_ICON=on, then setup.sh)'}; "
          f"window at login {'yes' if app['autostart'] else 'no'}; window "
          + (f"{'open' if app['window'] else 'closed'} ({app['browser']})" if app['browser'] else "in a browser tab (no Chromium-family browser)"))
    sd = opq_app.shutdown_state(opq.db())
    if sd:
        print(f"shut down   since {time.strftime('%a %d %b %H:%M', time.localtime(sd['at']))}: varys open (or q start) starts it")
    print(f"settings    {tilde(opq.CONFIG_FILE)}{'' if opq.CONFIG_FILE.exists() else ' (missing)'}")
    rv = opq_remote.view()  # #197
    print(f"phone link  {rv['line']}" + ("" if rv["line"].startswith(("On: ", "Off")) else f" Next: {rv['next']}")
          + f" · {len(opq_remote.devices(opq.db()))} phone(s)")
    for a in opq.accounts():
        print(f"account     {a['name']:8} {tilde(a['dir'])}  login {'yes' if plat.has_login(a['dir'], HOME) else 'NO'}")
    ls = gl.status()
    if ls.get("platform") == "darwin" and ls["installed"]:
        to, fr = ls.get("shown_to"), ls.get("shown_from")
        shown = ("not shown yet (pick it: " + gl.SAVER_PICK + ")" if not to else
                 f"last shown {time.strftime('%a %d %b %H:%M', time.localtime(to))}"
                 + (f", for {gl._dur(int(to - fr))}" if fr and to >= fr else ""))
        print(f"lock screen screen saver installed ({tilde(gl.saver_dir())}); picture {ls['view']}, titles {ls['titles']}; {shown}")
    elif not ls["supported"]:
        print(f"lock screen not here: {ls['why'].split(';')[0].split('(')[0].strip()}")
    elif ls.get("platform") == "darwin":
        print("lock screen screen saver not installed (LOCKSCREEN=on)")
    else:
        age = ls["frame_age"]
        print(f"lock screen plugin {'installed' if ls['installed'] else 'not installed (LOCKSCREEN=on)'}, "
              f"{'in use' if ls['in_use'] else 'not in use'}; picture {ls['view']}, titles {ls['titles']}"
              + (f"; last drawn {age} s ago" if age is not None else ""))


def uninstall(accts):
    services({}, remove=True)
    if ((UNIT_DIR / "varys-node.timer").exists() or (AGENTS_DIR / f"{NODE_LABEL}.plist").exists()
            or (plat.WINDOWS and plat.win.task_info("node")["installed"])):
        node_services(remove=True)
    desktop_app({}, remove=True)
    hooks(accts, add=False)
    skill_links(accts, add=False)
    step("Close Varys, the page publisher and the back office, if running")
    if act():
        for s in (opq.GODFATHER, opq.PUBLISHER, opq.BACKOFFICE):
            if sessions.alive(s):
                run([str(BIN / "rc-close"), s]) if (BIN / "rc-close").exists() else sessions.close(s)
    session_tools({}, uninstall=True)
    if plat.DARWIN and gl.saver_dir().exists():
        step(f"Remove the screen saver {tilde(gl.saver_dir())}")
        if not gl.saver_ours():
            note("kept: it isn't one setup made")
        elif act():
            note("removed (if it was your screen saver, macOS goes back to one of its own)" if gl.remove_saver()
                 else f"! couldn't remove {tilde(gl.saver_dir())}")
    if not plat.DARWIN and (gl.plugin_dir() / "metadata.json").exists():
        step(f"Remove the lock-screen plugin {gl.PLUGIN_ID}")
        if gl.read_lockrc("Greeter", "WallpaperPlugin") == gl.PLUGIN_ID:
            note("kept: the lock screen uses it. Switch it back, then run setup.sh --uninstall again:")
            note(f"  {gl.UNDO}")
        elif act():
            r = run(["kpackagetool6", "-t", "Plasma/Wallpaper", "-r", gl.PLUGIN_ID])
            note("removed" if r.returncode == 0 else f"! kpackagetool6: {(r.stderr or r.stdout).strip()[-200:]}")
    step(f"Remove the commands from {tilde(BIN)} (only links into this package)")
    if plat.WINDOWS:
        for c in sw.remove_launchers(BIN, CMDS):
            note(c) if act() else None
    for p in ([] if plat.WINDOWS else [BIN / c for c in CMDS] + [USER_BIN / m for m in USER_CMDS]):
        if p.is_symlink() and str(APP_ROOT) in os.readlink(p):
            note(p.name)
            if act():
                p.unlink()
    step(f"Remove the installed copies {tilde(APP_ROOT)}")
    if act():
        if plat.WINDOWS and sw.is_junction(CURRENT):
            sw.drop_link(CURRENT)  # the junction itself, before rmtree could be asked to look past it
        shutil.rmtree(APP_ROOT, ignore_errors=True)
    print(f"\nKept: the queue and Varys's notebook ({tilde(opq.DATA_DIR)}), the settings ({tilde(opq.CONFIG_FILE)}),\n"
          "the hook backups beside each settings.json, and every transcript. Delete those folders yourself to forget it all.")


# ── main ──────────────────────────────────────────────────────────────────────────────────────

def main(argv: list[str]) -> int:
    global PLAN
    mode, answers_file, assume_yes = "install", None, False
    leave_out, any_branch = set(), False
    it = iter(argv)
    for x in it:
        if x == "--plan":
            PLAN = True
        elif x in ("--adopt", "--uninstall", "--status", "--preflight", "--node"):
            mode = x[2:]
        elif x == "--answers":
            answers_file = next(it, None) or ""
            if not Path(answers_file).is_file():
                raise SystemExit(f"setup: no answers file {answers_file!r}")
        elif x in ("--yes", "-y"):
            assume_yes = True
        elif x == "--leave-out":
            leave_out.add(next(it, None) or "")
        elif x == "--any-branch":
            any_branch = True
        elif x in ("-h", "--help"):
            print(__doc__.split('"""')[0].strip().replace("varys_setup", "setup.sh", 1))
            return 0
        else:
            raise SystemExit(f"setup: unknown option {x} (setup.sh --help)")
    if mode == "status":
        status()
        return 0
    if mode == "preflight":
        return 1 if preflight() else 0
    if PLAN:
        print("Plan only: nothing on this computer changes.")
    if mode == "uninstall":
        uninstall([(a["name"], a["dir"]) for a in opq.accounts()])
        return 0

    if not guard_install(leave_out, any_branch) and not PLAN:  # before the questions: a plan names it and goes on
        return 1
    a, given = gather(answers_file, assume_yes)
    validate(a)
    if mode == "node":  # #263: a node of another Varys
        return install_node(a, given)
    adopt = mode == "adopt"
    legacy = legacy_skill() if adopt else None
    if adopt and not legacy:
        raise SystemExit("setup --adopt: no unpackaged install found (~/.local/bin/q doesn't point into an varys skill)")
    if adopt and not given:
        # An adopt keeps the machine's own settings: the accounts are the ones its config already names.
        a["ACCOUNTS"] = opq.config()["ACCOUNTS"]  # as written: a Vampire seat keeps its spec (#384)
    accts = parse_accounts(a["ACCOUNTS"])
    bad = preflight()
    if bad and not PLAN:
        print("\nFix what's marked ✗, then run setup.sh again. Nothing was changed.")
        return 1
    step("Answers" + (" (from the machine's own settings)" if adopt and not given else ""))
    for k in ("NAME", "ACCOUNTS", "PROJECTS", "WHO", "OFF_HOURS", "OFF_DAYS", "TRACKER", "UI_PORT", "REMOTE", "APP_ICON", "APP_AUTOSTART"):
        note(f"{k:9} {a[k] or ('not answered: plain words until the dashboard asks' if k == 'WHO' else 'none')}")
    if a.get("PERSONA") and not a.get("WHO"):
        note(f"PERSONA   {a['PERSONA']} (the voice; who you are is asked on the dashboard)")
    note(f"Slack     {'on: ' + a['SLACK_TOKEN_FILE'] if a.get('SLACK_TOKEN_FILE') else 'off'}")
    if not plat.WINDOWS:
        note(f"lock      {a['LOCKSCREEN']} ({'a screen saver in front of the Mac' if plat.DARWIN else 'KDE Plasma'}'s lock screen)")
    already = [n for n, d in accts if _json(Path(d) / "settings.json").get("skipDangerousModePermissionPrompt") is True]
    note("bypass    " + ("accepting it for the chosen accounts" if a["BYPASS_ACCEPTED"] == "on" else
                         "already accepted on every chosen account" if len(already) == len(accts) else
                         "not accepted on " + ", ".join(n for n, _ in accts if n not in already)
                         + " (its first queue session asks once)"))
    missing = [d for _, d in accts if not plat.has_login(d, HOME)]
    if missing:
        note(f"! no claude.ai login found in {', '.join(tilde(d) for d in missing)}: log in there (claude auth login) or leave it out")

    backup = adopt_backup(accts, legacy) if adopt else None
    copy_runtime()
    if adopt:
        services({**a, "SERVICES": "on"}, remove=True)  # the old units run the old skill's scripts; new ones below
        move_aside(legacy, backup)
    session_tools(a)
    link_commands()
    slack_check(a)
    created = data_folder(a, adopt)
    if (write_config(a, given, adopt) or created) and not adopt:  # an adopt never writes OPERATOR.md
        step("OPERATOR.md: its personalise block (who you are, the voice, the language), from the settings")
        if act():
            opq.write_persona_block()
    ui_token()
    hooks(accts, add=True)
    accept_bypass(accts, a)
    skill_links(accts, add=True)
    services(a)
    lockscreen(a, given)
    link = remote(a)
    desktop_app(a)
    start(a)

    port = opq.config().get("UI_PORT", a["UI_PORT"])
    if PLAN:
        print("\nThis was a plan: nothing changed. Run setup.sh again without --plan (same answers) to do it.")
        return 0
    print(f"""
Done{' (adopted: rollback with ' + str(backup / 'rollback.sh') + ')' if adopt else ''}. How to use it:
  • Open Varys from your app launcher (the Varys icon), or `varys open`: it starts whatever is down and
    opens the dashboard in its own window. Talk to it in the chat there; closing the window stops nothing.
  • Or type `varys` in a terminal ({sessions.detach_hint()} leaves it running), or open "{opq.GODFATHER}" in the Claude app's session
    list. Say what you want done in plain words; it will walk you through the rest.
  • The dashboard: http://localhost:{port}""" + (f"""
  • On your phone: {link['line'][4:]} (Tailscale on, signed in as {link['user']}; no code)""" if link.get("state") == "up" else "") + f"""
  • Health: setup.sh --status, vq status.   Undo: {CURRENT / 'setup.sh'} --uninstall""")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
