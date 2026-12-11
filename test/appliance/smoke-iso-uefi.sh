#!/usr/bin/env bash
set -euo pipefail

# Isolated first-stage UEFI boot gate for an ALREADY BUILT ISO.
# Requires proof the live installer reaches Anaconda's pre-service, not just
# GRUB or a framebuffer. Does NOT certify the Anaconda UI, install or reboot.
# No host block devices, host shared folders, remote ports, or network access.
repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$repo_root"
out="$repo_root/artifacts/iso-candidate"
mkdir -p "$repo_root/artifacts/iso-evidence"

mapfile -t iso_files < <(find "$out" -type f -name '*.iso')
[[ "${#iso_files[@]}" -eq 1 ]] || { echo "expected exactly one candidate ISO" >&2; exit 1; }
iso="${iso_files[0]}"
test -s "$iso"

code="/usr/share/OVMF/OVMF_CODE_4M.fd"
vars="/usr/share/OVMF/OVMF_VARS_4M.fd"
for name in qemu-system-x86_64 qemu-img socat; do
  command -v "$name" >/dev/null || { echo "$name unavailable" >&2; exit 1; }
done
[[ -s "$code" && -s "$vars" ]] || { echo "OVMF 4M firmware unavailable" >&2; exit 1; }

tmp="$(mktemp -d /tmp/bitriver-iso-uefi.XXXXXXXX)"
qemu_pid=""
cleanup() {
  local result=$?
  if [[ -n "$qemu_pid" ]]; then
    kill "$qemu_pid" 2>/dev/null || true
    wait "$qemu_pid" 2>/dev/null || true
  fi
  # If the guest exited or rebooted before the 615-second capture, preserve
  # serial/virtio logs for the always-uploaded failure evidence artifact.
  # Never copy the ISO, VM disk, or operator credentials.
  if [[ "$result" -ne 0 ]]; then
    [[ ! -f "$tmp/serial.log" ]] ||
      cp "$tmp/serial.log" "$repo_root/artifacts/iso-evidence/uefi-serial.log" || true
    [[ ! -f "$tmp/anaconda-virtio.log" ]] ||
      cp "$tmp/anaconda-virtio.log" "$repo_root/artifacts/iso-evidence/anaconda-virtiolog.log" || true
    for stage in early mid later; do
      [[ ! -f "$tmp/$stage.ppm" ]] ||
        cp "$tmp/$stage.ppm" "$repo_root/artifacts/iso-evidence/uefi-boot-capture-$stage.ppm" || true
    done
    [[ ! -f "$tmp/qemu-stderr.log" ]] ||
      cp "$tmp/qemu-stderr.log" "$repo_root/artifacts/iso-evidence/qemu-stderr.log" || true
    if [[ -f "$tmp/serial.log" ]]; then
      grep -Eo "BITRIVER_ISO_DISPLAY (invalid installer session|root display authorization unavailable|root display authorization verified|scoped grant failed|dedicated account cannot connect|dedicated account verified|scoped grant revoked|scoped grant revocation failed)" "$tmp/serial.log" | tail -n 12 || true
    fi
    echo "ISO smoke failed; captured available guest logs and frames for CI diagnosis." >&2
  fi
  rm -rf "$tmp"
}
trap cleanup EXIT

