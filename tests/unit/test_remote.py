#!/usr/bin/env python3
"""#197: the phone link. #133 took the old Tailscale forward out ("not right now"); #197 brings a link back, stricter. The
operator, 20 Nov: on by default wherever Tailscale is logged in, no pairing (the tailnet login is the key), kept up across
reboots, cleanly off without Tailscale. Checked here, against a throwaway dashboard and a stand-in `tailscale` command
(nothing on this computer's own Tailscale is read or changed):

  where it is named   Tailscale only in opq_remote.py (the link), setup (its step and #133's two quiet migrations), the
                      OOM guard's list, the setting's value and comment, the docs and the tests; nowhere else in the code
  off                 the dashboard answers localhost / 127.0.0.1 only: a tailnet name gets 421, a POST 403 (#133 as it was)
  on, the gate        the one tailnet name, from 127.0.0.1 (tailscale serve), as REMOTE_USER: anything else is refused (another
                      name, another login, no login at all as from Funnel)
  the login is the key the owner's login opens the app with no code; the first page a browser opens gives it a cookie of its
                      own (HttpOnly, Secure, SameSite=Strict), named after its tailnet device; the API answers; a POST needs
                      that phone's own token (never the desk's), the same origin and its cookie; desk-only things stay at
                      the desk; a phone may forget itself (only itself); forgetting at the desk ends its cookie, and its next
                      visit is a new phone; no pairing code is made or taken any more
  ensure() (the tick) on by default; the forward started once and written down; put back when it dropped; left alone when
                      443 forwards elsewhere; Tailscale refusing this user, or asking for an admin-console step: the one
                      step named; logged out or not installed: nothing run but a status read; REMOTE=off takes our forward
                      down; a dry run changes nothing; the tick says the address once on the "for you" list
  q remote            status, on, off, devices, forget, pair (says no code is needed)
Run: tests/sandbox.sh python3 tests/unit/test_remote.py (tests/run-unit.sh runs it in a sandbox)."""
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
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
S = ROOT / "skills/godfather/scripts"
fails = 0


def check(name, ok, detail=None):
    global fails
    if ok:
        print(f"ok   {name}")
    else:
        fails += 1
        print(f"FAIL {name}: {detail!r}")


def eq(name, got, want, detail=None):
    check(name, got == want, got if detail is None else (got, detail))


# ── where Tailscale is named ──────────────────────────────────────────────────────────────────
# #263: other computers join over the same private network, so the nodes module (opq_nodes.py) and the words that tell the
# operator how to join one (the Computers panel, q node add / join) name it too.
ALLOWED_FILES = {"skills/godfather/scripts/opq_remote.py", "skills/godfather/scripts/godfather_setup.py",
                 "skills/godfather/scripts/opq_nodes.py"}
ALLOWED_LINES = {
    "skills/godfather/scripts/godfather-common.js": ("Revoke ${n.name}?", "j.hub_url ||", "open Tailscale and sign in as you",
                                                     "on your tailnet, runs the tasks you pin to it"),
    "skills/godfather/scripts/q": ("q node join HUB CODE", 'else "https://<this pc>.<tailnet>.ts.net"', "signed in to your tailnet as you"),
    "skills/godfather/scripts/system-guard.sh": ("|tailscaled|",),  # the OOM guard never kills the operator's own daemon
    # the setting's own value and its comment
    "skills/godfather/scripts/opq.py": ("# The phone link (#197): tailscale (the default): whenever Tailscale here is logged in",
                                        "# https://<this pc>.<tailnet>.ts.net to the dashboard",
                                        "# name and login; empty: what Tailscale reports here",
                                        '"REMOTE": "tailscale",'),
}
SKIP_DIRS = {".git", "node_modules", "__pycache__"}
found = []
for p in sorted(ROOT.rglob("*")):
    rel = p.relative_to(ROOT)
    if not p.is_file() or SKIP_DIRS & set(rel.parts) or p.suffix == ".md" or rel.name.startswith("test_") or "tests" in rel.parts:
        continue
    if str(rel) in ALLOWED_FILES:
        continue
    try:
        text = p.read_text()
    except (UnicodeDecodeError, OSError):
        continue  # images, icons
    for n, line in enumerate(text.splitlines(), 1):
        low = line.lower()
        if ("tailscale" in low or ".ts.net" in low or "tailnet" in low) and not any(a in line for a in ALLOWED_LINES.get(str(rel), ())):
            found.append(f"{rel}:{n}: {line.strip()[:160]}")
