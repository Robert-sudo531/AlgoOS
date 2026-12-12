# 16 vCPU / 32 GiB 服务器部署试点

这台服务器只做一次端到端演习，用真实提交检查两套系统从建网、克隆、启动、判题到对账、恢复、归档的完整流程。已启动的 A2 W100 排空并归档，后续每条未验证的路径走一个代表配置。演习交付可复装的物料和清单、原始记录、问题与修复、复测证据以及正式机放行条件。拓扑、规划策略、CPU 与网络的性能比较在 80 vCPU 主机的正式轮开展。[80 vCPU 正式实验](server_experiment_80vcpu.md) · [试点复盘](server_pilot_16vcpu_retrospective.md)

## 2026-12-12 现场预检

A4 与 D1 已在这台 16 核宿主完成同一窗口的回放，各 10 AC、760 点，来源 ID、源码 SHA-256 和方言相同。两组均冷启动数据来宾，验证旧 C/C++ 源码与判定，并分别取得新 C17、C++17 的 AC。T2 的 DOMjudge 四种配置均完成 W100，99 AC、1 CE、7,509 点，预期的 daemon 都实际接单。A1、A2 同窗均已排空归档，A2 两台评测机分别完成 3,720 和 3,789 点。短窗演习已于北京时间 23:18 完成，详见配对、规划、整形和恢复的归档。[试点复盘](server_pilot_16vcpu_retrospective.md)

11:14（北京时间）从实例重启后的新地址连通，`vmx` 与 `/dev/kvm` 已可见。宿主安装 QEMU、libvirt 和 OVMF，KVM、vhost-net 与 cgroup 检查通过。续传后 1,153 项物料、DVD 哈希及两份大样本回放清单均校验通过。已创建服务侧 `virbr-p16-svc`、执行侧 `virbr-p16-exec` 及两桥间的 veth。已用校验后的 DVD 安装 `p16-initial`，从系统盘启动 Debian 13.8，经 SSH 和 `/dev/ttyS0` 登录并确认 UEFI 引导文件。[KVM 开跑记录](../../artifacts/verification/20261212T031448Z_server16_kvm/manifest.json)

GCC 14.2 的完整 ASan/UBSan 测试为 6 项通过、1 项 C23 宏测试失败，复现此前 Debian 工具链差异。重新核对本轮使用的七种方言，C/C++ 宏和 GNU/ISO 方言探针均通过。Python 测试为 244 项通过、54 项跳过、10 项未选中。离线容器镜像分别归档于宿主 `~/algoos-pilot/images/`。基础盘实际占用约 12 GiB。回放 VM 已完整复制，后续两套系统的业务来宾采用同一冻结母盘上的独立 qcow2 写层，以在 200 GiB 根盘内保留多套对照拓扑。结果记录此磁盘模式。[来宾验收日志](../../artifacts/verification/20261212T031448Z_server16_kvm/guest-validation.log)

### 启用嵌套虚拟化前

11:08（北京时间）已登录新的 `c7i.4xlarge`（`ap-southeast-2b`）。实测 16 vCPU、内核可见 30.81 GiB、200 GiB 根盘约余 191 GiB。Intel CPU 的 `vmx` 和 `/dev/kvm` 仍不可见。按 AWS 的现有实例流程，在停止状态启用 Nested virtualization 后再启动。重新实测阶段先核对实际 MemTotal 和宿主余量。上一台的 EBS 位于 `ap-southeast-2a`。新机物料放在用户目录 `~/algoos-pilot`，首次传输和 DVD 下载在 SSH 断开前未完成校验，恢复连接后需续传或重新校验。[新机现场记录](../../artifacts/verification/20261212T030852Z_server16_c7i/manifest.json) · [AWS 嵌套虚拟化](https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/amazon-ec2-nested-virtualization.html)

### 上一台实例的记录

