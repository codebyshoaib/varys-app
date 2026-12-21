#!/usr/bin/env python3
"""#384: an account spec `vampire:<seat>[@folder]` (#334) is never a path. Setup read ACCOUNTS=acme28=vampire:acme28@~/.claude3
as a folder named "vampire:acme28@~/.claude3" (~ not expanded, relative to wherever setup ran), then made it and put the gate
hook and the skill links in it. Now: parse_accounts gives the seat's real folder (~ expanded); the spec itself is kept when
ACCOUNTS is written back; the gate treats the real folder as protected; nothing is created under the working folder.
Run: tests/sandbox.sh python3 tests/test_setup_vampire_spec.py"""
import os as _o, pwd as _pw, sys as _s  # #430 home guard: tests write fake logins under HOME, so never a real one
_h, _sb = _o.path.realpath(_o.environ.get("HOME") or "/nonexistent"), _o.path.realpath(_o.environ.get("SANDBOX") or "/nonexistent")
if not _o.environ.get("SANDBOX") or not (_h + "/").startswith(_sb + "/") or _h == _o.path.realpath(_pw.getpwuid(_o.getuid()).pw_dir):
    raise SystemExit("REFUSING to run %s: it writes fake logins under HOME (%s). Run it in a sandbox: tests/sandbox.sh python3 %s (or tests/run-unit.sh <name>)" % (_s.argv[0], _h, _s.argv[0]))
import os
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
HOME = Path(os.environ.get("HOME") or tempfile.mkdtemp())
CWD = Path(tempfile.mkdtemp())
os.chdir(CWD)
ok = True


def check(label, cond, extra=""):
    global ok
    print(("ok   " if cond else "FAIL ") + label + ("" if cond else f"  {extra}"))
    ok &= bool(cond)


import godfather_setup as gs  # noqa: E402

SPEC = "vampire:acme28@~/.claude3"
FULL = {"ACCOUNTS": f"main=~/.claude,acme28={SPEC}", "PROJECTS": "~/x", "OFF_HOURS": "19:00-07:00", "UI_PORT": 8775, "TRACKER": "none",
        "DISPLAY_NAME": "Varys"}
accts = gs.parse_accounts(f"main=~/.claude,second=~/.claude2,acme28={SPEC}")
d = dict(accts)
check("a vampire spec resolves to its folder", d["acme28"] == str(HOME / ".claude3"), d["acme28"])
check("an ordinary account is unchanged", d["main"] == str(HOME / ".claude"), d["main"])
d2 = dict(gs.parse_accounts("v=vampire:seat9"))
check("a spec without a folder uses the default folder", d2["v"].endswith("/varys/vampire/seat9"), d2["v"])
check("ACCOUNTS is written back with the spec intact",
      gs.settings_from(FULL)["ACCOUNTS"] == f"main=~/.claude,acme28={SPEC}",
      gs.settings_from(FULL)["ACCOUNTS"])
check("a folder given as vampire:seat@~/x keeps its tilde", gs.account_specs("v=vampire:s@~/a/b")["v"] == "vampire:s@~/a/b")

gs.CURRENT = Path(tempfile.mkdtemp())
gs.skill_links([(n, p) for n, p in accts if n == "acme28"], add=True)
check("the skills were linked in the seat's real folder", (HOME / ".claude3" / "skills" / "varys").is_symlink())
check("nothing was made under the working folder", not any(CWD.iterdir()), str(list(CWD.iterdir())))
import gate_rules  # noqa: E402
cfg = Path(tempfile.mkdtemp()) / "config"
cfg.write_text(f"ACCOUNTS=main=~/.claude,acme28={SPEC}\n")
os.environ["OPQ_CONFIG"] = str(cfg)
import importlib  # noqa: E402
importlib.reload(gate_rules)
check("the gate protects the seat's real folder", str(HOME / ".claude3") in gate_rules._account_dirs(), str(gate_rules._account_dirs()))
check("and no spec-shaped path", not any("vampire:" in x for x in gate_rules._account_dirs()), str(gate_rules._account_dirs()))
sys.exit(0 if ok else 1)
