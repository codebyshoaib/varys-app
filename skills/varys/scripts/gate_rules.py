"""gate_rules — what an unattended Claude session may do on its own, and what only the operator decides.

classify(tool_name, tool_input, cwd) -> Verdict(decision, category, reason)
  decision "operator"  only the operator decides: production, things sent to people, money,
                       credentials, deleting what this run didn't make, machine-wide changes
           "unsure"    couldn't be checked (e.g. an rm whose targets are shell variables);
                       the agent is told to restate it so it can be checked
           "allow"     fine to do unattended

Pure functions plus read-only git/gh look-ups, so it's testable with a table of commands
(tests/test_gate.py). The hook that uses it is q-gate.
"""
from __future__ import annotations

import fnmatch
import glob
import json
import os
import re
import shlex
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

HOME = str(Path.home())
FRESH_SECS = 6 * 3600          # a file changed this recently counts as made by this run
OLD_SECS = 24 * 3600           # a directory holding anything older than this isn't "just made"
WALK_LIMIT = 3000

PROTECTED_BRANCHES = {"main", "master", "production", "prod", "live", "develop"}


def _settings() -> dict:
    """The queue's settings (opq.config(): ~/.config/varys/config), or {} when they can't be read."""
    try:
        import sys
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import opq
        c = dict(opq.DEFAULTS)  # read afresh: OPQ_CONFIG may have changed since opq was imported
        c.update(opq._read_kv(Path(os.environ.get("OPQ_CONFIG") or opq.CONFIG_FILE)))
        return c
    except Exception:  # noqa: BLE001 — the gate must still answer
        return {}


_CFG = _settings()


def _csv(key: str, default: str = "") -> list[str]:
    return [x.strip() for x in (_CFG.get(key, default) or "").split(",") if x.strip()]


# A push to `staging` usually deploys a staging service; it needs the operator unless the repo is listed in
# GATE_STAGING_OK_REPOS (a part of its remote URL), where staging is theirs to use freely.
STAGING_OK_REPOS = tuple(_csv("GATE_STAGING_OK_REPOS"))

REGENERABLE = {"node_modules", "dist", "build", ".next", "out", "coverage", "__pycache__", ".pytest_cache",
               ".mypy_cache", ".ruff_cache", ".venv", "venv", "target", ".turbo", ".parcel-cache", ".cache",
               ".nyc_output", ".tox", ".eggs", "tmp", ".tmp", ".DS_Store"}
REGENERABLE_GLOBS = ("*.pyc", "*.pyo", "*.log", "*.tmp", "*.egg-info")
SENSITIVE = re.compile(r"(^|/)(\.env[^/]*|keys|\.ssh|\.gnupg|\.beads|.*credential[^/]*|.*secret[^/]*"
                       r"|[^/]*\.pem|[^/]*\.key|\.git)(/|$)", re.I)
# Folders kept for good (GATE_PRECIOUS_DIRS, e.g. Investigations: superseded versions are moved aside, never
# deleted). What this run made minutes ago may go; anything older may not.
_PRECIOUS = _csv("GATE_PRECIOUS_DIRS")
PRECIOUS = (re.compile(r"(^|/)(" + "|".join(re.escape(d.strip("/")) for d in _PRECIOUS) + r")(/|$)") if _PRECIOUS
            else re.compile(r"(?!)"))


def _account_dirs() -> list[str]:
    out = []
    for part in _csv("ACCOUNTS"):
        if "=" in part:
            v = part.split("=", 1)[1].strip()
            if v.startswith("vampire:"):  # #384: `vampire:<seat>[@folder]` is a spec, its folder is what is protected
                import opq_vampire
                vp = opq_vampire.parse(v)
                v = vp[1] if vp else v
            out.append(os.path.normpath(os.path.expanduser(v)))
    return out


NEVER_DELETE_UNDER = sorted({HOME + "/.claude", HOME + "/.claude2", HOME + "/.config", HOME + "/.ssh", HOME + "/.gnupg",
                             HOME + "/.local/share/varys", HOME + "/.local/state/varys",
                             HOME + "/.local/share/varys-app", *_account_dirs()})
SAFE_ROOTS = ["/tmp/", "/var/tmp/", HOME + "/.cache/"]

CONFIG_FILES = re.compile(
    r"^(" + re.escape(HOME) + r"/(\.zshrc|\.bashrc|\.bash_profile|\.profile|\.zprofile|\.gitconfig|\.ssh/.*|\.gnupg/.*"
    r"|\.config/systemd/.*|\.claude[0-9]*/settings[^/]*\.json|\.claude[0-9]*/\.credentials\.json|\.claude\.json"
    r"|\.config/varys-sessions/.*|\.config/varys/.*|\.local/state/varys/gate-breakglass)|/etc/.*)$")


@dataclass
class Verdict:
    decision: str
    category: str = ""
    reason: str = ""


ALLOW = Verdict("allow")


def op(category, reason):
    return Verdict("operator", category, reason)


# ── shell parsing ─────────────────────────────────────────────────────────────────────────────

HEREDOC = re.compile(r"<<-?\s*(['\"]?)(\w+)\1[^\n]*\n.*?\n[ \t]*\2[ \t]*(?=\n|$)", re.S)


def strip_heredocs(cmd: str) -> str:
    """Drop heredoc bodies: their text is data written to a file or stdin, not commands."""
    return HEREDOC.sub(lambda m: m.group(0).split("\n", 1)[0], cmd)


def heredocs(cmd: str) -> list[tuple[str, str]]:
    """[(the line that opens it, its body)] for each heredoc: the body is run when that line feeds it to a shell."""
    out = []
    for m in HEREDOC.finditer(cmd):
        head, _, rest = m.group(0).partition("\n")
        out.append((cmd[cmd.rfind("\n", 0, m.start()) + 1:m.start()] + head, rest.rpartition("\n")[0]))
    return out


def substitutions(cmd: str) -> list[str]:
    """The commands inside $( … ) and ` … ` that the shell runs: unquoted or inside double quotes (single
    quotes are literal). `echo "done: $(railway up)"` runs railway; `q add "… railway up …"` doesn't."""
    out, i, q, n = [], 0, None, len(cmd)
    while i < n:
        c = cmd[i]
        if q == "'":
            q = None if c == "'" else q
            i += 1
            continue
        if c == "\\":
            i += 2
            continue
        if c == "'" and q is None:
            q = "'"
        elif c == '"':
            q = None if q == '"' else '"'
        elif c == "$" and cmd.startswith("$(", i) and not cmd.startswith("$((", i):
            depth, j, sq, dq = 1, i + 2, False, False
            while j < n and depth:
                ch = cmd[j]
                if ch == "\\":
                    j += 2
                    continue
                if ch == "'" and not dq:
                    sq = not sq
                elif ch == '"' and not sq:
                    dq = not dq
                elif not sq and not dq:
                    depth += {"(": 1, ")": -1}.get(ch, 0)
                j += 1
            out.append(cmd[i + 2:j - 1] if depth == 0 else cmd[i + 2:])
            i = j
            continue
        elif c == "`":
            j = i + 1
            while j < n and cmd[j] != "`":
                j += 2 if cmd[j] == "\\" else 1
            out.append(cmd[i + 1:j].replace("\\`", "`"))
            i = j + 1
            continue
        i += 1
    return [s for s in out if s.strip()]


def blank_quotes(s: str) -> str:
    """The text with every quoted string emptied: what's left is what the shell runs, not what it's told."""
    return re.sub(r"'[^']*'|\"(?:\\.|[^\"\\])*\"", "''", s)


def segments(cmd: str, at: str = "\n;&|()") -> list[str]:
    """Split a shell command into simple commands on unquoted newlines, ; & && || | ( ) (or at other signs)."""
    out, cur, q, i = [], [], None, 0
    while i < len(cmd):
        c = cmd[i]
        if q:
            cur.append(c)
            if c == "\\" and q == '"' and i + 1 < len(cmd):
                cur.append(cmd[i + 1]); i += 1
            elif c == q:
                q = None
        elif c in "'\"":
            q = c; cur.append(c)
        elif c == "\\" and i + 1 < len(cmd):
            if cmd[i + 1] != "\n":
                cur.append(c); cur.append(cmd[i + 1])
            i += 1
        elif c in at:
            out.append("".join(cur)); cur = []
        elif c == "#" and (not cur or cur[-1] in " \t"):
            while i < len(cmd) and cmd[i] != "\n":
                i += 1
            continue
        else:
            cur.append(c)
        i += 1
    out.append("".join(cur))
    return [s.strip() for s in out if s.strip()]


