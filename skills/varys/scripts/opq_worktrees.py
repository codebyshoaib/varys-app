"""opq_worktrees — finished work folders (git worktrees) are cleaned up (#52). No model.

  q worktrees [ls] [--json]            every linked worktree of the repos Varys works in: what would happen to it, and why
  q worktrees plan [--with <folder>]   a numbered list (and its page) of what can go now, for the operator to approve
  q worktrees apply <list> [--skip <folder>]   carry that list out; every check is made again just before each folder
  q worktrees log [-n 30]              what was removed or cleared: path, branch, commit, size, reason
  q worktrees restore <n>              put a removed folder back from line n of the log, at the same commit

A worktree is REMOVED only when all of it holds: Varys made it for a task (the gate's record, made/<task>.json), it is merged
into the repo's main, the task is finished (waiting at Done?, done or dropped) with its session closed, no task still at work
names the folder, no process is in it, nothing in it is uncommitted, untracked, locked or half done, no commit in it is held
by no branch, and every ignored file in it can be made again (a .env or data keeps the folder: `git worktree remove` would
delete those without a word; an ignored folder with no files in it doesn't count). Tool caches and a
Python environment (.venv, venv) can be, but only when every file in them is accounted for: see venv_left. Anything Varys
didn't make, a repo named in WORKTREE_LIST_ONLY and anything under .claude/worktrees is only ever listed.
Removing is `git worktree remove`, never --force. The branch stays, so a folder can come back.

When (the tick): every ten minutes the folders of finished tasks are checked for a merge, whoever made it (#102: on_merge): git
first, then one gh call for each GitHub repo that still has one waiting, none when nothing waits. Once a day the same rules
go over everything; build files (target/, node_modules/) of a closed task's folder go WORKTREE_DAYS after it closed and was
last touched, merged or not. A folder the operator put back is left alone for three days. A task that runs again gets its
removed folders back first (bring_back, from launch). Work in a repo with no remote is merged from a card: opq_merge.

Settings: WORKTREE_CLEAN off | list | on (list: nothing is touched) · WORKTREE_DAYS · and, in the file only,
  WORKTREE_MAIN       the branch work lands on where it isn't the default one: ~/app=develop,other=trunk
  WORKTREE_LIST_ONLY  words; a repo whose path or remote holds one is never touched
  WORKTREE_JUNK       more folders that are made again, by repo: app=test/out,app=tmp/shots
"""
from __future__ import annotations

import argparse
import base64
import csv
import datetime
import filecmp
import hashlib
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import opq

SCHEMA = """
CREATE TABLE IF NOT EXISTS worktree_log (
  id INTEGER PRIMARY KEY,
  at REAL NOT NULL,
  action TEXT NOT NULL,             -- removed | cleared | record (a record of a folder already gone)
  state TEXT NOT NULL DEFAULT 'started',  -- started | done | failed
  path TEXT NOT NULL, repo TEXT NOT NULL, branch TEXT, head TEXT,
  kb INTEGER NOT NULL DEFAULT 0,    -- what it freed
  reason TEXT, tasks TEXT, by_ TEXT, note TEXT,
  restored_at REAL,
  restored_by TEXT                  -- hand (q worktrees restore) | sent back (bring_back)
);
"""
CLOSE_GRACE = 3600          # build files of a task approved a moment ago stay: it may be sent back at once (#40: 11 minutes later)
DAY = 86400
RESTORE_KEEP = 3 * DAY      # a folder the operator put back isn't taken again for this long
MERGE_EVERY = 600           # how often finished tasks' folders are checked for a merge
PR_LIST = 100               # merged pull requests one gh call reads, the last changed first
OPEN_NOT = ("done", "dropped")
FINISHED = ("done_check", *OPEN_NOT)  # its work can be cleaned up once it is merged (#102)
MOUNTS = ("/media/", "/run/media/", "/mnt/", "/Volumes/")  # a folder "gone" from here may be a disk that isn't plugged in
SKIP_DIRS = {"node_modules", "target", "venv", "__pycache__"}
REPO_DEPTH = 4
LIST_MAX_AGE = 7 * DAY
WEEKLY_MAX = 10             # folders named in the weekly line, the largest first
# Ignored files that tools make again. dist and .next only beside a package.json. Any other ignored file keeps the folder.
JUNK_FILES = {".DS_Store", "tsconfig.tsbuildinfo", "next-env.d.ts"}
# Tool caches, and the files each tool writes in its own (#76). Any other file in one is somebody's, and keeps the folder.
# None: the tool's files have no fixed names, so only a PRIVATE one does.
_TAGS = r"\.gitignore|CACHEDIR\.TAG|"
CACHES = {"__pycache__": r"[^/]+\.(py[co](\.\d+)?|nb[ci])",
          ".pytest_cache": _TAGS + r"README\.md|v/[\w/-]+",
          ".mypy_cache": _TAGS + r"missing_stubs|\d[\d.]*/(.+\.(data|meta|meta_ex|err)\.(json|ff)|@plugins_snapshot\.json|cache(\.\d+)?\.db(-\w+)?)",
          ".ruff_cache": _TAGS + r"(content|\d[\w.+-]*)/[0-9a-f]+",
          ".turbo": None, ".parcel-cache": None}
# A Python environment, what it is made again from, and the files the tool that made it writes besides the packages' own.
VENVS = {".venv", "venv"}
VENV_FROM = re.compile(r"requirements[\w.-]*\.(txt|in)|pyproject\.toml|(uv|poetry|pdm|Pipfile)\.lock|pylock([.-][\w.-]+)?\.toml")
VENV_OWN = re.compile(r"pyvenv\.cfg|\.gitignore|CACHEDIR\.TAG|\.lock|(.+/)?site-packages/_virtualenv\.(py|pth)|"
                      r"(bin|Scripts)/((de)?activate(_this\.py|\.\w+)?|pydoc\.bat|pythonw?[\d.]*(\.exe)?)", re.I)
# An activate script is the usual place to paste a key: a variable it sets that no tool's script does.
ACTIVATE_SETS = re.compile(r"""^[ \t]*@?(?:(?:export|setenv|set(?:[ \t]+-\w+)*)[ \t]+["']?([A-Z][A-Z0-9_]*)\b|(?:\$env:)?([A-Z][A-Z0-9_]*)[ \t]*=)"""
                           r"""|environ\[["'](\w+)["']\][ \t]*=""", re.M)
ACTIVATE_OWN = re.compile(r"PATH|PS1|PROMPT|PYTHONHOME|VIRTUAL_ENV\w*|CURRENT_(DIR|PATH)|SCRIPT_PATH|T(CL|K)_LIBRARY|PKG_CONFIG_PATH")
NAMED = 5  # files named out of one cache or environment; the rest are counted
JUNK_JS = {"dist", ".next"}
BUILD = {"target": "Cargo.toml", "node_modules": "package.json"}
# never thrown away with a folder that is otherwise made again
PRIVATE = re.compile(r"(^\.env|\.env$|\.(pem|key|p12|pfx|sqlite3?|db|dump|csv|xlsx|parquet)$|credential|secret|^id_(rsa|ed25519|ecdsa))", re.I)


def ensure(con):
    con.executescript(SCHEMA)
    if "restored_by" not in {r["name"] for r in con.execute("PRAGMA table_info(worktree_log)")}:  # #102, a queue from before
        con.execute("ALTER TABLE worktree_log ADD COLUMN restored_by TEXT")


# ── git, read without taking its locks ────────────────────────────────────────────────────────

def _env(**more) -> dict:
    e = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    return {**e, "GIT_OPTIONAL_LOCKS": "0", "GIT_TERMINAL_PROMPT": "0", "LC_ALL": "C", **more}


def run_git(at, *args, timeout=60, env=None) -> subprocess.CompletedProcess:
    cmd = ["git", "--no-optional-locks", "-c", "core.fsmonitor=false", "-C", str(at), *args]
    try:
        return subprocess.run(cmd, capture_output=True, text=True, errors="surrogateescape", timeout=timeout, env=env or _env())
    except (OSError, subprocess.TimeoutExpired) as e:
        return subprocess.CompletedProcess(cmd, 255, "", f"{type(e).__name__}")


def git(at, *args, **kw) -> str | None:
    r = run_git(at, *args, **kw)
    return r.stdout.strip() if r.returncode == 0 else None


def worktrees_of(repo) -> list[dict]:
    """`git worktree list`, the main checkout first: {path, head, branch, detached, locked, bare}."""
    r = run_git(repo, "worktree", "list", "--porcelain", "-z")
    out, cur = [], {}
    if r.returncode != 0:
        return out
    for item in r.stdout.split("\0"):
        if not item:
            if cur:
                out.append(cur)
            cur = {}
            continue
        k, _, v = item.partition(" ")
        if k == "worktree":
            cur = {"path": v, "head": "", "branch": "", "detached": False, "locked": False, "bare": False}
        elif k == "HEAD":
            cur["head"] = v
        elif k == "branch":
            cur["branch"] = v.removeprefix("refs/heads/")
        elif k in ("detached", "bare", "locked"):
            cur[k] = True
    if cur:
        out.append(cur)
    return out


