#!/bin/bash
# Shared helpers for AlgoOS multi-VM suites (A8, Scale4/A4, H8)
set -euo pipefail
umask 077
cd /root/algoos80

SSH_OPTS=(-F /dev/null -o BatchMode=yes -o ConnectTimeout=5 -o StrictHostKeyChecking=yes -o UserKnownHostsFile=/root/algoos80/private/known -i /root/algoos80/private/guest)

vm() {
  local ip=$1; shift
  ssh "${SSH_OPTS[@]}" "root@10.77.0.$ip" "$@"
}

wait_and_scan_vms() {
  local ips=("$@")
  for ip in "${ips[@]}"; do
    for attempt in $(seq 1 60); do
      key=$(ssh-keyscan -T 3 -t ed25519 "10.77.0.$ip" 2>/dev/null || true)
      if [ -n "$key" ]; then
        grep -v "^10\.77\.0\.$ip " private/known > private/known.tmp || true
        printf '%s\n' "$key" >> private/known.tmp
        mv private/known.tmp private/known
        chmod 0600 private/known
        break
      fi
      if [ "$attempt" = 60 ]; then echo "Timeout SSH 10.77.0.$ip" >&2; exit 1; fi
      sleep 2
    done
  done
  for ip in "${ips[@]}"; do
    vm "$ip" "cloud-init status --wait >/dev/null || true; hostname; nproc" &
  done
  wait
}

sync_clocks() {
  local ips=("$@")
  for ip in "${ips[@]}"; do
    t0=$(python3 -c 'import time; print(time.time_ns())')
    gt=$(vm "$ip" "python3 -c 'import time; print(time.time_ns())'")
    t1=$(python3 -c 'import time; print(time.time_ns())')
    adj=$(python3 -c 'import sys; t0,t1=int(sys.argv[1]),int(sys.argv[2]); print(f"{(t1 + (t1-t0)//2)/1e9:.6f}")' "$t0" "$t1")
    vm "$ip" "date -u -s '@$adj' >/dev/null"
  done
}

gen_algoos_env() {
  local prefix=$1
  local db s3 nats api
  db=$(openssl rand -hex 24)
  s3=$(openssl rand -hex 24)
  nats=$(openssl rand -hex 24)
  api=$(openssl rand -hex 32)
  cat > "private/${prefix}-data.env" <<ENV
ALGOOS_DATA_BIND=10.77.0.20
POSTGRES_USER=algoos
POSTGRES_DB=algoos
POSTGRES_PASSWORD=$db
MINIO_ROOT_USER=algoos
MINIO_ROOT_PASSWORD=$s3
MINIO_IMAGE=algoos-offline/minio:verified
NATS_TOKEN=$nats
ENV
  cat > "private/${prefix}-app.env" <<ENV
ALGOOS_DB_DSN=postgresql://algoos:$db@10.77.0.20:5432/algoos
ALGOOS_NATS_URL=nats://10.77.0.20:4222
ALGOOS_NATS_TOKEN=$nats
ALGOOS_S3_ENDPOINT=http://10.77.0.20:9000
ALGOOS_S3_ACCESS_KEY=algoos
ALGOOS_S3_SECRET_KEY=$s3
ALGOOS_S3_BUCKET=algoos
ALGOOS_REDIS_URL=redis://10.77.0.20:6379/0
ALGOOS_API_TOKEN=$api
ALGOOS_API=http://10.77.0.10:8080
ALGOOS_PROBLEMS_DIR=/opt/formal-problems
ALGOOS_PLANNING_MODE=roles
ALGOOS_SCHEDULING_STRATEGY=cache_aware
ALGOOS_SUBMIT_RATE_LIMIT=600
ALGOOS_EVAL_PREFETCH=1
ALGOOS_EVAL_ADAPTIVE=1
ALGOOS_EVAL_ASYNC_RESULTS=1
ALGOOS_RESULT_WORKERS=1
ALGOOS_RESULT_BATCH_SIZE=16
ALGOOS_DB_POOL_SIZE=8
ALGOOS_CONTROL_POLL_SECONDS=1
ALGOOS_OUTBOX_PARALLEL=8
ALGOOS_EVAL_ACK_WAIT=60
ALGOOS_CONTROL_ACK_WAIT=60
ALGOOS_TRACE_DISPATCH=0
ALGOOS_WORKER_TRACE=0
ENV
  chmod 0600 "private/${prefix}-data.env" "private/${prefix}-app.env"
}

