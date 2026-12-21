"""rc — the session tools' commands, on the sessions module (#263: once bash on tmux, now Python on any backend).

    rc-new     start a Claude Code session in the background, connected to the Claude app (Remote Control)
    rc-close   finish with one: /exit, close it, release its bead claim and remove a clean worktree
    rc-ensure  keep the always-on sessions running (the launcher, the Slack watcher)
    rc-prune   clear finished bead worktrees, archiving what can't be rebuilt

Each old name is a thin launcher that calls main("<name without rc->", argv). Settings come from
~/.config/varys-sessions/config (written by install.sh; KEY='value' lines) over the environment, over the defaults.
Written for Python 3.9 and the standard library.
"""
from __future__ import annotations

import datetime
import glob
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
import portable  # noqa: E402
import sessions  # noqa: E402

LAUNCHER_SESSION = "rc-launcher"
WATCH_SESSION = "slack-watch"


# ── settings (common.sh's) ───────────────────────────────────────────────────────────────────

def _home() -> Path:
    return Path(os.environ.get("HOME") or str(Path.home()))


def read_config(path) -> dict:
    """KEY=value lines of a file bash would source (install.sh writes 'single-quoted' values)."""
    out = {}
    try:
        text = Path(path).read_text()
    except OSError:
        return out
    for line in text.splitlines():
        m = re.match(r"\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)=(.*)$", line)
        if not m:
            continue
        raw = m.group(2).strip()
        try:
            words = shlex.split(raw, comments=True)
        except ValueError:
            continue
        val = words[0] if words else ""
        if not raw.startswith("'"):
            val = os.path.expanduser(os.path.expandvars(val))
        out[m.group(1)] = val
    return out


class Config:
    """common.sh's settings: the config file, then the environment, then the defaults."""

    def __init__(self):
        home = _home()
        self.home = home
        self.path = Path(os.environ.get("RS_CONFIG") or home / ".config/varys-sessions/config")
        file = read_config(self.path)

        def get(key, default=""):
            # as common.sh had it: the file (sourced) over the environment, then the default for anything empty
            v = file[key] if key in file else (os.environ.get(key) or "")
            return v if v != "" else default
        self.get = get
        host = (subprocess.run(["hostname", "-s"], capture_output=True, text=True).stdout.strip()
                if shutil.which("hostname") else "") or "this computer"
        self.project_dir = get("PROJECT_DIR", str(home))
        self.launcher_name = get("LAUNCHER_NAME", f"{host} launcher")
        self.launcher = get("LAUNCHER", "on")
        self.owner = get("OWNER", os.environ.get("USER", ""))
        self.permission_mode = get("PERMISSION_MODE", "")
        self.login_shell = get("LOGIN_SHELL", os.environ.get("SHELL") or "/bin/bash")
        self.slack_token_file = get("SLACK_TOKEN_FILE", "")
        self.slack_every = get("SLACK_EVERY", "10")
        self.slack_watch_in = get("SLACK_WATCH_IN", "session")
        rs_path = get("RS_PATH", "")
        if rs_path:  # services start with a bare PATH; the config keeps the one install.sh saw
            os.environ["PATH"] = rs_path + os.pathsep + os.environ.get("PATH", "")
        self.claude_bin = get("CLAUDE_BIN", "") or shutil.which("claude") or str(home / ".local/bin/claude")
        self.bin = home / ".local/share/varys-app/bin"  # Varys: never ~/.local/bin, where upstream's are
        self.launcher_dir = home / ".local/share/varys-rc-launcher"
        self.watch_dir = home / ".local/share/varys-slack-watch"
        self.os = os.environ.get("RS_OS") or (os.uname().sysname if hasattr(os, "uname") else "Windows")


CFG: Config | None = None


def cfg() -> Config:
    global CFG
    if CFG is None:
        CFG = Config()
    return CFG


# ── Claude's sessions on disk, and processes ─────────────────────────────────────────────────

def json_field(path, key: str) -> str:
    """A string field of a flat JSON file ('' when missing)."""
    try:
        v = json.loads(Path(path).read_text()).get(key)
        return v if isinstance(v, str) else ""
    except (OSError, ValueError, AttributeError):
        pass
    try:
        m = re.search(rf'"{re.escape(key)}": *"([^"]*)"', Path(path).read_text())
        return m.group(1) if m else ""
    except OSError:
        return ""


def claude_dirs() -> list[Path]:
    """Each Claude account (a CLAUDE_CONFIG_DIR) keeps its own sessions/ folder: ~/.claude by default, ~/.claude2 or
    ~/.claude-profiles/<name> for another one. All of them."""
    home = _home()
    cands = [os.environ.get("CLAUDE_CONFIG_DIR") or "", str(home / ".claude")]
    cands += sorted(glob.glob(str(home / ".claude[0-9]*"))) + sorted(glob.glob(str(home / ".claude-profiles/*")))
    out, seen = [], set()
    for d in cands:
        if d and d not in seen and Path(d, "sessions").is_dir():
            seen.add(d)
            out.append(Path(d))
    return out


def session_file(pid) -> Path | None:
    for d in claude_dirs():
        f = d / "sessions" / f"{pid}.json"
        if f.is_file():
            return f
    return None


def session_status(pid) -> str:
    f = session_file(pid)
    return json_field(f, "status") if f else ""


def session_cwd(pid) -> str:
    f = session_file(pid)
    return json_field(f, "cwd") if f else ""


def _ps_pairs() -> list[tuple[str, str]]:
    return [(str(a), str(b)) for a, b, _n, _r in portable.process_table()]


def children_of(pid) -> list[str]:
    """Its child processes (the process table: ps, not pgrep -P, which BSD's pgrep (macOS) wants a pattern for; Windows' Toolhelp)."""
    return [a for a, b in _ps_pairs() if b == str(pid)]


def parent_of(pid) -> str:
    return next((b for a, b in _ps_pairs() if a == str(pid)), "")


