"""sessions — the one place that knows how a background session is kept. Standard library only.

Every Claude session Varys and the session tools run lives in a background session that can be started, typed
into, read, listed and closed while nobody watches it, and attached to by a person. On Linux and macOS that is tmux;
Varys 1.0 adds Claude Code's own background sessions (`claude --bg`, sessions_bg.py) for native Windows behind the
same calls (#263). Nothing outside this module runs tmux: tests/unit/test_no_tmux.py checks it.

    start(name, argv, cwd=…, env=…, caps=…)   a new detached session running argv
    type(name, text, paste=False)               literal text into it (paste: one bracketed paste, newlines kept inside)
    keys(name, *keys)                           named keys: Enter, C-m, Escape, Down, y …
    read(name, colours=False, history=0, join=False)   its screen as text (history: lines of scrollback above it)
    alive(name) · names() · panes() · pid(name) · created(name) · cwd(name) · exited(name)
    close(name) · clear(name) · keep_on_exit(name, on) · attach(name)
    attach_hint(name) · detach_hint() · missing()

A session's name is letters, digits, - and _. Every call takes the exact name (tmux's "=name" target), so q7 never
matches q70. Calls that fail (no such session, the backend not running) return None / False / {} rather than raise.

SESSIONS_BACKEND=herdr|tmux|bg picks the backend (default: herdr when it is installed, else tmux; bg on Windows).
Varys: herdr (sessions_herdr.py) keeps every session as a workspace in herdr's own "varys" session. With bg every public name below but quote is
sessions_bg's: a session is Claude itself in Claude Code's background service, typed into through `claude attach` and read
by drawing its screen with pyte. start() there takes claude's command only; size, keep_on_exit and own_scope do nothing.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time

BACKEND = (os.environ.get("SESSIONS_BACKEND")
           or ("bg" if sys.platform == "win32" else "herdr" if shutil.which("herdr") else "tmux")).lower()
TIMEOUT = 10
LAST_ERROR = ""  # why the last start() failed, in the backend's words


def quote(word: str) -> str:
    """One word for a POSIX shell, as short as it safely goes: as it is when plain, else in single quotes with each '
    as '\\'' (4 bytes; shlex.quote's '"'"' is 5, and a command quoted twice multiplies it: tmux refuses a long one)."""
    if word and all(c.isalnum() or c in "@%+=:,./-_" for c in word):
        return word
    return "'" + word.replace("'", "'\\''") + "'"


def _tmux(*args, timeout: int = TIMEOUT, **kw) -> subprocess.CompletedProcess | None:
    try:
        return subprocess.run(["tmux", *args], capture_output=True, text=True, timeout=timeout, **kw)
    except (OSError, subprocess.SubprocessError):
        return None


def _ok(r) -> bool:
    return r is not None and r.returncode == 0


def _t(name: str) -> str:
    """The target for a session-wide command: exactly this session."""
    return f"={name}"


def _p(name: str) -> str:
    """The target for a pane command: this session's current window and pane."""
    return f"={name}:"


def _fmt(name: str, fmt: str) -> str | None:
    r = _tmux("display-message", "-p", "-t", _p(name), fmt)
    return r.stdout.strip() if _ok(r) else None


# ── what is running ──────────────────────────────────────────────────────────────────────────

def all_panes() -> list[tuple[str, str]]:
    """(session name, process pid) of every window and pane of every session: a person who attached may have opened
    more than the one the session started with."""
    r = _tmux("list-panes", "-a", "-F", "#{session_name} #{pane_pid}")
    out = []
    for line in (r.stdout if r is not None else "").splitlines():
        name, _, pid = line.rpartition(" ")
        if name:
            out.append((name, pid))
    return out


def panes() -> dict:
    """{session name: the pid of the process it was started with} for every session ({} when none, or no backend)."""
    out = {}
    for name, pid in all_panes():
        out.setdefault(name, pid)
    return out


def names() -> list[str]:
    """Every session's name, in the backend's order."""
    r = _tmux("list-sessions", "-F", "#{session_name}")
    return [ln for ln in (r.stdout if _ok(r) else "").splitlines() if ln]


def alive(name: str) -> bool:
    return _ok(_tmux("has-session", "-t", _t(name)))


