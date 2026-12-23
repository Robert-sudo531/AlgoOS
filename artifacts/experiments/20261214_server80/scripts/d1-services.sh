#!/bin/bash
set -euo pipefail
umask 077
cd /root/algoos80

opts=(-F /dev/null -o BatchMode=yes -o ConnectTimeout=5 -o StrictHostKeyChecking=yes -o UserKnownHostsFile=/root/algoos80/private/known -i /root/algoos80/private/guest)
vm() { local ip=$1; shift; ssh "${opts[@]}" "root@10.77.0.$ip" "$@"; }

echo "=== 1. VERIFY D1 VMs RUNNING & ADD HOST KEYS ==="
for name in a80-domserver a80-d1-judge01; do
  if [ "$(virsh domstate "$name")" != "running" ]; then
    virsh start "$name"
  fi
done

for ip in 21 61; do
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

echo "=== 2. GENERATE D1 CREDENTIALS IF ABSENT ==="
if [ ! -f private/d1-server.env ]; then
  db_pw=$(openssl rand -hex 20)
  db_root=$(openssl rand -hex 20)
  cat > private/d1-server.env <<ENV
DJ_CONTROL_IP=10.77.0.21
DJ_BIND_IP=10.77.0.21
MYSQL_PASSWORD=$db_pw
MYSQL_ROOT_PASSWORD=$db_root
DJ_READY_URL=http://10.77.0.21:12345/
DJ_READY_TIMEOUT=240
ENV
  chmod 0600 private/d1-server.env
fi

echo "=== 3. DEPLOY DOMSERVER (10.77.0.21) ==="
test -s domjudge-data.tar
test -s deps/docker-cli.deb
scp "${opts[@]}" deps/docker-cli.deb domjudge-data.tar private/d1-server.env inputs/domjudge-languages/bootstrap.sql root@10.77.0.21:/root/
vm 21 'bash -s' <<'GUEST'
set -euo pipefail
dpkg -s docker-cli >/dev/null 2>&1 || dpkg -i /root/docker-cli.deb
mkdir -p /var/lib/docker
if [ -z "$(blkid -s TYPE -o value /dev/vdb 2>/dev/null || true)" ]; then
  test -z "$(wipefs --no-act /dev/vdb)"
  mkfs.ext4 -L dj-domserver /dev/vdb
fi
mountpoint -q /var/lib/docker || mount /dev/vdb /var/lib/docker
uuid=$(blkid -s UUID -o value /dev/vdb)
grep -q "$uuid" /etc/fstab || printf 'UUID=%s /var/lib/docker ext4 defaults 0 2\n' "$uuid" >> /etc/fstab
systemctl enable --now docker
docker load -i /root/domjudge-data.tar
docker images --digests

install -d -m 0755 /etc/domjudge
install -m 0644 /opt/algoos/domjudge/compose/server.yml /etc/domjudge/server.yml
install -m 0600 /root/d1-server.env /etc/domjudge/node.env
ln -sfn /etc/domjudge/server.yml /etc/domjudge/compose.yml

cd /etc/domjudge
if docker compose version >/dev/null 2>&1; then compose=(docker compose); else compose=(docker-compose); fi
"${compose[@]}" --env-file node.env -f compose.yml up -d --pull never

echo "Waiting for domserver initialization..."
for i in $(seq 1 90); do
  if "${compose[@]}" --env-file node.env -f compose.yml exec -T domserver test -s /opt/domjudge/domserver/etc/initial_admin_password.secret </dev/null 2>/dev/null \
     && "${compose[@]}" --env-file node.env -f compose.yml exec -T domserver test -s /opt/domjudge/domserver/etc/restapi.secret </dev/null 2>/dev/null \
     && curl -sf http://10.77.0.21:12345/api/v4/info >/dev/null 2>&1; then
    break
  fi
  if [ "$i" = 90 ]; then
    "${compose[@]}" --env-file node.env -f compose.yml ps
    "${compose[@]}" --env-file node.env -f compose.yml logs --tail 60 domserver
    exit 1
  fi
  sleep 2