def words(seg: str) -> list[str]:
    try:
        return shlex.split(seg, posix=True)
    except ValueError:
        return seg.split()


WRAPPERS = {"command", "exec", "nohup", "nice", "time", "builtin", "stdbuf", "setsid", "caffeinate"}
# shell words that come before the command a segment runs: `then rm -rf x`, `do railway up`, `{ railway up`
KEYWORDS = {"then", "do", "else", "elif", "if", "while", "until", "!", "{"}


def unwrap(w: list[str]) -> list[str]:
    """Strip env assignments, shell keywords and wrappers (env, timeout 30, nice -n 5 …) off the front."""
    while w:
        if w[0] in KEYWORDS:
            w = w[1:]
        elif re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", w[0]):
            w = w[1:]
        elif w[0] == "env":
            w = w[1:]
            while w and (w[0].startswith("-") or "=" in w[0]):
                w = w[2:] if w[0] in ("-u", "-C", "--chdir", "--unset") else w[1:]
        elif w[0] == "timeout":
            w = w[1:]
            while w and w[0].startswith("-"):
                w = w[1:]
            w = w[1:]  # the duration
        elif w[0] in WRAPPERS:
            w = w[1:]
            while w and w[0].startswith("-"):
                w = w[1:]
        else:
            break
    return w


def has_var(s: str) -> bool:
    return "$" in s or "`" in s


def resolve(p: str, cwd: str) -> str:
    p = os.path.expanduser(p)
    return os.path.normpath(p if os.path.isabs(p) else os.path.join(cwd, p))


def git(dirpath: str, *args, timeout=10) -> str | None:
    try:
        r = subprocess.run(["git", "-C", dirpath, *args], capture_output=True, text=True, timeout=timeout)
        return r.stdout.strip() if r.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired):
        return None


def existing_parent(p: str) -> str:
    while p and not os.path.isdir(p):
        p = os.path.dirname(p)
    return p or "/"


def repo_info(path: str) -> dict | None:
    """{top, linked (a linked worktree, not the main checkout), branch, remote} for the repo holding path."""
    d = existing_parent(path if os.path.isdir(path) else os.path.dirname(path))
    top = git(d, "rev-parse", "--show-toplevel")
    if not top:
        return None
    gd, cd = git(d, "rev-parse", "--absolute-git-dir"), git(d, "rev-parse", "--path-format=absolute", "--git-common-dir")
    return {"top": top, "linked": bool(gd and cd and os.path.normpath(gd) != os.path.normpath(cd)),
            "branch": git(top, "symbolic-ref", "--short", "-q", "HEAD") or "",
            "remote": git(top, "remote", "get-url", "origin") or ""}


def branch_needs_operator(branch: str, remote_url: str) -> bool:
    b = branch.removeprefix("refs/heads/")
    if b in PROTECTED_BRANCHES or b.startswith("release/") or b.startswith("release-"):
        return True
    if b == "staging":
        return not any(r in remote_url for r in STAGING_OK_REPOS)
    return False


# ── rm ────────────────────────────────────────────────────────────────────────────────────────

def newest_and_oldest(path: str) -> tuple[float, float, bool]:
    """(newest mtime, oldest mtime, walked everything) over a directory tree, bounded."""
    newest, oldest, n = 0.0, time.time(), 0
    for root, dirs, files in os.walk(path):
        for name in dirs + files:
            n += 1
            try:
                m = os.lstat(os.path.join(root, name)).st_mtime
            except OSError:
                continue
            newest, oldest = max(newest, m), min(oldest, m)
            if n > WALK_LIMIT:
                return newest, oldest, False
    try:
        m = os.lstat(path).st_mtime
        newest, oldest = max(newest, m), min(oldest, m)
    except OSError:
        pass
    return newest, oldest, True


def made_this_run(path: str, within: float) -> bool:
    """Everything at path (a file, or every entry in a folder) changed within the last `within` seconds."""
    try:
        if os.path.isdir(path) and not os.path.islink(path):
            newest, oldest, complete = newest_and_oldest(path)
            return complete and time.time() - oldest < within
        return time.time() - os.lstat(path).st_mtime < within
    except OSError:
        return False


def regenerable(path: str) -> bool:
    parts = path.split("/")
    name = parts[-1]
    return any(p in REGENERABLE for p in parts) or any(fnmatch.fnmatch(name, g) for g in REGENERABLE_GLOBS)


# ── what this run made (#263 quick win 5) ─────────────────────────────────────────────────────
# 87 delete needs in 28 days, three in four a run's own scratch worktree or checkout: the gate stopped `git worktree
# remove` and `git branch -d` in the shared clone for a worktree the run itself had added. q-gate records, for an
# unattended run, each worktree path and branch a `git worktree add` it was allowed to run names; removing exactly
# those later (not --force, not -D) is the run's own business. The record is per task (OPQ_TASK, else OPQ_SESSION).

def _made_file() -> Path | None:
    key = re.sub(r"[^A-Za-z0-9_.-]", "_", os.environ.get("OPQ_TASK") or os.environ.get("OPQ_SESSION") or "")
    if not key:
        return None
    return Path(os.environ.get("OPQ_STATE") or (HOME + "/.local/state/varys")) / "made" / f"{key}.json"


def run_made() -> dict:
    """{'paths': [...], 'branches': [...]} this unattended run added with git worktree add (empty for any other session)."""
    f = _made_file()
    if f is None or os.environ.get("OPQ_UNATTENDED") != "1":
        return {"paths": [], "branches": []}
    try:
        d = json.loads(f.read_text())
        return {"paths": list(d.get("paths", [])), "branches": list(d.get("branches", []))}
    except (OSError, ValueError, AttributeError):
        return {"paths": [], "branches": []}


def made_by(cmd: str, cwd: str) -> dict:
    """The worktree paths and branches a command's `git [-C dir] worktree add [-b name] <path>` segments create, and the
    (old, new) places of its `git worktree move`s. (--orphan takes no value of its own: its name comes with -b.)"""
    out = {"paths": [], "branches": [], "moves": []}
    d = cwd
    for seg in segments(strip_heredocs(cmd)):
        w = unwrap(words(seg))
        if w[:1] == ["cd"] and len(w) > 1 and not has_var(w[1]):
            d = resolve(w[1], d)
            continue
        if w[:1] != ["git"]:
            continue
        w, gd = w[1:], d
        while w and w[0].startswith("-"):
            if w[0] == "-C" and len(w) > 1:
                gd = resolve(w[1], gd); w = w[2:]
            elif w[0] in ("-c", "--git-dir", "--work-tree") and len(w) > 1:
                w = w[2:]
            else:
                w = w[1:]
        if w[:2] == ["worktree", "move"]:  # #52: #19's record kept the folder's first place
            pos = [a for a in w[2:] if not a.startswith("-")]
            if len(pos) == 2 and not any(has_var(x) for x in pos):
                old, new = resolve(pos[0], gd), resolve(pos[1], gd)
                out["moves"].append((old, os.path.join(new, os.path.basename(old)) if os.path.isdir(new) else new))
            continue
        if w[:2] != ["worktree", "add"]:
            continue
        pos, i, args = [], 0, w[2:]
        while i < len(args):
            a = args[i]
            if a in ("-b", "-B") and i + 1 < len(args):
                if not has_var(args[i + 1]):
                    out["branches"].append(args[i + 1])
                i += 2
            elif a == "--reason":
                i += 2
            elif a.startswith("-"):
                i += 1
            else:
                pos.append(a); i += 1
        if pos and not has_var(pos[0]):
            out["paths"].append(resolve(pos[0], gd))
    return out


def record_made(cmd: str, cwd: str) -> None:
    """Called by q-gate after it lets an unattended Bash command through."""
    if os.environ.get("OPQ_UNATTENDED") != "1" or "worktree" not in cmd:
        return
    f = _made_file()
    if f is None:
        return
    got = made_by(cmd, cwd)
    if not any(got.values()):
        return
    cur = run_made()
    for k in ("paths", "branches"):
        cur[k] = (cur[k] + [x for x in got[k] if x not in cur[k]])[-200:]
    for old, new in got["moves"]:  # only a worktree of this run's own; another's stays the operator's
        cur["paths"] = [new if x == old else x for x in cur["paths"]]
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(cur))


def made_path(p: str) -> bool:
    """p is a worktree this run added, or inside one."""
    return any(p == m or p.startswith(m + "/") for m in run_made()["paths"])


