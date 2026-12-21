#!/usr/bin/env python3
"""The desktop app (#51), without a desktop: the launcher's decision table, the chat outbox (queued while Varys
is down, sent in order once it's up, cancelled), shut down vs pause (the flag, what it remembers, what start restores,
stopping workers), the reason a start failed (from the tick's log and the login), the launcher entry Linux gets
(a .desktop file, hicolor icons, autostart) and the bundle macOS gets (Info.plist, the script, the login agent).

Run in a sandbox (tests/run-unit.sh): HOME is a throwaway folder, so the launcher files land there."""
from __future__ import annotations
import os as _o, pwd as _pw, sys as _s  # #430 home guard: tests write fake logins under HOME, so never a real one
_h, _sb = _o.path.realpath(_o.environ.get("HOME") or "/nonexistent"), _o.path.realpath(_o.environ.get("SANDBOX") or "/nonexistent")
if not _o.environ.get("SANDBOX") or not (_h + "/").startswith(_sb + "/") or _h == _o.path.realpath(_pw.getpwuid(_o.getuid()).pw_dir):
    raise SystemExit("REFUSING to run %s: it writes fake logins under HOME (%s). Run it in a sandbox: tests/sandbox.sh python3 %s (or tests/run-unit.sh <name>)" % (_s.argv[0], _h, _s.argv[0]))

import json
import os
import plistlib
import sys
import time
from pathlib import Path

HOME = Path.home()
assert "godfather-tests" in str(HOME) or os.environ.get("SANDBOX"), "run me through tests/run-unit.sh (a throwaway HOME)"
HERE = Path(__file__).resolve().parent.parent
T = HOME / "t"
T.mkdir(parents=True, exist_ok=True)
os.environ.update(OPQ_DB=f"{T}/q.db", OPQ_STATE=f"{T}/state", OPQ_CONFIG=f"{T}/config", OPQ_DATA=str(T))
(T / "config").write_text(f"ACCOUNTS=main={HOME}/.claude\nGODFATHER_ACCOUNT=main\nUI_PORT=28795\n")
sys.path.insert(0, str(HERE))
import opq  # noqa: E402
import opq_app as app  # noqa: E402
import opq_platform as plat  # noqa: E402

fails = 0


def check(name, got, want=True):
    global fails
    if got != want:
        fails += 1
        print(f"FAIL {name}: got {got!r}, want {want!r}")
    else:
        print(f"ok   {name}")


con = opq.db()

# ── the launcher's decision table ──
ALL_DOWN = {"ui": False, "timer": "inactive", "godfather": "down", "shutdown": False, "window": None,
            "browser": "/usr/bin/chromium", "can_raise": True}
check("all down: start the dashboard (with a notice), the timer and Varys, then a window",
      app.open_plan(ALL_DOWN), ["start-ui", "notify-starting", "start-timer", "start-godfather", "window"])
check("shut down: opening clears it first", app.open_plan({**ALL_DOWN, "shutdown": True})[0], "clear-shutdown")
UP = {**ALL_DOWN, "ui": True, "timer": "active", "godfather": "idle"}
check("all up, no window: just the window", app.open_plan(UP), ["window"])
check("all up, window open: raise it (no second window)", app.open_plan({**UP, "window": 4242}), ["raise"])
check("window open but it can't be raised here: a second window", app.open_plan({**UP, "window": 4242, "can_raise": False}), ["window"])
check("no Chromium-family browser: a tab in the default browser", app.open_plan({**UP, "browser": None}), ["tab"])
check("Varys starting: not started twice", "start-godfather" in app.open_plan({**UP, "godfather": "starting"}), False)
check("Varys busy: left alone", app.open_plan({**UP, "godfather": "busy"}), ["window"])
check("no timer service here (unknown): nothing to start", "start-timer" in app.open_plan({**UP, "timer": ""}), False)
check("window open and Varys down: start it and raise", app.open_plan({**UP, "godfather": "down", "window": 7}),
      ["start-godfather", "raise"])

# ── the chat outbox ──
app.godfather_ready = lambda: False
o1 = app.outbox_add(con, "first while down")
o2 = app.outbox_add(con, "second while down")
o3 = app.outbox_add(con, "third, to cancel")
check("queued messages are listed in order", [m["text"] for m in app.outbox_list(con)],
      ["first while down", "second while down", "third, to cancel"])
