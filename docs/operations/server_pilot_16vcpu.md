# 16 vCPU / 32 GiB 服务器部署试点

试点先在 AlgoOS 上演练相同资源拆成 1、2、4 台执行机，以及大小 VM 混用，再与同形 DOMjudge 核对各机的实际接单量，再验证 planning 经 SSH 切换职责与配额时的行为，以及回放和采集能够持续支撑的到达速率。交付物是可复装的镜像和清单、一组可对账的原始记录、一张已复测的问题表，以及 80 核阶段的机时和磁盘预算。两台服务器的吞吐分别测量。[80 vCPU 正式实验](server_experiment_80vcpu.md)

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

**扩容预演。** 将 A2 的两台执行 VM 固定为每台 7 GiB，分别给每台 2、3、4 vCPU，得到执行端 **4、6、8 vCPU**，业务端合计 **9、11、13 vCPU / 24 GiB**。按 A2 固定角色，每台 2 槽，最小档给系统及 Agent 保留 CPU 时间，三档冻结相同的实例配额用于固定并发诊断。随后在 8 核档逐步开放更多 eval 槽，保存实际配额和吞吐。用相同的中段 300 份实测，报告满槽运行区间、各池等待和排空时间。

**强弱机混跑。** 四台执行 VM 固定各 3.5 GiB，把 vCPU 从同构的 **2+2+2+2** 改成 **4+2+1+1**，总数仍是 8。固定参照的四台依次放 eval、compile、eval、special，每台 1 槽。先测此配置，再只交换前两台的职责，从而检验强机给评测或编译的影响。每台独立读回 vCPU、可用 RAM、cgroup 和实际任务数。一核机按资源探测值留出系统份额。用混合规格和同构四机各跑固定、贪心、退火；另配同形 DOMjudge，四台各一个 daemon。两端保留相同的 CPU 集和提交顺序。正式机再验证 14/8/3 核三档设备同池的结果。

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
| T2 集中与拆机 | D1 先开 1 个 daemon，再在同一 VM 开 4 个。D4 在四台 VM 各开一个。D2 每机两个用于辨别“拆机”和“同机多进程”交互。每个 daemon 有独立 Compose 项目名、工作卷、注册身份和绑核。在队列有积压时跑开场 100 份。A1、A2、A4 用同窗口，逐一与 D1、D2、D4 配对。 | D1:4、D2:2×2、D4:4×1 均有 4 个不同 daemon 实际接单，并用时间区间交叠/CPU 采样确认并发。按 judgehost 汇总本轮 judging/run。A4 两个 eval 均有执行点，compile 与 F 的 special 均能溯源。单 daemon 结果单列。[多机查询](../../domjudge/deployment.md) |
| T3 配对预演 | A1/D1、A2/D2、A4/D4 分别以相同的四个工作槽跑中段 `5141/300`。首轮从已验收基线恢复，按相同 20 份预热（offset 150）排空，再对测试段计时。第二轮调换顺序，再按第 1 节完成 A2 的 4/6/8 vCPU 预演。 | 每对的来源 ID、哈希、语言与到达顺序相同。300 份含 3 份 C，最多 19,946 点。每个来源 ID 可解释接受、编译结果、执行点数和终态。异常轮保留记录。 |
| T4 跨机 planning | 用与主测试分离的约 64 份代表负载校准，加入独立特判样例。在四机同构及 4+2+1+1 混合规格分别生成 inventory、校准各机性能，在各自配置上跑固定分池、贪心和退火。每次应用后回放同一 300 份。 | 报告、最终计划和运行时名册一一对应。至少验证一次实际职责切换、相同配置无变更、失败后恢复。实际跑普通题和 F。大窗不直接送给有操作上限的模拟评价器。[正式模型边界](server_experiment_80vcpu.md) |
| T5 异构与受限网络 | 先在 A4、D4 同构和 4+2+1+1 两种配置配对测中段 300 份。再恢复同构规格。慢核组将两台执行机的 quota 降为一半（预先写明角色/编号），全机 75% 作等总量参照。带宽组将公共出口从 1,000 降到 100 Mbit/s，时延组恢复原带宽后每方向单增 5 ms。可另对其中一台慢机的虚拟接口单独限速，记录每机可用速率。 | 分别验证每机计算基准、执行侧到服务侧合计双向吞吐、RTT 增量、撤销后复原。半数慢机的放置固定并公布。必要时交换慢机角色检查是否只拖慢了 compile 池。所有测量在干预后复做，探针流量避开业务计时。 |
| T6 规模和恢复彩排 | 在负载 VM 离线展开正式的 5,000、10,000 两窗，核对派生索引不含被排除的八个 ID、每窗数量充足且有序清单 SHA-256 一致。两端各用 `7800/1000` 做一次带采集的容量彩排，记录前后半段速率、最后排空与各卷增长。断点和恢复演练放在单独的 10 或 100 份轮。 | 生成选窗哈希、实测点/秒、磁盘增长和采集开销。校验同一来源 ID 无重复接受、既有结果可按 ID 补取。恢复轮单独归档。若 16 核的机时只够跑完 300 份，把 1,000 份彩排移到 80 核首轮，在校准完毕后才放行 5,000/10,000。 |

