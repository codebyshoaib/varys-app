#!/usr/bin/env bash
# windows-vm.sh — a Windows 11 evaluation VM on this PC, for testing Varys on native Windows (#263 step 2).
# Nobody needs to sit at a Windows PC: this runs Windows 11 Enterprise (Microsoft's free evaluation, 90 days) under KVM
# in a podman container (dockur/windows), reachable from this PC only.
#
#   tools/windows-vm.sh plan     what it would take (nothing changes)
#   tools/windows-vm.sh up       start it (the first time: a ~6 GB download from Microsoft and a ~20 min install)
#   tools/windows-vm.sh status   is it running; where to look at it
#   tools/windows-vm.sh down     stop it (its disk stays)
#   tools/windows-vm.sh rm       stop it and delete its disk (all of it: 64 GB at most)
#   tools/windows-vm.sh push [dir]      copy a checkout (git archive of dir, default .) into the VM's shared folder
#   tools/windows-vm.sh run <file.ps1|-c 'cmd'> [secs]   run PowerShell in the VM (via its runner), print what it printed
#   tools/windows-vm.sh shot <name.png>  a screenshot of its desktop into ./<name>.png
#
# Its screen: http://127.0.0.1:8006 in a browser on this PC (also RDP on 127.0.0.1:3389). Sign in to Claude in it once.
# Resources while it runs: 4 cores, 8 GB of memory (GF_VM_RAM=6G, GF_VM_CORES=2 to lower them); its disk grows to 64 GB at most, under ~/.local/share/godfather-vm.
set -euo pipefail
NAME=gf-win11
IMAGE=docker.io/dockurr/windows:6.06
STORE="${GF_VM_STORE:-$HOME/.local/share/godfather-vm/win11}"
SHARE="${GF_VM_SHARE:-$HOME/.local/share/godfather-vm/shared}"   # the VM sees it as \\host.lan\Data
HERE="$(cd "$(dirname "$0")" && pwd)"
ENGINE="${GF_VM_ENGINE:-podman}"
RAM="${GF_VM_RAM:-8G}"      # Windows 11 runs the tests in 5-6G when the PC is tight
CORES="${GF_VM_CORES:-4}"

plan() {
  echo "Windows 11 evaluation VM for Varys's Windows tests (#263):"
  echo "  image     $IMAGE (podman), KVM (/dev/kvm: $( [ -w /dev/kvm ] && echo usable || echo 'NOT usable' ))"
  echo "  download  ~6 GB from Microsoft at its first start (the evaluation ISO), then a ~20 min unattended install"
  echo "  disk      up to 64 GB in $STORE ($(d="$STORE"; while [ ! -d "$d" ]; do d=$(dirname "$d"); done; df -h --output=avail "$d" 2>/dev/null | tail -1 | tr -d ' ') free there now)"
  echo "  while up  $CORES cores, $RAM of memory (GF_VM_RAM, GF_VM_CORES change them)"
  echo "  reach     http://127.0.0.1:8006 (its screen) and 127.0.0.1:3389 (RDP), this PC only"
  echo "  undo      tools/windows-vm.sh rm (stops it and deletes its disk)"
}

