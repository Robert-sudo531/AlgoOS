# AlgoOS 单 VM Docker Compose 部署（对照 DOMjudge）

> 日期：2026-12-04  
> 目标：在 `domjudge-vm` 上用 Docker Compose 部署 AlgoOS 后端，方式与 DOMjudge 对照栈一致：单 VM、容器化、只暴露后端 API。  
> 状态：已部署并通过 AC/CE 验证；实测记录见第 6 节。  
> 关系：DOMjudge 对照 VM 见 [domjudge_vm.md](domjudge_vm.md)；本文件覆盖 AlgoOS 容器化栈。

---

## 1. 目标与边界

- 与 DOMjudge 使用**同一台 VM、同一套虚拟硬件配额**，两套栈顺序运行，避免 CPU/内存/磁盘 IO 互相干扰。
- AlgoOS 只使用**后端**：FastAPI `8080` + PostgreSQL/Redis/NATS/MinIO + control + compile/eval/special 节点；Web 页面只用于人工查看，不作为评测协议的一部分。
- 不修改 AlgoOS 应用代码；新增的只是 `deploy/algoos-vm/` 下的部署资产。
- 本文件不比较判题正确性；只用于和 DOMjudge 对照端到端时间、吞吐和尾延迟。题包、编译器、时限、validator 和槽位数需要另外对齐。

## 2. 虚拟机与拓扑

复用 `domjudge-vm`（Debian 13.8）：

| 项 | 值 |
| --- | --- |
| vCPU / 内存 | 4 vCPU / 6 GiB |
| 磁盘 | 40 GiB qcow2 |
| 地址 | `192.168.122.88`（DHCP） |
| Docker | `26.1.5+dfsg1` |
| Docker Compose | `2.26.1-4` |
| AlgoOS API | VM 内 `8080`；本机通过 SSH 隧道映射到 `18080` |
| DOMjudge API | VM 内 `12345`（不冲突） |

容器：

| 服务 | 作用 | 关键配置 |
| --- | --- | --- |
| `postgres` | 状态库 | `postgres:17-alpine`，卷 `pgdata` |
| `redis` | 心跳/租约 | `redis:7.4-alpine` |
| `nats` | JetStream | `nats:2.11-alpine` |
| `minio` | 题包/产物 | pinned Chainguard MinIO |
| `api` | FastAPI + 迁移 + 题包导入 | 端口 `8080:8080` |
| `control` | 调度循环 | 依赖 API healthy |
| `compile-01` | 编译 worker + agent | UID `10001`，无需特权 |
| `eval-01` | 评测 worker + agent | `privileged`、`cgroup: host`、`/sys/fs/cgroup` |
| `special-01` | 特判 worker + agent | 同 `eval-01` |

只有 `api` 发布宿主机端口；基础设施和节点只在 Compose 网络内通信。`eval-01` / `special-01` 与 worker 在同一容器内共享 UID、socket 和工作目录。

## 3. 镜像

`algoos-node:local` 由 [deploy/algoos-vm/Dockerfile](../../deploy/algoos-vm/Dockerfile) 三阶段构建：

1. **native**：`gcc:16`（GCC 16.2.0，Debian trixie）编译 `nodes/workers/public/cpp`。
2. **python**：安装 Python 3.13、`uv 0.13.9`，执行 `uv sync --frozen --no-dev --python /usr/bin/python3`。
3. **runtime**：保留 g++ 16（compile worker 需要编译选手代码）、Python venv、原生 worker 二进制和入口脚本；默认用户 `algoos`（UID 10001），eval/special 以 root 运行。

构建：

```bash
cd ~/algoos-src
docker build -f deploy/algoos-vm/Dockerfile -t algoos-node:local .
```

> `gcc:16` 把 `g++`/`gcc` 安装在 `/usr/local/bin`，而 AlgoOS 编译配置默认调用 `/usr/bin/g++`。镜像内已补符号链接；缺少时所有提交会以 `SE` + `child setup stage 12` 结束。

本次镜像：

