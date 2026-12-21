"""opq_webauthn — the phone's fingerprint (#197): a step that goes live, writes data, sends a message, or hands over a
key, money or a delete is approved from the phone only with the phone's own fingerprint (or face) check, not a tap.

WebAuthn with the phone's platform authenticator, ES256, user verification required. The key is set up on the phone in the
first 15 minutes after it first opens the app (opq_remote.KEY_WINDOW): a stolen cookie can't add a key of its own later;
to set one up afterwards, forget the phone at the desk and open the app on it again. Each approval gets a fresh challenge bound to that one action
(approve #212, approve need 31), good for two minutes and once. At the desk none of this applies: the desk is trusted.

Standard library only (opq_crypto: a CBOR reader and an ECDSA P-256 check).
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets

import opq
import opq_crypto as C

FINGERPRINT_KINDS = ("production", "data", "send", "share", "credential", "payment", "delete")
CHALLENGE_TTL = 120
SCHEMA = """
CREATE TABLE IF NOT EXISTS device_keys (
  id INTEGER PRIMARY KEY,
  device_id INTEGER NOT NULL,
  cred_id TEXT UNIQUE NOT NULL,   -- base64url
  pub TEXT NOT NULL,              -- the public key, uncompressed, base64url
  sign_count INTEGER DEFAULT 0,
  created_at REAL,
  last_used REAL
);
"""


def ensure(con):
    con.executescript(SCHEMA)


def rp_origin(host: str) -> str:
    """The origin the phone's page runs at: https://<host> (OPQ_REMOTE_ORIGIN for the tests' plain-http browser)."""
    return os.environ.get("OPQ_REMOTE_ORIGIN") or f"https://{host}"


def needs_key(con, action: str, ident: str) -> list[str]:
    """The kinds among the steps this dashboard action would approve that need the fingerprint ([] for none)."""
    import opq_remote  # noqa: F401  (devices table)
    if action == "need-approve" and ident.isdigit():
        rows = con.execute("SELECT * FROM needs WHERE id=? AND status='open'", (int(ident),)).fetchall()
    elif action == "approve" and ident.isdigit():
        rows = con.execute("SELECT * FROM needs WHERE task_id=? AND status='open'", (int(ident),)).fetchall()
    else:
        return []
    return sorted({opq.need_kind(n) for n in rows} & set(FINGERPRINT_KINDS))


def keys_of(con, device_id: int) -> list:
    ensure(con)
    return con.execute("SELECT * FROM device_keys WHERE device_id=? ORDER BY id", (device_id,)).fetchall()


def challenge(con, device_id: int, purpose: str, host: str) -> dict:
    """A fresh challenge for this phone and this one purpose ("register", or "approve:212")."""
    c = secrets.token_bytes(32)
    opq.kv_set(con, f"wa_chal:{device_id}", json.dumps({"c": C.b64u(c), "p": purpose, "e": opq.now() + CHALLENGE_TTL}))
    return {"challenge": C.b64u(c), "rpId": host, "purpose": purpose, "timeout": CHALLENGE_TTL * 1000,
            "allow": [k["cred_id"] for k in keys_of(con, device_id)], "user": {"id": C.b64u(f"phone-{device_id}".encode()),
                                                                              "name": f"phone {device_id}"}}


def _take(con, device_id: int, purpose: str, got: str):
    raw = opq.kv_get(con, f"wa_chal:{device_id}")
    opq.kv_set(con, f"wa_chal:{device_id}", "")  # once, whatever happens
    try:
        d = json.loads(raw or "null")
    except ValueError:
        d = None
    if not d or d.get("e", 0) < opq.now() or d.get("p") != purpose or not hmac.compare_digest(d.get("c", ""), got or ""):
        raise ValueError("that fingerprint check is stale; try again")


def _client(cd: bytes, typ: str, origin: str) -> dict:
    d = json.loads(cd)
    if d.get("type") != typ:
        raise ValueError("not a fingerprint check")
    if d.get("origin") != origin:
        raise ValueError("a check from another page")
    return d


def _auth_data(ad: bytes, host: str) -> tuple[int, int]:
    """(flags, sign count) after checking the relying party and that the person was verified (fingerprint, face, PIN)."""
    if len(ad) < 37 or not hmac.compare_digest(ad[:32], hashlib.sha256(host.encode()).digest()):
        raise ValueError("a check for another site")
    flags = ad[32]
    if not flags & 0x01 or not flags & 0x04:
        raise ValueError("the phone didn't verify you (a fingerprint, face or PIN is needed)")
    return flags, int.from_bytes(ad[33:37], "big")


def register(con, device_id: int, host: str, resp: dict) -> dict:
    """Keep the key the phone just made: {clientDataJSON, attestationObject} (base64url), after checking it answers this
    phone's "register" challenge, for this site, with the person verified, and is an ES256 P-256 key."""
    ensure(con)
    cd, ao = C.unb64u(resp.get("clientDataJSON") or ""), C.unb64u(resp.get("attestationObject") or "")
    d = _client(cd, "webauthn.create", rp_origin(host))
    _take(con, device_id, "register", d.get("challenge"))
    att, _ = C.cbor(ao)
    ad = att.get("authData") if isinstance(att, dict) else None
    if not isinstance(ad, bytes):
        raise ValueError("no authenticator data")
    flags, count = _auth_data(ad, host)
    if not flags & 0x40:
        raise ValueError("no key in the answer")
    n = int.from_bytes(ad[53:55], "big")
    cred = ad[55:55 + n]
    cose, _ = C.cbor(ad, 55 + n)
    if cose.get(1) != 2 or cose.get(3) != -7 or cose.get(-1) != 1:
        raise ValueError("an ES256 (P-256) key is needed")
    pub = b"\x04" + cose[-2] + cose[-3]
    C.point_from(pub)
    con.execute("INSERT INTO device_keys(device_id, cred_id, pub, sign_count, created_at) VALUES (?,?,?,?,?)",
                (device_id, C.b64u(cred), C.b64u(pub), count, opq.now()))
    opq.event(con, None, "fingerprint", f"phone {device_id}: fingerprint set up", "operator (phone)")
    return {"cred_id": C.b64u(cred)}


def check(con, device_id: int, host: str, purpose: str, assertion: dict) -> bool:
    """An assertion {id, clientDataJSON, authenticatorData, signature} (base64url) for this phone's key, this purpose's
    challenge, this site, with the person verified. ValueError with why when it isn't."""
    ensure(con)
    k = con.execute("SELECT * FROM device_keys WHERE device_id=? AND cred_id=?", (device_id, str(assertion.get("id") or ""))).fetchone()
    if not k:
        raise ValueError("this phone's fingerprint isn't set up")
    cd, ad = C.unb64u(assertion.get("clientDataJSON") or ""), C.unb64u(assertion.get("authenticatorData") or "")
    d = _client(cd, "webauthn.get", rp_origin(host))
    _take(con, device_id, purpose, d.get("challenge"))
    _, count = _auth_data(ad, host)
    r, s = C.der_sig(C.unb64u(assertion.get("signature") or ""))
    if not C.verify(C.unb64u(k["pub"]), ad + hashlib.sha256(cd).digest(), r, s):
        raise ValueError("the fingerprint check doesn't match this phone's key")
    if count and k["sign_count"] and count <= k["sign_count"]:
        raise ValueError("that check was used before")
    con.execute("UPDATE device_keys SET sign_count=?, last_used=? WHERE id=?", (count, opq.now(), k["id"]))
    return True
