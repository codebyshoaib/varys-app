"""opq_app — Varys as a desktop app (#51): an icon that opens it like any other app, without Claude Code.

  open      `varys open` (the icon): start whatever is down (the dashboard, the queue's timer, the Varys
            session, skipping the tick's 10-minute wait once), then open the dashboard in a window of its own (a
            Chromium-family browser's app window, on a profile of its own), or bring that window forward when it's
            already open (KDE: a KWin script; macOS: System Events; elsewhere a second window). No such browser:
            a tab in the default browser; the system still starts.
  wake      what the window asks for once when it opens (/?open=1 → POST /api/wake): the same starts, no window.
  health    what the line under the dashboard's header shows: starting (with its steps), online, paused, shut
            down, or didn't start and why (the tick's log, the account's login).
  outbox    a chat message sent while Varys is down or starting waits in queue.db and goes out, in order,
            once its session is up (the tick, or the dashboard while it waits for the start).
  shut down vs close   closing the window stops nothing. Shut down pauses the queue, closes Varys (its
            conversation is kept) and stops the timer, and the tick honours it, also after a reboot; opening the
            app or `q start` clears it. A pause set separately stays.
  launcher  the files that put the icon in the app launcher: Linux a .desktop file and hicolor icons (and one in
            autostart when the window should open at login); macOS ~/Applications/Varys.app (and a login agent).

The system parts (notices, services, the browser, raising a window, a terminal, a dialog) are in opq_platform.
"""
from __future__ import annotations

import json
import os
import plistlib
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import opq
import portable  # noqa: E402  (the session tools' modules: opq puts their folder on the path)
import sessions  # noqa: E402

plat = opq.plat
HERE = Path(__file__).resolve().parent
ICONS = HERE / "icons"                       # godfather-<size>.png, rendered by make_icons.mjs and committed
HICOLOR_SIZES = [16, 22, 24, 32, 48, 64, 128, 256, 512]
MARK = "X-Varys-Managed=true"            # in each file setup writes, so only those are ever removed
BUNDLE_ID = "local.varys.app"
LNK_MARK = "X-Varys-Managed"               # in the description of each Windows shortcut setup writes
LOGIN_LABEL = "local.varys.open"
WAKE_FRESH = 300                             # seconds a wake counts as "starting" before it reads as "didn't start"
FORCE_EVERY = 60                             # at most one forced start of Varys a minute


# ── Varys's session ───────────────────────────────────────────────────────────────────────

def godfather_state() -> str:
    """down, starting (its background session is up, Claude isn't yet), or Claude's own status (idle, busy …)."""
    s = opq.claude_in(opq.GODFATHER)
    return "down" if not s else (s.get("status") or "starting")


def godfather_ready() -> bool:
    """Can a message be typed into it now? Up and past starting (a busy one queues it and runs it next)."""
    return godfather_state() not in ("down", "starting")


def _clean_env() -> dict:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("OPQ_TASK", "OPQ_ROLE", "OPQ_SESSION", "OPQ_UNATTENDED"))}
    claude = Path(shutil.which("claude") or opq.BIN / "claude").parent
    env["PATH"] = os.pathsep.join(dict.fromkeys([str(opq.BIN), str(claude), *env.get("PATH", "/usr/bin:/bin").split(os.pathsep)]))
    return env


def godfather_now():
    """Start Varys now, in the background: `q-dispatch --godfather-now` (one forced start, at most once a
    minute; it resumes the conversation)."""
    opq.STATE_DIR.mkdir(parents=True, exist_ok=True)
    with open(opq.STATE_DIR / "godfather-now.log", "a") as out:
        subprocess.Popen([sys.executable, str(HERE / "q-dispatch"), "--godfather-now"], stdin=subprocess.DEVNULL,
                         stdout=out, stderr=out, start_new_session=True, env=_clean_env())


def close_godfather(name: str = opq.GODFATHER):
    """Close a session in the background: rc-close ends the chat cleanly (after its current reply, if it's busy:
    Varys may be the one who ran `q shutdown`), else the session is closed at once."""
    rc_close = opq.BIN / "rc-close"
    if not rc_close.exists():
        sessions.close(name)
        return
    subprocess.Popen([str(rc_close), name], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True, env=_clean_env())


def kill_session(name: str):
    """Stop a worker's session, keeping its transcript (as the tick does to pause one)."""
    sessions.keys(name, "Escape")
    time.sleep(1)
    sessions.close(name)


def live_tasks(con) -> list:
    up = opq.open_sessions()
    return [t for t in con.execute("SELECT * FROM tasks WHERE status IN ('running','planning') ORDER BY id").fetchall()
            if t["session"] in up]


OPS = {"close": close_godfather, "service_stop": plat.service_stop, "service_start": plat.service_start,
       "godfather_now": godfather_now, "kill_session": kill_session, "live_tasks": live_tasks}