| 项 | 值 |
| --- | --- |
| 镜像 | `algoos-node:local` |
| 镜像 ID | `sha256:d5db075b0e551e93f0be3ad00628c05d074f75ccd97bd63694cf6f5b32a73faa` |
| 大小 | 1.77 GB |
| 基础编译器 | GCC 16.2.0 |
| Python | 3.13（Debian trixie） |
| uv | 0.13.9 |
| PostgreSQL | 17.12（`postgres:17-alpine`） |
| Redis | 7.4.12 |
| NATS | 2.11.17 |
| MinIO | `RELEASE.2026-11-12T01-15-23Z`（Chainguard，pinned digest） |

## 4. 启动

```bash
cd ~/algoos-src/deploy/algoos-vm
cp .env.example .env
docker compose up -d
docker compose ps
```

Compose 会等待 PostgreSQL/Redis healthy、API `/healthz` 通过后，再启动 control 和三个节点。

从 Windows 查看 API/页面，在 WSL 建隧道：

```bash
wsl -d Ubuntu -- ssh -N -L 0.0.0.0:18080:127.0.0.1:8080 \
  -i /home/xyh/.ssh/algoos_lab_ed25519 domjudge@192.168.122.88
```

然后打开 `http://localhost:18080/`（AlgoOS 页面）或 `http://localhost:18080/docs`（OpenAPI）。

## 5. 健康检查

```bash
curl -fsS http://127.0.0.1:8080/healthz
docker compose exec api algoos nodes
docker compose exec api algoos problems
```

本次结果：`/healthz` 返回 `{"status":"ok","node":"control-01"}`；四个节点均为 `ALIVE`：

| 节点 | 角色 | 槽位 | 状态 |
| --- | --- | --- | --- |
| `control-01` | control | 1 | ALIVE |
| `compile-01` | compile | 2 | ALIVE |
| `eval-01` | eval | 2 | ALIVE |
| `special-01` | special | 2 | ALIVE |

## 6. AC / CE 验证

题目使用 fixture `a_plus_b`（AlgoOS 的 “hello” 类比），语言 `cpp17`，API `http://127.0.0.1:8080`。

### 6.1 AC