def judge_delete(path: str) -> Verdict:
    """May an unattended run delete this path?"""
    p = os.path.normpath(path)
    if p in ("/", HOME) or p.count("/") <= 1 or p == os.path.dirname(HOME):
        return op("delete", f"deleting {p} (a top-level folder)")
    for root in NEVER_DELETE_UNDER:
        if p == root or p.startswith(root + "/"):
            return op("delete", f"{p} is Claude's or this machine's own configuration/state")
    if made_path(p):
        return ALLOW  # a worktree this run added with git worktree add (#263)
    if any(p.startswith(r) or p + "/" == r for r in SAFE_ROOTS):
        return ALLOW
    if not os.path.lexists(p):
        return ALLOW  # nothing to delete; rm -f on a missing path is a no-op
    if not p.startswith(HOME + "/"):
        return op("delete", f"{p} is outside your home folder")
    info = repo_info(p)
    if info:
        top = info["top"]
        if p == top:
            return op("delete", f"{p} is a whole repository")
        rel = os.path.relpath(p, top)
        if rel == ".git" or rel.startswith(".git/"):
            return op("delete", f"{p} is git's own data")
        if info["linked"]:
            return ALLOW  # a worktree of its own: tracked files come back from git, the rest is this run's
        tracked = git(top, "ls-files", "--", rel)
        if tracked:
            return op("delete", f"{p} holds files tracked by git in the shared checkout {top} (on {info['branch'] or 'a detached HEAD'}); other agents use that tree")
        if regenerable(rel):
            return ALLOW
        if SENSITIVE.search(rel):
            return op("delete", f"{p} looks like keys, env files or the beads ledger — not rebuildable")
        if PRECIOUS.search(rel):
            if made_this_run(p, FRESH_SECS):
                return ALLOW
            return op("delete", f"{p} is in a folder kept for good (GATE_PRECIOUS_DIRS) and older than this run; move superseded files aside (e.g. to the folder's _archive/) instead of deleting")
    else:
        if regenerable(p):
            return ALLOW
        if SENSITIVE.search(p):
            return op("delete", f"{p} looks like keys, env files or credentials")
    # Untracked: fine when this run evidently made it (everything in it is recent).
    if os.path.isdir(p) and not os.path.islink(p):
        newest, oldest, complete = newest_and_oldest(p)
        if not complete:
            return op("delete", f"{p} is a large untracked folder (over {WALK_LIMIT} entries)")
        if time.time() - oldest > OLD_SECS:
            return op("delete", f"{p} holds files from before this run (oldest {int((time.time() - oldest) / 86400)} day(s) old)")
        return ALLOW
    try:
        age = time.time() - os.lstat(p).st_mtime
    except OSError:
        return ALLOW
    if age < FRESH_SECS:
        return ALLOW
    return op("delete", f"{p} is an untracked file last changed {int(age / 3600)}h ago, so not made by this run")


def rm_targets(args: list[str], cwd: str) -> tuple[list[str], bool]:
    """(resolved targets, unsure). Globs are expanded; anything with a shell variable is unsure."""
    targets, unsure, opts_done = [], False, False
    for a in args:
        if not opts_done and a == "--":
            opts_done = True
            continue
        if not opts_done and a.startswith("-") and a != "-":
            continue
        if has_var(a):
            unsure = True
            continue
        p = resolve(a, cwd)
        if any(ch in a for ch in "*?["):
            hits = glob.glob(p)
            if not hits and os.path.dirname(p) in ("/", HOME):
                unsure = True
            targets.extend(hits)
        else:
            targets.append(p)
    return targets, unsure


def judge_targets(targets: list[str], unsure: bool, what: str) -> Verdict:
    for t in targets:
        v = judge_delete(t)
        if v.decision != "allow":
            return v
    if unsure:
        return Verdict("unsure", "delete", f"{what} names its targets with shell variables or a pattern, so they can't be checked")
    return ALLOW


# ── per-command rules ─────────────────────────────────────────────────────────────────────────

def git_words(w: list[str], cwd: str) -> tuple[list[str], str]:
    """A git command without git's own options: ([its subcommand, its arguments …], the folder it runs in)."""
    d = cwd
    w = w[1:]
    while w and w[0].startswith("-"):
        if w[0] == "-C" and len(w) > 1:
            d = resolve(w[1], d); w = w[2:]
        elif w[0] in ("-c", "--git-dir", "--work-tree") and len(w) > 1:
            w = w[2:]
        else:
            w = w[1:]
    return w, d


# #102: work reaches main by the operator's yes: a pull request, or the "Merge into main?" card in a repo with no remote.
_GIT_VALUE_OPTS = {"-m", "--message", "-F", "--file", "-s", "--strategy", "-X", "--strategy-option", "--into-name", "--cleanup",
                   "-o", "--upload-pack", "--depth", "--refmap", "-u", "--set-upstream-to", "--server-option", "-j", "--jobs"}


def _positional(args: list[str]) -> list[str]:
    out, i = [], 0
    while i < len(args):
        if args[i] in _GIT_VALUE_OPTS:
            i += 2
            continue
        if args[i] in ("<", ">", ">>"):
            break
        if not args[i].startswith("-"):
            out.append(args[i])
        i += 1
    return out


def main_lines(d: str) -> set[str]:
    """The branches work lands on in the repo at d: main and its like, and the one WORKTREE_MAIN names for it."""
    out = PROTECTED_BRANCHES
    if _CFG.get("WORKTREE_MAIN"):
        common = git(existing_parent(d), "rev-parse", "--path-format=absolute", "--git-common-dir") or ""
        top = os.path.dirname(common)
        for x in _csv("WORKTREE_MAIN"):
            k, _, v = (y.strip() for y in x.partition("="))
            if v and common and (k == os.path.basename(top) or os.path.realpath(os.path.expanduser(k)) == os.path.realpath(top)):
                out = out | {v}
    return out


def merges_into_main(w: list[str], d: str, branch: str) -> str | None:
    """The main line this git command (git_words) puts other work into, or None. branch: the one checked out at d."""
    sub, args = w[0], w[1:]
    if sub not in ("merge", "pull", "fetch", "update-ref", "symbolic-ref", "branch"):
        return None
    lines, pos = main_lines(d), _positional(args)
    short = lambda r: r.lstrip("+").removeprefix("refs/heads/")  # noqa: E731
    if sub == "merge":
        if branch not in lines or any(a in ("--abort", "--quit") for a in args):
            return None
        own = {f"{r}/{branch}" for r in (git(existing_parent(d), "remote") or "").split()} | {"@{u}", "@{upstream}", "FETCH_HEAD"}
        return branch if "--continue" in args or any(p.removeprefix("refs/remotes/") not in own for p in pos) else None
    if sub in ("pull", "fetch"):
        for spec in pos[1:]:
            src, _, dst = spec.partition(":")
            into = short(dst) if dst else branch if sub == "pull" else ""
            if into in lines and (short(src) != into or pos[0] in (".", "./")):
                return into
        return None
    if sub == "update-ref":
        return "main" if "--stdin" in args else short(pos[0]) if pos and pos[0].startswith("refs/heads/") and short(pos[0]) in lines else None
    if sub == "symbolic-ref":
        return short(pos[0]) if len(pos) > 1 and pos[0].startswith("refs/heads/") and short(pos[0]) in lines else None
    if any(a in ("-f", "--force", "-M", "-C") for a in args) and pos:
        into = (pos[1] if len(pos) > 1 else branch) if any(a in ("-M", "-C") for a in args) else pos[0]
        return into if into in lines else None
    return None


def merge_rule(w: list[str], d: str, branch: str) -> Verdict:
    into = merges_into_main(w, d, branch)
    top = into and (git(existing_parent(d), "rev-parse", "--show-toplevel") or d)
    if not into or any((top + "/").startswith(r) for r in SAFE_ROOTS):  # a scratch repo is the run's own
        return ALLOW
    return op("production", f"git {w[0]} puts work into {into} of {top}, which is the operator's to approve (with no remote, "
                            "q done asks them \"Merge into main?\" by itself: just finish)")


def switches_to(w: list[str]) -> str | None:
    """The branch `git checkout <b>` or `git switch <b>` leaves checked out, for the commands after it on the same line."""
    if w[:1] not in (["checkout"], ["switch"]) or "--" in w:
        return None
    return next((a for a in w[1:] if not a.startswith("-")), None)


