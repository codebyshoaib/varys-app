#!/usr/bin/env python3
"""#136: the scene opens first. Every way in (the app's /?open=1, localhost:8775, `varys open`) lands on the scene,
3D or 2D, as VIEW says (auto | 3d | 2d); /3d and /2d force one; /text is the text view, and / serves it only while the
TEXT_VIEW switch is on. The two settings are plain Settings rows (checked, an audit line each), the Text view row
carries its notice and asks before it turns on, and the installed app's shortcuts are Stats and Settings.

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
ui = SourceFileLoader("gfui", str(HERE / "godfather-ui")).load_module()

# ── which page a path serves (godfather-ui's page_for) ──
P3, PT = ui.PAGE_3D.name, ui.PAGE.name
check("/ with nothing set: the scene, Auto", ui.page_for("/", {}), (P3, "auto"))
check("/index.html: the same", ui.page_for("/index.html", {}), (P3, "auto"))
check("/ with VIEW=2d: the scene, 2D", ui.page_for("/", {"VIEW": "2d"}), (P3, "2d"))
check("/ with VIEW=3d: the scene, 3D", ui.page_for("/", {"VIEW": "3d"}), (P3, "3d"))
check("/ with a VIEW it doesn't know: Auto", ui.page_for("/", {"VIEW": "4d"}), (P3, "auto"))
check("/ with TEXT_VIEW=on: the text view", ui.page_for("/", {"TEXT_VIEW": "on", "VIEW": "2d"}), (PT, "text"))
check("/3d forces 3D whatever VIEW says", ui.page_for("/3d", {"VIEW": "2d"}), (P3, "3d"))
check("/2d forces 2D", ui.page_for("/2d", {"VIEW": "3d"}), (P3, "2d"))
check("/3d stays the scene with the text view on", ui.page_for("/3d", {"TEXT_VIEW": "on"}), (P3, "3d"))
check("/text is always the text view", ui.page_for("/text", {}), (PT, "text"))
check("/text with the switch off too", ui.page_for("/text", {"TEXT_VIEW": "off"}), (PT, "text"))
check("an unknown path is no page", ui.page_for("/4d", {}), None)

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
srv = subprocess.Popen([sys.executable, str(HERE / "godfather-ui")], env=ENV, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
try:
    base = f"http://localhost:{PORT}"
    for _ in range(80):
        try:
            urllib.request.urlopen(base + "/api/health", timeout=2)
            break
        except OSError:
            time.sleep(0.25)

    def get(path):
        with urllib.request.urlopen(base + path, timeout=10) as resp:
            return resp.status, resp.read().decode()

    def view_of(html):
        import re
        m = re.search(r'<meta name="gf-view" content="([^"]*)"', html)
        return m.group(1) if m else ("text" if 'id="text-strip"' in html else None)

    check("/ serves the scene, Auto", view_of(get("/")[1]), "auto")
    check("/?open=1 (the app) serves the scene", view_of(get("/?open=1")[1]), "auto")
    check("/3d serves 3D", view_of(get("/3d")[1]), "3d")
    check("/2d serves 2D", view_of(get("/2d")[1]), "2d")
    check("/2d?motion=still keeps its query", view_of(get("/2d?motion=still")[1]), "2d")
    check("/text serves the text view", view_of(get("/text")[1]), "text")
    check("the text view has no link to the 3D view", 'href="/3d"' in get("/text")[1], False)
    check("the scene has no Classic button", 'id="classic"' in get("/")[1], False)
    q("settings", "VIEW=2d")
    check("VIEW=2d: / serves 2D", view_of(get("/")[1]), "2d")
    q("settings", "TEXT_VIEW=on")
    check("TEXT_VIEW=on: / serves the text view", view_of(get("/")[1]), "text")
    check("…and /3d still the scene", view_of(get("/3d")[1]), "3d")
    st = json.loads(get("/api/state")[1])
    check("the state says what the view settings are", st.get("view"), {"pick": "2d", "text": "on", "keys": "vim", "links": "default"})
    q("settings", "TEXT_VIEW=off", "VIEW=auto")
    check("switched back: the scene again", view_of(get("/")[1]), "auto")
    import re as _re
    for page_path in ("/3d", "/2d", "/text"):  # #359: both desk pages load the key layer, served with the setting; the phone's page does not
        html = get(page_path)[1]
        check(f"{page_path} loads /keys.js and carries KEYS", ('src="/keys.js"' in html, _re.search(r'name="gf-keys" content="([^"]*)"', html).group(1)), (True, "vim"))
    check("/m does not load the key layer", 'keys.js' in get("/m")[1], False)
    q("settings", "KEYS=off")
    check("KEYS=off: the pages are served with it", _re.search(r'name="gf-keys" content="([^"]*)"', get("/3d")[1]).group(1), "off")
    check("…and the state says so", json.loads(get("/api/state")[1])["view"]["keys"], "off")
    q("settings", "KEYS=vim")
    code, body = get("/keys.js")
    check("/keys.js is served, with the key table", (code, "GF.keys = {" in body, "TABLE" in body), (200, True, True))
    for js in ("/scene3d.js", "/scene2d.js", "/scene.js"):  # #215: the layout, shared with the phone
        code, body = get(js)
        check(f"{js} is served", (code, "SCENE" in body), (200, True))
    man = json.loads(get("/manifest.webmanifest")[1])
    check("the app opens /?open=1 (the scene now)", man["start_url"], "/?open=1")
    check("the app's shortcuts are Stats and Settings", [(s["name"], s["url"]) for s in man["shortcuts"]],
          [("Stats", "/#stats"), ("Settings", "/#settings")])
finally:
    srv.terminate()
    srv.wait(timeout=10)

print("all ok" if not fails else f"{fails} failed")
sys.exit(1 if fails else 0)
