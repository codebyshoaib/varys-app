#!/usr/bin/env bash
# #430 home guard: tests write fake logins under HOME, so never a real one: refuse unless HOME is inside $SANDBOX (tests/sandbox.sh)
_h=$(cd "$HOME" 2>/dev/null && pwd -P) || _h=/nonexistent; _sb=$(cd "${SANDBOX:-/nonexistent}" 2>/dev/null && pwd -P) || _sb=/nonexistent
if [ -z "${SANDBOX:-}" ] || [ "${_h#"$_sb"/}" = "$_h" ] || [ "$_h" = "$(cd "$(eval echo "~$(id -un)")" && pwd -P)" ]; then
  echo "REFUSING to run $0: it writes fake logins under HOME ($_h). Run it in a sandbox: tests/sandbox.sh bash $0 (or tests/run-unit.sh <name>)" >&2; exit 2
fi; unset _h _sb
# test_lockscreen_qml.sh — #52's KDE lock-screen plugin, run headless in Qt 6 (QT_QPA_PLATFORM=offscreen) with a stand-in
# WallpaperItem: a fresh picture shows over the wallpaper; a stale one (over 120 s) and a missing one leave the wallpaper
# alone; a new picture replaces the old one. Also: the sample picture through QtSvg to a 1920×1080 PNG (the deliverable
# to compare with the mockup), and kpackagetool6 accepting the package (into a throwaway package root).
#
#   bash tests/test_lockscreen_qml.sh [folder for the PNGs]
#
# Skips (passes) where Qt 6's qml runner, its FolderListModel or QtSvg isn't installed (CI's Ubuntu and macOS runners).
set -uo pipefail
HERE="$(cd "$(dirname "$0")/.." && pwd)"
PKG="$HERE/lockscreen/org.godfather.lockscreen"
D="$(mktemp -d "${TMPDIR:-/tmp}/lockqml.XXXXXX")"
OUT="${1:-$D/out}"
mkdir -p "$OUT"
trap 'rm -rf "$D"' EXIT

QML=""
for c in "${QML_BIN:-}" /usr/lib64/qt6/bin/qml /usr/lib/qt6/bin/qml /usr/lib/x86_64-linux-gnu/qt6/bin/qml "$(command -v qml6 || true)"; do
  [ -n "$c" ] && [ -x "$c" ] && { QML="$c"; break; }
