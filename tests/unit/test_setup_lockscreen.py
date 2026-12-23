#!/usr/bin/env python3
"""#52: setup.sh's optional lock-screen piece (LOCKSCREEN=on|off), with a stand-in kpackagetool6 and greeter. --plan lists
it and installs nothing; a non-KDE machine (or macOS) skips it and says why; LOCKSCREEN=on installs the plugin with
your lock-screen wallpaper and the frame's path as its defaults, turns the picture on, and prints the one switch
command with its undo, never changing kscreenlockerrc itself; a re-run keeps what Personalise set; --status reports
it; LOCKSCREEN=off and --uninstall remove the plugin, but not while the lock screen still uses it.
#63, macOS (OPQ_PLATFORM=darwin, stand-in clang, codesign and xcode-select from tests/fakes): without the Command Line
Tools it skips and says xcode-select --install; LOCKSCREEN=on builds a universal, ad-hoc-signed Varys.saver whose
Info.plist points at the dashboard's page, installs it in ~/Library/Screen Savers and prints your one step, never
picking the screen saver itself; a failed build keeps the installed one; a Varys.saver that isn't ours is never
replaced or removed; off and --uninstall remove ours. Run in a sandbox (tests/run-unit.sh): HOME is a throwaway folder."""
from __future__ import annotations
import os as _o, pwd as _pw, sys as _s  # #430 home guard: tests write fake logins under HOME, so never a real one
_h, _sb = _o.path.realpath(_o.environ.get("HOME") or "/nonexistent"), _o.path.realpath(_o.environ.get("SANDBOX") or "/nonexistent")
if not _o.environ.get("SANDBOX") or not (_h + "/").startswith(_sb + "/") or _h == _o.path.realpath(_pw.getpwuid(_o.getuid()).pw_dir):
    raise SystemExit("REFUSING to run %s: it writes fake logins under HOME (%s). Run it in a sandbox: tests/sandbox.sh python3 %s (or tests/run-unit.sh <name>)" % (_s.argv[0], _h, _s.argv[0]))

import json
import os
import subprocess
import sys
import time
from pathlib import Path

HOME = Path.home()
ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "skills/varys/scripts"
assert "godfather-tests" in str(HOME) or os.environ.get("SANDBOX"), "run me through tests/run-unit.sh (a throwaway HOME)"
sys.path.insert(0, str(SCRIPTS))
fails = 0


def check(name, got, want=True):
    global fails
    if got != want:
        fails += 1
        print(f"FAIL {name}: got {got!r}, want {want!r}")
    else:
        print(f"ok   {name}")


# A machine: one Claude account, a project folder, a stand-in claude, KDE's tools as stand-ins that log what they're asked.
(HOME / ".claude").mkdir(parents=True)
(HOME / ".claude/.credentials.json").write_text(json.dumps({"claudeAiOauth": {"accessToken": "x", "expiresAt": 9e12}}))
(HOME / "src").mkdir()
BIN = HOME / ".local/bin"
BIN.mkdir(parents=True)
(BIN / "claude").write_text((ROOT / "tests/fakes/claude").read_text())
(BIN / "claude").chmod(0o755)
LOG = HOME / "kpackagetool6.log"
(BIN / "kpackagetool6").write_text(f"""#!/bin/sh
echo "$*" >> "{LOG}"
root="$HOME/.local/share/plasma/wallpapers"
while [ $# -gt 0 ]; do
  case "$1" in
    -i|-u) mkdir -p "$root"; rm -rf "$root/$(basename "$2")"; cp -r "$2" "$root/"; shift ;;
    -r) rm -rf "$root/$2"; shift ;;
  esac
  shift
done
""")
(BIN / "kpackagetool6").chmod(0o755)
greeter = HOME / "kscreenlocker_greet"
greeter.write_text("#!/bin/sh\nexit 0\n")
greeter.chmod(0o755)
os.environ["PATH"] = f"{BIN}:{os.environ['PATH']}"
os.environ["OPQ_GREETER"] = str(greeter)
RC = HOME / ".config/kscreenlockerrc"
RC.parent.mkdir(parents=True)
WALL = HOME / "Pictures/wallpapers/Some Wall & Co.png"
RC_TEXT = f"[Daemon]\nLockGrace=30\n\n[Greeter][Wallpaper][org.kde.image][General]\nImage={WALL}\nPreviewImage={WALL}\n"
RC.write_text(RC_TEXT)

