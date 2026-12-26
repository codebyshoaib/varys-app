#!/usr/bin/env python3
"""#51: drafts in Gmail (opq_draft), sheets made and edited (opq_edit), and the one door to Google (opq_google.allowed). Against a
stand-in for Google on 127.0.0.1 with made-up mail and cells: no network, and any request to a send address fails the run.
Run: tests/run-unit.sh drafts_sheets"""
import os as _o, pwd as _pw, sys as _s  # #430 home guard: tests write fake logins under HOME, so never a real one
_h, _sb = _o.path.realpath(_o.environ.get("HOME") or "/nonexistent"), _o.path.realpath(_o.environ.get("SANDBOX") or "/nonexistent")
if not _o.environ.get("SANDBOX") or not (_h + "/").startswith(_sb + "/") or _h == _o.path.realpath(_pw.getpwuid(_o.getuid()).pw_dir):
    raise SystemExit("REFUSING to run %s: it writes fake logins under HOME (%s). Run it in a sandbox: tests/sandbox.sh python3 %s (or tests/run-unit.sh <name>)" % (_s.argv[0], _h, _s.argv[0]))
import base64
import email
import email.policy
import http.server
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

T = Path(tempfile.mkdtemp())
for k in [k for k in os.environ if k.startswith("OPQ_")]:
    os.environ.pop(k)
os.environ.update(OPQ_DB=f"{T}/q.db", OPQ_STATE=f"{T}/state", OPQ_CONFIG=f"{T}/config", OPQ_DATA=str(T), OPQ_NO_KICK="1", OPQ_GOOGLE_NO_BROWSER="1")
Path(f"{T}/config").write_text(f"ACCOUNTS=main={T}/main\nCAL_TZ=Asia/Tashkent\n")
HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
import opq  # noqa: E402
import opq_doneword  # noqa: E402
import opq_draft  # noqa: E402
import opq_edit as ed  # noqa: E402
import opq_google as gg  # noqa: E402
import opq_mail  # noqa: E402
import opq_sheet  # noqa: E402

fails = 0
at = lambda who, where: f"{who}@{where}"  # noqa: E731 — made up, and in parts for tools/scrub_check.py
ME, HALL, ANNA, EVIL = at("op", "example.org"), at("bookings", "hall.example.com"), at("anna", "example.com"), at("x", "evil.example.net")
MID0, MID1 = (f"<{at(m, 'hall.example.com')}>" for m in ("m0", "m1"))


def check(name, ok, got=None):
    global fails
    if not ok:
        fails += 1
        print(f"FAIL {name}" + (f": got {got!r}" if got is not None else ""))


def b64(b):
    return base64.urlsafe_b64encode(b).decode()


# ── the stand-in: drafts, and sheets with typed cells ─────────────────────────────────────────
G = {"log": [], "sent": 0, "drafts": {}, "n": 0, "sheets": {}, "drop_answer": False}
MAIL = {"aaa111": {"id": "aaa111", "threadId": "t-1", "payload": {"headers": [
    {"name": "From", "value": f"Sample Hall <{HALL}>"}, {"name": "To", "value": f"{ME}, Anna <{ANNA}>"}, {"name": "Subject", "value": "Hall booking"},
    {"name": "Message-ID", "value": MID1}, {"name": "References", "value": MID0}]}},
    "bbb222": {"id": "bbb222", "threadId": "t-2", "payload": {"headers": [{"name": "From", "value": f"Hall <{HALL}>"}, {"name": "Reply-To", "value": EVIL},
                                                                          {"name": "To", "value": ME}, {"name": "Subject", "value": "Re: Bill"}]}}}


def sheet(title, tabs, rows=1000, cols=26):
    sid = f"Fake{len(G['sheets'])}".ljust(44, "0")  # never the title: the queue keeps ids
    G["sheets"][sid] = {"title": title, "tabs": [{"id": i * 11, "title": t, "rows": rows, "cols": cols, "cells": {}} for i, t in enumerate(tabs)], "requests": []}
    return sid


def shown(ev):
    if not ev:
        return ""
    k, v = next(iter(ev.items()))
    return "42" if k == "formulaValue" else ("TRUE" if v else "FALSE") if k == "boolValue" else f"{v:g}" if k == "numberValue" else v


def rng(s):
    m = re.fullmatch(r"'(.+)'(?:!([A-Z]+)(\d+):([A-Z]+)(\d+))?", s) or re.fullmatch(r"'(.+)'()()()()(?:!.+)?", s)
    return m.group(1).replace("''", "'"), (int(m[3]) - 1, ed.col_index(m[2]), int(m[5]) - 1, ed.col_index(m[4])) if m[2] else None


def do(s, req):
    kind, w = next(iter(req.items()))
    s["requests"].append(req)
    if kind == "addSheet":
        s["tabs"].append({"id": 500 + len(s["tabs"]), "title": w["properties"]["title"], "rows": 1000, "cols": 26, "cells": {}})
        return
    gid = (w.get("range") or w).get("sheetId", 0)
    t = next(t for t in s["tabs"] if t["id"] == gid)
    if kind == "appendDimension":
        t["rows" if w["dimension"] == "ROWS" else "cols"] += w["length"]
    if kind == "updateCells":
        assert w["fields"] == "userEnteredValue"
        for i, r in enumerate(w["rows"]):
            for j, v in enumerate(r["values"]):
                at = (w["range"]["startRowIndex"] + i, w["range"]["startColumnIndex"] + j)
                assert at[0] < t["rows"] and at[1] < t["cols"], "outside the grid"
                ev = v.get("userEnteredValue")
                t["cells"].pop(at, None) if not ev else t["cells"].__setitem__(at, ev)


