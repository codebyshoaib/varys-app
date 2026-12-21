"""varys_setup_win — what setup does differently on native Windows (#263 step 2). Standard library only.

varys_setup calls these when opq_platform.WINDOWS: a junction for `current` (no symlink rights needed), launchers for
q & co (.cmd for cmd and PowerShell, a shell script for Git Bash, where Claude Code runs its commands), the hook
command with Python's full path, the session tools' settings (install.sh is bash; this is what it writes), and the
Task Scheduler tasks. Folders stay where they are on Linux (~/.local/bin, ~/.config, ~/.local/share), under the user's
profile, so nothing else has to know where Windows keeps things.
"""
from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import opq_platform as plat

# Every command Varys and the session tools put on the PATH: name → the folder (under `current`) its file is in.
GODFATHER = ("q", "q-dispatch", "q-gate", "varys-ui", "varys")
SESSION_TOOLS = ("rc-new", "rc-close", "rc-ensure", "rc-prune")


def fwd(p) -> str:
    """A path with forward slashes: what Git Bash, JSON hook commands and shlex-read config files all take without
    escaping (Windows takes them too)."""
    return str(p).replace("\\", "/")


def python_exe() -> str:
    """The full path of the Python running setup (the one the commands and the tasks run on): never `python3`, which
    Windows may not have, or the Store's stand-in for it."""
    return fwd(sys.executable or "python")


def hook_command(script: Path, *args: str) -> str:
    """The command a Claude Code hook runs: this Python, the script, its arguments (Git Bash reads it)."""
    return " ".join([f'"{python_exe()}"', f'"{fwd(script)}"', *args])


# ── the `current` link: a junction ────────────────────────────────────────────────────────────

def is_junction(p: Path) -> bool:
    try:
        return bool(getattr(os.path, "isjunction", lambda _p: False)(str(p))) or p.is_symlink()
    except OSError:
        return False


def read_link(p: Path) -> str | None:
    """Where a junction (or symlink) points, without the \\\\?\\ prefix Windows adds; None when it isn't one."""
    if not is_junction(p):
        return None
    try:
        t = os.readlink(p)
    except OSError:
        return None
    return t[4:] if t.startswith("\\\\?\\") else t


def drop_link(link: Path):
    """Remove a junction (or symlink): the link's own entry, never what it points at."""
    if link.is_symlink():
        link.unlink()
    else:
        os.rmdir(link)


def point_junction(link: Path, target: Path):
    """Make `link` a junction to `target` (replacing the one that was there). A junction can't be renamed over an old
    one, so the old goes first; the gap is a few milliseconds and a tick that lands in it simply tries again."""
    if is_junction(link):
        drop_link(link)
    if sys.platform == "win32":
        import _winapi
        _winapi.CreateJunction(str(target), str(link))
    else:  # tests, and anything that can't make a junction: a symlink does the same job
        link.symlink_to(target)


# ── launchers ─────────────────────────────────────────────────────────────────────────────────

def launcher_files(name: str, script: Path, py: str | None = None) -> dict[str, str]:
    """The files that make `name` a command: name.cmd (cmd, PowerShell) and an extensionless shell script (Git Bash,
    which Claude Code runs its commands in). Both start Python on the script, so no shebang line is needed."""
    py = py or python_exe()
    exe = py.replace("/", "\\")
    scr = str(script).replace("/", "\\")
    return {
        f"{name}.cmd": f'@echo off\r\n"{exe}" "{scr}" %*\r\n',
        name: f'#!/bin/sh\nexec "{py}" "{fwd(script)}" "$@"\n',
    }


def write_launchers(bin_dir: Path, scripts: dict[str, Path], py: str | None = None) -> list[str]:
    """Write the launchers for {command: script}; returns the names it wrote."""
    bin_dir.mkdir(parents=True, exist_ok=True)
    wrote = []
    for name, script in scripts.items():
        for fname, body in launcher_files(name, script, py).items():
            f = bin_dir / fname
            f.unlink(missing_ok=True)
            with open(f, "w", newline="") as fh:  # the line endings are part of the file
                fh.write(body)
            if not fname.endswith(".cmd"):
                try:
                    os.chmod(f, 0o755)
                except OSError:
                    pass
        wrote.append(name)
    return wrote