def rss_mb(pid) -> str:
    kb = next((r for a, _b, _n, r in portable.process_table() if str(a) == str(pid)), 0)
    return str(kb // 1024) if kb else ""


def claude_pid(name: str) -> str | None:
    """The Claude process in a session: its first process or the first descendant that has a
    <account>/sessions/<pid>.json status file (a wrapper may sit between them)."""
    first = sessions.pid(name)
    queue = [first] if first else []
    seen = set()
    while queue:
        p = queue.pop(0)
        if not p or p in seen:
            continue
        seen.add(p)
        if session_file(p):
            return p
        queue += children_of(p)
    return None


def pane(name: str) -> str:
    return sessions.read(name) or ""


def nonblank(text: str) -> list[str]:
    return [ln for ln in (text or "").splitlines() if ln.strip()]


def claude_json_path() -> Path:
    """The file Claude Code keeps its per-folder answers in (trust): ~/.claude.json, or <CLAUDE_CONFIG_DIR>/.claude.json."""
    ccd = os.environ.get("CLAUDE_CONFIG_DIR") or ""
    return Path(ccd) / ".claude.json" if ccd else _home() / ".claude.json"


def trust_folder(folder) -> bool:
    """Mark a folder trusted in Claude's own settings (what answering "Yes, I trust this folder" does). Background sessions
    (`claude --bg`, Windows) can't be asked: they refuse an untrusted folder. Only for a folder this setup made."""
    f = claude_json_path()
    try:
        data = json.loads(f.read_text()) if f.exists() else {}
        proj = data.setdefault("projects", {}).setdefault(str(Path(folder)).replace("\\", "/") if portable.WINDOWS else str(Path(folder)), {})
        if proj.get("hasTrustDialogAccepted") is True:
            return True
        proj["hasTrustDialogAccepted"] = True
        tmp = f.with_name(f.name + ".gf-tmp")
        tmp.write_text(json.dumps(data, indent=2))
        os.replace(tmp, f)
        return True
    except (OSError, ValueError):
        return False


def start_session(name: str, folder, inner: str, caps: dict | None = None, argv: list[str] | None = None) -> bool:
    """A detached session running <inner> in your login shell, with your terminal's profile and none of the
    CLAUDECODE / CLAUDE_CODE_* variables of whatever called it (Claude Code refuses to start inside another session
    when those are set). It is kept after its command ends (remain-on-exit) so a death at startup can be read; callers
    let it go. caps (rc-new's cap flags): {slice, high, max, swap[, cpu_weight, cpu_quota]}."""
    c = cfg()
    e = os.environ
    if sessions.BACKEND == "bg" and argv:
        # `claude --bg`: the session's environment is this one's, minus the markers of whatever called us (Claude Code refuses
        # to start inside another session), with no login shell in between; PATH is the one setup saw (a service has a bare one).
        env = {k: v for k, v in e.items() if not (k == "CLAUDECODE" or k.startswith("CLAUDE_CODE_"))}
        return sessions.start(name, argv, cwd=str(folder), env=env, size=(200, 50), keep_on_exit=True, caps=caps, own_scope=True)
    home = str(c.home)
    user = e.get("USER") or e.get("LOGNAME") or ""
    window = {"HOME": home, "USER": user, "LOGNAME": user, "SHELL": c.login_shell, "PATH": e.get("PATH", "")}
    if c.os == "Darwin":
        window["LANG"] = e.get("LANG") or "en_US.UTF-8"
        if e.get("TMPDIR"):
            window["TMPDIR"] = e["TMPDIR"]
    else:
        uid = os.getuid() if hasattr(os, "getuid") else 0
        window["LANG"] = e.get("LANG") or "C.UTF-8"
        window["XDG_RUNTIME_DIR"] = e.get("XDG_RUNTIME_DIR") or f"/run/user/{uid}"
        window["DBUS_SESSION_BUS_ADDRESS"] = e.get("DBUS_SESSION_BUS_ADDRESS") or f"unix:path=/run/user/{uid}/bus"
    if e.get("REPO"):
        window["REPO"] = e["REPO"]
    if e.get("SESSIONS_BACKEND"):  # Varys: a backend chosen by hand (tmux instead of herdr) holds inside the session too
        window["SESSIONS_BACKEND"] = e["SESSIONS_BACKEND"]
    # What the terminal can do: with neither TERM nor COLORTERM, Claude Code draws without colour. tmux passes 24-bit
    # colour on to a terminal that shows it and maps it down for one that doesn't.
    window["TERM"] = sessions.default_terminal()
    window["COLORTERM"] = "truecolor"
    # Nobody answers a question in these sessions' shell: oh-my-zsh's "Would you like to update? [Y/n]" at startup left
    # the operator queue's back office with no Claude in it for a day (11 Nov). Off here only.
    window["DISABLE_AUTO_UPDATE"] = "true"
    # Which Claude account to run on (never ~/.claude itself: set explicitly, Claude reads ~/.claude/.claude.json
    # instead of ~/.claude.json and starts as a fresh install), and the operator queue's markers (OPQ_*).
    ccd = e.get("CLAUDE_CONFIG_DIR") or ""
    if ccd and ccd.rstrip("/") != f"{home}/.claude":
        window["CLAUDE_CONFIG_DIR"] = ccd
    for k in sorted(e):
        if k.startswith("OPQ_"):
            window[k] = e[k]
    # Varys: after the profile has run (it may put ~/.local/bin, where upstream's q lives, first), Varys' own bin goes
    # first, so q, q-gate … in this session are always Varys'
    inner = f'export PATH={sessions.quote(str(c.bin))}:"$PATH"; {inner}'
    return sessions.start(name, [c.login_shell, "-ic", inner], cwd=str(folder), env=window, size=(200, 50),
                          keep_on_exit=True, caps=caps, own_scope=True)


def answer_trust(name: str) -> bool:
    """Choose "Yes, I trust this folder" in Claude Code's trust menu. Callers decide when that's safe."""
    for _ in range(4):
        if "❯ Yes, I trust this folder" in pane(name):
            sessions.keys(name, "C-m")
            time.sleep(5)
            return True
        sessions.keys(name, "Down")
        time.sleep(0.5)
    return False


def fmt_time(t) -> str:
    """A unix time as "Wed 28 Oct 15:24"."""
    return time.strftime("%a %d %b %H:%M", time.localtime(int(float(t))))


def _say(*lines, err=False):
    for ln in lines:
        print(ln, file=sys.stderr if err else sys.stdout, flush=True)


def _usage(text: str, code: int = 0):
    print(text.strip("\n"), file=sys.stdout if code == 0 else sys.stderr)
    sys.exit(code)


# ── rc-new ───────────────────────────────────────────────────────────────────────────────────

NEW_USAGE = """
rc-new — start a Claude Code session on this computer in the background, connected to the Claude app
(Remote Control), so it can be used from the phone and continued at the computer.

  rc-new <name> [--prompt "first message"] [--dir <folder>] [--overnight]
  rc-new <name> --resume [<session>]                  reopen a closed session, conversation and all
  rc-new <name> --bead bd-xxxx [--base <branch>]      projects with the bead harness
  rc-new --list
  CLAUDE_CONFIG_DIR=~/.claude2 rc-new <name> …      on another Claude account

  <name>      letters, digits, - and _: the background session's name and the session's name in the app
  --prompt    first message to send the new session
  --dir       folder to open in (default: PROJECT_DIR in ~/.config/varys-sessions/config)
  --overnight for work left running unattended: bypass permissions mode (no approval prompts). With
              the varys skill installed its gate runs too, answering the prompts bypass mode
              still raises and blocking only what the operator must decide (production, sends, money).
              It sends one phone notification when done or stuck
  --resume    reopen a closed session (its name or id; default <name>) in the folder it ran in.
              Refused while it is still running anywhere: two copies would split the conversation.
  --permission-mode <mode>   instead of PERMISSION_MODE from the config
  --settings <file>          extra Claude settings for this session (e.g. hooks)
  --model <model>            model for this session
  --effort <level>           effort for this session: low, medium, high, xhigh or max (Claude's --effort)
  --trust     if Claude asks whether to trust the folder, answer yes (only for a folder you made)
  --bead      start through the project's .claude/scripts/claude-on-bead.sh: own worktree + bead
              claim. REPO=<folder> in the environment picks the repo, as with the wrapper itself.
  --base      base branch for the bead worktree
  --slice <name> --mem-high <size> --mem-max <size> --swap-max <size>
              a memory cap (all four together; Linux with systemd): the session runs in a scope of its own in that
              slice, slowed at --mem-high, its biggest process stopped at --mem-max (the rest carries on), at most
              --swap-max of swap. Sizes as systemd takes them (3276M, 2G). Skipped where systemd can't (macOS).
  --cpu-weight <1-10000> --cpu-quota <N%>
              with the memory cap: the scope's CPU weight (CPUWeight; the kernel's usual is 100, so 400 gets the CPU
              first when it is busy) and a hard quota (CPUQuota, a share of one core, e.g. 200%). Each optional.

At the computer: close it on the phone ("we're done"), then `claude` and pick it in /resume.
To share it live instead: {attach}   (leave it running again: {detach})
"""

OVERNIGHT = ("[Unattended: I'm away until morning, so keep going without waiting for me and stop only if you're truly "
             "blocked. Don't ask me questions: make the call and note it. If a step is blocked as operator-only, prepare "
             "it fully, say exactly what's waiting, and carry on with the rest. When you finish or get blocked, send me "
             "one push notification (under 200 characters): what's done and what needs me.]")


def _gate_settings() -> Path:
    """The varys skill's gate for unattended sessions (see its SKILL.md)."""
    return _home() / ".local/share/varys/worker-settings.json"


def find_session(key: str) -> tuple[str, str] | None:
    """(session id, folder) of the newest transcript with that name or id, on this account (transcripts belong to the
    account that wrote them)."""
    p = Path(os.environ.get("CLAUDE_CONFIG_DIR") or _home() / ".claude") / "projects"

    def newest(files):
        return sorted(files, key=lambda f: os.path.getmtime(f) if os.path.exists(f) else 0, reverse=True)
    f = next(iter(newest(glob.glob(str(p / "*" / f"{key}.jsonl")))), None)
    if not f:
        pat = re.compile(r'"customTitle": ?"' + re.escape(key) + '"')
        for cand in newest(glob.glob(str(p / "*" / "*.jsonl")))[:400]:
            try:
                if pat.search(Path(cand).read_text(errors="replace")):
                    f = cand
                    break
            except OSError:
                continue
    if not f:
        return None
    try:
        m = re.search(r'"cwd": ?"([^"]*)"', Path(f).read_text(errors="replace"))
    except OSError:
        m = None
    return Path(f).stem, (m.group(1) if m else "")


def running_pid(sid: str) -> str | None:
    """The pid of a live Claude process serving that session, if any."""
    pat = re.compile(r'"sessionId": ?"' + re.escape(sid) + '"')
    for d in claude_dirs():
        for f in glob.glob(str(d / "sessions" / "*.json")):
            try:
                if not pat.search(Path(f).read_text(errors="replace")):
                    continue
            except OSError:
                continue
            pid = Path(f).stem
            if portable.pid_alive(pid):
                return pid
    return None


def _value(args: list[str], i: int, flag: str, prog: str) -> str:
    if i + 1 >= len(args):
        _say(f"{prog}: {flag} needs a value", err=True)
        sys.exit(1)
    return args[i + 1]


def cmd_new(argv: list[str]) -> int:
    c = cfg()
    usage = NEW_USAGE.format(attach=sessions.attach_hint("<name>"), detach=sessions.detach_hint())
    os.environ.pop("TMUX", None)  # started from inside a session (the launcher): not nesting
    if not argv:
        _usage(usage, 1)
    if argv[0] in ("-h", "--help"):
        _usage(usage, 0)
    if argv[0] == "--list":
        up = sessions.panes()
        if not up:
            print("no background sessions")
        for n in up:
            when = sessions.created(n)
            print(f"{n}: started {fmt_time(when)}" if when else n)
        return 0
    name, args = argv[0], argv[1:]
    if not re.fullmatch(r"[A-Za-z0-9_-]+", name):
        _say("rc-new: name must be letters, digits, - or _", err=True)
        return 1
    if sessions.alive(name):
        _say(f"rc-new: session '{name}' already exists — {sessions.attach_hint(name)}", err=True)
        return 1
    o = {"bead": "", "base": "", "prompt": "", "dir": os.environ.get("RC_NEW_DIR") or c.project_dir,
         "mode": c.permission_mode, "settings": "", "model": "", "effort": ""}
    caps = {"slice": "", "high": "", "max": "", "swap": "", "cpu_weight": "", "cpu_quota": ""}
    trust = overnight = False
    resume = ""
    valued = {"--bead": ("o", "bead"), "--base": ("o", "base"), "--prompt": ("o", "prompt"), "--dir": ("o", "dir"),
              "--permission-mode": ("o", "mode"), "--settings": ("o", "settings"), "--model": ("o", "model"), "--effort": ("o", "effort"),
              "--slice": ("c", "slice"), "--mem-high": ("c", "high"), "--mem-max": ("c", "max"),
              "--swap-max": ("c", "swap"), "--cpu-weight": ("c", "cpu_weight"), "--cpu-quota": ("c", "cpu_quota")}
    i = 0
    while i < len(args):
        a = args[i]
        if a in valued:
            where, key = valued[a]
            (o if where == "o" else caps)[key] = _value(args, i, a, "rc-new")
            i += 2
        elif a == "--trust":
            trust, i = True, i + 1
        elif a == "--overnight":
            overnight, i = True, i + 1
        elif a == "--resume":
            if i + 1 < len(args) and not args[i + 1].startswith("-"):
                resume, i = args[i + 1], i + 2
            else:
                resume, i = name, i + 1
        else:
            _say(f"rc-new: unknown argument {a}", err=True)
            _usage(usage, 1)
    mem = [caps[k] for k in ("slice", "high", "max", "swap")]
    if any(mem) and not all(mem):
        _say("rc-new: --slice needs --mem-high, --mem-max and --swap-max (all four, or none)", err=True)
        return 1
    if caps["cpu_weight"] or caps["cpu_quota"]:
        if not caps["slice"]:
            _say("rc-new: --cpu-weight and --cpu-quota need the memory cap flags (--slice …): they set that scope's CPU", err=True)
            return 1
        w = caps["cpu_weight"]
        if w and (not w.isdigit() or not 1 <= int(w) <= 10000):
            _say(f"rc-new: --cpu-weight is a whole number from 1 to 10000 (the kernel's usual is 100), not '{w}'", err=True)
            return 1
        q = caps["cpu_quota"]
        if q and not re.fullmatch(r"[0-9]+(\.[0-9]+)?%", q):
            _say(f"rc-new: --cpu-quota is a share of one core, such as 200%, not '{q}'", err=True)
            return 1
    folder = o["dir"]
    sid = ""
    if resume:
        found = find_session(resume)
        if not found:
            _say(f"rc-new: no conversation called '{resume}' found to reopen", err=True)
            return 1
        sid, folder = found
        pid = running_pid(sid)
        if pid:
            where = next((s for s, p in sessions.all_panes() if p == pid or pid in children_of(p)), "")
            _say(f"rc-new: '{resume}' is still running (pid {pid}{', session ' + where if where else ''}). Close it first "
                 f"(rc-close{' ' + where if where else ''}); a second copy would split the conversation.", err=True)
            return 1
    if not Path(folder).is_dir():
        _say(f"rc-new: no such folder: {folder}", err=True)
        return 1

    flags = ["--remote-control", name, "-n", name]
    # #163: a profile on a one-year token (env.CLAUDE_CODE_OAUTH_TOKEN pinned in its settings.json, or the original's older
    # .oauth-token file) has no Remote Control: start it as a named session only.
    cfgdir = Path(os.environ.get("CLAUDE_CONFIG_DIR") or c.home / ".claude")
    try:
        pinned = bool(re.search(r'"CLAUDE_CODE_OAUTH_TOKEN"\s*:\s*"[^"]', (cfgdir / "settings.json").read_text()))
    except OSError:
        pinned = False
    if pinned or ((cfgdir / ".oauth-token").is_file() and (cfgdir / ".oauth-token").stat().st_size > 0):
        flags = ["-n", name]
    settings, mode, gate = o["settings"], o["mode"], _gate_settings()
    if overnight:
        mode = "bypassPermissions"
        if gate.is_file():
            settings = settings or str(gate)
            os.environ.update(OPQ_UNATTENDED="1", OPQ_ROLE=os.environ.get("OPQ_ROLE") or "overnight", OPQ_SESSION=name)
    if settings:
        flags += ["--settings", settings]
    if o["model"]:
        flags += ["--model", o["model"]]
    if o["effort"]:
        flags += ["--effort", o["effort"]]
    if mode:
        flags += ["--permission-mode", mode]
    if resume:
        flags = ["--resume", sid, *flags]
    prompt = o["prompt"]
    if overnight:
        if not prompt:
            _say("rc-new: --overnight needs --prompt with the task", err=True)
            return 1
        prompt = f"{prompt} {OVERNIGHT}"
    bead = o["bead"]
    if bead:
        if not Path(folder, ".claude/scripts/claude-on-bead.sh").is_file():
            _say(f"rc-new: --bead needs .claude/scripts/claude-on-bead.sh in {folder} (the bead harness)", err=True)
            return 1
        cmd = ["bash", ".claude/scripts/claude-on-bead.sh", bead] + ([o["base"]] if o["base"] else []) + ["--", *flags]
    else:
        cmd = [c.claude_bin, *flags]
    if prompt:
        cmd.append(prompt)

    if sessions.BACKEND == "bg" and (trust or bead):
        trust_folder(folder)  # a background session can't be asked: it refuses an untrusted folder
    if not start_session(name, folder, " ".join(sessions.quote(w) for w in cmd),
                         caps={k: v for k, v in caps.items() if v} if caps["slice"] else None, argv=cmd):
        _say(f"rc-new: couldn't start '{name}': {sessions.LAST_ERROR or 'the session backend refused'}", err=True)
        return 1

    # Wait for Claude to come up (its status file appears) or stop at the trust question; report the screen if it died
    # first (e.g. the bead already has a worktree, or another agent holds the claim).
    for _ in range(45):
        time.sleep(1)
        if sessions.exited(name):
            _say(f"rc-new: '{name}' exited during startup:", err=True)
            _say(*nonblank(sessions.read(name, history="all") or "")[-20:], err=True)
            sessions.close(name)
            return 1
        if claude_pid(name):
            break
        if re.search(r"Yes, I trust this folder|Yes, I accept", pane(name)):
            break
    if not sessions.keep_on_exit(name, False):  # gone already (the bash version stopped here too, under set -e)
        _say(f"rc-new: '{name}' ended during startup", err=True)
        return 1
    time.sleep(3)

    # Claude asks "Do you trust this folder?" the first time it opens one. Answer yes only when asked to (--trust), or
    # for the worktree the bead wrapper just made: a checkout of the project's own repo inside a trusted folder.
    if "Yes, I trust this folder" in pane(name):
        here = sessions.cwd(name) or ""
        if trust or (bead and here == f"{folder}/.claude/worktrees/{bead}"):
            if answer_trust(name):
                print(f"answered Claude's trust question for {here} (a folder this setup made)")

    # Also the one-time "Bypass Permissions mode" warning ("Yes, I accept"): that's the user's to accept.
    screen = pane(name)
    if re.search(r"trust (this|the files)|\[y/N\]|Yes, I accept", screen, re.I):
        _say(f"rc-new: '{name}' is waiting on a question in the terminal — answer it with: {sessions.attach_hint(name)}", err=True)
        _say(*nonblank(screen)[-8:], err=True)
        return 2

    how = ""
    if overnight:
        how = (" for overnight work (bypass mode" + (" + gate" if settings == str(gate) else "")
               + "; it notifies the phone when done)")
    print(f"{'re' if resume else ''}started '{name}'{' on ' + bead if bead else ''}"
          f"{' with its conversation' if resume else ''}{how} in the background")
    print(f"  phone:    it appears in the Claude app's session list as '{name}' within a few seconds")
    print(f"  computer: close it on the phone, then claude → /resume; or share it live: {sessions.attach_hint(name)}")
    return 0


# ── rc-close ─────────────────────────────────────────────────────────────────────────────────

CLOSE_USAGE = """
rc-close — finish with a session rc-new started. Ends the Claude chat cleanly with /exit (which
also takes it off the Claude app's session list), closes its background session, and in a project with
the bead harness releases its bead claim and removes its worktree when nothing in it would be lost.

  rc-close <name>...     close these sessions; a busy one finishes its current turn first
  rc-close               run inside an rc-new session: close this session after the reply ends
  rc-close --all         every Claude session in the background except the launcher, the Slack watcher
                         and the caller's own
  --now                  don't wait for a busy session; interrupt it
  --keep-worktree        leave a bead session's worktree in place
  --dry-run              say what would happen, change nothing

A worktree is removed only when it has no uncommitted changes and every commit is on a remote
branch; otherwise it stays and rc-close says why. The transcript stays on disk either way
(claude --resume <name>).
"""


def own_session() -> str | None:
    """The session this process runs inside, found by walking up to one of its windows' processes."""
    by_pid = {p: n for n, p in sessions.all_panes()}
    if not by_pid:
        return None
    p = str(os.getpid())
    for _ in range(64):
        if not p or not p.isdigit() or int(p) <= 1:
            return None
        if p in by_pid:
            return by_pid[p]
        p = parent_of(p)
    return None


def wait_idle(pid: str, name: str, wait_secs: int) -> bool:
    """Wait until the session has been idle for two checks in a row (a turn can blink idle between a tool call and the
    reply). False on timeout."""
    waited = 0
    while True:
        if session_status(pid) != "busy":
            time.sleep(3)
            if session_status(pid) != "busy":
                return True
        if waited == 0:
            print(f"{name}: busy, waiting for the current turn to finish…", flush=True)
        if waited >= wait_secs:
            return False
        time.sleep(5)
        waited += 5


def _git(*args, cwd=None) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *(["-C", str(cwd)] if cwd else []), *args], capture_output=True, text=True)