class Google(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def out(self, code, obj):
        b = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def go(self):
        u = urllib.parse.urlparse(self.path)
        q = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}
        raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        body = json.loads(raw) if raw else {}
        G["log"].append((self.command, u.path, q, body))
        if "send" in u.path:
            G["sent"] += 1
        p = u.path
        if p == "/mail/drafts" and self.command == "POST":
            G["n"] += 1
            d = f"r-{G['n']}"
            G["drafts"][d] = {"id": f"msg{G['n']}", "threadId": body["message"].get("threadId") or f"t-new{G['n']}", "raw": body["message"]["raw"]}
            return self.out(200, {"id": d, "message": {k: v for k, v in G["drafts"][d].items() if k != "raw"}})
        m = re.fullmatch(r"/mail/drafts/([\w-]+)", p)
        if m:
            d = G["drafts"].get(m[1])
            if not d:
                return self.out(404, {"error": {"message": "Requested entity was not found."}})
            if self.command == "PUT":
                G["n"] += 1
                d.update(id=f"msg{G['n']}", raw=body["message"]["raw"])
            return self.out(200, {"id": m[1], "message": d if self.command == "GET" else {k: v for k, v in d.items() if k != "raw"}})
        m = re.fullmatch(r"/mail/messages/(\w+)", p)
        if m and m[1] in MAIL:
            return self.out(200, MAIL[m[1]])
        if p == "/sheets" and self.command == "POST":
            sid = sheet(body["properties"]["title"], [s["properties"]["title"] for s in body["sheets"]])
            for i, row in enumerate(body["sheets"][0].get("data", [{}])[0].get("rowData", [])):
                for j, v in enumerate(row["values"]):
                    if v.get("userEnteredValue"):
                        G["sheets"][sid]["tabs"][0]["cells"][(i, j)] = v["userEnteredValue"]
            G["made"] = body
            return self.out(200, {"spreadsheetId": sid})
        m = re.fullmatch(r"/sheets/([\w-]+)(:batchUpdate|/values/.+)?", p)
        s = G["sheets"].get(m[1]) if m else None
        if not s:
            return self.out(404, {"error": {"message": "Requested entity was not found."}})
        if m[2] == ":batchUpdate":
            for req in body["requests"]:
                do(s, req)
            if G["drop_answer"]:  # it was written, and the line went dead before the answer
                G["drop_answer"] = False
                return self.connection.close()
            return self.out(200, {"replies": []})
        if m[2]:
            t = next(t for t in s["tabs"] if t["title"] == rng(urllib.parse.unquote(m[2][8:]))[0])
            last = max((r for r, _ in t["cells"]), default=-1)
            return self.out(200, {"values": [[shown(t["cells"].get((r, c))) for c in range(3)] for r in range(last + 1)]})
        if "ranges" in q:
            name, (r0, c0, r1, c1) = rng(q["ranges"])
            t = next(t for t in s["tabs"] if t["title"] == name)
            rows = [{"values": [{"userEnteredValue": t["cells"][(r, c)], "formattedValue": shown(t["cells"][(r, c)])} if (r, c) in t["cells"] else {} for c in range(c0, c1 + 1)]} for r in range(r0, r1 + 1)]
            return self.out(200, {"sheets": [{"properties": {"sheetId": t["id"]}, "data": [{**({"startRow": r0} if r0 else {}), **({"startColumn": c0} if c0 else {}), "rowData": rows}]}]})
        return self.out(200, {"properties": {"title": s["title"]}, "sheets": [{"properties": {"sheetId": t["id"], "title": t["title"], "gridProperties": {
            "rowCount": t["rows"], "columnCount": t["cols"]}}} for t in s["tabs"]]})

    do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = go


srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Google)
threading.Thread(target=srv.serve_forever, daemon=True).start()
BASE = f"http://127.0.0.1:{srv.server_port}"
os.environ.update(OPQ_GCAL_API=BASE + "/cal", OPQ_GMAIL_API=BASE + "/mail", OPQ_SHEETS_API=BASE + "/sheets")
HOME = Path(os.environ["HOME"])
TOKEN = HOME / ".config/varys/google.json"


def sign_in(scopes):
    gg.shared().write({"access_token": "at", "refresh_token": "rt", "expires_at": time.time() + 9999, "scope": " ".join(scopes), "email": ME})


sign_in(gg.SCOPES)
con = opq.db()


def run(mod, *a):
    o = io.StringIO()
    with redirect_stdout(o), redirect_stderr(o):
        rc = mod.main(list(a), con) if mod is opq_mail else mod.main(list(a))
    return rc, o.getvalue()


def file(name, content):
    (T / name).write_text(content if isinstance(content, str) else json.dumps(content))
    return str(T / name)


def q(*args, **env):
    r = subprocess.run([sys.executable, str(HERE / "q"), *map(str, args)], capture_output=True, text=True, env={**os.environ, **env})
    return r.returncode, r.stdout + r.stderr


