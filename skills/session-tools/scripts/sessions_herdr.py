"""sessions_herdr — sessions.py's interface on herdr (https://herdr.dev), the agent-aware terminal multiplexer.

Every Varys session is a herdr workspace labelled with the session's name, in a herdr session of its own (SERVER,
default "varys") so it never mixes with the person's own herdr workspaces: `herdr session attach varys` shows them all,
with herdr's agent states. The server is started headless on first use; a server that had stopped is deleted first, so a
restored layout (bare shells under old names) is never mistaken for live sessions.

A workspace starts with a shell; start() types one short line into it that runs a small script (in STATE, mode 700), so
the command, its environment and a prompt never land in a shell's history. The script runs the command and, when the
session is kept on exit, writes <name>.exit and waits so the last screen can be read. Without keep_on_exit it exits and
herdr closes the workspace, as tmux does.

What herdr can't do, and what is done instead:
  created()            herdr doesn't keep it: STATE/<name>.json does
  size                 herdr sizes panes to the attached client (80x24 less its sidebar with none): a hidden client
                       (ghost(), VARYS_HERDR_SIZE, default 250x52, so panes are ~224x51) stays attached to the session.
                       A person attaching may shrink it while they watch, as tmux does with its smallest client
  clear()              no scrollback API; closing a workspace discards its scrollback (none is saved to disk), and
                       clear() is only ever called just before close(), so it reports success
  default_terminal()   herdr's panes say xterm-256color
Key names: tmux's C-m, C-c, Escape … are mapped to herdr's Enter, ctrl+c, esc.
Standard library only.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

SERVER = os.environ.get("VARYS_HERDR_SESSION") or "varys"
STATE = Path(os.environ.get("VARYS_HERDR_STATE")
             or Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "varys" / "herdr")
TIMEOUT = 10
LAST_ERROR = ""
SIZE = tuple(int(x) for x in (os.environ.get("VARYS_HERDR_SIZE") or "250x52").lower().split("x"))
PASTE_START, PASTE_END = "\x1b[200~", "\x1b[201~"


def _herdr(*args, timeout: int = TIMEOUT) -> subprocess.CompletedProcess | None:
    try:
        return subprocess.run(["herdr", "--session", SERVER, *args], capture_output=True, text=True, timeout=timeout,
                              stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return None


def _json(*args) -> dict | None:
    """A herdr API call's result, None when it failed (no server, no such pane …)."""
    r = _herdr(*args)
    if r is None or r.returncode != 0:
        return None
    try:
        d = json.loads(r.stdout)
    except ValueError:
        return None
    return None if "error" in d else d.get("result")


def _server_running() -> bool:
    try:
        r = subprocess.run(["herdr", "session", "list"], capture_output=True, text=True, timeout=TIMEOUT)
    except (OSError, subprocess.SubprocessError):
        return False
    return any(ln.split()[:2] == [SERVER, "running"] for ln in r.stdout.splitlines())


def _ensure_server() -> bool:
    """Start Varys' own headless herdr server when it isn't running. In a systemd scope of its own where there is one,
    so stopping whatever started it never takes the sessions down too."""
    if _server_running():
        return True
    subprocess.run(["herdr", "session", "delete", SERVER], capture_output=True, timeout=TIMEOUT)  # a stale layout
    cmd = ["herdr", "--session", SERVER, "server"]
    if shutil.which("systemd-run") and subprocess.run(
            ["systemd-run", "--user", "--scope", "--quiet", "--collect", "true"], capture_output=True).returncode == 0:
        cmd = ["systemd-run", "--user", "--scope", "--quiet", "--collect", f"--unit=varys-herdr-{os.getpid()}", *cmd]
    try:
        subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
    except OSError:
        return False
    end = time.time() + 10
    while time.time() < end:
        ws = _json("workspace", "list")
        if ws is not None:
            # a new server opens a default workspace (labelled with its folder, e.g. "~"): not a session, close it
            for w in ws.get("workspaces") or []:
                _herdr("workspace", "close", w["workspace_id"])
            return True
        time.sleep(0.2)
    return False


def ghost(cols: int, rows: int):
    """Stay attached to the session through a pseudo-terminal of cols x rows, reading and dropping what it draws, so
    headless panes get that size. Ends when the server does."""
    import pty
    import select
    pid_, fd = pty.fork()
    if pid_ == 0:
        os.environ["TERM"] = "xterm-256color"
        os.execvp("sh", ["sh", "-c", f'stty cols {int(cols)} rows {int(rows)}; exec herdr session attach "$0"', SERVER])
    while True:
        ready, _, _ = select.select([fd], [], [], 60)
        try:
            if ready and not os.read(fd, 65536):
                break
        except OSError:
            break


def _ensure_ghost():
    import portable
    pidfile = STATE / "ghost.pid"
    try:
        if portable.pid_alive(pidfile.read_text().strip()):
            return
    except OSError:
        pass
    STATE.mkdir(parents=True, exist_ok=True)
    p = subprocess.Popen([sys.executable, os.path.abspath(__file__), "ghost", str(SIZE[0]), str(SIZE[1])],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True, env={**os.environ, "VARYS_HERDR_SESSION": SERVER})
    pidfile.write_text(str(p.pid))
    time.sleep(0.5)  # attached before the first workspace is drawn