def pid(name: str) -> str | None:
    """The pid of the process the session was started with (Claude itself, or a shell or wrapper above it)."""
    return _fmt(name, "#{pane_pid}") or None


def created(name: str) -> int | None:
    """When the session was made (unix time), None when unknown."""
    v = _fmt(name, "#{session_created}")
    return int(v) if v and v.isdigit() else None


def cwd(name: str) -> str | None:
    """The folder the session's program is in now."""
    return _fmt(name, "#{pane_current_path}") or None


def exited(name: str) -> bool:
    """Its program has ended but the session was kept (keep_on_exit) so its last screen can be read."""
    return _fmt(name, "#{pane_dead}") == "1"


# ── reading and typing ───────────────────────────────────────────────────────────────────────

def read(name: str, colours: bool = False, history: int | str = 0, join: bool = False) -> str | None:
    """The session's screen as text, None when it can't be read. colours: keep the escape codes (a prompt box's dim
    placeholder is told apart by them). history: that many lines of scrollback above the screen too, or "all".
    join: a line the terminal wrapped comes back whole (a long link stays one string)."""
    args = ["capture-pane", "-p"]
    if join:
        args.append("-J")
    if colours:
        args.append("-e")
    if history == "all":
        args += ["-S", "-"]
    elif history:
        args += ["-S", f"-{int(history)}"]
    r = _tmux(*args, "-t", _p(name))
    return r.stdout if _ok(r) else None


def type(name: str, text: str, paste: bool = False) -> bool:  # noqa: A001 (the interface's verb)
    """Type text into the session as it is, without pressing Enter. paste: as one bracketed paste, so newlines stay
    inside one message instead of sending it line by line."""
    if not paste:
        return _ok(_tmux("send-keys", "-t", _p(name), "-l", text))
    buf = f"opq-{os.getpid()}"
    if not _ok(_tmux("load-buffer", "-b", buf, "-", input=text)):
        return False
    return _ok(_tmux("paste-buffer", "-p", "-d", "-b", buf, "-t", _p(name)))


def keys(name: str, *keys: str) -> bool:
    """Press keys by name: Enter (or C-m), Escape, Up, Down, C-c, or a single character such as y."""
    return _ok(_tmux("send-keys", "-t", _p(name), *keys))


# ── starting and stopping ────────────────────────────────────────────────────────────────────

def _rc(cmd: list[str], timeout: int = 20) -> int | None:
    """A command's exit code, None when it couldn't run."""
    try:
        return subprocess.run(cmd, capture_output=True, timeout=timeout).returncode
    except (OSError, subprocess.SubprocessError):
        return None


def _scopes() -> bool:
    """Can this user make systemd scopes (Linux with a user manager)?"""
    return bool(shutil.which("systemd-run")) and _rc(["systemd-run", "--user", "--scope", "--quiet", "--collect", "true"]) == 0


