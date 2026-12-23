#!/bin/bash
set -euo pipefail
umask 077
cd /root/algoos80
opts=(-F /dev/null -o BatchMode=yes -o ConnectTimeout=5 -o StrictHostKeyChecking=yes -o UserKnownHostsFile=/root/algoos80/private/known -i /root/algoos80/private/guest)
vm() {
 local ip=$1; shift
 ssh "${opts[@]}" "root@10.77.0.$ip" "$@"
}
put() {
 local ip=$1; shift
 scp "${opts[@]}" "$@" "root@10.77.0.$ip:/root/"
}
test -s algoos-data.tar
echo '9315e8cf9debea1454b8d105f37ad95fda329cd269b583145cd92d94661c9777  algoos-data.tar' | sha256sum -c -
if ! test -f private/app.env; then
 db=$(openssl rand -hex 24)
 s3=$(openssl rand -hex 24)
 nats=$(openssl rand -hex 24)
 api=$(openssl rand -hex 32)
 cat >private/data.env <<ENV
ALGOOS_DATA_BIND=10.77.0.20
POSTGRES_USER=algoos
POSTGRES_DB=algoos
POSTGRES_PASSWORD=$db
MINIO_ROOT_USER=algoos
MINIO_ROOT_PASSWORD=$s3
MINIO_IMAGE=algoos-offline/minio:verified
NATS_TOKEN=$nats
ENV
 cat >private/app.env <<ENV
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
fi
put 20 private/data.env algoos-data.tar
vm 20 'bash -s' <<'GUEST'
set -euo pipefail
mkdir -p /var/lib/docker
if ! blkid /dev/vdb; then
  test "$(lsblk -ndo SERIAL /dev/vdb)" = ""
  test -z "$(wipefs --no-act /dev/vdb)"
  mkfs.ext4 -L algoos-data /dev/vdb
fi
mountpoint -q /var/lib/docker || mount /dev/vdb /var/lib/docker
systemctl start docker
docker load -i /root/algoos-data.tar
docker tag sha256:9158c67aa441627c366442e84656f689e16bec4809851ec64318561a365b69e4 algoos-offline/minio:verified
cd /opt/algoos/nodes/data/deploy
if docker compose version >/dev/null 2>&1; then compose=(docker compose); else compose=(docker-compose); fi
"${compose[@]}" --env-file /root/data.env up -d --pull never
"${compose[@]}" --env-file /root/data.env ps
GUEST
put 10 private/app.env roles-a1.py
scp "${opts[@]}" -r inputs/algoos-problems root@10.77.0.10:/opt/formal-problems
vm 10 'bash -s' <<'GUEST'
set -euo pipefail
cd /opt/algoos
export PYTHONPATH=/opt/algoos
if ! test -s /root/roles-a1/control/role_roster.json; then .venv/bin/python /root/roles-a1.py; fi
bash deploy/scripts/install_node.sh --install-only control
install -m 0640 -o root -g algoos /root/app.env /etc/algoos/algoos.env
install -m 0644 /root/roles-a1/control/role_roster.json /etc/algoos/role_roster.json
install -m 0644 /root/roles-a1/control/control-mode.env /etc/algoos/control-mode.env
cat /etc/algoos/control-mode.env
systemctl start algoos-api algoos-control
GUEST
mkdir -p a1/staged
scp "${opts[@]}" -r root@10.77.0.10:/root/roles-a1/exec a1/staged
put 51 private/app.env
scp "${opts[@]}" -r a1/staged/exec root@10.77.0.51:/root/a1-runtime
vm 51 'bash -s' <<'GUEST'
set -euo pipefail
install -d /etc/algoos
install -m 0640 -o root -g algoos /root/app.env /etc/algoos/algoos.env
cd /opt/algoos
.venv/bin/python deploy/scripts/install_role_runtime.py --package /root/a1-runtime --apply --activate
GUEST
scp "${opts[@]}" -r inputs root@10.77.0.30:/opt/formal-inputs
put 30 private/app.env
vm 30 'bash -s' <<'GUEST'
set -euo pipefail
mkdir -p /srv/algoos-results
if ! blkid /dev/vdb; then
 test -z "$(wipefs --no-act /dev/vdb)"
 mkfs.ext4 -L algoos-results /dev/vdb
fi
mountpoint -q /srv/algoos-results || mount /dev/vdb /srv/algoos-results
cd /opt/formal-inputs
sha256sum -c --quiet SHA256SUMS
GUEST