def git_rule(w: list[str], cwd: str) -> Verdict:
    w, d = git_words(w, cwd)
    if not w:
        return ALLOW
    sub, args = w[0], w[1:]
    info = repo_info(d)
    v = merge_rule(w, d, (info or {}).get("branch", ""))
    if v.decision == "operator":
        return v
    if sub == "push":
        flags = [a for a in args if a.startswith("-")]
        pos = [a for a in args if not a.startswith("-")]
        # options that take a value
        for opt in ("-o", "--push-option", "--repo", "--receive-pack", "--exec"):
            if opt in args:
                i = args.index(opt)
                if i + 1 < len(args) and args[i + 1] in pos:
                    pos.remove(args[i + 1])
        remote_url = (info or {}).get("remote", "")
        if any(f in ("--all", "--mirror", "--tags") for f in flags):
            return op("production", "git push of every branch or tag")
        force = any(f in ("-f", "--force") or f.startswith("--force-with-lease") or f == "--force-if-includes" for f in flags)
        delete = "-d" in flags or "--delete" in flags
        refspecs = pos[1:] if len(pos) > 1 else []
        if not refspecs:
            branch = (info or {}).get("branch", "")
            refspecs = [branch] if branch else []
            if not branch:
                return Verdict("unsure", "production", "git push with no branch named, from a folder whose branch couldn't be read")
        for spec in refspecs:
            if has_var(spec):
                return Verdict("unsure", "production", f"git push {spec}: the branch is a shell variable")
            plus = spec.startswith("+")
            src, _, dst = spec.lstrip("+").partition(":")
            dst = dst or src
            if dst in ("HEAD", "@"):
                dst = (info or {}).get("branch", "") or dst
            if delete or (spec.startswith(":")):
                name = (dst or src).removeprefix("refs/heads/")
                if not name.startswith("bd-"):
                    return op("production", f"deleting the remote branch {name}")
                continue
            if branch_needs_operator(dst, remote_url):
                return op("production", f"git push to {dst} ({remote_url.rsplit('/', 1)[-1] or 'repo'}) — it deploys or is a protected branch")
            if (force or plus) and dst in ("staging", "sandbox", "develop", "main", "master"):
                return op("production", f"force-push to the shared branch {dst}")
        return ALLOW
    destructive = (
        (sub == "reset" and "--hard" in args) or
        (sub == "clean" and any(re.match(r"^-[a-zA-Z]*f", a) or a == "--force" for a in args)) or
        (sub == "checkout" and ("--" in args or "." in args or "-B" in args or "-f" in args)) or
        (sub == "restore" and "--staged" not in args) or
        (sub == "stash" and args[:1] in (["drop"], ["clear"], ["pop"], [])) or
        (sub == "branch" and any(a in ("-D", "--delete", "-d") for a in args)) or
        (sub == "worktree" and args[:1] in (["remove"], ["prune"])) or
        (sub == "update-ref" and "-d" in args) or
        (sub == "filter-branch") or (sub == "rebase" and info and info["branch"] in PROTECTED_BRANCHES | {"staging", "sandbox"})
    )
    if sub in ("checkout", "switch") and info and not info["linked"] and not destructive and \
            any(not a.startswith("-") for a in args) and "--" not in args:
        return op("delete", f"git {sub} in the shared checkout {info['top']} swaps the tree under other agents; use your own worktree")
    if sub == "worktree" and args[:1] == ["remove"] and not any(a in ("-f", "--force") for a in args):
        target = next((a for a in args[1:] if not a.startswith("-")), None)  # #263: git itself refuses a dirty one
        if target and not has_var(target) and made_path(resolve(target, d)):
            return ALLOW
    if sub == "branch" and "-d" in args and not any(a in ("-D", "--force", "-f") for a in args):
        names = [a for a in args if not a.startswith("-")]  # -d refuses an unmerged branch; -D stays the operator's
        if names and all(n in run_made()["branches"] for n in names):
            return ALLOW
    if destructive and info and not info["linked"]:
        return op("delete", f"git {sub} {' '.join(args)} in the shared checkout {info['top']} — other agents use that tree; do it in your own worktree")
    if sub == "worktree" and args[:1] == ["remove"]:
        target = next((a for a in args[1:] if not a.startswith("-")), None)
        if target and info and resolve(target, d) != info["top"]:
            return op("delete", f"removing another agent's worktree {target}")
    if sub == "config" and "--global" in args and len([a for a in args if not a.startswith("-")]) > 1:
        return op("machine", "changing git's global configuration")
    return ALLOW


def gh_rule(w: list[str], cwd: str) -> Verdict:
    args = w[1:]
    if args[:2] == ["pr", "merge"]:
        num = next((a for a in args[2:] if not a.startswith("-")), "")
        base, url = None, ""
        try:
            r = subprocess.run(["gh", "pr", "view", *([num] if num else []), "--json", "baseRefName,url",
                                "-q", ".baseRefName + \" \" + .url"], capture_output=True, text=True, timeout=15,
                               cwd=existing_parent(cwd))
            if r.returncode == 0 and r.stdout.strip():
                base, _, url = r.stdout.strip().partition(" ")
        except (OSError, subprocess.TimeoutExpired):
            pass
        if not base:
            return op("production", f"gh pr merge {num}: couldn't read which branch it merges into")
        if branch_needs_operator(base, url):
            return op("production", f"merging PR {num} into {base}")
        return ALLOW
    if args[:1] == ["api"]:
        joined = " ".join(args)
        method = re.search(r"(?:-X|--method)\s*(\w+)", joined)
        m = (method.group(1).upper() if method else ("POST" if re.search(r"\s(-f|-F|--field|--raw-field|--input)\b", " " + joined) else "GET"))
        if re.search(r"/merges?\b", joined) and m != "GET":
            return op("production", "merging through the GitHub API")
        if m == "DELETE":
            return op("delete", "a DELETE through the GitHub API")
        return ALLOW
    if args[:2] in (["repo", "delete"], ["repo", "archive"], ["repo", "rename"], ["release", "create"],
                    ["release", "delete"], ["release", "upload"], ["workflow", "run"], ["secret", "set"],
                    ["secret", "delete"], ["variable", "set"]):
        return op("production", f"gh {' '.join(args[:2])}")
    if args[:2] in (["auth", "login"], ["auth", "logout"], ["auth", "refresh"], ["auth", "token"]):
        return op("credentials", f"gh {' '.join(args[:2])}")
    return ALLOW


DEPLOY = [
    (r"\brailway\s+(up|redeploy|deploy|down|delete|restart|link|unlink)\b", "a Railway deploy or service change"),
    (r"\brailway\s+variables?\b.*(--set|\bset\b|\bdelete\b)", "changing Railway environment variables"),
    (r"\bvercel\b.*(--prod\b|\bpromote\b|\brollback\b)", "a Vercel production deploy"),
    (r"\b(npm|pnpm|yarn)\s+publish\b|\btwine\s+upload\b|\bcargo\s+publish\b|\bgem\s+push\b", "publishing a package"),
    (r"\bdocker\s+push\b", "pushing a container image"),
    (r"\b(fly|flyctl)\s+deploy\b|\bmodal\s+deploy\b|\bwrangler\s+(deploy|publish)\b|\bfirebase\s+deploy\b", "a deploy"),
    (r"\bgcloud\b.*\bdeploy\b|\baws\s+\S+\s+deploy\b|\beas\s+(submit|update)\b|\bfastlane\b", "a deploy"),
    (r"\bsupabase\s+(db\s+(push|reset)|migration\s+(up|repair)|functions\s+deploy|secrets\s+set)\b", "a Supabase production change"),
    (r"\b(dropdb|pg_restore)\b", "dropping or restoring a database"),
]
SQL_WRITE = re.compile(r"\b(insert\s+into|update\s+\w+\s+set|delete\s+from|drop\s+(table|schema|database|index|view|function)|"
                       r"alter\s+(table|schema|database)|truncate|create\s+(table|index|schema|function|trigger|policy|materialized)|"
                       r"grant\s|revoke\s|refresh\s+materialized)", re.I)
DB_CLIENT = re.compile(r"\b(" + "|".join(re.escape(c).replace(r"\ ", r"\s+") for c in
                                          (_csv("GATE_DB_CLIENTS", "psql,pgcli,mysql,supabase db execute") or ["psql"]))
                       + r")\b")
LOCAL_DB = re.compile(r"(localhost|127\.0\.0\.1|::1|/var/run/postgresql|\.s\.PGSQL|host=/tmp)", re.I)