bootstrap_algoos_data_and_control() {
  local prefix=$1
  scp "${SSH_OPTS[@]}" deps/docker-cli.deb algoos-data.tar "private/${prefix}-data.env" root@10.77.0.20:/root/
  vm 20 "bash -s" -- "$prefix" <<'GUEST'
set -euo pipefail
prefix=$1
dpkg -s docker-cli >/dev/null 2>&1 || dpkg -i /root/docker-cli.deb
mkdir -p /var/lib/docker
if [ -z "$(blkid -s TYPE -o value /dev/vdb 2>/dev/null || true)" ]; then
  test -z "$(wipefs --no-act /dev/vdb)"
  mkfs.ext4 -L "algoos-${prefix}" /dev/vdb
fi
mountpoint -q /var/lib/docker || mount /dev/vdb /var/lib/docker
systemctl enable --now docker
docker load -i /root/algoos-data.tar
docker tag sha256:946e5066864985749a8b3e478e354194c22cadecab5dce241fd2792b4d3f7bd4 algoos-offline/minio:verified
cd /opt/algoos/nodes/data/deploy
if docker compose version >/dev/null 2>&1; then compose=(docker compose); else compose=(docker-compose); fi
"${compose[@]}" --env-file "/root/${prefix}-data.env" up -d --pull never
for i in $(seq 1 30); do
  if docker inspect -f '{{.State.Health.Status}}' algoos-data-postgres-1 2>/dev/null | grep -qx healthy \
     && docker inspect -f '{{.State.Health.Status}}' algoos-data-redis-1 2>/dev/null | grep -qx healthy; then
    break
  fi
  sleep 2
done
GUEST

  scp "${SSH_OPTS[@]}" "private/${prefix}-app.env" build-roles.py root@10.77.0.10:/root/
  vm 10 "rm -rf /opt/formal-problems && mkdir -p /opt/formal-problems"
  scp "${SSH_OPTS[@]}" -r inputs/algoos-problems/. root@10.77.0.10:/opt/formal-problems/
  vm 10 "bash /opt/algoos/deploy/scripts/install_node.sh --install-only control"
  scp "${SSH_OPTS[@]}" "private/${prefix}-app.env" root@10.77.0.30:"/root/${prefix}-app.env"
  vm 30 "chmod 0600 /root/${prefix}-app.env"
}

collect_mem_map() {
  local num_exec=$1
  local pairs=()
  local kb
  kb=$(vm 10 "awk '/^MemTotal:/{print \$2}' /proc/meminfo")
  pairs+=("\"control80\": $((kb * 1024))")
  kb=$(vm 20 "awk '/^MemTotal:/{print \$2}' /proc/meminfo")
  pairs+=("\"data80\": $((kb * 1024))")
  for i in $(seq 1 "$num_exec"); do
    local ip=$((50 + i))
    kb=$(vm "$ip" "awk '/^MemTotal:/{print \$2}' /proc/meminfo")
    pairs+=("\"$(printf 'exec%02d' "$i")\": $((kb * 1024))")
  done
  local IFS=,
  echo "{${pairs[*]}}"
}

