# AlgoOS 集群部署

本文覆盖**本机多进程**、**systemd/VM** 与 **四节点 KVM** 三种部署方式。所有命令从
仓库根目录执行，Python 使用 `uv`。当前 KVM 部署为 control、compile、eval、special
各一台，共四个节点；控制节点计入总数。

## 1. 本机多进程（当前已验证）

### 前置

- Linux + Docker（cgroup v2）
- g++ 16+、CMake/Ninja（`uv tool install cmake ninja` 或 `.venv/bin`）
- Python 3.13+、`uv`
- 可访问的镜像源；本环境使用 `docker.m.daocloud.io`

### 启动

```bash
uv sync
export PATH="$PWD/.venv/bin:$PATH"
cmake -S nodes/workers/public/cpp -B build/cpp -G Ninja -DCMAKE_BUILD_TYPE=RelWithDebInfo
cmake --build build/cpp --parallel "$(nproc --ignore=4)"

# 基础设施：PostgreSQL / Redis / NATS / MinIO
deploy/scripts/local_cluster.sh start
# 浏览器 http://127.0.0.1:8080/
```

`local_cluster.sh` 默认关闭 cgroup/namespace/seccomp；设置
`ALGOOS_FULL_SANDBOX=1` 可在特权 Linux/VM 上开启完整沙箱。S3 默认使用固定 digest 的
MinIO（Chainguard 构建的 AGPLv3 社区版，`RELEASE.2026-11-12T01-15-23Z`）；上游
`minio/minio` 镜像在当前环境被 registry 拒绝，`dl.min.io` 社区二进制返回 410，
因此没有使用上游镜像。`ALGOOS_S3_MODE=moto` 是回退路径，moto 结果只能写成
“S3 兼容测试”，不能写成 MinIO 验证。无论哪种，本机结果都不是生产对象存储、
跨机或持久化验收。`local_cluster.sh` 默认每个角色启动一个节点，加上控制面共四个
节点；需要扩容时用 `ALGOOS_COMPILE_NODES` 等环境变量显式增加。

### 最小验收

```bash
uv run python tests/scenarios/verify_special_flow.py --actor "$USER"
uv run python tests/scenarios/verify_reliability_flow.py --actor "$USER"
uv run pytest -q -m integration
```

## 2. systemd 节点

### 2.1 模块拆分与依赖

| 模块 | 进程 | 依赖 |
|---|---|---|
| API | `algoos-api` | PostgreSQL、MinIO、本地 policy/problems |
| 控制面 | `algoos-control` | PostgreSQL、NATS、MinIO |
| 编译池 | `algoos-compile` + agent | NATS、MinIO、Redis |
| 评测池 | `algoos-eval` + agent | NATS、MinIO、Redis；root/cgroup |
| 特判池 | `algoos-special` + agent | NATS、MinIO、Redis；root/cgroup |

API 和 Control 是独立 unit，可以分开部署；`install_node.sh` 只在控制主机上一起启用。
Worker 节点不需要 PostgreSQL，也不需要共享文件系统；数据通过 MinIO 内容寻址共享。
控制面当前按单活跃实例设计，不要同时运行多个调度循环。API 节点只启用 `algoos-api`，控制节点只启用 `algoos-control`；`install_node.sh` 的 control 角色只是把两者一起启用的便捷方式。逐模块文件清单见 [module_file_manifest.md](module_file_manifest.md)。

当前四节点部署：

| 主机名 | 节点 ID | 服务 |
|---|---|---|
| `control` | `control-01` | `algoos-api`、`algoos-control` |
| `compile` | `compile-01` | `algoos-compile-worker@compile-01`、`algoos-compile-agent@compile-01` |
| `eval` | `eval-01` | `algoos-eval-worker@eval-01`、`algoos-eval-agent@eval-01` |
| `special` | `special-01` | `algoos-special-worker@special-01`、`algoos-special-agent@special-01` |

控制面会以 `control-01` 写入心跳表，因此 `algoos nodes` 显示四个节点；额外的
`compile-02` 等属于可选扩容，不是默认部署。每台 Worker VM 只保留本角色 Agent
需要的 Python 包、`protocol/policy_v1.json` 和本角色二进制，不复制完整仓库。


单元文件在 `nodes/control/systemd/`，环境模板 `deploy/env.example`：

```bash
sudo install -d /etc/algoos /etc/algoos/nodes /var/lib/algoos /var/cache/algoos
sudo cp deploy/env.example /etc/algoos/algoos.env
sudo chown root:algoos /etc/algoos/algoos.env && sudo chmod 0640 /etc/algoos/algoos.env
sudo bash deploy/scripts/install_node.sh --install-only <role>
sudo systemctl daemon-reload
```

