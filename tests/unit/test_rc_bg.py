#!/usr/bin/env python3
"""#263 step 2: the parts of rc-new the background (claude --bg) backend needs: trusting a folder in Claude's own settings
(a background session can't be asked), and the process helpers going through portable's process table."""
from __future__ import annotations
import os as _o, pwd as _pw, sys as _s  # #430 home guard: tests write fake logins under HOME, so never a real one
_h, _sb = _o.path.realpath(_o.environ.get("HOME") or "/nonexistent"), _o.path.realpath(_o.environ.get("SANDBOX") or "/nonexistent")
if not _o.environ.get("SANDBOX") or not (_h + "/").startswith(_sb + "/") or _h == _o.path.realpath(_pw.getpwuid(_o.getuid()).pw_dir):
    raise SystemExit("REFUSING to run %s: it writes fake logins under HOME (%s). Run it in a sandbox: tests/sandbox.sh python3 %s (or tests/run-unit.sh <name>)" % (_s.argv[0], _h, _s.argv[0]))

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills/session-tools/scripts"))
HOME = Path(os.environ["HOME"])
fails = 0


def check(name, got, want=True):
    global fails
    if got != want:
        fails += 1
        print(f"FAIL {name}: got {got!r}, want {want!r}")
    else:
        print(f"ok   {name}")


import portable  # noqa: E402
import rc  # noqa: E402

os.environ.pop("CLAUDE_CONFIG_DIR", None)
f = HOME / ".claude.json"
f.write_text(json.dumps({"oauthAccount": {"emailAddress": "a@example.com"}, "projects": {"/other": {"hasTrustDialogAccepted": False}}}))
check("claude.json is ~/.claude.json by default", rc.claude_json_path(), f)
check("trusting a folder succeeds", rc.trust_folder(HOME / "proj"))
d = json.loads(f.read_text())
check("… the folder is trusted", d["projects"][str(HOME / "proj")]["hasTrustDialogAccepted"], True)
check("… the login and the other folders are untouched", (d["oauthAccount"]["emailAddress"], d["projects"]["/other"]), ("a@example.com", {"hasTrustDialogAccepted": False}))
check("trusting again changes nothing", rc.trust_folder(HOME / "proj") and json.loads(f.read_text()) == d)
os.environ["CLAUDE_CONFIG_DIR"] = str(HOME / ".claude2")
(HOME / ".claude2").mkdir()
check("another account's file is its own", rc.claude_json_path(), HOME / ".claude2/.claude.json")
check("… made when it isn't there", rc.trust_folder(HOME / "proj2") and (HOME / ".claude2/.claude.json").is_file(), True)

me = os.getpid()
check("the process table has this process", any(p == me for p, _pp, _n, _r in portable.process_table()), True)
check("parent_of finds the parent", rc.parent_of(me), str(os.getppid()))
check("children_of finds a child", rc.children_of(os.getppid()).count(str(me)), 1)
check("rss_mb is a number of megabytes", rc.rss_mb(me).isdigit(), True)

print(f"\n{fails} failed" if fails else "\nall ok")
sys.exit(1 if fails else 0)
