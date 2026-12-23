#!/usr/bin/env python3
"""varys-eyf.6: every way in (the app's /?open=1, localhost:8775, `varys open`, the old /3d, /2d, /text, /v and /m)
lands on the interface at /. VIEW and TEXT_VIEW stay plain Settings rows (checked, an audit line each), read by nothing
that serves a page now; the installed app's shortcuts are Call and Chat (#35: Tasks is part of the Docket).

Against a throwaway queue and a real dashboard on a port of its own. Run: tests/run-unit.sh view"""
from __future__ import annotations
import os as _o, pwd as _pw, sys as _s  # #430 home guard: tests write fake logins under HOME, so never a real one
_h, _sb = _o.path.realpath(_o.environ.get("HOME") or "/nonexistent"), _o.path.realpath(_o.environ.get("SANDBOX") or "/nonexistent")
if not _o.environ.get("SANDBOX") or not (_h + "/").startswith(_sb + "/") or _h == _o.path.realpath(_pw.getpwuid(_o.getuid()).pw_dir):
    raise SystemExit("REFUSING to run %s: it writes fake logins under HOME (%s). Run it in a sandbox: tests/sandbox.sh python3 %s (or tests/run-unit.sh <name>)" % (_s.argv[0], _h, _s.argv[0]))

import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from importlib.machinery import SourceFileLoader
from pathlib import Path

TMP = Path(tempfile.mkdtemp())
(TMP / "main").mkdir()
with socket.socket() as s:
    s.bind(("127.0.0.1", 0))
    PORT = s.getsockname()[1]
(TMP / "config").write_text(f"ACCOUNTS=main={TMP}/main\nGODFATHER_ACCOUNT=main\nUI_PORT={PORT}\nPRESET=engineer\n")
ENV = {**os.environ, "OPQ_DB": f"{TMP}/q.db", "OPQ_STATE": f"{TMP}/state", "OPQ_CONFIG": f"{TMP}/config", "OPQ_DATA": str(TMP),
       "OPQ_NO_KICK": "1"}
for k in ("OPQ_TASK", "OPQ_ROLE", "OPQ_SESSION", "OPQ_UNATTENDED"):
    ENV.pop(k, None)
os.environ.update({k: v for k, v in ENV.items() if k.startswith("OPQ_")})
for k in ("OPQ_TASK", "OPQ_ROLE"):
    os.environ.pop(k, None)
HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
import opq  # noqa: E402

fails = 0


def check(name, got, want=True):
    global fails
    if got != want:
        fails += 1
        print(f"FAIL {name}: got {got!r}, want {want!r}")
    else:
        print(f"ok   {name}")


def q(*args):
    return subprocess.run([sys.executable, str(HERE / "q"), *args], capture_output=True, text=True, timeout=60, env=ENV)


con = opq.db()
ui = SourceFileLoader("gfui", str(HERE / "varys-ui")).load_module()

# ── the two settings ──
check("VIEW defaults to auto", opq.setting_default("VIEW"), "auto")
check("TEXT_VIEW defaults to off", opq.setting_default("TEXT_VIEW"), "off")
check("VIEW takes auto, 3d, 2d", opq.validate_settings({"VIEW": "2d"}), {})
check("…not anything else", "VIEW" in opq.validate_settings({"VIEW": "4d"}), True)
check("TEXT_VIEW is on or off", opq.validate_settings({"TEXT_VIEW": "on"}), {})
check("…not maybe", "TEXT_VIEW" in opq.validate_settings({"TEXT_VIEW": "maybe"}), True)
V = opq.settings_view()
app = next(g for g in V["groups"] if g["id"] == "appearance")
rows = {r["id"]: r for r in app["rows"]}
check("Appearance has a View row", "view" in rows)
check("…with Auto, 3D and 2D", [c[0] for c in rows["view"]["fields"][0]["choices"]], ["auto", "3d", "2d"])
check("…at Auto", rows["view"]["fields"][0]["value"], "auto")
check("Appearance has a Text view row", "text_view" in rows)
tv = rows["text_view"]
check("…a switch, off", (tv["fields"][0]["kind"], tv["fields"][0]["value"]), ("toggle", "off"))
check("…with its notice, always shown", "severely under development" in tv.get("warn", "").lower())
check("…tagged under development", tv.get("tag"), "under development")
check("…it asks before it turns on", bool(tv["fields"][0].get("ask")), True)
check("…and saves at once (no save bar)", tv["fields"][0].get("now"), True)
check("View comes before Text view, both after Theme",
      [r["id"] for r in app["rows"]].index("theme") < [r["id"] for r in app["rows"]].index("view") < [r["id"] for r in app["rows"]].index("text_view"))
