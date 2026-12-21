"""Pages that open here (#134).

A page only the
operator reads (mockups, a report with screenshots, a review) is copied into the task's own folder,
DATA_DIR/work/<id>/pages/<slug>/, and the dashboard serves it from this computer: instant, no publisher, up to
PAGES_MAX. `q artifact` stays for pages shared with people (the pane's "share on claude.ai…" runs it).

Safety: godfather-ui serves only files under a task's pages folder, by a checked path (no "..", no dot-files, no
symlinks), and an HTML or SVG page goes out with `Content-Security-Policy: sandbox allow-scripts …` and no
allow-same-origin, so it runs in an opaque origin: it can't read the dashboard's token or state, or post an action.
The pane frames it with the same sandbox. `q page` records it as a `page` event (the task's Made list reads them).
"""
from __future__ import annotations

import json
import re
import shutil
import time
from pathlib import Path

import opq

PAGES_MAX = 20 * 1024 * 1024  # a page with its pictures, at most
PAGE_TYPES = {
    ".html": "text/html; charset=utf-8", ".htm": "text/html; charset=utf-8", ".md": "text/markdown; charset=utf-8",
    ".txt": "text/plain; charset=utf-8", ".csv": "text/csv; charset=utf-8", ".json": "application/json",
    ".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8",
    ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif", ".webp": "image/webp",
    ".svg": "image/svg+xml", ".pdf": "application/pdf", ".mp4": "video/mp4", ".webm": "video/webm",
    ".woff": "font/woff", ".woff2": "font/woff2",
}
ACTIVE = {".html", ".htm", ".svg"}  # served sandboxed: they can run scripts
ENTRY_ORDER = (".html", ".htm", ".md", ".pdf", ".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg")
SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{0,59}$")
# The header an HTML or SVG page is served with: its own opaque origin (no allow-same-origin), scripts and links
# to new tabs allowed, nothing it can send back to this computer (connect-src, form-action), framed only by the
# dashboard.
CSP = ("sandbox allow-scripts allow-popups allow-popups-to-escape-sandbox; default-src 'self' https: data: blob: 'unsafe-inline' "
       "'unsafe-eval'; connect-src 'none'; form-action 'none'; frame-ancestors 'self'")


def pages_dir(tid) -> Path:
    return opq.DATA_DIR / "work" / str(int(tid)) / "pages"


def slugify(title: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (title or "").lower()).strip("-")[:48].strip("-")
    return s or "page"


def _files(src: Path) -> list[tuple[Path, str]]:
    """(file, its path inside the page) for a file or a folder: regular files only, no dot-files, no symlinks."""
    if src.is_symlink():
        raise ValueError(f"{src.name} is a symlink: give the file or folder itself")
    if src.is_file():
        return [(src, src.name)]
    if not src.is_dir():
        raise ValueError(f"no file or folder at {src}")
    out = []
    for p in sorted(src.rglob("*")):
        rel = p.relative_to(src)
        if any(part.startswith(".") for part in rel.parts) or p.is_symlink():
            continue
        if p.is_file():
            out.append((p, rel.as_posix()))
    if not out:
        raise ValueError(f"{src} has no files")
    return out


def _entry(names: list[str]) -> str:
    low = {n.lower(): n for n in names}
    for n in ("index.html", "index.htm", "index.md", "readme.md"):
        if n in low:
            return low[n]
    for ext in ENTRY_ORDER:
        top = sorted(n for n in names if n.lower().endswith(ext) and "/" not in n)
        anywhere = sorted(n for n in names if n.lower().endswith(ext))
        if top or anywhere:
            return (top or anywhere)[0]
    return sorted(names)[0]


def page_title(path: Path) -> str:
    if path.suffix.lower() in (".html", ".htm", ".md"):
        head = path.read_text(errors="replace")[:8192]
        m = re.search(r"<title[^>]*>(.*?)</title>", head, re.I | re.S) or re.search(r"^#\s+(.+)$", head, re.M)
        if m:
            return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", m.group(1))).strip()[:80]
    return path.stem.replace("-", " ").replace("_", " ")[:80]


