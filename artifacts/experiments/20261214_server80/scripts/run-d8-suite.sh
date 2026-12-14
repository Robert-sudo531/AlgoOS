#!/bin/bash
set -euo pipefail
source /root/algoos80/algoos-suite-lib.sh

echo "=== DEFINE & BOOT D8 (domserver 12/40 + 8x 7/16 judgehosts, 6 daemons each = 48) ==="
python3 /root/algoos80/define-topo.py d8
D8_DOMS=(a80-d8-domserver a80-d8-judge01 a80-d8-judge02 a80-d8-judge03 a80-d8-judge04 a80-d8-judge05 a80-d8-judge06 a80-d8-judge07 a80-d8-judge08)
for d in "${D8_DOMS[@]}"; do virsh start "$d"; done
wait_and_scan_vms 21 61 62 63 64 65 66 67 68
sync_clocks 21 30 61 62 63 64 65 66 67 68

# 1. Domserver env & bootstrap
db_pw=$(openssl rand -hex 20)
db_root=$(openssl rand -hex 20)
cat > private/d8-server.env <<ENV
DJ_CONTROL_IP=10.77.0.21
DJ_BIND_IP=10.77.0.21
MYSQL_PASSWORD=$db_pw
MYSQL_ROOT_PASSWORD=$db_root
DJ_READY_URL=http://10.77.0.21:12345/
DJ_READY_TIMEOUT=240
ENV
chmod 0600 private/d8-server.env

scp "${SSH_OPTS[@]}" deps/docker-cli.deb domjudge-data.tar private/d8-server.env inputs/domjudge-languages/bootstrap.sql root@10.77.0.21:/root/
vm 21 'bash -s' <<'GUEST'
set -euo pipefail
dpkg -s docker-cli >/dev/null 2>&1 || dpkg -i /root/docker-cli.deb
mkdir -p /var/lib/docker
if [ -z "$(blkid -s TYPE -o value /dev/vdb 2>/dev/null || true)" ]; then
  test -z "$(wipefs --no-act /dev/vdb)"
  mkfs.ext4 -L dj-d8-domserver /dev/vdb
fi
mountpoint -q /var/lib/docker || mount /dev/vdb /var/lib/docker
systemctl enable --now docker
docker load -i /root/domjudge-data.tar
install -d -m 0755 /etc/domjudge
install -m 0644 /opt/algoos/domjudge/compose/server.yml /etc/domjudge/server.yml
install -m 0600 /root/d8-server.env /etc/domjudge/node.env
ln -sfn /etc/domjudge/server.yml /etc/domjudge/compose.yml
GUEST

# 2. Bootstrap docker + images on all 8 judgehosts in waves of 4
for idx in $(seq 1 8); do
  ip=$((60 + idx))
  (
    scp "${SSH_OPTS[@]}" deps/docker-cli.deb domjudge-data.tar "root@10.77.0.${ip}:/root/"
    vm "$ip" 'bash -s' <<'GUEST'
set -euo pipefail
dpkg -s docker-cli >/dev/null 2>&1 || dpkg -i /root/docker-cli.deb
mkdir -p /var/lib/docker
if [ -z "$(blkid -s TYPE -o value /dev/vdb 2>/dev/null || true)" ]; then
  test -z "$(wipefs --no-act /dev/vdb)"
  mkfs.ext4 -i 4096 -L dj-d8-judge /dev/vdb
fi
mountpoint -q /var/lib/docker || mount /dev/vdb /var/lib/docker
sysctl -w fs.inotify.max_user_instances=1024 fs.inotify.max_user_watches=524288 >/dev/null
systemctl enable --now docker
docker load -i /root/domjudge-data.tar
docker network inspect dj-judges >/dev/null 2>&1 || docker network create --subnet 172.30.0.0/24 dj-judges
GUEST
  ) &
  if [ $(( idx % 4 )) -eq 0 ]; then wait; fi
done
wait