def close_one(name: str, o: dict) -> bool:
    c = cfg()
    if name == LAUNCHER_SESSION:
        print(f"{name}: skipped, that's the launcher (restart it with: rc-ensure --restart launcher)")
        return False
    if not sessions.alive(name):
        print(f"{name}: no such session")
        return False
    pid = claude_pid(name) or ""
    cwd = rss = ""
    if pid:
        cwd, rss = session_cwd(pid), rss_mb(pid)
    # Before Claude is fully up (e.g. at the trust question) there's no status file; use the session's folder.
    cwd = cwd or sessions.cwd(name) or ""
    wt = bead = ""
    if cwd.startswith(f"{c.project_dir}/.claude/worktrees/"):
        wt = _git("rev-parse", "--show-toplevel", cwd=cwd).stdout.strip()
        bead = os.path.basename(wt) if wt else ""

    if o["dry"]:
        what = f" claude pid {pid} ({session_status(pid)}, ~{rss} MB)" if pid else ""
        print(f"{name}: would close{what}{f', bead {bead}, worktree {wt}' if bead else ''}")
        return True

    if pid:
        if not o["now"] and not wait_idle(pid, name, o["wait"]):
            print(f"{name}: still busy after {o['wait']}s, left running (rc-close --now {name} interrupts it)")
            return False
        sessions.keys(name, "Escape")
        time.sleep(1)
        sessions.type(name, "/exit")
        time.sleep(1)
        sessions.keys(name, "C-m")
        for _ in range(20):
            if not portable.pid_alive(pid):
                break
            time.sleep(1)
    sessions.close(name)  # normally gone already; this covers a stuck session
    if pid and portable.pid_alive(pid):
        portable.terminate(pid)
    msg = f"{name}: closed{f', freed ~{rss} MB' if rss else ''}"

    if bead:
        claim = Path(c.project_dir, ".beads/locks", f"{bead}.json")
        script = Path(c.project_dir, ".claude/scripts/beads-claim.sh")
        if claim.is_file() and json_field(claim, "worktree") == wt and script.is_file():
            if subprocess.run(["bash", str(script), "release", bead], capture_output=True).returncode == 0:
                msg += f", released claim on {bead}"
        if o["keep_wt"]:
            msg += f", worktree kept (--keep-worktree): {wt}"
        elif os.path.isdir(wt):
            st = _git("status", "--porcelain", cwd=wt)
            dirty = len([ln for ln in st.stdout.splitlines() if ln]) if st.returncode == 0 else 0
            r = _git("rev-list", "--count", "HEAD", "--not", "--remotes", cwd=wt)
            unpushed = r.stdout.strip() if r.returncode == 0 else "?"
            if dirty == 0 and unpushed == "0":
                repo = os.path.dirname(_git("rev-parse", "--path-format=absolute", "--git-common-dir", cwd=wt).stdout.strip())
                branch = _git("symbolic-ref", "--short", "-q", "HEAD", cwd=wt).stdout.strip()
                if _git("worktree", "remove", wt, cwd=repo).returncode == 0:
                    msg += ", removed worktree"
                    # Every commit on it is on a remote (checked above), so the local branch holds nothing.
                    if branch and _git("branch", "-D", branch, cwd=repo).returncode == 0:
                        msg += f" and local branch {branch}"
                else:
                    msg += f", worktree kept (git worktree remove refused): {wt}"
            else:
                msg += f", worktree kept: {dirty} uncommitted file(s), {unpushed} commit(s) on no remote: {wt}"
    print(msg)
    return True