**回放入口。** 下列示例从负载 VM 的仓库根目录、已按锁文件同步的环境运行。先由私有环境提供 AlgoOS token、DOMjudge 提交/采集账号及 `DJ_CONTEST`。两个命令分属不同开机轮次。示例目录每次更换。试点从原速和 8 个在途 POST 起步，7,200 秒是初始排空预算，按预演调整并在配对两侧一致冻结。

```bash
mkdir -p work/pilot16/r01
uv run --no-sync python -m experiments.runner.replay_codeforces assets/contests/codeforces991/sources.zip \
  --api http://10.77.0.10:8080 --dialects experiments/profiles/cf991_dialects.json \
  --strategy cache_aware --offset 5141 --count 300 --speed 1 --concurrency 8 --timeout 7200 \
  --output work/pilot16/r01/a4.jsonl

uv run --no-sync python -m domjudge.adapters.replay assets/contests/codeforces991/sources.zip \
  --api http://10.77.0.40:12345 --contest "${DJ_CONTEST:?set the experiment contest ID}" \
  --offset 5141 --count 300 --speed 1 --concurrency 8 --timeout 7200 \
  --output work/pilot16/r01/d4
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

**机时与容量怎么估。** 在同一预热状态记录第 0、300、1,000 份之后各盘实际占用及峰值，分别统计数据库/对象、执行临时盘、宿主 qcow2、采集证据盘和备份。按实测每提交、每点的写入组成估算目标窗，避免将同一写入重复计入。留出运行高水位、快照、离线导出和至少 20% 物理余量。对两个正式窗口分别列出到达时长 5,257 s、6,819 s 除以倍率，再加实测尾部排空、快照恢复、预热和导出时间。先在 16 核做量级预算，80 核重新跑 1,000 份后按其实际服务率、盘增长和最大并发校正。每完成一个大窗更新实测与预估偏差。

**交接与放行。** 结果放 `artifacts/experiments/<UTC>_server16/<T编号>/<区组>/<系统>/`。总表逐项登记版本、输入、状态、数值或差异、原始路径、修复版本和复测批次。提交与终态计数吻合，持久性、1/2/4 台执行机的三池覆盖、4/6/8 vCPU 扩容、混合机型的实际任务分布、多 daemon、跨机 planning、整形和负载采集均有证据后，将镜像/题包哈希、拓扑 XML、部署 inventory、各机实测表、统一采集配置和未结问题带到 80 核。私有配置另存，只归档脱敏副本。80 核先用同一套 10/100/300 与 1,000 份核对资源、负载和参数，再放大到正式的 5,000/10,000。任何未通过项注明会阻塞的实验行和复测条件。
