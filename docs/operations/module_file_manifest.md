# 模块文件清单与跨机放置

> 本文保留早期节点文件盘点。2026-12-04 整理后的源码位置见[文件结构](../development/file_structure.md)，当前角色发布包由[stage_release.py](../../deploy/offline/stage_release.py)生成。正式题包输出目录通过 ALGOOS_PROBLEMS_DIR 配置，回归题包位于 tests/fixtures/problems。


> 更新：2026-11-25
> 目标：回答“哪个模块需要哪些文件、文件放在哪、哪些可以不带”。
> 当前验证状态：本机 2/2/2 + MinIO 已通过；四机 KVM（control / compile / eval /
> special 各一台，共四个节点）已按下面的最小运行文件集部署并跑通主链路。

本文按**当前部署方式**写：控制节点保留 API/Control 所需文件，Worker 节点只保留本角色
Agent、协议、CLI 和本角色 C++ 二进制，不复制 `nodes/workers/public/cpp/` 源码、文档、实验、测试和题目包。
这样能减少节点上的无关代码；升级时按角色替换对应文件并重启单元。完整仓库只建议放在
开发/验证节点。

---

## 1. 先决定放置方式

### 方式 A：按角色最小运行文件集（当前部署）

当前四台 KVM 使用这种方式。每台机器只需要：

```text
/opt/algoos/pyproject.toml
/opt/algoos/uv.lock
/opt/algoos/.venv/                         uv 环境（在部署时生成）
/opt/algoos/protocol/policy_v1.json
/opt/algoos/python/algoos_protocol/
/opt/algoos/python/algoos_control/
/opt/algoos/python/algoos_cli/
/opt/algoos/python/algoos_nodes/           仅 Worker 节点，按角色保留 Agent
/opt/algoos/build/cpp/algoos-<role>        仅本角色二进制
/etc/algoos/algoos.env
/etc/algoos/nodes/<node>.json
```

`control` 不保留 `algoos_nodes` 和 `build/`，但额外保留 `nodes/control/python/algoos_api`、
`nodes/control/python/algoos_web`、`nodes/control/python/algoos_algorithms`、`nodes/data/migrations/`、`problems/`。
Worker 不保留 `nodes/data/migrations/`、`problems/`、`nodes/workers/public/cpp/`、`docs/`、`tests/fixtures/submissions/`、`experiments/`、
`scripts/`、测试目录和 `deploy/`；systemd 单元已经安装到 `/etc/systemd/system/`。
`algoos_control` 保留完整包是为了满足 CLI 的顶层 import；Worker 上只应调用
`algoos agent ...`，不要运行 `control`/调度/实验命令。

### 方式 B：完整仓库

适合开发机、验证节点和需要现场构建 C++ 的机器。它保留 `nodes/workers/public/cpp/`、测试、实验和文档，
便于重新构建和跑集成测试；不是 Worker 运行时的必需内容。

---

## 2. 所有节点共享的文件

| 文件/目录 | 作用 | 谁会读 |
|---|---|---|
| `pyproject.toml` | Python 依赖和 `algoos` 入口 | 所有 Python 节点 |
| `uv.lock` | 锁定依赖版本 | 所有 Python 节点 |
| `nodes/control/python/` | 协议、控制面、Agent、API、算法、CLI、Web | 按角色保留子包，见下表 |
| `protocol/policy_v1.json` | 主题、限制、判定、调度策略唯一来源 | API、Control、所有 Agent |
| `nodes/control/systemd/*.service` | systemd 单元 | 部署时使用；安装到 `/etc/systemd/system/` 后可从 `/opt/algoos` 删除 |
| `deploy/env.example` | 环境文件模板 | 部署时使用；实际配置在 `/etc/algoos/algoos.env` |
| `deploy/scripts/install_node.sh` | 按主机名安装单元和节点配置 | 部署时使用；运行时不依赖 |
| `deploy/scripts/check_health.sh` | API/基础设施健康检查 | 控制/验证节点，可选 |
| `nodes/data/migrations/*.sql` | PostgreSQL 迁移 | API、Control |
| `problems/*` | 题目包，导入到 DB/MinIO | API、Control；Worker 不需要 |
| `protocol/schemas/`、`golden/`、`fixtures/` | 协议校验/测试 | 开发/验证节点，不是运行时必需 |
| `tests/fixtures/submissions/` | 验证源码 | 测试节点，不是运行时必需 |
| `tests/python/` | 单元/集成测试 | 测试节点，不是运行时必需 |
| `tests/support/algoos_testing/` | 本机测试夹具 | 测试节点，不是运行时必需 |
| `tests/scenarios/verify_*.py` | 特殊/可靠性验收脚本 | 测试节点，不是运行时必需 |
| `experiments/` | 模拟/集群实验 | 实验节点，不是运行时必需 |
| `artifacts/` | 证据，不是运行依赖 | 可选 |
| `docs/` | 文档，不是运行依赖 | 可选 |
| `nodes/workers/public/cpp/` 源码 | 构建 C++ Worker | 构建节点；运行时只需要二进制 |
| `build/cpp/algoos-*` | 三个 Native Worker | 编译/评测/特判节点按角色取用 |