import varys_lock as gl  # noqa: E402
import varys_setup as gs  # noqa: E402
import opq  # noqa: E402

PLUGIN = HOME / ".local/share/plasma/wallpapers" / gl.PLUGIN_ID
ANS = {"NAME": "Robin", "PROJECTS": "~/src", "SERVICES": "off", "START": "off", "UI_PORT": "28772"}


def setup(*args, answers: dict | None = None, env: dict | None = None) -> subprocess.CompletedProcess:
    cmd = [str(ROOT / "setup.sh"), *args]
    if answers is not None:
        f = HOME / "answers.conf"
        f.write_text("".join(f"{k}={v}\n" for k, v in answers.items()))
        cmd += ["--answers", str(f), "--any-branch"]  # updates here run from whatever branch is checked out (#35)
    return subprocess.run(cmd, capture_output=True, text=True, timeout=300, stdin=subprocess.DEVNULL, env={**os.environ, **(env or {})})


def log() -> str:
    return LOG.read_text() if LOG.exists() else ""


# ── where it can't be: said, and why ──
os.environ["OPQ_GREETER"] = ""
ok, why = gl.support()
check("no KDE lock screen: not supported", ok, False)
check("…and the reason names GNOME's only way", "GNOME" in why and "Shell extension" in why, True)
os.environ["OPQ_GREETER"] = str(greeter)
check("KDE Plasma 6 here (stand-ins): supported", gl.support(), (True, ""))

r = setup("--plan", answers={**ANS, "LOCKSCREEN": "on"}, env={"OPQ_GREETER": ""})
check("non-KDE --plan: exits 0", r.returncode, 0)
check("…skips the lock screen and says why", "Lock screen (optional)" in r.stdout and "skipped: this isn't KDE Plasma's lock screen" in r.stdout, True)

# ── --plan lists the optional piece and changes nothing ──
r = setup("--plan", answers=ANS)
check("--plan with LOCKSCREEN left off lists it as an option", "off (LOCKSCREEN=on adds it" in r.stdout, True)
r = setup("--plan", answers={**ANS, "LOCKSCREEN": "on"})
check("--plan with LOCKSCREEN=on: what it would install", f"install the plugin {gl.PLUGIN_ID}" in r.stdout, True)
check("…over your wallpaper", "Some Wall & Co.png" in r.stdout, True)
check("…and your one step: back up, switch, undo", all(x in r.stdout for x in (gl.BACKUP, gl.SWITCH, gl.UNDO)), True)
check("…installing nothing", (log(), PLUGIN.exists()), ("", False))
check("bad LOCKSCREEN refused", setup("--plan", answers={**ANS, "LOCKSCREEN": "yes"}).returncode != 0, True)

# ── install ──
r = setup(answers={**ANS, "LOCKSCREEN": "on"})
check("install exits 0", r.returncode, 0)
if r.returncode:
    print(r.stdout[-2000:], r.stderr[-2000:])
check("kpackagetool6 installs a Plasma/Wallpaper package", log().startswith("-t Plasma/Wallpaper -i "), True)
xml = (PLUGIN / "contents/config/main.xml").read_text() if PLUGIN.exists() else ""
check("its fallback is your lock-screen wallpaper (XML-escaped)", "Some Wall &amp; Co.png</default>" in xml, True)
check("its frame path is the dashboard's", f"<default>{gl.frame_path()}</default>" in xml, True)
check("the package in the repo keeps empty defaults", "<default></default>" in (gl.PLUGIN_SRC / "contents/config/main.xml").read_text(), True)
check("the picture is turned on (LOCK_VIEW=ambient)", opq.config()["LOCK_VIEW"], "ambient")
check("titles stay hidden", opq.config()["LOCK_TITLES"], "off")
check("the switch command and its undo are printed", gl.SWITCH in r.stdout and gl.UNDO in r.stdout, True)
check("kscreenlockerrc is untouched", RC.read_text(), RC_TEXT)