按角色启用：

| 节点 | 命令示例 |
|---|---|
| 控制 | `systemctl enable --now algoos-api algoos-control` |
| 编译池 | `systemctl enable --now algoos-compile-worker@compile-01 algoos-compile-agent@compile-01` |
| 评测池 | `systemctl enable --now algoos-eval-worker@eval-01 algoos-eval-agent@eval-01` |
| 特判池 | `systemctl enable --now algoos-special-worker@special-01 algoos-special-agent@special-01` |

`compile-NN`、`eval-NN`、`special-NN` 都是模板单元；把 `%i` 换成节点 ID 即可增加节点。
`install_node.sh` 会根据主机名自动选择 ID，编译/特判 Agent 与 Native Worker 使用同 UID
（Native Socket 为 `0600`）。

节点 Agent 配置在 `/etc/algoos/nodes/<node>.json`，示例：
`deploy/scripts/install_node.sh` 会按 hostname 生成。原生评测/特判 Worker 需要
root/cgroup 权限；对应 Agent 也按 root 运行，因为它们要连接 `0600` 的 Native Socket。
编译 Agent 与编译 Worker 使用普通用户 `algoos` 即可。

## 3. Debian 离线 KVM

使用[离线部署工具](../../deploy/offline/README.md)和[六节点 inventory](../../deploy/inventory/nodes.example.yaml)。control 与 data 单独安装，三个执行池从关机角色母盘克隆。每台 Worker 使用独立 NoCloud seed、磁盘、MAC、IP 和节点 ID。

```bash
deploy/offline/clone-workers.sh eval 2 full
```

预演确认后用 `--apply` 实际创建。完整离线依赖盘、模板首启与 data 持久卷按[实施方案](../design/debian_offline_worker_pools.md)验收。早期 Ubuntu 联网方案保存在[历史记录](../archive/deployment/ubuntu_kvm.md)。

## 4. 健康检查

```bash
deploy/scripts/check_health.sh
uv run algoos doctor
uv run algoos nodes
```

`doctor` 检查 PostgreSQL、S3、NATS、Redis TCP 连通性；`nodes` 读取心跳表，
四节点部署下应看到 `control-01`、`compile-01`、`eval-01`、`special-01`。

## 5. 实验

```bash
uv run python -m experiments.runner --count 12 --actor "$USER"
uv run python -m experiments.simulator.run --profile mixed --count 200
uv run python -m experiments.placement.run
uv run python -m experiments.analysis.report artifacts/experiments/<run>
```

真实集群与模拟数据分别写入 `artifacts/experiments/cluster_*` 与
`simulation_*`，manifest 的 `data_source` 是唯一口径。

## 6. 常见问题

| 现象 | 处理 |
|---|---|
| Docker Hub 拉取超时 | 使用镜像源；`deploy/compose/.env` 支持 `*_IMAGE` 覆盖 |
| MinIO 镜像不可用 | 用 `cgr.dev/chainguard/minio@sha256:9158c67a...`；仅临时调试可 `ALGOOS_S3_MODE=moto`，结果不能标为 MinIO 验证 |
| cgroup 权限不足 | 以 root 或正确委派 cgroup；本地脚本默认关闭完整沙箱 |
| 端口冲突 | 修改 `local_cluster.sh`/Compose 端口；测试 harness 使用随机端口 |
| NATS 重投慢 | 调小 `ALGOOS_EVAL_ACK_WAIT`/`ALGOOS_CONTROL_ACK_WAIT`（秒） |
| 节点失联不重派 | 检查 `ALGOOS_STALE_SECONDS`、`ALGOOS_REAPER_INTERVAL` 与 heartbeat |
| 特判一直 PENDING_SPECIAL | 检查 `special-result-<node>` durable、Redis heartbeat、`session_id` |
| 结果重复 | 以 `judge_id` 幂等；查看 `processed_messages` 与聚合器日志 |

## 7. 安全

- `ALGOOS_API_TOKEN` 非空时 API 要求 Bearer；公网部署再加 TLS/反向代理。
- `/etc/algoos/algoos.env` 不要提交；Compose `.env` 已加入 `.gitignore`。
- 原生评测 Worker 需要 root 才能使用 cgroup/namespace/seccomp；不要把它暴露到公网。
- 特判 checker 来自题包，仍按不可信代码在沙箱中运行。