# ── settings ──────────────────────────────────────────────────────────────────────────────────

def mode(cfg: dict | None = None) -> str:
    m = str((cfg or opq.config()).get("WORKTREE_CLEAN") or "list").strip().lower()
    return m if m in ("off", "list", "on") else "list"  # a word it doesn't know never deletes anything


def days(cfg: dict | None = None) -> float:
    try:
        return max(1.0, float((cfg or opq.config()).get("WORKTREE_DAYS") or 3))
    except ValueError:
        return 3.0


def _names(repo: str, key: str) -> bool:
    """key names this repo: its folder's name, or its path."""
    return key == os.path.basename(repo) or os.path.realpath(os.path.expanduser(key)) == os.path.realpath(repo)


def _by_repo(repo: str, text: str) -> list[str]:
    return [v.strip() for k, _, v in (x.partition("=") for x in opq.csv(text)) if v.strip() and _names(repo, k.strip())]


def tilde(p: str) -> str:
    h = str(opq.HOME)
    return "~" + p[len(h):] if p == h or p.startswith(h + "/") else p


def size_text(kb: float) -> str:
    mb = kb / 1024
    return f"{mb / 1024:.1f} GB" if mb >= 1000 else f"{mb:.0f} MB" if mb >= 1 else "under 1 MB"


def _n(n: int, what: str) -> str:
    return f"{n} {what}{'' if n == 1 else 's'}"


# ── which repos, and which task made a worktree ───────────────────────────────────────────────

def made_records() -> dict[int, dict]:
    """The gate's records of `git worktree add` by task: {id: {"paths": […], "branches": […]}}. A session with no task
    number has no record here, so what it made is only listed."""
    out = {}
    for f in sorted((opq.STATE_DIR / "made").glob("*.json")):
        if not f.stem.isdigit():
            continue
        try:
            d = json.loads(f.read_text())
            out[int(f.stem)] = {"paths": [str(p) for p in d.get("paths", [])], "branches": [str(b) for b in d.get("branches", [])]}
        except (OSError, ValueError, AttributeError):
            continue
    return out


def makers(records: dict, main: str, w: dict) -> list[int]:
    """The tasks that made this worktree: by its path; else by its branch, where the recorded folder isn't there and either
    has the same name (moved since) or is <repo>/<branch> (an old misreading of `--orphan -b <branch> <path>`)."""
    ids = [t for t, r in records.items() if w["path"] in r["paths"]]
    if ids or not w["branch"]:
        return ids
    for t, r in records.items():
        for p in r["paths"]:
            if os.path.lexists(p):
                continue
            moved = w["branch"] in r["branches"] and os.path.basename(p) == os.path.basename(w["path"])
            if moved or ("-b" in r["branches"] and p == os.path.join(main, w["branch"])):
                ids.append(t)
                break
    return ids


def find_repos(con, records: dict | None = None) -> list[str]:
    """The main checkout of every repo under the workspaces' folders, the tasks' folders and the folders Varys made."""
    roots = [w["folder"] for w in opq.workspaces(con)]
    roots += [r["dir"] for r in con.execute("SELECT DISTINCT dir FROM tasks WHERE COALESCE(dir,'')!=''")]
    roots += [p for r in (records or {}).values() for p in r["paths"]]
    mains, seen = {}, set()

    def visit(d: str, depth: int):
        real = os.path.realpath(d)
        if real in seen:
            return
        seen.add(real)
        if os.path.lexists(os.path.join(d, ".git")):
            common = git(d, "rev-parse", "--path-format=absolute", "--git-common-dir")
            if common and common not in mains:
                ws = worktrees_of(d)
                if ws:
                    mains[common] = ws[0]["path"]
            return
        if depth <= 0:
            return
        try:
            kids = sorted(e.path for e in os.scandir(d) if e.is_dir(follow_symlinks=False)
                          and not e.name.startswith(".") and e.name not in SKIP_DIRS)
        except OSError:
            return
        for k in kids:
            visit(k, depth - 1)

    for r in roots:
        d = os.path.expanduser(str(r))
        top = git(d, "rev-parse", "--show-toplevel") if os.path.isdir(d) else None
        visit(top or d, REPO_DEPTH if os.path.isdir(d) else 0)
    return sorted(mains.values())


def closed_at(con, t) -> float:
    """When the task last became done or dropped (the operator's OK, not the worker's q done)."""
    r = con.execute("SELECT max(at) AS at FROM transitions WHERE task_id=? AND status IN ('done','dropped') "
                    "AND COALESCE(old_status,'') NOT IN ('done','dropped')", (t["id"],)).fetchone()
    return float((r["at"] if r else None) or t["finished_at"] or t["updated_at"])


# ── what is going on in it ────────────────────────────────────────────────────────────────────

def processes() -> list[tuple[int, list[str]]] | None:
    """(pid, the paths it is in, runs or was given) for every process this user can read; None: can't be told. A command's
    arguments don't count for this process and its parents (they name the folder being cleaned)."""
    mine, p = set(), os.getpid()
    proc = Path("/proc")
    if not (proc / "self" / "cwd").exists():
        r = None
        if shutil.which("lsof"):
            try:
                r = subprocess.run(["lsof", "-a", "-u", str(os.getuid()), "-d", "cwd,txt", "-Fpn"], capture_output=True, text=True, timeout=60)
            except (OSError, subprocess.TimeoutExpired):
                pass
        if r is None or not r.stdout:
            return None
        out, pid = [], 0
        for ln in r.stdout.splitlines():
            if ln[:1] == "p":
                pid = int(ln[1:])
                out.append((pid, []))
            elif ln[:1] == "n" and out:
                out[-1][1].append(ln[1:])
        return out
    while p > 1 and p not in mine:
        mine.add(p)
        try:
            p = int((proc / str(p) / "stat").read_text().rsplit(")", 1)[1].split()[1])
        except (OSError, ValueError, IndexError):
            break
    out = []
    for d in proc.iterdir():
        if not d.name.isdigit():
            continue
        paths = []
        for link in ("cwd", "exe"):
            try:
                paths.append(os.readlink(d / link).removesuffix(" (deleted)"))
            except OSError:
                pass
        if int(d.name) not in mine:
            try:
                paths += [a for a in (d / "cmdline").read_bytes().decode("utf-8", "replace").split("\0") if a.startswith("/")]
            except OSError:
                pass
        if paths:
            out.append((int(d.name), paths))
    return out


def _within(p: str, folder: str) -> bool:
    return p == folder or p.startswith(folder.rstrip("/") + "/")


def used_from_outside(path: str) -> str | None:
    """A command or a service of this user that points into the folder (an install that is only a link to its build)."""
    home = opq.HOME
    for d in (home / ".local/bin", home / "bin", home / ".cargo/bin"):
        try:
            for e in os.scandir(d):
                if e.is_symlink() and _within(os.path.realpath(e.path), path):
                    return f"the command {e.name} is a link into it"
        except OSError:
            continue
    pat = re.compile(re.escape(path) + r"(?![\w.-])")
    for d, glob in ((home / ".config/systemd/user", "*.*"), (home / "Library/LaunchAgents", "*.plist")):
        for f in d.glob(glob) if d.is_dir() else []:
            try:
                if f.is_file() and pat.search(f.read_text(errors="replace")):
                    return f"the service {f.name} runs from it"
            except OSError:
                continue
    return None


def status(path: str) -> list[tuple[str, str]] | None:
    """(XY, relative path) of everything changed, untracked or ignored; None when git can't say."""
    r = run_git(path, "status", "--porcelain=v1", "-z", "--untracked-files=normal", "--ignored=matching", "--ignore-submodules=none", timeout=120)
    if r.returncode != 0:
        return None
    out, items = [], r.stdout.split("\0")
    i = 0
    while i < len(items):
        it = items[i]
        i += 1
        if len(it) < 4:
            continue
        if it[0] in "RC" or it[1] in "RC":
            i += 1  # a rename's old name follows
        out.append((it[:2], it[3:]))
    return out


def _files(folder: str):
    """Every file under folder, relative to it, links left out (removing one takes the link only). What can't be read raises."""
    def stop(e):
        raise e
    for root, dirs, files in os.walk(folder, onerror=stop):
        dirs.sort()
        for n in sorted(files):
            full = os.path.join(root, n)
            if not os.path.islink(full):
                yield os.path.relpath(full, folder)


def _private(full: str) -> list[str]:
    """What in it (or itself, "") must never be thrown away."""
    if os.path.isdir(full):
        return [f for f in _files(full) if PRIVATE.search(os.path.basename(f))]
    return [""] if PRIVATE.search(os.path.basename(full)) else []