reset_d8_cold() {
  local contest=$1
  echo "=== RESET D8 COLD ($contest) ==="
  for idx in $(seq 1 8); do
    ip=$((60 + idx))
    vm "$ip" 'docker ps -q | xargs -r docker stop >/dev/null || true; for i in $(seq 0 5); do vol="dj-d8-0${i}_judgehost-state"; if docker volume inspect "$vol" >/dev/null 2>&1; then mp=$(docker volume inspect -f "{{.Mountpoint}}" "$vol"); find "$mp" -mindepth 1 -delete; fi; done' &
  done
  wait

  vm 21 'bash -s' <<'GUEST'
set -euo pipefail
cd /etc/domjudge
if docker compose version >/dev/null 2>&1; then compose=(docker compose); else compose=(docker-compose); fi
"${compose[@]}" --env-file node.env -f compose.yml down -v >/dev/null 2>&1 || true
"${compose[@]}" --env-file node.env -f compose.yml up -d --pull never >/dev/null
for i in $(seq 1 90); do
  if "${compose[@]}" --env-file node.env -f compose.yml exec -T domserver test -s /opt/domjudge/domserver/etc/initial_admin_password.secret </dev/null 2>/dev/null \
     && "${compose[@]}" --env-file node.env -f compose.yml exec -T domserver test -s /opt/domjudge/domserver/etc/restapi.secret </dev/null 2>/dev/null \
     && curl -sf http://10.77.0.21:12345/api/v4/info >/dev/null 2>&1; then
    break
  fi
  if [ "$i" = 90 ]; then exit 1; fi
  sleep 2
done
"${compose[@]}" --env-file node.env -f compose.yml exec -T mariadb sh -c 'exec mariadb --user=root --password="$MARIADB_ROOT_PASSWORD" domjudge' < /root/bootstrap.sql
"${compose[@]}" --env-file node.env -f compose.yml exec -T domserver cat /opt/domjudge/domserver/etc/initial_admin_password.secret </dev/null > /root/admin_pw.txt
"${compose[@]}" --env-file node.env -f compose.yml exec -T domserver cat /opt/domjudge/domserver/etc/restapi.secret </dev/null > /root/restapi.secret
chmod 0600 /root/admin_pw.txt /root/restapi.secret
GUEST

  admin_pw=$(vm 21 'tr -d "\r\n" < /root/admin_pw.txt')
  rest_line=$(vm 21 'grep -v "^#" /root/restapi.secret | grep -v "^$" | head -n 1')
  jh_user=$(printf '%s\n' "$rest_line" | awk '{print $3}')
  jh_pass=$(printf '%s\n' "$rest_line" | awk '{print $4}')
  python3 - "$admin_pw" "$jh_user" "$jh_pass" <<'PY'
import json, pathlib, sys
p = pathlib.Path("/root/algoos80/private/d8-access.json")
p.write_text(json.dumps({"admin_user": "admin", "admin_password": sys.argv[1], "judgehost_user": sys.argv[2], "judgehost_password": sys.argv[3]}, indent=2) + "\n")
p.chmod(0o600)
PY
  scp "${SSH_OPTS[@]}" private/d8-access.json root@10.77.0.30:/root/d8-access.json
  vm 30 "bash -s" -- "$contest" <<'GUEST'
set -euo pipefail
contest=$1
chmod 0600 /root/d8-access.json
cd /opt/algoos
export PYTHONPATH=/opt/algoos
rm -f /root/d8-setup.json
.venv/bin/python -m domjudge.adapters.configure \
  --api http://10.77.0.21:12345 \
  --contest "$contest" \
  --packages /opt/formal-inputs/domjudge-problems \
  --languages /opt/formal-inputs/domjudge-languages \
  --credentials-file /root/d8-access.json \
  --output /root/d8-setup.json
python3 - <<'PY'
import json, pathlib
a = json.loads(pathlib.Path("/root/d8-access.json").read_text())
p = pathlib.Path("/root/d8-load.env")
p.write_text("\n".join([
    "DOMJUDGE_API=http://10.77.0.21:12345",
    f"DJ_CONTEST={a['contest']}",
    f"DOMJUDGE_SUBMIT_USER={a['submit_user']}",
    f"DOMJUDGE_SUBMIT_PASSWORD={a['submit_password']}",
    f"DOMJUDGE_READER_USER={a['reader_user']}",
    f"DOMJUDGE_READER_PASSWORD={a['reader_password']}",
]) + "\n")
p.chmod(0o600)
PY
GUEST

  # Start 6 independent daemons on each of the 8 judgehost VMs (48 total) with isolated RUN_USER_UID_GID=62860..62865
  for idx in $(seq 1 8); do
    ip=$((60 + idx))
    jname=$(printf 'a80-d8-judge%02d' "$idx")
    (
      vm "$ip" "bash -s" -- "$jname" "$jh_user" "$jh_pass" <<'GUEST'
set -euo pipefail
jname=$1; jh_user=$2; jh_pass=$3
if docker compose version >/dev/null 2>&1; then compose=(docker compose); else compose=(docker-compose); fi
dj_uidgid=$(docker run --rm --entrypoint sh domjudge/judgehost:9.0.1 -c 'echo $(id -u domjudge):$(id -g domjudge)')
for i in $(seq 0 5); do
  printf -v tag 'dj-d8-%02d' "$i"
  uid=$((62860 + i))
  dir="/etc/domjudge/$tag"
  install -d -m 0755 "$dir"
  cat > "$dir/node.env" <<ENV
DJ_CONTROL_IP=10.77.0.21
DJ_JUDGEHOST_NAME=$jname
DJ_CPU=$i
RUN_USER_UID_GID=$uid
JUDGEDAEMON_USERNAME=$jh_user
JUDGEDAEMON_PASSWORD=$jh_pass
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
(cd /etc/domjudge/dj-d8-00 && "${compose[@]}" --env-file node.env -f compose.yml up -d --force-recreate --pull never >/dev/null)
sleep 2
for i in $(seq 1 5); do
  printf -v tag 'dj-d8-%02d' "$i"
  (cd "/etc/domjudge/$tag" && "${compose[@]}" --env-file node.env -f compose.yml up -d --force-recreate --pull never >/dev/null) &
done
wait
test "$(docker ps -q | wc -l)" = "6"
GUEST
    ) &
  done
  wait

  # Wait for all 48 judgehosts active in domserver API
  vm 30 'bash -s' <<'GUEST'
set -euo pipefail
cd /opt/algoos
for attempt in $(seq 1 30); do
  if .venv/bin/python - <<'PY'; then break; fi
import json, pathlib, httpx
a = json.loads(pathlib.Path("/root/d8-access.json").read_text())
jhs = httpx.get("http://10.77.0.21:12345/api/v4/judgehosts", auth=(a["admin_user"], a["admin_password"]), trust_env=False, timeout=10).json()
exp = {f"a80-d8-judge{h:02d}-{d}" for h in range(1, 9) for d in range(6)}
act = {j["hostname"] for j in jhs if j.get("enabled") and not j.get("hidden") and j.get("polltime")}
assert exp <= act, f"waiting: {len(exp & act)}/48"
print("D8_READY_48_DAEMONS")
PY
  if [ "$attempt" = 30 ]; then exit 1; fi
  sleep 2
done
GUEST
}