### Python 包的边界

`nodes/control/python/` 下各包不是互相独立的：

```text
algoos_protocol
    ↑
algoos_control（config/broker/storage/db/...）
    ↑
algoos_nodes（Agent）        algoos_api（API）
    ↑                         algoos_algorithms（API 的模拟接口）
algoos_cli
```

因此：

- Worker 节点保留 `algoos_protocol`、`algoos_control`、`algoos_nodes`（只放本角色
  Agent、`agent_base.py`、`cache.py`、`messages.py`、`native_client.py`）和 `algoos_cli`；
- Control 节点保留 `algoos_protocol`、`algoos_control`、`algoos_algorithms`、
  `algoos_api`、`algoos_web/static` 和 `algoos_cli`，不保留 `algoos_nodes`；
- `algoos_control` 在 Worker 上保留完整包，是为了让 CLI 的顶层 import 稳定；Worker
  运行时不导入 `scheduler.py`（因此不需要 `algoos_algorithms`），也不应执行
  `algoos control`、模拟或实验命令。

### 系统依赖

| 节点 | 运行时依赖 |
|---|---|
| 所有 Python 节点 | Python 3.13+；`.venv` 建好后不需要 `uv`；`algoos` 系统用户 |
| Control | PostgreSQL/NATS/MinIO 客户端库、本地 policy/migrations/problems |
| 编译节点 | g++、`libjson-c`、`libseccomp`；CMake/Ninja 只在构建阶段需要 |
| 评测/特判节点 | `libjson-c`、`libseccomp`、root、cgroup v2 |
| 基础设施 | Docker（可选）、PostgreSQL/Redis/NATS/MinIO |

`build/cpp/algoos-*` 是动态链接 glibc/json-c/libseccomp 的二进制；目标机需要对应运行库，
不能只复制二进制到缺少这些库的最小镜像。

---

## 3. 模块清单

### 3.1 基础设施（PostgreSQL / Redis / NATS / MinIO）

| 文件/目录 | 必需 | 说明 |
|---|---|---|
| `deploy/compose/docker-compose.yml` | 使用 Compose 时必需 | PostgreSQL/Redis/NATS/MinIO |
| `deploy/compose/.env.example` | 使用 Compose 时必需 | 镜像、账号、库名模板 |
| `deploy/compose/.env` | 使用 Compose 时必需 | 实际凭据，已被 `.gitignore` 忽略 |
| `nodes/data/migrations/*.sql` | 由 API/Control 使用 | 基础设施本身不需要 SQL 文件 |
| 外部托管服务 | 可选 | 不部署本仓库任何文件，只需连接信息 |

基础设施端口：

```text
PostgreSQL 5432
Redis      6379
NATS       4222
MinIO      9000
```

MinIO bucket `algoos` 由 Control/API/`import-problems` 自动创建；也可以手工预建。
NATS stream `ALGOOS` 由第一个连接的控制面/Agent 自动创建。

### 3.2 API 网关节点（`algoos-api`）

| 文件/目录 | 必需 | 说明 |
|---|---|---|
| `pyproject.toml`、`uv.lock` | 是 | 安装环境 |
| `nodes/workers/public/python/algoos_protocol`、`algoos_control`、`algoos_api`、`algoos_web`、`algoos_algorithms`、`algoos_cli` | 是 | API 运行包 |
| `.venv/bin/algoos` | 是 | systemd 的 ExecStart |
| `protocol/policy_v1.json` | 是 | 提交校验、评测模式 |
| `nodes/data/migrations/*.sql` | 是 | 启动时迁移 |
| `problems/*` | 是 | 启动时导入/提供题目列表 |
| `nodes/control/python/algoos_web/static/` | 是 | 浏览器页面，包含在 `nodes/control/python/` 内 |
| `nodes/control/systemd/algoos-api.service` | 安装时 | 安装到 `/etc/systemd/system/` 后可删除 |
| `deploy/env.example` | 安装时 | 生成 `/etc/algoos/algoos.env` 后可删除 |

