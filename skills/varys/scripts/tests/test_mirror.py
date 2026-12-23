#!/usr/bin/env python3
"""Task #31: opq_mirror mirrors main's seat (~/.claude) into a token seat (~/.claude2): skills, plugins, agents,
commands and CLAUDE.md by links; hooks, plugins, marketplaces, non-secret env and preferences merged into its
settings.json (its token, gate hook and mode 600 kept); main's MCP servers into its .claude.json. Never main's
credentials, never a value printed. Run: tests/sandbox.sh python3 tests/test_mirror.py"""
import os as _o, pwd as _pw, sys as _s  # #430 home guard: tests write fake logins under HOME, so never a real one
_h, _sb = _o.path.realpath(_o.environ.get("HOME") or "/nonexistent"), _o.path.realpath(_o.environ.get("SANDBOX") or "/nonexistent")
if not _o.environ.get("SANDBOX") or not (_h + "/").startswith(_sb + "/") or _h == _o.path.realpath(_pw.getpwuid(_o.getuid()).pw_dir):
    raise SystemExit("REFUSING to run %s: it writes fake logins under HOME (%s). Run it in a sandbox: tests/sandbox.sh python3 %s (or tests/run-unit.sh <name>)" % (_s.argv[0], _h, _s.argv[0]))
import contextlib
import io
import json
import os
import stat
import sys
from pathlib import Path

HOME = Path(os.environ["HOME"])
HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
import opq_mirror as M  # noqa: E402

PREFIX = "sk-" + "ant-" + "oat01-"  # composed, never a literal
SEAT_TOKEN = PREFIX + "S" * 95
MAIN_SECRET = "main-secret-" + "x" * 20
fails = 0


def check(name, ok, got=None):
    global fails
    print(("ok   " if ok else "FAIL ") + name + ("" if ok or got is None else f"  (got {got!r})"))
    fails += 0 if ok else 1


def w(p: Path, data, mode=0o644):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(data if isinstance(data, str) else json.dumps(data))
    os.chmod(p, mode)


# ---- a main seat ----
main, seat, ext = HOME / ".claude", HOME / ".claude2", HOME / "ext"
for n in ("ab-testing", "example-skill"):
    w(ext / "skills" / n / "SKILL.md", "---\nname: x\n---\n")
w(ext / "varys" / "SKILL.md", "v")
(main / "skills").mkdir(parents=True)
for n in ("ab-testing", "example-skill"):
    (main / "skills" / n).symlink_to(ext / "skills" / n)
