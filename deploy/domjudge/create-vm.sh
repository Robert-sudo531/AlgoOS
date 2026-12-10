#!/usr/bin/env bash
# Create a Debian 13 VM for DOMjudge from the project DVD image.
# Run as root on the KVM/libvirt host:
#   sudo bash deploy/domjudge/create-vm.sh \
#     --iso /path/to/debian-13.8.0-amd64-DVD-1.iso \
#     --preseed /path/to/debian-preseed.cfg
set -euo pipefail

ISO=""
PRESEED=""
NAME="domjudge-vm"
MEMORY=6144
VCPUS=4
DISK_GB=40
NETWORK="default"
BOOT_DIR="/var/lib/libvirt/boot"
IMAGES_DIR="/var/lib/libvirt/images"

usage() {
  cat <<'USAGE'
Usage: create-vm.sh --iso <debian.iso> --preseed <preseed.cfg> [options]
  --name NAME        VM name (default domjudge-vm)
  --memory MiB       memory (default 6144)
  --vcpus N          vCPUs (default 4)
  --disk GiB         disk size (default 40)
  --network NAME     libvirt network (default default)
  --boot-dir DIR     kernel/initrd storage (default /var/lib/libvirt/boot)
  --images-dir DIR   qcow2 storage (default /var/lib/libvirt/images)
USAGE
}

while [ $# -gt 0 ]; do
  case "$1" in
    --iso) ISO="$2"; shift 2 ;;
    --preseed) PRESEED="$2"; shift 2 ;;
    --name) NAME="$2"; shift 2 ;;
    --memory) MEMORY="$2"; shift 2 ;;
    --vcpus) VCPUS="$2"; shift 2 ;;
    --disk) DISK_GB="$2"; shift 2 ;;
    --network) NETWORK="$2"; shift 2 ;;
    --boot-dir) BOOT_DIR="$2"; shift 2 ;;
    --images-dir) IMAGES_DIR="$2"; shift 2 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "unknown option: $1" >&2; usage; exit 2 ;;
  esac
done

[ "$(id -u)" -eq 0 ] || { echo "run as root (sudo)" >&2; exit 1; }
[ -n "$ISO" ] && [ -f "$ISO" ] || { echo "--iso is required" >&2; exit 2; }
[ -n "$PRESEED" ] && [ -f "$PRESEED" ] || { echo "--preseed is required" >&2; exit 2; }

for tool in virt-install qemu-img virsh isoinfo cpio gzip; do
  command -v "$tool" >/dev/null || { echo "missing tool: $tool" >&2; exit 1; }
done

if virsh dominfo "$NAME" >/dev/null 2>&1; then
  echo "domain already exists: $NAME" >&2
  exit 1
fi

DISK="$IMAGES_DIR/$NAME.qcow2"
KERNEL="$BOOT_DIR/$NAME-vmlinuz"
INITRD="$BOOT_DIR/$NAME-initrd.gz"
INITRD2="$BOOT_DIR/$NAME-initrd-preseed.gz"

mkdir -p "$BOOT_DIR" "$IMAGES_DIR"
[ ! -e "$DISK" ] || { echo "disk already exists: $DISK" >&2; exit 1; }

echo "[1/4] extracting Debian installer kernel/initrd"
isoinfo -i "$ISO" -x "/INSTALL.AMD/VMLINUZ.;1" > "$KERNEL"
isoinfo -i "$ISO" -x "/INSTALL.AMD/INITRD.GZ;1" > "$INITRD"

echo "[2/4] injecting preseed into initrd"
rm -rf "/tmp/${NAME}-initrd"
mkdir -p "/tmp/${NAME}-initrd"
(
  cd "/tmp/${NAME}-initrd"
  zcat "$INITRD" | cpio -idmu --quiet
  cp "$PRESEED" ./preseed.cfg
  find . -print0 | cpio --null -o --format=newc --quiet | gzip -9 > "$INITRD2"
)
chown libvirt-qemu:kvm "$KERNEL" "$INITRD2" 2>/dev/null || true
chmod 644 "$KERNEL" "$INITRD2"

echo "[3/4] creating disk $DISK"
qemu-img create -f qcow2 "$DISK" "${DISK_GB}G" >/dev/null

echo "[4/4] creating domain $NAME"
virt-install --connect qemu:///system --name "$NAME" \
  --osinfo detect=on,require=off \
  --memory "$MEMORY" --vcpus "$VCPUS" --cpu host-model \
  --disk path="$DISK",format=qcow2,bus=virtio \
  --disk path="$ISO",device=cdrom,readonly=on \
  --boot kernel="$KERNEL",initrd="$INITRD2",kernel_args="auto=true priority=critical preseed/file=/preseed.cfg console=ttyS0,115200n8" \
  --network network="$NETWORK",model=virtio \
  --graphics vnc,listen=127.0.0.1 --console pty,target_type=serial \
  --noautoconsole

cat <<EOF

Domain created: $NAME
The installer uses the extracted kernel/initrd, not the disk. After the
Debian installer finishes (the preseed sets debian-installer/exit/poweroff),
switch the domain to disk boot:
  sudo bash deploy/domjudge/switch-to-disk-boot.sh $NAME

Then check:
  virsh net-dhcp-leases $NETWORK
  ssh -i <lab-key> domjudge@<VM_IP> 'hostname; cat /etc/debian_version'
EOF