不需要：

- `build/cpp/algoos-*`：API 不执行代码；
- `/etc/algoos/nodes/*.json`：API 不启动 Worker Agent；
- `tests/fixtures/submissions/`、`experiments/`、`tests/`：运行时不需要。

环境变量至少：

```dotenv
ALGOOS_DB_DSN=postgresql://algoos:...@<db>:5432/algoos
ALGOOS_S3_ENDPOINT=http://<minio>:9000
ALGOOS_S3_ACCESS_KEY=...
ALGOOS_S3_SECRET_KEY=...
ALGOOS_S3_BUCKET=algoos
ALGOOS_API_TOKEN=<长随机串>
ALGOOS_PROBLEMS_DIR=/opt/algoos/problems
ALGOOS_MIGRATIONS_DIR=/opt/algoos/migrations
```

API 当前不需要 NATS；提交只写 PostgreSQL 和 MinIO，由 Control 的 outbox 循环发布。
API 限流是进程内限流，多 API 实例不是全局限流。

### 3.3 控制面节点（`algoos-control`）

| 文件/目录 | 必需 | 说明 |
|---|---|---|
| `pyproject.toml`、`uv.lock` | 是 | 安装环境 |
| `nodes/workers/public/python/algoos_protocol`、`algoos_control`、`algoos_algorithms`、`algoos_cli` | 是 | Control 运行包（同机跑 API 时再加 API/Web） |
| `.venv/bin/algoos` | 是 | ExecStart |
| `protocol/policy_v1.json` | 是 | 主题、调度、判定 |
| `nodes/data/migrations/*.sql` | 是 | 启动迁移 |
| `problems/*` | 是 | 启动导入题目 |
| `nodes/control/systemd/algoos-control.service` | 安装时 | 安装到 `/etc/systemd/system/` 后可删除 |
| `deploy/env.example` | 安装时 | 生成 `/etc/algoos/algoos.env` 后可删除 |

不需要：

- `build/cpp/algoos-*`：Control 不直接执行；
- `/etc/algoos/nodes/*.json`：Control 不启动 Agent；
- `nodes/control/python/algoos_api`：除非同一台机器也跑 API；
- `tests/fixtures/submissions/`、`experiments/`、`tests/`：运行时不需要。

控制面依赖 PostgreSQL、NATS、MinIO；启动时执行迁移、导入题目、创建 outbox 循环，
并消费 compile/eval/fallback/heartbeat。建议只运行一个活跃 Control 实例。

### 3.4 编译节点（`algoos-compile` + `compile-agent`）

| 文件/目录 | 必需 | 说明 |
|---|---|---|
| `pyproject.toml`、`uv.lock` | 是 | 安装环境 |
| `nodes/workers/public/python/algoos_protocol`、`algoos_control`、`algoos_nodes`（compile Agent + 公共模块）、`algoos_cli` | 是 | Worker 运行包 |
| `.venv/bin/algoos` | 是 | Agent ExecStart |
| `protocol/policy_v1.json` | 是 | 编译 profile、限制 |
| `build/cpp/algoos-compile` | 是 | Native Worker |
| `nodes/control/systemd/algoos-compile-worker@.service` | 安装时 | 安装到 `/etc/systemd/system/` 后可删除 |
| `nodes/control/systemd/algoos-compile-agent@.service` | 安装时 | 安装到 `/etc/systemd/system/` 后可删除 |
| `/etc/algoos/nodes/compile-NN.json` | 是 | 节点配置 |
| `g++` | 是 | 编译实际源码 |
| `deploy/env.example` | 安装时 | 生成 `/etc/algoos/algoos.env` 后可删除 |

不需要：

- PostgreSQL：编译 Agent 只用 NATS/MinIO/Redis；
- `problems/`、`nodes/data/migrations/`、`algoos_api`、Web 静态文件；
- `tests/fixtures/submissions/`、`experiments/`、`tests/`。

编译节点通过共享 durable `compile-workers` 消费任务，可以有任意多个 `compile-NN`。

### 3.5 评测节点（`algoos-eval` + `eval-agent`）