run_d8_round() {
  local round=$1
  local contest=$2
  local mode=${3:-server80}
  local rdir="/root/algoos80/results/$round"
  mkdir -p "$rdir/before" "$rdir/after" "$rdir/load"
  virsh domstats > "$rdir/before/virsh-domstats.txt"
  for dom in $(virsh list --name | grep -v '^$'); do
    echo "=== $dom ===" >> "$rdir/before/schedinfo.txt"
    virsh schedinfo "$dom" >> "$rdir/before/schedinfo.txt" 2>&1 || true
  done
  cat /proc/net/dev > "$rdir/before/host-net-dev.txt"
  tc -s qdisc show dev v80svc > "$rdir/before/qdisc-v80svc.txt"
  tc -s qdisc show dev v80exec > "$rdir/before/qdisc-v80exec.txt"
  systemctl stop "algoos-telemetry-$round.service" 2>/dev/null || true
  systemd-run --unit="algoos-telemetry-$round" -p WorkingDirectory=/root/algoos80 \
    python3 /root/algoos80/telemetry-sampler.py --output "$rdir/telemetry.jsonl" --interval 30

  local rc=0
  vm 30 "bash -s" -- "$round" "$mode" <<'GUEST' || rc=$?
set -euo pipefail
round=$1; mode=$2
cd /opt/algoos
set -a; source /root/d8-load.env; set +a
export PYTHONPATH=/opt/algoos
if [ "$mode" = "server80" ]; then
  .venv/bin/python -m experiments.runner.server80 run /opt/formal-inputs "$round" /srv/algoos-results
elif [ "$mode" = "burst300" ]; then
  .venv/bin/python -m experiments.runner.replay_paired domjudge 5141 300 "/srv/algoos-results/$round" \
    --api "$DOMJUDGE_API" --contest "$DJ_CONTEST" --concurrency 8 --speed 1000 \
    --archive /opt/algoos/assets/contests/codeforces991/sources.zip
elif [ "$mode" = "w300" ]; then
  .venv/bin/python -m experiments.runner.replay_paired domjudge 5141 300 "/srv/algoos-results/$round" \
    --api "$DOMJUDGE_API" --contest "$DJ_CONTEST" --concurrency 8 --speed 1 \
    --archive /opt/algoos/assets/contests/codeforces991/sources.zip
else
  echo "unknown mode $mode" >&2; exit 2
fi
GUEST

  systemctl stop "algoos-telemetry-$round.service" 2>/dev/null || true
  virsh domstats > "$rdir/after/virsh-domstats.txt"
  cat /proc/net/dev > "$rdir/after/host-net-dev.txt"
  tc -s qdisc show dev v80svc > "$rdir/after/qdisc-v80svc.txt"
  tc -s qdisc show dev v80exec > "$rdir/after/qdisc-v80exec.txt"
  vm 21 'docker exec dj-baseline-domserver-1 grep -iE "CRITICAL|Exception|1467|Deadlock" /opt/domjudge/domserver/webapp/var/log/prod.log 2>/dev/null | tail -n 30' > "$rdir/after/domserver-errors.log" || true
  for idx in $(seq 1 8); do
    ip=$((60 + idx))
    echo "=== judge0${idx} ===" >> "$rdir/after/judge-inodes.txt"
    vm "$ip" 'df -ih /var/lib/docker; df -h /var/lib/docker' >> "$rdir/after/judge-inodes.txt" 2>&1 || true
  done

  vm 21 "bash -s" -- "$contest" <<'GUEST' > "$rdir/after/domserver-reconcile.txt"
set -euo pipefail
contest=$1
docker exec dj-baseline-mariadb-1 sh -c "mariadb -u root -p\"\$MARIADB_ROOT_PASSWORD\" domjudge -e \"SELECT count(DISTINCT h.hostname) AS active_daemons, count(*) AS completed_runs FROM judging_run r JOIN judgetask t ON t.judgetaskid=r.judgetaskid JOIN judgehost h ON h.judgehostid=t.judgehostid JOIN judging j ON j.judgingid=r.judgingid JOIN submission s ON s.submitid=j.submitid JOIN contest c ON c.cid=s.cid WHERE c.externalid='$contest' AND j.valid=1 AND r.endtime IS NOT NULL; SELECT j.result, count(*) FROM judging j JOIN submission s ON s.submitid=j.submitid JOIN contest c ON c.cid=s.cid WHERE c.externalid='$contest' AND j.valid=1 GROUP BY 1;\""
GUEST

  scp "${SSH_OPTS[@]}" -r "root@10.77.0.30:/srv/algoos-results/$round" "$rdir/load/" || true
  if [ "$rc" != "0" ] || [ ! -s "$rdir/load/$round/summary.json" ]; then
    python3 - "$rdir/load/$round/events.jsonl" "$rdir/after/partial-summary.json" "$rc" <<'PY'
import json, sys
from collections import Counter
evs = [json.loads(l) for l in open(sys.argv[1])]
accs = {e["source_id"]: e for e in evs if e["event"] == "accepted"}
terms = [e for e in evs if e["event"] == "terminal"]
errs = [e for e in evs if "error" in e["event"]]
lats = sorted(t["observed_s"] - accs[t["source_id"]]["sent_s"] for t in terms if t["source_id"] in accs)
def pct(a, q): return a[round((len(a)-1)*q)] if a else None
first_s = min((a["sent_s"] for a in accs.values()), default=0)
last_s = max((a["sent_s"] for a in accs.values()), default=0)
last_t = max((t["observed_s"] for t in terms), default=0)
out = {
    "exit_code": int(sys.argv[3]),
    "accepted": len(accs),
    "terminal": len(terms),
    "submit_errors": len(errs),
    "sample_errors": errs[:5],
    "verdicts": dict(Counter(t.get("verdict") for t in terms)),
    "first_send_to_last_observed_s": round(last_t - first_s, 3),
    "drain_s": round(last_t - last_s, 3),
    "turnaround_p50_s": round(pct(lats, 0.50), 3) if lats else None,
    "turnaround_p95_s": round(pct(lats, 0.95), 3) if lats else None,
    "turnaround_p99_s": round(pct(lats, 0.99), 3) if lats else None,
}
open(sys.argv[2], "w").write(json.dumps(out, indent=2) + "\n")
print("PARTIAL_SUMMARY:", json.dumps(out))
PY
  else
    echo "=== COMPLETED $round ==="
    cat "$rdir/load/$round/summary.json"
  fi
  cat "$rdir/after/domserver-reconcile.txt"
  (cd "$rdir" && find . -type f ! -name SHA256SUMS -print0 | sort -z | xargs -0 sha256sum > SHA256SUMS)
}