# ── names to workspaces and panes ────────────────────────────────────────────────────────────

def _workspaces() -> list[dict]:
    r = _json("workspace", "list")
    return (r or {}).get("workspaces") or []


def _ws(name: str) -> str | None:
    """The workspace id of exactly this session (labels are compared whole: q7 never matches q70)."""
    return next((w["workspace_id"] for w in _workspaces() if w.get("label") == name), None)


def _pane_list(ws: str | None = None) -> list[dict]:
    r = _json("pane", "list", *(["--workspace", ws] if ws else []))
    return (r or {}).get("panes") or []


def _pane(name: str) -> str | None:
    """The session's first pane (the one it started with)."""
    ws = _ws(name)
    if not ws:
        return None
    ps = _pane_list(ws)
    return ps[0]["pane_id"] if ps else None


def _shell_pid(pane: str) -> str | None:
    r = _json("pane", "process-info", "--pane", pane)
    p = ((r or {}).get("process_info") or {}).get("shell_pid")
    return str(p) if p else None


def _meta(name: str) -> dict:
    try:
        return json.loads((STATE / f"{name}.json").read_text())
    except (OSError, ValueError):
        return {}


# ── what is running ──────────────────────────────────────────────────────────────────────────

def all_panes() -> list[tuple[str, str]]:
    """(session name, process pid) of every pane of every session: a person who attached may have opened more."""
    label = {w["workspace_id"]: w.get("label") or "" for w in _workspaces()}
    out = []
    for p in _pane_list():
        pid_ = _shell_pid(p["pane_id"])
        if pid_ and label.get(p.get("workspace_id")):
            out.append((label[p["workspace_id"]], pid_))
    return out


def panes() -> dict:
    out = {}
    for name, pid_ in all_panes():
        out.setdefault(name, pid_)
    return out


def names() -> list[str]:
    return [w["label"] for w in _workspaces() if w.get("label")]


def alive(name: str) -> bool:
    return _ws(name) is not None


def pid(name: str) -> str | None:
    p = _pane(name)
    return _shell_pid(p) if p else None


def created(name: str) -> int | None:
    v = _meta(name).get("created") if alive(name) else None
    return int(v) if isinstance(v, (int, float)) else None


def cwd(name: str) -> str | None:
    p = _pane(name)
    r = _json("pane", "get", p) if p else None
    pane = (r or {}).get("pane") or {}
    return pane.get("foreground_cwd") or pane.get("cwd") or None


def exited(name: str) -> bool:
    return alive(name) and (STATE / f"{name}.exit").exists()


# ── reading and typing ───────────────────────────────────────────────────────────────────────

def read(name: str, colours: bool = False, history: int | str = 0, join: bool = False) -> str | None:
    p = _pane(name)
    if not p:
        return None
    args = ["pane", "read", p]
    if history == "all":
        args += ["--source", "recent-unwrapped" if join else "recent"]
    elif history:
        info = (_json("pane", "get", p) or {}).get("pane") or {}
        rows = ((info.get("scroll") or {}).get("viewport_rows")) or 24
        args += ["--source", "recent-unwrapped" if join else "recent", "--lines", str(rows + int(history))]
    else:
        args += ["--source", "recent-unwrapped" if join else "visible"]
        if join:
            info = (_json("pane", "get", p) or {}).get("pane") or {}
            args += ["--lines", str(((info.get("scroll") or {}).get("viewport_rows")) or 24)]
    if colours:
        args += ["--format", "ansi"]
    r = _herdr(*args)
    return r.stdout if r is not None and r.returncode == 0 else None


def type(name: str, text: str, paste: bool = False) -> bool:  # noqa: A001 (the interface's verb)
    """Literal text, no Enter. paste: one bracketed paste, so newlines stay inside one message (herdr's send-text
    would otherwise press Enter at each newline)."""
    p = _pane(name)
    if not p:
        return False
    r = _herdr("pane", "send-text", p, f"{PASTE_START}{text}{PASTE_END}" if paste else text)
    return r is not None and r.returncode == 0


_KEYS = {"C-m": "Enter", "C-j": "Enter", "Enter": "Enter", "Escape": "esc", "Esc": "esc", "BSpace": "Backspace",
         "Space": "space", "Tab": "Tab", "BTab": "shift+Tab"}


def _key(k: str) -> str:
    if k in _KEYS:
        return _KEYS[k]
    if len(k) == 3 and k[:2] in ("C-", "c-"):
        return f"ctrl+{k[2].lower()}"
    if len(k) == 3 and k[:2] in ("M-", "m-"):
        return f"alt+{k[2]}"
    return k


def keys(name: str, *keys: str) -> bool:
    p = _pane(name)
    if not p or not keys:
        return False
    r = _herdr("pane", "send-keys", p, *(_key(k) for k in keys))
    return r is not None and r.returncode == 0 and '"error"' not in (r.stdout or "")


# ── starting and stopping ────────────────────────────────────────────────────────────────────

def default_terminal() -> str:
    return "xterm-256color"


