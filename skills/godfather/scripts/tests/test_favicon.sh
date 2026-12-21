#!/usr/bin/env bash
# #430 home guard: tests write fake logins under HOME, so never a real one: refuse unless HOME is inside $SANDBOX (tests/sandbox.sh)
_h=$(cd "$HOME" 2>/dev/null && pwd -P) || _h=/nonexistent; _sb=$(cd "${SANDBOX:-/nonexistent}" 2>/dev/null && pwd -P) || _sb=/nonexistent
if [ -z "${SANDBOX:-}" ] || [ "${_h#"$_sb"/}" = "$_h" ] || [ "$_h" = "$(cd "$(eval echo "~$(id -un)")" && pwd -P)" ]; then
  echo "REFUSING to run $0: it writes fake logins under HOME ($_h). Run it in a sandbox: tests/sandbox.sh bash $0 (or tests/run-unit.sh <name>)" >&2; exit 2
fi; unset _h _sb
# The dashboard's favicon: Varys's block with its lamp, in the tab of both views and on a phone's
# home screen. Against a throwaway dashboard on its own port (OPQ_NO_KICK: nothing is launched).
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

# the interface at / (varys-eyf.6) shows the operator's mark (varys-kc6.1); the retired addresses land on it
for page in / /3d; do
  html=$(curl -sfL "http://localhost:$PORT$page")
  grep -qF '<link rel="icon" href="/v/varys-icon.jpg" type="image/jpeg">' <<<"$html" || fail "$page links the mark as its icon"
  grep -qF '<link rel="apple-touch-icon" href="/v/varys-icon.jpg">' <<<"$html" || fail "$page links the phone home-screen icon"
done
r=$(get /v/varys-icon.jpg); [ "${r%% *}" = 200 ] && [[ "$r" == *image/jpeg* ]] || fail "/v/varys-icon.jpg: $r"
# the app's own icons (the manifest's, the notifications') are still served

r=$(get /favicon.svg); [ "${r%% *}" = 200 ] && [[ "$r" == *image/svg+xml* ]] || fail "/favicon.svg: $r"
grep -q 'class="lamp"' "$T/body" || fail "the SVG has Varys's lamp"
grep -q 'prefers-color-scheme: dark' "$T/body" || fail "the SVG has a dark-tab version"
r=$(get /favicon.ico); [ "${r%% *}" = 200 ] && [[ "$r" == *image/x-icon* || "$r" == *image/vnd.microsoft.icon* ]] || fail "/favicon.ico: $r"
[ "$(head -c 4 "$T/body" | od -An -tx1 | tr -d ' ')" = 00000100 ] || fail "/favicon.ico is a real .ico file"
r=$(get /apple-touch-icon.png); [ "${r%% *}" = 200 ] && [[ "$r" == *image/png* ]] || fail "/apple-touch-icon.png: $r"
python3 - "$T/body" <<'PY' || fail "the home-screen icon is 180×180"
import struct, sys
b = open(sys.argv[1], 'rb').read()
assert b[:8] == b'\x89PNG\r\n\x1a\n' and struct.unpack('>II', b[16:24]) == (180, 180)
PY
echo "favicon ok"
