"""opq_remote — Varys on the operator's phone (#197): the private link to the dashboard, who may come in by it, and
the phones that have opened it.

#133 took the old Tailscale forward out; this brings a link back, stricter than before.
So:

  REMOTE=tailscale    (the default) whenever Tailscale on this computer is installed, logged in and has HTTPS
                      certificates, Tailscale serve forwards https://<this pc>.<tailnet>.ts.net to 127.0.0.1:<UI_PORT>.
                      The tick puts the forward back if it ever drops (ensure(): a reboot, tailscaled reset) and never
                      takes 443 from another forward. Without Tailscale, or logged out, nothing happens at all: the
                      dashboard answers this computer only, as with off. The dashboard still listens on 127.0.0.1 only.
                      A request by the link's name is let in only when it comes from 127.0.0.1 (tailscale serve), asks for
                      exactly REMOTE_HOST and carries the Tailscale-User-Login header of REMOTE_USER: the owner's own
                      tailnet login (serve sets it for the tailnet's own people and strips any a client sent; a Funnel
                      request from the internet has none). That login is the key: no pairing code. A phone signed in to
                      the tailnet as the owner opens the app, and its browser gets a cookie of its own on the first visit
                      (its notifications and fingerprint belong to it). To shut a lost phone out, remove it from the
                      tailnet in Tailscale's admin console; Forget (Settings › Phone, `q remote forget <n>`) only clears
                      what this computer keeps for it.
  REMOTE=off          the dashboard answers localhost / 127.0.0.1 only (as since #133); the tick takes down a forward
                      of ours that is left.

Tailscale is named in this module, setup and the OOM guard's list only (tests/unit/test_remote.py). Standard library only.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import shutil
import subprocess
import time

import opq

KINDS = ("off", "tailscale")
ALIASES = {"on": "tailscale", "auto": "tailscale"}
COOKIE = "gf_device"
KEY_WINDOW = 900          # a fingerprint may be set up in the first 15 minutes after a phone first opens the app (#197)
SEEN_EVERY = 60           # last_seen is written at most once a minute
STATUS_TTL = 60           # tailscale status is asked at most once a minute
LOGIN_HEADER = "Tailscale-User-Login"

SCHEMA = """
CREATE TABLE IF NOT EXISTS devices (
  id INTEGER PRIMARY KEY,
  name TEXT,
  secret TEXT NOT NULL,          -- sha256 of the cookie's secret (the cookie itself is never stored)
  csrf TEXT NOT NULL,            -- what this phone's page sends in X-Varys-Token
  agent TEXT,                    -- its browser, for the list
  created_at REAL,
  last_seen REAL,
  unpaired_at REAL
);
"""


# ── the link ──────────────────────────────────────────────────────────────────────────────────

def kind(cfg: dict | None = None) -> str:
    """off, or tailscale (the default; on/auto mean the same). A value it doesn't know is off."""
    k = ((cfg or opq.config()).get("REMOTE") or "tailscale").strip().lower()
    k = ALIASES.get(k, k)
    return k if k in KINDS else "off"


NETWORK_NAMES = {"tailscale": "Tailscale"}


def network_name(cfg: dict | None = None) -> str:
    """The private network's name as the phone's pages say it (#308: "Can't reach your computer. Is Tailscale on?"):
    the link's kind, by name; "" when the link is off (the page then asks about "your private network")."""
    return NETWORK_NAMES.get(kind(cfg), "")


_STATUS: dict = {"at": 0.0, "v": None}