def _q(word: str) -> str:
    import sessions
    return sessions.quote(word)


def start(name: str, argv: list[str] | str, cwd: str | None = None, env: dict | None = None,
          size: tuple[int, int] | None = None, keep_on_exit: bool = False, caps: dict | None = None,
          own_scope: bool = False) -> bool:
    """sessions.start's contract. own_scope: Varys' herdr server always runs in a scope of its own; size is ignored."""
    global LAST_ERROR
    import sessions
    if not _ensure_server():
        LAST_ERROR = f"herdr: the '{SERVER}' server didn't start"
        return False
    _ensure_ghost()
    if alive(name):
        LAST_ERROR = f"duplicate session: {name}"
        return False
    words = [os.environ.get("SHELL") or "/bin/sh", "-c", argv] if isinstance(argv, str) else list(argv)
    if caps:
        if sessions._scopes():
            words = [*sessions._cap_wrapper(name, caps), *words]
        else:
            print(f"rc-new: memory caps skipped for '{name}' (no systemd user manager here)", file=sys.stderr)
    # The pane's shell has the herdr server's environment, not the caller's: always hand over a whole one.
    words = ["env", "-i", *(f"{k}={v}" for k, v in (env if env is not None else os.environ).items()), *words]
    STATE.mkdir(parents=True, exist_ok=True)
    os.chmod(STATE, 0o700)
    for suffix in (".exit", ".keep"):
        (STATE / f"{name}{suffix}").unlink(missing_ok=True)
    if keep_on_exit:
        (STATE / f"{name}.keep").touch()
    script = STATE / f"{name}.sh"
    keep, ex = _q(str(STATE / f"{name}.keep")), _q(str(STATE / f"{name}.exit"))
    script.write_text("#!/bin/sh\n" + " ".join(_q(w) for w in words) + "\nrc=$?\n"
                      f"if [ -e {keep} ]; then echo \"$rc\" > {ex}; exec tail -f /dev/null; fi\nexit \"$rc\"\n")
    os.chmod(script, 0o700)
    made = _json("workspace", "create", "--no-focus", "--label", name, *(["--cwd", str(cwd)] if cwd else []))
    pane = ((made or {}).get("root_pane") or {}).get("pane_id")
    if not pane:
        LAST_ERROR = "herdr: couldn't create the workspace"
        return False
    (STATE / f"{name}.json").write_text(json.dumps({"created": int(time.time()), "workspace": made["workspace"]["workspace_id"]}))
    # no history: a leading space (ignorespace) and no HISTFILE, so bash writes nothing when exec replaces it
    r = _herdr("pane", "run", pane, f" unset HISTFILE; exec /bin/sh {_q(str(script))}")
    if r is None or r.returncode != 0:
        LAST_ERROR = (r.stderr or r.stdout).strip() if r is not None else "herdr didn't answer"
        _herdr("workspace", "close", made["workspace"]["workspace_id"])
        return False
    LAST_ERROR = ""
    return True


def _forget(name: str):
    for suffix in (".exit", ".keep", ".sh", ".json"):
        (STATE / f"{name}{suffix}").unlink(missing_ok=True)


def close(name: str) -> bool:
    ws = _ws(name)
    if not ws:
        return False
    r = _herdr("workspace", "close", ws)
    _forget(name)
    return r is not None and r.returncode == 0


def clear(name: str) -> bool:
    """No scrollback API in herdr; close() discards it (nothing is saved to disk). Only called just before close()."""
    return alive(name)


def keep_on_exit(name: str, on: bool = True) -> bool:
    if not alive(name):
        return False
    flag = STATE / f"{name}.keep"
    if on:
        flag.touch()
        return True
    flag.unlink(missing_ok=True)
    if exited(name):  # it ended while kept: let it go now, as tmux does when remain-on-exit is turned off
        close(name)
    return True


def wait_gone(name: str, secs: float = 10) -> bool:
    end = time.time() + secs
    while time.time() < end:
        if not alive(name):
            return True
        time.sleep(0.5)
    return not alive(name)


# ── a person at the keyboard ─────────────────────────────────────────────────────────────────

def attach(name: str, hint: str | None = None):
    ws = _ws(name)
    if ws:
        _herdr("workspace", "focus", ws)
    if hint:
        print(hint)
    sys.stdout.flush()
    os.execvp("herdr", ["herdr", "session", "attach", SERVER])


def attach_hint(name: str) -> str:
    return f"herdr session attach {SERVER}   (workspace {name})"


def detach_hint() -> str:
    return "Ctrl-b q"


def missing() -> list[tuple[str, str]]:
    return [] if shutil.which("herdr") else [("herdr", "keeps each session running in the background (https://herdr.dev)")]


def version() -> str:
    try:
        r = subprocess.run(["herdr", "--version"], capture_output=True, text=True, timeout=TIMEOUT)
    except (OSError, subprocess.SubprocessError):
        return ""
    return r.stdout.strip() if r.returncode == 0 else ""


if __name__ == "__main__" and sys.argv[1:2] == ["ghost"]:
    ghost(int(sys.argv[2]), int(sys.argv[3]))
