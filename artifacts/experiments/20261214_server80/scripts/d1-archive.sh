#!/bin/bash
set -euo pipefail
umask 077
cd /root/algoos80

round="main-01-D1"
results_sub="${1:-retry-01}"
rdir="/root/algoos80/results/${round}-${results_sub}"
load_base="/srv/algoos-results/${results_sub}"
mkdir -p "$rdir/after" "$rdir/load"

opts=(-F /dev/null -o BatchMode=yes -o ConnectTimeout=5 -o StrictHostKeyChecking=yes -o UserKnownHostsFile=/root/algoos80/private/known -i /root/algoos80/private/guest)
vm() { local ip=$1; shift; ssh "${opts[@]}" "root@10.77.0.$ip" "$@"; }

echo "=== 1. VERIFY ROUND FINISHED ON LOAD VM ==="
if vm 30 "systemctl is-active --quiet algoos-$round"; then
  echo "ERROR: algoos-$round is still active on a80-load!" >&2
  exit 1
fi
vm 30 "test -s $load_base/$round/summary.json"

echo "=== 2. STOP TELEMETRY SAMPLER ==="
systemctl stop "algoos-telemetry-$round.service" 2>/dev/null || true

echo "=== 3. CAPTURE D1 POST-ROUND SNAPSHOT ==="
cat /proc/meminfo > "$rdir/after/host-meminfo.txt"
df -hT > "$rdir/after/host-df.txt"
cat /proc/net/dev > "$rdir/after/host-net-dev.txt"
tc -s qdisc show dev v80svc > "$rdir/after/qdisc-v80svc.txt"
tc -s qdisc show dev v80exec > "$rdir/after/qdisc-v80exec.txt"
virsh domstats > "$rdir/after/virsh-domstats.txt"
numastat -c qemu-system-x86 > "$rdir/after/numastat-qemu.txt" 2>/dev/null || true

vm 61 'bash -s' <<'GUEST' > "$rdir/after/judgehost-state.txt"
set -euo pipefail
head -n 5 /proc/stat
head -n 5 /proc/pressure/cpu /proc/pressure/memory /proc/pressure/io
df -B1 / /var/lib/docker
echo "running_containers=$(docker ps -q | wc -l)"
GUEST

vm 21 'bash -s' <<'GUEST' > "$rdir/after/domserver-reconcile.txt"
set -euo pipefail
df -B1 / /var/lib/docker
docker exec dj-baseline-mariadb-1 sh -c 'mariadb -u root -p"$MARIADB_ROOT_PASSWORD" domjudge -e "
SELECT count(*) AS total_submissions FROM submission s JOIN contest c ON c.cid=s.cid WHERE c.externalid='\''cf991-d1-01'\'';
SELECT j.result, count(*) FROM judging j JOIN submission s ON s.submitid=j.submitid JOIN contest c ON c.cid=s.cid WHERE c.externalid='\''cf991-d1-01'\'' AND j.valid=1 GROUP BY 1 ORDER BY 1;
SELECT h.hostname, COUNT(*) AS completed_valid_runs
FROM judging_run r
JOIN judgetask t ON t.judgetaskid = r.judgetaskid
JOIN judgehost h ON h.judgehostid = t.judgehostid
JOIN judging j ON j.judgingid = r.judgingid
JOIN submission s ON s.submitid = j.submitid
JOIN contest c ON c.cid = s.cid
WHERE c.externalid = '\''cf991-d1-01'\'' AND j.valid = 1 AND r.endtime IS NOT NULL
GROUP BY h.hostname ORDER BY h.hostname;
"'
docker exec dj-baseline-mariadb-1 sh -c 'mariadb -N -B -u root -p"$MARIADB_ROOT_PASSWORD" domjudge -e "
SELECT r.start_time, r.endtime, h.hostname
FROM judging_run r
JOIN judgetask t ON t.judgetaskid = r.judgetaskid
JOIN judgehost h ON h.judgehostid = t.judgehostid
JOIN judging j ON j.judgingid = r.judgingid
JOIN submission s ON s.submitid = j.submitid
JOIN contest c ON c.cid = s.cid
WHERE c.externalid = '\''cf991-d1-01'\'' AND j.valid = 1 AND r.endtime IS NOT NULL AND r.start_time IS NOT NULL;
"' | python3 -c '
import sys, json
from collections import Counter
events = []
nodes = Counter()
rows = 0
for line in sys.stdin:
    parts = line.rstrip("\n").split("\t")
    if len(parts) != 3: continue
    s, e, h = float(parts[0]), float(parts[1]), parts[2]
    nodes[h] += 1
    rows += 1
    events.append((s, 1))
    events.append((e, -1))
events.sort()
cur = peak = 0
for _, d in events:
    cur += d
    if cur > peak: peak = cur
print(json.dumps({"rows": rows, "active_daemons": len(nodes), "peak_concurrent_daemons": peak}, indent=2))
'
GUEST

echo "=== 4. COPY LOAD RESULTS TO HOST ARCHIVE ==="
scp "${opts[@]}" -r "root@10.77.0.30:$load_base/$round" "$rdir/load/"
scp "${opts[@]}" "root@10.77.0.30:$load_base/d1-preflight.json" "root@10.77.0.30:$load_base/$round.log" "$rdir/load/"
cp -a d1 "$rdir/topology-d1"

echo "=== 5. GENERATE SHA256SUMS ==="
(cd "$rdir" && find . -type f ! -name SHA256SUMS -print0 | sort -z | xargs -0 sha256sum > SHA256SUMS)
cat "$rdir/load/$round/summary.json"
echo "=== DOMSERVER RECONCILE SUMMARY ==="
tail -n 65 "$rdir/after/domserver-reconcile.txt"
echo "D1_ARCHIVE_DONE"