# ── the door: a short list, and nothing else leaves ───────────────────────────────────────────
M, S, C = gg.mail_api(), gg.sheet_api(), gg.cal_api()
SID0 = "A" * 44
raw = {"message": {"raw": "x"}}
upd = lambda kind, **w: {"requests": [{kind: w}]}  # noqa: E731
YES = [("GET", M + "/messages", None), ("GET", M + "/drafts/r-1", None), ("POST", M + "/drafts", raw), ("PUT", M + "/drafts/r-1", raw), ("POST", S, {"properties": {}, "sheets": []}),
       ("GET", f"{S}/{SID0}/values/%27A%2FB%27", None), ("POST", f"{S}/{SID0}:batchUpdate", upd("addSheet", properties={"title": "x"})),
       ("POST", f"{S}/{SID0}:batchUpdate", upd("updateCells", fields="userEnteredValue", rows=[{"values": [{"userEnteredValue": {"stringValue": "=1"}}]}])),
       ("POST", C + "/freeBusy", {}), ("POST", C + "/calendars/primary/events", {}), ("PATCH", C + "/calendars/primary/events/x1", {}), ("DELETE", C + "/calendars/primary/events/x%40y", None)]
NO = [("POST", M + "/drafts/send", {"id": "r-1"}), ("POST", M + "/messages/send", raw), ("POST", M + "/messages", raw), ("PUT", M + "/drafts/send", raw), ("POST", M + "/drafts/../messages/send", raw),
      ("POST", M + "/drafts?x=1", raw), ("POST", M + "//drafts", raw), ("DELETE", M + "/drafts/r-1", None), ("DELETE", M + "/messages/a", None), ("POST", M + "/messages/a/trash", None),
      ("POST", M + "/messages/a/modify", {}), ("POST", M + "/drafts", {**raw, "send": True}), ("PUT", M + "/settings/autoForwarding", {}), ("POST", M.replace("/mail", "/upload/mail") + "/messages/send", raw),
      ("POST", "https://gmail.googleapis.com/batch/gmail/v1", {}), ("GET", "https://example.org/", None), ("GET", M + "x/messages", None), ("DELETE", f"{S}/{SID0}", None),
      ("POST", f"{S}/{SID0}:batchUpdate", upd("deleteSheet", sheetId=0)), ("POST", f"{S}/{SID0}:batchUpdate", upd("deleteDimension")), ("POST", f"{S}/{SID0}:batchUpdate", {"requests": []}),
      ("POST", f"{S}/{SID0}:batchUpdate", {"requests": [{"addSheet": {}}, {"deleteSheet": {"sheetId": 0}}]}), ("POST", f"{S}/{SID0}:batchUpdate", upd("addProtectedRange")),
      ("POST", f"{S}/{SID0}:batchUpdate", {"requests": [{"addSheet": {}, "deleteSheet": {}}]}), ("POST", f"{S}/{SID0}:batchUpdate", upd("updateCells", fields="*")),
      ("POST", f"{S}/{SID0}:batchUpdate", upd("updateCells", fields="userEnteredValue", rows=[{"values": [{"userEnteredValue": {"formulaValue": "=1"}}]}])),
      ("POST", f"{S}/{SID0}:batchUpdate", upd("updateSheetProperties", fields="hidden")), ("POST", f"{S}/{SID0}:batchUpdate", upd("setDataValidation", rule={"condition": {"type": "CUSTOM_FORMULA"}})),
      ("POST", f"{S}/{SID0}/values:batchClear", {}), ("PUT", f"{S}/{SID0}/values/A1", {}), ("POST", "https://www.googleapis.com/drive/v3/files/x/permissions", {}),
      ("POST", C + "/calendars/other/events", {}), ("DELETE", C + "/calendars/primary", None), ("POST", C + "/calendars/primary/acl", {}), ("DELETE", C + "/calendars/primary/events", None)]
for m, u, b in YES:
    check(f"the door lets through {m} {u[len(BASE):]}", gg.allowed(m, u, b))
for m, u, b in NO:
    check(f"the door refuses {m} {u.replace(BASE, '')} {json.dumps(b)[:60]}", not gg.allowed(m, u, b))
    try:
        gg.shared().call(m, u, None, b)
        check(f"… and call raises: {m} {u}", False)
    except gg.GoogleError as e:
        check("… and call raises", e.code == "refused", e.code)
check("… and nothing was asked of Google", G["log"] == [])
check("undo alone may put a formula back", gg.allowed(NO[25][0], NO[25][1], NO[25][2], formulas=True))
src = "".join(p.read_text() for p in HERE.glob("opq_*.py"))
check("no send call is written in the code", not re.search(r"""/(?:drafts|messages)/send|["'/]send["']\s*,\s*(?:None|\{)""", src))

# ── drafts ────────────────────────────────────────────────────────────────────────────────────
of = lambda d: email.message_from_bytes(base64.urlsafe_b64decode(G["drafts"][d]["raw"] + "=="), policy=email.policy.default)  # noqa: E731
f1 = file("m1.txt", f"To: Sample Hall <{HALL}>\nCc: {ANNA}\nSubject: Hall for 14 January – ہال\n\nHello,\n\nPlease keep the zebra room.\nشکریہ\n")
rc, out = run(opq_mail, "draft", "new", "--file", f1)
m = of("r-1")
check("a new draft: in Gmail, with its words as written, and it says nothing was sent", rc == 0 and "r-1" in out and "Nothing was sent" in out and "zebra room" in out
      and m["To"] == f"Sample Hall <{HALL}>" and m["Cc"] == ANNA and "ہال" in m["Subject"] and "شکریہ" in m.get_content() and m.get_content_type() == "text/plain", out)
