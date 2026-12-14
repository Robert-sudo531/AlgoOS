#!/bin/bash
set -euo pipefail
umask 077
cd /root/algoos80

opts=(-F /dev/null -o BatchMode=yes -o ConnectTimeout=5 -o StrictHostKeyChecking=yes -o UserKnownHostsFile=/root/algoos80/private/known -i /root/algoos80/private/guest)
vm() { local ip=$1; shift; ssh "${opts[@]}" "root@10.77.0.$ip" "$@"; }

reset_d1_cold() {
  local contest=$1
  local daemons=$2
  echo "=== RESET D1 COLD (contest=$contest, daemons=$daemons) ==="
  # 1. Stop all 48 judgehosts & wipe their judging state/caches in parallel
  vm 61 'bash -s' <<'GUEST'
set -euo pipefail
docker ps -q | xargs -r -P 16 docker stop >/dev/null
for i in $(seq 0 47); do
  printf -v vol 'dj-d1-%02d_judgehost-state' "$i"
  mp=$(docker volume inspect -f '{{.Mountpoint}}' "$vol")
  find "$mp" -mindepth 1 -delete &
  if [ $(( (i + 1) % 16 )) -eq 0 ]; then wait; fi
done
wait
df -i /var/lib/docker
GUEST
  # 2. Reset MariaDB + domserver volumes cleanly
  vm 21 'bash -s' <<'GUEST'
set -euo pipefail
cd /etc/domjudge
if docker compose version >/dev/null 2>&1; then compose=(docker compose); else compose=(docker-compose); fi
"${compose[@]}" --env-file node.env -f compose.yml down -v >/dev/null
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
p = pathlib.Path("/root/algoos80/private/d1-w300-access.json")
p.write_text(json.dumps({"admin_user": "admin", "admin_password": sys.argv[1], "judgehost_user": sys.argv[2], "judgehost_password": sys.argv[3]}, indent=2) + "\n")
p.chmod(0o600)
PY
  scp "${opts[@]}" private/d1-w300-access.json root@10.77.0.30:/root/d1-access.json
  vm 30 "bash -s" -- "$contest" <<'GUEST'
set -euo pipefail
contest=$1
chmod 0600 /root/d1-access.json
cd /opt/algoos
export PYTHONPATH=/opt/algoos
rm -f /root/d1-w300-setup.json
.venv/bin/python -m domjudge.adapters.configure \
  --api http://10.77.0.21:12345 \
  --contest "$contest" \
  --packages /opt/formal-inputs/domjudge-problems \
  --languages /opt/formal-inputs/domjudge-languages \
  --credentials-file /root/d1-access.json \
  --output /root/d1-w300-setup.json
python3 - <<'PY'
import json, pathlib
a = json.loads(pathlib.Path("/root/d1-access.json").read_text())
p = pathlib.Path("/root/d1-load.env")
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
  # 3. Update judgehost password in node.env and start 0..(daemons-1)
  vm 61 "bash -s" -- "$jh_user" "$jh_pass" "$daemons" <<'GUEST'
set -euo pipefail
jh_user=$1; jh_pass=$2; daemons=$3
if docker compose version >/dev/null 2>&1; then compose=(docker compose); else compose=(docker-compose); fi
for i in $(seq 0 $((daemons - 1))); do
  printf -v tag 'dj-d1-%02d' "$i"
  uid=$((62860 + i))
  cat > "/etc/domjudge/$tag/node.env" <<ENV
DJ_CONTROL_IP=10.77.0.21
DJ_JUDGEHOST_NAME=a80-d1-judge01
DJ_CPU=$i
RUN_USER_UID_GID=$uid
JUDGEDAEMON_USERNAME=$jh_user
JUDGEDAEMON_PASSWORD=$jh_pass
ENV
  chmod 0600 "/etc/domjudge/$tag/node.env"
done
(cd /etc/domjudge/dj-d1-00 && "${compose[@]}" --env-file node.env -f compose.yml up -d --force-recreate --pull never >/dev/null)
sleep 3
for i in $(seq 1 $((daemons - 1))); do
  printf -v tag 'dj-d1-%02d' "$i"
  (cd "/etc/domjudge/$tag" && "${compose[@]}" --env-file node.env -f compose.yml up -d --force-recreate --pull never >/dev/null) &
  if [ $(( i % 8 )) -eq 0 ]; then wait; fi
done
wait
test "$(docker ps -q | wc -l)" = "$daemons"
GUEST
  # Wait for expected judgehosts to register
  vm 30 "bash -s" -- "$daemons" <<'GUEST'
set -euo pipefail
daemons=$1
cd /opt/algoos
for attempt in $(seq 1 30); do
  if .venv/bin/python - "$daemons" <<'PY'; then break; fi
import json, pathlib, sys, httpx
n = int(sys.argv[1])
a = json.loads(pathlib.Path("/root/d1-access.json").read_text())
jhs = httpx.get("http://10.77.0.21:12345/api/v4/judgehosts", auth=(a["admin_user"], a["admin_password"]), trust_env=False, timeout=10).json()
exp = {f"a80-d1-judge01-{i}" for i in range(n)}
act = {j["hostname"] for j in jhs if j.get("enabled") and not j.get("hidden") and j.get("polltime")}
assert exp <= act, f"waiting: {len(exp & act)}/{n}"
print(f"D1_READY_{n}_DAEMONS")
PY
  if [ "$attempt" = 30 ]; then exit 1; fi
  sleep 2
done
GUEST
}