def cache_left(full: str) -> list[str]:
    """The files in a tool's cache that the tool didn't write."""
    shape = CACHES[os.path.basename(full)]
    if shape is None:
        return _private(full)
    bare = lambda f: "." not in os.path.basename(f) and PRIVATE.search(os.path.basename(f))  # noqa: E731 — id_rsa, not credentials.pyc
    return [f for f in _files(full) if not re.fullmatch(shape, f) or bare(f)]


def venv_left(full: str) -> list[str]:
    """The files in a Python environment that making it again wouldn't bring back. Names can't tell (every one holds a
    cacert.pem and a credentials.py), so each file must be in a package's RECORD at the size it says, with the same hash
    where the name looks private, or be one the environment's own tool writes."""
    files, record = list(_files(full)), {}
    for f in files:
        if f.endswith(".dist-info/RECORD"):
            site = os.path.dirname(os.path.dirname(f))
            with open(os.path.join(full, f), newline="", errors="surrogateescape") as fh:
                for r in csv.reader(fh):
                    if r:
                        record[os.path.normpath(os.path.join(site, r[0]))] = (r + ["", ""])[1:3]

    def known(f: str) -> bool:
        at = os.path.join(full, f)
        if f.endswith(".pyc"):
            return True
        if f in record:
            digest, size = record[f]
            if size and size != str(os.path.getsize(at)):
                return False
            return not PRIVATE.search(os.path.basename(f)) or _hash_is(at, digest)
        if not VENV_OWN.fullmatch(f):
            return False
        if "activate" in f.lower():
            sets = {x for m in ACTIVATE_SETS.finditer(Path(at).read_text(errors="replace")) for x in m.groups() if x}
            return all(x.startswith("_OLD_") or ACTIVATE_OWN.fullmatch(x) for x in sets)
        return True

    return [f for f in files if not known(f)]


def _hash_is(at: str, digest: str) -> bool:
    kind, _, want = digest.partition("=")
    if not want or kind not in hashlib.algorithms_guaranteed or kind.startswith("shake"):
        return False
    h = hashlib.new(kind, Path(at).read_bytes()).digest()
    return base64.urlsafe_b64encode(h).rstrip(b"=").decode() == want.rstrip("=")


def _no_files(full: str) -> bool:
    """A folder with nothing in it but folders, at any depth: no file, no link. One that can't all be read isn't."""
    def stop(e):
        raise e
    try:
        return not any(files or any(os.path.islink(os.path.join(root, d)) for d in dirs) for root, dirs, files in os.walk(full, onerror=stop))
    except OSError:
        return False


def _venv_beside(full: str) -> str | None:
    """Why this .venv can't be made again, or None: it is a real one and the project beside it says what goes in."""
    if not os.path.isfile(os.path.join(full, "pyvenv.cfg")):
        return "no pyvenv.cfg in it"
    beside = os.path.dirname(full)
    if not any(VENV_FROM.fullmatch(n) and os.path.isfile(os.path.join(beside, n)) for n in os.listdir(beside)):
        return "no requirements, pyproject or lock file beside it"
    return None


def _holder(path: str, rel: str) -> str | None:
    """The tool cache or Python environment rel is, or is in: git lists one file by file when the tool put a .gitignore in it."""
    parts = rel.split("/")
    for i, name in enumerate(parts):
        top = "/".join(parts[:i + 1])
        full = os.path.join(path, top)
        if os.path.isdir(full) and not os.path.islink(full) and \
                (name in CACHES or (name in VENVS and os.path.isfile(os.path.join(full, "pyvenv.cfg")))):
            return top
    return None


def sort_ignored(path: str, rels: list[str], junk: list[str]) -> tuple[list[str], list[str], list[dict]]:
    """The ignored things of a worktree: (build files: target/, node_modules/; what a tool makes again; what keeps the
    folder). The last are {"path", "in": the cache or environment it was found in, "note"}, every one of them."""
    builds, made, blocks, seen = [], [], [], set()
    for rel in (r.rstrip("/") for r in rels):
        top = _holder(path, rel) or rel
        if top in seen:
            continue
        seen.add(top)
        full, name = os.path.join(path, top), os.path.basename(top)
        if os.path.isdir(full) and not os.path.islink(full) and _no_files(full):
            continue  # #102: git lists an ignored folder even when nothing is in it
        beside, note, left = os.path.dirname(full), "", None  # left: what in it can't be made again; None: not known
        if os.path.islink(full):  # removing the folder takes the link, never what it points to
            if name in BUILD or (name in VENVS and not _venv_beside(full)):
                left = []
        elif name in BUILD and os.path.isdir(full) and os.path.isfile(os.path.join(beside, BUILD[name])):
            builds.append(top)
            continue
        elif name in (*CACHES, *VENVS) and os.path.isdir(full):
            try:
                note = (_venv_beside(full) or "") if name in VENVS else ""
                left = None if note else venv_left(full) if name in VENVS else cache_left(full)
            except (OSError, ValueError, csv.Error):
                note = "not all of it can be read"
        elif name in JUNK_FILES or name.endswith(".pyc"):
            left = []
        elif name in JUNK_JS and os.path.isfile(os.path.join(beside, "package.json")):
            left = _private(full)
        if left != [] and not os.path.islink(full) and any(_within(top, j.strip("/")) for j in junk):  # the settings file says so
            left = _private(full)
        if left == []:
            made.append(top)
        elif left is None:
            blocks.append({"path": top, "in": "", "note": note})
        else:
            blocks += [{"path": os.path.join(top, f) if f else top, "in": top if f else "", "note": ""} for f in left]
    return builds, made, blocks


def _shown(rel: str) -> str:
    """A file's name as it can be printed and kept in the queue, on one line."""
    return re.sub(r"[\x00-\x1f\x7f]", "?", rel.encode("utf-8", "surrogateescape").decode("utf-8", "replace"))


def name_blocks(blocks: list[dict]) -> list[str]:
    """Every one by name, but at most NAMED out of one cache or environment, then how many more it holds."""
    out, count = [], {}
    for b in blocks:
        n = count[b["in"]] = count.get(b["in"], 0) + 1
        if not b["in"] or n <= NAMED:
            out.append(_shown(b["path"]) + (f" ({b['note']})" if b["note"] else ""))
    return out + [f"{n - NAMED} more in {_shown(top)}" for top, n in count.items() if top and n > NAMED]


def short_blocks(blocks: list[dict]) -> str:
    names = [_shown(b["path"]) for b in blocks]
    return "holds " + (" and ".join(names) if len(names) < 3 else f"{names[0]}, {names[1]} and {len(names) - 2} more")


def disk_kb(path: str) -> int:
    try:
        r = subprocess.run(["du", "-sk", path], capture_output=True, text=True, timeout=120)
        return int(r.stdout.split()[0])
    except (OSError, ValueError, IndexError, subprocess.TimeoutExpired):
        return 0


def last_touched(path: str, gitdir: str | None, builds: list[str]) -> float:
    """The newest change to its files (not git's index, which a plain `git status` rewrites), its last commit or checkout,
    and its build folders' own top."""
    newest, skip = 0.0, {os.path.join(path, b) for b in builds}
    for root, dirs, files in os.walk(path):
        dirs[:] = [d for d in dirs if os.path.join(root, d) not in skip and d not in ("__pycache__", ".git")]
        for n in files + ["."]:
            if n == ".git":
                continue
            try:
                newest = max(newest, os.lstat(os.path.join(root, n)).st_mtime)
            except OSError:
                pass
    for b in skip:
        for p in [b, *(e.path for e in os.scandir(b))] if os.path.isdir(b) else []:
            try:
                newest = max(newest, os.lstat(p).st_mtime)
            except OSError:
                pass
    try:
        last = Path(gitdir or "/nonexistent", "logs", "HEAD").read_text(errors="replace").strip().splitlines()[-1]
        newest = max(newest, float(re.search(r"> (\d+) [+-]\d{4}", last)[1]))
    except (OSError, IndexError, TypeError):
        pass
    return newest


# ── is it merged? ─────────────────────────────────────────────────────────────────────────────

def main_ref(repo: str, cfg: dict) -> tuple[str, str, str]:
    """(the ref work has to be in, its short name, the origin's address or "")."""
    origin = git(repo, "remote", "get-url", "origin") or ""
    has = lambda ref: git(repo, "rev-parse", "-q", "--verify", ref + "^{commit}") is not None  # noqa: E731
    want = _by_repo(repo, str(cfg.get("WORKTREE_MAIN") or ""))
    names = want[:1] or (["main", "master"])
    if origin and not want:
        head = git(repo, "symbolic-ref", "-q", "refs/remotes/origin/HEAD")
        if head:
            names = [head.removeprefix("refs/remotes/origin/")]
    for n in names:
        for ref in ([f"refs/remotes/origin/{n}"] if origin else []) + ([f"refs/heads/{n}"] if want or not origin else []):
            if has(ref):
                return ref, n, origin
    return "", "", origin


