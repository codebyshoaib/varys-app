#!/usr/bin/env bash
# sandbox.sh — run a command where it can't reach a real Varys install.
#
#   tests/sandbox.sh <command> [args…]
#
# A throwaway HOME (so ~/.claude, ~/.local/share/varys and ~/.config are empty), its own tmux server
# (TMUX_TMPDIR), no session bus, and stand-ins for systemctl / systemd-run / systemd-inhibit / loginctl /
# launchctl / caffeinate / xdg-open / open (#462: an outside link opens in the default browser) / tailscale that only log their arguments to $SANDBOX/calls.log (tailscale says it is logged out). Every OPQ_* and CLAUDE_* variable
# of the caller is dropped. The sandbox is removed afterwards unless KEEP_SANDBOX=1.
# Refuses to run when the throwaway HOME would equal the real one.
set -euo pipefail
REAL_HOME="$HOME"
# Not under /tmp or ~/.cache: the gate treats those as scratch anyone may delete, which would hide what its tests check.
SANDBOX_ROOT="${GODFATHER_SANDBOX_ROOT:-$REAL_HOME/.local/share/godfather-tests}"
mkdir -p "$SANDBOX_ROOT"
SANDBOX="$(mktemp -d "$SANDBOX_ROOT/sb.XXXXXX")"
[ "$SANDBOX" != "$REAL_HOME" ] || { echo "sandbox: refusing: the sandbox would be the real home" >&2; exit 1; }
cleanup() {
  TMUX_TMPDIR="$SANDBOX/tmux" tmux kill-server 2>/dev/null || true
  [ "${KEEP_SANDBOX:-0}" = 1 ] && echo "sandbox kept: $SANDBOX" >&2 || rm -rf "$SANDBOX"
}
trap cleanup EXIT
mkdir -p "$SANDBOX/home" "$SANDBOX/tmux" "$SANDBOX/run" "$SANDBOX/fakebin"
# Sessions start in the login shell; zsh with no startup files stops at its new-user menu.
printf '# sandbox\n' > "$SANDBOX/home/.zshrc"
for c in systemctl systemd-run systemd-inhibit loginctl launchctl caffeinate notify-send xdg-open open; do
  cat > "$SANDBOX/fakebin/$c" <<EOF
#!/bin/sh
echo "$c \$*" >> "$SANDBOX/calls.log"
case "$c \$1 \$2" in
  "systemctl --user is-active"|"systemctl is-active "*) exit 3 ;;
esac
exit 0
EOF
  chmod +x "$SANDBOX/fakebin/$c"
done
# Never this computer's own Tailscale: the phone link is on by default (#197), so a tick or setup in a test would ask
# the real tailscaled (its socket is outside any namespace here) and could set its forward. This one is logged out.
cat > "$SANDBOX/fakebin/tailscale" <<EOF
#!/bin/sh
echo "tailscale \$*" >> "$SANDBOX/calls.log"
case "\$1" in
  status) echo '{"BackendState":"NoState"}' ;;
  serve) echo '{}' ;;
