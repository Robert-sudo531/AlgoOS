# AlgoOS 实现状态

## 2026-12-13 F19–F20 自适应预取与并行写库

默认按同一提交在各 eval 节点的实际耗时调整预取窗口。control 支持 1 至 8 路结果写入，默认 1 路。16 槽本机短任务对照每组 6 轮，默认配置整批耗时中位数相对 F18 下降 14.47%。双写入通过独立提交行锁阻塞测试，在这个短任务负载下比单写入慢 7.46%。Python 342 项通过、1 项跳过，集成 31 项与 ASan／UBSan CTest 7 项通过。未启动云端实验。[第五轮实测和复现](../../性能改进进度.md#第五轮自适应预取与并行写库2026-12-13)

## 2026-12-13 F16–F18 派发、预取和回传

本机双槽按 CF991 W100 的 102 秒提交跨度对照 `73b9592`，每版两轮。单份周转 p95 的两轮中位数为 11.203 → 3.747 秒，整批为 114.493 → 106.018 秒。本机每轮 100 AC、7,585 点，和试点有一份编译差异。Python 331 项通过、1 项跳过，集成 29 项和 ASan／UBSan CTest 7 项通过。云端和 DOMjudge 未复测。[第四轮验证](../../性能改进进度.md#第四轮派发与回传2026-12-13)

## 2026-12-13 F9–F15 性能复核

AI 完成控制面、提交回执、回放查询和规划器队列改进。特判下载已校正，缓存校准与云端对照待测。本机空跑减少，未见稳定的整批提速。详见[第三轮记录](../../性能改进进度.md#第三轮控制面与离线评估2026-12-13)。

## 2026-12-13 Worker 与调度性能改进

F5–F7 已完成本机验证。按需分块读取答案、批量取件、pidfd 唤醒、按空槽返回候选点，并增加默认关闭的逐任务计时。CF991A 前六份不同源码各跑 76 点，双槽三轮耗时中位数由 23.730 秒降至 4.472 秒。另用 A+B 固定预算比较 2／4 槽，数据库整批时间分别为 4.002 和 2.667 秒。Python 315 通过、1 跳过，真实服务集成 26 项、ASan／UBSan CTest 7 项通过。尚无新的云端 W100 与 DOMjudge 结论。[进度和复算方法](../../性能改进进度.md) · [验证清单](../../artifacts/verification/20261213_worker_performance/manifest.json)

## 2026-12-13 控制面性能改进（第一轮）

F1–F4 完成同预算 2／4 槽配置预览、提交后通知与容量预留、满槽提前结束扫描、连接池及有界发布和批量落库。补修 Agent 断线触发 Worker SIGPIPE 的问题。该轮 Python 306 通过、集成 16 通过、CTest 7 通过，新职责准入与配额链路通过。[第一轮证据](../../artifacts/verification/20261213_control_performance/manifest.json)

## 2026-12-12 服务器试点

CF991 开场 10 份回放在 AlgoOS A4 与 DOMjudge D1 各得到 10 AC、760 点。两组均通过独立数据机冷启动与旧源码、旧判定检查，新 C17 和 C++17 均 AC。T2 的四个 DOMjudge 配置和修补后的 AlgoOS A1、A2 均完成 W100，各轮为 99 AC、1 CE、7,509 点。A1 双槽修补还通过了 Debian KVM 来宾中的 ASan/UBSan 并发回归。原异常轮已按平台 ID 留存。A2 的 W100 已排空并归档。A4/D4 短窗逐条对账通过，四台异构机的贪心、退火、重复应用和回退均通过实机复测，两桥限速、时延、CPU 干预与撤销均已验收。两平台断点续跑各 10 AC、760 点。16 核演习于北京时间 23:18 完成。80 核上架检查后直接进入正式测量。[试点复盘](../operations/server_pilot_16vcpu_retrospective.md)

重启后的 `c7i.4xlarge` 已通过 KVM 预检，并完成 1,153 项试点材料与 Debian DVD 校验。首台 Debian 13.8 KVM 来宾已从系统盘启动，SSH、串口登录与 UEFI 引导确认通过。两座试点隔离网桥已建立。[试点手册](../operations/server_pilot_16vcpu.md) · [KVM 开跑证据](../../artifacts/verification/20261212T031448Z_server16_kvm/manifest.json) · [上次 C5ad 存储记录](../../artifacts/verification/20261212T030340Z_server16_ebs/manifest.json)

## 2026-12-06 职责规划改造

| 项目 | 实际状态 |
| --- | --- |
| P1–P3离线规划 | 输入／共享资源模型、统一评估器、三种职责贪心与模拟退火已验收 |
| P4系统接入 | 多实例运行包、共享CPU／RAM与实例准入、本机真实判题链路已验收 |
| P5验证 | 离线18组正向／18项负向、本机判定与恢复通过；最新168项非集成Python测试、7项CTest通过，1项原有heartbeat测试按设计跳过 |
| P6交审 | 说明、自审与文件清单齐备；Git提交／PR／实际评审待安排 |

本机恢复覆盖control重启、真实结果倒序回传与去重、Agent强杀重投、节点失联重派、停机回收及重新准入、特判fallback。源码与证据入口见[交审指引](handoff.md)。新职责方案尚未迁入六机；跨机校准、生产隔离及完整故障矩阵保留待办。本机关闭namespace／seccomp，启用共享及逐任务cgroup。

提交前已完成当前／历史接口表述对齐，并刷新交审及暂存清单。CLI诊断和Schema说明改为描述命令执行范围，四组新旧结果对照确认方案字段与预测一致，Schema约束保持一致；[本批检查](../../artifacts/verification/20261206T144035Z_planning_review/manifest.json)另存，原验收记录保持不变。

## 既有实现记录（原文保留）

> 更新于 2026-12-05
> 分支：`HEAD`
> **Debian KVM 六机离线部署、跨机判题和数据盘重启验证通过，已完成 100 条真实提交回放。正式性能对照待开展。**
> 需求来源：[实施总案](../requirements/distributed_implementation_plan.md)、
> [目标 UML/接口](../requirements/next_step.md)。

## 2026-12-05 六机集群与真实提交实验

从 `initial` 制作五类 Debian 角色模板，完整克隆六台业务虚拟机，统一接入隔离网络 `algoos-lab`。data 独立承载 PostgreSQL、Redis、NATS 和 MinIO，持久卷位于独立的 24 GiB 数据盘。重启 data 后，原 AC 判定仍可查询，MinIO 源码 SHA-256 与原提交相符。

| 验证项 | 实测结果 |
|---|---|
| 跨机判题 | C17、C++17 的 6 个用例均符合预期，覆盖普通 AC/WA/CE 与特判 AC/WA |
| Codeforces 991 历史提交 | 100 条全部进入终态，99 AC、1 CE。两台 eval 分别完成 3,729 和 3,780 个测试点 |
| 回放时间 | 100 倍到达速度、两台 eval 各 1 槽。首条接收至末条结束 1,527.601 秒，提交到终态的中位数 812.330 秒 |
| 计划派单 | 贪心与退火各完成 1 个真实提交，每次 2 个测试点均按计划执行，无回退 |
| 环境核对 | 16:49（北京时间）六台业务域运行，control 和四个执行节点心跳正常，四项数据服务连通。initial、准备机和五个角色模板均关机 |

本次回放窗口的 100 条源码均为 C++，原归档判定均为 OK。一条在 Debian GCC 14.2 下因目标选项不匹配得到 CE。来宾 GCC 14.2 的 C23 配置测试未通过，宿主 GCC 16.2.1 的三组 ASan/UBSan CTest 均通过。队列超过回放器的 230 秒等待窗口后按原 file_id 等待终态，未重复提交。

原始比赛题包和源码归档位于 `assets/contests/codeforces991/`。control 上的原始事件、逐条终态和汇总位于 `/var/lib/algoos/cf991/`，两种计划及验收结果位于 `/var/lib/algoos/plan-smoke/`。仓库归档保留逐条事件与终态，两份日志均已核对与来宾原文件的 SHA-256 一致。[六机实验记录](../../artifacts/verification/20261205_kvm_cluster/README.md)

## 2026-12-04 当前节点目录与存储流程

源码统一放入[节点模块](../../nodes/README.md)，规划源码直接位于 planning。数据访问类与 SQL 迁移位于 nodes/data，控制服务负责提交与结果的业务事务。提交请求、源码与数据库的关系见[代码导读](../design/implementation_logic.md#21-提交接口源码与数据库写入)。

本次重排后 44 项单测、10 项真实集成、3 组 ASan/UBSan CTest 通过。集成逐字节核对了 MinIO 中的四种标准源码以及 PostgreSQL 的语言与哈希字段。[验证记录](../../artifacts/verification/20261204_nodes_layout/manifest.json)

## 2026-12-04 工作区清理

当前文件结构以[目录规范](../development/file_structure.md)为准。真实比赛和安装媒体在 assets，测试与回归资料在 tests。题包转换直接读取压缩包，原有转发模块和联网 Ubuntu 脚本已清理，历史 Markdown 已归档。

清理后 44 项单测、10 项集成回归、3 组 ASan/UBSan CTest 通过。源码、运行配置、锁文件、所需题包和已通过的实验记录保留，构建与下载临时目录在验收后移除。[清理记录](../../artifacts/verification/20261204_workspace_cleanup/manifest.json)

## 2026-12-04 分池与 C/C++ 实施增量

三个池的角色实现、公共模块、独立规划器和打包入口已整理，入口见[执行池导读](../../nodes/workers/README.md)、[规划器导读](../../planning/README.md)和[离线部署工具](../../deploy/offline/README.md)。选手语言限制为 C/C++，API、CLI、网页、Agent 与原生编译器共同识别标准，保留 cpp17 的历史默认入口。

本轮 Python 单测 43 项通过、1 项跳过；10 项真实 PostgreSQL/Redis/NATS/MinIO 集成回归通过，覆盖普通判定、特判、缓存、重复结果、恢复以及四个标准的计划派单。ASan/UBSan 的三组 CTest 通过，其中原生编译测试核对了 24 个标准 profile。991 的 561 对正式测试哈希与 F 的 222 个标准答案已校验。环境实际为 GCC 16.2.1、Python 3.14.10、uv 0.13.7。[本轮验证清单](../../artifacts/verification/20261204_pool_refactor/manifest.json)

当时已完成本地工具验证，六机实测记录见上节。逐任务计划已接入 eval，compile/special 的任务使用共享消费者；其池数量与槽位可按规划结果部署。正式性能回放使用 Release Worker；ASan 的 RSS 开销会影响资源判定，调试测试使用单独构建目录。历史四机结果保留在下方表格中。

## 1. 状态总表

| 模块 | 状态 | 说明 |
|---|---|---|
| 协议 v1 | ✅ 本机通过 | 六类消息、严格 JSON、golden/非法 fixture、JSON Schema |
| API / 控制面 | ✅ 本机通过 | 提交、查询、取消、节点、题目、实验、静态页面 |
| 编译 / 评测 / 特判 | ✅ 本机 2/2/2 通过 | 三种角色均为可扩展 Worker 池；特判 `.out` + checker |
| 判定 | ✅ 本机通过 | AC/CE/WA/RE/TLE/SE/CANCELLED；输出超限并入 WA/OUTPUT_LIMIT |
| 取消 / 有序短路 | ✅ 本机 E2E | 测试点收敛到 `CANCELLED`；短路边界按序号 |
| 缓存 / 可靠性 | ✅ 本机 E2E | cache_hit、重复/冲突结果、Agent 重启、reaper、fallback |
| 对象存储 | ✅ 独立 data VM | MinIO 源码对象通过跨机读取与重启持久性验证 |
| 沙箱 | ◐ 单测 | rlimit/namespace/cgroup/seccomp 已接入；真实 OOM/逐 syscall 未验证 |
| 调度 / 实验 | ◐ 已完成先导实验 | 100 条真实提交回放与两种计划派单已验证，正式对照待开展 |
| 部署资产 | ✅ 六机 KVM | Debian 离线、独立 data 节点、隔离网桥、UEFI 克隆与串口首启已实测 |
| Web / API 契约 / CI | ❌ 未完成 | 页面存在，缺少浏览器验收、契约专项和 CI |
| 最终提交 | ❌ 未做 | 工作区有未提交重构 |

## 2. 历史验证证据

| 验证 | 结果 | 证据 |
|---|---|---|
| C++ 核心测试 | 全部通过 | `./build/cpp/algoos-core-tests` |
| Python 单元测试 | 39 passed, 1 skipped | `uv run pytest -q` |
| 静态检查 | 通过 | `uv run ruff check nodes/control/python experiments scripts protocol` |
| 集成测试 | 9 passed（真实 MinIO） | [manifest](../../artifacts/verification/20261124T124057Z_minio_integration/manifest.json) |
| 特判 / 取消 / 短路 E2E | PASSED | [manifest](../../artifacts/verification/20261124T124232Z_special_flow/manifest.json) |
| 缓存 / 重启 / 重派 / fallback E2E | PASSED | [manifest](../../artifacts/verification/20261124T124259Z_reliability_flow/manifest.json) |
| 本机基线 smoke | PASSED | [manifest](../../artifacts/verification/20261116T082019Z_baseline_smoke/manifest.json) |
| 本机集群回放 | 6/6 判定一致 | [manifest](../../artifacts/experiments/20261124T124416Z_cluster_cache_aware/manifest.json) |
| 四机 KVM 部署 | PASSED | `algoos nodes` 显示 control-01 / compile-01 / eval-01 / special-01；AC、CE、WA（含 OUTPUT_LIMIT）、特判 AC 已实测 |

## 3. 本机 S3 口径

- 默认：真实 MinIO 容器 `cgr.dev/chainguard/minio@sha256:9158c67a...`，
  AGPLv3 社区版 `RELEASE.2026-11-12T01-15-23Z`，由 Chainguard 构建。
- 原因：上游 `minio/minio` 镜像在当前环境被 registry 拒绝；`dl.min.io` 社区二进制
  返回 410；`aistor` 二进制无 license 会拒绝所有 S3 操作。
- 回退：`ALGOOS_S3_MODE=moto` / `ALGOOS_TEST_S3=moto`。moto 只能写“S3 兼容测试”，
  不能写“MinIO 验证”。
- 边界：本机单容器，不是生产 MinIO 集群、持久化、TLS 或跨机验证。

## 4. 本轮结构整理

- 删除 `legacy/single_node/`：旧单机入口、旧协议、旧测试、旧 Web 全部移除；需要时从
  Git 历史 `e21772f` 之前的提交取回。
- 删除历史 `artifacts/system/` 杂项，只保留当前通过的 verification 和 experiments 证据。
- 删除 `experiments/reports/`、`system_list/`、空 `.gitkeep`、缓存和运行时 `work/`。
- 旧单机文档移入 `docs/archive/legacy_single_node/`；课程过程文档移入
  `docs/archive/coursework/`。
- 文档按 `requirements/design/operations/status/development/records/reports/archive` 分层。
- 代码文件统一命名；详见 文件结构与命名规范。

## 5. 未完成 / 不能声称

1. 六机实测使用显式 UEFI 导入命令。现有批量脚本的 Q35/UEFI 应用路径、生产网络与时钟、跨机故障注入待验证。
2. 生产沙箱未验证：真实 cgroup OOM、seccomp 逐 syscall、跨机 namespace/时钟。
3. 对象存储的生产级 TLS、高可用与故障恢复待验证。
4. 正式实验矩阵待执行。包括匹配编译器和资源的 DOMjudge 对照、在线调度对照、贪心和退火性能比较，以及重复实验的 p50、p95 和波动。
5. Web 浏览器交互/截图、完整 API 契约、CI 未补。
6. 尚未 final commit/push。
