#!/usr/bin/env bash
set -euo pipefail

wait_tcp() {
  local host=$1 port=$2
  for _ in $(seq 1 120); do
    if (exec 3<>"/dev/tcp/$host/$port") 2>/dev/null; then
      exec 3>&-
      return 0
    fi
    sleep 1
  done
  echo "timeout waiting for $host:$port" >&2
  return 1
}

wait_http() {
  local url=$1
  for _ in $(seq 1 120); do
    if python3 -c "import urllib.request; urllib.request.urlopen('$url', timeout=2)" 2>/dev/null; then
      return 0
    fi
    sleep 1
  done
  echo "timeout waiting for $url" >&2
  return 1
}

wait_infra() {
  wait_tcp postgres 5432
  wait_tcp redis 6379
  wait_tcp nats 4222
  wait_http http://minio:9000/minio/health/live
}

run_node() {
  local role=$1 node=$2
  local run=/run/algoos
  local work="/var/lib/algoos/$role/$node"
  local cache="/var/cache/algoos/$node"
  mkdir -p "$run" "$work" "$cache" /tmp/algoos-cache

  local config="$run/node.json"
  python3 - "$config" "$node" "$role" "$run/$node.sock" "$work" "$cache" \
    "${ALGOOS_MAX_PARALLEL:-2}" <<'PY'
import json
import sys

path, node, role, socket, work, cache, parallel = sys.argv[1:]
with open(path, "w", encoding="utf-8") as handle:
    json.dump(
        {
            "node_id": node,
            "role": role,
            "native_socket": socket,
            "work_root": work,
            "cache_root": cache,
            "cache_max_bytes": 2 << 30,
            "max_parallel": int(parallel),
        },
        handle,
        indent=2,
    )
    handle.write("\n")
PY

  local -a sandbox=()
  if [[ ${ALGOOS_SANDBOX_MODE:-full} == portable && $role != compile ]]; then
    sandbox=(--no-cgroup --no-namespaces --no-seccomp --writable-root)
  fi

  local worker
  local parallel=${ALGOOS_MAX_PARALLEL:-2}
  case "$role" in
    compile)
      /opt/algoos/build/cpp/algoos-compile --socket "$run/$node.sock" \
        --work-root "$work" --workers "$parallel" &
      worker=$!
      ;;
    eval)
      /opt/algoos/build/cpp/algoos-eval --socket "$run/$node.sock" --node-id "$node" \
        --work-root "$work" --workers "$parallel" \
        --cgroup-root /sys/fs/cgroup "${sandbox[@]}" &
      worker=$!
      ;;
    special)
      /opt/algoos/build/cpp/algoos-special --socket "$run/$node.sock" \
        --work-root "$work" --workers "$parallel" "${sandbox[@]}" &
      worker=$!
      ;;
    *)
      echo "unknown node role: $role" >&2
      exit 2
      ;;
  esac

  for _ in $(seq 1 150); do
    [[ -S "$run/$node.sock" ]] && break
    sleep 0.2
  done
  if [[ ! -S "$run/$node.sock" ]]; then
    echo "native worker did not create $run/$node.sock" >&2
    kill "$worker" 2>/dev/null || true
    exit 1
  fi

  /opt/algoos/.venv/bin/algoos "$role-agent" --config "$config" &
  local agent=$!
  echo "$agent" >"$run/agent.pid"

  trap 'kill -TERM "$worker" "$agent" 2>/dev/null || true' TERM INT
  local status=0
  wait -n "$worker" "$agent" || status=$?
  kill -TERM "$worker" "$agent" 2>/dev/null || true
  wait "$worker" "$agent" 2>/dev/null || true
  exit "$status"
}

case "${1:-api}" in
  api)
    wait_infra
    exec /opt/algoos/.venv/bin/algoos api \
      --host "${ALGOOS_API_HOST:-0.0.0.0}" --port "${ALGOOS_API_PORT:-8080}"
    ;;
  control)
    wait_infra
    exec /opt/algoos/.venv/bin/algoos control
    ;;
  node)
    shift
    run_node "${1:?role}" "${2:?node-id}"
    ;;
  *)
    exec "$@"
    ;;
esac