# 1. D8 Baseline (W1000) + Saturated Burst Probe (W300 cold burst speed=1000)
reset_d8_cold cf991-d8-base
run_d8_round factor-01-D8 cf991-d8-base server80
reset_d8_cold cf991-d8-burst
run_d8_round burst300-01-D8 cf991-d8-burst burst300

# 2. D8-slow (VMs 1, 3, 5, 8 @ 50% CPU quota — exact mirror of A8-slow!)
for idx in 01 03 05 08; do
  virsh schedinfo "a80-d8-judge${idx}" --set vcpu_period=100000 --set vcpu_quota=50000 --live
done
reset_d8_cold cf991-d8-slow
run_d8_round factor-01-D8-slow cf991-d8-slow server80
reset_d8_cold cf991-d8-slow-burst
run_d8_round burst300-01-D8-slow cf991-d8-slow-burst burst300
for idx in 01 03 05 08; do
  virsh schedinfo "a80-d8-judge${idx}" --set vcpu_period=100000 --set vcpu_quota=-1 --live
done

# 3. D8 Cold + Warm Cache Pair (W300 x 2)
reset_d8_cold cf991-d8-cache
run_d8_round cache-01-D8 cf991-d8-cache server80
if [ -s /root/algoos80/results/cache-01-D8/load/cache-01-D8/summary.json ]; then
  run_d8_round cache-01-D8-repeat cf991-d8-cache server80
else
  run_d8_round cache-01-D8-repeat cf991-d8-cache w300
fi

echo "=== TEARDOWN D8 VMs ==="
teardown_vms "${D8_DOMS[@]}"
echo "D8_SUITE_DONE"
