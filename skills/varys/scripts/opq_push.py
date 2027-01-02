"""opq_push — Varys's own notifications on the operator's phone (#197): Web Push, no account anywhere.

The operator asked for it, push first.
The keys are made here (VAPID, RFC 8292: a P-256 key pair in ~/.config/varys/push-vapid.json, mode 600); a
phone's app subscribes with the public one, and each message is encrypted for that phone alone (RFC 8291), so the
push service in between (Google's, Apple's, Mozilla's) carries it without reading it.

What sends one (the dashboard's watcher, every few seconds, from the queue's own events):
  a plan to approve (planned)      "Approve" on the lock screen approves it (a one-time token, plans only)
  a question (parked)              opens the app on it
  a step to approve (need)         opens the app: production, data, send and credential steps ask for the fingerprint there
  a task finished (done-check)     "Done? #N: <outcome>": it waits for the operator's OK (#374); with that off, "Done: …"
  a session stopped on a prompt    Varys's or a task's, a permission or a question it can't pass itself: at once, unless an open
                                   page shows it (#453, #43)
  Varys's reply                while the app is closed, and only when the operator is away or chatted from the phone
                                   in the last 30 minutes (never a buzz for each reply typed at the desk)
  q tell                           the phone first; Slack when no phone takes it

Standard library only (opq_crypto).
"""
from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import os
import secrets
import threading
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit

import opq
import opq_crypto as C

KEY_FILE = opq.CONFIG_FILE.parent / "push-vapid.json"
SCHEMA = """
CREATE TABLE IF NOT EXISTS push_subs (
  id INTEGER PRIMARY KEY,
  device_id INTEGER,
  endpoint TEXT UNIQUE NOT NULL,
  p256dh TEXT NOT NULL,
  auth TEXT NOT NULL,
  created_at REAL,
  last_ok REAL,
  last_error TEXT,
  fails INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS push_log (
  id INTEGER PRIMARY KEY, at REAL, kind TEXT, task_id INTEGER, title TEXT, sent INTEGER, failed INTEGER
);
"""
EVENT_KINDS = ("planned", "parked", "need", "done", "done-check")
ACT_TTL = 24 * 3600            # a lock-screen Approve works for a day
REPLY_AFTER_PHONE = 30 * 60    # replies reach the phone for 30 minutes after the operator chatted from it
TICK = 2.5
STREAMS = {"n": 0}             # phone chats open now (the SSE stream): no reply notifications while one is
_lock = threading.Lock()


def ensure(con):
    con.executescript(SCHEMA)


# ── the keys ──────────────────────────────────────────────────────────────────────────────────

def keys() -> dict:
    """{"d": private scalar, "pub": the public key, base64url}; made on first use."""
    try:
        k = json.loads(KEY_FILE.read_text())
        return {"d": int(k["d"], 16), "pub": k["pub"]}
    except (OSError, ValueError, KeyError):
        pass
    d, pub = C.keypair()
    KEY_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = KEY_FILE.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump({"d": format(d, "x"), "pub": C.b64u(pub), "made": time.strftime("%Y-%m-%d")}, f)
    os.replace(tmp, KEY_FILE)
    return {"d": d, "pub": C.b64u(pub)}


def public_key() -> str:
    return keys()["pub"]


# ── subscriptions ─────────────────────────────────────────────────────────────────────────────

def _endpoint_ok(url: str) -> bool:
    """A push service's address: https, a name (not an address on this machine or the LAN). OPQ_PUSH_TEST lets the tests'
    stand-in on 127.0.0.1 through."""
    u = urlsplit(url or "")
    if os.environ.get("OPQ_PUSH_TEST") and u.scheme == "http" and u.hostname == "127.0.0.1":
        return True
    if u.scheme != "https" or not u.hostname or len(url) > 1000:
        return False
    h = u.hostname.lower()
    if h == "localhost" or h.endswith((".local", ".internal", ".lan")):
        return False
    try:
        ipaddress.ip_address(h)
        return False
    except ValueError:
        return True