def _ops(ops: dict | None) -> dict:
    return {**OPS, **(ops or {})}


# ── the chat outbox ───────────────────────────────────────────────────────────────────────────

def outbox_add(con, text: str, source: str = "dashboard") -> dict:
    text = (text or "").strip()
    if not text:
        raise ValueError("nothing to send")
    cur = con.execute("INSERT INTO outbox(text, source, created_at) VALUES (?,?,?)", (text, source, opq.now()))
    return dict(con.execute("SELECT * FROM outbox WHERE id=?", (cur.lastrowid,)).fetchone())


def outbox_list(con) -> list[dict]:
    """Messages waiting to go out, oldest first."""
    return [dict(r) for r in con.execute("SELECT id, text, source, created_at FROM outbox "
                                         "WHERE sent_at IS NULL AND cancelled_at IS NULL ORDER BY id")]


def outbox_cancel(con, oid) -> bool:
    cur = con.execute("UPDATE outbox SET cancelled_at=? WHERE id=? AND sent_at IS NULL AND cancelled_at IS NULL",
                      (opq.now(), int(oid)))
    return cur.rowcount == 1


def flush_outbox(con, typer=None) -> int:
    """Send the waiting messages into Varys's session, in order, once it's up. Returns how many went out.
    One sender at a time (a lock), and a message is claimed before it's typed, so none goes twice; one that
    can't be typed stays waiting, and so do the ones after it. Each is typed as opq.chat_text makes it (#80): a
    first "/" tagged, never one of Claude Code's own commands."""
    if not outbox_list(con) or not godfather_ready():
        return 0
    typer = typer or opq.type_into
    opq.STATE_DIR.mkdir(parents=True, exist_ok=True)
    sent = 0
    with portable.locked(opq.STATE_DIR / "outbox.lock"):
        for m in outbox_list(con):
            if con.execute("UPDATE outbox SET sent_at=? WHERE id=? AND sent_at IS NULL AND cancelled_at IS NULL",
                           (opq.now(), m["id"])).rowcount != 1:
                continue
            if not typer(opq.GODFATHER, opq.chat_text(m["text"])):
                con.execute("UPDATE outbox SET sent_at=NULL WHERE id=?", (m["id"],))
                break
            sent += 1
    return sent


def flush_when_ready(wait: float = 420, every: float = 3.0) -> int:
    """For the dashboard after a wake: wait (up to `wait` seconds) for Varys to be up, then send the outbox."""
    end = time.time() + wait
    while time.time() < end:
        con = opq.db()
        if not outbox_list(con):
            return 0
        if godfather_ready():
            time.sleep(2)  # let it take in its restart prompt first; a message then queues behind it
            return flush_outbox(con)
        if shutdown_state(con):
            return 0
        time.sleep(every)
    return 0


# ── shut down / start ─────────────────────────────────────────────────────────────────────────

def shutdown_state(con) -> dict | None:
    try:
        v = json.loads(opq.kv_get(con, "shutdown") or "null")
    except ValueError:
        return None
    return v if isinstance(v, dict) else None


def shutdown(con, who: str, stop_workers: bool = False, ops: dict | None = None) -> list[str]:
    """Shut Varys down: the flag (remembering whether the queue was already paused), the queue paused,
    optionally the workers stopped (they resume where they were), the timer stopped, Varys closed. The
    dashboard stays up, so the app can start it all again."""
    o = _ops(ops)
    prev = shutdown_state(con)
    was_paused = prev["was_paused"] if prev else opq.kv_get(con, "paused") == "1"
    opq.kv_set(con, "shutdown", json.dumps({"at": opq.now(), "by": who, "was_paused": was_paused, "stop_workers": stop_workers}))
    opq.kv_set(con, "paused", "1")
    opq.kv_set(con, "paused_at", opq.now())
    opq.kv_set(con, "wake_at", 0)
    lines = ["Shut down: the queue is paused and starts nothing until Varys is opened again (or q start)."]
    live = o["live_tasks"](con)
    if stop_workers:
        for t in live:
            o["kill_session"](t["session"])
            opq.update(con, t["id"], status="inbox" if t["status"] == "planning" else "ready", hold="shut down",
                       nudged_at=None, carry_on=1,
                       resume_prompt="You were stopped by a shut down and are now resumed. Check where you were (git status, "
                                     "your last steps), carry on, and finish as your brief says.")
            opq.event(con, t["id"], "paused", "shut down", who)
            lines.append(f"#{t['id']} stopped; it resumes where it was once Varys is started.")
    elif live:
        lines.append(f"{len(live)} session(s) working finish on their own: " + ", ".join(f"#{t['id']}" for t in live) + ".")
    lines.append("Timer stopped." if o["service_stop"]("timer") else
                 "No timer service here; a tick does nothing while shut down.")
    o["close"](opq.GODFATHER)
    lines.append("Varys is closing (after its current reply, if it's busy); its conversation is kept.")
    if opq.BACKOFFICE in opq.open_sessions():  # #62: its routine work waits on the list for the next start
        o["close"](opq.BACKOFFICE)
    opq.event(con, None, "shutdown", "stop workers" if stop_workers else "", who)
    return lines


