# AlgoOS 交接说明

## 2026-12-08 自动规划交接

R1补全与R2参考报告／自动部署已在独立本机集群验收。接手先看 [planning用法](../../planning/README.md) 和根目录 [改造进度](../../规划模块改造进度.md)；[最新证据](../../artifacts/verification/20261208T010811Z_automatic_planning/manifest.json)集中保存。R2代码尚未提交，真实SSH／六机迁移、跨机校准、生产隔离及实际评审仍待安排。

日常使用 `deploy.offline.run_planning`。首次准备当前发布版本、数据端点／凭据、SSH权限及目标配置；以后自动生成参考报告并按配置差异部署，无每轮确认。先用 `--report-only` 熟悉报告；不要直接启用合成目标示例。出现失败先看本次planning_report.json和目标事务日志，保持同一cluster身份重跑恢复；不要删除暂停文件／日志来绕过恢复。下方记录保留原时间口径。

## 2026-12-06 职责规划改造交审

**当前：P1–P5本机范围已验收，P6说明与自审材料已整理；Git提交／PR／评审待安排。** control/data位置固定；planning离线分配compile／eval／special职责及配额，control运行时使用cache_aware。旧逐测试点位置计划通过显式legacy模式保留。下方2026-11-25内容作为历史记录保留。

提交前文档已按当前实现对齐，旧方案和历史证据原文保留。最新[文件清单](../../artifacts/verification/20261206T144035Z_planning_review/review_files.json)、[暂存路径清单](../../artifacts/verification/20261206T144035Z_planning_review/commit_paths.txt)及[收尾检查](../../artifacts/verification/20261206T144035Z_planning_review/manifest.json)包含本次补充；下方P5证据继续保留当时的版本指纹。

建议按以下顺序接手：

| 看什么 | 入口 |
| --- | --- |
| 需求、分工与未完成项 | [改造进度](../../规划模块改造进度.md) |
| 输入、评估、贪心与退火规则 | [planning契约](../../planning/role_planning_contract.md)；源码role_model／role_evaluator／role_greedy／role_anneal |
| 配置、逐机启动、名册和回收操作 | [planning用法](../../planning/README.md)；deploy/offline的render／prepare工具，deploy/scripts的安装和Worker入口 |
| control在线边界与实例准入 | nodes/control/python/algoos_control下deployment_mode.py、role_binding.py、scheduler.py |
| 最新结果 | [P5.1离线](../../artifacts/verification/20261206T132904Z_role_offline/manifest.json)、[P5.2本机恢复](../../artifacts/verification/20261206T135950Z_role_recovery/manifest.json) |

接手者先按planning说明复跑离线批次，再复跑本机恢复批次。后者创建独立容器和用户systemd实例，使用可信样例，关闭namespace／seccomp，保留共享及逐任务cgroup；不调用virsh。CSV预测值、本机实测值、旧六机基线分别使用。

提交前检查：

- 按上方最新review_files.json逐项审阅；commit_paths.txt覆盖源码、配套说明与被引用证据，个人报告和模板调整另行处理。
- 一并带上004迁移、更新后的Python运行库、三个Worker和服务模板；旧运行包需重生成。准备机使用完整仓库生成包，目标机使用已安装wheel和该机运行包。
- 保留所有原始证据。发布前核对目标ISA／系统库及编译器；本机的-march=native构建需在实际目标环境重新确认兼容性。
- 建议提交说明：`refactor(planning): plan offline roles and retain online dispatch`，正文附本机验收结果与尚未迁移六机的范围。

仍待完成：新职责方案六机迁移、跨机性能／网络校准、生产隔离和完整故障矩阵、Git提交与评审。本批没有启用目标业务实例。

## 既有交接记录（原文保留）

> 更新：2026-11-25
> 分支：`HEAD`
> 适用对象：接手仓库的开发/运维人员
> 详细验收记录见 [实现状态](implementation_status.md)，部署步骤见 [部署与自测](../../deployment.md)，历史过程见 [开发记录](../records/progress.md)。

## 1. 当前结论

分布式主链路已经在本机多进程环境跑通：

- API → 控制面 → 编译 Worker 池 → 调度器 → 评测 Worker 池 → 聚合器；
- 特判 Worker 池（评测机上传 `.out`，特判机下载并运行出题者 checker）；
- AC / CE / WA / RE / TLE / SE、用户取消、有序短路；
- 缓存命中、重复/冲突结果幂等、Agent 重启重投、失联节点重派、特判 fallback；
- 本机默认 1 个编译、1 个评测、1 个特判节点，加上控制面共四个节点；数量可由环境变量调整；
- PostgreSQL、Redis、NATS JetStream、真实 MinIO 容器；
- 调度策略、离线模拟、模拟退火放置和实验运行器；
- 四台 KVM 虚拟机（control / compile / eval / special 各一台）systemd 部署和跨机主链路。