apply_role_profile() {
  local prefix=$1
  local profile=$2
  local num_exec=$3
  local env_overrides=${4:-}
  local mem_map
  mem_map=$(collect_mem_map "$num_exec")
  echo "=== APPLY PROFILE $profile (execs=$num_exec, overrides=$env_overrides) ==="

  # 1. Stop control & all exec services cleanly
  vm 10 "systemctl stop algoos-api algoos-control 2>/dev/null || true"
  for i in $(seq 1 "$num_exec"); do
    local ip=$((50 + i))
    vm "$ip" 'systemctl stop "algoos-*-agent@*.service" "algoos-*-worker@*.service" 2>/dev/null || true; systemctl disable "algoos-*-agent@*.service" "algoos-*-worker@*.service" 2>/dev/null || true; rm -rf /etc/algoos/nodes/* /etc/algoos/instances/* /etc/algoos/resources/* /etc/systemd/system/algoos-*-agent@*.service /etc/systemd/system/algoos-*-worker@*.service /etc/systemd/system/algoos_*.slice /var/lib/algoos/role-runtime/* /var/cache/algoos/* /var/lib/algoos/compile/* /var/lib/algoos/eval/* /var/lib/algoos/special/*; systemctl daemon-reload' &
  done
  wait

  # 2. Reset data containers cleanly to cold empty state
  vm 20 "bash -s" -- "$prefix" <<'GUEST'
set -euo pipefail
prefix=$1
cd /opt/algoos/nodes/data/deploy
if docker compose version >/dev/null 2>&1; then compose=(docker compose); else compose=(docker-compose); fi
"${compose[@]}" --env-file "/root/${prefix}-data.env" down -v >/dev/null
"${compose[@]}" --env-file "/root/${prefix}-data.env" up -d --pull never >/dev/null
for i in $(seq 1 30); do
  if docker inspect -f '{{.State.Health.Status}}' algoos-data-postgres-1 2>/dev/null | grep -qx healthy \
     && docker inspect -f '{{.State.Health.Status}}' algoos-data-redis-1 2>/dev/null | grep -qx healthy; then
    break
  fi
  sleep 2
done
GUEST

  # 3. Build role roster + packages on control VM
  vm 10 "rm -rf /root/roles-active && cd /opt/algoos && PYTHONPATH=/opt/algoos:/usr/lib/python3/dist-packages .venv/bin/python /root/build-roles.py '$profile' --out /root/roles-active --mem-map '$mem_map'"

  # 4. Prepare active env file with optional single-factor overrides (e.g. ALGOOS_EVAL_PREFETCH=0)
  cp "private/${prefix}-app.env" "private/${prefix}-active.env"
  chmod 0600 "private/${prefix}-active.env"
  if [ -n "$env_overrides" ]; then
    for kv in $env_overrides; do
      local k=${kv%%=*}
      sed -i "/^${k}=/d" "private/${prefix}-active.env"
      printf '%s\n' "$kv" >> "private/${prefix}-active.env"
    done
  fi
  scp "${SSH_OPTS[@]}" "private/${prefix}-active.env" root@10.77.0.10:/root/active.env
  vm 10 'bash -s' <<'GUEST'
set -euo pipefail
install -m 0640 -o root -g algoos /root/active.env /etc/algoos/algoos.env
install -m 0644 /root/roles-active/control/role_roster.json /etc/algoos/role_roster.json
install -m 0644 /root/roles-active/control/control-mode.env /etc/algoos/control-mode.env
systemctl start algoos-api algoos-control
for i in $(seq 1 40); do
  if curl -sf http://127.0.0.1:8080/healthz >/dev/null; then break; fi
  if [ "$i" = 40 ]; then journalctl -u algoos-api -u algoos-control -n 40 --no-pager; exit 1; fi
  sleep 2
done
GUEST

  # 5. Stage and activate packages on every exec VM that has allocations
  rm -rf "/root/algoos80/staged-${prefix}"
  mkdir -p "/root/algoos80/staged-${prefix}"
  scp "${SSH_OPTS[@]}" -r root@10.77.0.10:/root/roles-active "/root/algoos80/staged-${prefix}/"
  for i in $(seq 1 "$num_exec"); do
    local mid
    printf -v mid 'exec%02d' "$i"
    local ip=$((50 + i))
    if [ -d "/root/algoos80/staged-${prefix}/roles-active/${mid}" ]; then
      (
        scp "${SSH_OPTS[@]}" "private/${prefix}-active.env" "root@10.77.0.${ip}:/root/active.env"
        vm "$ip" "rm -rf /root/runtime-pkg"
        scp "${SSH_OPTS[@]}" -r "/root/algoos80/staged-${prefix}/roles-active/${mid}" "root@10.77.0.${ip}:/root/runtime-pkg"
        vm "$ip" 'set -euo pipefail; install -d /etc/algoos; install -m 0640 -o root -g algoos /root/active.env /etc/algoos/algoos.env; cd /opt/algoos; .venv/bin/python deploy/scripts/install_role_runtime.py --package /root/runtime-pkg --apply --activate'
      ) &
    fi
  done
  wait

  # 6. Verify all expected nodes admitted, ALIVE, cold cache, 0 submissions
  scp "${SSH_OPTS[@]}" "/root/algoos80/staged-${prefix}/roles-active/control/role_roster.json" root@10.77.0.30:/root/active-roster.json
  vm 30 "bash -s" -- "$prefix" <<'GUEST'
set -euo pipefail
prefix=$1
cd /opt/algoos
set -a; source "/root/${prefix}-app.env"; set +a
export PYTHONPATH=/opt/algoos
for attempt in $(seq 1 25); do
  if .venv/bin/python - <<'PY'; then break; fi
import json, os, pathlib, httpx, psycopg
from algoos_config import Settings
s = Settings()
roster = json.loads(pathlib.Path("/root/active-roster.json").read_text())
expected = {n["node_id"]: (n["role"], n["slots_total"]) for n in roster["nodes"]}
with httpx.Client(base_url=os.environ["ALGOOS_API"], headers={"Authorization": "Bearer " + s.api_token}, trust_env=False, timeout=5) as c:
    h = c.get("/healthz").json()
    assert h["status"] == "ok" and h["planning_mode"] == "roles", h
    nodes = c.get("/api/v1/nodes").json()["items"]
    obs = {n["node_id"]: (n["role"], n["slots_total"]) for n in nodes if n["node_id"] in expected and n["admitted"] and n["status"] == "ALIVE" and n["slots_used"] == 0 and n["cached_hashes"] == 0}
    assert obs == expected, f"obs={obs} expected={expected}"
    probs = {p["problem_id"]: len(p["tests"]) for p in c.get("/api/v1/problems").json()["items"]}
    assert sum(probs.values()) == 561, probs
with psycopg.connect(s.db_dsn, connect_timeout=5) as conn:
    assert conn.execute("SELECT count(*) FROM submissions").fetchone()[0] == 0
print(f"READY_OK nodes={len(expected)} total_slots={sum(v[1] for v in expected.values())}")
PY
  if [ "$attempt" = 25 ]; then exit 1; fi
  sleep 2
done
GUEST
}