done
[ -n "$QML" ] || { echo "skip: no Qt 6 qml runner here"; exit 0; }
qtdir=$(dirname "$(dirname "$QML")")
found() { ls "$qtdir"/$1 >/dev/null 2>&1 || ls /usr/lib*/qt6/$1 /usr/lib/*/qt6/$1 >/dev/null 2>&1; }
found "qml/Qt/labs/folderlistmodel/qmldir" || { echo "skip: Qt 6's FolderListModel isn't installed"; exit 0; }
found "plugins/imageformats/libqsvg.so" || { echo "skip: QtSvg's image plugin isn't installed"; exit 0; }

fails=0
check() { if [ "$2" = 1 ]; then echo "ok   $1"; else echo "FAIL $1${3:+: $3}"; fails=$((fails + 1)); fi; }

# the stand-in for Plasma's WallpaperItem: an Item with the configuration the greeter gives it
mkdir -p "$D/stub/org/kde/plasma/plasmoid"
printf 'module org.kde.plasma.plasmoid\nWallpaperItem 1.0 WallpaperItem.qml\n' > "$D/stub/org/kde/plasma/plasmoid/qmldir"
printf 'import QtQuick\nItem { property var configuration: ({}) }\n' > "$D/stub/org/kde/plasma/plasmoid/WallpaperItem.qml"

# a wallpaper (the mockup's placeholder) and the sample picture
cat > "$D/wallpaper.svg" <<'EOF'
<svg xmlns="http://www.w3.org/2000/svg" width="1920" height="1080" viewBox="0 0 1920 1080">
<defs><linearGradient id="b" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#0d1626"/><stop offset="1" stop-color="#170f26"/></linearGradient>
<radialGradient id="g1" cx=".74" cy=".3" r=".62"><stop offset="0" stop-color="#2f7480"/><stop offset="1" stop-color="#2f7480" stop-opacity="0"/></radialGradient>
<radialGradient id="g2" cx=".18" cy=".86" r=".7"><stop offset="0" stop-color="#5b3a8a"/><stop offset="1" stop-color="#5b3a8a" stop-opacity="0"/></radialGradient></defs>
<rect width="1920" height="1080" fill="url(#b)"/><rect width="1920" height="1080" fill="url(#g1)"/><rect width="1920" height="1080" fill="url(#g2)"/>
<ellipse cx="1340" cy="640" rx="560" ry="170" fill="#86d6cc" opacity=".08" transform="rotate(-18 1340 640)"/>
<ellipse cx="560" cy="290" rx="400" ry="120" fill="#c9a2ff" opacity=".07" transform="rotate(22 560 290)"/></svg>
EOF
mkdir -p "$D/run"
frame="$D/run/lock.svg"
python3 - "$HERE" "$frame" <<'EOF'
import sys
sys.path[:0] = [sys.argv[1], sys.argv[1] + "/tests"]
import godfather_lock as gl
from lock_sample import SAMPLE, SINCE, NOW
gl.write_frame(gl.svg(gl.view(SAMPLE, {"LOCK_TITLES": "off"}, since=SINCE, now=NOW)), __import__("pathlib").Path(sys.argv[2]))
EOF

cat > "$D/harness.qml" <<'EOF'
import QtQuick
import QtQuick.Window
Window {
  id: win; width: 1920; height: 1080; visible: true; color: "black"
  readonly property var a: Qt.application.arguments.slice(Qt.application.arguments.indexOf("--") + 1)
  property var item
  property real firstStamp: 0
  Component.onCompleted: {
    const c = Qt.createComponent(a[0])
    if (c.status !== Component.Ready) { console.log("RESULT error " + c.errorString()); Qt.exit(2); return }
    item = c.createObject(win.contentItem, { width: 1920, height: 1080, configuration: { FramePath: a[1], FallbackImage: a[2] } })
  }
  function report(tag) {
    const wp = item.children.find(x => x.fillMode === Image.PreserveAspectCrop)
    console.log("RESULT " + tag + " showing=" + item.showing + " fresh=" + item.fresh + " stamp=" + item.stamp + " wallpaper=" + (wp && wp.status === Image.Ready))
  }
  Timer { interval: 2500; running: true; onTriggered: { win.firstStamp = win.item.stamp; win.report("early") } }
  Timer { interval: Number(win.a[4]); running: true
    onTriggered: { win.report("end"); win.contentItem.grabToImage(r => { r.saveToFile(win.a[3]); Qt.exit(0) }) } }
}
EOF

run() {  # case-name, frame path, wait ms → the RESULT lines
  QT_QPA_PLATFORM=offscreen QT_FORCE_STDERR_LOGGING=1 QT_LOGGING_RULES="qml.debug=true;js.debug=true" QML_IMPORT_PATH="$D/stub" timeout 60 "$QML" -I "$D/stub" "$D/harness.qml" -- \
    "$PKG/contents/ui/main.qml" "$2" "$D/wallpaper.svg" "$OUT/lock-$1.png" "$3" 2>&1 | grep -E "RESULT|rror|arning" | grep -v "propagateSizeHints"
}

r=$(run fresh "$frame" 3500)
echo "$r" | sed 's/^/      /'
check "a fresh picture shows over the wallpaper" "$(echo "$r" | grep -q 'end showing=true' && echo 1)" "$r"
check "…and the wallpaper is under it" "$(echo "$r" | grep -q 'end .*wallpaper=true' && echo 1)"
check "no QML error or warning from the plugin" "$(echo "$r" | grep -qiE 'error|warning' && echo 0 || echo 1)" "$r"
check "a 1920×1080 PNG of it" "$([ -s "$OUT/lock-fresh.png" ] && python3 -c "import struct,sys; d=open(sys.argv[1],'rb').read(24); sys.exit(0 if struct.unpack('>II', d[16:24])==(1920,1080) else 1)" "$OUT/lock-fresh.png" && echo 1)"

touch -d '10 minutes ago' "$frame"
r=$(run stale "$frame" 3500)
check "a picture over 120 s old: the wallpaper alone" "$(echo "$r" | grep -q 'end showing=false fresh=false' && echo "$r" | grep -q 'wallpaper=true' && echo 1)" "$r"

r=$(run missing "$D/run/none.svg" 3500)
check "no picture: the wallpaper alone" "$(echo "$r" | grep -q 'end showing=false' && echo "$r" | grep -q 'wallpaper=true' && echo 1)" "$r"

r=$(run nodir "$D/gone/lock.svg" 3500)
check "no folder (the dashboard never ran since boot): the wallpaper alone" "$(echo "$r" | grep -q 'end showing=false' && echo 1)" "$r"

# a new picture while locked: the plugin looks every 15 s and swaps it in unseen
touch "$frame"
( sleep 4; python3 - "$HERE" "$frame" <<'EOF'
import sys, time
sys.path[:0] = [sys.argv[1], sys.argv[1] + "/tests"]
import godfather_lock as gl
from lock_sample import SAMPLE, SINCE
gl.write_frame(gl.svg(gl.view({**SAMPLE, "paused": True}, {"LOCK_TITLES": "off"}, since=SINCE, now=time.time())), __import__("pathlib").Path(sys.argv[2]))
EOF
) &
r=$(run update "$frame" 18500)
wait
early=$(echo "$r" | sed -n 's/.*early .*stamp=\([0-9.e+]*\).*/\1/p'); late=$(echo "$r" | sed -n 's/.*end .*stamp=\([0-9.e+]*\).*/\1/p')
check "a new picture replaces the old one within 15 s" "$([ -n "$early" ] && [ -n "$late" ] && [ "$early" != "$late" ] && echo "$r" | grep -q 'end showing=true' && echo 1)" "$r"

# kpackagetool6 accepts the package (installed into a throwaway root: this machine's own plugins untouched)
if command -v kpackagetool6 >/dev/null 2>&1; then
  out=$(kpackagetool6 -t Plasma/Wallpaper -p "$D/pkgroot" -i "$PKG" 2>&1)
  check "kpackagetool6 installs the package" "$([ -f "$D/pkgroot/org.godfather.lockscreen/contents/ui/main.qml" ] && echo 1)" "$out"
else
  echo "skip: no kpackagetool6 (KDE Plasma 6) here"
fi

[ "$fails" = 0 ] && echo "lockscreen qml ok" || echo "$fails failure(s)"
[ "$fails" = 0 ]
