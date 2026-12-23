# 文件结构与命名规范

> 本文件是仓库结构的唯一约定。新增、移动或删除文件前先读这里；
> 结构与规范不一致时，以本文件为准并同步更新本文件。

## 1. 顶层结构

```text
AlgoOS/
├── nodes/
│   ├── control/
│   │   ├── python/                algoos_api、algoos_cli、algoos_control、algoos_algorithms、algoos_web
│   │   └── systemd/               API 与控制服务单元
│   ├── data/
│   │   ├── python/algoos_data/    Database、ObjectStore、Broker
│   │   ├── migrations/            SQL 表结构与迁移
│   │   └── deploy/                data VM 的 Compose 与配置样例
│   └── workers/
│       ├── public/
│       │   ├── cpp/               共用沙箱、协议、比较器与 socket
│       │   └── python/            algoos_nodes、algoos_config、algoos_protocol
│       ├── compile/               cpp/、agent/、config/、systemd/
│       ├── eval/                  cpp/、agent/、config/、systemd/
│       └── special/               cpp/、agent/、config/、systemd/
├── planning/                      模型、贪心、退火、独立 CMake、测试和示例
├── tests/                         python/、native/、support/、fixtures/、scenarios/
├── assets/                        os/ 安装介质与 contests/ 比赛归档
├── protocol/                      跨语言契约、编译 profile、Schema、fixture
├── deploy/                        离线 KVM、inventory 和开发工具
├── experiments/                   回放、模拟、放置对照和分析
├── artifacts/                     验证与实验记录
├── docs/                          设计、运维、状态、报告与历史文档
├── CMakeLists.txt                 统一构建入口，Worker 输出 build/cpp
├── pyproject.toml / uv.lock        统一 Python 多包构建与锁文件
└── README.md / deployment.md / report.md
```

## 2. 命名规范

### 2.1 目录

- 全部小写，使用名词；多个单词用 `_`：`algoos_control`、`cloud-init` 是外部约定例外。
- 不建立 `misc/`、`temp/`、`new/`、`old/`、`stageN/`、`n1_n2/` 这类临时目录。
- 历史内容只进 `docs/archive/<topic>/`；代码不保留“旧版本副本”。
- 运行产物只进 `/work`、`/tmp` 或 `artifacts/`；不入库的内容必须写入 `.gitignore`。

### 2.2 Python

- 包：`algoos_<domain>`；模块：`snake_case`，名字必须说明职责。
- 每池的 `agent.py` 由包名表达角色，其他模块禁止 `common.py`、`utils.py`、`misc.py`、`helpers.py`、`text.py`、`service.py`、
  `state.py`、`ipc.py` 这类泛名。已有文件按职责重命名：
  - `agent_base.py`：Agent 公共基类；
  - `native_client.py`：原生 Worker Unix Socket 客户端；
  - `normalization.py`：输出归一化；
  - `control_service.py`：控制面常驻循环；
  - `submission_state.py`：提交状态机；
  - `local_cluster.py`：真实本机集群测试夹具。
- 测试：`test_<subject>.py`；单元测试放 `tests/python/`，集成测试放 `tests/python/integration/`。
- 验证脚本：`tests/scenarios/verify_<flow>.py`，文件名描述被验证的流程，不使用 `step4/step5`。

### 2.3 C++

- 源文件/头文件：`snake_case.cpp`、`snake_case.hpp`；类名 `PascalCase`。
- 可执行文件：`algoos-<role>`（kebab-case），例如 `algoos-compile`、`algoos-eval`、
  `algoos-special`；核心测试可执行文件 `algoos-core-tests`。
- 角色入口源文件放在各池的 `cpp/main.cpp`，角色 CMake 映射到对应可执行文件名。
- 命名避免：`server.cpp`、`utils.cpp`、`misc.cpp`。当前 Unix Socket 服务端为
  `socket_server.cpp`。

### 2.4 节点与服务

- Worker 节点 ID：`<role>-NN`，例如 `compile-01`、`eval-03`、`special-02`；
  `compile`/`eval`/`special` 都是可扩展池，不设固定台数。
