"""opq_crypto — the little cryptography the phone app needs (#197), in the standard library only, as the rest of Varys:

  Web Push (RFC 8291 / 8188 / 8292): ECDH on P-256, HKDF-SHA-256, AES-128-GCM, and an ES256 signature for VAPID.
  The fingerprint (WebAuthn, ES256): a CBOR reader for the authenticator's data and an ECDSA P-256 check.

Small and plain rather than fast: a notification or a fingerprint is a few milliseconds of work. Signatures use RFC 6979's
deterministic nonce, so no random nonce can leak the key. tests/test_push.py checks it against RFC 8291's worked example
and, where the `cryptography` package is installed, against it.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import struct

# ── base64url ─────────────────────────────────────────────────────────────────────────────────

def b64u(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def unb64u(s: str) -> bytes:
    s = (s or "").strip()
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


# ── P-256 ─────────────────────────────────────────────────────────────────────────────────────

P = 0xffffffff00000001000000000000000000000000ffffffffffffffffffffffff
A = P - 3
B = 0x5ac635d8aa3a93e7b3ebbd55769886bc651d06b0cc53b0f63bce3c3e27d2604b
N = 0xffffffff00000000ffffffffffffffffbce6faada7179e84f3b9cac2fc632551
G = (0x6b17d1f2e12c4247f8bce6e563a440f277037d812deb33a0f4a13945d898c296,
     0x4fe342e2fe1a7f9b8ee7eb4a7c0f9e162bce33576b315ececbb6406837bf51f5)


def _on_curve(pt) -> bool:
    x, y = pt
    return 0 <= x < P and 0 <= y < P and (y * y - (x * x * x + A * x + B)) % P == 0


def _jdouble(p):
    x, y, z = p
    if y == 0 or z == 0:
        return (0, 1, 0)
    yy = y * y % P
    s = 4 * x * yy % P
    zz = z * z % P
    m = 3 * (x - zz) * (x + zz) % P  # a = -3
    x3 = (m * m - 2 * s) % P
    return x3, (m * (s - x3) - 8 * yy * yy) % P, 2 * y * z % P


def _jadd(p, q):
    if p[2] == 0:
        return q
    if q[2] == 0:
        return p
    x1, y1, z1 = p
    x2, y2, z2 = q
    z1z1, z2z2 = z1 * z1 % P, z2 * z2 % P
    u1, u2 = x1 * z2z2 % P, x2 * z1z1 % P
    s1, s2 = y1 * z2 * z2z2 % P, y2 * z1 * z1z1 % P
    if u1 == u2:
        return _jdouble(p) if s1 == s2 else (0, 1, 0)
    h, r = (u2 - u1) % P, (s2 - s1) % P
    hh = h * h % P
    hhh = h * hh % P
    v = u1 * hh % P
    x3 = (r * r - hhh - 2 * v) % P
    return x3, (r * (v - x3) - s1 * hhh) % P, h * z1 * z2 % P


def _affine(p):
    if p[2] == 0:
        return None
    zi = pow(p[2], -1, P)
    zi2 = zi * zi % P
    return p[0] * zi2 % P, p[1] * zi2 * zi % P


def mul(k: int, pt=G):
    """k·pt (affine in, affine out; None for the point at infinity)."""
    r, q = (0, 1, 0), (pt[0], pt[1], 1)
    for bit in bin(k % N)[2:]:
        r = _jdouble(r)
        if bit == "1":
            r = _jadd(r, q)
    return _affine(r)


def _add(p1, p2):
    return _affine(_jadd((p1[0], p1[1], 1), (p2[0], p2[1], 1)))


def point_bytes(pt) -> bytes:
    """The uncompressed form, 0x04 ‖ x ‖ y (65 bytes)."""
    return b"\x04" + pt[0].to_bytes(32, "big") + pt[1].to_bytes(32, "big")


def point_from(b: bytes):
    """A point from its uncompressed form; ValueError when it isn't one on the curve."""
    if len(b) != 65 or b[0] != 4:
        raise ValueError("not an uncompressed P-256 point")
    pt = (int.from_bytes(b[1:33], "big"), int.from_bytes(b[33:], "big"))
    if not _on_curve(pt):
        raise ValueError("not on P-256")
    return pt


