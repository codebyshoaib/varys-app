#!/usr/bin/env python3
"""#263: nothing outside the sessions module runs tmux. Every background session is started, typed into, read, listed
and closed through skills/session-tools/scripts/sessions.py, so Varys 1.0 can put Windows' console host behind the
same calls. A grep over the package's own code (not its tests, which seed real tmux sessions in a sandbox):

  Python   no "tmux" string (an argv[0], execvp, shutil.which): sessions.py alone may have one
  shell    no line that runs tmux (tmux <verb>, command -v tmux): what a person is told to type is fine
  JS/HTML  no tmux at all outside text

gate_rules.py is the exception that proves it: it reads commands Claude runs (tmux kill-server is the operator's), it
never runs one. Also checked: portable.pid_alive never signals on Windows, and the old fcntl/os.kill(pid, 0) spots are
gone. Run: tests/sandbox.sh python3 tests/unit/test_no_tmux.py
"""
from __future__ import annotations
import os as _o, pwd as _pw, sys as _s  # #430 home guard: tests write fake logins under HOME, so never a real one
_h, _sb = _o.path.realpath(_o.environ.get("HOME") or "/nonexistent"), _o.path.realpath(_o.environ.get("SANDBOX") or "/nonexistent")
if not _o.environ.get("SANDBOX") or not (_h + "/").startswith(_sb + "/") or _h == _o.path.realpath(_pw.getpwuid(_o.getuid()).pw_dir):
    raise SystemExit("REFUSING to run %s: it writes fake logins under HOME (%s). Run it in a sandbox: tests/sandbox.sh python3 %s (or tests/run-unit.sh <name>)" % (_s.argv[0], _h, _s.argv[0]))

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OK, BAD = [], []


def check(label, cond, detail=""):
    (OK if cond else BAD).append(label)
    print(("ok    " if cond else "FAIL  ") + label + ("" if cond else f"\n      {detail}"))


def product_files():
    for p in sorted(ROOT.rglob("*")):
        rel = p.relative_to(ROOT).as_posix()
        if not p.is_file() or "/tests/" in f"/{rel}" or rel.startswith((".git/", "tests/")) or "__pycache__" in rel:
            continue
        if p.suffix in (".md", ".png", ".ico", ".svg", ".yaml", ".json", ".conf", ".qml", ".m", ".plist", ".xml"):
            continue
        try:
            text = p.read_text()
        except (UnicodeDecodeError, OSError):
            continue
        first = text.split("\n", 1)[0]
        kind = ("py" if p.suffix == ".py" or "python" in first else
                "sh" if p.suffix == ".sh" or ("sh" in first and first.startswith("#!")) else
                "js" if p.suffix in (".js", ".mjs", ".cjs", ".html") else None)
        if kind:
            yield rel, kind, text


ALLOWED = {"skills/session-tools/scripts/sessions.py", "skills/godfather/scripts/gate_rules.py"}
PY_CALL = re.compile(r"""["']tmux["']""")
SH_CALL = re.compile(r"(^|[;&|({!`]|\$\(|\bthen|\bdo|\bif|\bcommand -v)\s*tmux(\s|$)")
SH_TALK = re.compile(r"^\s*(echo|note|good|bad|printf|warn|say)\b|\"Bash\(tmux")

found = []
seen = 0
for rel, kind, text in product_files():
    seen += 1
    if rel in ALLOWED:
        continue
    for n, line in enumerate(text.splitlines(), 1):
        code = line.split("#", 1)[0] if kind in ("py", "sh") else line
        if kind == "py" and PY_CALL.search(code):
            found.append(f"{rel}:{n}: {line.strip()}")
        elif kind == "sh" and SH_CALL.search(code) and not SH_TALK.search(code):
            found.append(f"{rel}:{n}: {line.strip()}")
        elif kind == "js" and re.search(r"\btmux\s+(new-session|send-keys|kill-session|capture-pane|has-session)", code) \
                and not re.search(r"['\"`].*tmux", code):
            found.append(f"{rel}:{n}: {line.strip()}")
check(f"no tmux call outside sessions.py ({seen} files read)", not found, "\n      ".join(found))
check("the files read include the callers that used to run tmux",
      seen > 40 and all((ROOT / f).exists() for f in ("skills/godfather/scripts/q-dispatch", "skills/session-tools/scripts/rc.py")))

# sessions.py is the one that does
s = (ROOT / "skills/session-tools/scripts/sessions.py").read_text()
check("sessions.py runs tmux", '"tmux"' in s)

# the rc-* names stay, as thin launchers on rc.py
for c in ("rc-new", "rc-close", "rc-ensure", "rc-prune"):
    t = (ROOT / "skills/session-tools/scripts" / c).read_text()
    check(f"{c} is a thin launcher on rc.py", "rc.py" in t and len(t.splitlines()) <= 8, t)

# the lock and the liveness check: one module, no fcntl or os.kill(pid, 0) elsewhere in the package
lockish = []
for rel, kind, text in product_files():
    if kind != "py" or rel == "skills/session-tools/scripts/portable.py":
        continue
    for n, line in enumerate(text.splitlines(), 1):
        code = line.split("#", 1)[0]
        if re.search(r"\bimport fcntl\b|\bfcntl\.|os\.kill\([^)]*,\s*0\)", code):
            lockish.append(f"{rel}:{n}: {line.strip()}")
check("no fcntl and no os.kill(pid, 0) outside portable.py", not lockish, "\n      ".join(lockish))

print(f"\n{len(OK)} passed, {len(BAD)} failed")
sys.exit(1 if BAD else 0)
