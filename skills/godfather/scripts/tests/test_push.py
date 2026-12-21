#!/usr/bin/env python3
"""#197: the phone's notifications (opq_push, opq_crypto) and its fingerprint (opq_webauthn). Against a throwaway queue, a
stand-in push service on 127.0.0.1 (it reads each message back the way a phone would), and a simulated authenticator:

  crypto        RFC 8291's worked example byte for byte; AES-GCM, ECDH and ECDSA against the `cryptography` package
                when it is installed
  keys          made once, mode 600; the VAPID header is a JWT that verifies with the public key, for the push service's
                origin, for 12 hours, with no personal address in it
  subscribing   push services only (https, a public name); one subscription per phone; malformed keys refused
  sending       encrypted for that phone alone (aes128gcm, TTL, Urgency); a gone subscription (410) is dropped; a forgotten
                phone gets nothing
  what sends    a plan (with a lock-screen Approve), a question, a step (production: urgent), done; nothing for "done except";
                the first look only marks where things stand; Varys's replies only when the app is closed and the
                operator is away or chatted from the phone lately
  q tell        the phone first; nothing when no phone and no Slack
  lock screen   the Approve token: once, signed here, a day, plans only; over HTTP it approves the plan
  fingerprint   set up in the phone's first minutes, verified (site, origin, the person verified, the challenge, the key,
                the counter); over HTTP a production step from the phone gets 428 with a challenge, then passes with it
Run: tests/sandbox.sh python3 tests/test_push.py (tests/run-unit.sh runs it in a sandbox)."""
from __future__ import annotations
import os as _o, pwd as _pw, sys as _s  # #430 home guard: tests write fake logins under HOME, so never a real one
_h, _sb = _o.path.realpath(_o.environ.get("HOME") or "/nonexistent"), _o.path.realpath(_o.environ.get("SANDBOX") or "/nonexistent")
if not _o.environ.get("SANDBOX") or not (_h + "/").startswith(_sb + "/") or _h == _o.path.realpath(_pw.getpwuid(_o.getuid()).pw_dir):
    raise SystemExit("REFUSING to run %s: it writes fake logins under HOME (%s). Run it in a sandbox: tests/sandbox.sh python3 %s (or tests/run-unit.sh <name>)" % (_s.argv[0], _h, _s.argv[0]))

import base64
import hashlib
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

T = Path(tempfile.mkdtemp())
os.environ.update(OPQ_DB=f"{T}/q.db", OPQ_STATE=f"{T}/state", OPQ_CONFIG=f"{T}/config", OPQ_DATA=str(T), OPQ_NO_KICK="1",
                  OPQ_PUSH_TEST="1", OPQ_NO_PUSH="1")
for k in ("OPQ_ROLE", "OPQ_TASK", "OPQ_SESSION", "OPQ_UNATTENDED"):
    os.environ.pop(k, None)
s = socket.socket()
s.bind(("127.0.0.1", 0))
UI_PORT = s.getsockname()[1]
s.close()
HOST, USER = "my-pc.tail1234.ts.net", "op@example.com"
Path(f"{T}/config").write_text(f"ACCOUNTS=main={T}/main\nUI_PORT={UI_PORT}\nPRESET=engineer\nREMOTE=tailscale\nREMOTE_HOST={HOST}\nREMOTE_USER={USER}\n")
(T / "godfather").mkdir()
S = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(S))
import opq  # noqa: E402
import opq_crypto as C  # noqa: E402
import opq_push  # noqa: E402
import opq_remote  # noqa: E402
import opq_webauthn as W  # noqa: E402

fails = 0


def check(name, ok, detail=None):
    global fails
    if ok:
        print(f"ok   {name}")
    else:
        fails += 1
        print(f"FAIL {name}: {detail!r}")


# ── crypto ────────────────────────────────────────────────────────────────────────────────────
u = C.unb64u
as_priv = int.from_bytes(u("yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw"), "big")
ua_pub = u("BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4")
ua_priv = int.from_bytes(u("q1dXpw3UpT5VOmu_cf_v6ih07Aems3njxI-JWgLcM94"), "big")
want = ("DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A_yl95b"
        "Qpu6cVPTpK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN")
