#!/bin/bash
set -euo pipefail
source /root/algoos80/algoos-suite-lib.sh

echo "=== PART 1: 4-VM SATURATED SCALING CURVE (X8 -> X16 -> X32 -> X56) + A4 ON W300 BURST (speed=1000) ==="
for spec in "2:scale-X8:scale-burst300-01-X8" "4:scale-X16:scale-burst300-01-X16" "8:scale-X32:scale-burst300-01-X32" "14:scale-X56:scale-burst300-01-X56"; do
  IFS=: read -r vcpu prof round <<< "$spec"
  echo "--- Building 4-VM topology vcpu=$vcpu ($prof) ---"
  python3 /root/algoos80/define-topo.py scale4 --scale-vcpu "$vcpu"
  S4_DOMS=(a80-s4-control a80-s4-data a80-s4-exec01 a80-s4-exec02 a80-s4-exec03 a80-s4-exec04)
  for d in "${S4_DOMS[@]}"; do virsh start "$d"; done
  wait_and_scan_vms 10 20 51 52 53 54
  sync_clocks 10 20 30 51 52 53 54
  gen_algoos_env "s4v${vcpu}"
  bootstrap_algoos_data_and_control "s4v${vcpu}"
  apply_role_profile "s4v${vcpu}" "$prof" 4
  run_algoos_round "s4v${vcpu}" "$round" 4 burst300
  if [ "$vcpu" = "14" ]; then
    # Also capture A4 (C12, E12, E12, E6+S6 = 48 slots) on the exact same 4x 14/32 VMs!
    apply_role_profile "s4v14" a4-fixed 4
    run_algoos_round "s4v14" burst300-01-A4 4 burst300
  fi
  teardown_vms "${S4_DOMS[@]}"
done

echo "=== PART 2: MIXED-SPEC H8 (2x14/16 + 2x8/16 + 4x3/16) FIXED vs ANNEAL (W1000 + BURST300) ==="
python3 /root/algoos80/define-topo.py h8
H8_DOMS=(a80-h8-control a80-h8-data a80-h8-exec01 a80-h8-exec02 a80-h8-exec03 a80-h8-exec04 a80-h8-exec05 a80-h8-exec06 a80-h8-exec07 a80-h8-exec08)
for d in "${H8_DOMS[@]}"; do virsh start "$d"; done
wait_and_scan_vms 10 20 51 52 53 54 55 56 57 58
sync_clocks 10 20 30 51 52 53 54 55 56 57 58
gen_algoos_env h8
bootstrap_algoos_data_and_control h8

# 1. Fixed H8 baseline (official W1000 + burst300)
apply_role_profile h8 h8-fixed 8
run_algoos_round h8 place-01-H8 8 server80
apply_role_profile h8 h8-fixed 8
run_algoos_round h8 burst300-01-H8-fixed 8 burst300

# 2. Offline Anneal on H8 (official frozen Sec 5 model: W1000 + burst300)
apply_role_profile h8 h8-anneal 8
run_algoos_round h8 h8w1000-01-H8-anneal 8 w1000
apply_role_profile h8 h8-anneal 8
run_algoos_round h8 burst300-01-H8-anneal 8 burst300

# 3. Bonus Diagnostic: Empirical-calibrated cost model anneal (eval=35ms, special=50ms) on burst300
apply_role_profile h8 h8-anneal-cal 8
run_algoos_round h8 burst300-01-H8-anneal-cal 8 burst300

teardown_vms "${H8_DOMS[@]}"
echo "SCALE_AND_H8_SUITE_DONE"
