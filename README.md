# AlgoOS

AlgoOS 是面向算法竞赛的分布式评测系统，用于研究编译、评测和特判分池后，资源配额、缓存与调度策略如何影响判题吞吐和延迟。系统接收 C/C++ 提交，由 Python 服务协调任务，由 C++ Worker 编译、运行和判定代码。

## 职责规划改造（2026-12-06）

planning现已在部署前依据机器资源和题目／负载特征规划compile、eval、special职责与配额，支持多职责共机；control/data位置固定，control在运行时执行cache_aware贪心。新流程使用v2职责方案及实例名册，旧任务位置计划仅在显式legacy模式启用。

离线规划、配置转换、本机多实例链路与恢复已验证；P6说明和自审材料已整理，Git交审待安排。真实六机迁移、跨机校准及生产隔离验收仍待完成。[改造进度](规划模块改造进度.md) · [复现入口](planning/README.md) · [交审指引](docs/status/handoff.md)

## 自动规划与部署（2026-12-08）

统一入口 `deploy.offline.run_planning` 已串联自动补全、职责规划、参考报告和自动部署；目标配置完成一次后，每轮无需人工审批。配置未变则沿用服务，需切换时先排空任务，失败自动回退。报告同时给出模型预测、实际应用状态和原始证据。本机独立集群已验收，真实SSH／六机迁移仍待执行。[用法与首次配置](planning/README.md#统一入口报告与自动部署r22026-12-08) · [报告样例](artifacts/verification/20261208T010811Z_automatic_planning/sample_planning_report.md)

## 当前验收状态

**2026-12-13 性能进度**　本轮完成自适应预取和 control 进程内并行写库。16 槽本机 A+B 对照每轮 912 点，默认配置耗时中位数从 F18 的 1.673 秒降至 1.431 秒，下降 14.47%。双写入在该负载下较慢，默认保持单写入。双槽完整沙箱 CF991 W100 单对实测，周转 p95 从 3.615 秒变为 2.435 秒。两版均为 100 AC、7,585 点。云端和 DOMjudge 仍待同环境对照。[优化与部署](性能改进进度.md#第五轮自适应预取与并行写库2026-12-13) · [实测汇总](artifacts/verification/20261213_adaptive_control/results.json) · [16 vCPU 试点复盘](docs/operations/server_pilot_16vcpu_retrospective.md)

以下保留 2026-12-05 的改造前六机基线，其中“离线计划派单”对应旧逐测试点位置计划。

截至 2026-12-05，已从 Debian 基础机 `initial` 制作五类角色模板，并在 `algoos-lab` 隔离网络上运行六台 KVM 来宾。data 具有独立持久盘，两个 eval 节点均执行过实际测试点。[现阶段成果](docs/status/implementation_status.md) · [离线部署手册](deploy/offline/README.md)

| 验证项 | 实测结果 |
|---|---|
| 六机跨机判题 | C17、C++17 的 6 个用例全部符合预期，覆盖普通 AC/WA/CE 和特判 AC/WA |
| 数据持久化 | 重启 data 后可查询原判定，MinIO 源码的 SHA-256 与提交记录一致 |
| Codeforces 991 回放 | 100 条全部结束，99 AC、1 CE，两台 eval 共完成 7,509 个测试点 |
| 离线计划派单 | 贪心与退火各跑通 1 份真实提交，4 个测试点均落到计划指定节点，无回退 |

回放加速 100 倍，两台 eval 各 1 槽。整批从首条接收到末条结束耗时 1,527.601 秒，单条提交到终态的中位数为 812.330 秒。该窗口均为 C++，唯一的 CE 来自 GCC 14.2 的目标选项不匹配。同一来宾工具链的 C23 配置测试也未通过。在线策略、离线规划和 DOMjudge 的正式性能对照，以及完整的生产隔离验收仍待开展。[实验记录](artifacts/verification/20261205_kvm_cluster/README.md) · [数据汇总](artifacts/verification/20261205_kvm_cluster/replay-100-summary.json)

2026-12-11，DOMjudge 9.0.1 已在两台 Debian KVM 来宾上完成部署验收。domserver 与 MariaDB 同机，另一台 judgehost 开一个判题进程。CF991 开场 10 份提交全部 AC，共执行 760 点，重启后旧数据可查且能接收新提交。[两机部署手册](domjudge/deployment.md) · [本轮验收清单](artifacts/verification/20261211T061243Z_domjudge_deployment/manifest.json)

16 vCPU / 32 GiB 试点已完成端到端演习，验证部署、判题、采集、混合机型、规划部署与恢复。80 vCPU / 198 GiB 正式实验用 5,000 份真实 C/C++ 提交比较 AlgoOS 的 1、2、4、8 台执行机以及 DOMjudge 的 1、4、8 台 judgehost，单独测量 8、16、32、56 执行 vCPU 的扩容曲线和混合规格下的规划收益。10,000 份长跑覆盖同构和异构配置。正式机地址待提供，上架后直接执行 main-01-A1。已准备[正式矩阵](experiments/profiles/server80.json)与[单轮入口](experiments/runner/server80.py)。[80 vCPU 正式总案](docs/operations/server_experiment_80vcpu.md) · [16 vCPU 演习手册](docs/operations/server_pilot_16vcpu.md) · [试点问题与复盘](docs/operations/server_pilot_16vcpu_retrospective.md)

## 进入已部署集群

在 KVM 宿主查看域状态并接入控制机串口。按回车后使用来宾账号登录，按 Ctrl+] 退出串口。

```bash
virsh -c qemu:///system list --all
virsh -c qemu:///system console control
```

在 control 来宾的管理员 shell 检查服务和数据端点，并通过 CLI 查看心跳和一条已验收的提交。部署配置中的 token 会由 CLI 读取。

```bash
systemctl status algoos-api algoos-control --no-pager
set -a
source /etc/algoos/algoos.env
set +a
/opt/algoos/.venv/bin/algoos doctor
/opt/algoos/.venv/bin/algoos nodes
/opt/algoos/.venv/bin/algoos status 15c073c1-93d5-471e-85fa-8ccba6905372
```

API 位于 `10.77.0.10:8080`，健康检查、Web 首页和 Swagger 的路径分别为 `/healthz`、`/` 和 `/docs`。受保护的接口可通过 CLI 或 Swagger 调用，HTTP 请求头使用 `Authorization: Bearer <ALGOOS_API_TOKEN>`。

隔离网桥默认无宿主 IP。需要从外部电脑打开 Swagger 时，可由宿主管理员在确认 `10.77.0.254` 空闲后，临时为网桥添加管理地址。

```bash
# 在 KVM 宿主执行
ip address add 10.77.0.254/16 dev virbr-alab

# 在自己的电脑执行，替换 HOST_USER 和 HOST
ssh -N -L 127.0.0.1:18080:10.77.0.10:8080 HOST_USER@HOST
```

保持隧道打开，访问 `http://127.0.0.1:18080/docs`。用完关闭隧道，再由管理员在宿主执行 `ip address del 10.77.0.254/16 dev virbr-alab` 移除刚添加的地址。

## 架构

```mermaid
flowchart LR
    U[用户或回放器] --> API[control · API]
    API --> PG[(data · PostgreSQL)]
    API --> S3[(data · MinIO)]
    CTRL[control · 控制服务] <--> PG
    CTRL <--> MQ[(data · NATS JetStream)]
    MQ <--> C[compile-01]
    MQ <--> E1[eval-01]
    MQ <--> E2[eval-02]
    MQ <--> SP[special-01]
    C <--> S3
    E1 <--> S3
    E2 <--> S3
    SP <--> S3
```

API 将源码按哈希写入 MinIO，并在 PostgreSQL 事务中登记提交、编译任务和 outbox 消息。控制服务将任务发布到 NATS，编译池生成可执行文件，调度器按策略向评测节点派发测试点。Worker 向 Redis 写入心跳。特判任务由 checker 处理评测节点生成的输出。控制服务聚合判定、处理有序短路，并将终态写回 PostgreSQL。[实现与持久化流程](docs/design/implementation_logic.md)

| 来宾 | 实验地址 | 运行内容 |
|---|---|---|
| `control` | `10.77.0.10` | API、调度、聚合、规划与回放 |
| `data` | `10.77.0.20` | PostgreSQL、Redis、NATS JetStream、MinIO |
| `compile-01` | `10.77.1.1` | C/C++ 编译 |
| `eval-01`、`eval-02` | `10.77.2.1`、`10.77.2.2` | 测试点执行与普通答案比较 |
| `special-01` | `10.77.3.1` | 特判 checker |

## 目录

```text
nodes/
  control/           API、CLI、Web、调度、聚合和控制服务单元
  data/              数据访问客户端、SQL 迁移、data 服务配置
  workers/
    public/          共用 C++ 内核、Agent、配置和协议
    compile/         编译池
    eval/            评测池
    special/         特判池
planning/            独立贪心、退火和池规划程序
tests/               自动化测试、回归资料和验收场景
assets/              安装介质与压缩比赛资料
protocol/            编译 profile 与跨节点契约
deploy/              离线 KVM 和开发部署工具
experiments/         远程回放、仿真与分析
artifacts/           实验与验收记录
docs/                设计、运维、报告与历史记录
```

完整文件树、命名规则和验收记录位置见 [文件结构与命名规范](docs/development/file_structure.md)。

## 快速开始

在本机开发环境准备 Linux、GCC 16+、Python 3.13+、uv、Docker 与 Compose，以及 json-c、libseccomp 开发包。CMake 3.28+ 和 Ninja 可由 `uv sync` 安装到项目环境。

```bash
uv sync
export PATH="$PWD/.venv/bin:$PATH"

cmake -S . -B build -G Ninja -DCMAKE_BUILD_TYPE=RelWithDebInfo
cmake --build build --parallel "$(nproc --ignore=4)"
uv run pytest -q

cmake -S . -B build-asan -G Ninja -DALGOOS_SANITIZE=ON -DCMAKE_BUILD_TYPE=Debug
cmake --build build-asan --parallel "$(nproc --ignore=4)"
ctest --test-dir build-asan --output-on-failure
```

命名空间和 cgroup 用例需要具备相应权限的 Linux 环境。涉及判题性能和内存上限的本机集成使用 `build/cpp/` 下的常规构建。集成环境与测试入口见 [测试说明](tests/README.md)。

### 本机常驻集群

```bash
test -e deploy/compose/.env || cp deploy/compose/.env.example deploy/compose/.env
deploy/scripts/local_cluster.sh start

uv run algoos doctor
uv run algoos nodes
```

运行期间可打开 `http://127.0.0.1:8080/`，完成后运行 `deploy/scripts/local_cluster.sh stop`。本机脚本默认关闭 cgroup、namespace 和 seccomp，具备相关权限时可用 `ALGOOS_FULL_SANDBOX=1` 开启完整沙箱。[部署与自测指南](deployment.md)

### CLI

```bash
uv run algoos import-problems
uv run algoos submit --problem a_plus_b --language c17 --file tests/fixtures/submissions/a_plus_b.c
uv run algoos submit --problem a_plus_b --language cpp17 --file tests/fixtures/submissions/a_plus_b.cpp
uv run algoos problems
```

提交返回 `file_id`，可以用 `uv run algoos status FILE_ID` 查询或用 `uv run algoos cancel FILE_ID` 取消。

## 实验

### 真实回放数据与结果

| 内容 | 部署或原始位置 | 仓库入口 |
|---|---|---|
| CF 991 题包和选手源码 | `assets/contests/codeforces991/`，实验时挂载于 `control:/mnt/cf/codeforces991/` | [题包](assets/contests/codeforces991/problems.zip) · [源码](assets/contests/codeforces991/sources.zip) · [题目清单](assets/contests/codeforces991/problems.json) |
| 已导入的评测题包 | `control:/var/lib/algoos/cf991/problems/` | [转换工具](experiments/runner/prepare_codeforces.py) |
| 原始回放事件与逐条终态 | `control:/var/lib/algoos/cf991/` | [原始事件](artifacts/verification/20261205_kvm_cluster/replay-100.jsonl) · [逐条终态](artifacts/verification/20261205_kvm_cluster/replay-100-terminal.jsonl) |
| 贪心和退火派单结果 | `control:/var/lib/algoos/plan-smoke/` | [计划验证记录](artifacts/verification/20261205_kvm_cluster/plan-smoke.json) |

### 本机运行器与模拟

```bash
# 真实本机集群固定轨迹
uv run python -m experiments.runner --count 12 --actor "$USER"

# 离线离散事件模拟
uv run python -m experiments.simulator.run --profile mixed --count 200 --nodes 2

# 模拟退火副本放置
uv run python -m experiments.placement.run

# 当前统一入口：报告预览；完成一次性目标配置后去掉--report-only自动部署
uv run python -m deploy.offline.run_planning --report-only \
  --input planning/examples/role_input_partial.json \
  --planner build/planning/algoos-plan --output work/planning/auto

# 严格C++入口（完整输入、诊断与复现）
# 当前职责规划：部署前生成机器职责和资源配额
mkdir -p work/planning
build/planning/algoos-plan roles-greedy \
  --input planning/examples/role_input_evaluation.json \
  --report work/planning/greedy_comparison.json > work/planning/deployment_plan.json

# 旧任务位置计划（历史对照；导入 control 须显式启用 legacy）
# 用独立 C++ 规划器输出可导入 control 的计划
build/planning/algoos-plan greedy --input planning/example.json --json > plan.json
```

当前职责方案经配置转换、逐机运行包和control名册接入，步骤见[planning用法](planning/README.md)。上面的experiments.simulator与experiments.placement保留独立仿真／副本放置实验；新职责规划固定运行时cache_aware，其他在线策略的对照使用显式legacy模式。

本机运行器和离散事件模拟器用 `manifest.json` 中的 `data_source` 记录采集方式。固定负载、在线策略与退火参数见 [实验配置](experiments/profiles)，集群计划输入与生效方式见 [规划器文档](planning/README.md)。

## 部署

- **Debian 离线 KVM**。用宿主 VNC 安装 `initial`，启用并验证串口后，制作五种关机角色模板，再复制六台实例。正式实例使用静态地址和独立磁盘，接入 `algoos-lab`。本轮用显式 Q35/UEFI 命令导入实例。[部署手册](deploy/offline/README.md) · [隔离网络](deploy/offline/network.xml) · [节点清单](deploy/inventory/nodes.example.yaml)
- **本机多进程开发**。用 Compose 启动数据服务，由脚本运行 API、控制服务和三个 Worker 池。[启动脚本](deploy/scripts/local_cluster.sh) · [本机自测流程](deployment.md)
- **历史四机部署**。早期 Ubuntu systemd 部署保留在历史文档。[Ubuntu KVM 记录](docs/archive/deployment/ubuntu_kvm.md)

## 文档索引

- [完整文档索引](docs/README.md)
- [部署与自测](deployment.md)
- [需求与目标](docs/requirements)
- [架构设计](docs/design/distributed_architecture.md)
- [实现逻辑与代码导读](docs/design/implementation_logic.md)
- [部署运维](docs/operations/cluster_deployment.md)
- [模块文件清单](docs/operations/module_file_manifest.md)
- [实现状态](docs/status/implementation_status.md)
- [交接说明](docs/status/handoff.md)
- [阶段报告](report.md)
- [文件结构与命名](docs/development/file_structure.md)
- [开发记录](docs/records/progress.md)
- [历史归档](docs/archive)

## 提交与验证规范

- 提交采用 Conventional Commits，附实际命令与证据。
- 将运行证据保存到 `artifacts/verification/` 或 `artifacts/experiments/`，模拟结果标记 `data_source=simulation`。
- 将临时打包文件、构建产物、缓存和运行目录放在版本控制之外。