def _slug(origin: str) -> str | None:
    m = re.search(r"github\.com[^/:]*[:/]([^/]+/[^/]+?)(?:\.git)?/?$", origin)
    return m[1] if m else None


class Hub:
    """GitHub's merged pull requests: one list a repo for one look, kept for the check just before a removal. What is settled
    for good is remembered in the queue: the PR that merged a commit, and the PRs known not to hold it."""

    def __init__(self, con, full: bool = True):
        self.con, self.full, self.lists = con, full, {}  # full: also ask by branch, for a PR older than the list

    def _gh(self, repo: str, *args) -> subprocess.CompletedProcess | None:
        try:
            return subprocess.run([os.environ.get("OPQ_GH") or "gh", *args], capture_output=True, text=True, timeout=30, cwd=repo, env=_env())
        except (OSError, subprocess.TimeoutExpired):
            return None

    def _prs(self, repo: str, slug: str, *more) -> list | None:
        r = self._gh(repo, "pr", "list", "--repo", slug, "--state", "merged", "--limit", str(PR_LIST), *more,
                     "--json", "number,headRefOid,headRefName,baseRefName")
        try:
            prs = json.loads(r.stdout) if r and r.returncode == 0 else None
        except ValueError:
            prs = None
        return [p for p in prs if isinstance(p, dict) and p.get("headRefOid")] if isinstance(prs, list) else None

    def recent(self, repo: str, slug: str) -> list | None:
        if slug not in self.lists:
            self.lists[slug] = self._prs(repo, slug, "--search", "sort:updated-desc")
        return self.lists[slug]

    def _kv(self, slug: str, head: str, into: str) -> tuple[str, dict]:
        key = f"wt_pr:{slug}:{into}:{head}"
        try:
            return key, json.loads(opq.kv_get(self.con, key) or "{}")
        except ValueError:
            return key, {}

    def known(self, origin: str, head: str, into: str) -> str | None:
        """"PR #7 is merged", when an earlier look found it. A merged PR stays merged, so it is never asked again."""
        slug = _slug(origin)
        return self._kv(slug, head, into)[1].get("hit") if slug else None

    def merged(self, repo: str, origin: str, branch: str, head: str, into: str) -> tuple[bool | None, str]:
        """A pull request merged into `into` whose last commit is head, or holds it (a later task's that carried it, or one
        updated on GitHub before the merge). None: GitHub couldn't be asked."""
        slug = _slug(origin)
        if not slug:
            return False, ""
        key, mem = self._kv(slug, head, into)
        if mem.get("hit"):
            return True, mem["hit"]
        prs = self.recent(repo, slug)
        if prs is None:
            return None, "GitHub couldn't be asked"
        hit, unsure = self._holds(repo, slug, branch, head, into, prs, mem)
        if not hit and self.full and branch and len(prs) >= PR_LIST:
            old = self._prs(repo, slug, "--head", branch)
            unsure = unsure or old is None
            hit, u = self._holds(repo, slug, branch, head, into, old or [], mem)
            unsure = unsure or u
        if hit:
            mem = {"hit": f"PR #{hit['number']} is merged"}
        if mem:
            opq.kv_set(self.con, key, json.dumps(mem))
        return (True, mem["hit"]) if hit else (None, "GitHub couldn't be asked") if unsure else (False, "")

    def _holds(self, repo, slug, branch, head, into, prs, mem) -> tuple[dict | None, bool]:
        """(the PR that holds head, whether some couldn't be asked about)."""
        prs = [p for p in prs if p.get("baseRefName") == into]
        hit = next((p for p in prs if p["headRefOid"] == head), None)
        if hit or not prs:
            return hit, False
        # one question for all of them: is head reachable from any of their last commits (those not on this computer are skipped)
        out = run_git(repo, "rev-list", "-1", "--ignore-missing", head, *(f"^{p['headRefOid']}" for p in prs))
        if out.returncode == 0 and not out.stdout.strip():
            hit = next((p for p in prs if run_git(repo, "merge-base", "--is-ancestor", head, p["headRefOid"]).returncode == 0), None)
            if hit:
                return hit, False
        unsure = False
        for p in [p for p in prs if branch and p.get("headRefName") == branch and p["headRefOid"] not in mem.get("not", [])]:
            if git(repo, "cat-file", "-e", p["headRefOid"] + "^{commit}") is not None:
                continue  # it is here, and git has just said no
            r = self._gh(repo, "api", f"repos/{slug}/compare/{head}...{p['headRefOid']}", "--jq", ".status")
            if r and r.returncode == 0 and r.stdout.strip() in ("ahead", "identical"):
                return p, False
            if r and (r.returncode == 0 or "HTTP 404" in r.stderr):  # GitHub doesn't know our commit, or it isn't in that PR
                mem["not"] = (mem.get("not", []) + [p["headRefOid"]])[-20:]
            else:
                unsure = True
        return None, unsure


def try_merge(repo: str, ref: str, head: str) -> tuple[str | None, list[str] | None]:
    """Merging head into ref, without touching any folder: (the files' tree, []), or (None, the files that conflict), or
    (None, None) when git can't say. What git writes to find out goes to a throwaway folder, not into the repo."""
    objects = git(repo, "rev-parse", "--path-format=absolute", "--git-path", "objects")
    if not objects:
        return None, None
    with tempfile.TemporaryDirectory(prefix="varys-wt-") as tmp:
        r = run_git(repo, "merge-tree", "--write-tree", "--name-only", "--no-messages", "-z", ref, head,
                    env=_env(GIT_OBJECT_DIRECTORY=tmp, GIT_ALTERNATE_OBJECT_DIRECTORIES=objects))
    got = [x for x in r.stdout.split("\0") if x.strip()]
    if r.returncode == 0 and got:
        return got[0].strip(), []
    return None, got[1:] if r.returncode == 1 and got else None


def merge_changes_nothing(repo: str, ref: str, head: str) -> bool:
    """Would merging head into ref leave ref's files as they are? (A squash merge, with no GitHub to ask.)"""
    tree = git(repo, "rev-parse", "-q", "--verify", ref + "^{tree}")
    return bool(tree) and try_merge(repo, ref, head)[0] == tree


def merged(repo: str, w: dict, cfg: dict, hub: Hub) -> tuple[bool, str]:
    ref, name, origin = main_ref(repo, cfg)
    if not ref:
        return False, "its main branch couldn't be found"
    if run_git(repo, "merge-base", "--is-ancestor", w["head"], ref).returncode == 0:
        return True, f"merged into {name}"
    if origin:
        ok, why = hub.merged(repo, origin, w["branch"], w["head"], name)
        if ok:
            return True, why
        if ok is None:
            return False, f"not in {name} as git sees it, and {why}"
    elif merge_changes_nothing(repo, ref, w["head"]):
        return True, f"its changes are all in {name}"
    n = git(repo, "rev-list", "--count", f"{ref}..{w['head']}")
    return False, f"{_n(int(n), 'commit')} not in {name}" if n else f"not in {name}"


# ── the verdict ───────────────────────────────────────────────────────────────────────────────

class Look:
    """What one scan knows beyond a single worktree: settings, records, tasks, processes."""

    def __init__(self, con, records=None, hub: Hub | None = None):
        self.con, self.cfg = con, opq.config()
        self.hub = hub or Hub(con)
        self.records = made_records() if records is None else records
        self.tasks = {t["id"]: t for t in con.execute("SELECT * FROM tasks")}
        self.allow = set()   # folders the operator adds to a list although they hold ignored files the main folder has too
        self._text, self._siblings, self._procs, self._open = None, {}, (), ()

    @property
    def procs(self):
        if self._procs == ():
            self._procs = processes()
        return self._procs

    def session_open(self, ts) -> str | None:
        """Why one of these tasks' sessions may still be at work, or None. A session works in the folder from outside it too."""
        if self._open == ():
            try:
                self._open = set(opq.open_sessions())
            except Exception:  # noqa: BLE001 — not known is not closed
                self._open = None
        if self._open is None:
            return "open sessions couldn't be read"
        for t in ts:
            if t["session"] in self._open or any(re.match(rf"[pq]{t['id']}-", n) for n in self._open):
                return f"#{t['id']}'s session is still open"
        return None

    def siblings(self, repo: str) -> dict[str, list[tuple[str, str]]]:
        """Each checkout of the repo that is there, with the untracked or ignored links in it and where they lead."""
        if repo not in self._siblings:
            self._siblings[repo] = {
                o["path"]: [(rel.rstrip("/"), os.path.realpath(os.path.join(o["path"], rel.rstrip("/")))) for _, rel in status(o["path"]) or []
                            if os.path.islink(os.path.join(o["path"], rel.rstrip("/")))]
                for o in worktrees_of(repo) if os.path.isdir(o["path"])}
        return self._siblings[repo]

    def open_text(self) -> dict[int, str]:
        """What each task still to finish says (its request, brief, plan and folder). The task running this command isn't asked: its
        own plan names every folder on the list."""
        if self._text is None:
            self._text = {}
            for t in self.tasks.values():
                if t["status"] in FINISHED or str(t["id"]) == (os.environ.get("OPQ_TASK") or ""):
                    continue
                bits = [str(t[k] or "") for k in ("title", "body", "brief", "resume_prompt", "dir")]
                try:
                    bits.append(Path(t["plan_path"]).read_text(errors="replace") if t["plan_path"] else "")
                except OSError:
                    pass
                self._text[t["id"]] = "\n".join(bits)
        return self._text

    def named_by(self, path: str) -> int | None:
        words = [re.escape(path), re.escape(tilde(path))]
        base = os.path.basename(path)
        if len(base) >= 8 and "-" in base:  # "app" or "base" alone could be anything
            words.append(re.escape(base))
        pat = re.compile(r"(?<![\w-])(?:" + "|".join(words) + r")(?![\w-])")
        return next((i for i, s in self.open_text().items() if pat.search(s)), None)


