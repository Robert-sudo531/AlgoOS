# AlgoOS 虚拟机内网、执行池与异构任务预规划

> 2026-12-06 阅读说明：本文保留2026-12-02的任务位置／预热设计及早期环境记录。当前planning已改为离线职责组合与资源配额，control负责运行时cache_aware派发；旧任务位置仅用于显式legacy对照。当前接口见[职责契约](../../planning/role_planning_contract.md)，部署与验收见[planning用法](../../planning/README.md)。本轮新职责方案的六机迁移仍待完成。

2026-12-02 的设计与环境记录。2026-12-03 修订的目标目录、无外网桥、Debian 模板、批量克隆和主回放语料见[分池重构与离线集群方案](debian_offline_worker_pools.md)。本文以仓库当前代码和四台已有 VM 为起点。建议先把集群的外部依赖迁入 VM，再用两个可独立寻址的评测节点验证预规划。下文的新增节点名、地址和计划格式是设计值。

## 1. 实际部署与目标部署

本次在宿主机通过只读 libvirt 连接核对了持久配置。四台 VM 当前均为关机状态，四张网卡均为 virtio，接入同一个名为 `default` 的网络。该网络使用 Linux 网桥 `virbr0`，宿主桥地址为 `192.168.122.1/24`，配置了 NAT 出口和按 MAC 保留的 DHCP 地址。下表“原部署”中的服务位置取自团队四机部署记录与所给本地会话。关机时能核对网卡和地址预留，运行中进程与流量须待开机验收。

| 机器 | 原部署 | 建议的集群实验部署 |
|---|---|---|
| 宿主机，桥地址 .1 | KVM/libvirt。上次部署还在这里运行 PostgreSQL、MinIO、NATS JetStream、Redis 四个容器 | 提供虚拟 CPU、磁盘、二层网桥和串口控制台。新实验网用静态地址，四个业务服务在 data VM |
| control，.57 | Python API、控制服务 | 保留 API、题包导入、调度、聚合，在这里运行独立 C++ 规划器及实验回放客户端 |
| compile，.27 | 编译 Agent 与 C++ Worker | 保留，节点 ID 为 `compile-01` |
| eval，.186 | 评测 Agent 与 C++ Worker | 保留，节点 ID 为 `eval-01` |
| special，.230 | 特判 Agent 与 C++ Worker | 保留，节点 ID 为 `special-01` |
| data，拟增 | — | 在来宾内运行 PostgreSQL、MinIO、NATS JetStream、Redis。PG、MinIO、JetStream 的持久卷位于 data 的虚拟磁盘 |
| eval-02，拟增 | — | 第二个评测节点，拥有独立槽位、缓存、心跳和队列。用它验证不同算力与链路下的派单 |

**决定**　正式实验建议六台 VM。独立 data 让数据链路有明确的源端，第二台 eval 让同一道题的测试点有两个真正可选的执行节点。五台时可先验证独立 data 加三个执行角色的业务闭环；第六台 eval 用来验证跨节点任务分配。每次实验记录采用的拓扑及资源总额。同一物理宿主上的 VM 能研究逻辑节点掉线、资源配额和通信代价，物理机故障会同时影响所有来宾。

仓库参考模板另用 `virbr-algoos / 192.168.123.0/24`，把基础服务写在 control 的 `.10`。安装脚本的 control 分支启动 API 与控制服务，基础设施的安装、卷和端口发布需另行处理。迁移应以实际四台的 MAC、IP、服务清单为准。[网络模板](../../deploy/offline/network.xml) · [参考 inventory](../../deploy/inventory/nodes.example.yaml) · [节点安装脚本](../../deploy/scripts/install_node.sh) · [四机验证记录](../status/implementation_status.md)

## 2. VM 之间的一次通信怎样发生

以 eval 下载一个尚未缓存的输入文件为例。eval 的 Python Agent 用 S3 客户端向 data 的内网 IP 建立 TCP 连接，目的端口为 9000。eval 发现 data 与自己同网段，通过 ARP 获得对方 MAC。以太网帧从 eval 的 virtio 网卡经宿主 tap 接口进入 `virbr0`，网桥按 MAC 转给 data 的 tap，最后进入 data 的 virtio 网卡。若 MinIO 在 data 内用 Compose 运行，data 内发布的 9000 端口再把连接交给容器。响应沿相反方向返回。业务访问到这里已经完成，无须经物理网卡出服务器。

