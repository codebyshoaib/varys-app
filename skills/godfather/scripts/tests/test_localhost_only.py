#!/usr/bin/env python3
"""#133: the dashboard is this computer's only. godfather-ui listens on 127.0.0.1 and answers a page or an API call only
when the browser asked for localhost or 127.0.0.1; any other Host (a tailnet name, a LAN name, a rebinding page) gets
421 on a GET and 403 on a POST, even with the right token. Against a throwaway config.
Run: tests/sandbox.sh python3 tests/test_localhost_only.py (tests/run-unit.sh runs it in a sandbox)."""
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
from pathlib import Path

T = Path(tempfile.mkdtemp())
os.environ.update(OPQ_DB=f"{T}/q.db", OPQ_STATE=f"{T}/state", OPQ_CONFIG=f"{T}/config", OPQ_DATA=str(T), OPQ_NO_KICK="1")
for k in ("OPQ_ROLE", "OPQ_TASK", "OPQ_SESSION", "OPQ_UNATTENDED"):
    os.environ.pop(k, None)
s = socket.socket()
s.bind(("127.0.0.1", 0))
port = s.getsockname()[1]
s.close()
Path(f"{T}/config").write_text(f"ACCOUNTS=main={T}/main\nUI_PORT={port}\n")
(T / "godfather").mkdir()
HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
import opq  # noqa: E402

fails = 0


def check(name, ok, detail=None):
    global fails
    if ok:
        print(f"ok   {name}")
    else:
        fails += 1
        print(f"FAIL {name}: {detail!r}")


def call(path, host, body=None):
    hdr = {"Host": host}
    if body is not None:
        hdr.update({"Content-Type": "application/json", "X-Varys-Token": opq.UI_TOKEN_FILE.read_text().strip()})
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=json.dumps(body).encode() if body is not None else None,
                                 headers=hdr, method="POST" if body is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status
    except urllib.error.HTTPError as e:
        return e.code


srv = subprocess.Popen([sys.executable, str(HERE / "godfather-ui")], env=os.environ.copy(), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
try:
    code = None
    for _ in range(60):
        try:
            code = call("/api/health", f"localhost:{port}")
            break
        except (urllib.error.URLError, ConnectionError):
            time.sleep(0.25)
    check("localhost: the health check answers", code == 200, code)
    check("localhost: the page opens", call("/", f"localhost:{port}") == 200)
    check("127.0.0.1: the page opens", call("/", f"127.0.0.1:{port}") == 200)
    for host in ("my-pc.tail1234.ts.net", "my-pc.local", "192.168.1.20", "evil.example.com"):
        check(f"{host}: a page is refused (421)", call("/", host) == 421)
        check(f"{host}: the API is refused (421)", call("/api/state", host) == 421)
        check(f"{host}: a POST is refused even with the token (403)", call("/api/settings", host, {"change": {"LOAD_LAUNCH": "3"}}) == 403)
    check("… and nothing was changed through them", opq.config().get("LOAD_LAUNCH") != "3", opq.config().get("LOAD_LAUNCH"))
finally:
    srv.terminate()
    srv.wait(5)

print(f"{fails} failure(s)" if fails else "localhost only ok")
sys.exit(1 if fails else 0)