def add_page(con, tid, src, title: str | None = None, slug: str | None = None, who: str | None = None) -> dict:
    """Copy a file or a folder in as one of the task's pages (the same slug again replaces it). ValueError says why not."""
    t = opq.get_task(con, tid)
    src = Path(src).expanduser()
    files = _files(src.absolute())
    total = sum(f.stat().st_size for f, _ in files)
    if total > PAGES_MAX:
        raise ValueError(f"{src.name} is {total / 1048576:.1f} MB; a page is {PAGES_MAX // 1048576} MB at most "
                         "(shrink the pictures, or split it into pages)")
    bad = opq.token_in_files(f for f, _ in files)
    if bad:  # #163: an account's token never goes into a page
        raise ValueError(f"{Path(bad).name} holds what looks like a Claude token (sk-ant-…): take it out first")
    names = [n for _, n in files]
    entry = _entry(names)
    title = re.sub(r"\s+", " ", (title or "").strip())[:80] or page_title(dict(zip(names, [f for f, _ in files]))[entry])
    slug = (slug or "").strip().lower() or slugify(title)
    if not SLUG.match(slug):
        raise ValueError("a page's name is lower-case letters, digits and -")
    base = pages_dir(t["id"])
    base.mkdir(parents=True, exist_ok=True)
    tmp = base / f".new-{slug}-{int(time.time() * 1000)}"
    try:
        for f, rel in files:
            dest = tmp / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(f, dest)
        final = base / slug
        if final.exists():
            old = base / f".old-{slug}-{int(time.time() * 1000)}"
            final.rename(old)
            tmp.rename(final)
            shutil.rmtree(old, ignore_errors=True)
        else:
            tmp.rename(final)
    finally:
        if tmp.exists():
            shutil.rmtree(tmp, ignore_errors=True)
    rec = {"slug": slug, "title": title, "entry": entry, "files": len(files), "bytes": total}
    opq.event(con, t["id"], "page", json.dumps(rec), who)
    return rec


def task_pages(con, tid) -> list[dict]:
    """The task's pages, newest record per slug, in the order they were first made; only those still on disk."""
    out: dict = {}
    for e in con.execute("SELECT at, text FROM events WHERE task_id=? AND kind='page' ORDER BY id", (int(tid),)):
        try:
            d = json.loads(e["text"] or "{}")
        except ValueError:
            continue
        if isinstance(d, dict) and SLUG.match(str(d.get("slug") or "")):
            out[d["slug"]] = {**out.get(d["slug"], {}), **d, "at": e["at"]}
    base = pages_dir(tid)
    return [p for p in out.values() if (base / p["slug"]).is_dir()]


def page_url(tid, p: dict) -> str:
    return f"/pages/{int(tid)}/{p['slug']}/{p['entry']}"


def page_file(tid: str, slug: str, rel: str) -> tuple[Path, str, bool] | None:
    """(file, content type, active) for a request /pages/<tid>/<slug>/<rel>, or None: only a regular file inside that
    task's page folder, by a path with no "..", no dot-file and no symlink on the way."""
    if not str(tid).isdigit() or not SLUG.match(slug or ""):
        return None
    parts = [x for x in (rel or "").split("/")]
    if not parts or any(x in ("", ".", "..") or x.startswith(".") or "\\" in x or "\x00" in x for x in parts):
        return None
    base = (pages_dir(tid) / slug)
    p = base
    for x in parts:
        p = p / x
        if p.is_symlink():
            return None
    try:
        real, root = p.resolve(strict=True), base.resolve(strict=True)
    except (OSError, RuntimeError):
        return None
    if root not in real.parents or not real.is_file():
        return None
    ext = real.suffix.lower()
    return real, PAGE_TYPES.get(ext, "application/octet-stream"), ext in ACTIVE
