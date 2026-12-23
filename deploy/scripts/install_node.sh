#!/usr/bin/env bash
# Run inside the target Debian VM after the offline release has been installed.
set -euo pipefail
ROOT=${ALGOOS_ROOT:-/opt/algoos}
if [[ ${1:-} == --runtime-package ]]; then
  package=${2:?supply a prepared runtime package}
  shift 2
  exec "$ROOT/.venv/bin/python" "$ROOT/deploy/scripts/install_role_runtime.py" --package "$package" "$@"
fi
install_only=false
if [[ ${1:-} == --install-only ]]; then install_only=true; shift; fi
HOST=$(hostname -s)
name=${HOST#algoos-}
NODE_KIND=${1:-${name%%-*}}
case "$NODE_KIND" in control|compile|eval|special) ;; *) echo "unknown role: $NODE_KIND" >&2; exit 2;; esac
id algoos >/dev/null 2>&1 || { echo "create the algoos service account first" >&2; exit 1; }
install -d -o algoos -g algoos /var/lib/algoos /var/cache/algoos /etc/algoos/nodes
if [[ "$NODE_KIND" == control ]]; then
  install -d -o root -g algoos -m 0710 /var/lib/algoos/auto-deployment
  install -m 0644 "$ROOT"/nodes/control/systemd/*.service /etc/systemd/system/
else
  install -m 0644 "$ROOT"/nodes/workers/"$NODE_KIND"/systemd/*.service /etc/systemd/system/
fi
systemctl daemon-reload
$install_only && exit 0

if [[ "$NODE_KIND" == control ]]; then
  systemctl enable --now algoos-api.service algoos-control.service
  exit 0
fi
NODE=$name
[[ "$NODE" == "$NODE_KIND" ]] && NODE="$NODE_KIND-01"
CONFIG=/etc/algoos/nodes/$NODE.json
if [[ ! -e "$CONFIG" ]]; then
  "$ROOT/.venv/bin/python" - "$CONFIG" "$NODE" "$NODE_KIND" <<'PY'
import json
import os
import sys
path, node, role = sys.argv[1:]
with open(path, "x", opener=lambda p, flags: os.open(p, flags, 0o640)) as stream:
    json.dump({"node_id": node, "role": role, "native_socket": f"/run/algoos/{node}.sock",
               "work_root": f"/var/lib/algoos/{role}/{node}", "cache_root": f"/var/cache/algoos/{node}",
               "cache_max_bytes": 4294967296, "max_parallel": 2}, stream)
PY
fi
# Validate cloned identity and derive both native concurrency and Agent slots.
slots=$("$ROOT/.venv/bin/python" - "$CONFIG" "$NODE" "$NODE_KIND" <<'PY'
import sys
from algoos_config import load_node_config
config = load_node_config(sys.argv[1])
if config.node_id != sys.argv[2] or config.role != sys.argv[3]:
    raise SystemExit("node configuration conflicts with hostname/role")
print(config.max_parallel)
PY
)
install -d -o algoos -g algoos "/var/lib/algoos/$NODE_KIND/$NODE" "/var/cache/algoos/$NODE"
chown root:algoos "$CONFIG"
printf 'ALGOOS_WORKERS=%s\n' "$slots" >/etc/algoos/node-slots.env
systemctl enable --now "algoos-$NODE_KIND-worker@$NODE.service"
systemctl enable --now "algoos-$NODE_KIND-agent@$NODE.service"
