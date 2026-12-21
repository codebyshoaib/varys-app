#!/usr/bin/env python3
"""#440 (11 Dec): a --kind check schedule died with "TypeError: expected str, bytes or os.PathLike object, not NoneType".
account_env() says "unset CLAUDE_CONFIG_DIR" for the default account (~/.claude) with a None value; _run_check (and the monitor's
"why" explainer) put it straight into subprocess's env. Now one helper (opq.claude_env) drops the None, and both use it.

Run: tests/sandbox.sh python3 tests/test_run_env.py"""
import os as _o, pwd as _pw, sys as _s  # #430 home guard: tests write fake logins under HOME, so never a real one
_h, _sb = _o.path.realpath(_o.environ.get("HOME") or "/nonexistent"), _o.path.realpath(_o.environ.get("SANDBOX") or "/nonexistent")
if not _o.environ.get("SANDBOX") or not (_h + "/").startswith(_sb + "/") or _h == _o.path.realpath(_pw.getpwuid(_o.getuid()).pw_dir):
    raise SystemExit("REFUSING to run %s: it writes fake logins under HOME (%s). Run it in a sandbox: tests/sandbox.sh python3 %s (or tests/run-unit.sh <name>)" % (_s.argv[0], _h, _s.argv[0]))
import os
import sys
import tempfile
from pathlib import Path

T = Path(tempfile.mkdtemp(prefix="runenv-"))
HERE = Path(__file__).resolve().parent.parent
fake = T / "claude"
fake.write_text('#!/bin/sh\necho "cfg=${CLAUDE_CONFIG_DIR:-unset} role=$OPQ_ROLE"\n')
fake.chmod(0o755)
os.environ.update(OPQ_DB=f"{T}/q.db", OPQ_STATE=f"{T}/state", OPQ_CONFIG=f"{T}/config", OPQ_DATA=str(T), OPQ_NO_KICK="1")
for k in ("OPQ_ROLE", "OPQ_TASK", "OPQ_SESSION", "OPQ_UNATTENDED", "CLAUDE_CONFIG_DIR"):
    os.environ.pop(k, None)
home = Path(os.environ["HOME"])
(T / "config").write_text(f"ACCOUNTS=main={home}/.claude,second={T}/second\nGODFATHER_ACCOUNT=main\nCLAUDE_BIN={fake}\n")
sys.path.insert(0, str(HERE))
import opq  # noqa: E402

fails = 0


def check(name, got, want=True):
    global fails
    if got != want:
        fails += 1
        print(f"FAIL {name}: got {got!r}, want {want!r}")


check("the default account's env says unset (None)", opq.account_env("main"), {"CLAUDE_CONFIG_DIR": None})
env = opq.claude_env("main", OPQ_ROLE="schedule")
check("claude_env drops the None and unsets CLAUDE_CONFIG_DIR", ("CLAUDE_CONFIG_DIR" in env, env["OPQ_ROLE"]), (False, "schedule"))
check("…whatever the parent had", "CLAUDE_CONFIG_DIR" in opq.claude_env("main"), False)
os.environ["CLAUDE_CONFIG_DIR"] = "/somewhere/else"
check("…even when the parent process has one", "CLAUDE_CONFIG_DIR" in opq.claude_env("main"), False)
env2 = opq.claude_env("second")
check("another account sets its folder", env2["CLAUDE_CONFIG_DIR"], str(T / "second"))
check("no value in it is None", None in env.values() or None in env2.values(), False)
os.environ.pop("CLAUDE_CONFIG_DIR")

ok, said = opq._run_check({"action": "is it up?"})
check("a --kind check on the default account runs (no TypeError)", (ok, said), (True, "cfg=unset role=schedule"))
(T / "config").write_text(f"ACCOUNTS=main={home}/.claude,second={T}/second\nGODFATHER_ACCOUNT=second\nCLAUDE_BIN={fake}\n")
ok, said = opq._run_check({"action": "is it up?"})
check("…and on another account", (ok, said), (True, f"cfg={T}/second role=schedule"))

import subprocess  # noqa: E402
from unittest import mock  # noqa: E402
with mock.patch.object(subprocess, "run", side_effect=TypeError("expected str, bytes or os.PathLike object, not NoneType")):
    ok, said = opq._run_check({"action": "is it up?"})
check("a TypeError from the runner is one failed check, not a crash", (ok, said), (False, "the check failed: TypeError"))

print("run_env: " + ("all ok" if not fails else f"{fails} FAILED"))
sys.exit(1 if fails else 0)