def list_only(repo: str, path: str, cfg: dict) -> str | None:
    if "/.claude/worktrees/" in path + "/":
        return "a tool made it"
    where = (repo + "\n" + path + "\n" + (git(repo, "remote", "-v") or "")).lower()
    word = next((x for x in opq.csv(str(cfg.get("WORKTREE_LIST_ONLY") or "")) if x.lower() in where), None)
    return f"a {word} repo" if word else None


def judge(look: Look, repo: str, w: dict, closed_for: float = CLOSE_GRACE, idle_for: float = 0, now: float | None = None) -> dict:
    """One worktree's verdict and its reason:
         remove   everything holds                 clear    only its build files (target/, node_modules/)
         keep     something would be lost, or it isn't merged; with wait=True: only its task, or time, is in the way
         list     not Varys's to touch             gone     a record of a folder that isn't there
    closed_for: seconds since its task closed; idle_for: seconds since anything in it changed; both for build files alone."""
    now = opq.now() if now is None else now
    path = w["path"]
    ids = makers(look.records, repo, w)
    v = {"path": path, "repo": repo, "branch": w["branch"], "head": w["head"], "detached": w["detached"], "tasks": ids,
         "verdict": "keep", "why": "", "wait": False, "builds": [], "junk": [], "blocks": [], "notes": []}

    def say(verdict, why, wait=False):
        v.update(verdict=verdict, why=why, wait=wait)
        return v

    hands_off = list_only(repo, path, look.cfg)
    if not os.path.lexists(path):
        v["safe"] = bool(ids) and not hands_off and not w["locked"] and not path.startswith(MOUNTS) and _held(repo, w["head"]) and \
            all(look.tasks.get(i) is not None and look.tasks[i]["status"] in OPEN_NOT for i in ids)
        return say("gone", "the folder is already gone")
    if hands_off or not ids:
        return say("list", hands_off or "Varys didn't make it for a task")
    if os.path.islink(path) or os.path.realpath(path) != path:
        return say("list", "reached through a link")
    # its task
    ts = [look.tasks.get(i) for i in ids]
    if any(t is None for t in ts):
        return say("list", "its task isn't in the queue any more")
    alive = next((t for t in ts if t["status"] not in FINISHED), None)
    if alive:
        return say("keep", f"#{alive['id']} is still open", wait=True)
    unsettled = next((t for t in ts if t["status"] not in OPEN_NOT), None)  # at Done?: only merged work goes
    named = look.named_by(path)
    if named:
        return say("keep", f"#{named} is open and names it", wait=True)
    still = look.session_open(ts)
    if still:
        return say("keep", still, wait=True)
    back = look.con.execute("SELECT max(restored_at) AS at FROM worktree_log WHERE path=? AND COALESCE(restored_by,'hand')='hand'",
                            (path,)).fetchone()["at"] or 0
    if now - back < RESTORE_KEEP:
        return say("keep", f"put back {opq.ago(back)} ago, so it is left alone for {RESTORE_KEEP // DAY} days", wait=True)
    if w["locked"]:
        return say("keep", "git has it locked")
    if look.procs is None:
        return say("keep", "running programs couldn't be read")
    pid = next((p for p, paths in look.procs if any(_within(x, path) for x in paths)), None)
    if pid:
        return say("keep", f"a program is running in it (process {pid})", wait=True)
    outside = used_from_outside(path)
    if outside:
        return say("keep", outside)
    # its files
    st = status(path)
    gitdir = git(path, "rev-parse", "--absolute-git-dir")
    if st is None or not gitdir or git(path, "rev-parse", "HEAD") != w["head"]:
        return say("keep", "git couldn't read it")
    for other, links in look.siblings(repo).items():
        if other != path and _within(other, path):
            return say("keep", f"another work folder is inside it ({os.path.basename(other)})")
        hit = next((rel for rel, to in links if other != path and _within(to, path)), None)
        if hit:
            return say("keep", f"{os.path.basename(other)} links to its {os.path.basename(hit)}")
    junk = _by_repo(repo, str(look.cfg.get("WORKTREE_JUNK") or ""))
    changed = [(xy, rel) for xy, rel in st if xy != "!!"]
    v["builds"], v["junk"], v["blocks"] = sort_ignored(path, [rel for xy, rel in st if xy == "!!"], junk)
    is_merged, how = merged(repo, w, look.cfg, look.hub)
    v["merged"] = is_merged
    block = None
    half = next((n for n in ("rebase-merge", "rebase-apply", "MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "BISECT_LOG")
                 if os.path.lexists(os.path.join(gitdir, n))), None)
    hidden = [ln for ln in (git(path, "ls-files", "-v") or "").splitlines() if ln[:1].islower() or ln[:1] == "S"]
    new = [rel for xy, rel in changed if xy == "??"]
    if half:
        block = "a merge or rebase is half done in it"
    elif not is_merged:
        block = how
    elif len(new) < len(changed):
        block = f"{_n(len(changed) - len(new), 'change')} not committed"
    elif new:
        block = f"{_n(len(new), 'file or folder')} never saved to git ({new[0].rstrip('/')})".replace("file or folders", "files or folders")
    elif hidden:
        block = f"git is told to ignore changes to {hidden[0][2:]}"
    elif not _held(repo, w["head"], branches=True):
        block = "its commit is on no branch"
    if not block and v["blocks"]:
        same = all(_same(os.path.join(path, b["path"]), os.path.join(repo, b["path"])) for b in v["blocks"])
        v["same"] = same
        names = ", ".join(name_blocks(v["blocks"]))
        if same and path in look.allow:
            v["notes"].append(f"{names}: the main folder has the same")
        else:
            block = f"{how}, but it holds {names}, which git ignores" + (" (the main folder has the same)" if same else "")
            v["short"] = short_blocks(v["blocks"])
    if not block:
        extra = [_shown(x) for x in v["junk"] if os.path.basename(x) in VENVS or any(_within(x, j.strip("/")) for j in junk)]
        if extra:
            v["notes"].append(f"{', '.join(extra)} {'goes' if len(extra) == 1 else 'go'} too")
        return say("remove", "; ".join([how, *v["notes"]]))
    v["notes"] = []
    if unsettled:
        return say("keep", block if is_merged else f"{block}; #{unsettled['id']} waits for your OK", wait=True)
    closed = max([closed_at(look.con, t) for t in ts] + [back])
    if now - closed < closed_for:
        return say("keep", block, wait=now - closed < CLOSE_GRACE)
    if v["builds"] and not half:
        idle = now - last_touched(path, gitdir, v["builds"])
        if idle >= idle_for:
            return say("clear", block)
        return say("keep", f"{block}; build files stay until it has been idle {idle_for / DAY:g} days")
    return say("keep", block)


def _held(repo: str, head: str, branches: bool = False) -> bool:
    """Some branch (or, unless branches, any ref) holds this commit, so git never throws it away."""
    refs = ["refs/heads", "refs/remotes"] + ([] if branches else ["refs/tags"])
    return bool(head.strip("0")) and bool(git(repo, "for-each-ref", "--count=1", "--contains", head, *refs))


def _same(a: str, b: str) -> bool:
    try:
        return os.path.isfile(a) and not os.path.islink(a) and os.path.isfile(b) and filecmp.cmp(a, b, shallow=False)
    except OSError:
        return False


def scan(con, closed_for: float = CLOSE_GRACE, idle_for: float = 0, only=None, sizes: bool = True, allow=(), look=None) -> list[dict]:
    """Every linked worktree with its verdict. only: these tasks' worktrees and nothing else."""
    look = look or Look(con)
    look.allow |= set(allow)
    records = look.records if only is None else {t: r for t, r in look.records.items() if t in only}
    if only is not None and not records:
        return []
    out = []
    for repo in find_repos(con, look.records) if only is None else _repos_near(con, records, look.records):
        for w in worktrees_of(repo)[1:]:
            if only is not None and not set(makers(look.records, repo, w)) & set(only):
                continue
            try:
                v = judge(look, repo, w, closed_for, idle_for)
            except Exception as e:  # noqa: BLE001 — one odd folder never stops the rest, and is never touched
                v = {**w, "repo": repo, "tasks": [], "verdict": "keep", "why": f"couldn't be checked ({type(e).__name__})", "wait": False,
                     "builds": [], "junk": [], "blocks": [], "notes": []}
            v["kb"] = v["frees"] = 0
            if sizes and v["verdict"] != "gone":
                v["kb"] = disk_kb(v["path"])
                v["frees"] = v["kb"] if v["verdict"] == "remove" else sum(disk_kb(os.path.join(v["path"], b)) for b in v["builds"]) \
                    if v["verdict"] == "clear" else 0
            out.append(v)
    return out


def _repos_near(con, records: dict, everything: dict) -> list[str]:
    """The repos of these records, from their own folders; the whole search only when a recorded folder isn't there."""
    mains, missing = set(), False
    for p in [p for r in records.values() for p in r["paths"]]:
        ws = worktrees_of(p) if os.path.isdir(p) else []
        if ws:
            mains.add(ws[0]["path"])
        else:
            missing = True
    return find_repos(con, everything) if missing else sorted(mains)


# ── doing it ──────────────────────────────────────────────────────────────────────────────────

def _log(con, v: dict, action: str, by: str) -> int:
    return con.execute("INSERT INTO worktree_log(at, action, path, repo, branch, head, kb, reason, tasks, by_, note) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                       (opq.now(), action, v["path"], v["repo"], v["branch"], v["head"], v.get("frees") or 0, v["why"],
                        "," + ",".join(str(i) for i in v["tasks"]) + ",", by, ", ".join(v["builds"]) if action == "cleared" else None)).lastrowid


