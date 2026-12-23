"""Human-readable planning report and the matching structured receipt."""
# ruff: noqa: RUF001 -- Chinese report prose intentionally uses Chinese punctuation.

from __future__ import annotations

import html
import json
from pathlib import Path


def cell(value):
    if value == {"absent": True}:
        value = "缺失"
    elif isinstance(value, (dict, list, bool)) or value is None:
        value = json.dumps(value, ensure_ascii=False)
    return html.escape(str(value)).replace("|", r"\|").replace("\n", " ").replace(chr(96), "\\" + chr(96))


def report(output: Path, document):
    """Derive displayed fields from saved JSON, never from a language model."""
    output.mkdir(parents=True, exist_ok=True)
    (output / "planning_report.json").write_text(json.dumps(document, ensure_ascii=False, indent=2) + "\n")
    plan = document.get("plan") or {}
    source = document.get("completed_input") or {}
    deployment = document.get("deployment", {"status": "not_configured"})
    lines = [
        "# AlgoOS 职责规划报告",
        "",
        f"- 规划状态：{cell(document.get('planning_status'))}",
        f"- 部署状态：{cell(deployment.get('status'))}",
        f"- 执行过部署流程：{cell(deployment.get('deployment_executed', False))}",
        f"- 原始输入 SHA-256：{cell(document.get('original_input_sha256', '未读取'))}",
        f"- 生效输入 SHA-256：{cell(plan.get('input_sha256', '未生成'))}",
        "",
        "报告供人参考；结构化方案由部署模块消费，无每轮人工审批。配额表描述本次建议，部署状态说明是否已应用。",
        "",
        "## 1. 输入与适用范围",
        "",
        f"机器数：{len(source.get('machines', []))}；题目概况数：{len(source.get('problems', []))}。"
        "预测采用离线成本／网络模型；部署耗时单列，吞吐与延迟收益需另做受控实测。",
        "",
        "## 2. 选定方案与算法",
        "",
        f"算法：{cell(plan.get('algorithm', '未求得'))}；变体：{cell(plan.get('variant', ''))}；"
        f"seed：{cell(plan.get('seed', ''))}；实际迭代：{cell(plan.get('iterations', ''))}。",
        f"求解参数：{cell(json.dumps(document.get('solver_options', {}), ensure_ascii=False))}",
        "",
    ]
    modes = {p.get("mode") for p in document.get("target_probes", {}).values()}
    scope = (
        "本机隔离 / 用户systemd / 可信样例"
        if "isolated_user" in modes
        else ("配置目标机 / 系统服务" if modes else "离线规划 / 未执行目标探测")
    )
    lines[2:2] = ["- 环境范围: " + scope]
    lines += [
        "",
        "推荐依据: 搜索以预测完工时间为主目标，平局依次比较下载量和配置指纹；"
        "贪心与退火共享评价器，退火最终保留包含贪心初解在内的最佳方案。"
        "内核可表示配额与实例命名调整后，部署版方案再独立复算。"
        "具体降级原因见下节及完整回执。",
        "",
        "| 预测指标 | 值 |",
        "| --- | --- |",
    ]
    units = {"estimated_makespan_ms": "ms", "estimated_download_bytes": "bytes"}
    for key, value in (plan.get("estimated_metrics") or {}).items():
        lines.append(f"| {cell(key)} | {cell(value)} {units.get(key, '')} |")
    lines += [
        "",
        "## 3. 候选比较与回退",
        "",
        "| 候选 | 状态 | 预测完工时间 ms | 预测下载 bytes |",
        "| --- | --- | --- | --- |",
    ]
    for item in document.get("comparisons", []):
        metrics = item.get("estimated_metrics") or {}
        lines.append(
            f"| {cell(item['name'])} | {cell(item.get('status'))} | "
            f"{cell(metrics.get('estimated_makespan_ms', '—'))} | "
            f"{cell(metrics.get('estimated_download_bytes', '—'))} |"
        )
    for item in document.get("fallbacks", []):
        lines.append("- " + cell(json.dumps(item, ensure_ascii=False)))
    lines += [
        "",
        "## 4. 逐机职责与配额",
        "",
        "| 机器 | 固定职责 | 执行实例 | CPU核份额 | 槽位 | 工作负载RAM bytes | 缓存 bytes |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for machine in plan.get("machines", []):
        for allocation in machine["allocations"]:
            lines.append(
                f"| {cell(machine['machine_id'])} | {cell(','.join(machine['fixed_roles']))} | "
                f"{cell(allocation['node_id'])} / {cell(allocation['role'])} | {allocation['cpu_cores']} | "
                f"{allocation['slots']} | {allocation['memory_bytes']} | {allocation['cache_bytes']} |"
            )
        if not machine["allocations"]:
            lines.append(
                f"| {cell(machine['machine_id'])} | {cell(','.join(machine['fixed_roles']))} | — | 0 | 0 | 0 | 0 |"
            )
    lines += [
        "",
        "### 整机预算与余量",
        "",
        "| 机器 | CPU预算/预留/角色/余量 | RAM预算/预留/角色/余量 bytes |",
        "| --- | --- | --- |",
    ]
    inputs = {m["machine_id"]: m for m in source.get("machines", [])}
    for machine in plan.get("machines", []):
        raw = inputs[machine["machine_id"]]
        cpu = sum(a["cpu_cores"] for a in machine["allocations"])
        memory = sum(a["memory_bytes"] for a in machine["allocations"])
        reserve = raw["reserved_resources"]
        cpu_values = [raw["cpu_cores"], reserve["cpu_cores"], cpu, raw["cpu_cores"] - reserve["cpu_cores"] - cpu]
        memory_values = [
            raw["memory_bytes"],
            reserve["memory_bytes"],
            memory,
            raw["memory_bytes"] - reserve["memory_bytes"] - memory,
        ]
        lines.append(f"| {cell(machine['machine_id'])} | {cell(cpu_values)} | {cell(memory_values)} |")
    lines += [
        "",
        "角色工作负载RAM与Agent／Worker服务开销分别核算；服务开销从预留中分账，内核限额见部署回执。",
        "",
        "## 5. 补全、规范化与现场核验",
        "",
        "| 字段 | 原值 | 生效值 | 处理与依据 |",
        "| --- | --- | --- | --- |",
    ]
    changes = document.get("adjustments", [])
    for change in changes[:200]:
        lines.append(
            f"| {cell(change.get('path', ''))} | {cell(change.get('original', '—'))} | "
            f"{cell(change.get('value', '—'))} | {cell(change.get('action', ''))}: {cell(change.get('reason', ''))} |"
        )
    if len(changes) > 200:
        lines.append(f"\n共{len(changes)}项，仅展示前200项；完整内容见planning_report.json。")
    lines += [
        "",
        "默认估计和现场探测分别记录；提供的资源预算保持为部署上限。",
        "",
        "## 6. 部署结果",
        "",
        "| 项目 | 结果 |",
        "| --- | --- |",
        "| 状态 | " + cell(deployment.get("status")) + " |",
        "| 执行过部署流程 | " + cell(deployment.get("deployment_executed", False)) + " |",
        "| 事务 | " + cell(deployment.get("transaction_id", "—")) + " |",
        "| 配置指纹 | " + cell(deployment.get("signature", deployment.get("proposed_signature", "—"))) + " |",
        "| 提交暂停状态 | " + cell(deployment.get("ingress_paused", "见回执")) + " |",
    ]
    drain = deployment.get("drain") or {}
    if drain:
        lines.append("| 排空耗时 s | " + cell(drain.get("elapsed_seconds")) + " |")
    if deployment.get("error"):
        lines.append("部署诊断: " + cell(deployment["error"]))
    for error in deployment.get("rollback_errors", []):
        lines.append("- 回退诊断: " + cell(error))
    if deployment.get("status") == "rolled_back":
        lines.append("本次建议未应用，已恢复部署前的配置及运行状态。")
    elif deployment.get("status") == "unchanged":
        lines.append("运行配置未变且健康检查通过，沿用现有服务，未重启。")
    elif deployment.get("status") == "not_configured":
        lines.append("尚未设置一次性部署目标；完成该配置后，统一入口会自动衔接部署。")
    lines += [
        "",
        "完整阶段事件、排空采样和内核配额见planning_report.json与deployment_events.json。",
        "",
        "## 7. 诊断与复现",
        "",
    ]
    if document.get("error"):
        lines.append(cell(document["error"]))
    lines += [
        "使用保存的输入、默认策略、seed和同一构建版本复现；旧结果不覆盖。",
        "附件："
        + "、".join(
            f"[{name}]({name})"
            for name in (
                "input.original.json",
                "input.completed.json",
                "deployment_plan.json",
                "planning_report.json",
                "deployment_events.json",
            )
            if (output / name).is_file()
        ),
        "",
    ]
    path = output / "planning_report.md"
    path.write_text("\n".join(lines))
    return path