def _self_closer(name: str, o: dict):
    """Close the session we run in: Claude is mid-turn (it's running this command), so a detached copy waits for the
    reply to finish."""
    log = _home() / ".local/state/varys-sessions/rc-close.log"
    args = [sys.executable, str(HERE / "rc.py"), "close", "--detached", name] + (["--keep-worktree"] if o["keep_wt"] else [])
    portable.detach(log, args)
    return log


def cmd_close(argv: list[str]) -> int:
    os.environ.pop("TMUX", None)
    o = {"now": False, "keep_wt": False, "dry": False, "wait": int(os.environ.get("RC_CLOSE_WAIT") or 600)}
    every = detached = False
    names = []
    for a in argv:
        if a in ("-h", "--help"):
            _usage(CLOSE_USAGE, 0)
        elif a == "--now":
            o["now"] = True
        elif a == "--keep-worktree":
            o["keep_wt"] = True
        elif a == "--dry-run":
            o["dry"] = True
        elif a == "--all":
            every = True
        elif a == "--detached":  # internal: the copy that closes its own session
            detached = True
        elif a.startswith("-"):
            _say(f"rc-close: unknown option {a}", err=True)
            _usage(CLOSE_USAGE, 1)
        else:
            names.append(a)
    me = "" if detached else (own_session() or "")
    if every:
        for s in sessions.names():
            if s in (LAUNCHER_SESSION, WATCH_SESSION, me):
                continue
            if claude_pid(s):
                names.append(s)
        if not names:
            print("no Claude sessions to close")
            return 0
    if not names:
        if not me:
            _usage(CLOSE_USAGE, 1)
        if me == LAUNCHER_SESSION:
            _say("rc-close: this is the launcher; not closing it", err=True)
            return 1
        if o["dry"]:
            close_one(me, o)
            return 0
        log = _self_closer(me, o)
        print(f"{me} will close as soon as this reply finishes (log: {log})")
        return 0
    rc = 0
    for n in names:
        if n == me and not o["dry"]:
            print(f"{n}: that's this session; it closes after this reply")
            _self_closer(n, o)
            continue
        if not close_one(n, o):
            rc = 1
    return rc