def clear_shutdown(con, who: str) -> bool:
    """Undo a shut down's flag and its pause (a pause set before it stays). False when it wasn't shut down."""
    sd = shutdown_state(con)
    if not sd:
        return False
    con.execute("DELETE FROM kv WHERE k='shutdown'")
    if not sd.get("was_paused"):
        opq.kv_set(con, "paused", "0")
    opq.event(con, None, "started", "after a shut down", who)
    return True


def start(con, who: str, ops: dict | None = None) -> list[str]:
    """`q start` / the dashboard's Start: clear a shut down, start the timer and Varys now."""
    o = _ops(ops)
    lines = ["Shut down cleared." if clear_shutdown(con, who) else "It wasn't shut down."]
    if opq.kv_get(con, "paused") == "1":
        lines.append("The queue stays paused, as you set it before (q resume turns it on).")
    lines.append("Timer started." if o["service_start"]("timer") else "No timer service here (run q-dispatch every 3 minutes).")
    if godfather_state() == "down":
        o["godfather_now"]()
        lines.append("Varys is starting; it's usually up within a minute.")
    opq.kv_set(con, "wake_at", opq.now())
    return lines


# ── wake: what the window asks for when it opens ──────────────────────────────────────────────

def wake(con, who: str = "operator (opened the app)", ops: dict | None = None) -> dict:
    """Start whatever is down (the dashboard is answering, since this came through it): clear a shut down, the
    timer, Varys now. Never undoes a pause."""
    o = _ops(ops)
    did = []
    if clear_shutdown(con, who):
        did.append("shutdown")
    if plat.service_installed("timer") and plat.service_state("timer") != "active" and o["service_start"]("timer"):
        did.append("timer")
    if godfather_state() == "down":
        o["godfather_now"]()
        did.append("godfather")
    opq.kv_set(con, "wake_at", opq.now())
    return {"ok": True, "started": did}


# ── health: the line under the header ─────────────────────────────────────────────────────────

_LOG_TS = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d) (?:\[dry\] )?(.*)$")