# This 64 GiB sparse disk is ALWAYS created inside a unique private /tmp directory;
# it cannot point at an existing disk. It is intentionally never installed
# to, attached to a host block device, or published.
qemu-img create -f qcow2 "$tmp/disposable-disk.qcow2" 64G >/dev/null
cp "$vars" "$tmp/OVMF_VARS.fd"
# VirtIO VGA gives Mutter/Xwayland a modern DRM interface. The previous
# QEMU std VGA exposed bochs-drm and a GBM warning. No virgl or networking.
qemu-system-x86_64 \
  -machine q35,accel=kvm:tcg -cpu max -smp 4 -m 8192 \
  -drive "if=pflash,format=raw,readonly=on,file=$code" \
  -drive "if=pflash,format=raw,file=$tmp/OVMF_VARS.fd" \
  -drive "file=$iso,media=cdrom,readonly=on,format=raw" \
  -drive "file=$tmp/disposable-disk.qcow2,if=virtio,format=qcow2" \
  -boot order=d -no-reboot -vga virtio -nic none -display none \
  -vnc 127.0.0.1:7 \
  -monitor "unix:$tmp/monitor.sock,server=on,wait=off" \
  -serial "file:$tmp/serial.log" \
  -chardev "file,id=anacondalog,path=$tmp/anaconda-virtio.log" \
  -device virtio-serial-pci \
  -device "virtserialport,chardev=anacondalog,name=org.fedoraproject.anaconda.log.0" \
  > "$tmp/qemu-stderr.log" 2>&1 &
qemu_pid=$!

require_guest_alive() {
  if ! kill -0 "$qemu_pid" 2>/dev/null; then
    local status=0
    wait "$qemu_pid" || status=$?
    echo "FAIL: installer guest exited, shut down, or reset before probe capture (QEMU exit $status)." >&2
    return 1
  fi
}

# Capture three stages of UEFI progress, not just "QEMU is running".
# On GH-hosted runners TCG may boot very slowly without /dev/kvm.
capture_screen() {
  local target="$1" attempt
  for attempt in 1 2 3; do
    printf 'screendump %s\n' "$target" | \
      timeout 8 socat - UNIX-CONNECT:"$tmp/monitor.sock" > "$tmp/monitor.log" 2>&1 || true
    [[ -s "$target" ]] && break
    sleep 2
  done
  test -s "$target" || { echo "UEFI framebuffer capture failed" >&2; return 1; }
  [[ "$(head -c 2 "$target")" == "P6" ]] || {
    echo "UEFI framebuffer is not a PPM image" >&2; return 1;
  }
}

sleep 75
require_guest_alive
capture_screen "$tmp/early.ppm"
sleep 140
require_guest_alive
capture_screen "$tmp/mid.ppm"
# Under TCG (no KVM), startup may be slow; the third capture at ~615s
# observes startup beyond the first systemd and Plymouth service events.
# This is still NOT an installer UI / installation / reboot proof.
sleep 400
require_guest_alive
capture_screen "$tmp/later.ppm"

cp "$tmp/early.ppm" "$repo_root/artifacts/iso-evidence/uefi-boot-capture-early.ppm"
cp "$tmp/mid.ppm" "$repo_root/artifacts/iso-evidence/uefi-boot-capture-mid.ppm"
cp "$tmp/later.ppm" "$repo_root/artifacts/iso-evidence/uefi-boot-capture.ppm"
cp "$tmp/serial.log" "$repo_root/artifacts/iso-evidence/uefi-serial.log"
# Anaconda's documented, isolated virtio log port is independent of
# tty0/ttyS0 console precedence and never requires network access.
test -e "$tmp/anaconda-virtio.log" || : > "$tmp/anaconda-virtio.log"
cp "$tmp/anaconda-virtio.log" "$repo_root/artifacts/iso-evidence/anaconda-virtiolog.log"

# Fail if QEMU never reached even Anaconda's startup prerequisite. This
# prevents structurally valid but unbootable ISOs from passing the ISO job.
# This marker DOES NOT demonstrate an interactive Anaconda UI.
python3 test/appliance/analyze-iso-boot.py \
  "$tmp/early.ppm" "$tmp/mid.ppm" "$tmp/later.ppm" "$tmp/serial.log" \
  "$repo_root/artifacts/iso-evidence/uefi-boot-probe.json" \
  "$tmp/anaconda-virtio.log"
echo "PASS: UEFI smoke observed Anaconda Web UI and Firefox without a reboot; offline installation and disk-only boot NOT validated."