def keypair() -> tuple[int, bytes]:
    """(private scalar, public key's uncompressed bytes)."""
    d = secrets.randbelow(N - 1) + 1
    return d, point_bytes(mul(d))


def ecdh(d: int, peer: bytes) -> bytes:
    """The shared secret: the x of d·peer, 32 bytes."""
    s = mul(d, point_from(peer))
    if s is None:
        raise ValueError("bad peer key")
    return s[0].to_bytes(32, "big")


def _bits2int(b: bytes) -> int:
    return int.from_bytes(b, "big") >> max(0, len(b) * 8 - 256)


def _rfc6979_k(d: int, h1: bytes) -> int:
    x, h = d.to_bytes(32, "big"), (_bits2int(h1) % N).to_bytes(32, "big")
    v, k = b"\x01" * 32, b"\x00" * 32
    k = hmac.new(k, v + b"\x00" + x + h, hashlib.sha256).digest()
    v = hmac.new(k, v, hashlib.sha256).digest()
    k = hmac.new(k, v + b"\x01" + x + h, hashlib.sha256).digest()
    v = hmac.new(k, v, hashlib.sha256).digest()
    while True:
        v = hmac.new(k, v, hashlib.sha256).digest()
        t = int.from_bytes(v, "big")
        if 1 <= t < N:
            return t
        k = hmac.new(k, v + b"\x00", hashlib.sha256).digest()
        v = hmac.new(k, v, hashlib.sha256).digest()


def sign(d: int, msg: bytes) -> bytes:
    """ES256: an ECDSA P-256 / SHA-256 signature of msg, as JWS wants it (r ‖ s, 64 bytes)."""
    h1 = hashlib.sha256(msg).digest()
    z = _bits2int(h1) % N
    while True:
        k = _rfc6979_k(d, h1)
        r = mul(k)[0] % N
        s = pow(k, -1, N) * (z + r * d) % N
        if r and s:
            return r.to_bytes(32, "big") + s.to_bytes(32, "big")
        h1 = hashlib.sha256(h1).digest()  # never in practice


def verify(pub, msg: bytes, r: int, s: int) -> bool:
    """An ECDSA P-256 / SHA-256 signature (r, s) of msg by the public point pub (an (x, y) pair or 65 bytes)."""
    if isinstance(pub, (bytes, bytearray)):
        pub = point_from(bytes(pub))
    if not (1 <= r < N and 1 <= s < N) or not _on_curve(pub):
        return False
    z = _bits2int(hashlib.sha256(msg).digest()) % N
    w = pow(s, -1, N)
    p1, p2 = mul(z * w % N), mul(r * w % N, pub)
    if p1 is None or p2 is None:
        pt = p1 or p2
    else:
        pt = _add(p1, p2)
    return pt is not None and pt[0] % N == r


def der_sig(b: bytes) -> tuple[int, int]:
    """(r, s) from a DER ECDSA signature (what a WebAuthn authenticator gives); ValueError if malformed."""
    def read_int(i):
        if b[i] != 0x02:
            raise ValueError("bad DER")
        n = b[i + 1]
        return int.from_bytes(b[i + 2:i + 2 + n], "big"), i + 2 + n
    if len(b) < 8 or b[0] != 0x30 or b[1] != len(b) - 2:
        raise ValueError("bad DER")
    r, i = read_int(2)
    s, i = read_int(i)
    if i != len(b):
        raise ValueError("bad DER")
    return r, s


# ── HKDF ──────────────────────────────────────────────────────────────────────────────────────

def hkdf(salt: bytes, ikm: bytes, info: bytes, length: int) -> bytes:
    prk = hmac.new(salt, ikm, hashlib.sha256).digest()
    out, t, i = b"", b"", 1
    while len(out) < length:
        t = hmac.new(prk, t + info + bytes([i]), hashlib.sha256).digest()
        out += t
        i += 1
    return out[:length]


# ── AES-128-GCM ───────────────────────────────────────────────────────────────────────────────

