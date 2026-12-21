"""opq_docs — the document library (#91): shared documents saved on this PC as Markdown, so Varys, every planner and
worker, and the dashboard can read them later without the chat or the Slack thread they came in.

One doc = a row in queue.db (docs; doc_links: the knowledge-base pages and the tasks it is
about; docs_fts: a full-text index when SQLite has FTS5) and one file, DATA_DIR/docs/<slug>.md, a short YAML header
(title, kind, source, owner, shared by, dates, what it's about) above the text. An original PDF or Word file is kept in
docs/files/. docs/INDEX.md is rewritten from the table after every change: the queue is the truth, the folder a copy
to read or grep.

How a doc gets its text depends on what its source needs:
  a file on this PC          Markdown, text, HTML, Word (.docx), PDF (pdftotext), CSV: converted on the spot
  a link anyone can open     downloaded: a Google Doc as its Markdown export, a Sheet as CSV per tab, a web page
  a link that needs the      a private Doc or Drive file, a Slack file, a claude.ai page: the doc waits, and the back
  operator's account         office (on the operator's main account, with Drive, Slack and the Artifact reader) reads
                             it and runs `q doc fill N --file f`, or `q doc fail N "<why>"`
  a scanned PDF              no text layer (and no OCR here): the back office renders the pages and reads them
  --text-file                a session that already has the text saves it with no second fetch

Privacy: a doc is a local copy of something shared with the operator, kept as written; only secrets are masked (the
session is told). Docs stay out of the package, the lock screen and /api/state; a brief carries titles and paths,
never the text. Saving is on the operator's word or a session's explicit `q doc add`: nothing is scraped.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import re
import shutil
import sqlite3
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from pathlib import Path

import opq
import opq_kb as kb

SCAN_WORDS = 20                 # fewer words a page than this from pdftotext: a scan
MAX_FETCH = 40 * 1024 * 1024    # what one download may be
MAX_TEXT = 8 * 1024 * 1024      # what one doc's Markdown may be
BRIEF_DOCS = 4                  # docs a brief lists (with its heading: 5 lines)
FETCH_TIMEOUT = 30
PRIVATE_KINDS = ("slack-file", "artifact")  # never downloadable without the operator's account
KINDS = {  # kind: (what people call it, the dashboard's filter)
    "google-doc": ("Google Doc", "google"), "google-sheet": ("Google Sheet", "google"), "google-slides": ("Google Slides", "google"),
    "drive-file": ("Drive file", "google"), "slack-file": ("Slack file", "slack"), "artifact": ("claude.ai page", "page"),
    "web": ("Web page", "web"), "pdf": ("PDF", "pdf"), "docx": ("Word", "file"), "md": ("Markdown", "file"), "text": ("Text", "file"),
    "html": ("HTML", "file"), "csv": ("CSV", "file"),
}
EXT = {".md": "md", ".markdown": "md", ".txt": "text", ".text": "text", ".html": "html", ".htm": "html", ".docx": "docx",
       ".pdf": "pdf", ".csv": "csv", ".tsv": "csv"}
KEEP_ORIGINAL = ("pdf", "docx")
TOOL = {"google-doc": "Google Drive connector (Drive)", "google-sheet": "Google Drive connector (Drive)",
        "google-slides": "Google Drive connector (Drive)", "drive-file": "Google Drive connector (Drive)",
        "slack-file": "Slack connector (Slack: the file, or the message it came in)", "artifact": "Artifact tool (action read)",
        "web": "tool that can open it (a connector, or a browser)"}
ROLE_LABEL = {"backoffice": "the back office"}


class DocError(ValueError):
    """Something q doc can't do, in words."""


# ── where things are ──────────────────────────────────────────────────────────────────────────

def ddir() -> Path:
    return opq.DATA_DIR / "docs"


def label(kind: str | None) -> str:
    return KINDS.get(kind or "", (kind or "doc", "file"))[0]


def group(kind: str | None) -> str:
    return KINDS.get(kind or "", ("", "file"))[1]


def who_label(actor: str | None) -> str:
    return ROLE_LABEL.get(actor or "", kb.actor_label(actor))


def _fts(con) -> bool:
    """The full-text index (FTS5), made the first time; False where this SQLite has no FTS5 (search reads the files)."""
    try:
        con.execute("CREATE VIRTUAL TABLE IF NOT EXISTS docs_fts USING fts5(title, body, meta, tokenize='unicode61 remove_diacritics 2')")
        return True
    except sqlite3.OperationalError:
        return False


def _row(con, key) -> dict:
    s = str(key).strip().lstrip("#")
    r = con.execute("SELECT * FROM docs WHERE id=?", (int(s),)).fetchone() if s.isdigit() else \
        con.execute("SELECT * FROM docs WHERE slug=?", (s,)).fetchone()
    if not r:
        raise DocError(f"no doc {key} (q doc ls lists them)")
    d = dict(r)
    d["fields"] = json.loads(d.get("fields") or "{}")
    return d


def _abs(rel: str | None) -> str | None:
    return str(ddir() / rel) if rel else None


# ── text: words, titles, secrets ──────────────────────────────────────────────────────────────

_WORD = re.compile(r"\w+")
_HEAD = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")


def words(text: str) -> int:
    return len(_WORD.findall(text or ""))


def outline(text: str, n: int = 40) -> list[str]:
    out, fence = [], False
    for line in (text or "").splitlines():
        if line.strip().startswith("```"):
            fence = not fence
            continue
        m = None if fence else _HEAD.match(line)
        if m:
            out.append("  " * (len(m.group(1)) - 1) + re.sub(r"[*_`]", "", m.group(2)).strip())
    return out[:n]


def first_heading(text: str) -> str | None:
    for line in (text or "").splitlines()[:60]:
        m = re.match(r"^#\s+(.+?)\s*#*\s*$", line)
        if m:
            return re.sub(r"[*_`]", "", m.group(1)).strip()[:200] or None
    return None


def _first_line(text: str) -> str | None:
    for line in (text or "").splitlines()[:40]:
        s = re.sub(r"^[#>*\-\s]+", "", line).strip()
        if s and not s.startswith("<!--"):
            return s[:120]
    return None


_PK = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)")


def mask_secrets(text: str) -> tuple[str, list[str]]:
    """The text with what kb.credential_in calls a secret masked (•••), and what kinds were found. A long id inside a
    link or a path is the link's, not a secret, and stays. Everything else stays as written."""
    found: list[str] = []
    text = text or ""
    if _PK.search(text):
        found.append("a private key")
        text = _PK.sub("••• (a private key, masked)", text)

    def one(m, what):
        found.append(what)
        s = m.group()
        if what == "a bearer header":
            return "Bearer •••"
        if what in ("a password or key", "a secret in a link"):
            i = min([j for j in (s.find("="), s.find(":")) if j >= 0] or [len(s)])
            return s[: i + 1] + ("" if what == "a secret in a link" else " ") + "•••"
        return "•••"

    for what, rx in kb._CRED:
        if what == "a private key":
            continue
        text = rx.sub(lambda m, w=what: one(m, w), text)
    keep = [(m.start(), m.end()) for rx in (kb._URL, kb._PATH) for m in rx.finditer(text)]
    inside = (lambda a, b: any(s <= a and b <= e for s, e in keep))
    cuts = [(m.start(), m.end(), "a long hex string") for m in kb._HEX.finditer(text) if not inside(m.start(), m.end())]
    cuts += [(m.start(), m.end(), "a long base64 string") for m in kb._B64.finditer(text)
             if kb._b64_like(m.group()) and not inside(m.start(), m.end()) and not any(a <= m.start() < b for a, b, _ in cuts)]
    for a, b, what in sorted(cuts, reverse=True):
        found.append(what)
        text = text[:a] + "•••" + text[b:]
    return text, list(dict.fromkeys(found))


# ── converters: a file's bytes to Markdown ────────────────────────────────────────────────────

def _cell(s: str) -> str:
    return re.sub(r"\s+", " ", str(s or "")).strip().replace("|", "\\|")


def md_table(rows: list[list[str]]) -> str:
    rows = [r for r in rows if any(str(c).strip() for c in r)]
    if not rows:
        return ""
    w = max(len(r) for r in rows)
    rows = [list(r) + [""] * (w - len(r)) for r in rows]
    out = ["| " + " | ".join(_cell(c) for c in rows[0]) + " |", "|" + "---|" * w]
    out += ["| " + " | ".join(_cell(c) for c in r) + " |" for r in rows[1:]]
    return "\n".join(out)


def csv_to_md(text: str, tsv: bool = False) -> str:
    sample = text[:4096]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters="\t" if tsv else ",;\t")
    except csv.Error:
        dialect = csv.excel_tab if tsv else csv.excel
    return md_table(list(csv.reader(io.StringIO(text), dialect)))