def ts_status(refresh: bool = False) -> dict:
    """What Tailscale says on this computer, in a few fields: installed, state (Running, NeedsLogin, Stopped …), host
    (this computer's full name on the tailnet), login (whose tailnet), https (certificates on), serve (where 443 goes).
    Read-only; asked at most once a minute."""
    if not refresh and _STATUS["v"] is not None and time.time() - _STATUS["at"] < STATUS_TTL:
        return _STATUS["v"]
    exe = shutil.which("tailscale")
    out = {"installed": bool(exe), "state": None, "host": "", "login": "", "https": False, "serve": None}
    if exe:
        try:
            r = subprocess.run([exe, "status", "--json"], capture_output=True, text=True, timeout=6)
            d = json.loads(r.stdout or "{}")
        except (OSError, subprocess.TimeoutExpired, ValueError):
            d = {}
        me = d.get("Self") or {}
        users = d.get("User") or {}
        out.update(state=d.get("BackendState"), host=(me.get("DNSName") or "").rstrip(".").lower(),
                   login=((users.get(str(me.get("UserID"))) or {}).get("LoginName") or "").lower(),
                   https=bool(d.get("CertDomains")))
        if out["state"] == "Running":
            out["serve"] = serve_target(exe)
    _STATUS.update(at=time.time(), v=out)
    return out


def serve_target(exe: str | None = None) -> str | None:
    """Where tailscale serve sends https://<host>:443/ now ("http://127.0.0.1:8775"), or None."""
    exe = exe or shutil.which("tailscale")
    if not exe:
        return None
    try:
        r = subprocess.run([exe, "serve", "status", "--json"], capture_output=True, text=True, timeout=6)
        d = json.loads(r.stdout or "{}")
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return None
    for hostport, web in (d.get("Web") or {}).items():
        if str(hostport).endswith(":443"):
            h = ((web or {}).get("Handlers") or {}).get("/") or {}
            if h.get("Proxy"):
                return h["Proxy"]
    return None


def serve_cmd(port) -> list[str]:
    """The one forward: https on 443 of this computer's tailnet name to the dashboard on 127.0.0.1. Never Funnel."""
    return ["tailscale", "serve", "--bg", "--https=443", f"http://127.0.0.1:{port}"]


def serve_off_cmd() -> list[str]:
    return ["tailscale", "serve", "--https=443", "off"]


LOGIN_CMD = "sudo tailscale up --operator=$USER"
OPERATOR_CMD = "sudo tailscale set --operator=$USER"  # lets this user change tailscale serve without sudo, once