got = C.b64u(C.webpush_encrypt(b"When I grow up, I want to be a watermelon", ua_pub, u("BTBZMqHH6r4Tts7J_aSIgg"), as_priv, u("DGv6ra1nlYgDCS1FRnbzlw")))
check("RFC 8291's worked example, byte for byte", got == want, got)
check("… and it reads back", C.webpush_decrypt(u(want), ua_priv, u("BTBZMqHH6r4Tts7J_aSIgg")) == b"When I grow up, I want to be a watermelon")
try:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives import hashes, serialization as ser
    from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature, encode_dss_signature
    ok = True
    for n in (0, 1, 16, 33, 500):
        k, iv, pt = os.urandom(16), os.urandom(12), os.urandom(n)
        ok &= C.aes_gcm_encrypt(k, iv, pt, b"x") == AESGCM(k).encrypt(iv, pt, b"x")
    check("AES-128-GCM matches the cryptography package", ok)
    d, pub = C.keypair()
    other = ec.generate_private_key(ec.SECP256R1())
    kk = ec.derive_private_key(d, ec.SECP256R1())
    check("ECDH matches", C.ecdh(d, other.public_key().public_bytes(ser.Encoding.X962, ser.PublicFormat.UncompressedPoint))
          == other.exchange(ec.ECDH(), kk.public_key()))
    sig = C.sign(d, b"hello")
    try:
        kk.public_key().verify(encode_dss_signature(int.from_bytes(sig[:32], "big"), int.from_bytes(sig[32:], "big")), b"hello", ec.ECDSA(hashes.SHA256()))
        check("an ES256 signature made here verifies there", True)
    except Exception as e:  # noqa: BLE001
        check("an ES256 signature made here verifies there", False, e)
    der = kk.sign(b"hi", ec.ECDSA(hashes.SHA256()))
    check("one made there verifies here (DER read)", C.verify(pub, b"hi", *C.der_sig(der)) and not C.verify(pub, b"ho", *C.der_sig(der)))
except ImportError:
    print("skip the cryptography package isn't installed: RFC 8291's example covers the crypto")

# ── keys and VAPID ────────────────────────────────────────────────────────────────────────────
k = opq_push.keys()
check("the keys are made once, mode 600", (opq_push.KEY_FILE.stat().st_mode & 0o777, opq_push.keys()["pub"]) == (0o600, k["pub"]))
check("the public key is a P-256 point", C.point_from(C.unb64u(opq_push.public_key())) is not None)
hdr = opq_push.vapid_header("https://fcm.googleapis.com/fcm/send/abc")
m = re.match(r"vapid t=([^,]+), k=(.+)$", hdr)
jwt, kpub = m.group(1), m.group(2)
h_, b_, sg = jwt.split(".")
claims = json.loads(C.unb64u(b_))
check("VAPID: the JWT verifies with the public key", C.verify(C.unb64u(kpub), f"{h_}.{b_}".encode(), int.from_bytes(C.unb64u(sg)[:32], "big"),
                                                             int.from_bytes(C.unb64u(sg)[32:], "big")))
check("VAPID: for the push service's origin, 12 hours, the link's address as the subject (no email)",
      (claims["aud"], 11 * 3600 < claims["exp"] - time.time() <= 12 * 3600, claims["sub"]), ("https://fcm.googleapis.com", True, f"https://{HOST}"))

# ── a stand-in push service ───────────────────────────────────────────────────────────────────
GOT, STATUS = [], {"code": 201}