# ── a re-run keeps what Personalise set, and updates the plugin ──
opq.set_config("LOCK_VIEW", "off")
LOG.unlink()
r = setup(answers=ANS)
check("re-run exits 0", r.returncode, 0)
check("re-run: LOCKSCREEN defaults to on (installed), the plugin is updated", log().startswith("-t Plasma/Wallpaper -u "), True)
check("re-run: LOCK_VIEW stays as Personalise set it", opq.config()["LOCK_VIEW"], "off")

# ── status ──
r = setup("--status")
check("--status: installed, not in use", "lock screen plugin installed, not in use" in r.stdout, True)

# ── in use: never removed from under the lock screen ──
RC.write_text(RC_TEXT + f"\n[Greeter]\nWallpaperPlugin={gl.PLUGIN_ID}\n")
r = setup(answers={**ANS, "LOCKSCREEN": "off"})
check("LOCKSCREEN=off while in use: kept, with the undo printed", (PLUGIN.exists(), gl.UNDO in r.stdout, "-r " in log()), (True, True, False))
check("--status: in use", "in use;" in setup("--status").stdout, True)
r = setup("--uninstall")
check("--uninstall while in use: the plugin is kept, the undo printed", (r.returncode, PLUGIN.exists(), gl.UNDO in r.stdout), (0, True, True))
RC.write_text(RC_TEXT)
r = setup(answers={**ANS, "LOCKSCREEN": "off"})
check("LOCKSCREEN=off, not in use: removed, the picture off", (PLUGIN.exists(), "-r org.godfather.lockscreen" in log(), opq.config()["LOCK_VIEW"]),
      (False, True, "off"))
setup(answers={**ANS, "LOCKSCREEN": "on"})
r = setup("--uninstall")
check("--uninstall: removes the plugin", (r.returncode, PLUGIN.exists()), (0, False))
check("kscreenlockerrc never written by setup", RC.read_text(), RC_TEXT)

# ══ #63: macOS — a screen saver that shows the same picture, built here with the Command Line Tools ══════════════
# Stand-ins (tests/fakes): clang writes a placeholder binary, codesign adds _CodeSignature, xcode-select answers -p.
import plistlib  # noqa: E402

for tool in ("clang", "codesign", "xcode-select"):
    (BIN / tool).write_text((ROOT / "tests/fakes" / tool).read_text())
    (BIN / tool).chmod(0o755)
TOOLS = HOME / "mac-tools.log"
NO_CLT = HOME / "no-command-line-tools"
SAVER = HOME / "Library/Screen Savers/Varys.saver"
MAC = {"OPQ_PLATFORM": "darwin", "OPQ_GREETER": ""}
MANS = {**ANS, "APP_ICON": "off"}


def tools() -> str:
    return TOOLS.read_text() if TOOLS.exists() else ""


real = gl.plat.DARWIN
gl.plat.DARWIN = True
NO_CLT.touch()
gl._clt_seen = None
ok, why = gl.support()
check("macOS without the Command Line Tools: not yet, and how", (ok, "xcode-select --install" in why), (False, True))
NO_CLT.unlink()
gl._clt_seen = None
check("macOS with them: supported (a screen saver)", gl.support(), (True, ""))
check("…the screen saver's own id and place", (gl.SAVER_ID, str(gl.saver_dir())), ("local.varys.saver", str(SAVER)))
gl.plat.DARWIN = real

NO_CLT.touch()
r = setup("--plan", answers={**MANS, "LOCKSCREEN": "on"}, env=MAC)
check("Mac --plan without the Command Line Tools: exits 0", r.returncode, 0)
check("…skips it, saying xcode-select --install", "skipped" in r.stdout and "xcode-select --install" in r.stdout, True)
NO_CLT.unlink()
TOOLS.unlink(missing_ok=True)