| 文件/目录 | 必需 | 说明 |
|---|---|---|
| `pyproject.toml`、`uv.lock` | 是 | 安装环境 |
| `nodes/workers/public/python/algoos_protocol`、`algoos_control`、`algoos_nodes`（eval Agent + 公共模块）、`algoos_cli` | 是 | Agent 和对象存储/缓存 |
| `.venv/bin/algoos` | 是 | Agent ExecStart |
| `protocol/policy_v1.json` | 是 | 评测限制 |
| `build/cpp/algoos-eval` | 是 | Native Worker |
| `nodes/control/systemd/algoos-eval-worker@.service` | 安装时 | 安装到 `/etc/systemd/system/` 后可删除 |
| `nodes/control/systemd/algoos-eval-agent@.service` | 安装时 | 安装到 `/etc/systemd/system/` 后可删除 |
| `/etc/algoos/nodes/eval-NN.json` | 是 | 节点配置 |
| cgroup v2 + root | 是 | 完整沙箱 |
| `deploy/env.example` | 安装时 | 生成环境文件后可删除 |

不需要：

- PostgreSQL、`problems/`、`nodes/data/migrations/`、`algoos_api`、Web；
- 评测节点不直接读题目包，测试输入/答案/checker 都从 MinIO 取。

评测节点通过心跳加入 `eval-NN` 池；调度器按 `eval_nodes` 的 ALIVE 数量派发。

### 3.6 特判节点（`algoos-special` + `special-agent`）

| 文件/目录 | 必需 | 说明 |
|---|---|---|
| `pyproject.toml`、`uv.lock` | 是 | 安装环境 |
| `nodes/workers/public/python/algoos_protocol`、`algoos_control`、`algoos_nodes`（special Agent + 公共模块）、`algoos_cli` | 是 | Agent、缓存、checker 下载 |
| `.venv/bin/algoos` | 是 | Agent ExecStart |
| `protocol/policy_v1.json` | 是 | checker 限制 |
| `build/cpp/algoos-special` | 是 | Native Worker |
| `nodes/control/systemd/algoos-special-worker@.service` | 安装时 | 安装到 `/etc/systemd/system/` 后可删除 |
| `nodes/control/systemd/algoos-special-agent@.service` | 安装时 | 安装到 `/etc/systemd/system/` 后可删除 |
| `/etc/algoos/nodes/special-NN.json` | 是 | 节点配置 |
| root + cgroup | 是 | checker 在沙箱中执行 |
| `deploy/env.example` | 安装时 | 生成环境文件后可删除 |

不需要：

- PostgreSQL、`problems/`、`nodes/data/migrations/`、`algoos_api`、Web；
- checker 不是本地固定文件，而是题目包导入到 MinIO 后按 `checker_hash` 获取。

特判节点通过共享 durable `special-workers` 消费任务；结果按 `reply_to.eval_node_id`
回传，目标失联时走 fallback。

### 3.7 测试/实验节点（可选）

如果只做验收，不与生产角色混用，可额外准备：

| 文件/目录 | 说明 |
|---|---|
| `tests/python/` | pytest 单元/集成测试 |
| `tests/support/algoos_testing/local_cluster.py` | 本机 2/2/2 集群夹具 |
| `tests/scenarios/verify_special_flow.py` | 特判/取消/短路验收 |
| `tests/scenarios/verify_reliability_flow.py` | 缓存/重启/重派/fallback 验收 |
| `tests/fixtures/submissions/` | 提交样例 |
| `experiments/` | 模拟器、SA、集群实验 |
| `artifacts/verification/` | 验收证据（只读） |
| Docker | 测试夹具启动 PostgreSQL/Redis/NATS/MinIO |

测试节点不要承担生产 API/Control 角色，避免测试提交污染生产库。

---

## 4. 每台节点的推荐目录

### 4.1 API / Control 节点

```text
/opt/algoos/
├── pyproject.toml
├── uv.lock
├── .venv/
├── nodes/control/python/
│   ├── algoos_protocol/
│   ├── algoos_control/
│   ├── algoos_api/            # API 需要
│   ├── algoos_web/static/     # API 需要
│   ├── algoos_algorithms/     # API/Control 需要
│   └── algoos_cli/
├── protocol/policy_v1.json
├── nodes/data/migrations/
└── problems/                  # API/Control 启动导入

/etc/algoos/algoos.env         # systemd 单元已安装到 /etc/systemd/system/
```

### 4.2 编译 / 评测 / 特判节点

