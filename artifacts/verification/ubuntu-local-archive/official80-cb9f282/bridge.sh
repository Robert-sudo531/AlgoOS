#!/bin/bash
set -euo pipefail
cd /root/algoos80
for br in svc exec; do
 ip link add br80-$br type bridge
 ip link set br80-$br up
done
ip link add v80svc type veth peer name v80exec
for side in svc exec; do
 ip link set v80$side master br80-$side
 ip link set v80$side up
 tc qdisc add dev v80$side root tbf rate 1000mbit burst 512kb latency 50ms
done
ip addr add 10.77.0.1/16 dev br80-svc
nft -f - <<'NFT'
table inet algoos80 {
 chain isolate {
  type filter hook forward priority -20; policy accept;
  iifname { "br80-svc", "br80-exec" } oifname != { "br80-svc", "br80-exec" } drop
  oifname { "br80-svc", "br80-exec" } iifname != { "br80-svc", "br80-exec" } drop
 }
}
NFT
ip -br link >preflight/bridges.txt
nft list table inet algoos80 >preflight/forward.txt
tc -s qdisc show >preflight/qdisc.txt