r = setup("--plan", answers=MANS, env=MAC)
check("Mac --plan with LOCKSCREEN left off lists it as an option", "off (LOCKSCREEN=on adds it" in r.stdout, True)
r = setup("--plan", answers={**MANS, "LOCKSCREEN": "on"}, env=MAC)
check("Mac --plan: exits 0", r.returncode, 0)
check("…in front of the Mac's lock screen", "the queue in front of your Mac's lock screen" in r.stdout, True)
check("…installs the screen saver in ~/Library/Screen Savers", "install the screen saver ~/Library/Screen Savers/Varys.saver" in r.stdout, True)
check("…built here, signed for this Mac only", "Command Line Tools' clang" in r.stdout and "signed for this Mac only" in r.stdout, True)
check("…showing the dashboard's page on 127.0.0.1", "http://127.0.0.1:28772/lock/saver.html" in r.stdout, True)
check("…your one step: pick it, password Immediately, check, undo",
      all(x in r.stdout for x in ("Screen Saver…", "Varys", "Immediately", "open -a ScreenSaverEngine", "LOCKSCREEN=off removes")), True)
check("…building and installing nothing (only xcode-select -p looked)",
      ([ln for ln in tools().splitlines() if not ln.startswith("xcode-select -p")], SAVER.exists()), ([], False))

# ── install ──
r = setup(answers={**MANS, "LOCKSCREEN": "on"}, env=MAC)
check("Mac install exits 0", r.returncode, 0)
if r.returncode:
    print(r.stdout[-2000:], r.stderr[-2000:])
cl = next((ln for ln in tools().splitlines() if ln.startswith("clang ")), "")
check("clang builds a bundle with ARC", " -bundle " in cl and " -fobjc-arc " in cl, True)
check("…universal (arm64 and x86_64)", "-arch arm64" in cl and "-arch x86_64" in cl, True)
check("…against ScreenSaver and WebKit", "-framework ScreenSaver" in cl and "-framework WebKit" in cl, True)
check("…from the package's GodfatherSaver.m", "lockscreen/macos/GodfatherSaver.m" in cl, True)
check("codesign signs it ad hoc (for this Mac only)",
      any(ln.startswith("codesign ") and (" -s - " in ln or " --sign - " in ln) and "Varys.saver" in ln for ln in tools().splitlines()), True)
info = plistlib.loads((SAVER / "Contents/Info.plist").read_bytes()) if (SAVER / "Contents/Info.plist").exists() else {}
check("Info.plist: our id, a bundle, the principal class",
      (info.get("CFBundleIdentifier"), info.get("CFBundlePackageType"), info.get("NSPrincipalClass"), info.get("CFBundleExecutable")),
      ("local.varys.saver", "BNDL", "GodfatherSaverView", "Varys"))
check("…the dashboard's page at UI_PORT", info.get("GodfatherURL"), "http://127.0.0.1:28772/lock/saver.html")
check("…this package's version", info.get("CFBundleShortVersionString"), (ROOT / "VERSION").read_text().strip())
check("the binary is in Contents/MacOS", "arm64 x86_64" in ((SAVER / "Contents/MacOS/Varys").read_text() if (SAVER / "Contents/MacOS/Varys").exists() else ""), True)
off_page = (SAVER / "Contents/Resources/offline.html").read_text() if (SAVER / "Contents/Resources/offline.html").exists() else ""
check("the offline page is the same page, marked offline", "data-offline" in off_page and "/lock/frame.svg" in off_page, True)
check("signed (the stand-in's _CodeSignature)", (SAVER / "Contents/_CodeSignature/CodeResources").exists(), True)
check("no build leftovers beside it", sorted(p.name for p in SAVER.parent.iterdir()), ["Varys.saver"])
check("the picture is turned on (LOCK_VIEW=ambient), titles hidden", (opq.config()["LOCK_VIEW"], opq.config()["LOCK_TITLES"]), ("ambient", "off"))
check("the one step is printed, setup never picks the screen saver",
      "setup never picks your screen saver" in r.stdout and not (HOME / "Library/Preferences").exists(), True)
