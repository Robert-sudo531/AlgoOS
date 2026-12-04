# AlgoOS 分池重构与 Debian 离线集群实验方案

2026-12-03 修订。本文是下一轮实现与部署的设计。仓库已有三个 C++ Worker、对应的 Python Agent、控制面和五场 Codeforces 的题包与源码。2026-12-04 的代码实施与测试结果列于下节，后续章节保留完整部署设计。本轮拟交付的能力是按池阅读和发布、从 DVD 断网复建集群、按 inventory 批量扩容，以及让离线规划影响真实派单。已有四机验证记录和新六机方案分别留证。[已有实现与验证记录](../status/implementation_status.md) · [完整实施总案](../requirements/distributed_implementation_plan.md)

## 本轮已接入的入口

2026-12-04 已将三个池的 C++、Python、单元和配置归到独立目录，支持根 CMake 统一构建和 uv 多包发布。语言标准沿 API→编译 profile→原生 Worker 传递，C 和 C++ 分别调用 gcc 与 g++。CLI 直接导入各池正式包。实际阅读入口见[三个执行池](../../nodes/workers/README.md)。

- 选手标准支持 C90/99/11/17/23、C++98/03/11/14/17/20/23 及对应 GNU 方言。CLI 例如 `algoos submit --problem a_plus_b --file tests/fixtures/submissions/a_plus_b.c --language c11`，网页可以选择标准。API 缺省 cpp17，CLI 对 .c 缺省 c17。平台的 C++23 与选手标准分别配置。[编译允许清单](../../protocol/policy_v1.json)
- 正式题包先转换并校验文件，例如 `uv run python -m experiments.runner.prepare_codeforces assets/contests/codeforces991 --output /var/lib/algoos/problems`，随后让 control 的 `ALGOOS_PROBLEMS_DIR` 指向转换结果并导入。991 A–E 使用普通比较；F 用本地适配的表达式 checker，依赖可信标准答案的最短长度。原始测试点与源码字节均按归档保存。[题包转换](../../experiments/runner/prepare_codeforces.py) · [F checker](../../experiments/checkers/cf991f.cpp)
- 从 control 回放 `uv run python -m experiments.runner.replay_codeforces assets/contests/codeforces991/sources.zip --api http://10.77.0.10:8080 --output run.jsonl --count 100 --dialects experiments/profiles/cf991_dialects.json`。在集群内配置 API token。主实验的 API 限速由 `ALGOOS_SUBMIT_RATE_LIMIT` 设置，0 为关闭默认的每分钟 30 次限制。记录 manifest、原提交 ID、源代码哈希、标准、原始到达时刻、实际发出时刻和最终判定。默认题目 ID 为 cf991A，支持配置格式和到达倍速。[回放器](../../experiments/runner/replay_codeforces.py)
- 未注明标准的原标签用显式映射处理，示例将 GNU C 映射到 gnuc99、GNU C++ 映射到 gnucpp98、MS C++ 映射到 cpp17。这是目标 Linux 环境的兼容实验配置，原编译器版本和位宽保留在 programmingLanguage 字段中。每轮归档映射及不兼容导致的 CE。回放前会检查语言、源码、窗口与 ID，失败时在发送前提示。[映射样例](../../experiments/profiles/cf991_dialects.json)
- 离线规划支持交互文本和包含角色、到达时间、内存、缓存、对象、依赖图的 JSON。可以为候选机器列 allowed_roles，枚举可行池配比，再运行任务贪心或退火。把 JSON 或 TSV 计划交给 control 的 `ALGOOS_PLACEMENT_PLAN`，评测派单核对存活和空槽，结果保留计划与回退原因。compile/special 按计划配置角色和槽位，任务继续由共享消费者领取。[规划器输入、成本假设与执行契约](../../planning/README.md)
- Debian 角色发布包、每台的配置盘、哈希清单、单独 data 配置和 Worker 克隆工具已加入。发布包组装从已有 wheel、原生程序与依赖盘取材，完整离线物料仍需在空白来宾验收。[离线部署入口](../../deploy/offline/README.md)