def is_ours(bin_dir: Path, name: str) -> bool:
    """Is bin/<name>.cmd one of the launchers above (so an uninstall never removes a file that isn't ours)?"""
    try:
        text = (bin_dir / f"{name}.cmd").read_text().lower().replace("\\", "/")
        return "skills/varys/" in text or "skills/godfather/" in text  # kc6.7: before the rename, the folder was godfather
    except OSError:
        return False


def remove_launchers(bin_dir: Path, names) -> list[str]:
    gone = []
    for n in names:
        if is_ours(bin_dir, n):
            for f in (bin_dir / f"{n}.cmd", bin_dir / n):
                f.unlink(missing_ok=True)
            gone.append(n)
    return gone


def on_user_path(bin_dir: Path) -> bool:
    return fwd(bin_dir).lower() in [fwd(x).lower().rstrip("/") for x in os.environ.get("PATH", "").split(os.pathsep) if x]


def add_to_user_path(bin_dir: Path) -> bool:
    """Put the commands folder on the user's own PATH (HKCU\\Environment, no admin needed), once."""
    ps = ("$p = [Environment]::GetEnvironmentVariable('Path','User'); $d = " + plat.win._ps_quote(str(bin_dir).replace("/", "\\"))
          + "; if (($p -split ';') -notcontains $d) { [Environment]::SetEnvironmentVariable('Path', ($p.TrimEnd(';') + ';' + $d), 'User') }")
    try:
        return subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps], capture_output=True, timeout=30).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


# ── the session tools' settings (install.sh's part, in Python) ────────────────────────────────

def q(v: str) -> str:
    """One value for the config file: single-quoted, as bash would have it."""
    return shlex.quote(fwd(v)) if v else "''"


def session_tools_config(home: Path, *, project: str, owner: str, claude_bin: str, slack_token_file: str = "",
                         slack_owner_id: str = "", slack_every: str = "10", permission_mode: str = "") -> str:
    """The text of ~/.config/varys-sessions/config (what rc.py reads), launcher off: Varys is the front door."""
    return "\n".join([
        "# remote-sessions settings, written by Varys's setup on Windows.",
        f"PROJECT_DIR={q(project)}", "LAUNCHER_NAME=''", "LAUNCHER='off'", f"OWNER={q(owner)}", f"PERMISSION_MODE={q(permission_mode)}",
        f"SLACK_TOKEN_FILE={q(slack_token_file)}", f"SLACK_OWNER_ID={q(slack_owner_id)}", f"SLACK_EVERY={q(slack_every)}",
        f"SLACK_WATCH_IN={q('tick' if slack_token_file else 'session')}",
        f"CLAUDE_BIN={q(claude_bin)}", "LOGIN_SHELL=''", f"RS_PATH={q(os.environ.get('PATH', ''))}", ""])


def find_claude() -> str:
    """Claude Code's exe: on PATH, else where its installer puts it (%USERPROFILE%\\.local\\bin\\claude.exe)."""
    for cand in (shutil.which("claude"), str(Path.home() / ".local/bin/claude.exe"), str(Path.home() / ".local/bin/claude")):
        if cand and Path(cand).is_file():
            return fwd(cand)
    return ""


def git_bash() -> str:
    """Git for Windows' bash (Claude Code runs the Bash tool and hooks through it), '' when it isn't installed."""
    for cand in (shutil.which("bash"), r"C:\Program Files\Git\bin\bash.exe", r"C:\Program Files (x86)\Git\bin\bash.exe"):
        if cand and Path(cand).is_file() and "system32" not in cand.lower():  # system32\bash.exe is WSL's, which we don't use
            return cand
    return ""


# ── scheduled tasks ───────────────────────────────────────────────────────────────────────────

def install_tasks(kinds: list[str], scripts: Path, work: Path) -> dict[str, bool]:
    """Register each task (replacing any of ours): the tick, the dashboard, the node's minute."""
    out = {}
    for k in kinds:
        xml = plat.win.task_xml(k, plat.win.pythonw().replace("/", "\\"), str(scripts).replace("/", "\\"), str(work).replace("/", "\\"))
        out[k] = plat.win.task_create(k, xml)
    return out


def remove_tasks(kinds: list[str]) -> dict[str, bool]:
    out = {}
    for k in kinds:
        if plat.win.task_info(k)["installed"]:
            plat.win.service_stop(k)
            out[k] = plat.win.task_delete(k)
    return out