def _finish(con, n: int, ok: bool, note: str | None = None, kb: int | None = None):
    con.execute("UPDATE worktree_log SET state=?, note=COALESCE(?, note), kb=COALESCE(?, kb) WHERE id=?",
                ("done" if ok else "failed", note, kb, n))


def carry_out(con, v: dict, by: str, closed_for: float = CLOSE_GRACE, idle_for: float = 0, allow=(), hub: Hub | None = None) -> tuple[bool, str]:
    """Do one verdict, after judging the folder again from nothing: (done, what happened). It must come out the same, at the
    same commit; a list approved as "remove" never turns into less careful work."""
    w = next((x for x in worktrees_of(v["repo"])[1:] if x["path"] == v["path"]), None)
    if w is None:
        return False, "it isn't there any more"
    look = Look(con, hub=hub)
    look.allow = set(allow)
    fresh = judge(look, v["repo"], w, closed_for, idle_for)
    if fresh["verdict"] != v["verdict"] or fresh["head"] != v["head"]:
        return False, f"left alone: {fresh['why'] if fresh['verdict'] != v['verdict'] else 'it has a new commit'}"
    fresh["frees"] = disk_kb(v["path"]) if v["verdict"] == "remove" else sum(disk_kb(os.path.join(v["path"], b)) for b in fresh["builds"])
    v.update(frees=fresh["frees"], builds=fresh["builds"], why=fresh["why"])
    if v["verdict"] == "remove":
        n = _log(con, fresh, "removed", by)
        r = run_git(v["repo"], "worktree", "remove", "--", v["path"], timeout=600)
        ok = r.returncode == 0 and not os.path.lexists(v["path"])
        why = "" if ok else (r.stderr.strip().splitlines() or ["the folder is still there"])[-1][:200]
        _finish(con, n, ok, why or None, None if ok else 0)
        return ok, f"removed (q worktrees restore {n})" if ok else f"git wouldn't remove it: {why}"
    if v["verdict"] == "clear":
        n, freed, kept = _log(con, fresh, "cleared", by), 0, []
        for rel in fresh["builds"]:
            full = os.path.join(v["path"], rel)
            if os.path.islink(full) or not os.path.isdir(full) or git(v["path"], "ls-files", "--", rel) != "" \
                    or run_git(v["path"], "check-ignore", "-q", "--", rel).returncode != 0:
                kept.append(rel)
                continue
            kb = disk_kb(full)
            shutil.rmtree(full, ignore_errors=True)
            if os.path.lexists(full):
                kept.append(rel)
            freed += max(0, kb - (disk_kb(full) if os.path.lexists(full) else 0))
        _finish(con, n, not kept, f"left: {', '.join(kept)}" if kept else None, freed)
        v["frees"] = freed
        return not kept, "build files cleared" if not kept else f"couldn't clear {', '.join(kept)}"
    return False, "nothing to do"


def drop_records(con, rows: list[dict], by: str) -> list[dict]:
    """Take git's records of folders already gone, only in a repo where every such record is safe to drop."""
    done = []
    for repo in sorted({v["repo"] for v in rows if v["verdict"] == "gone"}):
        gone = [v for v in rows if v["repo"] == repo and v["verdict"] == "gone"]
        if not all(v.get("safe") for v in gone):
            continue
        for v in gone:
            if os.path.lexists(v["path"]):
                continue
            n = _log(con, v, "record", by)
            r = run_git(repo, "worktree", "remove", "--", v["path"])  # of a missing folder: its record only
            _finish(con, n, r.returncode == 0, r.stderr.strip()[-200:] or None)
            if r.returncode == 0:
                done.append(v)
    return done


def tell_tasks(con, done: list[dict]):
    """One line on each task's timeline: "Removed 2 work folders", "52 MB freed; branches kept"."""
    by_task: dict[int, list[dict]] = {}
    for v in done:
        for t in v["tasks"]:
            by_task.setdefault(t, []).append(v)
    for t, vs in by_task.items():
        gone, built = [v for v in vs if v["verdict"] == "remove"], [v for v in vs if v["verdict"] == "clear"]
        if gone:
            opq.event(con, t, "worktree", f"Removed {_n(len(gone), 'work folder')}\n{size_text(sum(v['frees'] for v in gone))} freed; "
                      f"branch{'es' if len(gone) > 1 else ''} kept", "dispatcher")
        if built:
            opq.event(con, t, "worktree", f"Cleared build files\n{size_text(sum(v['frees'] for v in built))} freed; the next build makes them again",
                      "dispatcher")


def restore(con, n: int, by: str = "hand") -> tuple[bool, str]:
    """Put a removed folder back: on its branch when that is still at the same commit and free, else at the commit itself."""
    r = con.execute("SELECT * FROM worktree_log WHERE id=?", (int(n),)).fetchone()
    if not r or r["action"] != "removed" or r["state"] != "done":
        return False, f"line {n} of the log isn't a removed folder (q worktrees log)"
    if os.path.lexists(r["path"]):
        return False, f"{tilde(r['path'])} is there already"
    tip = git(r["repo"], "rev-parse", "-q", "--verify", f"refs/heads/{r['branch']}") if r["branch"] else None
    free = not any(w["branch"] == r["branch"] for w in worktrees_of(r["repo"]))
    note = ""
    if r["branch"] and tip == r["head"] and free:
        args = [r["path"], r["branch"]]
    elif r["branch"] and tip is None:
        args = ["-b", r["branch"], r["path"], r["head"]]
    else:
        args = ["--detach", r["path"], r["head"]]
        if r["branch"]:
            note = f"; not on {r['branch']}, which " + ("is checked out elsewhere" if not free else "has moved on")
    got = run_git(r["repo"], "worktree", "add", *args, timeout=300)
    if got.returncode != 0 or git(r["path"], "rev-parse", "HEAD") != r["head"]:
        return False, f"git couldn't put {tilde(r['path'])} back: {(got.stderr.strip().splitlines() or ['no reason given'])[-1][:200]}"
    con.execute("UPDATE worktree_log SET restored_at=?, restored_by=? WHERE id=?", (opq.now(), by, r["id"]))
    return True, f"{tilde(r['path'])} is back at {r['head'][:7]}{note}"


def bring_back(con, t, log=lambda s: None) -> int:
    """A task that runs again gets the folders that were removed after it finished. Called before its session starts."""
    n, bad = 0, []
    rows = con.execute("SELECT * FROM worktree_log WHERE action='removed' AND state='done' AND restored_at IS NULL AND tasks LIKE ? ORDER BY id",
                       (f"%,{int(t['id'])},%",)).fetchall()
    for r in {r["path"]: r for r in rows}.values():
        if os.path.lexists(r["path"]):
            continue
        ok, why = restore(con, r["id"], "sent back")
        log(f"#{t['id']} worktree: {why}")
        n += ok
        if not ok:
            bad.append(os.path.basename(r["path"]))
    if n:
        opq.event(con, t["id"], "worktree", f"Put back {_n(n, 'work folder')}\nit was removed when its work was merged", "dispatcher")
    if bad:
        opq.event(con, t["id"], "worktree", f"Couldn't put back {_n(len(bad), 'work folder')}\n{', '.join(bad)}: q worktrees log", "dispatcher")
    return n