esac
exit 0
EOF
chmod +x "$SANDBOX/fakebin/tailscale"
cp "$(dirname "$0")/fakes/systemd-run" "$SANDBOX/fakebin/systemd-run"   # runs what a --scope wraps
chmod +x "$SANDBOX/fakebin/systemd-run"
# Varys: herdr, the session backend, when the caller has it (other tests stay on tmux: SESSIONS_BACKEND below)
h=$(command -v herdr 2>/dev/null) && ln -s "$h" "$SANDBOX/fakebin/herdr"
# The node modules the UI tests need (playwright-core) are found through NODE_PATH, not HOME.
# The caller's PATH without anything under the real home (its ~/.local/bin holds a live install's commands).
clean_path=$(printf '%s' "$PATH" | tr ':' '\n' | grep -v "^$REAL_HOME" | paste -sd: -)
env_keep=(PATH="$SANDBOX/fakebin:$clean_path" LANG="${LANG:-C.UTF-8}" TERM="${TERM:-xterm-256color}")
[ -n "${SHOTS:-}" ] && env_keep+=(SHOTS="$SHOTS")   # a folder a browser test keeps its screenshots in
[ -n "${PLAYWRIGHT_CORE:-}" ] && env_keep+=(PLAYWRIGHT_CORE="$PLAYWRIGHT_CORE")
[ -n "${VCANVAS_BIN:-}" ] && env_keep+=(VCANVAS_BIN="$VCANVAS_BIN")   # a built Varys Canvas, for v_goal_note_ui.mjs
[ -n "${NODE_PATH:-}" ] && env_keep+=(NODE_PATH="$NODE_PATH")
[ -n "${PLAYWRIGHT_BROWSERS_PATH:-}" ] && env_keep+=(PLAYWRIGHT_BROWSERS_PATH="$PLAYWRIGHT_BROWSERS_PATH")
[ -d "$REAL_HOME/.cache/ms-playwright" ] && env_keep+=(PLAYWRIGHT_BROWSERS_PATH="${PLAYWRIGHT_BROWSERS_PATH:-$REAL_HOME/.cache/ms-playwright}")
cmd=(env -i "${env_keep[@]}" HOME="$SANDBOX/home" USER="${USER:-tester}" LOGNAME="${USER:-tester}" SHELL=/bin/bash
     TMUX_TMPDIR="$SANDBOX/tmux" XDG_RUNTIME_DIR="$SANDBOX/run" TMPDIR="$SANDBOX" SANDBOX="$SANDBOX"
     SESSIONS_BACKEND="${SESSIONS_BACKEND:-tmux}"
     DBUS_SESSION_BUS_ADDRESS="unix:path=$SANDBOX/run/no-bus" "$@")
# A network of its own: the tests' fixed ports (8790-8799, a dashboard on 8775, a fake usage endpoint) can't meet
# anyone else's. With pasta (it comes with podman) the namespace still reaches the internet (the 3D page loads its
# fonts); without it, a bare network namespace (loopback only). Either way the inner namespace maps back to this
# user. SANDBOX_NET=off skips it; SANDBOX_NET=offline forces the bare one.
# Pasta is handed full paths found outside the home: on Fedora it runs confined (SELinux, pasta_t) and may not search
# ~/.local, so a bare name it had to look up through the caller's PATH (~/.local/bin first, as Fedora's ~/.bashrc
# sets it) raised AVC denials on every run (#135).
host_bin() {
  local d IFS=:
  for d in $clean_path /usr/bin /bin; do
    case "$d" in /*) ;; *) continue ;; esac
    [ -f "$d/$1" ] && [ -x "$d/$1" ] && { printf '%s\n' "$d/$1"; return 0; }
  done
  return 1
}
uid=$(id -u); gid=$(id -g)
net="${SANDBOX_NET:-auto}"
pasta_opts=(--config-net -q -t none -u none -T none -U none)
if [ "$net" = auto ] && command -v pasta >/dev/null 2>&1 && unshare_bin=$(host_bin unshare) && true_bin=$(host_bin true) &&
   pasta "${pasta_opts[@]}" -- "$true_bin" 2>/dev/null; then
  pasta "${pasta_opts[@]}" -- "$unshare_bin" --user --map-user="$uid" --map-group="$gid" "${cmd[@]}"
elif [ "$net" != off ] && command -v unshare >/dev/null 2>&1 && command -v ip >/dev/null 2>&1 &&
     unshare --user --map-root-user --net true 2>/dev/null; then
  unshare --user --map-root-user --net bash -c 'ip link set lo up || exit 97
    u=$1; g=$2; shift 2; exec unshare --user --map-user="$u" --map-group="$g" "$@"' _ "$uid" "$gid" "${cmd[@]}"
else
  "${cmd[@]}"
fi