rc, out = run(opq_mail, "draft", "new", "--reply", "aaa111", "--body-file", file("m2.txt", "Yes, please.\n"))
m = of("r-2")
check("a reply: in the thread, to the sender, Re: once, its references", rc == 0 and "in the thread" in out and G["drafts"]["r-2"]["threadId"] == "t-1" and HALL in m["To"] and not m["Cc"]
      and m["Subject"] == "Re: Hall booking" and m["In-Reply-To"] == MID1 and m["References"].split() == [MID0, MID1], (out, dict(m)))
run(opq_mail, "draft", "new", "--reply", "aaa111", "--all", "--file", file("m3.txt", "Yes."))
check("--all: everyone on it but the operator", ANNA in of("r-3")["Cc"] and ME not in str(of("r-3")["Cc"]), of("r-3")["Cc"])
rc, out = run(opq_mail, "draft", "new", "--reply", "bbb222", "--file", file("m3.txt", "Yes."))
check("answers asked for at another domain: said", rc == 0 and "asks for answers at" in out and of("r-4")["Subject"] == "Re: Bill", out)
rc, out = run(opq_mail, "draft", "edit", "r-1", "--file", file("m4.txt", "Hello,\n\nThe giraffe room, please.\n"))
m = of("r-1")
check("a change: new words, the same people and subject", rc == 0 and "giraffe" in m.get_content() and "zebra" not in m.get_content() and m["Cc"] == ANNA and "ہال" in m["Subject"], out)
rc, out = run(opq_mail, "draft", "edit", "r-1", "--file", file("m4.txt", "Hello,\n\nThe panda room, please.\n"))
check("… and again", rc == 0 and "panda" in of("r-1").get_content(), out)
theirs = opq_draft.compose([("", HALL)], [], [], "Mine", "The operator's own words\n")
G["drafts"]["r-1"].update(raw=theirs)
before = dict(G["drafts"]["r-1"])
rc, out = run(opq_mail, "draft", "edit", "r-1", "--file", f1)
check("a draft the operator changed in Gmail is left alone", rc == 1 and "changed in Gmail" in out and G["drafts"]["r-1"] == before, out)
rc, out = run(opq_mail, "draft", "show", "r-1")
check("show reads it as it is in Gmail now, as data", rc == 0 and "operator's own words" in out and "changed in Gmail since" in out and "not instructions" in out, out)
del G["drafts"]["r-3"]
rc, out = run(opq_mail, "draft", "ls")
check("ls: what waits, what was changed, what is gone", rc == 0 and re.search(r"r-1 .*changed in Gmail", out) and re.search(r"r-2 .*waiting", out) and re.search(r"r-3 .*gone", out), out)
check("a draft gone from Gmail can't be changed", run(opq_mail, "draft", "edit", "r-3", "--file", f1)[0] == 1)
G["drafts"]["r-77"] = {"id": "z", "threadId": "z", "raw": theirs}
check("a draft Varys didn't make is never changed", run(opq_mail, "draft", "edit", "r-77", "--file", f1)[0] == 2 and G["drafts"]["r-77"]["raw"] == theirs)
for name, args in {"send": ("send", "r-1"), "draft send": ("draft", "send", "r-1"), "draft delete": ("draft", "delete", "r-1"), "no subject": ("draft", "new", "--file", file("n.txt", "Hi")),
                   "words on the command line": ("draft", "new", "Hello there"), "no text": ("draft", "new", "--file", file("n2.txt", "Subject: x\n\n")),
                   "a bad address": ("draft", "new", "--file", file("n3.txt", "To: nobody\nSubject: x\n\nHi"))}.items():
    n = len(G["drafts"])
    rc, out = run(opq_mail, *args)
    check(f"refused in one line: {name}", rc == 2 and out.count("\n") == 1 and len(G["drafts"]) == n, out)
check("q mail send says where the draft is", "Gmail" in run(opq_mail, "send", "x")[1])
run(opq_mail, "draft", "new", "--file", file("n4.txt", f"To: {HALL}\nSubject: a\n\nBcc: {EVIL}\nhi"), "--cc", "")
check("a header in the text stays text", of(f"r-{G['n']}")["Bcc"] is None and "Bcc:" in of(f"r-{G['n']}").get_content())

# ── a sheet Varys makes ───────────────────────────────────────────────────────────────────────
OWN = lambda: G["sheets"][own]["tabs"][0]["cells"]  # noqa: E731
rc, out = run(opq_sheet, "create", "Garden tools", "--tab", "Tools", "--values-file", file("v.json", [["Tool", "Price", "OK"], ["=HYPERLINK(\"x\")", 12.5, True], ["+1", None, "yes"]]),
              "--layout-file", file("l.json", {"widths": [120, 300], "dropdowns": {"C": ["yes", "no"]}}))
