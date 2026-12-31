#!/usr/bin/env bash
# saver_ci.sh — CI's macOS job only (#63), inside tests/sandbox.sh (a throwaway HOME). setup.sh builds and installs
# Varys.saver with the runner's Command Line Tools; plutil, codesign and lipo check the bundle; saver_loader.m loads
# it as legacyScreenSaver would and starts the view against a dashboard, which must then have been asked for
# /lock/frame.svg; --uninstall removes it. Any Mac with the Command Line Tools can run it the same way:
#   tests/sandbox.sh env GW="$PWD" bash tests/macos/saver_ci.sh
set -euo pipefail
GW="${GW:?set GW to the checkout}"
[ "$(uname)" = Darwin ] || { echo "saver_ci: macOS only"; exit 2; }
PORT=28782
mkdir -p ~/.claude ~/src ~/.local/bin
cp "$GW/tests/fakes/claude" ~/.local/bin/claude && chmod +x ~/.local/bin/claude
echo '{"oauthAccount": {"emailAddress": "ci@example.com"}}' > ~/.claude.json
export PATH="$HOME/.local/bin:$PATH"
printf 'NAME=CI\nPROJECTS=~/src\nSTART=off\nSERVICES=off\nAPP_ICON=off\nUI_PORT=%s\nLOCKSCREEN=on\n' "$PORT" > ~/answers.conf
"$GW/setup.sh" --answers ~/answers.conf
S="$HOME/Library/Screen Savers/Varys.saver"
plutil -lint "$S/Contents/Info.plist"
test "$(plutil -extract GodfatherURL raw "$S/Contents/Info.plist")" = "http://127.0.0.1:$PORT/lock/saver.html"
test "$(plutil -extract CFBundleIdentifier raw "$S/Contents/Info.plist")" = local.varys.saver
codesign --verify --verbose=2 "$S"
archs=$(lipo -archs "$S/Contents/MacOS/Varys")
echo "archs: $archs"
case " $archs " in *" arm64 "*) ;; *) echo "no arm64 in it"; exit 1 ;; esac
case " $archs " in *" x86_64 "*) ;; *) echo "no x86_64 in it"; exit 1 ;; esac
test -s "$S/Contents/Resources/offline.html"
clang -fobjc-arc -framework Cocoa -framework ScreenSaver -o ~/saver_loader "$GW/tests/macos/saver_loader.m"
~/.local/share/varys-app/bin/varys-ui > ~/ui.log 2>&1 &
ui=$!
trap 'kill "$ui" 2>/dev/null || true' EXIT
for _ in $(seq 1 60); do curl -fs "http://127.0.0.1:$PORT/api/health" >/dev/null && break; sleep 0.5; done
start=$(date +%s)
~/saver_loader "$S" 20
curl -fs "http://127.0.0.1:$PORT/api/state" > ~/state.json
python3 - "$start" <<'PY'
import json, os, sys
asked = (json.load(open(os.path.expanduser("~/state.json"))).get("lock") or {}).get("asked")
print("the screen saver asked for /lock/frame.svg at", asked)
sys.exit(0 if asked and asked >= float(sys.argv[1]) else 1)
PY
"$GW/setup.sh" --uninstall
test ! -e "$S"
echo "screen saver ok"
