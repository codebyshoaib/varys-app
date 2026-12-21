#!/usr/bin/env python3
"""#263 quick win 1: a gate that crashes fails CLOSED for an unattended pretool call, with a break-glass.

  - a crash inside the pretool role (gate_rules won't import) denies the call and logs it
  - the permission role stays silent on a crash (the prompt shows)
  - hook input that isn't JSON is denied in pretool
  - `q gate breakglass` lets calls through while it lasts (logged); `q gate off` and expiry close it again
  - a worker can't run `q gate`

Run: tests/sandbox.sh python3 tests/test_gate_failclosed.py"""
import os as _o, pwd as _pw, sys as _s  # #430 home guard: tests write fake logins under HOME, so never a real one
_h, _sb = _o.path.realpath(_o.environ.get("HOME") or "/nonexistent"), _o.path.realpath(_o.environ.get("SANDBOX") or "/nonexistent")
if not _o.environ.get("SANDBOX") or not (_h + "/").startswith(_sb + "/") or _h == _o.path.realpath(_pw.getpwuid(_o.getuid()).pw_dir):
    raise SystemExit("REFUSING to run %s: it writes fake logins under HOME (%s). Run it in a sandbox: tests/sandbox.sh python3 %s (or tests/run-unit.sh <name>)" % (_s.argv[0], _h, _s.argv[0]))
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

S = Path(__file__).resolve().parent.parent
T = Path(tempfile.mkdtemp(prefix="gatefc-"))
STATE = T / "state"
BROKEN = T / "broken"
BROKEN.mkdir()
shutil.copy(S / "q-gate", BROKEN / "q-gate")
(BROKEN / "gate_rules.py").write_text("raise RuntimeError('boom')\n")
BASE = {**os.environ, "OPQ_STATE": str(STATE), "OPQ_UNATTENDED": "1", "OPQ_TASK": "7", "OPQ_CONFIG": str(T / "none"),
        "OPQ_DB": str(T / "q.db"), "HOME": str(T)}
BASE.pop("OPQ_ROLE", None)
CALL = json.dumps({"tool_name": "Bash", "tool_input": {"command": "ls"}, "cwd": str(T)})


def gate(role, stdin=CALL, env=None):
    r = subprocess.run([sys.executable, str(BROKEN / "q-gate"), role], input=stdin, capture_output=True, text=True,
                       env={**BASE, **(env or {})}, timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout) if r.stdout.strip() else None


def q(*a, env=None):
    return subprocess.run([sys.executable, str(S / "q"), "gate", *a], capture_output=True, text=True,
                          env={**BASE, "OPQ_UNATTENDED": "", **(env or {})}, timeout=60)


def decisions():
    f = STATE / "gate.jsonl"
    return [json.loads(x) for x in f.read_text().splitlines()] if f.exists() else []


# 1. a crash in pretool: denied
r = gate("pretool")
assert r and r["hookSpecificOutput"]["permissionDecision"] == "deny", r
assert "fails closed" in r["hookSpecificOutput"]["permissionDecisionReason"]
assert any(d.get("category") == "gate-crash" and d.get("decision") == "deny" for d in decisions()), decisions()

# 2. bad JSON in pretool: denied; in permission: silent
r = gate("pretool", stdin="not json")
assert r and r["hookSpecificOutput"]["permissionDecision"] == "deny", r
assert gate("permission", stdin="not json") is None

# 3. the permission role stays silent on a crash, and a session that isn't unattended is never denied
assert gate("permission", env={"OPQ_UNATTENDED": "1"}) is None
assert gate("pretool", env={"OPQ_UNATTENDED": ""}) is None

# 4. break-glass: through (logged), then off, then closed again
out = q("breakglass", "1")
assert out.returncode == 0 and "break-glass on for 1h" in out.stdout, (out.stdout, out.stderr)
assert gate("pretool") is None
assert any("break-glass" in d.get("reason", "") for d in decisions())
assert "on for another" in q("status").stdout
assert q("off").returncode == 0
assert gate("pretool")["hookSpecificOutput"]["permissionDecision"] == "deny"
assert "off" in q("status").stdout

# 5. expiry
STATE.mkdir(parents=True, exist_ok=True)
(STATE / "gate-breakglass").write_text(json.dumps({"until": time.time() - 5}))
assert gate("pretool")["hookSpecificOutput"]["permissionDecision"] == "deny"

# 6. the cap, and a worker can't open the gate
q("breakglass", "99")
assert 23.9 * 3600 < json.loads((STATE / "gate-breakglass").read_text())["until"] - time.time() <= 24 * 3600 + 5
q("off")
for env in ({"OPQ_ROLE": "worker"}, {"OPQ_ROLE": "planner"}, {"OPQ_UNATTENDED": "1"}):
    r = q("breakglass", env=env)
    assert r.returncode != 0 and "only the operator" in (r.stderr + r.stdout), (env, r.stdout, r.stderr)
    assert not (STATE / "gate-breakglass").exists()

shutil.rmtree(T, ignore_errors=True)
print("gate fail-closed ok")