def _run(cmd: list[str], timeout: int = 20) -> tuple[int, str]:
    """(returncode, its words). A command that waits (serve asking for a step in the admin console) is cut off at the
    timeout: -1 and what it had said by then."""
    exe = shutil.which(cmd[0])
    if not exe:
        return 127, f"{cmd[0]}: not installed"
    try:
        r = subprocess.run([exe, *cmd[1:]], capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
        return r.returncode, ((r.stderr or "") + (r.stdout or "")).strip()
    except subprocess.TimeoutExpired as e:
        said = (e.stderr or b"") + (e.stdout or b"")
        return -1, (said.decode(errors="replace") if isinstance(said, bytes) else str(said)).strip()
    except OSError as e:
        return 126, str(e)


def _denied(words: str) -> bool:
    w = (words or "").lower()
    return "denied" in w or "permission" in w or "operator" in w


def ensure(con=None, cfg: dict | None = None, dry: bool = False) -> dict:
    """The tick's look at the link, every few minutes (and setup's). REMOTE=tailscale: whenever Tailscale here is
    installed, logged in and has HTTPS certificates, the forward to the dashboard is up; if it dropped it is put back,
    and the name and the owner's login are written (REMOTE_HOST, REMOTE_USER) when they are empty or the forward was
    just made. 443 already forwarded elsewhere is left alone. No Tailscale, or logged out: nothing is run but a status
    read. REMOTE=off: a forward of ours that is left is taken down. dry: says what it would do, changes nothing.

    {"state": up | off | absent | logged-out | no-https | busy | denied | failed, "line": in words, "next": the one step,
     "did": what it changed (or would), "" for nothing, "host", "user"}"""
    cfg = cfg or opq.config()
    port = cfg.get("UI_PORT") or opq.DEFAULTS["UI_PORT"]
    want = f"http://127.0.0.1:{port}"
    out = {"state": "", "line": "", "next": "", "did": "", "host": "", "user": ""}
    if kind(cfg) == "off":
        out.update(state="off", line="Off: the dashboard answers on this computer only.")
        if shutil.which("tailscale") and serve_target() == want:
            out["did"] = "took down the forward (REMOTE=off)"
            if not dry:
                _run(serve_off_cmd())
        return out
    st = ts_status(refresh=not dry)
    out.update(host=st.get("host") or "", user=st.get("login") or "")
    if not st["installed"]:
        return {**out, "state": "absent", "line": "Off: Tailscale isn't installed here.",
                "next": "Install Tailscale here and on the phone (the same login); the link then turns on by itself."}
    if st["state"] != "Running":
        return {**out, "state": "logged-out", "line": f"Off: Tailscale is {str(st['state'] or 'not running').lower()} here.",
                "next": f"Log in once: {LOGIN_CMD}; the link then turns on by itself."}
    if not st["https"] or not st["host"]:
        return {**out, "state": "no-https", "line": "Off: this tailnet has no HTTPS certificates.",
                "next": "Turn on MagicDNS and HTTPS in Tailscale's admin console (DNS); the link then turns on by itself."}
    if st["serve"] and st["serve"] != want:
        return {**out, "state": "busy", "line": f"Off: Tailscale already forwards 443 here to {st['serve']}.",
                "next": f"Move that forward to another port; the link then takes 443 (or set it by hand: {' '.join(serve_cmd(port))})."}
    if st["serve"] != want:
        out["did"] = "started the forward: " + " ".join(serve_cmd(port))
        if not dry:
            rc, words = _run(serve_cmd(port))
            _STATUS["v"] = None
            if rc != 0:
                if rc != -1 and _denied(words):
                    return {**out, "state": "denied", "did": "", "line": "Off: Tailscale won't let this user change its forwards.",
                            "next": f"Once, in a terminal: {OPERATOR_CMD} (the link then turns on by itself within minutes)."}
                url = next((w for w in words.split() if w.startswith("https://login.tailscale.com")), "")
                return {**out, "state": "failed", "did": "", "line": "Off: tailscale serve didn't start the forward.",
                        "next": (f"Open {url} (Tailscale asks for a step in its admin console), then wait a few minutes."
                                 if url else "tailscale serve: " + (words[-200:] or "no answer"))}
    if not dry:
        c = opq.config()
        for k, v in (("REMOTE_HOST", st["host"]), ("REMOTE_USER", st["login"])):
            if v and (not (c.get(k) or "").strip() or (out["did"] and c.get(k) != v)):
                opq.set_config(k, v)
    h = (cfg.get("REMOTE_HOST") or "").strip().lower() or st["host"]
    return {**out, "state": "up", "line": f"On: https://{h}",
            "next": f"Open https://{h} on a phone signed in to Tailscale as {user(cfg) or st['login']}: no code to type."}


def host(cfg: dict | None = None) -> str:
    """The name the phone opens: REMOTE_HOST, else this computer's tailnet name as Tailscale reports it."""
    cfg = cfg or opq.config()
    return (cfg.get("REMOTE_HOST") or "").strip().lower().rstrip(".") or (ts_status()["host"] if kind(cfg) == "tailscale" else "")


def user(cfg: dict | None = None) -> str:
    """The tailnet login let in: REMOTE_USER, else the login this computer's Tailscale is signed in as."""
    cfg = cfg or opq.config()
    return (cfg.get("REMOTE_USER") or "").strip().lower() or (ts_status()["login"] if kind(cfg) == "tailscale" else "")


def origin(cfg: dict | None = None) -> str:
    """The phone app's origin (https://<host>), which its fingerprint is bound to."""
    h = host(cfg)
    return f"https://{h}" if h else ""


def view(cfg: dict | None = None) -> dict:
    """The link for Settings › Phone and `q remote`: what is set, what Tailscale says, and the next step in words. Reads
    only (ensure() in dry mode)."""
    cfg = cfg or opq.config()
    k = kind(cfg)
    e = ensure(cfg=cfg, dry=True)
    st = ts_status() if k == "tailscale" else {"installed": bool(shutil.which("tailscale"))}
    h, u = host(cfg), user(cfg)
    port = cfg.get("UI_PORT") or opq.DEFAULTS["UI_PORT"]
    line, nxt = e["line"], e["next"]
    if k == "off":
        nxt = ("Turn it on: q remote on (or Settings › Phone)." if st.get("installed") else
               "Install Tailscale here and on the phone, then q remote on.")
    elif e["state"] == "up" and e["did"]:  # the tick hasn't put the forward back yet
        line, nxt = "On, but nothing forwards to the dashboard yet.", "The next tick (3 minutes) starts it, or: q remote on."
    return {"kind": k, "state": e["state"], "host": h, "user": u, "url": f"https://{h}" if k == "tailscale" and h else "",
            "line": line, "next": nxt, "tailscale": {kk: st.get(kk) for kk in ("installed", "state", "https", "serve")},
            "open": (f"Open it on a phone with Tailscale on, signed in as {u or 'you'}: no code to type. To shut a lost phone "
                     "out, remove it from your tailnet in Tailscale's admin console; Forget below only clears what this "
                     "computer keeps for it."),
            "forward": f"http://127.0.0.1:{port}", "login_cmd": LOGIN_CMD, "operator_cmd": OPERATOR_CMD,
            "serve_cmd": " ".join(serve_cmd(port))}


# ── who is asking ─────────────────────────────────────────────────────────────────────────────

LOCAL_HOSTS = ("localhost", "127.0.0.1")


def _bare(h: str) -> str:
    h = (h or "").strip().lower()
    if h.startswith("["):
        return h.split("]")[0] + "]"
    return h.rsplit(":", 1)[0] if h.count(":") == 1 else h


def classify(host_header: str, client_ip: str, headers, cfg: dict | None = None) -> tuple[str, str]:
    """("local" | "remote" | "refuse", why). Local: a browser on this computer asked for localhost / 127.0.0.1. Remote:
    tailscale serve forwarded a request for exactly this computer's tailnet name, as the tailnet's own login. Anything
    else is refused: other names (a LAN name, a rebinding page), the link turned off, another login, or no login at all
    (Funnel: the internet)."""
    h = _bare(host_header)
    if h in LOCAL_HOSTS:
        return "local", ""
    cfg = cfg or opq.config()
    if kind(cfg) != "tailscale":
        return "refuse", "unknown host"
    want = host(cfg)
    if not want or h != want:
        return "refuse", "unknown host"
    if client_ip not in ("127.0.0.1", "::1"):
        return "refuse", "not through the private link"
    login = (headers.get(LOGIN_HEADER) or "").strip().lower()
    who = user(cfg)
    if not login or not who or not hmac.compare_digest(login, who):
        return "refuse", "not your login"
    return "remote", ""


# ── the phones ────────────────────────────────────────────────────────────────────────────────

def _h(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


def node_name(forwarded_for: str | None) -> str:
    """The tailnet device a request came from, by name ("Pixel 9"), from the address tailscale serve puts in
    X-Forwarded-For; "" when Tailscale doesn't say."""
    ip = (forwarded_for or "").split(",")[0].strip()
    if not ip or not shutil.which("tailscale"):
        return ""
    rc, words = _run(["tailscale", "whois", "--json", ip], timeout=5)
    if rc != 0 or "{" not in words:
        return ""
    try:
        node = (json.loads(words[words.index("{"):]) or {}).get("Node") or {}
    except ValueError:
        return ""
    return str((node.get("Hostinfo") or {}).get("Hostname") or node.get("ComputedName") or "").strip()[:40]


def register(con, agent: str = "", node: str = "") -> dict:
    """A browser the link let in as the owner's own login, with no cookie of ours yet: it gets one now (no code: the
    login is the key), so its notifications and fingerprint have a phone to belong to. {id, name, cookie, csrf, …}."""
    secret, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(24)
    nm = (node or "").strip()[:40] or _device_name(agent)
    t = opq.now()
    did = con.execute("INSERT INTO devices(name, secret, csrf, agent, created_at, last_seen) VALUES (?,?,?,?,?,?)",
                      (nm, _h(secret), csrf, (agent or "")[:200], t, t)).lastrowid
    opq.event(con, None, "phone", f"phone {did}: {nm} opened Varys over the phone link", "operator (phone)")
    return {"id": did, "name": nm, "agent": (agent or "")[:200], "created_at": t, "last_seen": t, "csrf": csrf,
            "cookie": f"{did}.{secret}"}


def _device_name(agent: str) -> str:
    """A name from the browser string when Tailscale doesn't give one: an Android model ("Pixel 9"; Chrome's reduced
    string says only "K"), else the kind of phone."""
    a = agent or ""
    m = re.search(r"Android [\d.]+; ([^;)]+)", a)
    if m and m.group(1).strip() not in ("K", ""):
        return m.group(1).strip()[:40]
    for word, nm in (("Pixel", "Pixel"), ("SM-", "Galaxy"), ("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android phone")):
        if word in a:
            return nm
    return "Phone"


def device_for(con, cookie_header: str) -> dict | None:
    """The paired device whose cookie this is, or None. Updates last_seen (at most once a minute)."""
    val = None
    for part in (cookie_header or "").split(";"):
        k, _, v = part.strip().partition("=")
        if k == COOKIE:
            val = v.strip()
    if not val or "." not in val:
        return None
    did, _, secret = val.partition(".")
    if not did.isdigit() or not secret:
        return None
    r = con.execute("SELECT * FROM devices WHERE id=? AND unpaired_at IS NULL", (int(did),)).fetchone()
    if not r or not hmac.compare_digest(r["secret"], _h(secret)):
        return None
    if opq.now() - (r["last_seen"] or 0) > SEEN_EVERY:
        con.execute("UPDATE devices SET last_seen=? WHERE id=?", (opq.now(), r["id"]))
    return dict(r)


def cookie_header(value: str, clear: bool = False) -> str:
    """Set-Cookie for a paired phone: HttpOnly, Secure (the link is https), SameSite=Strict, a year. (The browser tests' plain-http
    stand-in for the link, OPQ_REMOTE_ORIGIN=http://…, gets it without Secure, which a browser drops on http.)"""
    secure = "" if os.environ.get("OPQ_REMOTE_ORIGIN", "").startswith("http://") else " Secure;"
    return (f"{COOKIE}={'' if clear else value}; Path=/; HttpOnly;{secure} SameSite=Strict; "
            + ("Max-Age=0" if clear else "Max-Age=31536000"))


def devices(con) -> list[dict]:
    """The phones that have opened the app, newest first (never the secrets)."""
    out = []
    for r in con.execute("SELECT * FROM devices WHERE unpaired_at IS NULL ORDER BY id DESC"):
        d = {k: r[k] for k in ("id", "name", "agent", "created_at", "last_seen")}
        d["push"] = _has_push(con, r["id"])
        d["key"] = _has_key(con, r["id"])
        out.append(d)
    return out


def _has_push(con, did) -> bool:
    try:
        return bool(con.execute("SELECT 1 FROM push_subs WHERE device_id=? LIMIT 1", (did,)).fetchone())
    except Exception:  # noqa: BLE001  (phase 2's table may not exist yet)
        return False


def _has_key(con, did) -> bool:
    try:
        return bool(con.execute("SELECT 1 FROM device_keys WHERE device_id=? LIMIT 1", (did,)).fetchone())
    except Exception:  # noqa: BLE001
        return False


def unpair(con, did, who: str = "operator") -> dict:
    """Forget a phone: its cookie stops working, its notifications stop, its fingerprint is forgotten. Still signed in to
    the tailnet as the owner, it comes back as a new phone on its next visit (no fingerprint until set up again); to shut
    it out, remove it from the tailnet."""
    try:
        n = int(str(did).lstrip("#"))
    except ValueError:
        raise ValueError(f"no phone {did}")
    r = con.execute("SELECT * FROM devices WHERE id=? AND unpaired_at IS NULL", (n,)).fetchone()
    if not r:
        raise ValueError(f"no phone {did}")
    con.execute("UPDATE devices SET unpaired_at=? WHERE id=?", (opq.now(), r["id"]))
    for t in ("push_subs", "device_keys"):
        try:
            con.execute(f"DELETE FROM {t} WHERE device_id=?", (r["id"],))
        except Exception:  # noqa: BLE001
            pass
    opq.event(con, None, "unpaired", f"phone {r['id']}: {r['name']} forgotten", who)
    return dict(r)


def key_window_open(dev: dict) -> bool:
    """A fingerprint may be added only in the first minutes after the phone first opened the app (a stolen cookie can't add
    its own later)."""
    return opq.now() - (dev.get("created_at") or 0) < KEY_WINDOW


# ── q remote ──────────────────────────────────────────────────────────────────────────────────

def cli(args: list[str]) -> int:
    """q remote [status | on | off | devices | forget <n>]"""
    con = opq.db()
    sub = args[0] if args else "status"
    cfg = opq.config()
    if sub == "status":
        v = view(cfg)
        print(f"Phone link: {v['line']}")
        print(f"  next: {v['next']}")
        if v["state"] == "up":
            print(f"  {v['open']}")
        if v["kind"] == "tailscale" and v["tailscale"].get("installed"):
            print(f"  host {v['host'] or '?'} · owner {v['user'] or '?'} · forward {v['tailscale'].get('serve') or 'none'}")
        ds = devices(con)
        print(f"  {len(ds)} phone{'s' if len(ds) != 1 else ''}" + "".join(
            f"\n    {d['id']}. {d['name']} · first opened {time.strftime('%d %b %H:%M', time.localtime(d['created_at']))}"
            + (" · notifications" if d["push"] else "") + (" · fingerprint" if d["key"] else "") for d in ds))
        return 0
    if sub == "on":
        if kind(cfg) == "off" or (cfg.get("REMOTE") or "").strip().lower() not in ("tailscale", ""):
            opq.set_config("REMOTE", "tailscale")
        e = ensure(con, opq.config())
        if e["state"] != "up":
            opq.event(con, None, "remote", f"on, waiting: {e['line']}", opq.actor())
            print(f"Phone link: on, waiting. {e['line']} Next: {e['next']}")
            return 0 if e["state"] in ("absent", "logged-out", "no-https") else 1
        opq.event(con, None, "remote", f"on: {e['line'][4:]} → 127.0.0.1:{cfg.get('UI_PORT') or opq.DEFAULTS['UI_PORT']}", opq.actor())
        print(f"Phone link on: {e['line'][4:]} (your login {user()} only). Open it on a phone signed in to Tailscale as you: "
              "no code to type.")
        return 0
    if sub == "off":
        port = cfg.get("UI_PORT") or opq.DEFAULTS["UI_PORT"]
        if shutil.which("tailscale") and serve_target() == f"http://127.0.0.1:{port}":
            _run(serve_off_cmd())
        opq.set_config("REMOTE", "off")
        opq.event(con, None, "remote", "off", opq.actor())
        print("Phone link off: the dashboard answers on this computer only; it stays off until q remote on.")
        return 0
    if sub == "pair":
        print(f"No code needed any more: open {origin(cfg) or 'the phone link'} on a phone signed in to Tailscale as "
              f"{user(cfg) or 'you'}. (q remote status says where the link stands.)")
        return 0
    if sub == "devices":
        for d in devices(con):
            print(f"{d['id']}. {d['name']} · first opened {time.strftime('%d %b %H:%M', time.localtime(d['created_at']))}"
                  f" · last seen {opq.ago(d['last_seen'])} ago" + (" · notifications" if d["push"] else "") + (" · fingerprint" if d["key"] else ""))
        return 0
    if sub in ("forget", "unpair") and len(args) > 1:
        try:
            r = unpair(con, args[1], opq.actor())
        except ValueError as e:
            raise SystemExit(f"q remote: {e}")
        print(f"Forgot {r['id']}. {r['name']}: its notifications and fingerprint are gone. Still on your tailnet, it comes back as a "
              "new phone on its next visit; to shut it out, remove it from the tailnet in Tailscale's admin console.")
        return 0
    raise SystemExit("q remote: status | on | off | devices | forget <n>")