## 1. 先按一份提交读懂三个池

“池”是能领取同一类任务的一组节点。以 `eval-02` 为例，它是一台独立 VM，有自己的磁盘、缓存、节点 ID 和槽位。来宾内有两个常驻进程。Python Agent 负责跨机取任务和文件，C++ Worker 通过本机 Unix socket 接受任务、启动受限子进程并返回证据。再开一个执行线程只增加这台机器的槽位，克隆一台 VM 才会增加调度器可以选择的节点。

| 读哪个池 | 任务从哪里来 | 这台 VM 做什么 | 谁接手 |
|---|---|---|---|
| 编译池 `compile` | Agent 从 NATS 的共享消费者领取 `algoos.compile.task` | 从 data 下载源码，调用本机 C++ 编译服务，上传产物或编译日志 | control 消费 `algoos.compile.result`。CE 收敛，编译成功才放行各测试点 |
| 评测池 `eval` | control 选定节点，Agent 订阅 `algoos.eval.task.<node_id>` | 按哈希读取或下载程序和数据，C++ 执行、限额、比较普通答案。需要 checker 时 Agent 上传输出、发特判任务 | 普通结果由 control 聚合。特判回复回到原 eval 的 Agent，节点失联时走 fallback |
| 特判池 `special` | Agent 从共享特判消费者领取 `algoos.special.task` | 取 checker、输入、标准答案及选手输出，交给本机 C++ 运行 checker | 按原 eval 的 ID 回复；无法送达时按协议发 `algoos.fallback`，由控制端收敛 |

两个不同 VM 通过私网 TCP 联系 data。同一 VM 的 Agent 与 Worker 通过 `/run/algoos/<node_id>.sock` 通信。首次阅读可以从现有 eval Agent 的任务处理函数跟到 C++ 服务，再回到调度器查看是谁选中了它。[Eval Agent](../../nodes/workers/eval/agent/algoos_eval/agent.py) · [C++ EvalService](../../nodes/workers/eval/cpp/eval_service.cpp) · [在线调度器](../../nodes/control/python/algoos_control/scheduler.py) · [协议主题表](../../protocol/policy_v1.json)

## 2. 当前源码目录与模块边界

```text
nodes/
  control/
    python/                 API、CLI、Web、调度、聚合
    systemd/
  data/
    python/algoos_data/      database.py、object_store.py、broker.py
    migrations/
    deploy/
  workers/
    public/
      cpp/                  公共协议、沙箱、socket 与比较器
      python/               algoos_nodes、algoos_config、algoos_protocol
    compile/                cpp/、agent/、config/、systemd/
    eval/                   cpp/、agent/、config/、systemd/
    special/                cpp/、agent/、config/、systemd/
planning/                   直接放 C++ 模型、求解器、CLI、测试与示例
```

根 CMake 构建公共内核与各池，Worker 产物位于 build/cpp。根 pyproject.toml 将分布于各模块的独立 Python 包一起构建为 wheel。包名表达职责，源码目录表达节点归属。公共模块由各角色复用，数据访问客户端随调用方运行。安装器与离线发布工具按这个目录挑选角色单元。[节点阅读入口](../../nodes/README.md) · [目录规范](../development/file_structure.md)

## 3. 离线规划器怎样改变实际部署和派单

