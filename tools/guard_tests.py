#!/usr/bin/env python3
"""#430: every test file refuses to run unless its HOME is a throwaway inside a sandbox (tests/sandbox.sh sets SANDBOX and a HOME under it).

Why: the tests write fake logins (accessToken "x", refreshToken "y") and settings into $HOME/.claude, $HOME/.claude2 …
Run by hand (`python3 tests/test_vampire.py`, which their docstrings said to do), they overwrote the operator's real
~/.claude/.credentials.json and settings.json and logged him out of main, again and again (8 Dec 2026).

    python3 tools/guard_tests.py --check     list test files with no guard or a changed one (exit 1)
    python3 tools/guard_tests.py --apply     put the guard into every test file that lacks it (and fix a changed one)

The guard is the same few lines in every file, so a test can't be run past it by mistake and `--check` (run by
tests/unit/test_home_guard.py) catches a new test written without it. Refuses when SANDBOX is unset, HOME isn't inside
it, or HOME is the account's real home folder (a stray SANDBOX export can't make a real home pass).
"""
import ast
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MARK = "#430 home guard"

PY = '''import os as _o, pwd as _pw, sys as _s  # %s: tests write fake logins under HOME, so never a real one
_h, _sb = _o.path.realpath(_o.environ.get("HOME") or "/nonexistent"), _o.path.realpath(_o.environ.get("SANDBOX") or "/nonexistent")
if not _o.environ.get("SANDBOX") or not (_h + "/").startswith(_sb + "/") or _h == _o.path.realpath(_pw.getpwuid(_o.getuid()).pw_dir):
    raise SystemExit("REFUSING to run %%s: it writes fake logins under HOME (%%s). Run it in a sandbox: tests/sandbox.sh python3 %%s (or tests/run-unit.sh <name>)" %% (_s.argv[0], _h, _s.argv[0]))
''' % MARK

SH = '''# %s: tests write fake logins under HOME, so never a real one: refuse unless HOME is inside $SANDBOX (tests/sandbox.sh)
_h=$(cd "$HOME" 2>/dev/null && pwd -P) || _h=/nonexistent; _sb=$(cd "${SANDBOX:-/nonexistent}" 2>/dev/null && pwd -P) || _sb=/nonexistent
if [ -z "${SANDBOX:-}" ] || [ "${_h#"$_sb"/}" = "$_h" ] || [ "$_h" = "$(cd "$(eval echo "~$(id -un)")" && pwd -P)" ]; then
  echo "REFUSING to run $0: it writes fake logins under HOME ($_h). Run it in a sandbox: tests/sandbox.sh bash $0 (or tests/run-unit.sh <name>)" >&2; exit 2
fi; unset _h _sb
''' % MARK

MJS = '''import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // %s: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
''' % MARK


def test_files() -> list[Path]:
    out = []
    for d, pats in ((ROOT / "skills/godfather/scripts/tests", ("test_*.py", "test_*.sh", "*.mjs")),
                    (ROOT / "skills/session-tools/scripts/tests", ("test_*.sh",)),
                    (ROOT / "tests/unit", ("test_*.py", "test_*.sh"))):
        for p in pats:
            out += sorted(d.glob(p))
    return out


def block_for(path: Path) -> str:
    return {".py": PY, ".sh": SH, ".mjs": MJS}[path.suffix]


def insert_at(path: Path, lines: list[str]) -> int:
    """The line index (0-based) the guard goes before."""
    if path.suffix == ".py":
        tree = ast.parse("".join(lines))
        at = 0
        if lines and lines[0].startswith("#!"):
            at = 1
        body = tree.body
        if body and isinstance(body[0], ast.Expr) and isinstance(getattr(body[0], "value", None), ast.Constant) and isinstance(body[0].value.value, str):
            at = body[0].end_lineno
        for n in body:
            if isinstance(n, ast.ImportFrom) and n.module == "__future__":
                at = max(at, n.end_lineno)
        return at
    return 1 if lines and lines[0].startswith("#!") else 0


def has_guard(text: str, path: Path) -> bool:
    return block_for(path) in text


def apply(path: Path) -> bool:
    text = path.read_text()
    if has_guard(text, path):
        return False
    # an older or changed copy of the guard goes first
    lines = text.splitlines(keepends=True)
    lines = [l for l in lines if MARK not in l]
    if path.suffix == ".py":  # the other lines of a changed py guard
        lines = [l for l in lines if not re.match(r"^(_h, _sb = |if not _o\.environ\.get\(\"SANDBOX\"\)|    raise SystemExit\(\"REFUSING)", l)]
    at = insert_at(path, lines)
    lines[at:at] = [block_for(path)]
    path.write_text("".join(lines))
    return True


def main(argv: list[str]) -> int:
    mode = argv[0] if argv else "--check"
    files = test_files()
    if mode == "--apply":
        n = sum(apply(p) for p in files)
        print(f"guard put into {n} of {len(files)} test files")
        return 0
    bad = [p for p in files if not has_guard(p.read_text(), p)]
    for p in bad:
        print(f"no home guard: {p.relative_to(ROOT)}  (python3 tools/guard_tests.py --apply)")
    print(f"{len(files) - len(bad)} of {len(files)} test files carry the home guard")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
