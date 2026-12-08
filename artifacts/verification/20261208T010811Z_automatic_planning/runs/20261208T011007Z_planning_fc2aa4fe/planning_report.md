# AlgoOS 职责规划报告

- 规划状态：ready
- 部署状态：applied
- 实际应用：True
- 原始输入 SHA-256：sha256:7b5ea14d5f2ed48bc6060b03002101ea34dbe800d6606adb2f2f3d54f872ec3e
- 生效输入 SHA-256：sha256:bc188ffb59c30cf960aa823c88e7cd6f2d02b056b4b23fa8f4b6526fe3e20083

报告供人参考；结构化方案由部署模块消费，无每轮人工审批。配额表描述本次建议，部署状态说明是否已应用。

## 1. 输入与适用范围

机器数：1；题目概况数：2。预测采用离线成本／网络模型；部署耗时单列，吞吐与延迟收益需另做受控实测。

## 2. 选定方案与算法

算法：anneal；变体：role_sa；seed：7；实际迭代：12。
求解参数：{&quot;algorithm&quot;: &quot;anneal&quot;, &quot;budget&quot;: 4, &quot;iterations&quot;: 12, &quot;seed&quot;: 7, &quot;timeout_s&quot;: 30.0}

| 预测指标 | 值 |
| --- | --- |
| estimated_download_bytes | 0 bytes |
| estimated_makespan_ms | 3050.0000000000005 ms |

## 3. 候选比较与回退

| 候选 | 状态 | 预测完工时间 ms | 预测下载 bytes |
| --- | --- | --- | --- |
| baseline_anneal | ready | — | — |
| baseline_greedy_4 | ready | 3530.0 | 0 |

## 4. 逐机职责与配额

| 机器 | 固定职责 | 执行实例 | CPU核份额 | 槽位 | 工作负载RAM bytes | 缓存 bytes |
| --- | --- | --- | --- | --- | --- | --- |
| local-host | control,data | compile-m1-r2-7f13413a / compile | 0.75 | 1 | 268435456 | 0 |
| local-host | control,data | eval-m1-r2-7f13413a / eval | 0.75 | 2 | 268435456 | 12262443 |
| local-host | control,data | special-m1-r2-7f13413a / special | 0.5 | 1 | 33554432 | 2417621 |

### 整机预算与余量

| 机器 | CPU预算/预留/角色/余量 | RAM预算/预留/角色/余量 bytes |
| --- | --- | --- |
| local-host | [3, 1.0, 2.0, 0.0] | [4294967296, 1073741824, 570425344, 2650800128] |

角色工作负载RAM与Agent／Worker服务开销分别核算；服务开销从预留中分账，内核限额见部署回执。

## 5. 补全、规范化与现场核验

| 字段 | 原值 | 生效值 | 处理与依据 |
| --- | --- | --- | --- |
| /machines/0/cpu_score | 1 | 1.0 | numeric_normalized: explicit numeric/unit conversion |
| /machines/0/network/bandwidth_mbps | 100 | 100.0 | numeric_normalized: explicit numeric/unit conversion |
| /machines/0/network/rtt_ms | 1 | 1.0 | numeric_normalized: explicit numeric/unit conversion |
| /machines/0/reserved_resources/cpu_cores | 1 | 1.0 | numeric_normalized: explicit numeric/unit conversion |
| /problems/0/size_parameters/n | 10000 | 10000.0 | numeric_normalized: explicit numeric/unit conversion |
| /problems/0/limits/time_ms | 1000 | 1000.0 | numeric_normalized: explicit numeric/unit conversion |
| /problems/0/costs/compile/cpu_ms | 400 | 400.0 | numeric_normalized: explicit numeric/unit conversion |
| /problems/0/costs/eval/cpu_ms | 80 | 80.0 | numeric_normalized: explicit numeric/unit conversion |
| /problems/1/size_parameters/n | 2000 | 2000.0 | numeric_normalized: explicit numeric/unit conversion |
| /problems/1/limits/time_ms | 2000 | 2000.0 | numeric_normalized: explicit numeric/unit conversion |
| /problems/1/costs/compile/cpu_ms | 500 | 500.0 | numeric_normalized: explicit numeric/unit conversion |
| /problems/1/costs/eval/cpu_ms | 150 | 150.0 | numeric_normalized: explicit numeric/unit conversion |
| /problems/1/costs/special/cpu_ms | 25 | 25.0 | numeric_normalized: explicit numeric/unit conversion |

默认估计和现场探测分别记录。部署前自动核对真实资源，已提供预算作为上限；冲突时保留诊断。

## 6. 部署结果

