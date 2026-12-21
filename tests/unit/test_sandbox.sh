#!/usr/bin/env bash
# #430 home guard: tests write fake logins under HOME, so never a real one: refuse unless HOME is inside $SANDBOX (tests/sandbox.sh)
_h=$(cd "$HOME" 2>/dev/null && pwd -P) || _h=/nonexistent; _sb=$(cd "${SANDBOX:-/nonexistent}" 2>/dev/null && pwd -P) || _sb=/nonexistent
if [ -z "${SANDBOX:-}" ] || [ "${_h#"$_sb"/}" = "$_h" ] || [ "$_h" = "$(cd "$(eval echo "~$(id -un)")" && pwd -P)" ]; then
  echo "REFUSING to run $0: it writes fake logins under HOME ($_h). Run it in a sandbox: tests/sandbox.sh bash $0 (or tests/run-unit.sh <name>)" >&2; exit 2
fi; unset _h _sb
# #135: tests/sandbox.sh gives each run a network of its own with pasta, and pasta must never have to look under the
# home for the command it starts. On Fedora pasta runs confined (SELinux, pasta_t) and may not search ~/.local
# (gconf_home_t). Handed a bare name, it finds the command the way execvp does, through the caller's PATH, and
# Fedora's default PATH starts with ~/.local/bin: every sandboxed test raised AVC denials ("SELinux is preventing
# pasta.avx2 from search access on the directory .local", 11,913 in nine days on the operator's PC).
# A stand-in pasta first on PATH does what execvp does and logs every directory under the home it would have searched;
# a decoy unshare waits in ~/.local/bin, and a stand-in unshare elsewhere on PATH, so nothing real is needed (macOS too).
#   bash tests/unit/test_sandbox.sh
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
T=$(mktemp -d)
trap 'rm -rf "$T"' EXIT
H="$T/home"                       # the home tests/sandbox.sh starts from (its "real" home)
mkdir -p "$H/.local/bin" "$T/bin"
LOG="$T/pasta.log"; : > "$LOG"

cat > "$H/.local/bin/unshare" <<EOF
#!/bin/sh
echo "decoy: the unshare in ~/.local/bin ran" >> "$LOG"
exit 0
EOF
cat > "$T/bin/unshare" <<'EOF'
#!/bin/sh
# stand-in unshare: drops its options and runs the rest (no namespaces)
while [ $# -gt 0 ]; do case "$1" in -*) shift ;; *) break ;; esac; done
exec "$@"
EOF
cat > "$T/bin/pasta" <<EOF
#!/usr/bin/env bash
# stand-in pasta: finds the command after -- as execvp would, logging each directory under the home it has to search
while [ \$# -gt 0 ] && [ "\$1" != -- ]; do shift; done
[ "\${1:-}" = -- ] && shift
cmd=\$1; shift
echo "pasta: asked to run \$cmd" >> "$LOG"
under_home() { case "\$1/" in "$H"/*) return 0 ;; esac; return 1; }
case "\$cmd" in
  */*) under_home "\$(dirname "\$cmd")" && echo "pasta: searched \$(dirname "\$cmd") (under the home)" >> "$LOG"
       exec "\$cmd" "\$@" ;;
esac
IFS=: read -r -a dirs <<< "\$PATH"
for d in "\${dirs[@]}"; do
  [ -n "\$d" ] || d=.
  case "\$d" in /*) ;; *) d="\$PWD/\$d" ;; esac
  under_home "\$d" && echo "pasta: searched \$d for \$cmd (under the home)" >> "$LOG"
  [ -f "\$d/\$cmd" ] && [ -x "\$d/\$cmd" ] && exec "\$d/\$cmd" "\$@"
done
echo "pasta: \$cmd: not found" >> "$LOG"; exit 127
EOF
chmod +x "$H/.local/bin/unshare" "$T/bin/unshare" "$T/bin/pasta"

fail() { echo "FAIL: $*"; sed 's/^/  log: /' "$LOG"; exit 1; }

# Fedora's ~/.bashrc puts ~/.local/bin (and ~/bin) first; this PC had ~/.local/bin twice before /usr/bin
out=$(env -u GODFATHER_SANDBOX_ROOT HOME="$H" PATH="$H/.local/bin:$H/bin:$H/.local/bin:$T/bin:$PATH" SANDBOX_NET=auto \
      bash "$ROOT/tests/sandbox.sh" sh -c 'echo "inside $HOME"' 2>&1) || fail "the sandbox failed: $out"

case "$out" in *"inside $H/.local/share/godfather-tests/sb."*"/home"*) ;; *) fail "the command didn't run in the sandbox: $out" ;; esac
grep -q "^pasta: asked to run" "$LOG" || fail "the sandbox didn't start pasta (the test would prove nothing)"
grep -q "under the home" "$LOG" && fail "pasta had to search under the home (an SELinux denial on Fedora)"
grep -q "^decoy" "$LOG" && fail "pasta ran the unshare in ~/.local/bin"
grep -q "^pasta: asked to run /" "$LOG" || fail "pasta wasn't given a full path"
echo "ok: pasta is handed full paths outside the home; nothing under the home is searched"

# the network is still pasta's: with SANDBOX_NET=off the sandbox doesn't start it
: > "$LOG"
out=$(env -u GODFATHER_SANDBOX_ROOT HOME="$H" PATH="$H/.local/bin:$T/bin:$PATH" SANDBOX_NET=off bash "$ROOT/tests/sandbox.sh" sh -c 'echo inside' 2>&1) ||
  fail "SANDBOX_NET=off failed: $out"
[ "$out" = inside ] || fail "SANDBOX_NET=off: $out"
grep -q "^pasta" "$LOG" && fail "SANDBOX_NET=off still started pasta"
echo "ok: SANDBOX_NET=off runs without pasta"
echo "all sandbox checks passed"