- 职责规划v2实例使用`<role>-m<机器序号>`，与machine_id分开；同机可有多个执行角色实例。沿用规划输出的ID，Socket、目录和槽位文件均逐实例命名。
- systemd 模板：`algoos-compile-worker@<node>.service`、`algoos-eval-worker@<node>.service`、
  `algoos-special-worker@<node>.service`，Agent 单元同理。
- 本机 `local_cluster.sh` 用 `ALGOOS_COMPILE_NODES`、`ALGOOS_EVAL_NODES`、
  `ALGOOS_SPECIAL_NODES` 控制数量；默认 1/1/1，加上控制面共四个节点。
- 评测节点必须能被调度器通过心跳发现；编译/特判节点通过共享 durable 消费任务。

### 2.5 Shell

- 动作脚本：`verb_object.sh`，例如 `check_health.sh`、`install_node.sh`、
  `reset_local_cluster.sh`。
- `deploy/scripts/local_cluster.sh` 是集群启停的唯一操作入口（`start|stop|status|logs|clean`），
  作为开发集群多动作入口保留名词命名。离线 KVM 的入口为 `deploy/offline/`。

### 2.6 文档

- 文件名：小写 `snake_case.md`；`README.md` 是通用例外。
- 分区：
  - `docs/requirements/`：目标、计划、验收标准；
  - `docs/design/`：当前架构；
  - `docs/operations/`：当前部署/运维；
  - `docs/status/`：实现状态与交接；
  - `docs/development/`：命名与结构规范；
  - `docs/records/`：开发记录、笔记；
  - `docs/reports/`：课程报告、PPT、模板；
  - `docs/archive/`：冻结历史，不再更新。
- 文档标题（一级标题）写清“本文是什么”，不使用 `n1/n2/stage`、`TODO`、`杂项` 作为标题。
- 归档文档保留原文，但链接统一指向新路径；已删除的旧代码链接改成纯文本说明。

### 2.7 证据与实验

- 目录：`YYYYMMDDTHHMMSSZ_<scope>`，UTC 时间；scope 用小写 `snake_case`。
- 验收证据：`artifacts/verification/<timestamp>_<flow>/`，必须含 `manifest.json`。
- 实验输出：`artifacts/experiments/<timestamp>_<kind>_<strategy>/`，必须含 `manifest.json`，
  且 `data_source=cluster|simulation` 是唯一口径。
- 禁止只用随机 hash 作为目录名（如 `n1_ac_9c1bf7fe479d`）；禁止把一次运行的临时
  `refactor_step4_<hash>` 直接留在 `artifacts/system/`。
- 当前保留的证据：
  - `artifacts/verification/20261116T082019Z_baseline_smoke/`
  - `artifacts/verification/20261124T124232Z_special_flow/`
  - `artifacts/verification/20261124T124259Z_reliability_flow/`
  - `artifacts/verification/20261124T124057Z_minio_integration/`
  - `artifacts/experiments/20261124T124432Z_placement_sa/`
  - `artifacts/experiments/20261124T124432Z_simulation_mixed/`
  - `artifacts/experiments/20261124T124416Z_cluster_cache_aware/`

### 2.8 题目与样例

- 题目目录：`tests/fixtures/problems/<problem_id>/`，`problem_id` 小写 `snake_case`。
- 测试点：`tests/NN.in`、`tests/NN.out`，编号从 01 开始；不再混用 `1.in` 与 `01.in`。
- 样例源码：`tests/fixtures/submissions/<name>.cpp`，名字表达用例目的（`compile_error.cpp`、
  `time_limit.cpp`），不使用 `a.cpp`、`test2.cpp`。

## 3. 删除与清理规则

- 测试打包 `*.zip`、构建产物、缓存、`work/`、`__pycache__`、`.pytest_cache`、
  `.ruff_cache` 不入库；`.gitignore` 已覆盖。
- 一次任务结束后删除 `/work`、临时 zip 和失败/重复 evidence；只保留通过且被文档引用的证据。
- 旧实现不保留双份代码；删除前确认没有构建/测试/文档引用，删除后在
  [实现状态](../status/implementation_status.md) 记录。
- 任何目录移动/重命名后运行 `python -m pytest -q`、`ruff check` 和本地链接检查。

