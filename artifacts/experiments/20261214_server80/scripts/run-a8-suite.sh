#!/bin/bash
set -euo pipefail
source /root/algoos80/algoos-suite-lib.sh

echo "=== DEFINE & BOOT A8 (control + data + 8x 7/16 exec) ==="
python3 /root/algoos80/define-topo.py a8
A8_DOMS=(a80-a8-control a80-a8-data a80-a8-exec01 a80-a8-exec02 a80-a8-exec03 a80-a8-exec04 a80-a8-exec05 a80-a8-exec06 a80-a8-exec07 a80-a8-exec08)
for d in "${A8_DOMS[@]}"; do virsh start "$d"; done
wait_and_scan_vms 10 20 51 52 53 54 55 56 57 58
sync_clocks 10 20 30 51 52 53 54 55 56 57 58

gen_algoos_env a8
bootstrap_algoos_data_and_control a8

# 1. A8 Baseline (W1000, 100% CPU, 1 Gbit/s) + Saturated Burst Probe (W300 speed=1000)
apply_role_profile a8 a8-fixed 8
run_algoos_round a8 factor-01-A8 8 server80
apply_role_profile a8 a8-fixed 8
run_algoos_round a8 burst300-01-A8 8 burst300

# 2. A8-slow Fixed (VMs 1, 3, 5, 8 @ 50% CPU quota) — both W1000 real-time and W300 burst
for idx in 01 03 05 08; do
  virsh schedinfo "a80-a8-exec${idx}" --set vcpu_period=100000 --set vcpu_quota=50000 --live
done
apply_role_profile a8 a8-fixed 8
run_algoos_round a8 factor-01-A8-slow 8 server80
apply_role_profile a8 a8-fixed 8
run_algoos_round a8 burst300-01-A8-slow 8 burst300

# 3. A8-slow Anneal (Real offline planner + real deployment on slow VMs 1, 3, 5, 8)
apply_role_profile a8 a8-slow-anneal 8
run_algoos_round a8 factor-01-A8-slow-anneal 8 server80
apply_role_profile a8 a8-slow-anneal 8
run_algoos_round a8 burst300-01-A8-slow-anneal 8 burst300

# Restore 100% CPU quota on VMs 1, 3, 5, 8
for idx in 01 03 05 08; do
  virsh schedinfo "a80-a8-exec${idx}" --set vcpu_period=100000 --set vcpu_quota=-1 --live
done

# 4. A8-bw (100 Mbit/s bidirectional shaping on v80svc <-> v80exec)
tc qdisc replace dev v80svc root tbf rate 100mbit burst 128kb latency 50ms
tc qdisc replace dev v80exec root tbf rate 100mbit burst 128kb latency 50ms
apply_role_profile a8 a8-fixed 8
run_algoos_round a8 factor-01-A8-bw 8 server80
tc qdisc replace dev v80svc root tbf rate 1000mbit burst 512kb latency 50ms
tc qdisc replace dev v80exec root tbf rate 1000mbit burst 512kb latency 50ms

# 5. Pipeline Ablation: F17 no-prefetch (W1000)
apply_role_profile a8 a8-fixed 8 "ALGOOS_EVAL_PREFETCH=0"
run_algoos_round a8 pipeline-01-A8-no-prefetch 8 server80

# 6. Pipeline Ablation: F18 sync results (W1000)
apply_role_profile a8 a8-fixed 8 "ALGOOS_EVAL_ASYNC_RESULTS=0"
run_algoos_round a8 pipeline-01-A8-sync 8 server80

# 7. Cold + Warm Cache Pair on A8 (W300 x 2 — NO cold reset between cold & repeat!)
apply_role_profile a8 a8-fixed 8
run_algoos_round a8 cache-01-A8 8 server80
run_algoos_round a8 cache-01-A8-repeat 8 server80

# 8. Half Capacity on A8 (W300, C6/E15/S3)
apply_role_profile a8 a8-half 8
run_algoos_round a8 capacity-01-A8-half 8 server80

echo "=== TEARDOWN A8 VMs ==="
teardown_vms "${A8_DOMS[@]}"
echo "A8_SUITE_DONE"