lines = opq.set_settings(con, {"VIEW": "2d"}, who="operator")
check("saving VIEW writes it", opq.config().get("VIEW"), "2d")
check("…with one audit line", lines, ["Appearance · View auto → 2d"])
r = q("settings", "TEXT_VIEW=on")
check("q settings TEXT_VIEW=on works", (r.returncode, opq.config().get("TEXT_VIEW")), (0, "on"))
opq.set_settings(con, {"VIEW": "auto", "TEXT_VIEW": "off"}, who="operator")

# ── #359: the keyboard layer's setting ──
check("KEYS defaults to vim", opq.setting_default("KEYS"), "vim")
check("KEYS takes vim or off", opq.validate_settings({"KEYS": "off"}), {})
check("…not anything else", "KEYS" in opq.validate_settings({"KEYS": "emacs"}), True)
check("Appearance has a Keyboard row, a choice at vim", ("keys" in rows, rows["keys"]["fields"][0]["value"], [c[0] for c in rows["keys"]["fields"][0]["choices"]]),
      (True, "vim", ["vim", "off"]))
check("…saved at once (no save bar)", rows["keys"]["fields"][0].get("now"), True)
check("keys_mode reads it, anything odd is vim", [ui.keys_mode(c) for c in ({}, {"KEYS": "off"}, {"KEYS": " OFF "}, {"KEYS": "x"})], ["vim", "off", "off", "vim"])
lines = opq.set_settings(con, {"KEYS": "off"}, who="operator")
check("saving KEYS writes it, one audit line", (opq.config().get("KEYS"), len(lines)), ("off", 1))
opq.set_settings(con, {"KEYS": "vim"}, who="operator")

# ── the real dashboard ──
srv = subprocess.Popen([sys.executable, str(HERE / "varys-ui")], env=ENV, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
try:
    base = f"http://localhost:{PORT}"
    for _ in range(80):
        try:
            urllib.request.urlopen(base + "/api/health", timeout=2)
            break
        except OSError:
            time.sleep(0.25)

    def get(path):
        try:
            with urllib.request.urlopen(base + path, timeout=10) as resp:
                return resp.status, resp.read().decode()
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode()

    def view_of(html):
        import re
        m = re.search(r'<meta name="gf-view" content="([^"]*)"', html)
        return m.group(1) if m else ("text" if 'id="text-strip"' in html else None)

    # varys-eyf.6: the interface at / retired the scene and the text view. Every old way in lands on it, whatever
    # VIEW and TEXT_VIEW say (they stay settings, read by nothing that serves a page now).
    new_ui = lambda html: "window.VARYS = { token:" in html and "/v/app.js" in html  # noqa: E731
    for path in ("/", "/index.html", "/?open=1", "/3d", "/2d", "/2d?motion=still", "/text", "/v", "/m", "/m?app"):
        check(f"{path} opens the interface", new_ui(get(path)[1]), True)
    with urllib.request.urlopen(base + "/text?open=1", timeout=10) as resp:
        check("an old address keeps ?open=1 on its way to /", resp.url.endswith("/?open=1"), True)
    q("settings", "VIEW=2d", "TEXT_VIEW=on")
    check("VIEW and TEXT_VIEW no longer change /", new_ui(get("/")[1]), True)
    st = json.loads(get("/api/state")[1])
    check("the state still says what the view settings are", st.get("view"), {"pick": "2d", "text": "on", "keys": "vim", "links": "default", "canvas": 8776})
    q("settings", "TEXT_VIEW=off", "VIEW=auto")
    q("settings", "KEYS=off")
    check("…and the state says so", json.loads(get("/api/state")[1])["view"]["keys"], "off")
    q("settings", "KEYS=vim")
    for gone in ("/keys.js", "/scene3d.js", "/scene2d.js", "/scene.js", "/common.js", "/m.js", "/call.js", "/stats.js", "/m/manifest.webmanifest"):
        check(f"{gone} is gone with the old pages", get(gone)[0], 404)
    code, body = get("/v/call.js")
    check("the call mode is served with the interface (/v/call.js)", (code, "window.GFCall" in body), (200, True))
    man = json.loads(get("/manifest.webmanifest")[1])
    check("the app opens /?open=1", man["start_url"], "/?open=1")
    check("the app's shortcuts are Call and Chat", [(s["name"], s["url"]) for s in man["shortcuts"]],
          [("Call", "/#/call"), ("Chat", "/#/chat")])
finally:
    srv.terminate()
    srv.wait(timeout=10)

print("all ok" if not fails else f"{fails} failed")
sys.exit(1 if fails else 0)