1. **用户输入。** 在 control 运行拟建的 `algoos-plan`，交互输入机器数 n，再逐台输入名称、允许角色、vCPU、槽位、内存、缓存、相对算力、到 data 的双向有效带宽和 RTT。批处理可读取同格式 JSON。机器参数来自来宾内的基准测试；题目输入含版本、各阶段耗时估计、输入规模、字节数、峰值内存、checker 类型和预计到达量。历史成本用独立校准集测量。
2. **共同模型。** 将一份提交展开为编译→测试点→按需特判的依赖图。仿真推进到实际或预计到达时刻；文件按哈希和节点缓存计算，链路传输用对象字节数 × 8 / 有效 bit/s 加往返时延，按共享带宽更新占用。每次指派更新槽位、内存和缓存。角色、内存、磁盘上限是硬约束。成本可用归一化的完工时间、网络字节和池间负载不均衡加权，记录权重与归一化基准。
3. **两个求解器。** 贪心每次从可运行任务中取预计耗时较长者，试算兼容节点，选预计完成最早的可用槽。模拟退火从同一贪心解出发，随机移动任务、交换同角色任务或移动题包副本；对变差量 Δ 按 `exp(-Δ/T)` 接受，保留最优可行解，记录温度、预算和种子。固定节点角色时只比较放置算法；允许调整池配比时，在相同 vCPU、内存总额下枚举可行池数量，分别求解。
4. **两份输出。** `inventory-proposal.json` 给出各池机器数、模板、槽位和配额，作为下一轮克隆清单的输入。`plan.json` 含版本、输入哈希、每个任务的首选节点、题包预热清单、预计成本及 seed。规划器只计算，两份文件经校验分别交给部署者和 control。未知的编译产物在首次生成后才能按 hash 预热。
5. **接上现有系统。** 先按 inventory 启动机器，在 control 核对心跳和计划版本，然后预热并记录命中。运行中 control 用本次提交 ID 与原始 trace ID 的映射寻找计划，再检查角色、存活与槽位，符合才定向派发，否则由在线策略接手并记录原因。目前 eval 已支持定向派单，compile/special 采用共享消费者。第一阶段对后两池只实施台数与槽位计划；若实验声称逐任务指定编译或特判节点，须先补定向 subject、消费者和回退测试。导出 `plan_id,task_id,planned_node,actual_node,fallback_reason` 验证兑现率。
6. **实验信息边界。** 已知整批到达和题目组成的规划按批处理实验报告。要模拟比赛现场，在赛前冻结仅由其他场次或历史时间窗估计的权重，或按过去时间窗滚动更新。原站最终 verdict、实测完成时间及未来提交留给事后分析。规划时间、预热时间、回放完工时间和含准备成本的总时间分列。[原型与详细算法契约](vm_cluster_and_task_planning.md#5-c-预规划器的输入算法与执行契约)

## 4. 六台 VM 与一座隔离网桥

| 来宾 | 例示地址（均为 /16） | 起步规格（vCPU / GiB） | 运行内容 |
|---|---|---|---|
| control | 10.77.0.10 | 2 / 3 | Python API、调度与聚合、离线 C++ 规划器、回放与数据导出 |
| data | 10.77.0.20 | 2 / 6 | PostgreSQL、Redis、NATS JetStream、MinIO；独立持久数据盘 |
| compile-01 | 10.77.1.1 | 2 / 3 | 编译 Agent、Worker、选手编译工具链 |
| eval-01、eval-02 | 10.77.2.1、10.77.2.2 | 各 2 / 3 | 各自的 Agent、Worker、缓存和槽位 |
| special-01 | 10.77.3.1 | 1 / 2 | 特判 Agent、Worker 和 checker 运行环境 |

起步合计 11 vCPU、20 GiB 来宾内存，另留宿主、QEMU、磁盘缓存及存储空间。配置值用于起步，正式结果附实际配额、CPU 模型和槽位。宿主只提供 KVM/QEMU、libvirt、虚拟磁盘、虚拟网卡和控制台。题包、回放、监控、数据库和对象存储均在来宾。离线制盘由独立准备机完成，宿主仅挂载介质。若团队只有这一台物理机，可在单独的准备环境制盘，再以只读介质交给隔离实验网。

新建独立 libvirt 网络，和已有 `default`、`algoos` NAT 网络并存。每个实验域只接下面网络的一张 virtio 网卡。地址与名称通过 seed 固定，在各来宾写同一份必要的 `/etc/hosts` 映射。桥无业务 IP、无物理上联、无转发与 DHCP；来宾无默认路由和公网 DNS，管理使用 `virsh console`。显式检查 IPv6 默认路由及来宾第二张网卡。来宾之间保持内网连通，时间可由 control 在内网提供，回放的端到端时差用回放器自身单调时钟测量。[libvirt 隔离网络定义](https://libvirt.org/formatnetwork.html#isolated-network-config)

```xml
<network>
  <name>algoos-lab</name>
  <bridge name="virbr-alab" stp="on" delay="0"/>
</network>
```

将该定义作为新网络执行 `virsh net-define <xml路径>`、`virsh net-start algoos-lab` 和 `virsh net-autostart algoos-lab`（示例管理命令均针对 `qemu:///system`）。一帧从 eval 的 virtio 网卡经 tap→桥→data 的 tap 到达 data VM。data 内的 Compose 将 4222、9000、6379 发布在自己的业务地址，5432 仅允许 control 等授权客户端访问，用来宾防火墙限制来源。当前 Compose 绑定 loopback，需要 data 专用配置；Worker 只获得所需服务的凭据。API 的 8080 也只在来宾网内使用。[现有 Compose](../../deploy/compose/docker-compose.yml) · [数据端类图与事务](vm_cluster_and_task_planning.md#4-数据库类图与事务)

## 5. 用 Debian DVD 从零离线安装

**实际介质。** 仓库文件 `assets/os/debian-13.8.0-amd64-DVD-1.iso` 为 3,964,551,168 字节（3.96 GB，约 3.69 GiB）。读取 `.disk/info` 确认为 Debian 13.8.0 Trixie 官方 amd64 DVD Binary-1 标识。本地 SHA-512 如下。入库时在准备机从 Debian 取得同一版本的 `SHA512SUMS` 与签名，先用可信 Debian CD 签名钥验证清单，再比对文件。本次核对了本地内容，与发布方签名的比对待做。[Debian 镜像校验说明](https://www.debian.org/CD/verify)

```text
1f0d11daf546bf7e081fb2064aba1d8e3a6208a4ee71dcc4818c298beca23b63f852c4e48fb558702c6471521c3d72e0a84b83b6cf44eeda4e27498192cd9e43
```

逐项查过该盘 main、contrib、non-free-firmware 的 amd64 包索引。有 `python3 3.13.5-1`、`build-essential`、默认 `g++` 14 系列和 `openssh-server`；没有名为 `cloud-init`、`cmake`、`libjson-c-dev`、`libseccomp-dev`、`docker.io`、`uv` 或 `g++-16` 的包。DVD-1 足够安装基础系统，离线发布还需一张项目盘。建议准备以下介质。

| 介质 | 放什么 | 谁使用 |
|---|---|---|
| Debian DVD-1 | 安装程序、基础系统和盘内软件包 | 新建的 control、data 和 Worker 母盘 |
| 版本化项目盘 `algoos-release-<版本>.iso` | Debian 13 amd64 签名本地 APT 仓库及传递依赖，cloud-init、构建/运行库、与 CPU 模型兼容的工具链；固定 uv、Python 和 wheelhouse、项目 wheel、原生程序与 unit、协议/迁移、OCI 镜像归档、题包/源码/trace 与 SHA-256 清单。较大数据可单列只读数据盘 | 模板只安装对应角色所需内容；比赛归档仅交给 control/data。重复构建固定 Debian 快照和包版本 |
| 每台 VM 的 `CIDATA` 配置盘 | 同名的 `meta-data`、`user-data`、`network-config` 文件，内容按单台 inventory 渲染 | 该实例首启使用，包含敏感配置时按实例限权保管。仓库仅保存占位模板 |

**安装顺序**

1. 在准备机用同版本、同架构的干净 Debian 环境制作项目盘。项目 C++ 构建遵循 GCC 16.1.1/C++23，测试用 ASan/UBSan；固定 Python 3.14.6 与 uv 0.11.32 并准备匹配 ABI 的 wheel（项目最低要求 Python 3.13）。如使用预编译 Worker，仍需携带运行库和编译选手源码所需工具链。`-march=native` 要在与实验 VM 相同的 CPU 模型中构建。选手代码的编译参数独立取自 `cpp_baseline_v1`，两套评测平台对齐该设置。
2. 新建空白 qcow2，挂 DVD 安装最小系统。模板安装可先用 `--network none`，在安装器选择跳过网络配置、拒绝网络镜像。基础系统重启后换挂项目盘，从签名的 `file:` 仓库或光盘安装包，只启用本地源。配置串口及 `serial-getty@ttyS0`，验证能从 libvirt 控制台登录，再封盘。[Debian 安装器说明](https://www.debian.org/releases/trixie/amd64/ch06s03.en.html)
3. 项目依赖从 `uv.lock` 为目标 Python/平台导出带哈希的依赖并验证 wheelhouse 完整；在来宾用 `uv venv --nodes/control/python <本地解释器> /opt/algoos/.venv`，用 `uv pip install --nodes/control/python <venv解释器> --no-index --find-links <wheel目录> --require-hashes -r <锁定依赖文件>` 安装，再按介质哈希校验项目 wheel 并以 `--no-deps` 装入该 venv。设置 `UV_PYTHON_DOWNLOADS=never`，在无外网的空 VM 验证安装、动态库与 CLI。用共享 release 结构提供 unit 引用的 `/opt/algoos/build/cpp/`、协议和迁移路径。
4. data 从项目盘离线安装容器引擎及 Compose，`docker load` 导入固定镜像归档，核对本地标签、镜像 ID 和归档哈希；在自己的数据盘上建卷，以 `docker compose up -d --pull never` 启动。control 做数据库迁移、建 bucket/stream、导入题包和配置账号。DOMjudge 对照所用 domserver、judgehost 及其依赖也在准备机固定版本并打包，实验时在来宾内切换至对应快照。
5. 在业务网只有一张私网网卡、无默认路由的状态下从空模板重做一次。合格证据包括包版本和哈希、缺包数为零、服务可达、断网重启后的真实提交与结果。仓库的 Ubuntu 云镜像下载、apt 更新、git clone 和 NAT 引导属于旧路径，Debian 离线版需要新的介质安装入口。[旧 KVM 脚本](../archive/deployment/ubuntu_kvm.md) · [旧 cloud-init](../archive/deployment/ubuntu_cloud_init.md)

## 6. 从一块母盘批量克隆同类 Worker

### 6.1 只做一次的模板

以扩评测池为例，做一块 `eval-v1.qcow2` 母盘。模板内已有 Debian、已校验的 eval release、`algoos` 服务账号、可用的 NoCloud 和串口。compile、special 可以从同一 Debian 基础系统分别封装为角色母盘。每个池只维护一份在用的版本。data 的数据库卷、选手提交、模板制作者的私钥和运行中的任务均不进入 Worker 母盘。

1. 从模板的**临时副本**做过角色冒烟后，回到干净模板。分开“安装 unit”和“启用实例”；现有安装器会立即启动服务，只在克隆机写完身份和凭据后调用适配后的启用步骤。清理模板的节点 JSON、work/cache、租约、实例凭据、旧 SSH host key；检查 D-Bus 的 machine-id 与系统 machine-id 一致。使用来宾内 `cloud-init clean --logs --machine-id` 清理首启状态（或在停机的模板副本上用 virt-sysprep 选择对应操作），保证下次启动重建 machine-id 和 host key。固定 NoCloud 本地数据源，清除与其冲突的网络配置，验证 Debian 的网络渲染器会按 MAC 配地址。[virt-sysprep 模板操作](https://libguestfs.org/virt-sysprep.1.html) · [NoCloud 配置盘](https://cloudinit.readthedocs.io/en/latest/reference/datasources/nocloud.html)
2. 正常关机，在离线磁盘上检查 qcow2、记录母盘 SHA-256、release 版本、虚拟 CPU 模型、启动模式和磁盘路径。母盘置为只读，之后只启动子盘。更新镜像时发布 `eval-v2`，已有子盘继续引用原路径与原版本。若使用 UEFI，每个域单独分配可写 NVRAM；模板和子域使用一致的固件与 machine type。
3. 在准备机从 inventory 渲染每台的 seed。以 `eval-02` 为例，`meta-data` 的 `instance-id` 可取 `eval-02-v1-001`，`local-hostname` 取 `eval-02`。同一 VM 重启保留 instance-id，重装使用新代次。NoCloud 的 `network-config` 写 `version: 2`、网卡的 `match.macaddress`、`addresses: [10.77.2.2/16]`，关闭 DHCP4/6 和 RA。来宾网卡 MAC 与域 XML 中一致。用 `cloud-localds --network-config=network-config eval-02-seed.iso user-data meta-data` 生成本地配置盘，由宿主作为只读光驱交给该 VM。
4. `user-data` 调用发布包内的首启程序。它核对 hostname、角色、节点 ID 和地址，为本节点生成 `/etc/algoos/nodes/eval-02.json`、`/etc/algoos/algoos.env`、`/run/algoos/eval-02.sock` 对应的配置及 work/cache 目录。实例 unit 启用顺序为 Worker 就绪、Agent 连接，随后验证首个心跳。现有脚本默认 `max_parallel=2` 且只在不存在时写配置，unit 也固定 `--workers 2`；适配器要从 inventory 的同一 `slots` 值生成二者，遇到已有冲突身份就停止该实例。每台 VM 独立节点凭据；同一角色共享消费组的约定随协议发布。[当前 eval 单元](../../nodes/workers/eval/systemd/algoos-eval-worker@.service) · [当前 Agent 单元](../../nodes/workers/eval/systemd/algoos-eval-agent@.service)

### 6.2 批量创建与重复执行

inventory 一行即一个域。例如要建 `eval-01…eval-16`，序号 i 取 1…16，节点名用至少两位十进制，地址 `10.77.2.i`，MAC 最后一个字节用 i 的两位十六进制。于是 `eval-16` 对应 `10.77.2.16` 和 `52:54:00:77:02:10`。compile、special 使用不同的角色字节和 IP 段。预检所有域名、MAC、IP、磁盘路径和 instance-id 的唯一性。示例地址规则支持每池 1…254；实际最大规模由宿主内存、CPU 和磁盘预算确定。

| 用途 | 子盘创建方式 | 代价与测量口径 |
|---|---|---|
| 实训演示、快速增减 Worker | 链接克隆，每台一份可写 qcow2 overlay，引用同一只读母盘 | 省空间、建盘耗时在目标存储上实测，共享底层块可能提高宿主页缓存命中。归档必须携带完整 backing chain |
| 正式性能对比 | 每台从同一母盘完整转换一次，得到无 backing file 的独立磁盘 | 需要更多时间和磁盘。两套系统使用同种磁盘格式、缓存模式及预热协议；完整复制仍可能受宿主页缓存影响 |

下面是**单行 inventory 的展开示例**，供实现批量工具时对照。假定域与目标文件尚不存在，宿主 libvirt 的存储池可读母盘和 seed，可写实例目录；母盘采用传统 BIOS、virtio 根盘，示例环境的 osinfo 数据库识别 `debian13`。实际脚本从 inventory 渲染这些参数，CPU 模型和模板相同。以下命令未在现役 VM 执行。[QEMU 磁盘命令](https://www.qemu.org/docs/master/tools/qemu-img.html)

```bash
# 示范实例 eval-02。由批量工具在预检之后择一创建子盘。
base=/var/lib/libvirt/images/algoos/templates/eval-v1.qcow2
disk=/var/lib/libvirt/images/algoos/instances/eval-02.qcow2
seed=/var/lib/libvirt/images/algoos/seeds/eval-02-seed.iso
qemu-img create -f qcow2 -F qcow2 -b "$base" "$disk"     # 链接克隆
# 正式对照将上一行替换为 qemu-img convert -O qcow2 "$base" "$disk"
qemu-img info --backing-chain "$disk"

virt-install --connect qemu:///system --virt-type kvm --import \
  --name eval-02 --vcpus 2 --memory 3072 --osinfo debian13 \
  --disk path="$disk",format=qcow2,bus=virtio \
  --disk path="$seed",device=cdrom,readonly=on \
  --network network=algoos-lab,model=virtio,mac=52:54:00:77:02:02 \
  --cpu host-passthrough --graphics none --console pty,target_type=serial \
  --noautoconsole
```

批量工具建议分四步。① 输出 dry-run 清单及预算，先试建一台；② 为缺失节点创建子盘和域，域由 libvirt 分配全新 UUID，每次最多同时启动 2～4 台，按磁盘吞吐调整；③ 等待 `cloud-init status --wait` 完成、角色 unit 正常并在 control 收到心跳，才把该节点计入可派单容量；④ 对照 inventory 导出实际域、IP、MAC、心跳槽位和 release 哈希。发现已有域则比对配置，一致的跳过，冲突的单列。中断后保留已成功项；只有磁盘而无域时先核对作业记录和 backing chain，再决定接续。禁止用同一个可写 qcow2 启动两台 VM。

缩容先停止向该节点派新任务，等已领取任务完成或重派并核对结果，再关机、归档或回收该实例。保留其他域仍引用的母盘。演示中可以先从 1 台 eval 加到 2 台，再在资源允许时批量扩到 4 或 8 台；16 是命名示例。若每台维持 3 GiB，16 台 eval 仅来宾内存就要 48 GiB，另计其他角色及宿主。

## 7. 用真实提交验收架构、扩容和规划

归档已覆盖五场、26 道题、76 组公开样例、2,428 个有配对答案的官方测试点；逐题按归档版本和哈希导入 `official_tests/`，公开样例用于冒烟。筛选后同场 C/C++ 源码 19,682 条，另有共享题另一组别的 1,020 条。以下为逐场扫描本地 `sources.zip/submissions.jsonl` 的结果。比赛时间窗按归档标记，C++ 按原语言名包含 `++` 筛选。[逐场题包、测试与源码清单](../../assets/contests/codeforces_archives.md)

| contestId | 同场 C/C++ 源码 | 同场赛时 C/C++ | 其中 C++ |
|---:|---:|---:|---:|
| 991 | 10,583 | 10,582 | 10,501 |
| 478 | 5,529 | 4,051 | 3,912 |
| 143 | 1,955 | 1,629 | 1,591 |
| 98 | 318 | 183 | 182 |
| 94 | 1,297 | 1,063 | 1,032 |

**推荐首场用 991。** 该场六题有 561 个正式测试点，10,582 个赛时 C/C++ 事件（含 81 条 C）足以同时取连续窗口和做整场回放。F 在这个子集中仅一条，覆盖特判和低频路径另配定向功能用例，保持主 trace 的原始热度。按 `(creationTimeSeconds, 数值 submission_id)` 排序，按相对首条的秒数回放，同秒并列，保留失败、重交和源码字节；同一哈希多次提交仍生成多个事件。验收前逐条检查归档的路径、源码大小、哈希及导入映射。原站参赛身份和缺失源码数无法由这份归档确认；原语言标签含旧 GNU/MS C++，按每条记录的标准选择编译 profile 后把环境引起的 CE 和其他判定差异单列。多解题或数值题先核验 checker 与容差，两个平台无法对齐的题列出排除原因。[991 题包](../../assets/contests/codeforces991/problems.json) · [991 源码统计](../../assets/contests/codeforces991/sources.json)

| 步骤 | 固定什么、改变什么 | 通过条件或观测量 |
|---|---|---|
| 离线重建与克隆 | 无外网，启动 control、data 以及各角色模板派生的四台 Worker，重复执行同一 inventory，再重启 eval-02 | 宿主 `virsh domiflist` 与 `net-dumpxml` 确认每台一张实验网卡；来宾 `ip route`、`ip -6 route` 无默认路由。SSH host key/machine-id/MAC/域 UUID 在节点间唯一，节点重启后身份稳定。control 看见两个不同 eval 心跳，两节点都真实执行过测试点 |
| 全链路冒烟 | data 已落盘，仅来宾内提交普通 AC、WA、CE 和需 checker 的用例；排空后重启 data | PostgreSQL 状态、MinIO 对象、NATS 消费和原节点回传可串到同一提交。data 重启后对象和最终判定可读。强制一个 eval 离线可观察重派及单一终态 |
| 策略试跑 | 先取 991 固定连续 100 条测单轮机时和结果一致性，再冻结一段连续 500 条作为多策略主窗口；记录起止 ID、哈希及逐题分布。完整 10,582 条用于预算允许的持续负载组 | 窗口取相同真实事件，系统间重放相同间隔；报告每轮提交数、实跑测试点、队列积压与完成时间。固定窗口的结果只代表该时段 |
| 在线堆与离线规划 | 固定总 vCPU、内存、池配比、到达轨迹与初始缓存。先比较 FCFS、SJF、老化 SJF、最早完成、缓存亲和；再固定在线回退策略比较无预规划、贪心、贪心+退火 | 对照 p50/p95 周转时间、吞吐、分池利用率、S3 下载字节、节点缓存命中率及计划兑现率。另列规划/预热成本，报告相同停止预算的多个 seed |
| Worker 数与异构 | 一组保持 eval 总槽、总 vCPU、总内存不变，将配额分给 1/2/4 台，另一组固定单机规格逐台增加。来宾内限速、测 RTT 与吞吐，记录实测算力 | 区分多节点自身的协调开销和增加资源的扩容收益；找出 CPU、compile、data 网络或磁盘先饱和的位置 |
| DOMjudge 对照 | 同一宿主顺序运行，匹配控制/数据及执行资源总额、CPU 模型、编译器、评测输入、checker、时限、停止策略及缓存处理。使用来宾内 HTTP 客户端；现有会拉起 LocalCluster 的 runner 需接收远程 API 地址 | 先比逐提交 verdict 和实际运行的测试点数。两端执行语义一致的组再比较端到端提交至终态时间、吞吐和 p95。归档不一致项与环境差异 |
| 缓存与重复实验 | 所有策略共享一份只读数据快照，每轮恢复各自的可写初态；冷组清空应用缓存，热组执行相同预热。固定存储模式，分别记录源码哈希、二进制哈希、题包与节点缓存命中及下载量 | 复用真实提交自然重复率。根据实际可观测计数报告编译复用；单凭相同源码或运行变快不能认定编译器命中。来宾页缓存和宿主页缓存单列，宿主状态未控制时仅称“应用冷缓存” |

实施顺序可用四个交付物验收。**第一步**交付可单独构建和阅读的三个池及可安装 release。**第二步**交付 ISO 清单、六台 manifest、从空盘安装和批量扩一台 eval 的证据。**第三步**交付可重复的 C++ 贪心/退火计划及首选与实际节点对照。**第四步**交付两套系统相同 trace 的判定对账、性能原始数据与重复实验区间。这样答辩可以围绕一个可测问题展开：在相同总资源下，把执行槽分布到更多节点、提前布置题包和任务，何时能抵消新增的通信、协调与准备开销？