check("cancel one", app.outbox_cancel(con, o3["id"]), True)
check("…a cancelled one can't be cancelled twice", app.outbox_cancel(con, o3["id"]), False)
typed = []
check("nothing is sent while Varys is down", app.flush_outbox(con, typer=lambda s, t: typed.append(t) or True), 0)
app.godfather_ready = lambda: True
check("once it's up, the waiting ones go out", app.flush_outbox(con, typer=lambda s, t: typed.append((s, t)) or True), 2)
check("…in order, into Varys's session, the cancelled one never",
      typed, [(opq.GODFATHER, "first while down"), (opq.GODFATHER, "second while down")])
check("…and the outbox is empty", app.outbox_list(con), [])
check("a second flush sends nothing again", app.flush_outbox(con, typer=lambda s, t: typed.append(t) or True), 0)
app.outbox_add(con, "typing fails")
check("a send that fails stays waiting", app.flush_outbox(con, typer=lambda s, t: False), 0)
check("…still listed", [m["text"] for m in app.outbox_list(con)], ["typing fails"])
app.flush_outbox(con, typer=lambda s, t: True)
try:
    app.outbox_add(con, "   ")
    check("an empty message is refused", False)
except ValueError:
    check("an empty message is refused", True)

# ── shut down vs pause ──
calls = []
fake = {"close": lambda name: calls.append(("close", name)), "service_stop": lambda k: calls.append(("stop", k)) or True,
        "service_start": lambda k: calls.append(("start", k)) or True, "godfather_now": lambda: calls.append(("gf-now",)),
        "kill_session": lambda name: calls.append(("kill", name)), "live_tasks": lambda c: []}
opq.kv_set(con, "paused", "0")
lines = app.shutdown(con, "operator", ops=fake)
sd = app.shutdown_state(con)
check("shut down: the flag is set, with who and when", bool(sd) and sd["by"] == "operator" and sd["at"] > 0, True)
check("shut down pauses the queue", opq.kv_get(con, "paused"), "1")
check("shut down closes Varys and stops the timer", (("close", opq.GODFATHER) in calls, ("stop", "timer") in calls), (True, True))
check("shut down says what it did", any("Varys" in ln for ln in lines), True)
check("health says shut down", app.health(con)["state"], "shutdown")
calls.clear()
lines = app.start(con, "operator", ops=fake)
check("start clears the flag", app.shutdown_state(con), None)
check("start undoes the pause shut down made", opq.kv_get(con, "paused"), "0")
check("start starts the timer and Varys now", (("start", "timer") in calls, ("gf-now",) in calls), (True, True))
# a pause the operator set before shutting down stays
opq.kv_set(con, "paused", "1")
app.shutdown(con, "operator", ops=fake)
app.start(con, "operator", ops=fake)
check("a pause set separately stays after start", opq.kv_get(con, "paused"), "1")
opq.kv_set(con, "paused", "0")
# stop the workers too: their sessions end, the tasks wait to resume where they were
now = opq.now()
con.execute("INSERT INTO tasks(title, status, session, session_account, size, created_at, updated_at, started_at) "
            "VALUES ('a running one', 'running', 'q90-x', 'main', 'M', ?, ?, ?)", (now, now, now))
tid = con.execute("SELECT max(id) FROM tasks").fetchone()[0]
calls.clear()
app.shutdown(con, "operator", stop_workers=True, ops={**fake, "live_tasks": lambda c: [opq.get_task(c, tid)]})
t = opq.get_task(con, tid)
check("--stop-workers ends the worker's session", ("kill", "q90-x") in calls, True)
check("…and the task waits to resume on the same account", (t["status"], bool(t["resume_prompt"]), t["carry_on"], t["session_account"]),
      ("ready", True, 1, "main"))
check("…without --stop-workers nothing else is touched", app.shutdown_state(con)["stop_workers"], True)
app.start(con, "operator", ops=fake)
check("clear_shutdown is a no-op when not shut down", app.clear_shutdown(con, "operator"), False)

# ── health: why a start failed ──
log = opq.STATE_DIR / "dispatch.log"
opq.STATE_DIR.mkdir(parents=True, exist_ok=True)
stamp = lambda ts: time.strftime("%F %T", time.localtime(ts))  # noqa: E731
w = time.time() - 30
log.write_text(f"{stamp(w - 600)} godfather failed to start: an old failure\n"
               f"{stamp(w + 5)} godfather failed to start: tmux: server exited unexpectedly\n")