def _sbox():
    s, p, q = [0] * 256, 1, 1
    while True:  # the multiplicative inverse by walking generator 3, then the affine map
        p = (p ^ (p << 1) ^ (0x1B if p & 0x80 else 0)) & 0xFF
        q ^= q << 1
        q ^= q << 2
        q ^= q << 4
        q &= 0xFF
        if q & 0x80:
            q ^= 0x09
        x = q ^ (((q << 1) | (q >> 7)) & 0xFF) ^ (((q << 2) | (q >> 6)) & 0xFF) ^ (((q << 3) | (q >> 5)) & 0xFF) \
            ^ (((q << 4) | (q >> 4)) & 0xFF)
        s[p] = x ^ 0x63
        if p == 1:
            break
    s[0] = 0x63
    return s


SBOX = _sbox()


def _xt(a: int) -> int:
    return ((a << 1) ^ 0x1B) & 0xFF if a & 0x80 else a << 1


def _expand(key: bytes) -> list[list[int]]:
    w = [list(key[i:i + 4]) for i in range(0, 16, 4)]
    rcon = 1
    for i in range(4, 44):
        t = list(w[i - 1])
        if i % 4 == 0:
            t = [SBOX[b] for b in t[1:] + t[:1]]
            t[0] ^= rcon
            rcon = _xt(rcon)
        w.append([a ^ b for a, b in zip(w[i - 4], t)])
    return [sum(w[r * 4:r * 4 + 4], []) for r in range(11)]


def _block(rk, blk: bytes) -> bytes:
    s = [a ^ b for a, b in zip(blk, rk[0])]
    for rnd in range(1, 11):
        s = [SBOX[b] for b in s]
        s = [s[(i + 4 * (i % 4)) % 16] for i in range(16)]  # shift rows (column-major state)
        if rnd != 10:
            m = []
            for c in range(4):
                a = s[c * 4:c * 4 + 4]
                t = a[0] ^ a[1] ^ a[2] ^ a[3]
                m += [a[0] ^ t ^ _xt(a[0] ^ a[1]), a[1] ^ t ^ _xt(a[1] ^ a[2]),
                      a[2] ^ t ^ _xt(a[2] ^ a[3]), a[3] ^ t ^ _xt(a[3] ^ a[0])]
            s = m
        s = [a ^ b for a, b in zip(s, rk[rnd])]
    return bytes(s)


_R = 0xE1 << 120


def _gmul(x: int, y: int) -> int:
    z, v = 0, y
    for i in range(127, -1, -1):
        if (x >> i) & 1:
            z ^= v
        v = (v >> 1) ^ _R if v & 1 else v >> 1
    return z


def _ghash(h: int, aad: bytes, ct: bytes) -> int:
    y = 0
    for data in (aad, ct):
        for i in range(0, len(data), 16):
            y = _gmul(y ^ int.from_bytes(data[i:i + 16].ljust(16, b"\0"), "big"), h)
    return _gmul(y ^ ((len(aad) * 8) << 64 | len(ct) * 8), h)


def _ctr(rk, j0: bytes, data: bytes) -> bytes:
    out = bytearray()
    ctr = int.from_bytes(j0[12:], "big")
    for i in range(0, len(data), 16):
        ctr = (ctr + 1) & 0xFFFFFFFF
        ks = _block(rk, j0[:12] + ctr.to_bytes(4, "big"))
        out += bytes(a ^ b for a, b in zip(data[i:i + 16], ks))
    return bytes(out)


def aes_gcm_encrypt(key: bytes, nonce: bytes, pt: bytes, aad: bytes = b"") -> bytes:
    """AES-128-GCM with a 96-bit nonce: the ciphertext and its 16-byte tag."""
    rk = _expand(key)
    h = int.from_bytes(_block(rk, b"\0" * 16), "big")
    j0 = nonce + b"\0\0\0\1"
    ct = _ctr(rk, j0, pt)
    tag = (_ghash(h, aad, ct) ^ int.from_bytes(_block(rk, j0), "big")).to_bytes(16, "big")
    return ct + tag


def aes_gcm_decrypt(key: bytes, nonce: bytes, data: bytes, aad: bytes = b"") -> bytes:
    rk = _expand(key)
    h = int.from_bytes(_block(rk, b"\0" * 16), "big")
    j0 = nonce + b"\0\0\0\1"
    ct, tag = data[:-16], data[-16:]
    want = (_ghash(h, aad, ct) ^ int.from_bytes(_block(rk, j0), "big")).to_bytes(16, "big")
    if not hmac.compare_digest(tag, want):
        raise ValueError("bad tag")
    return _ctr(rk, j0, ct)