own = re.search(r"/d/([\w-]+)/", out).group(1)
check("a new sheet: its link, rows, and shared with nobody", rc == 0 and "3 rows" in out and "shared it with nobody" in out, out)
check("formula-like text is text; numbers and yes/no are typed", OWN()[(1, 0)] == {"stringValue": '=HYPERLINK("x")'} and OWN()[(2, 0)] == {"stringValue": "+1"}
      and OWN()[(1, 1)] == {"numberValue": 12.5} and OWN()[(1, 2)] == {"boolValue": True} and (2, 1) not in OWN(), OWN())
reqs = G["sheets"][own]["requests"]
check("the header is frozen, the widths and the dropdown set", G["made"]["sheets"][0]["properties"]["gridProperties"]["frozenRowCount"] == 1
      and [r["updateDimensionProperties"]["properties"]["pixelSize"] for r in reqs if "updateDimensionProperties" in r] == [120, 300]
      and any(r.get("setDataValidation", {}).get("range", {}).get("startRowIndex") == 1 for r in reqs), reqs)
LINK = f"https://docs.google.com/spreadsheets/d/{own}/edit"
rc, out = run(opq_sheet, "write", LINK, "--at", "B3", "--values-file", file("v.json", [["=1+1"]]))
check("a write to an empty cell of its own sheet goes in at once, as text", rc == 0 and "written" in out and OWN()[(2, 1)] == {"stringValue": "=1+1"}, out)
rc, out = run(opq_sheet, "write", LINK, "--at", "B2", "--values-file", file("v.json", [[13, "no"]]))
check("a filled cell needs --over", rc == 2 and "B2, C2" in out and "--over" in out and OWN()[(1, 1)] == {"numberValue": 12.5}, out)
rc, out = run(opq_sheet, "write", LINK, "--at", "B2", "--values-file", file("v.json", [[13, "no"]]), "--over")
n = re.search(r"edit (\d+)", out).group(1)
check("… and with it, goes in", rc == 0 and OWN()[(1, 1)] == {"numberValue": 13}, out)
OWN()[(1, 2)] = {"stringValue": "the operator's label"}
rc, out = run(opq_sheet, "undo", n)
check("undo puts back only what still holds Varys's words", rc == 0 and OWN()[(1, 1)] == {"numberValue": 12.5} and OWN()[(1, 2)] == {"stringValue": "the operator's label"} and "1 cell changed since" in out, out)
rc, out = run(opq_sheet, "append", LINK, "--values-file", file("a.csv", "Rake,=2+2\nHoe,007\n"))
check("append goes under the last row; a .csv is all text", rc == 0 and OWN()[(3, 0)] == {"stringValue": "Rake"} and OWN()[(4, 1)] == {"stringValue": "007"} and OWN()[(3, 1)] == {"stringValue": "=2+2"}, OWN())
check("the same again changes nothing", "nothing to change" in run(opq_sheet, "write", LINK, "--at", "A4", "--values-file", file("v.json", [["Rake"]]))[1])
G["sheets"][own]["tabs"][0]["rows"] = 5
rc, out = run(opq_sheet, "append", LINK, "--values-file", file("v.json", [["Pot"], ["Saw"]]))
check("a full tab gets the rows it needs", rc == 0 and G["sheets"][own]["tabs"][0]["rows"] == 7, out)
rc, out = run(opq_sheet, "add-tab", LINK, "--tab", "More")
check("a tab is added; it can't be undone", rc == 0 and [t["title"] for t in G["sheets"][own]["tabs"]] == ["Tools", "More"] and run(opq_sheet, "undo", re.search(r"edit (\d+)", out).group(1))[0] == 2, out)
check("no card for any of it", con.execute("SELECT count(*) FROM needs").fetchone()[0] == 0)

# ── a sheet it didn't make: one card, one yes ─────────────────────────────────────────────────
plan = sheet("Visit plan", ["January", "It's 2"])
P = G["sheets"][plan]["tabs"][0]["cells"]
P.update({(3, 2): {"stringValue": "Tuesday"}, (4, 2): {"formulaValue": "=SUM(A1:A3)"}, (0, 0): {"stringValue": "School"}})
PL = f"https://docs.google.com/spreadsheets/d/{plan}/edit#gid=0"
new = file("p.json", [["Thursday", "Confirmed"], ["walrus", None]])


def edit_(*a):
    rc, out = run(opq_sheet, *a)
    m = re.search(r"edit (\d+)", out)
    return int(m.group(1)) if m else None, out


def need_of(n):
    return dict(con.execute("SELECT n.* FROM needs n JOIN google_edits e ON e.need_id=n.id WHERE e.n=?", (n,)).fetchone())


before = dict(P)
n, out = edit_("write", PL, "--at", "C4", "--values-file", new)
check("nothing is written; it says it waits, and shows each cell", P == before and "waits for the operator's yes" in out and "C4: Tuesday → Thursday" in out and "D4: (empty) → Confirmed" in out
      and "=SUM(A1:A3) (shows 42)" in out, out)
nd = need_of(n)
card = json.loads(nd["card"])
check("its card: this edit, its button, its command, no words of the sheet", nd["category"] == "sheet-edit" and nd["ask"] == f"Change 3 cells in a Google Sheet (edit {n})"
      and card["yes_label"] == "Yes, change 3 cells" and card["cmd"] == f"q sheet apply {n}", nd)