check("a failure after the wake is the reason", "server exited unexpectedly" in (app.failure_reason(w) or ""), True)
check("one from before the wake isn't", app.failure_reason(w + 10), None)
log.write_text(f"{stamp(w + 5)} godfather: stuck at startup for 3+ min; its screen:\n  something\n")
check("stuck at startup is explained", "stuck" in (app.failure_reason(w) or ""), True)
opq.set_login_state(opq.account_dir("main"), {"blocked": True, "how": "401", "tried_at": time.time()})
check("a logged-out account is the reason, with the fix", "/login" in (app.failure_reason(w + 10) or ""), True)
opq.set_login_state(opq.account_dir("main"), None)
log.write_text("")
opq.kv_set(con, "wake_at", time.time() - 20)
h = app.health(con)
check("just woken, Varys down: starting", h["state"], "starting")
check("…with the steps", [s["key"] for s in h["steps"]], ["dashboard", "timer", "godfather"])
gfstep = lambda: next(x for x in app.health(con)["steps"] if x["key"] == "godfather")["note"]  # noqa: E731
check("a first start isn't called resuming", "resuming" in gfstep(), False)
opq.kv_set(con, "godfather_has_history", "1")
check("…a later one is, once the tick says it resumed", "resuming" in gfstep(), False)
opq.kv_set(con, "godfather_start_kind", "resume")
app.godfather_state = lambda: "starting"
_session = opq.claude_in
opq.claude_in = lambda name: {"pid": None, "status": "starting", "account": None}
check("…and says so while it starts", "resuming its conversation" in gfstep(), True)
opq.claude_in = _session
opq.kv_set(con, "wake_at", time.time() - 400)
check("woken long ago, still down: didn't start", app.health(con)["state"], "failed")
opq.kv_set(con, "wake_at", 0)
check("never woken, down: down (the timer restarts it)", app.health(con)["state"], "down")
opq.kv_set(con, "paused", "1")
check("paused (not shut down) shows as paused", app.health(con)["paused"], True)
opq.kv_set(con, "paused", "0")

# ── the launcher entry (Linux) ──
os.environ["XDG_DATA_HOME"] = str(HOME / "xdg-data")
os.environ["XDG_CONFIG_HOME"] = str(HOME / "xdg-config")
# The window's class is what KWin reports for a browser's app window on Wayland (measured on KDE Plasma 6 with
# Chromium 149, #51 step 7): <browser>-<host>__-<profile>; --class is ignored there. APP_WM_CLASS overrides it.
check("Chromium's app window: chrome-localhost__-Default", app.wm_class({"APP_WM_CLASS": ""}, "/usr/bin/chromium-browser"), "chrome-localhost__-Default")
check("Google Chrome's too", app.wm_class({"APP_WM_CLASS": ""}, "/usr/bin/google-chrome-stable"), "chrome-localhost__-Default")
check("Brave's: brave-…", app.wm_class({"APP_WM_CLASS": ""}, "/usr/bin/brave-browser"), "brave-localhost__-Default")
check("Edge's: msedge-…", app.wm_class({"APP_WM_CLASS": ""}, "/usr/bin/microsoft-edge-stable"), "msedge-localhost__-Default")
check("APP_WM_CLASS wins", app.wm_class({"APP_WM_CLASS": "godfather"}, "/usr/bin/chromium-browser"), "godfather")
check("the default leaves it to the browser", opq.DEFAULTS["APP_WM_CLASS"], "")
de = app.desktop_entry(str(HOME / ".local/bin"), "chrome-localhost__-Default")
for want in ("[Desktop Entry]", "Type=Application", "Name=Varys", f"Exec={HOME}/.local/bin/godfather open", "Icon=godfather",
             "StartupWMClass=chrome-localhost__-Default", "Terminal=false", "Actions=terminal;shutdown;", "[Desktop Action terminal]",
             f"Exec={HOME}/.local/bin/godfather terminal", "[Desktop Action shutdown]", f"Exec={HOME}/.local/bin/godfather shutdown"):
    check(f"desktop entry has {want!r}", want in de, True)