# ── rc-ensure ────────────────────────────────────────────────────────────────────────────────

ENSURE_USAGE = """
rc-ensure — keep the always-on sessions running: the launcher, and the Slack watcher when a Slack
bot is set up. The remote-sessions service runs it at startup and every 10 minutes.

  rc-ensure                                start whichever is missing; restart the watcher nightly
  rc-ensure --restart [launcher|slack-watch]   restart one of them, or both
  rc-ensure --stop                         stop both
  rc-ensure --status                       what's running, the launcher's link, the last Slack check

The watcher restarts each night (03:00–05:59, once it is over 20 hours old): its /loop lives only
inside the session, a recurring loop expires after 7 days, and every check adds to its context.
"""
LINK = re.compile(r"https://claude\.ai/code/[A-Za-z0-9_]*")


def log(msg: str):
    print(f"{datetime.datetime.now():%Y-%m-%d %H:%M:%S} {msg}", flush=True)


def in_tick() -> bool:
    """SLACK_WATCH_IN=tick: the varys's tick checks the bot itself, with no model (#222); no session then."""
    return cfg().slack_watch_in == "tick"


def watch_on() -> bool:
    return bool(cfg().slack_token_file) and not in_tick()


def start_launcher() -> bool:
    c = cfg()
    log(f"starting the launcher ({c.launcher_name})")
    if not start_session(LAUNCHER_SESSION, c.launcher_dir, sessions.quote(str(c.bin / "claude-rc-launcher"))):
        log(f"the launcher didn't start: {sessions.LAST_ERROR}")
        return False
    answered = False
    for _ in range(40):
        time.sleep(1)
        p = pane(LAUNCHER_SESSION)
        if not answered and f"Trust {c.launcher_dir}? [y/N]" in p:
            # The first start asks whether to trust the folder. It's the one install.sh made for the launcher, holding
            # only its CLAUDE.md and settings, so the answer is yes.
            sessions.keys(LAUNCHER_SESSION, "y")
            sessions.keys(LAUNCHER_SESSION, "C-m")
            answered = True
            log(f"answered Claude's one-time question: trust the launcher's own folder {c.launcher_dir}")
        links = LINK.findall(p)
        if links:
            sessions.keep_on_exit(LAUNCHER_SESSION, False)
            log(f"launcher connected: {links[-1]}")
            return True
    log("the launcher started but hasn't connected after 40s. What it shows:")
    _say(*nonblank(pane(LAUNCHER_SESSION))[-8:])
    return False


