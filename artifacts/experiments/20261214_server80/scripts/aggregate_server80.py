#!/usr/bin/env python3
"""Aggregate all 37 rounds in /root/algoos80/results into structured summaries & clean tarballs."""
from __future__ import annotations

import csv
import gzip
import hashlib
import json
import os
import pathlib
import re
import tarfile
from typing import Any

ROOT = pathlib.Path("/root/algoos80")
RESULTS = ROOT / "results"
OUT = pathlib.Path("/tmp/server80_export")


def parse_virsh_domstats(path: pathlib.Path) -> dict[str, dict[str, int]]:
    if not path.is_file():
        return {}
    doms: dict[str, dict[str, int]] = {}
    cur = None
    for line in path.read_text(errors="replace").splitlines():
        m = re.match(r"^Domain:\s*'([^']+)'", line.strip())
        if m:
            cur = m.group(1)
            doms[cur] = {}
            continue
        if cur and "=" in line:
            k, v = line.strip().split("=", 1)
            try:
                doms[cur][k] = int(v)
            except ValueError:
                pass
    return doms


def domstats_delta(before_path: pathlib.Path, after_path: pathlib.Path) -> dict[str, Any]:
    b = parse_virsh_domstats(before_path)
    a = parse_virsh_domstats(after_path)
    if not b or not a:
        return {}
    per_vm = {}
    totals = {
        "cpu_time_s": 0.0,
        "exec_wr_bytes": 0,
        "exec_rd_bytes": 0,
        "exec_flushes": 0,
        "data_wr_bytes": 0,
        "data_rd_bytes": 0,
        "data_flushes": 0,
        "exec_cpu_s": 0.0,
        "data_cpu_s": 0.0,
        "ctrl_cpu_s": 0.0,
        "net_rx_bytes": 0,
        "net_tx_bytes": 0,
    }
    for dom, av in a.items():
        if dom not in b or dom in {"a80-load", "a80-initial"}:
            continue
        bv = b[dom]
        cpu_s = max(0, av.get("cpu.time", 0) - bv.get("cpu.time", 0)) / 1e9
        rd = wr = fl = 0
        for idx in range(av.get("block.count", 0)):
            rd += max(0, av.get(f"block.{idx}.rd.bytes", 0) - bv.get(f"block.{idx}.rd.bytes", 0))
            wr += max(0, av.get(f"block.{idx}.wr.bytes", 0) - bv.get(f"block.{idx}.wr.bytes", 0))
            fl += max(0, av.get(f"block.{idx}.fl.reqs", 0) - bv.get(f"block.{idx}.fl.reqs", 0))
        rx = tx = 0
        for idx in range(av.get("net.count", 0)):
            rx += max(0, av.get(f"net.{idx}.rx.bytes", 0) - bv.get(f"net.{idx}.rx.bytes", 0))
            tx += max(0, av.get(f"net.{idx}.tx.bytes", 0) - bv.get(f"net.{idx}.tx.bytes", 0))
        per_vm[dom] = {
            "cpu_s": round(cpu_s, 2),
            "wr_mib": round(wr / 1048576, 2),
            "rd_mib": round(rd / 1048576, 2),
            "flushes": fl,
            "rx_mib": round(rx / 1048576, 2),
            "tx_mib": round(tx / 1048576, 2),
        }
        totals["cpu_time_s"] += cpu_s
        totals["net_rx_bytes"] += rx
        totals["net_tx_bytes"] += tx
        if "exec" in dom or "judge" in dom:
            totals["exec_cpu_s"] += cpu_s
            totals["exec_wr_bytes"] += wr
            totals["exec_rd_bytes"] += rd
            totals["exec_flushes"] += fl
        elif "data" in dom or "domserver" in dom:
            totals["data_cpu_s"] += cpu_s
            totals["data_wr_bytes"] += wr
            totals["data_rd_bytes"] += rd
            totals["data_flushes"] += fl
        elif "control" in dom:
            totals["ctrl_cpu_s"] += cpu_s
    return {
        "vm_count": len(per_vm),
        "total_vm_cpu_s": round(totals["cpu_time_s"], 2),
        "exec_cpu_s": round(totals["exec_cpu_s"], 2),
        "data_or_domserver_cpu_s": round(totals["data_cpu_s"], 2),
        "control_cpu_s": round(totals["ctrl_cpu_s"], 2),
        "exec_wr_mib": round(totals["exec_wr_bytes"] / 1048576, 2),
        "exec_rd_mib": round(totals["exec_rd_bytes"] / 1048576, 2),
        "exec_flushes": totals["exec_flushes"],
        "data_or_domserver_wr_mib": round(totals["data_wr_bytes"] / 1048576, 2),
        "data_or_domserver_rd_mib": round(totals["data_rd_bytes"] / 1048576, 2),
        "data_or_domserver_flushes": totals["data_flushes"],
        "per_vm": per_vm,
    }


