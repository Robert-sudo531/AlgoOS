#!/bin/bash
set -euo pipefail
umask 077
cd /root/algoos80

opts=(-F /dev/null -o BatchMode=yes -o ConnectTimeout=5 -o StrictHostKeyChecking=yes -o UserKnownHostsFile=/root/algoos80/private/known -i /root/algoos80/private/guest)
vm() {
  local ip=$1
  shift
  ssh "${opts[@]}" "root@10.77.0.$ip" "$@"
}

echo "=== 1. STAGE EXEC PACKAGE ==="
rm -rf a1/staged/exec
mkdir -p a1/staged
scp "${opts[@]}" -r root@10.77.0.10:/root/roles-a1/exec a1/staged/
scp "${opts[@]}" private/app.env root@10.77.0.51:/root/app.env
vm 51 "rm -rf /root/a1-runtime"
scp "${opts[@]}" -r a1/staged/exec root@10.77.0.51:/root/a1-runtime

echo "=== 2. EXEC CACHE PARTITION & RUNTIME ACTIVATION ==="
vm 51 'bash -s' <<'GUEST'
set -euo pipefail
if [ -z "$(blkid -s TYPE -o value /dev/vda4 2>/dev/null || true)" ]; then
  partx -a --nr 4 /dev/vda >/dev/null 2>&1 || true
  if [ ! -b /dev/vda4 ]; then
    sgdisk -e /dev/vda
    sgdisk -n 4:0:0 -t 4:8300 -c 4:algoos-cache /dev/vda
    partx -a --nr 4 /dev/vda
    udevadm settle || sleep 1
  fi
  test -b /dev/vda4
  mkfs.ext4 -L algoos-cache /dev/vda4
fi
install -d /var/cache/algoos
mountpoint -q /var/cache/algoos || mount /dev/vda4 /var/cache/algoos
uuid=$(blkid -s UUID -o value /dev/vda4)
grep -q "$uuid" /etc/fstab || printf 'UUID=%s /var/cache/algoos ext4 defaults 0 2\n' "$uuid" >> /etc/fstab
df -h / /var/cache/algoos

install -d /etc/algoos
install -m 0640 -o root -g algoos /root/app.env /etc/algoos/algoos.env
cd /opt/algoos
.venv/bin/python deploy/scripts/install_role_runtime.py --package /root/a1-runtime --apply --activate
GUEST

echo "=== 3. LOAD INPUTS & RESULTS VOLUME ==="
vm 30 "rm -rf /opt/formal-inputs && mkdir -p /opt/formal-inputs"
scp "${opts[@]}" -r inputs/. root@10.77.0.30:/opt/formal-inputs/
scp "${opts[@]}" private/app.env root@10.77.0.30:/root/app.env
vm 30 'bash -s' <<'GUEST'
set -euo pipefail
chmod 0600 /root/app.env
mkdir -p /srv/algoos-results
if [ -z "$(blkid -s TYPE -o value /dev/vdb 2>/dev/null || true)" ]; then
  test -z "$(wipefs --no-act /dev/vdb)"
  mkfs.ext4 -L algoos-results /dev/vdb
fi
mountpoint -q /srv/algoos-results || mount /dev/vdb /srv/algoos-results
uuid=$(blkid -s UUID -o value /dev/vdb)
grep -q "$uuid" /etc/fstab || printf 'UUID=%s /srv/algoos-results ext4 defaults 0 2\n' "$uuid" >> /etc/fstab
df -h / /srv/algoos-results
cd /opt/formal-inputs
sha256sum -c --quiet SHA256SUMS
echo "LOAD_INPUTS_OK"
GUEST

echo "=== 4. CLOCK SYNC & BEFORE/AFTER MEASUREMENT ==="
measure_clocks() {
  local out=$1
  printf 'guest\thost_mid_ns\tguest_ns\toffset_ms\trtt_ms\n' > "$out"
  for ip in 10 20 30 51; do
    t0=$(python3 -c 'import time; print(time.time_ns())')
    gt=$(vm "$ip" "python3 -c 'import time; print(time.time_ns())'")
    t1=$(python3 -c 'import time; print(time.time_ns())')
    python3 - "$ip" "$t0" "$gt" "$t1" <<'PY' >> "$out"
import sys
ip, t0, gt, t1 = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4])
mid = (t0 + t1) // 2
print(f"10.77.0.{ip}\t{mid}\t{gt}\t{(gt - mid)/1e6:.3f}\t{(t1 - t0)/1e6:.3f}")
PY
  done
  cat "$out"
}

echo "--- Clocks BEFORE sync ---"
measure_clocks preflight/clock-check-before.tsv

for ip in 10 20 30 51; do
  now_ns=$(python3 -c 'import time; print(f"{time.time():.6f}")')
  vm "$ip" "date -u -s '@${now_ns}' >/dev/null"
done

echo "--- Clocks AFTER sync ---"
measure_clocks preflight/clock-check-after.tsv

echo "=== 5. VERIFY WHITELISTED PROCESS ENV ==="
for pair in "10:algoos-api.service" "10:algoos-control.service" "51:algoos-eval-agent@eval-80-a1.service" "51:algoos-compile-agent@compile-80-a1.service" "51:algoos-special-agent@special-80-a1.service"; do
  ip=${pair%%:*}
  unit=${pair#*:}
  echo "--- 10.77.0.$ip $unit ---"
  vm "$ip" "pid=\$(systemctl show -p MainPID --value '$unit'); test \"\$pid\" -gt 0; tr '\\0' '\\n' < /proc/\$pid/environ | grep -E '^ALGOOS_(PLANNING_MODE|SCHEDULING_STRATEGY|SUBMIT_RATE_LIMIT|EVAL_PREFETCH|EVAL_ADAPTIVE|EVAL_ASYNC_RESULTS|RESULT_WORKERS|RESULT_BATCH_SIZE|DB_POOL_SIZE|CONTROL_POLL_SECONDS|OUTBOX_PARALLEL|EVAL_ACK_WAIT|CONTROL_ACK_WAIT|TRACE_DISPATCH|WORKER_TRACE|ROLE_MANIFEST|CONTROL_NODE_ID|PROBLEMS_DIR|WORKERS)=' | sort"
done

echo "=== 6. VERIFY EXEC CGROUP LIMITS & FULL SANDBOX ==="
vm 51 'bash -s' <<'GUEST'
set -euo pipefail
for unit in algoos_636f6d70696c652d38302d6131.slice algoos_6576616c2d38302d6131.slice algoos_7370656369616c2d38302d6131.slice; do
  cg=$(systemctl show "$unit" -p ControlGroup --value)
  echo "$unit -> cpu.max=$(cat /sys/fs/cgroup$cg/cpu.max) memory.max=$(cat /sys/fs/cgroup$cg/memory.max)"
done
for f in /etc/algoos/nodes/*.json; do
  echo "--- $f ---"
  cat "$f"
done
GUEST

echo "A1_FINISH_DONE"