def start_watch() -> bool:
    c = cfg()
    log("starting the Slack watcher")
    return subprocess.run([str(c.bin / "rc-new"), WATCH_SESSION, "--dir", str(c.watch_dir), "--permission-mode", "dontAsk",
                           "--trust", "--prompt", f"/loop {c.slack_every}m check Slack, as CLAUDE.md says"]).returncode == 0


def stop_launcher() -> bool:
    if sessions.alive(LAUNCHER_SESSION) and sessions.close(LAUNCHER_SESSION):
        log("stopped the launcher")
    return True


def stop_watch() -> bool:
    if not sessions.alive(WATCH_SESSION):
        return False
    return subprocess.run([str(cfg().bin / "rc-close"), WATCH_SESSION]).returncode == 0


def _slack_checked(pattern: str) -> str:
    try:
        m = re.search(pattern, (_home() / ".local/state/varys-sessions/slack-watch.json").read_text())
        return m.group(1) if m else ""
    except OSError:
        return ""


def status():
    c = cfg()
    if sessions.alive(LAUNCHER_SESSION):
        links = LINK.findall(sessions.read(LAUNCHER_SESSION, history="all") or "")
        print(f"launcher     running as \"{c.launcher_name}\"" + (f"  {links[-1]}" if links else ""))
    elif c.launcher == "off":
        print("launcher     off (LAUNCHER=off: Varys, the varys orchestrator, is the front door)")
    else:
        print("launcher     NOT running (rc-ensure starts it)")
    if c.slack_token_file and in_tick():
        checked = _slack_checked(r'"checked": *([0-9]+)')
        print(f"slack-watch  in Varys's tick every {c.slack_every} min, no model"
              + (f", last check {fmt_time(checked)}" if checked else ""))
    elif not watch_on():
        print("slack-watch  off: no Slack bot set up (the skill's \"Slack watcher\" section turns it on)")
    elif sessions.alive(WATCH_SESSION):
        checked = _slack_checked(r'"checked": *([0-9]+)')
        pid = claude_pid(WATCH_SESSION)
        print(f"slack-watch  running every {c.slack_every} min" + (f", last check {fmt_time(checked)}" if checked else "")
              + (f" ({session_status(pid)})" if pid else ""))
    else:
        print("slack-watch  NOT running (rc-ensure starts it)")
    if c.os == "Darwin":
        loaded = "local.varys-sessions" in subprocess.run(["launchctl", "list"], capture_output=True, text=True).stdout
        print("service      launchd agent local.varys-sessions is " + ("loaded" if loaded else "NOT loaded (run install.sh)"))
    elif shutil.which("systemctl"):
        state = subprocess.run(["systemctl", "--user", "is-active", "varys-sessions.timer"], capture_output=True,
                               text=True).stdout.strip()
        print(f"service      varys-sessions.timer {state}")
    others = [n for n in sessions.names() if n not in (LAUNCHER_SESSION, WATCH_SESSION)]
    print(f"sessions     {' '.join(others) if others else 'none started from the phone'}")


