#!/bin/bash
set -euo pipefail
umask 077
cd /root/algoos80

round="main-01-A1"
rdir="/root/algoos80/results/$round"
mkdir -p "$rdir/after" "$rdir/load"

opts=(-F /dev/null -o BatchMode=yes -o ConnectTimeout=5 -o StrictHostKeyChecking=yes -o UserKnownHostsFile=/root/algoos80/private/known -i /root/algoos80/private/guest)
vm() { local ip=$1; shift; ssh "${opts[@]}" "root@10.77.0.$ip" "$@"; }

echo "=== 1. VERIFY ROUND FINISHED ON LOAD VM ==="
if vm 30 "systemctl is-active --quiet algoos-$round"; then
  echo "ERROR: algoos-$round is still active on a80-load!" >&2
  exit 1
fi
vm 30 "test -s /srv/algoos-results/$round/summary.json"

echo "=== 2. STOP TELEMETRY SAMPLER ==="
systemctl stop "algoos-telemetry-$round.service" 2>/dev/null || true

echo "=== 3. CAPTURE POST-ROUND SNAPSHOT ==="
cat /proc/meminfo > "$rdir/after/host-meminfo.txt"
df -hT > "$rdir/after/host-df.txt"
cat /proc/net/dev > "$rdir/after/host-net-dev.txt"
tc -s qdisc show dev v80svc > "$rdir/after/qdisc-v80svc.txt"
tc -s qdisc show dev v80exec > "$rdir/after/qdisc-v80exec.txt"
virsh domstats > "$rdir/after/virsh-domstats.txt"
numastat -c qemu-system-x86 > "$rdir/after/numastat-qemu.txt" 2>/dev/null || true

printf 'guest\thost_mid_ns\tguest_ns\toffset_ms\trtt_ms\n' > "$rdir/after/clock-check-post.tsv"
for ip in 10 20 30 51; do
  t0=$(python3 -c 'import time; print(time.time_ns())')
  gt=$(vm "$ip" "python3 -c 'import time; print(time.time_ns())'")
  t1=$(python3 -c 'import time; print(time.time_ns())')
  python3 -c 'import sys; ip,t0,gt,t1=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]),int(sys.argv[4]); mid=(t0+t1)//2; print(f"10.77.0.{ip}\t{mid}\t{gt}\t{(gt-mid)/1e6:.3f}\t{(t1-t0)/1e6:.3f}")' "$ip" "$t0" "$gt" "$t1" >> "$rdir/after/clock-check-post.tsv"
done

vm 51 'bash -s' <<'GUEST' > "$rdir/after/exec-state.txt"
set -euo pipefail
echo "=== /proc/stat ==="
head -n 5 /proc/stat
echo "=== /proc/pressure ==="
head -n 5 /proc/pressure/cpu /proc/pressure/memory /proc/pressure/io
echo "=== df ==="
df -B1 / /var/cache/algoos
echo "=== du cache ==="
du -sb /var/cache/algoos/* 2>/dev/null || true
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

vm 20 'bash -s' <<'GUEST' > "$rdir/after/data-reconcile.txt"
set -euo pipefail
echo "=== DF ==="
df -B1 / /var/lib/docker
echo "=== POSTGRES RECONCILE ==="
docker exec -i algoos-data-postgres-1 psql -U algoos -d algoos <<'SQL'
SELECT status, verdict, reason, count(*) FROM submissions GROUP BY 1,2,3 ORDER BY 1,2,3;
SELECT state, count(*) FROM submission_cases GROUP BY 1 ORDER BY 1;
SELECT count(*) AS eval_results_total FROM eval_results;
SELECT count(*) AS outbox_total, count(*) FILTER (WHERE published_at IS NULL) AS outbox_unpublished FROM outbox;
SELECT
  count(*) AS total,
  round(EXTRACT(EPOCH FROM (max(finalized_at) - min(submitted_at)))::numeric, 3) AS db_span_s,
  round(EXTRACT(EPOCH FROM (max(finalized_at) - max(submitted_at)))::numeric, 3) AS db_drain_s,
  round((percentile_cont(0.50) WITHIN GROUP (ORDER BY EXTRACT(EPOCH FROM (finalized_at - submitted_at))))::numeric, 3) AS db_turn_p50_s,
  round((percentile_cont(0.95) WITHIN GROUP (ORDER BY EXTRACT(EPOCH FROM (finalized_at - submitted_at))))::numeric, 3) AS db_turn_p95_s,
  round((percentile_cont(0.99) WITHIN GROUP (ORDER BY EXTRACT(EPOCH FROM (finalized_at - submitted_at))))::numeric, 3) AS db_turn_p99_s
FROM submissions WHERE finalized_at IS NOT NULL;
SELECT
  judge_mode,
  count(*) AS cnt,
  round(avg((result->>'wall_ms')::numeric), 3) AS avg_wall_ms,
  round((percentile_cont(0.50) WITHIN GROUP (ORDER BY (result->>'wall_ms')::numeric))::numeric, 3) AS p50_wall_ms,
  round((percentile_cont(0.95) WITHIN GROUP (ORDER BY (result->>'wall_ms')::numeric))::numeric, 3) AS p95_wall_ms,
  max((result->>'wall_ms')::numeric) AS max_wall_ms,
  count(*) FILTER (WHERE (result->>'cache_hit')::boolean IS TRUE) AS cache_hits
FROM eval_results
WHERE result ? 'wall_ms'
GROUP BY 1 ORDER BY 1;
SELECT problem_id, verdict, count(*) FROM submissions GROUP BY 1,2 ORDER BY 1,2;
SQL
echo "=== NATS JSZ ==="
docker exec algoos-data-nats-1 wget -qO- 'http://127.0.0.1:8222/jsz?streams=true&consumers=true' || true
echo ""
GUEST

vm 10 'journalctl -u algoos-api -u algoos-control --since "3 hours ago" --no-pager | tail -n 120' > "$rdir/after/control-journal-tail.txt"
vm 51 'journalctl -u "algoos-*" --since "3 hours ago" --no-pager | tail -n 120' > "$rdir/after/exec-journal-tail.txt"

echo "=== 4. COPY LOAD RESULTS TO HOST ARCHIVE ==="
scp "${opts[@]}" -r "root@10.77.0.30:/srv/algoos-results/$round" "$rdir/load/"
scp "${opts[@]}" "root@10.77.0.30:/srv/algoos-results/a1-preflight.json" "root@10.77.0.30:/srv/algoos-results/$round.log" "$rdir/load/"
cp -a a1 "$rdir/topology-a1"

echo "=== 5. GENERATE SHA256SUMS ==="
(cd "$rdir" && find . -type f ! -name SHA256SUMS -print0 | sort -z | xargs -0 sha256sum > SHA256SUMS)
cat "$rdir/load/$round/summary.json"
echo "=== DATA RECONCILE SUMMARY ==="
cat "$rdir/after/data-reconcile.txt" | head -n 55
echo "A1_ARCHIVE_DONE"