(main / "skills" / "varys").symlink_to(ext / "varys")
w(main / "skills" / "local-one" / "SKILL.md", "l")
w(main / "skills" / "synced" / "bucket1" / "pdf" / "SKILL.md", "p")
w(main / "skills" / "synced" / "bucket1" / "manifest.json", "{}")
w(main / "skills" / ".trash" / "old" / "SKILL.md", "t")
w(main / "plugins" / "installed_plugins.json", {"version": 2, "plugins": {}})
w(main / "plugins" / "known_marketplaces.json", {})
(main / "plugins" / "cache" / "mk").mkdir(parents=True)
(main / "plugins" / "marketplaces" / "mk").mkdir(parents=True)
w(main / "plugins" / "store" / "x.json", "{}")
w(main / "agents" / "a.md", "agent")
w(main / "CLAUDE.md", "# rules")
w(main / ".credentials.json", {"claudeAiOauth": {"accessToken": MAIN_SECRET}}, 0o600)
gate = {"type": "command", "command": 'python3 "/v/q-gate" permission', "timeout": 30, "_managedBy": "varys"}
main_settings = {
    "env": {"EXAMPLE_PIN_VERSION": "v1", "SOME_API_KEY": MAIN_SECRET, "GITHUB_TOKEN": MAIN_SECRET},
    "permissions": {"allow": ["mcp__pencil"], "defaultMode": "bypassPermissions"},
    "model": "opus", "claudeInChromeDefaultEnabled": True, "skipDangerousModePermissionPrompt": True,
    "apiKeyHelper": "/bin/echo " + MAIN_SECRET,
    "hooks": {"PermissionRequest": [{"matcher": "*", "hooks": [dict(gate)]}],
              "PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "bash /h/a.sh", "_managedBy": "s"}]}]},
    "enabledPlugins": {"p1@mk": True}, "extraKnownMarketplaces": {"mk": {"source": {"source": "github", "repo": "o/r"}}},
}
w(main / "settings.json", main_settings)
w(HOME / ".claude.json", {"oauthAccount": {"emailAddress": "main@example.org"}, "mcpServers": {
    "example-data": {"type": "http", "url": "https://d.example/mcp"}, "pencil": {"type": "stdio", "command": "/p"}}})

# ---- a token seat, as q account add --token leaves it ----
(seat / "skills").mkdir(parents=True)
(seat / "skills" / "varys").symlink_to(ext / "varys")
(seat / "skills" / "own").mkdir()
w(seat / "plugins" / "store" / "y.json", "{}")
seat_settings = {"env": {"CLAUDE_CODE_OAUTH_TOKEN": SEAT_TOKEN, "EXAMPLE_PIN_VERSION": "seat-own"},
                 "permissions": {"defaultMode": "bypassPermissions"}, "model": "sonnet",
                 "hooks": {"PermissionRequest": [{"matcher": "*", "hooks": [dict(gate)]}]}}
w(seat / "settings.json", seat_settings, 0o600)
w(seat / ".claude.json", {"theme": "dark"}, 0o600)

# ---- a dry run changes nothing ----
before = (seat / "settings.json").read_text()
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    rc = M.main(["--to", str(seat), "--dry-run"])
out = buf.getvalue()
check("dry run exits 0", rc == 0, rc)
check("dry run: settings untouched", (seat / "settings.json").read_text() == before)
check("dry run: no skill link made", not (seat / "skills" / "ab-testing").exists())
check("dry run says so", "dry run" in out)

# ---- the real run ----
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    rc = M.main(["--to", str(seat)])
out = buf.getvalue()
check("run exits 0", rc == 0, rc)
for n in ("ab-testing", "example-skill"):
    p = seat / "skills" / n
    check(f"skill {n} linked straight to its target", p.is_symlink() and os.readlink(p) == str(ext / "skills" / n), os.readlink(p) if p.is_symlink() else None)
check("a real skill folder in main is linked", os.readlink(seat / "skills" / "local-one") == str(main / "skills" / "local-one"))
check("a synced skill is linked one by one", os.readlink(seat / "skills" / "pdf") == str(main / "skills" / "synced" / "bucket1" / "pdf"))
check("the synced bucket itself is not linked", not (seat / "skills" / "synced").exists())
check(".trash is not linked", not (seat / "skills" / ".trash").exists() and not (seat / "skills" / "old").exists())
check("the seat's varys link kept", os.readlink(seat / "skills" / "varys") == str(ext / "varys"))
check("the seat's own skill folder kept", (seat / "skills" / "own").is_dir() and not (seat / "skills" / "own").is_symlink())
for n in ("installed_plugins.json", "known_marketplaces.json", "cache", "marketplaces"):
    check(f"plugins/{n} linked", (seat / "plugins" / n).is_symlink() and os.path.realpath(seat / "plugins" / n) == str(main / "plugins" / n))
check("plugins/store stays the seat's own", not (seat / "plugins" / "store").is_symlink() and (seat / "plugins" / "store" / "y.json").exists())
check("agents/ linked", os.path.realpath(seat / "agents") == str(main / "agents"))
check("CLAUDE.md linked", os.path.realpath(seat / "CLAUDE.md") == str(main / "CLAUDE.md"))
check("commands/ not made (main has none)", not (seat / "commands").exists())
check("main's credentials never linked or copied", not (seat / ".credentials.json").exists())

s = json.loads((seat / "settings.json").read_text())
check("settings stays mode 600", stat.S_IMODE(os.stat(seat / "settings.json").st_mode) == 0o600, oct(stat.S_IMODE(os.stat(seat / "settings.json").st_mode)))
check("seat's token kept", s["env"]["CLAUDE_CODE_OAUTH_TOKEN"] == SEAT_TOKEN)
check("seat's own env value wins", s["env"]["EXAMPLE_PIN_VERSION"] == "seat-own")
check("secret-looking env left out", "SOME_API_KEY" not in s["env"] and "GITHUB_TOKEN" not in s["env"], list(s["env"]))
check("apiKeyHelper never copied", "apiKeyHelper" not in s)
check("seat's own model wins", s["model"] == "sonnet")
check("other prefs come over", s.get("claudeInChromeDefaultEnabled") is True and s.get("skipDangerousModePermissionPrompt") is True)
check("enabledPlugins merged", s["enabledPlugins"] == {"p1@mk": True})
check("extraKnownMarketplaces merged", "mk" in s["extraKnownMarketplaces"])
check("permissions.allow merged", s["permissions"]["allow"] == ["mcp__pencil"] and s["permissions"]["defaultMode"] == "bypassPermissions")
pr = [h["command"] for g in s["hooks"]["PermissionRequest"] for h in g["hooks"]]
check("gate hook once, not doubled", pr == ['python3 "/v/q-gate" permission'], pr)
check("main's PreToolUse hook added with its keys", s["hooks"]["PreToolUse"][0]["hooks"][0] == {"type": "command", "command": "bash /h/a.sh", "_managedBy": "s"})
check("no backup copy of the token beside settings", not [p for p in seat.iterdir() if p.name.startswith("settings.json") and p.name != "settings.json"])
check("output never shows a secret or the token", MAIN_SECRET not in out and SEAT_TOKEN not in out)

j = json.loads((seat / ".claude.json").read_text())
check("MCP servers copied", set(j["mcpServers"]) == {"example-data", "pencil"}, list(j.get("mcpServers") or {}))
check("seat's .claude.json keeps its keys", j.get("theme") == "dark")
check("main's oauthAccount not copied", "oauthAccount" not in j)
check(".claude.json stays 600", stat.S_IMODE(os.stat(seat / ".claude.json").st_mode) == 0o600)
check("main untouched", json.loads((main / "settings.json").read_text()) == main_settings)

# ---- again: nothing new ----
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    M.main(["--to", str(seat)])
out2 = buf.getvalue()
check("second run: 0 made", "Links: 0 made" in out2, out2.splitlines()[0])
check("second run: settings nothing new", "settings.json: nothing new" in out2)
check("second run: MCP nothing new", "MCP servers: nothing new" in out2)

# ---- a skill gone from main: its stale link goes ----
(main / "skills" / "local-one" / "SKILL.md").unlink()
(main / "skills" / "local-one").rmdir()
with contextlib.redirect_stdout(io.StringIO()):
    M.main(["--to", str(seat)])
check("stale link into main removed", not (seat / "skills" / "local-one").is_symlink())

# ---- refusals ----
with contextlib.redirect_stderr(io.StringIO()):
    check("refuses main as the seat", M.main(["--to", str(main)]) == 1)
    check("refuses a missing seat", M.main(["--to", str(HOME / ".claude9")]) == 1)

# ---- q account mirror <name> runs the same, from ACCOUNTS ----
import subprocess, tempfile  # noqa: E402
T = tempfile.mkdtemp()
Path(f"{T}/config").write_text(f"ACCOUNTS=main={main},second={seat}\n")
env = {**os.environ, "OPQ_DB": f"{T}/q.db", "OPQ_STATE": f"{T}/state", "OPQ_CONFIG": f"{T}/config", "OPQ_DATA": T, "OPQ_NO_KICK": "1"}
for k in ("OPQ_ROLE", "OPQ_TASK", "OPQ_SESSION", "OPQ_UNATTENDED"):
    env.pop(k, None)
r = subprocess.run([sys.executable, str(HERE / "q"), "account", "mirror", "second", "--dry-run"], env=env, capture_output=True, text=True)
check("q account mirror second --dry-run", r.returncode == 0 and "Links:" in r.stdout and "dry run" in r.stdout, r.stdout + r.stderr)
r = subprocess.run([sys.executable, str(HERE / "q"), "account", "mirror", "main"], env=env, capture_output=True, text=True)
check("q account mirror main refuses", r.returncode != 0 and "main seat" in (r.stdout + r.stderr), r.stdout + r.stderr)
r = subprocess.run([sys.executable, str(HERE / "q"), "account", "mirror", "second"], env={**env, "OPQ_ROLE": "worker"}, capture_output=True, text=True)
check("a queue worker can't run it", r.returncode != 0, r.stdout + r.stderr)

print(f"\n{'all passed' if not fails else f'{fails} failed'}")
sys.exit(1 if fails else 0)