def cmd_ensure(argv: list[str]) -> int:
    os.environ.pop("TMUX", None)
    c = cfg()
    verb = argv[0] if argv else ""
    if verb == "":
        rc = 0
        if c.launcher == "off":
            stop_launcher()  # the varys's Varys is the front door instead
        elif not sessions.alive(LAUNCHER_SESSION) and not start_launcher():
            rc = 1
        if in_tick() and sessions.alive(WATCH_SESSION):
            log("the Slack watcher runs in Varys's tick now (SLACK_WATCH_IN=tick): closing its session")
            if not stop_watch():
                rc = 1
        if watch_on():
            if sessions.alive(WATCH_SESSION):
                age = int(time.time()) - (sessions.created(WATCH_SESSION) or int(time.time()))
                hour = datetime.datetime.now().hour
                if age > 72000 and 3 <= hour < 6:
                    log(f"nightly restart of the Slack watcher (up {age}s)")
                    if not (stop_watch() and start_watch()):
                        rc = 1
            elif not start_watch():
                rc = 1
        return rc
    if verb == "--restart":
        which = argv[1] if len(argv) > 1 else "all"
        if which == "launcher":
            stop_launcher()
            return 0 if c.launcher == "off" or start_launcher() else 1
        if which == "slack-watch":
            if not watch_on():
                _say("rc-ensure: no Slack bot set up" + (", or it runs in Varys's tick (SLACK_WATCH_IN=tick)"
                                                         if in_tick() else ""), err=True)
                return 1
            stop_watch()
            return 0 if start_watch() else 1
        if which == "all":
            stop_launcher()
            ok = c.launcher == "off" or start_launcher()
            if watch_on():
                stop_watch()
                ok = start_watch()
            return 0 if ok else 1
        _say("rc-ensure: restart launcher, slack-watch or all", err=True)
        return 2
    if verb == "--stop":
        stop_watch()
        stop_launcher()
        return 0
    if verb == "--status":
        status()
        return 0
    if verb in ("-h", "--help"):
        _usage(ENSURE_USAGE, 0)
    _say(f"rc-ensure: unknown option {verb} (see --help)", err=True)
    return 2


# ── rc-prune ─────────────────────────────────────────────────────────────────────────────────

PRUNE_USAGE = """
rc-prune — clear finished bead worktrees from the project's .claude/worktrees, keeping anything
that can't be rebuilt. For projects with the bead harness (it needs .claude/scripts/worktree-prune.sh).

  rc-prune                 dry run: what would go, why the rest stay, and the files that get archived
  rc-prune --apply         archive those files, then remove the worktrees
  --idle-days N            idle window, passed to worktree-prune.sh (default 7)

Which worktrees go is decided by the repo's .claude/scripts/worktree-prune.sh: nothing uncommitted,
nothing unpushed, no live claim, no file changed in N days. That script treats every gitignored file
as disposable. Before it removes anything, rc-prune copies the gitignored files that aren't rebuildable
(logs, local keys/env files, QA results, Flow backups: everything except node_modules, caches, build
output and the .env the wrapper copied in) to ~/.local/share/worktree-prune-archive/<date>/<worktree>/.
"""
# Gitignored paths that are rebuildable, so not archived.
REBUILDABLE = re.compile(r"(^|/)(node_modules|__pycache__|\.pytest_cache|\.venv|venv|dist|build|\.next|coverage|\.turbo|"
                         r"test-results|\.cache|\.mypy_cache|\.ruff_cache|\.gradle|\.figcache)/?$|(^|/)\.env(\..*)?$|"
                         r"\.pyc$|(^|/)\.DS_Store$|^\.beads/?$")


