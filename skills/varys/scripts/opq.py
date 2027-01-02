"""opq — shared code for the operator queue: the database, settings, accounts, usage meter, presence,
the account-limit policy, the machine's resources, and Varys's snapshot.

Imported by `q` (Varys's tool), `q-dispatch` (the tick), `q-gate` (the permission hook) and
`varys-ui` (the dashboard). Standard library only, so every one of them runs from a bare systemd
environment or a hook.
"""
from __future__ import annotations

import glob
import json
import os
import re
import shlex
import sqlite3
import subprocess
import sys
import time
import datetime as _dt
import urllib.error
import urllib.request
from pathlib import Path

import opq_platform as plat
import portable  # noqa: E402  (the session tools' own: opq_platform puts their folder on the path)
import sessions  # noqa: E402

HOME = Path.home()
SKILL_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("OPQ_DATA", HOME / ".local/share/varys"))
STATE_DIR = Path(os.environ.get("OPQ_STATE", HOME / ".local/state/varys"))
CONFIG_FILE = Path(os.environ.get("OPQ_CONFIG", HOME / ".config/varys/config"))
DB_PATH = Path(os.environ.get("OPQ_DB", DATA_DIR / "queue.db"))
GODFATHER = "varys"                      # its tmux / Remote Control session name
GODFATHER_DIR = DATA_DIR / "godfather"
WORKER_SETTINGS = DATA_DIR / "worker-settings.json"
RS_CONFIG = HOME / ".config/varys-sessions/config"
BIN = HOME / ".local/share/varys-app/bin"  # Varys: its own commands (q, q-gate …), first on its sessions' PATH; you type vq
UI_TOKEN_FILE = CONFIG_FILE.parent / "ui-token"

STAKES = ["fire", "promise", "build", "tend", "explore"]
HANDS = ["solo", "review", "mine"]
SIZES = ["S", "M", "L"]
# inbox → planning → plan_ready (waits for the operator) → ready → running → done_check (waits for the operator's OK, #374)
# → done / parked / dropped.
# "Just do it" skips straight to ready. A task paused for limits or resources goes back to ready with
# a resume prompt and a hold reason.
STATUSES = ["inbox", "planning", "plan_ready", "ready", "running", "parked", "done_check", "done", "dropped"]
STAKE_WEIGHT = {"fire": 100, "promise": 60, "build": 40, "tend": 20, "explore": 10}
# Every task has a priority, P0–P4. It picks what starts first and shows on both dashboards. A task's stake
# gives its first priority; Varys or the operator change it (q priority <id> P1, or the dashboard).
PRIO_NAMES = ["urgent", "high", "normal", "low", "someday"]
STAKE_PRIO = {"fire": 0, "promise": 1, "build": 2, "tend": 3, "explore": 4}

DEFAULTS = {
    # Accounts, in the form name=config_dir, comma separated. The first is the operator's own (setup.sh finds
    # every Claude config folder with a login and asks which to use; one is enough).
    "ACCOUNTS": f"main={HOME}/.claude",
    # How many sessions may be busy at once on each account before the dispatcher adds no worker.
    # The operator's own busy sessions count, so when they're working the queue steps back.
    "TARGET_PRESENT": "main=1",
    "TARGET_AWAY": "main=2",
    # Usage limits, per account, on BOTH the 5-hour and the weekly window. At LAUNCH_CAP no new worker
    # starts there; at HARD_CAP the workers running there are paused until the window resets. The first
    # account's last 10% stays the operator's and Varys's. An account not named uses 85 / 95.
    "LAUNCH_CAP": "main=85",
    "HARD_CAP": "main=90",
    # The weekly window's own caps, per account; an account not named here uses the two above for both
    # windows (4 Nov: main may use its whole week on the day it resets: LAUNCH_CAP_7D=main=95, HARD_CAP_7D=main=100).
    "LAUNCH_CAP_7D": "",
    "HARD_CAP_7D": "",
    "GODFATHER_ACCOUNT": "main",
    # #163: token seats. An account can run on a one-year `claude setup-token` token pinned in its own settings.json
    # (q account add <name> --token): planners and workers only (no Remote Control, no claude.ai connectors). Its usage
    # comes from a one-token request to the first of these models whose reply carries the 5-hour and weekly numbers.
    "USAGE_PROBE_MODELS": "claude-haiku-5-5,claude-haiku-4-5",
    # The credential watch warns this many days before a sign-in or token ends (once each), and when it's dead.
    "CREDENTIAL_WARN_DAYS": "5,1",
    # Whose seat each account is (name=label, comma separated; shown on the dashboard, never sent anywhere).
    "ACCOUNT_OWNERS": "",
    # How the queue may use each account (name=mode; an account not named is pool): pool (any time, within its caps),
    # nights (work starts there only in off-hours: someone uses it by day), handed (handed over to its owner: nothing new
    # starts there; still watched). The owner's share of the week is the weekly caps: q account hand <name> --to "<owner>"
    # [--nights] [--reserve N] sets LAUNCH_CAP_7D = 100 - N - 5 and HARD_CAP_7D = 100 - N; q account take <name> undoes it.
    "ACCOUNT_MODES": "",
    # Pages (Artifacts) are published on one account, so the operator never switches to see them: a queue session
    # on another account runs `q artifact <file>`, and a small publisher session here publishes it (5 Nov).
    # Empty = GODFATHER_ACCOUNT. The publisher runs on the cheapest model and closes after an idle while.
    "PUBLISHER_ACCOUNT": "",
    "PUBLISHER_MODEL": "haiku",
    "PUBLISHER_IDLE_MIN": "60",
    # The quiet chat (#62): routine queue work (reviews, misses, scheduled asks; Slack watch checks only when the Slack key
    # can't do them, #222) goes to a small back-office session on GODFATHER_ACCOUNT, started when such work
    # waits and closed after BACKOFFICE_IDLE_MIN idle. What the operator should hear goes on a "for you" list: Varys
    # adds it to its next reply, or says it in one short line once the operator has been quiet in its chat for
    # FRONT_QUIET_MIN minutes. Only urgent items come at once, and never while something is half-typed.
    "BACKOFFICE_MODEL": "sonnet",
    "BACKOFFICE_IDLE_MIN": "20",
    "FRONT_QUIET_MIN": "4",
    # The heartbeat (#198). Each tick (no model) looks at the list: when
    # something new waits and the operator hasn't written to Varys for FRONT_QUIET_MIN, Varys gets ONE line and
    # tells them in one short message, at the desk or on the phone (away), at most once every HEARTBEAT_MIN minutes.
    # Away, the line also asks for a phone push (HEARTBEAT_PUSH). In quiet hours (HEARTBEAT_QUIET, HH:MM-HH:MM, empty:
    # none) it speaks up only while they're at the desk. Urgent items come at once either way. Off: #62's quiet line only.
    "HEARTBEAT": "on",
    "HEARTBEAT_MIN": "8",
    "HEARTBEAT_QUIET": "",
    "HEARTBEAT_PUSH": "on",
    # #328: the same
    # tick also looks, no model, for work Varys can act on itself (needs of kinds it may approve, tasks parked "kept
    # stopping" with a background job running, idle slots, approved work held only by on-hours) and sends Varys ONE
    # "[queue] heartbeat: N for you to act on" line, separate from the operator's items, at most every HEARTBEAT_MIN, desk
    # or away. The tick never approves: Varys decides by OPERATOR.md. on|off.
    "HEARTBEAT_ACT": "on",
    # Minutes a worker with a background shell still running (a CI watch, a long test) may sit idle before it counts as
    # stopped; past that it is nudged as before, and parked with the job named. 0: a background shell doesn't count.
    "BG_IDLE_MAX_MIN": "180",
    # #263: hours a Claude session's scratch folder (/tmp/claude-<uid>/<project>/<session>) may sit untouched before the tick
    # removes it (they filled RAM-backed /tmp: 3.9 GB in 303 folders). 0: never.
    "SCRATCH_KEEP_HOURS": "48",
    # #263: days a brief file (briefs/<id>-<role>-<time>.md, what a session was told to read) is kept (0: forever), and days
    # a finished task may stay "new" on the Finished list before the tick counts it seen (0: never; the list had 104 unseen).
    "BRIEF_KEEP_DAYS": "14",
    "AWAY_AGE_DAYS": "7",
    "GODFATHER_MODEL": "opus",
    "PLANNER_MODEL": "opus",
    "WORKER_MODEL": "opus",
    # #316 (the operator, 27 Nov: models by role, "efforts you can decide too"): how hard each kind of queue session thinks
    # (low|medium|high|xhigh|max). Passed as a launch flag to queue sessions only; the operator's own sessions and
    # Varys keep their account settings. A task's own `q set N effort=…` beats the planner/worker line.
    "PLANNER_EFFORT": "high",
    "WORKER_EFFORT": "high",
    "BACKOFFICE_EFFORT": "medium",
    "PUBLISHER_EFFORT": "low",
    # The machine (#57): memory as a share of installed RAM, so the same settings fit any computer. Free = MemAvailable;
    # swap's free space never counts (zram lives inside RAM). With swap 90% full or more both lines rise by half.
    # An older config's MEM_LAUNCH_GB / MEM_CRITICAL_GB still count until the % key beside it is set.
    "MEM_LAUNCH_PCT": "18",        # free memory (% of RAM) under which nothing new starts
    "MEM_CRITICAL_PCT": "12",      # under this, pause a queue session, lowest priority first (up to 2 a tick, until it's back over)
    # Each planner and worker runs in a kernel memory cap of its own (Linux with systemd): slowed at the first line,
    # its biggest process stopped at the second (Claude carries on), swap at most the third. Floors on a small machine:
    # 1.5 GB and 2 GB. Varys, the Slack watcher, the publisher and the operator's own sessions are never capped.
    # #70: 16 / 24 (on a 31 GB PC, 10% = 3.1 GB slowed two of five sessions on everyday work; peaks were 4.5-5.1 GB).
    "SESSION_MEM_HIGH_PCT": "16",
    "SESSION_MEM_MAX_PCT": "24",
    "SESSION_SWAP_MAX_PCT": "5",
    # #73: P0 and "now" work get bigger limits. Their three lines (slow, stop, swap) are this many times the usual (1 to 3;
    # 1 = off), never over the queue's together. CPU: a weight by priority ("now" counts as P0; empty = off, every
    # session alike), so under load P0 gets the CPU first; it shares only among queue sessions, never against yours.
    # An optional hard quota per priority (e.g. P3=200%,P4=100%; empty = none) slows that work even when the CPU is idle.
    "SESSION_P0_MEM_X": "1.5",
    "SESSION_CPU_WEIGHTS": "P0=400,P1=200,P2=100,P3=50,P4=25",
    "SESSION_CPU_QUOTA": "",
    # All queue sessions together (their own slice, varys-queue.slice): slowed / biggest process stopped at these.
    # Nothing new starts while one more session's slow line would pass the first (#70: 60 / 70, room for three at 16%).
    "QUEUE_MEM_HIGH_PCT": "60",
    "QUEUE_MEM_MAX_PCT": "70",
    # Memory pressure counts only the stalls outside the queue's own slice (#70: a session held at its own cap is that
    # session's limit, not the machine's), and pauses only while free memory is also under MEM_LAUNCH_PCT.
    "PSI_LAUNCH": "10",            # memory pressure (some, 60s avg, %) above which nothing starts (P0 and "now" go past)
    "PSI_CRITICAL": "25",          # memory pressure (full, 10s avg, %) at which a session is paused, with free memory short too
    "LOAD_LAUNCH": "1.5",          # 1-min load per CPU core above which nothing starts (P0 and "now" go past)
    "DISK_MIN_GB": "10",           # free disk on / below which nothing starts
    # Hold off sleep while queue work is in flight (on/off).
    "SLEEP_INHIBIT": "on",
    # Minutes a worker may sit idle without reporting before it's nudged; minutes it then has to react
    # before it's parked (one that reacts may be nudged again, up to 3 times).
    "IDLE_NUDGE_MIN": "15",
    "IDLE_GIVEUP_MIN": "20",
    # Hours a worker may run, by size, before it's stopped and parked for a look. Planners get PLAN_HOURS.
    "MAX_HOURS": "S=1.5,M=4,L=12",
    "PLAN_HOURS": "1",
    # Minutes with no prompt typed into any Claude session before the operator counts as away
    # (a locked screen counts as away straight away).
    "AWAY_AFTER_MIN": "60",
    # #453: Varys's own session stuck. Minutes busy before the chat says "working: …" and how long a dialog it can't pass
    # itself stands (seconds) before the phone is told, when no open page shows it (#43: any session's, at once).
    "STUCK_WORK_MIN": "3",
    "STUCK_PUSH_AFTER": "4",
    "MAX_LAUNCH_PER_TICK": "2",
    # Off-hours: approved work starts by itself only inside this window (local time, HH:MM-HH:MM; it
    # may cross midnight; equal ends mean all day): the operator's priorities first, then the rest by
    # score. Outside it only the operator's own moves ("now"), plans and resumes start. The dashboard
    # and `q offhours` set it.
    "OFF_HOURS": "19:00-07:00",
    # Whole days that are off-hours from 00:00 to 24:00 (e.g. Sat,Sun; empty: none). The window's evening
    # and morning join around them, so 19:00-09:30 with Sat,Sun is one stretch from Fri 19:00 to Mon 09:30.
    # The dashboard's day chips and `q offhours --days` set it.
    "OFF_DAYS": "",
    # Dates that are off-hours from 00:00 to 24:00, like a day off: holidays such as Eid, which move every year
    # (YYYY-MM-DD or YYYY-MM-DD..YYYY-MM-DD, comma separated). `q offhours --date` / `--no-date` and the
    # dashboard's Dates off set it; past dates drop off whenever it is saved.
    "OFF_DATES": "",
    # The dashboard (varys-ui): its port on this computer (it answers only http://localhost, unless the phone link is on).
    "UI_PORT": "8775",
    # The phone link (#197): tailscale (the default): whenever Tailscale here is logged in, your own tailnet forwards
    # https://<this pc>.<tailnet>.ts.net to the dashboard, for your own login only, no code (q remote, Settings › Phone);
    # without it, nothing happens. off: the dashboard answers on this computer only. REMOTE_HOST and REMOTE_USER: that
    # name and login; empty: what Tailscale reports here (the tick writes them).
    "REMOTE": "tailscale",
    "REMOTE_HOST": "",
    "REMOTE_USER": "",
    # Folders (and everything under them) whose "trust this folder?" question a queue session may answer yes
    # to (rc-new --trust): the operator's own work, the skills, the queue's own folder (#11 hung 50 min on it).
    # setup.sh adds the project folders it was given.
    "TRUST_DIRS": "~/.local/share/varys",
    # The claude command the tick uses to refresh an account's login (a short `claude -p` on that account);
    # empty: the session tools' CLAUDE_BIN, else claude on the PATH.
    "CLAUDE_BIN": "",
    # While you were away (#43): also DM a digest of finished work when the operator comes back after this many
    # hours away (off, or slack: needs the Slack bot). The dashboard panel and Varys's welcome-back line are always on.
    "AWAY_DIGEST": "off",
    "AWAY_DIGEST_HOURS": "3",
    # The name the dashboard and the walkthrough use for the orchestrator (its tmux session stays `varys`).
    "DISPLAY_NAME": "Varys",
    # The desktop app (#51): an icon in the app launcher that starts whatever is down and opens the dashboard in a
    # window of its own (setup.sh writes it; the dashboard's App card switches it). APP_ICON on/off; APP_AUTOSTART
    # on: the window also opens at login (Varys itself starts at boot either way). APP_BROWSER: the browser
    # the window opens in (a command or, on macOS, an app name; empty: the first Chromium-family one found).
    # APP_WM_CLASS: the window's class, which groups it under the icon (what the window manager reports). Empty:
    # what a Chromium-family browser gives an app window on Wayland, <browser>-localhost__-Default (KDE, measured).
    "APP_ICON": "on",
    "APP_AUTOSTART": "off",
    "APP_BROWSER": "",
    "APP_WM_CLASS": "",
    # The lock screen (#52, KDE Plasma; #63, a Mac's screen saver): off, or ambient: while the PC is locked (on a Mac,
    # while you're away and the screen saver asks) the dashboard draws a picture of the queue (counts, task numbers,
    # accounts, the machine; no names or text) every 30 s for the lock-screen plugin or screen saver setup.sh installs
    # (LOCKSCREEN=on). LOCK_TITLES=short adds the first 28 characters of the running and waiting tasks' titles.
    "LOCK_VIEW": "off",
    "LOCK_TITLES": "off",
    # Who are you? (#59): engineer, product, productivity or own; empty = never asked (the dashboard asks). Picking
    # one sets THEME, VOICE and REGISTER together. REGISTER is how technical every text is: technical, plain or
    # plainest (empty: plain; technical for an install whose OPERATOR.md was written by hand). `q personalise --who`,
    # `--language` and the dashboard's Settings › Appearance change them.
    "PRESET": "",
    "REGISTER": "",
    # A project tracker the planner and worker briefs mention: none, or beads (the `bd` CLI: a bead at pickup,
    # recorded on the task with `q set <id> bead=bd-…`).
    "PROJECT_TRACKER": "none",
    # The gate (what only the operator decides). Strict by default; loosen it for your own repos here.
    # Repos (a part of the git remote URL, comma separated) whose `staging` branch may be pushed unattended
    # because staging there deploys nothing that people use. Empty: a staging push needs the operator.
    "GATE_STAGING_OK_REPOS": "",
    # Folder names whose files, once older than this run, may not be deleted unattended (only moved aside),
    # e.g. Investigations,research. Empty: none beyond the built-in rules.
    "GATE_PRECIOUS_DIRS": "",
    # Database clients whose writes need the operator (comma separated; a client name or a two-word command).
    "GATE_DB_CLIENTS": "psql,pgcli,mysql,mariadb,mongosh,sqlcmd,cockroach sql,supabase db execute",
    # claude.ai connectors to Google the unattended sessions may use (google_drive,google_sheets): none until the operator has
    # checked whose account they are on (#51). Gmail's can't be named here: Varys never uses it.
    "GATE_CONNECTORS_OK": "",
    # Monitors and Home (#125): a monitor is a source, a query, how often, what normal is and where it shows; the tick
    # runs it as a plain query (no model). Credentials come from MONITOR_ENV by key name, never stored. One plain
    # morning line at MONITOR_MORNING (HH:MM, or off). Red readings get one line of why from a small model, at most
    # MONITOR_EXPLAIN_MAX a day (0: never). At most MONITOR_MAX_PER_TICK monitors run in one tick. HOME_FIRST: when the
    # dashboard opens on Home rather than the queue (phone: on a phone-sized screen; always; never).
    "MONITOR_ENV": "~/.config/varys/monitors.env",
    "MONITOR_MORNING": "09:30",
    "MONITOR_EXPLAIN_MAX": "6",
    "MONITOR_EXPLAIN_MODEL": "haiku",
    # The small model that chooses which saved facts go in a task's brief (opq_recall); off = the newest on the pages it names.
    "KB_PICK_MODEL": "haiku",
    # The model that says which older facts a new one makes out of date (opq_replace), hourly when there are new ones; off = never.
    "KB_REPLACE_MODEL": "sonnet",
    # A look back at finished tasks (opq_retro): how many a day at most (0 = off), one in how many of the tasks that went
    # smoothly (0 = none of them), and the model.
    "RETRO_PER_DAY": "3",
    "RETRO_SAMPLE": "5",
    "RETRO_MODEL": "sonnet",
    # Learning from mistakes (opq_learn): on = every send-back is kept and labelled by this model; off = none of it.
    "LEARN": "on",
    "LEARN_MODEL": "sonnet",
    "MONITOR_MAX_PER_TICK": "4",
    "HOME_FIRST": "phone",
}


# ── settings ──────────────────────────────────────────────────────────────────────────────────

def _read_kv(path: Path) -> dict:
    try:
        return _read_kv_text(path.read_text())
    except FileNotFoundError:
        return {}


def _read_kv_text(text: str) -> dict:
    out = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        v = v.strip()
        if len(v) >= 2 and v[0] == v[-1] and v[0] in "'\"":
            v = v[1:-1]
        out[k.strip()] = v
    return out


def config() -> dict:
    c = dict(DEFAULTS)
    c.update(_read_kv(CONFIG_FILE))
    return c


def rs_config() -> dict:
    """The session tools' settings (PROJECT_DIR, SLACK_TOKEN_FILE, CLAUDE_BIN …)."""
    return _read_kv(RS_CONFIG)


def rs_scripts() -> Path:
    """The session tools (rc-new, rc-close, slack-watch.py): bundled beside this skill in the package
    (skills/session-tools/scripts), else a separate remote-sessions skill. OPQ_RS_SCRIPTS overrides."""
    if os.environ.get("OPQ_RS_SCRIPTS"):
        return Path(os.environ["OPQ_RS_SCRIPTS"])
    bundled = SKILL_DIR.parent / "session-tools" / "scripts"
    return bundled if bundled.is_dir() else HOME / ".claude/skills/remote-sessions/scripts"


def csv(s: str) -> list[str]:
    return [x.strip() for x in (s or "").split(",") if x.strip()]


# What the planner and worker briefs say about a project tracker (PROJECT_TRACKER).
TRACKERS = {
    "none": {"PICKUP": "", "READ": "", "REPORT": ""},
    "beads": {"PICKUP": ": a bead at pickup (record it with `q set @@ID@@ bead=bd-…`)",
              "READ": " the beads (`bd search`, `bd show`),", "REPORT": ", bead"},
}


def tracker_text(cfg: dict | None = None) -> dict:
    cfg = cfg or config()
    return TRACKERS.get((cfg.get("PROJECT_TRACKER") or "none").strip().lower(), TRACKERS["none"])


def kv_list(s: str) -> dict:
    out = {}
    for part in s.split(","):
        if "=" in part:
            k, v = part.split("=", 1)
            out[k.strip()] = v.strip()
    return out


def project_dir() -> str:
    return rs_config().get("PROJECT_DIR", str(HOME))


def accounts() -> list[dict]:
    """[{name, dir}] in configured order. A Vampire seat (#334, `name=vampire:<seat>[@folder]`) also carries `seat`."""
    import opq_vampire
    out = []
    for k, v in kv_list(config()["ACCOUNTS"]).items():
        vp = opq_vampire.parse(v)
        if vp:
            opq_vampire.prepare(*vp)
            out.append({"name": k, "dir": vp[1], "seat": vp[0]})
        else:
            out.append({"name": k, "dir": os.path.expanduser(v)})
    return out


def account_env(name: str) -> dict:
    """Environment for running Claude on an account. The default account (~/.claude) must run with
    CLAUDE_CONFIG_DIR *unset*: set explicitly, Claude looks for ~/.claude/.claude.json instead of
    ~/.claude.json and starts as a fresh install (theme picker, no login)."""
    d = account_dir(name)
    return {"CLAUDE_CONFIG_DIR": None} if os.path.normpath(d) == os.path.normpath(HOME / ".claude") else {"CLAUDE_CONFIG_DIR": d}


def claude_env(name: str, **extra) -> dict:
    """The environment to run `claude` on account `name` in a subprocess: this process's, the account's folder set (or, for the
    default account, CLAUDE_CONFIG_DIR removed: account_env says "unset" with None, which subprocess can't take), plus `extra`."""
    env = {**os.environ, **account_env(name), **extra}
    return {k: v for k, v in env.items() if v is not None}


def account_dir(name: str) -> str:
    for a in accounts():
        if a["name"] == name:
            return a["dir"]
    raise SystemExit(f"q: no account called {name!r} (accounts: {', '.join(a['name'] for a in accounts())})")


def account_dir_or_none(name: str) -> str | None:
    return next((a["dir"] for a in accounts() if a["name"] == name), None)


def is_token_account(name: str) -> bool:
    """#163: does this account run on a one-year token pinned in its settings.json (a token seat)?"""
    import opq_seats
    d = account_dir_or_none(name)
    return bool(d) and opq_seats.is_token_seat(d)


# The roles that need a sign-in (#163): Varys's chat (Remote Control), the back office (claude.ai connectors such as
# Drive, for documents) and the publisher (the Artifact connector). A token seat can't hold any of them. #222: Slack no
# longer needs one: `q slack` reads it with a key file on this computer, on any account; the claude.ai Slack connector
# stays for interactive reads where an account is signed in.
SIGN_IN_ROLES = {"GODFATHER_ACCOUNT": "Varys", "PUBLISHER_ACCOUNT": "the publisher"}


def role_refusal(key: str, name: str) -> str | None:
    """Why `name` can't be KEY's account (a token seat), or None when it can."""
    if key in SIGN_IN_ROLES and name and is_token_account(name):
        what = SIGN_IN_ROLES[key] + (" and the back office" if key == "GODFATHER_ACCOUNT" else "")
        return (f"{name} runs on a one-year token, which has no Remote Control and no claude.ai connectors: {what} need a "
                "sign-in account (like main)")
    return None


def owners(cfg: dict | None = None) -> dict:
    return kv_list((cfg or config()).get("ACCOUNT_OWNERS") or "")


MODES = ("pool", "nights", "handed")
MODE_WORDS = {"pool": "pool", "nights": "nights only", "handed": "handed over"}


def account_mode(name: str, cfg: dict | None = None) -> str:
    """#163 stage B: pool, nights or handed (ACCOUNT_MODES; an account not named is pool)."""
    m = kv_list((cfg or config()).get("ACCOUNT_MODES") or "").get(name, "pool").strip().lower()
    return m if m in MODES else "pool"


def owner_keeps(name: str, cfg: dict | None = None) -> int | None:
    """The share of the week its owner keeps (100 - its weekly pause line), for an account with an owner that isn't the
    first (yours: MAIN_RESERVE); None when it keeps nothing."""
    cfg = cfg or config()
    accts = accounts()
    if not accts or accts[0]["name"] == name or not owners(cfg).get(name):
        return None
    h7 = kv_list(cfg.get("HARD_CAP_7D") or "").get(name)
    try:
        k = 100 - int(float(h7)) if h7 else 0
    except ValueError:
        return None
    return k if k > 0 else None


def credential(name: str, d: str | None = None, u: dict | None = None, cfg: dict | None = None) -> dict:
    """#163: an account's credential as the dashboard and q accounts show it: {kind (login|token|none), word, expires_at,
    days_left, dead, refused, level (dead|warn1|warn5|None), estimated}."""
    import opq_seats
    d = d or account_dir_or_none(name)
    if not d:
        return {"kind": "none", "word": "no account", "dead": True, "level": "dead"}
    import opq_vampire
    if opq_vampire.seat_of_dir(d):  # #334: leased per session, so it has no end date of its own
        dead = (u or {}).get("auth") == "token-refused"
        return {"kind": "token", "word": "via Vampire", "expires_at": None, "days_left": None, "dead": dead,
                "refused": (u or {}).get("refused_at"), "estimated": False, "level": "dead" if dead else None, "unknown": False}
    e = opq_seats.watch_expiries([{"name": name, "dir": d}], {name: u or {}})[name]
    warn = opq_seats.warn_days(cfg or config())
    kind = {"setup-token": "token", "login": "login"}.get(e["kind"], "none")
    return {"kind": kind, "word": opq_seats.kind_word(e["kind"]), "expires_at": e.get("expires_at"), "days_left": e.get("days_left"),
            "dead": bool(e.get("dead")), "refused": e.get("refused"), "estimated": bool(e.get("estimated")),
            "level": opq_seats.level_of(e, warn), "unknown": bool(e.get("unknown"))}


# ── database ──────────────────────────────────────────────────────────────────────────────────

SCHEMA = """
CREATE TABLE IF NOT EXISTS tasks (
  id INTEGER PRIMARY KEY,
  title TEXT NOT NULL,
  body TEXT NOT NULL DEFAULT '',
  brief TEXT,
  status TEXT NOT NULL DEFAULT 'inbox',
  stake TEXT, hands TEXT, size TEXT, due TEXT,
  model TEXT, dir TEXT, account TEXT,
  source TEXT NOT NULL DEFAULT 'cli',
  session TEXT, session_account TEXT,
  attempts INTEGER NOT NULL DEFAULT 0,
  bead TEXT,
  report TEXT,
  park_reason TEXT,
  resume_prompt TEXT,
  reviewed INTEGER NOT NULL DEFAULT 0,
  nudged_at REAL,
  poked_at REAL,
  told_at REAL,
  created_at REAL NOT NULL,
  updated_at REAL NOT NULL,
  started_at REAL,
  finished_at REAL
);
CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY,
  task_id INTEGER,
  at REAL NOT NULL,
  kind TEXT NOT NULL,
  actor TEXT NOT NULL,
  text TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS events_task ON events(task_id);
-- pages (Artifacts) a session on another account asked to have published on the publishing account (main)
CREATE TABLE IF NOT EXISTS artifacts (
  id INTEGER PRIMARY KEY,
  task_id INTEGER,
  path TEXT NOT NULL,
  title TEXT,
  icon TEXT,
  url TEXT,
  status TEXT NOT NULL DEFAULT 'pending',
  note TEXT,
  session TEXT,
  created_at REAL NOT NULL,
  done_at REAL
);
CREATE TABLE IF NOT EXISTS needs (
  id INTEGER PRIMARY KEY,
  task_id INTEGER,
  session TEXT,
  category TEXT NOT NULL,
  action TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'open',
  created_at REAL NOT NULL,
  decided_at REAL,
  told_at REAL
);
CREATE TABLE IF NOT EXISTS approvals (
  id INTEGER PRIMARY KEY,
  task_id INTEGER NOT NULL,
  category TEXT NOT NULL,
  note TEXT,
  expires_at REAL NOT NULL,
  created_at REAL NOT NULL
);
-- a loose need approved (q approve --need N): the session that asked (Varys, or one of the operator's own
-- while they were away) may do that kind of step for a while; q-gate checks it like a task's approval
CREATE TABLE IF NOT EXISTS session_approvals (
  id INTEGER PRIMARY KEY,
  session TEXT NOT NULL,
  category TEXT NOT NULL,
  need_id INTEGER,
  note TEXT,
  expires_at REAL NOT NULL,
  created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS messages (
  id INTEGER PRIMARY KEY,
  at REAL NOT NULL,
  source TEXT NOT NULL,
  text TEXT NOT NULL,
  delivered_at REAL
);
-- the chat outbox (#51): what the operator typed while Varys was down or starting; it goes out, in order,
-- typed into Varys's session as they wrote it, once the session is up (opq_app.flush_outbox)
CREATE TABLE IF NOT EXISTS outbox (
  id INTEGER PRIMARY KEY,
  text TEXT NOT NULL,
  source TEXT NOT NULL DEFAULT 'dashboard',
  created_at REAL NOT NULL,
  sent_at REAL,
  cancelled_at REAL
);
"""

# Columns added after the first release; db() adds whichever an older queue.db lacks.
LATER_COLUMNS = {
    "effort": "TEXT",             # #316: this task's own effort (q set N effort=…); empty = the role's setting
    "plan_path": "TEXT",          # the plan the planner wrote
    "plan_summary": "TEXT",       # its few-line summary, what the operator approves
    "progress": "TEXT",           # the worker's latest progress line
    "progress_at": "REAL",
    "now_flag": "INTEGER NOT NULL DEFAULT 0",   # "do it now": skips the line and the target
    "hold": "TEXT",               # why a ready task is waiting (paused for limits, resources …)
    "sched_order": "INTEGER",     # the operator's priority among waiting tasks (1 first); none = auto, by score
    "held": "INTEGER NOT NULL DEFAULT 0",       # on hold: nothing starts it (not even a planner) until released
    "wake": "TEXT",               # a waiting task's wake-up condition (JSON): a time, a Slack watch, or both
    "prio": "INTEGER",            # its priority, 0–4 (P0 urgent … P4 someday); none = from its stake (prio_of)
    "carry_on": "INTEGER",        # work the machine paused (usage, memory, a crash): resumes any time there's room
    # #43: when the operator last looked at it (the dashboard's task window, a link in While you were away,
    # Mark all seen, q seen). Only the operator stamps it; Varys's own check is `reviewed`. A task that
    # finished after it was last seen is new.
    "seen_at": "REAL",
    "live": "TEXT",               # where a finished task's work is live: production, staging, branch, none (q done --live)
    "ask": "TEXT",                # a parked question in 10 words or fewer (q park --ask), the Needs you row
    "workspace": "INTEGER",       # #43: the workspace it belongs to (workspaces.id); its folder, tracker, change rule
    # #70: the memory guard's order. When this run of the task first started (a resume keeps it, so a resumed session
    # isn't "newest"), and whether it started on the operator's "now" (launch clears now_flag; this keeps it).
    "run_started_at": "REAL",
    "started_now": "INTEGER",
    # #134: what the operator reads, as short checked fields (JSON): {"report": …, "question": …, "plan": …}
    # (q done / q park / q plan, capped by CARD_CAPS); the long form stays in report, park_reason and the plan file
    "card": "TEXT",
    # #163: work that needs a sign-in account (claude.ai connectors such as Docs, Drive or claude.ai Slack, or the Claude
    # app's Remote Control) never starts on a one-year-token seat (q set N login_only=1; the planner sets it)
    "login_only": "INTEGER",
    # #263 (1.0): the computer it is pinned to (nodes.name); none: this PC. Approved work pinned there is sent to that
    # computer when it says hello (opq_nodes); planning stays here.
    "node": "TEXT",
}
# #43: the short fields a step carries (q need --ask …), so Needs you can show it as one line and four facts.
NEED_COLUMNS = {
    "ask": "TEXT",                # the step in 10 words or fewer
    "kind": "TEXT",               # NEED_KINDS
    "risk": "TEXT",               # RISKS
    "touches": "TEXT",            # who or what it reaches
    "yes_does": "TEXT",           # what happens on yes
    "preview": "TEXT",            # a web address to see it first
    "undo": "TEXT",               # how to undo it
    "replaces": "INTEGER",        # the older step of the same task it replaces (that one closes)
    "closed_why": "TEXT",         # why the queue closed it: the task was dropped, or a newer step replaced it
    "poked_at": "REAL",           # #62: put on Varys's "for you" list as urgent (a step on a now / P0 / fire task)
    "card": "TEXT",               # #134: the need card's other fields (JSON): after, cmd, evidence, to, draft, can, goes_in, what, details
}
# #62, the quiet chat: a message is for the operator ("front": Varys says it, on their next message or in a quiet
# gap; urgent ones at the next pause) or routine work for the back office ("back": varys-back does it out of sight).
# delivered_at is when Varys got a front item (via: hook, quiet, urgent), or when a back item was done.
MESSAGE_COLUMNS = {
    "audience": "TEXT",           # front | back (none: an older row, for Varys: front)
    "urgent": "INTEGER NOT NULL DEFAULT 0",
    "task_id": "INTEGER",
    "kind": "TEXT",               # plan, question, need, reminder, login, welcome, personalise, slack, review, slack-watch, schedule, miss …
    "ref": "TEXT",                # what it is about besides a task: a schedule's number; a welcome's tasks, "seen:<id> <id>…" (#132)
    "handed_at": "REAL",          # a back item: when it was given to the back office
    "tries": "INTEGER NOT NULL DEFAULT 0",  # a back item: hand-offs that came to nothing after 30 minutes
    "via": "TEXT",                # how it was delivered or closed
}
# (Queues from the first scheduling release also carry sched / sched_at columns for "at a time",
# which was dropped: nothing reads them, so an old pinned task is simply on auto.)


# Every change of a task's status, hold, hands or "now", whoever made it (q, the tick, the dashboard, a
# hand-typed UPDATE): a trigger writes it, so `q perf` can say how long a task sat in each state. The time
# is the row's own updated_at when the writer set it (opq.update always does), else the clock.
TRANSITIONS = """
CREATE TABLE IF NOT EXISTS transitions (
  id INTEGER PRIMARY KEY,
  task_id INTEGER NOT NULL,
  at REAL NOT NULL,
  old_status TEXT, status TEXT, held INTEGER, hands TEXT, now_flag INTEGER,
  resume INTEGER, attempts INTEGER, session TEXT, hold TEXT
);
CREATE INDEX IF NOT EXISTS transitions_task ON transitions(task_id, at);
CREATE TRIGGER IF NOT EXISTS tasks_transition_ins AFTER INSERT ON tasks BEGIN
  INSERT INTO transitions(task_id, at, old_status, status, held, hands, now_flag, resume, attempts, session, hold)
  VALUES (NEW.id, COALESCE(NEW.created_at, (julianday('now') - 2440587.5) * 86400.0), NULL, NEW.status, NEW.held, NEW.hands,
          NEW.now_flag, NEW.resume_prompt IS NOT NULL, NEW.attempts, NEW.session, NEW.hold);
END;
CREATE TRIGGER IF NOT EXISTS tasks_transition_upd AFTER UPDATE OF status, held, hands, now_flag ON tasks
WHEN OLD.status IS NOT NEW.status OR OLD.held IS NOT NEW.held OR OLD.hands IS NOT NEW.hands OR OLD.now_flag IS NOT NEW.now_flag
BEGIN
  INSERT INTO transitions(task_id, at, old_status, status, held, hands, now_flag, resume, attempts, session, hold)
  VALUES (NEW.id, CASE WHEN NEW.updated_at IS NOT OLD.updated_at THEN NEW.updated_at ELSE (julianday('now') - 2440587.5) * 86400.0 END,
          OLD.status, NEW.status, NEW.held, NEW.hands, NEW.now_flag, NEW.resume_prompt IS NOT NULL, NEW.attempts, NEW.session, NEW.hold);
END;
"""


def db() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB_PATH, timeout=30, isolation_level=None)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA busy_timeout=30000")
    con.executescript(SCHEMA)
    have = {r["name"] for r in con.execute("PRAGMA table_info(tasks)")}
    for col, decl in LATER_COLUMNS.items():
        if col not in have:
            con.execute(f"ALTER TABLE tasks ADD COLUMN {col} {decl}")
            if col == "prio":  # every task gets one, from its stake
                con.execute("UPDATE tasks SET prio = CASE stake " + " ".join(f"WHEN '{k}' THEN {v}" for k, v in STAKE_PRIO.items())
                            + " ELSE 2 END WHERE prio IS NULL")
            if col == "carry_on":  # a resume the machine caused (a pause or a crash) keeps resuming any time
                con.execute("UPDATE tasks SET carry_on=1 WHERE resume_prompt IS NOT NULL AND session IS NOT NULL AND status IN ('ready','inbox') "
                            "AND (SELECT kind FROM events e WHERE e.task_id=tasks.id ORDER BY at DESC, id DESC LIMIT 1) IN ('paused','requeued')")
            if col == "seen_at":  # work finished before the upgrade isn't "new": only what finishes from now on is
                con.execute("UPDATE tasks SET seen_at=COALESCE(finished_at, updated_at) WHERE status IN ('done','dropped')")
    have = {r["name"] for r in con.execute("PRAGMA table_info(needs)")}
    for col, decl in NEED_COLUMNS.items():
        if col not in have:
            con.execute(f"ALTER TABLE needs ADD COLUMN {col} {decl}")
    have = {r["name"] for r in con.execute("PRAGMA table_info(messages)")}
    for col, decl in MESSAGE_COLUMNS.items():
        if col not in have:
            con.execute(f"ALTER TABLE messages ADD COLUMN {col} {decl}")
    con.executescript(TRANSITIONS)  # after the columns it watches exist
    con.executescript(WORKSPACES)
    have = {r["name"] for r in con.execute("PRAGMA table_info(workspaces)")}
    for col, decl in WORKSPACE_COLUMNS.items():
        if col not in have:
            con.execute(f"ALTER TABLE workspaces ADD COLUMN {col} {decl}")
    con.executescript(SCHEDULES)
    have = {r["name"] for r in con.execute("PRAGMA table_info(schedules)")}
    for col, decl in SCHEDULE_COLUMNS.items():
        if col not in have:
            con.execute(f"ALTER TABLE schedules ADD COLUMN {col} {decl}")
    if "answered_at" not in have:  # #109, once: a queue that already has answered looks goes on from the last one
        con.execute(SEED_ANSWERED_AT)
    con.executescript(KB)
    import opq_replace  # which facts a newer one made out of date
    opq_replace.ensure(con)
    import opq_vet  # which facts wait for the operator to approve their task
    opq_vet.ensure(con)
    import opq_used  # which facts the briefs carried, and what helped
    opq_used.ensure(con)
    import opq_retro  # looks back at finished tasks
    opq_retro.ensure(con)
    import opq_learn  # what a send-back says went wrong
    opq_learn.ensure(con)
    import opq_lesson  # and what later tasks learn from it
    opq_lesson.ensure(con)
    import opq_wall  # work or personal
    opq_wall.ensure(con)
    import opq_commit  # what was promised, both ways (q commit)
    opq_commit.ensure(con)
    import opq_prep  # what preparation cost
    opq_prep.ensure(con)
    import opq_gather  # what was read, in Varys's words
    opq_gather.ensure(con)
    import opq_focus  # the week's focus
    opq_focus.ensure(con)
    import opq_meet  # projects the operator leads, and meetings that aren't on the calendar
    opq_meet.ensure(con)
    import opq_reply  # drafts that wait for the operator to send
    opq_reply.ensure(con)
    import opq_brief  # the two briefs a day
    opq_brief.ensure(con)
    con.executescript(DOCS)
    import opq_monitor  # #125: monitors, their readings and inbox items
    con.executescript(opq_monitor.MONITORS)
    opq_monitor.migrate(con)  # #389: visible
    import opq_pickup  # #137: "after #M" links; the first time, each open "after #M" hold becomes one
    opq_pickup.ensure(con)
    import opq_remote  # #197: the phones that opened the phone link
    con.executescript(opq_remote.SCHEMA)
    import opq_lists  # #276: running lists (q list), off the board
    con.executescript(opq_lists.SCHEMA)
    import opq_nodes  # #263: other computers as nodes
    con.executescript(opq_nodes.SCHEMA)
    opq_lists.ensure(con)  # #313: sub-items (parent_id, pos) on a queue from before
    import opq_pins  # #390: pinned links (q pin) and the opens that rank the frequent ones
    con.executescript(opq_pins.SCHEMA)
    import opq_worktrees  # #52: what the worktree clean-up removed, and how to bring it back
    opq_worktrees.ensure(con)
    if not con.execute("SELECT 1 FROM workspaces LIMIT 1").fetchone():
        _first_workspace(con)
    return con


def now() -> float:
    return time.time()


def actor() -> str:
    if os.environ.get("OPQ_ROLE"):
        return os.environ["OPQ_ROLE"] + (f"#{os.environ['OPQ_TASK']}" if os.environ.get("OPQ_TASK") else "")
    return "operator"


def event(con, task_id, kind: str, text: str = "", who: str | None = None):
    con.execute("INSERT INTO events(task_id, at, kind, actor, text) VALUES (?,?,?,?,?)",
                (task_id, now(), kind, who or actor(), text))


def get_task(con, tid) -> sqlite3.Row:
    r = con.execute("SELECT * FROM tasks WHERE id=?", (int(str(tid).lstrip("#")),)).fetchone()
    if not r:
        raise SystemExit(f"q: no task #{tid}")
    return r


def update(con, tid: int, **fields):
    fields["updated_at"] = now()
    cols = ", ".join(f"{k}=?" for k in fields)
    con.execute(f"UPDATE tasks SET {cols} WHERE id=?", (*fields.values(), tid))


def session_approved(con, session, category) -> bool:
    """An unexpired `q approve --need` for this session and kind of step."""
    if not session:
        return False
    return bool(con.execute("SELECT 1 FROM session_approvals WHERE session=? AND (category=? OR category='operator-only') "
                            "AND expires_at>?", (session, category, now())).fetchone())


def kv_get(con, k, default=None):
    r = con.execute("SELECT v FROM kv WHERE k=?", (k,)).fetchone()
    return r["v"] if r else default


def kv_set(con, k, v):
    con.execute("INSERT INTO kv(k, v) VALUES (?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", (k, str(v)))


def publisher_account(cfg: dict | None = None) -> str:
    """The account pages are published on: PUBLISHER_ACCOUNT, else Varys's. Never a token seat (#163: a token
    can't use the Artifact connector), so a token seat named there falls back to Varys's account."""
    cfg = cfg or config()
    pub = cfg.get("PUBLISHER_ACCOUNT") or cfg["GODFATHER_ACCOUNT"]
    if pub != cfg["GODFATHER_ACCOUNT"] and is_token_account(pub):
        return cfg["GODFATHER_ACCOUNT"]
    return pub


def session_account() -> str | None:
    """The account this process's Claude runs on: CLAUDE_CONFIG_DIR names it (main runs with it unset)."""
    d = os.environ.get("CLAUDE_CONFIG_DIR")
    if not d:
        return next((a["name"] for a in accounts() if os.path.normpath(a["dir"]) == os.path.normpath(HOME / ".claude")), None)
    return next((a["name"] for a in accounts() if os.path.normpath(a["dir"]) == os.path.normpath(os.path.expanduser(d))), None)


def publish_redirect(inp: dict) -> str | None:
    """Why a queue session must not publish this Artifact itself (it isn't on the publishing account), or None."""
    if (inp.get("action") or "publish") != "publish":
        return None  # reading, listing, opening: fine anywhere
    here, there = session_account(), publisher_account()
    if not here or here == there:
        return None
    path = inp.get("file_path") or (inp.get("file_paths") or ["<the page>"])[0]
    return (f"This session runs on the {here} account, so a page published here can only be opened by logging in as {here}. "
            f"Publish it through the queue instead, on {there} (the operator's account):\n"
            f"  q artifact {path} --title \"<its name>\" [--icon <one word>]\n"
            "A publisher on that account publishes it within a few minutes and puts the link on this task (Made); an update "
            "of the same file keeps the link. Carry on with the rest of your work meanwhile, and don't publish it here another way. "
            "Only a single page (.html or .md) goes this way; say in your report if it needs more.")


def stake_prio(stake) -> int:
    return STAKE_PRIO.get(stake or "build", 2)


def _get(t, k):
    try:
        return t[k]
    except (KeyError, IndexError):
        return None


def prio_of(t) -> int:
    """A task's priority, 0 (P0, urgent) to 4 (P4, someday); from its stake if it was never set."""
    p = _get(t, "prio")
    return p if p in (0, 1, 2, 3, 4) else stake_prio(_get(t, "stake"))


def prio_label(p) -> str:
    return f"P{p} {PRIO_NAMES[p]}"


def parse_prio(s) -> int:
    """'P1', 'p1', '1', 'high' → 1. ValueError for anything else."""
    v = str(s or "").strip().lower()
    if v in PRIO_NAMES:
        return PRIO_NAMES.index(v)
    v = v[1:] if v.startswith("p") else v
    if v in ("0", "1", "2", "3", "4"):
        return int(v)
    raise ValueError(f"a priority is P0–P4 ({', '.join(f'P{i} {n}' for i, n in enumerate(PRIO_NAMES))}), not {s!r}")


def score(t) -> float:
    """Higher goes first. Stake sets the base; a near or missed due date outranks stake; waiting adds a
    little so nothing starves."""
    s = STAKE_WEIGHT.get(t["stake"] or "build", 30)
    if t["due"]:
        try:
            due = time.mktime(time.strptime(t["due"][:10], "%Y-%m-%d")) + 86399
            left_h = (due - now()) / 3600
            s += 120 if left_h < 0 else 90 if left_h < 24 else 50 if left_h < 72 else 10
        except ValueError:
            pass
    s += min(30, (now() - t["created_at"]) / 3600 / 6)
    return round(s, 1)


# ── scheduling ────────────────────────────────────────────────────────────────────────────────
# In off-hours the queue picks up approved work by itself: the operator's priorities first (1, 2, 3…),
# then everything else on auto, by score. In on-hours nothing approved starts unless the operator moves
# it ("now"). Plans are written any time, so the operator can approve them in the day; resumes (after a
# pause, an answer, an approval) carry on any time.

WAITING = ("inbox", "planning", "plan_ready", "ready")  # work not started yet: what a priority is for

_HHMM = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")


def _hhmm(s: str) -> int:
    m = _HHMM.match(s.strip())
    if not m:
        raise ValueError(f"{s.strip()!r} is not a time of day (HH:MM, 24-hour)")
    return int(m[1]) * 60 + int(m[2])


def _fmt_min(m: int) -> str:
    return f"{m // 60:02}:{m % 60:02}"


def parse_window(s: str) -> tuple[int, int]:
    """'19:00-07:00' as minutes after midnight (start, end). Raises ValueError."""
    a, sep, b = (s or "").replace("–", "-").partition("-")
    if not sep:
        raise ValueError(f"{s!r} is not a window (HH:MM-HH:MM, e.g. 19:00-07:00)")
    return _hhmm(a), _hhmm(b)


def off_window(cfg=None) -> tuple[int, int]:
    """The OFF_HOURS setting; a bad hand-typed value falls back to the default rather than stop the timer."""
    try:
        return parse_window((cfg or config()).get("OFF_HOURS", DEFAULTS["OFF_HOURS"]))
    except ValueError:
        return parse_window(DEFAULTS["OFF_HOURS"])


DAY_NAMES = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")  # time.localtime().tm_wday order
_FULL_DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


def _day(w: str) -> int:
    k = w.strip().lower()
    for i, full in enumerate(_FULL_DAYS):
        if len(k) >= 3 and full.startswith(k):
            return i
    raise ValueError(f"{w.strip()!r} is not a day (Mon, Tue … Sun)")


def parse_days(s: str) -> list[int]:
    """Whole days off, as weekday numbers (Mon 0 … Sun 6), sorted: 'Sat,Sun', 'sat sun', 'Saturday, Sunday',
    'Mon-Fri' (a run, which may wrap: 'Fri-Mon'), or 'none' / '' for none. Raises ValueError."""
    s = re.sub(r"\s*[-–]\s*", "-", (s or "").strip())
    if s.lower() in ("", "none", "no", "-"):
        return []
    out = set()
    for part in re.split(r"[\s,]+", s):
        if not part:
            continue
        a, sep, b = part.partition("-")
        i = _day(a)
        if not sep:
            out.add(i)
            continue
        j = _day(b)
        while True:
            out.add(i)
            if i == j:
                break
            i = (i + 1) % 7
    return sorted(out)


def days_text(days) -> str:
    """[5, 6] → 'Sat, Sun'; a run of three or more → 'Mon–Fri'; none → ''."""
    ds = sorted(set(days))
    if len(ds) > 2 and ds == list(range(ds[0], ds[-1] + 1)):
        return f"{DAY_NAMES[ds[0]]}–{DAY_NAMES[ds[-1]]}"
    return ", ".join(DAY_NAMES[i] for i in ds)


def off_days(cfg=None) -> list[int]:
    """The OFF_DAYS setting; a bad hand-typed value means no days off rather than stop the timer."""
    try:
        return parse_days((cfg or config()).get("OFF_DAYS", ""))
    except ValueError:
        return []


_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _date(s: str) -> _dt.date:
    s = s.strip()
    try:
        if _ISO_DATE.match(s):
            return _dt.date.fromisoformat(s)
    except ValueError:
        pass
    raise ValueError(f"{s!r} is not a date (YYYY-MM-DD)")


def parse_dates(s: str) -> list:
    """Dates off: 'YYYY-MM-DD' or a run 'YYYY-MM-DD..YYYY-MM-DD', comma separated; 'none' / '' for none.
    Sorted, each once. Raises ValueError."""
    s = (s or "").strip()
    if s.lower() in ("", "none", "no"):
        return []
    out = set()
    for part in re.split(r"[\s,]+", s):
        if not part:
            continue
        a, sep, b = part.partition("..")
        d0 = _date(a)
        d1 = _date(b) if sep else d0
        if d1 < d0:
            raise ValueError(f"{part!r}: the last date is before the first")
        if (d1 - d0).days > 366:
            raise ValueError(f"{part!r}: more than a year")
        out.update(d0 + _dt.timedelta(days=i) for i in range((d1 - d0).days + 1))
    return sorted(out)


def date_runs(dates) -> list:
    """Consecutive dates as (first, last) runs."""
    out = []
    for d in sorted(set(dates)):
        if out and d - out[-1][1] == _dt.timedelta(days=1):
            out[-1] = (out[-1][0], d)
        else:
            out.append((d, d))
    return out


def format_dates(dates) -> str:
    """The OFF_DATES value: runs joined, '2027-03-10..2027-03-12,2027-05-16'."""
    return ",".join(f"{a}..{b}" if a != b else f"{a}" for a, b in date_runs(dates))


def dates_text(a, b) -> str:
    """'10–12 Mar 2027', '16 May 2027', '30 Mar–2 Apr 2027', '31 Dec 2026–1 Jan 2027'."""
    if a == b:
        return f"{a.day} {a:%b %Y}"
    if a.year != b.year:
        return f"{a.day} {a:%b %Y}–{b.day} {b:%b %Y}"
    if a.month != b.month:
        return f"{a.day} {a:%b}–{b.day} {b:%b %Y}"
    return f"{a.day}–{b.day} {b:%b %Y}"


def off_dates(cfg=None) -> list:
    """The OFF_DATES setting; a bad hand-typed value means no dates off rather than stop the timer."""
    try:
        return parse_dates((cfg or config()).get("OFF_DATES", ""))
    except ValueError:
        return []


def _at_minute(ts, minute, days=0) -> float:
    lt = time.localtime(ts)
    return time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday + days, minute // 60, minute % 60, 0, 0, 0, -1))


def _off_rule(cfg=None) -> tuple:
    """Everything that decides off-hours, read once: (window start, window end, days off, dates off)."""
    cfg = cfg or config()
    a, b = off_window(cfg)
    return a, b, frozenset(off_days(cfg)), frozenset((d.year, d.month, d.day) for d in off_dates(cfg))


def _rule_always(rule) -> bool:
    return rule[0] == rule[1] or len(rule[2]) == 7


def _in_rule(ts, rule) -> bool:
    """In the window, or on a day or a date off (00:00–24:00 on this computer's clock)."""
    a, b, days, dates = rule
    lt = time.localtime(ts)
    if lt.tm_wday in days or a == b or (lt.tm_year, lt.tm_mon, lt.tm_mday) in dates:
        return True
    m = lt.tm_hour * 60 + lt.tm_min
    return a <= m < b if a < b else (m >= a or m < b)


def _next_change(ts, rule) -> float | None:
    if _rule_always(rule):
        return None
    on = _in_rule(ts, rule)
    edges = sorted({0, rule[0], rule[1]})  # where a day can flip: midnight and the window's two ends
    for d in range(0, 400):
        for m in edges:
            t = _at_minute(ts, m, d)
            if t > ts and _in_rule(t, rule) != on:
                return t
    return None


def in_off_hours(ts=None, cfg=None) -> bool:
    return _in_rule(now() if ts is None else ts, _off_rule(cfg))


def next_off_change(ts=None, cfg=None) -> float | None:
    """When off-hours next open (outside them) or close (inside them), across days off: Fri 20:00 with
    19:00-09:30 and Sat, Sun off → Mon 09:30. None when they never close."""
    return _next_change(now() if ts is None else ts, _off_rule(cfg))


def off_label(cfg=None) -> str:
    """The setting in words: '19:00–09:30, all day Sat, Sun'; 'all day, every day'."""
    a, b, days, _ = rule = _off_rule(cfg)
    if _rule_always(rule):
        return "all day, every day"
    return f"{_fmt_min(a)}–{_fmt_min(b)}" + (f", all day {days_text(days)}" if days else "")


def off_hours(cfg=None, ts=None) -> dict:
    """The setting and where it stands, in the words every place uses (the dashboard, the snapshot, q, the
    dispatcher): label '19:00–09:30, all day Sat, Sun'; state 'on now, until Mon 09:30' / 'opens at 19:00,
    until Mon 09:30' / 'on all the time'; and its parts (until, or opens and then)."""
    cfg = cfg or config()
    ts = now() if ts is None else ts
    rule = _off_rule(cfg)
    a, b, days, _ = rule
    on, nxt = _in_rule(ts, rule), _next_change(ts, rule)
    always = nxt is None and on
    until = opens = then = None
    if always:
        state = "on all the time"
    elif on:
        until = when_text(nxt, ts)
        state = f"on now, until {until}"
    else:
        opens = when_text(nxt, ts)
        then = when_text(_next_change(nxt, rule), ts)
        state = f"opens at {opens}, until {then}"
    lt = time.localtime(ts)
    today = _dt.date(lt.tm_year, lt.tm_mon, lt.tm_mday)
    monday = today - _dt.timedelta(days=lt.tm_wday)
    dates = off_dates(cfg)
    runs = [{"from": str(x), "to": str(y), "text": dates_text(x, y)} for x, y in date_runs(dates) if y >= today]
    return {"window": f"{_fmt_min(a)}-{_fmt_min(b)}", "start": _fmt_min(a), "end": _fmt_min(b),
            "days": [DAY_NAMES[i] for i in sorted(days)], "always": always, "on": on, "next": nxt,
            "label": off_label(cfg), "state": state, "until": until, "opens": opens, "then": then,
            "dates": runs, "dates_label": ", ".join(r["text"] for r in runs),
            "today": str(today), "week_start": str(monday), "week_now": lt.tm_wday * 1440 + lt.tm_hour * 60 + lt.tm_min,
            "week_dates": sorted((d - monday).days for d in dates if 0 <= (d - monday).days < 7)}


def off_text(oh: dict) -> str:
    """The label, and upcoming dates off when there are any: '19:00–09:30, all day Sat, Sun; dates off 10–12 Mar 2027'."""
    return oh["label"] + (f"; dates off {oh['dates_label']}" if oh.get("dates_label") else "")


def when_text(ts, ref=None) -> str:
    """'02:00' on the same day as <ref> (default now), 'Wed 02:00' within the week, '1 Jan 02:00' further off."""
    ref = now() if ref is None else ref
    days = (time.mktime(time.localtime(ts)[:3] + (0, 0, 0, 0, 0, -1)) - time.mktime(time.localtime(ref)[:3] + (0, 0, 0, 0, 0, -1))) / 86400
    fmt = "%H:%M" if round(days) == 0 else "%a %H:%M" if 0 < days < 6.5 else "%-d %b %H:%M"
    return time.strftime(fmt, time.localtime(ts))


def startable(t, cfg=None, ts=None) -> tuple[bool, str]:
    """May this task's next step start now, as far as the schedule goes? (Usage limits, the machine and
    the session targets decide after this.)"""
    ts = now() if ts is None else ts
    if t["held"]:
        return False, "on hold until you release it"
    if t["status"] == "inbox":
        return True, "plans are written any time"
    if t["now_flag"]:
        return True, "now"
    if t["resume_prompt"] and t["session"] and _get(t, "carry_on"):
        return True, "carrying on work the machine paused"
    oh = off_hours(cfg, ts)
    if oh["on"]:
        return True, f"off-hours until {oh['until']}" if oh["until"] else "off-hours"
    return False, f"waits for off-hours (from {oh['opens']}, until {oh['then']}) or your 'now'"


def run_key(t) -> tuple:
    """Pick-up order, smallest first: 'now'; plans to write (short, and they unblock the operator), in the operator's
    order, then by priority (#137: ↑ ↓ move plans too); work the machine paused; then the operator's order (1 first);
    then by priority (P0 first); then score (stake, due date, age). Work the operator answered or approved has no place
    of its own: it waits its turn here (5 Nov). opq_pickup.line() sorts by it, a follower under its task (#137)."""
    if t["now_flag"]:
        return (0, 0, 0, 0.0)
    if t["status"] == "inbox":
        o = t["sched_order"]
        return (1, o if o is not None else 10 ** 9, prio_of(t), -score(t))
    if t["resume_prompt"] and t["session"] and _get(t, "carry_on"):
        return (2, 0, prio_of(t), -score(t))
    o = t["sched_order"]
    return (3, o if o is not None else 10 ** 9, prio_of(t), -score(t))


_HOLD_EVENTS = ("hold", "release", "now", "woke", "wake", "wake-cleared", "dropped")
STOPPED = ("parked", "done_check", "done", "dropped")  # #374: a finished task waiting for the operator's OK has stopped too


def done_approval(cfg: dict | None = None) -> bool:
    """#374: whether a finished task waits for the operator's OK (done_check) instead of closing itself. On unless DONE_APPROVAL=off."""
    return ((cfg or config()).get("DONE_APPROVAL") or "on").strip().lower() != "off"


def finish_status(cfg: dict | None = None) -> str:
    """The status a task that says it is finished (or whose last step was declined) goes to: #374."""
    return "done_check" if done_approval(cfg) else "done"


# Who may never approve a done (the operator's alone, #374): every session the queue starts, Varys included.
DONE_APPROVER_REFUSED = ("worker", "planner", "backoffice", "publisher", "schedule", "godfather")


def hold_names(con, t) -> tuple[list[int], float | None]:
    """The other tasks a held task waits for: the #N in its latest hold (`q hold 10 "after #8"`), and when that
    hold was set. ([], None) when it isn't held by such a hold (none named, a wake-up rules it, or released)."""
    if not t["held"]:
        return [], None
    e = con.execute(f"SELECT at, kind, text FROM events WHERE task_id=? AND kind IN {_HOLD_EVENTS} ORDER BY at DESC, id DESC "
                    "LIMIT 1", (t["id"],)).fetchone()
    if not e or e["kind"] != "hold":
        return [], None
    ids = []
    for n in re.findall(r"#(\d+)", e["text"] or ""):
        n = int(n)
        if n != t["id"] and n not in ids and con.execute("SELECT 1 FROM tasks WHERE id=?", (n,)).fetchone():
            ids.append(n)
    return ids, e["at"]


def stopped_since(con, tid: int, since: float) -> float | None:
    """When task tid parked, finished or was dropped at or after <since> (the transitions table, else its events)."""
    r = con.execute(f"SELECT MIN(at) FROM transitions WHERE task_id=? AND at>=? AND status IN {STOPPED} "
                    "AND COALESCE(old_status,'') != status", (tid, since)).fetchone()[0]
    if r is None:
        r = con.execute("SELECT MIN(at) FROM events WHERE task_id=? AND at>=? AND kind IN "
                        "('parked','done','done-check','dropped','declined','declined-plan')", (tid, since)).fetchone()[0]
    return r


def release_holds(con, dry: bool = False) -> list[str]:
    """Release each held task once every other #N named in its latest hold has stopped (parked, done, dropped)
    since that hold was set (#10 'after #8' waited 1h04m after #8 stopped, 3 Nov). The release goes on its
    timeline as the queue's, naming what stopped."""
    out = []
    for t in con.execute(f"SELECT * FROM tasks WHERE COALESCE(held,0)=1 AND status IN {WAITING}").fetchall():
        names, at = hold_names(con, t)
        if not names:
            continue
        stops = {n: stopped_since(con, n, at) for n in names}
        if any(v is None for v in stops.values()):
            continue
        why = " and ".join(f"#{n}" for n in names) + " stopped"
        out.append(f"#{t['id']} released: {why}")
        if not dry:
            update(con, t["id"], held=0)
            event(con, t["id"], "release", why, "dispatcher")
    return out


def pickup(con, cfg=None, view=None, rules=None, ts=None, **kw) -> dict:
    """#137: the one place that decides the pick-up order: {rules, line, running, not_in_line} (opq_pickup.pickup). The
    dispatcher starts the rows whose `next` names an account; the Schedule view and q-dispatch --explain show it."""
    import opq_pickup
    return opq_pickup.pickup(con, cfg, view, rules, ts, **kw)


def accounts_view(con, cfg, presence_state, usage_by_acct) -> list[dict]:
    """Each account's room for new work (opq_pickup.accounts_view)."""
    import opq_pickup
    return opq_pickup.accounts_view(con, cfg, presence_state, usage_by_acct)


def priority_ranks(con) -> dict:
    """{task id: 1, 2, 3…}: the operator's order among work not started yet (a finished task leaves no
    gap). Their place in line, which goes before priority."""
    rows = con.execute(f"SELECT id FROM tasks WHERE sched_order IS NOT NULL AND status IN {WAITING} "
                       "AND COALESCE(hands,'')!='mine' AND COALESCE(held,0)=0 ORDER BY sched_order, id").fetchall()
    return {r["id"]: i for i, r in enumerate(rows, 1)}


def ordinal(n: int) -> str:
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def line_label(t, rank=None) -> str:
    """Where a waiting task stands: on hold, now, its place in the operator's order, or by priority."""
    if t["held"]:
        return "on hold"
    if t["now_flag"]:
        return "now"
    return f"{ordinal(rank)} in line" if rank else "by priority"


def refresh_approvals(con, t):
    """A task resumed with operator-only steps approved may have waited for off-hours (5 Nov): its approvals
    hold for 3 hours from when it starts, not from when they were given."""
    con.execute("UPDATE approvals SET expires_at=MAX(expires_at, ?) WHERE task_id=? AND created_at >= ?",
                (now() + 3 * 3600, t["id"], _get(t, "finished_at") or 0))


def comment_config(key: str, why: str = ""):
    """Comment out a setting's line in the config file (an older key a newer one replaces), noting why."""
    try:
        lines = CONFIG_FILE.read_text().splitlines()
    except FileNotFoundError:
        return
    out = [(f"# {l.strip()}" + (f"   ({why})" if why else "")) if not l.lstrip().startswith("#") and l.split("=", 1)[0].strip() == key
           else l for l in lines]
    tmp = CONFIG_FILE.with_name(CONFIG_FILE.name + ".tmp")
    tmp.write_text("\n".join(out) + "\n")
    tmp.replace(CONFIG_FILE)


def set_config(key: str, value: str):
    """Set one setting in the config file: replace its line, or add it under its commented default."""
    CONFIG_FILE.parent.mkdir(parents=True, exist_ok=True)
    try:
        lines = CONFIG_FILE.read_text().splitlines()
    except FileNotFoundError:
        lines = ["# varys settings. Uncomment a line to change it; the next tick picks it up."]
    name = lambda l: l.lstrip("#").strip().split("=", 1)[0].strip()  # noqa: E731
    out, done = [], False
    for line in lines:
        if not line.lstrip().startswith("#") and name(line) == key:
            if not done:
                out.append(f"{key}={value}")
                done = True
            continue
        out.append(line)
    if not done:
        at = next((i + 1 for i, l in enumerate(out) if l.lstrip().startswith("#") and name(l) == key), len(out))
        out.insert(at, f"{key}={value}")
    tmp = CONFIG_FILE.with_name(CONFIG_FILE.name + ".tmp")
    tmp.write_text("\n".join(out) + "\n")
    tmp.replace(CONFIG_FILE)


def ago(ts) -> str:
    if not ts:
        return "-"
    d = now() - ts
    if d < 90:
        return f"{int(d)}s"
    if d < 5400:
        return f"{int(d / 60)}m"
    if d < 172800:
        return f"{d / 3600:.1f}h"
    return f"{int(d / 86400)}d"


def slug(text: str, n: int = 18) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return (s[:n].rstrip("-") or "task")


# ── sessions and accounts ─────────────────────────────────────────────────────────────────────

def pid_alive(pid) -> bool:
    return portable.pid_alive(pid)


def live_sessions(account_dir_: str) -> list[dict]:
    """Claude processes running on this account, from <config dir>/sessions/<pid>.json."""
    out = []
    for f in glob.glob(os.path.join(account_dir_, "sessions", "*.json")):
        try:
            d = json.loads(Path(f).read_text())
        except (OSError, ValueError):
            continue
        if pid_alive(d.get("pid")) and d.get("name") != EARS:
            out.append(d)
    return out


# The chat's listening session (#36, opq_dictate): it only takes dictation. The queue never sees it (not counted, tidied,
# listed or typed into): these two are how everything here finds a session, and both leave it out.
EARS = "varys-ears"


def open_sessions() -> dict:
    """{background session's name: the pid of its first process} (the sessions module: tmux on Linux and macOS)."""
    return {n: p for n, p in sessions.panes().items() if n != EARS}


def descendants(pid: str) -> list[str]:
    seen, queue = [], [pid]
    while queue:
        p = queue.pop(0)
        seen.append(p)
        queue.extend(plat.children(p))
    return seen


_SHELL_CHILD = re.compile(r"shell-snapshots|(?:^|/)(?:ba|z|da|k)?sh\b.* -\w*c\b.*\beval\b")


def background_shells(pid) -> list[str]:
    """#328: the shell commands a Claude session still has running (a CI watch, a long test): its descendants that are
    the shells Claude Code starts for a Bash tool call. The session isn't busy while one runs in the background, but
    it isn't stopped either. [] for none, an unknown pid or a process list that can't be read. Each is its pid and the
    first 80 characters of what it runs."""
    if not pid:
        return []
    out = []
    for p in descendants(str(pid))[1:]:
        try:
            cmd = plat.cmdline(p)
        except Exception:  # noqa: BLE001 — a process that went away meanwhile
            continue
        if cmd and _SHELL_CHILD.search(cmd):
            m = re.search(r"\beval '(.*)", cmd, re.S)
            out.append(f"{p}: {re.sub(r'[ ]+', ' ', (m.group(1) if m else cmd).strip())[:80]}")
    return out


def claude_in(name: str) -> dict | None:
    """The Claude session running in background session <name>, with its account: {pid, status, account, …}."""
    pane = open_sessions().get(name)
    if not pane:
        return None
    pids = set(descendants(pane))
    for a in accounts():
        for s in live_sessions(a["dir"]):
            if str(s.get("pid")) in pids:
                return {**s, "account": a["name"]}
    return {"pid": None, "status": "starting", "account": None}


# Their names before #263 (0.7), so a branch written before still runs; remove in 1.1. A test that replaces one of
# these by its old name no longer reaches the code: rename it there.
tmux_sessions = open_sessions
session_in_tmux = claude_in


USAGE_URL = "https://api.anthropic.com/api/oauth/usage"


def _creds(account_dir_: str) -> dict:
    """The account's claude.ai login, read only (Linux: <dir>/.credentials.json; macOS: the Keychain)."""
    return plat.oauth_credentials(account_dir_, HOME)


def usage(account_dir_: str, max_age: int = 300) -> dict:
    """{five_hour, seven_day, seven_day_resets, five_hour_resets, ok} from the OAuth usage endpoint (a token seat: off
    the headers of a one-token request, _token_usage, #163),
    cached for max_age seconds. ok=False when it couldn't be read. #20: a login problem says so in `auth`:
    "401" (the endpoint refused the token), "expired" (the access token is past its expiresAt; not sent) or
    "refresh-expired" (the refresh token is past its date too: only /login fixes that). Those are cached for a
    minute, not five, and carry login_blocked once the tick's refresh has failed (login_state)."""
    cache = STATE_DIR / f"usage-{Path(account_dir_).name}.json"
    import opq_seats
    import opq_vampire
    vseat = opq_vampire.seat_of_dir(account_dir_)
    if vseat:  # #334: a Vampire seat's usage is the pool's reading (its broker probes it), never a probe from here
        return opq_vampire.usage(vseat, max_age)
    tok = opq_seats.pinned_token(account_dir_)
    prev = {}
    try:
        c = json.loads(cache.read_text())
        prev = c
        if tok and c.get("via") != "probe" and not (c.get("auth") or "").startswith("token"):
            raise ValueError("a reading from before the token was pinned")
        # #163: a token seat's reading costs a request, so it keeps for its own ttl (10 min; 3 near a cap) unless asked fresher
        limit = c.get("ttl", 600) if tok and max_age >= 300 else min(max_age, c.get("ttl", max_age))
        if now() - c.get("at", 0) < limit:
            return _with_login(account_dir_, c)
    except (OSError, ValueError):
        pass
    if tok:
        return _with_login(account_dir_, _token_usage(account_dir_, tok, cache))
    out = {"ok": False, "at": now()}
    try:
        cred = _creds(account_dir_)
        for _ in range(3):  # #430: a login file being rewritten reads empty for a moment: that is no "unknown", look again
            if cred.get("accessToken"):
                break
            time.sleep(0.2)
            cred = _creds(account_dir_)
        if not cred.get("accessToken"):
            out["error"] = f"no login found in {account_dir_}: /login if this account should have one"
            cred = {"expiresAt": 0, "refreshTokenExpiresAt": 0}
        exp, rexp = (cred.get("expiresAt") or 0) / 1000, (cred.get("refreshTokenExpiresAt") or 0) / 1000
        if rexp and rexp < now():
            out.update(auth="refresh-expired", error=f"login expired: its refresh token ran out {when_text(rexp)}")
        elif exp and exp < now():
            out.update(auth="expired", error=f"its login token expired {when_text(exp)} (a refresh renews it)")
        elif out.get("error"):
            pass  # no login found (above): unknown, and it says why
        else:
            req = urllib.request.Request(
                os.environ.get("OPQ_USAGE_URL") or USAGE_URL,
                headers={"Authorization": "Bearer " + cred["accessToken"],
                         "anthropic-beta": "oauth-2025-04-20", "Content-Type": "application/json"})
            d = json.loads(urllib.request.urlopen(req, timeout=15).read())
            fh, sd = d.get("five_hour") or {}, d.get("seven_day") or {}
            out.update(ok=True, five_hour=fh.get("utilization") or 0.0, seven_day=sd.get("utilization") or 0.0,
                       five_hour_resets=fh.get("resets_at"), seven_day_resets=sd.get("resets_at"),
                       locked=bool(fh.get("locked_reason") or sd.get("locked_reason")),
                       extra=d.get("extra_usage") or None)
    except urllib.error.HTTPError as e:
        out["error"] = f"{type(e).__name__}: {e}"[:200]
        if e.code == 401:
            out["auth"] = "401"
    except Exception as e:  # offline, endpoint change: treat as unknown
        out["error"] = f"{type(e).__name__}: {e}"[:200]
    if out.get("auth"):
        out["ttl"] = 60  # a refresh (the tick's, or a live session's) shows within a minute
    elif not out.get("ok") and prev.get("ok") and now() - (prev.get("stale_since") or prev.get("at") or 0) < 1800:
        # #430: a read that failed for a passing reason (429, a 5xx, offline) keeps the last good reading, marked stale, for up to
        # 30 minutes: "usage unknown" lets the queue start work blind and hid main's real number
        out = {**prev, "stale": True, "stale_since": prev.get("stale_since") or prev.get("at"), "stale_error": out.get("error"),
               "at": now(), "ttl": 120}
    elif not out.get("ok"):
        out["ttl"] = 120  # try again in two minutes, not five
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(out))
    return _with_login(account_dir_, out)


def _token_usage(account_dir_: str, tok: str, cache: Path) -> dict:
    """#163: a token seat's usage, off the headers of a one-token request (the usage endpoint answers such a token with
    429). A 429 still reads (the seat is full); a 401 or 403 is a refused token: dead until a new one. Kept 10 minutes,
    3 while sessions run on it within 10 points of a cap."""
    import opq_seats
    cfg = config()
    out = {"ok": False, "at": now(), "via": "probe", "kind": "token"}
    try:
        out.update(opq_seats.probe_usage(tok, opq_seats.probe_models(cfg)))
    except opq_seats.TokenRefused as e:
        prev = {}
        try:
            prev = json.loads(cache.read_text())
        except (OSError, ValueError):
            pass
        out.update(auth="token-refused", error=f"its one-year token was refused ({e.code})",
                   refused_at=prev.get("refused_at") if prev.get("auth") == "token-refused" else now())
    except Exception as e:  # offline, no model answered: unknown, as for a sign-in account
        out["error"] = f"{type(e).__name__}: {e}"[:200]
    ttl = 600
    if out.get("ok"):
        name = next((a["name"] for a in accounts() if os.path.normpath(a["dir"]) == os.path.normpath(account_dir_)), None)
        if name and any(s.get("status") == "busy" for s in live_sessions(account_dir_)):
            c = caps(name, cfg)
            if out["five_hour"] >= c["five_hour"][0] - 10 or out["seven_day"] >= c["seven_day"][0] - 10:
                ttl = 180
    elif out.get("auth"):
        ttl = 300
    else:
        ttl = 120
    out["ttl"] = ttl
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(out))
    return out


def _with_login(account_dir_: str, u: dict) -> dict:
    if not u.get("ok") and not u.get("auth") and re.search(r"\b401\b|unauthori", u.get("error") or "", re.I):
        u = {**u, "auth": "401"}  # a cache written before #20
    if u.get("auth"):
        u = {**u, "login_blocked": u["auth"] in ("refresh-expired", "token-refused") or bool(login_state(account_dir_).get("blocked"))}
    return u


def _login_path(account_dir_: str) -> Path:
    return STATE_DIR / f"login-{Path(account_dir_).name}.json"


def login_state(account_dir_: str) -> dict:
    """The tick's last login refresh on an account: {tried_at, blocked, how, poked}."""
    try:
        return json.loads(_login_path(account_dir_).read_text())
    except (OSError, ValueError):
        return {}


def set_login_state(account_dir_: str, d: dict | None):
    p = _login_path(account_dir_)
    if d is None:
        p.unlink(missing_ok=True)
        return
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(d))


def claude_bin(cfg: dict | None = None) -> str:
    import shutil
    cfg = cfg or config()
    return cfg.get("CLAUDE_BIN") or rs_config().get("CLAUDE_BIN") or shutil.which("claude") or "claude"


def under_trust_dirs(folder: str, cfg: dict | None = None) -> bool:
    """Is the folder TRUST_DIRS or under one of them? (rc-new --trust answers Claude's 'trust this folder?')"""
    cfg = cfg or config()
    f = os.path.realpath(os.path.expanduser(folder))
    for d in (cfg.get("TRUST_DIRS") or "").split(","):
        d = d.strip()
        if d:
            d = os.path.realpath(os.path.expanduser(d))
            if f == d or f.startswith(d.rstrip("/") + "/"):
                return True
    return False


def _trusted_cwd(cfg: dict, quiet: bool = False) -> str:
    """A trusted folder to renew a login in. quiet (for `claude -p`, which asks no trust question): the queue's
    own folder, which has no project hooks or CLAUDE.md (8 s, not the workspace's 80 s). Otherwise (an
    interactive session, which may ask): the workspace, trusted on every account since every worker runs there.
    Else the first TRUST_DIRS folder that exists."""
    first = [str(DATA_DIR)] if quiet else [project_dir()]
    for c in first + [x.strip() for x in (cfg.get("TRUST_DIRS") or "").split(",") if x.strip()]:
        p = os.path.realpath(os.path.expanduser(c))
        if os.path.isdir(p) and under_trust_dirs(p, cfg):
            return p
    return str(DATA_DIR)


def _expiry(account_dir_: str):
    return _creds(account_dir_).get("expiresAt")


def _renewed(account_dir_: str, before) -> bool:
    e = _expiry(account_dir_)
    return bool(e) and e != before and e / 1000 > time.time()


def _login_session(name: str, cfg: dict, wait: int = 60):
    """Varys's way (4 Nov 18:25): an interactive Claude session on the account renews the token as it
    starts. Opened in the background, given up to <wait> seconds, then closed."""
    d = account_dir(name)
    before = _expiry(d)
    sess = f"opq-login-{name}"
    envs = ["env", f"CLAUDE_CONFIG_DIR={d}"] if account_env(name).get("CLAUDE_CONFIG_DIR") else ["env", "-u", "CLAUDE_CONFIG_DIR"]
    try:
        sessions.close(sess)
        sessions.start(sess, [*envs, claude_bin(cfg), "--model", "haiku"], cwd=_trusted_cwd(cfg))
        end = time.time() + wait
        while time.time() < end and not _renewed(d, before):
            time.sleep(3)
    except OSError:
        pass
    finally:
        sessions.close(sess)


_login_tmux = _login_session  # its name before #263 (0.7), for a branch written before; remove in 1.1


def refresh_login(name: str, cfg: dict | None = None) -> tuple[bool, str]:
    """Renew an account's login the way the CLI does (the usage check can't): a short `claude -p "ok"` on that
    account from a trusted folder (2 min at most), else a short tmux session. Never copies or writes the
    credentials itself. (renewed, how)."""
    cfg = cfg or config()
    d = account_dir(name)
    before = _expiry(d)
    env = {k: v for k, v in {**os.environ, **account_env(name)}.items() if v is not None}
    for k in ("OPQ_TASK", "OPQ_ROLE", "OPQ_SESSION", "OPQ_UNATTENDED"):
        env.pop(k, None)
    try:
        subprocess.run([claude_bin(cfg), "-p", "ok", "--model", "haiku", "--max-turns", "1"], cwd=_trusted_cwd(cfg, quiet=True), env=env,
                       capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        pass
    if _renewed(d, before):
        return True, "a short claude -p renewed it"
    _login_session(name, cfg)
    if _renewed(d, before):
        return True, "a short tmux session renewed it"
    return False, "neither a short claude -p nor a tmux session renewed it"


def iso_now(t: float | None = None) -> str:
    """Now (or t) as Claude Code stamps its rows: UTC, to the millisecond, 2026-11-09T07:49:17.826Z."""
    t = time.time() if t is None else t
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(t)) + f".{int(t * 1000) % 1000:03d}Z"


def iso_to_ts(s) -> float | None:
    if not s:
        return None
    try:
        from datetime import datetime
        return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def usage_policy(name: str, u: dict, cfg: dict | None = None) -> dict:
    """What an account's usage allows: {launch, hard, why}. launch=False → start nothing there;
    hard=True → pause the workers running there. Both windows count, each against its own caps (caps()). Unknown usage allows a launch
    (the dispatcher caps it at one worker) but never a pause."""
    cfg = cfg or config()
    mode = account_mode(name, cfg)  # #163 stage B: the account's mode comes first; running work there carries on
    if mode == "handed":
        who = owners(cfg).get(name)
        return {"launch": False, "hard": False, "unknown": False, "mode": mode,
                "why": f"{name} is handed over" + (f" to {who}" if who else "") + ": the queue starts nothing there"}
    if mode == "nights" and not in_off_hours(cfg=cfg):
        oh = off_hours(cfg)
        return {"launch": False, "hard": False, "unknown": not u.get("ok"), "mode": mode,
                "why": f"{name} is nights only: work starts there " + (f"from {oh['opens']}" if oh.get("opens") else "in off-hours")}
    import opq_loginguard
    h = opq_loginguard.held(name)  # #430: signing in again: its sessions are parked first, nothing starts there meanwhile
    if h:
        return {"launch": False, "hard": False, "unknown": False, "login": True,
                "why": f"{name}: {h.get('why') or 'signing in again'}; its sessions are parked and nothing starts there until the sign-in lands"}
    if u.get("auth") == "vampire-down":  # #334: broker down, or the seat paused there: skipped, not a login problem
        return {"launch": False, "hard": False, "unknown": False, "why": f"{name}: {u.get('error') or 'the Vampire pool is not answering'}: skipped"}
    if u.get("auth"):  # #20: a dead login is no longer "unknown, allow": nothing starts there; running work carries on
        if u["auth"] == "token-refused":  # #163: a token seat whose token was refused: a new token, not a /login
            return {"launch": False, "hard": False, "unknown": False, "login": True, "why": f"{name}'s one-year token was refused: a new token needed"}
        if u.get("login_blocked"):
            return {"launch": False, "hard": False, "unknown": False, "login": True, "why": f"{name} login expired: /login needed"}
        return {"launch": False, "hard": False, "unknown": False, "login": True,
                "why": f"{name} login token expired; the tick renews it"}
    if not u.get("ok"):
        return {"launch": True, "hard": False, "unknown": True, "why": "usage unknown"}
    c = caps(name, cfg)
    wins = [("5-hour", u.get("five_hour") or 0, *c["five_hour"]), ("weekly", u.get("seven_day") or 0, *c["seven_day"])]
    # the window closest to its pause line speaks for the account
    win, use, lcap, hcap = max(wins, key=lambda w: (w[1] >= w[3], w[1] >= w[2], w[1] - w[3]))
    if u.get("locked") or use >= hcap:
        return {"launch": False, "hard": True, "unknown": False,
                "why": f"{name} {win} usage at {use:.0f}% (pause at {hcap:.0f}%)" + (" — locked" if u.get("locked") else "")}
    if use >= lcap:
        return {"launch": False, "hard": False, "unknown": False, "why": f"{name} {win} usage at {use:.0f}% (no new work from {lcap:.0f}%)"}
    worst = max(w[1] for w in wins)
    return {"launch": True, "hard": False, "unknown": False, "why": f"{name} at {worst:.0f}%"}


def caps(name: str, cfg: dict | None = None) -> dict:
    """An account's (launch, pause) caps per window: {five_hour: (l, h), seven_day: (l, h)}. The weekly
    window uses LAUNCH_CAP_7D / HARD_CAP_7D where they name the account, else LAUNCH_CAP / HARD_CAP."""
    cfg = cfg or config()
    lcap = float(kv_list(cfg["LAUNCH_CAP"]).get(name, 85))
    hcap = float(kv_list(cfg["HARD_CAP"]).get(name, 95))
    l7 = kv_list(cfg.get("LAUNCH_CAP_7D") or "").get(name)
    h7 = kv_list(cfg.get("HARD_CAP_7D") or "").get(name)
    return {"five_hour": (lcap, hcap), "seven_day": (float(l7) if l7 else lcap, float(h7) if h7 else hcap)}


# ── limits, set from the dashboard or `q limits` (#43) ──────────────────────────────────────────
# Each account's caps per window,
# its sessions while the operator is here and away, and its colour, read and written through the settings file
# (set_config), so the next tick uses them. What the editor keeps true: caps are whole numbers 1–100, the pause
# line above the no-new-work line in each window, the first account's no-new-work at or under 90 (its last 10%
# is the operator's and Varys's) unless the reserve is switched off, sessions 0–8 with away at least here.
# Every change is an audit line (an event of kind "limits": who, old → new).
RESERVE_PCT = 10
ACCOUNT_PALETTE = ["#1689c4", "#8e4fd8", "#0f8f7e", "#c2741f", "#b0447a", "#5b6cd9", "#6b7079"]
_COLOUR = re.compile(r"^#[0-9a-fA-F]{6}$")


def limits_reserve(cfg: dict | None = None) -> int:
    return 0 if ((cfg or config()).get("MAIN_RESERVE") or "on").strip().lower() == "off" else RESERVE_PCT


def _num(x):
    x = float(x)
    return int(x) if x == int(x) else x


def limits(cfg: dict | None = None) -> list[dict]:
    """[{name, first, five_hour: {launch, hard}, seven_day: {…}, present, away, colour, colour_set, reserve}]"""
    cfg = cfg or config()
    cols = kv_list(cfg.get("ACCOUNT_COLOURS") or "")
    here, away = kv_list(cfg.get("TARGET_PRESENT") or ""), kv_list(cfg.get("TARGET_AWAY") or "")
    out = []
    for i, a in enumerate(accounts()):
        c = caps(a["name"], cfg)
        col = cols.get(a["name"]) if _COLOUR.match(cols.get(a["name"]) or "") else None
        out.append({"name": a["name"], "first": i == 0,
                    "five_hour": {"launch": _num(c["five_hour"][0]), "hard": _num(c["five_hour"][1])},
                    "seven_day": {"launch": _num(c["seven_day"][0]), "hard": _num(c["seven_day"][1])},
                    "present": int(here.get(a["name"], 0) or 0), "away": int(away.get(a["name"], 0) or 0),
                    "colour": col or ACCOUNT_PALETTE[i % len(ACCOUNT_PALETTE)], "colour_set": bool(col),
                    "reserve": i == 0 and limits_reserve(cfg) > 0})
    return out


WINDOW_WORDS = {"five_hour": "5-hour", "seven_day": "week"}


def _whole(v) -> int | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return int(f) if f == int(f) else None


def validate_limits(name: str, change: dict, cfg: dict | None = None) -> dict:
    """{field: why} for each part of the change that the editor refuses; {} when it's fine. Only what changes is
    checked, so a setting made by hand before (main's week at 95, say) doesn't block an edit of something else."""
    cfg = cfg or config()
    cur = next((a for a in limits(cfg) if a["name"] == name), None)
    if not cur:
        return {"name": f"no account called {name!r}"}
    errs = {}
    reserve = limits_reserve(cfg) > 0 if change.get("reserve") is None else bool(change["reserve"])
    for w in ("five_hour", "seven_day"):
        if w not in change:
            continue
        new = {**cur[w], **{k: v for k, v in (change[w] or {}).items() if v is not None}}
        word = WINDOW_WORDS[w]
        for k in ("launch", "hard"):
            n = _whole(new[k])
            if n is None or not 1 <= n <= 100:
                errs[f"{w}.{k}"] = f"{word}: a whole number from 1 to 100"
        if f"{w}.launch" in errs or f"{w}.hard" in errs:
            continue
        if int(new["hard"]) <= int(new["launch"]):
            errs[f"{w}.hard"] = f"{word}: \"pause running work\" has to be above \"no new work\" ({int(new['launch'])}%)"
        if cur["first"] and reserve and int(new["launch"]) > 100 - RESERVE_PCT and int(new["launch"]) != int(cur[w]["launch"]):
            errs[f"{w}.launch"] = (f"{word}: {name}'s last {RESERVE_PCT}% is yours and Varys's: no new work from {100 - RESERVE_PCT}% at most "
                                   "(or turn the reserve off)")
    for k in ("present", "away"):
        if k in change:
            n = _whole(change[k])
            if n is None or not 0 <= n <= 8:
                errs[k] = "sessions: a whole number from 0 to 8 (0: no queue work on this account)"
    if "present" in change or "away" in change:
        p, a = change.get("present", cur["present"]), change.get("away", cur["away"])
        if "present" not in errs and "away" not in errs and int(float(a)) < int(float(p)):
            errs["away"] = f"sessions while you're away can't be fewer than while you're here ({int(float(p))})"
    if "colour" in change and not _COLOUR.match(str(change["colour"] or "")):
        errs["colour"] = "a colour as #rrggbb"
    if "reserve" in change and not cur["first"]:
        errs["reserve"] = f"only the first account ({limits(cfg)[0]['name']}) keeps a reserve"
    return errs


def _set_kv(key: str, name: str, value, cfg: dict):
    d = kv_list(cfg.get(key) or "")
    d[name] = str(value)
    set_config(key, ",".join(f"{k}={v}" for k, v in d.items()))


def set_limits(con, name: str, change: dict, who: str | None = None) -> list[str]:
    """Write a checked change and record each part as an audit line; returns those lines. ValueError if refused."""
    cfg = config()
    errs = validate_limits(name, change, cfg)
    if errs:
        raise ValueError("; ".join(dict.fromkeys(errs.values())))
    cur = next(a for a in limits(cfg) if a["name"] == name)
    lines = []

    def note(text):
        lines.append(f"{name} · {text}")
        event(con, None, "limits", f"{name} · {text}", who)

    for w, (lkey, hkey) in (("five_hour", ("LAUNCH_CAP", "HARD_CAP")), ("seven_day", ("LAUNCH_CAP_7D", "HARD_CAP_7D"))):
        if w not in change:
            continue
        for k, key, word in (("launch", lkey, "no new work"), ("hard", hkey, "pause")):
            v = (change[w] or {}).get(k)
            if v is None or int(float(v)) == int(cur[w][k]):
                continue
            _set_kv(key, name, int(float(v)), config())
            note(f"{WINDOW_WORDS[w]} {word} {cur[w][k]}% → {int(float(v))}%")
        if w == "five_hour" and "seven_day" not in change:
            # the week used to follow the 5-hour caps; keep it where it was, so changing one window never moves the other
            c7 = cur["seven_day"]
            l7, h7 = kv_list(config().get("LAUNCH_CAP_7D") or ""), kv_list(config().get("HARD_CAP_7D") or "")
            if name not in l7 and int(c7["launch"]) != int(change[w].get("launch", c7["launch"])):
                _set_kv("LAUNCH_CAP_7D", name, int(c7["launch"]), config())
            if name not in h7 and int(c7["hard"]) != int(change[w].get("hard", c7["hard"])):
                _set_kv("HARD_CAP_7D", name, int(c7["hard"]), config())
    for k, key, word in (("present", "TARGET_PRESENT", "sessions while you're here"), ("away", "TARGET_AWAY", "sessions while you're away")):
        if k in change and int(float(change[k])) != cur[k]:
            _set_kv(key, name, int(float(change[k])), config())
            note(f"{word} {cur[k]} → {int(float(change[k]))}")
    if "reserve" in change and bool(change["reserve"]) != cur["reserve"]:
        set_config("MAIN_RESERVE", "on" if change["reserve"] else "off")
        note(f"reserve {'off → on' if change['reserve'] else 'on → off'}")
    if "colour" in change and str(change["colour"]).lower() != cur["colour"].lower():
        _set_kv("ACCOUNT_COLOURS", name, str(change["colour"]).lower(), config())
        note(f"colour {cur['colour']} → {str(change['colour']).lower()}")
    return lines


def limits_audit(con, n: int = 6) -> list[dict]:
    return [dict(r) for r in con.execute("SELECT at, actor, text FROM events WHERE kind='limits' ORDER BY id DESC LIMIT ?", (n,))]


# ── the machine ───────────────────────────────────────────────────────────────────────────────

def _meminfo() -> dict:
    return plat.meminfo()


def _psi(kind: str) -> dict:
    """Memory pressure, PSI-shaped: {'some': {'avg10':…, 'avg60':…}, 'full': {…}} (opq_platform.pressure)."""
    return plat.pressure(config()) if kind == "memory" else {}


def resources() -> dict:
    """What the machine has left: memory, swap, pressure, load, disk. #70: also the queue slice's own stalls
    (slice_some60 / slice_full10, None with no slice here) and, where sessions are capped, what the slice uses and its
    slow line (pool_used / pool_high, bytes), so the guard's rules read one reading. OPQ_LOADAVG stands in for tests."""
    m = _meminfo()
    psi = _psi("memory")
    try:
        load1 = float(os.environ["OPQ_LOADAVG"]) if os.environ.get("OPQ_LOADAVG") else (plat.loadavg() or 0.0)
    except ValueError:
        load1 = 0.0
    disk_free = plat.disk_free_gb("/") if not plat.WINDOWS else plat.disk_free_gb()
    swap_total = m.get("SwapTotal", 0)
    return {
        "mem_total_gb": round(m.get("MemTotal", 0), 1),
        "mem_total_exact": m.get("MemTotal", 0),
        "mem_avail_gb": round(m.get("MemAvailable", 0), 1),
        "swap_total_gb": round(swap_total, 1),
        "swap_used_pct": round(100 * (swap_total - m.get("SwapFree", 0)) / swap_total) if swap_total else 0,
        "swap_used_gb": round(swap_total - m.get("SwapFree", 0), 1),
        "swap_kind": plat.swap_kind(),
        "psi_some60": psi.get("some", {}).get("avg60", 0.0),
        "psi_full10": psi.get("full", {}).get("avg10", 0.0),
        "load1": round(load1, 2),
        "cores": os.cpu_count() or 1,
        "disk_free_gb": round(disk_free, 1),
        **_slice_reading(),
    }


def _queue_slice() -> dict:
    """The queue's slice's cgroup files (opq_platform.read_cgroup); {} where there is none (macOS, no caps)."""
    try:
        return plat.read_cgroup(str(plat.slice_dir(QUEUE_SLICE)).replace(str(plat._cg_root()), "", 1))
    except OSError:
        return {}


def _slice_reading() -> dict:
    """The queue slice's part of resources(): its own stalls, and (where sessions are capped) its use and slow line."""
    c = _queue_slice()
    ps = (c or {}).get("pressure") or {}
    out = {"slice_some60": ps["some"].get("avg60", 0.0) if ps.get("some") else None,
           "slice_full10": ps["full"].get("avg10", 0.0) if ps.get("full") else None}
    if c and caps_state()["available"]:
        out.update(pool_used=max(0, c.get("current", 0) - (c.get("inactive_file") or 0)), pool_high=c.get("high"))
    return out


def _pct(x) -> float | None:
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def _r1(x: float):
    """One decimal, and a whole number without it (18, 12.9)."""
    v = round(float(x), 1)
    return int(v) if v == int(v) else v


def fmt_pct(x) -> str:
    """A % or GB the way people read it: one decimal, none for a whole number (18, 12.9, 31, 5.6)."""
    return f"{_r1(x)}"


fmt_gb = fmt_pct


SWAP_FULL_PCT = 90            # swap this full (or more): both guard lines rise by half
SWAP_RAISE = 1.5
SESSION_FLOOR_HIGH_GB = 1.5   # a session is never slowed below this, nor stopped below the next (8 GB machines)
SESSION_FLOOR_MAX_GB = 2.0
QUEUE_SLICE = "varys-queue.slice"
MEM_KEYS = {"hold": "MEM_LAUNCH_PCT", "pause": "MEM_CRITICAL_PCT", "session_high": "SESSION_MEM_HIGH_PCT",
            "session_max": "SESSION_MEM_MAX_PCT", "pool_high": "QUEUE_MEM_HIGH_PCT", "pool_max": "QUEUE_MEM_MAX_PCT"}
OLD_GB_KEYS = {"MEM_LAUNCH_PCT": "MEM_LAUNCH_GB", "MEM_CRITICAL_PCT": "MEM_CRITICAL_GB"}
MEM_WORDS = {"hold": "hold new sessions under", "pause": "pause a session under",
             "session_high": "each session: slow down at", "session_max": "each session: stop its biggest process at",
             "pool_high": "all queue sessions: slow down at", "pool_max": "all queue sessions: stop the biggest process at"}


def ram_gb() -> float:
    """Installed RAM as the kernel reports it (MemTotal), in GB."""
    return float(_meminfo().get("MemTotal", 0) or 0)


def memory_settings(cfg: dict | None = None, total: float | None = None) -> dict:
    """The memory settings as % of RAM: {hold, pause, session_high, session_max, session_swap, pool_high, pool_max,
    from_gb}. An older MEM_LAUNCH_GB / MEM_CRITICAL_GB counts (as its share of this machine) while the % key beside it
    is at its default; from_gb says one did."""
    cfg = cfg or config()
    out, from_gb = {}, False
    for k, key in {**MEM_KEYS, "session_swap": "SESSION_SWAP_MAX_PCT"}.items():
        v = _pct(cfg.get(key))
        old = OLD_GB_KEYS.get(key)
        if old and str(cfg.get(key)) == DEFAULTS[key] and _pct(cfg.get(old)) is not None:
            tot = total if total is not None else ram_gb()
            if tot > 0:
                v, from_gb = 100 * float(cfg[old]) / tot, True
        out[k] = _r1(v if v is not None else float(DEFAULTS[key]))
    out = {k: out[k] for k in ("hold", "pause", "session_high", "session_max", "session_swap", "pool_high", "pool_max")}
    out["from_gb"] = from_gb
    return out


def memory_lines(r: dict, cfg: dict | None = None) -> dict:
    """Where the guard stands: total and free (GB, and free as a whole % rounded down, so a reading under a line never
    shows as the line), the two lines as they apply now (raised by half while swap is 90%+ full) and as set."""
    cfg = cfg or config()
    total = float(r.get("mem_total_exact") or r.get("mem_total_gb") or 0) or ram_gb()
    free = float(r.get("mem_avail_gb") or 0)
    ms = memory_settings(cfg, total)
    raised = bool(r.get("swap_total_gb", 1)) and float(r.get("swap_used_pct") or 0) >= SWAP_FULL_PCT
    k = SWAP_RAISE if raised else 1.0
    hold, pause = _r1(ms["hold"] * k), _r1(ms["pause"] * k)
    exact = 100 * free / total if total else 0.0
    return {"total_gb": round(total, 1), "free_gb": round(free, 1), "free_pct": int(exact), "free_exact": exact,
            "hold_pct": hold, "pause_pct": pause, "raised": raised, "base_hold_pct": ms["hold"], "base_pause_pct": ms["pause"],
            "hold_gb": round(total * hold / 100, 1), "pause_gb": round(total * pause / 100, 1), "from_gb": ms["from_gb"]}


def memory_view(cfg: dict | None = None, res: dict | None = None) -> dict:
    """The memory part of the dashboard's machine block (#57): the lines, the settings (for the editor), and the caps:
    each queue session's, all of them together (with what the slice uses and the lines it has now), or why none."""
    cfg = cfg or config()
    res = res or resources()
    tot = float(res.get("mem_total_exact") or res.get("mem_total_gb") or 0) or None
    cs = caps_state()
    sc, pc = session_caps(cfg, tot), pool_caps(cfg, tot)
    pool = None
    if cs["available"]:
        ps = pool_state(cfg)
        pool = {**pc, "used_gb": ps["used_gb"], "now_high_gb": round(ps["high"] / GIB, 1) if ps["high"] else pc["high_gb"],
                "now_max_gb": round(ps["max"] / GIB, 1) if ps["max"] else pc["max_gb"]}
    ws = cpu_weights(cfg)
    cpu = {"available": bool(cs.get("cpu")), "why": cs.get("cpu_why") or "", "weights": ws, "quota": cpu_quotas(cfg),
           "text": cpu_lines_text(cfg)}  # #73: the CPU by priority
    return {"lines": memory_lines(res, cfg), "settings": memory_settings(cfg, tot), "text": memory_text(res, cfg),
            "floors": {"high_gb": SESSION_FLOOR_HIGH_GB, "max_gb": SESSION_FLOOR_MAX_GB},
            "caps": {"available": cs["available"], "why": cs["why"], "session": sc, "pool": pool,
                     "p0": session_caps(cfg, tot, {"prio": 0}), "p0_text": p0_lines_text(cfg, tot), "cpu": cpu}}


def memory_text(r: dict, cfg: dict | None = None) -> str:
    """The machine line: "memory: 11.2 of 31 GB free (36%) · hold under 18% · pause under 12%"."""
    ml = memory_lines(r, cfg)
    return (f"memory: {ml['free_gb']:.1f} of {fmt_gb(ml['total_gb'])} GB free ({ml['free_pct']}%) · hold under {fmt_pct(ml['hold_pct'])}%"
            f" · pause under {fmt_pct(ml['pause_pct'])}%")


def outside_pressure(r: dict) -> dict:
    """#70: the machine's memory stalls less the queue slice's own: {some60, full10}. A session held back by its own cap
    stalls, and those stalls show in the machine's too; they are that session's limit, not a machine emergency. PSI
    shares don't add up exactly, so this is an estimate (never under 0); a real shortage is caught by the free-memory
    lines, which don't use PSI. With no slice here (macOS, no caps) it is the machine's own."""
    return {"some60": round(max(0.0, float(r.get("psi_some60") or 0) - float(r.get("slice_some60") or 0)), 1),
            "full10": round(max(0.0, float(r.get("psi_full10") or 0) - float(r.get("slice_full10") or 0)), 1)}


def guard_rules(r: dict, cfg: dict | None = None) -> list[dict]:
    """The memory guard as one list of rules (#70), read by the tick (what to pause and hold), the dashboard, q health,
    --explain and the pause events alike. Each: {key, group ('pause' | 'hold'), soft (P0 and "now" work go past it),
    text and short (the rule, for the desk and the phone), now (where it stands), fired, why (the reason as the hold
    and the log say it), rule (a sentence for events)}. Pause: free memory under MEM_CRITICAL_PCT; or stalls outside
    the queue's own at PSI_CRITICAL with free memory under MEM_LAUNCH_PCT too. Hold: free memory under MEM_LAUNCH_PCT,
    stalls outside the queue at PSI_LAUNCH (soft), CPU load (soft), disk, and where sessions are capped, one more
    session passing the queue slice's slow line."""
    cfg = cfg or config()
    ml = memory_lines(r, cfg)
    out = outside_pressure(r)
    has_slice = r.get("slice_full10") is not None
    raised = ": swap is full" if ml["raised"] else ""
    free_gb = f"{ml['free_gb']:.1f} GB ({ml['free_pct']}%)"
    free = f"{free_gb} memory free"
    pause_l, hold_l = fmt_pct(ml["pause_pct"]), fmt_pct(ml["hold_pct"])
    crit, launch = float(cfg["PSI_CRITICAL"]), float(cfg["PSI_LAUNCH"])
    where = " outside the queue" if has_slice else ""
    rules = []

    def rule(key, group, soft, text, short, now, fired, why, sentence):
        rules.append({"key": key, "group": group, "soft": soft, "text": text, "short": short, "now": now,
                      "fired": bool(fired), "why": why, "rule": sentence})

    rule("free_pause", "pause", False, f"Free memory is under {pause_l}%", f"Free memory under {pause_l}%", f"{ml['free_pct']}% free",
         ml["free_exact"] < ml["pause_pct"], f"only {free} (pause under {pause_l}%{raised})",
         f"free memory {ml['free_pct']}% is under the {pause_l}% pause line{raised}")
    own_full = f" (the queue's own {float(r['slice_full10']):.0f}% left out)" if has_slice else ""
    rule("stall_pause", "pause", False, f"The machine stalls {fmt_pct(crit)}%+ and free memory is under {hold_l}%",
         f"Stalls {fmt_pct(crit)}%+ and free under {hold_l}%", f"stalls {out['full10']:.0f}%{own_full} · {ml['free_pct']}% free",
         out["full10"] >= crit and ml["free_exact"] < ml["hold_pct"],
         f"memory pressure {out['full10']:.0f}%{where} with only {free_gb} free (pause at {fmt_pct(crit)}% under {hold_l}% free)",
         f"the machine stalls {out['full10']:.0f}%{where} with only {ml['free_pct']}% free (pause at {fmt_pct(crit)}% under {hold_l}%)")
    rule("free_hold", "hold", False, f"Free memory is under {hold_l}%", f"Free memory under {hold_l}%", f"{ml['free_pct']}% free",
         ml["free_exact"] < ml["hold_pct"], f"{free} (hold under {hold_l}%{raised})",
         f"free memory {ml['free_pct']}% is under the {hold_l}% hold line{raised}")
    own_some = f" (the queue's own {float(r.get('slice_some60') or 0):.0f}% left out)" if has_slice else ""
    rule("stall_hold", "hold", True, f"The machine stalls {fmt_pct(launch)}%+ over a minute", f"Stalls {fmt_pct(launch)}%+ over a minute",
         f"{out['some60']:.0f}%{own_some}", out["some60"] >= launch, f"memory pressure {out['some60']:.0f}%{where}",
         f"the machine stalls {out['some60']:.0f}%{where} over a minute (hold at {fmt_pct(launch)}%)")
    cores = int(r.get("cores") or 1)
    load, per_core = float(r.get("load1") or 0), float(cfg["LOAD_LAUNCH"])
    busy = load >= per_core * cores
    rule("cpu", "hold", True, f"CPU load is over {fmt_pct(per_core)} a core", f"CPU load over {fmt_pct(per_core)} a core",
         f"{load / cores:.1f} a core ({r.get('load1')} on {cores})" + (' · P0 and "now" still start' if busy else ""), busy,
         f"CPU load {r.get('load1')} on {cores} cores", f"CPU load {r.get('load1')} on {cores} cores (over {fmt_pct(per_core)} a core)")
    disk_min = float(cfg["DISK_MIN_GB"])
    rule("disk", "hold", False, f"Disk has under {fmt_gb(disk_min)} GB free", f"Disk under {fmt_gb(disk_min)} GB free",
         f"{r.get('disk_free_gb')} GB free", float(r.get("disk_free_gb") or 0) < disk_min, f"{r.get('disk_free_gb')} GB disk free",
         f"only {r.get('disk_free_gb')} GB disk free (under {fmt_gb(disk_min)} GB)")
    if r.get("pool_used") is not None:
        total = float(r.get("mem_total_exact") or r.get("mem_total_gb") or 0) or None
        used = int(r["pool_used"])
        one = int(r.get("session_high") or session_caps(cfg, total)["high"])
        line = int(r.get("pool_high") or pool_caps(cfg, total)["high"])
        line_gb = fmt_gb(round(line / GIB, 1))
        rule("pool", "hold", False, f"One more session would pass the queue's {line_gb} GB", f"One more would pass {line_gb} GB",
             f"{used / GIB:.1f} + {one / GIB:.1f} GB = {(used + one) / GIB:.1f} GB", used + one > line,
             f"queue sessions use {used / GIB:.1f} of {line / GIB:.1f} GB together; one more could pass it",
             f"one more session would pass the queue's {line_gb} GB ({used / GIB:.1f} + {one / GIB:.1f} GB)")
    return rules


def resource_level(r: dict | None, cfg: dict | None = None, rules: list | None = None) -> tuple[str, str]:
    """('ok'|'tight'|'critical', why), from the guard's rules (guard_rules, #70): critical when a pause rule fired (its
    why), tight when only hold rules did (theirs, joined). tight → start nothing (P0 and "now" go past the soft ones);
    critical → also pause queue sessions, lowest priority first. Memory is read as a share of installed RAM
    (memory_lines): free = MemAvailable, the total is MemTotal (zram swap lives inside it, so its free space is never
    counted as free). Full swap alone doesn't stop anything, but it raises both lines by half: it was full all of 7 Nov's
    morning while the guard said "ok" at 6 GB free, until the PC froze."""
    rules = rules if rules is not None else guard_rules(r, cfg)
    for x in rules:
        if x["group"] == "pause" and x["fired"]:
            return "critical", x["why"]
    why = [x["why"] for x in rules if x["group"] == "hold" and x["fired"]]
    return ("tight", "; ".join(why)) if why else ("ok", "")


def fired_rule(rules: list, group: str | None = None, soft: bool | None = None) -> dict | None:
    """The first rule of the list that fired (of a group; soft or not), else None."""
    return next((x for x in rules if x["fired"] and (group is None or x["group"] == group) and (soft is None or x["soft"] == soft)), None)


# ── memory caps: each queue session, and all of them together (#57) ───────────────────────────────

MIB = 1024 * 1024
GIB = 1024 ** 3


def _bytes(gb: float) -> int:
    return int(gb * GIB) // MIB * MIB


def systemd_size(n: int) -> str:
    """Bytes as systemd takes them, in MiB steps: 3435134976 → '3276M'."""
    return f"{int(n) // MIB}M"


def pool_caps(cfg: dict | None = None, total_gb: float | None = None) -> dict:
    """All queue sessions together (varys-queue.slice): slowed at `high`, the biggest process stopped at `max`."""
    ms = memory_settings(cfg, total_gb)
    tot = total_gb if total_gb is not None else ram_gb()
    hi, mx = _bytes(tot * ms["pool_high"] / 100), _bytes(tot * ms["pool_max"] / 100)
    return {"high": hi, "max": mx, "high_gb": round(hi / GIB, 1), "max_gb": round(mx / GIB, 1),
            "high_pct": ms["pool_high"], "max_pct": ms["pool_max"]}


def p0_factor(cfg: dict | None = None) -> float:
    """#73: how many times the usual lines P0 and "now" sessions get (SESSION_P0_MEM_X, kept to 1-3; 1 = off; a value
    that isn't a number counts as the default)."""
    cfg = cfg or config()
    try:
        f = float(cfg.get("SESSION_P0_MEM_X") or DEFAULTS["SESSION_P0_MEM_X"])
    except (TypeError, ValueError):
        f = float(DEFAULTS["SESSION_P0_MEM_X"])
    if f != f:
        f = float(DEFAULTS["SESSION_P0_MEM_X"])
    return _r1(min(3.0, max(1.0, f)))


def session_caps(cfg: dict | None = None, total_gb: float | None = None, task=None) -> dict:
    """One queue session's caps in bytes (MiB steps) and GB: slowed at `high`, its biggest process stopped at `max`,
    at most `swap` of swap. Never under the floors (1.5 / 2 GB), never over the pool's. #73: for P0 and "now" work
    (`task`, kept_back) all three are SESSION_P0_MEM_X times the usual (`factor`); high_pct / max_pct are then its
    own shares, usual_high_pct / usual_max_pct everyone else's. No task: the usual (the pool hold rule counts that)."""
    cfg = cfg or config()
    tot = total_gb if total_gb is not None else ram_gb()
    ms = memory_settings(cfg, tot)
    pool = pool_caps(cfg, tot)
    f = p0_factor(cfg) if task is not None and kept_back(task) else 1
    hi_gb, mx_gb = tot * ms["session_high"] / 100, tot * ms["session_max"] / 100
    floored = hi_gb < SESSION_FLOOR_HIGH_GB or mx_gb < SESSION_FLOOR_MAX_GB
    hi = min(_bytes(max(hi_gb, SESSION_FLOOR_HIGH_GB) * f), pool["high"])
    mx = min(_bytes(max(mx_gb, SESSION_FLOOR_MAX_GB) * f), pool["max"])
    sw = _bytes(tot * ms["session_swap"] / 100 * f)
    return {"high": hi, "max": mx, "swap": sw, "high_gb": round(hi / GIB, 1), "max_gb": round(mx / GIB, 1),
            "swap_gb": round(sw / GIB, 1), "floored": floored, "factor": f,
            "high_pct": min(_r1(ms["session_high"] * f), ms["pool_high"]), "max_pct": min(_r1(ms["session_max"] * f), ms["pool_max"]),
            "usual_high_pct": ms["session_high"], "usual_max_pct": ms["session_max"], "pool_max_gb": round(pool["max"] / GIB, 1)}


# ── #73: the CPU by priority (systemd CPUWeight, and an optional CPUQuota) ──────────────────────────

PRIO_KEYS = ("P0", "P1", "P2", "P3", "P4")
_QUOTA = re.compile(r"^\d+(\.\d+)?%$")
FRACTIONS = {0.5: "½", 0.25: "¼", 0.125: "⅛", 0.75: "¾"}


def cpu_weights(cfg: dict | None = None) -> dict | None:
    """SESSION_CPU_WEIGHTS as {P0: 400, …}: a priority it leaves out, or gives a value systemd wouldn't take (1-10000),
    keeps its default. None when the setting is empty (off: every session alike)."""
    cfg = cfg or config()
    raw = cfg.get("SESSION_CPU_WEIGHTS")
    raw = DEFAULTS["SESSION_CPU_WEIGHTS"] if raw is None else str(raw)
    if not raw.strip():
        return None
    out = {k: int(v) for k, v in kv_list(DEFAULTS["SESSION_CPU_WEIGHTS"]).items()}
    for k, v in kv_list(raw).items():
        k = k.strip().upper()
        if k in out and v.isdigit() and 1 <= int(v) <= 10000:
            out[k] = int(v)
    return out


def cpu_quotas(cfg: dict | None = None) -> dict:
    """SESSION_CPU_QUOTA as {P3: '200%', …} (a share of one core, as systemd's CPUQuota takes it); {} for none."""
    cfg = cfg or config()
    out = {}
    for k, v in kv_list(str(cfg.get("SESSION_CPU_QUOTA") or "")).items():
        k, v = k.strip().upper(), v.strip()
        if k in PRIO_KEYS and _QUOTA.match(v) and float(v[:-1]) > 0:
            out[k] = v
    return out


def cpu_word(w, usual, top) -> str:
    """A weight as the row says it, against a P2 session's: 'first' (P0's, the most), '×2', 'usual', '×½', '×¼'."""
    if w is None:
        return ""
    if w == usual:
        return "usual"
    if w >= top and w > usual:
        return "first"
    x = w / (usual or 100)
    return f"×{fmt_pct(x)}" if x > 1 else "×" + FRACTIONS.get(round(x, 3), fmt_pct(round(x, 2)))


def session_cpu(cfg: dict | None = None, task=None) -> dict:
    """#73: a queue session's CPU: {prio (the one its weight follows: "now" counts as P0; no task: P2), weight (None when
    SESSION_CPU_WEIGHTS is empty), quota ('200%' or None), usual (a P2's), word (cpu_word)}."""
    cfg = cfg or config()
    p = 2 if task is None else 0 if kept_back(task) else prio_of(task)
    ws = cpu_weights(cfg)
    w = ws.get(f"P{p}") if ws else None
    usual = ws["P2"] if ws else 100
    return {"prio": p, "weight": w, "quota": cpu_quotas(cfg).get(f"P{p}"), "usual": usual,
            "word": cpu_word(w, usual, max(ws.values()) if ws else 100)}


_CAPS_CACHE: dict = {}


def caps_state() -> dict:
    """Can this computer cap a queue session's memory? (opq_platform.cgroup_caps, read once a minute.)"""
    if _CAPS_CACHE.get("at", 0) > time.time() - 60:
        return _CAPS_CACHE["v"]
    v = plat.cgroup_caps()
    _CAPS_CACHE.update(at=time.time(), v=v)
    return v


def cgroup_cap(path: str, seen: dict | None = None) -> dict | None:
    """A session's cap from its cgroup: {unit, high_gb, max_gb, swap_gb, used_gb, current_gb, slowed, stalled, kills};
    None when it has none (no memory.high and no memory.max). #70: slowed means its slow line is holding it back now:
    its memory.events "high" count went up since the last tick (`seen`: the tick's {high, rose} for it, note_throttle).
    A scope no tick has seen yet counts as slowed when that count is above 0 and it is at 90% of its line or more.
    stalled is its own stall share (memory.pressure full, 10 s), what being held back costs it."""
    if not path:
        return None
    c = plat.read_cgroup(path)
    if not c or (c.get("high") is None and c.get("max") is None):
        return None
    hi, mx = c.get("high"), c.get("max")
    cur = c["current"]
    ev = c.get("events") or {}
    high_n = int(ev.get("high", 0))
    if seen:
        slowed = bool(seen.get("rose")) or high_n > int(seen.get("high") or 0)
    else:
        slowed = bool(hi) and high_n > 0 and cur >= 0.9 * hi
    full = ((c.get("pressure") or {}).get("full") or {}).get("avg10")
    return {"unit": path.rstrip("/").rsplit("/", 1)[-1], "path": path,
            "high_gb": round(hi / GIB, 1) if hi else None, "max_gb": round(mx / GIB, 1) if mx else None,
            "swap_gb": round(c["swap_max"] / GIB, 1) if c.get("swap_max") is not None else None,
            "used_gb": round(max(0, cur - (c.get("inactive_file") or 0)) / GIB, 2), "current_gb": round(cur / GIB, 2),
            "slowed": slowed, "stalled": round(float(full), 1) if full is not None else None, "high_events": high_n,
            "kills": int(ev.get("oom_kill", 0)), "cpu_weight": c.get("cpu_weight"), "cpu_quota": c.get("cpu_quota")}


def slowed_text(cap: dict | None) -> str:
    """'slowed by its cap · stalled 41%' for a session its own cap holds back; '' otherwise."""
    if not cap or not cap.get("slowed"):
        return ""
    return "slowed by its cap" + (f" · stalled {cap['stalled']:.0f}%" if cap.get("stalled") is not None else "")


THROTTLE_KEY = "cap_high"   # kv: each queue scope's memory.events "high" count at the last tick, and whether it rose


def note_throttle(con, counts: dict) -> dict:
    """The tick's record of how often each queue session's slow line held it back (#70): {unit: {high, rose}}, rose when
    the count went up since the last tick (or, first seen, is above 0). Scopes gone since drop out. Returns it."""
    before = throttle_seen(con)
    now_ = {u: {"high": int(n), "rose": int(n) > int((before.get(u) or {}).get("high", 0))} for u, n in counts.items()}
    kv_set(con, THROTTLE_KEY, json.dumps(now_, sort_keys=True))
    return now_


def throttle_seen(con) -> dict:
    """What the last tick saw (note_throttle): {unit: {high, rose}}; {} before the first."""
    try:
        v = json.loads(kv_get(con, THROTTLE_KEY) or "{}")
        return v if isinstance(v, dict) else {}
    except (TypeError, ValueError):
        return {}


def pane_cgroup(name: str) -> str:
    pane = open_sessions().get(name)
    return plat.cgroup_of(pane) if pane else ""


def queue_scopes() -> list[dict]:
    """Each queue session (p<id>-…, q<id>-…) with its scope and the caps on it now: {name, unit, path, high, max, swap}
    (bytes, None for none), what it uses (current, bytes) and its CPU (#73: cpu_weight, cpu_quota as % of a core; None
    for none). unit is None when the session's cgroup isn't a scope (no systemd here)."""
    out = []
    for name, pane in sorted(open_sessions().items()):
        if session_role(name) not in ("worker", "planner"):
            continue
        path = plat.cgroup_of(pane)
        unit = path.rsplit("/", 1)[-1] if path.endswith(".scope") else None
        c = plat.read_cgroup(path) if unit else {}
        out.append({"name": name, "unit": unit, "path": path, "high": c.get("high"), "max": c.get("max"), "swap": c.get("swap_max"),
                    "current": c.get("current"), "cpu_weight": c.get("cpu_weight"), "cpu_quota": c.get("cpu_quota")})
    return out


# ── #73: each queue session's limits follow its task's priority ───────────────────────────────────

STEP_DOWN = 1.1   # a lower stop line is never set under what the session uses now plus 10%: a demotion never stops a process


def task_of_session(con, name: str):
    """The task a queue session runs (tasks.session), the live one first; None when there is none."""
    if con is None or not name:
        return None
    return con.execute("SELECT * FROM tasks WHERE session=? ORDER BY (status IN ('running','planning')) DESC, updated_at DESC "
                       "LIMIT 1", (name,)).fetchone()


def prio_text(t) -> str:
    """'P0', 'P2 now' (started on the operator's "now"), or 'no task'."""
    if t is None:
        return "no task"
    return f"P{prio_of(t)}" + (" now" if prio_of(t) != 0 and kept_back(t) else "")


def scope_plan(cfg: dict, sc: dict, task, total: float | None = None, cs: dict | None = None) -> dict:
    """What one queue scope should be set to now: {props (systemctl set-property values: the three memory lines, and with
    the cpu controller its CPUWeight and any CPUQuota), changed (anything differs from what it has), held (the stop line
    it keeps for now, or None), want (session_caps), cpu (session_cpu)}. A lower slow line and swap apply at once; a
    lower stop line steps down only as far as its use allows (STEP_DOWN), so lowering a priority never stops a process."""
    cs = cs or caps_state()
    want = session_caps(cfg, total, task)
    hi, mx, sw = want["high"], want["max"], want["swap"]
    held, use, cur_max = None, sc.get("current"), sc.get("max")
    if use and (cur_max is None or mx < cur_max):
        floor = -(-int(use * STEP_DOWN) // MIB) * MIB
        if floor > mx:
            mx = held = floor if cur_max is None else min(cur_max, floor)
    props = [f"MemoryHigh={systemd_size(hi)}", f"MemoryMax={systemd_size(mx)}", f"MemorySwapMax={systemd_size(sw)}"]
    changed = (sc.get("high"), sc.get("max"), sc.get("swap")) != (hi, mx, sw)
    cpu = session_cpu(cfg, task)
    if cs.get("cpu"):
        w, cw = cpu["weight"], sc.get("cpu_weight")
        if w is not None:
            props.append(f"CPUWeight={w}")
            changed = changed or cw != w
        elif cw is not None and cw != 100:  # weights turned off: back to the kernel's own, every session alike
            props.append("CPUWeight=100")
            changed = True
        q, cq = cpu["quota"], sc.get("cpu_quota")
        if q:
            props.append(f"CPUQuota={q}")
            changed = changed or cq is None or abs(float(cq) - float(q[:-1])) > 0.5
        elif cq is not None:
            props.append("CPUQuota=")
            changed = True
    return {"props": props, "changed": changed, "held": held, "want": want, "cpu": cpu}


def run_limits(cmd: list[str]) -> subprocess.CompletedProcess:
    """One systemctl call for the limits (q priority's, at once); the tick passes its own (q-dispatch's rc)."""
    return sh(cmd, timeout=30)


def apply_limits(con, cfg: dict | None = None, only: str | None = None, run=None) -> list[str]:
    """#73: each queue scope (or `only` that session's) set to its task's limits where they differ (scope_plan); one
    line each for the log. Nothing where sessions can't be capped."""
    cs = caps_state()
    if not cs["available"]:
        return []
    cfg = cfg or config()
    run = run or run_limits
    total, lines = ram_gb(), []
    for sc in queue_scopes():
        if not sc.get("unit") or (only and sc["name"] != only):
            continue
        t = task_of_session(con, sc["name"])
        plan = scope_plan(cfg, sc, t, total, cs)
        if not plan["changed"]:
            continue
        r = run(["systemctl", "--user", "set-property", "--runtime", sc["unit"], *plan["props"]])
        held = ""
        if plan["held"]:
            held = (f"; its stop line steps down to {fmt_gb(plan['want']['max_gb'])} GB as its use allows "
                    f"({sc['current'] / GIB:.1f} GB in use, so {plan['held'] / GIB:.1f} GB for now)")
        lines.append(f"limits: {sc['name']} ({sc['unit']}) {prio_text(t)} → " + " ".join(plan["props"]) + held
                     + ("" if r.returncode == 0 else f" failed: {(r.stderr or r.stdout).strip()[-200:]}"))
    return lines


def session_limits(cfg: dict, task, cap: dict | None = None, total: float | None = None, cs: dict | None = None,
                   queue_weights: list | None = None) -> dict:
    """#73: what one queue session's row says (the dashboard's memory cell, option A, and q health): {prio, now, factor,
    weight (what it has: its cgroup's, else what the next tick sets), next_tick (it has none yet), quota, share (its
    weight over the queue's running ones, %), parts ([label, value] pairs: memory ×1.5, CPU first), chip ('memory ×1.5 ·
    CPU first', 'CPU ×2', 'usual'), text (the hover: the exact lines and the live CPU share)}."""
    cs = cs or caps_state()
    want = session_caps(cfg, total, task)
    cpu = session_cpu(cfg, task)
    on = bool(cs.get("cpu")) and cpu["weight"] is not None
    have = (cap or {}).get("cpu_weight")
    w = (have if have is not None else cpu["weight"]) if on else None
    parts = []
    if want["factor"] > 1:
        parts.append(["memory", f"×{fmt_pct(want['factor'])}"])
    if on and cpu["word"] != "usual":
        parts.append(["CPU", cpu["word"]])
    if cs.get("cpu") and cpu["quota"]:
        parts.append(["CPU at most", cpu["quota"]])
    p = prio_of(task) if task is not None else None
    now_ = task is not None and kept_back(task) and p != 0
    who = "Queue work" if task is None else f"P{p} work" + (' started "now"' if now_ else "")
    usual = f", {fmt_pct(want['factor'])}× the usual {fmt_pct(want['usual_high_pct'])}%" if want["factor"] > 1 else ""
    text = (f"{who}: slowed at {fmt_gb(want['high_gb'])} GB ({fmt_pct(want['high_pct'])}% of RAM{usual}), its biggest process "
            f"stopped at {fmt_gb(want['max_gb'])} GB, swap at most {fmt_gb(want['swap_gb'])} GB.")
    ws = [x for x in (queue_weights or []) if x]
    share = round(100 * w / sum(ws)) if on and w and len(ws) > 1 else None
    if not cs.get("cpu"):
        text += f" CPU: not limited here ({cs.get('cpu_why') or 'no cpu controller'})."
    elif not on:
        text += " CPU: shared alike (SESSION_CPU_WEIGHTS is empty)."
    else:
        text += f" CPU weight {w}" + (" (the usual)" if w == cpu["usual"] else f" (usual {cpu['usual']})") + ": "
        text += (f"when the CPU is busy it gets {share}% of what the queue gets." if share is not None
                 else "the only queue session now, so the queue's CPU is all its own.")
        if have is None:
            text += " The next tick sets it."
    if cs.get("cpu") and cpu["quota"]:
        text += f" At most {cpu['quota']} of one core, even when the CPU is idle."
    if cap and cap.get("high_gb") and (abs(cap["high_gb"] - want["high_gb"]) > 0.1 or abs((cap.get("max_gb") or 0) - want["max_gb"]) > 0.1):
        text += (f" Now {fmt_gb(cap['high_gb'])} / {fmt_gb(cap.get('max_gb') or 0)} GB: the next tick sets these"
                 + (" (its stop line steps down only as its use allows)." if (cap.get("max_gb") or 0) > want["max_gb"] else "."))
    text += f" All queue sessions together still stop at {fmt_gb(want['pool_max_gb'])} GB."
    return {"prio": p, "now": now_, "factor": want["factor"], "weight": w, "next_tick": on and have is None, "quota": cpu["quota"],
            "share": share, "parts": parts, "chip": " · ".join(f"{a} {b}" for a, b in parts) or "usual", "text": text}


def attach_limits(con, cfg: dict | None, rows: list[dict], total: float | None = None) -> list[dict]:
    """Each queue row of a roster (workers and planners) gets its limits (session_limits; None where sessions can't be
    capped); the live CPU share counts the queue rows' weights. Returns the rows."""
    cfg = cfg or config()
    cs = caps_state()
    queue = [r for r in rows if r.get("role") in ("worker", "planner")]
    if not cs["available"]:
        for r in queue:
            r["limits"] = None
        return rows
    total = total if total is not None else ram_gb()
    tasks = {r["name"]: task_of_session(con, r["name"]) for r in queue}
    weights = []
    if cs.get("cpu"):
        for r in queue:
            have = (r.get("cap") or {}).get("cpu_weight")
            weights.append(have if have is not None else session_cpu(cfg, tasks[r["name"]])["weight"])
    for r in queue:
        r["limits"] = session_limits(cfg, tasks[r["name"]], r.get("cap"), total, cs, weights)
    return rows


def limits_running_text(rows: list[dict]) -> str:
    """q health's line of what each running queue session has: 'running: q81 P0 ×1.5 CPU 400 · p84 P1 CPU 200 …'."""
    out = []
    for r in sorted((r for r in rows if r.get("limits")), key=lambda r: (r["limits"]["prio"] if r["limits"]["prio"] is not None else 9, r["name"])):
        L = r["limits"]
        bits = [r["name"].split("-", 1)[0], "no task" if L["prio"] is None else f"P{L['prio']}" + (" now" if L["now"] else "")]
        if L["factor"] > 1:
            bits.append(f"×{fmt_pct(L['factor'])}")
        if L["weight"]:
            bits.append(f"CPU {L['weight']}" + (" (next tick)" if L["next_tick"] else ""))
        if L["quota"]:
            bits.append(f"at most {L['quota']}")
        out.append(" ".join(bits))
    return "running: " + (" · ".join(out) if out else "no queue session")


def p0_lines_text(cfg: dict, total: float | None = None) -> str:
    """'P0 and "now": ×1.5 → slowed at 36% (11.2 GB), stopped at 48% (14.9 GB), swap 4.7 GB' (q health; Settings' hint)."""
    c = session_caps(cfg, total, {"prio": 0})
    if c["factor"] <= 1:
        return 'P0 and "now": the usual lines (SESSION_P0_MEM_X=1)'
    return (f'P0 and "now": ×{fmt_pct(c["factor"])} → slowed at {fmt_pct(c["high_pct"])}% ({fmt_gb(c["high_gb"])} GB), stopped at '
            f'{fmt_pct(c["max_pct"])}% ({fmt_gb(c["max_gb"])} GB), swap {fmt_gb(c["swap_gb"])} GB')


def cpu_lines_text(cfg: dict) -> str:
    """'CPU weight: P0/now 400 · P1 200 · P2 100 · P3 50 · P4 25 · no CPU quota' (q health), or why there's none."""
    ws, qs = cpu_weights(cfg), cpu_quotas(cfg)
    weights = ("CPU weight: " + " · ".join(f"{'P0/now' if k == 'P0' else k} {v}" for k, v in ws.items())) if ws else \
        "CPU weight: off (every session shares the CPU alike)"
    return weights + " · " + ("CPU quota " + ", ".join(f"{k} {v}" for k, v in qs.items()) if qs else "no CPU quota")


def pool_state(cfg: dict | None = None) -> dict:
    """The queue's slice now: {high, max (bytes or None), used (bytes, less cache it can drop), used_gb}."""
    c = _queue_slice()
    used = max(0, c.get("current", 0) - (c.get("inactive_file") or 0)) if c else 0
    return {"high": c.get("high") if c else None, "max": c.get("max") if c else None, "used": used, "used_gb": round(used / GIB, 2)}


def session_mem_gb(name: str) -> float:
    """What pausing a session would give back: its cgroup's memory when it has one of its own, else its processes' RSS."""
    path = pane_cgroup(name)
    if path and "/vyq-" in path:
        c = plat.read_cgroup(path)
        if c:
            return round(c["current"] / GIB, 2)
    pane = open_sessions().get(name)
    return rss_gb(pane) if pane else 0.0


def _num_in(v, lo, hi) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if lo <= f <= hi else None


def validate_memory(change: dict, cfg: dict | None = None) -> dict:
    """{field: why} for each part of a memory change the editor (and q memory) refuse; {} when it's fine. The relations
    are checked on the settings as they'd be after the change."""
    cfg = cfg or config()
    cur = memory_settings(cfg)
    errs = {}
    new = dict(cur)
    for k in MEM_KEYS:
        if k not in change or change[k] is None:
            continue
        top = 60 if k in ("hold", "pause") else 100
        v = _num_in(change[k], 1, top)
        if v is None:
            errs[k] = f"a number from 1 to {top}" + (" (raised by half when swap is full)" if top == 60 else "")
        else:
            new[k] = _r1(v)
    if "hold" not in errs and "pause" not in errs and new["pause"] >= new["hold"]:
        errs["pause"] = f'"Pause a session" has to be under "hold new sessions" ({fmt_pct(new["hold"])}%)'
    if "session_high" not in errs and "session_max" not in errs and new["session_max"] <= new["session_high"]:
        errs["session_max"] = f'Each session: "stop its biggest process" has to be above "slow it down" ({fmt_pct(new["session_high"])}%)'
    if "pool_high" not in errs and "pool_max" not in errs and new["pool_max"] <= new["pool_high"]:
        errs["pool_max"] = f'All queue sessions: "stop the biggest process" has to be above "slow them down" ({fmt_pct(new["pool_high"])}%)'
    if "session_max" not in errs and "pool_max" not in errs and new["session_max"] > new["pool_max"]:
        errs["session_max"] = (f'Each session: "stop its biggest process" can\'t be above all queue sessions\' '
                               f'({fmt_pct(new["pool_max"])}%)')
    return errs


def set_memory(con, change: dict, who: str | None = None) -> list[str]:
    """Write a checked memory change, one audit line per setting that moved; an older GB line a new % replaces is
    commented out. Returns the lines. ValueError if refused."""
    cfg = config()
    errs = validate_memory(change, cfg)
    if errs:
        raise ValueError("; ".join(dict.fromkeys(errs.values())))
    cur = memory_settings(cfg)
    lines = []
    for k, key in MEM_KEYS.items():
        if k not in change or change[k] is None or _r1(float(change[k])) == cur[k]:
            continue
        v = _r1(float(change[k]))
        set_config(key, str(v))
        old = OLD_GB_KEYS.get(key)
        if old and old in _read_kv(CONFIG_FILE):
            comment_config(old, f"replaced by {key}")
        text = f"memory · {MEM_WORDS[k]} {fmt_pct(cur[k])}% → {fmt_pct(v)}%"
        lines.append(text)
        event(con, None, "limits", text, who)
    return lines


def rss_gb(pid) -> float:
    """Resident memory of a process and everything under it."""
    total = sum(plat.rss_kb(p) for p in descendants(str(pid)))
    return round(total / 1048576, 2)


# ── who's running ─────────────────────────────────────────────────────────────────────────────

PUBLISHER = "varys-publish"                      # the publisher's tmux session (pages for other accounts' sessions)
BACKOFFICE = "varys-back"                        # the back office's tmux session (#62: routine queue work, out of sight)
BACKOFFICE_DIR = DATA_DIR / "backoffice"


def session_role(name: str) -> str:
    if name == GODFATHER:
        return "godfather"
    if name == PUBLISHER:
        return "publisher"
    if name == BACKOFFICE:
        return "backoffice"
    if name == "slack-watch":
        return "slack-watch"
    if name == "rc-launcher":
        return "launcher"
    if re.match(r"^q\d+-", name):
        return "worker"
    if re.match(r"^p\d+-", name):
        return "planner"
    return "yours"


def roster(con=None) -> list[dict]:
    """Every background session on the machine with its Claude session, account, state and memory, and its memory cap from
    its cgroup (#57: {unit, high_gb, max_gb, used_gb, slowed, stalled, kills}, or None). With the queue (`con`), slowed
    follows what the last tick saw (#70, note_throttle)."""
    seen = throttle_seen(con) if con is not None else {}
    by_pid = {}
    for a in accounts():
        for s in live_sessions(a["dir"]):
            by_pid[str(s.get("pid"))] = {**s, "account": a["name"]}
    out = []
    caps = caps_state()["available"]
    for name, pane in sorted(open_sessions().items()):
        pids = descendants(pane)
        s = next((by_pid[p] for p in pids if p in by_pid), None)
        state = (s or {}).get("status") or ("starting" if s is None else "?")
        changed = ((s or {}).get("statusUpdatedAt") or 0) / 1000
        out.append({"name": name, "role": session_role(name), "account": (s or {}).get("account"),
                    "state": state, "since": changed or None, "mem_gb": rss_gb(pane),
                    "claude": s is not None, "cap": _cap_of(pane, seen) if caps else None})  # its memory cap (#57), None for none
    return out


def _cap_of(pane, seen: dict) -> dict | None:
    path = plat.cgroup_of(pane)
    return cgroup_cap(path, seen.get(path.rstrip("/").rsplit("/", 1)[-1]) if path else None)


# ── the memory guard's order and view (#70) ──────────────────────────────────────────────────────

LIVE_STATUSES = ("running", "planning")


def live_tasks(con) -> list:
    """The queue's tasks with a session open now (planners and workers), newest start first."""
    up = open_sessions()
    return [t for t in con.execute(f"SELECT * FROM tasks WHERE status IN {LIVE_STATUSES} ORDER BY started_at DESC").fetchall()
            if t["session"] in up]


def park_task(con, t, why: str):
    """#430: stop a queue session now, keeping its transcript, so it resumes (same account) when the hold ends: what q-dispatch's
    pause does, without a tick (a sign-in again parks first, then opens Claude). Not rc-close: that would release the bead claim."""
    sessions.keys(t["session"], "Escape")
    time.sleep(2)
    sessions.close(t["session"])
    status = "inbox" if t["status"] == "planning" else "ready"
    update(con, t["id"], status=status, hold=why, nudged_at=None, carry_on=1,
           resume_prompt=f"You were parked ({why}) and are now resumed. Check where you were (git status, your last steps; "
                         "anything you had running in the background was stopped), carry on, and finish as your brief says.")
    event(con, t["id"], "paused", why, "dispatcher")


def kept_back(t) -> bool:
    """P0 work and work started on the operator's "now": paused for memory only when nothing lower runs, and never by the
    stall rule."""
    return prio_of(t) == 0 or bool(_get(t, "started_now")) or bool(_get(t, "now_flag"))


def first_start(t) -> float:
    """When this run of the task first started: a resume doesn't make it newer (#70)."""
    return float(_get(t, "run_started_at") or _get(t, "started_at") or 0)


def pause_order(tasks) -> list:
    """Who the memory guard pauses first: work that isn't P0 or "now" before work that is; then the lowest priority
    (P4 first); then the newest by its first start (the least work to redo)."""
    return sorted(tasks, key=lambda t: (kept_back(t), -prio_of(t), -first_start(t)))


def task_tag(t) -> str:
    """'#68 P0 "now"', '#67 P2': a task as the guard's texts name it."""
    return f"#{t['id']} P{prio_of(t)}" + (' "now"' if _get(t, "started_now") or _get(t, "now_flag") else "")


def guard_view(con, cfg: dict | None = None, res: dict | None = None, sessions: list | None = None) -> dict:
    """The memory guard as the dashboard's Machine panel and q health show it (#70): {level, why, rules (guard_rules),
    fired (the rules that fired), pressure (the machine's stalls, the queue's own and the rest), slowed (queue sessions
    their own cap holds back, with their task), order (the pause order of what runs now)}."""
    cfg = cfg or config()
    res = res if res is not None else resources()
    rules = guard_rules(res, cfg)
    level, why = resource_level(res, cfg, rules)
    out = outside_pressure(res)
    by_session = {t["session"]: t for t in con.execute("SELECT * FROM tasks WHERE session IS NOT NULL")}
    sessions = sessions if sessions is not None else roster(con)
    slowed = []
    for x in sessions:
        cap = x.get("cap")
        if x.get("role") in ("worker", "planner") and cap and cap.get("slowed"):
            t = by_session.get(x["name"])
            slowed.append({"name": x["name"], "task": t["id"] if t else None, "prio": prio_of(t) if t else None,
                           "now": bool(t and (_get(t, "started_now") or _get(t, "now_flag"))), "cap_gb": cap.get("high_gb"),
                           "stalled": cap.get("stalled"), "text": slowed_text(cap)})
    order = [{"id": t["id"], "prio": prio_of(t), "now": bool(_get(t, "started_now") or _get(t, "now_flag")),
              "session": t["session"], "kept": kept_back(t), "tag": task_tag(t)} for t in pause_order(live_tasks(con))]
    return {"level": level, "why": why, "rules": rules, "fired": [x["key"] for x in rules if x["fired"]],
            "pressure": {"full10": res.get("psi_full10"), "some60": res.get("psi_some60"),
                         "slice_full10": res.get("slice_full10"), "slice_some60": res.get("slice_some60"),
                         "out_full10": out["full10"], "out_some60": out["some60"], "has_slice": res.get("slice_full10") is not None},
            "slowed": slowed, "order": order}


def godfather_context() -> dict | None:
    """Varys's context fill, from the copy of its status-line input its settings save."""
    try:
        d = json.loads((STATE_DIR / "godfather-statusline.json").read_text())
        cw = d.get("context_window") or {}
        cu = cw.get("current_usage") or {}
        used = sum(int(cu.get(k) or 0) for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"))
        size = int(cw.get("context_window_size") or 0)
        at = (STATE_DIR / "godfather-statusline.json").stat().st_mtime
        return {"used": used, "size": size, "pct": round(100 * used / size) if size else None, "at": at}
    except (OSError, ValueError, TypeError):
        return None


# ── presence ──────────────────────────────────────────────────────────────────────────────────

def screen_locked() -> bool | None:
    """True/False from logind's LockedHint for the graphical session (Linux); None when unknown."""
    return plat.screen_locked(os.environ.get("USER", HOME.name))


_HISTORY: dict = {}
HISTORY_TAIL = 256_000


def _history_last(path: str, st) -> float:
    """The time of the newest prompt in one account's history.jsonl that the operator typed (#62): the queue's own lines
    ("[queue] …" into Varys or the back office, a task's "[Queue task …]" brief) and anything typed in the back
    office's folder land in the same file, and would keep an operator who walked away "present". A file whose lines
    carry no times: its own time, as before."""
    with open(path, "rb") as f:
        f.seek(max(0, st.st_size - HISTORY_TAIL))
        raw = f.read().decode("utf-8", "replace").splitlines()
    timed = False
    for line in reversed(raw):
        try:
            d = json.loads(line)
        except ValueError:
            continue
        ts = d.get("timestamp") if isinstance(d, dict) else None
        if not isinstance(ts, (int, float)):
            continue
        timed = True
        if str(d.get("display") or "").lstrip()[:6].lower() == "[queue" or str(d.get("project") or "").startswith(str(BACKOFFICE_DIR)):
            continue
        return ts / 1000
    return 0.0 if timed else st.st_mtime


def last_prompt_at() -> float:
    """When the operator last typed a prompt into any Claude session, on any account (not the queue's own lines)."""
    t = 0.0
    for a in accounts():
        p = os.path.join(a["dir"], "history.jsonl")
        try:
            st = os.stat(p)
            key = (st.st_size, st.st_mtime)
            hit = _HISTORY.get(p)
            if not hit or hit[0] != key:
                hit = _HISTORY[p] = (key, _history_last(p, st))
            t = max(t, hit[1])
        except OSError:
            pass
    return t


APP_KEY = "operator_app_at"   # when the operator last did something in the app: a message, an answer, a button


def app_used(con, via: str = "app"):
    """#43: a message or a tap in the app (this computer's or the phone's) is the operator being there, as much as a prompt
    typed in a terminal; also when the message only waits in the outbox. Written at most every 20 s."""
    if now() - app_at(con)[0] > 20:
        kv_set(con, APP_KEY, f"{now():.0f} {via}")


def app_at(con=None) -> tuple[float, str]:
    at, _, via = str(kv_get(con or db(), APP_KEY) or "0").partition(" ")
    try:
        return float(at), via or "app"
    except ValueError:
        return 0.0, "app"


def here(con=None, mins: float = 15) -> tuple[bool, str]:
    """Can the operator answer now, at the desk or on the phone? (yes, why). Only for how something is worded and where it is
    shown: it never decides whether a step is allowed."""
    at, via = app_at(con)
    if now() - at < mins * 60:
        return True, "used the phone app just now" if via == "phone" else "used the app just now"
    state, why = presence()
    return state == "present", why


def presence() -> tuple[str, str]:
    """('away'|'present', why), at this computer. `q away` / `q back` override until they expire."""
    try:
        o = json.loads((STATE_DIR / "presence.json").read_text())
        if o.get("until", 0) > now():
            return o["state"], f"set by `q {'away' if o['state'] == 'away' else 'back'}`"
    except (OSError, ValueError, KeyError):
        pass
    locked = screen_locked()
    if locked:
        return "away", "screen locked"
    hid = plat.idle_seconds()  # macOS: no lock signal, but keyboard and mouse idle time
    if hid is not None and hid / 60 > float(config()["AWAY_AFTER_MIN"]):
        return "away", f"no keyboard or mouse for {int(hid / 60)} min"
    try:
        used = app_at()[0]
    except sqlite3.Error:
        used = 0.0
    last = max(last_prompt_at(), used)
    if not last:
        return "away", "no prompt typed yet"  # a fresh install: no history on any account
    idle_min = (now() - last) / 60
    if idle_min > float(config()["AWAY_AFTER_MIN"]):
        return "away", f"no prompt typed for {int(idle_min)} min"
    return "present", "screen unlocked, typed recently" if locked is False else "typed recently"


# ── telling the operator ──────────────────────────────────────────────────────────────────────

def tell_operator(text: str) -> str:
    """Tell the operator: a notification on their phone first (#197, opq_push), else a DM through their own Slack
    bot (remote-sessions' slack-watch.py tell-owner). Returns where it went ("phone", "slack"), or "" when neither took it."""
    try:
        import opq_push
        if opq_push.notify(db(), "tell", config().get("DISPLAY_NAME") or "Varys", text, "/m#chat", "tell") > 0:  # the chat (#215)
            return "phone"
    except Exception:  # noqa: BLE001  (no phone, or the push service is down: Slack next)
        pass
    rs = rs_config()
    script = rs_scripts() / "slack-watch.py"
    if not rs.get("SLACK_TOKEN_FILE") or not script.exists():
        return ""
    try:
        r = subprocess.run([sys.executable or "python3", str(script), "tell-owner", "--text", text],
                           capture_output=True, text=True, timeout=30)
        return "slack" if r.returncode == 0 else ""
    except (OSError, subprocess.TimeoutExpired):
        return ""


def sh(cmd: list[str], env: dict | None = None, timeout: int = 120) -> subprocess.CompletedProcess:
    """Run a command; an env value of None removes that variable."""
    full = {**os.environ, **(env or {})}
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                          env={k: v for k, v in full.items() if v is not None})


def quote(s: str) -> str:
    return shlex.quote(s)


# ── Varys's snapshot ──────────────────────────────────────────────────────────────────────

def _first_line(s, n=110) -> str:
    s = (s or "").strip().replace("\n", " ")
    return s if len(s) <= n else s[: n - 1] + "…"


def snapshot(con) -> str:
    """Everything Varys needs to pick up where it was: injected on every start, resume and
    compaction (its SessionStart hook), and printed by `q snapshot`. Built from the queue, never from
    memory, so it is right even when Varys has forgotten everything."""
    cfg = config()
    state, why = presence()
    lines = [f"[queue snapshot {time.strftime('%a %d %b %H:%M')}] operator {state} ({why})"
             + ("; dispatching PAUSED" if kv_get(con, "paused") == "1" else "")]
    try:  # #196: what happened since the operator last wrote, first; never stops the snapshot
        import opq_since
        lines += opq_since.snapshot_lines(con)
    except Exception as e:  # noqa: BLE001
        lines += ["", f"SINCE THE OPERATOR LAST WROTE: couldn't be read ({type(e).__name__}: {str(e)[:80]}); try q status"]
    try:  # #346: the next events, time and title only
        import opq_cal
        cl = opq_cal.snapshot_line(con)
        if cl:
            lines.append(cl)
    except Exception:  # noqa: BLE001 — never stops the snapshot
        pass
    lines.append("")
    acct = []
    for a in accounts():
        u = usage(a["dir"])
        pol = usage_policy(a["name"], u, cfg)
        use = f"5h {u['five_hour']:.0f}% week {u['seven_day']:.0f}%" if u.get("ok") else "usage unknown"
        acct.append(f"{a['name']} {use}" + ("" if pol["launch"] else f" — {pol['why']}"))
    level, lwhy = resource_level(resources(), cfg)
    lines.append("accounts: " + " · ".join(acct) + f" · machine {level}" + (f" ({lwhy})" if lwhy else ""))
    oh = off_hours(cfg)
    lines.append(f"Off-hours {off_text(oh)}: {oh['state']}"
                 + " (approved and answered work waits in Up next and starts by itself only then: the operator's order first, "
                 "then by priority P0→P4; plans any time; work the machine paused carries on any time)")

    def rows(sql, *args):
        return con.execute(sql, args).fetchall()

    plans = rows("SELECT * FROM tasks WHERE status='plan_ready' ORDER BY updated_at")
    needs = rows("SELECT t.* FROM tasks t WHERE t.status='parked' ORDER BY t.updated_at")
    plans.sort(key=prio_of); needs.sort(key=prio_of)  # the most important first
    if plans or needs:
        lines.append("\nWAITING ON THE OPERATOR")
        for t in plans:
            lines.append(f"  #{t['id']} P{prio_of(t)} plan ready — {_first_line(t['title'], 70)} :: {_first_line(t['plan_summary'], 140)}")
        for t in needs:
            has = con.execute("SELECT COUNT(*) FROM needs WHERE task_id=? AND status='open'", (t["id"],)).fetchone()[0]
            kind = f"{has} step(s) to approve" if has else "question"
            lines.append(f"  #{t['id']} P{prio_of(t)} {kind} — {_first_line(t['title'], 70)} :: {_first_line(t['park_reason'], 140)}")
    live = rows("SELECT * FROM tasks WHERE status IN ('running','planning') ORDER BY started_at")
    if live:
        lines.append("\nIN FLIGHT")
        for t in live:
            what = "planning" if t["status"] == "planning" else "working"
            prog = f" · last: {_first_line(t['progress'], 120)} ({ago(t['progress_at'])} ago)" if t["progress"] else ""
            lines.append(f"  #{t['id']} P{prio_of(t)} {what} as {t['session']} on {t['session_account']}, {ago(t['started_at'])} — "
                         f"{_first_line(t['title'], 60)}{prog}")
    queued = rows("SELECT * FROM tasks WHERE status IN ('ready','inbox')")
    if queued:
        import opq_pickup  # #137: the dispatcher's own line, a follower under the task it waits for; held and yours after it
        place = {r["id"]: r for r in opq_pickup.line(con, cfg)}
        queued.sort(key=lambda t: (place[t["id"]]["place"] if t["id"] in place else 10 ** 6, run_key(t), t["id"]))
        ranks = priority_ranks(con)
        lines.append("\nQUEUED (pick-up order)")
        for t in queued:
            label = line_label(t, ranks.get(t["id"]))
            after = (place.get(t["id"]) or {}).get("after") or []
            if after:
                stage = ("waiting for a planner" if t["status"] == "inbox" else "up next") + " · after " + " and ".join(
                    f"#{p['id']}" for p in after) + " (starts once it stops)"
            elif t["hands"] == "mine":
                stage = "the operator's own (never auto-run)"
            elif t["held"]:
                stage = ("waiting for a planner" if t["status"] == "inbox" else "up next") + " · on hold until the operator releases it"
            elif t["status"] == "inbox":
                stage = "waiting for a planner" + ("" if label == "by priority" else f" · then {label}")
            else:
                go, why = startable(t, cfg)
                stage = ("up next (answered or approved, waits its turn)" if t["resume_prompt"] and not t["carry_on"] else "up next") \
                    + f" · {label} · " + ("starts when a slot is free" if go else why)
            hold = f" · held: {t['hold']}" if t["hold"] else ""
            lines.append(f"  #{t['id']} P{prio_of(t)} {stage}{hold} — {_first_line(t['title'], 70)}")
    dc = rows("SELECT * FROM tasks WHERE status='done_check' ORDER BY finished_at")
    if dc:  # #374: finished, not done until the operator says so
        lines.append("\nDONE? (finished, waiting for the operator's OK; only they approve: you never close one)")
        for t in dc:
            lines.append(f"  #{t['id']} {_first_line(t['title'], 70)} :: {_first_line(t['report'], 140)}"
                         + (" [back office checked]" if t["reviewed"] else ""))
    review = rows("SELECT * FROM tasks WHERE status='done' AND reviewed=0 ORDER BY finished_at")
    if review:
        lines.append("\nFINISHED, NOT YET REVIEWED")
        for t in review:
            lines.append(f"  #{t['id']} {_first_line(t['title'], 70)} :: {_first_line(t['report'], 140)}")
    msgs = front_pending(con)  # #62: the "for you" list; nothing on it is lost to a restart or a compaction
    if msgs:
        lines.append("\nFOR THE OPERATOR, NOT YET TOLD (they ride on the operator's next message as one \"Also:\" line; q front --list)")
        for m in msgs:
            lines.append(f"  {m['id']}. {'URGENT ' if m['urgent'] else ''}[{m['source']}] {_first_line(m['text'], 200)}")
    back = back_open(con)
    if back:
        lines.append("\nWITH THE BACK OFFICE (routine work varys-back does out of sight; not yours to do: q office)")
        for m in back:
            lines.append(f"  {m['id']}. {m['kind'] or 'item'}{' (handed ' + ago(m['handed_at']) + ' ago)' if m['handed_at'] else ''}: "
                         f"{_first_line(m['text'], 120)}")
    recent = rows("SELECT * FROM events WHERE at>? ORDER BY id DESC LIMIT 12", now() - 86400)
    if recent:
        lines.append("\nLAST EVENTS (newest first)")
        for e in recent:
            lines.append(f"  {time.strftime('%d %b %H:%M', time.localtime(e['at']))} #{e['task_id'] or '-'} {e['kind']}: {_first_line(e['text'], 100)}")
    try:  # what went wrong lately (q misses); never stops the snapshot
        import opq_perf
        lines += opq_perf.snapshot_lines(con, cfg)
    except Exception as e:  # noqa: BLE001
        lines.append(f"\nMISSES: couldn't be read ({type(e).__name__}: {str(e)[:80]}); try q misses")
    try:  # #69: people, projects and the operator's decisions (q kb); never stops the snapshot
        import opq_kb
        lines += opq_kb.snapshot_lines(con)
    except Exception as e:  # noqa: BLE001
        lines.append(f"\nKNOWLEDGE: couldn't be read ({type(e).__name__}: {str(e)[:80]}); try q kb")
    try:  # #125: the monitors: what is red, which drafts wait for the operator (q mon)
        import opq_monitor
        mon = opq_monitor.snapshot_lines(con)
        if mon:
            lines.append("")
            lines += mon
    except Exception as e:  # noqa: BLE001
        lines.append(f"\nMONITORS: couldn't be read ({type(e).__name__}: {str(e)[:80]}); try q mon ls")
    try:  # what was promised, both ways (q commit); never stops the snapshot
        import opq_commit
        lines += opq_commit.snapshot_lines(con)
    except Exception as e:  # noqa: BLE001
        lines.append(f"\nCOMMITMENTS: couldn't be read ({type(e).__name__}: {str(e)[:80]}); try q commit")
    try:  # #276: the running lists Varys keeps (q list), at most 40 lines; never stops the snapshot
        import opq_lists
        lines += opq_lists.snapshot_lines(con)
    except Exception as e:  # noqa: BLE001
        lines.append(f"\nOPEN LISTS: couldn't be read ({type(e).__name__}: {str(e)[:80]}); try q list")
    ws = workspaces(con)
    lines.append("\nWORKSPACES (q add --workspace <name>: pick by the task's words and each one's 'what goes here'; unsure: the default, "
                 "and say which in your reply)")
    for w in ws:
        lines.append(f"  {w['name']}{' (default)' if w['is_default'] else ''} — {w['folder']} · tracker {w['tracker']} · {w['changes']}"
                     + (f" · prefers {w['account']}" if w["account"] else "") + (f" :: {_first_line(w['about'], 120)}" if w["about"] else ""))
    lines.append("\nDetail: q show <id>. Your own notes, including what you were in the middle of, are in NOTEBOOK.md (In flight); "
                 "people, projects and decisions in the knowledge base (q kb); running lists in q list.")
    return "\n".join(lines)


# ── typing into a session, and reading Varys's conversation ───────────────────────────────

def type_into(session: str, text: str, check_box: bool | None = None) -> bool:
    """Put one message into a Claude session's prompt and send it. A bracketed paste keeps newlines
    inside the one message; a lock keeps the timer's pokes and the dashboard's chat from interleaving.
    A message sent while the session is busy waits in Claude's queue and runs next.
    Varys's (#62): never into a half-typed prompt. With text in its prompt box nothing is typed and
    this returns False; the caller tries again later (the tick next time, the dashboard through its outbox)."""
    if session not in open_sessions():
        import opq_nodes  # #263: a session on another computer gets the line with that computer's next hello
        con = db()
        node = opq_nodes.for_session(con, session)
        if node and con.execute("SELECT 1 FROM tasks WHERE session=? AND node=? AND status IN ('running','planning')",
                                (session, node)).fetchone():
            opq_nodes.queue_message(con, node, session, text)
            return True
        return False
    with portable.locked(STATE_DIR / "type.lock"):
        if (session == GODFATHER if check_box is None else check_box) and prompt_box(session):
            return False
        # #453, #43: on a prompt the Enter that sends a message would answer it: it waits for the operator. Any session: a
        # nudge typed into a worker's delete prompt (23 Dec) was one Enter from choosing for them
        import opq_stuck
        if opq_stuck.waiting(session):
            return False
        opq_stuck.send_held(session)
        sessions.type(session, text, paste=True)
        time.sleep(0.8)
        if opq_stuck.waiting(session):  # one came up meanwhile: this Enter would press its marked option. The words sit in the
            opq_stuck.hold(session)     # prompt box; they are sent once the operator has answered
            return True
        sessions.keys(session, "C-m")
        time.sleep(0.3)
    return True


# #80: the operator's words never reach Claude Code as one of its own commands. It reads a typed or pasted first "/" as
# a command, even after spaces (2.1.329: " /cost" opened its usage dialog), so "/feedback or /bug, did we …" ran its
# feedback form on 10 Nov and Varys never saw it. The dashboard types such words with this tag in front; the chat
# hides it again, and Varys's instructions say what it means.
CHAT_TAG = "[chat] "


def chat_text(text: str) -> str:
    """What the dashboard types into Varys's session for the operator's words (the chat and its outbox): as written,
    except that words whose first non-space character is "/" get CHAT_TAG in front."""
    return CHAT_TAG + text.lstrip() if text.lstrip().startswith("/") else text


def untag_chat(text: str) -> str:
    """The operator's words as they wrote them: a leading CHAT_TAG taken off."""
    return text[len(CHAT_TAG):] if text.startswith(CHAT_TAG) else text


_ANSI = re.compile(r"\x1b\[[0-9;:?]*[A-Za-z]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)")
_RULE = re.compile(r"─{10,}(?: [^─]{1,80} ─+)?")  # a rule, maybe with a label in it (a session's name)
_DIM = re.compile(r"\x1b\[2m.*?(?=\x1b\[(?:0|22)?m|$)")


def prompt_box_text(screen: str) -> str | None:
    """What sits typed in a Claude session's prompt box, from its screen with its colours (sessions.read, #62):
    '' when the box is empty (the dim placeholder, 'Try "…"', doesn't count), None when no prompt box shows (a dialog,
    a session starting). The box is the last line starting with ❯ right under a rule (─────), down to the next rule."""
    raw = screen.splitlines()
    plain = [_ANSI.sub("", ln) for ln in raw]

    def rule(s: str) -> bool:  # #198: a named session (Remote Control's) carries its name in it: "──── godfather ─"
        return bool(_RULE.fullmatch(s.strip()))
    start = next((i for i in range(len(plain) - 1, 0, -1) if plain[i].lstrip().startswith("❯") and rule(plain[i - 1])), None)
    if start is None:
        return None
    out = []
    for j in range(start, len(plain)):
        if j > start and rule(plain[j]):
            break
        s = _ANSI.sub("", _DIM.sub("", raw[j])).replace(" ", " ")
        if j == start:
            s = s.lstrip()[1:]
        if s.strip():
            out.append(s.strip())
    return "\n".join(out)


def prompt_box(session: str) -> str | None:
    """The text half-typed in a session's prompt box ('' for none; None when it can't be told)."""
    screen = sessions.read(session, colours=True)
    return None if screen is None else prompt_box_text(screen)


# ── the "for you" list and the back office (#62) ──────────────────────────────────────────────
# Nothing routine is typed into Varys's chat any more. Each item is a row in messages: "front" for the
# operator (Varys adds it to its next reply as one "Also:" line, through its UserPromptSubmit hook, `q front --hook`;
# or the tick's heartbeat (#198) types one line once they've been quiet FRONT_QUIET_MIN, at most once every HEARTBEAT_MIN;
# urgent ones at the next pause), "back" for the
# back office (varys-back: Slack watch checks, reviews, scheduled asks, misses). The queue is the inbox: nothing polls.
HOOK_ONLY = ("welcome", "personalise")   # ride only on the operator's next message, never typed in on their own
URGENT_SOURCES = ("slack",)              # the operator's own Slack DM: it is them talking
FRONT_HOOK_MAX = 8                       # items one message carries; the rest wait for the next
BACK_RETRY = 1800                        # a back item not done 30 minutes after it was handed goes back on the list
BACK_TRIES = 2                           # hand-offs that came to nothing before it goes to Varys instead


def front_add(con, text: str, urgent: bool = False, task_id=None, source: str = "queue", kind: str | None = None,
              at: float | None = None, ref: str | None = None) -> int:
    """Put one item on Varys's "for you" list."""
    return con.execute("INSERT INTO messages(at, source, text, audience, urgent, task_id, kind, ref) VALUES (?,?,?,?,?,?,?,?)",
                       (now() if at is None else at, source, str(text).strip(), "front", 1 if urgent else 0,
                        int(task_id) if task_id else None, kind, ref)).lastrowid


def back_add(con, text: str, kind: str, task_id=None, ref=None, source: str = "queue", at: float | None = None) -> int | None:
    """Put one item of routine work on the back office's list. An older open one about the same thing is replaced, unless
    it was already handed to the back office (#109: it may be doing it right now): then nothing is added (None)."""
    ts = now() if at is None else at
    if task_id or ref:
        if con.execute("SELECT 1 FROM messages WHERE audience='back' AND delivered_at IS NULL AND handed_at IS NOT NULL AND kind=? "
                       "AND COALESCE(task_id,0)=? AND COALESCE(ref,'')=?", (kind, int(task_id or 0), str(ref or ""))).fetchone():
            return None
        con.execute("UPDATE messages SET delivered_at=?, via='replaced by a newer one' WHERE audience='back' AND delivered_at IS NULL "
                    "AND kind=? AND COALESCE(task_id,0)=? AND COALESCE(ref,'')=?", (ts, kind, int(task_id or 0), str(ref or "")))
    return con.execute("INSERT INTO messages(at, source, text, audience, kind, task_id, ref) VALUES (?,?,?,?,?,?,?)",
                       (ts, source, str(text).strip(), "back", kind, int(task_id) if task_id else None,
                        str(ref) if ref is not None else None)).lastrowid


FRONT_STATE = {"plan": ("plan_ready",), "question": ("parked",), "need": ("parked",)}  # what the item is about, while it lasts


def front_pending(con) -> list:
    """The "for you" items Varys hasn't had yet: urgent first, then oldest first. An older row with no
    audience (before #62) is Varys's. One whose task has moved on meanwhile (its plan approved on the dashboard,
    its question answered) is closed, not said."""
    rows = con.execute("SELECT m.*, t.status AS task_status FROM messages m LEFT JOIN tasks t ON t.id=m.task_id "
                       "WHERE m.delivered_at IS NULL AND COALESCE(m.audience,'front')='front' ORDER BY m.urgent DESC, m.id").fetchall()
    out = []
    for m in rows:
        if m["kind"] == "climb":  # #38: steps due today: ticked, moved or yesterday's by now
            import opq_climb
            text = opq_climb.still_due(con, m["ref"])
            if not text:
                con.execute("UPDATE messages SET delivered_at=?, via='not said: nothing of it is due any more' WHERE id=?", (now(), m["id"]))
                continue
            if text != m["text"]:
                con.execute("UPDATE messages SET text=? WHERE id=?", (text, m["id"]))
                m = {**dict(m), "text": text}
        if m["kind"] == "kb-ask":  # two facts that disagree: worded now, and dropped once settled
            import opq_replace
            text = opq_replace.question(con, m["ref"])
            if not text:
                con.execute("UPDATE messages SET delivered_at=?, via='not said: settled already' WHERE id=?", (now(), m["id"]))
                continue
            m = {**dict(m), "text": text}
        if m["kind"] == "retro":  # a fix from a look back: dropped once it is answered
            import opq_retro
            if not opq_retro.line(con, m["ref"]):
                con.execute("UPDATE messages SET delivered_at=?, via='not said: answered already' WHERE id=?", (now(), m["id"]))
                continue
        want = FRONT_STATE.get(m["kind"] or "")
        if want and m["task_id"] and m["task_status"] not in want:
            con.execute("UPDATE messages SET delivered_at=?, via=? WHERE id=?", (now(), f"not said: #{m['task_id']} moved on", m["id"]))
            continue
        out.append(m)
    return out


def back_open(con, handed: bool | None = None) -> list:
    """The back office's items not done yet (handed: only those given to it; False: only those waiting)."""
    q = "SELECT * FROM messages WHERE delivered_at IS NULL AND audience='back'"
    if handed is not None:
        q += " AND handed_at IS " + ("NOT NULL" if handed else "NULL")
    return con.execute(q + " ORDER BY id").fetchall()


def mark_delivered(con, ids, via: str, at: float | None = None):
    for i in ids:
        con.execute("UPDATE messages SET delivered_at=?, via=? WHERE id=?", (now() if at is None else at, via, i))
    welcome_seen(con, ids)


def welcome_seen(con, ids):
    """#132: a welcome-back that reached the operator (the hook, or typed in) told them what finished, so the tasks it
    covered (its ref, "seen:<id> <id>…") count as seen and the next welcome says only what is newer. A task seen since
    is left alone; one that finished after the welcome was written isn't in it."""
    qs = ",".join("?" * len(ids))
    if not qs:
        return 0
    named = []
    for m in con.execute(f"SELECT ref FROM messages WHERE id IN ({qs}) AND kind='welcome' AND ref LIKE 'seen:%'", [int(i) for i in ids]):
        named += [int(x) for x in m["ref"][5:].split() if x.isdigit()]
    if not named:
        return 0
    qs = ",".join("?" * len(named))
    still = [r["id"] for r in con.execute(f"SELECT id FROM tasks WHERE id IN ({qs}) AND status IN ('done','dropped') AND {UNSEEN} ORDER BY id",
                                          named)]
    return mark_seen(con, still, who="welcome-back") if still else 0


def front_text(m, n: int = 300) -> str:
    return _first_line(m["text"], n)


# ── the heartbeat (#198) ──────────────────────────────────────────────────────────────────────
# The tick does the looking (no model): news on the list → one line into Varys, at most once a HEARTBEAT_MIN gap.
# q-dispatch's deliver_front() decides; these read the settings leniently, so a hand-typed value never stops a tick.

def in_quiet_hours(cfg=None, ts=None) -> bool:
    """Inside HEARTBEAT_QUIET (HH:MM-HH:MM, local time; it may cross midnight; equal ends: all day). None set, or a value
    that doesn't read as a window: never."""
    raw = str((cfg or config()).get("HEARTBEAT_QUIET") or "").strip()
    if not raw:
        return False
    try:
        a, b = parse_window(raw)
    except ValueError:
        return False
    lt = time.localtime(now() if ts is None else ts)
    m = lt.tm_hour * 60 + lt.tm_min
    return a == b or (a <= m < b if a < b else (m >= a or m < b))


def heartbeat(cfg=None) -> dict:
    """The heartbeat's settings as the tick reads them: {on, gap (seconds), push, quiet (the window's words or '')}."""
    cfg = cfg or config()
    word = lambda k: str(cfg.get(k) or DEFAULTS[k]).strip().lower() not in ("off", "no", "false", "0")  # noqa: E731
    try:
        gap = float(cfg.get("HEARTBEAT_MIN") or DEFAULTS["HEARTBEAT_MIN"])
        if not 1 <= gap <= 1440:
            raise ValueError
    except ValueError:
        gap = float(DEFAULTS["HEARTBEAT_MIN"])
    try:
        a, b = parse_window(str(cfg.get("HEARTBEAT_QUIET") or ""))
        quiet = f"{_fmt_min(a)}–{_fmt_min(b)}"
    except ValueError:
        quiet = ""
    return {"on": word("HEARTBEAT"), "gap": gap * 60, "push": word("HEARTBEAT_PUSH"), "quiet": quiet,
            "act": word("HEARTBEAT_ACT")}


def heartbeat_text(con, cfg=None) -> str:
    """One line on how the heartbeat stands (q front --list): 'heartbeat on: … every 8 min · last 20:03 · quiet hours …'."""
    hb = heartbeat(cfg)
    if not hb["on"]:
        return "heartbeat off: news waits for the operator's next message, or a quiet minute at the desk"
    last = float(kv_get(con, "heartbeat_at", 0) or 0)
    parts = [f"heartbeat on: Varys says what's new at most every {_plain(hb['gap'] / 60)} min"]
    if last:
        parts.append(f"last {time.strftime('%H:%M', time.localtime(last))}")
    parts.append(f"quiet hours {hb['quiet']}{' (now)' if in_quiet_hours(cfg) else ''}" if hb["quiet"] else "no quiet hours")
    parts.append("a phone push when they're away" if hb["push"] else "no phone push")
    parts.append("also wakes Varys for work it can act on" if hb["act"] else "does not wake Varys for work (HEARTBEAT_ACT=off)")
    return " · ".join(parts)


def front_hook(con, prompt: str) -> str | None:
    """`q front --hook`, Varys's UserPromptSubmit hook: the operator just wrote (desk, phone or dashboard), so what
    is on the list rides along as context they don't see, and is marked delivered. A prompt starting "[queue]" is the
    queue's own (a quiet line, an urgent one, a restart), and one starting "/" a command: nothing rides on either.
    One starting "[chat] /" is the operator's words from the dashboard (#80, CHAT_TAG): a message like any other.
    Returns the context, or None."""
    text = (prompt or "").lstrip()
    if text.startswith("[queue]"):
        return None
    if not text.startswith("/"):  # #196: the operator wrote (desk, phone or dashboard): "since you last wrote" reads it
        try:
            import opq_since
            opq_since.wrote(con, "chat")  # before the stamp below moves: an older queue's one earlier message
        except Exception:  # noqa: BLE001 — a hook never stops the operator's message, nor the list riding on it
            pass
        import opq_doneword  # #440: their own words, as the queue saw them: what "done on their word" reads
        opq_doneword.record(con, text, "chat")
    kv_set(con, "front_last_prompt", now())  # the tick's "the operator's last line" (urgent: 20 s; the rest: quiet minutes)
    if text.startswith("/"):
        return None  # a command (/compact, /exit …): the list waits for a message Varys answers
    items = front_pending(con)
    if not items:
        return None
    show = items[:FRONT_HOOK_MAX]
    out = [f"[queue] for you: {len(items)} item(s) came in since your last reply (the operator doesn't see this note):"]
    for m in show:
        out.append(f"  {m['id']}. {'URGENT: ' if m['urgent'] else ''}{front_text(m, 700 if m['kind'] in ('schedule', 'welcome') else 300)}")
    if len(items) > len(show):
        out.append(f"  … {len(items) - len(show)} more come with their next message (q front --list)")
    out.append("Answer what they wrote first. Then add at most ONE line starting \"Also:\" that names at most three of these, the "
               "most useful first, in their language; the rest are \"on the dashboard\". An urgent one comes first. Mid-topic, "
               "you may hold them: q front --later <n>… offers them again with their next message. Items that ask you to do "
               "something (present a plan, answer a question, welcome them back) are yours to do as usual.")
    mark_delivered(con, [m["id"] for m in show], "hook")
    return "\n".join(out)


def _task_bit(con, tid) -> tuple:
    t = con.execute("SELECT * FROM tasks WHERE id=?", (tid,)).fetchone() if tid else None
    return t, (f"#{tid} {_first_line(t['title'], 50)}" if t else f"#{tid}")


def back_done(con, m) -> str | None:
    """Whether a back item's work is done, read from the queue itself, so nothing hangs on the back office saying so:
    one line of what happened (the dashboard's Back office fold shows it), or None while it isn't done."""
    if m["delivered_at"]:
        return m["via"] or "done"
    kind, tid = m["kind"], m["task_id"]
    t, bit = _task_bit(con, tid)
    since = m["handed_at"] or m["at"]
    if kind == "review":
        if not t:
            return f"{bit}: the task is gone"
        if t["reviewed"]:
            note = con.execute("SELECT text FROM events WHERE task_id=? AND kind='reviewed' ORDER BY id DESC LIMIT 1", (tid,)).fetchone()
            return f"Reviewed {bit}: checked, marked done" + (f" ({_first_line(note['text'], 80)})" if note and note["text"] else "")
        if t["status"] not in ("done", "done_check"):  # #374: at Done? the review is still open until it says OK or redo
            redo = con.execute("SELECT text FROM events WHERE task_id=? AND kind='redo' AND at>=? ORDER BY id DESC LIMIT 1",
                               (tid, m["at"])).fetchone()
            return f"Reviewed {bit}: sent back ({_first_line(redo['text'], 80)})" if redo else f"{bit} moved on ({t['status']})"
        return None
    if kind == "slack-watch":
        w = get_wake(t) if t else None
        sl = (w or {}).get("slack")
        if not sl:
            woke = con.execute("SELECT text FROM events WHERE task_id=? AND kind='woke' AND at>=? ORDER BY id DESC LIMIT 1",
                               (tid, m["at"])).fetchone() if t else None
            return f"Slack: {_first_line(woke['text'], 120)} ({bit})" if woke else f"Slack: {bit} isn't watching any more"
        if (w.get("checked_at") or 0) >= since:
            return f"Slack: nothing new from {sl['from']} ({bit})"
        return None
    if kind == "doc":  # #91: a doc to read for the queue: done once it's saved (or failed) after the item was made
        n = int(str(m["ref"] or "doc:0").split(":")[-1] or 0)
        d = con.execute("SELECT * FROM docs WHERE id=?", (n,)).fetchone()
        if not d or d["status"] == "removed":
            return f"Doc {n}: removed"
        if d["status"] == "failed":
            return f"Doc {n} not fetched: {_first_line(d['why'] or '?', 100)}"
        if d["status"] == "saved" and (d["saved_at"] or 0) >= m["at"]:
            return f"Doc {n} saved: {_first_line(d['title'], 100)}"
        return None
    if kind == "schedule":
        s = con.execute("SELECT * FROM schedules WHERE id=?", (int(m["ref"] or 0),)).fetchone()
        if not s or s["status"] != "on":
            return f"Schedule #{m['ref']}: {'gone' if not s else s['status']}"
        return None  # schedule_result closes it with the answer
    return None


def back_line(m) -> str:
    """One back item as the back office reads it, with its number."""
    return f"({m['id']}) {m['text']}"


def godfather_transcript() -> Path | None:
    """The conversation file of the running Varys, else the newest one it left."""
    gdir = account_dir(config()["GODFATHER_ACCOUNT"])
    cwd = str(GODFATHER_DIR)
    for s in live_sessions(gdir):
        if s.get("cwd") == cwd and s.get("sessionId"):
            p = Path(gdir, "projects", re.sub(r"[^A-Za-z0-9]", "-", cwd), s["sessionId"] + ".jsonl")
            if p.exists():
                return p
    files = sorted(Path(gdir, "projects", re.sub(r"[^A-Za-z0-9]", "-", cwd)).glob("*.jsonl"),
                   key=lambda p: p.stat().st_mtime, reverse=True)
    return files[0] if files else None


# Secrets never reach the dashboard (it can be open on a phone): API keys, tokens, bearer headers and
# NAME_KEY=/TOKEN=/SECRET=/PASSWORD= values are masked in every chat line, Varys's and the tasks'.
_SECRET = re.compile(
    r"(?P<kv>\b[A-Z0-9_]*(?:KEY|TOKEN|SECRET|PASSWORD|PASSWD)[A-Z0-9_]*\s*[=:]\s*[\"']?)[^\s\"']{6,}"
    r"|(?P<bearer>\bBearer\s+)[A-Za-z0-9._~+/=-]{12,}"
    r"|\b(?:sk-[A-Za-z0-9_-]{16,}|xox[abposr]-[A-Za-z0-9-]{10,}|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|AKIA[0-9A-Z]{16})")


def mask(text: str) -> str:
    return _SECRET.sub(lambda m: (m.group("kv") or m.group("bearer") or "") + "•••", text)


# #163: a Claude token (a one-year setup-token, sk-ant-oat…, or any sk-ant- key) never leaves this PC in a page
CLAUDE_TOKEN = re.compile(r"\bsk-ant-[A-Za-z0-9]{2,8}-[A-Za-z0-9_-]{20,}")


def token_in_files(paths) -> str | None:
    """The first file (of text files, 20 MB read at most) holding a Claude token, or None."""
    for p in paths:
        try:
            with open(p, "rb") as f:
                if CLAUDE_TOKEN.search(f.read(20 * 1048576).decode("utf-8", "replace")):
                    return str(p)
        except OSError:
            continue
    return None


_TX_CACHE: dict = {}  # (file, window) → what was read of it, kept to read only what is appended (#201)
# Claude Code sometimes wraps a pasted message in these (#65): the text inside is the message.
_PASTED = re.compile(r"</?pasted_content\b[^>]*>")
# #80: a command Claude Code ran itself, and what it printed (a system/local_command row, or a user row for some)
_CMD_NAME = re.compile(r"<command-name>\s*(/[^<\s]*)\s*</command-name>")
_CMD_ARGS = re.compile(r"<command-args>(.*?)</command-args>", re.S)
_CMD_OUT = re.compile(r"<local-command-stdout>(.*?)</local-command-stdout>", re.S)


def _command_row(rows: list, text: str, d: dict, local: bool) -> bool:
    """#80: a row that names a command Claude Code ran (role "command": text /name, args, result, local) or carries
    what it printed (the result of the command row before it). True when the row was one of those. local: Claude Code
    ran it alone (Varys never read it); a command with no output of its own (a skill, a prompt) may be read."""
    m = _CMD_NAME.search(text)
    if m:
        a = _CMD_ARGS.search(text)
        rows.append({"id": d.get("uuid"), "role": "command", "text": m.group(1), "args": mask((a.group(1) if a else "").strip())[:200],
                     "result": None, "local": local, "at": d.get("timestamp")})
        return True
    o = _CMD_OUT.search(text)
    if o:
        if rows and rows[-1]["role"] == "command" and rows[-1]["result"] is None:
            rows[-1].update(result=mask(_ANSI.sub("", o.group(1)).strip())[:300], local=True)
        return True
    return False


def _typed_text(c) -> str:
    """The text of a message as typed: a string or text blocks, paste tags removed, trimmed."""
    if isinstance(c, list):
        c = " ".join(b.get("text", "") for b in c if isinstance(b, dict) and b.get("type") == "text")
    return _PASTED.sub("", c if isinstance(c, str) else "").strip()


# How much of the end of a conversation file is read (Varys's own grows past 100 MB). OPQ_TX_TAIL: the tests' small one.
TX_TAIL = int(os.environ.get("OPQ_TX_TAIL") or 4_000_000)


def transcript_rows(p: Path, tail_bytes: int | None = None) -> list[dict]:
    """One conversation file as rows: user (anything typed into it), assistant (its replies) and tool
    (a one-line note of what it ran), secrets masked. Reads only the end of the file and caches on
    size, so polling it every couple of seconds is cheap.

    A message typed while the session is busy (#65) is read in the middle of its turn: Claude Code
    writes it as a queued_command attachment, after the step where it was picked up and stamped with
    the time it was sent; it is a user row there, with mid_turn: true.

    Each row's id is its line's own uuid (a reply's block: the uuid and the block's place in that line), so it stays the
    same however much of the file is read: a reader that keeps "the last row I had" finds it again after the file grows
    (21 Nov: ids were positions in what was read, and the call's stream lost its place in a 102 MB conversation)."""
    return _read_transcript(p, tail_bytes or TX_TAIL)[0]


def transcript_queued(p: Path, tail_bytes: int | None = None) -> list[str]:
    """The messages Claude Code has accepted for this session and not read yet (#65), oldest first,
    paste tags removed and secrets masked: its queue-operation rows replayed. enqueue adds one (with its
    text), dequeue takes the oldest (read as a new turn), remove takes that text (read mid-turn), popAll
    empties it (taken back into the prompt box)."""
    return _read_transcript(p, tail_bytes or TX_TAIL)[1]


class _TxTail:
    """The end of a growing conversation file, read once (#201): the chat polls Varys's every second while it works,
    and the file runs to tens of MB, so each read takes only the bytes appended since the last, as whole lines with the
    place each starts. A line is in the window when it starts after size - tail (the line the window's edge cuts is left
    out), or when the whole file fits. Lines are split at newline bytes only: Claude Code writes U+2028 in a message as it
    is, and splitting there too lost that message. A file rewritten (shorter, the same size, replaced, the bytes last read
    changed) or grown by more than the window is read afresh."""
    TIP = 256

    def __init__(self, tail: int):
        self.tail, self.ident, self.size, self.end, self.tip = tail, None, -1, 0, b""

    def read(self, p: Path, st) -> tuple[bool, list, tuple | None, int]:
        """(fresh, lines, partial, edge): fresh: start over (forget what was kept); lines: [(offset, bytes)], the whole lines
        new in the window, in order; partial: (offset, bytes) of a last line still being written, or None (it is read
        again next time); edge: what starts at or before it is out of the window (-1: nothing is)."""
        size, ident = st.st_size, (st.st_dev, st.st_ino)
        edge = size - self.tail if size > self.tail else -1
        with open(p, "rb") as f:
            fresh = ident != self.ident or size <= self.size or size < self.end or size - self.end > self.tail
            if not fresh and self.tip:
                f.seek(self.end - len(self.tip))
                fresh = f.read(len(self.tip)) != self.tip
            start = max(0, edge) if fresh else self.end
            f.seek(start)
            buf = f.read(size - start)  # as far as the size read: what is written meanwhile is the next poll's
        lines, pos = [], 0
        while True:
            j = buf.find(b"\n", pos)
            if j < 0:
                break
            if start + pos > edge:
                lines.append((start + pos, buf[pos:j]))
            pos = j + 1
        partial = (start + pos, buf[pos:]) if pos < len(buf) and start + pos > edge else None
        self.tip = (buf[:pos] if fresh else self.tip + buf[:pos])[-self.TIP:]
        self.ident, self.size, self.end = ident, size, start + pos
        return fresh, lines, partial, edge


# #80: a command Claude Code ran itself, and what it printed (a system/local_command row, or a user row for some)
_CMD_NAME = re.compile(r"<command-name>\s*(/[^<\s]*)\s*</command-name>")
_CMD_ARGS = re.compile(r"<command-args>(.*?)</command-args>", re.S)
_CMD_OUT = re.compile(r"<local-command-stdout>(.*?)</local-command-stdout>", re.S)


def _command_row(rows: list, off: int, text: str, d: dict, local: bool) -> bool:
    """#80: a row that names a command Claude Code ran (role "command": text /name, args, result, local) or carries
    what it printed (the result of the command row before it). True when the row was one of those. local: Claude Code
    ran it alone (Varys never read it); a command with no output of its own (a skill, a prompt) may be read.
    rows holds (offset, row) pairs, as _tx_line builds them."""
    m = _CMD_NAME.search(text)
    if m:
        a = _CMD_ARGS.search(text)
        rows.append((off, {"id": d.get("uuid"), "role": "command", "text": m.group(1),
                           "args": mask((a.group(1) if a else "").strip())[:200], "result": None, "local": local,
                           "at": d.get("timestamp")}))
        return True
    o = _CMD_OUT.search(text)
    if o:
        if rows and rows[-1][1]["role"] == "command" and rows[-1][1]["result"] is None:
            rows[-1][1].update(result=mask(_ANSI.sub("", o.group(1)).strip())[:300], local=True)
        return True
    return False


def _tx_line(off: int, raw: bytes, rows: list, ops: list) -> None:
    """One line of a conversation file: its rows (user, assistant, tool) as (offset, row) into rows, a queue operation
    as (offset, operation, content) into ops."""
    try:
        d = json.loads(raw.decode("utf-8", "replace"))
    except ValueError:
        return
    if not isinstance(d, dict) or d.get("isSidechain"):
        return
    kind = d.get("type")
    if kind == "queue-operation":
        op = d.get("operation")
        if op in ("enqueue", "dequeue", "remove", "popAll"):
            ops.append((off, op, d.get("content")))
        return
    if kind == "attachment":
        a = d.get("attachment")
        if isinstance(a, dict) and a.get("type") == "queued_command" and a.get("commandMode") == "prompt":
            text = _typed_text(a.get("prompt"))
            if text and not text.startswith("<"):
                rows.append((off, {"id": d.get("uuid"), "role": "user", "text": mask(text),
                                   "at": d.get("timestamp") or a.get("timestamp"), "mid_turn": True}))
        return
    if kind == "system":
        if d.get("subtype") == "local_command" and isinstance(d.get("content"), str):
            _command_row(rows, off, d["content"], d, True)
        return
    if kind not in ("user", "assistant"):
        return
    m, at, uid = d.get("message") or {}, d.get("timestamp"), d.get("uuid")
    c = m.get("content")
    if kind == "user":
        if d.get("isMeta") or d.get("isCompactSummary"):
            return
        text = _typed_text(c)
        if text.startswith("<") and _command_row(rows, off, text, d, False):
            return  # a command Claude Code ran (#80), or what it printed
        if text and not text.startswith("<"):  # not tool results, system notes
            rows.append((off, {"id": uid, "role": "user", "text": mask(text), "at": at}))
        return
    # a block's id: its line's uuid and its place in that line, never its place in what was read (that moves)
    for bi, b in enumerate([{"type": "text", "text": c}] if isinstance(c, str) else c or []):  # a plain string: one block
        if not isinstance(b, dict):
            continue
        if b.get("type") == "text" and (b.get("text") or "").strip():
            rows.append((off, {"id": f"{uid}-{bi}", "role": "assistant", "text": mask(b["text"].strip()), "at": at}))
        elif b.get("type") == "tool_use":
            inp = b.get("input") or {}
            what = inp.get("command") or inp.get("file_path") or inp.get("description") or inp.get("query") or ""
            rows.append((off, {"id": f"{uid}-{bi}", "role": "tool", "text": f"{b.get('name')}: {mask(str(what))[:160]}", "at": at}))


def _tx_queue(ops) -> list[str]:
    """The queue's operations replayed: enqueue adds one (with its text), dequeue takes the oldest (read as a new turn),
    remove takes that text (read mid-turn), popAll empties it (taken back into the prompt box)."""
    waiting = []
    for _, op, content in ops:
        if op == "enqueue" and isinstance(content, str):
            waiting.append(content)
        elif op == "dequeue" and waiting:
            waiting.pop(0)
        elif op == "remove" and content in waiting:
            waiting.remove(content)
        elif op == "popAll":
            waiting.clear()
    return [mask(t) for t in map(_typed_text, waiting) if t and not t.startswith("<")]  # not a task's notice


def _drop_before(items: list, edge: int) -> None:
    """Drop the leading items (offset first, in order) at or before edge: they left the window."""
    k = 0
    while k < len(items) and items[k][0] <= edge:
        k += 1
    if k:
        del items[:k]


def _tx_cached(cache: dict, ck, st, make):
    """cache's entry for ck, and whether it holds the answer for this size, time and file."""
    key = (st.st_size, st.st_mtime_ns, st.st_ino)
    c = cache.get(ck)
    if c is None:
        c = cache[ck] = make()
        while len(cache) > 48:
            cache.pop(next(iter(cache)))
    return c, c.get("key") == key, key


def _read_transcript(p: Path, tail_bytes: int) -> tuple[list[dict], list[str]]:
    st = p.stat()
    c, hit, key = _tx_cached(_TX_CACHE, (str(p), tail_bytes), st, lambda: {"tail": _TxTail(tail_bytes), "rows": [], "ops": []})
    if hit:
        return c["out"]
    fresh, lines, partial, edge = c["tail"].read(p, st)
    if fresh:
        c["rows"], c["ops"] = [], []
    for off, raw in lines:
        _tx_line(off, raw, c["rows"], c["ops"])
    _drop_before(c["rows"], edge)
    _drop_before(c["ops"], edge)
    rows_p, ops_p = [], []
    if partial:  # a line still being written: read now (it may be whole), kept only once it ends
        _tx_line(*partial, rows_p, ops_p)
    c["key"], c["out"] = key, ([r for _, r in c["rows"]] + [r for _, r in rows_p], _tx_queue(c["ops"] + ops_p))
    return c["out"]


def godfather_chat(limit: int | None = 120) -> list[dict]:
    """The conversation as chat lines: you (anything typed: desk, phone, dashboard), godfather (its
    replies), queue (the timer's [queue] pokes), tool (a one-line note of what it ran), command (#80: one Claude
    Code ran itself, typed at the desk or in the Claude app). A message it read in the middle of a turn has
    mid_turn: true and sits where it was read (#65). The dashboard's [chat] tag (#80) is taken off your words."""
    p = godfather_transcript()
    if not p:
        return []
    out = []
    for r in transcript_rows(p):
        role = r["role"]
        if role == "user":
            role = "queue" if r["text"].startswith("[queue]") else "you"
            if role == "you":
                r = {**r, "text": untag_chat(r["text"])}
        elif role == "assistant":
            role = "godfather"
        out.append({**r, "role": role})
    return out[-limit:] if limit else out


# ── a task's own chat ─────────────────────────────────────────────────────────────────────────
# Every planner and worker session a task had, from its planner-started / worker-started /
# worker-resumed events ("q9-report-layout-impr on main (opus)"). A live session's file comes from
# <account>/sessions/<pid>.json; a finished one is found by the name rc-new gave it (the transcript's
# customTitle), among files written since the task's first start.
_SESSION_EVENT = re.compile(r"^(\S+) on (\S+)")
_TASK_FILES: dict = {}


def task_sessions(con, tid) -> dict:
    """{(session name, account): when it first started}"""
    out = {}
    for e in con.execute("SELECT at, text FROM events WHERE task_id=? AND kind IN "
                         "('planner-started','worker-started','worker-resumed') ORDER BY at", (int(tid),)):
        m = _SESSION_EVENT.match(e["text"] or "")
        if m:
            out.setdefault((m.group(1), m.group(2)), e["at"])
    return out


def named_transcripts(adir: str, name: str, since: float) -> list[str]:
    """Conversation files on one account that rc-new named <name>, written to since <since>."""
    pat = re.compile(rb'"customTitle": ?"' + re.escape(name.encode()) + rb'"')
    hits = []
    for f in glob.glob(os.path.join(adir, "projects", "*", "*.jsonl")):
        try:
            st = os.stat(f)
            if st.st_mtime < since:
                continue
            with open(f, "rb") as fh:
                head = fh.read(65536)
                tail = b""
                if st.st_size > 65536:
                    fh.seek(max(65536, st.st_size - 65536))
                    tail = fh.read()
        except OSError:
            continue
        if pat.search(head) or pat.search(tail):
            hits.append(f)
    return hits


_FIRST: dict = {}


def first_prompt(p: Path) -> dict | None:
    """The first thing typed into a conversation (for a task session, the queue's brief), read from the
    head of the file; a long session's tail read doesn't reach it. A file's start never changes."""
    if str(p) in _FIRST:
        return _FIRST[str(p)]
    found = None
    try:
        with open(p, "rb") as f:
            for raw in f.read(1_000_000).decode("utf-8", "replace").splitlines():
                try:
                    d = json.loads(raw)
                except ValueError:
                    continue
                if d.get("type") != "user" or d.get("isSidechain") or d.get("isMeta"):
                    continue
                text = _typed_text((d.get("message") or {}).get("content"))  # a brief Claude Code wrapped is still the brief (#65)
                if text and not text.startswith("<"):
                    found = {"id": d.get("uuid"), "role": "user", "text": mask(text), "at": d.get("timestamp")}
                    break
    except OSError:
        return None
    _FIRST[str(p)] = found
    return found


def task_chat(con, tid, per_session: int = 160) -> dict:
    """{state: busy|idle|none, lines}: each session opens with a 'session' header (Planner or Worker,
    account, live, status, how many earlier lines aren't shown), then its 'brief' (the queue's first
    prompt), then 'queue' (later prompts: answers, approvals, nudges), 'agent' replies (who: Planner or
    Worker) and 'tool' notes. Oldest session first."""
    sess = task_sessions(con, tid)
    if not sess:
        return {"state": "none", "lines": [], "links": {}}
    files: dict = {}
    for (name, acct), since in sess.items():
        try:
            adir = account_dir(acct)
        except SystemExit:
            continue
        for s in live_sessions(adir):
            if s.get("name") == name and s.get("sessionId") and s.get("cwd"):
                p = Path(adir, "projects", re.sub(r"[^A-Za-z0-9]", "-", s["cwd"]), s["sessionId"] + ".jsonl")
                if p.exists():
                    files[str(p)] = {"name": name, "account": acct, "live": True, "status": s.get("status") or "idle"}
        hit = _TASK_FILES.get((name, acct))
        if not hit or now() - hit[0] > 30:
            hit = (now(), named_transcripts(adir, name, since - 300))
            _TASK_FILES[(name, acct)] = hit
        for f in hit[1]:
            files.setdefault(f, {"name": name, "account": acct, "live": False, "status": None})
    runs = []
    for f, meta in files.items():
        try:
            rows, cut = transcript_rows(Path(f)), Path(f).stat().st_size > TX_TAIL
        except OSError:
            continue
        first = first_prompt(Path(f))
        if rows or first:
            runs.append(((first or rows[0])["at"] or "", f, meta, rows, first, cut))
    runs.sort(key=lambda r: r[0])
    lines, state, activity = [], "idle", None
    for at, f, meta, rows, first, cut in runs:
        who = "Planner" if meta["name"].startswith("p") else "Worker"
        if meta["live"] and meta["status"] == "busy":
            state = "busy"
            try:  # #453: the step it is in, for the line under the chat
                import opq_activity
                activity = opq_activity.current(Path(f)) or activity
            except Exception:  # noqa: BLE001
                pass
        brief = first if first and first["text"].startswith("[Queue task") else None
        rest = [r for r in rows if not brief or r["id"] != brief["id"]]
        shown = rest[-per_session:]
        lines.append({"id": f"s-{Path(f).stem}", "role": "session", "text": who, "name": meta["name"], "account": meta["account"],
                      "live": meta["live"], "status": meta["status"], "at": at,
                      "hidden": len(rest) - len(shown), "earlier": cut or len(rest) > len(shown)})
        if brief:
            lines.append({**brief, "role": "brief"})
        for r in shown:
            role = {"user": "queue", "assistant": "agent"}.get(r["role"], r["role"])
            lines.append({**r, "role": role, **({"who": who} if role == "agent" else {})})
    # the titles of the links in it (#43): from the pages these sessions published, the steps, else the kind
    links = link_map(con, [ln.get("text") or "" for ln in lines], [f for _, f, *_ in runs])
    return {"state": state, "lines": lines, "links": links, "activity": activity}


# ── a task's timeline ─────────────────────────────────────────────────────────────────────────
# The work-log principle, per task: one short line per step, oldest first, every detail one click
# away (the plan, the report, a PR, a doc). The queue's own steps become lines by themselves. Planners
# and workers write theirs with `q step`, capped like /work-log so a line can't sprawl; their older
# `q progress` notes, written for Varys, are cut to a line until the task's first step line.
# Plumbing (dashboard clicks, run-now flags, settings, priorities, planner starts, nudges) is left out,
# and launch retries fold into one line. Secrets are masked: the dashboard can be open on a phone.
STEP_CAPS = {"title": 6, "why": 12, "label": 3, "premise": 35}
_URL = re.compile(r"https?://[^\s)\]>\"'`]+")
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"“(])")
DOC_HOSTS = (("docs.google.com/document", "Google Doc"), ("docs.google.com/spread" + "sheets", "Sheet"),
             ("docs.google.com/presentation", "Slides"), ("notion.so", "Notion"))


def doc_label(url: str) -> str:
    m = re.search(r"github\.com/[^/]+/[^/]+/(pull|issues)/(\d+)", url)
    if m:
        return ("PR #" if m.group(1) == "pull" else "Issue #") + m.group(2)
    if re.search(r"claude\.ai/(code/)?artifact/", url):
        return "Doc"
    for part, name in DOC_HOSTS:
        if part in url:
            return name
    m = re.match(r"https?://(?:www\.)?([^/:]+)", url)
    return m.group(1) if m else "Link"


def step_line(title: str, why: str = "", doc: str | None = None, label: str | None = None) -> dict:
    """A `q step` line, checked against the caps. ValueError says what to change."""
    title, why = (title or "").strip(), (why or "").strip()
    c = STEP_CAPS
    if not title:
        raise ValueError(f'give the step a title: what you did, verb first, {c["title"]} words at most ("Opened the fix PR")')
    if len(title.split()) > c["title"]:
        raise ValueError(f'the title is {len(title.split())} words; keep it to {c["title"]}, verb first ("Opened the fix PR"). '
                         "Put the detail in a doc or PR and link it with --doc")
    if len(why.split()) > c["why"]:
        raise ValueError(f"the why is {len(why.split())} words; keep it to {c['why']}: the reason or the result, not the method")
    line = {"title": title, "why": why}
    if doc:
        doc = doc.strip()
        if not re.match(r"https?://\S+$", doc) and not PAGE_REF.match(doc):
            raise ValueError("--doc takes a web address (http…): a PR, a doc, an artifact; or a page of this task, page:<slug> "
                             "(q page <file> --title … makes one)")
        label = (label or "").strip() or doc_label(doc)
        if len(label.split()) > c["label"]:
            raise ValueError(f"the link label is {len(label.split())} words; keep it to {c['label']}")
        line["doc"] = {"label": label, "url": doc}
    elif label:
        raise ValueError("--label names a link: give the link with --doc")
    return line


# ── cards (#134) ─────────────────────────────────────────────────────────────────────────────
# What planners and workers write for the operator is short fields with hard word caps, checked here
# (q refuses over a cap, never a prompt rule); the dashboard draws them as cards with chips and buttons, the Slack DM
# is built from them alone, and the long form goes in a details file, one tap away. One table, tunable: each field
# is (lines at most, words a line, what it should say, an example).
CARD_CAPS = {
    "done": {
        "outcome": (1, 15, "what is true now, nothing else", "Monitors and a Home page are built; your monitors wait on keys"),
        "changed": (3, 15, "one change a line, what is different now", None),
        "note": (3, 15, "one thing worth knowing a line: an incident, a gap, a surprise", None),
        "next": (3, 10, "a follow-up task, said as its title", None),
        "evidence": (6, 6, "a link, or a label like \"tests 212/212\"", None),
    },
    "need": {
        "text": (1, 30, "why, and what happens after", None),
        "ask": (1, 10, "the step itself", "Books sync: staging, then main"),
        "after": (1, 8, "who or what to wait for", "the program lead's OK in their DM"),
        "touches": (1, 12, "who or what it reaches", "610 accounts, 67 active"),
        "yes": (1, 15, "what happens on yes", None),
        "undo": (1, 12, "how to undo it, or \"none\" and why", "revert the PR, about 6 min"),
        "to": (1, 10, "who it goes to, and where", "the program lead, Slack DM"),
        "can": (1, 12, "what it allows", "read logs only, no writes"),
        "goes_in": (1, 8, "where it is kept", "monitors.env"),
        "what": (1, 20, "what goes: the paths or names", None),
        "evidence": (6, 6, "a link, or a label like \"dry run 14 Nov\"", None),
    },
    "park": {
        "text": (1, 30, "the context: why you ask", None),
        "ask": (1, 10, "the question", "Send the lead a note that the manual matches?"),
        "option": (4, 8, "an answer, as a button; the first is your recommendation", None),
        "evidence": (6, 6, "a link, or a label", None),
    },
    "plan": {
        "what": (1, 20, "what it makes", None),
        "why": (1, 15, "why it matters", None),
        "needs": (3, 8, "one thing the operator decides or does", "pick A or B"),
        "summary": (1, 60, "what, why, size, what needs the operator", None),
    },
    "progress": {"text": (1, 12, "where you are", None)},
}
CARD_REST = {
    "done": "The rest goes in --details-file <file> (or --report): it is one tap away on the card.",
    "need": "Put the command in --cmd and the rest in --details-file <file>.",
    "park": "The rest goes in --details-file <file>.",
    "plan": "The rest is in the plan file (--file).",
    "progress": "The detail goes in a q step line or your report.",
}
# what q need asks for by kind (the kind is --kind, else from --category); every need also has --ask and --risk
NEED_REQUIRES = {
    "production": ("touches", "yes", "undo"), "data": ("touches", "yes", "undo"),
    "send": ("to", "draft"), "share": ("to", "draft"),
    "credential": ("can", "goes_in"),
    "delete": ("what", "undo"),
}
NEED_PRIMARY_KIND = {"production": "Approve", "data": "Approve", "send": "Send", "share": "Share", "credential": "Add it…",
                     "delete": "Delete", "to-do": "Done"}
PAGE_REF = re.compile(r"^page:([a-z0-9][a-z0-9-]{0,59})$")
_EVIDENCE_LINK = re.compile(r"(https?://[^\s)\]>\"'`]+|page:[a-z0-9][a-z0-9-]{0,59})")


class CardError(ValueError):
    """What to change, one problem a line, in q step's style."""


def _flag(field: str) -> str:
    return "the text" if field == "text" else "--" + field.replace("_", "-")


def evidence_item(s: str) -> dict:
    """A chip: a web address or a local page (page:<slug>), a label of 6 words at most, or both ("before/after PDFs
    https://…"). A label starting with "!" is a warning ("!browser 28/29, same as main")."""
    s = re.sub(r"\s+", " ", str(s or "")).strip()
    m = _EVIDENCE_LINK.search(s)
    url = trim_url(m.group(1)) if m else None
    label = (s[:m.start()] + " " + s[m.end():]).strip(" -—:|·") if m else s
    warn = label.startswith("!")
    label = label.lstrip("! ").strip()
    out = {"label": label}
    if url:
        out["url"] = url
    if warn:
        out["warn"] = True
    return out


def card_check(cmd: str, fields: dict, kind: str | None = None, stages: list | None = None, required=()) -> dict:
    """Check a card's fields against CARD_CAPS[cmd]: every problem at once, each with the count, the cap and what the
    field should say, then where the rest goes. Returns the card, trimmed (lists for multi-line fields, evidence as
    chips); raises CardError. `required` names fields that must be there; a need's kind adds NEED_REQUIRES."""
    caps = CARD_CAPS[cmd]
    errs, out = [], {}
    need = set(required) | (set(NEED_REQUIRES.get(kind or "", ())) if cmd == "need" else set())
    for f, v in fields.items():
        if f not in caps:
            if v not in (None, "", [], ()):
                out[f] = v.strip() if isinstance(v, str) else v
            continue
        n_max, w_max, what, ex = caps[f]
        vals = [v] if isinstance(v, str) else list(v or [])
        vals = [re.sub(r"\s+", " ", str(x)).strip() for x in vals if str(x or "").strip()]
        if not vals:
            continue
        if f == "evidence":
            chips = [evidence_item(x) for x in vals]
            if len(chips) > n_max:
                errs.append(f"--evidence has {len(chips)} chips; keep it to {n_max}: the ones that show it works")
            for i, c in enumerate(chips, 1):
                if len(c["label"].split()) > w_max:
                    errs.append(f"--evidence {i} is {len(c['label'].split())} words; keep its label to {w_max} ({what})")
            out[f] = chips
            continue
        if n_max == 1:
            if len(vals) > 1:
                vals = [" ".join(vals)]
            w = len(vals[0].split())
            if w > w_max:
                errs.append(f"{_flag(f)} is {w} words; keep it to {w_max}: {what}")
            out[f] = vals[0]
            continue
        if len(vals) > n_max:
            errs.append(f"{_flag(f)} has {len(vals)} lines; keep it to {n_max} ({what})")
        for i, x in enumerate(vals, 1):
            w = len(x.split())
            if w > w_max:
                errs.append(f"{_flag(f)} line {i} is {w} words; keep it to {w_max}")
        out[f] = vals
    order = ["text", "ask", "risk", "outcome", *caps]
    for f in sorted(need, key=lambda k: order.index(k) if k in order else 99):
        if f in out:
            continue
        cap = caps.get(f)
        if cmd == "park" and f == "option":
            errs.append("give 2 to 4 --option answers, 8 words each, the first your recommendation (each is a button the "
                        "operator taps); --open instead when only a typed answer will do")
        elif cap:
            n_max, w_max, what, ex = cap
            errs.append(f"give {_flag(f)}: {what}, {w_max} words at most" + (f' ("{ex}")' if ex else ""))
        else:
            errs.append(f"give {_flag(f)}" + {"draft": ": the words to send, in full", "risk": ": none, low, contained or wide"}.get(f, ""))
    if cmd == "need" and kind in NEED_REQUIRES and need and any(e.startswith("give ") for e in errs):
        errs.append(f"a {kind} need needs " + " ".join(_flag(f) for f in NEED_REQUIRES[kind]))
    if cmd == "park" and "option" in out and not 2 <= len(out["option"]) <= 4:
        errs.append(f"--option: give 2 to 4 answers (you gave {len(out['option'])}), the first one recommended")
    if stages is not None and out.get("where"):
        where = [str(x).strip().lower() for x in out["where"]]
        bad = [x for x in where if x not in stages]
        if not stages:
            errs.append("--where: this task's workspace names no stages, so leave it out "
                        "(the operator sets them: q ws set <workspace> --stages a,b,c)")
        elif bad:
            errs.append(f"--where is one of this workspace's stages: {', '.join(stages)} (not {', '.join(bad)})")
        out["where"] = [x for x in stages if x in where]
    if errs:
        raise CardError("\n".join(errs) + "\n" + CARD_REST[cmd])
    return out


_KIND_FLAGS = {"production": ' --touches "<who it reaches>" --yes "<what happens on yes>" --undo "<how to undo it>"',
               "send": ' --to "<who, and where>" --draft "<the words, in full>"',
               "credential": ' --can "<what it allows>" --goes-in "<where it is kept>"',
               "delete": ' --what "<the paths or names>" --undo "<how, or none and why>"'}
_KIND_FLAGS.update(data=_KIND_FLAGS["production"], share=_KIND_FLAGS["send"])


def need_template(task, category: str = "operator-only") -> str:
    """The q need line a gate refusal and the briefs give, with the fields this kind needs (#134)."""
    kind = need_kind({"kind": None, "category": category})
    return (f'q need {task} "<why, and what happens after: 30 words>" --category {category} --ask "<the step, 10 words>" '
            f'--risk none|low|contained|wide{_KIND_FLAGS.get(kind, "")} --cmd "<the exact command>" '
            '[--after "<who or what to wait for>"] [--evidence "<a check, or a link>"] [--details-file <the rest>]')


def get_card(row) -> dict:
    """A task's or a need's card (JSON), or {}."""
    try:
        c = json.loads(_get(row, "card") or "{}")
        return c if isinstance(c, dict) else {}
    except (ValueError, TypeError):
        return {}


def set_card(con, tid, part: str, value: dict | None):
    t = get_task(con, tid)
    c = get_card(t)
    if value is None:
        c.pop(part, None)
    else:
        c[part] = value
    con.execute("UPDATE tasks SET card=? WHERE id=?", (json.dumps(c) if c else None, t["id"]))


def _masked(v):
    if isinstance(v, str):
        return mask(v)
    if isinstance(v, list):
        return [_masked(x) for x in v]
    if isinstance(v, dict):
        return {k: _masked(x) for k, x in v.items()}
    return v


def words(s) -> int:
    return len(str(s or "").split())


def report_card(con, t) -> dict | None:
    """A finished task's report card for the views: outcome, where (with the workspace's stages, as they were when it
    finished), changed, worth knowing, next, evidence, and the open needs; the report's length for the fold."""
    c = get_card(t).get("report")
    if not c:
        return None
    c = _masked(dict(c))
    c["report_words"] = words(_get(t, "report"))
    return c


def question_card(t) -> dict | None:
    c = get_card(t).get("question")
    return _masked(dict(c)) if c else None


def done_check_card(con, t) -> dict:
    """#374: what the operator sees on a task waiting for their OK to be done ("Done? · waiting on you"): the outcome, where
    it landed against the workspace's stages (prod_missing: stages are set and the last one isn't reached), what is left
    (the worker's follow-ups, and the steps still open or declined, with who declined them), and the back office's check."""
    rc = dict(get_card(t).get("report") or {})
    stages = list(rc.get("stages") or ws_stages(task_workspace(con, t)))
    where = [w for w in (rc.get("where") or [])]
    outcome = rc.get("outcome") or _cut_words(_plain_part(((t["report"] or "").strip().splitlines() or [""])[0]), 16)
    left = [{"kind": "follow-up", "text": x, "by": None} for x in (rc.get("next") or [])]
    declined_by = {}
    for e in con.execute("SELECT actor, text FROM events WHERE task_id=? AND kind='need-declined' ORDER BY id", (t["id"],)):
        m = re.match(r"need (\d+) ", e["text"] or "")
        if m:
            declined_by[int(m.group(1))] = e["actor"]
    for n in con.execute("SELECT * FROM needs WHERE task_id=? AND status IN ('open','declined') ORDER BY id", (t["id"],)):
        by = None
        if n["status"] == "declined":
            by = (declined_by.get(n["id"]) or "").split("#")[0] or "operator"
        left.append({"kind": "step", "need": n["id"], "status": n["status"], "by": by, "category": n["category"],
                     "text": _get(n, "ask") or ask_line(re.sub(r"^\s*" + re.escape(n["category"] or "") + r"\s*:\s*", "", n["action"] or ""))})
    chk = con.execute("SELECT at, actor, text FROM events WHERE task_id=? AND kind='reviewed' ORDER BY id DESC LIMIT 1", (t["id"],)).fetchone()
    waiting_since = con.execute("SELECT at FROM events WHERE task_id=? AND kind='done-check' ORDER BY id DESC LIMIT 1", (t["id"],)).fetchone()
    out = {"task": t["id"], "outcome": mask(outcome), "where": where, "stages": stages,
           "prod_missing": bool(stages and stages[-1] not in where), "missing": stages[-1] if stages and stages[-1] not in where else None,
           "changed": [mask(x) for x in rc.get("changed") or []], "note": [mask(x) for x in rc.get("note") or []],
           "left": [{**x, "text": mask(x["text"])} for x in left],
           "checked": {"at": chk["at"], "by": (chk["actor"] or "").split("#")[0] or "operator", "text": mask(chk["text"] or "")} if chk else None,
           "since": waiting_since["at"] if waiting_since else (t["finished_at"] or t["updated_at"]),
           "evidence": rc.get("evidence") or [], "checks": _masked({"c": rc.get("checks") or []})["c"], "details": bool(rc.get("details"))}
    return out


def done_check_rows(con) -> list:
    """#374: every task waiting for the operator's OK, oldest first, with its card."""
    return [{"id": t["id"], "title": t["title"], "reviewed": t["reviewed"], **done_check_card(con, t)}
            for t in con.execute("SELECT * FROM tasks WHERE status='done_check' ORDER BY COALESCE(finished_at, updated_at), id")]


def plan_card(t) -> dict | None:
    c = get_card(t).get("plan")
    return _masked(dict(c)) if c else None


def need_full(n) -> str:
    """A need in full for Varys, q show and the worker that resumes on its approval: the text, then the command and
    the card's other fields, then the details."""
    c = get_card(n)
    text = re.sub(r"^\s*" + re.escape(_get(n, "category") or "") + r"\s*:\s*", "", _get(n, "action") or "")
    lines = [text]
    for k, label in (("cmd", "command"), ("after", "approve after"), ("to", "to"), ("draft", "draft"), ("can", "can"),
                     ("goes_in", "goes in"), ("what", "what goes")):
        if c.get(k):
            lines.append(f"  {label}: {c[k]}")
    if c.get("evidence"):
        lines.append("  evidence: " + " · ".join(" ".join(x for x in (e.get("label"), e.get("url")) if x) for e in c["evidence"]))
    if c.get("details"):
        lines.append("  details:\n" + "\n".join("    " + x for x in c["details"].splitlines()))
    return "\n".join(lines)


def need_card(n) -> dict:
    """One need as its card (the task pane, the Needs you drawer): the short fields and need_view's."""
    kind = need_kind(n)
    return {"id": _get(n, "id"), "kind": kind, "ask": mask(_get(n, "ask") or ""), "risk": _get(n, "risk") if _get(n, "risk") in RISK_RANK else None,
            "touches": mask(_get(n, "touches") or "") or None, "yes_does": mask(_get(n, "yes_does") or "") or None,
            "undo": mask(_get(n, "undo") or "") or None, "preview": _get(n, "preview"), "category": _get(n, "category"),
            "primary": get_card(n).get("yes_label") or NEED_PRIMARY_KIND.get(kind, "Approve"), **need_view(n)}


def need_view(n) -> dict:
    """A need's card fields for the views: its text (30 words), after, evidence, the command and details folded
    (their length only, and the command itself: the operator copies it), to and draft, can and where it goes, what."""
    c = get_card(n)
    out = {k: c[k] for k in ("after", "to", "draft", "can", "goes_in", "what", "evidence", "cmd", "sheet_edit") if c.get(k)}
    if isinstance(c.get("covered_by"), dict) and c["covered_by"].get("words"):  # #337: his words that cover the step
        out["covered_by"] = {k: v for k, v in c["covered_by"].items() if k in ("words", "source", "scope", "said_at", "by")}
    if c.get("details"):
        out["details_words"] = words(c["details"])
    out["text"] = re.sub(r"^\s*" + re.escape(_get(n, "category") or "") + r"\s*:\s*", "", _get(n, "action") or "")
    # written as a card (#134): card fields, or an ask with a text within the cap; else its words are shown as written
    out["carded"] = bool(c) or (bool(_get(n, "ask")) and words(out["text"]) <= CARD_CAPS["need"]["text"][1])
    return _masked(out)


def _cut_words(s: str, n: int) -> str:
    w = (s or "").split()
    return " ".join(w) if len(w) <= n else " ".join(w[:n]).rstrip(",;:—-") + "…"


def _cut(s: str, n: int) -> str:
    s = re.sub(r"\s+", " ", s or "").strip()
    return s if len(s) <= n else s[:n].rstrip(" ,;:—-") + "…"


def _sentence(s: str) -> str:
    s = re.sub(r"\s+", " ", s or "").strip()
    return _SENTENCE_END.split(s, 1)[0] if s else ""


def _cap(s: str) -> str:
    return s[:1].upper() + s[1:] if s else s


def _launch_why(text: str) -> str:
    t = (text or "").lower()
    if "too long" in t:
        return "the brief was too long to pass on"
    if "still running" in t:
        return "its last session was still open"
    if "trust" in t:
        return "a folder trust prompt stopped it"
    return _cut_words((text or "").splitlines()[0] if text else "", 12)


def _note_line(text: str):
    """An old progress note → (title, why, doc, full): the part before the first ' · ' is what's done,
    the rest is detail; 'next: …' is left out (that was for Varys); a link becomes the line's link."""
    full = mask(text or "").strip()
    urls = _URL.findall(full)
    body = _URL.sub("", full)
    segs = [s.strip(" ·-—,:") for s in re.split(r"\s+·\s+|\s*\n\s*", body)]
    segs = [s for s in segs if s and not s.lower().startswith("next")]
    title = _cap(segs[0]) if segs else ""
    why = " · ".join(segs[1:])
    doc = {"label": doc_label(urls[0]), "url": urls[0]} if urls else None
    return _cut(title, 70), _cut(why, 120), doc, full


def _answer_why(text: str) -> str:
    s = mask(text or "").strip()
    s = re.sub(r"^(?:The )?operator(?:'s)?\s+(?:says|said|asks|asked|writes|wrote)\s*(?:\([^)]*\))?\s*:?\s*", "", s, flags=re.I)
    s = re.sub(r"^The operator's\b", "Your", s)
    s = re.sub(r"^The operator\b", "You", s)
    return _cap(_cut_words(_sentence(s), 12))


def event_text(e) -> str:
    """An event's text for a list (the dashboard's feed and last-event line, q log): a step line's words
    rather than its stored JSON; secrets masked."""
    text = e["text"] or ""
    if e["kind"] == "step":
        try:
            d = json.loads(text)
            doc = d.get("doc") if isinstance(d.get("doc"), dict) else None
            text = d.get("title", "") + (f" — {d['why']}" if d.get("why") else "") + (f" ({doc['label']})" if doc else "")
        except (ValueError, AttributeError, TypeError):
            pass
    elif e["kind"] == "slash":  # #80: a dashboard slash command and the first line of its answer
        import opq_slash
        text = opq_slash.event_line(text)
    return mask(text)


# #64: a task's box goes to Varys (to-godfather); Varys passes it on to the live session (steered), tagged
STEER_TAG = "[from the operator, via Varys]"
OPERATOR_WORDS = {"to-godfather", "steered"}  # q show prints these in full: Varys acts on them
TIMELINE_HIDDEN = {"dashboard", "now", "set", "planner-started", "worker-resumed", "nudged", "just-do-it", "triaged",
                   "priority", "order", "told", "premise", "poked", "waiting"}  # (#134's "page" is handled: it goes under Made)
_STARTS = {"planner-started", "worker-started", "worker-resumed", "started"}


def task_premise(con, t) -> str:
    row = con.execute("SELECT text FROM events WHERE task_id=? AND kind='premise' ORDER BY id DESC LIMIT 1", (t["id"],)).fetchone()
    if row and row["text"].strip():
        return mask(row["text"].strip())
    # no premise written (an older task): the plan's "What" (the summary, or the latest plan whose summary
    # starts with it, since a revision's summary often just says what changed), else the request
    what = re.compile(r"^\s*\**What\**\s*[:—-]\s*")
    texts = [t["plan_summary"] or ""] + [r["text"] for r in con.execute(
        "SELECT text FROM events WHERE task_id=? AND kind='planned' ORDER BY id DESC", (t["id"],))]
    for s in texts:
        if what.match(s or ""):
            return mask(_cut_words(_sentence(what.sub("", s.strip())), STEP_CAPS["premise"]))
    return mask(_cut_words(t["body"] or t["title"], STEP_CAPS["premise"]))


def task_timeline(con, tid) -> dict:
    t = get_task(con, tid)
    evs = con.execute("SELECT id, at, kind, actor, text FROM events WHERE task_id=? ORDER BY at, id", (t["id"],)).fetchall()
    first_step = next((e["at"] for e in evs if e["kind"] == "step"), None)
    # a planner's older notes: its plan holds that detail, so only a planner still at work shows its latest
    planner_notes = [e["id"] for e in evs if e["kind"] == "progress" and (e["actor"] or "").startswith("planner")]
    live_note = planner_notes[-1] if planner_notes and t["status"] == "planning" else None
    last_planned = max((e["id"] for e in evs if e["kind"] == "planned"), default=None)
    out, made, seen_urls = [], [], set()
    plans = 0

    def add(e, who, title, why="", doc=None, full=None, **extra):
        x = {"at": e["at"], "who": who, "title": title, "why": why or ""}
        if doc:
            x["doc"] = doc
            if doc.get("url") and doc["url"] not in seen_urls and who == "work":
                seen_urls.add(doc["url"])
                made.append(doc)
        if full and full != title:
            x["full"] = full
        x.update(extra)
        out.append(x)

    for e in evs:
        k, actor, text = e["kind"], e["actor"] or "", e["text"] or ""
        mine = actor == "operator"
        if k in TIMELINE_HIDDEN:
            continue
        if k == "added":
            add(e, "you", "You asked for this", "no plan, just do it" if text.startswith("[just do it]") else "")
        elif k == "progress":
            if first_step is not None and e["at"] >= first_step:
                continue  # by then the worker writes step lines for the operator; these are Varys's
            if actor.startswith("planner") and e["id"] != live_note:
                continue
            title, why, doc, full = _note_line(text)
            add(e, "work", title or "Progress", why, doc, full)
        elif k == "page":  # #134: a page that opens here; listed under Made, no line of its own
            try:
                d = json.loads(text)
            except ValueError:
                continue
            url = "page:" + str(d.get("slug") or "")
            made[:] = [m for m in made if m.get("url") != url]
            made.append({"label": d.get("title") or d.get("slug"), "url": url})
            seen_urls.add(url)
        elif k == "step":
            try:
                d = json.loads(text)
            except ValueError:
                d = {"title": text}
            doc = d.get("doc") if isinstance(d.get("doc"), dict) else None
            add(e, "work", mask(d.get("title", "")), mask(d.get("why", "")), doc)
        elif k == "planned":
            plans += 1
            doc = {"label": "Plan", "target": "plan"} if e["id"] == last_planned and (t["plan_path"] or t["plan_summary"]) else None
            add(e, "work", "Wrote the plan" if plans == 1 else "Revised the plan", "" if plans == 1 else f"version {plans}", doc)
        elif k == "revise":
            add(e, "you", "You asked for changes", "“" + _cut_words(mask(text), 12) + "”" if text.strip() else "")
        elif k == "note":
            if mine:
                add(e, "you", "Your note", _cut_words(mask(text), 12))
            else:
                add(e, "queue", "Varys's note", _cut_words(mask(re.sub(r"^\s*godfather\s*:\s*", "", text, flags=re.I)), 12))
        elif k == "approved-plan":
            add(e, "you", "You approved the plan", _cut_words(mask(text), 12))
        elif k == "declined-plan":
            add(e, "you", "You turned down the plan", _cut_words(mask(text), 12))
        elif k == "launch-failed" or (k == "requeued" and "didn't start" in text):
            why = _launch_why(text)
            prev = out[-1] if out else None
            if prev and prev.get("_launch") == why:
                prev["_n"] += 1
                prev["title"] = f"Couldn't start ({prev['_n']} tries)"
                continue
            add(e, "queue", "Couldn't start", why, _launch=why, _n=1)
        elif k == "requeued":
            add(e, "queue", "Its session ended early", "back in the queue")
        elif k in ("worker-started", "started"):
            add(e, "queue", "Started work")
        elif k == "need":
            cat, _, action = text.partition(":")
            cat, action = cat.strip(), action.strip()
            while cat and action.lower().startswith(cat.lower() + ":"):
                action = action[len(cat) + 1:].strip()
            add(e, "work", "Needs you" if cat == "operator-only" else f"Needs your OK: {cat}", _cut_words(mask(action), 12))
        elif k == "parked":
            m = re.match(r"done except (\d+)", text)
            if m:
                n = int(m.group(1))
                add(e, "work", "Stopped, waiting on you", f"{n} step{'s' if n != 1 else ''} need{'' if n != 1 else 's'} you")
            else:
                _, _, doc, full = _note_line(text)
                add(e, "work", "Stopped, waiting on you", _cut_words(_sentence(_URL.sub("", mask(text))), 12), doc, full)
        elif k == "answered":
            add(e, "you", "You answered" if mine else "Varys answered", _answer_why(text))
        elif k == "to-godfather":  # #64: the task's box; a reply (#297) by its words, what it answers is in its full text
            import opq_chat
            add(e, "you" if mine else "queue", "You told Varys" if mine else f"{actor.split('#')[0].capitalize()} told Varys",
                "“" + _cut_words(mask(opq_chat.split_reply(text)[1]), 10) + "”")
        elif k == "steered":
            add(e, "queue", "Varys passed it on" if actor.startswith("godfather") else "You told it directly",
                "at its next step: “" + _cut_words(mask(text), 8) + "”")
        elif k == "approved":
            m = re.match(r"(\d+) step", text)
            n = int(m.group(1)) if m else 0
            add(e, "you", f"You approved {n} steps" if n > 1 else "You approved the step" if n == 1 else "You approved the steps",
                "" if m else _cut_words(mask(text), 12))
        elif k == "answered-prompt":  # #43: "Yes: Delete the page …"
            word, _, what = text.partition(": ")
            add(e, "you", f"You said {_cut_words(mask(word), 4)}", _cut_words(mask(what), 14))
        elif k == "declined":
            add(e, "you", "You declined", _cut_words(mask(text), 12))
        elif k == "dropped":
            add(e, "you", "Dropped", _cut_words(mask(text), 12))
        elif k == "hold":
            add(e, "you", "Put on hold", _cut_words(mask(text), 12))
        elif k == "release":
            if mine or actor == "godfather":
                add(e, "you", "Released from hold", _cut_words(mask(text), 12))
            else:  # the tick: what the hold waited for stopped (#20)
                add(e, "queue", "Released from hold", _cut_words(mask(text), 12))
        elif k == "redo":
            add(e, "you", "You sent it back" if any(x["kind"] == "sent-back" and abs(x["at"] - e["at"]) < 5 for x in evs)
                else "You asked for a redo", _cut_words(mask(text), 12))
        elif k == "sent-back":
            pass  # #374: the redo beside it says it
        elif k == "done-check":
            first = text.strip().splitlines()[0] if text.strip() else ""
            add(e, "work", "Waiting on you: done?", _cut_words(mask(_URL.sub("", first)), 12),
                {"label": "Report", "target": "report"} if t["report"] else None)
        elif k == "done-approved":
            if actor.startswith("godfather"):  # #440: on their word; the quote is the text (not cut by words: it is the proof)
                add(e, "queue", "Varys marked it done, on your word", mask(text)[:240])
            else:
                add(e, "you", "You approved it as done", _cut_words(mask(text), 12))
        elif k == "reviewed":
            add(e, "you", "You marked it OK", _cut_words(mask(text), 12))
        elif k == "worktree":  # #52: "Removed 2 work folders\n52 MB freed; branches kept"
            title, _, why = text.partition("\n")
            add(e, "queue", title, mask(why))
        elif k == "wake":
            add(e, "you", "You set a wake-up", _cut_words(mask(text), 12))
        elif k == "wake-cleared":
            add(e, "you", "You cleared the wake-up")
        elif k == "wake-expired":
            add(e, "queue", "Stopped watching Slack", _cut_words(mask(re.sub(r"^stopped watching Slack for ", "", text)), 12))
        elif k == "woke":
            m = re.match(r"the time came \(([^)]*)\):\s*(.*)", text)
            who = re.match(r"(.{1,40}?) wrote on Slack", text)
            if m:
                add(e, "queue", "Woke up: the time came", m.group(2))
            elif who:
                add(e, "you", f"Woke up: {who.group(1)} wrote", _cut_words(mask(_URL.sub("", text[who.end():]).strip(" :()")), 12))
            else:
                add(e, "queue", "Woke up", _cut_words(mask(text), 12))
        elif k == "done":
            doc = {"label": "Report", "target": "report"} if t["report"] else None
            first = text.strip().splitlines()[0] if text.strip() else ""
            add(e, "work", "Finished", _cut_words(mask(_URL.sub("", first)), 12), doc)
        else:
            add(e, "queue", k, _cut_words(mask(text), 12))

    if t["status"] == "parked" and out and out[-1]["title"] == "Stopped, waiting on you":
        out.pop()  # the window ends with where it stopped, which says this in full
    if t["status"] in ("running", "planning"):
        last_start = max((e["at"] for e in evs if e["kind"] in _STARTS), default=None)
        work = [x for x in out if x["who"] == "work"]
        if work and (last_start is None or work[-1]["at"] >= last_start):
            work[-1]["state"] = "now"
        elif last_start is not None:
            out.append({"at": last_start, "who": "work", "title": "Planning it" if t["status"] == "planning" else "Working on it",
                        "why": "", "state": "now"})
    for x in out:
        x.pop("_launch", None)
        x.pop("_n", None)
        x["title"], x["why"] = _cut(x["title"], 70), _cut(x["why"], 120)  # nothing runs past a line
    if any(str(m.get("url", "")).startswith("page:") for m in made):  # #134: where a page of this task is served
        import opq_pages
        pages = {p["slug"]: p for p in opq_pages.task_pages(con, t["id"])}
        for m in made:
            p = pages.get(str(m.get("url", ""))[5:]) if str(m.get("url", "")).startswith("page:") else None
            if p:
                m["page"] = {"src": opq_pages.page_url(t["id"], p), "entry": p["entry"], "title": p["title"], "slug": p["slug"]}
        made = [m for m in made if not str(m.get("url", "")).startswith("page:") or m.get("page")]
    return {"premise": task_premise(con, t), "made": made, "entries": out}


# ── waking a waiting task ─────────────────────────────────────────────────────────────────────
# A task on hold (not started yet) or parked (waiting on the operator) can wake on a condition: a time,
# or a Slack message from a named person about it, or both (whichever comes first). On hold, either one
# puts it back in the queue. Parked, a Slack message resumes it with the message handed over (that's what
# it was waiting for); a time only reminds the operator, since the decision is still theirs. The tick
# fires times and ends Slack watches after SLACK_WATCH_DAYS; Varys does the Slack check, since only it
# can read the operator's Slack, asked at most every SLACK_CHECK_EVERY seconds (q woke / q wake --checked).
SLACK_CHECK_EVERY = 1800  # the default; SLACK_CHECK_EVERY_MIN in the settings changes it (#43, slack_check_every)
SLACK_WATCH_DAYS = 7
_UNITS = (("minutes", "m"), ("minute", "m"), ("mins", "m"), ("min", "m"), ("hours", "h"), ("hour", "h"),
          ("hrs", "h"), ("hr", "h"), ("days", "d"), ("day", "d"))


def parse_wake_time(in_: str | None, at: str | None, ref: float | None = None) -> float:
    """'5h' / '90m' / '1d3h' from now, or 'YYYY-MM-DD HH:MM' / 'HH:MM' (the next one). ValueError says why."""
    ref = globals()["now"]() if ref is None else ref
    if in_:
        s = in_.strip().lower().replace(" ", "")
        for word, unit in _UNITS:
            s = s.replace(word, unit)
        if not re.fullmatch(r"(?:\d+(?:\.\d+)?[dhm])+", s):
            raise ValueError(f"--in takes a length like 5h, 90m, 2d or 1d3h, not {in_!r}")
        secs = sum(float(n) * {"d": 86400, "h": 3600, "m": 60}[u] for n, u in re.findall(r"(\d+(?:\.\d+)?)([dhm])", s))
        return ref + secs
    if at:
        s = at.strip()
        for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M"):
            try:
                ts = time.mktime(time.strptime(s, fmt))
            except ValueError:
                continue
            if ts <= ref:
                raise ValueError(f"{s} has already passed")
            return ts
        m = _HHMM.match(s)
        if m:
            minute = int(m.group(1)) * 60 + int(m.group(2))
            ts = _at_minute(ref, minute)
            return ts if ts > ref else _at_minute(ref, minute, 1)
        raise ValueError(f"--at takes 'YYYY-MM-DD HH:MM' or 'HH:MM', not {at!r}")
    raise ValueError("say when: --in 5h, or --at 'YYYY-MM-DD HH:MM'")


def get_wake(t) -> dict | None:
    try:
        w = json.loads(t["wake"]) if t["wake"] else None
    except (ValueError, IndexError, KeyError):
        return None
    return w if isinstance(w, dict) and (w.get("at") or w.get("slack")) else None


def set_wake(con, tid, w: dict | None):
    keep = w and (w.get("at") or w.get("slack"))
    con.execute("UPDATE tasks SET wake=? WHERE id=?", (json.dumps(w) if keep else None, tid))


def _when(ts) -> str:
    return time.strftime("%a %-d %b %H:%M", time.localtime(ts))


def wake_text(w: dict | None) -> str:
    if not w:
        return ""
    parts = []
    if w.get("at"):
        parts.append(f"at {_when(w['at'])}")
    sl = w.get("slack")
    if sl:
        parts.append(f"when {sl['from']} messages you on Slack about {sl['about']} "
                     f"(watching until {time.strftime('%a %-d %b', time.localtime(sl['until']))})")
    return " or ".join(parts)


def wake_waiting(t) -> bool:
    return t["status"] == "parked" or (t["status"] in WAITING and bool(t["held"]))


def _park_line(con, t) -> str:
    reason = (t["park_reason"] or "").strip()
    if reason and not reason.startswith("Waiting on the operator to approve:"):
        return _cut(reason, 300)
    n = con.execute("SELECT category, action FROM needs WHERE task_id=? AND status='open' ORDER BY id LIMIT 1", (t["id"],)).fetchone()
    return _cut(f"{n['category']}: {n['action']}", 300) if n else "it waits on your answer"


def fire_wakes(con, now: float | None = None, tell=None) -> list[str]:
    """The tick's part: fire times that came, end Slack watches past their days, and drop the condition
    of a task that stopped waiting some other way (answered, released, dropped by hand)."""
    ts = globals()["now"]() if now is None else now
    tell = tell or tell_operator
    log = []
    for t in con.execute("SELECT * FROM tasks WHERE wake IS NOT NULL").fetchall():
        w, tid = get_wake(t), t["id"]
        if not w or not wake_waiting(t):
            set_wake(con, tid, None)
            continue
        sl = w.get("slack")
        if sl and sl.get("until", 0) <= ts:
            w["slack"] = None
            event(con, tid, "wake-expired", f"stopped watching Slack for {sl['from']}: {SLACK_WATCH_DAYS} days passed with no message", "dispatcher")
            front_add(con, f"the Slack watch on #{tid} ({t['title'][:60]}) for {sl['from']} ended after {SLACK_WATCH_DAYS} days with no "
                      f"message; it is still {'parked' if t['status'] == 'parked' else 'on hold'}. Tell the operator in one line.",
                      task_id=tid, kind="watch-ended", at=ts)
            log.append(f"#{tid}: Slack watch for {sl['from']} ended")
        if w.get("at") and w["at"] <= ts:
            when = _when(w["at"])
            w["at"] = None
            if t["status"] == "parked":
                line = _park_line(con, t)
                text = (f"⏰ Reminder you set: #{tid} {t['title'][:80]} is still waiting on you. {line}\n"
                        "Answer it on the dashboard, or tell Varys.")
                if tell(text):
                    event(con, tid, "woke", f"the time came ({when}): reminded you on Slack", "dispatcher")
                else:
                    front_add(con, f"a reminder the operator set for {when}: #{tid} {t['title'][:60]} is still waiting on them "
                              f"({line[:200]}). Remind them in one line.", urgent=True, task_id=tid, source="reminder",
                              kind="reminder", at=ts)
                    event(con, tid, "woke", f"the time came ({when}): Varys reminds you", "dispatcher")
                log.append(f"#{tid}: reminded the operator ({when})")
            else:
                update(con, tid, held=0)
                event(con, tid, "woke", f"the time came ({when}): back in the queue", "dispatcher")
                log.append(f"#{tid}: released ({when})")
                w = None
        set_wake(con, tid, w)
    return log


def slack_check_every(cfg: dict | None = None) -> int:
    """How often Varys is asked to look for a watched Slack message, in seconds (SLACK_CHECK_EVERY_MIN, 5 at least)."""
    try:
        return max(5, int(float((cfg or config()).get("SLACK_CHECK_EVERY_MIN") or SLACK_CHECK_EVERY / 60))) * 60
    except ValueError:
        return SLACK_CHECK_EVERY


def slack_checks_due(con, now: float | None = None, every: int | None = None) -> list:
    ts = globals()["now"]() if now is None else now
    every = slack_check_every() if every is None else every
    due = []
    for t in con.execute("SELECT * FROM tasks WHERE wake IS NOT NULL ORDER BY id").fetchall():
        w = get_wake(t)
        if w and w.get("slack") and wake_waiting(t) and w["slack"].get("until", 0) > ts and ts - (w.get("asked_at") or 0) >= every:
            due.append((t, w))
    return due


def mark_asked(con, tid, now: float | None = None):
    t = get_task(con, tid)
    w = get_wake(t)
    if w:
        w["asked_at"] = globals()["now"]() if now is None else now
        set_wake(con, tid, w)


def slack_woke(con, tid, who: str, msg: str, link: str | None = None, front: bool = False) -> str:
    """The Slack message a task was waiting for came (q woke; #222: the tick's own look). Parked: it resumes with the
    message, waiting in Up next for its turn. On hold: released, the message added to its brief. front: the operator
    hears it from Varys (the back office's find, or the tick's). Returns "resumed" or "released"."""
    t = get_task(con, tid)
    link_s = f" ({link})" if link else ""
    set_wake(con, tid, None)
    note = f"{who} wrote on Slack{link_s}: “{msg}”"
    if front:  # #62: a watch that fires is the operator's to hear, once
        front_add(con, f"#{tid} ({t['title'][:60]}): {who} wrote on Slack: “{msg[:200]}”{link_s}; "
                  + ("the task resumes with it" if t["status"] == "parked" else "it is back in the queue")
                  + ". Tell the operator in one line.", task_id=tid, source="backoffice" if os.environ.get("OPQ_ROLE") == "backoffice" else "slack-watch",
                  kind="watch-fired")
    if t["status"] == "parked":
        update(con, tid, status="ready", resume_prompt=f"{note}\n\nThat is what this task was waiting for. Carry on from where you "
               "stopped, and finish with q done (or q park if you're blocked again).", park_reason=None, nudged_at=None, carry_on=None)
        event(con, tid, "woke", note[:300])
        return "resumed"
    body = (t["body"] or "").rstrip() + f"\n\n[{who} on Slack, {time.strftime('%d %b %H:%M')}{link_s}]\n{msg}"
    update(con, tid, held=0, body=body)
    event(con, tid, "woke", note[:300])
    return "released"


# ── Needs you, as decisions (#43) ─────────────────────────────────────────────────────────────
# One row per task: the ask in ten words or
# fewer, a kind, a risk word, one button; four facts behind a tap (who it touches, what yes does, where to see
# it, how to undo); commands, paths and history behind "Full details". Kept from the operator, one tap away:
# steps on dropped tasks and steps a newer one replaced (both closed by the queue), and a run's cleanup of its
# own scratch (left open, so nothing is decided for them). A task waiting on someone else's Slack message is
# "waiting on others". `q needs` and both dashboards draw the same rows (needs_view).
NEED_KINDS = ("question", "plan", "production", "data", "delete", "credential", "payment", "machine",
              "send", "share", "to-do", "other")
RISKS = ("none", "low", "contained", "wide")
RISK_RANK = {"wide": 3, "contained": 2, "low": 1, "none": 0}
CATEGORY_KIND = {"production": "production", "send": "send", "delete": "delete", "credentials": "credential",
                 "credential": "credential", "money": "payment", "payment": "payment", "machine": "machine", "data": "data", "sheet-edit": "data", "merge": "merge"}
NEED_PRIMARY = {"question": "Answer…", "plan": "Approve", "send": "Send", "share": "Share", "to-do": "Done"}
NEED_GROUP = {"question": 0, "send": 2, "share": 2, "to-do": 3}  # the rest (production, plans …) are 1
ASK_WORDS = 10


def ask_line(text: str, n: int = ASK_WORDS) -> str:
    """A short ask from a long one: its first line or sentence, at most n words."""
    s = (text or "").strip().splitlines()[0] if (text or "").strip() else ""
    s = _SENTENCE_END.split(s, 1)[0].strip()
    w = s.split()
    return " ".join(w) if len(w) <= n else " ".join(w[: n - 1]) + "…"


def need_kind(n) -> str:
    k = (_get(n, "kind") or "").strip()
    return k if k in NEED_KINDS else CATEGORY_KIND.get((_get(n, "category") or "").strip().lower(), "other")


_PATHS = re.compile(r"(?<![\w:/])(?:~|/)[^\s'\"`;|&<>()]+")


def scratch_cleanup(n) -> bool:
    """A step that only deletes a run's own scratch: every path it names is under the task's work folder
    (DATA_DIR/work/<id>) or the temp folder. Such a step stays open but is kept from the operator."""
    if need_kind(n) != "delete" or not _get(n, "task_id"):
        return False
    import tempfile
    roots = [os.path.normpath(str(DATA_DIR / "work" / str(_get(n, "task_id")))), os.path.normpath(tempfile.gettempdir())]
    c = get_card(n)  # #134: a delete card names its paths in --what, its command in --cmd
    said = " ".join(x for x in (_get(n, "action"), c.get("what"), c.get("cmd")) if x)
    paths = [os.path.normpath(os.path.expanduser(p)) for p in _PATHS.findall(said)]
    return bool(paths) and all(any(p == r or p.startswith(r + os.sep) for r in roots) for p in paths)


def tidy_needs(con) -> list[str]:
    """Close the open steps nobody can act on: those of a dropped task. (A replaced step closes when its
    replacement is recorded.) Run by the tick and by q drop."""
    out = []
    for r in con.execute("SELECT n.id, n.task_id FROM needs n JOIN tasks t ON t.id=n.task_id WHERE n.status='open' AND t.status='dropped'").fetchall():
        con.execute("UPDATE needs SET status='closed', closed_why='task dropped', decided_at=? WHERE id=?", (now(), r["id"]))
        out.append(f"need {r['id']} closed: #{r['task_id']} was dropped")
    return out


def _wait_from(t) -> str | None:
    w = get_wake(t)
    return (w.get("slack") or {}).get("from") if w else None


def credential_cards(con, cfg: dict | None = None, usage_by_acct: dict | None = None) -> list[dict]:
    """#163: Needs you's card for each account whose sign-in or token ends within the warning days, or is dead: what ends
    when, what stops, and the one button that renews it. "Later" hides a card until its next level (kv cred_later:<name>)."""
    import opq_seats
    cfg = cfg or config()
    out = []
    for a in accounts():
        u = (usage_by_acct or {}).get(a["name"]) or usage(a["dir"])
        c = credential(a["name"], a["dir"], u, cfg)
        if not c["level"]:
            continue
        mark = f"{c['kind']}:{int(c.get('expires_at') or 0)}:{c['level']}"
        if kv_get(con, f"cred_later:{a['name']}") == mark:
            continue
        name, token, when = a["name"], c["kind"] == "token", opq_seats.day_text(c["expires_at"]) if c.get("expires_at") else ""
        if c["level"] == "dead":
            head = ("Token · refused" if c.get("refused") else "Token · ended") if token else "Sign-in · ended"
            ask = (f"{name}'s token stopped working" if c.get("refused") else f"{name}'s one-year token has ended") if token \
                else f"{name}'s sign-in has ended"
            why = (("It was refused" + (f" at {time.strftime('%H:%M', time.localtime(c['refused']))}" if isinstance(c.get("refused"), (int, float)) else "")
                    + " (it may have been revoked). " if c.get("refused") else "") if token else "") \
                + f"Nothing new starts on {name}; running work carries on to its next step."
        else:
            left = opq_seats.left_text(c["days_left"])
            head = ("Token · " if token else "Sign-in · ") + f"{left} left"
            ask = (f"{name}'s one-year token ends " if token else f"{name}'s sign-in ends ") + (
                "tomorrow" if c["days_left"] is not None and c["days_left"] < 1.5 else when)
            why = ("Nothing new starts there after it ends. A new token takes one browser trip as the seat's account." if token
                   else "Sign-ins end 4 weeks after you sign in, however much they're used. Sign in again: one link, one code.")
        out.append({"key": f"a-{name}", "account": name, "kind": "account", "cred": c["kind"], "level": c["level"], "head": head,
                    "ask": ask, "why": why, "when": when, "urgent": c["level"] != "warn%g" % max(opq_seats.warn_days(cfg)),
                    "primary": {"label": "New token" if token else "Sign in again", "action": "renew"}, "mark": mark,
                    "godfather": name == cfg.get("GODFATHER_ACCOUNT")})
    out.sort(key=lambda x: ({"dead": 0, "warn1": 1}.get(x["level"], 2), x["account"]))
    return out


def need_row(n) -> dict:
    """One need as a row of its own: a loose one, a task's sheet edit (#51), or a merge beside its other steps (#102)."""
    c = get_card(n)
    return {"key": f"n{n['id']}", "task": None, "need": n["id"], "title": n["session"] or "a session", "status": "open",
            "prio": 2, "updated_at": n["created_at"], "kind": need_kind(n),
            "ask": n["ask"] or ask_line(n["action"]), "risk": n["risk"] if n["risk"] in RISK_RANK else None,
            "meta": [f"from {n['session'] or 'a session'}"], "primary": {"label": get_card(n).get("yes_label") or "Approve", "action": "need-approve"},
            "steps": 1, "touches": n["touches"], "yes_does": n["yes_does"], "undo": n["undo"],
            "preview": [n["preview"]] if n["preview"] else [], "cards": [need_card(n)],
            "text": f"{n['action']}\n\n{mask(c.get('details') or '')}".strip() if c.get("merge") else f"{n['category']}: {n['action']}"}


def needs_view(con) -> dict:
    """{rows, waiting, kept, low_risk, accounts}: what waits on the operator, one row per task (and per loose need), and
    #163's credential cards."""
    rows, waiting = [], []
    tasks = con.execute("SELECT * FROM tasks WHERE status IN ('plan_ready','parked','done_check') ORDER BY id").fetchall()
    open_needs: dict = {}
    for n in con.execute("SELECT * FROM needs WHERE status='open' ORDER BY id").fetchall():
        open_needs.setdefault(n["task_id"], []).append(n)
    kept_items, cleanup = [], 0
    for t in tasks:
        w = task_workspace(con, t)
        base = {"key": f"t{t['id']}", "task": t["id"], "need": None, "title": t["title"], "status": t["status"],
                "ws": {"name": w["name"], "colour": w["colour"]},
                "prio": prio_of(t), "updated_at": t["updated_at"], "touches": None, "yes_does": None, "undo": None,
                "preview": [], "meta": [], "steps": 0}
        if t["status"] == "done_check":  # #374: finished, waiting for the operator's OK: Approve done, or Send back with words
            dc = done_check_card(con, t)
            gone = [f"{x['text']}" for x in dc["left"]]
            rows.append({**base, "kind": "done", "ask": "Done? " + (dc["outcome"] or ask_line(t["title"])), "risk": None,
                         "meta": ([f"{dc['missing']} missing"] if dc["prod_missing"] else []) + ([f"{len(gone)} left"] if gone else []),
                         "primary": {"label": "Approve done", "action": "done-approve"}, "card": None, "done_check": dc,
                         "since": dc["since"], "text": dc["outcome"]})
            continue
        if t["status"] == "plan_ready":
            pc = plan_card(t)
            rows.append({**base, "kind": "plan", "ask": ask_line(t["title"]) if not pc else mask(pc.get("what") or t["title"]), "risk": None,
                         "meta": [f"size {t['size']}"] if t["size"] else [], "primary": {"label": "Approve", "action": "approve"},
                         "card": pc, "size": t["size"], "text": (t["plan_summary"] or "").strip()})
            continue
        ns = open_needs.get(t["id"], [])
        edits = [n for n in ns if n["category"] == "sheet-edit"]  # #51: each its own row and its own yes, never the task's Approve
        ns = [n for n in ns if n["category"] != "sheet-edit"]
        reason = (t["park_reason"] or "").strip()
        if reason.startswith("Waiting on the operator to approve:"):
            reason = ""
        merges = [n for n in ns if n["category"] == "merge"]  # #102: the task's own row when it waits for nothing else
        merge_why = {n["id"]: mask(f"{t['title']}. {n['action']}") for n in merges}
        if len(ns) > 1 or reason:
            edits, ns = edits + merges, [n for n in ns if n not in merges]
        rows += [{**need_row(n), "title": t["title"], "ws": base["ws"], "prio": base["prio"], "meta": [f"for #{t['id']}"],
                  **({"card": {"why": merge_why[n["id"]]}} if n["id"] in merge_why else {})} for n in edits]
        mine = [n for n in ns if not scratch_cleanup(n)]
        scratch = [n for n in ns if scratch_cleanup(n)]
        if scratch:
            cleanup += len(scratch)
            kept_items.append({"task": t["id"], "title": t["title"], "why": "scratch cleanup", "n": len(scratch),
                               "text": "\n".join(f"{n['category']}: {n['action']}" for n in scratch)})
        if edits and not ns and not reason:
            continue
        question = bool(reason) or not ns
        steps_text = "\n\n".join(f"{n['category']}: {n['action']}" for n in mine)
        if question:
            who = _wait_from(t)
            if who and not mine:
                waiting.append({"task": t["id"], "title": t["title"], "who": who, "since": t["finished_at"] or t["updated_at"]})
                continue
            if not mine and scratch and not reason:
                continue  # only its own cleanups wait: kept, one tap away
            qc = question_card(t)
            if qc:  # #134: the details are one tap away (their length here); the reason is the card's 30-word why
                qc["details_words"] = words(qc.pop("details", ""))
            rows.append({**base, "kind": "question", "ask": (t["ask"] or ask_line(reason or "It waits on your answer")),
                         "risk": "none", "meta": [f"blocks {len(mine)} step{'s' if len(mine) != 1 else ''} inside"] if mine else [],
                         "primary": {"label": "Answer…", "action": "answer"}, "steps": len(mine),
                         "card": qc, "why": mask(reason) if qc else None, "cards": [need_card(n) for n in mine],
                         "text": reason + (("\n\nAlso waiting on your OK:\n" + steps_text) if mine else "")})
            continue
        if not mine:
            continue
        head = mine[-1]
        kind = need_kind(head)
        risks = [n["risk"] for n in mine if n["risk"] in RISK_RANK]

        def pick(f):
            return next((n[f] for n in reversed(mine) if n[f]), None)
        action = re.sub(r"^\s*" + re.escape(head["category"] or "") + r"\s*:\s*", "", head["action"])
        rows.append({**base, "kind": kind, "ask": head["ask"] or ask_line(action),
                     "risk": max(risks, key=RISK_RANK.get) if risks else None,
                     "meta": [f"{len(mine)} steps inside"] if len(mine) > 1 else [],
                     "primary": {"label": (len(mine) == 1 and get_card(head).get("yes_label")) or NEED_PRIMARY.get(kind, "Approve"), "action": "approve"}, "steps": len(mine),
                     "touches": pick("touches"), "yes_does": pick("yes_does"), "undo": pick("undo"),
                     "preview": list(dict.fromkeys(n["preview"] for n in mine if n["preview"])),
                     "cards": [need_card(n) for n in mine], "text": steps_text,
                     **({"card": {"why": merge_why[head["id"]]}} if head["id"] in merge_why else {})})
    rows += [need_row(n) for n in open_needs.get(None, [])]
    rows.sort(key=lambda r: (r["prio"], NEED_GROUP.get(r["kind"], 1), -RISK_RANK.get(r["risk"], -1), r["updated_at"] or 0))
    week = now() - 7 * 86400
    closed = con.execute("SELECT n.*, t.title FROM needs n LEFT JOIN tasks t ON t.id=n.task_id WHERE n.status IN ('closed','replaced') "
                         "AND COALESCE(n.decided_at, n.created_at)>? ORDER BY n.id DESC", (week,)).fetchall()
    groups: dict = {}  # one line per task and reason: "#3 dropped task · task dropped (5)"
    for n in closed:
        why = "task dropped" if n["status"] == "closed" else "older version"
        g = groups.setdefault((n["task_id"], why), {"task": n["task_id"], "title": n["title"] or "", "why": why, "n": 0, "text": []})
        g["n"] += 1
        g["text"].append(f"{n['category']}: {n['action']}")
    for g in list(groups.values())[:20]:
        kept_items.append({**g, "text": "\n".join(g["text"][:10])})
    low = [r["task"] if r["task"] else f"n{r['need']}" for r in rows
           if r["kind"] not in ("question", "plan", "to-do", "merge") and r["risk"] in ("none", "low")]
    try:
        creds = credential_cards(con)
    except Exception:  # noqa: BLE001 — a credential read never takes Needs you down
        creds = []
    return {"rows": rows, "waiting": waiting, "low_risk": low, "accounts": creds,
            "kept": {"cleanup": cleanup, "dropped": sum(1 for n in closed if n["status"] == "closed"),
                     "replaced": sum(1 for n in closed if n["status"] == "replaced"), "items": kept_items}}


# ── While you were away (#43) ─────────────────────────────────────────────────────────────────
# A finished task is new
# until the operator has looked (tasks.seen_at, stamped only by them); Varys's own check is `reviewed`.
LIVE_WHERE = ("production", "staging", "branch", "none")
UNSEEN = "(seen_at IS NULL OR seen_at < COALESCE(finished_at, updated_at))"


def task_links(con, t, limit: int = 6) -> list[dict]:
    """The web addresses a task made: its step links, its published pages, then any in its report."""
    out, seen = [], set()

    def add(url, label=None, title=None):
        url = trim_url(url)
        if url in seen or not re.match(r"https?://", url):
            return
        seen.add(url)
        out.append({"url": url, "kind": link_kind(url), "label": label or link_label(url), "title": title})

    for e in con.execute("SELECT text FROM events WHERE task_id=? AND kind='step' ORDER BY id", (t["id"],)):
        try:
            d = json.loads(e["text"] or "{}")
        except ValueError:
            continue
        doc = d.get("doc") if isinstance(d, dict) else None
        if isinstance(doc, dict) and doc.get("url"):
            add(doc["url"], doc.get("label"))
    for a in con.execute("SELECT url, title FROM artifacts WHERE task_id=? AND url IS NOT NULL ORDER BY id", (t["id"],)):
        add(a["url"], None, a["title"])
    for u in _URL.findall(t["report"] or ""):
        add(u)
    return out[:limit]


def away_view(con) -> dict:
    """{items, since, seen_at, recent, also}: finished work the operator hasn't seen, oldest first, each with
    its one-line outcome, where it is live and the links it made; dropped ones are only mentioned."""
    rows = con.execute(f"SELECT * FROM tasks WHERE status IN ('done','dropped') AND {UNSEEN} "
                       "ORDER BY COALESCE(finished_at, updated_at), id").fetchall()
    items, dropped = [], []
    for t in rows:
        if t["status"] == "dropped":
            dropped.append(t["id"])
            continue
        rep = (t["report"] or "").strip()
        w = task_workspace(con, t)
        rc = get_card(t).get("report") or {}  # #134: the card's outcome and where, else the report's first line
        items.append({"id": t["id"], "title": t["title"], "finished_at": t["finished_at"] or t["updated_at"],
                      "ws": {"name": w["name"], "colour": w["colour"]},
                      "outcome": mask(rc["outcome"]) if rc.get("outcome") else
                      _cut_words(mask(_URL.sub("", _plain_part(rep.splitlines()[0])).strip(" :·-")), 16) if rep else "",
                      "carded": bool(rc), "where": rc.get("where") or [], "stages": rc.get("stages") or [],
                      "live": t["live"], "links": task_links(con, t), "account": t["session_account"] or t["account"],
                      "reviewed": t["reviewed"]})
    last = con.execute("SELECT max(seen_at) FROM tasks").fetchone()[0]
    recent = [{"id": r["id"], "title": r["title"], "seen_at": r["seen_at"],
               "outcome": mask((get_card(r).get("report") or {}).get("outcome") or "")
               or _cut_words(mask(_plain_part(((r["report"] or "").strip().splitlines() or [""])[0])), 16)}
              for r in con.execute(f"SELECT * FROM tasks WHERE status='done' AND seen_at>? AND NOT {UNSEEN} "
                                   "ORDER BY seen_at DESC LIMIT 3", (now() - 7200,))]
    nv = needs_view(con)
    kinds = [r["kind"] for r in nv["rows"]]
    return {"items": items, "since": min((i["finished_at"] for i in items), default=None), "seen_at": last, "recent": recent,
            "also": {"plans": kinds.count("plan"), "questions": kinds.count("question"),
                     "steps": len(kinds) - kinds.count("plan") - kinds.count("question"), "dropped": dropped}}


def unseen_ids(con) -> list:
    """Every finished or dropped task the operator hasn't seen: what the Finished list and the welcome-back cover."""
    return [r["id"] for r in con.execute(f"SELECT id FROM tasks WHERE status IN ('done','dropped') AND {UNSEEN} ORDER BY id")]


def mark_seen(con, ids=None, who: str = "operator") -> int:
    """Stamp seen_at on these tasks (None: everything finished and not yet seen). The operator does this, or a
    welcome-back that told them (#132)."""
    ts = now()
    if ids is None:
        ids = unseen_ids(con)
    ids = [int(i) for i in ids]
    for i in ids:
        con.execute("UPDATE tasks SET seen_at=? WHERE id=?", (ts, i))
    if ids:
        event(con, None, "seen", " ".join(f"#{i}" for i in ids), who)
    return len(ids)


def _plain_part(line: str) -> str:
    """A report line without its technical record: what comes before "Details:" (#59)."""
    return re.split(r"\s*\bDetails:", line or "", maxsplit=1)[0]


# Where finished work is, in the operator's language (#59): the Slack digest and Varys's welcome-back facts.
LIVE_WORDS = {"technical": {w: f"live: {w}" for w in ("production", "staging", "branch")},
              "plain": {"production": "live for everyone", "staging": "on the test site", "branch": "saved, not live yet"}}


def away_digest(con, person: str = "they", register: str | None = None) -> str:
    """The welcome-back line's facts, from the same rows the panel shows: what finished, where it is live,
    what waits on the operator. Empty when nothing is new. person="you" for the operator's own DM; the words
    follow the language level (technical: as before)."""
    a = away_view(con)
    if not a["items"] and not a["also"]["dropped"]:
        return ""
    reg = register or register_of()
    tech = reg == "technical"
    live_w = LIVE_WORDS["technical" if tech else "plain"]
    parts = []
    for i in a["items"][:8]:
        live = f" ({live_w[i['live']]})" if i["live"] in live_w else ""
        if i.get("where"):  # #134: the furthest stage it reached, from the card
            live = f" ({i['where'][-1]})"
        parts.append(f"#{i['id']} {_cut(i['title'], 50)}{live}" + (f": {i['outcome']}" if i["outcome"] else ""))
    more = len(a["items"]) - 8
    also = a["also"]
    step = "step" if tech else "decision"
    waits = [f"{n} {w}{'s' if n != 1 else ''}" for n, w in ((also["plans"], "plan"), (also["questions"], "question"), (also["steps"], step)) if n]
    obj = "you" if person == "you" else "them"
    head = f"Needs {obj}" if tech else f"Waiting on {obj}"
    return (f"{len(a['items'])} finished while {'you' if person == 'you' else 'they'} were away: " + "; ".join(parts)
            + (f"; and {more} more" if more > 0 else "")
            + (f". Dropped: {', '.join('#' + str(d) for d in also['dropped'])}" if also["dropped"] else "")
            + (f". {head}: {', '.join(waits)}" if waits else ""))


# ── the Slack DM while the operator is away (#134) ────────────────────────────────────────────
# Built from the card fields alone (the ask, the kind, the risk, approve-after; a plan's needs; a question's
# answers), never from a need's text, a plan summary or a park reason: commands, paths and database refs stay on
# this computer. A need written before #134 with no ask shows its task's title.
DM_KIND = {"production": ("production", "goes live"), "data": ("DB write", "changes data"), "send": ("send", "a message"),
           "share": ("share", "shares something"), "credential": ("credential", "a key"), "delete": ("delete", "deletes something"),
           "payment": ("payment", "a payment"), "machine": ("this machine", "this computer"), "to-do": ("your to-do", "your to-do"),
           "other": ("step", "a step"), "question": ("question", "a question")}
DM_RISK = {"none": "no risk", "low": "low risk", "contained": "can be undone", "wide": "reaches many people"}


def urgent_task(t) -> bool:
    """A task whose waiting step reaches the operator at once: "now", P0, or a fire."""
    return bool(t["now_flag"]) or prio_of(t) == 0 or t["stake"] == "fire"


def operator_dm(con, register: str | None = None, urgent_only: bool = False) -> dict | None:
    """{text, needs, tasks}: what the timer DMs the operator while they're away (urgent_only: the rest waits for a brief), from what nobody told them yet; None
    when there's nothing. The caller marks needs (needs.told_at) and tasks (tasks.told_at) told once it's sent."""
    tech = (register or register_of()) == "technical"
    lines, told_needs, told_tasks = [], [], []

    def two(head, sub):
        lines.append(f"• {head}" + (f"\n   {sub}" if sub else ""))

    for t in con.execute("SELECT * FROM tasks WHERE status='done_check' AND told_at IS NULL ORDER BY id").fetchall():
        if urgent_only and not urgent_task(t):
            continue
        dc = done_check_card(con, t)  # #374: from the card's words alone, like the rest of the DM
        two(f"#{t['id']} *Done? {mask(_cut(dc['outcome'] or t['title'], 70))}*",
            mask(("finished · " + (f"{dc['missing']} is missing" if dc["prod_missing"] else "waits for your OK"))))
        told_tasks.append(t["id"])
    for t in con.execute("SELECT * FROM tasks WHERE status='plan_ready' AND told_at IS NULL ORDER BY id").fetchall():
        if urgent_only and not urgent_task(t):
            continue
        c = get_card(t).get("plan") or {}
        sub = " · ".join(x for x in ((f"size {t['size']}" if t["size"] else ""),
                                     ("needs you: " + ", ".join(c["needs"])) if c.get("needs") else "") if x)
        two(f"#{t['id']} *Plan: {mask(_cut(t['title'], 70))}*", mask(sub))
        told_tasks.append(t["id"])
    for n in con.execute("SELECT n.*, t.title, t.now_flag, t.prio, t.stake FROM needs n LEFT JOIN tasks t ON t.id=n.task_id WHERE n.status='open' AND n.told_at IS NULL "
                         "AND (n.task_id IS NULL OR t.status='parked') ORDER BY n.id").fetchall():
        if urgent_only and not (n["task_id"] and urgent_task(n)):
            continue
        kind = need_kind(n)
        where = f"#{n['task_id']}" if n["task_id"] else f"need {n['id']}"
        ask = n["ask"] or (_cut(n["title"], 70) if n["task_id"] and n["title"] else "a step waits on your OK")
        c = get_card(n)
        sub = [DM_KIND.get(kind, DM_KIND["other"])[0 if tech else 1]]
        if n["risk"] in RISK_RANK:
            sub.append(n["risk"] if tech else DM_RISK[n["risk"]])
        if c.get("after"):
            sub.append(f"after {c['after']}")
        two(f"{where} *{mask(ask)}*", mask(" · ".join(sub)))
        told_needs.append(n["id"])
    for t in con.execute("SELECT * FROM tasks t WHERE status='parked' AND told_at IS NULL AND updated_at<? AND NOT EXISTS "
                         "(SELECT 1 FROM needs n WHERE n.task_id=t.id AND n.status='open') ORDER BY id", (now() - 900,)).fetchall():
        c = get_card(t).get("question") or {}
        ask = c.get("ask") or t["ask"] or _cut(t["title"], 70)
        opts = c.get("options") or []
        two(f"#{t['id']} *{mask(ask)}*", mask(DM_KIND["question"][0 if tech else 1] + (": " + " / ".join(opts) if opts else "")))
        told_tasks.append(t["id"])
    if not lines:
        return None
    first = (told_tasks + [None])[0] if not told_needs else con.execute("SELECT task_id FROM needs WHERE id=?", (told_needs[0],)).fetchone()[0]
    foot = (f"`q: approve {first}` · or the dashboard" if tech and first else "Reply to Varys in the Claude app, or use the dashboard.")
    n = len(lines)
    return {"text": f"Varys · {n} need{'s' if n == 1 else ''} you\n" + "\n".join(lines) + "\n" + foot,
            "needs": told_needs, "tasks": told_tasks}


# ── links in the chats (#43) ──────────────────────────────────────────────────────────────────
# Every http(s) address in a chat becomes a link; artifacts, PRs, Google files and videos also get a small
# card. Titles come only from what the queue already holds, never by opening claude.ai (those pages are
# private to the operator's login): the publish of the page in the same conversation (the title it was given,
# else the page's own <title>), a page read in the conversation (the title the read returned), a step's
# --doc label or a page `q artifact` published; else the kind ("Artifact", "PR #47").
_TRAIL = ".,;:!?*_'\"”’)]}>"
_ART_URL = re.compile(r"https://claude\.ai/(?:code/)?artifact/[A-Za-z0-9_-]+")
_GOOGLE = re.compile(r"(docs|drive|slides)\.google\.com/|\.google\.com/(spread|forms)")


def trim_url(u: str) -> str:
    """An address as written in prose, without the punctuation after it."""
    u = (u or "").strip()
    while u and u[-1] in _TRAIL:
        u = u[:-1]
    return u


def urls_in(text: str) -> list[str]:
    return list(dict.fromkeys(trim_url(u) for u in _URL.findall(text or "") if trim_url(u)))


def link_kind(url: str) -> str:
    u = url.lower()
    if _ART_URL.match(url):
        return "artifact"
    if re.search(r"github\.com/[^/]+/[^/]+/pull/\d+", u):
        return "pr"
    if re.search(r"github\.com/[^/]+/[^/]+/issues/\d+", u):
        return "issue"
    if _GOOGLE.search(u):
        return "google"
    if re.search(r"\.(mp4|webm|mov|m4v)(\?|#|$)", u) or re.search(r"(youtube\.com/watch|youtu\.be/|loom\.com/share|vimeo\.com/\d)", u):
        return "video"
    return "link"


GOOGLE_NAMES = (("/document", "Google Doc"), ("/spread", "Google Sheet"), ("/presentation", "Google Slides"), ("/forms", "Google Form"))


def link_label(url: str) -> str:
    k = link_kind(url)
    if k == "artifact":
        return "Artifact"
    if k == "video":
        return "Video"
    if k == "google":
        return next((name for part, name in GOOGLE_NAMES if part in url), "Drive file")
    return doc_label(url)


_TX_LINKS: dict = {}


def _page_title(path: str) -> str | None:
    """The <title> of a local page (a publish's file), read from its first 64 KB."""
    try:
        with open(os.path.expanduser(path), "rb") as f:
            head = f.read(65536).decode("utf-8", "replace")
    except OSError:
        return None
    m = re.search(r"<title[^>]*>(.*?)</title>", head, re.I | re.S)
    if not m:
        return None
    import html as _html
    t = re.sub(r"\s+", " ", _html.unescape(m.group(1))).strip()
    return t[:120] or None


def _links_line(off: int, raw: bytes, uses: dict, found: list) -> None:
    """One line: an Artifact call into uses (its id → (offset, input)); its result, a page published or read, into found
    as (the call's offset, url, {title, source}, published?)."""
    if b"Artifact" not in raw and b"tool_result" not in raw:
        return
    try:
        d = json.loads(raw.decode("utf-8", "replace"))
    except ValueError:
        return
    c = (d.get("message") or {}).get("content") if isinstance(d, dict) else None
    if not isinstance(c, list):
        return
    for b in c:
        if not isinstance(b, dict):
            continue
        if b.get("type") == "tool_use" and (b.get("name") == "Artifact" or str(b.get("name", "")).endswith("__Artifact")):
            uses[b.get("id")] = (off, b.get("input") or {})
        elif b.get("type") == "tool_result" and b.get("tool_use_id") in uses:
            at, inp = uses.pop(b["tool_use_id"])
            rc = b.get("content")
            txt = rc if isinstance(rc, str) else " ".join(x.get("text", "") for x in rc or [] if isinstance(x, dict))
            action = inp.get("action") or ("read" if inp.get("url") and not inp.get("file_path") else "publish")
            tur = d.get("toolUseResult") if isinstance(d.get("toolUseResult"), dict) else {}
            if action == "publish" and str(txt).startswith("Published"):
                m = _ART_URL.search(txt)
                if m:
                    title = (inp.get("title") or "").strip() or _page_title(inp.get("file_path") or "")
                    found.append((at, m.group(0), {"title": title, "source": "published in this chat"}, True))
            elif action == "read" and inp.get("url"):
                m = _ART_URL.match(inp["url"])
                rd = tur.get("read") if isinstance(tur.get("read"), dict) else {}
                title = rd.get("title") or tur.get("title")
                if m and title:
                    found.append((at, m.group(0), {"title": str(title)[:120], "source": "read in this chat"}, False))


def transcript_links(p: Path, tail_bytes: int = 4_000_000) -> dict:
    """{url: {title, source}} for the pages a conversation published or read with the Artifact tool, in its last
    tail_bytes. Reads only what was appended since the last call (#201), like transcript_rows."""
    st = p.stat()
    c, hit, key = _tx_cached(_TX_LINKS, (str(p), tail_bytes), st, lambda: {"tail": _TxTail(tail_bytes), "uses": {}, "found": []})
    if hit:
        return c["out"]
    fresh, lines, partial, edge = c["tail"].read(p, st)
    if fresh:
        c["uses"], c["found"] = {}, []
    for off, raw in lines:
        _links_line(off, raw, c["uses"], c["found"])
    # a call out of the window: its result counts for nothing (found is in the results' order, not always the calls')
    c["uses"] = {k: v for k, v in c["uses"].items() if v[0] > edge}
    c["found"] = [x for x in c["found"] if x[0] > edge]
    found = c["found"]
    if partial:
        found = found + []
        _links_line(*partial, dict(c["uses"]), found)
    out = {}
    for _, url, info, published in found:
        if published:
            out[url] = info
        else:
            out.setdefault(url, info)
    c["key"], c["out"] = key, out
    return out


_STEP_DOCS: dict = {}


def step_docs(con) -> dict:
    """{url: {label, title, task}} from every step's --doc and every page q artifact published; cached on the newest event."""
    top = con.execute("SELECT max(id) FROM events").fetchone()[0] or 0
    arts = con.execute("SELECT count(*), max(done_at) FROM artifacts").fetchone()
    key = (str(DB_PATH), top, arts[0], arts[1])
    if _STEP_DOCS.get("key") == key:
        return _STEP_DOCS["map"]
    out = {}
    for e in con.execute("SELECT task_id, text FROM events WHERE kind='step' AND text LIKE '%\"doc\"%' ORDER BY id"):
        try:
            d = json.loads(e["text"] or "{}")
        except ValueError:
            continue
        doc = d.get("doc") if isinstance(d, dict) else None
        if isinstance(doc, dict) and doc.get("url"):
            out[trim_url(doc["url"])] = {"label": doc.get("label"), "task": e["task_id"]}
    for a in con.execute("SELECT task_id, url, title FROM artifacts WHERE url IS NOT NULL"):
        out.setdefault(trim_url(a["url"]), {}).update({"title": a["title"], "task": a["task_id"]})
    _STEP_DOCS.update(key=key, map=out)
    return out


def link_map(con, texts, transcripts=()) -> dict:
    """{url: {kind, label, title?, source?}} for every address in these texts."""
    urls = []
    for t in texts:
        urls.extend(urls_in(t))
    if not urls:
        return {}
    found: dict = {}
    for p in transcripts:
        try:
            for u, v in transcript_links(Path(p)).items():
                found.setdefault(u, v)
        except OSError:
            continue
    docs = step_docs(con)
    out = {}
    for u in dict.fromkeys(urls):
        d = {"kind": link_kind(u), "label": link_label(u)}
        s = docs.get(u)
        if s:
            if s.get("label"):
                d["label"] = s["label"]
            if s.get("title"):
                d["title"] = s["title"]
            if s.get("task"):
                d["source"] = f"from a step on #{s['task']}"
        f = found.get(u)
        if f and f.get("title"):
            d["title"], d["source"] = f["title"], f["source"]
        out[u] = d
    return out


def godfather_links(lines: list | None = None) -> dict:
    p = godfather_transcript()
    lines = godfather_chat(150) if lines is None else lines
    return link_map(db(), [ln.get("text") or "" for ln in lines], [p] if p else [])


def _iso(ts: float) -> str:
    """A time as the transcripts write it (UTC, milliseconds, Z), so the two sort together."""
    return _dt.datetime.fromtimestamp(ts, _dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def backoffice_rows(con=None, days: float = 3, limit: int = 200) -> list[dict]:
    """What the back office did lately (#62), one row per item it was handed and that is done, for the chat's Back office
    fold: {id, at, text, what (its kind), task}. Built from its closed items, never from the operator's chat."""
    con = con or db()
    rows = con.execute("SELECT * FROM messages WHERE audience='back' AND handed_at IS NOT NULL AND delivered_at>? "
                       "AND COALESCE(via,'') NOT LIKE 'replaced%' ORDER BY delivered_at DESC LIMIT ?",
                       (now() - days * 86400, limit)).fetchall()
    return [{"id": f"bo-{m['id']}", "at": _iso(m["delivered_at"]), "text": mask(m["via"] or "done"), "what": m["kind"] or "item",
             "task": m["task_id"]} for m in reversed(rows)]


def godfather_activity(p, status) -> dict | None:
    """#453: what Varys is doing now while it works: {label, name, secs, n}, from the open tool call in its conversation file.
    The label is the terminal's own words for the step ("Sending Ali a message") when the screen shows one, else the file's."""
    if status != "busy" or not p:
        return None
    try:
        import opq_activity
        a = opq_activity.current(p)
        if not a:
            return None
        import opq_stuck
        scr = opq_stuck._screen(GODFATHER)
        w = opq_stuck.working(scr) if scr else None
        if w and w["doing"] and not opq_stuck.parse(scr):
            a["label"] = w["doing"]
        a["bg"] = bool(opq_stuck.background_hint(scr)) and not opq_stuck.parse(scr)  # the screen offers "run in background"
        return a
    except Exception:  # noqa: BLE001 — never lose the chat over a line about it
        return None


def godfather_chat_payload(limit: int = 150, since: str | None = None) -> dict:
    """What /api/chat returns: the state, the lines and the titles of the links in them; what the back office did
    meanwhile (#62: drawn as a folded row between turns, never as a turn of the chat); and (#65) queued: the messages
    Claude Code holds for Varys and hasn't read yet. With since (an ISO time: the dashboard has a message on its
    way from then), heard: the messages sent from then on that are further back than the lines, so a tab that was
    hidden a long while still finds its message."""
    gf = claude_in(GODFATHER)
    every = godfather_chat(None)
    lines = every[-limit:]
    p = godfather_transcript()
    try:
        office = backoffice_rows()
    except sqlite3.Error:
        office = []
    out = {"state": "down" if not gf else (gf.get("status") or "starting"), "context": godfather_context(),
           "lines": lines, "links": godfather_links(lines), "office": office,
           "queued": [untag_chat(t) for t in transcript_queued(p)] if p else []}
    if gf:  # #453: a dialog it can't pass itself, or a step that has run a long while (the screen is the only place it shows)
        try:
            import opq_stuck
            out["stuck"] = opq_stuck.look(GODFATHER, status=gf.get("status") or "starting")
            if out["stuck"] and out["stuck"].get("waiting"):
                out["stuck"]["waiting"]["going"] = opq_stuck.batch(GODFATHER)  # an allow-all on its way: {left, of}
        except Exception:  # noqa: BLE001 — never lose the chat over a screen that can't be read
            out["stuck"] = None
    out["activity"] = godfather_activity(p, gf.get("status") if gf else None)  # #453: the step running now, for the line under the chat
    if since:
        t0 = iso_to_ts(since)
        out["heard"] = [{"text": ln["text"], "at": ln["at"]} for ln in every[:-limit or None]
                        if ln["role"] in ("you", "queue") and t0 is not None and (iso_to_ts(ln.get("at")) or 0) >= t0]
    return out



# ── workspaces (#43) ──────────────────────────────────────────────────────────────────────────
# The operator, 6 Nov: every task ran in their one project folder, and "This needs to be an option." A workspace is a name, a folder and its defaults: what goes there (Varys picks
# by it), a preferred account (soft: first when it has room, never a block), a tracker (what the briefs say about
# beads), how changes are made (a worktree per task, a branch, in place) and a colour. Every task belongs to one;
# --dir still overrides its folder. The first is made on upgrade from the session tools' PROJECT_DIR (named by
# WORKSPACE_NAME, else the folder's name) and every task joins it. Adding one checks the folder and adds it to
# TRUST_DIRS, so Claude's "trust this folder?" is answered on every account. One queue: accounts, limits and the
# machine are shared.
WORKSPACES = """
CREATE TABLE IF NOT EXISTS workspaces (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL,
  folder TEXT NOT NULL,
  about TEXT,
  account TEXT,
  tracker TEXT NOT NULL DEFAULT 'none',
  changes TEXT NOT NULL DEFAULT 'worktree',
  colour TEXT,
  is_default INTEGER NOT NULL DEFAULT 0,
  archived INTEGER NOT NULL DEFAULT 0,
  created_at REAL NOT NULL
);
"""
# #134: the stages a finished task's work can be in, in order ("sandbox,staging,production"): a per-workspace setting,
# empty by default (then a report card has no Where row). Nothing project-specific is built in.
WORKSPACE_COLUMNS = {"stages": "TEXT"}
WS_TRACKERS = ("none", "beads")
WS_CHANGES = ("worktree", "branch", "in-place")
WS_PALETTE = ["#c2741f", "#5b6cd9", "#0f8f7e", "#b0447a", "#6b8e23", "#6b7079"]
CHANGES_TEXT = {
    "worktree": "Work in a git worktree of your own, on its own branch, before the first edit",
    "branch": "Work on a branch of your own before the first edit",
    "in-place": "Edit in place in this folder (nobody else works in it), committing as you go where it is a git repo",
}


def _first_workspace(con):
    cfg = config()
    folder = os.path.realpath(os.path.expanduser(project_dir()))
    name = (cfg.get("WORKSPACE_NAME") or "").strip() or os.path.basename(folder.rstrip("/")) or "Home"
    tracker = (cfg.get("PROJECT_TRACKER") or "none").strip().lower()
    cur = con.execute("INSERT INTO workspaces(name, folder, about, tracker, changes, colour, is_default, created_at) VALUES (?,?,?,?,?,?,1,?)",
                      (name, folder, "everything, unless another workspace fits better", tracker if tracker in WS_TRACKERS else "none",
                       "worktree", WS_PALETTE[0], now()))
    con.execute("UPDATE tasks SET workspace=? WHERE workspace IS NULL", (cur.lastrowid,))


def workspaces(con, archived: bool = False) -> list[dict]:
    q = "SELECT * FROM workspaces" + ("" if archived else " WHERE archived=0") + " ORDER BY is_default DESC, id"
    return [dict(r) for r in con.execute(q)]


def default_workspace(con) -> dict:
    r = con.execute("SELECT * FROM workspaces WHERE is_default=1 AND archived=0 ORDER BY id LIMIT 1").fetchone()
    if not r:
        _first_workspace(con)
        r = con.execute("SELECT * FROM workspaces WHERE is_default=1 ORDER BY id LIMIT 1").fetchone()
    return dict(r)


def find_workspace(con, key, archived: bool = False) -> dict | None:
    """By number or by name (any case)."""
    key = str(key or "").strip()
    if not key:
        return None
    if key.isdigit():
        r = con.execute("SELECT * FROM workspaces WHERE id=?" + ("" if archived else " AND archived=0"), (int(key),)).fetchone()
    else:
        r = con.execute("SELECT * FROM workspaces WHERE lower(name)=lower(?)" + ("" if archived else " AND archived=0") + " ORDER BY archived, id",
                        (key,)).fetchone()
    return dict(r) if r else None


def task_workspace(con, t) -> dict:
    wid = _get(t, "workspace")
    if wid:
        r = con.execute("SELECT * FROM workspaces WHERE id=?", (wid,)).fetchone()
        if r:
            return dict(r)
    return default_workspace(con)


def task_folder(con, t) -> str:
    return _get(t, "dir") or task_workspace(con, t)["folder"] or project_dir()


def workspace_texts(con, t) -> dict:
    """What a task's briefs say about its tracker and how it makes changes, from its workspace."""
    w = task_workspace(con, t)
    st = ws_stages(w)  # #134: the report card's Where, from the workspace's stages (none: no --where)
    return {**{f"TRACKER_{k}": v for k, v in TRACKERS.get(w["tracker"], TRACKERS["none"]).items()},
            "CHANGES": CHANGES_TEXT.get(w["changes"], CHANGES_TEXT["worktree"]),
            "WHERE": (f"--where {'|'.join(st)} (each stage it reached; repeat it) " if st else "")}


def trusted_folder(folder: str, cfg: dict | None = None, con=None) -> bool:
    """TRUST_DIRS, or inside a workspace's folder."""
    if under_trust_dirs(folder, cfg):
        return True
    f = os.path.realpath(os.path.expanduser(folder))
    for w in workspaces(con or db()):
        d = os.path.realpath(w["folder"])
        if f == d or f.startswith(d.rstrip("/") + "/"):
            return True
    return False


def _inside(a: str, b: str) -> bool:
    return a == b or a.startswith(b.rstrip("/") + "/")


def workspace_check(folder: str, con=None, exclude: int | None = None) -> dict:
    """What adding this folder as a workspace finds: {ok, why, folder, git, claude_md, trusted, inside}."""
    raw = (folder or "").strip()
    f = os.path.realpath(os.path.expanduser(raw)) if raw else ""
    out = {"ok": False, "why": "", "folder": f, "git": None, "claude_md": None, "trusted": None, "inside": None}
    if not raw:
        out["why"] = "give a folder"
        return out
    if not os.path.isdir(f):
        out["why"] = "the folder doesn't exist (or isn't a folder)"
        return out
    if f == "/":
        out["why"] = "/ is the whole computer: pick a project folder"
        return out
    if f == os.path.realpath(str(HOME)):
        out["why"] = "that is your home folder itself: pick a project folder inside it"
        return out
    try:
        if hasattr(os, "getuid") and os.stat(f).st_uid != os.getuid():
            out["why"] = "you don't own that folder"
            return out
    except OSError as e:
        out["why"] = f"can't read it: {e}"
        return out
    for w in workspaces(con or db()):
        if exclude and w["id"] == exclude:
            continue
        d = os.path.realpath(w["folder"])
        if f == d:
            out["why"], out["inside"] = f"it is already the folder of the workspace {w['name']!r}", w["name"]
            return out
        if _inside(f, d):
            out["why"], out["inside"] = f"it is inside the workspace {w['name']!r} ({d}): a task there can use --dir instead", w["name"]
            return out
        if _inside(d, f):
            out["why"], out["inside"] = f"the workspace {w['name']!r} is inside it", w["name"]
            return out
    g = subprocess.run(["git", "-C", f, "rev-parse", "--show-toplevel"], capture_output=True, text=True)
    if g.returncode == 0:
        br = subprocess.run(["git", "-C", f, "symbolic-ref", "--short", "HEAD"], capture_output=True, text=True).stdout.strip()
        org = subprocess.run(["git", "-C", f, "remote", "get-url", "origin"], capture_output=True, text=True).stdout.strip()
        out["git"] = {"branch": br or "(detached)", "origin": re.sub(r"//[^/@]*@", "//", org)}  # no credentials in a URL
    out["claude_md"] = os.path.isfile(os.path.join(f, "CLAUDE.md"))
    out["trusted"] = under_trust_dirs(f)
    out["ok"] = True
    return out


def _ws_fields(con, fields: dict, exclude: int | None = None) -> dict:
    out = {}
    if "name" in fields:
        n = (fields["name"] or "").strip()
        if not n or len(n) > 40:
            raise ValueError("a name of 1 to 40 characters")
        other = find_workspace(con, n)
        if n.isdigit():
            raise ValueError("a name with a letter in it (numbers are the workspaces' ids)")
        if other and other["id"] != exclude:
            raise ValueError(f"there is already a workspace called {other['name']!r}")
        out["name"] = n
    if fields.get("account"):
        if fields["account"] not in [a["name"] for a in accounts()]:
            raise ValueError(f"no account called {fields['account']!r}")
        out["account"] = fields["account"]
    elif "account" in fields:
        out["account"] = None
    for k, allowed in (("tracker", WS_TRACKERS), ("changes", WS_CHANGES)):
        if fields.get(k):
            if fields[k] not in allowed:
                raise ValueError(f"{k} is one of {', '.join(allowed)}")
            out[k] = fields[k]
    if fields.get("colour"):
        if not re.match(r"^#[0-9a-fA-F]{6}$", fields["colour"]):
            raise ValueError("a colour as #rrggbb")
        out["colour"] = fields["colour"].lower()
    if "about" in fields:
        out["about"] = (fields["about"] or "").strip()[:200] or None
    if "stages" in fields:
        st = parse_stages(fields["stages"])
        out["stages"] = ",".join(st) or None
    return out


def parse_stages(v) -> list[str]:
    """A workspace's stages from "sandbox, staging, production" (or a list): lower-case words, in order, at most 6.
    "none" or empty clears them. ValueError says what's wrong."""
    if isinstance(v, (list, tuple)):
        items = [str(x) for x in v]
    else:
        items = re.split(r"[,\s]+", str(v or "").strip())
    items = [x.strip().lower() for x in items if x.strip()]
    if items in ([], ["none"]):
        return []
    if len(items) > 6:
        raise ValueError("at most 6 stages")
    for x in items:
        if not re.match(r"^[a-z][a-z0-9-]{0,19}$", x):
            raise ValueError(f"a stage is one short word (letters, digits, -): not {x!r}")
    if len(set(items)) != len(items):
        raise ValueError("each stage once")
    return items


def ws_stages(w) -> list[str]:
    try:
        return parse_stages(_get(w, "stages") or "") if w else []
    except ValueError:
        return []


def add_workspace(con, name: str, folder: str, who: str | None = None, **fields) -> dict:
    """Check the folder, store it, trust it on every account. ValueError says why not."""
    c = workspace_check(folder, con)
    if not c["ok"]:
        raise ValueError(c["why"])
    f = _ws_fields(con, {"name": name, **fields})
    n = con.execute("SELECT count(*) FROM workspaces").fetchone()[0]
    cur = con.execute("INSERT INTO workspaces(name, folder, about, account, tracker, changes, colour, created_at) VALUES (?,?,?,?,?,?,?,?)",
                      (f["name"], c["folder"], f.get("about"), f.get("account"), f.get("tracker", "none"), f.get("changes", "worktree"),
                       f.get("colour") or WS_PALETTE[n % len(WS_PALETTE)], now()))
    if f.get("stages"):
        con.execute("UPDATE workspaces SET stages=? WHERE id=?", (f["stages"], cur.lastrowid))
    if not under_trust_dirs(c["folder"]):  # answered on every account, so no task stops at "trust this folder?"
        set_config("TRUST_DIRS", ",".join(csv(config().get("TRUST_DIRS") or "") + [c["folder"]]))
    event(con, None, "workspace", f"added {f['name']!r}: {c['folder']}", who)
    return {**dict(con.execute("SELECT * FROM workspaces WHERE id=?", (cur.lastrowid,)).fetchone()), "check": c}


def update_workspace(con, key, who: str | None = None, **fields) -> dict:
    w = find_workspace(con, key)
    if not w:
        raise ValueError(f"no workspace {key!r}")
    f = _ws_fields(con, fields, exclude=w["id"])
    if f:
        con.execute(f"UPDATE workspaces SET {', '.join(k + '=?' for k in f)} WHERE id=?", (*f.values(), w["id"]))
        event(con, None, "workspace", f"{w['name']!r}: " + ", ".join(f"{k} {w.get(k)!r} → {v!r}" for k, v in f.items()), who)
    return find_workspace(con, w["id"])


def set_default_workspace(con, key, who: str | None = None) -> dict:
    w = find_workspace(con, key)
    if not w:
        raise ValueError(f"no workspace {key!r}")
    con.execute("UPDATE workspaces SET is_default=CASE WHEN id=? THEN 1 ELSE 0 END", (w["id"],))
    event(con, None, "workspace", f"{w['name']!r} is the default", who)
    return find_workspace(con, w["id"])


def remove_workspace(con, key, who: str | None = None) -> dict:
    """Only with no open tasks; the default stays. Finished tasks keep its name (it's archived, not deleted)."""
    w = find_workspace(con, key)
    if not w:
        raise ValueError(f"no workspace {key!r}")
    if w["is_default"]:
        raise ValueError(f"{w['name']!r} is the default: make another the default first")
    n = con.execute("SELECT count(*) FROM tasks WHERE workspace=? AND status NOT IN ('done','dropped')", (w["id"],)).fetchone()[0]
    if n:
        raise ValueError(f"{w['name']!r} has {n} open task(s): finish, drop or move them first (q set <id> workspace=<other>)")
    con.execute("UPDATE workspaces SET archived=1 WHERE id=?", (w["id"],))
    event(con, None, "workspace", f"removed {w['name']!r} (its finished tasks keep the name)", who)
    return w



# ── schedules (#43) ───────────────────────────────────────────────────────────────────────────
# One table, run by the 3-minute tick (no unit per job).
# Kinds: ask Varys (a prompt in its session; it records the answer with q sched result), a check (a small-model
# `claude -p`, its answer in one line), a command (through the gate: one it would stop is refused), a reminder (a Slack
# DM, else Varys says it), a Slack watch (#222: one search in the tick with the Slack key, opq_slack, and a small
# model only to judge a message that isn't plainly it; with no key, the back office does the search as before). When:
# every N minutes (5 at least), daily or on weekdays at a time, or once. Noise: each tells the
# operator on change (the default; the first result is the baseline), always, or never; #109: a Slack watch's finding,
# its first too, goes to Varys's "for you" list (one already told isn't told again), never the bot DM. It ends at
# a date, when its task ends, after firing once, or never; three failures in a row pause it. Task wake-ups (q wake)
# and the Slack watcher are listed alongside.
SCHEDULES = """
CREATE TABLE IF NOT EXISTS schedules (
  id INTEGER PRIMARY KEY,
  what TEXT NOT NULL,
  kind TEXT NOT NULL,
  action TEXT,
  every_min INTEGER,
  at_time TEXT,
  days TEXT,
  next_at REAL,
  tell TEXT NOT NULL DEFAULT 'change',
  until_kind TEXT NOT NULL DEFAULT 'never',
  until_at REAL,
  task_id INTEGER,
  status TEXT NOT NULL DEFAULT 'on',
  fails INTEGER NOT NULL DEFAULT 0,
  last_at REAL,
  last_result TEXT,
  last_changed_at REAL,
  created_at REAL NOT NULL,
  created_by TEXT
);
"""
# #109: a Slack watch's window starts where its last answered look began (answered_at), not at its last run: a run nobody
# looked at (the back office down) must not move it on. last_told: the finding the operator last heard, so an
# overlapping look's repeat isn't told twice.
SCHEDULE_COLUMNS = {
    "answered_at": "REAL",
    "last_told": "TEXT",
    # #222: a Slack watch looked for in the tick (opq_slack): the messages already seen ("<channel>:<ts>", 49 hours), so an
    # overlapping look tells none twice; and how its last look was done (a search, no model; or with one small-model call)
    "slack_seen": "TEXT",
    "look_how": "TEXT",
    "cal_event": "TEXT",  # #346: a one-off reminder's event on the operator's Google Calendar (opq_cal)
}
# On the upgrade that adds answered_at: each schedule's last look answered with q sched result (its back-office item
# closed as "Schedule #N …"), from when it was handed. Without it every watch's first look after the upgrade would reach
# 48 hours back and bring up again what the bot DM already said. A look replaced or given up unanswered doesn't count.
SEED_ANSWERED_AT = """
UPDATE schedules SET answered_at = (
  SELECT MAX(m.handed_at) FROM messages m
  WHERE m.audience='back' AND m.kind='schedule' AND CAST(m.ref AS TEXT)=CAST(schedules.id AS TEXT)
    AND m.handed_at IS NOT NULL AND m.delivered_at IS NOT NULL AND m.via LIKE 'Schedule #%')
"""
# #69: the knowledge base (opq_kb.py): pages for people, projects and decisions; facts with who said them, when and
# where from (the operator's own words apart); which tasks each page is about. The queue is its one truth; Varys's
# memory folder is read into it one way (kb_imports remembers what was read).
KB = """
CREATE TABLE IF NOT EXISTS kb_pages (
  id INTEGER PRIMARY KEY,
  kind TEXT NOT NULL,
  slug TEXT NOT NULL UNIQUE,
  name TEXT NOT NULL,
  aliases TEXT NOT NULL DEFAULT '[]',
  summary TEXT,
  now_line TEXT, now_at REAL, now_by TEXT,
  fields TEXT NOT NULL DEFAULT '{}',
  archived INTEGER NOT NULL DEFAULT 0,
  source_kind TEXT, source_ref TEXT,
  created_at REAL NOT NULL, created_by TEXT,
  updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS kb_facts (
  id INTEGER PRIMARY KEY,
  page_id INTEGER NOT NULL,
  text TEXT NOT NULL,
  said TEXT,
  actor TEXT NOT NULL,
  source_kind TEXT, source_ref TEXT,
  task_id INTEGER,
  at REAL NOT NULL,
  confirmed INTEGER NOT NULL DEFAULT 0,
  forgotten INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS kb_facts_page ON kb_facts(page_id);
CREATE TABLE IF NOT EXISTS kb_links (
  page_id INTEGER NOT NULL,
  task_id INTEGER NOT NULL,
  how TEXT NOT NULL,
  at REAL NOT NULL,
  removed INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (page_id, task_id)
);
CREATE INDEX IF NOT EXISTS kb_links_task ON kb_links(task_id);
CREATE TABLE IF NOT EXISTS kb_imports (
  path TEXT PRIMARY KEY,
  sha TEXT NOT NULL,
  mtime REAL,
  page_id INTEGER,
  at REAL NOT NULL
);
"""
# #91: the document library (opq_docs.py): one row per shared document saved as Markdown in DATA_DIR/docs, and the
# knowledge-base pages and tasks it is about. Its full-text index (docs_fts, FTS5) is made by opq_docs where SQLite has it.
DOCS = """
CREATE TABLE IF NOT EXISTS docs (
  id INTEGER PRIMARY KEY,
  slug TEXT UNIQUE,
  title TEXT NOT NULL,
  kind TEXT NOT NULL,
  source TEXT,
  owner TEXT, shared_by TEXT, shared_at REAL, edited_at REAL,
  saved_at REAL, saved_by TEXT,
  path TEXT, file TEXT,
  words INTEGER, pages INTEGER, sections INTEGER,
  sha256 TEXT,
  status TEXT NOT NULL DEFAULT 'waiting',
  why TEXT,
  fields TEXT NOT NULL DEFAULT '{}',
  created_at REAL NOT NULL, created_by TEXT,
  updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS doc_links (
  doc_id INTEGER NOT NULL,
  page_id INTEGER,
  task_id INTEGER,
  at REAL NOT NULL,
  by TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS doc_links_one ON doc_links(doc_id, COALESCE(page_id, 0), COALESCE(task_id, 0));
CREATE INDEX IF NOT EXISTS doc_links_task ON doc_links(task_id);
CREATE INDEX IF NOT EXISTS doc_links_page ON doc_links(page_id);
"""
SCHED_KINDS = ("ask", "check", "command", "reminder", "slack")
SCHED_KIND_WORDS = {"ask": "ask Varys", "check": "cheap check", "command": "command", "reminder": "reminder", "slack": "Slack watch"}
SCHED_TELL = ("change", "always", "never")
SCHED_MIN_EVERY = 5
_EVERY = re.compile(r"^every\s+(\d+(?:\.\d+)?)\s*(m|min|mins|minute|minutes|h|hr|hrs|hour|hours)$", re.I)
_DAILY = re.compile(r"^(daily|weekdays)\s+(\d{1,2}):(\d{2})$", re.I)


def _next_daily(hh: int, mm: int, ref: float, weekdays: bool) -> float:
    for d in range(0, 9):
        lt = time.localtime(ref)
        ts = time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday + d, hh, mm, 0, 0, 0, -1))
        if ts > ref and (not weekdays or time.localtime(ts).tm_wday < 5):
            return ts
    raise ValueError("no next time")


def parse_sched_when(spec: str, ref: float | None = None) -> dict:
    """'every 10m' · 'every 2h' · 'daily 10:07' · 'weekdays 09:00' · 'at 17:00' · 'at YYYY-MM-DD HH:MM' · 'in 2h'.
    {every_min, at_time, days, next_at, once}; ValueError says why."""
    ref = now() if ref is None else ref
    s = re.sub(r"\s+", " ", (spec or "").strip())
    m = _EVERY.match(s)
    if m:
        mins = float(m.group(1)) * (60 if m.group(2).lower().startswith("h") else 1)
        if mins < SCHED_MIN_EVERY:
            raise ValueError(f"every {SCHED_MIN_EVERY} minutes at least")
        return {"every_min": int(mins), "at_time": None, "days": None, "next_at": ref + mins * 60, "once": False}
    m = _DAILY.match(s)
    if m:
        hh, mm = int(m.group(2)), int(m.group(3))
        if hh > 23 or mm > 59:
            raise ValueError(f"{hh}:{mm:02d} isn't a time of day")
        days = m.group(1).lower()
        return {"every_min": None, "at_time": f"{hh:02d}:{mm:02d}", "days": days,
                "next_at": _next_daily(hh, mm, ref, days == "weekdays"), "once": False}
    m = re.match(r"^(at|in)\s+(.+)$", s, re.I)
    if m:
        ts = parse_wake_time(m.group(2) if m.group(1).lower() == "in" else None, m.group(2) if m.group(1).lower() == "at" else None, ref)
        return {"every_min": None, "at_time": None, "days": None, "next_at": ts, "once": True}
    raise ValueError("say when: every 10m, every 2h, daily 10:07, weekdays 09:00, at 17:00, at 2026-11-13 09:00, in 2h")


def when_words(s) -> str:
    if s["every_min"]:
        m = s["every_min"]
        return f"every {m} min" if m < 60 or m % 60 else f"every {m // 60} h"
    if s["days"]:
        return f"{'daily' if s['days'] == 'daily' else 'weekdays'} {s['at_time']}"
    return f"at {_when(s['next_at'])}" if s["next_at"] else "once"


def _gate_ok(cmd: str, cwd: str) -> tuple[bool, str]:
    try:
        import gate_rules
        v = gate_rules.classify("Bash", {"command": cmd}, cwd)
    except Exception as e:  # noqa: BLE001
        return False, f"the gate couldn't check it ({type(e).__name__})"
    if v.decision != "allow":
        return False, f"the gate stops it ({v.category}: {v.reason}); only the operator runs that"
    return True, ""


def add_schedule(con, what: str, kind: str, action: str, when: str, tell: str = "change", until: str | None = None,
                 task: int | None = None, who: str | None = None) -> dict:
    what = (what or "").strip()
    if not what:
        raise ValueError("say what it is, in a few words")
    if kind not in SCHED_KINDS:
        raise ValueError(f"the kind is one of {', '.join(SCHED_KINDS)}")
    if tell not in SCHED_TELL:
        raise ValueError(f"tell is one of {', '.join(SCHED_TELL)}")
    if kind in ("ask", "check", "command", "slack") and not (action or "").strip():
        raise ValueError("say what to ask, check or run (--action)")
    if kind == "slack" and "|" not in action:
        raise ValueError("a Slack watch's action is 'who|about what' (e.g. 'Sam|the mockups')")
    if task is not None:
        get_task(con, task)
    w = parse_sched_when(when)
    if kind == "command":
        ok, why = _gate_ok(action, str(DATA_DIR))
        if not ok:
            raise ValueError(why)
    until_kind, until_at = ("once", None) if w["once"] else ("never", None)
    u = (until or "").strip()
    if u in ("", "never") and not w["once"]:
        pass
    elif u == "once":
        until_kind = "once"
    elif u.startswith("task"):
        tid = int(u.split(":", 1)[1]) if ":" in u else task
        if not tid:
            raise ValueError("until task: name the task (--task N, or until task:N)")
        get_task(con, tid)
        until_kind, task = "task", tid
    elif u:
        try:
            until_at = parse_wake_time(None, u if re.search(r"\d:\d\d", u) else u + " 23:59", now())
        except ValueError as e:
            raise ValueError(f"until: {e}")
        until_kind = "date"
    cur = con.execute("INSERT INTO schedules(what, kind, action, every_min, at_time, days, next_at, tell, until_kind, until_at, task_id, "
                      "created_at, created_by) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                      (what, kind, (action or "").strip() or None, w["every_min"], w["at_time"], w["days"], w["next_at"], tell,
                       until_kind, until_at, task, now(), who or actor()))
    event(con, task, "schedule", f"#{cur.lastrowid} {what}: {SCHED_KIND_WORDS[kind]}, {when_words({**w, 'next_at': w['next_at']})}")
    if kind == "reminder" and w["once"]:  # #346: a one-off reminder is also an event with a popup on the operator's phone calendar
        try:
            import opq_cal
            eid = opq_cal.reminder_event({"id": cur.lastrowid, "what": what, "next_at": w["next_at"]})
            if eid:
                con.execute("UPDATE schedules SET cal_event=? WHERE id=?", (eid, cur.lastrowid))
        except Exception as e:  # noqa: BLE001 — the reminder itself stands; only its calendar copy failed
            event(con, task, "calendar", f"reminder #{cur.lastrowid} is not on the calendar: {str(e)[:200]}")
    return dict(con.execute("SELECT * FROM schedules WHERE id=?", (cur.lastrowid,)).fetchone())


def schedules(con, all_: bool = False) -> list[dict]:
    q = "SELECT * FROM schedules" + ("" if all_ else " WHERE status IN ('on','paused')") + " ORDER BY status, next_at"
    return [dict(r) for r in con.execute(q)]


def get_schedule(con, sid) -> dict:
    r = con.execute("SELECT * FROM schedules WHERE id=?", (int(str(sid).lstrip("#")),)).fetchone()
    if not r:
        raise ValueError(f"no schedule {sid}")
    return dict(r)


def set_schedule_status(con, sid, status: str, who: str | None = None) -> dict:
    s = get_schedule(con, sid)
    fields = {"status": status}
    if status == "on":
        fields["fails"] = 0
        if not s["next_at"] or s["next_at"] < now():
            fields["next_at"] = parse_sched_when(when_words(s) if (s["every_min"] or s["days"]) else "in 5m")["next_at"]
    con.execute(f"UPDATE schedules SET {', '.join(k + '=?' for k in fields)} WHERE id=?", (*fields.values(), s["id"]))
    event(con, s["task_id"], "schedule", f"#{s['id']} {s['what']}: {status}", who)
    if status == "removed" and s.get("cal_event"):  # #346: its calendar event goes with it
        try:
            import opq_cal
            opq_cal.drop_event(s["cal_event"])
            con.execute("UPDATE schedules SET cal_event=NULL WHERE id=?", (s["id"],))
        except Exception as e:  # noqa: BLE001
            event(con, s["task_id"], "calendar", f"reminder #{s['id']}: its calendar event stays ({str(e)[:200]})")
    return get_schedule(con, s["id"])


def _norm(t) -> str:
    return re.sub(r"\s+", " ", str(t or "").strip().lower())


def _tell_or_say(tell, con, text: str, urgent: bool = False, task_id=None):
    """A Slack DM; without one, Varys says it at the desk: a reminder at the next pause, the rest on its
    "for you" list (#62)."""
    if tell(text):
        return
    front_add(con, f"tell the operator in one line: {text}", urgent=urgent, task_id=task_id, source="schedule",
              kind="reminder" if urgent else "schedule")


_NOTHING_NEW = re.compile(r"^(nothing( new)?|none|no new (messages?|replies|replys|ones?)|no messages?|no replies)\b")


def nothing_new(text) -> bool:
    """A look that found nothing: "nothing new", "Nothing new.", "none", "no new messages" … and no link: a finding
    always carries its permalink ("No messages from A, but B wrote … <link>" is a finding)."""
    return not re.search(r"https?://", str(text or "")) and bool(_NOTHING_NEW.match(re.sub(r"[^\w\s]", "", _norm(text))))


def schedule_result(con, sid, text: str, ok: bool = True, tell=None, changed: bool | None = None, looked: float | None = None) -> dict:
    """Record a run's result; tell the operator per the schedule's rule; three failures in a row pause it.
    #109: a Slack watch's finding (anything but "nothing new", its first one too) goes on Varys's "for you" list,
    not the bot DM: Slack already told the operator of the message; Varys is the one to act on it. One the operator
    heard last time is not told again; tell=never still means never. looked: when the look began (#222: the tick's own
    look); else when its item was handed to the back office."""
    tell = tell or tell_operator
    s = get_schedule(con, sid)
    text = mask(str(text or "").strip())[:1200 if s["kind"] == "slack" else 400]
    # the look began when its item was handed to the back office (else now): the next look's window starts there
    looked = looked or con.execute("SELECT MAX(handed_at) FROM messages WHERE audience='back' AND kind='schedule' AND ref=? AND delivered_at IS NULL",
                                   (str(s["id"]),)).fetchone()[0]
    # #62: the back office's item for this schedule is done; its line is what the dashboard's Back office fold shows
    con.execute("UPDATE messages SET delivered_at=?, via=? WHERE audience='back' AND kind='schedule' AND ref=? AND delivered_at IS NULL",
                (now(), f"Schedule #{s['id']} {_cut(s['what'], 40)}: {_cut(text, 120)}", str(s["id"])))
    if not ok:
        n = s["fails"] + 1
        con.execute("UPDATE schedules SET fails=?, last_result=?, last_at=? WHERE id=?", (n, text, now(), s["id"]))
        if n >= 3:
            con.execute("UPDATE schedules SET status='paused' WHERE id=?", (s["id"],))
            event(con, s["task_id"], "schedule-paused", f"#{s['id']} {s['what']}: failed 3 times in a row: {text}", "dispatcher")
            _tell_or_say(tell, con, f"Schedule #{s['id']} \"{s['what']}\" paused: it failed 3 times in a row ({_cut(text, 120)}). q sched resume {s['id']} once fixed.")
        return get_schedule(con, s["id"])
    first = s["last_result"] is None  # the first result is the baseline, unless the reporter says it changed
    differs = _norm(text) != _norm(s["last_result"]) if changed is None else changed
    con.execute("UPDATE schedules SET fails=0, last_result=?, last_at=?, answered_at=?" + (", last_changed_at=?" if differs else "") + " WHERE id=?",
                (text, now(), looked or now(), *( [now()] if differs else []), s["id"]))
    if s["kind"] == "slack":
        new = _norm(text) != _norm(s.get("last_told")) if changed is None else changed
        if s["tell"] != "never" and not nothing_new(text) and new:
            front_add(con, f"Slack watch #{s['id']} ({_cut(s['what'], 60)}) found: {text}", task_id=s["task_id"], source=f"schedule #{s['id']}",
                      kind="schedule")
            con.execute("UPDATE schedules SET last_told=? WHERE id=?", (text, s["id"]))
        return get_schedule(con, s["id"])
    if s["tell"] == "always" or (s["tell"] == "change" and differs and not (first and changed is None)):
        _tell_or_say(tell, con, f"{s['what']}: {text}")
    return get_schedule(con, s["id"])


def _run_check(s) -> tuple[bool, str]:
    """A small-model check: `claude -p` on Varys's account in the queue's own folder; its answer, one line."""
    cfg = config()
    env = claude_env(cfg.get("GODFATHER_ACCOUNT") or accounts()[0]["name"], OPQ_ROLE="schedule")
    try:
        r = subprocess.run([claude_bin(cfg), "-p", f"{s['action']}\n\nAnswer in one short line.", "--model", cfg.get("SCHEDULE_MODEL") or "haiku"],
                           capture_output=True, text=True, timeout=180, cwd=str(DATA_DIR), env=env)
    except (OSError, subprocess.TimeoutExpired, TypeError, ValueError) as e:  # a bad env value is one failed check, not a crashed tick
        return False, f"the check failed: {type(e).__name__}"
    out = [ln for ln in (r.stdout or "").strip().splitlines() if ln.strip()]
    return (r.returncode == 0 and bool(out)), (out[0] if out else (r.stderr or "").strip()[-200:] or f"exit {r.returncode}")[:300]


def _run_command(s) -> tuple[bool, str]:
    folder = str(DATA_DIR)
    ok, why = _gate_ok(s["action"], folder)  # checked again: the rules or the command's meaning may have changed
    if not ok:
        return False, why
    try:
        r = subprocess.run(["bash", "-lc", s["action"]], capture_output=True, text=True, timeout=120, cwd=folder,
                           env={**os.environ, "OPQ_UNATTENDED": "1", "OPQ_ROLE": "schedule"})
    except subprocess.TimeoutExpired:
        return False, "the command took over 2 minutes"
    out = [ln for ln in ((r.stdout or "") + (r.stderr or "")).strip().splitlines() if ln.strip()]
    return r.returncode == 0, (out[-1] if out else f"exit {r.returncode}")[:300]


def _ask_backoffice(con, s, text: str) -> int | None:
    """An `ask` or `slack` schedule's run: work for the back office (#62), out of the operator's chat. Its answer comes
    back with `q sched result`, which tells the operator per the schedule's rule. None: its last item is still with the
    back office, so this run is skipped (#109)."""
    return back_add(con, text, "schedule", task_id=s["task_id"], ref=s["id"], source=f"schedule #{s['id']}")


SLACK_SINCE_MAX = 48 * 3600  # #109: a Slack watch's window reaches back at most this far
_MEMBER_ID = re.compile(r"\b[UW][A-Z0-9]{8,11}\b")


def slack_look_text(s, ts: float) -> str:
    """#109: a Slack watch's look, for the back office: one search for everyone watched (Slack ORs a repeated from:),
    from where the last answered look began (else the schedule's start; 48 hours back at most) to the second (the
    search's after= takes a Unix time), every page, each hit with its time and permalink."""
    who, _, about = (s["action"] or "").partition("|")
    who, about = who.strip(), about.strip()
    since = int(max(s.get("answered_at") or s["created_at"], ts - SLACK_SINCE_MAX))
    ids = list(dict.fromkeys(_MEMBER_ID.findall(who)))
    froms = " ".join(f"from:<@{i}>" for i in ids) if ids else "from:<each person's member id> (one from: per person)"
    return (f"schedule #{s['id']} ({s['what']}): look in the operator's Slack for new messages from {who} about {about}, since "
            f"{_when(since)}. One slack_search_public_and_private: filters \"{froms}\" (Slack ORs a repeated from:), "
            f"after={since} (a Unix time, to the second), sort timestamp; 20 come a page, so follow its cursor to the last page. "
            f"Read only what comes back; never reply. Then q sched result {s['id']} \"<each new message about it: who, its time "
            f"(HH:MM), their words, its permalink; or nothing new>\": Varys gets it, the operator hears it from Varys.")


_ask_godfather = _ask_backoffice  # the name before #62


def slack_in_tick(con, s, ts: float) -> str | None:
    """#222: a Slack watch's look, done here with the Slack key (opq_slack): one search, a model only to judge a message
    that isn't plainly it. What happened, in words; None when the key can't do it (none, refused, a scope short, a name
    not found): then the back office looks, as before, and Varys hears once why (q slack doctor)."""
    import opq_slack
    try:
        if not opq_slack.read_keys(opq_slack.key_file()).get("user"):
            raise opq_slack.SlackError(f"no SLACK_USER_TOKEN line in {opq_slack._home(opq_slack.key_file())}", "no_key", 1)
        r = opq_slack.look_schedule(con, s, ts)
    except opq_slack.SlackError as e:
        if e.key_problem or isinstance(e, opq_slack.Unresolved):
            opq_slack.warn_once(con, e, f"Slack watch #{s['id']} goes to the back office (a model) instead", ts)
            return None
        return f"skipped: {e} (the next look covers this one's window)"  # Slack away a while: the window stays
    except Exception as e:  # noqa: BLE001 — a fault here never stops the watch: the back office looks, as before
        opq_slack.warn_once(con, opq_slack.SlackError(f"{type(e).__name__}: {e}", "fault"),
                            f"Slack watch #{s['id']} goes to the back office (a model) instead", ts)
        return None
    return f"looked: {r['how']}, {len(r['new'])} new, {len(r['hits'])} for you"


def run_schedules(con, now: float | None = None, runners: dict | None = None, tell=None, max_direct: int = 2) -> list[str]:
    """The tick's part: end what has ended, run what is due (at most max_direct checks and commands a tick)."""
    ts = globals()["now"]() if now is None else now
    tell = tell or tell_operator
    runners = {"check": _run_check, "command": _run_command, **(runners or {})}
    log, direct = [], 0
    for s in con.execute("SELECT * FROM schedules WHERE status='on' ORDER BY next_at").fetchall():
        s = dict(s)
        if s["until_kind"] == "date" and s["until_at"] and ts >= s["until_at"]:
            con.execute("UPDATE schedules SET status='done' WHERE id=?", (s["id"],))
            event(con, s["task_id"], "schedule", f"#{s['id']} {s['what']}: ended (its date came)", "dispatcher")
            log.append(f"schedule #{s['id']} ended: its date came")
            continue
        if s["until_kind"] == "task" and s["task_id"]:
            st = con.execute("SELECT status FROM tasks WHERE id=?", (s["task_id"],)).fetchone()
            if not st or st[0] in ("done_check", "done", "dropped"):
                con.execute("UPDATE schedules SET status='done' WHERE id=?", (s["id"],))
                event(con, s["task_id"], "schedule", f"#{s['id']} {s['what']}: ended with its task", "dispatcher")
                log.append(f"schedule #{s['id']} ended with #{s['task_id']}")
                continue
        if not s["next_at"] or s["next_at"] > ts:
            continue
        k, ran = s["kind"], f"ran ({s['kind']})"
        if k in ("check", "command"):
            if direct >= max_direct:
                continue
            direct += 1
        if k == "reminder":
            _tell_or_say(tell, con, f"⏰ Reminder: {s['what']}" + (f": {s['action']}" if s["action"] and s["action"] != s["what"] else ""),
                         urgent=True, task_id=s["task_id"])
            con.execute("UPDATE schedules SET last_at=?, last_result='reminded', fails=0 WHERE id=?", (ts, s["id"]))
        elif k == "slack" and (here := slack_in_tick(con, s, ts)):
            ran = here  # #222: looked for here, with no back office
        elif k in ("ask", "slack"):
            text = (slack_look_text(s, ts) if k == "slack" else
                    f"schedule #{s['id']} ({s['what']}): {s['action']} — then record the answer in one line: "
                    f"q sched result {s['id']} \"<the answer>\" (the operator hears it {'every time' if s['tell'] == 'always' else 'when it changes' if s['tell'] == 'change' else 'never'})")
            if _ask_backoffice(con, s, text) is None:  # #109: its last look is still with the back office
                ran = "skipped: its last look is still with the back office"
            else:
                con.execute("UPDATE schedules SET last_at=? WHERE id=?", (ts, s["id"]))
        else:
            try:
                ok, out = runners[k](s)
            except Exception as e:  # noqa: BLE001 — one schedule never stops a tick
                ok, out = False, f"{type(e).__name__}: {e}"
            schedule_result(con, s["id"], out, ok=ok, tell=tell)
        log.append(f"schedule #{s['id']} {s['what']} {ran}")
        if s["until_kind"] == "once":
            con.execute("UPDATE schedules SET status='done', next_at=NULL WHERE id=?", (s["id"],))
        elif s["every_min"]:
            con.execute("UPDATE schedules SET next_at=? WHERE id=?", (ts + s["every_min"] * 60, s["id"]))
        elif s["days"]:
            hh, mm = map(int, s["at_time"].split(":"))
            con.execute("UPDATE schedules SET next_at=? WHERE id=?", (_next_daily(hh, mm, ts, s["days"] == "weekdays"), s["id"]))
    return log


def timed(con) -> list[dict]:
    """Everything timed, in one list: the schedules, the tasks' wake-ups and the Slack watcher."""
    import opq_slack
    here = opq_slack.key_ok()  # #222: the Slack key is there: watches are a search in the tick, no model
    out = [{**s, "source": "schedule", "when": when_words(s), "task": s["task_id"],
            "kind_words": SCHED_KIND_WORDS.get(s["kind"], s["kind"]) + (
                f" · {s.get('look_how') or 'a search, no model'}" if s["kind"] == "slack" and here else
                " · the back office looks (a model)" if s["kind"] == "slack" else "")}
           for s in schedules(con)]
    for t in con.execute("SELECT * FROM tasks WHERE wake IS NOT NULL ORDER BY id").fetchall():
        w = get_wake(t)
        if w and wake_waiting(t):
            out.append({"source": "wake", "id": None, "task": t["id"], "what": f"Wake #{t['id']} {_cut(t['title'], 50)}", "kind": "wake",
                        "kind_words": "wake-up", "when": wake_text(w), "status": "on", "tell": "change",
                        "next_at": w.get("at"), "last_result": None})
    rs = rs_config()
    if rs.get("SLACK_TOKEN_FILE"):
        tick = opq_slack.watch_in_tick(rs)
        out.append({"source": "service", "id": None, "task": None, "what": "The Slack watcher: messages to you reach Varys",
                    "kind": "service", "kind_words": "service · " + ("in the tick, no model" if tick else "its own session (a model)"),
                    "when": f"every {rs.get('SLACK_EVERY', '10')} min", "status": "on", "tell": "change", "next_at": None, "last_result": None})
    out.append({"source": "service", "id": None, "task": None, "kind": "service",
                "what": "The look at watched Slack messages (q wake --slack-from)" if here else "The back office's look at watched Slack messages",
                "kind_words": "setting · " + ("a search, no model" if here else "the back office (a model)"),
                "when": f"every {slack_check_every() // 60} min (SLACK_CHECK_EVERY_MIN)", "status": "on",
                "tell": "change", "next_at": None, "last_result": None})
    import opq_monitor  # #125: the monitors run on the same timer, so they are listed here too
    out += opq_monitor.timed_rows(con)
    return out


_CAL_DAILY = re.compile(r"^\*-\*-\*\s+(\d{1,2}):(\d{2})(?::\d{2})?$")
_CAL_WEEKDAYS = re.compile(r"^Mon(?:\.\.|-)Fri\s+\*-\*-\*\s+(\d{1,2}):(\d{2})(?::\d{2})?$", re.I)
_CAL_ONCE = re.compile(r"^(\d{4}-\d{2}-\d{2})\s+(\d{1,2}):(\d{2})(?::\d{2})?$")
_MSG_INSERT = re.compile(r"INSERT INTO messages\(at, source, text\) VALUES \(\?,\?,\?\)'\s*,\s*\(time\.time\(\)\s*,\s*'([^']*)'\s*,\s*'((?:[^'\\]|\\.)*)'")
_TELL_T = re.compile(r"t\s*=\s*'((?:[^'\\]|\\.)*)'\s*;\s*opq\.tell_operator\(t\)")


def _unit_kv(path: Path, key: str) -> str | None:
    try:
        for line in path.read_text().splitlines():
            if line.strip().startswith(key + "="):
                return line.split("=", 1)[1].strip()
    except OSError:
        return None
    return None


def import_timers(con, folder: str, prefix: str = "opq-", apply: bool = False) -> tuple[list[str], list[str]]:
    """Hand-made reminder timers (<prefix>*.timer + .service) as schedules: what each would become, and with apply,
    make them. The units themselves are left for the operator to retire (the lines say how)."""
    lines, retire = [], []
    for timer in sorted(Path(folder).glob(f"{prefix}*.timer")):
        name = timer.stem
        cal = _unit_kv(timer, "OnCalendar") or ""
        exe = _unit_kv(timer.with_suffix(".service"), "ExecStart") or ""
        desc = _unit_kv(timer.with_suffix(".service"), "Description") or _unit_kv(timer, "Description") or name
        m = _CAL_DAILY.match(cal) or _CAL_WEEKDAYS.match(cal)
        o = _CAL_ONCE.match(cal)
        if m:
            when = f"{'weekdays' if _CAL_WEEKDAYS.match(cal) else 'daily'} {int(m.group(1)):02d}:{m.group(2)}"
        elif o:
            when = f"at {o.group(1)} {int(o.group(2)):02d}:{o.group(3)}"
        else:
            lines.append(f"{name}: skipped: its time ({cal or 'none'}) isn't daily, weekdays or one date")
            continue
        mi, ti = _MSG_INSERT.search(exe), _TELL_T.search(exe)
        if mi:
            kind, action = "ask", mi.group(2).replace("\\'", "'")
        elif ti:
            kind, action = "reminder", ti.group(1).replace("\\'", "'")
        else:
            kind, action = "command", exe
        what = re.sub(r"^Varys:\s*", "", desc)[:80]
        if kind == "command":
            ok, why = _gate_ok(action, str(DATA_DIR))
            if not ok:
                lines.append(f"{name}: skipped: {why}")
                continue
        if o and parse_wake_time(None, f"{o.group(1)} {int(o.group(2)):02d}:{o.group(3)}", 0) <= now():
            lines.append(f"{name}: skipped: its time ({cal}) has passed")
            continue
        lines.append(f"{name}: a {SCHED_KIND_WORDS[kind]}, {when}: {what} :: {_cut(action, 120)}")
        retire.append(f"systemctl --user disable --now {name}.timer")
        if apply:
            add_schedule(con, what, kind, action, when, tell="always" if kind == "ask" else "change", who="import")
    return lines, retire


# ── personalise (#43) ─────────────────────────────────────────────────────────────────────────
# One theme file every page loads (/theme.css, from theme_css): five templates, each with a light and a dark
# side, plus the operator's own; nothing below 4.5:1 (WCAG AA) for text on panels and the background, muted text,
# links in the accent colour and button text on the accent. Varys's name, icon and voice, and how the two address
# each other, are settings written into a generated block of OPERATOR.md, which every Varys session reads.
THEME_TOKENS = ("bg", "panel", "ink", "muted", "line", "accent", "accent_ink", "ok", "warn", "bad", "chip", "bar")
_P_LIGHT = {"bg": "#f6f5f2", "panel": "#ffffff", "ink": "#1d1f24", "muted": "#6b7079", "line": "#e4e2dc", "accent": "#2f5bd3",
            "accent_ink": "#ffffff", "ok": "#1f8a4c", "warn": "#b7791f", "bad": "#c0392b", "chip": "#eef0f4", "bar": "#e9e7e1"}
_P_DARK = {"bg": "#121316", "panel": "#1b1d22", "ink": "#e8e9ec", "muted": "#9298a3", "line": "#2b2e35", "accent": "#7aa2ff",
           "accent_ink": "#0d1020", "ok": "#4cc38a", "warn": "#e0b04a", "bad": "#ff7a6b", "chip": "#262932", "bar": "#2a2d35"}
THEMES = [
    {"key": "paper", "name": "Paper", "light": _P_LIGHT, "dark": _P_DARK},
    {"key": "harbour", "name": "Harbour",
     "light": {"bg": "#e8eef3", "panel": "#fbfdfe", "ink": "#13202b", "muted": "#4f6270", "line": "#d0dbe4", "accent": "#0d6a88",
               "accent_ink": "#ffffff", "ok": "#1e7a4c", "warn": "#9a640f", "bad": "#b2372b", "chip": "#e1e9f0", "bar": "#d9e3eb"},
     "dark": {"bg": "#0f1a22", "panel": "#16242e", "ink": "#e3edf3", "muted": "#9db0bd", "line": "#263845", "accent": "#5cc3e3",
              "accent_ink": "#062330", "ok": "#5cc48d", "warn": "#e9c45c", "bad": "#ff8a7a", "chip": "#1e2f3a", "bar": "#22343f"}},
    {"key": "saffron", "name": "Saffron night",
     "light": {"bg": "#f7f2e8", "panel": "#fffdf8", "ink": "#22190c", "muted": "#6b5d48", "line": "#e7dcc6", "accent": "#8a5a00",
               "accent_ink": "#ffffff", "ok": "#2c7a4b", "warn": "#9a640f", "bad": "#b2372b", "chip": "#f1e8d6", "bar": "#ebe2cf"},
     "dark": {"bg": "#131519", "panel": "#1c1f24", "ink": "#ecebe6", "muted": "#a3a19a", "line": "#2d3037", "accent": "#efa53a",
              "accent_ink": "#1b1306", "ok": "#5cc48d", "warn": "#e9c45c", "bad": "#ff7f70", "chip": "#262a31", "bar": "#2a2e35"}},
    {"key": "contrast", "name": "High contrast",
     "light": {"bg": "#ffffff", "panel": "#ffffff", "ink": "#000000", "muted": "#333333", "line": "#000000", "accent": "#0000c8",
               "accent_ink": "#ffffff", "ok": "#006b2e", "warn": "#7a4a00", "bad": "#a00000", "chip": "#e8e8e8", "bar": "#d0d0d0"},
     "dark": {"bg": "#000000", "panel": "#000000", "ink": "#ffffff", "muted": "#d0d0d0", "line": "#ffffff", "accent": "#ffd400",
              "accent_ink": "#000000", "ok": "#5cff9d", "warn": "#ffd400", "bad": "#ff8080", "chip": "#1a1a1a", "bar": "#333333"}},
    {"key": "dusk", "name": "Dusk",
     "light": {"bg": "#f2f0f7", "panel": "#fdfcff", "ink": "#1e1a2b", "muted": "#5e5873", "line": "#dfdbea", "accent": "#5b3fbf",
               "accent_ink": "#ffffff", "ok": "#1f7a4c", "warn": "#9a640f", "bad": "#b2372b", "chip": "#ebe8f3", "bar": "#e2deee"},
     "dark": {"bg": "#16131f", "panel": "#1f1b2b", "ink": "#ebe8f5", "muted": "#a59fbd", "line": "#312c42", "accent": "#b9a6ff",
              "accent_ink": "#1a1033", "ok": "#5cc48d", "warn": "#e9c45c", "bad": "#ff8a7a", "chip": "#2a253a", "bar": "#2e2840"}},
]
CONTRAST_MIN = 4.5
_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")


def _lum(hexc: str) -> float:
    c = [int(hexc[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    c = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]


def contrast(fg: str, bg: str) -> float:
    a, b = sorted((_lum(fg), _lum(bg)), reverse=True)
    return (a + 0.05) / (b + 0.05)


CONTRAST_PAIRS = (("ink", "panel", "text on panels"), ("ink", "bg", "text on the background"), ("muted", "panel", "muted text on panels"),
                  ("accent", "panel", "links (the accent) on panels"), ("accent_ink", "accent", "button text on the accent"))


def theme_problems(t: dict) -> list[str]:
    """What in a palette falls below 4.5:1, in words; [] when it's fine."""
    out = []
    for fg, bg, words in CONTRAST_PAIRS:
        if not (_HEX.match(t.get(fg) or "") and _HEX.match(t.get(bg) or "")):
            out.append(f"{words}: give {fg} and {bg} as #rrggbb")
            continue
        r = contrast(t[fg], t[bg])
        if r < CONTRAST_MIN:
            out.append(f"{words} is {r:.1f}:1, needs {CONTRAST_MIN}:1")
    return out


def own_theme(cfg: dict | None = None) -> dict:
    """The operator's own palette (THEME_OWN, name=#rrggbb pairs) over Paper's light side."""
    d = kv_list((cfg or config()).get("THEME_OWN") or "")
    t = dict(_P_LIGHT)
    t.update({k: v for k, v in d.items() if k in THEME_TOKENS and _HEX.match(v)})
    if "line" not in d and "bg" in d:
        t["line"] = t["line"]
    return t


def _css_vars(t: dict) -> str:
    return " ".join(f"--{k.replace('_', '-')}: {t[k]};" for k in THEME_TOKENS if t.get(k))


def theme_css(cfg: dict | None = None) -> str:
    """/theme.css: overrides of the pages' own tokens; empty for Paper, which they already are."""
    cfg = cfg or config()
    key = (cfg.get("THEME") or "paper").strip().lower()
    follow = (cfg.get("THEME_FOLLOW_DEVICE") or "on").strip().lower() != "off"
    if key == "own":
        t = own_theme(cfg)
        return f":root, :root[data-theme=\"dark\"] {{ {_css_vars(t)} }}\n" + \
            f"@media (prefers-color-scheme: dark) {{ :root:not([data-theme=\"light\"]) {{ {_css_vars(t)} }} }}\n"
    th = next((x for x in THEMES if x["key"] == key), THEMES[0])
    if th["key"] == "paper" and follow:
        return ""
    light, dark = th["light"], th["dark"]
    if not follow:  # one side all the time: the light one
        return f":root, :root[data-theme=\"dark\"] {{ {_css_vars(light)} }}\n" + \
            f"@media (prefers-color-scheme: dark) {{ :root:not([data-theme=\"light\"]) {{ {_css_vars(light)} }} }}\n"
    return (f":root {{ {_css_vars(light)} }}\n"
            f"@media (prefers-color-scheme: dark) {{ :root:not([data-theme=\"light\"]) {{ {_css_vars(dark)} }} }}\n"
            f":root[data-theme=\"dark\"] {{ {_css_vars(dark)} }}\n")


VOICES = {
    "plain": "Plain: short sentences, everyday words, no flourish.",
    "formal": "Formal: courteous and complete sentences; no slang.",
    "warm": "Warm: friendly and encouraging, still brief.",
    "terse": "Terse: as few words as will do; lists over prose.",
}
PERSONA_KEYS = {"name": "DISPLAY_NAME", "icon": "GF_ICON", "voice": "VOICE", "voice_own": "VOICE_OWN", "call_user": "CALL_USER",
                "pronouns": "USER_PRONOUNS", "call_gf": "CALL_GF"}
_BLOCK = ("<!-- godfather:personalise:begin (written by `q personalise` and the dashboard; change it there) -->",
          "<!-- godfather:personalise:end -->")
_BLOCK_RE = re.compile(re.escape(_BLOCK[0].split(" (")[0]) + r".*?" + re.escape(_BLOCK[1]), re.S)

# ── Who are you? (#59) ──────────────────────────────────────────────────────────────────────────
# A user, 7 Nov: "the speak is tooo technical, goes over my head without explaining what was done or is the problem".
# The operator: setup asks "Who are you?", the dashboard asks when it was never answered, and the answer picks a
# preset: a costume (the theme), a personality (the voice; the forms of address stay) and a language level, which
# reaches everything the operator reads: Varys's replies (the Language line of the OPERATOR.md block), the plans,
# timelines, reports and needs the sessions write (the briefs' @@REGISTER@@), While you were away and the dashboard's
# own words (GF.say). One Varys in three outfits, not three characters: its name stays wherever it was set.
# PRESET unset = never asked (plain words until then; the dashboard asks, "Not now" waits a day). An install whose
# OPERATOR.md was written by hand, or an older one that set a persona key, is "own" and technical: never asked.
REGISTERS = {
    "technical": {
        "name": "Technical",
        "godfather": "Technical: an engineer reads it. Name files, branches, PRs, commands and numbers; short and exact.",
        "who": "", "brief": "", "parts": {}, "examples": {},  # the briefs as they were: today's voice
        "sample": "PR #412 on staging; 14 tests green.",
    },
    "plain": {
        "name": "Plain",
        "godfather": ("Plain: they are not an engineer. Say what changed for people, what is wrong and what they decide, in everyday "
                      "words. No code words: no file names, branches, PR numbers, commands or flags, no \"deploy\", \"merge\" or "
                      "\"staging\"; say \"the test site\", \"live for everyone\", \"can be undone\". Numbers people feel are fine "
                      "(2 seconds, 1,200 people). Not \"PR #412 merged to staging, 14 tests green\" but \"Reports now have a Download "
                      "button that saves a spreadsheet. It works on the test site; going live needs your OK.\""),
        "who": "they are not an engineer.",
        "brief": ("Everything they read goes in plain words: what changed for people, what is wrong, what they decide. No code "
                  "words: no file names, branches, PR numbers, commands, flags or jargon (\"deploy\", \"merge\", \"staging\", "
                  "\"contained\"); say \"the test site\", \"live for everyone\", \"can be undone\". Numbers people feel are fine "
                  "(2 seconds, 1,200 people)."),
        "examples": {
            "planner": ("a summary not \"GET /reports/export.csv + a Download button, streamed, behind EXPORT_CSV. Size M; staging "
                        "only\" but \"A Download button on Reports that saves a spreadsheet; three teams asked for it. On the test "
                        "site in about 2 hours; going live needs your OK.\""),
            "worker": ("a report's first line not \"CSV export on /reports behind EXPORT_CSV; PR #412 on staging\" but \"Reports can "
                       "now be saved as a spreadsheet; ready to try on the test site.\" A need: --ask \"Put spreadsheet download live "
                       "for everyone using Reports\" --touches \"everyone who opens Reports (about 1,200 people)\" --yes \"it goes live "
                       "within 10 minutes\" --undo \"one switch turns it off\". A step: \"Built the Download button\" --why \"big "
                       "reports save in under 2 seconds\"."),
        },
        "sample": "Reports can now be saved as a spreadsheet. Ready to try.",
    },
    "plainest": {
        "name": "Plainest",
        "godfather": ("Plainest: every update in three short parts, in everyday words, one idea per sentence. What was done. What's "
                      "wrong (or: nothing). What you need to do (or: nothing). No code words at all, and no numbers they don't need. "
                      "\"What was done: reports now have a Download button that saves them as a spreadsheet. What's wrong: nothing. "
                      "What you need to do: tap Approve under Needs you to turn it on for everyone, or leave it for now.\""),
        "who": "they want the plainest words, step by step.",
        "brief": ("Everything they read says three things in short everyday sentences, one idea each: what was done, what is wrong "
                  "(or \"nothing\"), what they need to do (or \"nothing\"). No code words at all: no file names, branches, PR "
                  "numbers, commands, flags, \"deploy\", \"merge\" or \"staging\"; say \"the test site\", \"live for everyone\", "
                  "\"we can switch it off\"."),
        "examples": {
            "planner": "a summary \"Plan: add a button that saves reports as a spreadsheet. About 2 hours. You'll be asked before anyone else sees it.\"",
            "worker": ("a report's first line \"Done: you can save reports as a spreadsheet now. Nothing is wrong. It needs your OK to "
                       "go live.\" A need: --ask \"Let everyone download reports as spreadsheets?\" --touches \"everyone who uses "
                       "Reports\" --yes \"the Download button appears for everyone\" --undo \"we switch it off\". A step: \"Made the "
                       "download button\" --why \"it works\"."),
        },
        "sample": "Done: you can save reports as a spreadsheet now.",
    },
}
_BRIEF_PARTS = {
    "planner": ("That is: the premise (`q premise`), both parts of every timeline line (`q step`) and the plan card (`q plan "
                "--what`, `--why`, `--needs`), which the dashboard's Needs you shows. The plan file itself may stay technical below its What and Why: the "
                "worker and Varys read it."),
    "worker": ("That is: both parts of every timeline line (`q step`); the report card's fields (`q done --outcome`, "
               "`--changed`, `--note`, `--next`), which While you were away and the Slack digest show; the text and every `--ask`, "
               "`--yes`, `--touches`, `--undo` and `--after` of a `q need`; the text, `--ask` and `--option`s of a `q park`. Keep "
               "the technical record for Varys and later sessions in the details file (`--details-file`): the paths, "
               "branch, PR, checks and assumptions as usual (the dashboard folds it)."),
}
for _r in REGISTERS.values():
    if _r["brief"]:
        _r["parts"] = _BRIEF_PARTS
PRESETS = {
    "engineer": {"name": "Engineer", "theme": "paper", "voice": "terse", "register": "technical",
                 "blurb": "technical: files, branches, commands, numbers", "sample": REGISTERS["technical"]["sample"]},
    "product": {"name": "Product person", "theme": "harbour", "voice": "plain", "register": "plain",
                "blurb": "plain: what changed for people, what's wrong, what you decide; no code words", "sample": REGISTERS["plain"]["sample"]},
    "productivity": {"name": "Productivity", "theme": "saffron", "voice": "warm", "register": "plainest",
                     "blurb": "plainest: what was done, what's wrong, what you need to do", "sample": REGISTERS["plainest"]["sample"]},
}
PRESET_ALIASES = {"product person": "product", "product-person": "product", "pm": "product", "product engineer": "product",
                  "engineering": "engineer", "dev": "engineer", "developer": "engineer", "productivity person": "productivity",
                  "your own": "own", "other": "own"}
# What setup writes under "How I talk to them" in OPERATOR.md: 0.1 and 0.2 wrote a manner (plain or formal), this
# version points at the generated block. Anything else there was written by hand.
TALK_LINES = {
    "plain": "- Plain and direct, like a capable colleague. Short sentences, no flattery, no filler, no exclamation marks.",
    "formal": "- Formal and courteous, as a chief of staff would be: complete sentences, no slang, no exclamation marks.",
    "block": ("- My manner, and how technical my words are: the personalise block at the end of this file (the "
              "dashboard's Settings › Appearance, or `q personalise`, changes it)."),
}
_PERSONA_SET = ("VOICE", "VOICE_OWN", "CALL_USER", "USER_PRONOUNS", "CALL_GF", "GF_ICON")
SNOOZE_HOURS = 24


def preset_key(v) -> str:
    k = " ".join(str(v or "").strip().lower().split())
    return PRESET_ALIASES.get(k, k)


def _talk_section(text: str) -> str | None:
    m = re.search(r"^## How I talk to them[ \t]*\n(.*?)(?=^## |\Z)", _BLOCK_RE.sub("", text), re.M | re.S)
    return " ".join(m.group(1).split()) if m else None


def adopted_own(cfg: dict | None = None, path: Path | None = None) -> bool:
    """The upgrade rule (#59): an install whose OPERATOR.md "How I talk to them" isn't one setup wrote, or an older one
    (its section a 0.1/0.2 manner) that set a persona key, counts as "own" with technical words: it is never asked,
    and nothing in it is rewritten. One with no OPERATOR.md yet, or setup's as it was written, is asked."""
    cfg = cfg if cfg is not None else config()
    path = path or GODFATHER_DIR / "OPERATOR.md"
    try:
        talk = _talk_section(path.read_text())
    except OSError:
        return False
    try:
        tpl = (SKILL_DIR / "scripts" / "varys-OPERATOR.md").read_text()
    except OSError:
        return False
    variants = {k: _talk_section(tpl.replace("@@PERSONA@@", v)) for k, v in TALK_LINES.items()}
    if talk not in variants.values():
        return True
    if talk == variants["block"]:
        return False
    return any((cfg.get(k) or "").strip() for k in _PERSONA_SET) or (cfg.get("DISPLAY_NAME") or "Varys").strip() != "Varys"


def _preset_register(cfg: dict) -> tuple[str, str, bool]:
    """(preset or "", language level, adopted): PRESET as set, else "own" by the upgrade rule; REGISTER as set, else
    the preset's, technical for an adopted install and plain for the rest."""
    preset = preset_key(cfg.get("PRESET"))
    preset = preset if preset in PRESETS or preset == "own" else ""
    adopted = False
    if not preset and adopted_own(cfg):
        preset, adopted = "own", True
    reg = (cfg.get("REGISTER") or "").strip().lower()
    if reg not in REGISTERS:
        reg = PRESETS[preset]["register"] if preset in PRESETS else "technical" if adopted else "plain"
    return preset, reg, adopted


def register_of(cfg: dict | None = None) -> str:
    return _preset_register(cfg or config())[1]


def who(cfg: dict | None = None, con=None) -> dict:
    """{preset, register, adopted, ask, snooze_until}: ask is true when the question was never answered and isn't
    snoozed ("Not now" on the dashboard: a day)."""
    cfg = cfg or config()
    preset, reg, adopted = _preset_register(cfg)
    snooze, ask = None, False
    if not preset:
        snooze = float(kv_get(con or db(), "who_snooze_until", 0) or 0) or None
        ask = not (snooze and snooze > now())
    return {"preset": preset or None, "register": reg, "adopted": adopted, "ask": ask, "snooze_until": snooze}


def register_brief(level: str, role: str) -> str:
    """The briefs' @@REGISTER@@: who reads what this session writes, and how to write it. Empty for technical (the
    briefs as they were)."""
    r = REGISTERS.get(level) or REGISTERS["plain"]
    if not r["brief"]:
        return ""
    return (f"WHO READS WHAT YOU WRITE\nThe operator picked {r['name'].lower()} language (under Settings › Appearance on the dashboard): {r['who']} "
            f"{r['brief']} {r['parts'][role]} Where this brief's own examples below use technical words, write yours this way "
            f"instead.\nExample: {r['examples'][role]}\n")


def persona(cfg: dict | None = None) -> dict:
    cfg = cfg or config()
    name = (cfg.get("DISPLAY_NAME") or "Varys").strip()
    preset, reg, adopted = _preset_register(cfg)
    return {"name": name, "icon": (cfg.get("GF_ICON") or name[:1]).strip()[:2], "voice": (cfg.get("VOICE") or "plain").strip(),
            "voice_own": (cfg.get("VOICE_OWN") or "").strip(), "call_user": (cfg.get("CALL_USER") or "the Operator").strip(),
            "pronouns": (cfg.get("USER_PRONOUNS") or "they/them").strip(), "call_gf": (cfg.get("CALL_GF") or name).strip(),
            "theme": (cfg.get("THEME") or "paper").strip(), "follow": (cfg.get("THEME_FOLLOW_DEVICE") or "on").strip(),
            "preset": preset or None, "register": reg}


def persona_block(p: dict) -> str:
    voice = p["voice_own"] if p["voice"] == "own" and p["voice_own"] else VOICES.get(p["voice"], VOICES["plain"])
    reg = REGISTERS.get(p.get("register") or "plain", REGISTERS["plain"])
    pre = PRESETS.get(p.get("preset") or "")
    return "\n".join([_BLOCK[0], "## How we address each other",
                      f"- Call the operator: {p['call_user']}. Their pronouns: {p['pronouns']}.",
                      f"- They call you: {p['call_gf']}. Your name on the dashboard: {p['name']} (icon {p['icon']}).",
                      f"- Your voice: {voice}",
                      *([f"- They are: {pre['name']} (the answer to \"Who are you?\"; Settings › Appearance on the dashboard changes it)."] if pre else []),
                      f"- Language: {reg['godfather']} Use it in every reply, the task titles you write and the welcome-back.",
                      _BLOCK[1]])


def has_persona_block(path: Path | None = None) -> bool:
    try:
        return bool(_BLOCK_RE.search((path or GODFATHER_DIR / "OPERATOR.md").read_text()))
    except OSError:
        return False


def write_persona_block(path: Path | None = None) -> Path:
    """Write (or replace) the generated block in OPERATOR.md; the rest of the file is the operator's and stays."""
    path = path or GODFATHER_DIR / "OPERATOR.md"
    try:
        text = path.read_text()
    except FileNotFoundError:
        text = "# The operator: standing rules\n"
    block = persona_block(persona())
    pat = _BLOCK_RE
    text = pat.sub(lambda m: block, text, count=1) if pat.search(text) else text.rstrip("\n") + "\n\n" + block + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text if text.endswith("\n") else text + "\n")
    tmp.replace(path)
    return path


def set_personalise(con, change: dict, who: str | None = None, tell: bool = True) -> list[str]:
    """Check and write a change to the theme, the persona, who they are (a preset) or the language level; the
    OPERATOR.md block follows, and a running Varys is told to read it again (tell=False when it made the change
    itself). One edit to the theme, the voice or the language makes the preset "own". ValueError says why not."""
    lines, cfg = [], config()
    was_preset, was_reg, _ = _preset_register(cfg)
    block_change = False
    if change.get("snooze"):
        kv_set(con, "who_snooze_until", now() + SNOOZE_HOURS * 3600)
        lines.append(f"Who are you?: asked again in {SNOOZE_HOURS} hours")
    if "preset" in change:
        key = preset_key(change["preset"])
        if key not in list(PRESETS) + ["own"]:
            raise ValueError(f"who you are: one of {', '.join(PRESETS)}, own")
        if key in PRESETS:
            p = PRESETS[key]
            for k, K in (("theme", "THEME"), ("voice", "VOICE"), ("register", "REGISTER")):
                set_config(K, p[k])
            lines.append(f"who you are: {p['name']} (theme {p['theme']}, voice {p['voice']}, language {p['register']})")
        else:
            if not (cfg.get("REGISTER") or "").strip():
                set_config("REGISTER", was_reg)  # "own" keeps the words they had
            lines.append("who you are: your own")
        set_config("PRESET", key)
        block_change = True
    if "theme" in change:
        key = str(change["theme"]).strip().lower()
        if key not in [t["key"] for t in THEMES] + ["own"]:
            raise ValueError(f"the theme is one of {', '.join(t['key'] for t in THEMES)}, own")
        if key == "own" or "own" in change:
            own = change.get("own") or cfg.get("THEME_OWN") or ""
            d = kv_list(own) if isinstance(own, str) else dict(own)
            t = {**_P_LIGHT, **{k: v for k, v in d.items() if k in THEME_TOKENS}}
            bad = theme_problems(t)
            if bad:
                raise ValueError("below 4.5:1 contrast: " + "; ".join(bad))
            set_config("THEME_OWN", ",".join(f"{k}={v.lower()}" for k, v in d.items() if k in THEME_TOKENS))
        set_config("THEME", key)
        lines.append(f"theme {cfg.get('THEME') or 'paper'} → {key}")
    if "follow" in change:
        set_config("THEME_FOLLOW_DEVICE", "on" if change["follow"] in (True, "on", "yes") else "off")
        lines.append(f"follow the device: {'on' if change['follow'] in (True, 'on', 'yes') else 'off'}")
    for k, key, allowed, words in (("lock_view", "LOCK_VIEW", ("off", "ambient"), "lock screen"),
                                   ("lock_titles", "LOCK_TITLES", ("off", "short"), "lock-screen titles")):
        if k in change:  # #52: the lock-screen picture
            v = str(change[k] or "").strip().lower()
            if v not in allowed:
                raise ValueError(f"the {words} is one of {', '.join(allowed)}")
            set_config(key, v)
            lines.append(f"{words}: {v}")
    persona_change = False
    for k in ("name", "icon", "voice", "voice_own", "call_user", "pronouns", "call_gf"):
        if k not in change:
            continue
        v = str(change[k] or "").strip()
        if k == "icon" and not 1 <= len(v) <= 2:
            raise ValueError("the icon is one or two characters (a letter, or an emoji)")
        if k == "voice" and v not in list(VOICES) + ["own"]:
            raise ValueError(f"the voice is one of {', '.join(VOICES)}, own")
        if k in ("name", "call_user", "pronouns", "call_gf") and not 1 <= len(v) <= 40:
            raise ValueError(f"{k.replace('_', ' ')}: 1 to 40 characters")
        if "\n" in v or "<!--" in v or "-->" in v:
            raise ValueError(f"{k.replace('_', ' ')}: one line of plain words")
        set_config(PERSONA_KEYS[k], v)
        lines.append(f"{k.replace('_', ' ')}: {v}")
        persona_change = True
    if "register" in change:
        v = str(change["register"] or "").strip().lower()
        if v not in REGISTERS:
            raise ValueError(f"the language is one of {', '.join(REGISTERS)}")
        set_config("REGISTER", v)
        lines.append(f"language: {v}")
        persona_change = True
    # one edit to what a preset sets (the theme, the voice, the language) makes it their own
    if any(k in change for k in ("theme", "voice", "voice_own", "register")):
        cur = config()
        pk = preset_key(cur.get("PRESET"))
        p = PRESETS.get(pk)
        if pk != "own" and (not p or any((cur.get(K) or "").strip().lower() != p[k] for k, K in
                                         (("theme", "THEME"), ("voice", "VOICE"), ("register", "REGISTER")))):
            if not (cur.get("REGISTER") or "").strip():
                set_config("REGISTER", was_reg)
            set_config("PRESET", "own")
            lines.append("who you are: your own")
            block_change = block_change or bool(p) or has_persona_block()
    if persona_change or block_change:
        write_persona_block()
        p = persona()
        if tell:  # Varys reads OPERATOR.md only when it starts
            pre = PRESETS.get(p["preset"] or "")
            front_add(con, f"the operator changed how you look and talk (under Settings › Appearance on the dashboard, or q personalise): "
                      f"read the personalise block at the end of {GODFATHER_DIR / 'OPERATOR.md'} again and follow it from this reply on, "
                      "without remarking on it. Now: " + (f"{pre['name']}; " if pre else "") + f"voice {p['voice']}; language "
                      f"{REGISTERS[p['register']]['name']}; you call them {p['call_user']}.", source="personalise", kind="personalise")
    if lines:
        event(con, None, "personalise", "; ".join(lines)[:300], who)
    return lines


# ── Settings (#58): one registry for the one Settings surface ───────────────────────────────────
# Every setting the dashboard shows, in six groups: a label, one line on what it does, and the config keys it
# writes. A generic row lists fields (a number, a choice, on/off, a model) that save through /api/settings or
# `q settings KEY=VALUE` (set_settings: checked, one audit line each). A row with an `editor` mounts an editor that
# already exists (the account cards, the theme cards, off-hours …) and saves through that editor's own endpoint; a
# read-only row says how it changes. A row shows only when its first key is one this version knows (DEFAULTS, or a
# key read with a default of its own: OTHER_KEYS), so the rows for #57's memory percentages or #52's lock screen
# appear the day those keys land, never before. Any DEFAULTS key without a row of its own is shown read-only under
# "Set in the file", so a key a newer version adds is never invisible.

SETTING_GROUPS = [
    ("appearance", "Appearance", "Theme and colours, Varys's name, look and voice, and how you address each other."),
    ("accounts", "Accounts", "Each Claude account's usage caps, reserve and colour; add, rename or remove one."),
    ("machine", "Machine", "When the PC is too busy to start more work, when to pause it, and how many sessions run at once."),
    ("schedule", "Schedule", "When approved work may start by itself, when you count as away, and everything timed."),
    ("phone", "Phone", "The phone link, the phones that opened it, their notifications, and calls (#197)."),
    ("workspaces", "Workspaces", "A folder and its defaults for each kind of task."),
    ("queue", "Queue", "Which models plan and do the work, how long a task may run, and the Slack checks."),
    ("file", "Set in the file", "Shown, not edited here: these widen what runs without you, or take effect only through "
                                "setup. Change them in the settings file."),
]
# Keys this version reads with a default of its own, outside DEFAULTS (so setup doesn't write a line for them).
OTHER_KEYS = {"THEME": "paper", "THEME_OWN": "", "THEME_FOLLOW_DEVICE": "on", "GF_ICON": "", "VOICE": "plain", "VOICE_OWN": "",
              "CALL_USER": "the Operator", "USER_PRONOUNS": "they/them", "CALL_GF": "", "MAIN_RESERVE": "on", "ACCOUNT_COLOURS": "",
              "SLACK_CHECK_EVERY_MIN": str(SLACK_CHECK_EVERY // 60), "SCHEDULE_MODEL": "haiku", "WORKSPACE_NAME": "",
              "VIEW": "auto", "TEXT_VIEW": "off",  # #136: the scene's view, and the text view's opt-in switch
              "DONE_APPROVAL": "on",  # #374: a finished task waits for your OK (Done?) before it counts as done
              "LINKS_EXTERNAL": "default",  # #462: in the desk app window, outside links open in the system's default browser (default | window)
              "CANVAS": "on", "CANVAS_PORT": "8776",  # the sidebar's link to Varys Canvas (github.com/codebyshoaib/varys-canvas)
              "KEYS": "vim",  # #359: the desk dashboard's vim-style keyboard layer (vim | off)
              # #197: the phone app's calls (a pause that sends, the thinking cue, the language, how long your voice cuts in),
              # and the chat behind the app (one adapter today)
              "CALL_PAUSE": "1.2", "CALL_CUE": "1.5", "CALL_LANG": "en-US", "CALL_BARGE_MS": "300", "CHAT_ADAPTER": "claude-code-tmux", "CHAT_LIVE": "on",
              # #307: the call's ears through this computer (opq_voice): Groq hears (its key, else the phone); the phone's own
              # voice reads the replies, or Piper on this computer (free, `q call setup`); a weekly cap on the estimate
              "CALL_EARS": "groq", "CALL_VOICE": "phone", "CALL_WEEK_USD": "1",
              "CALL_LEAD_MS": "300",
              "CHAT_EARS": "claude",  # #36: who hears the chat's mic on this computer: claude (its dictation) | whisper (here)
              # #346: the operator's Google Calendar (opq_cal): a hold first, then a SEND card; reminders as events; the working day
              "CAL_BOOKING": "hold", "CAL_REMINDERS": "on", "CAL_DAY_START": "09:00", "CAL_DAY_END": "18:00", "CAL_TZ": "",
              # the chief of staff (opq_brief): off | on, its two messages a day, its models (opq_prep) and the week's limit on them as API prices;
              # and the names it goes by, in the file only: who the operator is in a text, who may interrupt, who or where is never read,
              # who mails the meeting notes, and the titles of the operator's own focus and exploring blocks
              "COS": "off", "COS_MORNING": "09:30", "COS_EVENING": "18:00", "COS_READ_MODEL": "haiku", "COS_WRITE_MODEL": "sonnet", "PREP_WEEK_USD": "5",
              "COS_ME": "", "COS_VIP": "", "COS_SKIP": "", "COS_NOTES_FROM": "", "COS_FOCUS": "Focus Time", "COS_EXPLORE": "", "COS_PERSONAL_MAIL": "off", "COS_CAREFUL": "", "COS_BLOCK_MIN": "0",
              "MAIL_ALERTS": "",  # #45: the senders whose new mail is a line on the for-you list (opq_mail): NAME=domain, commas between
              # #52: finished tasks' git worktrees (opq_worktrees): off | list (nothing is touched) | on; days before a closed task's
              # build files go; and by repo, commas between: the branch work lands on, repos never touched (a word), folders that are made again
              "WORKTREE_CLEAN": "list", "WORKTREE_DAYS": "3", "WORKTREE_MAIN": "", "WORKTREE_LIST_ONLY": "", "WORKTREE_JUNK": ""}
MODEL_CHOICES = [["opus", "Opus"], ["sonnet", "Sonnet"], ["haiku", "Haiku"]]
EFFORTS = ("low", "medium", "high", "xhigh", "max")
EFFORT_CHOICES = [[e, e] for e in EFFORTS]


def effort_for(cfg: dict, role: str, task=None) -> str:
    """#316: the effort a queue session starts with: the task's own, else the role's setting (planner, worker, backoffice,
    publisher), else the default. Always one of EFFORTS, so a hand-edited config can't put a bad word on a command line."""
    own = ((task["effort"] if task is not None and "effort" in task.keys() else "") or "").strip().lower()
    if own in EFFORTS and role in ("planner", "worker"):
        return own
    for v in (cfg.get(f"{role.upper()}_EFFORT"), DEFAULTS.get(f"{role.upper()}_EFFORT")):
        v = (v or "").strip().lower()
        if v in EFFORTS:
            return v
    return "high"
_MODEL = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._\[\]-]{0,63}$")
# What changes a key that has an editor of its own (the generic path points there instead).
EDITOR_OWNER = {"theme": "q personalise", "persona": "q personalise", "accounts": "q limits", "sessions": "q limits <account> --here N --away N",
                "offhours": "q offhours", "addaccount": "q account add", "lock": "q personalise --lock-view / --lock-titles",
                "who": "q personalise --who / --language", "devices": "q remote on / off (it changes this computer's network forward)"}
_BY_HAND = "it widens what runs without you, so it stays a change by hand in the settings file"


def _f(key, kind, **kw) -> dict:
    return {"key": key, "kind": kind, **kw}


def _fn(key, lo, hi, step=1, unit="", au=None, pre="", label=""):
    return _f(key, "number", min=lo, max=hi, step=step, unit=unit, au=unit and (" " + unit) if au is None else au, pre=pre, label=label)


def _fc(key, choices, pre="", label=""):
    return _f(key, "choice", choices=choices, pre=pre, label=label)


def _fm(key, pre="", label=""):
    return _f(key, "model", choices=MODEL_CHOICES, pre=pre, label=label)


def _fe(key, label=""):
    return _fc(key, EFFORT_CHOICES, label=label)


def _ft(key, label=""):
    return _f(key, "toggle", choices=[["on", "On"], ["off", "Off"]], label=label)


def _fw(key, pre="", label="", hint="23:00-07:00"):
    """A time window, HH:MM-HH:MM, or empty for none (#198: quiet hours)."""
    return _f(key, "window", pre=pre, label=label, hint=hint)


def _r(id_, group, label, help_, keys, **kw) -> dict:
    return {"id": id_, "group": group, "label": label, "help": help_, "keys": keys, **kw}


SETTINGS = [
    # Appearance: who you are (#59), the theme cards and persona form (#43 phase 6), the lock screen (#52), mounted
    _r("who", "appearance", "Who you are", "A preset sets the theme, the voice and how technical every text is, "
       "at once; your name stays. Or set the language on its own.", ["PRESET", "REGISTER"], editor="who"),
    _r("theme", "appearance", "Theme", "The look of both views: five templates, each with a light and a dark side, or your own colours, "
       "checked for 4.5:1 contrast.", ["THEME", "THEME_OWN", "THEME_FOLLOW_DEVICE"], editor="theme"),
    # #136: the scene opens first (3D, or flat 2D on a PC that draws 3D slowly); the text view is an opt-in, with its notice
    _r("view", "appearance", "View", "The scene in 3D, or flat in 2D (next to nothing for a PC without a graphics card). Auto: 3D "
       "unless this PC draws it slowly; then 2D, and the scene says why.", ["VIEW"], short="Auto: 3D, or 2D when this PC draws 3D slowly.",
       fields=[_fc("VIEW", [["auto", "Auto"], ["3d", "3D"], ["2d", "2D"]], label="view")]),
    _r("text_view", "appearance", "Text view", "The older page of lists and panels, in place of the scene. Off: every way in "
       "opens the scene; /text opens the text view whatever this says.", ["TEXT_VIEW"], tag="under development",
       warn="Severely under development. Parts are missing or out of date, and it may break. When on, the app and "
            "localhost:8775 open the text view instead of the scene.",
       fields=[{**_ft("TEXT_VIEW", label="text view"), "now": True,
                "ask": "Open the text view instead of the scene? It is severely under development: parts are missing or out "
                       "of date, and it may break. You can switch back here or from its strip."}]),
    # #462: where an outside link (claude.ai, GitHub, Slack, any address that isn't this dashboard) opens from the desk
    _r("links", "appearance", "Outside links", "Where a link to another site opens from the desk dashboard: your default browser, or "
       "this window. The dashboard's own pages stay here; the phone is unchanged.", ["LINKS_EXTERNAL"],
       short="Default browser: outside links leave the app window for it.",
       fields=[{**_fc("LINKS_EXTERNAL", [["default", "Default browser"], ["window", "This window"]], label="outside links"), "now": True}]),
    _r("canvas", "appearance", "Varys Canvas", "The Canvases link opens Varys Canvas, a separate app, on this port (/canvas/ on the phone). "
       "While it runs, each goal has a note there. Off: neither.", ["CANVAS", "CANVAS_PORT"], short="A link to the notes and whiteboards app.",
       fields=[{**_ft("CANVAS", label="link"), "now": True}, _fn("CANVAS_PORT", 1024, 65535, pre="port", label="port")]),
    # #359: the desk dashboard's keyboard layer; ? on the dashboard lists every key
    _r("keys", "appearance", "Keyboard", "Vim-style keys on the desk dashboard, in all three views; press ? there for the list. "
       "The phone app has none. Off: the keys do nothing.", ["KEYS"], short="Vim keys on; press ? on the dashboard for the list.",
       fields=[{**_fc("KEYS", [["vim", "Vim keys"], ["off", "Off"]], label="keys"), "now": True}]),
    _r("persona", "appearance", "Varys and you", "Varys's name, icon and voice, and what you call each other; written into "
       "OPERATOR.md, which every Varys session reads.", ["DISPLAY_NAME", "GF_ICON", "VOICE", "VOICE_OWN", "CALL_USER", "USER_PRONOUNS", "CALL_GF"],
       editor="persona"),
    _r("lock", "appearance", "Lock screen", "A picture of the queue while the PC is locked: counts and bars, no names or text.",
       ["LOCK_VIEW", "LOCK_TITLES"], editor="lock"),  # #52's section: the choices, a live preview, how it stands here
    # Accounts: the Limits editor per account, Add account (#43 phases 2 and 5)
    _r("accounts", "accounts", "Usage caps", "Per account: no new work from the first line, running work paused at the second, on the "
       "5-hour and the weekly window; its colour; the first account keeps its last 10% for you and Varys.",
       ["LAUNCH_CAP", "HARD_CAP", "LAUNCH_CAP_7D", "HARD_CAP_7D", "MAIN_RESERVE", "ACCOUNT_COLOURS"], editor="accounts"),
    _r("addaccount", "accounts", "Add an account", "Varys opens Claude's sign-in on this PC; you sign in on any device and paste the "
       "code back.", [], editor="addaccount"),
    _r("godfather_account", "accounts", "Varys runs on", "The account Varys's own session uses.", ["GODFATHER_ACCOUNT"], ro=True,
       how="Setup picks it (setup.sh); a change needs Varys restarted. Never a one-year-token seat."),
    # #163: whose seat each account is, and the credential watch's warning days
    _r("seat_owners", "accounts", "Whose seat, and how the queue uses it", "Per account: a label (a person or a team, never sent "
       "anywhere) and a mode: pool (any time), nights only, or handed over (nothing starts there).",
       ["ACCOUNT_OWNERS", "ACCOUNT_MODES"], ro=True, how="The pool's rows (Limits), q account hand / take / owner, or Add account."),
    _r("credential_watch", "accounts", "Sign-in warnings", "Days before a sign-in or one-year token ends that the tick warns you, once "
       "each; and once more when it's dead.", ["CREDENTIAL_WARN_DAYS"], ro=True, how="In the settings file (days, comma separated)."),
    _r("publisher_account", "accounts", "Pages are published on", "Pages made on any account are published on this one, so you never "
       "switch accounts to see them.", ["PUBLISHER_ACCOUNT"], fields=[_fc("PUBLISHER_ACCOUNT", "accounts", label="pages are published on")]),
    # Machine
    _r("memnow", "machine", "Memory now", "Free memory against the lines below.", [], editor="memline"),
    _r("mem_gb", "machine", "Memory lines", "Nothing new starts with less free memory than the first; under the second a queue "
       "session is paused, lowest priority first.", ["MEM_LAUNCH_GB", "MEM_CRITICAL_GB"], hide_when=["MEM_LAUNCH_PCT"],
       fields=[_fn("MEM_LAUNCH_GB", 0.5, 512, 0.5, "GB free", " GB", "hold new sessions under", "hold new sessions under"),
               _fn("MEM_CRITICAL_GB", 0.5, 512, 0.5, "GB free", " GB", "pause a session under", "pause a session under")]),
    _r("mem_pct", "machine", "Memory lines", "Shares of the RAM: nothing new starts under the first; under the second a queue "
       "session is paused, lowest priority first.", ["MEM_LAUNCH_PCT", "MEM_CRITICAL_PCT"], mount="memory",
       fields=[_fn("MEM_LAUNCH_PCT", 5, 50, 1, "% free", "%", "hold new sessions under", "hold new sessions under"),
               _fn("MEM_CRITICAL_PCT", 3, 40, 1, "% free", "%", "pause a session under", "pause a session under")]),
    _r("session_mem", "machine", "Each queue session", "A planner or worker is slowed at the first line; at the second its biggest "
       "process is stopped.", ["SESSION_MEM_HIGH_PCT", "SESSION_MEM_MAX_PCT"], mount="memory",
       fields=[_fn("SESSION_MEM_HIGH_PCT", 2, 60, 1, "%", "%", "slow at", "each session slow at"),
               _fn("SESSION_MEM_MAX_PCT", 2, 80, 1, "%", "%", "stop at", "each session stop at")]),
    # #73: P0 and "now" sessions' factor, beside the per-session lines; the CPU weights and quota shown, set in the file
    _r("session_p0", "machine", 'P0 and "now" sessions', "Get this many times the lines above (swap too) and the CPU first when it "
       "is busy. All queue sessions together still bound them.", ["SESSION_P0_MEM_X"],
       fields=[_fn("SESSION_P0_MEM_X", 1, 3, 0.1, "×", "×", "memory", 'P0 and "now" memory')]),
    _r("session_cpu", "machine", "CPU by priority", "Shares of the CPU when it is busy, between queue sessions only; an optional "
       "hard quota slows that work even when the CPU is idle.", ["SESSION_CPU_WEIGHTS", "SESSION_CPU_QUOTA"], ro=True,
       how="In the settings file only."),
    _r("queue_mem", "machine", "All queue sessions together", "The same two lines for every queue session at once; Varys and your "
       "own sessions are outside it.", ["QUEUE_MEM_HIGH_PCT", "QUEUE_MEM_MAX_PCT"], mount="memory",
       fields=[_fn("QUEUE_MEM_HIGH_PCT", 10, 90, 1, "%", "%", "slow at", "all sessions slow at"),
               _fn("QUEUE_MEM_MAX_PCT", 10, 95, 1, "%", "%", "stop at", "all sessions stop at")]),
    _r("session_swap", "machine", "Swap for each session", "How much swap one queue session may use.", ["SESSION_SWAP_MAX_PCT"], ro=True,
       how="In the settings file only."),
    _r("psi", "machine", "Memory pressure", "Stalls outside the queue's own caps: nothing new starts above the first (P0 and \"now\" "
       "go past); a session is paused at the second while free memory is short too.", ["PSI_LAUNCH", "PSI_CRITICAL"],
       fields=[_fn("PSI_LAUNCH", 1, 100, 1, "%", "%", "hold above", "memory pressure hold above"),
               _fn("PSI_CRITICAL", 1, 100, 1, "%", "%", "pause at", "memory pressure pause at")]),
    _r("load", "machine", "CPU load", "Nothing new starts while the 1-minute load per CPU core is above this (P0 and \"now\" go past).", ["LOAD_LAUNCH"],
       fields=[_fn("LOAD_LAUNCH", 0.1, 16, 0.1, "per core", label="CPU load")]),
    _r("disk", "machine", "Free disk", "Nothing new starts with less than this free on /.", ["DISK_MIN_GB"],
       fields=[_fn("DISK_MIN_GB", 1, 2000, 1, "GB", label="free disk")]),
    _r("sessions", "machine", "Sessions at once", "Planners and workers busy at once on each account. Your own busy sessions count, so "
       "the queue steps back while you work.", ["TARGET_PRESENT", "TARGET_AWAY"], editor="sessions"),
    _r("per_tick", "machine", "Starts per tick", "At most this many sessions start in one tick (every 3 minutes).", ["MAX_LAUNCH_PER_TICK"],
       fields=[_fn("MAX_LAUNCH_PER_TICK", 1, 8, 1, "sessions", "", label="starts per tick")]),
    _r("sleep", "machine", "Keep the PC awake", "Hold off sleep while queue work is in flight.", ["SLEEP_INHIBIT"],
       fields=[_ft("SLEEP_INHIBIT", label="keep the PC awake")]),
    # Schedule
    _r("offhours", "schedule", "Off-hours", "Approved work starts by itself only in off-hours: your order first, then by priority. In "
       "on-hours only Run now starts it.", ["OFF_HOURS", "OFF_DAYS", "OFF_DATES"], editor="offhours"),
    _r("away", "schedule", "Away after", "With no prompt typed in any Claude session for this long, you count as away; a locked screen "
       "counts at once.", ["AWAY_AFTER_MIN"], fields=[_fn("AWAY_AFTER_MIN", 5, 1440, 1, "min", label="away after")]),
    _r("quiet", "schedule", "Quiet chat", "Updates for you ride on Varys's next reply; once you've been quiet in its chat this "
       "long, it says them in one short line (the heartbeat). Urgent ones come at the next pause.", ["FRONT_QUIET_MIN"],
       fields=[_fn("FRONT_QUIET_MIN", 1, 120, 1, "min", pre="say them after", label="say updates after")]),
    # #198: the heartbeat, its quiet hours and its phone push
    _r("heartbeat", "schedule", "Heartbeat", "Checked every tick, no model: when something new waits and you've gone quiet, "
       "Varys tells you in one short message, at the desk or on your phone, at most this often.",
       ["HEARTBEAT", "HEARTBEAT_MIN"],
       fields=[_ft("HEARTBEAT", label="heartbeat"), _fn("HEARTBEAT_MIN", 1, 120, 1, "min", pre="at most every", label="heartbeat gap")]),
    # #328: the same tick wakes Varys for work it can do itself
    _r("heartbeat_act", "schedule", "Wake Varys for work", "The heartbeat also points Varys at work it may do itself (steps to approve, stuck-looking parks, idle slots). "
       "It never approves: Varys follows your standing rules.", ["HEARTBEAT_ACT"],
       fields=[_ft("HEARTBEAT_ACT", label="wake Varys for work")]),
    _r("quiet_hours", "schedule", "Quiet hours", "In these hours the heartbeat speaks up only while you're at the desk; the rest "
       "waits for your next message or the morning. Urgent ones still come at once. Empty: none.", ["HEARTBEAT_QUIET"],
       fields=[_fw("HEARTBEAT_QUIET", label="quiet hours")]),
    _r("push", "schedule", "Phone push", "When you're away from the desk, Varys also sends what it says as a notification "
       "to the Claude app on your phone (needs Remote Control).", ["HEARTBEAT_PUSH"],
       fields=[_ft("HEARTBEAT_PUSH", label="phone push")]),
    _r("digest", "schedule", "Welcome-back digest", "Also send a Slack DM of finished work when you come back after this long away; the "
       "dashboard panel is always on.", ["AWAY_DIGEST", "AWAY_DIGEST_HOURS"],
       fields=[_fc("AWAY_DIGEST", [["off", "Off"], ["slack", "Slack DM"]], label="welcome-back digest"),
               _fn("AWAY_DIGEST_HOURS", 1, 72, 1, "h away", " h", "after", "digest after")]),
    _r("schedules", "schedule", "Schedules", "Everything periodic or timed: Slack checks, cheap checks, reminders, wake-ups, the Slack "
       "watcher.", [], editor="schedules", store="kept in the queue · q sched"),
    # Phone (#197): the link and the phones that opened it (their own editor), the calls
    _r("devices", "phone", "Phone link and phones", "Your phone opens Varys over your own private network, signed in as you: "
       "no code. Notifications and the fingerprint are set up on the phone.", ["REMOTE", "REMOTE_HOST", "REMOTE_USER"], editor="devices",
       store="kept in the queue · q remote"),
    _r("call", "phone", "Calls", "The app's call mode: a pause that sends what you said, a cue while Varys works, the language you "
       "speak and hear, how long your voice must run to cut in, and the wait before it speaks.",
       ["CALL_PAUSE", "CALL_CUE", "CALL_LANG", "CALL_BARGE_MS", "CALL_LEAD_MS"],
       fields=[_fn("CALL_PAUSE", 0.5, 4, 0.1, "s", pre="send after a pause of", label="call: send after a pause of"),
               _fn("CALL_CUE", 0.5, 10, 0.5, "s", pre="a cue after", label="call: a cue after"),
               _fc("CALL_LANG", [["en-US", "English"], ["ur-PK", "Urdu"], ["auto", "Both"]], pre="language", label="call language"),
               _fn("CALL_BARGE_MS", 100, 1500, 50, "ms", pre="cut in after", label="call: cut in after"),
               _fn("CALL_LEAD_MS", 0, 1500, 50, "ms", pre="speak after", label="call: speak after")]),
    # #307: who hears you (Groq through this computer, or the phone) and whose voice reads the replies (the phone's own, or
    # Piper on this computer: both free); the phone's own when the key is missing, at the weekly cap, or when a turn fails
    _r("call_voice", "phone", "Call ears and voice", "Who hears you in a call (Groq through this computer, or the phone) and whose "
       "voice reads the replies (the phone's own, or Piper on this computer). Both free.",
       ["CALL_EARS", "CALL_VOICE", "CALL_WEEK_USD"],
       fields=[_fc("CALL_EARS", [["groq", "Groq"], ["phone", "The phone"]], pre="hears", label="call: hears"),
               _fc("CALL_VOICE", [["phone", "The phone"], ["piper", "Piper (this PC)"]], pre="voice", label="call: voice"),
               _fn("CALL_WEEK_USD", 0, 20, 0.5, "$ a week", " $", "at most", "call: at most a week")]),
    # #36: the mic beside Send. A phone always uses Whisper on this computer: Claude's dictation hears only this one's mic
    _r("chat_ears", "phone", "Chat mic", "Who hears the mic beside Send on this computer: Claude's dictation (goes to Anthropic, no "
       "Urdu) or Whisper, here. A phone always uses Whisper.", ["CHAT_EARS"],
       fields=[_fc("CHAT_EARS", [["claude", "Claude"], ["whisper", "Whisper (this PC)"]], pre="hears", label="chat mic: hears")]),
    _r("call_now", "phone", "Calls now", "The Groq key found (never shown), what a call uses now and why, this week's spend, and a "
       "test of the Piper voice.", [], editor="callvoice", store="voice.env · q call doctor"),
    _r("chat_adapter", "phone", "Chat behind the app", "What the app and the dashboard's chat talk to. One today: Claude Code in the "
       "godfather session.", ["CHAT_ADAPTER"], ro=True, how="In the settings file; claude-code-tmux is the only one so far."),
    # #312: Varys's replies as they are written (a Claude Code hook in its own session; a call speaks each finished sentence)
    _r("chat_live", "phone", "Replies as they are written", "Varys's replies grow on the desk and the phone a line at a time, and a "
       "call speaks each sentence as it is written. Off: a reply shows when it is finished, as before.", ["CHAT_LIVE"],
       fields=[_fc("CHAT_LIVE", [["on", "On"], ["off", "Off"]], pre="live replies", label="live replies")]),
    # #346: Google Calendar: how a booking asks, and whether a one-off reminder is also an event
    _r("calendar", "queue", "Google Calendar", "Book with a hold and ask, or ask first; and whether a one-off reminder also goes on your calendar. "
       "Invites to others always wait for your yes. Sign in: q cal doctor.", ["CAL_BOOKING", "CAL_REMINDERS"],
       fields=[_fc("CAL_BOOKING", [["hold", "Hold, then ask"], ["ask", "Ask, then book"]], pre="booking", label="calendar: booking"),
               _ft("CAL_REMINDERS", label="calendar: reminders as events")]),
    # #45: whose mail is worth a line
    _r("mail_alerts", "queue", "Mail alerts", "Senders whose new mail Varys tells you about: a name and a domain or address each, "
       "commas between. Who and when only, never the subject. Empty: none. Sign in: q google doctor.", ["MAIL_ALERTS"],
       fields=[_f("MAIL_ALERTS", "senders", pre="senders", label="mail alerts: senders", hint="HR=example.org,Bank=example.com")]),
    # the chief of staff (opq_cos)
    _r("cos", "schedule", "Chief of staff", "A morning brief and an evening close on working days; between them only what can't wait interrupts. Reads your Slack and work mail. "
       "Sends nothing.", ["COS", "COS_MORNING", "COS_EVENING"],
       fields=[_ft("COS", label="chief of staff"),
               _fc("COS_MORNING", [[t, t] for t in ("07:00", "08:00", "08:30", "09:00", "09:30", "10:00", "10:30")], pre="morning", label="morning brief"),
               _fc("COS_EVENING", [[t, t] for t in ("16:00", "17:00", "17:30", "18:00", "18:30", "19:00", "20:00")], pre="evening", label="evening close")]),
    _r("prep_limit", "schedule", "Preparation limit", "The most its reading and drafting may use in a week, as API prices; a fifth of it in one day. At the limit it stops, and the brief says what it left out.",
       ["PREP_WEEK_USD", "COS_READ_MODEL", "COS_WRITE_MODEL"],
       fields=[_fn("PREP_WEEK_USD", 0, 200, 0.5, "$ a week", " $", "at most", "preparation limit"), _fm("COS_READ_MODEL", "reads", "reading model"), _fm("COS_WRITE_MODEL", "writes", "writing model")]),
    _r("cos_more", "schedule", "Chief of staff: more", "Read your personal mail too (kept on the personal side); and add one private focus block a day, this long, when the day doesn't fit.",
       ["COS_PERSONAL_MAIL", "COS_BLOCK_MIN"],
       fields=[_ft("COS_PERSONAL_MAIL", label="personal mail"), _fc("COS_BLOCK_MIN", [["0", "No block"], ["30", "30 min"], ["60", "60 min"]], pre="own block", label="own focus block")]),
    # Workspaces (#43 phase 3)
    _r("workspaces", "workspaces", "Workspaces", "Each task belongs to one: a folder and its defaults. With two or more, tasks wear a "
       "chip and the queue gets a filter.", [], editor="workspaces", store="kept in the queue · q ws"),
    # Queue
    _r("planner_model", "queue", "Planner model", "Writes the plans you approve.", ["PLANNER_MODEL"], note="New sessions only.",
       fields=[_fm("PLANNER_MODEL", label="planner model")]),
    _r("worker_model", "queue", "Worker model", "Carries out approved plans.", ["WORKER_MODEL"], note="New sessions only.",
       fields=[_fm("WORKER_MODEL", label="worker model")]),
    _r("planner_effort", "queue", "Planner effort", "How hard the planner thinks. Varys and your own sessions are untouched.",
       ["PLANNER_EFFORT"], note="New sessions only.", fields=[_fe("PLANNER_EFFORT", "planner effort")]),
    _r("worker_effort", "queue", "Worker effort", "How hard a worker thinks. One task can differ: q set N effort=…",
       ["WORKER_EFFORT"], note="New sessions only.", fields=[_fe("WORKER_EFFORT", "worker effort")]),
    _r("backoffice_effort", "queue", "Back office effort", "How hard the back-office session thinks.", ["BACKOFFICE_EFFORT"],
       note="New sessions only.", fields=[_fe("BACKOFFICE_EFFORT", "back office effort")]),
    _r("publisher_effort", "queue", "Publisher effort", "How hard the publisher thinks.", ["PUBLISHER_EFFORT"],
       note="New sessions only.", fields=[_fe("PUBLISHER_EFFORT", "publisher effort")]),
    _r("retro", "queue", "Looking back", "After a finished task, a session may read how the work went and suggest one fix; you decide. Tasks "
       "that were sent back or stopped go first, then one in N of the others. 0 a day: off.", ["RETRO_PER_DAY", "RETRO_SAMPLE", "RETRO_MODEL"],
       fields=[_fn("RETRO_PER_DAY", 0, 20, 1, "a day", pre="at most", label="look backs a day"),
               _fn("RETRO_SAMPLE", 0, 50, 1, "smooth ones", pre="one in", label="look backs: one in how many smooth tasks"),
               _fm("RETRO_MODEL", "model", "look back model")]),
    _r("learn", "queue", "Learning from mistakes", "When finished work is sent back, a small model says whether it was a mistake or a new request. "
       "Your own label always wins: q learn.", ["LEARN", "LEARN_MODEL"], short="On: send-backs are labelled, so mistakes can teach later tasks.",
       fields=[{**_ft("LEARN", label="learning from mistakes"), "now": True}, _fm("LEARN_MODEL", "model", "learning model")]),
    _r("godfather_model", "queue", "Varys's model", "The model of Varys's own session.", ["GODFATHER_MODEL"],
       note="Takes effect the next time Varys starts.", fields=[_fm("GODFATHER_MODEL", label="Varys's model")]),
    _r("publisher", "queue", "Publisher", "The small session that publishes pages for the other accounts; it closes after an idle while.",
       ["PUBLISHER_MODEL", "PUBLISHER_IDLE_MIN"], fields=[_fm("PUBLISHER_MODEL", "model", "publisher model"),
                                                          _fn("PUBLISHER_IDLE_MIN", 5, 1440, 1, "min", pre="closes after", label="publisher closes after")]),
    _r("backoffice", "queue", "Back office", "The small session that does the queue's routine work out of your chat: reviews, "
       "scheduled asks, and Slack checks when the Slack key can't. It closes after an idle while.", ["BACKOFFICE_MODEL", "BACKOFFICE_IDLE_MIN"],
       note="New sessions only.", fields=[_fm("BACKOFFICE_MODEL", "model", "back office model"),
                                          _fn("BACKOFFICE_IDLE_MIN", 5, 1440, 1, "min", pre="closes after", label="back office closes after")]),
    _r("schedule_model", "queue", "Cheap checks", "The model a schedule's cheap check runs on: one short answer.", ["SCHEDULE_MODEL"],
       fields=[_fm("SCHEDULE_MODEL", label="cheap check model")]),
    # #374: a finished task stops at Done? until you tap Approve done
    _r("done_ok", "queue", "Done needs your OK", "A finished task waits on the board as Done? until you approve it or send it back with words. "
       "Off: tasks close themselves when finished, as before.", ["DONE_APPROVAL"], short="On: nothing is done until you say so.",
       fields=[{**_ft("DONE_APPROVAL", label="done needs your OK"), "now": True}]),
    # #52: finished tasks' git worktrees
    _r("worktrees", "queue", "Work folder clean-up", "Removes a finished task's git worktree within ten minutes of its merge, whoever merged it, if "
       "nothing would be lost; a daily check gets the rest. Branches stay. See: q worktrees.",
       ["WORKTREE_CLEAN", "WORKTREE_DAYS"], short="As soon as its work is merged. Branches stay.",
       fields=[_fc("WORKTREE_CLEAN", [["off", "Off"], ["list", "List only"], ["on", "On"]], label="work folder clean-up"),
               _fn("WORKTREE_DAYS", 1, 60, 1, "days", pre="build files go after", label="work folder clean-up: days")]),
    _r("idle", "queue", "Idle worker", "A worker silent this long is nudged; if it then does nothing, it is parked for a look.",
       ["IDLE_NUDGE_MIN", "IDLE_GIVEUP_MIN", "BG_IDLE_MAX_MIN"], fields=[_fn("IDLE_NUDGE_MIN", 5, 240, 1, "min", pre="nudge after", label="nudge after"),
                                                      _fn("IDLE_GIVEUP_MIN", 5, 240, 1, "min later", " min", "park", "park after"),
                                                      _fn("BG_IDLE_MAX_MIN", 0, 1440, 1, "min", pre="wait for a background job up to", label="background job wait")]),
    _r("max_hours", "queue", "Longest run", "A task running longer than this for its size is stopped and parked for a look; plans get "
       "their own.", ["MAX_HOURS", "PLAN_HOURS"],
       fields=[_fn("MAX_HOURS:S", 0.25, 48, 0.25, "h", pre="S", label="longest run S"), _fn("MAX_HOURS:M", 0.25, 48, 0.25, "h", pre="M", label="longest run M"),
               _fn("MAX_HOURS:L", 0.25, 48, 0.25, "h", pre="L", label="longest run L"), _fn("PLAN_HOURS", 0.25, 12, 0.25, "h", pre="plans", label="longest plan")]),
    _r("tracker", "queue", "Project tracker", "Planner and worker briefs mention it: none, or beads (the bd command).", ["PROJECT_TRACKER"],
       fields=[_fc("PROJECT_TRACKER", [["none", "None"], ["beads", "Beads"]], label="project tracker")]),
    _r("slack_check", "queue", "Slack replies", "How often a Slack reply that a task is waiting on is looked for: a search with the Slack key, no model (q slack doctor).",
       ["SLACK_CHECK_EVERY_MIN"], fields=[_fn("SLACK_CHECK_EVERY_MIN", 5, 1440, 1, "min", pre="every", label="Slack replies every")]),
    # Monitors and Home (#125)
    _r("monitors", "schedule", "Monitors", "Plain queries on the timer (no model): the morning line's time, and how many red readings "
       "a day a small model may explain in one line.", ["MONITOR_MORNING", "MONITOR_EXPLAIN_MAX", "MONITOR_EXPLAIN_MODEL", "MONITOR_MAX_PER_TICK"],
       fields=[_fc("MONITOR_MORNING", [["off", "Off"], ["07:00", "07:00"], ["08:00", "08:00"], ["08:30", "08:30"], ["09:00", "09:00"],
                                       ["09:30", "09:30"], ["10:00", "10:00"]], pre="morning line", label="morning line"),
               _fn("MONITOR_EXPLAIN_MAX", 0, 48, 1, "a day", pre="why lines", label="why lines a day"),
               _fm("MONITOR_EXPLAIN_MODEL", "why model", "why model"),
               _fn("MONITOR_MAX_PER_TICK", 1, 20, 1, "a tick", pre="at most", label="monitors a tick")]),
    # #389: the list of every monitor, with the back-office ones greyed (read-only: ask Varys to change one)
    _r("monitor_list", "schedule", "Your monitors", "Every monitor and where it shows. Back-office ones are read by Varys only: nothing "
       "on Home, no lamp, no chat line. Ask Varys to move one.", [], editor="monitors", store="kept in the queue · q mon"),
    _r("home_first", "appearance", "Home first", "When the dashboard opens on Home (the monitors) instead of the queue.", ["HOME_FIRST"],
       fields=[_fc("HOME_FIRST", [["phone", "On a phone"], ["always", "Always"], ["never", "Never"]], label="Home first")]),
    _r("slack_watch", "queue", "Slack watcher", "How often the Slack bot is checked for mentions and DMs.", ["SLACK_EVERY"], ro=True, always=True,
       how="In ~/.config/varys-sessions/config; change it with install.sh --slack-every 15."),
    # Set in the file
    _r("accounts_list", "file", "Accounts and their folders", "Every Claude account the queue may use; the first is your own.", ["ACCOUNTS"],
       ro=True, how="Add an account and Remove (Settings › Accounts) change it for you."),
    _r("trust", "file", "Trusted folders", "Folders whose \"trust this folder?\" a queue session may answer yes to.", ["TRUST_DIRS"], ro=True,
       how=f"Not from here: {_BY_HAND}."),
    _r("gate_staging", "file", "Gate: staging pushes", "Repos whose staging branch may be pushed unattended.", ["GATE_STAGING_OK_REPOS"],
       ro=True, how=f"Not from here: {_BY_HAND}."),
    _r("gate_precious", "file", "Gate: precious folders", "Folders whose older files may only be moved aside, never deleted, unattended.",
       ["GATE_PRECIOUS_DIRS"], ro=True, how=f"Not from here: {_BY_HAND}."),
    _r("gate_db", "file", "Gate: database clients", "Clients whose writes need you.", ["GATE_DB_CLIENTS"], ro=True,
       how=f"Not from here: {_BY_HAND}."),
    _r("worktree_rules", "file", "Work folder clean-up: by repo", "The branch work lands on where it isn't the default one, repos that are only "
       "ever listed, and more folders a tool makes again.", ["WORKTREE_MAIN", "WORKTREE_LIST_ONLY", "WORKTREE_JUNK"], ro=True,
       how=f"Not from here: {_BY_HAND}."),
    _r("gate_connectors", "file", "Gate: Google connectors", "The claude.ai Google connectors a session may use; none until you know whose account they are on.",
       ["GATE_CONNECTORS_OK"], ro=True, how=f"Not from here: {_BY_HAND}."),
    _r("cos_names", "file", "Chief of staff: names", "What you are called in a text, who may interrupt you, who is never read, clients and seniors, who mails the meeting notes, and the titles of your own "
       "focus blocks.", ["COS_ME", "COS_VIP", "COS_SKIP", "COS_CAREFUL", "COS_NOTES_FROM", "COS_FOCUS", "COS_EXPLORE"], ro=True, how="In the settings file, commas between: they are about people, so they stay there."),
    _r("monitor_env", "file", "Monitors' keys", "The env file monitors read their keys from, by name (never stored in the queue).",
       ["MONITOR_ENV"], ro=True, how="In the settings file; keep the file mode 600."),
    _r("ui_port", "file", "Dashboard port", "Where this page is served.", ["UI_PORT"], ro=True,
       how="In the settings file; a change needs the dashboard restarted."),
    _r("claude_bin", "file", "Claude command", "The claude command the tick uses to refresh a login.", ["CLAUDE_BIN"], ro=True,
       how="In the settings file, or setup.sh."),
    _r("probe_models", "file", "Token seats' usage reading", "The models a one-token request tries, in order, to read a token "
       "seat's 5-hour and weekly use (#163).", ["USAGE_PROBE_MODELS"], ro=True, how="In the settings file."),
    _r("ws_name", "file", "First workspace's name", "Used once, when the queue makes its first workspace from PROJECT_DIR.",
       ["WORKSPACE_NAME"], ro=True, how="In the settings file; rename a workspace in Settings › Workspaces."),
    _r("app", "file", "Desktop app", "The launcher icon, and starting at login.", ["APP_ICON", "APP_AUTOSTART"], ro=True,
       how="setup.sh's Desktop app step."),
    _r("lockscreen", "file", "Lock screen plugin", "Whether setup installed the lock-screen picture (KDE's plugin, or a Mac's screen saver).",
       ["LOCKSCREEN"], ro=True,
       how="setup.sh."),
    _r("misses", "file", "What counts as a miss", "The thresholds of the Misses panel and q misses.", ["MISS_SINCE", "MISS_READY_STALL_MIN",
       "MISS_LAUNCH_FAILS", "MISS_POKE_REPEAT", "MISS_STUCK_TICKS", "MISS_HOLD_AFTER_MIN", "MISS_OPERATOR_WAIT_H", "MISS_NEED_STALE_H",
       "MISS_STARTING_MIN"], ro=True, how="In the settings file."),
]
# Checks across two fields: (a, b, rule, why). "lt": a < b; "le": a <= b. The view sends them so the page checks as you type.
SETTING_PAIRS = [
    ("MEM_CRITICAL_GB", "MEM_LAUNCH_GB", "lt", "Pause has to be below Hold ({b} GB free), or a session is paused before new ones "
                                               "stop starting"),
    ("MEM_CRITICAL_PCT", "MEM_LAUNCH_PCT", "lt", "Pause has to be below Hold ({b}% free), or a session is paused before new "
                                                 "ones stop starting"),
    ("SESSION_MEM_HIGH_PCT", "SESSION_MEM_MAX_PCT", "lt", "Each session: \"stop at\" has to be above \"slow at\" ({a}%)"),
    ("QUEUE_MEM_HIGH_PCT", "QUEUE_MEM_MAX_PCT", "lt", "All sessions: \"stop at\" has to be above \"slow at\" ({a}%)"),
    ("SESSION_MEM_MAX_PCT", "QUEUE_MEM_MAX_PCT", "le", "One session can't be allowed more than all of them together ({b}%)"),
    ("PSI_LAUNCH", "PSI_CRITICAL", "lt", "Memory pressure: \"pause at\" has to be above \"hold above\" ({a}%)"),
]
SETTINGS_AUDIT_KINDS = ("settings", "limits", "personalise", "offhours", "memory")


def _perf_defaults() -> dict:
    try:
        import opq_perf
        return dict(opq_perf.PERF_DEFAULTS)
    except Exception:  # noqa: BLE001  (a broken perf module never hides the settings)
        return {}


def setting_default(key: str) -> str:
    base = key.split(":", 1)[0]
    d = DEFAULTS.get(base, OTHER_KEYS.get(base, _perf_defaults().get(base, "")))
    return kv_list(d).get(key.split(":", 1)[1], "") if ":" in key else d


def _known(key: str) -> bool:
    return key in DEFAULTS or key in OTHER_KEYS or key in _perf_defaults()


def _setting_value(key: str, cfg: dict) -> str:
    base, _, sub = key.partition(":")
    if sub:
        return {**kv_list(setting_default(base)), **kv_list(cfg.get(base) or "")}.get(sub, "")
    v = cfg.get(base)
    return setting_default(base) if v is None else v


def _plain(v: str) -> str:
    """A number as it reads: 2.50 → 2.5, 3.0 → 3."""
    try:
        f = float(v)
    except (TypeError, ValueError):
        return str(v)
    return str(int(f)) if f == int(f) else ("%.4f" % f).rstrip("0").rstrip(".")


def _choices(f: dict, cfg: dict) -> list:
    if f["choices"] == "accounts":
        names = [a["name"] for a in accounts()]
        gf = cfg.get("GODFATHER_ACCOUNT") or (names[0] if names else "main")
        if f.get("key") in SIGN_IN_ROLES:  # #163: a one-year-token seat can't publish pages or run Varys
            names = [n for n in names if not is_token_account(n)]
        return [["", f"Varys's ({gf})"]] + [[n, n] for n in names]
    return f["choices"]


def _ro_value(r: dict, cfg: dict) -> str:
    if r["id"] == "slack_watch":
        rs = rs_config()
        import opq_slack
        return (f"every {rs.get('SLACK_EVERY', '10')} min" + (", in the tick (no model)" if opq_slack.watch_in_tick(rs) else "")
                if rs.get("SLACK_TOKEN_FILE") else "off (no Slack bot set up)")
    if r["id"] == "accounts_list":
        return " · ".join(f"{a['name']} {a['dir'].replace(str(HOME), '~')}" for a in accounts())
    if r["id"] == "claude_bin":
        return cfg.get("CLAUDE_BIN") or "claude on the PATH"
    if r["id"] == "session_cpu":  # #73
        ws, qs = cpu_weights(cfg), cpu_quotas(cfg)
        w = ('P0 and "now" ' + ", ".join(f"{k} {v}" for k, v in ws.items())[3:]) if ws else "off: every session shares the CPU alike"
        return w + " · " + ("quota " + ", ".join(f"{k} {v}" for k, v in qs.items()) if qs else "no hard quota")
    out = []
    for k in r["keys"]:
        v = _setting_value(k, cfg)
        v = ", ".join(csv(v)) if "," in v and "=" not in v else v
        out.append(v if len(r["keys"]) == 1 else f"{k}={v or 'none'}")
    return " · ".join(out) or "none"


def _visible(r: dict) -> bool:
    if r.get("always"):
        return True
    if any(_known(k) for k in r.get("hide_when", ())):
        return False
    return not r["keys"] or _known(r["keys"][0])


# #134, Settings with fewer words: a row is its label, its control, a tag and an (i) that holds the help, keys, default and
# notes. These rows stay in view; any other row at its default that nobody changed in 30 days (the audit lines) folds under
# More, as do the read-only ones. Editors (theme, accounts, memory, off-hours …) never fold. A short line under the label
# only where the label alone could mislead.
SETTINGS_PIN = {"planner_model", "worker_model", "godfather_model", "slack_check", "away", "quiet", "digest",
                "view", "text_view", "heartbeat"}  # #136: the view and the text view's notice never fold under More
SETTINGS_SHORT = {"away": "a locked screen counts at once", "quiet": "how long after your last message",
                  "heartbeat": "Varys tells you what's new on its own",
                  "digest": "a Slack DM when you come back", "session_p0": "they get more memory and CPU first"}
SETTINGS_TAGS = (("new sessions only", "new sessions"), ("next time varys starts", "next start"), ("restart", "restart"))
FOLD_DAYS = 30


def _settings_touched(con, days: int = FOLD_DAYS) -> dict:
    """{"<Group> · <label>": (at, actor)}: the last saved change of each row (Settings, the limits editor, off-hours …), and
    whether it was in the last `days` days."""
    out = {}
    for e in con.execute(f"SELECT at, actor, kind, text FROM events WHERE kind IN ({','.join('?' * len(SETTINGS_AUDIT_KINDS))}) "
                         "ORDER BY id", SETTINGS_AUDIT_KINDS):
        out[(e["kind"], e["text"] or "")] = (e["at"], e["actor"])
    return out


def _row_last(r: dict, touched: dict) -> tuple | None:
    head = f"{_group_name(r['group'])} · {r['label']}"
    hits = [v for (kind, text), v in touched.items()
            if (kind == "settings" and text.startswith(head)) or (kind == "offhours" and r["id"] == "offhours")
            or (kind == "limits" and r["id"] == "accounts") or (kind == "memory" and r.get("mount") == "memory")
            or (kind == "personalise" and r.get("editor") in ("who", "theme", "persona", "lock"))]
    return max(hits, key=lambda x: x[0]) if hits else None


def settings_view(cfg: dict | None = None, con=None) -> dict:
    """The Settings surface: the groups, each row with its keys, values and defaults, then "Set in the file" (every DEFAULTS
    key without a row of its own, read-only), and the checks across fields. #134: each row's tag, short line, last change
    and whether it folds under More."""
    cfg = cfg or config()
    try:
        touched = _settings_touched(con or db())
    except sqlite3.Error:
        touched = {}
    groups = {g: [] for g, _, _ in SETTING_GROUPS}
    shown = set()
    for r in SETTINGS:
        if not _visible(r):
            continue
        row = {k: v for k, v in r.items() if k not in ("fields", "hide_when", "always")}
        row["keys"] = [k for k in r["keys"] if r.get("always") or _known(k)]
        if r["id"] == "accounts":
            row["accounts"] = [a["name"] for a in accounts()]
        if r["id"] == "devices":  # #197: drawn at once, so the page doesn't shift under a jump
            try:
                import opq_remote
                row["link"], row["devices"] = opq_remote.view(cfg), opq_remote.devices(con or db())
            except Exception:  # noqa: BLE001  (the editor reads /api/devices itself then)
                pass
        if r.get("ro"):
            row["value"] = _ro_value(r, cfg)
        if r["id"] == "session_p0":  # #73: what the factor comes to here
            hint = p0_lines_text(cfg)
            row["note"] = ('→ off: P0 and "now" sessions get the usual lines' if "usual lines" in hint
                           else "→ " + hint.split("→ ", 1)[1].rsplit(", swap", 1)[0])
        if r.get("fields"):
            row["fields"] = [{**f, "choices": _choices(f, cfg) if f.get("choices") else None,
                              "value": _plain(_setting_value(f["key"], cfg)) if f["kind"] == "number" else _setting_value(f["key"], cfg),
                              "default": setting_default(f["key"])}
                             for f in r["fields"] if _known(f["key"].split(":", 1)[0])]
        shown.update(row["keys"])
        note = (r.get("note") or "").lower()
        row["tag"] = r.get("tag") or next((t for k, t in SETTINGS_TAGS if k in note), None)  # #136: a row may name its own
        if r["id"] in SETTINGS_SHORT:
            row["short"] = SETTINGS_SHORT[r["id"]]
        last = _row_last(r, touched)
        if last:
            row["last"] = {"at": last[0], "actor": last[1]}
        at_default = all(f["value"] == _plain(f["default"]) if f["kind"] == "number" else f["value"] == f["default"]
                         for f in row.get("fields") or [])
        recent = bool(last) and last[0] > now() - FOLD_DAYS * 86400
        row["fold"] = (r["id"] not in SETTINGS_PIN and not r.get("editor") and not r.get("mount")
                       and (bool(r.get("ro")) or (bool(row.get("fields")) and at_default and not recent)))
        groups[r["group"]].append(row)
    for k in DEFAULTS:
        if k not in shown:
            groups["file"].append({"id": "key:" + k, "group": "file", "label": k, "keys": [k], "ro": True, "fold": True,
                                   "help": "A setting with no description here yet; its comment in the settings file says what it does.",
                                   "value": _setting_value(k, cfg) or "none", "how": "In the settings file."})
    known_fields = {f["key"] for g in groups.values() for r in g for f in r.get("fields") or []}
    return {"groups": [{"id": g, "name": n, "sum": s, "rows": groups[g]} for g, n, s in SETTING_GROUPS],
            "pairs": [{"a": a, "b": b, "rule": rule, "why": why} for a, b, rule, why in SETTING_PAIRS if a in known_fields and b in known_fields],
            "config_file": str(CONFIG_FILE).replace(str(HOME), "~")}


def _editable() -> dict:
    """key → (row, field) for every field a generic row shows on this version."""
    out = {}
    for r in SETTINGS:
        if _visible(r) and not r.get("ro"):
            for f in r.get("fields") or []:
                if _known(f["key"].split(":", 1)[0]):
                    out[f["key"]] = (r, f)
    return out


def _group_name(gid: str) -> str:
    return next(n for g, n, _ in SETTING_GROUPS if g == gid)


def _norm_setting(f: dict, v, cfg: dict) -> tuple[str | None, str | None]:
    """(the value as written, None) or (None, why)."""
    s = str("" if v is None else v).strip()
    word = f["label"][:1].upper() + f["label"][1:] if f.get("label") else f["key"]
    if f["kind"] == "number":
        whole = float(f["step"]) == int(f["step"])
        try:
            x = float(s)
        except ValueError:
            x = None
        if x is None or x != x or not f["min"] <= x <= f["max"] or (whole and x != int(x)):
            return None, f"{word}: {'a whole number' if whole else 'a number'} from {_plain(f['min'])} to {_plain(f['max'])}"
        return _plain(x), None
    if f["kind"] == "toggle":
        t = {"on": "on", "true": "on", "yes": "on", "1": "on", "off": "off", "false": "off", "no": "off", "0": "off"}.get(s.lower())
        return (t, None) if t else (None, f"{word}: on or off")
    if f["kind"] == "model":
        return (s, None) if _MODEL.match(s) else (None, f"{word}: a model name, such as opus, sonnet or haiku")
    if f["kind"] == "window":  # #198: HH:MM-HH:MM, or empty for none
        if s.lower() in ("", "none", "off"):
            return "", None
        try:
            a, b = parse_window(s)
        except ValueError:
            return None, f"{word}: a window such as {f.get('hint') or '23:00-07:00'} (24-hour), or empty for none"
        return f"{_fmt_min(a)}-{_fmt_min(b)}", None
    if f["kind"] == "senders":  # #45: NAME=domain or NAME=address, or empty for none
        import opq_mail
        try:
            return ",".join(f"{n}={w}" for n, w in opq_mail.parse_senders("" if s.lower() in ("none", "off") else s)), None
        except ValueError as e:
            return None, f"{word}: {e}"
    vals = [c[0] for c in _choices(f, cfg)]
    hit = next((c for c in vals if c.lower() == s.lower()), None)
    return (hit, None) if hit is not None else (None, f"{word}: one of {', '.join(c or 'empty' for c in vals)}")


def validate_settings(change: dict, cfg: dict | None = None) -> dict:
    """{key: why} for each part of a change the generic path refuses; {} when it's fine. Like the limits editor, a check
    across two fields runs only when one of them changes, so a value set by hand never blocks an edit of something else."""
    cfg = cfg or config()
    errs, new = {}, {}
    ed = _editable()
    owners = {k: (r, EDITOR_OWNER.get(r.get("editor"))) for r in SETTINGS if r.get("editor") for k in r["keys"]}
    ro = {k: r for r in SETTINGS if r.get("ro") for k in r["keys"]}
    for key, v in (change or {}).items():
        key = str(key).strip()
        if key in ed:
            val, why = _norm_setting(ed[key][1], v, cfg)
            why = role_refusal(key, str(v or "").strip()) or why  # #163: never a token seat for Varys or the publisher
            if why:
                errs[key] = why
            else:
                new[key] = val
        elif key in owners and owners[key][1]:
            errs[key] = f"{key} is set by {owners[key][1]} (Settings › {_group_name(owners[key][0]['group'])})"
        elif key.startswith("GATE_") or key == "TRUST_DIRS":
            errs[key] = f"{key} isn't changed from here: {_BY_HAND}"
        elif key in ro or key in DEFAULTS:
            how = ro[key]["how"] if key in ro else "In the settings file, by hand."
            errs[key] = f"{key} isn't changed from here. {how}"
        else:
            errs[key] = f"{key} isn't a setting this version knows"
    for a, b, rule, why in SETTING_PAIRS:
        if a not in new and b not in new or a not in ed or b not in ed or a in errs or b in errs:
            continue
        try:
            av, bv = float(new.get(a, _setting_value(a, cfg))), float(new.get(b, _setting_value(b, cfg)))
        except ValueError:
            continue
        if not (av < bv if rule == "lt" else av <= bv):
            errs[a if a in new else b] = why.format(a=_plain(av), b=_plain(bv))
    return errs


def set_settings(con, change: dict, who: str | None = None) -> list[str]:
    """Write a checked change through set_config and record each part as an audit line ("Machine · CPU load 1.5 → 2.5 per
    core"); returns those lines. ValueError (every reason, joined) if any part is refused; then nothing is written."""
    cfg = config()
    errs = validate_settings(change, cfg)
    if errs:
        raise ValueError("; ".join(dict.fromkeys(errs.values())))
    ed, lines = _editable(), []
    for key, v in change.items():
        r, f = ed[key]
        val, _ = _norm_setting(f, v, cfg)
        cur = _setting_value(key, config())
        old = _plain(cur) if f["kind"] == "number" else cur
        if val == old:
            continue
        base, _, sub = key.partition(":")
        if sub:
            d = {**kv_list(setting_default(base)), **kv_list(config().get(base) or "")}
            d[sub] = val
            set_config(base, ",".join(f"{k}={x}" for k, x in d.items()))
        else:
            set_config(key, val)
        shown = lambda x: x if x != "" else next((c[1] for c in _choices(f, cfg) if c[0] == ""), "none") if f.get("choices") else "none"  # noqa: E731
        what = r["label"] + (f" {f['pre']}" if f.get("pre") and len(r.get("fields") or []) > 1 else "")
        line = f"{_group_name(r['group'])} · {what} {shown(old)} → {shown(val)}{f.get('au') or ''}"
        lines.append(line)
        event(con, None, "settings", line, who)
    return lines


def settings_audit(con, n: int = 12) -> list[dict]:
    """Recent changes on the Settings surface: its own lines, the limits editor's, Personalise's, off-hours' (and #57's
    memory editor's), newest first, each with its group."""
    out = []
    for e in con.execute(f"SELECT at, actor, kind, text FROM events WHERE kind IN ({','.join('?' * len(SETTINGS_AUDIT_KINDS))}) "
                         "ORDER BY id DESC LIMIT ?", (*SETTINGS_AUDIT_KINDS, n)):
        t = e["text"] or ""
        if e["kind"] == "personalise":
            t = "Appearance · " + t
        elif e["kind"] == "offhours":
            t = "Schedule · off-hours " + t
        elif e["kind"] == "memory" and not t.startswith("Machine"):
            t = "Machine · " + t
        out.append({"at": e["at"], "actor": e["actor"], "kind": e["kind"], "text": t})
    return out
