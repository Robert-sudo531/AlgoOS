#!/bin/bash
set -euo pipefail
umask 077
cd /root/algoos80
opts=(-F /dev/null -o BatchMode=yes -o ConnectTimeout=5 -o StrictHostKeyChecking=yes -o UserKnownHostsFile=private/known -i private/guest)
for number in 10 20 30 51; do
 ssh "${opts[@]}" root@10.77.0.$number 'ip -j route; df -hT; free -m; date --utc --iso-8601=ns' > "preflight/guest-$number.txt"
done
for name in control data load exec; do
 virsh dumpxml "a80-$name" >"a1/$name/ready-domain.xml"
 virsh vcpupin "a80-$name" >"a1/$name/vcpupin.txt"
done
cat /proc/meminfo >preflight/mem-at-start
cat /proc/pressure/memory >preflight/memory-pressure
tc -s qdisc show dev v80svc >preflight/v80svc.txt
tc -s qdisc show dev v80exec >preflight/v80exec.txt
scp "${opts[@]}" check-a1.py root@10.77.0.30:/root/check-a1.py
ssh "${opts[@]}" root@10.77.0.30 'bash -s' <<'GUEST'
set -euo pipefail
cd /opt/algoos
mountpoint -q /srv/algoos-results
test ! -e /srv/algoos-results/main-01-A1
! systemctl is-active --quiet algoos-main-01-A1
set -a
source /root/app.env
set +a
export PYTHONPATH=/opt/algoos
for attempt in $(seq 1 20); do
 if .venv/bin/python /root/check-a1.py >/srv/algoos-results/a1-preflight.json 2>/srv/algoos-results/a1-preflight-error.log; then
  break
 fi
 if test "$attempt" = 20; then cat /srv/algoos-results/a1-preflight-error.log; exit 1; fi
 sleep 2
done
(cd /opt/formal-inputs && sha256sum -c --quiet SHA256SUMS)
cat >/root/run-main-01-A1.sh <<'RUN'
#!/bin/bash
set -euo pipefail
umask 077
cd /opt/algoos
set -a
source /root/app.env
set +a
export PYTHONPATH=/opt/algoos
.venv/bin/python -m experiments.runner.server80 run /opt/formal-inputs main-01-A1 /srv/algoos-results
RUN
chmod 0700 /root/run-main-01-A1.sh
systemd-run --unit=algoos-main-01-A1 -p WorkingDirectory=/opt/algoos   -p StandardOutput=append:/srv/algoos-results/main-01-A1.log   -p StandardError=append:/srv/algoos-results/main-01-A1.log   /root/run-main-01-A1.sh
GUEST
