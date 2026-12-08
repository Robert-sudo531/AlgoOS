# AlgoOS 职责规划报告

- 环境范围: 本机隔离 / 用户systemd / 可信样例
- 规划状态：ready
- 部署状态：applied
- 执行过部署流程：true
- 原始输入 SHA-256：sha256:cdde6e32efaac84145b461001734d7fc91cc4df05d5b65a1f0b24e61b056dd89
- 生效输入 SHA-256：sha256:576f996e17239d7f44fc0f1b3bb43e5d953b5956027a1a5cf2c4ebdd5caad892

报告供人参考；结构化方案由部署模块消费，无每轮人工审批。配额表描述本次建议，部署状态说明是否已应用。

## 1. 输入与适用范围

机器数：1；题目概况数：2。预测采用离线成本／网络模型；部署耗时单列，吞吐与延迟收益需另做受控实测。

## 2. 选定方案与算法

算法：anneal；变体：role_sa；seed：7；实际迭代：12。
求解参数：{&quot;algorithm&quot;: &quot;anneal&quot;, &quot;budget&quot;: 4, &quot;iterations&quot;: 12, &quot;seed&quot;: 7, &quot;timeout_s&quot;: 30.0}


推荐依据: 搜索以预测完工时间为主目标，平局依次比较下载量和配置指纹；贪心与退火共享评价器，退火最终保留包含贪心初解在内的最佳方案。内核可表示配额与实例命名调整后，部署版方案再独立复算。具体降级原因见下节及完整回执。

| 预测指标 | 值 |
| --- | --- |
| estimated_download_bytes | 0 bytes |
| estimated_makespan_ms | 2123.3333333333335 ms |

## 3. 候选比较与回退

| 候选 | 状态 | 预测完工时间 ms | 预测下载 bytes |
| --- | --- | --- | --- |
| baseline_anneal | ready | 2123.3333333333335 | 0 |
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

默认估计和现场探测分别记录；提供的资源预算保持为部署上限。

## 6. 部署结果

| 项目 | 结果 |
| --- | --- |
| 状态 | applied |
| 执行过部署流程 | true |
| 事务 | 8a0422ddccb344f1a0740444765e2782 |
| 配置指纹 | sha256:3d67cc5a731fd89fb63b5a6a9fa55588a124e13ca6c41dd47c4803badf30919d |
| 提交暂停状态 | false |
| 排空耗时 s | 0.06300713400014502 |

完整阶段事件、排空采样和内核配额见planning_report.json与deployment_events.json。

## 7. 诊断与复现

使用保存的输入、默认策略、seed和同一构建版本复现；旧结果不覆盖。
附件：[input.original.json](runs/20261208T011120Z_planning_7351662b/input.original.json)、[input.completed.json](runs/20261208T011120Z_planning_7351662b/input.completed.json)、[deployment_plan.json](runs/20261208T011120Z_planning_7351662b/deployment_plan.json)、[planning_report.json](sample_planning_report.json)、[deployment_events.json](runs/20261208T011120Z_planning_7351662b/deployment_events.json)

样例说明：基于本批实际成功切换的原始回执与搜索记录，按最终报告格式重新呈现；原始证据保留在runs目录。
