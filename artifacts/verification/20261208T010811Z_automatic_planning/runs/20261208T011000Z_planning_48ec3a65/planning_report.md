# AlgoOS 职责规划报告

- 规划状态：ready
- 部署状态：unchanged
- 实际应用：False
- 原始输入 SHA-256：sha256:cd973828a699528744f147fea7a0fd1222c4de829748128f0e2d44c51e0926a8
- 生效输入 SHA-256：sha256:576f996e17239d7f44fc0f1b3bb43e5d953b5956027a1a5cf2c4ebdd5caad892

报告供人参考；结构化方案由部署模块消费，无每轮人工审批。配额表描述本次建议，部署状态说明是否已应用。

## 1. 输入与适用范围

机器数：1；题目概况数：2。预测采用离线成本／网络模型；部署耗时单列，吞吐与延迟收益需另做受控实测。

## 2. 选定方案与算法

算法：anneal；变体：role_sa；seed：7；实际迭代：12。
求解参数：{&quot;algorithm&quot;: &quot;anneal&quot;, &quot;budget&quot;: 4, &quot;iterations&quot;: 12, &quot;seed&quot;: 7, &quot;timeout_s&quot;: 30.0}

| 预测指标 | 值 |
| --- | --- |
| estimated_download_bytes | 0 bytes |
| estimated_makespan_ms | 2123.3333333333335 ms |

## 3. 候选比较与回退

| 候选 | 状态 | 预测完工时间 ms | 预测下载 bytes |
| --- | --- | --- | --- |
| baseline_anneal | ready | — | — |
| baseline_greedy_4 | ready | 2123.3333333333335 | 0 |

## 4. 逐机职责与配额

| 机器 | 固定职责 | 执行实例 | CPU核份额 | 槽位 | 工作负载RAM bytes | 缓存 bytes |
| --- | --- | --- | --- | --- | --- | --- |
| local-host | control,data | compile-m1-r2-7f13413a / compile | 1.5 | 2 | 536870912 | 0 |
| local-host | control,data | eval-m1-r2-7f13413a / eval | 1.0 | 1 | 134217728 | 12262443 |
| local-host | control,data | special-m1-r2-7f13413a / special | 0.5 | 1 | 33554432 | 4514773 |

### 整机预算与余量

| 机器 | CPU预算/预留/角色/余量 | RAM预算/预留/角色/余量 bytes |
| --- | --- | --- |
| local-host | [4, 1.0, 3.0, 0.0] | [4294967296, 1073741824, 704643072, 2516582400] |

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
  "status": "unchanged",
  "deployment_executed": false,
  "signature": "sha256:3d67cc5a731fd89fb63b5a6a9fa55588a124e13ca6c41dd47c4803badf30919d",
  "health": {
    "local-host": {
      "resources": [
        {
          "node_id": "compile-m1-r2-7f13413a",
          "cpu_max": [
            1500000,
            1000000
          ],
          "memory_max": 671088640
        },
        {
          "node_id": "eval-m1-r2-7f13413a",
          "cpu_max": [
            1000000,
            1000000
          ],
          "memory_max": 268435456
        },
        {
          "node_id": "special-m1-r2-7f13413a",
          "cpu_max": [
            500000,
            1000000
          ],
          "memory_max": 167772160
        }
      ],
      "control": {
        "health": {
          "status": "ok",
          "node": "control-r2-7f13413a",
          "planning_mode": "roles",
          "role_roster_sha256": "sha256:038b849e747f6b0d8bb6204a18d53853a401859c528a9cd193cb5e99a0d3fab1",
          "deployment_pause_supported": true,
          "deployment_paused": false,
          "submission_inflight": 0
        },
        "registered_nodes": [
          {
            "node_id": "compile-m1-r2-7f13413a",
            "role": "compile",
            "version": "1.0.0",
            "slots_total": 2,
            "slots_used": 0,
            "load_score": 0.0,
            "status": "ALIVE",
            "cached_hashes": 0,
            "machine_id": "local-host",
            "resource_profile_sha256": "sha256:5c19133f60ca7a1855633d3c9d5dc71e9b9f2f0cdd8dc781764e1eda7b92237c",
            "runtime_api": 1,
            "runtime_cpu_quota_us": 1500000,
            "runtime_cpu_period_us": 1000000,
            "runtime_memory_max_bytes": 671088640,
            "admission_error": null,
            "admitted": true,
            "last_heartbeat": "2026-12-08T01:10:03.584502+00:00"
          },
          {
            "node_id": "eval-m1-r2-7f13413a",
            "role": "eval",
            "version": "1.0.0",
            "slots_total": 1,
            "slots_used": 0,
            "load_score": 0.0,
            "status": "ALIVE",
            "cached_hashes": 0,
            "machine_id": "local-host",
            "resource_profile_sha256": "sha256:3c8c0eef5bfb38fa4e723790f3020c86418d86768915b571f9b5b7d6831bd60f",
            "runtime_api": 1,
            "runtime_cpu_quota_us": 1000000,
            "runtime_cpu_period_us": 1000000,
            "runtime_memory_max_bytes": 268435456,
            "admission_error": null,
            "admitted": true,
            "last_heartbeat": "2026-12-08T01:10:04.549580+00:00"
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
            "resource_profile_sha256": "sha256:ceddc74552f03bc044223f3bc3fcfd55b4c4fe319e6615ca1a68966f79761270",
            "runtime_api": 1,
            "runtime_cpu_quota_us": 500000,
            "runtime_cpu_period_us": 1000000,
            "runtime_memory_max_bytes": 167772160,
            "admission_error": null,
            "admitted": true,
            "last_heartbeat": "2026-12-08T01:10:03.781144+00:00"
          }
        ]
      }
    }
  }
}
```

## 7. 诊断与复现

使用保存的输入、默认策略、seed和同一构建版本复现；旧结果不覆盖。
附件：[input.original.json](input.original.json)、[input.completed.json](input.completed.json)、[deployment_plan.json](deployment_plan.json)、[planning_report.json](planning_report.json)、[deployment_events.json](deployment_events.json)
