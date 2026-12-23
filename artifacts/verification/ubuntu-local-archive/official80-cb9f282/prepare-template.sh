#!/bin/bash
set -euo pipefail
cd /root/algoos80
domain=a80-initial
root=/var/lib/libvirt/images/algoos80
for i in $(seq 1 240); do
  virsh domstate "$domain" | grep -qx 'shut off' && break
  sleep 5
done
virsh domstate "$domain" | grep -qx 'shut off'
virsh dumpxml --inactive "$domain" >preflight/initial-before-build.xml
! grep -q '<kernel>' preflight/initial-before-build.xml
virsh attach-interface "$domain" network default --model virtio --mac 52:54:00:80:fa:01 --config
virsh setmaxmem "$domain" 16777216 --config
virsh setmem "$domain" 16777216 --config
virsh setvcpus "$domain" 12 --maximum --config
virsh setvcpus "$domain" 12 --config
virsh start "$domain"
ip=
for i in $(seq 1 90); do
  ip=$(virsh net-dhcp-leases default --mac 52:54:00:80:fa:01 | awk '/ipv4/{split($5,a,"/");print a[1];exit}')
  if test -n "$ip"; then
    if ssh -F /dev/null -o BatchMode=yes -o ConnectTimeout=3 -o StrictHostKeyChecking=accept-new -o UserKnownHostsFile=private/known -i private/guest root@"$ip" true; then break; fi
  fi
  sleep 3
done
test -n "$ip"
printf '%s\n' "$ip" >private/initial-ip
ssh_opts=(-F /dev/null -o BatchMode=yes -o ConnectTimeout=8 -o StrictHostKeyChecking=yes -o UserKnownHostsFile=private/known -i private/guest)
scp "${ssh_opts[@]}" guest-build.sh source-cb9f282.tar.gz root@"$ip":/root/
ssh "${ssh_opts[@]}" root@"$ip" 'bash /root/guest-build.sh'
virsh shutdown "$domain"