run_algoos_round() {
  local prefix=$1
  local round=$2
  local num_exec=$3
  local runner_mode=${4:-server80}   # server80 | w300 | w1000
  local rdir="/root/algoos80/results/$round"
  mkdir -p "$rdir/before" "$rdir/after" "$rdir/load"

  cp -a "/root/algoos80/staged-${prefix}/roles-active/build-summary.json" "$rdir/before/" 2>/dev/null || true
  cp -a "/root/algoos80/staged-${prefix}/roles-active/solver-report.json" "$rdir/before/" 2>/dev/null || true
  cp -a "/root/algoos80/staged-${prefix}/roles-active/control/role_roster.json" "$rdir/before/" 2>/dev/null || true
  virsh domstats > "$rdir/before/virsh-domstats.txt"
  for dom in $(virsh list --name | grep -v '^$'); do
    echo "=== $dom ===" >> "$rdir/before/schedinfo.txt"
    virsh schedinfo "$dom" >> "$rdir/before/schedinfo.txt" 2>&1 || true
  done
  cat /proc/net/dev > "$rdir/before/host-net-dev.txt"
  tc -s qdisc show dev v80svc > "$rdir/before/qdisc-v80svc.txt"
  tc -s qdisc show dev v80exec > "$rdir/before/qdisc-v80exec.txt"
  for i in $(seq 1 "$num_exec"); do
    local ip=$((50 + i))
    vm "$ip" 'for u in $(systemctl list-units --type=slice --no-legend "algoos_*.slice" | awk "{print \$1}"); do cg=$(systemctl show "$u" -p ControlGroup --value); echo "--- $u ---"; cat "/sys/fs/cgroup$cg/cpu.stat"; echo "memory.peak=$(cat /sys/fs/cgroup$cg/memory.peak 2>/dev/null || echo n/a)"; done' > "$rdir/before/exec-$ip-cgroups.txt" &
  done
  wait

  # Start host telemetry
  systemctl stop "algoos-telemetry-$round.service" 2>/dev/null || true
  systemd-run --unit="algoos-telemetry-$round" -p WorkingDirectory=/root/algoos80 \
    python3 /root/algoos80/telemetry-sampler.py --output "$rdir/telemetry.jsonl" --interval 30 --data-ip 10.77.0.20

  # Execute replay synchronously on load VM
  vm 30 "bash -s" -- "$prefix" "$round" "$runner_mode" <<'GUEST'
set -euo pipefail
prefix=$1; round=$2; mode=$3
cd /opt/algoos
set -a; source "/root/${prefix}-app.env"; set +a
export PYTHONPATH=/opt/algoos
if [ "$mode" = "server80" ]; then
  .venv/bin/python -m experiments.runner.server80 run /opt/formal-inputs "$round" /srv/algoos-results
elif [ "$mode" = "w300" ]; then
  .venv/bin/python -m experiments.runner.replay_paired algoos 5141 300 "/srv/algoos-results/$round" \
    --api "$ALGOOS_API" --concurrency 8 --speed 1 --strategy cache_aware --poll-mode ids \
    --archive /opt/algoos/assets/contests/codeforces991/sources.zip
elif [ "$mode" = "burst300" ]; then
  .venv/bin/python -m experiments.runner.replay_paired algoos 5141 300 "/srv/algoos-results/$round" \
    --api "$ALGOOS_API" --concurrency 8 --speed 1000 --strategy cache_aware --poll-mode ids \
    --archive /opt/algoos/assets/contests/codeforces991/sources.zip
elif [ "$mode" = "w1000" ]; then
  .venv/bin/python -m experiments.runner.replay_paired algoos 7800 1000 "/srv/algoos-results/$round" \
    --api "$ALGOOS_API" --concurrency 8 --speed 1 --strategy cache_aware --poll-mode ids \
    --archive /opt/algoos/assets/contests/codeforces991/sources.zip
else
  echo "unknown mode: $mode" >&2; exit 2
fi
GUEST

  systemctl stop "algoos-telemetry-$round.service" 2>/dev/null || true
  virsh domstats > "$rdir/after/virsh-domstats.txt"
  cat /proc/net/dev > "$rdir/after/host-net-dev.txt"
  tc -s qdisc show dev v80svc > "$rdir/after/qdisc-v80svc.txt"
  tc -s qdisc show dev v80exec > "$rdir/after/qdisc-v80exec.txt"
  for i in $(seq 1 "$num_exec"); do
    local ip=$((50 + i))
    vm "$ip" 'for u in $(systemctl list-units --type=slice --no-legend "algoos_*.slice" | awk "{print \$1}"); do cg=$(systemctl show "$u" -p ControlGroup --value); echo "--- $u ---"; cat "/sys/fs/cgroup$cg/cpu.stat"; echo "memory.peak=$(cat /sys/fs/cgroup$cg/memory.peak 2>/dev/null || echo n/a)"; done' > "$rdir/after/exec-$ip-cgroups.txt" &
  done
  wait

  vm 20 'docker exec -i algoos-data-postgres-1 psql -U algoos -d algoos' <<'SQL' > "$rdir/after/db-reconcile.txt"
SELECT status, verdict, count(*) FROM submissions GROUP BY 1,2 ORDER BY 1,2;
SELECT state, count(*) FROM submission_cases GROUP BY 1 ORDER BY 1;
SELECT count(*) AS outbox_total, count(*) FILTER (WHERE published_at IS NULL) AS outbox_unpublished FROM outbox;
SELECT count(*) AS total,
  round(EXTRACT(EPOCH FROM (max(finalized_at) - min(submitted_at)))::numeric, 3) AS db_span_s,
  round(EXTRACT(EPOCH FROM (max(finalized_at) - max(submitted_at)))::numeric, 3) AS db_drain_s,
  round((percentile_cont(0.50) WITHIN GROUP (ORDER BY EXTRACT(EPOCH FROM (finalized_at - submitted_at))))::numeric, 3) AS db_turn_p50_s,
  round((percentile_cont(0.95) WITHIN GROUP (ORDER BY EXTRACT(EPOCH FROM (finalized_at - submitted_at))))::numeric, 3) AS db_turn_p95_s
FROM submissions WHERE finalized_at IS NOT NULL;
SQL

  scp "${SSH_OPTS[@]}" -r "root@10.77.0.30:/srv/algoos-results/$round" "$rdir/load/"
  (cd "$rdir" && find . -type f ! -name SHA256SUMS -print0 | sort -z | xargs -0 sha256sum > SHA256SUMS)
  echo "=== COMPLETED $round ==="
  cat "$rdir/load/$round/summary.json"
  cat "$rdir/after/db-reconcile.txt"
}

teardown_vms() {
  local doms=("$@")
  for dom in "${doms[@]}"; do
    virsh shutdown "$dom" >/dev/null 2>&1 || true
  done
  for dom in "${doms[@]}"; do
    for i in $(seq 1 25); do
      [ "$(virsh domstate "$dom" 2>/dev/null || echo 'shut off')" = "shut off" ] && break
      sleep 2
    done
    [ "$(virsh domstate "$dom" 2>/dev/null || echo 'shut off')" = "shut off" ] || virsh destroy "$dom" >/dev/null 2>&1 || true
    virsh undefine "$dom" --nvram >/dev/null 2>&1 || true
    rm -f "/var/lib/libvirt/images/algoos80/${dom}.qcow2" \
          "/var/lib/libvirt/images/algoos80/${dom}-data.qcow2" \
          "/var/lib/libvirt/images/algoos80/${dom}-seed.iso" \
          "/var/lib/libvirt/images/algoos80/${dom}-serial.log"
  done
}
