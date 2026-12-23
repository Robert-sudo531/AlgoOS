# AlgoOS 部署与自测指南

> 2026-12-06职责规划接入：新部署先生成职责方案、逐机运行包和control名册，再启用roles模式；control固定cache_aware，旧位置表需显式legacy模式。本机恢复验收已通过，六机迁移尚未执行。配置与停机回收命令统一见[planning说明](planning/README.md)，发布前核对[交审清单](docs/status/handoff.md)。下方旧部署记录保留作基线。

正式集群部署采用[Debian 离线 KVM 流程](#3-debian-离线-kvm-集群)。开发期间可按[本机单机多进程](#1-本机单机多进程推荐先做)验证消息与判定链路。

> **验证边界**：本机模式会启动真实 PostgreSQL、Redis、NATS、MinIO 容器和原生 C++
> Worker，但默认关闭 cgroup/namespace/seccomp。它不是生产隔离验证。2026-11-25 已在
> 四台 KVM 虚拟机（control / compile / eval / special 各一台，共四个节点）上完成
> systemd 部署、跨机 AC/CE/WA/特判链路验证；生产隔离和正式性能实验仍未完成。

## 0. 选择部署方式

| 方式 | 适用场景 | 是否需要 Docker | 当前验证状态 |
|---|---|---|---|
| 本机多进程 | 开发、演示、集成测试 | 是 | 已实测 |
| systemd 多机 | 真实多节点试部署 | 控制面/基础设施可用 Docker，Worker 节点不需要 | 四机 systemd 已实测 |
| Debian 离线 KVM 六节点 | 正式分布式实验 | data 来宾内承载容器 | 已完成六机部署与跨机判题，见[离线部署入口](deploy/offline/README.md) |

---

## 1. 本机单机多进程（推荐先做）

### 1.1 前置条件

需要 Linux x86_64、Docker、g++ 16+、CMake/Ninja、Python 3.13+、`uv`。

```bash
uname -m
g++ --version
docker version
uv --version
```

Docker 未启动时：

```bash
sudo systemctl enable --now docker
sudo usermod -aG docker "$USER"
# 重新登录后生效
```

构建工具可选：

```bash
# Arch 示例；其他发行版用对应包管理器
sudo pacman -S --needed base-devel cmake ninja nodes/control/python uv docker
```

### 1.2 准备配置

```bash
cd /path/to/AlgoOS

# 首次部署；已有 .env 时不要覆盖
cp -n deploy/compose/.env.example deploy/compose/.env

# 查看镜像与凭据
sed -n '1,20p' deploy/compose/.env
```

默认使用：

- PostgreSQL：`algoos` / `algoos`，库 `algoos`
- MinIO：`algoos` / `algoos-secret`
- MinIO 镜像：`cgr.dev/chainguard/minio@sha256:9158c67a...`

如果修改了 `.env` 里的用户名/密码/端口，需要同时导出对应的 `ALGOOS_DB_DSN`、
`ALGOOS_S3_ACCESS_KEY`、`ALGOOS_S3_SECRET_KEY`、`ALGOOS_REDIS_URL` 等变量再运行
`algoos` 命令；否则 CLI/测试会使用默认的本机地址。

当前环境 Docker Hub 的 `minio/minio` 镜像不可用，使用上述 Chainguard 构建的
AGPLv3 社区版；它不是 `minio/minio` 上游官方镜像，也不是生产 MinIO 集群验证。
如果镜像源不可达，可改 `POSTGRES_IMAGE`、`REDIS_IMAGE`、`NATS_IMAGE`、`MINIO_IMAGE`；
MinIO 完全不可用时，临时调试可：

```bash
export ALGOOS_S3_MODE=moto   # 只做 S3 兼容测试，不能写成 MinIO 验证
```

### 1.3 安装 Python 依赖并构建 C++

```bash
uv sync
export PATH="$PWD/.venv/bin:$PATH"

cmake -S nodes/workers/public/cpp -B build/cpp -G Ninja -DCMAKE_BUILD_TYPE=RelWithDebInfo
cmake --build build/cpp --parallel "$(nproc --ignore=4)"

./build/cpp/algoos-core-tests
```

### 1.4 启动集群

```bash
deploy/scripts/local_cluster.sh start
```

脚本会：

1. `docker compose up -d postgres redis nats minio`；
2. 启动 `algoos-compile/eval/special` 原生 Worker；
3. 启动 compile/eval/special 的 Python Agent；
4. 启动控制面和 API；
5. 在 `http://127.0.0.1:8080/` 提供 Web 页面。

默认每种 Worker 启动 1 个节点（`compile-01`、`eval-01`、`special-01`），加上
API/Control 共四个节点。数量可调，不是固定拓扑：

```bash
ALGOOS_COMPILE_NODES=3 ALGOOS_EVAL_NODES=4 ALGOOS_SPECIAL_NODES=2 \
  deploy/scripts/local_cluster.sh start
```

首次启动需要拉取镜像，可能较慢。查看状态和日志：

```bash
deploy/scripts/local_cluster.sh status
deploy/scripts/local_cluster.sh logs
```

### 1.5 健康检查

```bash
uv run algoos doctor
deploy/scripts/check_health.sh
uv run algoos nodes
```

预期：

- `doctor` 四项全部通过：PostgreSQL、object-store、NATS、Redis；
- `nodes` 看到 `control-01`、`compile-01`、`eval-01`、`special-01` 四个节点，状态 `ALIVE`；节点数量按上面的环境变量变化；
- API `http://127.0.0.1:8080/healthz` 返回 200。

### 1.6 导入题目并提交

```bash
uv run algoos import-problems
uv run algoos problems
```

提交 AC 样例：

```bash
uv run algoos submit \
  --problem a_plus_b \
  --file tests/fixtures/submissions/a_plus_b.cpp
```

输出中有 `file_id`。查询直到终态：

```bash
FID=<上一步的 file_id>
while true; do
  out=$(uv run algoos status "$FID")
  echo "$out" | grep -E '"status": "(FINAL|CE|CANCELLED)"' >/dev/null && break
  sleep 1
done
echo "$out"
```

预期 `status=FINAL`、`verdict=AC`，测试点由存活的 eval 节点处理（默认单评测节点时为 `eval-01`）。

### 1.7 自测主要判定

题目都用 `a_plus_b`，替换 `--file` 即可：

| 样例 | 预期 |
|---|---|
| `tests/fixtures/submissions/a_plus_b.cpp` | `FINAL AC` |
| `tests/fixtures/submissions/wrong_answer.cpp` | `FINAL WA` |
| `tests/fixtures/submissions/compile_error.cpp` | `CE` |
| `tests/fixtures/submissions/runtime_error.cpp` | `FINAL RE` |
| `tests/fixtures/submissions/time_limit.cpp` | `FINAL TLE` |
| `tests/fixtures/submissions/crash_signal.cpp` | `FINAL RE`（崩溃信号） |
| `tests/fixtures/submissions/output_limit.cpp` | `WA`（输出超限） |
| `tests/fixtures/submissions/memory_limit.cpp` | `MLE` 或 `RE`（取决于本机是否启用 cgroup） |
| `tests/fixtures/submissions/special_checker_timeout.cpp` | `SE`（配合 `special_pair`，checker 超时） |

`WA` 是统一的答案错误 verdict；`reason=OUTPUT_LIMIT` 表示输出超限，`reason=ANSWER_MISMATCH` 表示内容不匹配。

批量自测：

```bash
for f in a_plus_b wrong_answer compile_error runtime_error time_limit; do
  echo "=== $f"
  uv run algoos submit --problem a_plus_b --file "tests/fixtures/submissions/$f.cpp" \
    | tee "/tmp/algoos-$f.json"
done
```

逐个取 `file_id` 后按 1.6 的方式轮询。

特判题：

```bash
uv run algoos submit --problem special_pair --file tests/fixtures/submissions/special_correct.cpp  # AC
uv run algoos submit --problem special_pair --file tests/fixtures/submissions/special_wrong.cpp    # WA
uv run algoos submit --problem special_pair --file tests/fixtures/submissions/special_checker_error.cpp  # SE
```

特判链路是：评测机上传 `.out` → 特判机下载 `.out`/answer/checker → 在沙箱中运行出题者
checker → 按 exit 0/1/其他返回 AC/WA/SE。

用户取消：

```bash
FID=$(uv run algoos submit --problem a_plus_b --file tests/fixtures/submissions/sleepy.cpp \
  | uv run python -c 'import json,sys; print(json.load(sys.stdin)["file_id"])')
uv run algoos cancel "$FID"
```

### 1.8 Web 页面

浏览器打开：

```text
http://127.0.0.1:8080/
```

本地默认不设置 `ALGOOS_API_TOKEN`，API 不要求 Bearer。若设置了 token，CLI 需使用同一个
`ALGOOS_API_TOKEN`，浏览器页面则需要在页面提供的 token 入口填入（以当前静态页面实现为准）。

### 1.9 重启 / 停止 / 清理

```bash
# 停止进程，保留容器卷
deploy/scripts/local_cluster.sh stop

# 再次启动，数据保留
deploy/scripts/local_cluster.sh start

# 停止并删除容器卷（不可恢复）
deploy/scripts/local_cluster.sh clean

# 交互式彻底重置本机运行状态
deploy/scripts/reset_local_cluster.sh
```

---

## 2. systemd 多机部署（进阶）

2026-11-25 已按下面的四节点拓扑完成 systemd 部署，控制节点计入总数：

| 主机名 | 角色 | 进程 |
|---|---|---|
| `control` | 控制/API | `algoos-api`、`algoos-control` |
| `compile` | 编译节点 | `algoos-compile-worker@compile-01` + agent |
| `eval` | 评测节点 | `algoos-eval-worker@eval-01` + agent |
| `special` | 特判节点 | `algoos-special-worker@special-01` + agent |

`compile`、`eval`、`special` 也可以使用 `algoos-*` 前缀主机名；`install_node.sh`
会识别主机名并生成对应的 `compile-01` / `eval-01` / `special-01` 节点配置。
需要扩容时再增加 `compile-02`、`eval-02` 或 `special-02`，那是可选扩展，不是当前部署。
评测调度按心跳表发现 `eval-NN`，编译/特判通过共享 durable 在池内分配任务。

### 2.1 模块拆分与跨机边界

逐模块文件清单和放置位置见 [module_file_manifest.md](docs/operations/module_file_manifest.md)。

项目代码是一个仓库，但运行时可拆成独立模块。不要把它当成必须整体复制到一台机器：

| 模块 | 进程/服务 | 运行时依赖 | 跨机注意事项 |
|---|---|---|---|
| 基础设施 | PostgreSQL、Redis、NATS JetStream、MinIO | - | 独立主机或控制机；对集群内网开放端口 |
| API 网关 | `algoos-api` | PostgreSQL、MinIO；读取本地 policy/problems | 可独立主机；当前限流是进程内，多 API 实例不是全局限流 |
| 控制面 | `algoos-control` | PostgreSQL、NATS、MinIO | 建议一个活跃实例；启动时迁移/导入题目 |
| 编译节点 | `algoos-compile` + `compile-agent` | NATS、MinIO、Redis；本地 work/cache | Native Worker 只跑本机进程，不直接连网络 |
| 评测节点 | `algoos-eval` + `eval-agent` | NATS、MinIO、Redis；本地 work/cache | 评测 Agent/Native Worker 需要 root/cgroup |
| 特判节点 | `algoos-special` + `special-agent` | NATS、MinIO、Redis；本地 work/cache | 运行出题者 checker，仍按不可信代码沙箱执行 |

关键点：

- **API 和 Control 可以分开**：`algoos-api` 与 `algoos-control` 是两个独立 unit；
  `install_node.sh` 只是方便地把它们一起启用。拆分时在 API 机只启用 API，在
  控制机只启用 Control，并使用同一份 `/etc/algoos/algoos.env`。
- **Worker 节点不需要 PostgreSQL**：编译/评测/特判 Agent 只访问 NATS、MinIO、Redis；
  Native Worker 只通过本机 Unix Socket 接收任务。
- **不需要共享文件系统**：源码、binary、题包、checker、`.out` 都存在 MinIO；
  各节点有本地 work/cache，缓存丢失只会回源。
- **评测节点按心跳发现**：`eval_nodes` 里有几条 ALIVE，就派发到几个 `eval.task.<node>`；
  编译/特判使用共享 durable，增加进程即可扩容。
- **控制面默认单活跃**：当前没有多控制面 leader 选举；不要部署多个同时跑调度循环。
- 手动拆分 API/Control 时，在 API 节点执行 `systemctl enable --now algoos-api`，
  在控制节点执行 `systemctl enable --now algoos-control`；不要在两台都启动 Control。

#### 每台 VM 的最小运行文件

四台 VM 不需要完整仓库。当前部署保留的运行时文件如下，`.venv` 在部署时生成：

| 节点 | `/opt/algoos` 下保留 |
|---|---|
| `control` | `pyproject.toml`、`uv.lock`、`.venv/`、`protocol/policy_v1.json`、`nodes/data/migrations/`、`problems/`、`nodes/workers/public/python/algoos_protocol`、`algoos_control`、`algoos_algorithms`、`algoos_api`、`algoos_web`、`algoos_cli` |
| `compile` | `pyproject.toml`、`uv.lock`、`.venv/`、`protocol/policy_v1.json`、`nodes/workers/public/python/algoos_protocol`、`algoos_control`、`algoos_nodes`（仅 compile Agent）、`algoos_cli`、`build/cpp/algoos-compile` |
| `eval` | 同上，但使用 `algoos_nodes/eval_agent.py` 和 `build/cpp/algoos-eval` |
| `special` | 同上，但使用 `algoos_nodes/special_agent.py` 和 `build/cpp/algoos-special` |

C++ 源码、`docs/`、`tests/fixtures/submissions/`、`experiments/`、`scripts/`、测试目录、`deploy/`
（systemd 单元已安装到 `/etc/systemd/system`）和 `problems/` 不放在 Worker 节点；
Worker 只保留自己角色的二进制。完整裁剪矩阵见
[模块文件清单](docs/operations/module_file_manifest.md)。

推荐启动顺序：

```text
PostgreSQL/Redis/NATS/MinIO
→ control（执行迁移、导入题目）
→ compile/eval/special worker + agent
→ api
→ 提交测试
```

### 2.2 基础设施

PostgreSQL、Redis、NATS、MinIO 可以放在控制节点，也可以用外部服务。若用本仓库
Compose，注意它默认只监听 `127.0.0.1`：

```yaml
# deploy/compose/docker-compose.yml（多机时按需修改绑定地址）
ports:
  - "0.0.0.0:5432:5432"   # 仅限受信内网，并配置防火墙
```

需要放通的端口：

- PostgreSQL 5432、Redis 6379、NATS 4222、MinIO 9000、API 8080；
- 只允许集群内网访问，不要把 5432/6379/4222/9000 暴露到公网；
- NATS 当前未配置 TLS/认证，生产必须加反向代理/网络隔离。

MinIO 仍使用本文 1.2 的固定镜像/凭据，或在外部对象存储中创建同名 bucket 和凭据。

### 2.3 每台节点准备

Docker 只需要在承载 PostgreSQL/Redis/NATS/MinIO 的主机；所有节点需要 Python 3.13+。
`control` 需要 g++（导入特判题时构建 checker），`compile` 需要 g++ 运行编译任务；
`eval`/`special` 只需要运行时库。CMake/Ninja/`uv` 只在部署和构建阶段需要。然后：

```bash
sudo useradd --system --home /opt/algoos --shell /usr/sbin/nologin algoos || true
sudo mkdir -p /opt/algoos
sudo chown root:algoos /opt/algoos

# 将仓库放到 /opt/algoos，或 clone 到该路径
cd /opt/algoos
sudo chown -R algoos:algoos /opt/algoos
sudo -u algoos uv sync
sudo -u algoos env PATH="/opt/algoos/.venv/bin:$PATH" \
  cmake -S nodes/workers/public/cpp -B build/cpp -G Ninja -DCMAKE_BUILD_TYPE=RelWithDebInfo
sudo -u algoos env PATH="/opt/algoos/.venv/bin:$PATH" \
  cmake --build build/cpp --parallel 4
```

当前四机部署是在临时完整仓库上完成 `uv sync` 和 C++ 构建，然后按角色删除源码、文档、
测试和无关二进制，只保留 `build/cpp/algoos-<role>`；也可以在一台构建机生成二进制后
直接复制到目标 Worker。运行时不再需要 `uv`。

如果评测/特判节点要启用完整 cgroup/namespace/seccomp，需要 root 权限和 cgroup v2；
`algoos-eval-worker@.service` 已按 root 运行。

`algoos-eval-agent@.service` 和 `algoos-special-agent@.service` 也按 root 运行：原生 Worker
创建的 Unix Socket 权限是 `0600`，Agent 必须和 Worker 同 UID 才能连接。不要把这两个
Agent 改成非 root，除非同时修改 Native Worker 的 socket 权限模型。

### 2.4 配置环境变量

在控制节点生成 `/etc/algoos/algoos.env`：

```bash
sudo install -d /etc/algoos /etc/algoos/nodes /var/lib/algoos /var/cache/algoos
sudo cp deploy/env.example /etc/algoos/algoos.env
sudo chown root:algoos /etc/algoos/algoos.env
sudo chmod 0640 /etc/algoos/algoos.env
sudoedit /etc/algoos/algoos.env
```

至少修改：

```dotenv
ALGOOS_DB_DSN=postgresql://algoos:CHANGE_ME@<控制节点IP>:5432/algoos
ALGOOS_NATS_URL=nats://<控制节点IP>:4222
ALGOOS_S3_ENDPOINT=http://<控制节点IP>:9000
ALGOOS_S3_ACCESS_KEY=...
ALGOOS_S3_SECRET_KEY=...
ALGOOS_REDIS_URL=redis://<控制节点IP>:6379/0
ALGOOS_API_TOKEN=<长随机串>
ALGOOS_API_HOST=0.0.0.0
```

把同一个文件分发到所有节点（或各自填写相同的基础设施地址）。控制节点执行题目导入：

```bash
sudo -u algoos bash -c '
  cd /opt/algoos
  set -a; source /etc/algoos/algoos.env; set +a
  .venv/bin/algoos import-problems
'
```

不要把密码写进仓库；环境文件权限保持 `0640 root:algoos`。

### 2.5 安装并启动节点

`deploy/scripts/install_node.sh` 按主机名识别角色。当前四台 VM 使用简单主机名：

```text
control
compile
eval
special
```

也支持 `algoos-control`、`algoos-compile-01` 等带前缀或编号的主机名。编号节点
（例如 `compile-02`）是可选扩容，不是当前四节点部署的一部分。

在每台节点以 root 执行：

```bash
sudo ALGOOS_ROOT=/opt/algoos bash deploy/scripts/install_node.sh
```

它会：

- 安装 `nodes/control/systemd/*.service`；
- 生成 `/etc/algoos/nodes/<node>.json`；
- `systemctl enable --now` 对应 Worker/Agent（控制节点启用 API/Control）。

检查：

```bash
systemctl --type=service --state=running | grep algoos
sudo journalctl -u 'algoos-*' -n 100 --no-pager
```

### 2.6 多机验收

在控制节点：

```bash
ALGOOS_API_URL=http://127.0.0.1:8080 deploy/scripts/check_health.sh
uv run algoos nodes
```

从任意能访问 API 的机器：

```bash
export ALGOOS_API_URL=http://<控制节点IP>:8080
export ALGOOS_API_TOKEN=<与 env 一致>
uv run algoos submit --problem a_plus_b --file tests/fixtures/submissions/a_plus_b.cpp
```

如果节点显示 `ALIVE` 但提交一直排队，依次检查：

1. Worker 的 Unix Socket 是否存在（`/run/algoos/<node>.sock`）；
2. NATS subject 是否有消费者（`algoos.compile.task`、`algoos.special.task`、
   `algoos.eval.task.eval-NN` 等）；
3. 各节点时间是否同步；
4. S3/DB/Redis 地址是否从该节点可达；
5. cgroup 权限是否阻止了 Worker 启动。

---

## 3. Debian 离线 KVM 集群

正式集群按 **initial → 五类角色模板 → 六台运行实例** 部署。基础机用 Debian DVD 断网安装，固定 Q35、UEFI 和 virtio 系统盘。首次安装通过宿主回环 VNC 操作，在来宾内启用串口登录，重启后实际登录成功再封盘。角色模板关机保存，宿主只提供虚拟化和隔离网桥。先启动 data、control，再启动 compile-01、eval-01、eval-02、special-01。逐步命令、角色资源、配置盘、克隆和验收统一见[Debian 离线 KVM 部署手册](deploy/offline/README.md)。

现有批量脚本支持名称和地址预演，实际导入尚未显式指定 Q35/UEFI。当前按手册中的 UEFI 导入命令复制 Worker，先验证独立 NVRAM 首启，再扩容。

2026-12-05 已用 Debian 基础机和五类模板完成六机离线部署与跨机判题，见[六机实测记录](artifacts/verification/20261205_kvm_cluster/README.md)。2026-11-25 的 Ubuntu 四机记录见[历史 KVM 记录](docs/archive/deployment/ubuntu_kvm.md)与[历史 cloud-init 记录](docs/archive/deployment/ubuntu_cloud_init.md)。

---

## 4. 故障排查

| 现象 | 检查 |
|---|---|
| `docker compose` 拉取失败 | 改 `deploy/compose/.env` 的 `*_IMAGE` 为可达镜像源 |
| MinIO 起不来 | `docker compose logs minio`；确认 digest 镜像可用；临时可 `ALGOOS_S3_MODE=moto` |
| `localhost:8080` 打不开 | `local_cluster.sh status`；看 `work/cluster/logs/api.log` |
| `doctor` 对象存储失败 | 检查 9000 端口、MinIO 凭据、bucket 是否可建 |
| 提交一直 `QUEUED` | `algoos nodes` 是否 ALIVE；看 control/compile 日志 |
| 提交一直 `EVALUATING` | 看对应 eval agent/worker 日志；检查缓存/对象下载 |
| 特判一直 `PENDING_SPECIAL` | 检查 special agent、`special.result.<node>`、heartbeat |
| 端口冲突 | 修改 compose 端口和 `local_cluster.sh` 的默认端口 |
| 本机测试出现 OOM/MLE 不稳定 | 默认关闭 cgroup；设置 `ALGOOS_FULL_SANDBOX=1` 仅限特权 Linux/VM |

日志位置：

```text
work/cluster/logs/*.log
docker compose -f deploy/compose/docker-compose.yml logs
```

生成/测试文件清理：

```bash
deploy/scripts/local_cluster.sh clean
rm -rf work /tmp/algoos /tmp/algoos-cache
find work artifacts -name '*.zip' -delete   # 只清理运行/证据目录中的测试打包
```

---

## 5. 当前验收口径

当前的准确表述是：

> PostgreSQL、Redis、NATS、MinIO 单容器与原生 C++ Worker 已在本机多进程模式跑通；
> 四台 KVM 虚拟机（control / compile / eval / special 各一台）已完成 systemd 部署，
> 跨机 AC、CE、WA（含输出超限）和特判 AC 链路已验证。

不能写成：

> 已通过生产沙箱、生产 MinIO 集群、完整跨机性能实验或故障注入验收。

当前证据和未完成项见 [实现状态](docs/status/implementation_status.md)。