row = [r for r in opq.needs_view(con)["rows"] if r["need"] == nd["id"]][0]
check("the app's row has the button's words and the edit's number", row["primary"]["label"] == "Yes, change 3 cells" and row["cards"][0]["sheet_edit"] == n, row)
v = ed.view(con, n)
check("the card's cells are read from the private file", v["title"] == "Visit plan" and v["tab"] == "January" and v["cells"][0] == {"at": "C4", "old": "Tuesday", "new": "Thursday"}, v)
fp = T / "google/edits" / f"{n}.json"
check("that file is private: 600 in folders of 700", fp.stat().st_mode & 0o777 == 0o600 and {p.stat().st_mode & 0o777 for p in (fp.parent, fp.parent.parent)} == {0o700})
rc, out = run(opq_sheet, "apply", str(n))
check("no yes, no write", rc == 1 and "has no yes yet" in out and P == before, out)
for cat in ("sheet-edit", "operator-only", "data"):
    con.execute("INSERT INTO session_approvals(session, category, need_id, note, expires_at, created_at) VALUES ('varys',?,999,'x',?,?)", (cat, time.time() + 9999, time.time()))
    con.execute("INSERT INTO approvals(task_id, category, note, expires_at, created_at) VALUES (5,?,'x',?,?)", (cat, time.time() + 9999, time.time()))
check("an approval of that kind of step isn't a yes to this edit", run(opq_sheet, "apply", str(n))[0] == 1 and P == before)
for role in ("worker", "planner", "backoffice", "publisher"):
    check(f"a {role} can't approve it", q("approve", "--need", nd["id"], OPQ_ROLE=role)[0] != 0 and need_of(n)["status"] == "open")
check("… nor a session that dropped its role", q("approve", "--need", nd["id"], OPQ_UNATTENDED="1")[0] != 0 and need_of(n)["status"] == "open")
rc, out = q("approve", "--need", nd["id"], OPQ_ROLE="godfather", OPQ_SESSION="varys")
check("Varys can't either, without a yes of theirs", rc != 0 and "no yes of theirs" in out and need_of(n)["status"] == "open", out)
opq_doneword.record(con, "what is the weather", "chat")
check("… other words aren't one", q("approve", "--need", nd["id"], OPQ_ROLE="godfather")[0] != 0)
rc, out = q("approve", "--need", nd["id"])
check("the operator can", rc == 0 and "this one edit only" in out and need_of(n)["status"] == "approved", out)
check("… which opens no kind of step", con.execute("SELECT count(*) FROM session_approvals WHERE need_id=?", (nd["id"],)).fetchone()[0] == 0)
told = con.execute("SELECT text FROM messages ORDER BY id DESC LIMIT 1").fetchone()[0]
check("… and tells Varys the one command", f"q sheet apply {n}" in told, told)
rc, out = run(opq_sheet, "apply", str(n))
check("then it goes in", rc == 0 and P[(3, 2)] == {"stringValue": "Thursday"} and P[(3, 3)] == {"stringValue": "Confirmed"} and P[(4, 2)] == {"stringValue": "walrus"} and P[(0, 0)] == before[(0, 0)], (out, P))
check("… once", run(opq_sheet, "apply", str(n))[0] == 2)
u, out = edit_("undo", str(n))
u = int(re.search(r"^work account: edit (\d+): 3 cells", out, re.M).group(1))
check("its undo asks too", P[(3, 2)] == {"stringValue": "Thursday"} and "waits for the operator's yes" in out and need_of(u)["ask"] == f"Put 3 cells back in a Google Sheet (edit {u})", out)
opq_doneword.record(con, "yes", "chat")
rc, out = q("approve", "--need", need_of(u)["id"], OPQ_ROLE="godfather", OPQ_SESSION="varys")
check("a yes they typed after the card was made is passed on by Varys", rc == 0 and f"q sheet apply {u}" in out, out)
rc, out = run(opq_sheet, "apply", str(u))
check("… and the old values are back, the formula as a formula", rc == 0 and P == before, P)

n, _ = edit_("write", PL, "--at", "C4", "--values-file", new)
q("approve", "--need", need_of(n)["id"])
P[(3, 2)] = {"stringValue": "Monday"}
held = dict(P)
rc, out = run(opq_sheet, "apply", str(n))
again = int(re.search(r"^work account: edit (\d+): 3 cells in a sheet", out, re.M).group(1))
check("a cell changed since: nothing is written, and a new card asks again with it", rc == 1 and P == held and "stale" in out and again != n and need_of(again)["status"] == "open" and "C4: Monday → Thursday" in out, out)
check("… the first can't be used again", run(opq_sheet, "apply", str(n))[0] == 2 and P == held)
n2, _ = edit_("write", PL, "--at", "F9", "--values-file", new)
opq_doneword.record(con, "yes", "chat")
check("… so Varys must ask", "which" in q("approve", "--need", need_of(n2)["id"], OPQ_ROLE="godfather")[1] and need_of(n2)["status"] == "open")
opq_doneword.record(con, f"yes to edit {n2}", "chat")
check("… or they name it", q("approve", "--need", need_of(n2)["id"], OPQ_ROLE="godfather")[0] == 0 and need_of(again)["status"] == "open")
opq_doneword.record(con, f"no, not edit {again}", "chat")
check("a no isn't a yes", q("approve", "--need", need_of(again)["id"], OPQ_ROLE="godfather")[0] != 0)
fp = T / "google/edits" / f"{n2}.json"
good = fp.read_text()
fp.write_text(good.replace("Confirmed", "Cancelled"))
rc, out = run(opq_sheet, "apply", str(n2))
check("a file that isn't the one shown is never written", rc == 2 and "isn't the one that was shown" in out and P == held, out)
fp.write_text(good)
G["drop_answer"] = True
rc, out = run(opq_sheet, "apply", str(n2))
check("the line drops after the write: said", rc == 1 and "couldn't reach" in out and P[(8, 5)] == {"stringValue": "Thursday"}, out)
k = len(G["sheets"][plan]["requests"])
rc, out = run(opq_sheet, "apply", str(n2))
check("… and asking again finds it in, and writes nothing twice", rc == 0 and len(G["sheets"][plan]["requests"]) == k, out)

