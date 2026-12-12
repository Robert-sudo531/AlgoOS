# AlgoOS 职责规划报告

- 环境范围: 配置目标机 / 系统服务
- 规划状态：ready
- 部署状态：applied
- 执行过部署流程：true
- 原始输入 SHA-256：sha256:33b805a2ed08afe26a7e71936234aa10864320bcc65c66b17daf4e8713334cfd
- 生效输入 SHA-256：sha256:f584047df2915f58db69a4bac8de18496dbe8985a2e68ab2bf0d90aacfa920b7

报告供人参考；结构化方案由部署模块消费，无每轮人工审批。配额表描述本次建议，部署状态说明是否已应用。

## 1. 输入与适用范围

机器数：6；题目概况数：6。预测采用离线成本／网络模型；部署耗时单列，吞吐与延迟收益需另做受控实测。

## 2. 选定方案与算法

算法：anneal；变体：role_sa；seed：7；实际迭代：200。
求解参数：{&quot;algorithm&quot;: &quot;anneal&quot;, &quot;budget&quot;: 32, &quot;iterations&quot;: 200, &quot;seed&quot;: 7, &quot;timeout_s&quot;: 30.0}


推荐依据: 搜索以预测完工时间为主目标，平局依次比较下载量和配置指纹；贪心与退火共享评价器，退火最终保留包含贪心初解在内的最佳方案。内核可表示配额与实例命名调整后，部署版方案再独立复算。具体降级原因见下节及完整回执。

| 预测指标 | 值 |
| --- | --- |
| estimated_download_bytes | 6355526 bytes |
| estimated_makespan_ms | 1488.8587798015337 ms |

## 3. 候选比较与回退

| 候选 | 状态 | 预测完工时间 ms | 预测下载 bytes |
| --- | --- | --- | --- |
| baseline_anneal | ready | 1488.8577225962488 | 6355526 |
| baseline_greedy_32 | ready | 1652.8933314586018 | 6106351 |

## 4. 逐机职责与配额

| 机器 | 固定职责 | 执行实例 | CPU核份额 | 槽位 | 工作负载RAM bytes | 缓存 bytes |
| --- | --- | --- | --- | --- | --- | --- |
| control | control | — | 0 | 0 | 0 | 0 |
| data | data | — | 0 | 0 | 0 | 0 |
| p16-compile01 |  | compile-m3-p16 / compile | 3.75 | 5 | 1342177280 | 0 |
| p16-eval01 |  | eval-m4-p16 / eval | 1.6562 | 2 | 134217728 | 402653184 |
| p16-eval01 |  | special-m4-p16 / special | 0.0546 | 1 | 33554432 | 0 |
| p16-eval02 |  | compile-m5-p16 / compile | 0.75 | 1 | 268435456 | 0 |
| p16-special01 |  | compile-m6-p16 / compile | 0.75 | 2 | 536870912 | 0 |

### 整机预算与余量

| 机器 | CPU预算/预留/角色/余量 | RAM预算/预留/角色/余量 bytes |
| --- | --- | --- |
| control | [2, 1.75, 0, 0.25] | [4025208832, 3958099968, 0, 67108864] |
| data | [3, 2.75, 0, 0.25] | [6132572160, 6065463296, 0, 67108864] |
| p16-compile01 | [4, 0.25, 3.75, 0.0] | [3496173568, 805306368, 1342177280, 1348689920] |
| p16-eval01 | [2, 0.25, 1.7107999999999999, 0.039200000000000124] | [3496722432, 805306368, 167772160, 2523643904] |
| p16-eval02 | [1, 0.25, 0.75, 0.0] | [3497005056, 805306368, 268435456, 2423263232] |
| p16-special01 | [1, 0.25, 0.75, 0.0] | [3497005056, 805306368, 536870912, 2154827776] |

角色工作负载RAM与Agent／Worker服务开销分别核算；服务开销从预留中分账，内核限额见部署回执。

## 5. 补全、规范化与现场核验

