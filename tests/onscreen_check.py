#!/usr/bin/env python3
"""onscreen_check.py — the desktop app on this computer's real desktop (#51, step 7), with nothing installed and
nothing of the live queue touched. Run it by hand at a KDE Plasma (Wayland) desktop, while you can watch:

  python3 tests/onscreen_check.py [results folder]       (default tests/onscreen/, which git ignores)

About two minutes: a throwaway dashboard on a spare port (its own queue, settings and tmux server, a stand-in
systemctl so no service is started or stopped), then `varys open` twice with a temporary XDG_DATA_HOME (so the
window's browser profile is throwaway too). It measures what the plan left to a real desktop:
  • the window's identity on Wayland (KWin's resourceClass / desktop file: what StartupWMClass must say so the
    window groups under the Varys icon),
  • that a second open brings the same window forward (it's minimised first; afterwards it isn't, and there is still
    one window),
and takes a screenshot of the window after each open (spectacle): starting, then online once the stand-in Varys "comes up". KWin is only read through its own D-Bus calls
(getWindowInfo, the windows search) and given two short scripts (minimise, raise) that are unloaded at once. At the
end the window is closed and every temporary file removed; the results are in <folder>/result.json."""
from __future__ import annotations

import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "skills/godfather/scripts"
OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "tests/onscreen"
OUT.mkdir(parents=True, exist_ok=True)
base = Path.home() / ".local/share/godfather-tests"
base.mkdir(parents=True, exist_ok=True)
W = Path(tempfile.mkdtemp(prefix="onscreen-", dir=base))
s = socket.socket()
s.bind(("127.0.0.1", 0))
PORT = s.getsockname()[1]
s.close()

# the graphical session's variables (this may run from a terminal or a tmux session that lacks them)
denv = {}
for line in subprocess.run(["systemctl", "--user", "show-environment"], capture_output=True, text=True).stdout.splitlines():
    k, _, v = line.partition("=")
    if k in ("WAYLAND_DISPLAY", "DISPLAY", "XDG_CURRENT_DESKTOP", "XDG_SESSION_TYPE", "DBUS_SESSION_BUS_ADDRESS", "XAUTHORITY"):
        denv[k] = v
real_systemctl = shutil.which("systemctl") or "/usr/bin/systemctl"
(W / "bin").mkdir()
(W / "bin/systemctl").write_text(f"""#!/bin/sh
# a stand-in: the session's environment from the real one; every service reads as not installed; nothing else runs
case "$*" in *show-environment*) exec {real_systemctl} "$@" ;; *LoadState*) echo not-found ;; esac
exit 0
""")
(W / "bin/systemctl").chmod(0o755)
for d in ("q/godfather", "state", "data", "acct/sessions", "tmux", "home/.local/bin"):
    (W / d).mkdir(parents=True, exist_ok=True)
# a stand-in rc-new in the throwaway HOME: "Varys" is a tmux session in the throwaway tmux server, no Claude
(W / "home/.local/bin/rc-new").write_text('#!/bin/sh\ntmux new-session -d -s "$1" sleep 600\n')
(W / "home/.local/bin/rc-new").chmod(0o755)
(W / "config").write_text(f"UI_PORT={PORT}\nACCOUNTS=main={W}/acct\nGODFATHER_ACCOUNT=main\nDISPLAY_NAME=Varys\n")
env = {**os.environ, **denv, "PATH": f"{W / 'bin'}:{os.environ.get('PATH', '/usr/bin:/bin')}",
       "OPQ_DATA": str(W / "q"), "OPQ_STATE": str(W / "state"), "OPQ_CONFIG": str(W / "config"), "OPQ_DB": str(W / "q/queue.db"),
       "OPQ_NO_KICK": "1", "XDG_DATA_HOME": str(W / "data"), "TMUX_TMPDIR": str(W / "tmux")}
for k in ("OPQ_TASK", "OPQ_ROLE", "OPQ_SESSION", "OPQ_UNATTENDED", "TMUX"):
    env.pop(k, None)
kenv = dict(env)                              # KWin and spectacle: the real HOME
env["HOME"] = str(W / "home")                 # the dashboard, the launcher and the window: a throwaway one
PROFILE = W / "data/godfather/window"
res = {"port": PORT, "when": time.strftime("%F %T")}


def gd(*args) -> str:
    return subprocess.run(["gdbus", "call", "--session", "--dest", "org.kde.KWin", *args], capture_output=True, text=True,
                          env=kenv, timeout=15).stdout


def info(uuid: str) -> dict:
    out = gd("--object-path", "/KWin", "--method", "org.kde.KWin.getWindowInfo", "{" + uuid + "}")
    d = {}
    for k in ("resourceClass", "resourceName", "desktopFile", "caption"):
        m = re.search(rf"'{k}': <'([^']*)'>", out)
        d[k] = m.group(1) if m else None
    for k in ("pid",):
        m = re.search(rf"'{k}': <(?:uint32 |int32 )?(\d+)>", out)
        d[k] = int(m.group(1)) if m else None
    for k in ("minimized", "skipTaskbar"):
        m = re.search(rf"'{k}': <(true|false)>", out)
        d[k] = (m.group(1) == "true") if m else None
    return d


