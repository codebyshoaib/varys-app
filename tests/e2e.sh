#!/usr/bin/env bash
# e2e.sh — install Varys into a throwaway container and prove the whole loop, with a stand-in claude.
#
#   tests/e2e.sh                 Fedora and Ubuntu
#   tests/e2e.sh fedora|ubuntu   one of them
#
# Each run: build the image (tests/e2e/Containerfile.<distro>: systemd, python3, tmux, git, a user "tester" with
# lingering), boot it with systemd, mount this repo read-only at /src, and run tests/e2e/inside.sh as tester
# (setup from tests/e2e/answers.conf; add → plan → approve → worker → park → answer → done; the dashboard and its
# app manifest; a re-run; an upgrade; uninstall). Nothing on this computer is touched but the container.
# Logs: $E2E_LOGS (default tests/e2e/logs)/<distro>.log. Needs podman (or docker with E2E_ENGINE=docker).
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
ENGINE="${E2E_ENGINE:-podman}"
LOGS="${E2E_LOGS:-$ROOT/tests/e2e/logs}"
mkdir -p "$LOGS"
distros=("$@"); [ ${#distros[@]} -gt 0 ] || distros=(fedora ubuntu)
rc=0
for d in "${distros[@]}"; do
  img="godfather-e2e-$d"; name="godfather-e2e-$d-$$"
  log="$LOGS/$d.log"
  echo "== $d: building $img"
  "$ENGINE" build -q -t "$img" -f "$ROOT/tests/e2e/Containerfile.$d" "$ROOT/tests/e2e" >"$log" 2>&1 ||
    { echo "   build failed (see $log)"; rc=1; continue; }
  echo "== $d: booting"
  run=("$ENGINE" run -d --name "$name" -v "$ROOT:/src:ro,Z" --tmpfs /tmp)
  [ "$ENGINE" = podman ] && run+=(--systemd=always)
  [ "$ENGINE" = docker ] && run+=(--privileged --cgroupns=host -v /sys/fs/cgroup:/sys/fs/cgroup:rw)
  "${run[@]}" "$img" >>"$log" 2>&1 || { echo "   couldn't start the container (see $log)"; rc=1; continue; }
  # Wait for systemd and the user's own manager (lingering starts it at boot; slow machines take a while).
  uid=$("$ENGINE" exec "$name" id -u tester | tr -d '\r')
  up=0
  for _ in $(seq 1 180); do
    "$ENGINE" exec --user tester -e XDG_RUNTIME_DIR="/run/user/$uid" -e DBUS_SESSION_BUS_ADDRESS="unix:path=/run/user/$uid/bus" \
      "$name" systemctl --user show-environment >/dev/null 2>&1 && { up=1; break; }
    sleep 1
  done
  [ "$up" = 1 ] && echo "   the user's systemd manager is up" | tee -a "$log" ||
    echo "   ! the user's systemd manager never came up: setup will find no services (the service checks will fail)" | tee -a "$log"
  [ "$up" = 1 ] || "$ENGINE" exec "$name" sh -c "systemctl status --no-pager user@$uid.service; journalctl -b --no-pager -n 40 -u user@$uid.service -u systemd-logind" 2>&1 | tee -a "$log"
  echo "== $d: running the test as tester (uid $uid)"
  "$ENGINE" exec --user tester -w /home/tester -e HOME=/home/tester -e USER=tester -e LOGNAME=tester \
    -e XDG_RUNTIME_DIR="/run/user/$uid" -e DBUS_SESSION_BUS_ADDRESS="unix:path=/run/user/$uid/bus" \
    -e LANG=C.UTF-8 -e TERM=xterm-256color "$name" bash /src/tests/e2e/inside.sh 2>&1 | tee -a "$log"
  r=${PIPESTATUS[0]}
  [ "$r" = 0 ] || rc=1
  if [ "$r" != 0 ]; then
    echo "-- the dispatcher's log and the stand-in's log, for the failure:" | tee -a "$log"
    "$ENGINE" exec --user tester "$name" sh -c 'tail -40 ~/.local/state/varys/dispatch.log; tail -40 ~/.fake-claude/log' 2>&1 | tee -a "$log"
  fi
  "$ENGINE" rm -f "$name" >/dev/null 2>&1
done
exit $rc