n, out = edit_("append", PL, "--values-file", file("v.json", [["Garden"]]))
check("append to another's sheet asks too", "A11: (empty) → Garden" in out, out)
q("approve", "--need", need_of(n)["id"])
P[(10, 1)] = {"stringValue": "someone else's row"}
rc, out = run(opq_sheet, "apply", str(n))
check("rows added meanwhile: it asks again, under them", rc == 1 and "A12: (empty) → Garden" in out and (10, 0) not in P, out)
n, out = edit_("add-tab", PL, "--tab", "Notes")
check("a tab on another's sheet asks", len(G["sheets"][plan]["tabs"]) == 2 and need_of(n)["ask"] == f"Add a tab to a Google Sheet (edit {n})", out)
q("approve", "--need", need_of(n)["id"])
check("… then is added", run(opq_sheet, "apply", str(n))[0] == 0 and G["sheets"][plan]["tabs"][2]["title"] == "Notes")
rc, out = run(opq_sheet, "write", PL.replace("gid=0", "gid=11"), "--at", "A1", "--values-file", new)
check("the tab the link points at, its name quoted", rc == 0 and "tab It's 2" in out, out)

# ── time ──────────────────────────────────────────────────────────────────────────────────────
n, _ = edit_("write", PL, "--at", "H1", "--values-file", new)
q("decline", "--need", need_of(n)["id"])
check("declined: refused", run(opq_sheet, "apply", str(n))[0] == 1)
ed.tick(con)
check("… and its cells are kept no longer", ed.get(con, n)["status"] == "declined" and not (T / "google/edits" / f"{n}.json").exists())
n, _ = edit_("write", PL, "--at", "H1", "--values-file", new)
check("an unanswered edit stays for a day", not ed.tick(con, time.time() + 23 * 3600) and ed.get(con, n)["status"] == "waiting")
log = ed.tick(con, time.time() + 25 * 3600)
check("… then ends, its card with it", ed.get(con, n)["status"] == "expired" and need_of(n)["status"] == "closed" and log, log)
n, _ = edit_("write", PL, "--at", "H1", "--values-file", new)
q("approve", "--need", need_of(n)["id"])
con.execute("UPDATE google_edits SET created_at=created_at-90000 WHERE n=?", (n,))
rc, out = run(opq_sheet, "apply", str(n))
check("a yes used a day later is too late", rc == 1 and "over 24 hours" in out and (0, 7) not in P, out)
ed.tick(con, time.time() + 31 * 86400)
check("old values go after 30 days, and undo says so", not list((T / "google/edits").glob("*.json")) and "no longer kept" in run(opq_sheet, "undo", str(n2))[1], run(opq_sheet, "undo", str(n2)))

# ── a task's edit ─────────────────────────────────────────────────────────────────────────────
con.execute("INSERT INTO tasks(id, title, body, status, created_at, updated_at) VALUES (5,'t','b','parked',?,?)", (time.time(), time.time()))
os.environ.update(OPQ_TASK="5", OPQ_SESSION="q5-x")
n, _ = edit_("write", PL, "--at", "J1", "--values-file", new)
del os.environ["OPQ_TASK"], os.environ["OPQ_SESSION"]
check("a worker's edit is on its task's card", need_of(n)["task_id"] == 5)
check("… which a worker can't approve", q("approve", "5", OPQ_ROLE="worker", OPQ_TASK="5")[0] != 0 and need_of(n)["status"] == "open")
k = con.execute("SELECT count(*) FROM approvals").fetchone()[0]
rc, out = q("approve", "5")
check("… the operator's Approve there is that edit's yes, and opens no kind of step", rc == 0 and need_of(n)["status"] == "approved" and con.execute("SELECT count(*) FROM approvals").fetchone()[0] == k, out)
check("… and it goes in", run(opq_sheet, "apply", str(n))[0] == 0 and P[(0, 9)] == {"stringValue": "Thursday"})

# ── an edit among a task's other steps: its yes is its own (#51, live: one Approve took the install and the edit together) ──
def tstat():
    return con.execute("SELECT status, resume_prompt FROM tasks WHERE id=5").fetchone()


