#!/usr/bin/env bash
# Host-side virtualization only. Templates and seed media come from the preparation VM.
set -euo pipefail
role=${1:?usage: clone-workers.sh compile|eval|special count full|linked [--apply]}
count=${2:?missing count}
mode=${3:?missing disk mode}
case "$role" in compile) subnet=1;; eval) subnet=2;; special) subnet=3;; *) exit 2;; esac
[[ "$count" =~ ^[1-9][0-9]*$ && "$count" -le 254 ]]
[[ "$mode" == full || "$mode" == linked ]]
[[ $# == 3 || ( $# == 4 && $4 == --apply ) ]]
root=$(realpath -m -- "${ALGOOS_IMAGES:-/var/lib/libvirt/images/algoos}")
base=$root/templates/$role-v1.qcow2
helper=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)/verify_clone.py
memory=${ALGOOS_MEMORY_MIB:-3072}
[[ "$memory" =~ ^[1-9][0-9]*$ ]]
if [[ ${4:-} == --apply ]]; then
  [[ -r "$base" && -d "$root/instances" ]]
  exec 9>"$root/instances/.clone.lock"
  flock -n 9 || { echo "another cloning operation is active" >&2; exit 1; }
  virsh --connect qemu:///system net-info algoos-lab >/dev/null
  # Check every seed before creating any instance.
  for ((i=1; i<=count; ++i)); do
    printf -v node '%s-%02d' "$role" "$i"
    printf -v mac '52:54:00:77:%02x:%02x' "$subnet" "$i"
    python3 "$helper" "$node" "$mac" "10.77.$subnet.$i/16" \
      "$root/seeds/$node-seed.iso" "$root/instances/$node.qcow2" >/dev/null
  done
fi
for ((i=1; i<=count; ++i)); do
  printf -v node '%s-%02d' "$role" "$i"
  printf -v mac '52:54:00:77:%02x:%02x' "$subnet" "$i"
  disk=$root/instances/$node.qcow2
  seed=$root/seeds/$node-seed.iso
  echo "$node 10.77.$subnet.$i/16 $mac $mode $disk"
  [[ ${4:-} == --apply ]] || continue
  slots=$(python3 "$helper" "$node" "$mac" "10.77.$subnet.$i/16" "$seed" "$disk")
  if virsh --connect qemu:///system dominfo "$node" >/dev/null 2>&1; then
    virsh --connect qemu:///system dumpxml "$node" |
      python3 "$helper" "$node" "$mac" "10.77.$subnet.$i/16" "$seed" "$disk" --domain-xml >/dev/null
    echo "Existing domain $node matches its seed identity"
    continue
  fi
  # Reserve a unique target. An interrupted import leaves its disk for inspection.
  (set -o noclobber; : > "$disk") || exit 1
  if [[ "$mode" == linked ]]; then
    qemu-img create -f qcow2 -F qcow2 -b "$base" "$disk"
  else
    qemu-img convert -O qcow2 "$base" "$disk"
  fi
  virt-install --connect qemu:///system --virt-type kvm --import --name "$node" \
    --cpu host-passthrough --memory "$memory" --vcpus "$slots" \
    --osinfo debian13 --disk "path=$disk,format=qcow2,bus=virtio" \
    --disk "path=$seed,device=cdrom,readonly=on" --network "network=algoos-lab,model=virtio,mac=$mac" \
    --graphics none --console pty,target_type=serial --noautoconsole
done