已通过 SSH 登录 `c5ad.4xlarge`，确认 Ubuntu 26.04.1、16 vCPU 和约 31 GiB 内核可见内存。AMD EPYC 来宾未获 `svm` 标志，`/dev/kvm` 缺失。AWS 的嵌套虚拟化支持列表未包含 C5ad。试点需迁至支持嵌套虚拟化的宿主，例如同为 16 vCPU / 32 GiB 的 `c7i.4xlarge`，并启用该 CPU 选项。[AWS 嵌套虚拟化文档](https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/amazon-ec2-nested-virtualization.html) · [C7i 规格](https://aws.amazon.com/ec2/instance-types/c7i/)

现场根分区原有约 4.7 GiB 可用。100 GiB EBS 经 `wipefs --no-act`、`blkid -p` 和 `file -s` 检查后，按确认范围初始化为 ext4，挂载到 `/srv/algoos-pilot`。1,153 项试点材料已复核 SHA-256，存于该盘的 `staging/prep-6170d7af7df1.ITJGigCj/`。Debian DVD 从官方镜像下载并与本地校验清单匹配，保存在 `media/debian-13.8.0-amd64-DVD-1.iso`，完成后盘上还余约 94 GiB。若要将该 EBS 接到新实例，选择同一可用区 `ap-southeast-2a` 并按 UUID 重新挂载。两块 300 GB NVMe 为实例存储，停机或更换类型前应先迁出所需数据。[现场证据](../../artifacts/verification/20261212T030340Z_server16_ebs/manifest.json) · [EBS 挂载手册](https://docs.aws.amazon.com/ebs/latest/userguide/ebs-using-volumes.html) · [EC2 实例存储生命周期](https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/instance-store-lifetime.html)

在提供嵌套虚拟化的主机上，确认 CPU 扩展可见，再安装 QEMU/KVM、libvirt、OVMF 和 virt-install。准备阶段可用 `scp` 转移 Debian DVD，也可在有外网的准备环境下载同一 ISO，完成后按发布清单核对 SHA-256。以 `virt-host-validate qemu` 和一个 KVM 来宾实际启动作为准入依据。[Ubuntu 虚拟化说明](https://documentation.ubuntu.com/core/how-to-guides/manage-ubuntu-core/test-on-qemu/)

## 1. 先把资源分清

以下均为 **vCPU / GiB**。按行只开一个业务组，负载 VM 跨组复用。DOMjudge 的数据库和 Web 在同一 domserver 来宾，AlgoOS 的四个数据服务都在 data 来宾。宿主只承担 KVM、桥接、整形、磁盘与管理。CPU 集合和固定内存随清单保存。

| 同时运行的组 | 固定服务 | 执行端 | 初始有效并发 | 业务合计 |
|---|---|---|---|---|
| A1 三池共机 | control 2 / 4，data 3 / 6 | 1 台 × 8 / 14 | 同机独立实例，编译 1、评测 2、特判 1 槽 | 13 / 24 |
| A2 两机 | 同 A1 | 2 台 × 4 / 7 | 首台编译 1 + 评测 1，次台评测 1 + 特判 1 | 13 / 24 |
| A4 固定分池 | 同 A1 | 4 台 × 2 / 3.5，分别为 compile、eval、eval、special | 每台 1 槽，共 4 槽 | 13 / 24 |
| D1 大机 | domserver 5 / 10 | 1 台 × 8 / 14 | 同一来宾 4 个 daemon，分别绑 4 个核 | 13 / 24 |
| D2 中机 | 同 D1 | 2 台 × 4 / 7 | 每台 2 个 daemon | 13 / 24 |
| D4 小机 | 同 D1 | 4 台 × 2 / 3.5 | 每台 1 个 daemon | 13 / 24 |

每轮另留宿主 **2 / 6**、负载和采集 VM **1 / 2**，合计 **16 / 32**。3.5 GiB 在 libvirt 中填写 3,584 MiB。A4 的池槽负责不同阶段，特判槽只在对应题目上参与。按角色记录已占槽时间。另测 D1 仅开 1 个 daemon 作为串行诊断。主组的 4 槽用于核实配置与归因。测试规划器时，允许其在相同执行侧 **8 / 14** 内重新分配配额，记录实际槽数。若宿主或负载 VM 先出现内存压力、steal 或持续发送迟到，先调整预算并对全部配对组同步重跑。

**强弱机混跑。** 四台 AlgoOS 执行 VM 固定各 3.5 GiB，使用 **4+2+1+1** vCPU，依次部署 eval、compile、eval、special 作为固定参照。读回 vCPU、实际 RAM、quota 与节点名册。用该形状跑通贪心、退火以及限制链路后的业务路径。执行端 vCPU 扩容、对调职责及同形 DOMjudge 的完整比较放进 80 核正式矩阵。

## 2. 从服务器到第一份可核对判题

| 顺序 | 实施 | 验收与留存 |
|---|---|---|
| ① 确定交付版本 | 在服务器登记 Git HEAD、CPU 型号/拓扑、可见内存、磁盘空间/IOPS、系统与 QEMU/libvirt 版本。检查 `/dev/kvm` 与 `virt-host-validate qemu`，实际启动一台 KVM 域。若服务器本身是 VM，先核实提供方开放嵌套虚拟化。 | `virsh -c qemu:///system dominfo` 带实际域名，保存域 XML 的 KVM 类型、CPU 模式、时钟和 NUMA。资源不足时先调整方案，软件模拟结果单列。 |
| ② 备齐离线物料 | 在准备来宾按锁文件准备 uv 环境、离线 wheel/发布包、C++ 程序、Debian DVD、两套服务镜像与判题 chroot。此前 `d5f334f` 为本地 ZIP 提交，服务器 checkout 核对 12 个 ZIP。若远端缺这一版，可在工作站 `git bundle create algoos.bundle Maybe-Final`，服务器校验 bundle 并从中 clone。ISO 和容器镜像另行交付。 | 记录 commit、镜像 digest、ISO/发布包/CF991 两个 ZIP 的 SHA-256。断开临时安装网络后能完成启动、编译和判题。AlgoOS 自身按项目规范做含 ASan/UBSan 的构建测试。性能轮登记两端实际构建参数和评测工具链，选手源码保留指定 C/C++ 标准。 |
| ③ 造机和组网 | 沿用 `initial → 关机角色模板 → 独立实例`，单台试克隆后分批扩。固定 Q35/UEFI、virtio、独立系统盘/NVRAM、MAC、machine-id、SSH host key、node_id。在模板封盘前重启验证串口。现有批量脚本可预览，UEFI 导入采用手册的显式参数，vCPU 与 worker 槽数分别按本表填写。 | 导出域 XML、磁盘映射，确认一台 VM 改配置不会写入另一台的盘。检查所有业务机无外网默认路由、可串口登录，仅通过私网互访。宿主不运行比赛 API、数据库或回放器。[离线手册](../../deploy/offline/README.md) |
| ④ 固定地址与受控链路 | 以 `10.77.0.0/16` 静态寻址。建议 control、data、回放、domserver 为 `10.77.0.10/.20/.30/.40`（末段分别为 10、20、30、40），A4 执行机为 `10.77.1.1、10.77.2.1、10.77.2.2、10.77.3.1`，D 组为 `10.77.4.1–4`。在无 forward 的服务侧桥 `virbr-alab` 与新增隔离执行侧桥之间仅用一对 veth 相接。回放 VM 与服务同侧。通过内网时间源核对各机 UTC 偏差。 | 基准和慢网轮走相同路径。保存域网卡到桥/端口的对应表，记录双向吞吐、基础 RTT 与宿主接口计数。用串口可在整形实验后恢复。[现有单桥定义](../../deploy/offline/network.xml) · [双桥的试验条件](server_experiment_80vcpu.md) |
| ⑤ 启服务 | A4 先 data，再 control 和执行端。将 PostgreSQL、Redis、NATS JetStream、MinIO 的卷放在 data 已挂载的数据盘，检查挂载顺序、`algoos doctor`、节点心跳和各池进程。D 组按 9.0.1 已验收模板先 MariaDB、domserver，再启动判题进程，`DJ_CONTROL_IP` 显式取本试点 domserver 地址。 | 两组同类存储。试点可从各系统盘 40 GiB、数据侧独立盘各 64 GiB 的虚拟容量起步，按实际可用盘调整。宿主物理余量单独核算。确认 JetStream 8 GiB 预留可创建，MariaDB 导入大对象、工作卷权限和重启后旧数据可读。保存健康状态、镜像 ID、实际监听地址与数据盘 UUID。[数据端](../../nodes/data/deploy/compose.yml) · [DOMjudge 部署手册](../../domjudge/deployment.md) |

**题包、语言和隔离先于真实回放验收。** 由 CF991 同一归档生成两边题包，逐文件比对六题的 561 个计分点（76、61、69、72、61、222）。F 用同一个多解 checker 核实合法与非法输出。导出生效时限、内存、普通比较器、F checker、编译命令和 chroot 工具版本。A4 使用 `all_cases`，D 组读取 Full judging、并行判题、关闭人工确认的实际配置。验证本轮配置的 cgroup、namespace/seccomp 或 DOMjudge chroot、CPU/内存限制，并用受控 C/C++ 样例回归 AC、WA、CE、超时、运行错误及内存边界，保留两端原生判定。12 月 8 日 planning 本地验收只用可信样例和部分隔离能力。试点要在正式隔离配置下重新跑通。[历史隔离范围](../../planning/README.md) · [功能验收入口](../../tests/scenarios/verify_domjudge.py)

两边统一使用既有的七种 C/C++ 配置。准备来宾在新的工作目录运行 `uv run --no-sync python -m domjudge.adapters.languages --output work/pilot16/languages`。只在新实验库执行一次生成的 `bootstrap.sql`，导入六题和编译脚本，以 `configure --verify-only` 核实清单和赛窗。用原有七种方言探针及历史 CE `39545536` 做回归。大窗在选取前排除 8 份 GNU C11，再向前取足所需数量。两端共同使用派生索引，小窗继续使用原始 ZIP。保存导入完毕、队列已排空的关机快照作为每轮共同起点。[语言包生成器](../../domjudge/adapters/languages.py) · [配置和导入](../../domjudge/deployment.md)

## 3. 试点运行顺序

| 批次 | 数据与动作 | 过关证据 |
|---|---|---|
| T1 功能与持久性 | 两系统各跑功能集、F 的正反例、六题各一份归档源码，再跑开场 `offset=0,count=10`。排空后分别冷启动 data 和 domserver，再投一份 C、一份 C++。 | 留下来源 ID → 平台 ID → 最终判定/点数的映射。10 份历史参考为 760 点。重启前后同一提交和源码/结果可读，新任务有终态。 |
| T2 集中与拆机 | 保留 D1 单 daemon、D1 四 daemon、D2、D4 与修补后的 A1 开场 100 份。让已在跑的 A2 W100 排空。四机 AlgoOS 用 T3 验收。 | 100 份应各有一个接受事件和终态，参考为 99 AC、1 CE、7,509 实跑点。核对每个节点的接单数和版本，保留故障轮。 |
| T3 配对、恢复基线与采集 | A4 与 D4 分别恢复自己的独立写层，回放相同的 3 份预热段（offset 150）并排空，再走相同开场 `0/10`。A4 再查普通题及 CF991 F 的特判。 | 比对有序来源 ID、源码 SHA-256、方言、接受和终态，确认 760 个开场执行点可导出。保存节点名册、每进程接单、资源采集和轮前后盘占用。 |
| T4 跨机 planning | 在四台 **4+2+1+1** 上收集 CPU、内存、带宽和 RTT，用 10 份赛时源码（A–E 各两份）和一份独立特判做校准。依次验固定、贪心和退火的实际部署与判题，检查同方案重放和一次候选启动失败的回退。 | 每种方法归档输入、报告、计划、部署回执和运行名册。校准只验证输入到应用的流程，正式比较使用独立校准集、大窗和重复区组。 |
| T5 异构与受限网络 | 在同一混合规格上，对执行侧与服务侧的公共链路先测 1,000 Mbit/s 基线、再测 100 Mbit/s，再以基线带宽每方向各加 5 ms。对两台执行来宾施加 50% 的 vCPU quota，走一份普通题和一份特判。最后清除整形与 quota。 | 保留限速前、干预后、撤销后的双向带宽、RTT、qdisc 和 CPU 结果。整形流量走已登记的两桥 veth，业务测试避开 iperf3 探针。 |
| T6 大窗和断点 | 在回放 VM 离线展开 5,000、10,000 两个正式窗口并核对索引。AlgoOS 和 DOMjudge 各跑一次开场 `0/10` 的受控断点，接受四份后退出，再用同一轮目录接着跑。 | 发布大窗有序 ID 哈希，核对派生索引排除了 8 份 GNU C11。每组断点只有一次，10 个来源各有一个接受和一个终态。 |

**回放入口。** 从负载 VM 仓库根目录用同一个采集器。私有环境提供 AlgoOS token、DOMjudge 提交与采集账号以及 `DJ_CONTEST`。两个命令分属不同业务组，输出目录分别新建。[统一采集器](../../experiments/runner/replay_paired.py)

```bash
uv run --offline --no-sync python -m experiments.runner.replay_paired algoos 0 10 work/pilot16/a4 \
  --api http://10.77.0.10:8080 --speed 1 --concurrency 8 --timeout 10800
uv run --offline --no-sync python -m experiments.runner.replay_paired domjudge 0 10 work/pilot16/d4 \
  --api http://10.77.0.40:12345 --contest "$DJ_CONTEST" --speed 1 --concurrency 8 --timeout 10800
```

**planning 入口。** 在管理来宾准备 `work/pilot16/input.json`（含固定 control/data、本轮所有实际执行机、实测资源/链路/题型与校准负载）和私有 `work/pilot16/deployment.json`（同一组机器 ID、SSH 指纹、实际账号、已安装的角色、旧 node_id、服务开销/预留）。各候选机预装三类 worker 与 Agent，CPU 和内存预算小于来宾可用容量。以贪心为例，先看建议，再走真实探测和部署。

```bash
uv run --no-sync python -m deploy.offline.run_planning \
  --input work/pilot16/input.json --planner build/planning/algoos-plan \
  --algorithm greedy --budget 32 --output work/pilot16/planning --report-only
uv run --no-sync python -m deploy.offline.run_planning \
  --input work/pilot16/input.json --planner build/planning/algoos-plan \
  --algorithm greedy --budget 32 --output work/pilot16/planning \
  --deployment-config work/pilot16/deployment.json
```

退火组将两条命令的求解参数换为 `--algorithm anneal --budget 32 --seed 7 --iterations 200`。两组固定求解时限，保存退出原因、最终所用算法及预算。归档每次输出目录的 `planning_report.md/.json`、`deployment_plan.json` 和现场回执。按机器读回 `cpu.max`、`memory.max`、实例 slots、心跳与派发记录。用可恢复的试验实例验证排空期 503、已接受任务继续查询、切换后恢复提交及旧实例退出。模拟一次候选启动失败，验证恢复旧配置和再次提交。故障演练在计时轮之外留证。[统一规划工作流](../../planning/README.md) · [现场配置模板](../../deploy/inventory/automatic_deployment.example.json)

## 4. 把试点问题带着复测结果上交

| 现象 | 核查与纠正 | 放行依据 |
|---|---|---|
| D1 增核后仍然串行，或只有一台小机接单 | 查看每个 daemon 的注册名、CPU 亲和性、容器卷/工作目录、并行判题配置、队列是否充足。修复冲突实例后重投同一窗口。 | 每个预期 daemon 都有本轮执行记录，积压时可观察到并行。 |
| 发送变慢、终态长尾随客户端轮询数急升 | 对照计划/发送/接受时间、请求数、负载 VM 的 CPU/RAM 与磁盘 fsync。当前两端终态轮询还包含不同的明细下载开销。正式采集先对齐轻量终态观察，把逐点导出移到排空后，并在同一窗口量出调整前后开销。 | 回放机能够按冻结的倍率发送。建议预登记发送迟到 p95 ≤ 100 ms。若未达，判明客户端瓶颈或系统背压，记录原轮并用共同可行倍率复测。服务端完工时间独立留存。 |
| 判定或点数不符 | 按来源 ID 对题包哈希、标准、ISA/工具链、时限、判定方式、F validator、实际逐点记录及重判。重跑最小触发样例。 | 六题/方言功能集通过，原生判定差异可复现。两端同源清单中无静默剔除。 |
| 计划报告已生成，节点未切换或退火一直回落 | 核查 inventory 身份、SSH、服务目录、cgroup v2、内存实际 MemTotal、暂存盘、名册与旧消费者。记录求解超限及真实回执。 | 可展示真实跨机的 `applied`、重复应用 `unchanged` 和故障恢复。相同或回退的计划按实归档。 |
| 断连、盘满或没有终态 | 先保存意图/接受事件、队列、数据库/对象存储、JetStream/WAL/数据库日志与各卷高水位。对不确定的 POST 按 ID 对账。DOMjudge 同一负载机、同次开机和相同配置可用原目录 `--resume`。载机重启后只读补采。AlgoOS 按已接受 file_id 补查。 | 每个来源 ID 的状态、重试和恢复时间可追溯。异常批次和复测批次分别编号。 |
| 慢网参数已设但业务无变化 | 检查服务和执行 VM 的 tap 是否在预定桥，双向 iperf3 大流量走公共链路，采集 qdisc 计数。校准主干聚合带宽及执行机到 data 的 RTT，再撤销并验证。 | 拟定容差为带宽目标的 ±10%、新增 RTT 的 ±2 ms。若裸桥达不到目标，则冻结两端都可重复达到的值，正式机重新标定。 |

**机时与容量怎么估。** 用已完成的 W100 和短窗记录得到盘占用与排空的量级，按 5,000／10,000 窗的提交数和实跑点数做保守外推。分别核算业务卷、运行盘、快照、采集和备份，至少留 20% 物理盘余量。80 核从首批正式轮起记录占用和吞吐，以实际排空、快照恢复与导出开销更新机时预算。

**交接与放行。** 结果在试点宿主的 `~/algoos-pilot/results/T{1..6}/`。短窗协调器日志在 `~/algoos-pilot/logs/rehearsal-20261212.log`，各阶段回执与完成标记在 `~/algoos-pilot/results/rehearsal/`。复盘登记执行版本、窗口指纹、源数据和归档路径、遇到的问题、修复及复测结果。向正式机交付镜像与题包哈希、拓扑 XML、部署 inventory、统一采集配置和通过的放行条件。私有配置单独交付。80 核上做设备、网络、服务和槽位准入检查，然后按冻结配置直接开始正式轮。