def failure_reason(since: float, cfg: dict | None = None) -> str | None:
    """Why Varys didn't come up, in words with the fix: its account logged out, or what the tick's log says
    about a start since `since` (it failed, it got stuck, its folder is missing)."""
    cfg = cfg or opq.config()
    acct = cfg.get("GODFATHER_ACCOUNT") or "main"
    try:
        st = opq.login_state(opq.account_dir(acct))
    except SystemExit:
        st = {}
    if st.get("blocked"):
        return (f"The {acct} account is logged out: Claude asked for /login. Log in with `claude` in a terminal "
                f"(on {acct}), then try again.")
    try:
        with open(opq.STATE_DIR / "dispatch.log", "rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - 65536))
            tail = f.read().decode(errors="replace").splitlines()
    except OSError:
        return None
    for line in reversed(tail):
        m = _LOG_TS.match(line)
        if not m:
            continue
        try:
            ts = time.mktime(time.strptime(m.group(1), "%Y-%m-%d %H:%M:%S"))
        except ValueError:
            continue
        if ts < since:
            break
        msg = m.group(2)
        if msg.startswith("godfather failed to start:"):
            return "The start failed: " + msg.split(":", 1)[1].strip()[-240:]
        if msg.startswith("godfather: stuck at startup"):
            return "It got stuck at startup (Claude's screen didn't come up within 3 minutes); the tick tries again."
        if msg.startswith("godfather: no folder yet"):
            return "Its folder is missing: run setup.sh again."
    return None


def health(con, cfg: dict | None = None) -> dict:
    """What the dashboard's line shows: state is one of starting, online, failed, down, shutdown."""
    cfg = cfg or opq.config()
    now = opq.now()
    sd = shutdown_state(con)
    s = opq.claude_in(opq.GODFATHER)
    gs = "down" if not s else (s.get("status") or "starting")
    ready = gs not in ("down", "starting")
    timer = plat.service_state("timer") if plat.service_installed("timer") else ""
    wake_at = float(opq.kv_get(con, "wake_at", 0) or 0)
    since_wake = now - wake_at if wake_at else None
    reason = None if ready or sd else failure_reason(wake_at or now - 600, cfg)
    if sd:
        state = "shutdown"
    elif ready:
        state = "online"
    elif since_wake is not None and since_wake < WAKE_FRESH and not reason:
        state = "starting"
    elif since_wake is not None and since_wake < 3600:
        state = "failed"
    else:
        state = "starting" if gs == "starting" else "down"
    if state == "failed" and not reason:
        reason = ("It didn't come up within 5 minutes of opening. The tick's log (~/.local/state/varys/dispatch.log) "
                  "may say more; Try again starts it once more.")
    resuming = opq.kv_get(con, "godfather_start_kind") == "resume"  # the tick says how it started it
    steps = [{"key": "dashboard", "label": "Dashboard", "ok": True},
             {"key": "timer", "label": "Queue timer", "ok": timer in ("active", ""), "na": timer == ""},
             {"key": "godfather", "label": "Varys session", "ok": ready,
              "note": "" if ready else ("resuming its conversation" if resuming and gs == "starting" else "usually under a minute")}]
    paused = opq.kv_get(con, "paused") == "1"
    return {"ui": "up", "state": state, "steps": steps, "reason": reason, "godfather": {"state": gs, "account": (s or {}).get("account")},
            "account": cfg.get("GODFATHER_ACCOUNT") or "main", "timer": timer, "paused": paused and not sd,
            "paused_at": float(opq.kv_get(con, "paused_at", 0) or 0) or None, "shutdown": sd, "wake_at": wake_at or None,
            "outbox": len(outbox_list(con)), "now": now}


# ── open: the icon ────────────────────────────────────────────────────────────────────────────

def window_profile() -> Path:
    return plat.xdg_data_home() / "varys-app/window"


# What a Chromium-family browser calls an app window (--app=http://localhost:PORT/…) on Wayland: its own prefix, the
# page's host and path ("localhost__") and the profile ("Default"). Measured on KDE Plasma 6 with Chromium 149 (#51
# step 7): chrome-localhost__-Default; --class is ignored there. The other prefixes are the browsers' own names.
BROWSER_APP_PREFIX = {"chromium": "chrome", "chromium-browser": "chrome", "google-chrome": "chrome", "google-chrome-stable": "chrome",
                      "brave": "brave", "brave-browser": "brave", "microsoft-edge": "msedge", "microsoft-edge-stable": "msedge",
                      "vivaldi": "vivaldi", "vivaldi-stable": "vivaldi"}


def wm_class(cfg: dict | None = None, browser: str | None = None) -> str:
    """The class the window manager reports for the window, which the launcher entry's StartupWMClass names so the
    window groups under the Varys icon: APP_WM_CLASS when set, else what the browser calls an app window."""
    cfg = cfg or opq.config()
    own = re.sub(r"[^A-Za-z0-9._-]", "", (cfg.get("APP_WM_CLASS") or "").strip())
    if own:
        return own
    b = browser if browser is not None else plat.app_browser(cfg.get("APP_BROWSER") or "")
    return f"{BROWSER_APP_PREFIX.get(Path(b).name if b else '', 'chrome')}-localhost__-Default"


def ui_url(cfg: dict | None = None, path: str = "/?open=1") -> str:
    return f"http://localhost:{(cfg or opq.config()).get('UI_PORT', '8775')}{path}"


def ui_up(cfg: dict | None = None, timeout: float = 1.5) -> bool:
    port = (cfg or opq.config()).get("UI_PORT", "8775")
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=timeout) as r:
            return r.status == 200 and json.loads(r.read()).get("ui") == "up"
    except Exception:  # noqa: BLE001 — refused, timed out, not ours: all "not up"
        return False


def window_cmd(browser: str, url: str, system: str | None = None, cfg: dict | None = None) -> list[str]:
    """The browser's app window on Varys's own profile (so its lock tells whether it's open, and the class
    groups it under the icon)."""
    prof = window_profile()
    # --class: X11's window class hint; on Wayland the browser names an app window itself (wm_class)
    args = [f"--app={url}", f"--user-data-dir={prof}", "--class=godfather", "--no-first-run",
            "--no-default-browser-check", "--password-store=basic"]
    if not prof.exists():
        args.append("--window-size=1360,900")  # the first time; after that it opens as it was left
    if (system or plat.SYSTEM) == "darwin":
        return ["open", "-na", browser, "--args", *args]
    if (system or plat.SYSTEM) == "windows":
        return [browser, *(a for a in args if not a.startswith("--class=")), "--no-first-run"]
    return [browser, *args, "--ozone-platform-hint=auto"]


def gather(con, cfg: dict | None = None) -> dict:
    cfg = cfg or opq.config()
    return {"ui": ui_up(cfg), "timer": plat.service_state("timer") if plat.service_installed("timer") else "",
            "godfather": godfather_state(), "shutdown": bool(shutdown_state(con)),
            "window": plat.profile_pid(window_profile()), "browser": plat.app_browser(cfg.get("APP_BROWSER") or ""),
            "can_raise": plat.DARWIN or plat.kwin()}


