#!/usr/bin/env python3
"""#43 Phase 5: Varys adds, renames and removes a Claude account. `q account add` makes the next config folder
(~/.claude3), opens Claude in tmux with it and walks its first screens to the sign-in link; `q account code` types the
code the operator got, checks the login landed (has_login), then sets the account up: the gate hook (and the bypass
acceptance the other accounts already have), the skill links, a place in ACCOUNTS with default sessions and a colour;
it says whether usage reads. Rename and remove carry every setting along; remove never deletes the folder.
Against the stand-in claude (tests/fakes/claude) in the sandbox's own tmux. Run: tests/sandbox.sh python3 tests/test_accounts.py"""
import os as _o, pwd as _pw, sys as _s  # #430 home guard: tests write fake logins under HOME, so never a real one
_h, _sb = _o.path.realpath(_o.environ.get("HOME") or "/nonexistent"), _o.path.realpath(_o.environ.get("SANDBOX") or "/nonexistent")
if not _o.environ.get("SANDBOX") or not (_h + "/").startswith(_sb + "/") or _h == _o.path.realpath(_pw.getpwuid(_o.getuid()).pw_dir):
    raise SystemExit("REFUSING to run %s: it writes fake logins under HOME (%s). Run it in a sandbox: tests/sandbox.sh python3 %s (or tests/run-unit.sh <name>)" % (_s.argv[0], _h, _s.argv[0]))
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

T = Path(tempfile.mkdtemp())
HOME = Path(os.environ.get("HOME", T))
HERE = Path(__file__).resolve().parent.parent
FAKE = HERE.parent.parent.parent / "tests" / "fakes" / "claude"
for d in (".claude", ".claude2"):
    (HOME / d).mkdir(parents=True, exist_ok=True)
    (HOME / d / ".credentials.json").write_text(json.dumps({"claudeAiOauth": {"accessToken": "x", "refreshToken": "y", "expiresAt": 9999999999999}}))
(HOME / ".claude" / "settings.json").write_text(json.dumps({"skipDangerousModePermissionPrompt": True}))
os.environ.update(OPQ_DB=f"{T}/q.db", OPQ_STATE=f"{T}/state", OPQ_CONFIG=f"{T}/config", OPQ_DATA=str(T), OPQ_NO_KICK="1", OPQ_LOGIN_WAIT="6")
for k in ("OPQ_ROLE", "OPQ_TASK", "OPQ_SESSION", "OPQ_UNATTENDED"):
    os.environ.pop(k, None)
Path(f"{T}/config").write_text(f"ACCOUNTS=main={HOME}/.claude,second={HOME}/.claude2\nTARGET_PRESENT=main=1,second=2\nTARGET_AWAY=main=2,second=3\n"
                               f"LAUNCH_CAP=main=85,second=95\nCLAUDE_BIN={FAKE}\nTRUST_DIRS={HOME}/work\n")
sys.path.insert(0, str(HERE))
import opq  # noqa: E402

fails = 0


def check(name, ok, got=None):
    global fails
    if not ok:
        fails += 1
        print(f"FAIL {name}" + (f": got {got!r}" if got is not None else ""))


def q(*args, env=None):
    return subprocess.run([sys.executable, str(HERE / "q"), *args], capture_output=True, text=True, env={**os.environ, **(env or {})}, timeout=120)


con = opq.db()
q("add", "a task for second", "--account", "second")

r = q("account", "add")
out = r.stdout + r.stderr
check("q account add starts the login", r.returncode == 0, out)
check("… names the next account and folder", "third" in out and ".claude3" in out, out)
check("… the folder is made", (HOME / ".claude3").is_dir())
check("… and hands over the whole sign-in link", "https://claude.ai/oauth/authorize?code=true&client_id=fake-client" in out
      and "state=fake-state-1234567890" in out, out)
check("… without adding it yet", "third" not in opq.config()["ACCOUNTS"])
st = opq.kv_get(con, "account_add")
check("… and remembers where it is", st and json.loads(st)["name"] == "third", st)

