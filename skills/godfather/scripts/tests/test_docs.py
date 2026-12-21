#!/usr/bin/env python3
"""#91: the document library. `q doc add <file|link>` saves a shared document's full text as Markdown under the queue's
docs/ folder (a YAML header: title, kind, source, owner, shared by, dates), records it in queue.db (docs, doc_links and
a full-text index), rewrites docs/INDEX.md, and links it to the knowledge-base pages and tasks it is about. Local files
convert on the spot (Markdown, text, HTML, Word, PDF, CSV), a public link is downloaded (a Google Doc as its Markdown
export, a Sheet as CSV per tab), and a link that needs the operator's account (private Drive, Slack, claude.ai), or a
scanned PDF, waits for the back office, which reads it and runs `q doc fill` (or `q doc fail`). Briefs list the docs on
a task's pages (titles and paths, never the text); the snapshot has one line. Every name here is made up.
Against a throwaway queue. Run: tests/sandbox.sh python3 tests/test_docs.py"""
import os as _o, pwd as _pw, sys as _s  # #430 home guard: tests write fake logins under HOME, so never a real one
_h, _sb = _o.path.realpath(_o.environ.get("HOME") or "/nonexistent"), _o.path.realpath(_o.environ.get("SANDBOX") or "/nonexistent")
if not _o.environ.get("SANDBOX") or not (_h + "/").startswith(_sb + "/") or _h == _o.path.realpath(_pw.getpwuid(_o.getuid()).pw_dir):
    raise SystemExit("REFUSING to run %s: it writes fake logins under HOME (%s). Run it in a sandbox: tests/sandbox.sh python3 %s (or tests/run-unit.sh <name>)" % (_s.argv[0], _h, _s.argv[0]))
import http.server
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from pathlib import Path

T = Path(tempfile.mkdtemp())
HOME = T / "home"
(HOME / ".claude").mkdir(parents=True)
DATA = T / "data"
os.environ.update(HOME=str(HOME), OPQ_DB=f"{T}/q.db", OPQ_STATE=f"{T}/state", OPQ_CONFIG=f"{T}/config", OPQ_DATA=str(DATA),
                  OPQ_NO_KICK="1")
for k in ("OPQ_ROLE", "OPQ_TASK", "OPQ_SESSION", "OPQ_UNATTENDED"):
    os.environ.pop(k, None)
Path(f"{T}/config").write_text(f"ACCOUNTS=main={HOME}/.claude\nGODFATHER_ACCOUNT=main\nPRESET=engineer\n")
HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
sys.argv = ["q-dispatch"]
import opq  # noqa: E402

fails = 0


def check(name, ok, got=None):
    global fails
    if not ok:
        fails += 1
        print(f"FAIL {name}" + (f": got {got!r}"[:900] if got is not None else ""))


def q(*args, env=None):
    e = {**os.environ, **(env or {})}
    return subprocess.run([sys.executable, str(HERE / "q"), *args], capture_output=True, text=True, env=e)


GF = {"OPQ_ROLE": "godfather"}
W5 = {"OPQ_ROLE": "worker", "OPQ_TASK": "5"}
BACK = {"OPQ_ROLE": "backoffice"}
FAKE_UID = "U0FAKE" + "USR1"  # a made-up Slack member id, built here so the scrub check never meets one
SRC = T / "src"
SRC.mkdir()
DOCS = DATA / "docs"

# ── the migration ─────────────────────────────────────────────────────────────────────────────
DATA.mkdir()
old = sqlite3.connect(f"{T}/q.db")
old.executescript(opq.SCHEMA)
old.close()
con = opq.db()
tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type IN ('table','view')")}
check("the migration makes docs and doc_links", {"docs", "doc_links"} <= tables, tables)
import opq_docs  # noqa: E402
import opq_kb  # noqa: E402

NOW = time.time()