check("KDE's plugin isn't touched on a Mac", "kpackagetool6" in log(), False)

# ── a re-run keeps what Settings set, and rebuilds (a new version, a new port) ──
opq.set_config("LOCK_VIEW", "off")
TOOLS.unlink()
r = setup(answers={**MANS, "UI_PORT": "28773"}, env=MAC)
check("Mac re-run exits 0", r.returncode, 0)
check("…LOCKSCREEN defaults to on (installed): rebuilt", "clang " in tools() and "update the screen saver" in r.stdout, True)
check("…for the new port", plistlib.loads((SAVER / "Contents/Info.plist").read_bytes()).get("GodfatherURL"), "http://127.0.0.1:28773/lock/saver.html")
check("…LOCK_VIEW stays as Settings set it", opq.config()["LOCK_VIEW"], "off")
opq.set_config("LOCK_VIEW", "ambient")

# ── a failed build keeps the one installed ──
before = (SAVER / "Contents/Info.plist").read_bytes()
(HOME / "clang-fails").touch()
r = setup(answers={**MANS, "UI_PORT": "28774", "LOCKSCREEN": "on"}, env=MAC)
(HOME / "clang-fails").unlink()
check("a compile error: setup carries on (exit 0) and says so", (r.returncode, "! couldn't build the screen saver" in r.stdout), (0, True))
check("…the installed screen saver is kept as it was", (SAVER / "Contents/Info.plist").read_bytes() == before, True)
check("…no build leftovers", sorted(p.name for p in SAVER.parent.iterdir()), ["Varys.saver"])

# ── status ──
r = setup("--status", env=MAC)
check("--status on a Mac: installed, never shown yet", "lock screen screen saver installed" in r.stdout and "not shown yet" in r.stdout, True)
gl.write_frame(json.dumps({"asked": time.time() - 40, "shown_from": time.time() - 3640, "shown_to": time.time() - 40}), gl.saver_file())
r = setup("--status", env=MAC)
check("…once shown: when, and for how long", "last shown" in r.stdout and "for 1 h 0 m" in r.stdout, True)
if "last shown" not in r.stdout:
    print(r.stdout[-800:])

# ── someone else's Varys.saver is never replaced or removed ──
mine = SAVER.with_name("mine.keep")
SAVER.rename(mine)
(SAVER / "Contents").mkdir(parents=True)
(SAVER / "Contents/Info.plist").write_bytes(plistlib.dumps({"CFBundleIdentifier": "com.example.someone-else"}))
r = setup(answers={**MANS, "LOCKSCREEN": "on"}, env=MAC)
check("a Varys.saver that isn't ours: left alone, said", ("isn't one setup made" in r.stdout,
      plistlib.loads((SAVER / "Contents/Info.plist").read_bytes()).get("CFBundleIdentifier")), (True, "com.example.someone-else"))
setup(answers={**MANS, "LOCKSCREEN": "off"}, env=MAC)
check("…LOCKSCREEN=off doesn't remove it", SAVER.exists(), True)
setup("--uninstall", env=MAC)
check("…nor does --uninstall", SAVER.exists(), True)
import shutil  # noqa: E402
shutil.rmtree(SAVER)
mine.rename(SAVER)

# ── off and uninstall: ours removed ──
r = setup(answers={**MANS, "LOCKSCREEN": "off"}, env=MAC)
check("Mac LOCKSCREEN=off: our screen saver removed, the picture off", (SAVER.exists(), opq.config()["LOCK_VIEW"]), (False, "off"))
check("…saying macOS goes back to one of its own", "macOS goes back to" in r.stdout, True)
setup(answers={**MANS, "LOCKSCREEN": "on"}, env=MAC)
check("…on again: installed", SAVER.exists(), True)
r = setup("--uninstall", env=MAC)
check("Mac --uninstall: removes it", (r.returncode, SAVER.exists()), (0, False))

print(f"{fails} failure(s)" if fails else "setup lockscreen ok")
sys.exit(1 if fails else 0)