def our_windows(pid: int) -> list[dict]:
    """Every window KWin's search finds for "Varys" that belongs to the window's browser process."""
    out = gd("--object-path", "/WindowsRunner", "--method", "org.kde.krunner1.Match", "Varys")
    found = []
    for u in dict.fromkeys(re.findall(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", out)):
        i = info(u)
        if i.get("pid") == pid:
            found.append({**i, "uuid": u})
    return found


def kwin_script(name: str, body: str):
    js = W / f"{name}.js"
    js.write_text(body)
    gd("--object-path", "/Scripting", "--method", "org.kde.kwin.Scripting.unloadScript", name)
    m = re.search(r"(\d+)", gd("--object-path", "/Scripting", "--method", "org.kde.kwin.Scripting.loadScript", str(js), name))
    if m:
        gd("--object-path", f"/Scripting/Script{m.group(1)}", "--method", "org.kde.kwin.Script.run")
    time.sleep(0.5)
    gd("--object-path", "/Scripting", "--method", "org.kde.kwin.Scripting.unloadScript", name)


def shot(name: str):
    p = OUT / name
    r = subprocess.run(["spectacle", "-b", "-n", "-a", "-o", str(p)], capture_output=True, text=True, env=kenv, timeout=30)
    return str(p) if r.returncode == 0 and p.exists() else f"(no screenshot: {r.stderr.strip()[-120:]})"


def godfather_open() -> str:
    r = subprocess.run([sys.executable, str(SCRIPTS / "godfather"), "open"], capture_output=True, text=True, env=env, timeout=90)
    return (r.stdout + r.stderr).strip()


def lock_pid():
    try:
        return int(os.readlink(PROFILE / "SingletonLock").rsplit("-", 1)[1])
    except (OSError, ValueError, IndexError):
        return None


ui = subprocess.Popen([sys.executable, str(SCRIPTS / "godfather-ui")], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
try:
    for _ in range(60):
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{PORT}/api/health", timeout=1)
            break
        except Exception:  # noqa: BLE001
            time.sleep(0.25)
    # 1. the first open: a window of its own
    res["open1"] = godfather_open()
    pid = None
    for _ in range(40):
        pid = lock_pid()
        if pid and our_windows(pid):
            break
        time.sleep(0.5)
    res["window_pid"] = pid
    time.sleep(4)  # the page loads and shows its line
    wins = our_windows(pid) if pid else []
    res["windows_after_open"] = len(wins)
    res["identity"] = {k: wins[0].get(k) for k in ("resourceClass", "resourceName", "desktopFile", "caption", "skipTaskbar")} if wins else None
    res["shot_starting"] = shot("window-starting.png")
    # Varys "comes up": a session file for the stand-in's pane, as Claude writes one; the page turns Online
    pane = subprocess.run(["tmux", "list-panes", "-t", "=varys", "-F", "#{pane_pid}"], capture_output=True, text=True, env=env).stdout.strip()
    if pane:
        (W / "acct/sessions" / f"{pane}.json").write_text(json.dumps({"pid": int(pane), "sessionId": "S1", "cwd": str(W / "q/godfather"),
                                                                      "status": "idle"}))
        time.sleep(4)  # the page reads its state every 5 s and then says Online for 5 s
        res["shot_online"] = shot("window-online.png")
    # 2. minimise it, open again: the same window comes forward, no second one
    if pid:
        kwin_script("godfather-check-min", "(function(){var l=workspace.windowList?workspace.windowList():workspace.clientList();"
                    f"for(var i=0;i<l.length;i++){{if(l[i].pid=={pid})l[i].minimized=true;}}}})();")
        time.sleep(1)
        res["minimised_before"] = [w.get("minimized") for w in our_windows(pid)]
        res["open2"] = godfather_open()
        time.sleep(2.5)
        wins = our_windows(pid)
        res["windows_after_second_open"] = len(wins)
        res["minimised_after"] = [w.get("minimized") for w in wins]
        res["raised"] = bool(wins) and all(w.get("minimized") is False for w in wins) and "forward" in res["open2"]
        res["shot_raised"] = shot("window-raised.png")
    ident = res.get("identity") or {}
    # what setup would write as StartupWMClass, from this computer's browser
    res["expected_class"] = subprocess.run([sys.executable, "-c", f"import sys; sys.path.insert(0, {str(SCRIPTS)!r}); import opq_app; "
                                            "print(opq_app.wm_class())"], capture_output=True, text=True, env=env).stdout.strip()
    res["startupwmclass_ok"] = ident.get("resourceClass") == res["expected_class"]
finally:
    p = lock_pid()
    if p:
        try:
            os.kill(p, 15)
        except OSError:
            pass
        time.sleep(1.5)
    ui.terminate()
    subprocess.run(["tmux", "kill-server"], env=env, capture_output=True)
    time.sleep(0.5)
    shutil.rmtree(W, ignore_errors=True)
(OUT / "result.json").write_text(json.dumps(res, indent=1))
print(json.dumps(res, indent=1))
ident = res.get("identity") or {}
print(f"\nwindow class on Wayland: {ident.get('resourceClass')!r} (desktop file {ident.get('desktopFile')!r}); "
      f"StartupWMClass={res.get('expected_class')} {'matches' if res.get('startupwmclass_ok') else 'does NOT match: set APP_WM_CLASS to it'}")
print(f"second open: {'brought the same window forward' if res.get('raised') else 'did NOT bring it forward'}; "
      f"windows: {res.get('windows_after_second_open')}")