```text
/opt/algoos/
├── pyproject.toml
├── uv.lock
├── .venv/
├── nodes/control/python/
│   ├── algoos_protocol/
│   ├── algoos_control/
│   ├── algoos_nodes/          # 只保留本角色 Agent + 公共模块
│   └── algoos_cli/
├── protocol/policy_v1.json
└── build/cpp/
    └── algoos-<role>          # 只放本角色二进制

/etc/algoos/
├── algoos.env
└── nodes/<role>-01.json       # 只放本节点配置

/var/lib/algoos/<role>/<node>/  # work
/var/cache/algoos/<node>/       # 本地缓存
/run/algoos/<node>.sock         # Native Worker socket
```

一个 Worker 节点只选一个角色；不要把 `compile` 和 `eval` 的 socket 写到同一路径。
如果为了测试把多个角色放在同一台机器，必须使用不同 `node_id`、socket、work_root、
cache_root，并分别启用单元。

### 4.3 基础设施节点

```text
/opt/algoos/deploy/compose/
├── docker-compose.yml
└── .env
```

如果使用云数据库/对象存储/NATS，不需要 `/opt/algoos`，只需把连接信息分发给各角色。

---

## 5. 节点配置 JSON

位置：`/etc/algoos/nodes/<node_id>.json`。示例：

```json
{
  "node_id": "eval-01",
  "role": "eval",
  "native_socket": "/run/algoos/eval-01.sock",
  "work_root": "/var/lib/algoos/eval/eval-01",
  "cache_root": "/var/cache/algoos/eval-01",
  "cache_max_bytes": 4294967296,
  "max_parallel": 2
}
```

字段：

| 字段 | 必需 | 说明 |
|---|---|---|
| `node_id` | 是 | 全局唯一，符合 `[A-Za-z0-9_-]{1,64}` |
| `role` | 是 | `compile` / `eval` / `special` |
| `native_socket` | 是 | Native Worker 的 Unix Socket 绝对路径 |
| `work_root` | 是 | Agent 的临时工作目录 |
| `cache_root` | 是 | 内容寻址缓存目录 |
| `cache_max_bytes` | 否 | 默认 4 GiB |
| `max_parallel` | 否 | 默认 4；建议与 Native Worker `--workers` 对齐 |

`install_node.sh` 会按主机名生成这个文件，通常不需要手写。

---

## 6. systemd 单元与文件对应

| 角色 | 单元 | ExecStart | 用户 |
|---|---|---|---|
| API | `algoos-api.service` | `/opt/algoos/.venv/bin/algoos api --host 0.0.0.0 --port 8080` | `algoos` |
| Control | `algoos-control.service` | `/opt/algoos/.venv/bin/algoos control` | `algoos` |
| 编译 Worker | `algoos-compile-worker@.service` | `/opt/algoos/build/cpp/algoos-compile --socket /run/algoos/%i.sock ...` | `algoos` |
| 编译 Agent | `algoos-compile-agent@.service` | `/opt/algoos/.venv/bin/algoos compile-agent --config /etc/algoos/nodes/%i.json` | `algoos` |
| 评测 Worker | `algoos-eval-worker@.service` | `/opt/algoos/build/cpp/algoos-eval ...` | `root` |
| 评测 Agent | `algoos-eval-agent@.service` | `/opt/algoos/.venv/bin/algoos eval-agent --config /etc/algoos/nodes/%i.json` | `root` |
| 特判 Worker | `algoos-special-worker@.service` | `/opt/algoos/build/cpp/algoos-special ...` | `root` |
| 特判 Agent | `algoos-special-agent@.service` | `/opt/algoos/.venv/bin/algoos special-agent --config /etc/algoos/nodes/%i.json` | `root` |

评测/特判 Agent 必须与 Native Worker 同 UID，因为 Native Worker 的 socket 权限是
`0600`。编译 Agent/Worker 都使用 `algoos` 用户。

---

## 7. 权限与所有者

| 路径 | 建议所有者/权限 |
|---|---|
| `/opt/algoos` | `algoos:algoos`（推荐，便于 `uv sync`/构建）；或 root:algoos + 由 root 构建 |
| `/opt/algoos/.venv` | 运行用户可读可执行 |
| `/etc/algoos/algoos.env` | root:algoos 0640 |
| `/etc/algoos/nodes/*.json` | root:algoos 0640 |
| `/var/lib/algoos` | algoos:algoos 0755 |
| `/var/cache/algoos` | algoos:algoos 0755 |
| `/run/algoos` | systemd RuntimeDirectory，0755 |
| `/run/algoos/*.sock` | Native Worker 创建，0600 |
| `/opt/algoos/build/cpp/algoos-*` | 可执行；eval/special 由 root 运行 |

