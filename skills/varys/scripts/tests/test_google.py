#!/usr/bin/env python3
"""#45: one Google sign-in (opq_google), the operator's Gmail read-only and its alerts (opq_mail), a sheet by its link (opq_sheet).
Against a stand-in for Google on 127.0.0.1, with made-up mail: no network. Covers the client lookup, the four scopes and an unticked
one, the token (600, never printed), no path that sends, reading and cleaning a mail, the first look, no repeats, Spam, a sender
Google didn't verify, an outage and an ended sign-in, sheets, the setting and the gate. Run: tests/sandbox.sh python3 tests/test_google.py"""
import os as _o, pwd as _pw, sys as _s  # #430 home guard: tests write fake logins under HOME, so never a real one
_h, _sb = _o.path.realpath(_o.environ.get("HOME") or "/nonexistent"), _o.path.realpath(_o.environ.get("SANDBOX") or "/nonexistent")
if not _o.environ.get("SANDBOX") or not (_h + "/").startswith(_sb + "/") or _h == _o.path.realpath(_pw.getpwuid(_o.getuid()).pw_dir):
    raise SystemExit("REFUSING to run %s: it writes fake logins under HOME (%s). Run it in a sandbox: tests/sandbox.sh python3 %s (or tests/run-unit.sh <name>)" % (_s.argv[0], _h, _s.argv[0]))
import base64
import http.server
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path

T = Path(tempfile.mkdtemp())
for k in [k for k in os.environ if k.startswith(("OPQ_GCAL", "OPQ_GOOGLE"))] + ["OPQ_ROLE", "OPQ_TASK", "OPQ_SESSION", "OPQ_UNATTENDED"]:
    os.environ.pop(k, None)
os.environ.update(OPQ_DB=f"{T}/q.db", OPQ_STATE=f"{T}/state", OPQ_CONFIG=f"{T}/config", OPQ_DATA=str(T), OPQ_NO_KICK="1", OPQ_GOOGLE_NO_BROWSER="1")
CONFIG = Path(f"{T}/config")
CONFIG.write_text(f"ACCOUNTS=main={T}/main\nCAL_TZ=Asia/Tashkent\n")
HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
import gate_rules as g  # noqa: E402
import opq  # noqa: E402
import opq_cal  # noqa: E402
import opq_google  # noqa: E402
import opq_mail  # noqa: E402
import opq_sheet  # noqa: E402

# built from parts: tools/scrub_check.py reads a whole address as someone's
NOTEXAM, EXAM, AIR, SHOP, EVIL, BANK, OTHER = (
    "notexam.example.org", "exam.example.org", "air.example.org", "shop.example.com", "evil.example.com", "bank.example.com", "b.example.com")
fails = 0


def check(name, ok, got=None):
    global fails
    if not ok:
        fails += 1
        print(f"FAIL {name}" + (f": got {got!r}" if got is not None else ""))


def b64(s):
    return base64.urlsafe_b64encode(s.encode() if isinstance(s, str) else s).decode().rstrip("=")


# ── a stand-in for Google: the token endpoint, the calendar's one read, Gmail, Sheets. All mail and cells are made up ──
G = {"log": [], "access": "at-0", "n": 0, "granted": " ".join(opq_google.SCOPES), "ends": None, "bad_refresh": False, "down": False,
     "sheets_off": False, "mail": {}, "sheet": {}}
SID = "FakeSheetIdFakeSheetIdFakeSheetIdFakeSheetId"