# #20: DEPLOY and DB_CLIENT are matched against the command a segment RUNS (after unwrap() and a package
# runner), not the whole text: on 3 Nov the gate stopped `q add "… railway up …"`, `q ok 7; sed -i 's/…Railway
# deploy…/'` and `q progress 7 "… next: Railway deploy check"`. A segment whose program isn't one that only
# handles text is also searched with its quoted strings emptied, which catches wrappers unwrap() doesn't know
# (`xargs railway up`, `watch railway up`); $( … ), backticks, `bash -c`, `eval`, `ssh host '…'` and a heredoc
# fed to a shell are checked as commands of their own.
TEXT_CMDS = {"q", "echo", "printf", "grep", "egrep", "fgrep", "rg", "ag", "sed", "awk", "gawk", "cat", "bat", "less",
             "more", "head", "tail", "wc", "sort", "uniq", "cut", "tr", "tee", "diff", "jq", "yq", "ls", "touch", "mkdir",
             "cp", "mv", "ln", "test", "[", "[[", "true", "false", ":", "read", "export", "local", "declare", "typeset",
             "set", "unset", "cd", "pwd", "bd", "git", "gh", "column", "fold", "fmt", "nl", "basename", "dirname",
             "realpath", "readlink", "stat", "file", "date", "sleep", "wait", "trap", "return", "exit", "shift", "fi",
             "done", "esac", "}"}
SHELLS = {"bash", "sh", "zsh", "dash"}
RUNNER_VALUE_OPTS = {"-p", "--package", "--prefix", "-w", "--workspace", "--node-options", "--cache", "--registry"}
PACKAGE_BIN = {"@railway/cli": "railway", "firebase-tools": "firebase", "netlify-cli": "netlify", "eas-cli": "eas",
               "@expo/eas-cli": "eas", "@cloudflare/wrangler": "wrangler", "supabase": "supabase", "vercel": "vercel"}
SSH_VALUE_OPTS = set("BbcDEeFIiJLlmOopQRSWw")


def strip_runner(w: list[str]) -> tuple[list[str], str | None]:
    """The program a package runner runs: `npx -y @railway/cli up` → ['railway', 'up'], `npm exec -- railway up`,
    `pnpm dlx vercel …`, `bunx firebase-tools deploy`. (words, None), or ([], cmd) for `npx -c '<cmd>'`."""
    exe = os.path.basename(w[0]) if w else ""
    if exe in ("npx", "pnpx", "bunx"):
        rest = w[1:]
    elif exe in ("npm", "pnpm", "yarn", "bun") and len(w) > 1 and w[1] in ("exec", "x", "dlx"):
        rest = w[2:]
    else:
        return w, None
    while rest and rest[0].startswith("-"):
        if rest[0] == "--":
            rest = rest[1:]
            break
        if rest[0] in ("-c", "--call") and len(rest) > 1:
            return [], rest[1]
        rest = rest[2:] if rest[0] in RUNNER_VALUE_OPTS and len(rest) > 1 else rest[1:]
    if rest:
        pkg = rest[0]
        name = "@" + pkg[1:].split("@")[0] if pkg.startswith("@") else pkg.split("@")[0]
        rest = [PACKAGE_BIN.get(name, name), *rest[1:]]
    return rest, None


def ssh_command(w: list[str]) -> str:
    """The remote command of `ssh [opts] host <command…>` ('' when it opens a shell)."""
    i = 1
    while i < len(w) and w[i].startswith("-"):
        i += 2 if len(w[i]) == 2 and w[i][1] in SSH_VALUE_OPTS else 1
    return " ".join(w[i + 1:])


def runs(uw: list[str]) -> str:
    """The command line a segment runs, program first (its path dropped), for anchored matching."""
    target, _ = strip_runner(uw)
    return " ".join([os.path.basename(target[0]), *target[1:]]) if target else ""


def deploy_rule(uw: list[str], seg: str, cwd: str, depth: int) -> Verdict:
    """A deploy or service change run by this segment (not merely named in its text)."""
    if not uw:
        return ALLOW
    target, inner = strip_runner(uw)
    if inner is not None:
        return bash_rule(inner, cwd, depth + 1)
    line = runs(uw)
    for pat, why in DEPLOY:
        if re.match(pat, line, re.I):
            return op("production", why)
    exe = os.path.basename(uw[0])
    if exe == "ssh":
        remote = ssh_command(uw)
        if remote:
            return bash_rule(remote, cwd, depth + 1)
    if exe not in TEXT_CMDS:
        bare = blank_quotes(seg)
        for pat, why in DEPLOY:
            if re.search(pat, bare, re.I):
                return op("production", why)
    return ALLOW


def runs_db_client(uw: list[str], seg: str) -> bool:
    if not uw:
        return False
    if DB_CLIENT.match(runs(uw)):
        return True
    return os.path.basename(uw[0]) not in TEXT_CMDS and bool(DB_CLIENT.search(blank_quotes(seg)))


def heredoc_script(head: str) -> bool:
    """Does this heredoc's opening line feed its body to a shell (`bash <<EOF`, `ssh host <<EOF`)?"""
    for seg in segments(head):
        if "<<" not in seg:
            continue
        uw = unwrap(words(seg))
        if not uw:
            continue
        exe = os.path.basename(uw[0])
        args = [a for a in uw[1:] if not a.startswith(("-", "<", ">")) and "<<" not in a]
        if exe in SHELLS and not args:
            return True
        if exe == "ssh" and (not ssh_command(uw).strip() or os.path.basename(ssh_command(uw).split()[0]) in SHELLS):
            return True
    return False

SEND_URLS = [
    (r"slack\.com/api/(chat\.(postMessage|update|delete|scheduleMessage|postEphemeral|meMessage)|files\.(upload|uploadV2|completeUploadExternal|getUploadURLExternal|delete)|reactions\.add|conversations\.(invite|create|kick|archive|setTopic|setPurpose|rename)|users\.profile\.set|canvases\.\w+|bookmarks\.add|pins\.add)", "posting to Slack"),
    (r"hooks\.slack\.com/", "posting to a Slack webhook"),
    (r"graph\.facebook\.com/\S*/(messages|message_templates|register|deregister|flows|publish|subscribed_apps)", "a WhatsApp send or WhatsApp Business change"),
    (r"api\.notion\.com/v1/comments", "commenting on Notion (it notifies people)"),
    (r"gmail\.googleapis\.com/\S*/(send|drafts/send)", "sending email"),
    (r"googleapis\.com/calendar/v3/\S*/events", "creating or changing calendar events (invites go out)"),
    (r"googleapis\.com/drive/v3/files/\S*/permissions", "sharing a Drive file"),
    (r"api\.twilio\.com|api\.telegram\.org/bot\S*/send|discord(app)?\.com/api/webhooks|api\.sendgrid\.com|api\.mailgun\.net|api\.resend\.com|api\.postmarkapp\.com|api\.brevo\.com", "sending a message"),
]
MONEY_URLS = r"api\.stripe\.com|api\.ramp\.com|api\.paypal\.com|api\.razorpay\.com|api\.wise\.com|quickbooks\.api\.intuit\.com"
SEND_FLAGS = {"--send", "--broadcast", "--no-dry-run", "--for-real", "--publish", "--live-send"}
TEST_FILE = re.compile(r"(\.(test|spec)\.\w+$|(^|/)(tests?|__tests__|spec)/)")
INTERPRETERS = {"python", "python3", "node", "bash", "sh", "zsh", "tsx", "ts-node", "deno", "bun", "ruby", "perl"}
SEND_SCRIPT = re.compile(r"(^|/)(send|broadcast|announce|notify)([-_.][\w.-]*)?\.(py|js|mjs|ts|sh)$|(^|/)post[-_](message|to[-_]\w+|announcement|slack)\w*\.(py|js|ts|sh)$", re.I)
DONE_CATEGORY = "done-approval"  # #374: not a step anyone approves for a session: the gate says so and q-gate never lets an approval through


MAIL_CATEGORY = "mail-send"  # #51: Varys never sends mail (gate_mail): never approved, for a task or a session
PROMPT_CATEGORY = "prompt-answer"  # #43: a Yes or No on a session's prompt is the operator's own tap; never approved for a session either
_OURS = re.compile(r"^=?(?:varys(?:-back|-publish\w*)?|[pq]\d+-[\w-]+)(?::.*)?$")
_APP_POST = re.compile(r"(?:localhost|127\.0\.0\.1|\[::1\]):(?P<port>\d+)/api/(?:act|slash|chat|chat/answer|prompt/answer|task/\d+/say)(?![\w/])")
_ANSWER_CODE = re.compile(r"\bimport\b[^\n]*\b(?:opq_stuck|opq_chat|sessions|sessions_herdr|sessions_bg)\b")
_ANSWER_CALL = re.compile(r"\.(?:answer|answer_all|_press|keys)\(|\bsessions\w*\.type\(")