for f in found:
    print("FAIL Tailscale named outside the link's module:", f)
check("Tailscale is named only in opq_remote.py, opq_nodes.py, setup, the OOM list, the setting's comment, the join words, docs and tests", not found, len(found))

# ── a throwaway dashboard and a stand-in tailscale ────────────────────────────────────────────
T = Path(tempfile.mkdtemp())
os.environ.update(OPQ_DB=f"{T}/q.db", OPQ_STATE=f"{T}/state", OPQ_CONFIG=f"{T}/config", OPQ_DATA=str(T), OPQ_NO_KICK="1", OPQ_NO_PUSH="1")
for k in ("OPQ_ROLE", "OPQ_TASK", "OPQ_SESSION", "OPQ_UNATTENDED"):
    os.environ.pop(k, None)
fake = T / "bin"
fake.mkdir()
# serve's mode: ok (it starts the forward), denied (this user may not), console (it asks for a step in the admin console)
(T / "ts-mode").write_text("ok")
(fake / "tailscale").write_text(f"""#!/bin/sh
echo "$*" >> {T}/tailscale.log
case "$1 $2" in
  "status --json") cat {T}/ts-status.json ;;
  "serve status") cat {T}/ts-serve.json 2>/dev/null || echo '{{}}' ;;
  "serve --bg")
    case "$(cat {T}/ts-mode)" in
      denied) echo "sending serve config: Access denied: serve config denied" >&2; exit 1 ;;
      console) echo "Serve is not enabled on your tailnet. To enable, visit: https://login.tailscale.com/f/serve?node=n1"; exit 1 ;;
    esac
    echo '{{"Web":{{"my-pc.tail1234.ts.net:443":{{"Handlers":{{"/":{{"Proxy":"'"$4"'"}}}}}}}}}}' > {T}/ts-serve.json; echo "Available within your tailnet" ;;
  "serve --https=443") rm -f {T}/ts-serve.json ;;
  "whois --json") [ "$3" = "100.64.0.9" ] && echo '{{"Node":{{"ComputedName":"pixel-9","Hostinfo":{{"Hostname":"Pixel 9"}}}},"UserProfile":{{"LoginName":"op@example.com"}}}}' || exit 1 ;;
esac
""")
os.chmod(fake / "tailscale", 0o755)
os.environ["PATH"] = f"{fake}:{os.environ['PATH']}"
RUNNING = {"BackendState": "Running", "CertDomains": ["my-pc.tail1234.ts.net"], "Self": {"DNSName": "my-pc.tail1234.ts.net.", "UserID": 7},
           "User": {"7": {"LoginName": "op@example.com"}}}
(T / "ts-status.json").write_text(json.dumps(RUNNING))
s = socket.socket()
s.bind(("127.0.0.1", 0))
port = s.getsockname()[1]
s.close()
HOST, USER = "my-pc.tail1234.ts.net", "op@example.com"
BASE_CFG = f"ACCOUNTS=main={T}/main\nUI_PORT={port}\nPRESET=engineer\n"
CFG = Path(f"{T}/config")
CFG.write_text(BASE_CFG + "REMOTE=off\n")
(T / "godfather").mkdir()
sys.path.insert(0, str(S))
import opq  # noqa: E402
import opq_remote  # noqa: E402


def link(on: bool):
    CFG.write_text(BASE_CFG + (f"REMOTE=tailscale\nREMOTE_HOST={HOST}\nREMOTE_USER={USER}\n" if on else "REMOTE=off\n"))


class Resp:
    def __init__(self, code, body, headers):
        self.code, self.body, self.headers = code, body, headers

    def json(self):
        try:
            return json.loads(self.body or b"{}")
        except ValueError:
            return {}


def call(path, host=HOST, login=USER, body=None, token=None, cookie=None, origin=None, raw_headers=None):
    hdr = {"Host": host}
    if login:
        hdr["Tailscale-User-Login"] = login
    if cookie:
        hdr["Cookie"] = cookie
    if origin:
        hdr["Origin"] = origin
    if body is not None:
        hdr["Content-Type"] = "application/json"
        if token:
            hdr["X-Varys-Token"] = token
    hdr.update(raw_headers or {})
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=json.dumps(body).encode() if body is not None else None,
                                 headers=hdr, method="POST" if body is not None else "GET")

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k):
            return None
    try:
        with urllib.request.build_opener(NoRedirect).open(req, timeout=15) as r:
            return Resp(r.status, r.read(), r.headers)
    except urllib.error.HTTPError as e:
        return Resp(e.code, e.read(), e.headers)