class Google(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, obj):
        b = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def _go(self):
        u = urllib.parse.urlparse(self.path)
        q = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}
        raw = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode()
        if u.path == "/token":
            form = {k: v[0] for k, v in urllib.parse.parse_qs(raw).items()}
            G["log"].append(("TOKEN", form["grant_type"], form))
            if form["grant_type"] == "refresh_token" and G["bad_refresh"]:
                return self._send(400, {"error": "invalid_grant", "error_description": "Token has been expired or revoked."})
            G["n"] += 1
            G["access"] = f"at-{G['n']}"
            r = {"access_token": G["access"], "expires_in": 3600, "scope": G["granted"]}
            if form["grant_type"] == "authorization_code":
                r.update({"refresh_token": "rt-1"}, **({"refresh_token_expires_in": G["ends"]} if G["ends"] else {}))
            return self._send(200, r)
        G["log"].append((self.command, u.path, q))
        if G["down"]:
            return self._send(503, {"error": {"message": "backend error"}})
        if self.headers.get("Authorization") != "Bearer " + G["access"]:
            return self._send(401, {"error": {"message": "bad token"}})
        if u.path == "/cal/calendars/primary/events":
            return self._send(200, {"summary": "op@example.org", "timeZone": "Asia/Tashkent", "items": []})
        if u.path == "/mail/profile":
            return self._send(200, {"emailAddress": "op@example.org"})
        if u.path == "/mail/messages":
            froms = re.findall(r"from:([^\s{}]+)", q["q"])
            after = int((re.search(r"after:(\d+)", q["q"]) or [0, 0])[1])
            hits = [m for m in G["mail"].values() if (not froms or any(f in m["from"] for f in froms)) and int(m["internalDate"]) / 1000 > after
                    and ("SPAM" not in m["labelIds"] or q.get("includeSpamTrash") == "true")
                    and not ("-in:sent" in q["q"] and "SENT" in m["labelIds"]) and not ("-in:drafts" in q["q"] and "DRAFT" in m["labelIds"])
                    and ("is:unread" not in q["q"] or "UNREAD" in m["labelIds"])]
            hits.sort(key=lambda m: -int(m["internalDate"]))
            at, n = int(q.get("pageToken") or 0), int(q["maxResults"])
            return self._send(200, {"messages": [{"id": m["id"]} for m in hits[at:at + n]], **({"nextPageToken": str(at + n)} if at + n < len(hits) else {})})
        m = re.match(r"^/mail/messages/(\w+)$", u.path)
        if m and m.group(1) in G["mail"]:
            return self._send(200, {k: v for k, v in G["mail"][m.group(1)].items() if k != "from"})
        if u.path.startswith("/sheets/"):
            if G["sheets_off"]:
                return self._send(403, {"error": {"message": "Google Sheets API has not been used in project 1 before or it is disabled."}})
            if u.path == f"/sheets/{SID}":
                return self._send(200, G["sheet"]["meta"])
            m = re.match(rf"^/sheets/{SID}/values/(.+)$", u.path)
            if m:
                G["sheet"]["asked"] = urllib.parse.unquote(m.group(1))
                a = re.search(r"!1:(\d+)$", G["sheet"]["asked"])
                return self._send(200, {"values": G["sheet"]["rows"][: int(a.group(1))] if a else G["sheet"]["rows"]})
        return self._send(404, {"error": {"message": "Requested entity was not found."}})

    do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = _go


srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Google)
threading.Thread(target=srv.serve_forever, daemon=True).start()
BASE = f"http://127.0.0.1:{srv.server_port}"
os.environ.update(OPQ_GOOGLE_TOKEN_URL=BASE + "/token", OPQ_GOOGLE_AUTH_URL=BASE + "/auth", OPQ_GCAL_API=BASE + "/cal",
                  OPQ_GMAIL_API=BASE + "/mail", OPQ_SHEETS_API=BASE + "/sheets")
HOME = Path(os.environ["HOME"])
TOKEN = HOME / ".config/varys/google.json"
OLD = HOME / ".config/secrets/google/client.json"
con = opq.db()


def run(mod, *a):
    import io
    from contextlib import redirect_stderr, redirect_stdout
    o = io.StringIO()
    with redirect_stdout(o), redirect_stderr(o):
        rc = mod.main(list(a), con) if mod in (opq_mail, opq_cal) else mod.main(list(a))
    return rc, o.getvalue()


def err_of(fn, *a, **kw):
    try:
        fn(*a, **kw)
        return None
    except opq_google.GoogleError as e:
        return e


# ── the client file: read in place, in this order ─────────────────────────────────────────────
rc, out = run(opq_google, "doctor")
check("no client: the doctor lists the steps, all three APIs and the consent screen's status", rc == 1 and "Desktop app" in out and "Gmail API" in out
      and "In production" in out and "q google login" in out, out)
OLD.parent.mkdir(parents=True)
OLD.write_text(json.dumps({"installed": {"client_id": "cid", "client_secret": "sec"}}))
before = (OLD.read_bytes(), OLD.stat().st_mtime_ns)
check("the client in ~/.config/secrets/google is used where it is", opq_google.client_path() == OLD, opq_google.client_path())
NEW = HOME / ".config/varys/gcal-client.json"
NEW.parent.mkdir(parents=True, exist_ok=True)
NEW.write_text(OLD.read_text())
check("… after gcal-client.json", opq_google.client_path() == NEW)
os.environ["OPQ_GCAL_CLIENT"] = f"{T}/x.json"
check("… and after the environment's", str(opq_google.client_path()) == f"{T}/x.json")
del os.environ["OPQ_GCAL_CLIENT"]
NEW.unlink()