**未完成**：生产沙箱（真实 cgroup OOM、seccomp 逐 syscall）、跨机故障注入、
正式重复实验矩阵、Web 浏览器验收、CI、最终 commit/push。

## 2. 目录入口

```text
README.md                         项目总览、快速开始、结构索引
nodes/workers/public/cpp/                              C++23 执行内核、沙箱、Worker 服务、核心测试
nodes/control/python/                           Python 包、Agent、API、CLI、Web、测试
protocol/                         策略、JSON Schema、golden、非法 fixture
nodes/data/migrations/                       PostgreSQL 迁移
deploy/                           Compose、systemd、cloud-init、inventory、KVM、脚本
experiments/                      集群实验、模拟器、SA 放置、分析
problems/                         题目包
tests/fixtures/submissions/                         验证程序
scripts/                          verification 脚本
artifacts/verification/           当前通过的本机验收证据
artifacts/experiments/            当前实验数据
docs/                             需求、设计、运维、状态、记录、报告、归档
```

完整树与命名规范见 [文件结构与命名规范](../development/file_structure.md)。

## 3. 快速验收

前置：Linux、g++ 16+、CMake/Ninja、Docker、Python 3.13+、`uv`。

```bash
uv sync
export PATH="$PWD/.venv/bin:$PATH"
cmake -S nodes/workers/public/cpp -B build/cpp -G Ninja -DCMAKE_BUILD_TYPE=RelWithDebInfo
cmake --build build/cpp --parallel "$(nproc --ignore=4)"

./build/cpp/algoos-core-tests
uv run pytest -q
uv run ruff check nodes/control/python experiments scripts protocol
```

真实本机集群：

```bash
cp deploy/compose/.env.example deploy/compose/.env
deploy/scripts/local_cluster.sh start
uv run algoos doctor
uv run algoos import-problems
uv run algoos submit --problem a_plus_b --file tests/fixtures/submissions/a_plus_b.cpp
deploy/scripts/local_cluster.sh stop
```

完整集成测试（会启动 PostgreSQL / Redis / NATS / MinIO 容器）：

```bash
uv run pytest -q -m integration
```

## 4. 当前证据

| 内容 | 证据 |
|---|---|
| 本机基线 smoke（主要判定、双节点） | [20261116T082019Z_baseline_smoke](../../artifacts/verification/20261116T082019Z_baseline_smoke/manifest.json) |
| 特判 / 取消 / 有序短路 | [20261124T124232Z_special_flow](../../artifacts/verification/20261124T124232Z_special_flow/manifest.json) |
| 缓存 / 重复结果 / 重启 / 重派 / fallback | [20261124T124259Z_reliability_flow](../../artifacts/verification/20261124T124259Z_reliability_flow/manifest.json) |
| 9 条集成测试（真实 MinIO） | [20261124T124057Z_minio_integration](../../artifacts/verification/20261124T124057Z_minio_integration/manifest.json) |
| 本机真实集群实验（6 条轨迹） | [20261124T124416Z_cluster_cache_aware](../../artifacts/experiments/20261124T124416Z_cluster_cache_aware/manifest.json) |
| 四机 KVM 部署（四节点、跨机 AC/CE/WA/特判） | 2026-11-25 实测；`algoos nodes` 显示 control-01 / compile-01 / eval-01 / special-01 |

## 5. 仍然不能声称

1. KVM 四节点已部署并验证主链路；生产网络、时钟同步、故障注入和跨机性能未验证。
2. 生产级隔离：本机脚本默认关闭 cgroup/namespace/seccomp；C++ 单测只覆盖部分沙箱行为。
3. 真实 cgroup OOM、seccomp 逐 syscall、跨机网络/时钟已验证：均未做。
4. 生产 MinIO 集群：本机是单容器、非持久化/非 TLS 验证。
5. 正式性能结论：目前只有一条 6 记录本机轨迹，没有 3 次以上重复、分位数和方差。
6. Web 浏览器交互、完整 API 契约、CI：未补。

## 6. 常见坑

- **MinIO 镜像**：使用 `cgr.dev/chainguard/minio@sha256:9158c67a...`（Chainguard 构建的
  AGPLv3 社区版）。上游 `minio/minio` 在当前环境被 registry 拒绝，`dl.min.io` 社区
  二进制返回 410；`aistor` 二进制无 license 会拒绝 S3 操作。
- **moto 回退**：`ALGOOS_S3_MODE=moto` / `ALGOOS_TEST_S3=moto` 只用于无法拉取 MinIO
  的环境；moto 结果不能写成 MinIO 验证。
- **生成文件**：测试打包 `*.zip`、构建目录、缓存目录不入库；运行结束后清理 `/work`。
- **未提交工作区**：交接时先看 `git status`；当前分支仍有大量重构改动未提交。
