#!/bin/bash
set -euo pipefail
umask 077
cd /root/algoos80
opts=(-F /dev/null -o BatchMode=yes -o ConnectTimeout=5 -o StrictHostKeyChecking=accept-new -o UserKnownHostsFile=/root/algoos80/private/known -i /root/algoos80/private/guest)
if ! test -d a1; then python3 define-a1.py; fi
for n in control data load exec; do
 if virsh domstate "a80-$n" | grep -qx 'shut off'; then virsh start "a80-$n"; fi
done
for suffix in 10 20 30 51; do
 for i in $(seq 1 60); do
  if ssh "${opts[@]}" root@10.77.0.$suffix 'cloud-init status --wait --format json > /root/cloud-init-final.json; test -d /opt/algoos/.venv && test -f /opt/preparation/complete; ip -4 route; uname -r; nproc; head -1 /proc/meminfo'; then
    break
  fi
  test "$i" -lt 60
  sleep 3
 done
done
