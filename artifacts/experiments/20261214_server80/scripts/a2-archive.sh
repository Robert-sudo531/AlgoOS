#!/bin/bash
set -euo pipefail
umask 077
cd /root/algoos80

round="main-01-A2"
rdir="/root/algoos80/results/$round"
mkdir -p "$rdir/after" "$rdir/load"

opts=(-F /dev/null -o BatchMode=yes -o ConnectTimeout=5 -o StrictHostKeyChecking=yes -o UserKnownHostsFile=/root/algoos80/private/known -i /root/algoos80/private/guest)
vm() { local ip=$1; shift; ssh "${opts[@]}" "root@10.77.0.$ip" "$@"; }

if vm 30 "systemctl is-active --quiet algoos-$round"; then
  echo "ERROR: algoos-$round is still active on a80-load!" >&2
  exit 1
fi
vm 30 "test -s /srv/algoos-results/$round/summary.json"
systemctl stop "algoos-telemetry-$round.service" 2>/dev/null || true

cat /proc/meminfo > "$rdir/after/host-meminfo.txt"
df -hT > "$rdir/after/host-df.txt"
cat /proc/net/dev > "$rdir/after/host-net-dev.txt"
tc -s qdisc show dev v80svc > "$rdir/after/qdisc-v80svc.txt"
tc -s qdisc show dev v80exec > "$rdir/after/qdisc-v80exec.txt"
virsh domstats > "$rdir/after/virsh-domstats.txt"
numastat -c qemu-system-x86 > "$rdir/after/numastat-qemu.txt" 2>/dev/null || true

for ip in 51 52; do
  vm "$ip" 'bash -s' <<'GUEST' > "$rdir/after/exec-$ip-state.txt"
set -euo pipefail
head -n 5 /proc/stat
head -n 5 /proc/pressure/cpu /proc/pressure/memory /proc/pressure/io
df -B1 / /var/cache/algoos
du -sb /var/cache/algoos/* 2>/dev/null || true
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

vm 20 'bash -s' <<'GUEST' > "$rdir/after/data-reconcile.txt"
set -euo pipefail
df -B1 / /var/lib/docker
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
  result->>'node_id' AS node_id,
  judge_mode,
  count(*) AS cnt,
  round(avg((result->>'wall_ms')::numeric), 3) AS avg_wall_ms,
  count(*) FILTER (WHERE (result->>'cache_hit')::boolean IS TRUE) AS cache_hits
FROM eval_results
WHERE result ? 'wall_ms'
GROUP BY 1, 2 ORDER BY 1, 2;
SQL
GUEST

vm 30 "cd /opt/algoos && set -a && source /root/a2-app.env && set +a && PYTHONPATH=/opt/algoos .venv/bin/python -" <<'PY' > "$rdir/after/nats-jsz.json"
import asyncio, json
from dataclasses import replace
from algoos_config import Settings
from algoos_data.broker import Broker
from algoos_protocol import load_policy
async def main():
    s = Settings()
    policy = load_policy(s.policy_path)
    b = Broker(replace(s, ensure_stream=False), policy)
    await b.connect()
    try:
        sname = policy["transport"]["stream_name"]
        si = await b.js.stream_info(sname)
        consumers = await b.js.consumers_info(sname)
        print(json.dumps({
            "stream": {"name": sname, "messages": si.state.messages, "bytes": si.state.bytes, "first_seq": si.state.first_seq, "last_seq": si.state.last_seq},
            "consumers": [{"name": c.name, "num_pending": c.num_pending, "num_ack_pending": c.num_ack_pending, "num_redelivered": c.num_redelivered} for c in consumers],
        }, indent=2))
    finally:
        await b.close()
asyncio.run(main())
PY

scp "${opts[@]}" -r "root@10.77.0.30:/srv/algoos-results/$round" "$rdir/load/"
scp "${opts[@]}" "root@10.77.0.30:/srv/algoos-results/a2-preflight.json" "root@10.77.0.30:/srv/algoos-results/$round.log" "$rdir/load/"
cp -a a2 "$rdir/topology-a2"
(cd "$rdir" && find . -type f ! -name SHA256SUMS -print0 | sort -z | xargs -0 sha256sum > SHA256SUMS)
cat "$rdir/load/$round/summary.json"
cat "$rdir/after/data-reconcile.txt" | head -n 55
echo "A2_ARCHIVE_DONE"