run_d1_round() {
  local round=$1
  local mode=${2:-server80}  # server80 | burst300
  local sub=${3:-}
  local rdir="/root/algoos80/results/${round}${sub:+-$sub}"
  local load_base="/srv/algoos-results${sub:+/$sub}"
  mkdir -p "$rdir/before" "$rdir/after" "$rdir/load"
  virsh domstats > "$rdir/before/virsh-domstats.txt"
  cat /proc/net/dev > "$rdir/before/host-net-dev.txt"
  tc -s qdisc show dev v80svc > "$rdir/before/qdisc-v80svc.txt"
  tc -s qdisc show dev v80exec > "$rdir/before/qdisc-v80exec.txt"

  local rc=0
  vm 30 "bash -s" -- "$round" "$mode" "$load_base" <<'GUEST' || rc=$?
set -euo pipefail
round=$1; mode=$2; load_base=$3
mkdir -p "$load_base"
cd /opt/algoos
set -a
source /root/d1-load.env
set +a
export PYTHONPATH=/opt/algoos
if [ "$mode" = "server80" ]; then
  .venv/bin/python -m experiments.runner.server80 run /opt/formal-inputs "$round" "$load_base"
elif [ "$mode" = "w300" ]; then
  .venv/bin/python -m experiments.runner.replay_paired domjudge 5141 300 "$load_base/$round" \
    --api "$DOMJUDGE_API" --contest "$DJ_CONTEST" --concurrency 8 --speed 1 \
    --archive /opt/algoos/assets/contests/codeforces991/sources.zip
elif [ "$mode" = "burst300" ]; then
  .venv/bin/python -m experiments.runner.replay_paired domjudge 5141 300 "$load_base/$round" \
    --api "$DOMJUDGE_API" --contest "$DJ_CONTEST" --concurrency 8 --speed 1000 \
    --archive /opt/algoos/assets/contests/codeforces991/sources.zip
else
  echo "unknown mode $mode" >&2; exit 2
fi
GUEST

  virsh domstats > "$rdir/after/virsh-domstats.txt"
  cat /proc/net/dev > "$rdir/after/host-net-dev.txt"
  tc -s qdisc show dev v80svc > "$rdir/after/qdisc-v80svc.txt"
  tc -s qdisc show dev v80exec > "$rdir/after/qdisc-v80exec.txt"
  vm 21 'docker exec dj-baseline-domserver-1 grep -iE "CRITICAL|Exception|1467|Deadlock" /opt/domjudge/domserver/webapp/var/log/prod.log 2>/dev/null | tail -n 30' > "$rdir/after/domserver-errors.log" || true
  scp "${opts[@]}" -r "root@10.77.0.30:$load_base/$round" "$rdir/load/" || true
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
    echo "=== DONE $round ==="
    cat "$rdir/load/$round/summary.json"
  fi
  (cd "$rdir" && find . -type f ! -name SHA256SUMS -print0 | sort -z | xargs -0 sha256sum > SHA256SUMS)
}

# 1. Cold + Warm cache pair on D1 (48 daemons, speed=1, fresh retry dir)
reset_d1_cold cf991-d1-cache2 48
run_d1_round cache-01-D1 server80 retry01
if [ -s /root/algoos80/results/cache-01-D1-retry01/load/cache-01-D1/summary.json ]; then
  run_d1_round cache-01-D1-repeat server80 retry01
else
  # Repeat via replay_paired even if cold hit 1 HTTP 500, preserving warm cache measurement
  run_d1_round cache-01-D1-repeat w300 retry01 || true
fi

# 2. Saturated burst throughput probe on D1 (48 daemons, W300 cold burst speed=1000)
reset_d1_cold cf991-d1-burst 48
run_d1_round burst300-01-D1 burst300

# 3. Half capacity on D1 (24 daemons, cold, speed=1)
reset_d1_cold cf991-d1-half 24
run_d1_round capacity-01-D1-half server80

echo "=== TEARDOWN D1 VMs TO FREE MEMORY & DISK FOR A8 ==="
for dom in a80-d1-judge01 a80-domserver; do
  virsh shutdown "$dom" || true
done
for dom in a80-d1-judge01 a80-domserver; do
  for i in $(seq 1 30); do
    [ "$(virsh domstate "$dom")" = "shut off" ] && break
    sleep 2
  done
  [ "$(virsh domstate "$dom")" = "shut off" ] || virsh destroy "$dom"
  virsh undefine "$dom" --nvram
  rm -f "/var/lib/libvirt/images/algoos80/${dom}.qcow2" \
        "/var/lib/libvirt/images/algoos80/${dom}-data.qcow2" \
        "/var/lib/libvirt/images/algoos80/${dom}-seed.iso" \
        "/var/lib/libvirt/images/algoos80/${dom}-serial.log"
done
df -h /
echo "D1_W300_SUITE_DONE"
