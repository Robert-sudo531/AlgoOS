#!/bin/bash
set -euo pipefail
umask 077
cd /root/algoos80

round="main-01-A1"
rdir="/root/algoos80/results/$round"
mkdir -p "$rdir/before"

opts=(-F /dev/null -o BatchMode=yes -o ConnectTimeout=5 -o StrictHostKeyChecking=yes -o UserKnownHostsFile=/root/algoos80/private/known -i /root/algoos80/private/guest)
vm() { local ip=$1; shift; ssh "${opts[@]}" "root@10.77.0.$ip" "$@"; }

echo "=== CAPTURE PRE-ROUND SNAPSHOT ==="
lscpu -e > "$rdir/before/lscpu-e.txt"
cat /proc/meminfo > "$rdir/before/host-meminfo.txt"
df -hT > "$rdir/before/host-df.txt"
cat /proc/net/dev > "$rdir/before/host-net-dev.txt"
tc -s qdisc show dev v80svc > "$rdir/before/qdisc-v80svc.txt"
tc -s qdisc show dev v80exec > "$rdir/before/qdisc-v80exec.txt"
virsh domstats > "$rdir/before/virsh-domstats.txt"
numastat -c qemu-system-x86 > "$rdir/before/numastat-qemu.txt" 2>/dev/null || true
cp preflight/clock-check-before.tsv preflight/clock-check-after.tsv "$rdir/before/" 2>/dev/null || true

vm 20 'docker images --digests; docker ps --no-trunc; df -B1 /var/lib/docker' > "$rdir/before/data-docker.txt"
vm 51 'bash -s' <<'GUEST' > "$rdir/before/exec-state.txt"
set -euo pipefail
echo "=== /proc/stat ==="
head -n 5 /proc/stat
echo "=== /proc/pressure ==="
head -n 5 /proc/pressure/cpu /proc/pressure/memory /proc/pressure/io
echo "=== df ==="
df -B1 / /var/cache/algoos
echo "=== cgroups ==="
for unit in algoos_636f6d70696c652d38302d6131.slice algoos_6576616c2d38302d6131.slice algoos_7370656369616c2d38302d6131.slice; do
  cg=$(systemctl show "$unit" -p ControlGroup --value)
  echo "--- $unit ($cg) ---"
  cat "/sys/fs/cgroup$cg/cpu.stat"
  echo "memory.current=$(cat "/sys/fs/cgroup$cg/memory.current")"
  echo "memory.peak=$(cat "/sys/fs/cgroup$cg/memory.peak" 2>/dev/null || echo n/a)"
  cat "/sys/fs/cgroup$cg/memory.events"
done
echo "=== cache files ==="
find /var/cache/algoos -type f | wc -l
GUEST

echo "=== START HOST TELEMETRY SAMPLER ==="
systemctl stop "algoos-telemetry-$round.service" 2>/dev/null || true
systemd-run --unit="algoos-telemetry-$round" \
  -p WorkingDirectory=/root/algoos80 \
  python3 /root/algoos80/telemetry-sampler.py \
    --output "$rdir/telemetry.jsonl" \
    --interval 30 \
    --data-ip 10.77.0.20

echo "=== EXECUTE a1-run.sh (PREFLIGHT + LAUNCH main-01-A1) ==="
bash /root/algoos80/a1-run.sh

sleep 5
echo "=== VERIFY main-01-A1 STARTED ==="
vm 30 'systemctl status algoos-main-01-A1 --no-pager | head -n 20; ls -la /srv/algoos-results /srv/algoos-results/main-01-A1; head -n 20 /srv/algoos-results/main-01-A1/run.json; tail -n 10 /srv/algoos-results/main-01-A1.log 2>/dev/null || true'
systemctl is-active "algoos-telemetry-$round.service"
echo "MAIN_01_A1_LAUNCHED"
