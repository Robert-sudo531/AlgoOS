#!/bin/bash
set -euo pipefail
umask 077
cd /root/algoos80
root=/var/lib/libvirt/images/algoos80
iso=$root/media/debian-13.8.0-amd64-DVD-1.iso
if ! test -f "$iso"; then
 echo "971a58f2dc7468bbefda667074d18703f7437e92ac375e5f2047d2fbed1c41a0  $iso.part" | sha256sum -c -
 mv "$iso.part" "$iso"
fi
chmod 644 "$iso"
test ! -e "$root/initial.qcow2"
openssl rand -hex 20 >private/console
hash=$(openssl passwd -6 -stdin <private/console)
sed "s|@HASH@|$hash|" preseed.cfg >private/preseed.cfg
virt-install --connect qemu:///system --name a80-initial --memory 4096 --vcpus 4 --cpu host-passthrough --osinfo debian13 --machine q35 --boot uefi --disk path="$root/initial.qcow2",size=28,format=qcow2,bus=virtio --network none --graphics none --serial pty --console pty,target_type=serial --location "$iso",kernel=install.amd/vmlinuz,initrd=install.amd/initrd.gz --initrd-inject private/preseed.cfg --initrd-inject private/guest.pub --extra-args 'auto=true priority=critical preseed/file=/preseed.cfg console=ttyS0,115200n8' --noautoconsole --noreboot
virsh dumpxml a80-initial >preflight/initial.xml
