#!/usr/bin/env bash
# system-guard.sh — the machine-level guards Varys can't set itself, because they need root.
# Run it once, in a terminal, as yourself through sudo:
#
#   sudo bash system-guard.sh                 apply all of it
#   sudo bash system-guard.sh --plan          say what it would change, change nothing
#   sudo bash system-guard.sh --undo          remove the watchdog, panic and OOM-guard settings
#
# 1. Hardware watchdog — if the whole system freezes, the PC reboots itself within about a minute.
#    /etc/systemd/system.conf.d/90-godfather-watchdog.conf
# 2. Reboot on a kernel crash or a CPU stuck in the kernel — /etc/sysctl.d/90-godfather.conf
# 3. Out-of-memory guard — earlyoom ends one Claude session (the biggest) before memory runs out and the
#    desktop freezes. Leaves the desktop, tmux and system services alone. /etc/default/earlyoom
# 4. Lingering — Varys, its timer and the dashboard start at boot, before anyone logs in.
set -euo pipefail
PLAN=0; UNDO=0
for a in "$@"; do
  case "$a" in
    --plan) PLAN=1 ;; --undo) UNDO=1 ;;
    -h|--help) sed -n '2,14p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "system-guard.sh: unknown option $a" >&2; exit 2 ;;
  esac
done
[ "$PLAN" = 1 ] || [ "$(id -u)" = 0 ] || { echo "Run it with sudo: sudo bash $0" >&2; exit 1; }
USER_NAME="${SUDO_USER:-$(logname 2>/dev/null || echo "$USER")}"
say() { echo "• $*"; }
act() { [ "$PLAN" = 0 ]; }
WD=/etc/systemd/system.conf.d/90-godfather-watchdog.conf
SYSCTL=/etc/sysctl.d/90-godfather.conf
EOOM=/etc/default/earlyoom

if [ "$UNDO" = 1 ]; then
  say "remove $WD and $SYSCTL, turn earlyoom off"
  act && { rm -f "$WD" "$SYSCTL"; systemctl daemon-reexec; sysctl -q --system >/dev/null;
           systemctl disable --now earlyoom 2>/dev/null || true; }
  exit 0
fi

if ls /dev/watchdog >/dev/null 2>&1; then
  say "hardware watchdog: reboot within ~1 min if the system freezes ($WD)"
  act && { mkdir -p "$(dirname "$WD")"
           printf '# Varys: a frozen PC reboots itself. Remove with system-guard.sh --undo.\n[Manager]\nRuntimeWatchdogSec=60s\nRebootWatchdogSec=5min\n' > "$WD"
           systemctl daemon-reexec
           echo "  RuntimeWatchdogUSec=$(systemctl show -p RuntimeWatchdogUSec --value)"; }
else
  say "no /dev/watchdog on this machine: skipping the watchdog"
fi

say "reboot 10 s after a kernel panic, and on a CPU stuck in the kernel ($SYSCTL)"
act && { printf '# Varys: reboot instead of hanging. Remove with system-guard.sh --undo.\nkernel.panic = 10\nkernel.softlockup_panic = 1\n' > "$SYSCTL"
         sysctl -q -p "$SYSCTL"; }

say "earlyoom: end the biggest Claude session when free memory drops under 4% and swap is (nearly) full"
if act; then
  rpm -q earlyoom >/dev/null 2>&1 || dnf install -y -q earlyoom
  cat > "$EOOM" <<'EOF'
# Varys (system-guard.sh): act at 4% free memory with swap under 10% free; prefer Claude sessions and
# Node; never the desktop, the terminal multiplexer or system services. Report every hour.
EARLYOOM_ARGS="-r 3600 -m 4 -s 10 --prefer (^|/)(claude|node)$ --avoid (^|/)(plasmashell|kwin_wayland|kwin_x11|Xwayland|Xorg|sddm|systemd|systemd-.*|tmux.*|sshd|tailscaled|pipewire|wireplumber|dbus.*)$"
EOF
  systemctl enable --now earlyoom >/dev/null
  systemctl restart earlyoom
  echo "  earlyoom $(systemctl is-active earlyoom)"
fi

say "lingering for $USER_NAME: Varys and its timer start at boot"
act && loginctl enable-linger "$USER_NAME"

say "done. Check: systemctl show -p RuntimeWatchdogUSec · systemctl is-active earlyoom · loginctl show-user $USER_NAME -p Linger"