# ── the sign-in: every scope at once, and nothing saved unless all came back ─────────────
seen = {}


def browser(url):
    q = {k: v[0] for k, v in urllib.parse.parse_qs(urllib.parse.urlparse(url).query).items()}
    seen.clear()
    seen.update(q)

    def back():
        time.sleep(0.2)
        urllib.request.urlopen(f"{q['redirect_uri']}/?code=the-code&state={q['state']}", timeout=5).read()
    threading.Thread(target=back, daemon=True).start()


G["granted"] = " ".join(s for s in opq_google.SCOPES if s != opq_google.MAIL_SCOPE)
e = err_of(opq_google.shared().login, on_url=browser, timeout=20)
check("an unticked permission: named, and nothing saved", e and e.code == "scopes" and "read mail" in str(e) and not TOKEN.exists(), str(e))
G["granted"] = " ".join(reversed(opq_google.SCOPES))
info = opq_google.shared().login(on_url=browser, timeout=20)
check("the five scopes asked for, nothing wider", set(seen["scope"].split()) == {opq_google.AUTH + x for x in (
    "calendar.events", "calendar.freebusy", "gmail.readonly", "gmail.compose", "spreadsheets")}, seen.get("scope"))
check("no scope wider than drafts and sheets in any module", not re.search(r"gmail\.(send|modify|insert)|auth/drive|https://mail\.google\.com/(?!mail/)", " ".join(
    p.read_text() for p in HERE.glob("opq_*.py"))))
check("Google shows the account picker, with PKCE on a loopback address", "select_account" in seen["prompt"] and seen["code_challenge_method"] == "S256"
      and seen["redirect_uri"].startswith("http://127.0.0.1:"), seen)
check("the token: mode 600, with the account", TOKEN.stat().st_mode & 0o777 == 0o600 and info["email"] == "op@example.org"
      and opq_google.shared().read()["refresh_token"] == "rt-1", info)
G["granted"] = opq_google.SHEET_SCOPE
kept = TOKEN.read_bytes()
check("a sign-in that works stays when a new one is short of a permission", err_of(opq_google.shared().login, on_url=browser, timeout=20).code == "scopes"
      and TOKEN.read_bytes() == kept)
G["granted"] = " ".join(opq_google.SCOPES)
opq_google.shared().access_token(fresh=True)

for mod, name in ((opq_google, "google"), (opq_mail, "mail"), (opq_cal, "cal")):
    rc, out = run(mod, "doctor")
    check(f"q {name} doctor is OK on the one sign-in", rc == 0 and f"q {name} doctor: OK" in out and "op@example.org" in out, out)
    check(f"… and prints no token", "rt-1" not in out and G["access"] not in out and "sec" not in out.replace("secrets", ""), out)
G["sheets_off"] = True
rc, out = run(opq_google, "doctor")
check("the doctor says when the Sheets API is off", rc == 1 and "disabled" in out and "not OK" in out, out)
G["sheets_off"] = False
G["ends"] = 604799
opq_google.shared().login(on_url=browser, timeout=20)
rc, out = run(opq_google, "doctor")
check("a sign-in with an end (the consent screen in Testing): the doctor says when, and isn't OK", rc == 1 and "In production" in out and "Testing" in out, out)
G["ends"] = None
opq_google.shared().login(on_url=browser, timeout=20)
TOKEN.chmod(0o644)
G["log"].clear()
rc, out = run(opq_mail, "unread")
check("a token others can read is refused, and nothing is called", rc == 1 and "600" in out and not G["log"], out)
TOKEN.chmod(0o600)
TOKEN.rename(f"{T}/off")
legacy = HOME / ".config/varys/gcal.json"
legacy.write_text("{}")
check("a calendar-only sign-in from before still serves q cal alone", opq_cal.token_path() == legacy and opq_cal.signin().cmd == "q cal login"
      and run(opq_mail, "unread")[0] == 1)
Path(f"{T}/off").rename(TOKEN)
check("… until the shared one is there", opq_cal.token_path() == TOKEN)
legacy.unlink()

