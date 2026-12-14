#!/usr/bin/env python3
"""Lightweight host-side (+ optional br80-svc data-VM) telemetry sampler for server80 runs."""
import argparse
import json
import os
import signal
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

STOP = False


def handle_sig(signum, frame):
    global STOP
    STOP = True


def run(cmd, timeout=10):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return p.stdout if p.returncode == 0 else f"ERR({p.returncode}): {p.stderr.strip()}"
    except Exception as exc:
        return f"EXC: {exc}"


def read_text(path):
    try:
        return Path(path).read_text()
    except Exception as exc:
        return f"EXC: {exc}"


def parse_net_dev():
    out = {}
    for line in read_text("/proc/net/dev").splitlines()[2:]:
        if ":" not in line:
            continue
        iface, rest = line.split(":", 1)
        iface = iface.strip()
        if iface.startswith(("v80", "br80", "vnet")):
            cols = rest.split()
            if len(cols) >= 16:
                out[iface] = {
                    "rx_bytes": int(cols[0]),
                    "rx_pkts": int(cols[1]),
                    "rx_drop": int(cols[3]),
                    "tx_bytes": int(cols[8]),
                    "tx_pkts": int(cols[9]),
                    "tx_drop": int(cols[11]),
                }
    return out


def parse_meminfo():
    keys = {"MemTotal", "MemFree", "MemAvailable", "Buffers", "Cached", "SwapTotal", "SwapFree", "Dirty", "Writeback"}
    out = {}
    for line in read_text("/proc/meminfo").splitlines():
        k = line.split(":", 1)[0]
        if k in keys:
            out[k] = int(line.split()[1]) * 1024
    return out


def sample_data_vm(data_ip, ssh_opts):
    sql = (
        "SELECT "
        "(SELECT count(*) FROM submissions) AS sub_total,"
        "(SELECT count(*) FROM submissions WHERE status IN ('FINAL','CE','CANCELLED')) AS sub_final,"
        "(SELECT count(*) FROM submissions WHERE status='QUEUED') AS sub_queued,"
        "(SELECT count(*) FROM submissions WHERE status='COMPILING') AS sub_compiling,"
        "(SELECT count(*) FROM submissions WHERE status='EVALUATING') AS sub_evaluating,"
        "(SELECT count(*) FROM submission_cases WHERE state='READY') AS cases_ready,"
        "(SELECT count(*) FROM submission_cases WHERE state='DISPATCHED') AS cases_dispatched,"
        "(SELECT count(*) FROM submission_cases WHERE state='DONE') AS cases_done,"
        "(SELECT count(*) FROM outbox WHERE published_at IS NULL) AS outbox_pending,"
        "(SELECT COALESCE(EXTRACT(EPOCH FROM (now() - min(created_at))), 0) FROM outbox WHERE published_at IS NULL) AS outbox_oldest_s,"
        "(SELECT count(*) FROM pg_stat_activity WHERE wait_event_type='Lock') AS pg_lock_waits,"
        "(SELECT count(*) FROM pg_stat_activity WHERE state='active') AS pg_active;"
    )
    remote = (
        "docker exec algoos-data-postgres-1 psql -U algoos -d algoos -At -F ',' -c "
        + json.dumps(sql)
        + " && echo '---NATS---' && "
        + "curl -sf http://127.0.0.1:8222/jsz?streams=true&consumers=true 2>/dev/null || "
        + "docker exec algoos-data-nats-1 wget -qO- 'http://127.0.0.1:8222/jsz?streams=true&consumers=true' 2>/dev/null || echo '{}'; "
        + "echo ''; echo '---DF---'; df -B1 /var/lib/docker | tail -n 1"
    )
    return run(["ssh", *ssh_opts, f"root@{data_ip}", remote], timeout=15)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--output", required=True)
    ap.add_argument("--interval", type=int, default=30)
    ap.add_argument("--data-ip", default="")
    ap.add_argument("--ssh-key", default="/root/algoos80/private/guest")
    ap.add_argument("--known-hosts", default="/root/algoos80/private/known")
    args = ap.parse_args()

    signal.signal(signal.SIGTERM, handle_sig)
    signal.signal(signal.SIGINT, handle_sig)

    ssh_opts = [
        "-F", "/dev/null", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5",
        "-o", "StrictHostKeyChecking=yes", "-o", f"UserKnownHostsFile={args.known_hosts}",
        "-i", args.ssh_key,
    ]
    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tick = 0
    with out_path.open("a", encoding="utf-8") as fh:
        while not STOP:
            t0 = time.monotonic()
            row = {
                "ts_utc": datetime.now(timezone.utc).isoformat(),
                "mono": t0,
                "meminfo": parse_meminfo(),
                "psi_cpu": read_text("/proc/pressure/cpu").strip(),
                "psi_mem": read_text("/proc/pressure/memory").strip(),
                "psi_io": read_text("/proc/pressure/io").strip(),
                "net_dev": parse_net_dev(),
                "qdisc_svc": run(["tc", "-s", "qdisc", "show", "dev", "v80svc"]).strip(),
                "qdisc_exec": run(["tc", "-s", "qdisc", "show", "dev", "v80exec"]).strip(),
                "domstats": run(["virsh", "domstats", "--cpu-total", "--balloon", "--block", "--interface", "--vcpu"]).strip(),
                "df_root": run(["df", "-B1", "/"]).strip(),
            }
            if args.data_ip and tick % 2 == 0:
                row["data_probe"] = sample_data_vm(args.data_ip, ssh_opts)
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
            fh.flush()
            tick += 1
            sleep_for = max(1.0, args.interval - (time.monotonic() - t0))
            end = time.monotonic() + sleep_for
            while not STOP and time.monotonic() < end:
                time.sleep(0.5)


if __name__ == "__main__":
    main()