源码：[tests/fixtures/submissions/a_plus_b.cpp](https://github.com/Robert-sudo531/AlgoOS/blob/Maybe-Final/tests/fixtures/submissions/a_plus_b.cpp)

```bash
docker compose exec -T api algoos submit --problem a_plus_b \
  --file /opt/algoos/tests/fixtures/submissions/a_plus_b.cpp \
  --language cpp17 --api http://127.0.0.1:8080
```

结果：

| 字段 | 值 |
| --- | --- |
| `file_id` | `470ddcb5-4b08-4b9b-8fee-69a19b838993` |
| `status` | `FINAL` |
| `verdict` | `AC` |
| `reason` | `NONE` |
| `submitted_at` | 2026-12-04T11:48:37.829585+00:00 |
| `finalized_at` | 2026-12-04T11:48:39.425699+00:00 |
| `evaluation_mode` | `ordered_short_circuit` |

两个测试点均为 `state=DONE`、`verdict=AC`（同一源码哈希重复提交，命中 eval 缓存，`cache_hit=true`）：

| test | node | cpu_ms | wall_ms | mem_bytes | memory_source |
| --- | --- | --- | --- | --- | --- |
| `01` | `eval-01` | 2 | 20 | 0 | `cgroup_peak` |
| `02` | `eval-01` | 2 | 6 | 806912 | `cgroup_peak` |

`memory_source=cgroup_peak` 说明 eval 使用宿主 cgroup v2，而不是回退到 rlimit 模式。

### 6.2 CE

源码：[tests/fixtures/submissions/compile_error.cpp](https://github.com/Robert-sudo531/AlgoOS/blob/Maybe-Final/tests/fixtures/submissions/compile_error.cpp)

```bash
docker compose exec -T api algoos submit --problem a_plus_b \
  --file /opt/algoos/tests/fixtures/submissions/compile_error.cpp \
  --language cpp17 --api http://127.0.0.1:8080
```

结果：

| 字段 | 值 |
| --- | --- |
| `file_id` | `874633ea-f94f-4c4d-9621-9afa0cf17421` |
| `status` | `CE` |
| `verdict` | `CE` |
| `reason` | `COMPILE_ERROR` |
| `per_test` | `[]` |

`compile_log` 摘要：

```text
source.cpp:2:13: error: expected ';' before '}' token
    2 |     return 0  // 故意缺少分号，用于验证编译错误 CE。
      |             ^
      |             ;
```

### 6.3 特判路径

额外提交 `special_pair` + `tests/fixtures/submissions/special_correct.cpp`（`file_id=f9d030af-68c9-4fa9-b52b-93e55aafb8f9`），得到 `status=FINAL`、`verdict=AC`；三个测试点的 `judge_mode=special`、`source=special`，`checker_hash` 为 `sha256:fc968aaad9377307e50de5063b4e639c6cbd2db8e90b92cdfc75266cc5fd1f04`。这说明 checker 构建和特判路径也在 Compose 栈内正常工作。

### 6.4 首次尝试的 SE

第一次提交时 AC/CE 都返回：

```text
status=FINAL, verdict=SE, reason=SYSTEM_ERROR
compile_log="child setup stage 12: No such file or directory"
```

原因：`gcc:16` 镜像的 `g++` 位于 `/usr/local/bin/g++`，AlgoOS 默认调用 `/usr/bin/g++`，`execv` 返回 `ENOENT`。在 Dockerfile runtime 层补 `g++`/`gcc` 符号链接后，AC/CE 均通过。

## 7. 与 DOMjudge 顺序切换

两套栈可以同时运行做连通性检查；正式计时前停掉另一套：

```bash
# 停 DOMjudge，跑 AlgoOS
docker compose -f ~/domjudge/docker-compose.yml stop
docker compose -f ~/algoos-src/deploy/algoos-vm/docker-compose.yml start

# 反向切换
docker compose -f ~/algoos-src/deploy/algoos-vm/docker-compose.yml stop
docker compose -f ~/domjudge/docker-compose.yml start
```

对照时的共同条件：同一 VM 规格、同一题包/测试数据、同一编译器与编译参数、同一时限、同一 validator/checker、同一槽位数；每配置至少 3 次重复，报告 p50/p95/方差。

## 8. 已知限制

- 镜像在目标 VM 内用 `-march=native` 构建；不要跨 CPU 搬运。
- `eval-01`/`special-01` 需要 `privileged` + `cgroup: host` + 可写 `/sys/fs/cgroup`；当前实测 cgroup 控制器包含 `memory`、`cpu`、`pids`。如果换宿主后不可用，可临时设置 `ALGOOS_SANDBOX_MODE=portable`，但结果必须标注“非全沙箱”，不能与 DOMjudge 的 chroot/cgroup 开销直接比较。
- `minio` 使用 pinned Chainguard 镜像；上游 `minio/minio` 在当前网络被拒绝。若 cgr.dev 不可达，`ALGOOS_S3_MODE=moto` 只能做连通性验证，不能写成 MinIO 验收。
- 本次 bring-up 期间 DOMjudge 容器仍在运行；正式性能数据需要按第 7 节切换后采集。

## 9. 相关文件

- [deploy/algoos-vm/README.md](../../deploy/algoos-vm/README.md)
- [deploy/algoos-vm/Dockerfile](../../deploy/algoos-vm/Dockerfile)
- [deploy/algoos-vm/entrypoint.sh](../../deploy/algoos-vm/entrypoint.sh)
- [deploy/algoos-vm/docker-compose.yml](../../deploy/algoos-vm/docker-compose.yml)
- [DOMjudge 对照虚拟机部署](domjudge_vm.md)
- [AlgoOS 集群部署](https://github.com/Robert-sudo531/AlgoOS/blob/Maybe-Final/docs/operations/cluster_deployment.md)
