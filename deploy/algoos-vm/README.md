# AlgoOS 单 VM Docker Compose 部署

按 DOMjudge 的方式，把 AlgoOS 的后端放进一个 Docker Compose 栈：PostgreSQL/Redis/NATS/MinIO + API + control + compile/eval/special 节点。只发布 API 的 `8080`，其余服务走 Compose 内网。

完整背景、实测记录和与 DOMjudge 的切换方式见 [docs/operations/algoos_vm.md](../../docs/operations/algoos_vm.md)。

## 文件

- `Dockerfile`：三阶段构建（GCC 16 原生 worker、Python 3.13 venv、运行时镜像）。
- `Dockerfile.dockerignore`：限制构建上下文。
- `entrypoint.sh`：`api` / `control` / `node <role> <id>` 三种模式；节点模式在同一容器里启动原生 worker 和 Python agent。
- `docker-compose.yml`：基础设施、API、control、compile-01、eval-01、special-01。
- `.env.example`：凭据和 sandbox 模式模板。

## 快速启动

```bash
# 在仓库根目录构建镜像（必须在目标 VM 上构建，-march=native）
docker build -f deploy/algoos-vm/Dockerfile -t algoos-node:local .

cd deploy/algoos-vm
cp .env.example .env
docker compose up -d
docker compose ps
```

API：`http://127.0.0.1:8080/`，健康检查 `http://127.0.0.1:8080/healthz`。

从 Windows 查看页面，在 WSL 建隧道：

```bash
wsl -d Ubuntu -- ssh -N -L 0.0.0.0:18080:127.0.0.1:8080 \
  -i /home/xyh/.ssh/algoos_lab_ed25519 domjudge@192.168.122.88
```

然后打开 `http://localhost:18080/`（AlgoOS 页面）或 `http://localhost:18080/docs`。

## 验证

```bash
docker compose exec api algoos nodes
docker compose exec api algoos problems

docker compose exec -T api algoos submit --problem a_plus_b \
  --file /opt/algoos/tests/fixtures/submissions/a_plus_b.cpp \
  --language cpp17 --api http://127.0.0.1:8080
docker compose exec -T api algoos status <file_id> --api http://127.0.0.1:8080

docker compose exec -T api algoos submit --problem a_plus_b \
  --file /opt/algoos/tests/fixtures/submissions/compile_error.cpp \
  --language cpp17 --api http://127.0.0.1:8080
```

AC 期望 `status=FINAL`、`verdict=AC`；CE 期望 `status=CE`、`verdict=CE`、`reason=COMPILE_ERROR`。

## 与 DOMjudge 顺序切换

```bash
# 停 DOMjudge，跑 AlgoOS
docker compose -f ~/domjudge/docker-compose.yml stop
docker compose -f ~/algoos-src/deploy/algoos-vm/docker-compose.yml start

# 反向切换
docker compose -f ~/algoos-src/deploy/algoos-vm/docker-compose.yml stop
docker compose -f ~/domjudge/docker-compose.yml start
```

## 注意

- `eval-01` / `special-01` 需要 `privileged`、`cgroup: host` 和 `/sys/fs/cgroup` 可写；如果全沙箱启动失败，在 `.env` 设置 `ALGOOS_SANDBOX_MODE=portable` 仅做连通性验证，正式对照保持 `full`。
- 镜像内编译了 `-march=native`，只在同一台 VM 构建和运行，不要跨 CPU 搬运。
- `.env`、`restapi` 类凭据不要提交；本地默认密码只用于实验。