def prompt_rule(cmd: str, body: str) -> Verdict:
    """#43: no session presses keys in another (or its own) session's terminal, or posts to the running dashboard as the
    operator: that is how a prompt meant for them would be answered. A throwaway dashboard on another port, and anything inside
    tests/sandbox.sh, is a test's own."""
    if "sandbox.sh" in body:
        return ALLOW
    port = str(_settings().get("UI_PORT") or "8775")
    for seg in segments(body):
        w = unwrap(words(seg))
        if not w:
            continue
        exe = os.path.basename(w[0])
        if exe == "tmux" and any(x in ("send-keys", "send", "paste-buffer", "pasteb") for x in w[1:]) \
                and any(_OURS.match(w[i + 1]) for i, x in enumerate(w[:-1]) if x == "-t"):
            return op(PROMPT_CATEGORY, "typing into one of Varys's sessions could answer a prompt meant for the operator")
        if exe == "herdr" and any(x in ("send-keys", "send-text", "run") for x in w[1:]):
            return op(PROMPT_CATEGORY, "typing into one of Varys's sessions could answer a prompt meant for the operator")
        m = _APP_POST.search(seg)
        if m and m["port"] == port and exe in ("curl", "wget", "http", "https", "xh") and is_post(seg):
            return op(PROMPT_CATEGORY, "a post to the dashboard speaks as the operator")
    if re.search(r"\bpython3?\b", body) and _ANSWER_CODE.search(cmd) and _ANSWER_CALL.search(cmd):
        return op(PROMPT_CATEGORY, "code that presses keys in Varys's sessions could answer a prompt meant for the operator")
    return ALLOW


def q_args(w: list[str]) -> list[str] | None:
    """The arguments of a q command (`q …`, or `python3 …/q …`), else None."""
    if not w:
        return None
    if os.path.basename(w[0]) == "q":
        return w[1:]
    if os.path.basename(w[0]) in INTERPRETERS or re.match(r"python3?\.\d+$", os.path.basename(w[0])):
        rest = [a for a in w[1:] if not a.startswith("-")]
        if rest and os.path.basename(rest[0]) == "q":
            return rest[1:]
    return None


_REDIR = re.compile(r"^(?:\d*|&)(?:>>?|<)(?:&\d+-?|\S*)$")


def strip_redirects(qa: list[str]) -> list[str]:
    """A q command's words without shell redirects (`2>&1`, `>/dev/null`, `> file`, `2>> log`, `&> out`), which are not arguments."""
    out, skip = [], False
    for x in qa:
        if skip:
            skip = False
            continue
        if _REDIR.match(x):
            skip = bool(re.fullmatch(r"(?:\d*|&)(?:>>?|<)", x))  # a bare ">" takes the next word as its file
            continue
        out.append(x)
    return out


Q_SLACK_READS = {"doctor", "search", "read", "dms", "who", "watch", "look", "tell-owner"}  # #222: q slack, no send to people
Q_CAL_OK = {"", "doctor", "today", "free", "ls", "add", "hold", "rm", "help", "-h", "--help"}  # #346
Q_GOOGLE_OK = {"google": {"", "doctor", "help", "-h", "--help"}, "mail": {"", "search", "unread", "read", "draft", "jobs", "doctor", "help", "-h", "--help"},
               "sheet": {"", "read", "create", "write", "append", "add-tab", "apply", "undo", "show", "ls", "help", "-h", "--help"}}
# #45, #51: reads, drafts (never a send: gate_mail) and sheets; an edit to a sheet Varys didn't make waits for its own yes inside q
OWNER_OK = re.compile(r"slack-watch\.py\s+(tell-owner|check|doctor)\b|(^|\s|/)q\s+tell\b")


def is_post(cmd: str) -> bool:
    return bool(re.search(r"(-X|--request)\s*['\"]?(POST|PUT|PATCH|DELETE)|\s(-d|--data[\w-]*|-F|--form|--json)\s|requests\.(post|put|patch|delete)|method\s*[:=]\s*['\"](POST|PUT|PATCH|DELETE)", cmd, re.I))


def find_rule(w: list[str], cwd: str) -> Verdict:
    """find … -delete / -exec rm: list what it would match (find without the action) and judge each."""
    if any(has_var(a) for a in w):
        return Verdict("unsure", "delete", "find … -delete with shell variables")
    args, i = [], 1
    while i < len(w):
        if w[i] == "-delete":
            i += 1
            continue
        if w[i] in ("-exec", "-execdir", "-ok", "-okdir"):
            while i < len(w) and w[i] not in (";", "+", "\\;"):
                i += 1
            i += 1
            continue
        args.append(w[i])
        i += 1
    try:
        r = subprocess.run(["find", *args, "-print"], cwd=existing_parent(cwd), capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.TimeoutExpired):
        return Verdict("unsure", "delete", "find … -delete: couldn't list what it matches")
    hits = [resolve(h, cwd) for h in r.stdout.splitlines() if h]
    if len(hits) > 500:
        return Verdict("unsure", "delete", f"find … -delete matches {len(hits)} paths; narrow it")
    return judge_targets(hits, False, "find … -delete")


# ── #163: an account's credentials never reach a transcript ─────────────────────────────────────
# A one-year-token seat keeps its token in <config dir>/settings.json env, and every process on it (Bash included) has
# it in its environment; a sign-in keeps its tokens in <config dir>/.credentials.json. Printing either puts it in the
# session's transcript, and from there into a report or a page. So: no printing an account folder's .credentials.json,
# .oauth-token* or a token-holding settings.json, no $CLAUDE_CODE_OAUTH_TOKEN, and on a token seat no bare env /
# printenv / export -p / set that would list it.
TOKEN_VAR = "CLAUDE_CODE_OAUTH_TOKEN"
READERS = {"cat", "bat", "batcat", "less", "more", "head", "tail", "tac", "nl", "jq", "yq", "grep", "egrep", "fgrep", "rg", "ag",
           "awk", "gawk", "sed", "strings", "xxd", "od", "hexdump", "base64", "python", "python3", "node", "column", "fold", "cut",
           "sort", "uniq", "diff", "cmp", "view", "vi", "vim", "nano", "emacs", "code", "open", "xdg-open"}
ENV_LISTERS = {"env", "printenv"}
_SECRET_NAME = re.compile(r"^(\.credentials\.json|\.oauth-token.*)$")


def is_account_dir(d: str) -> bool:
    d = os.path.normpath(d)
    return (d in _account_dirs() or bool(re.fullmatch(re.escape(HOME) + r"/\.claude[0-9]*", d))
            or os.path.dirname(d) == os.path.join(HOME, ".claude-profiles"))


def _holds_token(path: str) -> bool:
    try:
        return TOKEN_VAR in Path(path).read_text(errors="replace")
    except OSError:
        return False


def secret_file(path: str) -> bool:
    """An account folder's .credentials.json or .oauth-token*, or its settings.json while that holds a token."""
    d, name = os.path.dirname(os.path.normpath(path)), os.path.basename(path)
    if not is_account_dir(d):
        return False
    if _SECRET_NAME.match(name):
        return True
    return name.startswith("settings") and _holds_token(path)  # settings.json, and any copy of it beside


def _secret_targets(args: list[str], cwd: str) -> list[str]:
    import glob as _glob
    out = []
    for a in args:
        if a.startswith("-") or not a or has_var(a):
            continue
        p = resolve(a, cwd)
        cands = _glob.glob(p) if any(c in a for c in "*?[") else [p]
        if os.path.isdir(p) and is_account_dir(p):
            continue  # a folder alone isn't printed (grep -r is: its files are checked below)
        out += [c for c in cands if secret_file(c)]
    return out


def on_token_seat() -> bool:
    """Does this session run on a one-year-token seat (its token in the environment or its profile's settings.json)?"""
    if os.environ.get(TOKEN_VAR):
        return True
    d = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(HOME, ".claude")
    return _holds_token(os.path.join(d, "settings.json"))