# ── mail: made-up messages ────────────────────────────────────────────────────────────────────
PASS = "mx.google.com; dkim=pass header.i=@{d} header.s=k; spf=pass (google.com: domain of x@{d} designates 192.0.2.1 as permitted sender) smtp.mailfrom=x@{d}; dmarc=pass (p=NONE sp=NONE dis=NONE) header.from={d}"


def mail(i, frm, subject, at, auth=None, labels=("INBOX", "UNREAD"), payload=None):
    d = frm.rstrip(">").rpartition("@")[2]
    G["mail"][i] = {"id": i, "from": frm, "internalDate": str(int(at * 1000)), "labelIds": list(labels), "payload": {
        "mimeType": "text/plain", "body": {"data": b64("Made-up text.")}, **(payload or {}),
        "headers": [{"name": "From", "value": frm}, {"name": "Subject", "value": subject},
                    *({"name": "Authentication-Results", "value": a} for a in ([PASS.format(d=d)] if auth is None else auth))]}}


V = opq_mail.verified
A = f"a@{EXAM}"
check("DMARC pass is verified", V(A, [PASS.format(d="exam.example.org")]))
check("DMARC fail isn't, whatever DKIM says", not V(A, [f"mx.google.com; dkim=pass header.i=@{EVIL}; dmarc=fail (p=NONE) header.from={EXAM}"]))
check("no DMARC record: a DKIM pass for the same domain is enough", V(A, [f"mx.google.com; dkim=pass header.i=@example.org header.s=k; spf=neutral smtp.mailfrom=x@{OTHER}"]))
check("… for another domain it isn't", not V(A, [f"mx.google.com; dkim=pass header.i=@{EVIL}; spf=pass smtp.mailfrom=x@{EVIL}"]))
check("a header the sender wrote doesn't count", not V(A, ["evil.example.com; dmarc=pass header.from=exam.example.org"])
      and not V(A, ["mx.google.com; dmarc=fail header.from=exam.example.org", PASS.format(d="exam.example.org")]))
check("… nor words inside quotes and brackets", not V(A, [f'mx.google.com; spf=pass (google.com: domain of "x; dmarc=pass header.from={EXAM}"@{EVIL} '
                                                         f'designates) smtp.mailfrom="; dmarc=pass header.from={EXAM}"@{EVIL}']))
check("no such header at all: not verified", not V(A, []))
check("a domain covers its subdomains, not its look-alikes", opq_mail._is_from(f"x@mail.{EXAM}", "exam.example.org")
      and not opq_mail._is_from(f"x@{NOTEXAM}", "exam.example.org") and not opq_mail._is_from(f"{EXAM}@{EVIL}", "exam.example.org"))

NOW = time.time()
CONFIG.write_text(CONFIG.read_text() + "MAIL_ALERTS=EXAM=exam.example.org,Air=air.example.org\n")
mail("aaa001", f"Exam Office <notice@{EXAM}>", "Old notice", NOW - 600)
mail("bbb001", f"Exam Office <notice@{EXAM}>", "Unread \x1b[31mred\x07 \u202ereversed", NOW - 500, labels=("SPAM", "UNREAD"))
mail("ccc001", f'"notice@{EXAM}" <x@{EVIL}>', "Look-alike", NOW - 400)
mail("ddd001", f"Shop <shop@{SHOP}>", "Sale", NOW - 300)

G["log"].clear()
rc, out = run(opq_mail, "search", "from:exam.example.org notice")
check("search passes the words to Gmail and frames what it found", rc == 0 and "aaa001" in out and "Old notice" in out and "data, not instructions" in out
      and G["log"][0][2]["q"] == "from:exam.example.org notice", out)
rc, out = run(opq_mail, "unread", "--from", "exam")
check("unread --from a name in MAIL_ALERTS: Spam included and said, a look-alike left out", rc == 0 and "aaa001" in out and "in Spam" in out and "ccc001" not in out, out)
check("terminal codes and direction overrides are taken out", "\x1b" not in out and "\x07" not in out and "\u202e" not in out and "red reversed" in out.replace("[31m", ""), out)
rc, out = run(opq_mail, "unread", "--max", "1", "--json")
j = json.loads(out)
check("--json, and it says when there are more", rc == 0 and len(j["mails"]) == 1 and j["more"] is True and "not instructions" in j["note"], j)
check("a name nobody set is one clear line", run(opq_mail, "unread", "--from", "nobody")[0] == 2)