def subscribe(con, device_id: int, sub: dict) -> dict:
    """Keep this phone's subscription (one per phone: an older one of the same phone is replaced)."""
    ensure(con)
    ep = str((sub or {}).get("endpoint") or "")
    k = (sub or {}).get("keys") or {}
    if not _endpoint_ok(ep):
        raise ValueError("that isn't a push service's address")
    try:
        C.point_from(C.unb64u(str(k.get("p256dh") or "")))
        if len(C.unb64u(str(k.get("auth") or ""))) != 16:
            raise ValueError
    except (ValueError, TypeError):
        raise ValueError("the subscription's keys are malformed")
    con.execute("DELETE FROM push_subs WHERE device_id=? OR endpoint=?", (device_id, ep))
    sid = con.execute("INSERT INTO push_subs(device_id, endpoint, p256dh, auth, created_at) VALUES (?,?,?,?,?)",
                      (device_id, ep, k["p256dh"], k["auth"], opq.now())).lastrowid
    opq.event(con, None, "push", f"phone {device_id}: notifications on", "operator (phone)")
    return {"id": sid}


def unsubscribe(con, device_id: int) -> int:
    ensure(con)
    return con.execute("DELETE FROM push_subs WHERE device_id=?", (device_id,)).rowcount


def subs(con) -> list:
    ensure(con)
    return con.execute("SELECT s.* FROM push_subs s JOIN devices d ON d.id=s.device_id WHERE d.unpaired_at IS NULL").fetchall()


# ── sending ───────────────────────────────────────────────────────────────────────────────────

def _subject() -> str:
    import opq_remote
    o = opq_remote.origin()
    return o or "https://localhost"


def vapid_header(endpoint: str) -> str:
    u = urlsplit(endpoint)
    k = keys()
    jwt = C.jwt_es256({"aud": f"{u.scheme}://{u.netloc}", "exp": int(time.time()) + 12 * 3600, "sub": _subject()}, k["d"])
    return f"vapid t={jwt}, k={k['pub']}"