class Push(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        GOT.append({"path": self.path, "headers": dict(self.headers), "body": body})
        self.send_response(410 if self.path.endswith("/gone") else STATUS["code"])
        self.end_headers()


push_srv = ThreadingHTTPServer(("127.0.0.1", 0), Push)
threading.Thread(target=push_srv.serve_forever, daemon=True).start()
PUSH = f"http://127.0.0.1:{push_srv.server_address[1]}"

con = opq.db()
opq_push.ensure(con)
W.ensure(con)


def phone(name="Pixel 9"):
    """A paired phone with a browser subscription of its own: (device id, the browser's private key, auth)."""
    con.execute("INSERT INTO devices(name, secret, csrf, created_at, last_seen) VALUES (?,?,?,?,?)", (name, "x", "y", opq.now(), opq.now()))
    did = con.execute("SELECT max(id) FROM devices").fetchone()[0]
    d, pub = C.keypair()
    auth = os.urandom(16)
    opq_push.subscribe(con, did, {"endpoint": f"{PUSH}/push/{did}", "keys": {"p256dh": C.b64u(pub), "auth": C.b64u(auth)}})
    return did, d, auth


def read(i, d, auth):
    return json.loads(C.webpush_decrypt(GOT[i]["body"], d, auth))


for bad, why in (("https://10.0.0.5/x", "an address"), ("https://localhost/x", "localhost"), ("http://fcm.googleapis.com/x", "plain http"),
                 ("https://printer.local/x", "a LAN name")):
    try:
        os.environ.pop("OPQ_PUSH_TEST")
        opq_push.subscribe(con, 99, {"endpoint": bad, "keys": {"p256dh": opq_push.public_key(), "auth": C.b64u(os.urandom(16))}})
        check(f"subscribing: {why} is refused", False)
    except ValueError:
        check(f"subscribing: {why} is refused", True)
    finally:
        os.environ["OPQ_PUSH_TEST"] = "1"
try:
    opq_push.subscribe(con, 99, {"endpoint": f"{PUSH}/x", "keys": {"p256dh": "AAAA", "auth": "BBBB"}})
    check("subscribing: malformed keys are refused", False)
except ValueError:
    check("subscribing: malformed keys are refused", True)

did, dkey, dauth = phone()
n = opq_push.notify(con, "test", "Hello", "World", "/m", "t1", 5, [{"action": "open", "title": "Open"}])
check("a notification reaches the phone's push service", (n, len(GOT)), (1, 1))
hd = GOT[0]["headers"]
check("… encrypted (aes128gcm), with TTL, Urgency and the VAPID header", (hd.get("Content-Encoding"), "TTL" in hd, hd.get("Urgency"),
                                                                        hd.get("Authorization", "").startswith("vapid t=")), ("aes128gcm", True, "normal", True))
check("… and only that phone reads it", read(0, dkey, dauth)["title"] == "Hello" and b"World" not in GOT[0]["body"])
did2, dkey2, dauth2 = phone("Second")
d_new, p_new = C.keypair()
a_new = os.urandom(16)
opq_push.subscribe(con, did2, {"endpoint": f"{PUSH}/push/{did2}b", "keys": {"p256dh": C.b64u(p_new), "auth": C.b64u(a_new)}})
check("one subscription per phone (a new one replaces it)", con.execute("SELECT count(*) FROM push_subs WHERE device_id=?", (did2,)).fetchone()[0] == 1)
con.execute("UPDATE devices SET unpaired_at=? WHERE id=?", (opq.now(), did2))
GOT.clear()
opq_push.notify(con, "test", "Only paired", "")
check("an unpaired phone gets nothing", [g["path"] for g in GOT] == [f"/push/{did}"], [g["path"] for g in GOT])
did3, _, _ = phone("Gone")
con.execute("UPDATE push_subs SET endpoint=? WHERE device_id=?", (f"{PUSH}/push/gone", did3))
opq_push.notify(con, "test", "x", "")
check("a subscription the push service says is gone (410) is dropped", not con.execute("SELECT 1 FROM push_subs WHERE device_id=?", (did3,)).fetchone())

# ── what sends one ────────────────────────────────────────────────────────────────────────────


class FakeChat:
    rows: list = []

    def lines(self, since=None, limit=150):
        return self.rows[-limit:] if limit else self.rows


fc = FakeChat()
opq.kv_set(con, "push_last_event", "")
con.execute("DELETE FROM kv WHERE k IN ('push_last_event','push_last_reply')")
GOT.clear()
check("the first look only marks where things stand", opq_push.tick(con, fc) == 0 and not GOT)


def task(title, status, **kw):
    tid = con.execute("INSERT INTO tasks(title, body, status, created_at, updated_at, size, plan_summary) VALUES (?,?,?,?,?,?,?)",
                      (title, title, status, opq.now(), opq.now(), kw.get("size", "S"), kw.get("summary", ""))).lastrowid
    return tid


t_plan = task("Weekly usage chart", "plan_ready", summary="Mockups: page:x\nWhat: One chart of active users by region, each Monday\nWhy: …")
opq.event(con, t_plan, "planned", "x")
t_q = task("Flaky checkout test", "parked")
con.execute("UPDATE tasks SET card=? WHERE id=?", (json.dumps({"question": {"ask": "Skip the test on CI until fixed?", "options": ["Skip", "Keep"]}}), t_q))
opq.event(con, t_q, "parked", "a question")
t_n = task("CDN move", "parked")
con.execute("INSERT INTO needs(task_id, session, category, action, status, created_at, kind, ask) VALUES (?,?,?,?,?,?,?,?)",
            (t_n, "w", "production", "production: switch the CDN flag", "open", opq.now(), "production", "Switch the CDN flag on staging"))
opq.event(con, t_n, "parked", "done except 1 operator-only step(s)")
opq.event(con, t_n, "need", "production: switch the CDN flag")
t_d = task("Export the report", "done")
opq.event(con, t_d, "done", "The report exports to CSV each month")
opq.event(con, t_d, "step", "something else")
GOT.clear()
sent = opq_push.tick(con, fc)
pays = [read(i, dkey, dauth) for i in range(len(GOT))]
titles = [p["title"] for p in pays]
check("a plan, a question, a step and a done each send one (\"done except\" none, a step event none)", sent == 4 and len(pays) == 4, titles)
plan = next((p for p in pays if p["kind"] == "plan"), {})
check("the plan: its title, the plan's What line, Approve and Open, a token", (plan.get("title"), plan.get("body", "").startswith("One chart"),
      [a["action"] for a in plan.get("actions", [])], bool(plan.get("act"))), (f"Plan ready: #{t_plan} Weekly usage chart", True, ["approve", "open"], True))
q_ = next((p for p in pays if p["kind"] == "question"), {})
check("the question: its ask", (q_.get("title"), q_.get("body")), (f"Question on #{t_q}", "Skip the test on CI until fixed?"))
nd = next((p for p in pays if p["kind"] == "need"), {})
check("the step: its kind and ask, opens the app (no lock-screen approve)", (nd.get("title"), nd.get("body"), [a["action"] for a in nd.get("actions", [])]),
      (f"#{t_n} needs your OK: production", "Switch the CDN flag on staging", ["open"]))
check("… a production step is urgent", GOT[pays.index(nd)]["headers"].get("Urgency") == "high")
dn = next((p for p in pays if p["kind"] == "done"), {})
check("done: its outcome", (dn.get("title"), dn.get("body")), (f"Done: #{t_d} Export the report", "The report exports to CSV each month"))
GOT.clear()
check("a second look sends nothing new", opq_push.tick(con, fc) == 0 and not GOT)

# replies
fc.rows = [{"id": "r1", "role": "godfather", "text": "Morning."}]
opq_push.tick(con, fc)
GOT.clear()
fc.rows = fc.rows + [{"id": "u2", "role": "you", "text": "status?"}, {"id": "r2", "role": "godfather", "text": "Two tasks run; one plan waits."}]
opq.kv_set(con, "phone_chat_at", opq.now() - 3600)
real_presence = opq.presence
opq.presence = lambda: ("present", "typed recently")
opq_push.tick(con, fc)
check("a reply while the operator is at the desk (no phone chat lately): no notification", not GOT)
fc.rows = fc.rows + [{"id": "r3", "role": "godfather", "text": "Done with #12."}]
opq.kv_set(con, "phone_chat_at", opq.now())
opq_push.STREAMS["n"] = 1
opq_push.tick(con, fc)
check("a reply while the app is open (its stream): no notification", not GOT)
opq_push.STREAMS["n"] = 0
fc.rows = fc.rows + [{"id": "r4", "role": "godfather", "text": "Two things. First: the CDN move waits for you."}]
opq_push.tick(con, fc)
check("a reply after chatting from the phone, the app closed: a notification with the reply",
      len(GOT) == 1 and read(0, dkey, dauth)["body"].startswith("Two things.") and read(0, dkey, dauth)["tag"] == "gf-reply", len(GOT))
GOT.clear()
opq.kv_set(con, "phone_chat_at", 0)
opq.presence = lambda: ("away", "screen locked")
fc.rows = fc.rows + [{"id": "r5", "role": "godfather", "text": "#15 is done."}]
opq_push.tick(con, fc)
check("a reply while the operator is away: a notification", len(GOT) == 1)
opq.presence = real_presence

# q tell
GOT.clear()
check("q tell goes to the phone first", opq.tell_operator("Back at 5") == "phone" and read(0, dkey, dauth)["body"] == "Back at 5")
con.execute("DELETE FROM push_subs")
check("… with no phone (and no Slack bot) it says so", opq.tell_operator("x") == "")

# ── the lock screen's Approve ─────────────────────────────────────────────────────────────────
tok = opq_push.act_token(con, t_plan)
check("a lock-screen token approves once", opq_push.use_act(con, tok)["t"] == t_plan)
for bad, why in ((tok, "used twice"), (tok[:-2] + "xx", "tampered"),):
    try:
        opq_push.use_act(con, bad)
        check(f"a lock-screen token {why} is refused", False)
    except ValueError:
        check(f"a lock-screen token {why} is refused", True)
real_now = opq.now
opq.now = lambda: real_now() - 2 * 86400
old = opq_push.act_token(con, t_plan)
opq.now = real_now
try:
    opq_push.use_act(con, old)
    check("a lock-screen token older than a day is refused", False)
except ValueError as e:
    check("a lock-screen token older than a day is refused", "older than a day" in str(e), str(e))

# ── the fingerprint (a simulated authenticator) ───────────────────────────────────────────────


def cbor_enc(v) -> bytes:
    def head(major, n):
        if n < 24:
            return bytes([major << 5 | n])
        for ai, size in ((24, 1), (25, 2), (26, 4), (27, 8)):
            if n < 1 << (8 * size):
                return bytes([major << 5 | ai]) + n.to_bytes(size, "big")
    if isinstance(v, bool):
        return b"\xf5" if v else b"\xf4"
    if isinstance(v, int):
        return head(0, v) if v >= 0 else head(1, -1 - v)
    if isinstance(v, bytes):
        return head(2, len(v)) + v
    if isinstance(v, str):
        return head(3, len(v.encode())) + v.encode()
    if isinstance(v, dict):
        return head(5, len(v)) + b"".join(cbor_enc(k) + cbor_enc(x) for k, x in v.items())
    raise TypeError(v)


def der(r, s_):
    def i(x):
        b = x.to_bytes(32, "big").lstrip(b"\0") or b"\0"
        b = b"\0" + b if b[0] & 0x80 else b
        return b"\x02" + bytes([len(b)]) + b
    body = i(r) + i(s_)
    return b"\x30" + bytes([len(body)]) + body


class Authenticator:
    def __init__(self):
        self.d, self.pub = C.keypair()
        self.cred = os.urandom(16)
        self.count = 0

    def ad(self, flags, attested=False):
        self.count += 1
        a = hashlib.sha256(HOST.encode()).digest() + bytes([flags]) + self.count.to_bytes(4, "big")
        if attested:
            pt = C.point_from(self.pub)
            cose = cbor_enc({1: 2, 3: -7, -1: 1, -2: pt[0].to_bytes(32, "big"), -3: pt[1].to_bytes(32, "big")})
            a += b"\0" * 16 + len(self.cred).to_bytes(2, "big") + self.cred + cose
        return a

    def create(self, chal, origin=None, flags=0x45):
        cd = json.dumps({"type": "webauthn.create", "challenge": chal, "origin": origin or f"https://{HOST}"}).encode()
        return {"clientDataJSON": C.b64u(cd), "attestationObject": C.b64u(cbor_enc({"fmt": "none", "attStmt": {}, "authData": self.ad(flags, True)}))}

    def get(self, chal, origin=None, flags=0x05, count=None):
        cd = json.dumps({"type": "webauthn.get", "challenge": chal, "origin": origin or f"https://{HOST}"}).encode()
        a = self.ad(flags)
        if count is not None:
            a = a[:33] + count.to_bytes(4, "big")
        sig = C.sign(self.d, a + hashlib.sha256(cd).digest())
        return {"id": C.b64u(self.cred), "clientDataJSON": C.b64u(cd), "authenticatorData": C.b64u(a),
                "signature": C.b64u(der(int.from_bytes(sig[:32], "big"), int.from_bytes(sig[32:], "big")))}


def raises(f) -> str:
    try:
        f()
        return ""
    except ValueError as e:
        return str(e)


auth_ = Authenticator()
ch = W.challenge(con, did, "register", HOST)
check("register: a key made without the person verified is refused", "verify" in raises(lambda: W.register(con, did, HOST, auth_.create(ch["challenge"], flags=0x41))))
ch = W.challenge(con, did, "register", HOST)
check("register: one from another page is refused", "another page" in raises(lambda: W.register(con, did, HOST, auth_.create(ch["challenge"], origin="https://evil.example"))))
ch = W.challenge(con, did, "register", HOST)
W.register(con, did, HOST, auth_.create(ch["challenge"]))
check("register: the phone's key is kept", len(W.keys_of(con, did)) == 1)
ch = W.challenge(con, did, "approve:7", HOST)
check("a check for the challenge's own purpose passes", W.check(con, did, HOST, "approve:7", auth_.get(ch["challenge"])))
ch = W.challenge(con, did, "approve:7", HOST)
check("… a challenge is good for its purpose only", "stale" in raises(lambda: W.check(con, did, HOST, "approve:8", auth_.get(ch["challenge"]))))
check("… and only once", "stale" in raises(lambda: W.check(con, did, HOST, "approve:7", auth_.get(ch["challenge"]))))
ch = W.challenge(con, did, "approve:7", HOST)
check("… without the person verified it is refused", "verify" in raises(lambda: W.check(con, did, HOST, "approve:7", auth_.get(ch["challenge"], flags=0x01))))
ch = W.challenge(con, did, "approve:7", HOST)
g = auth_.get(ch["challenge"])
g["signature"] = auth_.get("x")["signature"]
check("… a signature over something else is refused", "doesn't match" in raises(lambda: W.check(con, did, HOST, "approve:7", g)))
ch = W.challenge(con, did, "approve:7", HOST)
check("… a replayed counter is refused", "used before" in raises(lambda: W.check(con, did, HOST, "approve:7", auth_.get(ch["challenge"], count=1))))
other = Authenticator()
ch = W.challenge(con, did, "approve:7", HOST)
check("… another authenticator's key is refused", "isn't set up" in raises(lambda: W.check(con, did, HOST, "approve:7", other.get(ch["challenge"]))))
check("which steps need it: production yes, a question no", (W.needs_key(con, "approve", str(t_n)), W.needs_key(con, "approve", str(t_q)),
                                                              W.needs_key(con, "answer", str(t_n))), (["production"], [], []))

# ── over HTTP, through the link ───────────────────────────────────────────────────────────────
srv = subprocess.Popen([sys.executable, str(S / "godfather-ui")], env=os.environ.copy(), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def call(path, body=None, token=None, cookie=None, host=HOST, extra=None):
    hd = {"Host": host, "Tailscale-User-Login": USER}
    if cookie:
        hd["Cookie"] = cookie
    if body is not None:
        hd["Content-Type"] = "application/json"
        if token:
            hd["X-Varys-Token"] = token
    hd.update(extra or {})
    req = urllib.request.Request(f"http://127.0.0.1:{UI_PORT}{path}", data=json.dumps(body).encode() if body is not None else None,
                                 headers=hd, method="POST" if body is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, json.loads(r.read() or b"{}"), r.headers
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}"), e.headers


try:
    for _ in range(80):
        try:
            if call("/api/health", host="localhost")[0] == 200:
                break
        except (urllib.error.URLError, ConnectionError):
            time.sleep(0.25)
    desk_tok = opq.UI_TOKEN_FILE.read_text().strip()
    # the phone's first page through the link: the owner's login is the key (no code); its cookie comes with the page
    with urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{UI_PORT}/m", headers={
            "Host": HOST, "Tailscale-User-Login": USER, "User-Agent": "Mozilla/5.0 (Linux; Android 15; Test phone)"}), timeout=60) as r:
        cookie = r.headers.get("Set-Cookie").split(";")[0]
    pid = int(cookie.split("=")[1].split(".")[0])
    ptok = con.execute("SELECT csrf FROM devices WHERE id=?", (pid,)).fetchone()[0]
    # its subscription, through the API
    d4, p4 = C.keypair()
    a4 = os.urandom(16)
    st, j, _ = call("/api/push/sub", {"subscription": {"endpoint": f"{PUSH}/push/http", "keys": {"p256dh": C.b64u(p4), "auth": C.b64u(a4)}}}, ptok, cookie)
    check("HTTP: the phone subscribes", st == 200, j)
    hello = call("/api/m/hello", cookie=cookie)[1]
    check("HTTP: hello says notifications are on", hello["push"]["on"], hello)
    GOT.clear()
    st, j, _ = call("/api/push/test", {}, ptok, cookie)
    check("HTTP: Send a test reaches it", st == 200 and len(GOT) == 1 and read(0, d4, a4)["kind"] == "test", (st, j))
    # a production step from the phone: 428 with a challenge, no key yet → says so
    st, j, _ = call("/api/act", {"action": "approve", "id": t_n}, ptok, cookie)
    check("HTTP: approving a production step with no fingerprint set up: 428, approve it at the computer",
          st == 428 and j.get("fingerprint") is None and "computer" in j.get("error", ""), (st, j))
    au = Authenticator()
    st, ch, _ = call("/api/webauthn/challenge", {"purpose": "register"}, ptok, cookie)
    st, j, _ = call("/api/webauthn/register", {"response": au.create(ch["challenge"])}, ptok, cookie)
    check("HTTP: the fingerprint is set up in the phone's first minutes", st == 200, j)
    st, j, _ = call("/api/webauthn/challenge", {"purpose": "register"}, ptok, cookie)
    check("HTTP: … once (a second key is refused)", st == 409, j)
    st, j, _ = call("/api/act", {"action": "approve", "id": t_n}, ptok, cookie)
    fp = j.get("fingerprint") or {}
    check("HTTP: approving the production step: 428 with a challenge for this action", st == 428 and fp.get("purpose") == f"approve:{t_n}"
          and fp.get("rpId") == HOST and fp.get("allow") == [C.b64u(au.cred)], (st, j))
    check("HTTP: … nothing was approved yet", con.execute("SELECT status FROM needs WHERE task_id=?", (t_n,)).fetchone()[0] == "open")
    key = base64.urlsafe_b64encode(json.dumps(au.get(fp["challenge"])).encode()).decode().rstrip("=")
    st, j, _ = call("/api/act", {"action": "approve", "id": t_n}, ptok, cookie, extra={"X-Varys-Key": key})
    check("HTTP: with the fingerprint it goes through (q approve ran)", con.execute("SELECT status FROM needs WHERE task_id=?", (t_n,)).fetchone()[0] == "approved", (st, j))
    st, j, _ = call("/api/act", {"action": "approve", "id": t_n}, ptok, cookie, extra={"X-Varys-Key": key})
    check("HTTP: the same fingerprint check can't be used again", st in (403, 409, 428) and st != 200, (st, j))
    # the desk needs none
    t_n2 = task("Another step", "parked")
    con.execute("INSERT INTO needs(task_id, session, category, action, status, created_at, kind) VALUES (?,?,?,?,?,?,?)",
                (t_n2, "w", "production", "production: x", "open", opq.now(), "production"))
    st, j, _ = call("/api/act", {"action": "approve", "id": t_n2}, desk_tok, host="localhost")
    check("HTTP: at the desk a production step needs no fingerprint", st != 428 and con.execute("SELECT status FROM needs WHERE task_id=?", (t_n2,)).fetchone()[0] == "approved", (st, j))
    # the lock screen's Approve, as the service worker sends it (the cookie, no page token)
    t_p2 = task("Plan from the lock screen", "plan_ready")
    tok = opq_push.act_token(con, t_p2)
    st, j, _ = call("/api/push/act", {"token": tok}, cookie=cookie)
    check("HTTP: the lock screen's Approve approves the plan", st == 200 and con.execute("SELECT status FROM tasks WHERE id=?", (t_p2,)).fetchone()[0] == "ready", (st, j))
    st, j, _ = call("/api/push/act", {"token": tok}, cookie=cookie)
    check("HTTP: … once", st == 400 and "already" in j.get("error", ""), (st, j))
    st, j, _ = call("/api/push/act", {"token": opq_push.act_token(con, t_p2)})
    check("HTTP: … and never without the phone's cookie", st == 403, (st, j))
finally:
    srv.terminate()
    srv.wait(5)
    push_srv.shutdown()

print(f"{fails} failure(s)" if fails else "push and fingerprint ok")
sys.exit(1 if fails else 0)