def open_plan(st: dict) -> list[str]:
    """What one click on the icon does, in order, from what's up: only what is down starts; then a window."""
    out = []
    if st.get("shutdown"):
        out.append("clear-shutdown")
    if not st.get("ui"):
        out += ["start-ui", "notify-starting"]
    if st.get("timer") and st["timer"] != "active":
        out.append("start-timer")
    if st.get("godfather") == "down":
        out.append("start-godfather")
    if st.get("window") and st.get("can_raise"):
        out.append("raise")
    elif st.get("browser"):
        out.append("window")
    else:
        out.append("tab")
    return out


def start_ui():
    if plat.service_installed("dashboard"):
        if plat.service_start("dashboard"):
            return
    opq.STATE_DIR.mkdir(parents=True, exist_ok=True)
    with open(opq.STATE_DIR / "ui.log", "a") as out:  # no service here (SERVICES=off): run it ourselves
        subprocess.Popen([sys.executable, str(HERE / "godfather-ui")], stdin=subprocess.DEVNULL, stdout=out, stderr=out,
                         start_new_session=True, env=_clean_env())


def ui_trouble(cfg: dict) -> str:
    import socket
    port = int(cfg.get("UI_PORT", 8775))
    with socket.socket() as s:
        s.settimeout(1)
        if s.connect_ex(("127.0.0.1", port)) == 0:
            return f"Port {port} is in use by another program (UI_PORT in the settings changes the dashboard's)."
    return "The dashboard didn't answer within 20 seconds. setup.sh --status says more."


def launch_window(browser: str, url: str, cfg: dict | None = None) -> bool:
    try:
        subprocess.Popen(window_cmd(browser, url, cfg=cfg), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True, env={**_clean_env(), **plat.desktop_env()})
        return True
    except OSError:
        return False


def open_app(quiet: bool = False) -> int:
    """`varys open`: start whatever is down, then the window (or bring it forward)."""
    cfg = opq.config()
    con = opq.db()
    st = gather(con, cfg)
    plan = open_plan(st)
    url = ui_url(cfg)
    said = []
    if "clear-shutdown" in plan:
        clear_shutdown(con, "operator (opened the app)")
        said.append("cleared the shut down")
    if "notify-starting" in plan:
        plat.notify("Varys", "Starting… the dashboard is coming up.")
    if "start-ui" in plan:
        start_ui()
        end = time.time() + 20
        while time.time() < end and not ui_up(cfg, 1):
            time.sleep(0.4)
        if ui_up(cfg, 2):
            said.append("started the dashboard")
        else:
            why = ui_trouble(cfg)
            plat.notify("Varys didn't start", why)
            print(f"varys open: the dashboard didn't start. {why}", file=sys.stderr)
    if "start-timer" in plan and plat.service_start("timer"):
        said.append("started the timer")
    if "start-godfather" in plan:
        godfather_now()
        said.append("starting Varys")
    opq.kv_set(con, "wake_at", opq.now())  # the window shows Starting… straight away
    how = None
    if "raise" in plan:
        if plat.raise_window(st["window"], wm_class(cfg), opq.STATE_DIR):
            how = "brought its window forward"
        else:
            plan.append("window")  # no way to raise it here (GNOME on Wayland): a second window
    if not plat.graphical():
        how = f"no desktop here: open {ui_url(cfg, '/')}"
    elif "window" in plan and st.get("browser"):
        how = "opened its window" if launch_window(st["browser"], url, cfg) else "couldn't open the window"
    elif "tab" in plan or ("window" in plan and not st.get("browser")):
        how = ("opened it in your browser (no Chromium-family browser here for a window of its own)" if plat.open_url(url)
               else f"no browser found: open {ui_url(cfg, '/')}")
    if not quiet:
        print("Varys: " + "; ".join(said + ([how] if how else [])) + ".")
    return 0


def open_terminal() -> int:
    """The icon's "Open in a terminal": today's `varys` (its background session) in a new terminal window."""
    cmd = plat.terminal_cmd([str(opq.BIN / "godfather")])
    if not cmd:
        plat.notify("Varys", "No terminal found here: type godfather in one.")
        return 1
    subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True, env={**_clean_env(), **plat.desktop_env()})
    return 0


def shutdown_from_desktop(stop_workers: bool = False, ask: bool = True) -> int:
    """The icon's "Shut down Varys…": asks first when a dialog can, then shuts down and says so."""
    if ask:
        ok = plat.confirm("Shut down Varys?", "Varys, its timer and new work stop until you open it again. "
                          "Sessions already working finish on their own. Closing the window alone stops nothing.", "Shut down")
        if ok is False:
            return 1
    con = opq.db()
    for line in shutdown(con, "operator (desktop menu)", stop_workers=stop_workers):
        print(line)
    plat.notify("Varys is shut down", "Open Varys to start it again.")
    return 0


