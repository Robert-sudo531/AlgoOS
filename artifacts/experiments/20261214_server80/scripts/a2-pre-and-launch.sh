#!/bin/bash
set -euo pipefail
umask 077
cd /root/algoos80

round="main-01-A2"
rdir="/root/algoos80/results/$round"
mkdir -p "$rdir/before"

opts=(-F /dev/null -o BatchMode=yes -o ConnectTimeout=5 -o StrictHostKeyChecking=yes -o UserKnownHostsFile=/root/algoos80/private/known -i /root/algoos80/private/guest)
vm() { local ip=$1; shift; ssh "${opts[@]}" "root@10.77.0.$ip" "$@"; }

echo "=== 1. CAPTURE A2 PRE-ROUND SNAPSHOT ==="
lscpu -e > "$rdir/before/lscpu-e.txt"
cat /proc/meminfo > "$rdir/before/host-meminfo.txt"
df -hT > "$rdir/before/host-df.txt"
cat /proc/net/dev > "$rdir/before/host-net-dev.txt"
tc -s qdisc show dev v80svc > "$rdir/before/qdisc-v80svc.txt"
tc -s qdisc show dev v80exec > "$rdir/before/qdisc-v80exec.txt"
virsh domstats > "$rdir/before/virsh-domstats.txt"
numastat -c qemu-system-x86 > "$rdir/before/numastat-qemu.txt" 2>/dev/null || true
for name in a2-control a2-data a2-exec01 a2-exec02 load; do
  virsh dumpxml "a80-$name" > "$rdir/before/a80-$name.xml"
  virsh vcpupin "a80-$name" > "$rdir/before/a80-$name-vcpupin.txt"
done
for ip in 10 20 30 51 52; do
  vm "$ip" 'ip -j route; df -hT; free -m; date --utc --iso-8601=ns' > "$rdir/before/guest-$ip.txt"
done
vm 20 'docker images --digests; docker ps --no-trunc; df -B1 /var/lib/docker' > "$rdir/before/data-docker.txt"
for ip in 51 52; do
  vm "$ip" 'bash -s' <<'GUEST' > "$rdir/before/exec-$ip-state.txt"
set -euo pipefail
head -n 5 /proc/stat
head -n 5 /proc/pressure/cpu /proc/pressure/memory /proc/pressure/io
df -B1 / /var/cache/algoos
for unit in $(systemctl list-units --type=slice --no-legend 'algoos_*.slice' | awk '{print $1}'); do
  cg=$(systemctl show "$unit" -p ControlGroup --value)
  echo "--- $unit ($cg) ---"
  cat "/sys/fs/cgroup$cg/cpu.stat"
  echo "memory.current=$(cat "/sys/fs/cgroup$cg/memory.current")"
  echo "memory.peak=$(cat "/sys/fs/cgroup$cg/memory.peak" 2>/dev/null || echo n/a)"
  cat "/sys/fs/cgroup$cg/memory.events"
done
echo "cache_files=$(find /var/cache/algoos -type f | wc -l)"
GUEST
done

echo "=== 2. READ-ONLY A2 PREFLIGHT FROM LOAD VM ==="
scp "${opts[@]}" check-a2.py root@10.77.0.30:/root/check-a2.py
vm 30 'bash -s' <<'GUEST'
set -euo pipefail
cd /opt/algoos
mountpoint -q /srv/algoos-results
test ! -e /srv/algoos-results/main-01-A2
! systemctl is-active --quiet algoos-main-01-A2
set -a
source /root/a2-app.env
set +a
export PYTHONPATH=/opt/algoos
for attempt in $(seq 1 20); do
  if .venv/bin/python /root/check-a2.py > /srv/algoos-results/a2-preflight.json 2> /srv/algoos-results/a2-preflight-error.log; then
    cat /srv/algoos-results/a2-preflight.json | head -n 45
    break
  fi
  if [ "$attempt" = 20 ]; then cat /srv/algoos-results/a2-preflight-error.log; exit 1; fi
  sleep 2
done
(cd /opt/formal-inputs && sha256sum -c --quiet SHA256SUMS)
GUEST

echo "=== 3. START HOST TELEMETRY FOR A2 ==="
systemctl stop "algoos-telemetry-$round.service" 2>/dev/null || true
systemd-run --unit="algoos-telemetry-$round" \
  -p WorkingDirectory=/root/algoos80 \
  python3 /root/algoos80/telemetry-sampler.py \
    --output "$rdir/telemetry.jsonl" \
    --interval 30 \
    --data-ip 10.77.0.20

echo "=== 4. LAUNCH main-01-A2 ON LOAD VM ==="
vm 30 'bash -s' <<'GUEST'
set -euo pipefail
cat > /root/run-main-01-A2.sh <<'RUN'
#!/bin/bash
set -euo pipefail
umask 077
cd /opt/algoos
set -a
source /root/a2-app.env
set +a
export PYTHONPATH=/opt/algoos
.venv/bin/python -m experiments.runner.server80 run /opt/formal-inputs main-01-A2 /srv/algoos-results
RUN
chmod 0700 /root/run-main-01-A2.sh
systemd-run --unit=algoos-main-01-A2 \
  -p WorkingDirectory=/opt/algoos \
  -p StandardOutput=append:/srv/algoos-results/main-01-A2.log \
  -p StandardError=append:/srv/algoos-results/main-01-A2.log \
  /root/run-main-01-A2.sh
sleep 5
systemctl status algoos-main-01-A2 --no-pager | head -n 20
cat /srv/algoos-results/main-01-A2/run.json
GUEST
echo "MAIN_01_A2_LAUNCHED"