done

# Import 7 languages + 3 official config flags once into fresh DB
existing=$("${compose[@]}" --env-file node.env -f compose.yml exec -T mariadb sh -c 'exec mariadb -N -B --user=root --password="$MARIADB_ROOT_PASSWORD" domjudge -e "SELECT count(*) FROM language WHERE langid IN ('\''a_gnucpp98'\'','\''a_gnucpp11'\'','\''a_gnucpp14'\'','\''a_gnucpp17'\'','\''a_cpp17'\'','\''a_gnuc99'\'','\''a_c17'\'')"' </dev/null)
if [ "$existing" = "0" ]; then
  "${compose[@]}" --env-file node.env -f compose.yml exec -T mariadb sh -c 'exec mariadb --user=root --password="$MARIADB_ROOT_PASSWORD" domjudge' < /root/bootstrap.sql
fi
imported=$("${compose[@]}" --env-file node.env -f compose.yml exec -T mariadb sh -c 'exec mariadb -N -B --user=root --password="$MARIADB_ROOT_PASSWORD" domjudge -e "SELECT count(*) FROM language WHERE langid IN ('\''a_gnucpp98'\'','\''a_gnucpp11'\'','\''a_gnucpp14'\'','\''a_gnucpp17'\'','\''a_cpp17'\'','\''a_gnuc99'\'','\''a_c17'\'')"' </dev/null)
echo "DB imported AlgoOS languages: $imported"
test "$imported" = "7"

"${compose[@]}" --env-file node.env -f compose.yml exec -T domserver cat /opt/domjudge/domserver/etc/initial_admin_password.secret </dev/null > /root/admin_pw.txt
"${compose[@]}" --env-file node.env -f compose.yml exec -T domserver cat /opt/domjudge/domserver/etc/restapi.secret </dev/null > /root/restapi.secret
chmod 0600 /root/admin_pw.txt /root/restapi.secret
"${compose[@]}" --env-file node.env -f compose.yml ps
GUEST

echo "=== 4. BUILD PRIVATE ACCESS JSON & CONFIGURE CONTEST FROM LOAD VM ==="
admin_pw=$(vm 21 'tr -d "\r\n" < /root/admin_pw.txt')
rest_line=$(vm 21 'grep -v "^#" /root/restapi.secret | grep -v "^$" | head -n 1')
jh_user=$(printf '%s\n' "$rest_line" | awk '{print $3}')
jh_pass=$(printf '%s\n' "$rest_line" | awk '{print $4}')
test -n "$admin_pw" && test -n "$jh_user" && test -n "$jh_pass"

python3 - "$admin_pw" "$jh_user" "$jh_pass" <<'PY'
import json, pathlib, sys
admin_pw, jh_user, jh_pass = sys.argv[1:4]
p = pathlib.Path("/root/algoos80/private/d1-access.json")
data = json.loads(p.read_text()) if p.exists() else {}
data["admin_user"] = "admin"
data["admin_password"] = admin_pw
data["judgehost_user"] = jh_user
data["judgehost_password"] = jh_pass
p.write_text(json.dumps(data, indent=2) + "\n")
p.chmod(0o600)
PY

scp "${opts[@]}" private/d1-access.json root@10.77.0.30:/root/d1-access.json
vm 30 'bash -s' <<'GUEST'
set -euo pipefail
chmod 0600 /root/d1-access.json
cd /opt/algoos
export PYTHONPATH=/opt/algoos
rm -f /root/d1-setup-check.json /root/d1-verify-check.json
.venv/bin/python -m domjudge.adapters.configure \
  --api http://10.77.0.21:12345 \
  --contest cf991-d1-01 \
  --packages /opt/formal-inputs/domjudge-problems \
  --languages /opt/formal-inputs/domjudge-languages \
  --credentials-file /root/d1-access.json \
  --output /root/d1-setup-check.json