desk = lambda path, body=None: call(path, host=f"localhost:{port}", login=None, body=body,  # noqa: E731
                                    token=opq.UI_TOKEN_FILE.read_text().strip() if body is not None else None)
n_devices = lambda: opq.db().execute("SELECT count(*) FROM devices").fetchone()[0]  # noqa: E731


def first_visit(path="/", **kw):
    """A phone's first page through the link: (its cookie, its page token, the response)."""
    r = call(path, **kw)
    ck = (r.headers.get("Set-Cookie") or "").split(";")[0]
    m = re.search(r'window\.VARYS = \{ token: "([^"]*)"', r.body.decode(errors="replace"))  # the interface at / (varys-eyf.6)
    return ck, (m.group(1) if m else ""), r


srv = subprocess.Popen([sys.executable, str(S / "godfather-ui")], env=os.environ.copy(), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
try:
    for _ in range(80):
        try:
            if desk("/api/health").code == 200:
                break
        except (urllib.error.URLError, ConnectionError):
            time.sleep(0.25)
    DESK_TOKEN = opq.UI_TOKEN_FILE.read_text().strip()

    # ── off: #133 as it was ──
    link(False)
    check("off: the desk opens", desk("/").code == 200)
    check("off: the tailnet name is refused (421)", call("/m").code == 421)
    check("off: … a POST too, even with the desk's token (403)", call("/api/settings", body={"change": {"LOAD_LAUNCH": "3"}}, token=DESK_TOKEN).code == 403)

    # ── on: the gate ──
    link(True)
    check("on: the desk still opens", desk("/").code == 200)
    check("on: another tailnet name is refused (421)", call("/m", host="other-pc.tail1234.ts.net").code == 421)
    check("on: a LAN name is refused (421)", call("/m", host="my-pc.local").code == 421)
    check("on: another login is refused (403), and no phone is made for it", call("/m", login="someone@example.org").code == 403 and n_devices() == 0)
    check("on: no login at all (Funnel: the internet) is refused (403)", call("/m", login=None).code == 403)
    check("on: … and gets nothing of the API either", call("/api/state", login=None).code == 403)

    # ── the login is the key: no code ──
    check("your login, no cookie yet: the API answers (the login is the key)", call("/api/state").code == 200)
    check("… a non-page request makes no phone", n_devices() == 0)
    cookie, phone_token, r = first_visit(raw_headers={"User-Agent": "Mozilla/5.0 (Linux; Android 15; K)", "X-Forwarded-For": "100.64.0.9"})
    sc = r.headers.get("Set-Cookie") or ""
    check("the app opens on the first visit, with no code", r.code == 200 and "pair-code" not in r.body.decode(), r.code)
    check("… and gives this browser its own cookie: HttpOnly, Secure, SameSite=Strict, a year",
          all(x in sc for x in ("HttpOnly", "Secure", "SameSite=Strict", "Max-Age=31536000")) and cookie.startswith("gf_device="), sc)
    check("… the page carries this phone's own token, never the desk's", bool(phone_token) and phone_token != DESK_TOKEN and DESK_TOKEN not in r.body.decode())
    devs = desk("/api/devices").json()
    eq("… named after its tailnet device (whois)", [d["name"] for d in devs["devices"]], ["Pixel 9"])
    r2 = call("/", cookie=cookie)
    r3 = call("/m", cookie=cookie)
    eq("the old phone app's address goes to the interface at /", (r3.code, r3.headers.get("Location")), (302, "/"))
    check("… /m?app (calls, turning notifications on) still opens the old app", call("/m?app", cookie=cookie).code == 200)
    check("the next visit with its cookie: the same phone, no new cookie", n_devices() == 1 and not r2.headers.get("Set-Cookie"), r2.headers.get("Set-Cookie"))
    hello = call("/api/m/hello", cookie=cookie).json()
    eq("hello: signed in, this phone, a fingerprint may be set up now", (hello.get("paired"), (hello.get("device") or {}).get("name"),
          hello["fingerprint"]["can_add"], bool(hello["push"]["key"])), (True, "Pixel 9", True, True))
    ok = call("/api/settings", body={"change": {"LOAD_LAUNCH": "2.5"}}, token=phone_token, cookie=cookie)
    check("a POST with this phone's token works", ok.code == 200 and opq.config().get("LOAD_LAUNCH") == "2.5", ok.json())
    check("… with the desk's token it is refused", call("/api/settings", body={"change": {"LOAD_LAUNCH": "3"}}, token=DESK_TOKEN, cookie=cookie).code == 403)
    check("… the token without the cookie is refused", call("/api/settings", body={"change": {"LOAD_LAUNCH": "3"}}, token=phone_token).code == 403)
    check("… a forged cookie is refused", call("/api/settings", body={"change": {"LOAD_LAUNCH": "3"}}, token=phone_token,
                                               cookie=cookie[:-3] + "xyz").code == 403)
    check("… from another origin it is refused", call("/api/settings", body={"change": {"LOAD_LAUNCH": "3"}}, token=phone_token, cookie=cookie,
                                                      origin="https://evil.example.com").code == 403)
    check("… from its own origin it works", call("/api/settings", body={"change": {"LOAD_LAUNCH": "2"}}, token=phone_token, cookie=cookie,
                                                 origin=f"https://{HOST}").code == 200)
    check("… another login with this phone's cookie and token is refused", call("/api/settings", body={"change": {"LOAD_LAUNCH": "3"}},
                                                                                token=phone_token, cookie=cookie, login="someone@example.org").code == 403)
    for path, body in (("/api/account", {"action": "pending"}), ("/api/app", {"icon": False}), ("/api/ws", {"action": "check", "folder": "/tmp"}),
                       ("/api/devices", {"action": "code"})):
        r = call(path, body=body, token=phone_token, cookie=cookie)
        eq(f"{path} stays at the desk", (r.code, r.json().get("error")), (403, "on the computer only"))
    check("no pairing code is made any more, the desk is told why", (lambda r: r.code == 400 and "No code needed" in r.json().get("error", ""))(
        desk("/api/devices", {"action": "code"})))
    check("… nor taken", call("/api/m/pair", body={"code": "123456"}, token=phone_token, cookie=cookie).code == 404)
    check("the desk lists the phone (no secrets in the list)", "secret" not in json.dumps(devs) and "csrf" not in json.dumps(devs), devs)

    # a second phone; each may forget only itself; forgetting at the desk ends a cookie, and the next visit is a new phone
    cookie2, tok2, _ = first_visit(raw_headers={"User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X)"})
    id1, id2 = int(cookie.split("=")[1].split(".")[0]), int(cookie2.split("=")[1].split(".")[0])
    eq("a second phone gets its own (named from its browser when Tailscale doesn't say)", (id2 != id1, [d["name"] for d in desk("/api/devices").json()["devices"]]),
          (True, ["iPhone", "Pixel 9"]))
    check("phone 2 can't forget phone 1", call("/api/devices", body={"action": "unpair", "id": id1}, token=tok2, cookie=cookie2).code == 403)
    r = call("/api/devices", body={"action": "unpair", "id": id2}, token=tok2, cookie=cookie2)
    check("phone 2 forgets itself, its cookie cleared", r.code == 200 and "Max-Age=0" in (r.headers.get("Set-Cookie") or ""), r.code)
    check("… its old cookie no longer posts", call("/api/settings", body={"change": {"LOAD_LAUNCH": "3"}}, token=tok2, cookie=cookie2).code == 403)
    check("forgetting at the desk ends phone 1's cookie", desk("/api/devices", {"action": "unpair", "id": id1}).code == 200
          and call("/api/settings", body={"change": {"LOAD_LAUNCH": "3"}}, token=phone_token, cookie=cookie).code == 403)
    cookie3, tok3, r = first_visit(cookie=cookie)
    check("… and its next visit (still your login) is a new phone with a new cookie", r.code == 200 and cookie3 and cookie3 != cookie
          and call("/api/settings", body={"change": {"LOAD_LAUNCH": "2"}}, token=tok3, cookie=cookie3).code == 200, cookie3)

    # off again: refused as before (#133)
    link(False)
    check("off again: a phone with a cookie gets 421", call("/api/state", cookie=cookie3).code == 421)
    link(True)
finally:
    srv.terminate()
    srv.wait(5)

# ── ensure(): what the tick does every 3 minutes ─────────────────────────────────────────────
tslog = lambda: (T / "tailscale.log").read_text() if (T / "tailscale.log").exists() else ""  # noqa: E731
def fresh(cfg_extra="", status=RUNNING, mode="ok", serve=None):
    CFG.write_text(BASE_CFG + cfg_extra)
    (T / "ts-status.json").write_text(json.dumps(status))
    (T / "ts-mode").write_text(mode)
    if serve is None:
        (T / "ts-serve.json").unlink(missing_ok=True)
    else:
        (T / "ts-serve.json").write_text(json.dumps(serve))
    (T / "tailscale.log").write_text("")
    opq_remote._STATUS["v"] = None


WANT = f"http://127.0.0.1:{port}"
fresh()
eq("on by default: no REMOTE line means tailscale", opq_remote.kind(opq.config()), "tailscale")
eq("… on, auto and tailscale are the same; anything else is off", [opq_remote.kind({"REMOTE": v}) for v in ("on", "auto", "tailscale", "off", "wireguard")],
      ["tailscale", "tailscale", "tailscale", "off", "off"])
eq("#308: the phone's can't-reach page names the network from the setting; off names none", [opq_remote.network_name({"REMOTE": v}) for v in ("", "on", "off", "wireguard")],
   ["Tailscale", "Tailscale", "", ""])
e = opq_remote.ensure(dry=True)
eq("a dry run says it would start the forward, and runs nothing", (e["state"], bool(e["did"]), "serve --bg" in tslog()), ("up", True, False))
e = opq_remote.ensure()
cfg = opq._read_kv(CFG)
eq("logged in, HTTPS on: the forward is started, https 443 → the dashboard on 127.0.0.1", (e["state"], f"serve --bg --https=443 {WANT}" in tslog()), ("up", True), tslog())
check("… never Funnel", "funnel" not in tslog().lower())
eq("… the name and the owner's login written", (cfg.get("REMOTE_HOST"), cfg.get("REMOTE_USER")), (HOST, USER))
check("… its next step: open it on a phone signed in as the owner, no code", USER in e["next"] and "no code" in e["next"], e["next"])
(T / "tailscale.log").write_text("")
e = opq_remote.ensure()
eq("the next tick: already up, nothing run but status reads", (e["state"], e["did"], "serve --bg" in tslog()), ("up", "", False))
(T / "ts-serve.json").unlink()
opq_remote._STATUS["v"] = None
e = opq_remote.ensure()
eq("the forward dropped (a reboot that lost it): the next tick puts it back", (e["state"], "serve --bg" in tslog(), (T / "ts-serve.json").exists()), ("up", True, True))
fresh(serve={"Web": {f"{HOST}:443": {"Handlers": {"/": {"Proxy": "http://127.0.0.1:3000"}}}}})
e = opq_remote.ensure()
eq("443 already forwards elsewhere: left alone, said so", (e["state"], "serve --bg" in tslog(), "127.0.0.1:3000" in e["line"]), ("busy", False, True), e)
fresh(mode="denied")
e = opq_remote.ensure()
eq("Tailscale won't let this user change its forwards: the one sudo step named", (e["state"], opq_remote.OPERATOR_CMD in e["next"]), ("denied", True), e)
eq("… and nothing written as if it were up", opq._read_kv(CFG).get("REMOTE_HOST"), None)
fresh(mode="console")
e = opq_remote.ensure()
eq("Tailscale asks for an admin-console step: its address named", (e["state"], "https://login.tailscale.com/f/serve?node=n1" in e["next"]), ("failed", True), e)
fresh(status={"BackendState": "NeedsLogin", "Self": {}, "User": None})
e = opq_remote.ensure()
eq("logged out: nothing run but the status read, the login named", (e["state"], tslog().strip(), opq_remote.LOGIN_CMD in e["next"]),
      ("logged-out", "status --json", True), e)
fresh(status={**RUNNING, "CertDomains": None})
e = opq_remote.ensure()
eq("no HTTPS certificates: nothing run, the admin-console step named", (e["state"], "serve --bg" in tslog(), "HTTPS" in e["next"]), ("no-https", False, True))
fresh("REMOTE=off\n", serve={"Web": {f"{HOST}:443": {"Handlers": {"/": {"Proxy": WANT}}}}})
e = opq_remote.ensure()
eq("REMOTE=off: a forward of ours that is left is taken down", (e["state"], "serve --https=443 off" in tslog(), (T / "ts-serve.json").exists()), ("off", True, False))
fresh("REMOTE=off\n", serve={"Web": {f"{HOST}:443": {"Handlers": {"/": {"Proxy": "http://127.0.0.1:3000"}}}}})
e = opq_remote.ensure()
eq("… someone else's forward is never taken down", ("off" in tslog().split("serve --https=443")[-1] if "serve --https=443" in tslog() else False), False)
_path = os.environ["PATH"]
os.environ["PATH"] = ":".join(d for d in _path.split(":") if d != str(fake) and not Path(d, "tailscale").exists())
try:
    fresh()
    e = opq_remote.ensure()
    eq("Tailscale not installed: cleanly off, nothing run", (e["state"], tslog()), ("absent", ""), e)
    v = opq_remote.view()
    eq("… the link's view says so and the one step", ("isn't installed" in v["line"], "Install Tailscale" in v["next"]), (True, True), v)
finally:
    os.environ["PATH"] = _path

# ── the tick: tend_link says the address once, and the one step once ──
from importlib.machinery import SourceFileLoader  # noqa: E402
sys.argv = ["q-dispatch"]
qd = SourceFileLoader("qdispatch", str(S / "q-dispatch")).load_module()
con = opq.db()
front = lambda: [r["text"] for r in con.execute("SELECT text FROM messages WHERE audience='front' ORDER BY id")]  # noqa: E731
fresh()
qd.tend_link(con, opq.config())
qd.tend_link(con, opq.config())
told = [t for t in front() if "phone link is on" in t]
eq("the tick: the address goes on the for-you list once", (len(told), HOST in (told or [""])[0], "no code" in (told or [""])[0]), (1, True, True), front())
log = (opq.STATE_DIR / "dispatch.log").read_text()
eq("… and in the log once, with what it started", (log.count("phone link: On:"), "started the forward" in log), (1, True), log)
fresh(mode="denied")
qd.tend_link(con, opq.config())
qd.tend_link(con, opq.config())
step = [t for t in front() if "needs one step" in t]
eq("the tick: Tailscale refusing this user: the sudo step goes on the list once", (len(step), opq_remote.OPERATOR_CMD in (step or [""])[0]), (1, True), front())

# ── q remote ──────────────────────────────────────────────────────────────────────────────────
env = {**os.environ}
qq = lambda *a: subprocess.run([sys.executable, str(S / "q"), "remote", *a], capture_output=True, text=True, env=env, timeout=60)  # noqa: E731
fresh("REMOTE=off\n")
r = qq("status")
check("q remote status: off by choice, says how to turn it on", r.returncode == 0 and "Off" in r.stdout and "q remote on" in r.stdout, r.stdout + r.stderr)
r = qq("on")
cfg = opq._read_kv(CFG)
check("q remote on: runs tailscale serve, https 443 → the dashboard on 127.0.0.1", f"serve --bg --https=443 {WANT}" in tslog(), tslog())
eq("q remote on: writes REMOTE, the name and the login", (cfg.get("REMOTE"), cfg.get("REMOTE_HOST"), cfg.get("REMOTE_USER")), ("tailscale", HOST, USER))
check("q remote on: says no code is needed", "no code" in r.stdout, r.stdout + r.stderr)
opq_remote._STATUS["v"] = None
r = qq("status")
check("q remote status: on, with the address and the owner", f"On: https://{HOST}" in r.stdout and USER in r.stdout, r.stdout + r.stderr)
r = qq("pair")
check("q remote pair: no code any more, the address instead", "No code needed" in r.stdout and HOST in r.stdout and not re.search(r"\d{3} \d{3}", r.stdout), r.stdout)
r = qq("forget", "99")
check("q remote forget <n>: an unknown phone is refused", r.returncode != 0 and "no phone 99" in r.stderr, r.stderr)
r = qq("off")
check("q remote off: removes its own forward, REMOTE=off", "serve --https=443 off" in tslog() and opq._read_kv(CFG).get("REMOTE") == "off", r.stdout + r.stderr)
fresh("REMOTE=off\n", status={"BackendState": "NeedsLogin", "Self": {}, "User": None})
r = qq("on")
check("q remote on, logged out: on, waiting, names the one login step", r.returncode == 0 and "waiting" in r.stdout and "sudo tailscale up --operator=$USER" in r.stdout
      and opq._read_kv(CFG).get("REMOTE") == "tailscale", r.stdout + r.stderr)

print(f"{fails} failure(s)" if fails else "phone link ok")
sys.exit(1 if fails else 0)
