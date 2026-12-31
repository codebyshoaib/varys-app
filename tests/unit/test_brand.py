#!/usr/bin/env python3
"""varys-kc6.10: nothing a person sees says Godfather. Varys left its upstream (kc6.6): this replaces rebrand.py --check.

  1. File names: no tracked file or folder is named godfather, except the ones listed below (each with its bead).
  2. Words: no tracked text says "Godfather", except the history (the changelog, REBRAND.md, the rebrand handoff).
  3. What the dashboard serves: the page, the manifest and the service worker never say godfather (the browser test
     v_brand_ui.mjs reads every page's visible text, desk and phone).

Run: tests/run-unit.sh brand"""
from __future__ import annotations
import os as _o, pwd as _pw, sys as _s  # #430 home guard: tests write fake logins under HOME, so never a real one
_h, _sb = _o.path.realpath(_o.environ.get("HOME") or "/nonexistent"), _o.path.realpath(_o.environ.get("SANDBOX") or "/nonexistent")
if not _o.environ.get("SANDBOX") or not (_h + "/").startswith(_sb + "/") or _h == _o.path.realpath(_pw.getpwuid(_o.getuid()).pw_dir):
    raise SystemExit("REFUSING to run %s: it writes fake logins under HOME (%s). Run it in a sandbox: tests/sandbox.sh python3 %s (or tests/run-unit.sh <name>)" % (_s.argv[0], _h, _s.argv[0]))

import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "skills/varys/scripts"
fails = 0


def check(name, ok, got=None):
    global fails
    print(("ok   " if ok else "FAIL ") + name + ("" if ok or got is None else f": {got}"))
    fails += 0 if ok else 1


# names still allowed, each until its bead is done
NAMES_OK = {
    "skills/godfather": "kc6.7: the link to skills/varys that sessions started before the rename still run their gate through",
    "skills/varys/scripts/lockscreen/": "kc6.8: rebrand or drop the lock screen, still to decide",
}
# where "Godfather" is history, not something a person is shown
WORDS_OK = {"CHANGELOG.md", "REBRAND.md", "docs/varys-rebrand-handoff.md",
            "tests/unit/test_brand.py", "skills/varys/scripts/tests/v_brand_ui.mjs"}  # the guards name what they guard against
BINARY = {".png", ".ico", ".gif", ".jpg", ".jpeg", ".webp", ".icns", ".pdf", ".woff", ".woff2", ".ttf", ".pen"}

# safe.directory: CI's container runs as root on another user's checkout, and the sandbox's HOME has no git settings
files = subprocess.run(["git", "-c", f"safe.directory={ROOT}", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.split("\n")
files = [f for f in files if f and (ROOT / f).exists()]

# 1. file names
named = [f for f in files if "godfather" in f.lower() and not any(f == k or f.startswith(k) for k in NAMES_OK)]
check("no file or folder is named godfather (but the listed ones)", not named, named[:10])

# 2. words
said = []
for f in files:
    p = ROOT / f
    if f in WORDS_OK or p.suffix.lower() in BINARY or p.is_symlink() or not p.is_file():
        continue
    try:
        text = p.read_text()
    except (UnicodeDecodeError, OSError):
        continue
    for n, line in enumerate(text.splitlines(), 1):
        if re.search(r"\bGodfather\b", line):
            said.append(f"{f}:{n}")
check('no tracked text says "Godfather" (but the history)', not said, said[:10])

# 3. what the dashboard serves
T = Path(tempfile.mkdtemp())
port = 8871
(T / "config").write_text(f"UI_PORT={port}\nACCOUNTS=main={T}/main\nGODFATHER_ACCOUNT=main\n")
env = {**os.environ, "OPQ_DB": f"{T}/q.db", "OPQ_STATE": f"{T}/state", "OPQ_CONFIG": f"{T}/config", "OPQ_DATA": str(T), "OPQ_NO_KICK": "1"}
srv = subprocess.Popen([sys.executable, str(SCRIPTS / "varys-ui")], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
try:
    base = f"http://localhost:{port}"
    for _ in range(60):
        try:
            urllib.request.urlopen(base + "/api/health", timeout=2)
            break
        except OSError:
            time.sleep(0.25)

    def get(path):
        with urllib.request.urlopen(base + path, timeout=10) as r:
            return r.read().decode()
    page = get("/")
    check("the page never says godfather", "godfather" not in page.lower(), re.findall(r".{30}godfather.{30}", page, re.I)[:3])
    man = json.loads(get("/manifest.webmanifest"))
    check("the manifest says Varys (name, short name, shortcuts, description)", "godfather" not in json.dumps(man).lower()
          and man["name"] == "Varys", man.get("name"))
    sw = get("/sw.js")
    words = " ".join(re.findall(r"`[^`]*`|'[^']*'", sw))  # what it shows: its offline page and its notifications
    check("the service worker shows no godfather (offline page, notifications)", "godfather" not in words.lower(),
          re.findall(r".{20}godfather.{20}", words, re.I)[:3])
finally:
    srv.terminate()
    srv.wait(timeout=10)

print("all ok" if not fails else f"{fails} failure(s)")
sys.exit(1 if fails else 0)