check("a path with a space is quoted in Exec", 'Exec="/a b/godfather" open' in app.desktop_entry("/a b"), True)
p = app.app_paths("linux")
lines = app.install_desktop(icon=True, autostart=False, system="linux")
check("install: the .desktop file", p["desktop"].read_text().startswith("[Desktop Entry]"), True)
check("…in XDG_DATA_HOME/applications", p["desktop"], HOME / "xdg-data/applications/varys.desktop")
icons = sorted((HOME / "xdg-data/icons/hicolor").glob("*/apps/godfather.png"))
check("…hicolor icons from 16 to 512", {i.parent.parent.name for i in icons} >= {"16x16", "32x32", "48x48", "128x128", "256x256", "512x512"}, True)
check("…no autostart when off", p["autostart"].exists(), False)
app.install_desktop(icon=True, autostart=True, system="linux")
check("autostart on: opens the window at login", "/godfather open" in p["autostart"].read_text(), True)
check("…in XDG_CONFIG_HOME/autostart", p["autostart"], HOME / "xdg-config/autostart/varys.desktop")
st = app.app_status("linux")
check("status: icon and autostart on", (st["icon"], st["autostart"]), (True, True))
app.install_desktop(icon=True, autostart=False, system="linux")
check("autostart off again: its file is gone", p["autostart"].exists(), False)
plan_lines = app.install_desktop(icon=True, autostart=True, system="linux", plan=True)
check("--plan: says what it would write", any("varys.desktop" in ln for ln in plan_lines), True)
check("--plan: writes nothing", p["autostart"].exists(), False)
app.remove_desktop(system="linux")
check("remove: the .desktop file gone", p["desktop"].exists(), False)
check("remove: the icons gone", list((HOME / "xdg-data/icons/hicolor").glob("*/apps/godfather.png")), [])
check("status after remove", (app.app_status("linux")["icon"], app.app_status("linux")["autostart"]), (False, False))
(HOME / "xdg-data/applications").mkdir(parents=True, exist_ok=True)
other = HOME / "xdg-data/applications/varys.desktop"
other.write_text("[Desktop Entry]\nName=Someone else's\n")
app.remove_desktop(system="linux")
check("remove leaves a varys.desktop it didn't write", other.exists(), True)
other.unlink()

# ── the bundle (macOS): content only, a real Mac checks it in CI ──
info = plistlib.loads(app.mac_info_plist("0.3.0").encode())
check("Info.plist: an app named Varys with its icon and executable",
      (info["CFBundleName"], info["CFBundleExecutable"], info["CFBundleIconFile"], info["CFBundlePackageType"]),
      ("Varys", "Varys", "Varys", "APPL"))
check("Info.plist: a stable identifier", info["CFBundleIdentifier"], "local.varys.app")
sc = app.mac_script("/Users/you/.local/bin")
check("the bundle's script runs varys open", sc.startswith("#!/bin/sh") and '"/Users/you/.local/bin/godfather" open' in sc, True)
la = plistlib.loads(app.mac_login_plist("/Users/you/.local/bin").encode())
check("login agent: runs varys open once at login", (la["Label"], la["ProgramArguments"][-1], la["RunAtLoad"], "KeepAlive" in la),
      ("local.varys.open", "open", True, False))
mp = app.app_paths("darwin")
check("macOS paths: ~/Applications/Varys.app and a LaunchAgent",
      (mp["bundle"], mp["autostart"]), (HOME / "Applications/Varys.app", HOME / "Library/LaunchAgents/local.varys.open.plist"))
iconset = app.mac_iconset_sizes()
check("the .icns is built from the committed PNGs (16 … 1024)", ("icon_16x16.png", 16) in iconset and any(f.endswith("2x.png") and n == 1024 for f, n in iconset), True)
check("every PNG it needs is committed", all((HERE / "icons" / f"godfather-{s}.png").exists() for _, s in iconset), True)

# ── the window: a browser of the Chromium family, its own profile ──
cmd = app.window_cmd("/usr/bin/chromium-browser", "http://localhost:8775/?open=1", "linux")
check("the window: --app at /?open=1", "--app=http://localhost:8775/?open=1" in cmd, True)
check("…on its own profile", f"--user-data-dir={app.window_profile()}" in cmd, True)
check("…and the X11 class hint", "--class=godfather" in cmd, True)
mc = app.window_cmd("Google Chrome", "http://localhost:8775/?open=1", "darwin")
check("macOS: open -na the browser with the same arguments", mc[:3] == ["open", "-na", "Google Chrome"] and "--args" in mc, True)

print(f"{fails} failure(s)" if fails else "app ok")
sys.exit(1 if fails else 0)