.venv/bin/python -m domjudge.adapters.configure \
  --api http://10.77.0.21:12345 \
  --contest cf991-d1-01 \
  --packages /opt/formal-inputs/domjudge-problems \
  --languages /opt/formal-inputs/domjudge-languages \
  --credentials-file /root/d1-access.json \
  --output /root/d1-verify-check.json \
  --verify-only
python3 - <<'PY'
import json, pathlib
a = json.loads(pathlib.Path("/root/d1-access.json").read_text())
lines = [
    "DOMJUDGE_API=http://10.77.0.21:12345",
    f"DJ_CONTEST={a['contest']}",
    f"DOMJUDGE_SUBMIT_USER={a['submit_user']}",
    f"DOMJUDGE_SUBMIT_PASSWORD={a['submit_password']}",
    f"DOMJUDGE_READER_USER={a['reader_user']}",
    f"DOMJUDGE_READER_PASSWORD={a['reader_password']}",
]
p = pathlib.Path("/root/d1-load.env")
p.write_text("\n".join(lines) + "\n")
p.chmod(0o600)
PY
GUEST
scp "${opts[@]}" root@10.77.0.30:/root/d1-access.json private/d1-access.json
chmod 0600 private/d1-access.json

echo "=== 5. DEPLOY D1 JUDGEHOST WITH 48 INDEPENDENT DAEMONS (10.77.0.61) ==="
cat > private/d1-judge-creds.env <<ENV
DJ_CONTROL_IP=10.77.0.21
DJ_JUDGEHOST_NAME=a80-d1-judge01
JUDGEDAEMON_USERNAME=$jh_user
JUDGEDAEMON_PASSWORD=$jh_pass
ENV
chmod 0600 private/d1-judge-creds.env

scp "${opts[@]}" deps/docker-cli.deb domjudge-data.tar private/d1-judge-creds.env root@10.77.0.61:/root/
vm 61 'bash -s' <<'GUEST'
set -euo pipefail
dpkg -s docker-cli >/dev/null 2>&1 || dpkg -i /root/docker-cli.deb
mkdir -p /var/lib/docker
if [ -z "$(blkid -s TYPE -o value /dev/vdb 2>/dev/null || true)" ]; then
  test -z "$(wipefs --no-act /dev/vdb)"
  mkfs.ext4 -L dj-d1-judge /dev/vdb
fi
mountpoint -q /var/lib/docker || mount /dev/vdb /var/lib/docker
uuid=$(blkid -s UUID -o value /dev/vdb)
grep -q "$uuid" /etc/fstab || printf 'UUID=%s /var/lib/docker ext4 defaults 0 2\n' "$uuid" >> /etc/fstab
sysctl -w fs.inotify.max_user_instances=1024 fs.inotify.max_user_watches=524288 >/dev/null
systemctl enable --now docker
docker load -i /root/domjudge-data.tar
docker images --digests

docker network inspect dj-judges >/dev/null 2>&1 || docker network create --subnet 172.30.0.0/24 dj-judges

# Resolve exact domjudge UID:GID inside judgehost image once
dj_uidgid=$(docker run --rm --entrypoint sh domjudge/judgehost:9.0.1 -c 'echo $(id -u domjudge):$(id -g domjudge)')
echo "judgehost domjudge uid:gid = $dj_uidgid"

set -a
source /root/d1-judge-creds.env
set +a

if docker compose version >/dev/null 2>&1; then compose=(docker compose); else compose=(docker-compose); fi

for i in $(seq 0 47); do
  printf -v tag 'dj-d1-%02d' "$i"
  uid=$((62860 + i))
  dir="/etc/domjudge/$tag"
  install -d -m 0755 "$dir"
  cat > "$dir/node.env" <<ENV
