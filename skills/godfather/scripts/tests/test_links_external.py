#!/usr/bin/env python3
"""#462: in the desk app window, outside links open in the system's default browser (the window is a Chromium --app window,
which is often not the browser the operator uses). POST /api/open-external {url} hands one http(s) address to xdg-open / open;
this computer's own browser only (a phone through the link is refused), a CSRF token, an Origin that is ours, http(s) only (no
file:, javascript:, data:), never the dashboard's own address, and not while LINKS_EXTERNAL=window. The setting is a Settings
row; the pages carry it (<meta gf-links>) and the state brings a change; the phone's page does not carry it.

A fake xdg-open and open on the PATH record what they are given: nothing real is opened. Against a throwaway queue and a real
dashboard on a port of its own. Run: tests/run-unit.sh links_external"""
from __future__ import annotations
import os as _o, pwd as _pw, sys as _s  # #430 home guard: tests write fake logins under HOME, so never a real one
_h, _sb = _o.path.realpath(_o.environ.get("HOME") or "/nonexistent"), _o.path.realpath(_o.environ.get("SANDBOX") or "/nonexistent")
if not _o.environ.get("SANDBOX") or not (_h + "/").startswith(_sb + "/") or _h == _o.path.realpath(_pw.getpwuid(_o.getuid()).pw_dir):
    raise SystemExit("REFUSING to run %s: it writes fake logins under HOME (%s). Run it in a sandbox: tests/sandbox.sh python3 %s (or tests/run-unit.sh <name>)" % (_s.argv[0], _h, _s.argv[0]))

import json
import os
import re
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
BIN = TMP / "bin"
BIN.mkdir()
LOG = TMP / "opened.log"
for name in ("xdg-open", "open"):  # the opener on Linux / macOS: record the argument, open nothing
    (BIN / name).write_text(f'#!/bin/sh\nprintf "%s\\n" "$*" >> {LOG}\n')
    (BIN / name).chmod(0o755)
with socket.socket() as s:
    s.bind(("127.0.0.1", 0))
    PORT = s.getsockname()[1]
(TMP / "config").write_text(f"ACCOUNTS=main={TMP}/main\nGODFATHER_ACCOUNT=main\nUI_PORT={PORT}\nPRESET=engineer\n")
ENV = {**os.environ, "OPQ_DB": f"{TMP}/q.db", "OPQ_STATE": f"{TMP}/state", "OPQ_CONFIG": f"{TMP}/config", "OPQ_DATA": str(TMP),
       "OPQ_NO_KICK": "1", "PATH": f"{BIN}:{os.environ['PATH']}"}
for k in ("OPQ_TASK", "OPQ_ROLE", "OPQ_SESSION", "OPQ_UNATTENDED"):
    ENV.pop(k, None)
os.environ.update({k: v for k, v in ENV.items() if k.startswith("OPQ_")})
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


con = opq.db()
ui = SourceFileLoader("gfui", str(HERE / "godfather-ui")).load_module()

# ── the address filter ──
ok = ["https://claude.ai/artifact/abc", "http://github.com/o/r/pull/1?x=1#y", "https://app.slack.com/client/T1/C2",
      "http://localhost:3000/app", "http://127.0.0.1:9999/"]  # another port on this computer is an outside address
for u in ok:
    check(f"external_url lets {u} through", ui.external_url(u, PORT), u)
bad = ["file:///etc/passwd", "javascript:alert(1)", "data:text/html,<b>x</b>", "ftp://example.com/x", "vbscript:x", "mailto:a@b.c",
       "//example.com/x", "/pages/3/x/index.html", "#task-3", "example.com", "", "https://", "http:///x", " https://example.com",
       "https://example.com/a b", "https://example.com/\nx", "https://exa mple.com", "-https://example.com", "--help",
       "https://example.com/" + "a" * 2100, None, 5, ["https://example.com"],
       f"http://localhost:{PORT}/", f"http://127.0.0.1:{PORT}/pages/3/x/index.html", "http://localhost/", f"http://[::1]:{PORT}/"]
for u in bad:
    check(f"external_url refuses {str(u)[:40]!r}", ui.external_url(u, PORT), "")

# ── the setting ──
check("LINKS_EXTERNAL defaults to default", opq.setting_default("LINKS_EXTERNAL"), "default")
check("takes default or window", opq.validate_settings({"LINKS_EXTERNAL": "window"}), {})
check("…not anything else", "LINKS_EXTERNAL" in opq.validate_settings({"LINKS_EXTERNAL": "tab"}), True)
check("links_mode reads it, anything odd is default",
      [ui.links_mode(c) for c in ({}, {"LINKS_EXTERNAL": "window"}, {"LINKS_EXTERNAL": " Window "}, {"LINKS_EXTERNAL": "x"})],
      ["default", "window", "window", "default"])