def _systemd_version() -> int:
    try:
        out = subprocess.run(["systemd-run", "--version"], capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return 0
    first = (out.splitlines() or [""])[0].split()
    return int(first[1]) if len(first) > 1 and first[0] == "systemd" and first[1].isdigit() else 0


def _cap_wrapper(name: str, caps: dict) -> list[str]:
    """systemd-run's arguments that put the session's command in a capped scope of its own in caps["slice"]: slowed at
    high, its biggest process stopped at max (OOMPolicy=continue: the rest of the session, Claude too, carries on),
    swap at most swap; cpu_weight and cpu_quota when given (#57, #73)."""
    unit = f"vyq-{name}"
    sdv = _systemd_version()
    extra = []
    # 253+ takes OOMPolicy= on a scope (an older one leaves the scope up anyway); 254+ would expand ${VAR} and $$ in the
    # command it wraps (a prompt holding "${USER}" would arrive changed), so that is turned off. Either one passed to an
    # older systemd would stop the session.
    if sdv >= 253:
        extra += ["-p", "OOMPolicy=continue"]
    if sdv >= 254:
        extra = ["--expand-environment=no", *extra]
    if caps.get("cpu_weight"):
        extra += ["-p", f"CPUWeight={caps['cpu_weight']}"]
    if caps.get("cpu_quota"):
        extra += ["-p", f"CPUQuota={caps['cpu_quota']}"]
    _rc(["systemctl", "--user", "reset-failed", f"{unit}.scope"])
    # a process an earlier run of this session left behind can keep its scope up: then a name of its own
    if _rc(["systemctl", "--user", "is-active", "--quiet", f"{unit}.scope"]) == 0:
        unit = f"vyq-{name}-{os.getpid()}"
    return ["systemd-run", "--user", "--scope", "--quiet", "--collect", f"--slice={caps['slice']}", f"--unit={unit}",
            "-p", f"MemoryHigh={caps['high']}", "-p", f"MemoryMax={caps['max']}", "-p", f"MemorySwapMax={caps['swap']}",
            *extra]


def default_terminal() -> str:
    """What the session's terminal says it is (TERM): tmux's default-terminal."""
    r = _tmux("start-server", ";", "show-options", "-gv", "default-terminal")
    term = r.stdout.strip() if _ok(r) else ""
    return term or ("screen-256color" if sys.platform == "darwin" else "tmux-256color")


def start(name: str, argv: list[str] | str, cwd: str | None = None, env: dict | None = None,
          size: tuple[int, int] | None = None, keep_on_exit: bool = False, caps: dict | None = None,
          own_scope: bool = False) -> bool:
    """Start a detached session running argv (a list, or one shell command line) in cwd.
    env: None keeps the caller's environment; a dict is the session's whole environment (nothing else leaks in:
    Claude Code refuses to start inside another session when CLAUDECODE / CLAUDE_CODE_* are set).
    size: (columns, rows). keep_on_exit: the session stays, with its last screen, after its program ends (exited()
    says so; keep_on_exit(name, False) lets it go).
    caps: {slice, high, max, swap[, cpu_weight, cpu_quota]}: memory and CPU caps on the session's program (a systemd
    scope in that slice; on a computer without systemd scopes the caps are skipped and the session starts anyway,
    with a line on stderr). own_scope: the backend's own process goes in a scope of its own, so stopping whatever
    started the session never takes the session down too. True when it started; False when the backend refused."""
    if isinstance(argv, str):
        cmd = argv
        words = None
    else:
        words = list(argv)
        cmd = None
    scopes = None
    if env is not None or caps:
        words = words if words is not None else [os.environ.get("SHELL") or "/bin/sh", "-c", cmd]
        if caps:
            scopes = _scopes()
            if scopes:
                words = [*_cap_wrapper(name, caps), *words]
            else:
                print(f"rc-new: memory caps skipped for '{name}' (no systemd user manager here)", file=sys.stderr)
        if env is not None:
            words = ["env", "-i", *(f"{k}={v}" for k, v in env.items()), *words]
    args = ["new-session", "-d", "-s", name]
    if cwd:
        args += ["-c", str(cwd)]
    if size:
        args += ["-x", str(size[0]), "-y", str(size[1])]
    # One shell command line for tmux (it runs it with its default shell): a list of words would be taken as argv
    # only when it is more than one, and an env -i list must not go through a second word-splitting.
    args.append(cmd if words is None else " ".join(quote(w) for w in words))
    if keep_on_exit:
        args += [";", "set-option", "-w", "-t", _p(name), "remain-on-exit", "on"]
    launch = ["tmux", *args]
    if own_scope and (scopes if scopes is not None else _scopes()):
        launch = ["systemd-run", "--user", "--scope", "--quiet", "--collect", "--unit", f"rc-{name}-{os.getpid()}", *launch]
    global LAST_ERROR
    try:
        r = subprocess.run(launch, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError) as e:
        LAST_ERROR = f"{type(e).__name__}: {e}"
        return False
    LAST_ERROR = "" if r.returncode == 0 else ((r.stderr or r.stdout).strip() or f"{launch[0]} exited {r.returncode}")
    return r.returncode == 0


def close(name: str) -> bool:
    """End the session and everything in it at once (no /exit: callers that want Claude to end cleanly type it first)."""
    return _ok(_tmux("kill-session", "-t", _t(name)))


def clear(name: str) -> bool:
    """Forget the session's scrollback (it showed a code or a token)."""
    return _ok(_tmux("clear-history", "-t", _p(name)))


def keep_on_exit(name: str, on: bool = True) -> bool:
    return _ok(_tmux("set-option", "-w", "-t", _p(name), "remain-on-exit", "on" if on else "off"))


def wait_gone(name: str, secs: float = 10) -> bool:
    end = time.time() + secs
    while time.time() < end:
        if not alive(name):
            return True
        time.sleep(0.5)
    return not alive(name)


# ── a person at the keyboard ─────────────────────────────────────────────────────────────────

def attach(name: str, hint: str | None = None):
    """Replace this process with a view of the session in this terminal (switching to it when already inside one).
    hint: a line shown for a few seconds once it opens. Returns only when it couldn't attach."""
    verb = "switch-client" if os.environ.get("TMUX") else "attach-session"
    args = ["tmux", verb, "-t", _t(name)]
    if hint:
        args += [";", "display-message", "-d", "6000", hint]
    sys.stdout.flush()
    os.execvp("tmux", args)


def attach_hint(name: str) -> str:
    """The command a person types to watch the session live."""
    return f"tmux attach -t {name}"


def detach_hint() -> str:
    """How to leave a session running after attaching to it."""
    return "Ctrl-b d"


def missing() -> list[tuple[str, str]]:
    """What this backend needs that isn't installed: [(program, what it is for)]."""
    return [] if shutil.which("tmux") else [("tmux", "keeps each session running in the background")]


def version() -> str:
    """The backend and its version, e.g. "tmux 3.4" ("" when it isn't installed)."""
    r = _tmux("-V")
    return r.stdout.strip() if _ok(r) else ""


# ── a command line for shell scripts (install.sh) ────────────────────────────────────────────

def main(argv: list[str]) -> int:
    """sessions.py list | names | version | missing | alive <name> | hint <name> | close <name> | read <name> [--all] |
    attach <name>"""
    if not argv or argv[0] in ("-h", "--help"):
        print(main.__doc__)
        return 0 if argv else 2
    verb, rest = argv[0], argv[1:]
    if verb == "list":
        for n, p in panes().items():
            print(f"{n} {p}")
        return 0
    if verb == "names":
        for n in names():
            print(n)
        return 0
    if verb == "version":
        v = version()
        print(v)
        return 0 if v else 1
    if verb == "missing":  # one "program<TAB>what it is for" line each; exit 1 when something is missing
        lack = missing()
        for prog, why in lack:
            print(f"{prog}\t{why}")
        return 1 if lack else 0
    if not rest:
        print(f"sessions: {verb} needs a session name", file=sys.stderr)
        return 2
    if verb == "hint":  # the command a person types to watch it
        print(attach_hint(rest[0]))
        return 0
    if verb == "alive":
        return 0 if alive(rest[0]) else 1
    if verb == "close":
        return 0 if close(rest[0]) else 1
    if verb == "read":
        s = read(rest[0], history="all" if "--all" in rest else 0)
        if s is None:
            return 1
        sys.stdout.write(s)
        return 0
    if verb == "attach":
        attach(rest[0])
        return 1
    print(f"sessions: unknown command {verb}", file=sys.stderr)
    return 2


if BACKEND == "bg":
    import sessions_bg as _bg
    for _n in ("all_panes", "panes", "names", "alive", "pid", "created", "cwd", "exited", "read", "type", "keys",
               "close", "clear", "keep_on_exit", "wait_gone", "attach", "attach_hint", "detach_hint", "missing", "version",
               "default_terminal"):
        globals()[_n] = getattr(_bg, _n)

    def start(*args, **kw):  # noqa: F811 (sessions.LAST_ERROR is read as a variable: copy it after every start)
        global LAST_ERROR
        ok = _bg.start(*args, **kw)
        LAST_ERROR = _bg.LAST_ERROR
        return ok
elif BACKEND == "herdr":
    import sessions_herdr as _hd
    for _n in ("all_panes", "panes", "names", "alive", "pid", "created", "cwd", "exited", "read", "type", "keys",
               "close", "clear", "keep_on_exit", "wait_gone", "attach", "attach_hint", "detach_hint", "missing", "version",
               "default_terminal"):
        globals()[_n] = getattr(_hd, _n)

    def start(*args, **kw):  # noqa: F811
        global LAST_ERROR
        ok = _hd.start(*args, **kw)
        LAST_ERROR = _hd.LAST_ERROR
        return ok
elif BACKEND != "tmux":
    raise ImportError(f"sessions: no backend called {BACKEND!r} here (herdr, tmux and bg are the ones)")

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
