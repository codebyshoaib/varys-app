#!/usr/bin/env bash
# #430 home guard: tests write fake logins under HOME, so never a real one: refuse unless HOME is inside $SANDBOX (tests/sandbox.sh)
_h=$(cd "$HOME" 2>/dev/null && pwd -P) || _h=/nonexistent; _sb=$(cd "${SANDBOX:-/nonexistent}" 2>/dev/null && pwd -P) || _sb=/nonexistent
if [ -z "${SANDBOX:-}" ] || [ "${_h#"$_sb"/}" = "$_h" ] || [ "$_h" = "$(cd "$(eval echo "~$(id -un)")" && pwd -P)" ]; then
  echo "REFUSING to run $0: it writes fake logins under HOME ($_h). Run it in a sandbox: tests/sandbox.sh bash $0 (or tests/run-unit.sh <name>)" >&2; exit 2
fi; unset _h _sb
# The icons from Varys's logo (make_icons.py): the tab, a phone's home screen, the installed app, the notification
# badge. Against a throwaway dashboard on its own port (OPQ_NO_KICK: nothing is launched).
#   bash tests/test_favicon.sh
set -euo pipefail
S="$(cd "$(dirname "$0")/.." && pwd)"
T=$(mktemp -d); PORT=8796
trap 'kill $SRV 2>/dev/null; rm -rf "$T"' EXIT
fail() { echo "FAIL: $*"; exit 1; }
export OPQ_DB="$T/q.db" OPQ_STATE="$T/state" OPQ_CONFIG="$T/config" OPQ_DATA="$T" OPQ_NO_KICK=1
printf 'UI_PORT=%s\nACCOUNTS=main=%s/main\nGODFATHER_ACCOUNT=main\n' "$PORT" "$T" > "$OPQ_CONFIG"
python3 "$S/godfather-ui" >/dev/null 2>&1 & SRV=$!
for _ in $(seq 50); do curl -sf "http://localhost:$PORT/" -o /dev/null && break; sleep 0.2; done
get() { curl -s -o "$T/body" -w '%{http_code} %{content_type}' "http://localhost:$PORT$1"; }

# the interface at / (varys-eyf.6) and the retired addresses that land on it link the logo's icons (varys-kc6.2)
for page in / /3d; do
  html=$(curl -sfL "http://localhost:$PORT$page")
  grep -qF '<link rel="icon" href="/favicon.ico" sizes="16x16 32x32 48x48">' <<<"$html" || fail "$page links the .ico"
  grep -qF '<link rel="icon" href="/favicon.svg" type="image/svg+xml">' <<<"$html" || fail "$page links the SVG"
  grep -qF '<link rel="apple-touch-icon" href="/apple-touch-icon.png">' <<<"$html" || fail "$page links the phone home-screen icon"
done
r=$(get /v/varys-icon.jpg); [ "${r%% *}" = 200 ] && [[ "$r" == *image/jpeg* ]] || fail "/v/varys-icon.jpg (the logo itself): $r"
r=$(get /favicon.svg); [ "${r%% *}" = 200 ] && [[ "$r" == *image/svg+xml* ]] || fail "/favicon.svg: $r"
grep -q 'data:image/png;base64,' "$T/body" || fail "the SVG carries the logo"
! grep -q 'class="lamp"' "$T/body" || fail "the SVG is the logo, not the old block with its lamp"
r=$(get /favicon.ico); [ "${r%% *}" = 200 ] && [[ "$r" == *image/x-icon* || "$r" == *image/vnd.microsoft.icon* ]] || fail "/favicon.ico: $r"
[ "$(head -c 4 "$T/body" | od -An -tx1 | tr -d ' ')" = 00000100 ] || fail "/favicon.ico is a real .ico file"
r=$(get /apple-touch-icon.png); [ "${r%% *}" = 200 ] && [[ "$r" == *image/png* ]] || fail "/apple-touch-icon.png: $r"
size() { python3 -c 'import struct,sys; b=open(sys.argv[1],"rb").read(); assert b[:8]==b"\x89PNG\r\n\x1a\n"; print("%dx%d" % struct.unpack(">II", b[16:24]))' "$T/body"; }
[ "$(size)" = 180x180 ] || fail "the home-screen icon is 180×180"
for p in /icon-192.png:192x192 /icon-512.png:512x512 /icon-maskable-512.png:512x512 /badge-96.png:96x96; do
  r=$(get "${p%%:*}"); [ "${r%% *}" = 200 ] && [[ "$r" == *image/png* ]] && [ "$(size)" = "${p##*:}" ] || fail "${p%%:*}: $r $(size)"
done
man=$(curl -sf "http://localhost:$PORT/manifest.webmanifest")
grep -q '"/icon-maskable-512.png"' <<<"$man" && ! grep -q 'favicon.svg' <<<"$man" || fail "the manifest's icons are the PNGs, the maskable one too"
echo "favicon ok"