| 字段 | 原值 | 生效值 | 处理与依据 |
| --- | --- | --- | --- |
| /machines/0/network/bandwidth_mbps | 1000 | 1000.0 | numeric_normalized: explicit numeric/unit conversion |
| /machines/0/network/rtt_ms | 0 | 0.0 | numeric_normalized: explicit numeric/unit conversion |
| /machines/1/network/bandwidth_mbps | 1000 | 1000.0 | numeric_normalized: explicit numeric/unit conversion |
| /machines/1/network/rtt_ms | 0 | 0.0 | numeric_normalized: explicit numeric/unit conversion |
| /problems/0/limits/time_ms | 1000 | 1000.0 | numeric_normalized: explicit numeric/unit conversion |
| /problems/0/costs/compile/memory_bytes | null | 268435456 | defaulted: value is missing |
| /problems/0/costs/eval/memory_bytes | null | 67108864 | defaulted: value is missing |
| /problems/0/artifacts | 缺失 | {} | object_defaulted: missing group expanded before field completion |
| /problems/0/artifacts/source_bytes | 缺失 | 4096 | defaulted: value is missing |
| /problems/0/artifacts/binary_bytes | 缺失 | 262144 | defaulted: value is missing |
| /problems/0/artifacts/answer_bytes_per_case | 缺失 | 1 | defaulted: value is missing |
| /problems/0/artifacts/checker_bytes | 缺失 | null | not_applicable: normal problem needs no checker object |
| /problems/0/artifacts/source | 缺失 | conservative-v1: object-size estimates | text_defaulted: missing or invalid descriptive text |
| /problems/1/limits/time_ms | 1000 | 1000.0 | numeric_normalized: explicit numeric/unit conversion |
| /problems/1/costs/compile/memory_bytes | null | 268435456 | defaulted: value is missing |
| /problems/1/costs/eval/memory_bytes | null | 67108864 | defaulted: value is missing |
| /problems/1/artifacts | 缺失 | {} | object_defaulted: missing group expanded before field completion |
| /problems/1/artifacts/source_bytes | 缺失 | 4096 | defaulted: value is missing |
| /problems/1/artifacts/binary_bytes | 缺失 | 262144 | defaulted: value is missing |
| /problems/1/artifacts/answer_bytes_per_case | 缺失 | 3 | defaulted: value is missing |
| /problems/1/artifacts/checker_bytes | 缺失 | null | not_applicable: normal problem needs no checker object |
| /problems/1/artifacts/source | 缺失 | conservative-v1: object-size estimates | text_defaulted: missing or invalid descriptive text |
| /problems/2/limits/time_ms | 1000 | 1000.0 | numeric_normalized: explicit numeric/unit conversion |
| /problems/2/costs/compile/memory_bytes | null | 268435456 | defaulted: value is missing |
| /problems/2/costs/eval/memory_bytes | null | 67108864 | defaulted: value is missing |
| /problems/2/artifacts | 缺失 | {} | object_defaulted: missing group expanded before field completion |
| /problems/2/artifacts/source_bytes | 缺失 | 4096 | defaulted: value is missing |
| /problems/2/artifacts/binary_bytes | 缺失 | 262144 | defaulted: value is missing |
| /problems/2/artifacts/answer_bytes_per_case | 缺失 | 11 | defaulted: value is missing |
| /problems/2/artifacts/checker_bytes | 缺失 | null | not_applicable: normal problem needs no checker object |
| /problems/2/artifacts/source | 缺失 | conservative-v1: object-size estimates | text_defaulted: missing or invalid descriptive text |
| /problems/3/limits/time_ms | 1000 | 1000.0 | numeric_normalized: explicit numeric/unit conversion |
| /problems/3/costs/compile/memory_bytes | null | 268435456 | defaulted: value is missing |
| /problems/3/costs/eval/memory_bytes | null | 67108864 | defaulted: value is missing |
| /problems/3/artifacts | 缺失 | {} | object_defaulted: missing group expanded before field completion |
| /problems/3/artifacts/source_bytes | 缺失 | 4096 | defaulted: value is missing |
| /problems/3/artifacts/binary_bytes | 缺失 | 262144 | defaulted: value is missing |
| /problems/3/artifacts/answer_bytes_per_case | 缺失 | 1 | defaulted: value is missing |
| /problems/3/artifacts/checker_bytes | 缺失 | null | not_applicable: normal problem needs no checker object |
| /problems/3/artifacts/source | 缺失 | conservative-v1: object-size estimates | text_defaulted: missing or invalid descriptive text |
| /problems/4/limits/time_ms | 1000 | 1000.0 | numeric_normalized: explicit numeric/unit conversion |
| /problems/4/costs/compile/memory_bytes | null | 268435456 | defaulted: value is missing |
| /problems/4/artifacts | 缺失 | {} | object_defaulted: missing group expanded before field completion |
| /problems/4/artifacts/source_bytes | 缺失 | 4096 | defaulted: value is missing |
| /problems/4/artifacts/binary_bytes | 缺失 | 262144 | defaulted: value is missing |
| /problems/4/artifacts/answer_bytes_per_case | 缺失 | 8 | defaulted: value is missing |
| /problems/4/artifacts/checker_bytes | 缺失 | null | not_applicable: normal problem needs no checker object |
| /problems/4/artifacts/source | 缺失 | conservative-v1: object-size estimates | text_defaulted: missing or invalid descriptive text |
| /problems/5/limits/time_ms | 3000 | 3000.0 | numeric_normalized: explicit numeric/unit conversion |
| /problems/5/costs/compile/cpu_ms | 218 | 218.0 | numeric_normalized: explicit numeric/unit conversion |
| /problems/5/costs/compile/memory_bytes | null | 268435456 | defaulted: value is missing |
| /problems/5/costs/eval/cpu_ms | 1 | 1.0 | numeric_normalized: explicit numeric/unit conversion |
| /problems/5/costs/eval/memory_bytes | null | 67108864 | defaulted: value is missing |
| /problems/5/costs/special/cpu_ms | null | 20.0 | defaulted: value is missing |
| /problems/5/costs/special/memory_bytes | null | 33554432 | defaulted: value is missing |
| /problems/5/artifacts | 缺失 | {} | object_defaulted: missing group expanded before field completion |
| /problems/5/artifacts/source_bytes | 缺失 | 4096 | defaulted: value is missing |
| /problems/5/artifacts/binary_bytes | 缺失 | 262144 | defaulted: value is missing |
| /problems/5/artifacts/answer_bytes_per_case | 缺失 | 7 | defaulted: value is missing |
| /problems/5/artifacts/checker_bytes | 缺失 | 262144 | defaulted: value is missing |
| /problems/5/artifacts/source | 缺失 | conservative-v1: object-size estimates | text_defaulted: missing or invalid descriptive text |
| /plan/machines/2/allocations/0/node_id | compile-m3 | compile-m3-p16 | deployment_normalized: stable cluster namespace and kernel-representable resource units |
| /plan/machines/3/allocations/0/node_id | eval-m4 | eval-m4-p16 | deployment_normalized: stable cluster namespace and kernel-representable resource units |
| /plan/machines/3/allocations/0/cpu_cores | 1.65625 | 1.6562 | deployment_normalized: stable cluster namespace and kernel-representable resource units |
| /plan/machines/3/allocations/1/node_id | special-m4 | special-m4-p16 | deployment_normalized: stable cluster namespace and kernel-representable resource units |
| /plan/machines/3/allocations/1/cpu_cores | 0.0546875 | 0.0546 | deployment_normalized: stable cluster namespace and kernel-representable resource units |
| /plan/machines/4/allocations/0/node_id | compile-m5 | compile-m5-p16 | deployment_normalized: stable cluster namespace and kernel-representable resource units |
| /plan/machines/5/allocations/0/node_id | compile-m6 | compile-m6-p16 | deployment_normalized: stable cluster namespace and kernel-representable resource units |

默认估计和现场探测分别记录；提供的资源预算保持为部署上限。

## 6. 部署结果

| 项目 | 结果 |
| --- | --- |
| 状态 | applied |
| 执行过部署流程 | true |
| 事务 | 58745016ae4b48318893a17e0e56ea04 |
| 配置指纹 | sha256:bdb45cc35aa063dc013a37a533bb32791dea6351d64d312a5dd5898aa77cf5e6 |
| 提交暂停状态 | false |
| 排空耗时 s | 0.054590977000003704 |

完整阶段事件、排空采样和内核配额见planning_report.json与deployment_events.json。

## 7. 诊断与复现

使用保存的输入、默认策略、seed和同一构建版本复现；旧结果不覆盖。
附件：[input.original.json](input.original.json)、[input.completed.json](input.completed.json)、[deployment_plan.json](deployment_plan.json)、[planning_report.json](planning_report.json)、[deployment_events.json](deployment_events.json)