def send_one(con, s, payload: dict, ttl: int = 3600, urgency: str = "normal", topic: str | None = None) -> tuple[bool, str]:
    """One message to one subscription: (delivered, why not). A subscription the push service says is gone is dropped."""
    body = C.webpush_encrypt(json.dumps(payload, separators=(",", ":")).encode(), C.unb64u(s["p256dh"]), C.unb64u(s["auth"]))
    head = {"Authorization": vapid_header(s["endpoint"]), "Content-Encoding": "aes128gcm", "Content-Type": "application/octet-stream",
            "TTL": str(ttl), "Urgency": urgency}
    if topic:
        head["Topic"] = "".join(ch for ch in topic if ch.isalnum() or ch in "-_")[:32]
    req = urllib.request.Request(s["endpoint"], data=body, headers=head, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            code = r.status
    except urllib.error.HTTPError as e:
        code = e.code
    except (urllib.error.URLError, OSError) as e:
        code, why = 0, f"unreachable: {getattr(e, 'reason', e)}"
    if code in (200, 201, 202):
        con.execute("UPDATE push_subs SET last_ok=?, fails=0, last_error=NULL WHERE id=?", (opq.now(), s["id"]))
        return True, ""
    if code in (404, 410):
        con.execute("DELETE FROM push_subs WHERE id=?", (s["id"],))
        return False, "gone (the phone unsubscribed)"
    why = why if code == 0 else f"HTTP {code}"
    con.execute("UPDATE push_subs SET fails=fails+1, last_error=? WHERE id=?", (why[:200], s["id"]))
    return False, why


def notify(con, kind: str, title: str, body: str = "", url: str = "/", tag: str | None = None, task: int | None = None,
           actions: list | None = None, act: str | None = None, urgency: str = "normal") -> int:
    """A notification on every phone that allowed them: how many took it."""
    rows = subs(con)
    if not rows:
        return 0
    payload = {"title": opq.mask(title)[:120], "body": opq.mask(body)[:400], "url": url, "tag": tag or kind, "kind": kind,
               "task": task, "actions": actions or [], "act": act, "at": int(opq.now())}
    ok = fail = 0
    for s in rows:
        good, _ = send_one(con, s, payload, urgency=urgency, topic=tag)
        ok += good
        fail += not good
    con.execute("INSERT INTO push_log(at, kind, task_id, title, sent, failed) VALUES (?,?,?,?,?,?)",
                (opq.now(), kind, task, payload["title"], ok, fail))
    return ok


# ── the lock screen's Approve (plans only) ────────────────────────────────────────────────────

def _secret(con) -> bytes:
    s = opq.kv_get(con, "push_secret")
    if not s:
        s = secrets.token_hex(32)
        opq.kv_set(con, "push_secret", s)
    return bytes.fromhex(s)


def act_token(con, task_id: int, action: str = "approve") -> str:
    body = C.b64u(json.dumps({"t": int(task_id), "a": action, "e": int(opq.now()) + ACT_TTL, "n": secrets.token_hex(6)}).encode())
    return body + "." + C.b64u(hmac.new(_secret(con), body.encode(), hashlib.sha256).digest())


def use_act(con, token: str) -> dict:
    """{t: task, a: action} from a lock-screen token: signed here, unexpired, never used before. ValueError otherwise."""
    body, _, mac = (token or "").partition(".")
    if not body or not hmac.compare_digest(C.b64u(hmac.new(_secret(con), body.encode(), hashlib.sha256).digest()), mac):
        raise ValueError("not a token from this computer")
    d = json.loads(C.unb64u(body))
    if d.get("e", 0) < opq.now():
        raise ValueError("that notification is older than a day: open the app")
    if d.get("a") != "approve":
        raise ValueError("only a plan can be approved from the lock screen")
    key = "push_used:" + hashlib.sha256(token.encode()).hexdigest()[:24]
    if opq.kv_get(con, key):
        raise ValueError("already done")
    opq.kv_set(con, key, str(int(opq.now())))
    return d


# ── what the queue says, as notifications ────────────────────────────────────────────────────

def _cut(s: str, n: int = 140) -> str:
    s = " ".join(str(s or "").split())
    return s if len(s) <= n else s[: n - 1] + "…"


def note_for(con, e) -> dict | None:
    """The notification for one event, or None (nothing for the operator)."""
    tid = e["task_id"]
    if not tid:
        return None
    t = con.execute("SELECT * FROM tasks WHERE id=?", (tid,)).fetchone()
    if not t:
        return None
    title = _cut(t["title"], 60)
    url = f"/#/task/{tid}"
    if e["kind"] == "planned" and t["status"] == "plan_ready":
        pc = opq.plan_card(t) or {}
        lines = [x.strip() for x in (t["plan_summary"] or "").splitlines() if x.strip()]
        what = pc.get("what") or next((x[5:].strip() for x in lines if x.lower().startswith("what:")), lines[0] if lines else "")
        return {"kind": "plan", "title": f"Plan ready: #{tid} {title}", "body": _cut(what) + (f" Size {t['size']}." if t["size"] else ""),
                "url": url, "tag": f"task-{tid}", "task": tid, "act": act_token(con, tid),
                "actions": [{"action": "approve", "title": "Approve"}, {"action": "open", "title": "Open"}]}
    if e["kind"] == "parked" and t["status"] == "parked":
        if (e["text"] or "").startswith("done except"):
            return None  # its steps come as "need" events
        qc = opq.question_card(t) or {}
        ask = qc.get("ask") or t["ask"] or e["text"]
        return {"kind": "question", "title": f"Question on #{tid}", "body": _cut(ask), "url": url, "tag": f"task-{tid}", "task": tid,
                "actions": [{"action": "open", "title": "Open"}]}
    if e["kind"] == "need":
        n = con.execute("SELECT * FROM needs WHERE task_id=? AND status='open' ORDER BY id DESC LIMIT 1", (tid,)).fetchone()
        if not n:
            return None
        k = opq.need_kind(n)
        ask = n["ask"] or opq.need_view(n).get("text") or e["text"]
        return {"kind": "need", "title": f"#{tid} needs your OK" + (f": {k}" if k not in ("other", "to-do") else ""),
                "body": _cut(ask), "url": url, "tag": f"task-{tid}", "task": tid, "actions": [{"action": "open", "title": "Open"}],
                "urgency": "high" if k in ("production", "data") else "normal"}
    if e["kind"] == "done-check" and t["status"] == "done_check":
        return {"kind": "done", "title": f"Done? #{tid}: {_cut(opq.mask(e['text']), 80)}", "body": f"{title} · waits for your OK",
                "url": url, "tag": f"task-{tid}", "task": tid, "urgency": "low"}
    if e["kind"] == "done":
        return {"kind": "done", "title": f"Done: #{tid} {title}", "body": _cut(e["text"]), "url": url, "tag": f"task-{tid}", "task": tid,
                "urgency": "low"}
    return None


def want_replies(con) -> bool:
    """Replies go to the phone while the operator is away, or chatted from the phone lately; never while it's open."""
    if STREAMS["n"] > 0:
        return False
    try:
        if opq.now() - float(opq.kv_get(con, "phone_chat_at", 0) or 0) < REPLY_AFTER_PHONE:
            return True
        return opq.presence()[0] == "away"
    except Exception:  # noqa: BLE001
        return False


class Watcher(threading.Thread):
    """In the dashboard: every few seconds, new events and Varys's new replies become notifications."""

    def __init__(self, every: float = TICK):
        super().__init__(daemon=True, name="push-watcher")
        self.every = every
        self.stop = threading.Event()

    def run(self):
        while not self.stop.wait(self.every):
            try:
                try:  # #43: who is on a prompt, for every page and the push; first, so it runs with no phone paired too
                    import opq_stuck
                    opq_stuck.prompts()
                except Exception as e:  # noqa: BLE001
                    print(f"prompts: {type(e).__name__}: {e}", flush=True)
                tick()
            except Exception as e:  # noqa: BLE001  never stop the watcher
                print(f"push: {type(e).__name__}: {e}", flush=True)


def tick(con=None, adapter=None) -> int:
    """One look: notifications for what happened since the last one. Returns how many were sent. The first look (or one
    with no phone subscribed) only marks where things stand, so a phone never gets a flood of old news."""
    con = con or opq.db()
    ensure(con)
    top = con.execute("SELECT COALESCE(max(id), 0) FROM events").fetchone()[0]
    last = opq.kv_get(con, "push_last_event")
    import opq_chat
    ad = adapter or opq_chat.adapter()
    try:
        rows = [r for r in ad.lines(None, 40) if r.get("role") == "godfather"]
    except Exception:  # noqa: BLE001
        rows = []
    last_reply = opq.kv_get(con, "push_last_reply")
    newest_reply = rows[-1]["id"] if rows else (last_reply or "")
    if last is None or not subs(con):  # nothing to send: only keep up with where things stand (a write only on a change)
        if str(last) != str(top):
            opq.kv_set(con, "push_last_event", top)
        if (last_reply or "") != (newest_reply or ""):
            opq.kv_set(con, "push_last_reply", newest_reply)
        return 0
    sent = 0
    import opq_brief
    wait = opq_brief.holding()  # the chief of staff: only an urgent task's event reaches the phone between two briefs
    for e in con.execute(f"SELECT * FROM events WHERE id>? AND kind IN ({','.join('?' * len(EVENT_KINDS))}) ORDER BY id",
                         (int(last), *EVENT_KINDS)).fetchall():
        n = note_for(con, e)
        if n and wait:
            t = con.execute("SELECT * FROM tasks WHERE id=?", (n["task"],)).fetchone()
            n = n if t and opq.urgent_task(t) else None
        if n:
            sent += notify(con, n["kind"], n["title"], n["body"], n["url"], n["tag"], n["task"], n.get("actions"), n.get("act"),
                           n.get("urgency", "normal")) > 0
    if str(last) != str(top):
        opq.kv_set(con, "push_last_event", top)
    if rows and newest_reply != last_reply:
        ids = [r["id"] for r in rows]
        fresh = rows[ids.index(last_reply) + 1:] if last_reply in ids else rows[-1:]
        if fresh and want_replies(con):
            text = "\n".join(r["text"] for r in fresh)
            name = opq.config().get("DISPLAY_NAME") or "Varys"
            # a reply opens the chat (#215: the table is the app's first screen now)
            sent += notify(con, "reply", name, _cut(text, 300), "/#/chat", "gf-reply", None, [{"action": "open", "title": "Reply"}]) > 0
        opq.kv_set(con, "push_last_reply", newest_reply)
    return sent + stuck_note(con, ad)


SEEN: dict = {}        # #43: {(session, sig): when a page that is on the screen last showed this prompt}
SEEN_FOR = 60          # seconds a prompt on an open page goes unanswered before the phone hears of it after all


def seen(session: str, sig: str):
    """A visible page has drawn this prompt: no buzz for it, for a while."""
    SEEN[(session, sig)] = time.time()
    while len(SEEN) > 64:
        SEEN.pop(next(iter(SEEN)))


def stuck_note(con, ad) -> int:
    """#453, #43: a session is stopped on a prompt only the operator can pass: the phone is told once per prompt, when it has
    stood STUCK_PUSH_AFTER seconds and no page on a screen shows it (or one does and nobody answered for a minute). The rest
    of a batch it was told about doesn't buzz again. It opens the chat, or the task, where the options are buttons."""
    import opq_stuck
    look = getattr(ad, "stuck", None)
    rows = []
    try:
        w = (look() or {}).get("waiting") if look else None
        if w:
            rows.append({**w, "session": opq.GODFATHER, "task": None})
    except Exception:  # noqa: BLE001
        pass
    try:
        rows += [r for r in opq_stuck.prompts(con) if r["session"] != opq.GODFATHER]
    except Exception:  # noqa: BLE001
        pass
    try:
        told = json.loads(opq.kv_get(con, "push_stuck_told") or "{}")
    except ValueError:
        told = {}
    try:
        after = float(opq.config().get("STUCK_PUSH_AFTER") or opq_stuck.PUSH_AFTER)
    except (TypeError, ValueError):
        after = float(opq_stuck.PUSH_AFTER)
    name = opq.config().get("DISPLAY_NAME") or "Varys"
    keep, sent = {}, 0
    for w in rows:
        ses, was = w["session"], told.get(w["session"]) or {}
        since = w.get("since", 0)
        if was.get("sig") == w["sig"] or (w.get("call") and w["call"] in (was.get("ids") or [])):
            keep[ses] = was
            continue
        on_screen = (ses, w["sig"]) in SEEN and since < SEEN_FOR
        if since < after or on_screen or opq_stuck.batch(ses):
            continue
        who = f"#{w['task']}" if w.get("task") else name if ses == opq.GODFATHER else "The back office"
        body = w.get("text") or w["question"]
        if w.get("more"):
            body += f"\n{w['more']} more like this"
        n = notify(con, "stuck", f"{who} is waiting on you", _cut(body, 300), f"/#/task/{w['task']}" if w.get("task") else "/#/chat" if ses == opq.GODFATHER else "/",
                   "gf-stuck" if ses == opq.GODFATHER else f"stuck-{ses}"[:32], w.get("task"), [{"action": "open", "title": "Answer"}], urgency="high")
        keep[ses] = {"sig": w["sig"], "ids": [b["id"] for b in w.get("batch") or []]}
        sent += int(n > 0)
    if keep != told:
        opq.kv_set(con, "push_stuck_told", json.dumps(keep))
    return sent


def test(con, device_id: int | None = None) -> int:
    """Settings › Phone's "Send a test": one notification to every phone (or one)."""
    rows = [s for s in subs(con) if device_id is None or s["device_id"] == device_id]
    n = 0
    for s in rows:
        n += send_one(con, s, {"title": "Varys", "body": "Notifications work. This is what a plan or a question will look like.",
                               "url": "/", "tag": "test", "kind": "test", "actions": []})[0]
    return n