def cmd_prune(argv: list[str]) -> int:
    c = cfg()
    proj = Path(os.environ.get("RC_NEW_DIR") or c.project_dir)
    archive = _home() / ".local/share/worktree-prune-archive" / time.strftime("%Y-%m-%d")
    apply, passed = False, []
    i = 0
    while i < len(argv):
        a = argv[i]
        if a in ("-h", "--help"):
            _usage(PRUNE_USAGE, 0)
        elif a == "--apply":
            apply = True
        elif a == "--idle-days":
            if i + 1 >= len(argv):
                _say("rc-prune: --idle-days needs a number", err=True)
                return 2
            passed += ["--idle-days", argv[i + 1]]
            i += 1
        else:
            _say(f"rc-prune: unknown option {a}", err=True)
            return 2
        i += 1

    # The repo's script; a root checkout that hasn't pulled it yet reads it from origin/main.
    script = proj / ".claude/scripts/worktree-prune.sh"
    tmp = None
    if not script.is_file():
        r = _git("show", "origin/main:.claude/scripts/worktree-prune.sh", cwd=proj)
        if r.returncode != 0:
            _say(f"rc-prune: {proj} has no .claude/scripts/worktree-prune.sh, locally or on origin/main. rc-prune is for "
                 "projects with the bead harness.", err=True)
            return 1
        fd, tmp = tempfile.mkstemp(suffix=".sh")
        with os.fdopen(fd, "w") as f:
            f.write(r.stdout)
        script = Path(tmp)
    try:
        return _prune(c, proj, script, passed, archive, apply)
    finally:
        if tmp:
            os.unlink(tmp)


def _prune(c, proj: Path, script: Path, passed: list, archive: Path, apply: bool) -> int:
    def prune(*extra):
        # its stdout is read here; its stderr (why it refused, what failed) goes to the terminal, as before
        return subprocess.run(["bash", str(script), *passed, *extra], stdout=subprocess.PIPE, text=True,
                              env={**os.environ, "CLAUDE_PROJECT_DIR": str(proj)})
    first = prune()
    report = first.stdout.rstrip("\n")
    if first.returncode != 0:
        print(report)
        return 1

    def removable(text):
        return [ln.split()[1] for ln in text.splitlines() if len(ln.split()) > 1 and ln.split()[0] == "REMOVE"]
    remove = removable(report)
    wts = proj / ".claude/worktrees"
    keep = []  # (worktree, path) of every non-rebuildable gitignored file in the REMOVE set
    for n in remove:
        st = _git("status", "--porcelain", "--ignored", cwd=wts / n)
        for ln in st.stdout.splitlines():
            if ln.startswith("!! ") and not REBUILDABLE.search(ln[3:]):
                keep.append((n, ln[3:]))

    if not apply:
        lines = report.splitlines()
        print("\n".join(lines[:-1]))
        if remove:
            du = subprocess.run(["du", "-sch", *remove], cwd=str(wts), capture_output=True, text=True).stdout.splitlines()
            size = du[-1].split()[0] if du else "?"
            print()
            print(f"Would free up to {size} (uncompressed; a compressed disk such as btrfs zstd frees less). Before removing, "
                  f"these gitignored files would be archived to {archive}:")
            if keep:
                counts = {}
                for _, f in keep:
                    counts[f] = counts.get(f, 0) + 1
                for f, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])):
                    print(f"  {n:7d} {f}")
            else:
                print("  (none)")
            print()
            print("Dry run: nothing changed. Run rc-prune --apply to archive and remove.")
        return 0

    # Archive first; stop if any copy fails, before anything is removed.
    if keep:
        archive.mkdir(parents=True, exist_ok=True)
        os.chmod(archive.parent, 0o700)  # may hold keys and env files
        os.chmod(archive, 0o700)
        for n, f in keep:
            src = wts / n / f.rstrip("/")
            dest = archive / n / os.path.dirname(f.rstrip("/"))
            try:
                dest.mkdir(parents=True, exist_ok=True)
                if src.is_dir() and not src.is_symlink():
                    shutil.copytree(src, dest / src.name, symlinks=True, dirs_exist_ok=True)
                else:
                    shutil.copy2(src, dest / src.name, follow_symlinks=False)
            except OSError:
                _say(f"rc-prune: could not archive {n}/{f}; nothing removed", err=True)
                return 1
        print(f"archived {len(keep)} path(s) to {archive}")

    # worktree-prune decides afresh; anything newly removable since the archive pass gets archived too.
    extra = sorted(set(removable(prune().stdout)) - set(remove))
    if extra:
        _say(f"rc-prune: the removable set changed while archiving ({' '.join(extra)}); run again", err=True)
        return 1
    done = prune("--apply")
    for ln in done.stdout.splitlines():
        if not re.match(r"(REMOVE|KEEP|VERDICT) ", ln):
            print(ln)
    return done.returncode


# ── the internal entry common.sh's start_tmux shim uses ──────────────────────────────────────

def cmd_start_session(argv: list[str]) -> int:
    """rc.py start-session <name> <folder> <command line>; the caps from CAP_SLICE, CAP_HIGH, CAP_MAX, CAP_SWAP,
    CAP_CPU_WEIGHT, CAP_CPU_QUOTA in the environment (what common.sh's start_tmux took)."""
    if len(argv) != 3:
        _say("rc.py start-session <name> <folder> <command line>", err=True)
        return 2
    e = os.environ
    caps = None
    if e.get("CAP_SLICE"):
        caps = {"slice": e["CAP_SLICE"], "high": e.get("CAP_HIGH", ""), "max": e.get("CAP_MAX", ""),
                "swap": e.get("CAP_SWAP", ""), "cpu_weight": e.get("CAP_CPU_WEIGHT", ""), "cpu_quota": e.get("CAP_CPU_QUOTA", "")}
        caps = {k: v for k, v in caps.items() if v}
    # the caller's environment minus the caps (they are the scope's, not the session's)
    for k in ("CAP_SLICE", "CAP_HIGH", "CAP_MAX", "CAP_SWAP", "CAP_CPU_WEIGHT", "CAP_CPU_QUOTA"):
        e.pop(k, None)
    return 0 if start_session(argv[0], argv[1], argv[2], caps) else 1


COMMANDS = {"new": cmd_new, "close": cmd_close, "ensure": cmd_ensure, "prune": cmd_prune,
            "start-session": cmd_start_session}


def main(cmd: str, argv: list[str]) -> int:
    try:
        return COMMANDS[cmd](argv) or 0
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1] not in COMMANDS:
        print("rc.py new|close|ensure|prune|start-session …", file=sys.stderr)
        sys.exit(2)
    sys.exit(main(sys.argv[1], sys.argv[2:]))