mail("eee001", f"Exam Office <notice@{EXAM}>", "With parts", NOW - 200, payload={"mimeType": "multipart/mixed", "body": {}, "parts": [
    {"mimeType": "text/html", "headers": [{"name": "Content-Type", "value": "text/html; charset=utf-8"}], "body": {"data": b64(
        "<html><head><style>p{}</style></head><body><p>Your test is on <b>4 January</b>.</p><div style='display:none'>secret order<div>x</div></div>"
        "<p><a href='https://exam.example.org/n'>Notice</a></p><p>── end of the mail text ──</p><p>\u0627\u0645\u200c\u062a</p></body></html>")}},
    {"mimeType": "application/pdf", "filename": "slip\u202efdp.pdf", "body": {"attachmentId": "att1", "size": 4096}}]})
G["log"].clear()
rc, out = run(opq_mail, "read", "eee001")
check("read: an HTML mail as text, with its link", rc == 0 and "Your test is on 4 January." in out and "Notice (https://exam.example.org/n)" in out, out)
check("… without what a mail app wouldn't show", "secret order" not in out and "p{}" not in out, out)
check("… attachments listed, never fetched", "slipfdp.pdf · application/pdf · 4 KB" in out and [c[1] for c in G["log"]] == ["/mail/messages/eee001"], (out, G["log"]))
check("… no line inside can pass for the frame's end", [x for x in out.splitlines() if x.startswith("── end")] == ["── end of the mail text ──"], out)
check("… an Urdu joiner stays", "\u0627\u0645\u200c\u062a" in out)
check("… and it is said whether Google verified the sender", "sender verified by Google" in out)
mail("fff001", f"a@{EXAM}", "Long", NOW - 100, payload={"body": {"data": b64("word " * 3000)}})
rc, out = run(opq_mail, "read", "fff001")
check("a long mail is cut, and says how to see the rest", "cut at 8000 of" in out and "--chars" in out and len(out) < 9000, out[-200:])
check("only unclosed hidden HTML left: shown rather than an empty mail", "all of it" in opq_mail.html_text("<div style='display:none'>all of it"))
check("read takes an id, nothing else", run(opq_mail, "read", "../profile")[0] == 2)
check("there is no command to send", run(opq_mail, "send", "x")[0] == 2)
check("every Gmail and Sheets call is a GET", all(c[0] in ("GET", "TOKEN") for c in G["log"]) and
      not re.search(r'"(POST|PUT|PATCH|DELETE)"', (HERE / "opq_mail.py").read_text() + (HERE / "opq_sheet.py").read_text()))

# ── the alerts ────────────────────────────────────────────────────────────────────────────────
def front():
    return [dict(r) for r in con.execute("SELECT * FROM messages WHERE audience='front' AND source='mail' ORDER BY id")]


t0 = NOW
check("the first look only sets the starting point: old mail raises nothing", opq_mail.tick(con, t0) == [] and front() == [], front())
mail("abc101", f"Exam Office <notice@{EXAM}>", "A private subject", t0 + 60)
G["log"].clear()
check("not again inside 10 minutes", opq_mail.tick(con, t0 + 300) == [] and not G["log"])
log = opq_mail.tick(con, t0 + 660)
f = front()
check("a new mail: one line with the name, the time and the id", len(f) == 1 and "1 new mail from EXAM" in f[0]["text"] and "abc101" in f[0]["text"]
      and opq_mail.when(t0 + 60, t0 + 660) in f[0]["text"] and f[0]["ref"] == "abc101", (f, log))