def merged_note(con, t) -> str:
    """What a task that runs again is told about its work that is merged already, or "": which PR, so new work gets one of its own."""
    lines, cfg, hub = [], opq.config(), Hub(con)
    rows = {r["path"]: r for r in con.execute("SELECT * FROM worktree_log WHERE action='removed' AND state='done' AND restored_by='sent back' "
                                              "AND restored_at>? AND tasks LIKE ? ORDER BY id", (t["finished_at"] or 0, f"%,{int(t['id'])},%"))}
    for p in dict.fromkeys([*rows, *made_records().get(t["id"], {}).get("paths", [])]):
        ws = worktrees_of(p) if os.path.isdir(p) else []
        w = next((x for x in ws[1:] if x["path"] == p), None)
        if not w or (p in rows and rows[p]["head"] != w["head"]):
            continue
        why = rows[p]["reason"].split("; ")[0] if p in rows else None
        if not why:
            _, name, origin = main_ref(ws[0]["path"], cfg)
            why = hub.known(origin, w["head"], name)
        if why:
            lines.append(f"- {tilde(p)}{' on ' + w['branch'] if w['branch'] else ''}: {why}" + (" (the folder was removed then, and is back at the same commit)" if p in rows else ""))
    if not lines:
        return ""
    return ("\n\nWork of yours that is merged already:\n" + "\n".join(lines) + "\nSo put new work on a new branch cut from the up-to-date main branch, "
            "and in a new PR where the repo has them: a merged one takes no more commits. A folder that was put back has no .venv or node_modules; install them again.")


# ── the tick ──────────────────────────────────────────────────────────────────────────────────

def _waiting(look: Look) -> list[tuple[str, dict]]:
    """(repo, worktree) of every folder of a finished task that is there and Varys may touch. Only the recorded places: one
    moved by hand is the daily check's."""
    out, seen = [], set()
    for tid, r in look.records.items():
        t = look.tasks.get(tid)
        if t is None or t["status"] not in FINISHED:
            continue
        for p in r["paths"]:
            if p in seen or not os.path.isdir(p):
                continue
            seen.add(p)
            ws = worktrees_of(p)
            w = next((x for x in ws[1:] if x["path"] == p), None)
            if w and not list_only(ws[0]["path"], p, look.cfg):
                out.append((ws[0]["path"], w))
    return out


def on_merge(con, by: str = "on merge") -> list[str]:
    """#102: the folders whose work is merged go, whoever merged it and whether or not the task has its OK yet."""
    if mode() != "on":
        return []
    look, out, done = Look(con, hub=Hub(con, full=False)), [], []
    for repo, w in _waiting(look):
        try:
            if not merged(repo, w, look.cfg, look.hub)[0]:
                continue
            v = judge(look, repo, w)
            if v["verdict"] != "remove":
                continue
            ok, why = carry_out(con, v, by, hub=look.hub)
        except Exception as e:  # noqa: BLE001 — one odd folder never stops the rest, and is never touched
            out.append(f"{tilde(w['path'])}: left alone: {type(e).__name__}: {e}")
            continue
        out.append(f"{tilde(v['path'])}: {why}")
        done += [v] if ok else []
    tell_tasks(con, done)
    return out


def sweep(con, by: str = "daily check") -> tuple[list[str], list[dict]]:
    """The daily check: (log lines, every worktree with its verdict as it stands afterwards)."""
    wait = days() * DAY
    look = Look(con)
    rows, out, done = scan(con, closed_for=wait, idle_for=wait, look=look), [], []
    if mode() == "on":
        for v in rows:
            if v["verdict"] not in ("remove", "clear"):
                continue
            ok, why = carry_out(con, v, by, wait, wait, hub=look.hub)
            out.append(f"{tilde(v['path'])}: {why}")
            if ok:
                done.append(v)
                v["kb"] = max(0, v["kb"] - v["frees"])  # what it still takes, for the weekly line
        for v in drop_records(con, rows, by):
            out.append(f"{tilde(v['path'])}: dropped the record of a folder already gone")
        tell_tasks(con, done)
    gone = {v["path"] for v in done if v["verdict"] == "remove"}
    return out, [v for v in rows if v["path"] not in gone]


def weekly_line(rows: list[dict], m: str) -> str | None:
    """Once a week, one line for the operator: which finished folders are still there, and what keeps each."""
    kept = sorted((v for v in rows if v["verdict"] in ("keep", "clear") and not v["wait"]), key=lambda v: -v["kb"])
    could = [v for v in rows if v["verdict"] in ("remove", "clear")]
    bits = []
    if m == "list" and could:
        bits.append(f"{_n(len(could), 'finished work folder')} could be cleaned up, {size_text(sum(v['frees'] for v in could))}: q worktrees plan "
                    "(the setting is List only).")
    if kept:
        each = "; ".join(f"{_shown(os.path.basename(v['path']))} ({v.get('short') or v['why']})" for v in kept[:WEEKLY_MAX])
        more = f"; and {len(kept) - WEEKLY_MAX} more" if len(kept) > WEEKLY_MAX else ""
        bits.append(f"{_n(len(kept), 'finished work folder')} {'is' if len(kept) == 1 else 'are'} kept, {size_text(sum(v['kb'] for v in kept))}: {each}{more}.")
    return " ".join(bits + ["More: q worktrees"]) if bits else None


def tick(con, dry: bool = False) -> list[str]:
    m = mode()
    if dry or m == "off":
        return []
    out, now = [], opq.now()
    if now - float(opq.kv_get(con, "worktrees_merge_at") or 0) >= MERGE_EVERY:
        opq.kv_set(con, "worktrees_merge_at", now)
        out += on_merge(con)
    if now - float(opq.kv_get(con, "worktrees_daily_at") or 0) >= DAY:
        opq.kv_set(con, "worktrees_daily_at", now)
        lines, rows = sweep(con)
        out += lines
        week = opq.kv_get(con, "worktrees_weekly_at")
        if week is None:
            opq.kv_set(con, "worktrees_weekly_at", now)
        elif now - float(week) >= 7 * DAY:
            opq.kv_set(con, "worktrees_weekly_at", now)
            text = weekly_line(rows, m)
            if text:
                con.execute("UPDATE messages SET delivered_at=?, via='replaced by a newer one' WHERE kind='worktrees' AND delivered_at IS NULL", (now,))
                opq.front_add(con, text, source="worktrees", kind="worktrees")
    return [f"worktrees: {x}" for x in out]


# ── the list the operator approves ────────────────────────────────────────────────────────────

GROUPS = [
    ("remove", "Remove", "Task finished, work already in the repo's main branch, nothing unsaved. Python environments "
     "and tool caches go with it. The branch stays, so any folder can be put back."),
    ("clear", "Clear build files, keep the folder", "Only target/ and node_modules/. The next build makes them again, so that one build is slower."),
    ("wait", "Not yet", "Its task is still open or has only just closed, another open task names it, a session or program is still in it, or you put it back."),
    ("keep", "Keep", "Not merged, or something in it would be lost."),
    ("list", "Never touched, only listed", "Made by a tool, by someone else, or in a repo that is off limits."),
    ("gone", "Leftover records", "Git still lists these folders; they are already gone and take no space."),
]


def group_of(v: dict) -> str:
    return "wait" if v["verdict"] == "keep" and v["wait"] else v["verdict"]


def _grouped(rows: list[dict]):
    for key, title, about in GROUPS:
        vs = sorted((v for v in rows if group_of(v) == key), key=lambda v: (-v["kb"], v["path"]))
        if vs:
            yield key, title, about, vs


def lists_dir() -> Path:
    return opq.DATA_DIR / "worktrees"


def page(rows: list[dict], n: int) -> str:
    e = html.escape
    acts = [v for v in rows if v["verdict"] in ("remove", "clear")]
    out = [PAGE_HEAD, f"<h1>Work folder clean-up: list {n}</h1><p class=mu>Made {datetime.datetime.now():%d %b %H:%M} by reading only. "
           "Nothing on it has been touched yet; every check is made again just before each folder.</p>",
           f"<div class=ask><b>Frees about {size_text(sum(v['frees'] for v in acts))}</b>: remove {_n(sum(v['verdict'] == 'remove' for v in acts), 'finished folder')}, "
           f"clear build files in {sum(v['verdict'] == 'clear' for v in acts)} more. Approve it on the task's card.</div>"]
    for key, title, about, vs in _grouped(rows):
        frees = key in ("remove", "clear")
        out.append(f"<h2>{title}: {len(vs)}</h2><p class=mu>{e(about)}</p><div class=scroll><table><thead><tr><th>Folder<th>Task<th class=s>Size"
                   + ("<th class=s>Frees" if frees else "") + "<th>Why</thead><tbody>")
        for v in vs:
            why = ("safe to drop" if v.get("safe") else "stays") if key == "gone" else v["why"]
            out.append(f"<tr><td class=n>{e(tilde(v['path']))}<td>{' '.join(f'#{i}' for i in v['tasks'])}<td class=s>{size_text(v['kb']) if key != 'gone' else '–'}"
                       + (f"<td class=s><b>{size_text(v['frees'])}</b>" if frees else "") + f"<td class=w>{e(why)}")
        out.append("</table></div>")
    return "".join(out) + "</main></html>"