# ── the launcher entry ────────────────────────────────────────────────────────────────────────

def _exec(bin_dir: str, *args: str) -> str:
    p = str(Path(bin_dir) / "godfather")
    if re.search(r"[\s\"'\\$`]", p):
        p = '"' + p.replace("\\", "\\\\").replace('"', '\\"').replace("`", "\\`").replace("$", "\\$") + '"'
    return " ".join([p, *args])


def desktop_entry(bin_dir: str, wm_class_: str | None = None, name: str = "Varys") -> str:
    wm_class_ = wm_class_ or wm_class()
    return f"""[Desktop Entry]
Type=Application
Version=1.5
Name={name}
GenericName=Work queue
Comment=Your queue of work: opens the dashboard and starts whatever is down
Exec={_exec(bin_dir, "open")}
Icon=godfather
Terminal=false
Categories=Utility;
Keywords=queue;tasks;claude;dashboard;godfather;
StartupNotify=true
StartupWMClass={wm_class_}
{MARK}
Actions=terminal;shutdown;

[Desktop Action terminal]
Name=Open in a terminal
Exec={_exec(bin_dir, "terminal")}

[Desktop Action shutdown]
Name=Shut down {name}…
Exec={_exec(bin_dir, "shutdown")}
"""


def autostart_entry(bin_dir: str, name: str = "Varys") -> str:
    return f"""[Desktop Entry]
Type=Application
Name={name}
Comment=Open {name}'s window at login (it runs in the background either way)
Exec={_exec(bin_dir, "open")}
Icon=godfather
Terminal=false
X-GNOME-Autostart-enabled=true
{MARK}
"""


def mac_info_plist(version: str, name: str = "Varys") -> str:
    return plistlib.dumps({
        "CFBundleName": name, "CFBundleDisplayName": name, "CFBundleIdentifier": BUNDLE_ID,
        "CFBundleExecutable": "Varys", "CFBundleIconFile": "Varys", "CFBundlePackageType": "APPL",
        "CFBundleShortVersionString": version, "CFBundleVersion": version, "LSMinimumSystemVersion": "11.0",
        "LSUIElement": True,  # the script opens the window and exits: no Dock bounce of its own
        "NSHumanReadableCopyright": "Varys: your queue of work",
    }).decode()


def _mac_path(bin_dir: str) -> str:
    return f"{bin_dir}:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"


def mac_script(bin_dir: str) -> str:
    py = shutil.which("python3") or "/usr/bin/python3"
    return f"""#!/bin/sh
# Varys.app (#51): open Varys. It starts whatever is down, then opens (or brings forward) its window.
export PATH="{_mac_path(bin_dir)}:$PATH"
exec "{py}" "{bin_dir}/godfather" open
"""


def mac_login_plist(bin_dir: str) -> str:
    return plistlib.dumps({
        "Label": LOGIN_LABEL, "ProgramArguments": [shutil.which("python3") or "/usr/bin/python3", f"{bin_dir}/godfather", "open"],
        "EnvironmentVariables": {"PATH": _mac_path(bin_dir)}, "RunAtLoad": True,
    }).decode()


def mac_iconset_sizes() -> list[tuple[str, int]]:
    out = []
    for s in (16, 32, 128, 256, 512):
        out += [(f"icon_{s}x{s}.png", s), (f"icon_{s}x{s}@2x.png", s * 2)]
    return out


def app_paths(system: str | None = None) -> dict:
    if (system or plat.SYSTEM) == "darwin":
        b = Path.home() / "Applications/Varys.app"
        return {"bundle": b, "desktop": b, "autostart": Path.home() / "Library/LaunchAgents" / f"{LOGIN_LABEL}.plist"}
    if (system or plat.SYSTEM) == "windows":
        menu = Path(os.environ.get("APPDATA") or Path.home() / "AppData/Roaming") / "Microsoft/Windows/Start Menu/Programs"
        return {"desktop": menu / "Varys.lnk", "autostart": menu / "Startup/Varys.lnk"}
    return {"desktop": plat.xdg_data_home() / "applications/varys.desktop",
            "autostart": plat.xdg_config_home() / "autostart/varys.desktop",
            "icons": plat.xdg_data_home() / "icons/hicolor"}


def _ours(p: Path) -> bool:
    try:
        if p.suffix == ".lnk":  # the description is stored as UTF-16 (and sometimes ANSI) text inside it
            raw = p.read_bytes()
            return LNK_MARK.encode("utf-16-le") in raw or LNK_MARK.encode() in raw
        if p.is_dir():
            return BUNDLE_ID in (p / "Contents/Info.plist").read_text()
        t = p.read_text()
        return MARK in t or LOGIN_LABEL in t
    except OSError:
        return False


