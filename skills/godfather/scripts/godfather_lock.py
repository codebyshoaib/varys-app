"""godfather_lock — Varys on the lock screen (#52): a calm, read-only picture of the queue while the PC is locked.

KDE's lock screen can't load the dashboard page (its greeter refuses network requests on purpose), and the page carries
the button token and the Needs-you text. So the dashboard draws a picture instead, and a small KDE wallpaper plugin
(lockscreen/org.godfather.lockscreen) shows it over your wallpaper:

  view(state, cfg, since)   only what may be seen at the desk: Varys's lamp and sessions, counts per stage, task
                            numbers, sizes and accounts, each account's use, CPU and memory, how long it has been locked
                            and how many finished since. No names, Slack or chat text, plan or step text, questions,
                            links, paths or workspace names. Titles only with LOCK_TITLES=short, cut to 28 characters.
  svg(view)                 that view as SVG Tiny, which QtSvg draws: plain shapes and text, no filters, CSS, classes
                            or dominant-baseline, one local font per text (Inter; Qt falls back to the system sans).
  Writer                    a thread in godfather-ui. Every 15 s it checks the lock (logind); while locked it writes a
                            frame at once and then every 30 s to $XDG_RUNTIME_DIR/godfather/lock.svg (memory, not disk),
                            replaced atomically. Unlocked, it draws nothing. LOCK_VIEW=off: it doesn't even check.

The plugin shows the frame, reloads it every 15 s, and falls back to your wallpaper when the frame is missing or more
than 120 s old (the dashboard stopped, the PC just booted).

macOS (#63) lets no app draw on its lock screen, so there it is a screen saver (lockscreen/macos: Varys.saver, built
on the Mac by setup.sh). With "require password … immediately" the screen saver is what a locked Mac shows. It is a
web view of the dashboard's GET /lock/saver.html, which asks GET /lock/frame.svg every 30 s:

  Saver                     the dashboard's answer: the same view() and svg() while you're away (ioreg's lock flag, or
                            no keyboard or mouse for 10 s), at most one drawing per 30 s however many screens ask, and
                            "since you left" = now − idle time. At the desk, or LOCK_VIEW=off: 204, nothing drawn. The
                            Writer isn't started there. Nothing new runs at the desk: the screen saver asking is the
                            signal.

Standard library only.
"""
from __future__ import annotations

import glob
import json
import math
import os
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

import opq
import opq_platform as plat

VIEWS = ("off", "ambient")
TITLES = ("off", "short")
TITLE_MAX = 28
CHECK_EVERY = 15        # seconds between lock checks
DRAW_EVERY = 30         # seconds between frames while locked
STALE_AFTER = 120       # the plugin falls back to the wallpaper when the frame is older (its main.qml says the same)
PLUGIN_ID = "org.godfather.lockscreen"
PLUGIN_SRC = Path(__file__).resolve().parent / "lockscreen" / PLUGIN_ID
W, H = 1920, 1080
# What a view may hold, and nothing else (tests/test_lockscreen.py checks it).
VIEW_KEYS = {"name", "gf", "sessions", "paused", "off", "counts", "lanes", "piles", "accounts", "machine", "since",
             "since_word", "finished", "new_for_you", "updated", "titles", "shift"}
SINCE_WORDS = ("locked", "left")  # "Since you locked" (KDE), "Since you left" (a Mac's screen saver, #63)
ALLOWED_TAGS = {"svg", "g", "rect", "circle", "line", "polygon", "polyline", "text"}

# The lock screen: commands the operator runs (setup prints them; nothing here runs them).
BACKUP = "cp ~/.config/kscreenlockerrc ~/.config/kscreenlockerrc.before-godfather"
SWITCH = f"kwriteconfig6 --file kscreenlockerrc --group Greeter --key WallpaperPlugin {PLUGIN_ID}"
UNDO = "kwriteconfig6 --file kscreenlockerrc --group Greeter --key WallpaperPlugin --delete"
GREETERS = ["/usr/libexec/kscreenlocker_greet", "/usr/lib/kscreenlocker_greet", "/usr/lib64/libexec/kscreenlocker_greet",
            "/usr/lib/libexec/kscreenlocker_greet", "/usr/lib/*/libexec/kscreenlocker_greet"]


# ── where things are ──────────────────────────────────────────────────────────────────────────

def frame_path() -> Path:
    """$XDG_RUNTIME_DIR/godfather/lock.svg: a tmpfs only this user can read, emptied at every boot."""
    run = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{(os.getuid() if hasattr(os, "getuid") else 0)}"
    return Path(run if os.path.isdir(run) else str(opq.STATE_DIR)) / "godfather" / "lock.svg"


def plugin_dir() -> Path:
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "plasma/wallpapers" / PLUGIN_ID


def lockrc() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "kscreenlockerrc"


def read_lockrc(group: str, key: str) -> str:
    """One key of kscreenlockerrc ('Greeter', 'WallpaperPlugin'; nested groups as 'Greeter][Wallpaper][…'), or ''."""
    try:
        cur = None
        for line in lockrc().read_text().splitlines():
            line = line.strip()
            if line.startswith("[") and line.endswith("]"):
                cur = line[1:-1]
            elif cur == group and "=" in line and line.split("=", 1)[0].strip() == key:
                return line.split("=", 1)[1].strip()
    except OSError:
        pass
    return ""


def greeter() -> str | None:
    if os.environ.get("OPQ_GREETER") is not None:  # tests: a stand-in path, or none
        g = os.environ["OPQ_GREETER"]
        return g if g and os.path.exists(g) else None
    for pat in GREETERS:
        for g in glob.glob(pat):
            if os.access(g, os.X_OK):
                return g
    return None