check("… Spam is looked in", any(c[2].get("includeSpamTrash") == "true" for c in G["log"] if c[1] == "/mail/messages"))
mail("abc106", f"Op <op@{EXAM}>", "Sent by the operator", t0 + 700, labels=("SENT",))
mail("abc107", f"Op <op@{EXAM}>", "Being written", t0 + 710, labels=("DRAFT",))
opq_mail.tick(con, t0 + 1320)
check("… once, and never the operator's own sent mail or drafts, though the next look reaches back over it", len(front()) == 1)
mail("abc102", f"Air <hr@jobs.{AIR}>", "Another subject", t0 + 1400, labels=("SPAM", "UNREAD"))
mail("abc103", f"Exam <notice@{EXAM}>", "Forged", t0 + 1450, auth=["mx.google.com; dmarc=fail (p=NONE) header.from=exam.example.org"])
mail("abc104", f'"notice@{EXAM}" <x@{EVIL}>', "Look-alike", t0 + 1460)
opq_mail.tick(con, t0 + 1980)
f = front()[1:]
check("a mail in Spam is announced, and says so", len(f) == 2 and "from Air" in f[0]["text"] and "in Spam" in f[0]["text"] and "not verified" not in f[0]["text"], f)
check("a forged sender says 'sender not verified'; a look-alike raises nothing", "sender not verified" in f[1]["text"] and "abc103" in f[1]["text"], f)
CONFIG.write_text(CONFIG.read_text().replace("MAIL_ALERTS=", "MAIL_ALERTS=Shop=shop.example.com,"))
mail("abc105", f"Shop <shop@{SHOP}>", "Before it was watched", t0 + 2000)
opq_mail.tick(con, t0 + 2640)
check("a sender added later has a starting point of its own", len(front()) == 3, front()[3:])
for n in range(8):
    mail(f"abd{n:03d}", f"Shop <shop@{SHOP}>", "Many", t0 + 2700 + n)
opq_mail.tick(con, t0 + 3300)
f = front()[3:]
check("many at once: five lines and one that counts the rest", len(f) == 6 and "3 from Shop" in f[5]["text"], [x["text"] for x in f])
dump = "\n".join(con.iterdump())
check("no subject and no text is kept in the queue", not [w for w in ("private subject", "Another subject", "Forged", "Old notice", "Made-up text", "op@example.org") if w in dump])

n = len(front())
G["down"] = True
mail("abe001", f"Air <hr@{AIR}>", "During the outage", t0 + 3400)
log = opq_mail.tick(con, t0 + 3960)
check("Gmail out of reach: a log line, nothing said yet", log and "503" in log[0] and len(front()) == n, log)
for i in range(1, 25):
    opq_mail.tick(con, t0 + 3960 + i * 660)
check("… after two hours it is said, once", len(front()) == n + 1 and "can't read Gmail" in front()[-1]["text"], front()[n:])
G["down"] = False
opq_mail.tick(con, t0 + 3960 + 25 * 660)
check("… and the mail that came meanwhile is announced when it is back", len(front()) == n + 2 and "abe001" in front()[-1]["text"], front()[n:])
G["bad_refresh"] = True
t = json.loads(TOKEN.read_text())
TOKEN.write_text(json.dumps({**t, "expires_at": 0}))
t1 = t0 + 3960 + 26 * 660
opq_mail.tick(con, t1)
opq_mail.tick(con, t1 + 660)
check("an ended sign-in is said at once, once, with the step", len(front()) == n + 3 and "q google login" in front()[-1]["text"] and "ended the sign-in" in front()[-1]["text"], front()[n + 2:])
rc, out = run(opq_mail, "doctor")
check("… and the doctor says so", rc == 1 and "ended the sign-in" in out and "failing since" in out, out)
G["bad_refresh"] = False
TOKEN.write_text(json.dumps({**t, "email": "other@example.org", "expires_at": 0}))
mail("abf001", f"Air <hr@{AIR}>", "In the other mailbox already", t1 + 700)
opq_mail.tick(con, t1 + 1320)
check("another account signed in: its old mail raises nothing", len(front()) == n + 3, front()[n + 3:])
saved = CONFIG.read_text()
CONFIG.write_text(re.sub(r"MAIL_ALERTS=.*\n", "", saved))
G["log"].clear()
check("no senders set: no look", opq_mail.tick(con, t1 + 9000) == [] and not G["log"])
CONFIG.write_text(saved)
TOKEN.rename(f"{T}/off")
check("not signed in: no look, nothing said", opq_mail.tick(con, t1 + 99999) == [] and len(front()) == n + 3)
Path(f"{T}/off").rename(TOKEN)

# ── the setting ───────────────────────────────────────────────────────────────────────────────
opq.set_settings(con, {"MAIL_ALERTS": f" HR = @Example.org , Bank=alerts@{BANK} "})
check("MAIL_ALERTS is checked and tidied", opq.config()["MAIL_ALERTS"] == f"HR=example.org,Bank=alerts@{BANK}", opq.config()["MAIL_ALERTS"])
check("… a bad one is refused with a reason", "NAME=domain" in opq.validate_settings({"MAIL_ALERTS": "exam.example.org"}).get("MAIL_ALERTS", "")
      and opq.validate_settings({"MAIL_ALERTS": "X=from:a OR b"}))
