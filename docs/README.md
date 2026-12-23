# 文档索引

按“当前使用”和“历史归档”分层。新增文档按
[文件结构与命名规范](development/file_structure.md) 放置。

## 当前文档

| 区域 | 入口 | 用途 |
|---|---|---|
| 节点代码 | [../nodes/README.md](../nodes/README.md) | control、data、workers/public 与三池代码入口 |
| 测试资料 | [../tests/README.md](../tests/README.md) | 单元/集成测试、C/C++ 回归提交、题包和验证场景 |
| 安装与比赛归档 | [../assets/README.md](../assets/README.md) | Debian ISO、比赛题包/源码压缩数据与来源索引 |
| 部署自测 | [../deployment.md](../deployment.md) | 本机、systemd、KVM 部署与自测 |
| 需求 | [requirements/](requirements) | 实施总案、目标 UML/接口 |
| 设计 | [design/distributed_architecture.md](design/distributed_architecture.md) | 当前分布式架构与边界 |
| 本轮待审方案 | [分池重构与 Debian 离线集群实验](design/debian_offline_worker_pools.md) | 三池目标目录、独立规划器、六台 VM、离线制盘、Worker 批量克隆及真实比赛回放 |
| 架构决策 | [VM 内网、执行池与异构任务预规划](design/vm_cluster_and_task_planning.md) | 四机实况、数据库类图、全 VM 部署、贪心与退火计划如何进入真实派单 |
| 比赛数据 | [Codeforces 单场比赛数据获取方案](design/codeforces_contest_dataset.md) | 2026 年 9 月候选场次、原评测测试点来源与正式提交覆盖率核对 |
| 实现导读 | [design/implementation_logic.md](design/implementation_logic.md) | 一次提交的完整代码路径、C++/Python 分工 |
| 运维 | [operations/cluster_deployment.md](operations/cluster_deployment.md) | 本机、systemd、cloud-init、KVM 部署 |
| 服务器正式实验 | [80 vCPU / 198 GiB 正式执行方案](operations/server_experiment_80vcpu.md) | AlgoOS 1/2/4/8 台执行机、8 至 56 vCPU 扩容、强弱机混跑、planning 与 DOMjudge 对照，5,000 份主窗口、10,000 份长跑 |
| 服务器试点 | [16 vCPU / 32 GiB 执行与验收](operations/server_pilot_16vcpu.md) | 一次端到端演习，覆盖部署、混合机型、规划部署、网络干预、断点恢复和正式选窗。见[问题与复盘](operations/server_pilot_16vcpu_retrospective.md) |
| 模块清单 | [operations/module_file_manifest.md](operations/module_file_manifest.md) | 每个模块需要哪些文件、放哪里 |
| 状态 | [status/implementation_status.md](status/implementation_status.md) | 当前实现状态、证据、未完成项 |
| 交接 | [status/handoff.md](status/handoff.md) | 接手入口、快速验收、常见坑 |
| 规范 | [development/file_structure.md](development/file_structure.md) | 文件树、命名、证据、删除规则 |
| 记录 | [records/progress.md](records/progress.md) | 按日期追加的开发记录 |
| 阶段报告 | [../report.md](../report.md) | 汇报稿、研究问题与实验设计 |

## 报告

- [reports/midterm_report.md](reports/midterm_report.md)
- [reports/slides_advice_2026-11-04.md](reports/slides_advice_2026-11-04.md)
- [reports/midterm_progress_2026-11-04.pptx](reports/midterm_progress_2026-11-04.pptx)
- [reports/templates/course_report_template.docx](reports/templates/course_report_template.docx)

## 归档

- [archive/legacy_single_node/](archive/legacy_single_node)：已删除的旧单机实现的文档；
- [archive/coursework/](archive/coursework)：阶段任务、旧计划、协作记录；
- [archive/2026-11-03_cleanup.md](archive/2026-11-03_cleanup.md)：一次历史清理记录。

归档只读，不再更新；当前实现和结构以 `README.md`、`docs/status/`、
`docs/development/` 为准。