def support() -> tuple[bool, str]:
    """(True, '') where KDE Plasma's lock screen can show the picture, else (False, why, with what is possible)."""
    if plat.DARWIN:  # #63: no app may draw on a Mac's lock screen; a screen saver in front of it, built here
        if command_line_tools():
            return True, ""
        return False, ("the screen saver that shows it on a Mac is built here with Apple's Command Line Tools: "
                       "xcode-select --install, then run setup.sh again (macOS lets no app draw on the lock screen itself)")
    if not greeter():
        return False, ("this isn't KDE Plasma's lock screen (no kscreenlocker_greet). GNOME allows it only through a Shell "
                       "extension allowed on the unlock screen, redone for each GNOME release (not built)")
    if not shutil.which("kpackagetool6"):
        return False, "KDE Plasma 6's kpackagetool6 isn't here (Plasma 5 isn't supported)"
    return True, ""


def status(cfg: dict | None = None) -> dict:
    """How the lock screen stands, for Settings' Lock screen row and setup.sh --status."""
    cfg = cfg or opq.config()
    if plat.DARWIN:
        return saver_status(cfg)
    ok, why = support()
    try:
        age = round(time.time() - frame_path().stat().st_mtime)
    except OSError:
        age = None
    return {"platform": "linux", "view": norm(cfg.get("LOCK_VIEW"), VIEWS), "titles": norm(cfg.get("LOCK_TITLES"), TITLES), "supported": ok,
            "why": why, "installed": (plugin_dir() / "metadata.json").exists(),
            "in_use": read_lockrc("Greeter", "WallpaperPlugin") == PLUGIN_ID, "frame_age": age, "stale_after": STALE_AFTER,
            "switch": SWITCH, "undo": UNDO, "backup": BACKUP}


def norm(v, allowed) -> str:
    v = str(v or "").strip().lower()
    return v if v in allowed else allowed[0]


# ── the view: only what may be seen at the desk ─────────────────────────────────────────────────

# #392: the first lane is your lists (counts only, no ticks: nothing of what is on them is shown), and Inbox is merged into Planning
LANES = [("lists", "Lists"), ("planning", "Planning"), ("plan_ready", "Your call"), ("ready", "Up next"),
         ("running", "Running"), ("parked", "Parked")]
YOU = {"plan_ready", "parked", "done_check"}  # #374: a finished task waiting for your OK stands in Your call
PER_LANE = 6
PALETTE = ["#4fb6ee", "#b48cff", "#4cc28c", "#e5a935", "#ff8fb1", "#7ad0c4"]
_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")
_ACCT = re.compile(r"^[A-Za-z0-9_-]{1,12}$")
SHIFTS = [(0, 0), (6, 3), (8, -2), (2, -6), (-5, -4), (-8, 2), (-3, 6), (4, 5)]


def _pct(x):
    try:
        return max(0.0, min(100.0, float(x)))
    except (TypeError, ValueError):
        return None


def _int(x, default=0):
    try:
        return int(x)
    except (TypeError, ValueError):
        return default