```json
{
  "status": "applied",
  "transaction_id": "47e21a27ea114adbb7e2a076cead1a80",
  "deployment_executed": true,
  "ingress_paused": false,
  "signature": "sha256:7c74148def285a0fa7d10f505df11c45b90e4f00b42c23561236b4a4747f512e",
  "ready": {
    "local-host": {
      "health": {
        "status": "ok",
        "node": "control-r2-7f13413a",
        "planning_mode": "roles",
        "role_roster_sha256": "sha256:f40546eabf65f3998b32e5baf712ba16e6bdc933b77f6966f689de615ddcfa56",
        "deployment_pause_supported": true,
        "deployment_paused": true,
        "submission_inflight": 0
      },
      "nodes": [
        {
          "node_id": "compile-m1-r2-7f13413a",
          "role": "compile",
          "version": "1.0.0",
          "slots_total": 1,
          "slots_used": 0,
          "load_score": 0.0,
          "status": "ALIVE",
          "cached_hashes": 0,
          "machine_id": "local-host",
          "resource_profile_sha256": "sha256:b01fe1cd6e2e09fbbd854aa2c4958dc3ac9cd05425526a7a94830271937c2a2d",
          "runtime_api": 1,
          "runtime_cpu_quota_us": 750000,
          "runtime_cpu_period_us": 1000000,
          "runtime_memory_max_bytes": 402653184,
          "admission_error": null,
          "admitted": true,
          "last_heartbeat": "2026-12-08T01:10:29.050597+00:00"
        },
        {
          "node_id": "eval-m1-r2-7f13413a",
          "role": "eval",
          "version": "1.0.0",
          "slots_total": 2,
          "slots_used": 0,
          "load_score": 0.0,
          "status": "ALIVE",
          "cached_hashes": 6,
          "machine_id": "local-host",
          "resource_profile_sha256": "sha256:ae8c74f8b453694aa781a2138631a2c053ffe3a85cda2c14ca52b9105044a9dc",
          "runtime_api": 1,
          "runtime_cpu_quota_us": 750000,
          "runtime_cpu_period_us": 1000000,
          "runtime_memory_max_bytes": 402653184,
          "admission_error": null,
          "admitted": true,
          "last_heartbeat": "2026-12-08T01:10:30.192887+00:00"
        },
        {
          "node_id": "special-m1-r2-7f13413a",
          "role": "special",
          "version": "1.0.0",
          "slots_total": 1,
          "slots_used": 0,
          "load_score": 0.0,
          "status": "ALIVE",
          "cached_hashes": 0,
          "machine_id": "local-host",
          "resource_profile_sha256": "sha256:25524853dcd0d9fd449699ed2090b8758c155a0074ceb35cb9bf2b007406743e",
          "runtime_api": 1,
          "runtime_cpu_quota_us": 500000,
          "runtime_cpu_period_us": 1000000,
          "runtime_memory_max_bytes": 167772160,
          "admission_error": null,
          "admitted": true,
          "last_heartbeat": "2026-12-08T01:10:29.029911+00:00"
        }
      ]
    }
  },
  "drain": {
    "elapsed_seconds": 3.1535375549997298,
    "samples": [
      {
        "jobs": 1,
        "cases": 2,
        "unpublished": 0,
        "busy_nodes": 0,
        "inflight_submissions": 0
      },
      {
        "jobs": 1,
        "cases": 2,
        "unpublished": 1,
        "busy_nodes": 0,
        "inflight_submissions": 0
      },
      {
        "jobs": 1,
        "cases": 2,
        "unpublished": 0,
        "busy_nodes": 0,
        "inflight_submissions": 0
      },
      {
        "jobs": 1,
        "cases": 2,
        "unpublished": 0,
        "busy_nodes": 0,
        "inflight_submissions": 0
      },
      {
        "jobs": 1,
        "cases": 2,
        "unpublished": 0,
        "busy_nodes": 0,
        "inflight_submissions": 0
      },
      {
        "jobs": 1,
        "cases": 1,
        "unpublished": 0,
        "busy_nodes": 1,
        "inflight_submissions": 0
      },
      {
        "jobs": 1,
        "cases": 1,
        "unpublished": 0,
        "busy_nodes": 1,
        "inflight_submissions": 0
      },
      {
        "jobs": 1,
        "cases": 1,
        "unpublished": 0,
        "busy_nodes": 1,
        "inflight_submissions": 0
      },
      {
        "jobs": 1,
        "cases": 1,
        "unpublished": 0,
        "busy_nodes": 1,
        "inflight_submissions": 0
      },
      {
        "jobs": 1,
        "cases": 1,
        "unpublished": 0,
        "busy_nodes": 1,
        "inflight_submissions": 0
      },
      {
        "jobs": 0,
        "cases": 0,
        "unpublished": 0,
        "busy_nodes": 1,
        "inflight_submissions": 0
      },
      {
        "jobs": 0,
        "cases": 0,
        "unpublished": 0,
        "busy_nodes": 1,
        "inflight_submissions": 0
      },
      {
        "jobs": 0,
        "cases": 0,
        "unpublished": 0,
        "busy_nodes": 0,
        "inflight_submissions": 0
      }
    ]
  }
}
```

## 7. 诊断与复现

使用保存的输入、默认策略、seed和同一构建版本复现；旧结果不覆盖。
附件：[input.original.json](input.original.json)、[input.completed.json](input.completed.json)、[deployment_plan.json](deployment_plan.json)、[planning_report.json](planning_report.json)、[deployment_events.json](deployment_events.json)