不要给 `/etc/algoos/algoos.env` 加 world-readable；不要把凭据写进仓库。

---

## 8. 文件放置核对清单

### 基础设施

- [ ] PostgreSQL 可连接，库/用户存在
- [ ] Redis 可连接
- [ ] NATS 可连接，stream `ALGOOS` 可创建
- [ ] MinIO 可连接，bucket `algoos` 可创建
- [ ] 防火墙只允许集群内网访问 5432/6379/4222/9000

### API 节点

- [ ] `/opt/algoos` 完整仓库
- [ ] `.venv/bin/algoos` 可执行
- [ ] `protocol/policy_v1.json`
- [ ] `nodes/data/migrations/`
- [ ] `problems/`
- [ ] `algoos-api.service`
- [ ] `/etc/algoos/algoos.env`
- [ ] API token 与客户端一致

### Control 节点

- [ ] `/opt/algoos` 完整仓库
- [ ] `.venv/bin/algoos`
- [ ] `protocol/policy_v1.json`
- [ ] `nodes/data/migrations/`
- [ ] `problems/`
- [ ] `algoos-control.service`
- [ ] `/etc/algoos/algoos.env`
- [ ] 只运行一个活跃 Control

### 编译节点

- [ ] `.venv/bin/algoos`
- [ ] `build/cpp/algoos-compile`
- [ ] `protocol/policy_v1.json`
- [ ] `g++`
- [ ] `algoos-compile-worker@<node>.service`
- [ ] `algoos-compile-agent@<node>.service`
- [ ] `/etc/algoos/nodes/<node>.json`
- [ ] `/run/algoos` 和 `/var/lib/algoos` 可写
- [ ] 不需要 PostgreSQL

### 评测节点

- [ ] `.venv/bin/algoos`
- [ ] `build/cpp/algoos-eval`
- [ ] `protocol/policy_v1.json`
- [ ] `algoos-eval-worker@<node>.service`
- [ ] `algoos-eval-agent@<node>.service`
- [ ] `/etc/algoos/nodes/<node>.json`
- [ ] root + cgroup v2
- [ ] `/var/cache/algoos/<node>` 可写
- [ ] 不需要 PostgreSQL/problems

### 特判节点

- [ ] `.venv/bin/algoos`
- [ ] `build/cpp/algoos-special`
- [ ] `protocol/policy_v1.json`
- [ ] `algoos-special-worker@<node>.service`
- [ ] `algoos-special-agent@<node>.service`
- [ ] `/etc/algoos/nodes/<node>.json`
- [ ] root + cgroup v2
- [ ] 不需要 PostgreSQL/problems

### 所有 Worker 节点

- [ ] 能访问 NATS 4222
- [ ] 能访问 MinIO 9000
- [ ] 能访问 Redis 6379
- [ ] `algoos nodes` 能看到自己的 node_id ALIVE
- [ ] 节点时间已同步

---

## 9. 启动顺序与最小验证

```text
1. PostgreSQL / Redis / NATS / MinIO
2. Control：迁移 + 导入题目
3. Compile / Eval / Special 的 Worker 和 Agent
4. API
5. 提交 AC 样例
6. algoos nodes 检查所有节点
```

最小验证：

```bash
uv run algoos doctor
uv run algoos nodes
uv run algoos submit --problem a_plus_b --file tests/fixtures/submissions/a_plus_b.cpp
```

注意：`algoos submit` 只需要 API；`algoos nodes` 需要 API；`import-problems` 需要
PostgreSQL + MinIO，不需要 API。

---

## 10. 常见遗漏

1. 只把 `algoos-api` 放到 API 节点，却漏了 `nodes/control/python/algoos_control` 或 `algoos_algorithms`；
2. 只复制二进制，漏了 `protocol/policy_v1.json`；
3. Control/API 漏了 `nodes/data/migrations/` 或 `problems/`；
4. 评测/特判节点漏了 `redis` 连接，心跳不上；
5. 节点配置里的 socket 路径和 systemd `ExecStart` 不一致；
6. 多次启动 Control，导致重复调度；
7. 把 NATS/PostgreSQL/Redis 直接暴露公网；
8. 用非 root 启动评测 Worker，cgroup 不可用；
9. 评测/特判 Agent 用普通用户连接 `0600` Socket；
10. 忘记 MinIO bucket 或 API token。

完整部署步骤见 [deployment.md](../../deployment.md)，架构见
[distributed_architecture.md](../design/distributed_architecture.md)，代码导读见
[implementation_logic.md](../design/implementation_logic.md)。