def leak_rule(w: list[str], cwd: str, seg: str) -> Verdict:
    if re.search(r"\$\{?" + TOKEN_VAR + r"\b", seg):
        return op("credentials", f"printing ${TOKEN_VAR} would put this account's token in the transcript")
    k = list(w)
    while k and (k[0] in KEYWORDS or re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", k[0])):
        k = k[1:]
    if not k:
        return ALLOW
    exe = os.path.basename(k[0])
    rest = k[1:]
    if exe == "printenv" and TOKEN_VAR in rest:
        return op("credentials", f"printenv {TOKEN_VAR} prints this account's token")
    bare = (exe in ENV_LISTERS and all(a.startswith("-") for a in rest)
            or exe in ("export", "declare", "typeset") and (not rest or all(a in ("-p", "-x", "-px", "-xp") for a in rest))
            or exe == "set" and not rest)
    if bare and on_token_seat():
        return op("credentials", f"a bare {exe} lists the environment, which holds this one-year-token seat's token")
    uw = unwrap(k)
    if uw and os.path.basename(uw[0]) in READERS:
        hit = _secret_targets(uw[1:], cwd)
        if "-r" in uw or "-R" in uw or "--recursive" in uw:
            for a in uw[1:]:
                p = resolve(a, cwd) if not a.startswith("-") and not has_var(a) else ""
                if p and os.path.isdir(p) and is_account_dir(p):
                    hit += [x for x in (os.path.join(p, n) for n in os.listdir(p)) if secret_file(x)]
        if hit:
            return op("credentials", f"printing {hit[0].replace(HOME, '~')} would put an account's credentials in the transcript")
    return ALLOW


def segment_rule(w: list[str], cwd: str, seg: str) -> Verdict:
    v = leak_rule(w, cwd, seg)  # #163: before unwrap, which would read a bare `env` as an empty command
    if v.decision == "operator":
        return v
    w = unwrap(w)
    if not w:
        return ALLOW
    exe = os.path.basename(w[0])
    if exe in ("sudo", "su", "doas", "pkexec"):
        return op("machine", f"{exe} — needs the operator's password, and changes the machine")
    if exe in ("bash", "sh", "zsh", "dash") and "-c" in w:
        i = w.index("-c")
        if i + 1 < len(w):
            return bash_rule(w[i + 1], cwd)
    if exe.lower() in ("cmd", "cmd.exe", "powershell", "powershell.exe", "pwsh", "pwsh.exe"):  # #263: Git Bash on Windows
        import gate_windows
        return gate_windows.powershell_rule(seg, cwd) if "cmd" not in exe.lower() else gate_windows.statement_rule(
            exe.lower(), w, seg, cwd, 0)
    if exe == "eval":
        return bash_rule(" ".join(w[1:]), cwd)
    if exe == "git":
        return git_rule(w, cwd)
    if exe == "gh":
        return gh_rule(w, cwd)
    if exe == "q" and w[1:2] == ["gate"]:  # #263: break-glass for a broken gate is the operator's, never a worker's
        return op("machine", "q gate opens the overnight gate")
    qa = q_args(w)
    if qa is not None and re.match(r"\s*(?:\w+=\S*\s+)*(OPQ_(?:ROLE|UNATTENDED)=|env\s+(?:\S+\s+)*?(?:-i\b|-u\s*OPQ_(?:ROLE|UNATTENDED)\b|OPQ_(?:ROLE|UNATTENDED)=))", seg) and qa[:1] in (["say"], ["front"], ["done-approve"], ["send-back"], ["approve"], ["rules"], ["kb"], ["retro"]):
        # #440: Varys's "done on their word" reads what the queue recorded of the operator's own messages; a session that
        # clears or changes its role to type as the operator (`OPQ_ROLE= q say --task 5 "mark 5 done"`) would forge it
        return op(DONE_CATEGORY, f"q {qa[0]} with OPQ_ROLE changed: only the operator speaks as the operator")
    qb = strip_redirects(qa) if qa is not None else None  # #440b: `… --on-their-word 2>&1` / `> /tmp/x` / `2>/dev/null` are still the one form
    if qb is not None and qb[:1] == ["done-approve"] and os.environ.get("OPQ_ROLE") == "godfather" and len(qb) == 3 \
            and "--on-their-word" in qb[1:] and len([x for x in qb[1:] if re.fullmatch(r"#?\d+", x)]) == 1:
        return ALLOW  # #440: Varys, on the operator's word, one task: q checks the queue's own record of what they wrote
    if qa is not None and (qa[:1] in (["done-approve"], ["send-back"]) or (qa[:1] == ["set"] and any(
            re.fullmatch(r"status=['\"]?done['\"]?", x) for x in qa[2:]))):
        # #374: the operator alone says a task is done (or sends it back from Done?): never a session's, Varys's included.
        # q refuses it by OPQ_ROLE too; this catches `OPQ_ROLE= q done-approve …` and a `q set N status=done` before it runs.
        return op(DONE_CATEGORY, f"q {qa[0]}: only the operator says a task is done")
    if exe == "q" and w[1:2] == ["cal"]:  # #346: the operator's own calendar. Reads and his own events pass; what reaches people doesn't
        act = next((x for x in w[2:] if not x.startswith("-")), "")
        if act == "login":
            return op("credentials", "q cal login signs a Google account in to Varys")
        if act == "invite" or "--cancel-invite" in w or (act == "add" and any(x == "--with" or x.startswith("--with=") for x in w)):
            return op("send", "q cal sends a calendar invite (or a cancellation) to other people")
        if act == "rm" and "--force" in w:
            return op("delete", "q cal rm --force deletes a calendar event Varys didn't make")
        if act in Q_CAL_OK:  # a hold never sends: no guests are on it until the operator's yes (q cal invite)
            return ALLOW
    if qa is not None and qa[:1] and qa[0] in Q_GOOGLE_OK:  # #45: signing in is the operator's
        if "login" in qa[1:2] or qa[0] == "google" and "login" in qa:
            return op("credentials", "q google login signs a Google account in to Varys")
        if (qa[1:2] or [""])[0] in Q_GOOGLE_OK[qa[0]]:
            return ALLOW
    if qa is not None and qa[:1] == ["worktrees"]:  # #52: looking and putting back pass; carrying a list out is the operator's
        act = next((x for x in strip_redirects(qa)[1:] if not x.startswith("-")), "ls")
        return ALLOW if act in ("ls", "plan", "log", "restore") or "--help" in qa or "-h" in qa else op(
            "delete", f"q worktrees {act} removes work folders")
    if qa is not None and qa[:1] == ["settings"] and any(re.match(r"['\"]?WORKTREE_CLEAN=['\"]?(on|true|yes|1)\b", x, re.I) for x in qa[1:]):
        return op("delete", "WORKTREE_CLEAN=on lets the timer remove finished work folders by itself")
    if exe == "q" and w[1:2] == ["slack"]:  # #222: reads (and a DM to the owner) pass; a send to people is the operator's
        act = next((x for x in w[2:] if not x.startswith("-")), "doctor")
        if act == "send" and "--send" in w:
            return op("send", "q slack send --send posts to people as the bot")
        if act in Q_SLACK_READS:
            return ALLOW
    if exe in ("rm", "rmdir", "unlink", "shred", "trash", "trash-put", "gio") and not (exe == "gio" and w[1:2] != ["trash"]):
        args = w[2:] if exe == "gio" else w[1:]
        t, u = rm_targets(args, cwd)
        return judge_targets(t, u, exe)
    if exe == "find" and ("-delete" in w or any(x in w for x in ("-exec", "-execdir")) and re.search(r"\b(rm|shred|unlink)\b", seg)):
        return find_rule(w, cwd)
    if exe == "xargs" and any(x in w for x in ("rm", "shred", "unlink")):
        return Verdict("unsure", "delete", "xargs rm deletes paths read from input, which can't be checked")
    if exe == "rsync" and any(a.startswith("--delete") for a in w):
        dest = [a for a in w[1:] if not a.startswith("-")][-1:]
        t, u = rm_targets(dest, cwd)
        return judge_targets(t, u, "rsync --delete")
    if exe in ("dd", "mkfs", "wipefs", "fdisk", "parted", "sfdisk") or exe.startswith("mkfs."):
        return op("machine", f"{exe} writes disks directly")
    if exe in ("shutdown", "reboot", "poweroff", "halt"):
        return op("machine", f"{exe}")
    if exe == "systemctl" and any(a in ("suspend", "hibernate", "poweroff", "reboot") for a in w):
        return op("machine", "systemctl power action")
    if exe == "systemctl" and any(a in ("stop", "disable", "mask", "kill") for a in w) and re.search(r"remote-sessions|varys", seg):
        return op("machine", "stopping the remote-sessions / varys services this run depends on")
    if exe == "tmux" and len(w) > 1 and w[1] in ("kill-server",):
        return op("machine", "tmux kill-server would close every session, the operator's included")
    if exe in ("pkill", "killall") and re.search(r"claude|tmux|node|python", seg):
        return op("machine", f"{exe} matching shared processes (could kill the operator's own sessions)")
    if exe == "crontab" and any(a in ("-r", "-e", "-") for a in w[1:]) or (exe == "crontab" and len(w) == 2 and not w[1].startswith("-")):
        return op("machine", "changing the crontab")
    if exe in ("chmod", "chown") and "-R" in w and any(resolve(a, cwd) in (HOME, "/") for a in w[1:] if not a.startswith("-")):
        return op("machine", f"recursive {exe} on {HOME}")
    if exe == "claude" and len(w) > 1 and (w[1] in ("login", "logout", "setup-token") or w[1:3] in (["auth", "login"], ["auth", "logout"])):
        return op("credentials", "logging a Claude account in or out")
    if exe in ("railway", "gcloud", "npm", "vercel", "supabase", "flyctl", "fly") and len(w) > 1 and w[1] in ("login", "logout"):
        return op("credentials", f"{exe} {w[1]}")
    if exe == "gcloud" and w[1:2] == ["auth"]:
        return op("credentials", "gcloud auth")
    if exe in ("ssh-keygen",):
        return op("credentials", "ssh-keygen")
    if exe in ("sendmail", "mail", "mailx", "mutt", "msmtp"):
        return op("send", f"{exe} sends email")
    if not OWNER_OK.search(seg):
        if SEND_FLAGS & set(w):
            return op("send", f"{' '.join(w[:3])} … {next(iter(SEND_FLAGS & set(w)))} sends to people")
        prog = w[0]
        if exe in INTERPRETERS or re.match(r"python3?\.\d+$", exe):
            prog = next((a for a in w[1:] if not a.startswith("-")), "") if "-m" not in w and "-c" not in w else ""
        if prog and SEND_SCRIPT.search(prog) and not TEST_FILE.search(prog):
            return op("send", f"{os.path.basename(prog)} looks like a script that sends messages")
    return ALLOW


# a step of its own that drops or changes who the session is, for the commands after it (#51): `unset OPQ_ROLE; q approve 5`
ROLE_OFF = re.compile(r"\s*(?:(?:unset|export|declare|typeset|readonly|local)\s[^\n]*\bOPQ_(?:ROLE|UNATTENDED)\b|(?:\w+=\S*\s+)*OPQ_(?:ROLE|UNATTENDED)=\S*\s*$)")
SPEAKS = re.compile(r"\bq['\"]?\s+(?:say|front|done-approve|send-back|approve)\b")


def bash_rule(cmd: str, cwd: str, depth: int = 0) -> Verdict:
    if depth > 3:
        return Verdict("unsure", "shell", "deeply nested shell")
    body = strip_heredocs(cmd)
    flat = " ".join(body.split())
    if not OWNER_OK.search(flat) or re.search(r"slack-watch\.py\s+reply\b", flat):
        for pat, why in SEND_URLS:
            if re.search(pat, flat, re.I) and ("slack" in pat or is_post(flat)):
                return op("send", why)
    if re.search(MONEY_URLS, flat, re.I) and is_post(flat):
        return op("money", "a payment-provider API call that changes something")
    if "gate-breakglass" in flat:
        return op("machine", "the gate's break-glass file is the operator's to set")
    v = prompt_rule(cmd, body)
    if v.decision == "operator":
        return v
    docs = heredocs(cmd)
    d = cwd
    verdicts = []
    db = role_off = False
    on: dict = {}  # #102: the branch an earlier part of this command checks out, by folder
    for seg in segments(body):
        if role_off and SPEAKS.search(seg):
            return op(DONE_CATEGORY, "q with OPQ_ROLE changed: only the operator speaks as the operator")
        role_off = role_off or bool(ROLE_OFF.match(seg))
        w = words(seg)
        uw = unwrap(w)
        if uw[:1] == ["cd"] and len(uw) > 1 and not has_var(uw[1]):
            d = resolve(uw[1], d)
            continue
        if uw[:1] == ["git"]:
            gw, gd = git_words(uw, d)
            if gw and gd in on:
                v = merge_rule(gw, gd, on[gd])
                if v.decision == "operator":
                    return v
            if gw and switches_to(gw):
                on[gd] = switches_to(gw)
        db = db or runs_db_client(uw, seg)
        v = deploy_rule(uw, seg, d, depth)
        if v.decision == "operator":
            return v
        verdicts.append(v)
        v = segment_rule(w, d, seg)
        if v.decision == "operator":
            return v
        verdicts.append(v)
    for inner in substitutions(body) + [b for head, b in docs if heredoc_script(head)]:
        v = bash_rule(inner, cwd, depth + 1)
        if v.decision == "operator":
            return v
        verdicts.append(v)
    # SQL reaches a client on its command line, through a pipe or a heredoc, or from a file a heredoc just wrote
    if db and (SQL_WRITE.search(flat) or any(SQL_WRITE.search(b) for _, b in docs)) and not LOCAL_DB.search(flat):
        return op("production", "writing to a database that isn't on this machine")
    return next((v for v in verdicts if v.decision == "unsure"), ALLOW)


# ── tools other than Bash ─────────────────────────────────────────────────────────────────────

MCP_SEND = re.compile(r"^(send|post|publish|share|invite|reply|forward|broadcast|notify|schedule_message)|"
                      r"(send_message|schedule_message|share_file|create_event|update_event|delete_event|"
                      r"create_comment|add_comment|create_canvas|update_canvas|add_reaction|create_conversation|"
                      r"send_email|create_draft_and_send|_send$|_post$|_publish$)")
MCP_SEND_OK = re.compile(r"(send_message_draft|_draft$|create_draft$)")
MCP_DELETE = re.compile(r"(^|_)(delete|trash|remove|destroy|archive|purge)(_|$)")
MCP_MONEY_SERVERS = re.compile(r"ramp|stripe|quickbooks|paypal|givebutter|benevity|payment", re.I)
MCP_READ = re.compile(r"^(get|list|search|read|fetch|query|describe|preview|check|find|lookup|view|export)")
CARD = re.compile(r"\b(?:\d[ -]?){13,19}\b")


def luhn(digits: str) -> bool:
    d = [int(c) for c in digits if c.isdigit()]
    if not 13 <= len(d) <= 19:
        return False
    s = 0
    for i, n in enumerate(reversed(d)):
        if i % 2:
            n *= 2
            n = n - 9 if n > 9 else n
        s += n
    return s % 10 == 0


# Tools whose "command" is not a shell's (#263: anything else unknown that takes a command is the operator's)
NOT_A_SHELL = {"SlashCommand"}


def classify(tool: str, inp: dict, cwd: str, varys: bool = True) -> Verdict:
    """varys: one of Varys's own sessions, which never sends mail (#51); False for one the operator opened themselves."""
    inp = inp or {}
    if varys:  # #51: before every other rule, so nothing that can be approved answers for a send
        import gate_mail
        v = gate_mail.rule(tool, inp, cwd)
        if v.decision == "operator":
            return v
    if tool == "Bash" or tool == "Monitor":
        return bash_rule(inp.get("command") or "", cwd)
    if tool == "PowerShell":  # #263: Claude Code's PowerShell tool (Windows): the same categories as Bash
        import gate_windows
        return gate_windows.powershell_rule(inp.get("command") or "", cwd)
    if tool == "Read":  # #163: an account's credentials stay out of the transcript
        p = resolve(inp.get("file_path") or "", cwd)
        if p and secret_file(p):
            return op("credentials", f"reading {p.replace(HOME, '~')} would put an account's credentials in the transcript")
        return ALLOW
    if tool in ("Write", "Edit", "NotebookEdit", "MultiEdit"):
        p = resolve(inp.get("file_path") or inp.get("notebook_path") or "", cwd)
        if CONFIG_FILES.match(p):
            return op("machine", f"editing {p} changes this machine's or Claude's own configuration")
        return ALLOW
    if tool.startswith("mcp__"):
        server, _, name = tool[5:].rpartition("__")
        n = name.lower()
        flat = str(inp)
        if MCP_MONEY_SERVERS.search(server) and not MCP_READ.match(n):
            return op("money", f"{server}: {name}")
        if any(luhn(m.group(0)) for m in CARD.finditer(flat)):
            return op("money", "the input contains what looks like a card number")
        if MCP_SEND.search(n) and not MCP_SEND_OK.search(n):
            return op("send", f"{server.replace('plugin_', '').replace('claude_ai_', '')}: {name} reaches people")
        if MCP_DELETE.search(n) and not MCP_READ.match(n):
            return op("delete", f"{server}: {name}")
        return ALLOW
    if isinstance(inp.get("command"), str) and inp.get("command").strip() and tool not in NOT_A_SHELL:
        # #263: a tool the gate doesn't know that runs a command (a new shell tool, a preview's renamed one): the operator's,
        # on every OS, rather than let through unread
        return op("operator-only", f"{tool}: a tool the gate doesn't know, running a command")
    return ALLOW