r = q("account", "code", "notacode")
check("a wrong code is refused", r.returncode != 0 and "didn't" in (r.stdout + r.stderr).lower(), r.stdout + r.stderr)
check("… nothing added", "third" not in opq.config()["ACCOUNTS"])

r = q("account", "code", "FAKE-CODE-123#abcd")
out = r.stdout + r.stderr
check("the right code logs in and sets it up", r.returncode == 0 and "Logged in" in out, out)
s = json.loads((HOME / ".claude3" / "settings.json").read_text())
hooks = json.dumps(s.get("hooks", {}))
check("… the gate hook", "q-gate" in hooks and "PermissionRequest" in hooks, s)
check("… the bypass acceptance the others have", s.get("skipDangerousModePermissionPrompt") is True, s)
cfg = opq.config()
check("… in ACCOUNTS", opq.kv_list(cfg["ACCOUNTS"]).get("third", "").endswith(".claude3"), cfg["ACCOUNTS"])
L = {a["name"]: a for a in opq.limits()}
check("… with default sessions", (L["third"]["present"], L["third"]["away"]) == (1, 2), L.get("third"))
check("… and its own colour", L["third"]["colour"] not in (L["main"]["colour"], L["second"]["colour"]), [a["colour"] for a in L.values()])
check("… says whether usage reads", "usage" in out.lower(), out)
check("… and that its folders are trusted", "trusted" in out.lower(), out)
check("… the login session is closed", "gf-login-third" not in subprocess.run(["tmux", "ls"], capture_output=True, text=True).stdout)
check("… and nothing is left half-done", opq.kv_get(con, "account_add") in (None, ""))
ev = [e["text"] for e in con.execute("SELECT text FROM events WHERE kind='account'")]
check("an audit line", any("third" in e for e in ev), ev)

r = q("account", "add", "fourth", "--dir", str(HOME / ".claude"))
check("an account's folder can't be reused", r.returncode != 0, r.stdout + r.stderr)
r = q("account", "add", "x", env={"OPQ_ROLE": "worker", "OPQ_TASK": "1"})
check("a worker can't add an account", r.returncode != 0, r.stdout)

# rename carries every setting along
q("limits", "third", "--5h", "80/90")
r = q("account", "rename", "second", "spare")
check("q account rename", r.returncode == 0, r.stdout + r.stderr)
cfg = opq.config()
check("… ACCOUNTS", "spare=" in cfg["ACCOUNTS"] and "second=" not in cfg["ACCOUNTS"], cfg["ACCOUNTS"])
check("… its caps and sessions", opq.kv_list(cfg["LAUNCH_CAP"]).get("spare") == "95" and opq.kv_list(cfg["TARGET_AWAY"]).get("spare") == "3",
      [cfg["LAUNCH_CAP"], cfg["TARGET_AWAY"]])
check("… an open task that asked for it", con.execute("SELECT account FROM tasks WHERE id=1").fetchone()[0] == "spare")
r = q("account", "rename", "spare", "main")
check("a taken name is refused", r.returncode != 0, r.stdout)

# remove: no new work there; the folder and its login stay
r = q("account", "rm", "third")
out = r.stdout + r.stderr
check("q account rm", r.returncode == 0 and "third" not in opq.config()["ACCOUNTS"], out)
check("… its settings go too", "third" not in opq.config()["LAUNCH_CAP"] and "third" not in opq.config()["TARGET_PRESENT"], opq.config()["LAUNCH_CAP"])
check("… the folder stays", (HOME / ".claude3" / ".credentials.json").exists())
check("… and how to delete it is said, not done", ".claude3" in out and "yours" in out.lower(), out)
r = q("account", "rm", "main")
check("the first account can't be removed", r.returncode != 0, r.stdout)

print("ok" if not fails else f"{fails} failed")
sys.exit(1 if fails else 0)