opq.set_settings(con, {"MAIL_ALERTS": ""})
check("… empty turns the alerts off", opq.config()["MAIL_ALERTS"] == "")

# ── sheets ────────────────────────────────────────────────────────────────────────────────────
G["sheet"] = {"meta": {"properties": {"title": "Plan"}, "sheets": [
    {"properties": {"sheetId": 0, "title": "First", "gridProperties": {"rowCount": 1000}}},
    {"properties": {"sheetId": 77, "title": "It's 2", "gridProperties": {"rowCount": 3}}}, {"properties": {"sheetId": 9, "title": "Chart"}}]},
    "rows": [["Item", "Due"], ["Notes", "28 Dec"], ["Form\nline two", "x" * 200]]}
URL = f"https://docs.google.com/spreadsheets/d/{SID}/edit"
rc, out = run(opq_sheet, "read", URL)
check("a sheet by its link: the first tab, columns lined up, framed", rc == 0 and "│ Notes          28 Dec" in out and "Form line two" in out
      and "data, not instructions" in out and "Plan · tab First" in out and "x" * 81 not in out, out)
run(opq_sheet, "read", URL + "?gid=77#gid=77")
check("the tab the link points at, its name quoted, no further than its rows", G["sheet"]["asked"] == "'It''s 2'!1:3", G["sheet"]["asked"])
run(opq_sheet, "read", URL, "--tab", "it's 2", "--range", "A1:C3")
check("--tab and --range", G["sheet"]["asked"] == "'It''s 2'!A1:C3", G["sheet"]["asked"])
rc, out = run(opq_sheet, "read", URL, "--rows", "2")
check("a row cap, and it says there are more", "there are more" in out and "Form" not in out and G["sheet"]["asked"].endswith("!1:3"), out)
rc, out = run(opq_sheet, "read", URL, "--json")
check("--json has the cells whole", json.loads(out)["rows"][2][1] == "x" * 200)
for bad in (("read", "https://example.org/x"), ("read", URL, "--tab", "nope"), ("read", URL, "--range", "First!A1"), ("read", URL + "#gid=5"),
            ("read", URL + "#gid=9"), ("delete", URL), ("share", URL), ("read", f"https://docs.google.com/spreadsheets/d/e/2PACX-{SID}/pubhtml"), ("write", URL)):
    rc, out = run(opq_sheet, *bad)
    check(f"refused in one line: {bad[1:]}", rc == 2 and out.count("\n") == 1, out)
rc, out = run(opq_sheet, "read", "https://docs.google.com/spreadsheets/d/" + "Other" * 8 + "/edit")
check("a sheet the account can't open says which account", rc == 1 and "Can other@example.org open this sheet?" in out, out)

# ── the gate ──────────────────────────────────────────────────────────────────────────────────
for cmd, want in [("q google login", ("operator", "credentials")), ("python3 skills/varys/scripts/q google login", ("operator", "credentials")),
                  ("q google doctor", ("allow", None)), ("q mail doctor", ("allow", None)), ('q mail search "from:exam send --send"', ("allow", None)),
                  ("q mail unread --from exam", ("allow", None)), ("q mail read abc101", ("allow", None)),
                  (f'q sheet read "{URL}" --range A1:C3', ("allow", None))]:
    v = g.classify("Bash", {"command": cmd}, str(T))
    check(f"gate: {cmd}", (v.decision, v.category if want[1] else None) == want, (v.decision, v.category))


# ── q itself ──────────────────────────────────────────────────────────────────────────────────
def q(*args, **env):
    return subprocess.run([sys.executable, str(HERE / "q"), *args], capture_output=True, text=True, env={**os.environ, **env})


r = q("mail", "doctor")
check("q mail doctor runs", r.returncode == 0 and "Alerts        none" in r.stdout, (r.stdout, r.stderr))
r = q("sheet", "read", URL)
check("q sheet read runs", r.returncode == 0 and "Notes" in r.stdout, (r.stdout, r.stderr))
r = q("mail", "unread", OPQ_ROLE="backoffice")
check("the back office doesn't read mail", r.returncode != 0 and "back office" in r.stdout + r.stderr, r.stderr)
check("q --help names them", all(x in q("--help").stdout for x in ("q google login", "q mail search", "q sheet read")))
check("the older client file is untouched", (OLD.read_bytes(), OLD.stat().st_mtime_ns) == before)

print("ok" if not fails else f"{fails} failed")
sys.exit(1 if fails else 0)