def summarize_telemetry(path: pathlib.Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    samples = []
    with path.open(errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                samples.append(json.loads(line))
            except Exception:
                pass
    if len(samples) < 2:
        return {"sample_count": len(samples)}
    # Compute host CPU busy cores between consecutive samples
    host_cores = []
    mem_used_gib = []
    for i, s in enumerate(samples):
        mi = s.get("meminfo", {})
        if "MemTotal" in mi and "MemAvailable" in mi:
            mem_used_gib.append((mi["MemTotal"] - mi["MemAvailable"]) / 1048576)
        if i > 0:
            p0 = samples[i - 1].get("proc_stat_cpu")
            p1 = s.get("proc_stat_cpu")
            if p0 and p1 and len(p0) >= 5 and len(p1) >= 5:
                d = [p1[k] - p0[k] for k in range(min(len(p0), len(p1)))]
                tot = sum(d)
                idle = d[3] + (d[4] if len(d) > 4 else 0)
                if tot > 0:
                    host_cores.append(80.0 * (1.0 - idle / tot))
    out: dict[str, Any] = {
        "sample_count": len(samples),
        "t_start": samples[0].get("ts"),
        "t_end": samples[-1].get("ts"),
    }
    if host_cores:
        out["host_busy_cores_avg"] = round(sum(host_cores) / len(host_cores), 2)
        out["host_busy_cores_peak"] = round(max(host_cores), 2)
    if mem_used_gib:
        out["host_mem_used_gib_avg"] = round(sum(mem_used_gib) / len(mem_used_gib), 2)
        out["host_mem_used_gib_peak"] = round(max(mem_used_gib), 2)
    return out


def parse_db_reconcile(path: pathlib.Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    txt = path.read_text(errors="replace")
    out: dict[str, Any] = {}
    m = re.search(r"\b(\d+)\s*\|\s*(\d+)\s*$", txt, re.M)
    if m and "outbox_total" in txt:
        out["outbox_total"] = int(m.group(1))
        out["outbox_unpublished"] = int(m.group(2))
    m2 = re.search(r"^\s*(\d+)\s*\|\s*([\d.]+)\s*\|\s*([\d.]+)\s*\|\s*([\d.]+)\s*\|\s*([\d.]+)\s*$", txt, re.M)
    if m2:
        out["db_total"] = int(m2.group(1))
        out["db_span_s"] = float(m2.group(2))
        out["db_drain_s"] = float(m2.group(3))
        out["db_turn_p50_s"] = float(m2.group(4))
        out["db_turn_p95_s"] = float(m2.group(5))
    return out


def parse_dj_reconcile(path: pathlib.Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    txt = path.read_text(errors="replace")
    out: dict[str, Any] = {}
    m = re.search(r"active_daemons\s+completed_runs\s*\n(\d+)\s+(\d+)", txt)
    if m:
        out["active_daemons"] = int(m.group(1))
        out["completed_runs"] = int(m.group(2))
    return out


def find_first(rdir: pathlib.Path, name: str) -> pathlib.Path | None:
    hits = sorted(rdir.rglob(name))
    return hits[0] if hits else None


def sha256_file(p: pathlib.Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> None:
    if OUT.exists():
        import shutil
        shutil.rmtree(OUT)
    OUT.mkdir(parents=True)
    rounds_out = OUT / "rounds"
    rounds_out.mkdir()

    master: list[dict[str, Any]] = []
    raw_manifest: list[dict[str, Any]] = []

    for rdir in sorted(p for p in RESULTS.iterdir() if p.is_dir()):
        rname = rdir.name
        summary_p = find_first(rdir, "summary.json")
        partial_p = find_first(rdir, "partial-summary.json")
        build_p = find_first(rdir, "build-summary.json")
        db_rec_p = find_first(rdir, "db-reconcile.txt")
        dj_rec_p = find_first(rdir, "domserver-reconcile.txt")
        tel_p = rdir / "telemetry.jsonl"
        before_dom = find_first(rdir / "before", "virsh-domstats.txt") if (rdir / "before").is_dir() else None
        after_dom = find_first(rdir / "after", "virsh-domstats.txt") if (rdir / "after").is_dir() else None

        summary = json.loads(summary_p.read_bytes()) if summary_p else None
        partial = json.loads(partial_p.read_bytes()) if partial_p else None
        build = json.loads(build_p.read_bytes()) if build_p else None
        tel = summarize_telemetry(tel_p)
        dom = domstats_delta(before_dom, after_dom) if (before_dom and after_dom) else {}
        db_rec = parse_db_reconcile(db_rec_p) if db_rec_p else {}
        dj_rec = parse_dj_reconcile(dj_rec_p) if dj_rec_p else {}

        # Write computed telemetry + domstats summary into structured round export
        rd_export = rounds_out / rname
        rd_export.mkdir(parents=True, exist_ok=True)
        for p in sorted(rdir.rglob("*")):
            if not p.is_file():
                continue
            rel = p.relative_to(rdir)
            if p.name in {"details.jsonl.gz", "events.jsonl", "telemetry.jsonl"}:
                raw_manifest.append({
                    "round": rname,
                    "relpath": str(rel),
                    "bytes": p.stat().st_size,
                    "sha256": sha256_file(p),
                })
                continue
            dst = rd_export / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(p.read_bytes())

        (rd_export / "computed-metrics.json").write_text(
            json.dumps({"telemetry": tel, "domstats_delta": dom, "db_reconcile": db_rec, "dj_reconcile": dj_rec}, indent=2) + "\n"
        )

        # Build flat master row
        src = summary or partial or {}
        cache_hits = src.get("algoos_point_cache_hits") or {}
        ch_t = cache_hits.get("True", 0)
        ch_f = cache_hits.get("False", 0)
        hit_pct = round(100.0 * ch_t / (ch_t + ch_f), 2) if (ch_t + ch_f) > 0 else None

        pts = src.get("actual_points") or dj_rec.get("completed_runs")
        span_s = src.get("first_send_to_last_observed_s") or src.get("first_send_to_last_terminal_s")
        pts_s = src.get("points_s")
        if pts_s is None and pts and span_s and span_s > 0:
            pts_s = round(pts / span_s, 3)

        row: dict[str, Any] = {
            "round": rname,
            "system": "domjudge" if ("-D1" in rname or "-D8" in rname) else "algoos",
            "complete": bool(summary is not None),
            "status": "ok" if summary else (partial.get("status") if partial else f"partial_rc{partial.get('exit_code')}" if partial else "failed"),
            "accepted": src.get("accepted"),
            "terminal": src.get("terminal"),
            "submit_errors": src.get("submit_errors", 0),
            "actual_points": pts,
            "verdicts": src.get("verdicts"),
            "span_s": round(span_s, 3) if span_s is not None else None,
            "drain_s": round(src["drain_s"], 3) if src.get("drain_s") is not None else None,
            "points_s": round(pts_s, 3) if pts_s is not None else None,
            "first_half_points_s": round(src["first_half_points_s"], 3) if src.get("first_half_points_s") is not None else None,
            "second_half_points_s": round(src["second_half_points_s"], 3) if src.get("second_half_points_s") is not None else None,
            "p50_s": round(src.get("turnaround_p50_s") or src.get("completed_phase_p50_s") or 0, 3) if (src.get("turnaround_p50_s") is not None or src.get("completed_phase_p50_s") is not None) else None,
            "p95_s": round(src.get("turnaround_p95_s") or src.get("completed_phase_p95_s") or 0, 3) if (src.get("turnaround_p95_s") is not None or src.get("completed_phase_p95_s") is not None) else None,
            "p99_s": round(src.get("turnaround_p99_s") or src.get("completed_phase_p99_s") or 0, 3) if (src.get("turnaround_p99_s") is not None or src.get("completed_phase_p99_s") is not None) else None,
            "db_turn_p50_s": db_rec.get("db_turn_p50_s"),
            "db_turn_p95_s": db_rec.get("db_turn_p95_s"),
            "outbox_unpublished": db_rec.get("outbox_unpublished"),
            "cache_hit_pct": hit_pct,
            "points_by_eval_node": src.get("points_by_eval_node"),
            "active_daemons": dj_rec.get("active_daemons"),
            "host_busy_cores_avg": tel.get("host_busy_cores_avg"),
            "host_busy_cores_peak": tel.get("host_busy_cores_peak"),
            "vm_total_cpu_s": dom.get("total_vm_cpu_s"),
            "exec_cpu_s": dom.get("exec_cpu_s"),
            "data_or_domserver_cpu_s": dom.get("data_or_domserver_cpu_s"),
            "exec_wr_mib": dom.get("exec_wr_mib"),
            "data_or_domserver_wr_mib": dom.get("data_or_domserver_wr_mib"),
            "data_or_domserver_flushes": dom.get("data_or_domserver_flushes"),
            "planner_mode": build.get("mode") if build else None,
            "planner_solve_s": build.get("solve_s") if build else None,
            "planner_est_makespan_ms": round(build["estimated_metrics"]["estimated_makespan_ms"], 2) if build and build.get("estimated_metrics") else None,
            "planner_total_slots": sum(a["slots"] for allocs in build["allocations"].values() for a in allocs) if build and build.get("allocations") else None,
            "planner_eval_slots": sum(a["slots"] for allocs in build["allocations"].values() for a in allocs if a["role"] == "eval") if build and build.get("allocations") else None,
        }
        master.append(row)

    (OUT / "all_rounds_summary.json").write_text(json.dumps(master, indent=2) + "\n")
    (OUT / "raw_archive_manifest.json").write_text(json.dumps(raw_manifest, indent=2) + "\n")

    # Write CSV
    csv_cols = [
        "round", "system", "complete", "status", "accepted", "terminal", "submit_errors",
        "actual_points", "span_s", "drain_s", "points_s", "first_half_points_s", "second_half_points_s",
        "p50_s", "p95_s", "p99_s", "db_turn_p50_s", "db_turn_p95_s", "cache_hit_pct",
        "host_busy_cores_avg", "host_busy_cores_peak", "exec_cpu_s", "data_or_domserver_cpu_s",
        "exec_wr_mib", "data_or_domserver_wr_mib", "data_or_domserver_flushes",
        "planner_mode", "planner_total_slots", "planner_eval_slots", "planner_est_makespan_ms",
    ]
    with (OUT / "all_rounds_summary.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=csv_cols, extrasaction="ignore")
        w.writeheader()
        for r in master:
            w.writerow(r)

    # Copy preflight & non-secret scripts
    pf_out = OUT / "preflight"
    pf_out.mkdir()
    for p in sorted((ROOT / "preflight").iterdir()):
        if p.is_file():
            (pf_out / p.name).write_bytes(p.read_bytes())

    sc_out = OUT / "scripts"
    sc_out.mkdir()
    for name in [
        "telemetry-sampler.py", "define-topo.py", "build-roles.py",
        "algoos-suite-lib.sh", "d1-w300-suite.sh", "run-a8-suite.sh",
        "run-d8-suite.sh", "run-d8-resume.sh", "run-scale-h8-suite.sh",
    ]:
        src_p = ROOT / name
        if src_p.is_file():
            (sc_out / name).write_bytes(src_p.read_bytes())

    # Pack structured archive
    struct_tar = pathlib.Path("/tmp/server80_structured_20261214.tar.gz")
    with tarfile.open(struct_tar, "w:gz") as tf:
        tf.add(OUT, arcname="20261214_server80")

    # Pack complete raw backup (strictly NO private/ directory!)
    raw_tar = pathlib.Path("/tmp/server80_raw_complete_20261214.tar.gz")
    with tarfile.open(raw_tar, "w:gz") as tf:
        tf.add(RESULTS, arcname="results")
        tf.add(ROOT / "preflight", arcname="preflight")

    print(f"AGGREGATED {len(master)} rounds")
    print(f"STRUCTURED_TAR: {struct_tar} ({struct_tar.stat().st_size/1048576:.2f} MiB)")
    print(f"RAW_TAR:        {raw_tar} ({raw_tar.stat().st_size/1048576:.2f} MiB)")


if __name__ == "__main__":
    main()