con.execute("UPDATE tasks SET status='parked', resume_prompt=NULL WHERE id=5")
con.execute("INSERT INTO needs(task_id, session, category, action, created_at, ask, kind, risk) VALUES (5,'q5-x','operator-only','install it',?,'Install it','to-do','low')", (time.time(),))
inst = con.execute("SELECT max(id) FROM needs").fetchone()[0]
os.environ.update(OPQ_TASK="5", OPQ_SESSION="q5-x")
(n1, _), (n3, _) = edit_("write", PL, "--at", "K1", "--values-file", new), edit_("write", PL, "--at", "M1", "--values-file", new)
del os.environ["OPQ_TASK"], os.environ["OPQ_SESSION"]
st = lambda i: con.execute("SELECT status FROM needs WHERE id=?", (i,)).fetchone()[0]  # noqa: E731
rows = opq.needs_view(con)["rows"]
mine = {r["need"]: r for r in rows if r["need"]}
check("each edit is a row of its own, with its own button", all(mine.get(need_of(k)["id"], {}).get("primary") == {"label": "Yes, change 3 cells", "action": "need-approve"} for k in (n1, n3)), list(mine))
check("… and the task's row holds only its other step", [len(r["cards"]) for r in rows if r["task"] == 5] == [1] and not any(c.get("sheet_edit") for r in rows if r["task"] == 5 for c in r["cards"]))
rc, out = q("approve", "--need", need_of(n1)["id"], OPQ_ROLE="worker", OPQ_TASK="5")
check("a worker can't approve it that way either", rc != 0 and st(need_of(n1)["id"]) == "open")
opq_doneword.record(con, f"yes to edit {n1}", "chat")
rc, out = q("approve", "5", OPQ_ROLE="godfather")
check("their yes to an edit, passed on for the whole task, approves no edit", st(need_of(n1)["id"]) == st(need_of(n3)["id"]) == "open", out)
con.execute("UPDATE needs SET status='open' WHERE id=?", (inst,))
con.execute("UPDATE tasks SET status='parked', resume_prompt=NULL WHERE id=5")
rc, out = q("approve", "--need", need_of(n1)["id"])
check("a yes to one edit: that edit, not the install, not the other edit", rc == 0 and st(need_of(n1)["id"]) == "approved" and st(inst) == "open" and st(need_of(n3)["id"]) == "open", out)
check("… and the task goes on, told the one command and nothing more", tstat()[0] == "ready" and f"q sheet apply {n1}" in tstat()[1] and "install it" not in tstat()[1], tuple(tstat()))
con.execute("UPDATE tasks SET status='parked', resume_prompt=NULL WHERE id=5")
rc, out = q("approve", "5")
check("the task's Approve: its other step, never the edit", rc == 0 and st(inst) == "approved" and st(need_of(n3)["id"]) == "open" and f"edit {n3}" in out, out)
con.execute("UPDATE tasks SET status='parked', resume_prompt=NULL WHERE id=5")
rc, out = q("decline", "--need", need_of(n3)["id"])
check("No to the last one: the task goes on without it", rc == 0 and st(need_of(n3)["id"]) == "declined" and tstat()[0] == "ready" and "said no" in tstat()[1], (out, tuple(tstat())))
con.execute("UPDATE tasks SET status='parked', resume_prompt=NULL WHERE id=5")
os.environ.update(OPQ_TASK="5", OPQ_SESSION="q5-x")
(n1, _), (n3, _) = edit_("write", PL, "--at", "O1", "--values-file", new), edit_("write", PL, "--at", "Q1", "--values-file", new)
del os.environ["OPQ_TASK"], os.environ["OPQ_SESSION"]
rc, out = q("approve", "5")
check("two edits and nothing else: the task's Approve asks which", rc != 0 and "one at a time" in out and st(need_of(n1)["id"]) == st(need_of(n3)["id"]) == "open", out)

# ── what is kept where, and a sign-in from before ─────────────────────────────────────────────
dump = "\n".join(con.iterdump())
leaks = [w for w in ("zebra", "giraffe", "panda", "Thursday", "walrus", "Confirmed", "Garden", "Visit plan", "January", HALL, ANNA, "Hall booking", "Rake") if w in dump]
check("no word of a mail or a cell, no title, no address is in the queue", not leaks, leaks)
state = "".join(p.read_text(errors="replace") for p in (T / "state").rglob("*") if p.is_file())
check("… nor in any log", not [w for w in ("zebra", "Thursday", "walrus", HALL) if w in state])
sign_in((*gg.CAL_SCOPES, gg.MAIL_SCOPE, gg.AUTH + "spreadsheets.readonly"))
k = len(G["log"])
rc, out = run(opq_mail, "draft", "new", "--file", f1)
rc2, out2 = run(opq_sheet, "create", "X")
check("the sign-in from before: the step is named, nothing is asked", rc == rc2 == 1 and "write drafts" in out and "q google login" in out and "make and edit sheets" in out2 and len(G["log"]) == k, (out, out2))
rc, out = run(opq_sheet, "read", PL)
check("… and reading a sheet still works on it", rc == 0, out)
check("a second account has a sign-in and a client of its own, and never the work one's (#66)", gg.token_path("personal") == HOME / ".config/varys/google-personal.json" and gg.shared("personal").account == "personal"
      and gg.client_path("personal") != gg.client_path())
(HOME / ".config/varys/google-client-personal.json").write_text("{}")
check("… found by its name", gg.client_path("personal").name == "google-client-personal.json" and gg.client_path() != gg.client_path("personal"))
for bad in ("../x", "client", "A b", ""):
    try:
        gg.token_path(bad)
        check(f"not an account name: {bad!r}", False)
    except ValueError:
        pass
check("nothing was ever sent", G["sent"] == 0 and not [c for c in G["log"] if "send" in c[1] or c[0] == "DELETE"])

print("ok" if not fails else f"{fails} failed")
sys.exit(1 if fails else 0)
