# AlgoOS 实现状态

> 更新：2026-11-25
> 分支：`HEAD`
> 结论：**本机分布式闭环通过；四机 KVM 主链路通过；生产隔离/跨机性能实验未完成。**
> 需求来源：[实施总案](../requirements/distributed_implementation_plan.md)、
> [目标 UML/接口](../requirements/next_step.md)。

## 2026-12-04 当前节点目录与存储流程

源码统一放入[节点模块](../../nodes/README.md)，规划源码直接位于 planning。数据访问类与 SQL 迁移位于 nodes/data，控制服务负责提交与结果的业务事务。提交请求、源码与数据库的关系见[代码导读](../design/implementation_logic.md#21-提交接口源码与数据库写入)。

本次重排后 44 项单测、10 项真实集成、3 组 ASan/UBSan CTest 通过。集成逐字节核对了 MinIO 中的四种标准源码以及 PostgreSQL 的语言与哈希字段。[验证记录](../../artifacts/verification/20261204_nodes_layout/manifest.json)

## 2026-12-04 工作区清理

当前文件结构以[目录规范](../development/file_structure.md)为准。真实比赛和安装媒体在 assets，测试与回归资料在 tests。题包转换直接读取压缩包，原有转发模块和联网 Ubuntu 脚本已清理，历史 Markdown 已归档。

清理后 44 项单测、10 项集成回归、3 组 ASan/UBSan CTest 通过。源码、运行配置、锁文件、所需题包和已通过的实验记录保留，构建与下载临时目录在验收后移除。[清理记录](../../artifacts/verification/20261204_workspace_cleanup/manifest.json)

## 2026-12-04 分池与 C/C++ 实施增量

三个池的角色实现、公共模块、独立规划器和打包入口已整理，入口见[执行池导读](../../nodes/workers/README.md)、[规划器导读](../../planning/README.md)和[离线部署工具](../../deploy/offline/README.md)。选手语言限制为 C/C++，API、CLI、网页、Agent 与原生编译器共同识别标准，保留 cpp17 的历史默认入口。

本轮 Python 单测 43 项通过、1 项跳过；10 项真实 PostgreSQL/Redis/NATS/MinIO 集成回归通过，覆盖普通判定、特判、缓存、重复结果、恢复以及四个标准的计划派单。ASan/UBSan 的三组 CTest 通过，其中原生编译测试核对了 24 个标准 profile。991 的 561 对正式测试哈希与 F 的 222 个标准答案已校验。环境实际为 GCC 16.2.1、Python 3.14.10、uv 0.13.7。[本轮验证清单](../../artifacts/verification/20261204_pool_refactor/manifest.json)

离线 VM 首装、依赖盘闭包和批量导入待部署环境验收。逐任务计划已接入 eval，compile/special 的任务使用共享消费者；其池数量与槽位可按规划结果部署。正式性能回放使用 Release Worker；ASan 的 RSS 开销会影响资源判定，调试测试使用单独构建目录。历史四机结果保留在下方表格中。

## 1. 状态总表

| 模块 | 状态 | 说明 |
|---|---|---|
| 协议 v1 | ✅ 本机通过 | 六类消息、严格 JSON、golden/非法 fixture、JSON Schema |
| API / 控制面 | ✅ 本机通过 | 提交、查询、取消、节点、题目、实验、静态页面 |
| 编译 / 评测 / 特判 | ✅ 本机 2/2/2 通过 | 三种角色均为可扩展 Worker 池；特判 `.out` + checker |
| 判定 | ✅ 本机通过 | AC/CE/WA/RE/TLE/SE/CANCELLED；输出超限并入 WA/OUTPUT_LIMIT |
| 取消 / 有序短路 | ✅ 本机 E2E | 测试点收敛到 `CANCELLED`；短路边界按序号 |
| 缓存 / 可靠性 | ✅ 本机 E2E | cache_hit、重复/冲突结果、Agent 重启、reaper、fallback |
| 对象存储 | ✅ 本机 MinIO | 单容器、非生产持久化/TLS/集群验证 |
| 沙箱 | ◐ 单测 | rlimit/namespace/cgroup/seccomp 已接入；真实 OOM/逐 syscall 未验证 |
| 调度 / 实验 | ◐ 小规模 | 五种策略、模拟器、SA 放置；无正式重复矩阵 |
| 部署资产 | ✅ 四机 KVM | control / compile / eval / special 各一台，共四个节点；systemd 部署与跨机主链路已验证 |
| Web / API 契约 / CI | ❌ 未完成 | 页面存在，缺少浏览器验收、契约专项和 CI |
| 最终提交 | ❌ 未做 | 工作区有未提交重构 |

## 2. 已验证证据

| 验证 | 结果 | 证据 |
|---|---|---|
| C++ 核心测试 | 全部通过 | `./build/cpp/algoos-core-tests` |
| Python 单元测试 | 39 passed, 1 skipped | `uv run pytest -q` |
| 静态检查 | 通过 | `uv run ruff check nodes/control/python experiments scripts protocol` |
| 集成测试 | 9 passed（真实 MinIO） | [manifest](../../artifacts/verification/20261124T124057Z_minio_integration/manifest.json) |
| 特判 / 取消 / 短路 E2E | PASSED | [manifest](../../artifacts/verification/20261124T124232Z_special_flow/manifest.json) |
| 缓存 / 重启 / 重派 / fallback E2E | PASSED | [manifest](../../artifacts/verification/20261124T124259Z_reliability_flow/manifest.json) |
| 本机基线 smoke | PASSED | [manifest](../../artifacts/verification/20261116T082019Z_baseline_smoke/manifest.json) |
| 真实集群实验 | 6/6 判定一致 | [manifest](../../artifacts/experiments/20261124T124416Z_cluster_cache_aware/manifest.json) |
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

1. KVM 四节点主链路已执行；`deploy/kvm/provision.sh` 本轮未用于创建 VM，生产网络/时钟/故障注入未验证。
2. 生产沙箱未验证：真实 cgroup OOM、seccomp 逐 syscall、跨机 namespace/时钟。
3. 本机 MinIO 是单容器，不是生产对象存储。
4. 正式实验矩阵未做：需要至少 3 次重复、固定环境、p50/p95/方差和图表。
5. Web 浏览器交互/截图、完整 API 契约、CI 未补。
6. 尚未 final commit/push。