V = opq.settings_view()
app = next(g for g in V["groups"] if g["id"] == "appearance")
rows = {r["id"]: r for r in app["rows"]}
check("Appearance has an Outside links row", "links" in rows)
f = rows["links"]["fields"][0]
check("…a choice at the default browser, saved at once", ([c[0] for c in f["choices"]], f["value"], f.get("now")), (["default", "window"], "default", True))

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
    TOKEN = opq.UI_TOKEN_FILE.read_text().strip()

    def get(path, host=None):
        req = urllib.request.Request(base + path, headers={"Host": host} if host else {})
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, resp.read().decode()

    def post(body, token=TOKEN, origin=None, host=None, raw=None):
        hdr = {"Content-Type": "application/json"}
        if token is not None:
            hdr["X-Varys-Token"] = token
        if origin:
            hdr["Origin"] = origin
        if host:
            hdr["Host"] = host
        req = urllib.request.Request(base + "/api/open-external", data=raw if raw is not None else json.dumps(body).encode(),
                                     headers=hdr, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                return resp.status, json.loads(resp.read().decode() or "{}")
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read().decode() or "{}")

    def opened():
        time.sleep(0.4)  # the opener is started and not waited for
        return LOG.read_text().split() if LOG.exists() else []

    # the page carries the setting; the state brings a change
    meta = lambda html: (re.search(r'<meta name="gf-links" content="([^"]*)"', html) or [None, None])[1]  # noqa: E731
    check("the scene carries gf-links=default", meta(get("/")[1]), "default")
    check("the 2D/3D routes carry it too", (meta(get("/3d")[1]), meta(get("/2d")[1])), ("default", "default"))
    check("the text view carries it", meta(get("/text")[1]), "default")
    check("the state says it", json.loads(get("/api/state")[1])["view"]["links"], "default")
    check("the phone's page has no gf-links (its links stay as they are)", "gf-links" in get("/m")[1], False)

    # a good address goes to the opener
    code, j = post({"url": "https://claude.ai/artifact/abc"})
    check("a claude.ai link: 200", (code, j.get("ok")), (200, True))
    check("…and the opener got exactly it", opened(), ["https://claude.ai/artifact/abc"])
    LOG.unlink()
    code, j = post({"url": "https://github.com/o/r/pull/1?a=b&c=d"}, origin=f"http://localhost:{PORT}")
    check("a GitHub link, with this dashboard's Origin: 200", (code, j.get("ok")), (200, True))
    check("…the whole address, query and all", opened(), ["https://github.com/o/r/pull/1?a=b&c=d"])
    LOG.unlink()
    code, j = post({"url": "https://app.slack.com/client/T1/C2"}, origin=f"http://127.0.0.1:{PORT}", host=f"127.0.0.1:{PORT}")
    check("through 127.0.0.1: 200", code, 200)
    check("…the opener got it", opened(), ["https://app.slack.com/client/T1/C2"])
    LOG.unlink()

    # everything it must not open
    for u in ("file:///etc/passwd", "javascript:alert(1)", "data:text/html,x", "/pages/1/x/index.html", f"http://localhost:{PORT}/pages/1/x/a.html",
              "", "--help", "https://example.com/a b"):
        code, j = post({"url": u})
        check(f"{u[:36]!r} is refused (400)", code, 400)
    check("a body that is not an object: 400", post(None, raw=b'["https://example.com"]')[0], 400)
    check("a body that is not json: 400", post(None, raw=b"nope")[0], 400)
    check("no url: 400", post({})[0], 400)
    check("none of those reached the opener", opened(), [])

    # who may ask
    check("no token: 403", post({"url": "https://example.com/"}, token=None)[0], 403)
    check("a wrong token: 403", post({"url": "https://example.com/"}, token="nope")[0], 403)
    check("another site's Origin: 403", post({"url": "https://example.com/"}, origin="https://evil.example")[0], 403)
    check("…even one that starts with localhost", post({"url": "https://example.com/"}, origin="http://localhost.evil.example")[0], 403)
    for host in ("my-pc.tail1234.ts.net", "192.168.1.20", "evil.example.com"):
        check(f"Host {host}: refused", post({"url": "https://example.com/"}, host=host)[0] in (403, 421), True)
    check("nothing was opened for any of them", opened(), [])

    # the phone's own link is refused: a remote request can't make this computer open pages
    check("it is a desk-only action", "/api/open-external" in ui.DESK_ONLY_POST)

    # LINKS_EXTERNAL=window: the endpoint says no, the pages say window
    opq.set_settings(con, {"LINKS_EXTERNAL": "window"}, who="operator")
    code, j = post({"url": "https://claude.ai/x"})
    check("with LINKS_EXTERNAL=window the endpoint says 409", code, 409)
    check("…and opened nothing", opened(), [])
    check("…the pages carry window", meta(get("/")[1]), "window")
    check("…the state says window", json.loads(get("/api/state")[1])["view"]["links"], "window")
    opq.set_settings(con, {"LINKS_EXTERNAL": "default"}, who="operator")
    check("back to default: it opens again", post({"url": "https://claude.ai/x"})[0], 200)
    check("…the opener got it", opened(), ["https://claude.ai/x"])
    LOG.unlink()

    # a computer with no opener says so (the page then opens the link itself)
    srv2_env = {**ENV, "PATH": "/nonexistent"}
    with socket.socket() as s2:
        s2.bind(("127.0.0.1", 0))
        port2 = s2.getsockname()[1]
    cfg2 = TMP / "config2"
    cfg2.write_text((TMP / "config").read_text().replace(f"UI_PORT={PORT}", f"UI_PORT={port2}"))
    srv2 = subprocess.Popen([sys.executable, str(HERE / "godfather-ui")], env={**srv2_env, "OPQ_CONFIG": str(cfg2)},
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, executable=sys.executable)
    try:
        for _ in range(80):
            try:
                urllib.request.urlopen(f"http://localhost:{port2}/api/health", timeout=2)
                break
            except OSError:
                time.sleep(0.25)
        req = urllib.request.Request(f"http://localhost:{port2}/api/open-external", data=json.dumps({"url": "https://example.com/"}).encode(),
                                     headers={"Content-Type": "application/json", "X-Varys-Token": TOKEN}, method="POST")
        try:
            urllib.request.urlopen(req, timeout=10)
            code2 = 200
        except urllib.error.HTTPError as e:
            code2 = e.code
        check("no xdg-open / open on this computer: 500, so the page falls back", code2, 500)
    finally:
        srv2.terminate()
        srv2.wait(5)
finally:
    srv.terminate()
    srv.wait(5)

print("FAILED" if fails else "all ok")
sys.exit(1 if fails else 0)
