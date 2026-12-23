#!/bin/bash
set -euo pipefail
umask 077
cd /root/algoos80

opts=(-F /dev/null -o BatchMode=yes -o ConnectTimeout=5 -o StrictHostKeyChecking=yes -o UserKnownHostsFile=/root/algoos80/private/known -i /root/algoos80/private/guest)
vm() { local ip=$1; shift; ssh "${opts[@]}" "root@10.77.0.$ip" "$@"; }

echo "=== 1. START A2 VMs & REFRESH HOST KEYS ==="
for name in a80-a2-control a80-a2-data a80-a2-exec01 a80-a2-exec02; do
  if [ "$(virsh domstate "$name")" != "running" ]; then
    virsh start "$name"
  fi
done

for ip in 10 20 51 52; do
  for attempt in $(seq 1 60); do
    key=$(ssh-keyscan -T 3 -t ed25519 "10.77.0.$ip" 2>/dev/null || true)
    if [ -n "$key" ]; then
      grep -v "^10\.77\.0\.$ip " private/known > private/known.tmp || true
      printf '%s\n' "$key" >> private/known.tmp
      mv private/known.tmp private/known
      chmod 0600 private/known
      break
    fi
    if [ "$attempt" = 60 ]; then echo "Timeout waiting for SSH on 10.77.0.$ip" >&2; exit 1; fi
    sleep 2
  done
  vm "$ip" "cloud-init status --wait >/dev/null || true; hostname; nproc; ip -br addr; ip route"
done

echo "=== 2. GENERATE FRESH A2 CREDENTIALS ==="
if [ ! -f private/a2-app.env ]; then
  db=$(openssl rand -hex 24)
  s3=$(openssl rand -hex 24)
  nats=$(openssl rand -hex 24)
  api=$(openssl rand -hex 32)
  cat > private/a2-data.env <<ENV
ALGOOS_DATA_BIND=10.77.0.20
POSTGRES_USER=algoos
POSTGRES_DB=algoos
POSTGRES_PASSWORD=$db
MINIO_ROOT_USER=algoos
MINIO_ROOT_PASSWORD=$s3
MINIO_IMAGE=algoos-offline/minio:verified
NATS_TOKEN=$nats
ENV
  cat > private/a2-app.env <<ENV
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
  chmod 0600 private/a2-data.env private/a2-app.env
fi

echo "=== 3. DEPLOY A2 DATA VM (10.77.0.20) ==="
scp "${opts[@]}" deps/docker-cli.deb algoos-data.tar private/a2-data.env root@10.77.0.20:/root/
vm 20 'bash -s' <<'GUEST'
set -euo pipefail
dpkg -s docker-cli >/dev/null 2>&1 || dpkg -i /root/docker-cli.deb
mkdir -p /var/lib/docker
if [ -z "$(blkid -s TYPE -o value /dev/vdb 2>/dev/null || true)" ]; then
  test -z "$(wipefs --no-act /dev/vdb)"
  mkfs.ext4 -L algoos-a2-data /dev/vdb
fi
mountpoint -q /var/lib/docker || mount /dev/vdb /var/lib/docker
uuid=$(blkid -s UUID -o value /dev/vdb)
grep -q "$uuid" /etc/fstab || printf 'UUID=%s /var/lib/docker ext4 defaults 0 2\n' "$uuid" >> /etc/fstab
systemctl enable --now docker
docker load -i /root/algoos-data.tar
docker tag sha256:946e5066864985749a8b3e478e354194c22cadecab5dce241fd2792b4d3f7bd4 algoos-offline/minio:verified
cd /opt/algoos/nodes/data/deploy
if docker compose version >/dev/null 2>&1; then compose=(docker compose); else compose=(docker-compose); fi
"${compose[@]}" --env-file /root/a2-data.env up -d --pull never
for i in $(seq 1 30); do
  if docker inspect -f '{{.State.Health.Status}}' algoos-data-postgres-1 2>/dev/null | grep -qx healthy \
     && docker inspect -f '{{.State.Health.Status}}' algoos-data-redis-1 2>/dev/null | grep -qx healthy; then
    break
  fi
  sleep 2