def _refresh_menus(apps: Path, plan: bool):
    if plan:
        return
    for cmd in (["update-desktop-database", "-q", str(apps)], ["kbuildsycoca6", "--noincremental"], ["kbuildsycoca5", "--noincremental"]):
        if shutil.which(cmd[0]):
            try:
                subprocess.run(cmd, capture_output=True, timeout=60)
            except (OSError, subprocess.TimeoutExpired):
                pass
            if cmd[0].startswith("kbuildsycoca"):
                break


def install_desktop(icon: bool = True, autostart: bool = False, system: str | None = None, plan: bool = False,
                    bin_dir: str | None = None, version: str = "", name: str | None = None) -> list[str]:
    """Put the icon in the app launcher (or take it out), and the window at login (or not). Returns lines that
    say what was (or, with plan, would be) done. Only files this wrote are ever replaced or removed."""
    system = system or plat.SYSTEM
    bin_dir = str(bin_dir or opq.BIN)
    cfg = opq.config()
    name = name or cfg.get("DISPLAY_NAME") or "Varys"
    p = app_paths(system)
    lines = []
    if system == "darwin":
        b = p["bundle"]
        if icon:
            lines.append(f"{_tilde(b)}: the app (Dock, Launchpad, Spotlight)")
            if not plan:
                if b.exists() and not _ours(b):
                    lines.append(f"! {_tilde(b)} exists and isn't one this wrote: left alone")
                else:
                    shutil.rmtree(b, ignore_errors=True)
                    (b / "Contents/MacOS").mkdir(parents=True)
                    (b / "Contents/Resources").mkdir()
                    (b / "Contents/Info.plist").write_text(mac_info_plist(version or _version(), name))
                    sc = b / "Contents/MacOS/Varys"
                    sc.write_text(mac_script(bin_dir))
                    sc.chmod(0o755)
                    if not _mac_icns(b / "Contents/Resources/Varys.icns"):
                        lines.append("! no iconutil here: the app has the default icon")
        elif b.exists() and _ours(b):
            lines.append(f"{_tilde(b)}: removed")
            if not plan:
                shutil.rmtree(b, ignore_errors=True)
        la = p["autostart"]
        if autostart:
            lines.append(f"{_tilde(la)}: opens the window at login")
            if not plan:
                la.parent.mkdir(parents=True, exist_ok=True)
                la.write_text(mac_login_plist(bin_dir))
        elif la.exists() and _ours(la):
            lines.append(f"{_tilde(la)}: removed (no window at login)")
            if not plan:
                la.unlink()
        return lines
    if system == "windows":
        return _install_windows(p, icon, autostart, plan, bin_dir, name)
    d, au, ic = p["desktop"], p["autostart"], p["icons"]
    if icon:
        lines.append(f"{_tilde(d)} (Exec: {_exec(bin_dir, 'open')}; window class {wm_class(cfg)})")
        lines.append(f"{_tilde(ic)}/<size>/apps/godfather.png ({', '.join(str(s) for s in HICOLOR_SIZES)})")
        if not plan:
            if d.exists() and not _ours(d):
                lines.append(f"! {_tilde(d)} exists and isn't one this wrote: left alone")
            else:
                d.parent.mkdir(parents=True, exist_ok=True)
                d.write_text(desktop_entry(bin_dir, wm_class(cfg), name))
                for s in HICOLOR_SIZES:
                    src = ICONS / f"godfather-{s}.png"
                    if src.exists():
                        dst = ic / f"{s}x{s}/apps/godfather.png"
                        dst.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copyfile(src, dst)
    elif d.exists() and _ours(d):
        lines.append(f"{_tilde(d)} and its icons: removed")
        if not plan:
            _remove_linux_icon(d, ic)
    if autostart:
        lines.append(f"{_tilde(au)}: opens the window at login")
        if not plan:
            if au.exists() and not _ours(au):
                lines.append(f"! {_tilde(au)} exists and isn't one this wrote: left alone")
            else:
                au.parent.mkdir(parents=True, exist_ok=True)
                au.write_text(autostart_entry(bin_dir, name))
    elif au.exists() and _ours(au):
        lines.append(f"{_tilde(au)}: removed (no window at login)")
        if not plan:
            au.unlink()
    _refresh_menus(d.parent, plan)
    return lines