def view(state: dict, cfg: dict | None = None, since: float | None = None, now: float | None = None,
         since_word: str = "locked") -> dict:
    """The fields a lock screen may show, taken one by one from the dashboard's state. Everything else is dropped.
    since_word: "locked" (KDE) or "left" (a Mac's screen saver: since the last keyboard or mouse input)."""
    cfg = cfg or opq.config()
    now = time.time() if now is None else now
    name = re.sub(r"[^A-Za-z0-9 ._-]", "", str((state.get("persona") or {}).get("name") or "Varys")).strip()[:16] or "Varys"
    gfs = (state.get("godfather") or {}).get("session")
    gf = "down" if not gfs else "busy" if gfs.get("state") == "busy" else "idle"
    sessions = sum(1 for s in state.get("sessions") or [] if s.get("role") in ("worker", "planner") and s.get("claude"))
    accts = []
    for i, a in enumerate((state.get("accounts") or [])[:3]):
        u, caps = a.get("usage") or {}, a.get("caps") or {}
        col = a.get("colour") if _HEX.match(str(a.get("colour") or "")) else PALETTE[i % len(PALETTE)]
        accts.append({"name": a["name"] if _ACCT.match(str(a.get("name") or "")) else f"account {i + 1}", "colour": col.lower(),
                      "five": _pct(u.get("five_hour")) if u.get("ok") else None,
                      "week": _pct(u.get("seven_day")) if u.get("ok") else None,
                      "five_cap": _pct((caps.get("five_hour") or {}).get("hard")),
                      "week_cap": _pct((caps.get("seven_day") or {}).get("hard"))})
    acct_ix = {a["name"]: i for i, a in enumerate(state.get("accounts") or []) if i < 3}
    tasks = state.get("tasks") or []
    lanes = []
    lst = state.get("lists") or {}
    for key, _ in LANES:
        if key == "lists":
            lanes.append({"key": key, "n": max(0, _int(lst.get("open"))), "more": 0, "you": max(0, _int(lst.get("you"))), "blocks": []})
            continue
        mine = sorted((t for t in tasks if t.get("status") == key or (key == "plan_ready" and t.get("status") == "done_check")
                       or (key == "planning" and t.get("status") == "inbox")), key=lambda t: (_int(t.get("prio"), 2), _int(t.get("id"))))
        shown = mine[:PER_LANE - 1] if len(mine) > PER_LANE else mine
        lanes.append({"key": key, "n": len(mine), "more": len(mine) - len(shown),
                      "blocks": [{"id": _int(t.get("id")), "size": t.get("size") if t.get("size") in ("S", "M", "L") else "M",
                                  "you": key in YOU,
                                  "acct": acct_ix.get(t.get("session_account") or t.get("account")) if key == "running" else None}
                                 for t in shown]})
    arch = state.get("archive") or {}
    nv = (state.get("needs_view") or {}).get("rows")
    need = (len(nv) + len((state.get("needs_view") or {}).get("accounts") or [])) if nv is not None \
        else sum(1 for t in tasks if t.get("status") in YOU) + len(state.get("loose_needs") or [])  # #163: a sign-in ending counts
    m = state.get("machine") or {}
    oh = state.get("off_hours") or {}
    titles = []
    if norm(cfg.get("LOCK_TITLES"), TITLES) == "short":
        # what waits on you first, then what runs; three fit above the table
        pick = [t for t in tasks if t.get("status") in YOU] + [t for t in tasks if t.get("status") == "running"]
        titles = [{"id": _int(t.get("id")), "t": _short(opq.mask(str(t.get("title") or "")))} for t in pick[:3]]
    return {
        "name": name, "gf": gf, "sessions": sessions, "paused": bool(state.get("paused")),
        "off": {"on": bool(oh.get("on")), "always": bool(oh.get("always")), "start": _hhmm(oh.get("start")), "end": _hhmm(oh.get("end"))},
        "counts": {"need": need, "running": sum(1 for t in tasks if t.get("status") == "running"),
                   "next": sum(1 for t in tasks if t.get("status") == "ready"), "done_today": _int(arch.get("today"))},
        "lanes": lanes, "piles": {"today": _int(arch.get("today")), "earlier": _int(arch.get("week")) + _int(arch.get("earlier"))},
        "accounts": accts,
        "machine": {"level": m.get("level") if m.get("level") in ("ok", "tight", "critical") else "ok",
                    "load1": round(float(m.get("load1") or 0), 1), "cores": _int(m.get("cores"), 1) or 1,
                    "mem_avail_gb": round(float(m.get("mem_avail_gb") or 0), 1), "mem_total_gb": round(float(m.get("mem_total_gb") or 0), 1)},
        "since": None if since is None else max(0, int(now - since)),
        "since_word": since_word if since_word in SINCE_WORDS else SINCE_WORDS[0],
        "finished": 0 if since is None else sum(1 for t in tasks if t.get("status") == "done" and (t.get("finished_at") or 0) >= since),
        "new_for_you": 0 if since is None else sum(1 for t in tasks if t.get("status") in YOU and (t.get("updated_at") or 0) >= since),
        "updated": time.strftime("%H:%M", time.localtime(now)),
        "titles": titles,
        "shift": SHIFTS[int(now // 3600) % len(SHIFTS)],
    }


def _short(s: str) -> str:
    s = " ".join(s.split())
    return s if len(s) <= TITLE_MAX else s[:TITLE_MAX - 1].rstrip() + "…"


def _hhmm(s) -> str:
    return s if isinstance(s, str) and re.fullmatch(r"\d\d:\d\d", s) else ""


# ── the picture (SVG Tiny: what QtSvg draws in the greeter) ─────────────────────────────────────

# Varys's dark 3D-view palette, fixed: it sits on a dimmed wallpaper
LK = {"slab": "#1c1d20", "lane": "#222327", "run": "#27292d", "call": "#3b2419", "ink": "#ecebe6", "muted": "#a3a097",
      "dim": "#77756f", "you": "#ff6a2b", "blk": "#3d3f45", "work": "#e6e4dd", "ok": "#4cc28c", "warn": "#e5a935",
      "bad": "#ff6b5c", "glow": "#ffc65a", "tux": "#141418", "satin": "#2a2a32", "shirt": "#f1ede4", "track": "#2c2e33",
      "on_acct": "#15161a"}
SANS, MONO = "Inter", "Noto Sans Mono"


def _el(tag: str, attrs: dict, text: str | None = None, kids=()) -> str:
    a = "".join(f" {k.replace('_', '-')}={quoteattr(str(v))}" for k, v in attrs.items() if v is not None)
    inner = escape(text) if text is not None else "".join(kids)
    return f"<{tag}{a}>{inner}</{tag}>" if inner else f"<{tag}{a}/>"


def _t(x, y, s, fs=16, fw=400, fill=None, ff=SANS, anchor=None, op=None, **kw) -> str:
    return _el("text", {"x": _n(x), "y": _n(y), "font-family": ff, "font-size": _n(fs), "font-weight": fw,
                        "fill": fill or LK["ink"], "text-anchor": anchor, "opacity": op, **kw}, s)


def _label(x, y, s, fill=None) -> str:
    return _t(x, y, _track(s.upper()), fs=13, fw=500, fill=fill or LK["muted"], **{"xml:space": "preserve"})


def _track(s: str) -> str:
    """QtSvg ignores letter-spacing and turns every Unicode space into a plain one: a space between the letters and two
    between the words (kept by xml:space="preserve") stand in for the mockup's tracking."""
    return "  ".join(" ".join(w) for w in s.split())


def _n(v) -> str:
    return f"{v:.1f}".rstrip("0").rstrip(".") if isinstance(v, float) else str(v)


def _pts(pts) -> str:
    return " ".join(f"{x:.1f},{y:.1f}" for x, y in pts)


def _shade(hexc: str, f: float) -> str:
    n = int(hexc[1:], 16)
    c = [max(0, min(255, round(((n >> s) & 255) * f))) for s in (16, 8, 0)]
    return "#" + "".join(f"{v:02x}" for v in c)


def _dur(secs: int) -> str:
    h, m = divmod(secs // 60, 60)
    return f"{h} h {m} m" if h else f"{m} m"


def _identity(v, x, y) -> str:
    lamp = {"busy": LK["glow"], "idle": LK["ok"], "down": LK["bad"]}[v["gf"]]
    state = {"busy": "working", "idle": "idle", "down": "not running"}[v["gf"]]
    line2 = state + (f" · {v['sessions']} session{'s' if v['sessions'] != 1 else ''}" if v["gf"] != "down" else "")
    off = v["off"]
    line3 = ("off-hours all day" if off["always"] else f"off-hours until {off['end']}" if off["on"]
             else f"off-hours from {off['start']}") + (" · queue paused" if v["paused"] else "")
    return "".join([
        _el("rect", {"x": x, "y": y, "width": 46, "height": 46, "rx": 8, "fill": LK["tux"], "stroke": LK["glow"], "stroke-width": 2}),
        _el("polygon", {"points": _pts([(x + 14, y + 9), (x + 32, y + 9), (x + 23, y + 41)]), "fill": LK["shirt"]}),
        _el("polygon", {"points": _pts([(x + 16, y + 14), (x + 23, y + 17.5), (x + 16, y + 21)]), "fill": LK["tux"]}),
        _el("polygon", {"points": _pts([(x + 30, y + 14), (x + 23, y + 17.5), (x + 30, y + 21)]), "fill": LK["tux"]}),
        _el("circle", {"cx": x + 35, "cy": y + 31, "r": 3, "fill": lamp}),
        _t(x + 64, y + 18, _track(v["name"].upper()), fs=15, fw=600, **{"xml:space": "preserve"}),
        _el("circle", {"cx": x + 69, "cy": y + 37, "r": 5, "fill": lamp}),
        _t(x + 82, y + 43, line2, fs=17),
        _t(x + 64, y + 72, line3, fs=15, fill=LK["muted"]),
    ])


def _stamp(v) -> str:
    return (_t(W - 64, 92, f"Updated {v['updated']}", fs=14, ff=MONO, fill=LK["muted"], anchor="end")
            + _t(W - 64, 116, "read-only · " + ("short titles" if v["titles"] else "titles hidden"), fs=13, ff=MONO,
                 fill=LK["dim"], anchor="end"))


def _since(v, x, y) -> str:
    if v["since"] is None:
        return ""
    bits = [f"{v['finished']} finished"] + ([f"{v['new_for_you']} new for you"] if v["new_for_you"] else [])
    out = [_label(x, y, f"Since you {v.get('since_word') or 'locked'}"), _t(x, y + 44, _dur(v["since"]), fs=36, fw=500),
           _t(x, y + 80, " · ".join(bits), fs=18, fill=LK["muted"])]
    for i, row in enumerate(v["titles"][:3]):
        yy = y + 124 + i * 28
        out += [_t(x, yy, f"#{row['id']}", fs=14, ff=MONO, fill=LK["dim"]), _t(x + 48, yy, row["t"], fs=16)]
    return "".join(out)


def _counts(v, x, y) -> str:
    c = v["counts"]

    def cell(cx, cy, n, what, col):
        return _t(cx, cy, str(n), fs=76, fw=500, fill=col) + _t(cx + 2, cy + 32, what, fs=18, fill=LK["muted"])
    return "".join([_label(x, y - 70, "The queue"),
                    cell(x, y, c["need"], "need you", LK["you"] if c["need"] else LK["ink"]), cell(x + 220, y, c["running"], "running", LK["ink"]),
                    cell(x, y + 132, c["next"], "up next", LK["ink"]), cell(x + 220, y + 132, c["done_today"], "done today", LK["ink"])])


def _meter(x, y, w, name, pct, col, value, cap=None, val_w=110) -> str:
    bx, bw = x + 96, w - 96 - val_w
    out = [_t(x, y + 5, name, fs=13, ff=MONO, fill=LK["muted"]),
           _el("rect", {"x": bx, "y": y - 4, "width": bw, "height": 9, "rx": 4.5, "fill": LK["track"]})]
    if pct is not None and pct > 0:
        out.append(_el("rect", {"x": bx, "y": y - 4, "width": round(max(9, bw * pct / 100), 1), "height": 9, "rx": 4.5, "fill": col}))
    if cap:
        cx = round(bx + bw * cap / 100, 1)
        out.append(_el("line", {"x1": cx, "x2": cx, "y1": y - 9, "y2": y + 10, "stroke": LK["ink"], "stroke-width": 1.5,
                                "stroke-dasharray": "3 2", "opacity": 0.6}))
    out.append(_t(x + w, y + 5, value, fs=15, ff=MONO, anchor="end"))
    return "".join(out)


def _instruments(v, x, y, w) -> str:
    out = [_label(x, y, "Accounts")]
    yy = y + 40
    for a in v["accounts"]:
        out += [_el("rect", {"x": x, "y": yy - 13, "width": 14, "height": 14, "rx": 3, "fill": a["colour"]}),
                _t(x + 24, yy, a["name"], fs=18, fw=500)]
        for i, (lab, key, cap) in enumerate((("5-hour", "five", "five_cap"), ("week", "week", "week_cap"))):
            p = a[key]
            out.append(_meter(x, yy + 30 + 28 * i, w, lab, p, a["colour"], "–" if p is None else f"{p:.0f}%", a[cap]))
        yy += 100
    m = v["machine"]
    col = {"ok": LK["ok"], "tight": LK["warn"], "critical": LK["bad"]}[m["level"]]
    my = yy + 10
    load = min(1.0, m["load1"] / max(1, m["cores"]))
    used = (1 - m["mem_avail_gb"] / m["mem_total_gb"]) if m["mem_total_gb"] else None
    out += [_label(x, my, "Machine"), _el("circle", {"cx": x + w - 6, "cy": my - 5, "r": 5, "fill": col}),
            _t(x + w - 18, my, m["level"], fs=13, ff=MONO, fill=col, anchor="end"),
            _meter(x, my + 34, w, "CPU", load * 100, LK["muted"], f"{m['load1']:g} / {m['cores']} cores", val_w=150),
            _meter(x, my + 62, w, "memory", None if used is None else used * 100, LK["muted"], f"{m['mem_avail_gb']:g} GB free", val_w=150)]
    return "".join(out)


def _table(v, ox, oy, k) -> str:
    """The queue as a small table, as on the 3D view: a lane per stage, a block per task (height is its size, orange
    waits on you, a coloured lid is the account it runs on), the Done piles, and Varys at the back."""
    def iso(x, y, z=0.0):
        return (ox + (x - y) * .866 * k, oy + (x + y) * .5 * k - z * k)

    def floor_text(x, y, z, s, fs, fill, fw=500, anchor=None, mid=False):
        tx, ty = iso(x, y, z)
        m = f"matrix({.866 * k:.3f} {.5 * k:.3f} {-.866 * k:.3f} {.5 * k:.3f} {tx:.1f} {ty:.1f})"
        # no dominant-baseline in SVG Tiny: a third of the size down centres it
        return _el("text", {"transform": m, "x": 0, "y": _n(round(fs * .36, 1)) if mid else 0, "font-family": MONO,
                            "font-size": _n(fs), "font-weight": fw, "fill": fill, "text-anchor": anchor}, s)

    LW, G, D, BW = 92, 8, 132, 28
    TW = (len(LANES) + 1) * (LW + G) - G
    x0, x1, y0, y1, T = -14, TW + 14, -96, D + 30, 12
    HT = {"S": 14, "M": 24, "L": 36}
    out = [_el("polygon", {"points": _pts([iso(x0, y1), iso(x1, y1), iso(x1, y1, -T), iso(x0, y1, -T)]), "fill": "#17181b"}),
           _el("polygon", {"points": _pts([iso(x1, y0), iso(x1, y1), iso(x1, y1, -T), iso(x1, y0, -T)]), "fill": "#0f1012"}),
           _el("polygon", {"points": _pts([iso(x0, y0), iso(x1, y0), iso(x1, y1), iso(x0, y1)]), "fill": LK["slab"]})]
    accts = v["accounts"]
    for i, ((key, name), ln) in enumerate(zip(LANES + [("done", "Done")], v["lanes"] + [None])):
        X = i * (LW + G)
        fill = LK["call"] if key == "plan_ready" and ln["n"] else LK["run"] if key == "running" else LK["lane"]
        out.append(_el("polygon", {"points": _pts([iso(X, 0), iso(X + LW, 0), iso(X + LW, D), iso(X, D)]), "fill": fill}))
        n = v["piles"]["today"] if key == "done" else ln["n"]
        out.append(floor_text(X + 3, D + 17, 0, f"{name.upper()} {n}", 10.5, LK["you"] if key == "plan_ready" and n else LK["muted"]))
        if key == "lists" and ln["you"]:  # #392: what waits on you, as a number
            out.append(floor_text(X + 3, D + 28, 0, f"{ln['you']} WAIT ON YOU", 8.5, LK["you"], 600))
    blocks = []
    for i, ln in enumerate(v["lanes"]):
        X = i * (LW + G)
        items = list(ln["blocks"]) + ([{"more": ln["more"]}] if ln["more"] else [])
        for j, b in enumerate(items):
            blocks.append({**b, "x": X + 14 + (j % 2) * (BW + 8), "y": D - 12 - BW - (j // 2) * (BW + 14), "w": BW,
                           "h": HT.get(b.get("size"), 14)})
    XD = len(LANES) * (LW + G)
    for p, (cnt, dx, dy) in enumerate(((v["piles"]["today"], 12, 0), (v["piles"]["earlier"], 50, 44))):
        if cnt:
            blocks.append({"pile": str(cnt), "x": XD + dx, "y": D - 12 - 34 - dy, "w": 34, "h": round(10 + 5.5 * math.log2(cnt + 1))})
    blocks.append({"gf": True, "x": TW / 2 - 34, "y": -86, "w": 64, "h": 62})
    blocks.sort(key=lambda b: b["x"] + b["y"])
    lamp = {"busy": LK["glow"], "idle": LK["ok"], "down": LK["bad"]}[v["gf"]]
    for b in blocks:
        x, y, w, h = b["x"], b["y"], b["w"], b["h"]
        d = w
        if b.get("gf"):
            top, side = LK["satin"], LK["tux"]
        elif b.get("pile") or b.get("more"):
            top, side = "#3a3c42", "#303237"
        elif b.get("you"):
            top = side = LK["you"]
        elif b.get("acct") is not None and b["acct"] < len(accts):
            top, side = accts[b["acct"]]["colour"], LK["work"]
        else:
            top = side = LK["blk"]
        out.append(_el("polygon", {"points": _pts([iso(x, y + d), iso(x + w, y + d), iso(x + w, y + d, h), iso(x, y + d, h)]),
                                   "fill": _shade(side, 1 if b.get("gf") else .8)}))
        out.append(_el("polygon", {"points": _pts([iso(x + w, y), iso(x + w, y + d), iso(x + w, y + d, h), iso(x + w, y, h)]),
                                   "fill": _shade(side, .8 if b.get("gf") else .62)}))
        out.append(_el("polygon", {"points": _pts([iso(x, y, h), iso(x + w, y, h), iso(x + w, y + d, h), iso(x, y + d, h)]), "fill": top,
                                   "stroke": LK["glow"] if b.get("gf") else None, "stroke-width": 1.6 if b.get("gf") else None}))
        if b.get("gf"):
            out.append(_el("polygon", {"points": _pts([iso(x + w * .3, y + d, h * .95), iso(x + w * .7, y + d, h * .95),
                                                       iso(x + w * .5, y + d, h * .2)]), "fill": LK["shirt"]}))
            lx, ly = iso(x + w * .82, y + d, h * .55)
            out.append(_el("circle", {"cx": round(lx, 1), "cy": round(ly, 1), "r": 3.2, "fill": lamp}))
            out.append(floor_text(x + w / 2, y + d / 2, h, v["name"].upper()[:10], 8.5, LK["shirt"], 600, "middle", True))
        elif b.get("pile") or b.get("more"):
            out.append(floor_text(x + w / 2, y + d / 2, h, b.get("pile") or f"+{b['more']}", 13 if b.get("pile") else 11, LK["ink"], 600, "middle", True))
        else:
            dark = b.get("you") or (b.get("acct") is not None and b["acct"] < len(accts))
            out.append(floor_text(x + w / 2, y + d / 2, h, str(b["id"]), 11, LK["on_acct"] if dark else LK["ink"], 600, "middle", True))
    return "".join(out)


def svg(v: dict) -> str:
    """The lock-screen picture: 1920×1080, transparent (the plugin dims your wallpaper under it). KDE's clock stays where
    KDE puts it, centred in the top third, so nothing is drawn there."""
    dx, dy = v["shift"]
    body = "".join([_identity(v, 64, 60), _stamp(v), _since(v, 64, 300), _counts(v, 1420, 330),
                    _table(v, 236, 556, 1.06), _instruments(v, 1380, 660 - 100 * max(0, len(v["accounts"]) - 2), 476)])
    return (f'<svg xmlns="http://www.w3.org/2000/svg" version="1.2" baseProfile="tiny" width="{W}" height="{H}" '
            f'viewBox="0 0 {W} {H}"><g transform="translate({dx} {dy})">{body}</g></svg>')


# ── writing it ────────────────────────────────────────────────────────────────────────────────

def write_frame(text: str, path: Path | None = None) -> Path:
    """Write beside it, then rename over it: the plugin never reads half a frame."""
    path = path or frame_path()
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return path


def preview(state: dict, cfg: dict | None = None) -> str:
    """The picture as it would be now (the preview in Settings' Lock screen row, and the screen saver's own thumbnail in
    System Settings on a Mac): locked, or left, an hour ago."""
    now = time.time()
    return svg(view(state, cfg, since=now - 3600, now=now, since_word="left" if plat.DARWIN else "locked"))


class LockProbe:
    """Is the graphical session locked? logind's LockedHint, with the session found once (and again when it goes away),
    so a check is one `loginctl show-session` (~8 ms of CPU; two calls, as opq.screen_locked() makes, cost twice that).
    None when there is no graphical session or no logind (macOS)."""

    def __init__(self):
        self.sid: str | None = None

    def __call__(self) -> bool | None:
        if plat.DARWIN:
            return None
        if not self.sid:
            self.sid = plat._run(["loginctl", "show-user", os.environ.get("USER") or Path.home().name, "-p", "Display", "--value"]).strip()
            if not re.fullmatch(r"[A-Za-z0-9_-]+", self.sid or ""):
                self.sid = None
                return None
        out = plat._run(["loginctl", "show-session", self.sid, "-p", "LockedHint", "--value"]).strip()
        if out in ("yes", "no"):
            return out == "yes"
        self.sid = None  # the session ended (a new login): find it again next time
        return None


class Writer(threading.Thread):
    """While the screen is locked, a frame now and then every DRAW_EVERY seconds; unlocked, nothing; LOCK_VIEW=off, not
    even the lock check. step() is one check (the tests drive it with a stand-in clock and lock)."""

    def __init__(self, state_fn, locked_fn=None, cfg_fn=None, path: Path | None = None, clock=time.time):
        super().__init__(name="lock-screen", daemon=True)
        self.state_fn, self.cfg_fn, self.clock = state_fn, cfg_fn or opq.config, clock
        self.locked_fn = locked_fn or LockProbe()
        self.path = path or frame_path()
        self.since: float | None = None
        self.last_draw: float | None = None
        self.last_error = ""
        self.stop_event = threading.Event()

    def _since_file(self) -> Path:
        return self.path.with_name("locked-since")

    def step(self) -> str:
        cfg = self.cfg_fn()
        if norm(cfg.get("LOCK_VIEW"), VIEWS) == "off":
            self.since = self.last_draw = None
            for p in (self.path, self._since_file()):
                p.unlink(missing_ok=True)
            return "off"
        now = self.clock()
        if not self.locked_fn():
            if self.since is not None:
                self._since_file().unlink(missing_ok=True)
            self.since = self.last_draw = None
            return "unlocked"
        if self.since is None:  # first sight of the lock; a dashboard restarted mid-lock keeps the earlier time
            try:
                self.since = float(self._since_file().read_text())
            except (OSError, ValueError):
                self.since = now
                try:
                    write_frame(str(now), self._since_file())
                except OSError:
                    pass
        if self.last_draw is not None and now - self.last_draw < DRAW_EVERY - 1:
            return "waiting"
        try:
            text = svg(view(self.state_fn(), cfg, since=self.since, now=now))
            write_frame(text, self.path)
        except Exception as e:  # a bad read keeps the last frame (it goes stale and the plugin falls back), never the thread
            if str(e) != self.last_error:
                print(f"lock screen: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
            self.last_error = str(e)
            return "error"
        self.last_draw, self.last_error = now, ""
        return "drawn"

    def run(self):
        while not self.stop_event.is_set():
            try:
                self.step()
            except Exception as e:  # never take the dashboard down
                print(f"lock screen: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
            self.stop_event.wait(CHECK_EVERY)


# ── macOS: the screen saver (#63) ─────────────────────────────────────────────────────────────

SAVER_ID = "local.varys.saver"                    # CFBundleIdentifier: setup replaces or removes only this
SAVER_NAME = "Varys.saver"
SAVER_CLASS = "GodfatherSaverView"                    # NSPrincipalClass (GodfatherSaver.m)
SAVER_SRC = Path(__file__).resolve().parent / "lockscreen" / "macos"
AWAY_AFTER = 10      # seconds without keyboard or mouse before the screen saver gets the picture (or the lock flag)
PROBE_FOR = 2        # screens asking within this many seconds share one look at ioreg
SAVE_EVERY = 10      # seconds between writes of when the screen saver last asked (saver.json)
SAVER_PICK = "System Settings → Wallpaper → Screen Saver… → Other → Varys"
SAVER_LOCK = "System Settings → Lock Screen → Require password after screen saver begins: Immediately"
SAVER_CHECK = "open -a ScreenSaverEngine"
SAVER_UNDO = "pick another screen saver; LOCKSCREEN=off removes Varys.saver"
# a universal bundle (Apple silicon and Intel), ARC, against the two frameworks it uses; macOS 11 is arm64's first
CLANG = ["clang", "-bundle", "-fobjc-arc", "-O2", "-Wall", "-arch", "arm64", "-arch", "x86_64", "-mmacosx-version-min=11.0",
         "-framework", "ScreenSaver", "-framework", "WebKit", "-framework", "Cocoa"]
CODESIGN = ["codesign", "--force", "--sign", "-", "--timestamp=none"]  # ad hoc: for this Mac only, no developer account
_clt_seen: tuple[float, bool] | None = None


def saver_dir() -> Path:
    return Path.home() / "Library/Screen Savers" / SAVER_NAME


def saver_url(port) -> str:
    """The page the screen saver loads. 127.0.0.1, not localhost: the dashboard listens there, and App Transport
    Security leaves plain http to an IP address alone (to confirm on a Mac: the checklist's first item)."""
    return f"http://127.0.0.1:{int(port)}/lock/saver.html"


def saver_file() -> Path:
    """When the screen saver last asked and what it was shown (times only): beside the KDE frame's place."""
    return frame_path().with_name("saver.json")


def saver_seen(path: Path | None = None) -> dict:
    try:
        d = json.loads((path or saver_file()).read_text())
    except (OSError, ValueError):
        return {}
    return {k: float(d[k]) for k in ("asked", "shown_from", "shown_to") if isinstance(d.get(k), (int, float))}


def saver_ours(p: Path | None = None) -> bool:
    try:
        return plistlib.loads(((p or saver_dir()) / "Contents/Info.plist").read_bytes()).get("CFBundleIdentifier") == SAVER_ID
    except Exception:  # missing, unreadable, not a plist: not ours
        return False


def command_line_tools() -> bool:
    """Apple's Command Line Tools (or Xcode): xcode-select -p answers and clang is there. Without them /usr/bin/clang
    is only a stub that offers to install them. Looked up once per 5 minutes (the dashboard's state asks often)."""
    global _clt_seen
    if _clt_seen and time.time() - _clt_seen[0] < 300:
        return _clt_seen[1]
    ok = bool(shutil.which("clang") and shutil.which("xcode-select"))
    if ok:
        try:
            ok = subprocess.run(["xcode-select", "-p"], capture_output=True, timeout=20).returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            ok = False
    _clt_seen = (time.time(), ok)
    return ok


def saver_page() -> str:
    """lockscreen/macos/saver.html: the backdrop, a clock, and the picture the dashboard draws while you're away."""
    return (SAVER_SRC / "saver.html").read_text()


def offline_page() -> str:
    """The same page, marked offline, inside the bundle: the screen saver shows it when the dashboard doesn't answer
    (backdrop, clock, one dim line), and it reloads the dashboard's page as soon as that answers again."""
    page = saver_page()
    out = page.replace('<html lang="en">', '<html lang="en" data-offline>', 1)
    if out == page:
        raise ValueError("saver.html has no <html lang=\"en\"> to mark offline")
    return out


def saver_info(port, version: str) -> str:
    """Info.plist from lockscreen/macos/Info.plist: the page's address and this package's version filled in."""
    from xml.sax.saxutils import escape as xesc
    text = (SAVER_SRC / "Info.plist").read_text().replace("@@URL@@", xesc(saver_url(port))).replace("@@VERSION@@", xesc(version))
    info = plistlib.loads(text.encode())  # a broken template fails here, not on the Mac
    if info.get("CFBundleIdentifier") != SAVER_ID or info.get("NSPrincipalClass") != SAVER_CLASS:
        raise ValueError("lockscreen/macos/Info.plist: wrong bundle id or principal class")
    return text


def build_saver(port, version: str) -> tuple[bool, str]:
    """Build Varys.saver beside where it goes (clang, then an ad-hoc signature), then put it in place, over one of
    ours only. A failed build leaves the installed one as it was. (ok, what happened or what went wrong)."""
    dest = saver_dir()
    if dest.exists() and not saver_ours(dest):
        return False, f"{dest} exists and isn't one setup made: left alone"
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=".godfather-saver.", dir=dest.parent))
    try:
        b = tmp / SAVER_NAME
        (b / "Contents/MacOS").mkdir(parents=True)
        (b / "Contents/Resources").mkdir()
        (b / "Contents/Info.plist").write_text(saver_info(port, version))
        (b / "Contents/Resources/offline.html").write_text(offline_page())
        for what, cmd in (("build", CLANG + ["-o", str(b / "Contents/MacOS/Varys"), str(SAVER_SRC / "GodfatherSaver.m")]),
                          ("sign", CODESIGN + [str(b)])):
            try:
                r = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
            except (OSError, subprocess.TimeoutExpired) as e:
                return False, f"couldn't {what} the screen saver: {e}"
            if r.returncode:
                return False, f"couldn't {what} the screen saver: {(r.stderr or r.stdout).strip()[-300:]}"
        old = tmp / "old"
        if dest.exists():
            dest.rename(old)
        try:
            b.rename(dest)
        except OSError:
            if old.exists():
                old.rename(dest)  # the one installed before stays
            raise
        return True, f"{dest}"
    except (OSError, ValueError) as e:
        return False, f"couldn't build the screen saver: {e}"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def remove_saver() -> bool:
    """Remove Varys.saver if it is ours; True when it was removed."""
    if not saver_ours():
        return False
    shutil.rmtree(saver_dir(), ignore_errors=True)
    return not saver_dir().exists()


def saver_status(cfg: dict) -> dict:
    """status() on a Mac: the screen saver installed or not, and when it last asked and showed the picture."""
    installed = saver_ours()
    ok, why = (True, "") if installed else support()
    seen = saver_seen()
    to = seen.get("shown_to")
    return {"platform": "darwin", "view": norm(cfg.get("LOCK_VIEW"), VIEWS), "titles": norm(cfg.get("LOCK_TITLES"), TITLES),
            "supported": ok, "why": why, "installed": installed, "in_use": bool(installed and to),
            "frame_age": None if to is None else round(time.time() - to), "stale_after": STALE_AFTER,
            "asked": seen.get("asked"), "shown_from": seen.get("shown_from"), "shown_to": to,
            "switch": SAVER_PICK, "lock_step": SAVER_LOCK, "check": SAVER_CHECK, "undo": SAVER_UNDO, "backup": ""}


class Saver:
    """The dashboard's answer to the screen saver's page (GET /lock/frame.svg): (code, SVG or "", why).

    While you're away (ioreg's lock flag, or no keyboard or mouse for AWAY_AFTER s), #52's picture, drawn at most once
    per DRAW_EVERY however many screens ask, "since you left" = now − idle time. At the desk, or LOCK_VIEW=off: 204 and
    nothing drawn. A failed read serves the last drawing while it is under STALE_AFTER old. Notes when it was asked
    (saver.json, times only) for the status line. The tests drive it with a stand-in clock, idle time and lock."""

    def __init__(self, state_fn, idle_fn=None, locked_fn=None, cfg_fn=None, clock=time.time, path: Path | None = None):
        self.state_fn, self.cfg_fn, self.clock = state_fn, cfg_fn or opq.config, clock
        self.idle_fn = idle_fn or plat.idle_seconds
        self.locked_fn = locked_fn or plat.console_locked
        self.path = path or saver_file()
        self.cache: tuple[float, str] | None = None   # (drawn at, the SVG)
        self.since: float | None = None               # when you left, for this stretch away
        self.showing = False
        self.seen = saver_seen(self.path)
        self._probe: tuple[float, bool, float | None] | None = None
        self._saved = 0.0
        self.last_error = ""
        self.lock = threading.Lock()

    def _away(self, now: float) -> tuple[bool, float | None]:
        if self._probe and now - self._probe[0] < PROBE_FOR:
            return self._probe[1], self._probe[2]
        idle = self.idle_fn()
        away = bool(self.locked_fn()) or (idle is not None and idle >= AWAY_AFTER)
        self._probe = (now, away, idle)
        return away, idle

    def _note(self, now: float, shown: bool | None = None):
        """shown: True (the picture went out), False (at the desk or off: the stretch ended), None (neither)."""
        new = shown is True and not self.showing
        if shown is not None:
            self.showing = shown
        self.seen["asked"] = now
        if shown:
            if new or "shown_from" not in self.seen:
                self.seen["shown_from"] = now
            self.seen["shown_to"] = now
        if new or now - self._saved >= SAVE_EVERY:
            try:
                write_frame(json.dumps(self.seen), self.path)
                self._saved = now
            except OSError:
                pass

    def frame(self) -> tuple[int, str, str]:
        cfg = self.cfg_fn()
        now = self.clock()
        with self.lock:
            if norm(cfg.get("LOCK_VIEW"), VIEWS) == "off":
                self.cache = self.since = None
                self._note(now, False)
                return 204, "", "off"
            away, idle = self._away(now)
            if not away:
                self.cache = self.since = None
                self._note(now, False)
                return 204, "", "here"
            left = now - idle if idle is not None else now
            self.since = left if self.since is None else min(self.since, left)
            if self.cache and now - self.cache[0] < DRAW_EVERY - 1:
                self._note(now, True)
                return 200, self.cache[1], "cached"
            try:
                text = svg(view(self.state_fn(), cfg, since=self.since, now=now, since_word="left"))
            except Exception as e:  # a bad read: the last drawing while it's fresh, else nothing; never the dashboard
                if str(e) != self.last_error:
                    print(f"screen saver: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
                self.last_error = str(e)
                if self.cache and now - self.cache[0] < STALE_AFTER:
                    self._note(now, True)
                    return 200, self.cache[1], "cached"
                self._note(now)
                return 204, "", "error"
            self.cache, self.last_error = (now, text), ""
            self._note(now, True)
            return 200, text, "drawn"
