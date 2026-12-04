# Debian 离线发布与 Worker 克隆

宿主负责 KVM/QEMU、libvirt、虚拟磁盘、二层桥和控制台。安装、代码发布、回放和数据服务在来宾内完成。早期 Ubuntu 部署经历保存在 `docs/archive/deployment/`，当前使用本目录的 Debian 离线路径。

1. 在准备环境校验 Debian DVD 的签名与哈希，制作补充依赖盘。准备相同 assets/os/amd64 的 APT 包闭包、目标 Python、uv、锁定的 wheels、C++ 运行库与编译器、cloud-init、xorriso、data 所用引擎和 Compose，以及 `docker save` 的镜像归档。盘内包索引与缺少的包见[实施方案](../../docs/design/debian_offline_worker_pools.md)。
2. 在目标 assets/os/CPU 模型的准备 VM 中构建 Worker、规划器和 Python wheel，保存版本。运行 `uv build --wheel`，然后用 `stage_release.py` 按角色组装。例子如下。依赖盘仍需在空白断网来宾里验证包闭包、ABI 和镜像可启动性。
3. 创建各角色的关机母盘。在模板内装 release、创建服务账号 `algoos`、安装 NoCloud、配置串口登录。执行 `bash /opt/algoos/deploy/scripts/install_node.sh --install-only eval` 安装单元，清理首启状态、旧身份与任务后关机。母盘用不可变版本管理。
4. 在准备机为每个节点生成独立 seed。该命令还输出一个无凭据的 `seed.iso.json`，记录节点、IP、MAC、slots、instance-id 和 ISO SHA-256。把 ISO 及 JSON 一同交给宿主。每个 seed 包含实例凭据，按实例限权保管。
5. 宿主定义并启动 `network.xml`，执行克隆预演，核对资源预算后使用 `--apply`。每台配置一张 virtio 私网网卡。已有域会比对 MAC、私网、磁盘与槽位；遗留子盘要求先检查。工具操作由锁串行保护，同一块可写子盘只能属于一个域。
6. 在 control 核对每台的心跳、槽位与 release，两个 eval 都运行过任务后开始回放。克隆命令返回表示域已导入并开始启动；首启是否完成需从来宾控制台和 control 的节点列表验收。较多节点建议按每批 2～4 台创建，记录每批健康状态。

```bash
# 准备环境。先构建 wheel、目标 Debian 原生程序与规划器。
uv run python deploy/offline/stage_release.py --role eval \
  --wheel dist/algoos-1.0.0-py3-none-any.whl --build build/cpp \
  --dependencies /path/to/prepared-media --output /path/to/eval-release

# /path/to/eval-release/algoos 装入模板 /opt/algoos。
# 建立该角色的 uv venv，并从离线依赖盘安装锁定依赖与项目 wheel。
uv run python deploy/offline/make_seed.py eval 2 --slots 2 \
  --instance-id eval-02-v1-001 --env /private/eval-02.env --output eval-02-seed.iso

# 宿主预演。假定模板与 seed 在 /var/lib/libvirt/images/algoos 下。
deploy/offline/clone-workers.sh eval 2 full
# 核对后才添加 --apply；linked 模式使用只读母盘加每台独立 overlay。
```

模板路径为 `templates/eval-v1.qcow2`，seed 为 `seeds/eval-02-seed.iso`，实例盘为 `instances/eval-02.qcow2`。用 `ALGOOS_IMAGES` 指定其他存储根，`ALGOOS_MEMORY_MIB` 指定单机内存。vCPU 取 seed 的 slots，同一值同时传给 Agent 和原生 Worker。原先生成的无 JSON 配套 seed 需重新制盘。

control 和 data 从 Debian DVD 单独安装。data 的 Compose 见 `nodes/data/deploy/compose.yml`，需配置来宾 IP、账号和凭据，使用 `docker load` 后以 `docker compose --env-file /etc/algoos/data.env -f /opt/algoos/deploy/data/compose.yml up -d --pull never` 启动。control 与所有 Agent 使用 data 的私网地址；NATS 客户端的 `ALGOOS_NATS_TOKEN` 与 data 的 `NATS_TOKEN` 一致。来宾内部防火墙只开放需要的服务端口。

发布工具可组装与校验现有物料。真实离线装机验收需要完整介质、模板首启、来宾权限和持久卷重启记录。本轮脚本测试用临时目录和配置盘完成，KVM 批量导入在部署阶段执行。