def _install_windows(p: dict, icon: bool, autostart: bool, plan: bool, bin_dir: str, name: str) -> list[str]:
    """Start menu shortcut, and one in the Startup folder for the window at sign-in. Each runs the `varys open` script on
    pythonw (no console window); only a shortcut this wrote (its description) is ever replaced or removed."""
    lines = []
    py = plat.win.pythonw()
    installed = Path.home() / ".local/share/varys-app/app/current/skills/godfather/scripts/godfather"  # through `current`: an update moves it
    script = str(installed if installed.exists() else HERE / "godfather")
    for key, want, what in (("desktop", icon, "in the Start menu"), ("autostart", autostart, "in Startup (the window at sign-in)")):
        f = p[key]
        if want:
            lines.append(f"{_tilde(f)}: Varys {what} (runs: pythonw varys open)")
            if not plan:
                if f.exists() and not _ours(f):
                    lines.append(f"! {_tilde(f)} exists and isn't one this wrote: left alone")
                elif not plat.win.shortcut(f, py, f'"{script}" open', f"{name} ({LNK_MARK})", str(Path.home())):
                    lines.append(f"! couldn't make {_tilde(f)} (PowerShell refused)")
        elif f.exists() and _ours(f):
            lines.append(f"{_tilde(f)}: removed")
            if not plan:
                f.unlink()
    return lines


def _remove_linux_icon(d: Path, ic: Path):
    d.unlink(missing_ok=True)
    for s in HICOLOR_SIZES:
        f = ic / f"{s}x{s}/apps/godfather.png"
        src = ICONS / f"godfather-{s}.png"
        try:
            if f.exists() and (not src.exists() or f.read_bytes() == src.read_bytes()):
                f.unlink()
        except OSError:
            pass


def remove_desktop(system: str | None = None, plan: bool = False) -> list[str]:
    """Take out everything install_desktop wrote (only what it wrote), and the window's profile when it's closed."""
    system = system or plat.SYSTEM
    p = app_paths(system)
    lines = []
    for k in ("desktop", "autostart"):
        f = p[k]
        if f.exists() and _ours(f):
            lines.append(f"{_tilde(f)}: removed")
            if not plan:
                if f.is_dir():
                    shutil.rmtree(f, ignore_errors=True)
                elif k == "desktop" and system not in ("darwin", "windows"):
                    _remove_linux_icon(f, p["icons"])
                else:
                    f.unlink()
    prof = window_profile()
    if prof.exists():
        if plat.profile_pid(prof):
            lines.append(f"{_tilde(prof)}: kept (the window is open; close it and remove the folder yourself)")
        else:
            lines.append(f"{_tilde(prof)}: the window's browser profile, removed")
            if not plan:
                shutil.rmtree(prof, ignore_errors=True)
    if system not in ("darwin", "windows"):
        _refresh_menus(p["desktop"].parent, plan or not lines)
    return lines


def app_status(system: str | None = None) -> dict:
    system = system or plat.SYSTEM
    p = app_paths(system)
    cfg = opq.config()
    return {"icon": p["desktop"].exists() and _ours(p["desktop"]), "autostart": p["autostart"].exists() and _ours(p["autostart"]),
            "desktop_file": str(p["desktop"]), "autostart_file": str(p["autostart"]), "system": system,
            "graphical": plat.graphical(), "browser": plat.app_browser(cfg.get("APP_BROWSER") or ""),
            "window": plat.profile_pid(window_profile()), "profile": str(window_profile()),
            "raise": "KWin" if plat.kwin() else ("System Events" if plat.DARWIN else None), "wm_class": wm_class(cfg)}


def set_app(con, icon: bool | None = None, autostart: bool | None = None, who: str = "operator") -> list[str]:
    """The dashboard's App card: the icon in the launcher, the window at login. Saved to the settings, so a re-run
    of setup.sh keeps it."""
    st = app_status()
    icon = st["icon"] if icon is None else bool(icon)
    autostart = st["autostart"] if autostart is None else bool(autostart)
    lines = install_desktop(icon=icon, autostart=autostart)
    opq.set_config("APP_ICON", "on" if icon else "off")
    opq.set_config("APP_AUTOSTART", "on" if autostart else "off")
    opq.event(con, None, "app", f"icon {'on' if icon else 'off'}, window at login {'on' if autostart else 'off'}", who)
    return lines


def _mac_icns(dest: Path) -> bool:
    if not shutil.which("iconutil"):
        return False
    import tempfile
    with tempfile.TemporaryDirectory() as t:
        iconset = Path(t) / "Varys.iconset"
        iconset.mkdir()
        for fname, size in mac_iconset_sizes():
            src = ICONS / f"godfather-{size}.png"
            if src.exists():
                shutil.copyfile(src, iconset / fname)
        return subprocess.run(["iconutil", "-c", "icns", str(iconset), "-o", str(dest)], capture_output=True).returncode == 0


def _version() -> str:
    try:
        return (HERE.parents[2] / "VERSION").read_text().strip()
    except OSError:
        return "0.0.0"


def _tilde(p) -> str:
    p, h = str(p), str(Path.home())
    return "~" + p[len(h):] if p == h or p.startswith(h + "/") else p