done
"${compose[@]}" --env-file /root/a2-data.env ps
GUEST

echo "=== 4. DEPLOY A2 CONTROL VM (10.77.0.10) ==="
scp "${opts[@]}" private/a2-app.env roles-a2.py root@10.77.0.10:/root/
vm 10 "rm -rf /opt/formal-problems && mkdir -p /opt/formal-problems"
scp "${opts[@]}" -r inputs/algoos-problems/. root@10.77.0.10:/opt/formal-problems/
vm 10 'bash -s' <<'GUEST'
set -euo pipefail
cd /opt/algoos
test -f /opt/formal-problems/cf991A/problem.json
test -f /opt/formal-problems/cf991F/problem.json
if [ ! -s /root/roles-a2/control/role_roster.json ]; then
  rm -rf /root/roles-a2
  PYTHONPATH=/opt/algoos:/usr/lib/python3/dist-packages .venv/bin/python /root/roles-a2.py
fi
bash deploy/scripts/install_node.sh --install-only control
install -m 0640 -o root -g algoos /root/a2-app.env /etc/algoos/algoos.env
install -m 0644 /root/roles-a2/control/role_roster.json /etc/algoos/role_roster.json
install -m 0644 /root/roles-a2/control/control-mode.env /etc/algoos/control-mode.env
systemctl enable --now algoos-api algoos-control
for i in $(seq 1 40); do
  if curl -sf http://127.0.0.1:8080/healthz; then echo; break; fi
  if [ "$i" = 40 ]; then journalctl -u algoos-api -u algoos-control -n 40 --no-pager; exit 1; fi
  sleep 2
done
systemctl is-active algoos-api algoos-control
GUEST

echo "=== 5. DEPLOY A2 EXEC01 (10.77.0.51) & EXEC02 (10.77.0.52) ==="
rm -rf a2/staged
mkdir -p a2/staged
scp "${opts[@]}" -r root@10.77.0.10:/root/roles-a2/exec01 root@10.77.0.10:/root/roles-a2/exec02 a2/staged/
for pair in "51:exec01" "52:exec02"; do
  ip=${pair%%:*}
  pkg=${pair#*:}
  scp "${opts[@]}" private/a2-app.env "root@10.77.0.$ip:/root/a2-app.env"
  vm "$ip" "rm -rf /root/a2-runtime"
  scp "${opts[@]}" -r "a2/staged/$pkg" "root@10.77.0.$ip:/root/a2-runtime"
  vm "$ip" 'bash -s' <<'GUEST'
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
install -d /etc/algoos
install -m 0640 -o root -g algoos /root/a2-app.env /etc/algoos/algoos.env
cd /opt/algoos
.venv/bin/python deploy/scripts/install_role_runtime.py --package /root/a2-runtime --apply --activate
GUEST
done

echo "=== 6. STAGE A2 LOAD ENV & SYNC CLOCKS ==="
scp "${opts[@]}" private/a2-app.env root@10.77.0.30:/root/a2-app.env
vm 30 "chmod 0600 /root/a2-app.env"
for ip in 10 20 30 51 52; do
  t0=$(python3 -c 'import time; print(time.time_ns())')
  gt=$(vm "$ip" "python3 -c 'import time; print(time.time_ns())'")
  t1=$(python3 -c 'import time; print(time.time_ns())')
  adj=$(python3 -c 'import sys; t0,t1=int(sys.argv[1]),int(sys.argv[2]); print(f"{(t1 + (t1-t0)//2)/1e9:.6f}")' "$t0" "$t1")
  vm "$ip" "date -u -s '@$adj' >/dev/null"
done
echo "A2_SERVICES_DONE"