PAGE_HEAD = """<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1"><title>Work folder clean-up</title><style>
:root{--bg:#F4F6F5;--sf:#fff;--ink:#0E1F19;--mu:#59645F;--ln:#D5DDD9;--sg:#FFD23F}
@media(prefers-color-scheme:dark){:root{--bg:#121315;--sf:#17181B;--ink:#D7D9DC;--mu:#9A9EA4;--ln:#2A2C30}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:13px/20px "JetBrains Mono",ui-monospace,Menlo,monospace}
main{max-width:1000px;margin:auto;padding:32px 20px 64px}h1{font:700 24px/30px "Bricolage Grotesque",Inter,system-ui,sans-serif;margin:0 0 8px}
h2{font-size:14px;margin:32px 0 4px}p{margin:4px 0 12px;max-width:72ch}.mu{color:var(--mu)}.ask{border-left:4px solid var(--sg);background:var(--sf);padding:14px 16px;border-radius:6px;margin:20px 0}
.scroll{overflow-x:auto;border:1px solid var(--ln);border-radius:6px;background:var(--sf)}table{border-collapse:collapse;width:100%}
th,td{text-align:left;padding:6px 12px;border-top:1px solid var(--ln);vertical-align:top}thead th{border-top:0;color:var(--mu);font-weight:400}
.s{text-align:right;white-space:nowrap;font-variant-numeric:tabular-nums}.n{white-space:nowrap}.w{min-width:220px}</style><main>
"""


def text(rows: list[dict]) -> str:
    out = []
    for key, title, _, vs in _grouped(rows):
        out.append(f"{title} ({len(vs)}" + (f", {size_text(sum(v['kb'] for v in vs))}" if key != "gone" else "") + ")")
        for v in vs:
            size = "–" if key == "gone" else size_text(v["frees"] if key in ("remove", "clear") else v["kb"])
            why = v["why"] if key != "gone" else "safe to drop" if v.get("safe") else "stays"
            out.append(f"  {size:>10}  {tilde(v['path'])}  {' '.join(f'#{i}' for i in v['tasks'])}  {why}")
    return "\n".join(out) or "no work folders besides the main ones"


def _pick(rows: list[dict], names: list[str], what: str) -> set[str]:
    out = set()
    for name in names:
        full = os.path.realpath(os.path.expanduser(name))
        hit = [v["path"] for v in rows if v["path"] == full or os.path.basename(v["path"]) == name]
        if len(hit) != 1:
            raise SystemExit(f"q worktrees {what}: {'no' if not hit else 'more than one'} work folder is called {name}")
        out.add(hit[0])
    return out


def make_plan(con, with_: list[str]) -> tuple[int, list[dict], Path]:
    rows = scan(con)
    allow = _pick(rows, with_, "plan --with") if with_ else set()
    if allow:
        rows = scan(con, allow=allow)
        left = [v for v in rows if v["path"] in allow and v["verdict"] != "remove"]
        if left:
            raise SystemExit(f"q worktrees plan: {os.path.basename(left[0]['path'])} can't be added: {left[0]['why']}. Only a folder kept for "
                             "ignored files that the main folder has too can be.")
    d = lists_dir()
    d.mkdir(parents=True, exist_ok=True)
    n = max([int(f.stem) for f in d.glob("*.json") if f.stem.isdigit()] or [0]) + 1
    (d / f"{n}.json").write_text(json.dumps({"n": n, "at": opq.now(), "allow": sorted(allow), "items": rows}, indent=1))
    f = d / f"{n}.html"
    f.write_text(page(rows, n))
    return n, rows, f


def apply_list(con, n: int, skip: list[str]) -> int:
    try:
        d = json.loads((lists_dir() / f"{int(n)}.json").read_text())
    except (OSError, ValueError):
        raise SystemExit(f"q worktrees apply: there is no list {n} (q worktrees plan makes one)")
    if opq.now() - d["at"] > LIST_MAX_AGE:
        raise SystemExit(f"q worktrees apply: list {n} is over a week old; make a new one with q worktrees plan")
    leave = _pick(d["items"], skip, "apply --skip") if skip else set()
    done, missed, hub = [], 0, Hub(con)
    for v in d["items"]:
        if v["verdict"] not in ("remove", "clear") or v["path"] in leave:
            continue
        try:
            ok, why = carry_out(con, v, f"list {n}", allow=d.get("allow") or (), hub=hub)
        except Exception as e:  # noqa: BLE001 — one odd folder never stops the rest
            ok, why = False, f"left alone: {type(e).__name__}: {e}"
        print(f"{'ok  ' if ok else 'left'}  {size_text(v['frees']) if ok else '':>10}  {tilde(v['path'])}: {why}")
        done += [v] if ok else []
        missed += not ok
    listed = {v["path"] for v in d["items"] if v["verdict"] == "gone" and v.get("safe") and v["path"] not in leave}
    if listed:
        now_gone = scan(con, sizes=False)
        for v in drop_records(con, [x for x in now_gone if x["verdict"] == "gone" and (x["path"] in listed or not x.get("safe"))], f"list {n}"):
            print(f"ok    {'':>10}  {tilde(v['path'])}: record dropped")
    tell_tasks(con, done)
    print(f"freed {size_text(sum(v['frees'] for v in done))}: {_n(sum(v['verdict'] == 'remove' for v in done), 'folder')} removed, build files cleared in "
          f"{sum(v['verdict'] == 'clear' for v in done)}" + (f"; {missed} left alone" if missed else ""))
    return 0


def main(argv: list[str], con=None) -> int:
    p = argparse.ArgumentParser(prog="q worktrees", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="act")
    s = sub.add_parser("ls"); s.add_argument("--json", action="store_true")
    s = sub.add_parser("plan"); s.add_argument("--with", dest="with_", action="append", default=[], metavar="FOLDER")
    s = sub.add_parser("apply"); s.add_argument("n", type=int); s.add_argument("--skip", action="append", default=[], metavar="FOLDER")
    s = sub.add_parser("log"); s.add_argument("-n", type=int, default=30)
    s = sub.add_parser("restore"); s.add_argument("n", type=int)
    a = p.parse_args(argv or ["ls"])
    con = con or opq.db()
    if a.act == "ls":
        rows = scan(con)
        print(json.dumps(rows, indent=1) if a.json else text(rows))
    elif a.act == "plan":
        n, rows, f = make_plan(con, a.with_)
        print(text(rows))
        acts = [v for v in rows if v["verdict"] in ("remove", "clear")]
        print(f"\nlist {n}: frees about {size_text(sum(v['frees'] for v in acts))}. Nothing is touched until the operator approves: q worktrees apply {n}")
        if os.environ.get("OPQ_TASK"):
            import opq_pages
            rec = opq_pages.add_page(con, int(os.environ["OPQ_TASK"]), f, f"Work folder clean-up: list {n}", "worktree-list")
            print(f"its page is on #{os.environ['OPQ_TASK']}: page:{rec['slug']}")
        else:
            print(f"its page: {f}")
    elif a.act == "apply":
        return apply_list(con, a.n, a.skip)
    elif a.act == "log":
        for r in con.execute("SELECT * FROM worktree_log ORDER BY id DESC LIMIT ?", (a.n,)).fetchall()[::-1]:
            what = {"removed": "removed", "cleared": "build files", "record": "old record"}[r["action"]] + ("" if r["state"] == "done" else f" ({r['state']})")
            tail = ("put back " + time.strftime("%d %b %H:%M", time.localtime(r["restored_at"])) if r["restored_at"]
                    else f"q worktrees restore {r['id']}" if r["action"] == "removed" and r["state"] == "done" else r["note"] or "")
            print(f"{r['id']:>4}  {time.strftime('%d %b %H:%M', time.localtime(r['at']))}  {size_text(r['kb']):>10}  {what:12} {tilde(r['path'])}  "
                  f"{r['branch'] or 'no branch'} {(r['head'] or '')[:7]}  {r['reason']}  [{r['by_']}]  {tail}")
    elif a.act == "restore":
        ok, why = restore(con, a.n)
        print(why if ok else f"q worktrees restore: {why}", file=sys.stdout if ok else sys.stderr)
        return 0 if ok else 1
    return 0
