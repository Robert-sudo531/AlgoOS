#!/usr/bin/env bash
# Remove the installer kernel/initrd from the domain definition and boot from disk.
# Run after the Debian installer has powered the VM off.
set -euo pipefail

NAME="${1:-domjudge-vm}"

if ! virsh dominfo "$NAME" >/dev/null 2>&1; then
  echo "domain not found: $NAME" >&2
  exit 1
fi

STATE="$(virsh domstate "$NAME" | head -1)"
if [ "$STATE" != "shut off" ]; then
  echo "domain must be shut off, current state: $STATE" >&2
  exit 1
fi

TMP="$(mktemp)"
trap 'rm -f "$TMP"' EXIT

virsh dumpxml --inactive "$NAME" > "$TMP"
sed -i '/<kernel>.*<\/kernel>/d; /<initrd>.*<\/initrd>/d; /<cmdline>.*<\/cmdline>/d' "$TMP"
virsh define "$TMP" >/dev/null
virsh start "$NAME"
virsh domstate "$NAME"