def task(tid, title, body="", status="ready"):
    con.execute("INSERT INTO tasks(id, title, body, status, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                (tid, title, body, status, NOW - 3600, NOW - 3600))


task(5, "Hillside rollout: the term calendar for the mentors")
task(6, "Billing screens tidy-up")
opq_kb.add_page(con, "project", "Hillside rollout", aliases=["Hillside"], about="The region on the partner's number", who="godfather")
opq_kb.add_page(con, "person", "Nadia Qureshi", aliases=["Nadia"], about="Academics lead at the partner", who="godfather")


def doc_row(n):
    return dict(con.execute("SELECT * FROM docs WHERE id=?", (n,)).fetchone())


def last_id():
    return con.execute("SELECT max(id) FROM docs").fetchone()[0]


def front(path):
    """The YAML header of a saved doc, as a dict of raw strings."""
    text = Path(path).read_text()
    assert text.startswith("---\n"), text[:80]
    head = text[4:text.index("\n---\n")]
    return dict(line.split(": ", 1) for line in head.splitlines() if ": " in line), text[text.index("\n---\n") + 5:]


# ── local files: each converter ───────────────────────────────────────────────────────────────
md = SRC / "term-notes.md"
md.write_text("# Term notes for Hillside\n\nClasses begin on Monday 3 August.\n\n## Before the first day\n\n- Heads confirm sections\n- Mentors meet\n")
r = q("doc", "add", str(md), "--about", "Hillside", "--by", "Nadia Qureshi", env=GF)
check("q doc add <a Markdown file>", r.returncode == 0 and "saved doc 1" in r.stdout, r.stdout + r.stderr)
d1 = doc_row(1)
check("… saved, its title from the first heading", d1["status"] == "saved" and d1["title"] == "Term notes for Hillside" and d1["kind"] == "md", d1)
check("… in docs/<slug>.md", d1["path"] == "term-notes-for-hillside.md" and (DOCS / d1["path"]).is_file(), d1["path"])
hd, body = front(DOCS / d1["path"])
check("… with a YAML header: doc, title, kind, source, shared_by, saved_on, about, words, sha256",
      hd.get("doc") == "1" and hd.get("title") == '"Term notes for Hillside"' and hd.get("kind") == "md" and str(md) in hd.get("source", "")
      and hd.get("shared_by") == '"Nadia Qureshi"' and hd.get("saved_on", "").startswith(time.strftime("%Y-%m-%d"))
      and "Hillside rollout" in hd.get("about", "") and hd.get("words", "0").isdigit() and len(hd.get("sha256", "").strip('"')) == 64, hd)
check("… and the text below it, as written", "Classes begin on Monday 3 August." in body and "- Heads confirm sections" in body, body)
check("… words counted", d1["words"] >= 15, d1["words"])
fact = con.execute("SELECT * FROM kb_facts WHERE source_kind='doc' AND source_ref='1'").fetchone()
check("--about puts a fact on the page: Doc: <title> (shared by X, date) · q doc show N",
      fact is not None and fact["text"].startswith("Doc: Term notes for Hillside (shared by Nadia Qureshi,") and "q doc show 1" in fact["text"], fact and dict(fact))
check("… a doc fact counts as evidence", "doc" in opq_kb.EVIDENCE)

txt = SRC / "plain.txt"
txt.write_text("Bus routes for the new term.\nRoute 4 now stops at the market.\n")
r = q("doc", "add", str(txt), "--title", "Bus routes", env=GF)
d = doc_row(last_id())
check("a text file: --title names it", r.returncode == 0 and d["title"] == "Bus routes" and d["kind"] == "text", r.stdout + r.stderr)

html = SRC / "handbook.html"
html.write_text("<html><head><title>Mentor handbook</title><style>p{color:red}</style><script>alert(1)</script></head><body>"
                "<h1>Mentor handbook</h1><p>Visit each class <b>twice</b> a term. See <a href='https://example.org/x'>the form</a>.</p>"
                "<h2>Checklist</h2><ul><li>Lesson plan</li><li>Register</li></ul>"
                "<table><tr><th>Week</th><th>Focus</th></tr><tr><td>1</td><td>Routines</td></tr></table></body></html>")
r = q("doc", "add", str(html), env=GF)
d = doc_row(last_id())
_, body = front(DOCS / d["path"])
check("HTML: title from <title>", r.returncode == 0 and d["title"] == "Mentor handbook" and d["kind"] == "html", r.stdout + r.stderr)
check("… headings, lists, links and tables as Markdown; no script or style",
      "# Mentor handbook" in body and "## Checklist" in body and "- Lesson plan" in body and "[the form](https://example.org/x)" in body
      and "| Week | Focus |" in body and "| 1 | Routines |" in body and "alert(1)" not in body and "color:red" not in body, body)

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
docx = SRC / "indicators.docx"
with zipfile.ZipFile(docx, "w") as z:
    z.writestr("[Content_Types].xml", "<Types/>")
    z.writestr("docProps/core.xml", '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
               'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/">'
               "<dc:title>Classroom indicators v6</dc:title><dc:creator>Academics team</dc:creator>"
               "<dcterms:modified>2026-11-08T10:00:00Z</dcterms:modified></cp:coreProperties>")
    z.writestr("word/document.xml", f'<w:document xmlns:w="{W}"><w:body>'
               '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>Indicator 1</w:t></w:r></w:p>'
               '<w:p><w:r><w:t xml:space="preserve">The teacher checks </w:t></w:r><w:r><w:t>understanding.</w:t></w:r></w:p>'
               '<w:p><w:pPr><w:numPr><w:ilvl w:val="0"/><w:numId w:val="1"/></w:numPr></w:pPr><w:r><w:t>Asks a question</w:t></w:r></w:p>'
               '<w:tbl><w:tr><w:tc><w:p><w:r><w:t>Score</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>Meaning</w:t></w:r></w:p></w:tc></w:tr>'
               '<w:tr><w:tc><w:p><w:r><w:t>3</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>Strong</w:t></w:r></w:p></w:tc></w:tr></w:tbl>'
               "</w:body></w:document>")
r = q("doc", "add", str(docx), "--about", "Hillside", env=GF)
d = doc_row(last_id())
_, body = front(DOCS / d["path"])
check("Word: title and owner from its properties", r.returncode == 0 and d["title"] == "Classroom indicators v6" and d["owner"] == "Academics team"
      and d["kind"] == "docx", (r.stdout + r.stderr, d))
check("… headings, runs, list items and tables", "# Indicator 1" in body and "The teacher checks understanding." in body
      and "- Asks a question" in body and "| Score | Meaning |" in body and "| 3 | Strong |" in body, body)
check("… the original kept in docs/files/", d["file"] and (DOCS / d["file"]).is_file() and d["file"].startswith("files/"), d["file"])

csvf = SRC / "rubric.csv"
csvf.write_text("Indicator,Weight\nQuestioning,3\n\"Feedback, written\",2\n")
r = q("doc", "add", str(csvf), env=GF)
d = doc_row(last_id())
_, body = front(DOCS / d["path"])
check("CSV: a Markdown table", r.returncode == 0 and "| Indicator | Weight |" in body and "| Feedback, written | 2 |" in body, body)

r = q("doc", "add", str(SRC / "nothing-here.pdf"), env=GF)
check("a file that isn't there is refused", r.returncode != 0 and "no file" in (r.stdout + r.stderr), r.stdout + r.stderr)
(SRC / "x.xyz").write_bytes(b"\x00\x01binary")
r = q("doc", "add", str(SRC / "x.xyz"), env=GF)
check("a kind it can't read is refused, saying what it reads", r.returncode != 0 and ".pdf" in (r.stdout + r.stderr), r.stdout + r.stderr)


def make_pdf(pages):
    """A small PDF, one page per list of lines (an empty list draws no text: a scan)."""
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", None]
    kids = []
    for lines in pages:
        ops = "BT /F1 11 Tf 14 TL 72 740 Td " + " ".join(f"({ln}) Tj T*" for ln in lines) + " ET" if lines else "0 0 0 rg 72 72 400 600 re f"
        objs.append(f"<< /Length {len(ops)} >>\nstream\n{ops}\nendstream")
        objs.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {len(objs)} 0 R /Resources << /Font << /F1 FONT 0 R >> >> >>")
        kids.append(len(objs))
    objs.append("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    font = len(objs)
    objs[1] = f"<< /Type /Pages /Kids [{' '.join(f'{k} 0 R' for k in kids)}] /Count {len(kids)} >>"
    out, offs = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offs.append(len(out))
        out += f"{i} 0 obj\n{o.replace('FONT', str(font))}\nendobj\n".encode()
    x = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode() + b"".join(f"{o:010d} 00000 n \n".encode() for o in offs)
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{x}\n%%EOF\n".encode()
    return out


LINES = [f"Line {i}: the mentor observes the lesson and writes two strengths and one next step." for i in range(6)]
pdf = SRC / "observation-guide.pdf"
pdf.write_bytes(make_pdf([["Observation guide"] + LINES, LINES]))
scan = SRC / "scanned-letter.pdf"
scan.write_bytes(make_pdf([[], [], []]))
if shutil.which("pdftotext"):
    r = q("doc", "add", str(pdf), "--about", "Hillside", "--task", "5", env=GF)
    d = doc_row(last_id())
    _, body = front(DOCS / d["path"])
    check("PDF (pdftotext): saved with its pages counted", r.returncode == 0 and d["status"] == "saved" and d["kind"] == "pdf" and d["pages"] == 2
          and "two strengths and one next step" in body, (r.stdout + r.stderr, d))
    check("… the PDF kept in docs/files/", d["file"] and (DOCS / d["file"]).read_bytes()[:5] == b"%PDF-", d["file"])
    r = q("doc", "add", str(scan), "--title", "Letter from the directorate", env=GF)
    d = doc_row(last_id())
    item = con.execute("SELECT * FROM messages WHERE audience='back' AND kind='doc' AND ref=?", (f"doc:{d['id']}",)).fetchone()
    check("a scanned PDF (next to no words a page) waits for the back office", r.returncode == 0 and d["status"] == "waiting" and d["why"] == "scan"
          and "waiting" in r.stdout, (r.stdout + r.stderr, d))
    check("… which is told to render the pages with pdftoppm, read them and q doc fill",
          item is not None and "pdftoppm" in item["text"] and f"q doc fill {d['id']}" in item["text"] and str(DOCS / d["file"]) in item["text"],
          item and item["text"])
    SCAN = d["id"]
else:
    print("(no pdftotext here: the PDF checks are skipped)")
    r = q("doc", "add", str(pdf), env=GF)
    d = doc_row(last_id())
    check("PDF without pdftotext: waits for the back office to read it", r.returncode == 0 and d["status"] == "waiting", (r.stdout + r.stderr, d))
    SCAN = None

# ── links ─────────────────────────────────────────────────────────────────────────────────────
PAGES = {
    "/notes.md": (200, "text/markdown; charset=utf-8", "# Field notes\n\nThe pilot schools start in week two.\n"),
    "/page.html": (200, "text/html; charset=utf-8", "<html><head><title>Public page</title></head><body><h1>Public page</h1><p>Open to all.</p></body></html>"),
    "/document/d/PUBDOC/export?format=md": (200, "text/markdown", "# Calendar 2027\n\nTerm one starts on 2 August.\n"),
    "/document/d/PRIVDOC/export?format=md": (302, "/ServiceLogin?continue=x", ""),
    "/ServiceLogin?continue=x": (200, "text/html", "<html>Sign in</html>"),
    "/spreadsheets/d/SHEET1/htmlview": (200, "text/html", '<ul><li id="sheet-button-0"><a href="#">Schools</a></li>'
                                        '<li id="sheet-button-777"><a href="#">Mentors</a></li></ul>'),
    "/spreadsheets/d/SHEET1/export?format=csv&gid=0": (200, "text/csv", "School,Sections\nNorth Primary,4\n"),
    "/spreadsheets/d/SHEET1/export?format=csv&gid=777": (200, "text/csv", "Mentor,Schools\nAmir,3\n"),
    "/locked": (403, "text/html", "no"),
    "/signin-page": (200, "text/html", "<html><head><title>Sign in</title></head><body><form><input type=password></form></body></html>"),
    "/document/d/TXTONLY/export?format=md": (400, "text/html", "<html>unsupported</html>"),
    "/document/d/TXTONLY/export?format=txt": (200, "text/plain; charset=utf-8", "Plain export of a doc\n\nIt has words in it.\n"),
}


class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        code, ctype, text = PAGES.get(self.path, (404, "text/plain", "not found"))
        self.send_response(code)
        if code == 302:
            self.send_header("Location", ctype)
        else:
            self.send_header("Content-Type", ctype)
        self.end_headers()
        self.wfile.write(text.encode())

    def log_message(self, *a):
        pass


srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
BASE = f"http://127.0.0.1:{srv.server_address[1]}"
NET = {**GF, "OPQ_DOCS_GOOGLE": BASE, "OPQ_DOCS_DRIVE": BASE}

r = q("doc", "add", f"{BASE}/notes.md", env=NET)
d = doc_row(last_id())
check("a public link: downloaded and saved", r.returncode == 0 and d["status"] == "saved" and d["title"] == "Field notes" and d["kind"] == "web"
      and d["source"] == f"{BASE}/notes.md", (r.stdout + r.stderr, d))
r = q("doc", "add", f"{BASE}/page.html", env=NET)
d = doc_row(last_id())
check("… an HTML page through the HTML reader", r.returncode == 0 and d["title"] == "Public page", (r.stdout + r.stderr, d))
r = q("doc", "add", "https://docs.google.com/document/d/PUBDOC/edit?usp=sharing", "--about", "Hillside", env=NET)
d = doc_row(last_id())
check("a public Google Doc: its Markdown export", r.returncode == 0 and d["status"] == "saved" and d["kind"] == "google-doc"
      and d["title"] == "Calendar 2027" and d["source"].startswith("https://docs.google.com/document/d/PUBDOC"), (r.stdout + r.stderr, d))
r = q("doc", "add", "https://docs.google.com/spreadsheets/d/SHEET1/edit#gid=0", env=NET)
d = doc_row(last_id())
_, body = front(DOCS / d["path"]) if d["path"] else ({}, "")
check("a public Sheet: CSV per tab, one table each", r.returncode == 0 and d["kind"] == "google-sheet" and "## Schools" in body and "## Mentors" in body
      and "| North Primary | 4 |" in body and "| Amir | 3 |" in body, (r.stdout + r.stderr, body))
r = q("doc", "add", "https://docs.google.com/document/d/PUBDOC/edit", env=NET)
check("the same link twice: the doc it already is", r.returncode == 0 and "already" in r.stdout and con.execute(
    "SELECT count(*) FROM docs WHERE source LIKE '%PUBDOC%'").fetchone()[0] == 1, r.stdout + r.stderr)

r = q("doc", "add", "https://docs.google.com/document/d/PRIVDOC/edit", "--about", "Nadia", "--by", "Nadia Qureshi", "--task", "5", env=NET)
d = doc_row(last_id())
PRIV = d["id"]
item = con.execute("SELECT * FROM messages WHERE audience='back' AND kind='doc' AND ref=?", (f"doc:{PRIV}",)).fetchone()
check("a private Google Doc waits", r.returncode == 0 and d["status"] == "waiting" and d["why"] == "private" and "waiting" in r.stdout
      and f"item ({item['id']})" in r.stdout, (r.stdout + r.stderr, d))
check("… the back office is told: the Drive tool, q doc fill, else q doc fail and q front",
      item is not None and "Drive" in item["text"] and f"q doc fill {PRIV} --file" in item["text"] and f"q doc fail {PRIV}" in item["text"]
      and "q front" in item["text"], item and item["text"])
check("… linked to its page and task while it waits", con.execute("SELECT count(*) FROM doc_links WHERE doc_id=?", (PRIV,)).fetchone()[0] == 2)
check("… but no fact until it's saved", con.execute("SELECT count(*) FROM kb_facts WHERE source_kind='doc' AND source_ref=?", (str(PRIV),)).fetchone()[0] == 0)
r = q("doc", "add", "https://acme-team.slack.com/files/U0FAKE1/F0FAKE2/term-calendar.pdf", "--by", "Bilal", env=NET)
d = doc_row(last_id())
SLACK = d["id"]
item = con.execute("SELECT * FROM messages WHERE audience='back' AND kind='doc' AND ref=?", (f"doc:{SLACK}",)).fetchone()
check("a Slack file waits for the back office's Slack tool", d["status"] == "waiting" and d["kind"] == "slack-file" and item and "Slack" in item["text"],
      (d, item and item["text"]))
r = q("doc", "add", "https://claude.ai/artifact/abcDEF123", env=NET)
d = doc_row(last_id())
item = con.execute("SELECT * FROM messages WHERE audience='back' AND kind='doc' AND ref=?", (f"doc:{d['id']}",)).fetchone()
check("a claude.ai page waits for the Artifact reader", d["status"] == "waiting" and d["kind"] == "artifact" and item and "Artifact" in item["text"],
      (d, item and item["text"]))
ART = d["id"]
r = q("doc", "add", f"{BASE}/locked", env=NET)
d = doc_row(last_id())
check("a link that says no (403) waits for the back office too", d["status"] == "waiting" and d["why"] == "private", d)
r = q("doc", "add", f"{BASE}/signin-page", env=NET)
d = doc_row(last_id())
check("a sign-in page isn't saved as the doc: it waits for the back office", d["status"] == "waiting" and d["why"] == "private", (r.stdout + r.stderr, d))
r = q("doc", "add", "https://docs.google.com/document/d/TXTONLY/edit", env=NET)
d = doc_row(last_id())
check("a Google Doc without the Markdown export: its plain text", r.returncode == 0 and d["status"] == "saved" and d["title"] == "Plain export of a doc",
      (r.stdout + r.stderr, d))
for link in ("https://drive.google.com/drive/folders/1AbCdEfGhIjK", "https://docs.google.com/forms/d/e/1FAIpQ/viewform"):
    r = q("doc", "add", link, env=NET)
    d = doc_row(last_id())
    check(f"a Google link with nothing to export ({link.split('/')[3]}) waits for the back office", r.returncode == 0 and d["status"] == "waiting", (r.stdout + r.stderr, d))
r = q("doc", "add", f"{BASE}/gone", env=NET)
check("a link that isn't there (404) fails, saying so", r.returncode != 0 or "404" in r.stdout + r.stderr, r.stdout + r.stderr)

# --text-file: a session that already has the text
tf = T / "already-read.md"
tf.write_text("# Release checklist\n\n1. Tests green\n2. Changelog\n")
r = q("doc", "add", "https://claude.ai/artifact/zzzRELEASE", "--text-file", str(tf), env=GF)
d = doc_row(last_id())
check("--text-file: saved with no fetch, the link as its source", r.returncode == 0 and d["status"] == "saved" and d["kind"] == "artifact"
      and d["title"] == "Release checklist" and not con.execute("SELECT 1 FROM messages WHERE ref=?", (f"doc:{d['id']}",)).fetchone(), (r.stdout, d))

# ── the back office: fill and fail ────────────────────────────────────────────────────────────
filled = T / "backoffice" / "doc.md"
filled.parent.mkdir()
filled.write_text("# Term calendar 2027\n\n## Dates\n\nThe registration window opens 20 July and closes 31 July.\n")
r = q("doc", "add", "https://x.example/new", env=BACK)
check("the back office doesn't add docs", r.returncode != 0, r.stdout)
r = q("doc", "fill", str(PRIV), "--file", str(filled), "--owner", "the academics team", "--edited", "2026-11-10", env=BACK)
d = doc_row(PRIV)
check("q doc fill (the back office): saved", r.returncode == 0 and d["status"] == "saved" and d["title"] == "Term calendar 2027"
      and d["owner"] == "the academics team" and d["saved_by"] == "backoffice", (r.stdout + r.stderr, d))
hd, body = front(DOCS / d["path"])
check("… the header has the owner, the edit date and who saved it", hd.get("owner") == '"the academics team"' and hd.get("edited_on") == "2026-11-10"
      and "back office" in hd.get("saved_by", ""), hd)
item = con.execute("SELECT * FROM messages WHERE audience='back' AND kind='doc' AND ref=?", (f"doc:{PRIV}",)).fetchone()
check("… its back-office item closes by itself", item["delivered_at"] is not None, dict(item))
check("… and its page gets the fact now", con.execute("SELECT count(*) FROM kb_facts f JOIN kb_pages p ON p.id=f.page_id WHERE f.source_kind='doc' "
                                                    "AND f.source_ref=? AND p.name='Nadia Qureshi'", (str(PRIV),)).fetchone()[0] == 1)
r = q("doc", "fail", str(SLACK), "the Slack tool returned no file content", env=BACK)
d = doc_row(SLACK)
item = con.execute("SELECT * FROM messages WHERE audience='back' AND kind='doc' AND ref=?", (f"doc:{SLACK}",)).fetchone()
check("q doc fail: failed, with why; its item closes", r.returncode == 0 and d["status"] == "failed" and "no file content" in d["why"]
      and item["delivered_at"] is not None, (r.stdout + r.stderr, d))
check("… and it says what to tell the operator", "q front" in r.stdout and "drop it in the chat" in r.stdout, r.stdout)
check("the tick sees a doc item as done once the doc isn't waiting", opq.back_done(con, item) is not None)

# ── secrets are masked ────────────────────────────────────────────────────────────────────────
sec = SRC / "setup-notes.md"
sec.write_text("# Setup notes\n\nThe key is sk-abcdefghijklmnopqrstuvwxyz0123456789 for now.\npassword: hunter2hunter2\nEmail the lead at lead@example.org.\n")
r = q("doc", "add", str(sec), env=GF)
d = doc_row(last_id())
_, body = front(DOCS / d["path"])
check("a secret in the text is masked, and the session is told", r.returncode == 0 and "sk-abcdefghij" not in body and "hunter2hunter2" not in body
      and "masked" in r.stdout, (r.stdout, body))
check("… the rest stays as written (contacts too: a local copy of what was shared)", "lead@example.org" in body and "Setup notes" in body, body)

# ── INDEX.md ──────────────────────────────────────────────────────────────────────────────────
idx = (DOCS / "INDEX.md").read_text()
check("INDEX.md: one row per saved doc, linked to its file", "[Term notes for Hillside](term-notes-for-hillside.md)" in idx
      and "[Classroom indicators v6](" in idx, idx[:1500])
check("… the waiting and failed ones listed apart", "Waiting" in idx and "claude.ai" in idx and "Failed" in idx and "no file content" in idx, idx[-800:])
check("… and says the queue is the truth", "q doc" in idx and "queue" in idx, idx[:300])

# ── ls, show, search ──────────────────────────────────────────────────────────────────────────
r = q("doc", "ls", env=GF)
check("q doc ls: every doc, newest first, with kind, about and words", r.returncode == 0 and "Term calendar 2027" in r.stdout
      and "Hillside rollout" in r.stdout and r.stdout.index("Term calendar 2027") < r.stdout.index("Term notes for Hillside"), r.stdout)
r = q("doc", "ls", "--pending", env=GF)
check("q doc ls --pending: only what waits", r.returncode == 0 and "claude.ai" in r.stdout and "Term notes" not in r.stdout, r.stdout)
r = q("doc", "ls", "--about", "Nadia", env=GF)
check("q doc ls --about <page>", r.returncode == 0 and "Term calendar 2027" in r.stdout and "Bus routes" not in r.stdout, r.stdout)
r = q("doc", "show", str(PRIV), env=GF)
check("q doc show: header, outline and path, not the whole text", r.returncode == 0 and "Term calendar 2027" in r.stdout and "Dates" in r.stdout
      and str(DOCS) in r.stdout and "registration window opens" not in r.stdout, r.stdout)
r = q("doc", "show", str(PRIV), "--full", env=GF)
check("q doc show --full: the whole text", r.returncode == 0 and "registration window opens 20 July" in r.stdout, r.stdout)
r = q("doc", "search", "registration", "window", env=GF)
check("q doc search: the doc, a snippet with its section, file:line", r.returncode == 0 and "Term calendar 2027" in r.stdout
      and "registration window opens" in r.stdout and "Dates" in r.stdout and ".md:" in r.stdout, r.stdout)
r = q("doc", "search", "zebra", "crossing", env=GF)
check("q doc search: nothing", r.returncode != 0 and "nothing" in (r.stdout + r.stderr), r.stdout + r.stderr)
r = q("doc", "search", "Bilal", env=GF)
check("… a waiting or failed doc is found by who shared it", r.returncode == 0 and "term-calendar" in r.stdout.lower(), r.stdout)
r = q("kb", "search", "registration", "window", env=GF)
check("q kb search gains a docs: section", r.returncode == 0 and "docs:" in r.stdout and "Term calendar 2027" in r.stdout, r.stdout + r.stderr)
hits = opq_docs.search(con, "strengths next step") if SCAN else opq_docs.search(con, "routines")
check("opq_docs.search returns a doc with a snippet", hits and hits[0]["snippet"], hits)

# ── links ─────────────────────────────────────────────────────────────────────────────────────
r = q("doc", "link", "2", "Nadia", env=W5)
check("q doc link <n> <page>", r.returncode == 0 and con.execute("SELECT count(*) FROM kb_facts WHERE source_kind='doc' AND source_ref='2'").fetchone()[0] == 1,
      r.stdout + r.stderr)
r = q("doc", "link", "2", "#6", env=W5)
check("q doc link <n> #<task>", r.returncode == 0 and con.execute("SELECT 1 FROM doc_links WHERE doc_id=2 AND task_id=6").fetchone() is not None, r.stdout + r.stderr)
r = q("doc", "link", "2", "Nobody Here", env=W5)
check("… a page that isn't there is refused, with how to make it", r.returncode != 0 and "q kb add" in (r.stdout + r.stderr), r.stdout + r.stderr)
hd, _ = front(DOCS / doc_row(2)["path"])
check("… the header follows the links", "Nadia Qureshi" in hd.get("about", "") and "6" in hd.get("tasks", ""), hd)

# ── the brief and the snapshot ────────────────────────────────────────────────────────────────
t5 = con.execute("SELECT * FROM tasks WHERE id=5").fetchone()
b = opq_kb.brief_block(con, t5)
lines = b.splitlines()
di = next((i for i, x in enumerate(lines) if x.startswith("DOCS ON FILE")), None)
check("a brief for a task naming the page: DOCS ON FILE", di is not None, b)
doc_lines = [x for x in lines[di + 1:] if x.startswith("  - ")] if di is not None else []
check("… at most 5 lines with its heading, inside the 25", di is not None and 1 <= len(doc_lines) <= 4 and len(lines) <= opq_kb.BRIEF_LINES, lines)
check("… titles and paths, never the text", all(str(DOCS) in x for x in doc_lines) and "Classes begin on Monday" not in b
      and "registration window opens" not in b, doc_lines)
for i in range(8):  # more docs than fit: still 5 lines, and it says there are more
    f = SRC / f"extra-{i}.md"
    f.write_text(f"# Extra note {i}\n\nSomething about Hillside number {i}.\n")
    q("doc", "add", str(f), "--about", "Hillside", env=GF)
b = opq_kb.brief_block(con, t5)
lines = b.splitlines()
di = next(i for i, x in enumerate(lines) if x.startswith("DOCS ON FILE"))
doc_lines = [x for x in lines[di + 1:] if x.startswith("  - ")]
check("… with many docs, still 4 under the heading and a pointer to the rest", len(doc_lines) == 4 and "more" in lines[di] and len(lines) <= opq_kb.BRIEF_LINES,
      lines)
task(7, "Something about nothing in particular")
check("a task naming no page and holding no doc: no block", opq_kb.brief_block(con, con.execute("SELECT * FROM tasks WHERE id=7").fetchone()) == "")
q("doc", "link", "3", "#7", env=GF)
b7 = opq_kb.brief_block(con, con.execute("SELECT * FROM tasks WHERE id=7").fetchone())
check("a doc linked to the task itself shows even without a page", "DOCS ON FILE" in b7 and "Bus routes" not in b7 and "Mentor handbook" in b7, b7)
snap = "\n".join(opq_kb.snapshot_lines(con))
check("the snapshot has one DOCS line: the count and the newest", "DOCS:" in snap and "saved" in snap and "Extra note 7" in snap, snap[-600:])
check("… one line only", sum(1 for x in snap.splitlines() if x.startswith("DOCS")) == 1, snap)

# ── the dashboard's reads ─────────────────────────────────────────────────────────────────────
lv = opq_kb.lists(con)
check("/api/kb gains docs and counts.doc", lv["counts"].get("doc", 0) >= 15 and any(x["title"] == "Term calendar 2027" for x in lv["docs"]), lv["counts"])
x = next(x for x in lv["docs"] if x["title"] == "Term calendar 2027")
check("… each with its kind, who shared it, what it's about, never its text", x["kind_label"] == "Google Doc" and x["shared_by"] == "Nadia Qureshi"
      and any(a["name"] == "Nadia Qureshi" for a in x["about"]) and "text" not in x, x)
v = opq_docs.view(con, PRIV)
check("opq_docs.view: the text without the header, the outline", v and "registration window" in v["text"] and not v["text"].startswith("---")
      and any("Dates" in o for o in v["outline"]), v and {k: v[k] for k in v if k != "text"})
check("… by slug too", opq_docs.view(con, doc_row(PRIV)["slug"])["id"] == PRIV)

# ── refresh ───────────────────────────────────────────────────────────────────────────────────
md.write_text("# Term notes for Hillside\n\nClasses begin on Tuesday 4 August.\n")
r = q("doc", "refresh", "1", env=GF)
d = doc_row(1)
_, body = front(DOCS / d["path"])
check("q doc refresh: the new text, the last copy kept as .prev.md", r.returncode == 0 and "Tuesday 4 August" in body
      and (DOCS / "term-notes-for-hillside.prev.md").is_file() and "Monday 3 August" in (DOCS / "term-notes-for-hillside.prev.md").read_text(),
      r.stdout + r.stderr)
r = q("doc", "refresh", "1", env=GF)
check("… unchanged says so", r.returncode == 0 and "unchanged" in r.stdout, r.stdout)
r = q("doc", "refresh", str(PRIV), env=NET)
d = doc_row(PRIV)
check("refreshing a private one asks the back office again (the saved copy stays)", r.returncode == 0 and d["status"] == "saved"
      and con.execute("SELECT 1 FROM messages WHERE audience='back' AND kind='doc' AND ref=? AND delivered_at IS NULL", (f"doc:{PRIV}",)).fetchone(),
      (r.stdout + r.stderr, d))

# ── rm: Varys and the operator only ───────────────────────────────────────────────────────
r = q("doc", "rm", "3", env=W5)
check("a worker can't remove a doc", r.returncode != 0 and doc_row(3)["status"] == "saved", r.stdout + r.stderr)
r = q("doc", "rm", "3", env=BACK)
check("… nor the back office", r.returncode != 0, r.stdout)
p3 = doc_row(3)["path"]
r = q("doc", "rm", "3", env=GF)
check("Varys removes one: its files go to docs/.removed/", r.returncode == 0 and not (DOCS / p3).exists() and (DOCS / ".removed" / p3).is_file(),
      r.stdout + r.stderr)
check("… gone from ls, search, INDEX.md and the brief", "Mentor handbook" not in q("doc", "ls", env=GF).stdout and not opq_docs.search(con, "routines")
      and "Mentor handbook" not in (DOCS / "INDEX.md").read_text()
      and "Mentor handbook" not in opq_kb.brief_block(con, con.execute("SELECT * FROM tasks WHERE id=7").fetchone()))
check("… and its facts are hidden", not con.execute("SELECT 1 FROM kb_facts WHERE source_kind='doc' AND source_ref='3' AND forgotten=0").fetchone())

# ── import: hand-made files ───────────────────────────────────────────────────────────────────
hand = T / "hand"
hand.mkdir()
(hand / "INDEX.md").write_text("# Documents index\n\n- 2026-11-11 · a hand-made line\n")
(hand / "guidelines-2027.md").write_text(
    "# Guidelines for the new session 2027\n\n| Field | Value |\n|---|---|\n"
    "| Title | GUIDELINES FOR THE NEW SESSION 2027 (letter 12/2027 + Annexures A to C) |\n"
    "| Issuer / owner | The schools directorate, Academics Wing. Signed by the director. |\n"
    "| Letter date | 30 April 2027. Addressed to all heads. |\n"
    "| Source (as shared with the operator) | Slack file F0FAKEFILE1, posted by Zara Malik in her DM with the operator (D0FAKEDM12), "
    "11 Nov 2026: https://acme-team.slack.com/archives/D0FAKEDM12/p1794382782782679 |\n"
    f"| Shared by | Zara Malik (zara.malik@example.org, {FAKE_UID}) with the operator, 11 Nov 2026 |\n"
    "| Fetched | 11 Nov 2026 (transcribed from page images) |\n\n"
    "**Summary:** standing instructions for heads; names the ORBIT observation tool.\n\n---\n\n<!-- p.1 -->\n\nWrite to zara.malik@example.org with questions.\n")
r = q("doc", "import", str(hand), env=GF)
imp = con.execute("SELECT * FROM docs WHERE title LIKE 'Guidelines for the new session%'").fetchone()
check("q doc import <dir>: a hand-made file becomes a doc (INDEX.md skipped)", r.returncode == 0 and imp is not None
      and con.execute("SELECT count(*) FROM docs WHERE title LIKE '%hand-made%'").fetchone()[0] == 0, r.stdout + r.stderr)
hd, body = front(DOCS / imp["path"])
check("… the table header becomes the YAML header", hd.get("owner", "").startswith('"The schools directorate') and "Zara Malik" in hd.get("shared_by", "")
      and hd.get("source", "").strip('"').startswith("https://acme-team.slack.com/archives/D0FAKEDM12/") and hd.get("shared_on") == "2026-11-11", hd)
head_txt = "\n".join(f"{k}: {v}" for k, v in hd.items())
check("… no email or Slack user id in the header; the permalink kept", "@example.org" not in head_txt and FAKE_UID not in head_txt
      and "F0FAKEFILE1" not in head_txt and "p1794382782782679" in head_txt, head_txt)
check("… the body stays as written", "Write to zara.malik@example.org with questions." in body and "ORBIT observation tool" in body
      and "| Field | Value |" not in body, body[:500])
r2 = q("doc", "import", str(hand), env=GF)
check("… importing again adds nothing", r2.returncode == 0 and con.execute("SELECT count(*) FROM docs WHERE title LIKE 'Guidelines for the new session%'").fetchone()[0] == 1,
      r2.stdout + r2.stderr)
r = q("doc", "search", "ORBIT", env=GF)
check("… and q doc search finds it", r.returncode == 0 and "Guidelines for the new session 2027" in r.stdout, r.stdout + r.stderr)
# a file already in docs/ (the seed): rewritten in place with a header, the hand-made original kept
(DOCS / "INDEX.md").write_text("# Documents index\n\n- 2026-11-11 · a hand-made line\n")  # as the seeded folder had it
seed = DOCS / "seeded-by-hand.md"
seed.write_text("# Seeded by hand\n\n| Field | Value |\n|---|---|\n| Shared by | Omar Farooq, 11 Nov 2026 |\n\nBody of the seeded doc.\n")
r = q("doc", "import", str(DOCS), env=GF)
sd = con.execute("SELECT * FROM docs WHERE title='Seeded by hand'").fetchone()
check("importing docs/ itself: the seed keeps its file name, gets a header, the original kept", r.returncode == 0 and sd is not None
      and sd["path"] == "seeded-by-hand.md" and seed.read_text().startswith("---\n") and (DOCS / "seeded-by-hand.prev.md").is_file(),
      r.stdout + r.stderr)
check("… a hand-made INDEX.md is kept once before it's rewritten", (DOCS / ".removed" / "INDEX.hand-made.md").is_file()
      and "a hand-made line" in (DOCS / ".removed" / "INDEX.hand-made.md").read_text())
check("… the docs already on file aren't imported twice", con.execute("SELECT count(*) FROM docs WHERE title='Term notes for Hillside'").fetchone()[0] == 1)

# ── the back office's list: doc is one of its commands; help text ─────────────────────────────
r = q("doc", "ls", env=BACK)
check("the back office may read the library", r.returncode == 0, r.stdout + r.stderr)
r = q("--help")
check("q's help lists q doc", "q doc add" in r.stdout and "q doc fill" in r.stdout, r.stdout[-400:])

srv.shutdown()
print(f"test_docs: {'ok' if not fails else f'{fails} failed'}")
sys.exit(1 if fails else 0)