case "${1:-plan}" in
  plan) plan ;;
  up)
    [ -w /dev/kvm ] || { echo "windows-vm: /dev/kvm isn't usable here" >&2; exit 1; }
    if "$ENGINE" container exists "$NAME" 2>/dev/null; then "$ENGINE" start "$NAME" >/dev/null; echo "started $NAME"; exit 0; fi
    mkdir -p "$STORE" "$SHARE/inbox" "$SHARE/outbox" "$SHARE/work"
    cp "$HERE/windows-vm/runner.ps1" "$SHARE/runner.ps1"
    "$ENGINE" run -d --name "$NAME" --device /dev/kvm --device /dev/net/tun --cap-add NET_ADMIN \
      -e VERSION=11e -e RAM_SIZE="$RAM" -e CPU_CORES="$CORES" -e DISK_SIZE=64G \
      -v "$STORE:/storage:Z" -v "$SHARE:/shared:Z" -v "$HERE/windows-vm:/oem:Z" -p 127.0.0.1:8006:8006 -p 127.0.0.1:3389:3389/tcp \
      --stop-timeout 120 "$IMAGE" >/dev/null
    echo "started $NAME: watch it install at http://127.0.0.1:8006 (the first start downloads ~6 GB)" ;;
  status)
    if "$ENGINE" container exists "$NAME" 2>/dev/null; then
      echo "$NAME: $("$ENGINE" inspect -f '{{.State.Status}}' "$NAME") · screen http://127.0.0.1:8006 · disk $(du -sh "$STORE" 2>/dev/null | cut -f1)"
    else
      echo "$NAME: not created (tools/windows-vm.sh up)"
    fi ;;
  push)
    src="$(cd "${2:-.}" && pwd)"; mkdir -p "$SHARE"; rm -rf "$SHARE/pkg"; mkdir -p "$SHARE/pkg"
    git -C "$src" archive HEAD | tar -x -C "$SHARE/pkg"
    echo "pushed $(git -C "$src" rev-parse --short HEAD) → \\\\host.lan\\Data\\pkg" ;;
  run)
    shift; id="job-$(date +%s)-$$"
    if [ "${1:-}" = "-c" ]; then printf '%s\r\n' "$2" > "$SHARE/inbox/$id.tmp"; shift 2; else cp "$1" "$SHARE/inbox/$id.tmp"; shift; fi
    mv "$SHARE/inbox/$id.tmp" "$SHARE/inbox/$id.ps1"
    limit="${1:-600}"; t=0
    while [ ! -f "$SHARE/outbox/$id.rc" ]; do sleep 2; t=$((t + 2)); [ "$t" -lt "$limit" ] || { echo "windows-vm: no answer from the VM's runner in ${limit}s" >&2; exit 124; }; done
    sleep 1; iconv -f UTF-16 -t UTF-8 "$SHARE/outbox/$id.out" 2>/dev/null || cat "$SHARE/outbox/$id.out"
    exit "$(tr -d '[:space:]\357\273\277' < "$SHARE/outbox/$id.rc" | iconv -f UTF-16 -t UTF-8 2>/dev/null || cat "$SHARE/outbox/$id.rc")" ;;
  shot)
    name="${2:?a file name}"; id="shot-$(date +%s)"
    cat > "$SHARE/inbox/$id.tmp" <<'PS'
Add-Type -AssemblyName System.Windows.Forms, System.Drawing
$b = [System.Windows.Forms.Screen]::PrimaryScreen.Bounds
$bmp = New-Object System.Drawing.Bitmap $b.Width, $b.Height
[System.Drawing.Graphics]::FromImage($bmp).CopyFromScreen($b.Location, [System.Drawing.Point]::Empty, $b.Size)
$bmp.Save("\\host.lan\Data\outbox\SHOTNAME.png")
PS
    sed -i "s/SHOTNAME/$id/" "$SHARE/inbox/$id.tmp"; mv "$SHARE/inbox/$id.tmp" "$SHARE/inbox/$id.ps1"
    for _ in $(seq 1 60); do [ -f "$SHARE/outbox/$id.png" ] && break; sleep 2; done
    [ -f "$SHARE/outbox/$id.png" ] && cp "$SHARE/outbox/$id.png" "$name" && echo "saved $name" || { echo "windows-vm: no screenshot came back" >&2; exit 1; } ;;
  down) "$ENGINE" stop -t 120 "$NAME" >/dev/null && echo "stopped $NAME (its disk stays)" ;;
  rm)
    "$ENGINE" rm -f -t 120 "$NAME" >/dev/null 2>&1 || true
    rm -rf "$STORE" && echo "removed $NAME and its disk" ;;
  -h|--help) sed -n '2,19p' "$0" | sed 's/^# \{0,1\}//' ;;
  *) echo "windows-vm: plan | up | status | push | run | shot | down | rm" >&2; exit 2 ;;
esac