四机记录中的网桥还提供 NAT。新实验采用独立的纯二层桥 `virbr-alab`，每台来宾只接这一座桥，静态配置地址，无默认路由。帧在来宾之间的转发过程相同，管理员从串口进入，软件从只读介质安装。[新实验网络与地址表](debian_offline_worker_pools.md#4-六台-vm-与一座隔离网桥)

| 发起方 | 对端与协议 | 内容 |
|---|---|---|
| 学生客户端、实验回放器 | control，HTTP 8080 | 提交源码、查询结果 |
| API、控制服务、导入工具 | data，PostgreSQL TCP 5432 | 问题、提交、派单状态、判定和事务 |
| 控制服务、各 Python Agent | data，NATS TCP 4222 | 任务、结果、取消、心跳消息。各节点主动连接消息服务 |
| API、导入工具、各 Agent | data，S3 HTTP 9000 | 按对象键上传或下载源码、二进制、输入、答案、实际输出与 checker |
| 各 Agent | data，Redis TCP 6379 | 心跳 TTL 和特判回传时的存活检查 |
| 单台执行 VM 的 Python Agent | 同一 VM 的 C++ Worker，Unix 域套接字 | 传命令、本地文件路径和资源限制。这里使用四字节大端长度加 JSON |

正式部署需要一份来宾专用 Compose 配置。现有配置把四项服务的发布地址都绑定在 `127.0.0.1`。将它原样搬到 data，其他 VM 仍然连不上。应将必要端口发布到 data 的业务网卡地址，用来宾防火墙限制来源，管理控制台留在管理面。只有控制端和维护工具需要 PG 权限。来宾内的服务名应解析为同一份集群 inventory 中的地址，Worker 本机套接字继续使用本地路径。[Compose 配置](../../deploy/compose/docker-compose.yml) · [连接设置](../../nodes/workers/public/python/algoos_config/config.py) · [本机 IPC](../../nodes/workers/public/python/algoos_nodes/native_client.py)

## 3. 从一个测试点理解三个池

**池是一组能接同类任务的节点。** `eval-01` 是池中的一台 VM，VM 内有一个 Python Agent 和一个 C++ Worker 服务，Worker 里面还有执行线程。增加线程会让这台 VM 同时处理更多任务，增加 `eval-02` 则会产生独立的缓存、心跳和路由目标。这两种并行在实验里要分别记录。

| 池 | 从哪里领任务 | 单台 VM 内做什么 | 结果去哪里 |
|---|---|---|---|
| 编译 | 多个 Agent 共用 `compile-workers` 消费者，领取 `algoos.compile.task` | Agent 按哈希从 MinIO 取源码，调用本机 C++ 启动受限编译进程。成功后 Agent 上传二进制 | `algoos.compile.result` 回到控制面。CE 在编译阶段结束，成功则生成待评测测试点 |
| 评测 | 调度器选机器，写入 `target_node_id`，发布到 `algoos.eval.task.<node_id>` | Agent 检查目标和取消状态，按哈希查本地缓存，取齐 bin、input 和需要的 answer，通过本机 socket 调用 C++。C++ 有界队列接收请求，工作线程启动受限子进程、采集证据并比较普通题输出 | 普通题投 `algoos.eval.result`。特判题正常运行后上传实际输出，发 `algoos.special.task`，释放运行槽 |
| 特判 | 多个 Agent 共用 `special-workers` 消费者 | Agent 获取输入、实际输出、答案与 checker，本机 C++ 调用 checker，取得判定 | 发起 eval 节点存活时定向回传，由该节点 Relay 发布结果。目标不可达时走 `algoos.fallback`，由控制面收敛 |

以普通 A+B 为例，提交只编译一次。如果有两个测试点，控制服务可把第一个派给 eval-01，第二个派给 eval-02，两台各自下载同一个二进制和本测试点数据。即使第二个先返回，控制面仍按提交和测试点标识归并结果。浏览器向 control 查询，Worker 不需要知道浏览器地址。题包哈希用于标识题目版本，当前运行路径实际按 bin、input、answer 等对象分别获取，预热和传输计费应采用实际对象粒度。[调度器](../../nodes/control/python/algoos_control/scheduler.py) · [评测 Agent](../../nodes/workers/eval/agent/algoos_eval/agent.py) · [结果聚合](../../nodes/control/python/algoos_control/aggregator.py)

**读代码从角色入口往下走。** 共用目录描述依赖关系，部署角色由 systemd 启动的具体进程决定。下面每行都能独立跟完一个池。

| 角色 | systemd 与 Python 入口 | 本机 C++ 入口与业务逻辑 |
|---|---|---|
| 编译 | [Agent 单元](../../nodes/workers/compile/systemd/algoos-compile-agent@.service) → [compile_agent.py](../../nodes/workers/compile/agent/algoos_compile/agent.py) | [compile_main.cpp](../../nodes/workers/compile/cpp/main.cpp) → [compile_service.cpp](../../nodes/workers/compile/cpp/compile_service.cpp) |
| 评测 | [Agent 单元](../../nodes/workers/eval/systemd/algoos-eval-agent@.service) → [eval_agent.py](../../nodes/workers/eval/agent/algoos_eval/agent.py) | [eval_main.cpp](../../nodes/workers/eval/cpp/main.cpp) → [eval_service.cpp](../../nodes/workers/eval/cpp/eval_service.cpp) |
| 特判 | [Agent 单元](../../nodes/workers/special/systemd/algoos-special-agent@.service) → [special_agent.py](../../nodes/workers/special/agent/algoos_special/agent.py) | [special_main.cpp](../../nodes/workers/special/cpp/main.cpp) → [special_service.cpp](../../nodes/workers/special/cpp/special_service.cpp) |

例如 `algoos-eval-agent@eval-01` 读取 `/etc/algoos/nodes/eval-01.json`，依赖同名 Worker 单元。两进程约定 `/run/algoos/eval-01.sock`。复制这一对单元到另一台机器时，必须给新实例独立的节点 ID。三种 Agent 复用心跳、缓存和 NATS 客户端，三种 C++ 程序复用 socket 服务和受限执行代码。这样修改一次消息收发即可覆盖三个池，各角色仍有各自的进程和故障边界。[Worker 单元](../../nodes/workers/eval/systemd/algoos-eval-worker@.service) · [共用 Agent](../../nodes/workers/public/python/algoos_nodes/agent_base.py) · [C++ 请求队列](../../nodes/workers/public/cpp/src/worker/socket_server.cpp)

## 4. 数据库类图与事务

代码里已有 `Database` 类和 SQL 迁移。把 PG 服务部署到 data 后，`Database` 对象依旧在 control 的 Python 进程中，通过 psycopg 跨网桥调用 PG。以下类图按现有代码绘制。API 提交和聚合逻辑中使用模块函数的部分在图后说明。[数据库类](../../nodes/data/python/algoos_data/database.py) · [控制服务](../../nodes/control/python/algoos_control/control_service.py)

```mermaid
classDiagram
    class Settings {
        +db_dsn
        +s3_endpoint
        +nats_url
        +redis_url
    }
    class Database {
        +connect()
        +transaction()
        +migrate()
        +wait_ready()
    }
    class ControlService {
        +run()
        +request_stop()
    }
    class ObjectStore {
        +put()
        +get()
        +fetch_verified()
    }
    class Broker {
        +connect()
        +publish()
        +pull()
    }
    class PostgreSQL
    class MinIO
    class JetStream
    ControlService --> Database
    ControlService --> ObjectStore
    ControlService ..> Broker
    Database --> Settings
    Database ..> PostgreSQL : psycopg
    ObjectStore ..> MinIO : S3
    Broker ..> JetStream : NATS
```

| 关系或操作 | 实现与一致性边界 |
|---|---|
| 一题多提交，一提交一个编译作业、多个测试点 | `problems → submissions → compile_jobs / submission_cases`。测试点保存顺序、judge_id、目标节点和状态。编译失败的提交可以没有具体测试点行 |
| 一次提交 | `submit(database, store, …)` 先按哈希保存源码，然后在**同一 PG 事务**内写提交、编译作业及 outbox。对象上传与 PG 的提交有各自的事务边界 |
| 一次派发 | `dispatch_once()` 读取 `eval_nodes` 的存活节点和空槽，同一 PG 事务更新测试点的目标、派发代次及 outbox。发布循环将事件投递到 NATS |
| 一次结果 | `handle_eval_result()` 锁定测试点，按 `msg_id` 检查重复投递、按 `judge_id` 归并执行结果，写 `eval_results` 并更新提交状态。Worker 持有的是 NATS、S3、Redis 客户端 |
| 服务重启 | PG 保有已提交状态、已处理消息及待发事件，MinIO 持有内容对象，JetStream 持有消息与消费进度。Redis 的心跳由 Agent 续期 |

这些实体和约束可直接与三份迁移核对。规划器将来单独增加计划及任务映射的持久记录，通过控制面导入，复用现有测试点和结果表。[建表 SQL](../../nodes/data/migrations/001_init.sql) · [派发代次](../../nodes/data/migrations/002_dispatch_generation.sql) · [会话及派发时间](../../nodes/data/migrations/003_reaper_and_sessions.sql) · [提交事务](../../nodes/control/python/algoos_control/submissions.py) · [outbox](../../nodes/control/python/algoos_control/outbox.py)

## 5. C++ 预规划器的输入、算法与执行契约

> 本节为2026-12-02任务位置规划的历史设计。当前职责规划契约与实现见[role_planning_contract.md](../../planning/role_planning_contract.md)；本节的首选位置、任务移动和预热清单用于旧方案对照。

**已有能力。** Python 的 placement 实验将题包映射为一组副本节点，输入有 demand、capacity 和合成的节点间传输代价，输出 placement.json/CSV。贪心初始化对每个题包用相同的剩余容量排序，没有逐次扣减已分配负载。退火循环用 `next(neighbours(placement), None)` 取枚举的第一个邻居，限制了搜索范围。`size_bytes` 已有字段，当前目标函数没有按字节和实测带宽求传输时间。在线 `dispatch_once()` 调用独立的 `assign()`，以心跳、槽位和缓存派发 READY 测试点，未读入上述副本计划。[离线算法](../../nodes/control/python/algoos_algorithms/placement.py) · [实验入口](../../experiments/placement/run.py) · [实验产物说明](../../artifacts/experiments/20261124T124432Z_placement_sa/manifest.json) · [在线派发](../../nodes/control/python/algoos_control/scheduler.py)

**决定**　在 control VM 增加独立程序 `algoos-plan`（拟定），用 C++23 和标准输入完成规划。它只需机器与任务快照即可计算，支持交互录入及同格式文件重放。由 Python 控制面读取输出并执行，可分别测量规划开销和执行收益。

1. 输入机器数 n，逐台输入节点 ID、可承担的角色、并发槽位、可用内存 MiB、缓存容量 MiB、相对算力、到 data 的下载/上传有效带宽 Mbit/s 和 RTT ms。相对算力按同一参考任务测量，例如参照机为 1.0。异构链路可以按有向节点对覆盖默认值。当前对象流主要为 data ↔ Agent。
2. 输入本批提交或题目数。每项包含稳定的批内编号、题目/版本、提交数、测试点数、输入规模、各阶段参考耗时、对象大小、内存峰值估计、是否特判。缺少历史时可按算法复杂度和规模估算，例如用已测的一个规模标定 `k·N log N` 中的 k。评测时限和 vCPU 核数各自不能直接给出单点运行时间。
3. 把批次展开成依赖图。每份提交编译一次，成功后各测试点可并行，特判题每个成功运行的点还产生 checker 任务。对已有固定角色机器，先只让兼容角色接任务。若要规划**池间资源配比**，允许管理员把部分 VM 标成“角色可选”，枚举小规模可行角色配置，给本批所需阶段保留容量。每种配置用同一个任务分配器求得完工时间，从中选代价最低者，并输出每池 VM、槽位数和预计利用率。
4. 贪心按就绪任务的预计耗时降序处理，并在兼容机器中选择预计最早完成的空槽。每次分配后更新槽位、对象驻留和链路占用。单任务预测使用 `F = max(前驱完成时刻, 槽位空闲时刻) + 传输时间 + 参考计算时间 / 相对算力`。这里约定传输占用该槽位，另一个槽位可重叠计算。一次冷下载的近似时间为 `请求数 × RTT_ms + 8000 × 缺失字节 / 带宽(bit/s)` 毫秒，热点对象只在该机第一次缺失时计费。共享 data 出口的并发下载要按总带宽排队或分摊。内存、缓存和角色均作可行性约束。
5. 退火以贪心可行解开始，随机移动一个任务、交换同角色两机的任务，或在容量允许时移动预热对象。重算依赖与代价，保留历史最佳解。更差的可行解以 `exp(-Δ/T)` 的概率接受，固定 seed、初温、降温率和搜索时间预算。首版以批次完工时间为主目标，同时报告传输量、最长排队和规划耗时。无可行节点时输出任务 ID 和缺少的资源。
6. 输出人读表与版本化 `plan.json`。表中列出节点角色、对象预热清单、任务顺序、槽位、预计起止时间。计划携带 `plan_id`、机器配置和工作负载摘要、seed、算法、批内任务键、首选节点。在线提交后，回放器绑定批内键与真实 `file_id/test_id`。编译前未知的 bin hash 留到编译完成时解析，能提前预热的输入、答案、checker 按已有 hash 下发。

**算例**　某测试点需要冷下载 24 MB（十进制），两台 eval 都立即可用。A 的计算用时 0.5 秒、链路 20 Mbit/s，B 的计算用时 1 秒、链路 240 Mbit/s。忽略 RTT 时，A 约需 10.1 秒，B 约需 1.8 秒。若 A 已缓存全部输入，A 约需 0.5 秒，同一个测试点的最优选择会反转。这也是要把题目规模、对象命中和链路速率同时输入规划器的原因。

池的需求权重也可以解释给答辩老师。若有 10 份提交，每份编译约 2 秒、各有 8 个测试点、每点运行约 0.5 秒，且其中 20 个点预计还需每点 0.25 秒的特判，那么参考机上的编译、评测、特判工作量分别为 20、40、5 槽秒。这给出首个容量配比的依据。实际分配再考虑最少节点数、不同机器速度、阶段依赖和传输竞争。以上数字均为讲解用的假设值。

**让计划成为真实派单。** 先落地 eval 的节点级计划。控制面导入批次与映射，在 `dispatch_once()` 的 READY 和短路窗口检查之后、现有选节点逻辑处应用首选节点。判断心跳、槽位和计划版本，并在事务中预留槽位或核算在途派单，避免多个提交重复使用同一心跳显示的空槽。计划命中时沿用已有定向 subject；节点临时忙可等待，超出既定等待预算或节点失联则调用现有在线策略。记录计划节点、实际节点、派发代次、偏离原因、实际开始/完成时间。计划文件应随实验归档。

编译和特判当前使用共享消费者，任何同角色 Agent 都可能先拿到任务。首轮可以照计划配置这两类池的 VM 数和并发槽位。要验收“指定的编译或特判任务在指定 VM 执行”，需增加对应的定向 subject 和消费者、由掌握计划的发布方设置目标，并保留共享队列处理在线提交与回退。预热也需 Agent 确认对象实际落入缓存，再记录实测命中。仅生成一张任务分配表只能验证算法输出。

## 6. 切换与实验验收

当前名为 cluster 的回放程序会创建并启动本机 `LocalCluster`。VM 实验应增加连接已有 HTTP API 的回放模式，只提交、轮询、归档，并在 manifest 中写明执行方式、VM 节点 ID 和网络配置。否则即使四台 VM 全已启动，跑出来的仍可能是本机多进程数据。[现有回放入口](../../experiments/runner/cluster_run.py)

| 顺序 | 操作设计 | 验收证据 |
|---|---|---|
| 1. 记录旧环境 | 开机后核对四台网卡、地址、有效服务端点；记录 PG 行数、对象清单、在途消息与持久卷 | 宿主 `virsh domiflist`、`virsh net-dumpxml default`，来宾 `ip route`、`ss -tn`，脱敏清单 |
| 2. 迁移四项服务 | 在新来宾盘上创建服务。先暂停新提交，排空任务和 outbox、确认消费进度，再取得一致的 PG 备份、MinIO 对象备份和 JetStream 状态备份。恢复核对后统一切换端点、重启 Agent 注册心跳。旧数据保留为切换前恢复点，恢复接单前只启用一套写端 | 来宾重启后可查询旧提交、按哈希读回旧对象。宿主旧业务服务停止后，从来宾提交普通题、CE、特判仍能完成，连接的目的 IP 属于来宾 |
| 3. 校准异构环境 | 以相同题包测各槽位的算力，双向测带宽和 RTT。可在实验网卡施加不同限速并复测，固定 CPU 配额、绑核和总资源 | 保存镜像、槽位数、实测速率与时延、初始缓存列表。宿主内的虚拟链路与给定的目标速率分别记录 |
| 4. 回放相同批次 | 比较现有在线策略、离线贪心、贪心加退火，保持同一到达轨迹、硬件总额、判定模式、缓存初态。先固定池规模研究任务放置，再固定任务算法研究池配比 | 每轮保存计划与实际节点对照、重复运行的完工时间、p95、传输量、判定一致率、规划和预热时间。分别给出纯执行时间和含准备成本的总用时 |
| 5. 展示故障 | 在预先设计的演练中令一个 eval 节点离线，观察心跳过期、任务重派、重复结果归并 | 用同一个测试点串起原计划、失联、实际承接节点和最终判定。标注测试针对来宾故障 |

研究问题可以收束为一句话：在给定的总算力和带宽下，提前规划任务与数据位置，能在哪些题目规模、缓存状态和提交强度下抵消规划本身的开销？上述对照允许得出“某些负载下简单在线派单更合算”这一同样有价值的结果。

## 7. NASouth24 D1 的可控生成负载

本节记录早期生成负载的设计和当时的题库盘点。当前工作区未收录 `assets/contests/nasouth24d1/`，若复现本节，先恢复对应版本的题包。真实负载主实验采用已归档的 Codeforces 提交，规模与筛选见[真实提交回放](debian_offline_worker_pools.md#7-用真实提交验收架构扩容和规划)。本节的生成语料使用 **2024 ICPC North America South Division — Division 1 的 A–M 全部 13 题**。本节的“生成测试代码”指生成**模拟选手提交的 C++ 源程序**。题目输入和标准答案使用仓库收录的原始配对文件。一份源码可以在同一条到达轨迹上出现多次，每次提交都独立分配 file_id。实验分别报告题目数、唯一源码数、提交事件数和实际执行测试点数。题库来源与题号索引（归档路径 `README.md`）

### 7.1 题面、样例与题解清单

下表保留原题号和目录名。`statement.html` 是题面，`tests/sample-N.in/.out` 是公开样例，其余同名 `.in/.ans` 是收录的正式测试。题解以 `accepted-solutions/` 中的通过源码为依据。逐文件核对得到 **21 组公开样例、512 组正式测试、47 份参考源码，其中 22 份为 C++**。每个输入都有唯一的同名答案。表中 C++ 数量是可供校准的种子数，目标 VM 上的通过率待测。

| 题号 | 题目与资料 | 样例 | 正式测试 | C++ 种子 | 实验中的用途或注意点 |
|---|---|---:|---:|---:|---|
| A | Welcome Sign（归档路径 `welcomesign`） | 1 | 30 | 1 | 多行文本，奇数留白左右交替，适合展示可解释 WA |
| B | Triangles of a Square（归档路径 `trianglesofasquare`） | 2 | 83 | 2 | 单点输入很小，测试点多，适合测派单与汇聚开销 |
| C | City Bike（归档路径 `citybike`） | 1 | 42 | 2 | 一个整数答案，可比较两份独立实现的耗时 |
| D | Duel of Cards（归档路径 `duelofcards`） | 1 | 25 | 1 | 输出最低和最高分，可用二者不同的输入验证错误变体 |
| E | Elevated Rails（归档路径 `elevatedrails`） | 1 | 41 | 1 | 多查询、多行答案，40 个输入超过 2 MiB |
| F | Finding Keys（归档路径 `findingkeys`） | 2 | 9 | 2 | 多行整数答案，可观测输入下载及输出比较耗时 |
| G | Intergalactic Team（归档路径 `intergalacticteam`） | 1 | 19 | 2 | 大输入、小答案，11 个输入超过 2 MiB |
| H | Herb Mixing（归档路径 `herbmixing`） | 2 | 29 | 1 | 小输入、单整数输出，可作为轻量负载的校准候选 |
| I | Island Memories（归档路径 `islandmemories`） | 3 | 88 | 2 | 91 点回流、输出 0 或 1，可观察长提交的完成尾部 |
| J | Perfect Squares（归档路径 `perfectsquares`） | 3 | 42 | 2 | 合法三平方分解可有多组，进入特判池 |
| K | Optimized Cheating（归档路径 `optimizedcheating`） | 1 | 20 | 1 | 最短合法操作序列可有多条，进入特判池 |
| L | Pianissimo（归档路径 `pianissimo`） | 2 | 22 | 3 | 三份 C++ 实现便于交叉校准，6 个输入超过 2 MiB |
| M | Virtual Reality Playspace（归档路径 `vrplayspace`） | 1 | 62 | 2 | 15 个输入超过 2 MiB，适合测试数据预热收益 |

### 7.2 把原始资料变成两套系统可用的题包

1. 只读扫描原始题库，生成 `catalog.json`。逐题保存题号、slug、题面路径、参考解路径和 SHA-256，逐点保存稳定 case_id、原始文件名、是否公开、输入/答案字节数及哈希。按文件 stem 配对，固定样例在前及其余点的自然排序，写入清单供两套系统共用。
2. 为 AlgoOS 派生 `problem.json` 及题包目录，为 DOMjudge 从同一清单派生其题包。保存相同输入、答案、顺序、判题规则、编译配置和资源限额。现有产物编译 profile 是 `cpp_baseline_v1`（g++、C++17、-O2），平台自身 C++23 和参赛源码的编译参数分别记录。缺少可靠的原赛限额时，两边用同一份标注为“实验配置”的校准值。[题包导入器](../../nodes/control/python/algoos_control/problem.py) · [编译配置](../../protocol/policy_v1.json)
3. 普通题按题面检查输出规则。特别核对 A 的字符位置、D 的两个整数和多行数字题的空白处理，使两系统对同一批候选输出给出相同判定。J 的 checker 检查恰有三个合法整数、范围与平方和（用足够宽的算术），或凭可信答案核对无解标记。K 的 checker 读取可信答案的最优长度或无解标记，检查操作编号、数量，按输入规则逐步执行并验证目标值唯一，拒绝多余内容。两者均测试“不同于标准答案但合法”“格式正确但解无效”“多余输出”。多解题按题面设置能容纳合法解的输出预算。两平台分别适配 checker 的参数与返回码，共用判定核心。J 题面（归档路径 `perfectsquares/statement.html`） · K 题面（归档路径 `optimizedcheating/statement.html`） · [当前 checker 调用约定](../../tests/fixtures/problems/special_pair/checker.cpp)
4. **大对象是正式实验的前置条件。** 按文件字节数统计，E/G/L/M 共 **72** 个输入大于当前 Eval Agent 的 2 MiB 读取上限，最大输入为 G 的 11,778,699 字节。后续实现需让 Eval/Special 的对象读取预算与题包清单匹配，限制单槽和全机并发内存，用最大对象实测冷下载、校验和缓存命中。完整题集基准保留全部 533 点。等待适配期间可用 21 个公开样例做 smoke，并在 manifest 标明子集。[Eval 读取限制](../../nodes/workers/eval/agent/algoos_eval/agent.py) · [Special 读取限制](../../nodes/workers/special/agent/algoos_special/agent.py)

### 7.3 如何生成大量有意义的提交代码

建议在实验工具侧实现可离线运行的生成器。同一 `catalog + 模板版本 + seed` 生成字节一致的源码。每个变体从一份真实参考解或具名故障模板派生，记录来源与修改。仅改注释、空格或变量名获得的新哈希，只适合专门的内容去重实验。主实验依靠**多种已验源码 × 明确的提交频次 × 固定的到达时刻**扩容。

| 候选类型 | 生成方式 | 纳入已验源码库的条件 |
|---|---|---|
| 参考 AC | 保留 22 份 C++ 原版；不同语言的其余参考解可用于离线复核 | 用正式编译 profile 在完整题包逐点跑通，记录机器、耗时、峰值内存 |
| 等价 AC、不同执行成本 | 按题编写有边界的变换，例如对同一结果采用直接分行输出或缓冲后输出，另可采用经过独立验证的替代算法。每条模板显式列出适用的种子 | 全点判定正确，记录校准得到的服务时间。只有观察到稳定耗时或 I/O 差异，才用作不同成本类别 |
| 可解释 WA | 为每题维护小型、可审阅的变异清单，记录“在哪一行逻辑改了什么”。例如 A 把奇数留白始终放同一侧，D 互换最小和最大得分，J 故意输出平方和不符的三元组 | 保存至少一个实际失败的 case_id、输入哈希和 checker 原因；全点仍通过的候选单列为存活变体 |
| CE、RE、TLE | 用最小故障模板分别制造一次确定的编译错误、一次明确的非零退出，以及有上界、无 I/O 的计算循环。TLE 模板在各目标节点用同一题限校准 | CE 无测试点执行；RE 与 TLE 都记录实际 reason。边界超时、跨节点判定变化或 SE 的候选进入诊断集 |

**贯穿示例。** A 的公开样例宽度为 7，其中 `we` 这一行的正确输出是 `..we...`。取 Bowen 的参考解作为父本，将“奇数留白后翻转方向”改为固定方向。它仍会编译，也能输出宽度正确的行，但在此样例后续需要反向对齐的行上会产生差异。生成器将父本、变动位置、期望 WA 及这个见证样例一并写入清单；校准器取得实际 WA 后，该源码才可被回放。这个流程也能发现某次修改根本没改变判定。样例输入（归档路径 `welcomesign/tests/sample-1.in`） · 样例答案（归档路径 `welcomesign/tests/sample-1.out`） · 参考解（归档路径 `welcomesign/accepted-solutions/welcomesign_bowen.cpp`）

建议先为每题准备“原版 + 两条等价候选 + 两条错误候选”，再加共享的异常模板。先用公开样例筛查，再在**完整 533 点中属于该题的全部点**上执行，冻结每份源码的逐点 verdict 和耗时分布。对 J、K 使用语义 checker。校准用运行与正式统计用运行分别归档，策略输入只读取校准数据。若目的是快速验证 CE/RE/TLE 链路，另建小规模故障批次，避免重复超时占满所有执行槽。建议的交换文件如下，名称为待实现接口。

| 产物 | 内容与用法 |
|---|---|
| `catalog.json` | 题包与参考源码版本，包含可重建的稳定测试点顺序 |
| `sources/<sha256>.cpp`、`variants.jsonl` | 按内容去重。每行存 problem_id、source_hash、parent_hash、template_id、seed、expected、实测见证和校准记录；允许相同故障源码用于不同题 |
| `trace.json` | 沿用当前 `entries` 格式，每条有 `offset_ms, problem_id, file, expected`。另存事件序号与源码哈希；路径相对于本次语料库。轨迹冻结后的事件数即实际提交数 |
| `runs/<run_id>/` | 保存题库/语料/轨迹摘要、节点与缓存配置、事件到 file_id 的绑定、实际节点、判定和时间。VM 回放器应按原始时间发向已部署 API，并发收集终态。当前回放器从 `tests/fixtures/submissions/` 读文件、循环扩写 entries 并启动 LocalCluster，需专用语料根目录与远程回放模式。[当前轨迹](../../experiments/workloads/cluster_mixed.json) · [当前回放器](../../experiments/runner/cluster_run.py) |

### 7.4 定稿规模与缓存偏差控制

**生成预算为 260 份候选源码，目标入库 156 份，正式策略实验每轮投 104 份。** 260 已含现有 22 份 C++ 参考解，因此首批最多新写或生成 238 份。预算覆盖 13 题，给编译失败、被优化为相同二进制、变异后仍通过或跨机判定不稳定的候选留出筛选余量。这些是设计配额，最终按验收清单填写实收数量。

| 工作 | 每题配额 | 全部 13 题 | 执行方法 |
|---|---:|---:|---|
| 生成与初筛 | 最多 20 份，含原版 | 260 个候选 | 优先生成约 12 个预期 AC、8 个预期 WA。先按源码哈希去重，统一工具链和构建路径编译以取得 bin_hash，再按可执行产物分组，最后校准全点 |
| 主语料入库 | 8 AC、4 WA | 104 AC、52 WA，共 156 份 | 每个 bin_hash 在主语料中只占一个名额。AC 覆盖不同实现或实测耗时，WA 要有见证点，优先保留失败位置和判定向量不同者 |
| 正式策略回放 | 每轮 6 AC、2 WA | 每轮 78 AC、26 WA，共 104 次提交 | 轮内每个 bin_hash 只提交一次。为 15 次重复预生成成对的选样、到达顺序和间隔，同一重复编号在所有对照配置使用同一条轨迹 |
| 故障诊断 | 按故障类型选择题目 | 另用已有 CE、RE、TLE 等小样例 | 保存编译失败、取消、超时和重试证据，单独报告诊断耗时 |

**怎样得到有意义的 12 份入选源码。** 先纳入该题通过验证的原始 C++ 解，再从其他语言参考解中选取有不同算法或数据结构的思路，独立实现 C++ 版本并逐点核对。之后补充题目相关的实现选择，例如 A 题逐行构造与整批缓冲输出，L 题优先利用三份已有 C++ 解。WA 从可解释的边界条件、比较条件或结果构造错误中产生。分别记录父本与变换，按实现家族查看实际编译时间、执行时间和二进制大小。不同哈希仍可能具有相同的性能行为，报告同时列出实现家族数。遇到桶缺额，优先补该题的实现思路；主轨迹每题 6 AC、2 WA 即可开跑。仍不足时下调各题到共同可用配额，公开实际分母。

**如何判断缓存偏差。** Welcome Sign 的本地编译对照中，原版、仅加注释、将 `size()` 换成 `length()` 的版本，在相同 g++ C++17、-O2 配置下生成了逐字节相同的二进制。当前 Compile Worker 每次执行编译；eval VM 按产物哈希缓存二进制。同一次提交运行多个测试点仍可复用 bin，同题不同提交也应共享 input 和 answer。主轨迹的唯一产物约束只控制**不同提交之间**的人为重复，它是低重复对照，真实选手提交的重复率还需独立数据估计。[编译执行](../../nodes/workers/compile/cpp/compile_service.cpp) · [节点文件缓存](../../nodes/workers/public/python/algoos_nodes/cache.py)

单独做一次敏感性对照即可检验这种影响。复制一条 104 份主轨迹，在每题的 6 个 AC 位置中挑 2 个，分别替换为同题其他已选 AC 的同产物源码变体，使 26 个位置发生跨提交重复，剩余 78 个产物各有一个首次出现位置。优先选校准时长相近的父本，保持题目、判定、到达时刻、节点配额和初始缓存一致。这个 25% 是**人为设定的重复位置占比**，实际命中取决于派单、预热和驱逐。分别测量各 VM 的 bin/input/answer 本地命中与请求数、回源字节及 p95。当前普通题的 `cache_hit` 是执行前的组合标志，上述分对象指标待补采集。每次配对回放将 Worker 文件缓存恢复到同一清单，热组记录预热内容与耗时，同时记录来宾、宿主及数据端页缓存采用的统一启动或预热过程。文件命中率不能直接换算为内存命中率。[评测节点取文件](../../nodes/workers/eval/agent/algoos_eval/agent.py)

**预算按测试点核算。** 13 题合计 533 个测试点。所有提交成功编译、采用 `all_cases` 且无重试时，每题投 8 次恰好执行 **4,264 个测试点/轮**。其中 J、K 合计 528 个评测点，另计实际 checker 调用数。仅 5 种在线策略 × 冷热两组 × 15 次重复，在一种节点配置上就有 **150 轮、15,600 次编译和 639,600 次评测点执行**。若改成每题投 80 次（每轮 1,040 份），同一矩阵变成 **6,396,000 次评测点执行**。DOMjudge、第二种池配置以及离线放置对照各自再占用机时。

**先测一轮的成本，再冻结矩阵。** 用每题一份参考解完成 21 个公开样例的冒烟，随后用每题 3 AC、1 WA 的 52 份提交跑完整点，共 2,132 点。记录端到端耗时、队列深度、编译/评测槽秒及 checker 次数。再跑一轮 104 份确认是否能形成持续排队，以实测单轮墙钟加恢复初态时间估算总机时。若机器过慢，统一退回已校准的 52 份轨迹并记录调整；若负载太松，先在相同源码规模下缩短到达间隔。每种最终选定条件保留至少 15 次配对重复，按轮统计吞吐与 p95、给出配对差值及其置信区间。104 次完成样本中最慢的约 5 个就会影响每轮 p95，保留逐轮结果供复查。

**千次只用于独立的持续压力实验。** 需要观察队列积压、长期吞吐或缓存驱逐时，再循环冻结语料达到 1,040 次提交，记录实际回放频次和命中率。这一组允许热点重复。规模较大本身不会增加实现家族数。正式实验开跑前仍需满足第 7.2 节的大对象与特判校验，以及第 6 节的真实 VM 回放条件。