DJ_CONTROL_IP=$DJ_CONTROL_IP
DJ_JUDGEHOST_NAME=$DJ_JUDGEHOST_NAME
DJ_CPU=$i
RUN_USER_UID_GID=$uid
JUDGEDAEMON_USERNAME=$JUDGEDAEMON_USERNAME
JUDGEDAEMON_PASSWORD=$JUDGEDAEMON_PASSWORD
ENV
  chmod 0600 "$dir/node.env"
  cat > "$dir/compose.yml" <<YAML
name: $tag
services:
  judgehost:
    image: domjudge/judgehost:9.0.1
    pull_policy: never
    restart: unless-stopped
    hostname: \${DJ_JUDGEHOST_NAME:?set a unique name per VM}
    privileged: true
    cgroup: host
    cpuset: "\${DJ_CPU:-0}"
    networks:
      - dj-judges
    environment:
      CONTAINER_TIMEZONE: UTC
      DOMSERVER_BASEURL: "http://\${DJ_CONTROL_IP:-10.77.0.21}:12345/"
      JUDGEDAEMON_USERNAME: \${JUDGEDAEMON_USERNAME:-judgehost}
      JUDGEDAEMON_PASSWORD: \${JUDGEDAEMON_PASSWORD:?set in private env file}
      DAEMON_ID: "\${DJ_CPU:-0}"
      RUN_USER_UID_GID: "\${RUN_USER_UID_GID:?unique uid per daemon}"
    volumes:
      - /sys/fs/cgroup:/sys/fs/cgroup:rw
      - judgehost-state:/opt/domjudge/judgehost/judgings
volumes:
  judgehost-state:
    external: true
    name: ${tag}_judgehost-state
networks:
  dj-judges:
    external: true
YAML
  vol="${tag}_judgehost-state"
  docker volume inspect "$vol" >/dev/null 2>&1 || docker volume create "$vol" >/dev/null
  mp=$(docker volume inspect -f '{{.Mountpoint}}' "$vol")
  chown -hR "$dj_uidgid" "$mp"
done

# Start daemon 0 first so /sys/fs/cgroup/domjudge initializes without race
(cd /etc/domjudge/dj-d1-00 && "${compose[@]}" --env-file node.env -f compose.yml up -d --pull never >/dev/null)
sleep 3

# Start remaining 47 independent Compose projects in controlled waves of 8
for i in $(seq 1 47); do
  printf -v tag 'dj-d1-%02d' "$i"
  (cd "/etc/domjudge/$tag" && "${compose[@]}" --env-file node.env -f compose.yml up -d --pull never >/dev/null) &
  if [ $(( i % 8 )) -eq 0 ]; then wait; fi
done
wait

running=$(docker ps --filter status=running -q | wc -l)
echo "Running judgehost containers on a80-d1-judge01: $running"
test "$running" = "48"
# Verify all 48 containers have 48 distinct domjudge-run-<i> UIDs (62860..62907)
distinct_uids=$(for i in $(seq 0 47); do printf -v tag 'dj-d1-%02d-judgehost-1' "$i"; docker exec "$tag" id -u "domjudge-run-$i"; done | sort -u | wc -l)
echo "Distinct domjudge-run UIDs across 48 containers: $distinct_uids"
test "$distinct_uids" = "48"
GUEST

echo "=== 6. SYNC CLOCKS FOR D1 GUESTS (21, 30, 61) ==="
for ip in 21 30 61; do
  t0=$(python3 -c 'import time; print(time.time_ns())')
  gt=$(vm "$ip" "python3 -c 'import time; print(time.time_ns())'")
  t1=$(python3 -c 'import time; print(time.time_ns())')
  adj=$(python3 -c 'import sys; t0,t1=int(sys.argv[1]),int(sys.argv[2]); print(f"{(t1 + (t1-t0)//2)/1e9:.6f}")' "$t0" "$t1")
  vm "$ip" "date -u -s '@$adj' >/dev/null"
done
echo "D1_SERVICES_DONE"