class _Html(HTMLParser):
    """HTML to Markdown with the standard library: headings, paragraphs, lists, links, emphasis, tables, code; scripts,
    styles and navigation chrome left out."""
    SKIP = {"script", "style", "noscript", "template", "svg", "nav", "iframe", "object", "button", "select"}
    BLOCK = {"p", "div", "section", "article", "header", "footer", "main", "aside", "blockquote", "figure", "figcaption",
             "dl", "dt", "dd", "address", "form", "fieldset"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.lines: list[str] = []
        self.cur: list[str] = []
        self.prefix = ""
        self.skip = 0
        self.title = ""
        self.in_title = False
        self.links: list[tuple[int, str]] = []
        self.lists: list[list] = []
        self.table = None
        self.row = None
        self.cell = None
        self.pre = 0

    def flush(self, blank=True):
        text = "".join(self.cur)
        text = text if self.pre else re.sub(r"[ \t\r\f\v]*\n[ \t\r\f\v]*", "\n", re.sub(r"[ \t\r\f\v]+", " ", text)).strip()
        if text:
            for i, part in enumerate(text.split("\n")):
                self.lines.append((self.prefix if i == 0 else " " * len(self.prefix)) + part.strip())
            if blank and not self.lists:
                self.lines.append("")
        self.cur, self.prefix = [], ""

    def _sink(self):
        return self.cell if self.cell is not None else self.cur

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in self.SKIP:
            self.skip += 1
            return
        if self.skip:
            return
        if tag == "title":
            self.in_title = True
        elif re.fullmatch(r"h[1-6]", tag):
            self.flush()
            self.prefix = "#" * int(tag[1]) + " "
        elif tag in self.BLOCK:
            self.flush()
        elif tag == "br":
            self._sink().append("\n")
        elif tag == "hr":
            self.flush()
            self.lines += ["---", ""]
        elif tag in ("ul", "ol"):
            self.flush()
            self.lists.append([tag, 0])
        elif tag == "li":
            self.flush(blank=False)
            depth = max(len(self.lists), 1)
            kind = self.lists[-1] if self.lists else ["ul", 0]
            kind[1] += 1
            self.prefix = "  " * (depth - 1) + (f"{kind[1]}. " if kind[0] == "ol" else "- ")
        elif tag == "a":
            self.links.append((len(self._sink()), a.get("href") or ""))
        elif tag in ("b", "strong"):
            self._sink().append("**")
        elif tag in ("i", "em"):
            self._sink().append("*")
        elif tag == "code" and not self.pre:
            self._sink().append("`")
        elif tag == "pre":
            self.flush()
            self.lines.append("```")
            self.pre += 1
        elif tag == "img" and a.get("alt"):
            self._sink().append(f"[image: {a['alt']}]")
        elif tag == "table":
            self.flush()
            self.table = []
        elif tag == "tr" and self.table is not None:
            self.row = []
        elif tag in ("td", "th") and self.row is not None:
            self.cell = []

    def handle_endtag(self, tag):
        if tag in self.SKIP:
            self.skip = max(0, self.skip - 1)
            return
        if self.skip:
            return
        if tag == "title":
            self.in_title = False
        elif re.fullmatch(r"h[1-6]", tag) or tag in self.BLOCK:
            self.flush()
        elif tag == "li":
            self.flush(blank=False)
        elif tag in ("ul", "ol"):
            self.flush(blank=False)
            if self.lists:
                self.lists.pop()
            if not self.lists:
                self.lines.append("")
        elif tag == "a" and self.links:
            start, href = self.links.pop()
            sink = self._sink()
            text = "".join(sink[start:]).strip()
            if text and re.match(r"(https?:|mailto:)", href) and href != text:
                sink[start:] = [f"[{text}]({href})"]
        elif tag in ("b", "strong"):
            self._sink().append("**")
        elif tag in ("i", "em"):
            self._sink().append("*")
        elif tag == "code" and not self.pre:
            self._sink().append("`")
        elif tag == "pre" and self.pre:
            self.flush(blank=False)
            self.pre -= 1
            self.lines += ["```", ""]
        elif tag in ("td", "th") and self.cell is not None and self.row is not None:
            self.row.append("".join(self.cell))
            self.cell = None
        elif tag == "tr" and self.row is not None and self.table is not None:
            self.table.append(self.row)
            self.row = None
        elif tag == "table" and self.table is not None:
            t = md_table(self.table)
            self.table = None
            if t:
                self.lines += [t, ""]

    def handle_data(self, data):
        if self.skip:
            return
        if self.in_title:
            self.title += data
            return
        self._sink().append(data)


def html_to_md(html: str) -> dict:
    p = _Html()
    p.feed(html or "")
    p.close()
    p.flush()
    text = re.sub(r"\n{3,}", "\n\n", "\n".join(p.lines)).strip() + "\n"
    title = re.sub(r"\s+", " ", p.title).strip() or first_heading(text)
    return {"text": text, "title": title}


W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def _docx_text(el) -> str:
    out = []
    for n in el.iter():
        if n.tag == W + "t":
            out.append(n.text or "")
        elif n.tag == W + "tab":
            out.append("\t")
        elif n.tag in (W + "br", W + "cr"):
            out.append("\n")
    return "".join(out)


def docx_to_md(path) -> dict:
    """A Word file's body as Markdown (headings, list items, tables), its title, author and last edit from its
    properties. Standard library only (zipfile + ElementTree)."""
    try:
        with zipfile.ZipFile(path) as z:
            body = ET.fromstring(z.read("word/document.xml"))
            core = ET.fromstring(z.read("docProps/core.xml")) if "docProps/core.xml" in z.namelist() else None
    except (zipfile.BadZipFile, KeyError, ET.ParseError) as e:
        raise DocError(f"that isn't a Word file it can read ({type(e).__name__}); save it as .docx or PDF")
    lines = []

    def para(p):
        st = p.find(f"{W}pPr/{W}pStyle")
        style = (st.get(W + "val") if st is not None else "") or ""
        text = _docx_text(p).strip()
        if not text:
            return ""
        m = re.match(r"(?i)heading\s*(\d)", style)
        if m:
            return "#" * min(6, int(m.group(1))) + " " + text
        if style.lower() == "title":
            return "# " + text
        num = p.find(f"{W}pPr/{W}numPr")
        if num is not None or style.lower().startswith("list"):
            lvl = num.find(f"{W}ilvl") if num is not None else None
            depth = int(lvl.get(W + "val") or 0) if lvl is not None else 0
            return "  " * depth + "- " + text
        return text

    root = body.find(f"{W}body")
    for el in (root if root is not None else []):
        if el.tag == W + "p":
            s = para(el)
            if s:
                lines += [s, ""] if not s.lstrip().startswith("- ") else [s]
        elif el.tag == W + "tbl":
            rows = [[" ".join(_docx_text(p).strip() for p in tc.iter(W + "p")) for tc in tr.findall(f"{W}tc")] for tr in el.findall(f"{W}tr")]
            t = md_table(rows)
            if t:
                lines += ["", t, ""]
    text = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip() + "\n"
    meta = {}
    if core is not None:
        for n in core:
            tag = n.tag.split("}")[-1]
            if tag in ("title", "creator", "modified") and (n.text or "").strip():
                meta[tag] = n.text.strip()
    return {"text": text, "title": meta.get("title") or first_heading(text), "owner": meta.get("creator"),
            "edited": parse_date(meta.get("modified"))}


def _pdf_pages(path) -> int:
    try:
        data = Path(path).read_bytes()
    except OSError:
        return 0
    return len(re.findall(rb"/Type\s*/Page(?![s\w])", data))


def pdf_to_md(path) -> dict:
    """pdftotext's text, a <!-- p.N --> line before each page; scan=True when there's next to no text (a scanned PDF:
    no OCR on this PC) or no pdftotext."""
    exe = shutil.which("pdftotext")
    if not exe:
        return {"text": "", "pages": _pdf_pages(path), "scan": True, "why": "no-pdftotext"}
    try:
        r = subprocess.run([exe, "-enc", "UTF-8", str(path), "-"], capture_output=True, timeout=180)
    except subprocess.TimeoutExpired:
        raise DocError("pdftotext took over 3 minutes on it")
    if r.returncode != 0:
        raise DocError(f"pdftotext couldn't read it: {r.stderr.decode('utf-8', 'replace').strip()[-200:]}")
    raw = r.stdout.decode("utf-8", "replace")
    pages = raw.split("\f")
    if pages and not pages[-1].strip():
        pages = pages[:-1]
    n = len(pages) or _pdf_pages(path)
    if words(raw) < SCAN_WORDS * max(n, 1):
        return {"text": "", "pages": n, "scan": True, "why": "scan"}
    body = []
    for i, pg in enumerate(pages, 1):
        pg = re.sub(r"[ \t]+\n", "\n", pg).strip()
        if pg:
            body += [f"<!-- p.{i} -->", "", re.sub(r"\n{3,}", "\n\n", pg), ""]
    text = "\n".join(body).strip() + "\n"
    info = {}
    if shutil.which("pdfinfo"):
        try:
            out = subprocess.run(["pdfinfo", str(path)], capture_output=True, timeout=30).stdout.decode("utf-8", "replace")
            info = {k.strip(): v.strip() for k, v in (ln.split(":", 1) for ln in out.splitlines() if ":" in ln)}
        except (OSError, subprocess.TimeoutExpired):
            pass
    title = info.get("Title") if info.get("Title") and info.get("Title").lower() not in ("untitled", "") else None
    return {"text": text, "pages": n, "scan": False, "title": title or _first_line(text), "owner": info.get("Author") or None}


def convert(path, kind: str) -> dict:
    """{text, title?, owner?, edited?, pages?, scan?} for a file of a kind q doc reads."""
    p = Path(path)
    if kind == "pdf":
        return pdf_to_md(p)
    if kind == "docx":
        return docx_to_md(p)
    raw = p.read_bytes()
    text = raw.decode("utf-8-sig", "replace")
    if kind == "html":
        return html_to_md(text)
    if kind == "csv":
        return {"text": csv_to_md(text, p.suffix.lower() == ".tsv") + "\n", "title": None}
    if kind == "md":
        return {"text": text, "title": first_heading(text) or _first_line(text)}
    return {"text": text, "title": None}


# ── links: what kind, who can fetch it ────────────────────────────────────────────────────────

def classify(url: str) -> dict:
    """{kind, id?}: Google Doc/Sheet/Slides, a Drive file, a Slack file, a claude.ai page, or a web page."""
    u = urllib.parse.urlsplit(url)
    host = (u.hostname or "").lower()
    m = re.search(r"/(document|spreadsheets|presentation)/d/([\w-]{10,}|[\w-]+)", u.path)
    if host == "docs.google.com" and m:
        return {"kind": {"document": "google-doc", "spreadsheets": "google-sheet", "presentation": "google-slides"}[m.group(1)], "id": m.group(2)}
    if host == "drive.google.com":
        m = re.search(r"/file/d/([\w-]+)", u.path)
        qid = urllib.parse.parse_qs(u.query).get("id")
        return {"kind": "drive-file", "id": m.group(1) if m else qid[0]} if (m or qid) else {"kind": "drive-file"}  # a folder: the back office
    if host == "docs.google.com":  # a form, a folder view: nothing to export without the operator's account
        return {"kind": "google-doc"}
    if host.endswith(".slack.com") or host == "slack.com" or host.endswith("slack-files.com"):
        return {"kind": "slack-file"}
    if host.endswith("claude.ai") and re.search(r"/(?:code/)?artifact/", u.path):
        return {"kind": "artifact"}
    return {"kind": "web"}


def _norm(url: str) -> str:
    return url.strip()


def _same_source(url: str) -> str:
    """What makes two links the same doc: a Google file by its id, anything else without its #fragment."""
    c = classify(url)
    if c.get("id"):
        return f"{c['kind']}:{c['id']}"
    return url.split("#")[0].rstrip("/")


def _get(url: str) -> tuple:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (q doc; a local document library)", "Accept": "*/*"})
    try:
        with urllib.request.urlopen(req, timeout=FETCH_TIMEOUT) as r:
            data = r.read(MAX_FETCH + 1)
            if len(data) > MAX_FETCH:
                raise DocError(f"it's over {MAX_FETCH // (1024 * 1024)} MB; download it and add the file")
            return r.status, r.geturl(), r.headers.get("Content-Type", "") or "", r.headers.get("Content-Disposition", "") or "", data
    except urllib.error.HTTPError as e:
        return e.code, url, (e.headers.get("Content-Type", "") if e.headers else ""), "", b""
    except (urllib.error.URLError, OSError) as e:
        why = getattr(e, "reason", e)
        raise DocError(f"couldn't reach {urllib.parse.urlsplit(url).hostname}: {why}")


def _login(status: int, final: str, ctype: str, google: bool, want_html: bool = False) -> bool:
    if status in (401, 403) or (google and status == 404):
        return True
    if re.search(r"accounts\.google\.com|ServiceLogin|/signin|/login", final or "", re.I):
        return True
    return google and not want_html and ctype.lower().startswith("text/html")


def _google_base() -> str:
    return (os.environ.get("OPQ_DOCS_GOOGLE") or "https://docs.google.com").rstrip("/")


def _drive_base() -> str:
    return (os.environ.get("OPQ_DOCS_DRIVE") or "https://drive.google.com").rstrip("/")


def _bytes_doc(data: bytes, ctype: str, disp: str, url: str) -> dict:
    """A downloaded file's bytes, converted by what it is (its type, else its name)."""
    ct = ctype.split(";")[0].strip().lower()
    name = (re.search(r'filename\*?=(?:UTF-8\'\')?"?([^";]+)', disp or "") or re.search(r"/([^/?#]+)$", urllib.parse.urlsplit(url).path) or [None, ""])[1]
    ext = Path(urllib.parse.unquote(name or "")).suffix.lower()
    kind = ("pdf" if ct == "application/pdf" or data[:5] == b"%PDF-" else
            "docx" if "wordprocessingml" in ct or (ext == ".docx" and data[:2] == b"PK") else
            "html" if ct in ("text/html", "application/xhtml+xml") else
            "csv" if ct in ("text/csv", "text/tab-separated-values") or ext in (".csv", ".tsv") else
            "md" if ct in ("text/markdown", "text/x-markdown") or ext in (".md", ".markdown") else
            "text" if ct.startswith("text/") or ext == ".txt" else None)
    if kind is None:
        try:
            data.decode("utf-8")
            kind = "text"
        except UnicodeDecodeError:
            raise DocError(f"it's a {ct or 'file'} q doc can't read; download it as PDF, Word or text and add the file")
    if kind in KEEP_ORIGINAL:
        tmp = ddir() / "files" / f".dl-{os.getpid()}-{int(time.time() * 1000)}.{kind}"
        tmp.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_bytes(data)
        try:
            out = convert(tmp, kind)
        except DocError:
            tmp.unlink(missing_ok=True)
            raise
        out["download"] = str(tmp)
        out["file_kind"] = kind
        return out
    out = convert_text(data.decode("utf-8-sig", "replace"), kind)
    return out


def convert_text(text: str, kind: str) -> dict:
    if kind == "html":
        return html_to_md(text)
    if kind == "csv":
        return {"text": csv_to_md(text) + "\n", "title": None}
    return {"text": text, "title": first_heading(text) or (_first_line(text) if kind == "md" else None)}


def fetch(url: str) -> dict:
    """Download a link anyone can open: {text, title?, owner?, kind, …}; {private: True} when it needs the operator's
    account; DocError when it's gone or out of reach."""
    c = classify(url)
    kind = c["kind"]
    if kind in PRIVATE_KINDS:
        return {"private": True, "kind": kind}
    g, dv = _google_base(), _drive_base()
    if kind.startswith("google-") or kind == "drive-file":
        if not c.get("id"):
            return {"private": True, "kind": kind}
    if kind == "google-doc":
        for fmt in ("md", "txt"):  # Markdown where Google offers it, else plain text
            st, fin, ct, _, data = _get(f"{g}/document/d/{c['id']}/export?format={fmt}")
            if st in (401, 403) or re.search(r"accounts\.google\.com|ServiceLogin", fin or ""):
                return {"private": True, "kind": kind}
            if st < 400 and data and not ct.lower().startswith("text/html"):
                text = data.decode("utf-8-sig", "replace")
                return {"text": text, "title": first_heading(text) or _first_line(text), "kind": kind}
        return {"private": True, "kind": kind}
    if kind == "google-slides":
        st, fin, ct, _, data = _get(f"{g}/presentation/d/{c['id']}/export/txt")
        if _login(st, fin, ct, True) or not data:
            return {"private": True, "kind": kind}
        text = data.decode("utf-8-sig", "replace")
        return {"text": text, "title": _first_line(text), "kind": kind}
    if kind == "google-sheet":
        st, fin, ct, _, page = _get(f"{g}/spreadsheets/d/{c['id']}/htmlview")
        if _login(st, fin, ct, True, want_html=True):
            return {"private": True, "kind": kind}
        html = page.decode("utf-8", "replace") if st < 400 else ""
        tabs = [(gid, re.sub(r"<[^>]+>", "", name).strip()) for gid, name in
                re.findall(r'id="sheet-button-(\d+)"[^>]*>\s*(?:<[^>]+>\s*)*([^<]+)', html)]
        if not tabs:
            m = re.search(r"gid=(\d+)", url)
            tabs = [(m.group(1) if m else "0", "")]
        parts = []
        for gid, name in tabs:
            st, fin, ct, _, data = _get(f"{g}/spreadsheets/d/{c['id']}/export?format=csv&gid={gid}")
            if _login(st, fin, ct, True) or (st >= 400 and not parts):
                return {"private": True, "kind": kind}
            if st >= 400:
                continue
            t = csv_to_md(data.decode("utf-8-sig", "replace"))
            parts += ([f"## {name}", ""] if name or len(tabs) > 1 else []) + [t, ""]
        tm = re.search(r"<title>(.*?)</title>", html, re.S)
        title = re.sub(r"\s*-\s*Google (Sheets|Drive).*$", "", re.sub(r"\s+", " ", tm.group(1))).strip() if tm else ""
        return {"text": "\n".join(parts).strip() + "\n", "title": title or None, "kind": kind, "tabs": len(tabs)}
    if kind == "drive-file":
        st, fin, ct, disp, data = _get(f"{dv}/uc?export=download&id={c['id']}")
        if _login(st, fin, ct, True) or not data:
            return {"private": True, "kind": kind}
        out = _bytes_doc(data, ct, disp, fin)
        out["kind"] = kind
        return out
    st, fin, ct, disp, data = _get(url)
    if st in (401, 403) or _login(st, fin, ct, False):
        return {"private": True, "kind": kind}
    if ct.lower().startswith("text/html") and re.search(rb"type=[\"']?password|<title>[^<]{0,40}\b(sign|log) ?in\b", data[:200000], re.I):
        return {"private": True, "kind": kind}  # a sign-in page, not the doc
    if st in (404, 410):
        raise DocError(f"there's nothing at that link ({st})")
    if st >= 400:
        raise DocError(f"the site answered {st}")
    out = _bytes_doc(data, ct, disp, fin)
    out["kind"] = kind
    return out


def guess_title(url: str, kind: str) -> str:
    c = classify(url)
    if c.get("id"):
        return f"{label(kind)} {c['id'][:10]}"
    tail = urllib.parse.unquote(urllib.parse.urlsplit(url).path.rstrip("/").split("/")[-1] or "")
    host = urllib.parse.urlsplit(url).hostname or "link"
    if kind == "slack-file":
        return f"Slack file {tail}" if tail and not re.fullmatch(r"p\d+", tail) else "Slack file"
    if kind == "artifact":
        return "claude.ai page"
    return f"{host}/{tail}" if tail else host


# ── dates ─────────────────────────────────────────────────────────────────────────────────────

_MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


def parse_date(s: str | None) -> float | None:
    """'2026-11-10', '2026-11-10T09:00:00Z', '11 Nov 2026', '30 April 2026', 'April 30, 2026': local midnight; None."""
    s = s or ""
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", s)
    if m:
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
    else:
        m = re.search(r"\b(\d{1,2})\s+([A-Za-z]{3})[a-z]*\.?,?\s+(\d{4})\b", s)
        if m and m.group(2).lower() in _MONTHS:
            y, mo, d = int(m.group(3)), _MONTHS[m.group(2).lower()], int(m.group(1))
        else:
            m = re.search(r"\b([A-Za-z]{3})[a-z]*\.?\s+(\d{1,2}),?\s+(\d{4})\b", s)
            if not (m and m.group(1).lower() in _MONTHS):
                return None
            y, mo, d = int(m.group(3)), _MONTHS[m.group(1).lower()], int(m.group(2))
    try:
        return time.mktime((y, mo, d, 0, 0, 0, 0, 0, -1))
    except (OverflowError, ValueError):
        return None


def ymd(ts) -> str:
    return time.strftime("%Y-%m-%d", time.localtime(ts)) if ts else ""


def day(ts) -> str:
    return kb.day(ts)


# ── the file on disk ──────────────────────────────────────────────────────────────────────────

def split(text: str) -> tuple[dict, str]:
    """A doc file's YAML header (as raw strings) and its text."""
    if text.startswith("---\n"):
        end = text.find("\n---\n", 4)
        if end > 0:
            head = {}
            for line in text[4:end].splitlines():
                if ":" in line and not line.startswith(" "):
                    k, v = line.split(":", 1)
                    head[k.strip()] = v.strip()
            return head, text[end + 5:]
    return {}, text


def _yval(v: str):
    v = (v or "").strip()
    if not v:
        return None
    try:
        return json.loads(v)
    except ValueError:
        if v.startswith("[") and v.endswith("]"):
            return [x.strip().strip("'\"") for x in v[1:-1].split(",") if x.strip()]
        return v.strip("'")


def body_of(d: dict) -> str:
    if not d.get("path"):
        return ""
    try:
        return split((ddir() / d["path"]).read_text(errors="replace"))[1]
    except OSError:
        return ""


def _links(con, n) -> tuple[list[dict], list[int]]:
    pages = [dict(r) for r in con.execute("SELECT p.id, p.slug, p.name, p.kind FROM doc_links l JOIN kb_pages p ON p.id=l.page_id "
                                          "WHERE l.doc_id=? AND l.page_id IS NOT NULL AND p.archived=0 ORDER BY l.at", (n,))]
    tasks = [r[0] for r in con.execute("SELECT task_id FROM doc_links WHERE doc_id=? AND task_id IS NOT NULL ORDER BY task_id", (n,))]
    return pages, tasks


def header(con, d: dict) -> str:
    pages, tasks = _links(con, d["id"])
    js = (lambda v: json.dumps(v, ensure_ascii=False))
    out = ["---", f"doc: {d['id']}", f"title: {js(d['title'])}", f"kind: {d['kind']}"]
    if d.get("source"):
        out.append(f"source: {js(d['source'])}")
    for k in ("owner", "shared_by"):
        if d.get(k):
            out.append(f"{k}: {js(d[k])}")
    if d.get("shared_at"):
        out.append(f"shared_on: {ymd(d['shared_at'])}")
    if d.get("edited_at"):
        out.append(f"edited_on: {ymd(d['edited_at'])}")
    if d.get("saved_at"):
        out.append(f"saved_on: {time.strftime('%Y-%m-%d %H:%M', time.localtime(d['saved_at']))}")
    if d.get("saved_by"):
        out.append(f"saved_by: {js(who_label(d['saved_by']))}")
    out.append(f"about: {js([p['name'] for p in pages])}")
    out.append(f"tasks: {js(tasks)}")
    for k in ("words", "pages", "sections"):
        if d.get(k):
            out.append(f"{k}: {d[k]}")
    if d.get("file"):
        out.append(f"file: {d['file']}")
    if d.get("sha256"):
        out.append(f"sha256: {d['sha256']}")
    for k, v in (d.get("fields") or {}).items():
        if k not in ("title_guessed",) and v not in (None, ""):
            out.append(f"{re.sub(r'[^a-z0-9_]', '_', k.lower())}: {js(v)}")
    return "\n".join(out + ["---", ""])


def _write(path: Path, text: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(text)
    os.replace(tmp, path)


def _rewrite(con, n):
    """The file again with today's header (links changed); the text untouched."""
    d = _row(con, n)
    if d["status"] == "removed" or not d.get("path") or not (ddir() / d["path"]).is_file():
        return
    _write(ddir() / d["path"], header(con, d) + body_of(d))


def _slug(con, title: str, n: int) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", (title or "").lower()).strip("-")[:60].strip("-") or f"doc-{n}"
    s, i = base, 2
    while (con.execute("SELECT 1 FROM docs WHERE slug=? AND id!=?", (s, n)).fetchone()
           or (ddir() / f"{s}.md").exists() or (ddir() / ".removed" / f"{s}.md").exists()):
        s, i = f"{base}-{i}", i + 1
    return s


def _index_fts(con, d: dict, body: str | None = None):
    if not _fts(con):
        return
    con.execute("DELETE FROM docs_fts WHERE rowid=?", (d["id"],))
    if d["status"] == "removed":
        return
    meta = " ".join(str(x) for x in (label(d["kind"]), d.get("source"), d.get("owner"), d.get("shared_by")) if x)
    con.execute("INSERT INTO docs_fts(rowid, title, body, meta) VALUES (?,?,?,?)", (d["id"], d["title"], body or "", meta))


# ── the knowledge base ────────────────────────────────────────────────────────────────────────

def fact_text(d: dict) -> str:
    when = day(d.get("shared_at") or d.get("saved_at"))
    tail = f" · q doc show {d['id']}"
    by = f"shared by {d['shared_by']}, {when}" if d.get("shared_by") else f"{label(d['kind'])}, saved {when}"
    room = kb.FACT_MAX - len(f"Doc:  ({by}){tail}")
    return f"Doc: {kb._cut(d['title'], max(20, room))} ({by}){tail}"[: kb.FACT_MAX]


def _facts(con, n, who: str | None = None) -> list[str]:
    """A fact on each linked page that hasn't one about this doc: once it's saved."""
    d = _row(con, n)
    if d["status"] != "saved":
        return []
    out = []
    pages, tasks = _links(con, n)
    for p in pages:
        if con.execute("SELECT 1 FROM kb_facts WHERE page_id=? AND source_kind='doc' AND source_ref=? AND forgotten=0", (p["id"], str(n))).fetchone():
            continue
        try:
            kb.note(con, p["id"], fact_text(d), who=who or opq.actor(), source_kind="doc", source_ref=str(n), task=tasks[0] if tasks else None)
            out.append(p["name"])
        except ValueError:  # Refused: the title has contact details or the like; the link stands without a fact
            pass
    return out


def _env_task(who: str) -> int | None:
    t = os.environ.get("OPQ_TASK", "")
    return int(t) if t.isdigit() and who.split("#")[0] in ("worker", "planner") else None


def _link_rows(con, n, pages=(), tasks=(), who: str = ""):
    ts = opq.now()
    for p in pages:
        con.execute("INSERT OR IGNORE INTO doc_links(doc_id, page_id, task_id, at, by) VALUES (?,?,?,?,?)", (n, p["id"], None, ts, who))
    for t in tasks:
        con.execute("INSERT OR IGNORE INTO doc_links(doc_id, page_id, task_id, at, by) VALUES (?,?,?,?,?)", (n, None, int(t), ts, who))


# ── saving ────────────────────────────────────────────────────────────────────────────────────

def _save(con, n, text: str, who: str, title: str | None = None, owner: str | None = None, edited: float | None = None,
          pages: int | None = None, slug: str | None = None, saved_at: float | None = None) -> dict:
    """The text becomes the doc's file (secrets masked, the last copy kept as .prev.md when it changed), the row is
    saved, the index, the pages' facts and INDEX.md follow, and its back-office item closes."""
    d = _row(con, n)
    text = (text or "").replace("\r\n", "\n")
    if len(text.encode()) > MAX_TEXT:
        raise DocError(f"its text is over {MAX_TEXT // (1024 * 1024)} MB of Markdown; save the parts that matter as separate docs")
    text, masked = mask_secrets(text)
    if not text.strip():
        raise DocError("there's no text in it")
    if not text.endswith("\n"):
        text += "\n"
    fields = dict(d["fields"])
    if title:
        fields.pop("title_guessed", None)
    elif fields.get("title_guessed"):
        found = first_heading(text)
        if found:
            title = found
            fields.pop("title_guessed", None)
    title = re.sub(r"\s+", " ", (title or d["title"] or f"Doc {n}").strip())[:200]
    if not d.get("slug") or (slug and slug != d["slug"]):
        d["slug"] = slug or _slug(con, title, n)
    path = f"{d['slug']}.md"
    f = ddir() / path
    sha = hashlib.sha256(text.encode()).hexdigest()
    changed = sha != d.get("sha256")
    if f.is_file():
        old = f.read_text(errors="replace")
        if split(old)[1] != text and old.strip():
            _write(ddir() / f"{d['slug']}.prev.md", old)
    ts = saved_at or opq.now()
    con.execute("UPDATE docs SET slug=?, title=?, path=?, status='saved', why=NULL, words=?, sections=?, sha256=?, saved_at=?, saved_by=?, "
                "owner=COALESCE(?, owner), edited_at=COALESCE(?, edited_at), pages=COALESCE(?, pages), fields=?, updated_at=? WHERE id=?",
                (d["slug"], title, path, words(text), len(outline(text, 1000)), sha, ts, who, owner, edited, pages,
                 json.dumps(fields, ensure_ascii=False), opq.now(), n))
    d = _row(con, n)
    _write(f, header(con, d) + text)
    _index_fts(con, d, text)
    facts = _facts(con, n, who)
    _close_items(con, n, f"Doc {n} saved: {title}")
    write_index(con)
    _, tasks = _links(con, n)
    for t in tasks[:3]:
        opq.event(con, t, "doc", f"saved doc {n} (q doc show {n})", who)  # never its title or text: events reach /api/state
    return {"doc": d, "masked": masked, "facts": facts, "changed": changed}


def _close_items(con, n, via: str):
    ids = [r[0] for r in con.execute("SELECT id FROM messages WHERE audience='back' AND kind='doc' AND ref=? AND delivered_at IS NULL", (f"doc:{n}",))]
    opq.mark_delivered(con, ids, via)


def _ask_back(con, d: dict, why: str, refresh: bool = False) -> int:
    n = d["id"]
    if why in ("scan", "no-pdftotext"):
        f = _abs(d.get("file")) or d.get("source")
        pages = f"{d['pages']} pages, " if d.get("pages") else ""
        text = (f"doc {n}: transcribe a {'scanned ' if why == 'scan' else ''}PDF ({pages}{'no text layer' if why == 'scan' else 'pdftotext is not on this PC'}): "
                f"{f}. Render the pages: pdftoppm -r 110 -png \"{f}\" doc{n}-p (in your folder), read each image in order, write the whole "
                f"text as Markdown (a <!-- p.N --> line before each page) to a file, then q doc fill {n} --file <that file> "
                f"[--title \"…\"] [--owner \"…\"] [--edited YYYY-MM-DD]. Can't: q doc fail {n} \"<why>\".")
    else:
        text = (f"doc {n}: {'fetch again' if refresh else 'read'} {d['source']} ({label(d['kind'])}) with the {TOOL.get(d['kind'], TOOL['web'])}; it "
                f"needs the operator's account. Write its whole text as Markdown to a file in your folder, then q doc fill {n} --file <that file> "
                f"[--title \"…\"] [--owner \"…\"] [--edited YYYY-MM-DD]. Can't read it: q doc fail {n} \"<why>\", then q front \"<its title, from "
                f"q doc show {n}>: I couldn't fetch it (<why>); download it and drop it in the chat\" (the item names no title: the dashboard shows it).")
    _, tasks = _links(con, n)
    return opq.back_add(con, text, "doc", task_id=tasks[0] if tasks else None, ref=f"doc:{n}", source="q doc")


def _new(con, kind: str, title: str, source: str | None, by: str | None, who: str, guessed: bool = False) -> int:
    ts = opq.now()
    fields = {"title_guessed": True} if guessed else {}
    cur = con.execute("INSERT INTO docs(title, kind, source, shared_by, shared_at, status, fields, created_at, created_by, updated_at) "
                      "VALUES (?,?,?,?,?,?,?,?,?,?)", (title, kind, source, by, ts, "waiting", json.dumps(fields), ts, who, ts))
    return cur.lastrowid


def _keep_original(con, n, src, kind: str, move: bool = False) -> str:
    d = _row(con, n)
    base = d.get("slug") or _slug(con, d["title"], n)
    rel = f"files/{base}.{kind}"
    dst = ddir() / rel
    i = 2
    while dst.exists():
        rel = f"files/{base}-{i}.{kind}"
        dst, i = ddir() / rel, i + 1
    dst.parent.mkdir(parents=True, exist_ok=True)
    (shutil.move if move else shutil.copy2)(str(src), str(dst))
    con.execute("UPDATE docs SET file=? WHERE id=?", (rel, n))
    return rel


def find_source(con, source: str) -> dict | None:
    key = _same_source(source) if re.match(r"https?://", source or "") else source
    for r in con.execute("SELECT id, source FROM docs WHERE status!='removed' AND source IS NOT NULL"):
        s = r["source"]
        if (_same_source(s) if re.match(r"https?://", s) else s) == key:
            return _row(con, r["id"])
    return None


def add(con, target: str, about=(), by: str | None = None, task=None, title: str | None = None, text_file: str | None = None,
        who: str | None = None) -> dict:
    """q doc add: {doc, status: saved|waiting|existing, item?, masked, facts, why?}."""
    who = who or opq.actor()
    target = (target or "").strip()
    if not target:
        raise DocError("give a link or a file")
    pages = [kb._need_page(con, a) for a in (about or [])]
    tid = int(str(task).lstrip("#")) if task else _env_task(who)
    if tid and not con.execute("SELECT 1 FROM tasks WHERE id=?", (tid,)).fetchone():
        raise DocError(f"no task #{tid}")
    url = bool(re.match(r"https?://", target, re.I))
    if url:
        source, kind = _norm(target), classify(target)["kind"]
    else:
        p = Path(os.path.abspath(os.path.expanduser(target)))
        source = str(p)
        kind = EXT.get(p.suffix.lower())
        if text_file is None:
            if not p.is_file():
                raise DocError(f"no file at {p}")
            if not kind:
                raise DocError(f"it can't read {p.suffix or 'that kind of'} files; it reads {', '.join(sorted(set(EXT)))}. Save it as one of "
                               "those, or read it yourself and add it with --text-file")
        kind = kind or "text"
    old = find_source(con, source)
    if old:
        _link_rows(con, old["id"], pages, [tid] if tid else [], who)
        facts = _facts(con, old["id"], who)
        _rewrite(con, old["id"])
        write_index(con)
        return {"doc": _row(con, old["id"]), "status": "existing", "facts": facts, "masked": []}
    got, private = {}, False
    if text_file is not None:
        tf = Path(os.path.expanduser(text_file))
        if not tf.is_file():
            raise DocError(f"no file at {tf}")
        got = {"text": tf.read_text(errors="replace")}
        got["title"] = first_heading(got["text"])
    elif url:
        got = fetch(source)
        private = bool(got.get("private"))
    else:
        got = convert(source, kind)
    name = title or got.get("title")
    guessed = not name
    if guessed:
        name = guess_title(source, kind) if url else Path(source).stem.replace("-", " ").replace("_", " ").strip().capitalize()
    n = _new(con, got.get("kind") or kind, kb._cut(name, 200), source, by, who, guessed=guessed)
    _link_rows(con, n, pages, [tid] if tid else [], who)
    if not url and kind in KEEP_ORIGINAL and text_file is None:
        con.execute("UPDATE docs SET slug=? WHERE id=?", (_slug(con, name, n), n))
        _keep_original(con, n, source, kind)
    elif got.get("download"):
        con.execute("UPDATE docs SET slug=? WHERE id=?", (_slug(con, name, n), n))
        _keep_original(con, n, got["download"], got.get("file_kind") or "pdf", move=True)
    if got.get("pages"):
        con.execute("UPDATE docs SET pages=? WHERE id=?", (got["pages"], n))
    if private or got.get("scan"):
        why = "private" if private else got.get("why") or "scan"
        con.execute("UPDATE docs SET why=?, updated_at=? WHERE id=?", (why, opq.now(), n))
        d = _row(con, n)
        _index_fts(con, d, "")
        item = _ask_back(con, d, why)
        write_index(con)
        if tid:
            opq.event(con, tid, "doc", f"doc {n} waits for the back office ({why}; q doc show {n})", who)
        return {"doc": _row(con, n), "status": "waiting", "item": item, "why": why, "masked": [], "facts": []}
    r = _save(con, n, got.get("text") or "", who, title=title or got.get("title"), owner=got.get("owner"), edited=got.get("edited"),
              pages=got.get("pages"))
    return {**r, "status": "saved"}


def fill(con, key, file: str, title: str | None = None, owner: str | None = None, edited: str | None = None, who: str | None = None) -> dict:
    """The back office (or anyone who read it) hands in the text of a waiting doc, or a fresh copy of a saved one."""
    d = _row(con, key)
    if d["status"] == "removed":
        raise DocError(f"doc {d['id']} was removed")
    f = Path(os.path.expanduser(file))
    if not f.is_file():
        raise DocError(f"no file at {f}")
    ed = parse_date(edited) if edited else None
    if edited and not ed:
        raise DocError("--edited takes a date: YYYY-MM-DD")
    return _save(con, d["id"], f.read_text(errors="replace"), who or opq.actor(), title=title, owner=owner, edited=ed)


def fail(con, key, why: str, who: str | None = None) -> dict:
    d = _row(con, key)
    why = re.sub(r"\s+", " ", (why or "").strip())[:300] or "no reason given"
    if d.get("sha256"):  # a saved doc whose fresh copy couldn't be had: the copy stays
        con.execute("UPDATE docs SET why=?, updated_at=? WHERE id=?", (f"refresh failed: {why}", opq.now(), d["id"]))
    else:
        con.execute("UPDATE docs SET status='failed', why=?, updated_at=? WHERE id=?", (why, opq.now(), d["id"]))
    _close_items(con, d["id"], f"Doc {d['id']} not fetched: {why}")
    d = _row(con, d["id"])
    _index_fts(con, d, body_of(d))
    write_index(con)
    _, tasks = _links(con, d["id"])
    for t in tasks[:3]:
        opq.event(con, t, "doc", f"doc {d['id']} not fetched (q doc show {d['id']})", who or opq.actor())
    return d


def refresh(con, key, who: str | None = None) -> dict:
    """Fetch the original again: a file or a public link now, a private one through the back office (the saved copy
    stays meanwhile). {doc, status: saved|unchanged|waiting, item?}."""
    who = who or opq.actor()
    d = _row(con, key)
    if d["status"] == "removed":
        raise DocError(f"doc {d['id']} was removed")
    src = d.get("source") or ""
    if re.match(r"https?://", src):
        got = {"private": True} if d["kind"] in PRIVATE_KINDS else fetch(src)
        if got.get("private"):
            con.execute("UPDATE docs SET updated_at=? WHERE id=?", (opq.now(), d["id"]))
            item = _ask_back(con, _row(con, d["id"]), "private", refresh=True)
            return {"doc": _row(con, d["id"]), "status": "waiting", "item": item}
        if got.get("download"):
            Path(got["download"]).unlink(missing_ok=True)
    else:
        p = Path(src)
        if not p.is_file():
            raise DocError(f"its source file isn't there any more ({src}); q doc fill {d['id']} --file <a new copy>")
        kind = EXT.get(p.suffix.lower(), d["kind"])
        got = convert(p, kind)
        if kind in KEEP_ORIGINAL and d.get("file"):
            shutil.copy2(str(p), str(ddir() / d["file"]))
    if got.get("scan"):
        item = _ask_back(con, d, got.get("why") or "scan", refresh=True)
        return {"doc": d, "status": "waiting", "item": item}
    new, _ = mask_secrets((got.get("text") or "").replace("\r\n", "\n"))
    if not new.endswith("\n"):
        new += "\n"
    if hashlib.sha256(new.encode()).hexdigest() == d.get("sha256"):
        con.execute("UPDATE docs SET saved_at=?, updated_at=? WHERE id=?", (opq.now(), opq.now(), d["id"]))
        _rewrite(con, d["id"])
        return {"doc": _row(con, d["id"]), "status": "unchanged"}
    r = _save(con, d["id"], got.get("text") or "", who, owner=got.get("owner"), edited=got.get("edited"), pages=got.get("pages"))
    return {**r, "status": "saved"}


def link(con, key, target: str, who: str | None = None) -> dict:
    """Tie a doc to a knowledge-base page (a fact goes on it once the doc is saved) or a task (#N)."""
    who = who or opq.actor()
    d = _row(con, key)
    t = (target or "").strip()
    m = re.fullmatch(r"(?:#|task:?\s*)(\d+)", t, re.I)
    if m:
        tid = int(m.group(1))
        if not con.execute("SELECT 1 FROM tasks WHERE id=?", (tid,)).fetchone():
            raise DocError(f"no task #{tid}")
        _link_rows(con, d["id"], tasks=[tid], who=who)
        out = {"doc": d, "task": tid, "facts": []}
    else:
        p = kb._need_page(con, t)
        _link_rows(con, d["id"], pages=[p], who=who)
        out = {"doc": d, "page": p, "facts": _facts(con, d["id"], who)}
    _rewrite(con, d["id"])
    write_index(con)
    return out


def rm(con, key, who: str | None = None) -> dict:
    """Out of the library: its files go to docs/.removed/ (nothing is deleted), its facts are hidden."""
    d = _row(con, key)
    if d["status"] == "removed":
        raise DocError(f"doc {d['id']} is already removed")
    gone = ddir() / ".removed"
    moved = []
    for rel in (d.get("path"), f"{d['slug']}.prev.md" if d.get("slug") else None, d.get("file")):
        if rel and (ddir() / rel).exists():
            dst = gone / rel
            i = 2
            while dst.exists():
                dst, i = gone / f"{Path(rel).stem}-{i}{Path(rel).suffix}", i + 1
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(ddir() / rel), str(dst))
            moved.append(str(dst))
    con.execute("UPDATE docs SET status='removed', updated_at=? WHERE id=?", (opq.now(), d["id"]))
    con.execute("UPDATE kb_facts SET forgotten=1 WHERE source_kind='doc' AND source_ref=?", (str(d["id"]),))
    _close_items(con, d["id"], f"Doc {d['id']} removed")
    _index_fts(con, _row(con, d["id"]))
    write_index(con)
    opq.event(con, None, "doc", f"removed doc {d['id']} (its files: docs/.removed/)", who or opq.actor())
    return {"doc": _row(con, d["id"]), "moved": moved}


# ── import: hand-made files ───────────────────────────────────────────────────────────────────

_SLACK_ID = re.compile(r"(?<![\w/])[UWCDFGT](?=[A-Z0-9]*\d)[A-Z0-9]{8,11}(?![\w])")


def _clean(v: str) -> str:
    """A header value without emails or Slack ids (a permalink keeps its own)."""
    keep = {}

    def hold(m):
        keep[f"\x00{len(keep)}\x00"] = m.group()
        return f"\x00{len(keep) - 1}\x00"
    s = kb._URL.sub(hold, v or "")
    s = kb._EMAIL.sub("", s)
    s = _SLACK_ID.sub("", s)
    for k, url in keep.items():
        s = s.replace(k, url)
    s = re.sub(r"\(\s*[,;]?\s*[,;]?\s*\)", "", s)
    s = re.sub(r"\(\s*[,;]\s*", "(", s)
    s = re.sub(r"\s*[,;]\s*\)", ")", s)
    s = re.sub(r"`\s*`", "", s)
    s = re.sub(r"\s+([,;.:])", r"\1", s)
    return re.sub(r"\s{2,}", " ", s).strip(" ,;")


def parse_handmade(raw: str) -> tuple[dict, str]:
    """A hand-made doc: its YAML header, or a '| Field | Value |' table under its first heading, as fields; the text."""
    head, body = split(raw)
    if head:
        meta = {k: _yval(v) for k, v in head.items()}
        out = {"title": meta.get("title"), "kind": meta.get("kind"), "source": meta.get("source"), "owner": meta.get("owner"),
               "shared_by": meta.get("shared_by"), "shared_at": parse_date(str(meta.get("shared_on") or "")),
               "edited_at": parse_date(str(meta.get("edited_on") or "")), "saved_at": parse_date(str(meta.get("saved_on") or "")),
               "fields": {}}
        return out, body
    lines = raw.splitlines()
    meta = {"fields": {}}
    title_at = next((i for i, ln in enumerate(lines[:20]) if re.match(r"^#\s+\S", ln)), None)
    if title_at is not None:
        meta["title"] = first_heading(lines[title_at])
    start = None
    after = title_at + 1 if title_at is not None else 0
    for i in range(after, min(len(lines), after + 12)):
        if re.match(r"^\s*\|.*\|\s*$", lines[i]) and i + 1 < len(lines) and re.match(r"^\s*\|?\s*:?-{3,}", lines[i + 1]):
            start = i
            break
        if lines[i].strip() and not lines[i].lstrip().startswith("|"):
            break
    if start is None:
        return meta, raw
    hdr = [c.strip().lower() for c in lines[start].strip().strip("|").split("|")]
    end = start + 2
    rows = []
    while end < len(lines) and re.match(r"^\s*\|.*\|\s*$", lines[end]):
        cells = [c.strip() for c in re.split(r"(?<!\\)\|", lines[end].strip().strip("|"))]
        if len(cells) >= 2:
            rows.append((cells[0], "|".join(cells[1:]).strip()))
        end += 1
    if len(hdr) != 2:
        return meta, raw
    first_url = (lambda v: (kb._URL.search(v) or [None])[0])
    for k, v in rows:
        key = re.sub(r"\*", "", k).strip().lower()
        if "source" in key:
            u = first_url(v)
            if u:
                meta["source"] = u.rstrip(").,")
            continue
        if "original" in key or "post" in key:
            u = first_url(v)
            meta["fields"][re.sub(r"[^a-z0-9]+", "_", key).strip("_")] = (u.rstrip(").,") if u else _clean(v)[:300])
            continue
        if "shared" in key:
            name = re.split(r"\s*\(|\s+with\s+|,", _clean(v))[0].strip()
            meta["shared_by"] = name or None
            meta["shared_at"] = parse_date(v)
            continue
        if "owner" in key or "issuer" in key or "author" in key:
            meta["owner"] = re.split(r"\.\s", _clean(v))[0].strip(" .")[:200]
            continue
        if "fetched" in key or "saved" in key:
            meta["saved_at"] = parse_date(v)
            continue
        if "date" in key or "edited" in key or "modified" in key:
            meta["edited_at"] = parse_date(v)
            continue
        if "title" in key:
            if meta.get("title"):
                meta["fields"]["original_title"] = _clean(v)[:300]
            else:
                meta["title"] = _clean(v)[:200]
            continue
        if key in ("file", "pages") or "file" in key:
            m = re.search(r"(\d+)\s+pages", v)
            if m:
                meta["pages"] = int(m.group(1))
        meta["fields"][re.sub(r"[^a-z0-9]+", "_", key).strip("_") or "note"] = _clean(v)[:300]
    rest = lines[:start] + lines[end:]
    if start > 0 and not rest[start - 1].strip() and start < len(rest) and not rest[start].strip():
        del rest[start]
    return meta, "\n".join(rest) + ("\n" if raw.endswith("\n") else "")


def import_dir(con, folder, who: str | None = None) -> dict:
    """Hand-made Markdown files become docs. A file already in docs/ keeps its name (the hand-made original is kept as
    .prev.md); one elsewhere is copied in. INDEX.md, .prev.md files and docs already on file are skipped."""
    who = who or opq.actor()
    folder = Path(os.path.abspath(os.path.expanduser(str(folder))))
    if not folder.is_dir():
        raise DocError(f"no folder at {folder}")
    here = os.path.realpath(folder) == os.path.realpath(ddir())
    out = {"files": 0, "added": [], "skipped": 0, "masked": []}
    for f in sorted(folder.glob("*.md")):
        if f.name == "INDEX.md" or f.name.endswith(".prev.md") or f.name.startswith("."):
            continue
        out["files"] += 1
        if here and con.execute("SELECT 1 FROM docs WHERE path=? AND status!='removed'", (f.name,)).fetchone():
            out["skipped"] += 1
            continue
        raw = f.read_text(errors="replace")
        meta, body = parse_handmade(raw)
        masked_body, _ = mask_secrets(body if body.endswith("\n") else body + "\n")
        sha = hashlib.sha256(masked_body.encode()).hexdigest()
        if con.execute("SELECT 1 FROM docs WHERE sha256=? AND status!='removed'", (sha,)).fetchone() or \
                (meta.get("source") and find_source(con, meta["source"])):
            out["skipped"] += 1
            continue
        src = meta.get("source") or (None if here else str(f))
        kind = meta.get("kind") or (classify(src)["kind"] if src and re.match(r"https?://", src) else "md")
        title = meta.get("title") or first_heading(body) or f.stem.replace("-", " ").capitalize()
        n = _new(con, kind, kb._cut(title, 200), src, meta.get("shared_by"), who)
        con.execute("UPDATE docs SET owner=?, shared_at=COALESCE(?, shared_at), edited_at=?, pages=?, fields=? WHERE id=?",
                    (meta.get("owner"), meta.get("shared_at"), meta.get("edited_at"), meta.get("pages"),
                     json.dumps(meta.get("fields") or {}, ensure_ascii=False), n))
        mt = f.stat().st_mtime
        at = meta.get("saved_at")
        if at and ymd(at) == ymd(mt):  # the header gives the day; the file the time
            at = mt
        r = _save(con, n, body, who, title=title, slug=f.stem if here else None, saved_at=at or (mt if here else None))
        out["added"].append(r["doc"])
        out["masked"] += r["masked"]
    return out


# ── reading ───────────────────────────────────────────────────────────────────────────────────

def item(con, d: dict, pages=None, tasks=None) -> dict:
    """One doc as the lists show it: never its text."""
    if pages is None:
        pages, tasks = _links(con, d["id"])
    src = d.get("source") or ""
    return {"id": d["id"], "slug": d.get("slug") or f"doc-{d['id']}", "title": d["title"], "kind": d["kind"], "kind_label": label(d["kind"]),
            "group": group(d["kind"]), "source": src, "url": src if re.match(r"https?://", src) else None, "owner": d.get("owner"),
            "shared_by": d.get("shared_by"), "shared_at": d.get("shared_at"), "shared_day": day(d.get("shared_at")),
            "edited_day": day(d.get("edited_at")), "saved_at": d.get("saved_at"), "saved_day": day(d.get("saved_at")),
            "saved_by": who_label(d.get("saved_by")) if d.get("saved_by") else None, "words": d.get("words") or 0,
            "pages": d.get("pages"), "sections": d.get("sections") or 0, "status": d["status"], "why": d.get("why"),
            "about": [{"slug": p["slug"], "name": p["name"], "kind": p["kind"]} for p in pages], "tasks": tasks or [],
            "path": _abs(d.get("path")), "rel": d.get("path"), "file": _abs(d.get("file")),
            "at": d.get("saved_at") or d.get("created_at")}


def items(con, about=None, pending: bool = False) -> list[dict]:
    q = "SELECT * FROM docs WHERE status!='removed'"
    args: list = []
    if pending:
        q += " AND status='waiting'"
    if about:
        p = kb.page_by_id(con, about) if isinstance(about, int) else kb._need_page(con, about)
        q += " AND id IN (SELECT doc_id FROM doc_links WHERE page_id=?)"
        args.append(p["id"])
    rows = [dict(r) for r in con.execute(q + " ORDER BY COALESCE(saved_at, created_at) DESC, id DESC", args)]
    return [item(con, {**r, "fields": json.loads(r.get("fields") or "{}")}) for r in rows]


def view(con, key) -> dict | None:
    try:
        d = _row(con, key)
    except DocError:
        return None
    if d["status"] == "removed":
        return None
    text = body_of(d)
    v = item(con, d)
    v.update(text=text, outline=outline(text), prev=bool(d.get("slug") and (ddir() / f"{d['slug']}.prev.md").is_file()),
             fields={k: x for k, x in (d.get("fields") or {}).items() if k != "title_guessed"})
    return v


def _snippet(text: str, ws: list[str], path_text: str | None = None) -> tuple:
    """(snippet, its section, its line in the file) of the line with most of the words."""
    lines = (path_text or text).splitlines()
    skip = 0
    if path_text and path_text.startswith("---\n"):
        skip = path_text[4:].find("\n---\n")
        skip = path_text[:skip + 4].count("\n") + 2 if skip >= 0 else 0
    lw = [w.lower() for w in ws]
    best, score = None, 0
    for i in range(skip, len(lines)):
        low = lines[i].lower()
        s = sum(1 for w in lw if w in low)
        if s > score:
            best, score = i, s
            if s == len(lw):
                break
    if best is None:
        return None, None, None
    line = lines[best].strip()
    low = line.lower()
    at = min([low.find(w) for w in lw if w in low] or [0])
    a, b = max(0, at - 70), min(len(line), at + 150)
    snip = ("…" if a else "") + line[a:b].strip() + ("…" if b < len(line) else "")
    sec = None
    for j in range(best, skip - 1, -1):
        m = _HEAD.match(lines[j])
        if m and j != best:
            sec = re.sub(r"[*_`]", "", m.group(2)).strip()
            break
    return snip, sec, best + 1


def search(con, words_: str, n: int = 20) -> list[dict]:
    """The docs whose text, title, source or sharer has every word (FTS5 when there, else a read of each file), best
    first, each with a snippet, its section and file:line."""
    ws = [w for w in re.findall(r"\w[\w'.-]*", words_ or "") if len(w) >= 2]
    if not ws:
        return []
    ids = None
    if _fts(con):
        expr = " ".join('"' + w.replace('"', '""') + '"*' for w in ws)
        try:
            ids = [r[0] for r in con.execute("SELECT rowid FROM docs_fts WHERE docs_fts MATCH ? ORDER BY bm25(docs_fts, 10.0, 1.0, 4.0) LIMIT ?",
                                             (expr, n * 3))]
        except sqlite3.OperationalError:
            ids = None
    rows = {r["id"]: dict(r) for r in con.execute("SELECT * FROM docs WHERE status!='removed'")}
    if ids is None:
        lw = [w.lower() for w in ws]
        scored = []
        for d in rows.values():
            hay = " ".join(str(x or "") for x in (d["title"], d["source"], d["owner"], d["shared_by"], label(d["kind"]), body_of(d))).lower()
            if all(w in hay for w in lw):
                scored.append((-sum(hay.count(w) for w in lw), d["id"]))
        ids = [i for _, i in sorted(scored)]
    out = []
    for i in ids:
        d = rows.get(i)
        if not d:
            continue
        d["fields"] = json.loads(d.get("fields") or "{}")
        full = ""
        if d.get("path"):
            try:
                full = (ddir() / d["path"]).read_text(errors="replace")
            except OSError:
                full = ""
        snip, sec, line = _snippet(full, ws, full) if full else (None, None, None)
        v = item(con, d)
        v.update(snippet=snip or ("Matched its title, its source or who shared it." + ("" if d["status"] == "saved" else " The text isn't in yet.")),
                 section=sec, line=line, where=(f"{v['path']}:{line}" if v["path"] and line else v["path"]))
        out.append(v)
        if len(out) >= n:
            break
    return out


# ── briefs, the snapshot, INDEX.md ────────────────────────────────────────────────────────────

def brief_lines(con, page_ids, task_id, k: int = BRIEF_DOCS) -> list[str]:
    """DOCS ON FILE for a brief: the saved docs on the task's pages or the task itself, newest first; a heading and at
    most k lines (titles and paths, never the text)."""
    ids = [int(i) for i in page_ids or []]
    cond = "l.task_id=?" + (f" OR l.page_id IN ({','.join('?' * len(ids))})" if ids else "")
    rows = [dict(r) for r in con.execute(f"SELECT DISTINCT d.* FROM docs d JOIN doc_links l ON l.doc_id=d.id WHERE d.status='saved' AND ({cond}) "
                                         "ORDER BY d.saved_at DESC, d.id DESC", (int(task_id), *ids))]
    if not rows:
        return []
    more = len(rows) - k
    head = "DOCS ON FILE (read the file when it matters; q doc search <words> for more" + (f"; +{more} more: q doc ls" if more > 0 else "") + ")"
    out = [head]
    for d in rows[:k]:
        by = f", shared by {d['shared_by']}" if d.get("shared_by") else ""
        out.append(f"  - {kb._cut(d['title'], 80)} · {label(d['kind'])}{by}, saved {day(d['saved_at'])} · {_abs(d['path'])}")
    return out


def snapshot_line(con) -> str | None:
    c = {r[0]: r[1] for r in con.execute("SELECT status, count(*) FROM docs WHERE status!='removed' GROUP BY status")}
    if not c:
        return None
    new = con.execute("SELECT id, title, saved_at FROM docs WHERE status='saved' ORDER BY saved_at DESC LIMIT 1").fetchone()
    bits = [f"{c.get('saved', 0)} saved"] + ([f"{c['waiting']} being fetched"] if c.get("waiting") else []) + \
           ([f"{c['failed']} failed"] if c.get("failed") else [])
    if new:
        bits.append(f"newest: {kb._cut(new['title'], 60)} (doc {new['id']}, {day(new['saved_at'])})")
    return "DOCS: " + " · ".join(bits) + " · q doc ls · q doc search <words> (never paste a doc into the chat)"


def write_index(con):
    """docs/INDEX.md from the table: a copy to read or grep."""
    rows = [dict(r) for r in con.execute("SELECT * FROM docs WHERE status!='removed' ORDER BY COALESCE(saved_at, created_at) DESC, id DESC")]
    saved = [d for d in rows if d["status"] == "saved"]
    waiting = [d for d in rows if d["status"] == "waiting"]
    failed = [d for d in rows if d["status"] == "failed"]
    esc = (lambda s: str(s or "").replace("|", "\\|").replace("\n", " "))
    out = ["# Documents", "",
           f"Saved with `q doc` (#91). The queue is the truth (queue.db); this file is rewritten from it after every change, a copy to "
           f"read or grep. {len(saved)} doc{'s' if len(saved) != 1 else ''}" + (f" · {len(waiting)} being fetched" if waiting else "")
           + (f" · {len(failed)} failed" if failed else "") + ".", ""]
    if saved:
        out += ["| # | Saved | Title | Kind | Shared by | About | Words |", "|---|---|---|---|---|---|---|"]
        for d in saved:
            pages, tasks = _links(con, d["id"])
            about = " · ".join([p["name"] for p in pages] + [f"#{t}" for t in tasks])
            out.append(f"| {d['id']} | {time.strftime('%-d %b %Y', time.localtime(d['saved_at'] or d['created_at']))} | "
                       f"[{esc(d['title'])}]({d['path']}) | {label(d['kind'])} | {esc(d['shared_by'])} | {esc(about)} | {d['words'] or 0:,} |")
    if waiting:
        out += ["", "## Waiting", ""]
        for d in waiting:
            who = "the back office reads it" if d.get("why") in ("private", "scan", "no-pdftotext") else (d.get("why") or "")
            out.append(f"- {d['id']} {d['title']} ({label(d['kind'])}; {who}; since {time.strftime('%-d %b %H:%M', time.localtime(d['created_at']))})")
    if failed:
        out += ["", "## Failed", ""]
        for d in failed:
            out.append(f"- {d['id']} {d['title']} ({label(d['kind'])}): {d.get('why') or '?'}")
    idx = ddir() / "INDEX.md"
    try:  # a hand-made index (the folder before #91) is kept once, never overwritten unseen
        old = idx.read_text(errors="replace") if idx.is_file() else ""
    except OSError:
        old = ""
    if old.strip() and "Saved with `q doc`" not in old[:400]:
        keep = ddir() / ".removed" / "INDEX.hand-made.md"
        if not keep.exists():
            _write(keep, old)
    _write(idx, "\n".join(out) + "\n")
