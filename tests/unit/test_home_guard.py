#!/usr/bin/env python3
"""#430: the tests never touch a real home. On 8 Dec 2026 a worker ran `python3 tests/test_vampire.py` by hand; the test wrote a
fake login (accessToken "x") into $HOME/.claude/.credentials.json — the operator's real one — and he was logged out of main
again and again. Now every test file starts with a guard (tools/guard_tests.py) that refuses unless HOME is inside a sandbox.
Checks: every test file carries the guard; each kind of test (py, sh, mjs) run by hand against a home holding a canary login
refuses at once, leaves the canary and the home untouched; a stray SANDBOX that isn't HOME's parent is no way past it; the same
file in a real sandbox gets past the guard. Run: tests/run-unit.sh home_guard"""
import os as _o, pwd as _pw, sys as _s  # #430 home guard: tests write fake logins under HOME, so never a real one
_h, _sb = _o.path.realpath(_o.environ.get("HOME") or "/nonexistent"), _o.path.realpath(_o.environ.get("SANDBOX") or "/nonexistent")
if not _o.environ.get("SANDBOX") or not (_h + "/").startswith(_sb + "/") or _h == _o.path.realpath(_pw.getpwuid(_o.getuid()).pw_dir):
    raise SystemExit("REFUSING to run %s: it writes fake logins under HOME (%s). Run it in a sandbox: tests/sandbox.sh python3 %s (or tests/run-unit.sh <name>)" % (_s.argv[0], _h, _s.argv[0]))
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import guard_tests  # noqa: E402

fails = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name + (f"  {detail}" if detail and not ok else ""))
    if not ok:
        fails.append(name)


# 1. every test file has the guard (a new test written without it fails here)
files = guard_tests.test_files()
bad = [str(p.relative_to(ROOT)) for p in files if not guard_tests.has_guard(p.read_text(), p)]
check(f"all {len(files)} test files carry the home guard", not bad and len(files) > 80, bad[:5])

# 2. by hand, against a home with a canary login: refused, nothing written
T = Path(tempfile.mkdtemp(dir=os.environ.get("TMPDIR")))
HOME = T / "realish-home"
(HOME / ".claude").mkdir(parents=True)
CANARY = HOME / ".claude" / ".credentials.json"
CANARY.write_text('{"claudeAiOauth": {"accessToken": "REAL-ACCESS", "refreshToken": "REAL-REFRESH"}}')
SETTINGS = HOME / ".claude" / "settings.json"
SETTINGS.write_text('{"theme": "real"}')


def snapshot():
    return sorted((str(p.relative_to(HOME)), p.read_bytes()) for p in HOME.rglob("*") if p.is_file())


before = snapshot()
S = ROOT / "skills/godfather/scripts/tests"
runs = {
    "a python test (test_vampire.py)": [sys.executable, str(S / "test_vampire.py")],
    "a python test (test_token_accounts.py)": [sys.executable, str(S / "test_token_accounts.py")],
    "a python test (test_accounts.py)": [sys.executable, str(S / "test_accounts.py")],
    "a unit test (test_setup.py)": [sys.executable, str(ROOT / "tests/unit/test_setup.py")],
    "a shell test (test_rc_new_token.sh)": ["bash", str(ROOT / "skills/session-tools/scripts/tests/test_rc_new_token.sh")],
    "a browser test (v_docket_ui.mjs)": ["node", str(S / "v_docket_ui.mjs")],
}
base = {"PATH": os.environ["PATH"], "HOME": str(HOME), "TMPDIR": str(T)}
for label, cmd in runs.items():
    for env_name, extra in (("no SANDBOX", {}), ("a SANDBOX elsewhere", {"SANDBOX": str(T / "elsewhere")})):
        r = subprocess.run(cmd, env={**base, **extra}, capture_output=True, text=True, timeout=60, cwd=str(T))
        check(f"{label}, {env_name}: refused", r.returncode != 0 and "REFUSING" in (r.stderr + r.stdout), (r.stderr + r.stdout)[-300:])
check("the canary login and settings are untouched, and nothing was added to the home", snapshot() == before, snapshot())

# 3. the real home of this account never passes, even with SANDBOX set to it or its parent
import pwd  # noqa: E402

real = pwd.getpwuid(os.getuid()).pw_dir
here_home = os.environ.get("HOME", "")
if os.path.realpath(real) != os.path.realpath(here_home):  # (inside a sandbox: the sandbox's HOME is not the real one)
    r = subprocess.run([sys.executable, str(S / "test_vampire.py")], env={"PATH": os.environ["PATH"], "HOME": real, "SANDBOX": real},
                       capture_output=True, text=True, timeout=60, cwd=str(T))
    check("the account's real home is refused even with SANDBOX set to it", r.returncode != 0 and "REFUSING" in r.stderr, r.stderr[-300:])
else:
    check("(skipped: this run's HOME is the real one)", False)

# 4. in a real sandbox the guard lets a test through (a tiny one)
tiny = T / "test_tiny.py"
tiny.write_text("import os\nprint('ran in', os.environ['HOME'])\n")
tiny.write_text(guard_tests.PY + tiny.read_text())
sb = T / "sb"
(sb / "home").mkdir(parents=True)
r = subprocess.run([sys.executable, str(tiny)], env={"PATH": os.environ["PATH"], "HOME": str(sb / "home"), "SANDBOX": str(sb)},
                   capture_output=True, text=True, timeout=60)
check("inside a sandbox the guard passes", r.returncode == 0 and "ran in" in r.stdout, r.stderr[-300:])

# 5. --apply puts the guard after a docstring and a __future__ import, and is a no-op the second time
f = T / "test_future.py"
f.write_text('#!/usr/bin/env python3\n"""doc"""\nfrom __future__ import annotations\nimport os\nprint(1)\n')
check("--apply puts the guard in", guard_tests.apply(f) is True)
text = f.read_text()
sb2 = T / "sb2"
(sb2 / "home").mkdir(parents=True)
r = subprocess.run([sys.executable, str(f)], env={"PATH": os.environ["PATH"], "HOME": str(sb2 / "home"), "SANDBOX": str(sb2)}, capture_output=True, text=True)
check("… after the docstring and the __future__ import (the file still compiles and runs)",
      r.returncode == 0 and text.index("from __future__") < text.index(guard_tests.MARK) and text.startswith("#!"), r.stderr[-300:])
check("… and a second --apply changes nothing", guard_tests.apply(f) is False and f.read_text() == text)

import shutil  # noqa: E402

shutil.rmtree(T, ignore_errors=True)
print(f"{'FAILED: ' + ', '.join(fails) if fails else 'all passed'}")
sys.exit(1 if fails else 0)
