#!/bin/bash
set -euo pipefail
umask 077
cd /root/algoos80

round="main-01-D1"
results_sub="${1:-retry-01}"
rdir="/root/algoos80/results/${round}-${results_sub}"
load_base="/srv/algoos-results/${results_sub}"
mkdir -p "$rdir/before"

opts=(-F /dev/null -o BatchMode=yes -o ConnectTimeout=5 -o StrictHostKeyChecking=yes -o UserKnownHostsFile=/root/algoos80/private/known -i /root/algoos80/private/guest)
vm() { local ip=$1; shift; ssh "${opts[@]}" "root@10.77.0.$ip" "$@"; }

echo "=== 1. CAPTURE D1 PRE-ROUND SNAPSHOT ==="
lscpu -e > "$rdir/before/lscpu-e.txt"
cat /proc/meminfo > "$rdir/before/host-meminfo.txt"
df -hT > "$rdir/before/host-df.txt"
cat /proc/net/dev > "$rdir/before/host-net-dev.txt"
tc -s qdisc show dev v80svc > "$rdir/before/qdisc-v80svc.txt"
tc -s qdisc show dev v80exec > "$rdir/before/qdisc-v80exec.txt"
virsh domstats > "$rdir/before/virsh-domstats.txt"
numastat -c qemu-system-x86 > "$rdir/before/numastat-qemu.txt" 2>/dev/null || true
for name in domserver d1-judge01 load; do
  virsh dumpxml "a80-$name" > "$rdir/before/a80-$name.xml"
  virsh vcpupin "a80-$name" > "$rdir/before/a80-$name-vcpupin.txt"
done
for ip in 21 30 61; do
  vm "$ip" 'ip -j route; df -hT; free -m; date --utc --iso-8601=ns' > "$rdir/before/guest-$ip.txt"
done

vm 21 'bash -s' <<'GUEST' > "$rdir/before/domserver-state.txt"
set -euo pipefail
docker images --digests
docker ps --no-trunc
df -B1 / /var/lib/docker
docker exec dj-baseline-domserver-1 sh -c 'grep -R "max_children" /etc/php* /usr/local/etc/php* 2>/dev/null || true'
docker exec dj-baseline-mariadb-1 sh -c 'mariadb -u root -p"$MARIADB_ROOT_PASSWORD" domjudge -e "SHOW VARIABLES LIKE '\''max_connections'\''; SHOW VARIABLES LIKE '\''max_allowed_packet'\''; SELECT langid, externalid FROM language WHERE langid IN ('\''a_gnucpp98'\'','\''a_gnucpp11'\'','\''a_gnucpp14'\'','\''a_gnucpp17'\'','\''a_cpp17'\'','\''a_gnuc99'\'','\''a_c17'\''); SELECT count(*) AS submissions FROM submission;"'
GUEST

vm 61 'bash -s' <<'GUEST' > "$rdir/before/judgehost-state.txt"
set -euo pipefail
head -n 5 /proc/stat
head -n 5 /proc/pressure/cpu /proc/pressure/memory /proc/pressure/io
df -B1 / /var/lib/docker
docker ps --format '{{.Names}}\t{{.Status}}' | sort | head -n 5
echo "running_containers=$(docker ps -q | wc -l)"
docker exec dj-d1-00-judgehost-1 sh -c 'chroot /chroot/domjudge g++ --version | head -n 2' 2>/dev/null || true
GUEST

echo "=== 2. READ-ONLY D1 PREFLIGHT FROM LOAD VM ==="
scp "${opts[@]}" check-d1.py root@10.77.0.30:/root/check-d1.py
vm 30 "bash -s" -- "$load_base" <<'GUEST'
set -euo pipefail
load_base=$1
cd /opt/algoos
mountpoint -q /srv/algoos-results
mkdir -p "$load_base"
test ! -e "$load_base/main-01-D1"
! systemctl is-active --quiet algoos-main-01-D1
set -a
source /root/d1-load.env
set +a
export PYTHONPATH=/opt/algoos
for attempt in $(seq 1 30); do
  if .venv/bin/python /root/check-d1.py > "$load_base/d1-preflight.json" 2> "$load_base/d1-preflight-error.log"; then
    cat "$load_base/d1-preflight.json"
    break
  fi
  if [ "$attempt" = 30 ]; then
    cat "$load_base/d1-preflight-error.log"
    exit 1
  fi
  sleep 2
done
(cd /opt/formal-inputs && sha256sum -c --quiet SHA256SUMS)
GUEST

echo "=== 3. START HOST TELEMETRY FOR D1 ==="
systemctl stop "algoos-telemetry-$round.service" 2>/dev/null || true
systemd-run --unit="algoos-telemetry-$round" \
  -p WorkingDirectory=/root/algoos80 \
  python3 /root/algoos80/telemetry-sampler.py \
    --output "$rdir/telemetry.jsonl" \
    --interval 30

echo "=== 4. LAUNCH main-01-D1 ON LOAD VM ==="
vm 30 "bash -s" -- "$load_base" <<'GUEST'
set -euo pipefail
load_base=$1
cat > /root/run-main-01-D1.sh <<RUN
#!/bin/bash
set -euo pipefail
umask 077
cd /opt/algoos
set -a
source /root/d1-load.env
set +a
export PYTHONPATH=/opt/algoos
.venv/bin/python -m experiments.runner.server80 run /opt/formal-inputs main-01-D1 "$load_base"
RUN
chmod 0700 /root/run-main-01-D1.sh
systemd-run --unit=algoos-main-01-D1 \
  -p WorkingDirectory=/opt/algoos \
  -p StandardOutput="append:$load_base/main-01-D1.log" \
  -p StandardError="append:$load_base/main-01-D1.log" \
  /root/run-main-01-D1.sh
sleep 5
systemctl status algoos-main-01-D1 --no-pager | head -n 20
ls -la "$load_base/main-01-D1"
cat "$load_base/main-01-D1/run.json"
GUEST
echo "MAIN_01_D1_LAUNCHED"