# ── Web Push's message encryption (RFC 8291 with RFC 8188's aes128gcm) ───────────────────────

def webpush_encrypt(plaintext: bytes, ua_public: bytes, auth_secret: bytes, as_private: int | None = None,
                    salt: bytes | None = None) -> bytes:
    """The body of a push message for one subscription: RFC 8188's header (salt, record size, the sender's one-time
    public key) and one record, encrypted so only that browser reads it. as_private and salt are for the tests only."""
    if as_private is None:
        as_private, as_public = keypair()
    else:
        as_public = point_bytes(mul(as_private))
    salt = salt or secrets.token_bytes(16)
    shared = ecdh(as_private, ua_public)
    ikm = hkdf(auth_secret, shared, b"WebPush: info\0" + ua_public + as_public, 32)
    cek = hkdf(salt, ikm, b"Content-Encoding: aes128gcm\0", 16)
    nonce = hkdf(salt, ikm, b"Content-Encoding: nonce\0", 12)
    rs = 4096
    if len(plaintext) + 1 + 16 > rs:
        raise ValueError("a push message is at most 4 KB")
    ct = aes_gcm_encrypt(cek, nonce, plaintext + b"\x02")  # the last (and only) record's delimiter
    return salt + struct.pack(">IB", rs, len(as_public)) + as_public + ct


def webpush_decrypt(body: bytes, ua_private: int, auth_secret: bytes) -> bytes:
    """What the browser does (the tests' stand-in push service reads a message back with it)."""
    salt, rs, idlen = body[:16], struct.unpack(">I", body[16:20])[0], body[20]
    as_public, ct = body[21:21 + idlen], body[21 + idlen:]
    ua_public = point_bytes(mul(ua_private))
    shared = ecdh(ua_private, as_public)
    ikm = hkdf(auth_secret, shared, b"WebPush: info\0" + ua_public + as_public, 32)
    cek = hkdf(salt, ikm, b"Content-Encoding: aes128gcm\0", 16)
    nonce = hkdf(salt, ikm, b"Content-Encoding: nonce\0", 12)
    pt = aes_gcm_decrypt(cek, nonce, ct[:rs])
    return pt.rstrip(b"\0")[:-1]


# ── a JWT signed ES256 (VAPID, RFC 8292) ──────────────────────────────────────────────────────

def jwt_es256(claims: dict, d: int) -> str:
    import json
    head = b64u(json.dumps({"typ": "JWT", "alg": "ES256"}, separators=(",", ":")).encode())
    body = b64u(json.dumps(claims, separators=(",", ":")).encode())
    return f"{head}.{body}.{b64u(sign(d, f'{head}.{body}'.encode()))}"


# ── CBOR, enough for WebAuthn's attestation object and COSE keys ─────────────────────────────

def cbor(b: bytes, i: int = 0):
    """(value, next index): unsigned and negative ints, byte and text strings, arrays, maps, true/false/null."""
    ib = b[i]
    major, info = ib >> 5, ib & 31
    i += 1
    if info < 24:
        n = info
    elif info in (24, 25, 26, 27):
        size = 1 << (info - 24)
        n = int.from_bytes(b[i:i + size], "big")
        i += size
    else:
        raise ValueError("CBOR: indefinite lengths aren't read")
    if major == 0:
        return n, i
    if major == 1:
        return -1 - n, i
    if major in (2, 3):
        v = b[i:i + n]
        if len(v) != n:
            raise ValueError("CBOR: short")
        return (bytes(v) if major == 2 else v.decode()), i + n
    if major == 4:
        out = []
        for _ in range(n):
            v, i = cbor(b, i)
            out.append(v)
        return out, i
    if major == 5:
        out = {}
        for _ in range(n):
            k, i = cbor(b, i)
            v, i = cbor(b, i)
            out[k] = v
        return out, i
    if major == 7:
        return {20: False, 21: True, 22: None}.get(info), i
    raise ValueError("CBOR: tags aren't read")