## 4. 新增文件的放置决策

1. 是运行时代码？放 `nodes/control/`、`nodes/data/` 或 `nodes/workers/<role>/` 对应的语言目录。
2. 是构建/部署资产？放 `deploy/` 对应子目录。
3. 是验证场景？放 `tests/scenarios/verify_<flow>.py`；可重复测试放 `tests/python/`。
4. 是实验？放 `experiments/<kind>/`，输出放 `artifacts/experiments/`。
5. 是文档？按第 2.6 节分区；历史内容进 `docs/archive/`。
6. 是证据？放 `artifacts/verification/` 或 `artifacts/experiments/`，必须带 manifest。

2026-12-04 清理约定：运行生成物使用 `build/`、`work/` 或临时目录，验收后清理。比赛数据以 `assets/contests/` 中的压缩包为主，避免将数千个展开测试点留在源码树。旧联网 Ubuntu 部署脚本和内部 Agent 转发模块已移除。

2026-12-06 职责配置接口：准备机转换工具为`deploy/offline/render_role_config.py`，机器映射Schema和合成示例放`deploy/inventory/role_machine_inventory.schema.json`、`role_machines.example.json`。可重复测试为`tests/python/test_role_configuration.py`，验收入口为`tests/scenarios/verify_role_configuration.py`；预览产物放work/、/tmp或带manifest的验收证据目录。

2026-12-06 P4.2：运行包准备入口为`deploy/offline/prepare_role_runtime.py`，应用入口为`deploy/scripts/install_role_runtime.py`，Worker包装器为`deploy/scripts/run_role_worker.py`；共用限额／委派逻辑在`algoos_nodes/resource_runtime.py`。测试与隔离验收分别为`tests/python/test_role_runtime.py`、`tests/scenarios/verify_role_runtime.py`；probe_agent仅为验收进程，不连接业务服务。

2026-12-06 P4.3：`deploy/offline/prepare_role_control.py`汇总职责名册；control的模式边界与身份准入分别放`deployment_mode.py`、`role_binding.py`。节点容量字段由`nodes/data/migrations/004_role_admission.sql`迁移；可重复测试为`tests/python/test_role_admission.py`，本机真实链路入口为`tests/scenarios/verify_role_flow.py`，共用夹具为`tests/support/algoos_testing/role_cluster.py`。当前只完成本机隔离接入，真实六机迁移继续保留待办。

2026-12-06 P5.1：离线统一验收入口为`tests/scenarios/verify_role_offline.py`，control运行包组合的回归放`tests/python/test_role_control_configuration.py`。证据以manifest／CSV为入口；生成配置合并保存在各组configuration.json中，保留文件路径、哈希与原始文本，避免大量重复文件。

2026-12-06 P5.2：本机恢复入口为`tests/scenarios/verify_role_recovery.py`；停机回收和进程锁复用`algoos_nodes/resource_runtime.py`及`deploy/scripts/run_role_worker.py`，保护性测试放`tests/python/test_role_recovery.py`，中断样例为`tests/fixtures/submissions/recovery_sleep.cpp`。P6交审说明集中在`docs/status/handoff.md`，不另建交接文档。

2026-12-07 R1：准备机自动规划入口为`deploy/offline/plan_roles.py`，补全逻辑在`planning_defaults.py`，版本化策略为`planning/defaults_policy.json`；单测和批次分别为`tests/python/test_planning_defaults.py`、`tests/scenarios/verify_planning_defaults.py`。结果归入独立运行子目录，R2报告和自动部署待后续实现。

2026-12-08 R2：日常入口为 `deploy/offline/run_planning.py`，参考报告由 `planning_report.py` 从JSON生成，部署编排在 `automatic_deployment.py`，目标端事务执行器为 `deploy/scripts/role_deployment.py`；首次配置参考 `deploy/inventory/automatic_deployment.example.json`。单测、独立真实链路分别为 `tests/python/test_automatic_planning.py`、`tests/scenarios/verify_automatic_planning.py`；默认策略和R1内层入口继续保留。用法统一看 [planning说明](../../planning/README.md)，进度集中在根目录改造进度。
