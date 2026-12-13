# 16 vCPU 试点复盘与 12 月 13 日正式实验交接

**16 vCPU 演习已完成。** 12 月 12 日 23:18（北京时间），AlgoOS 与 DOMjudge 的部署、数据持久性、同源配对、混合规格规划、网络和 CPU 干预、断点续跑及归档均已验收。保留了此前六轮 W100 和全部已定位的失败轮。5,000 和 10,000 份正式窗口已在隔离负载机核验。80 vCPU 上架检查后直接进入正式计时。[16 核执行手册](server_pilot_16vcpu.md) · [80 核正式方案](server_experiment_80vcpu.md) · [阶段回执](../../artifacts/verification/20261212T031448Z_server16_kvm/rehearsal-handoff/results/rehearsal/stages.tsv)

## 今天测到了什么

试点以 `6170d7af7df1` 为基线，随后应用逐项复测的现场修复。语料为 **Codeforces 991（Round 491 Div. 2）**。A4 的 control 为 2 vCPU / 4 GiB，data 为 3 / 6，四台执行机各 2 / 3.5，运行 compile、eval、eval、special，各 1 槽。业务组合计 13 vCPU / 24 GiB。回放在独立来宾中发送，判题数据存放在 data 来宾的持久盘。[环境与物料清单](../../artifacts/verification/20261212T031448Z_server16_kvm/manifest.json) · [发布源文件哈希](../../artifacts/verification/20261212T031448Z_server16_kvm/rehearsal-handoff/release-source-sha256.txt)

| 实测项目 | 结果 | 可用于回答的问题 |
|---|---|---|
| A4 开场 10 份历史提交 | 原速、8 个在途 POST、`cache_aware`、`all_cases`。10 份均来自 A 题，接受 10、终态 10、全部 AC。760 点中两台 eval 分别完成 **399 / 361** 点。 | 普通题的编译、跨机分发、执行与结果回收已走通。 |
| A4 回放耗时 | 回放机从首次实际发送到观察到末条终态 **159.015 秒**，末次发送后排空 **126.014 秒**。服务端单份提交至终态中位数 **58.635 秒**，最大 **125.837 秒**。 | 可用于估冒烟轮等待时间。这里只有一种题型、一次观测。 |
| A4 功能与六题覆盖 | 8 个定向用例均符合预期，覆盖 C17、C++17、AC、WA、CE、RE、TLE 和特判正反例。另取 A–F 各一份原始提交，6 份均 AC，各完成 **76、61、69、72、61、222** 点。F 的 222 点均记录为 `source=special`。 | 561 是六道题各跑一份的计分点总数。760 是开场十份 A 题各跑 76 点。两批独立核算。 |
| A4 持久性 | 重启及关机再启动 `p16-data` 后，旧结果逐字段相同。从 MinIO 重新读取的 C17、C++17 源码字节 SHA-256 对应提交记录。新投 C17、C++17 均 AC。 | 已验证独立数据盘、旧数据读回和恢复后继续判题。 |
| 32 MiB 内存边界 | 两边使用同一份 C 源码和一个点。A4 为 RE，原因为 `NONZERO_EXIT`。D1 原生为 RTE，统一为 RE。 | 此探针记录申请失败时的退出判定。内核 OOM 需另由 cgroup 事件验证。 |
| D1 部署与功能 | domserver 和 MariaDB 容器 healthy，`/var/lib/docker` 挂独立盘。修复导入后，31 份功能提交中 30 项预期判定通过，另有 1 项内存边界观察。七种方言各通过正反探针。 | 六题、特判及七种方言通过实机验收。 |
| D1 回放与持久性 | 单 daemon 的 W10 为 10 AC、760 点，初次发送到末条终态 **163.406 秒**，其中排空 **130.397 秒**。domserver 重新开机后，两份旧提交的判定可读、源码 SHA-256 相同。新 C17、C++17 各 1 份，均为 AC。 | 旧 DOMjudge 回放在记录终态前先下载逐点明细。T2 起，统一终态轮询并在排空后导出逐点结果。 |
| T2 D1 单 daemon | 接受 100、终态 100，99 AC、1 CE。7,509 个执行点均来自 `pilot16-judge01-0`。来源 `39545536` 产生 CE。首次发送到末条终态 **1,580.354 秒**，排空 **1,478.369 秒**，约 **4.751 点/秒**。 | 已得到单进程参照。发送迟到 p95 约 15 ms，多 daemon 与拆机的时延等后续实测。 |
| T2 D1 同机四 daemon | 同一 W100 来源清单和实际执行点数。接单量按 daemon 0–3 为 **1,880／1,875／1,871／1,883**，执行区间确有四路重叠。首次发送到末条终态 **371.906 秒**，排空 **269.921 秒**，约 **20.191 点/秒**。 | 在本次 D1 两轮中，四个 daemon 的点吞吐约为单 daemon 的 **4.25 倍**。正式重复轮次由 80 核实验执行。 |
| T2 D2 双机各两 daemon | W100 为 99 AC、1 CE、7,509 点。第一台分别执行 1,905、1,884 点，第二台各执行 1,860 点。确认四路实际重叠。全批 **380.831 秒**，排空 **278.850 秒**，约 **19.717 点/秒**。 | 四个 daemon 分布在两台 VM 上也能同时接单。 |
| T2 D4 四机各一 daemon | W100 为 99 AC、1 CE、7,509 点。四台依次执行 1,889、1,936、1,865、1,819 点，确认四路实际重叠。全批 **405.714 秒**，排空 **303.730 秒**，约 **18.508 点/秒**。 | D1/D2/D4 均已核对来源清单、库内源码和并发。拓扑之间的差值仍需重复轮次。 |
| T2 A1 单机三池，双 eval 槽 | 修补后的 W100 为 99 AC、1 CE、7,509 点。全批 **2,103.543 秒**，排空 **2,001.559 秒**，约 **3.570 点/秒**，端到端 p95 为 **1,923.418 秒**。 | A1 和 DOMjudge 的 100 个来源 ID、源码哈希、编译标准及逐提交判定一致。A1 采用固定的 compile／eval／special 1／2／1 槽配置。 |
| T2 A2 两台执行机 | W100 有 100 个接受事件与终态，99 AC、1 CE、7,509 点。两台 eval 分别执行 **3,720、3,789** 点，全批 **2,007.335 秒**，约 **3.741 点/秒**。 | 与 D2 源清单逐字节相同。CE 仍为来源 39545536，唯一平台 ID 已核对。 |

13:15，A1 已从独立写层启动，compile／eval／special 实际为 **1／2／1 槽**，普通与特判均 AC，W100 已接受 100 份。13:35，首批 55 个终态中有 50 个 TLE，抽查显示超时点 CPU 仅 0–1 ms，但 wall 达到约 2,001–2,003 ms。当时暂停了拓扑切换，让异常轮排空并由后台程序归档。后续先核验多线程沙箱修补，再从独立写层重跑 A1。修复后先验 A1，再由短窗演习接续。[A1 准入名册](../../artifacts/verification/20261212T031448Z_server16_kvm/a1-role-smoke/nodes.json) · [A1 三池运行记录](../../artifacts/verification/20261212T031448Z_server16_kvm/a1-role-smoke/ordinary-and-special.json)

后续现场采样捕获三个沙箱启动子进程在 `futex_wait_queue` 各等待约 2 秒。复测脚本已在试点机排队，先保存异常轮，再构建并检查修补。工作站上，两条线程的 **128／128** 次启动均在 ASan/UBSan 下完成，seccomp 也按原规则拒绝了测试用的 `socketpair`。完整 PID 命名空间、cgroup 和真实回放以试点机结果为准。[本地检查范围与连接记录](../../artifacts/verification/20261212T031448Z_server16_kvm/a1-local-sandbox-check.log)

17:54 通过新地址核对原有主机密钥和写层，宿主本次启动时间为 17:48:40。两座桥、veth 及原 A1 的四台来宾已恢复。按旧平台 ID 只读查询，100 个已接受的 ID 及源码哈希全部对应，重启前后均有 83 份终态，包括 75 TLE、7 AC、1 CE。剩余 17 份保留在原写层，完整对照另用干净写层重跑。17:56，Debian 13.8 来宾中启用 PID 命名空间、seccomp 和 cgroup 的 128 次双线程启动均通过 ASan/UBSan，三个角色的发布二进制已构建并记录 SHA-256。[原轮 ID 对账](../../artifacts/verification/20261212T031448Z_server16_kvm/a1-reboot-recovery/recovered-old-ids.json) · [二进制校验清单](../../artifacts/verification/20261212T031448Z_server16_kvm/a1-reboot-recovery/SHA256SUMS)

18:01 核对 A1 修补后的 W10。旧 W100 中对应十份源码为 9 TLE、1 AC。修补后同一组源码为 **10 AC、760 个实跑点**，都由双槽 `eval-11` 执行，首次发送至最后观察到终态为 **152.281 秒**。旧轮负载为 100 份，修补后的冒烟为 10 份，运行时间按各自窗口记录。修补后的 W100 使用独立写层 `t2-a1-sandbox-v2`。[W10 逐提交事件](../../artifacts/verification/20261212T031448Z_server16_kvm/a1-patched-w10/events.jsonl) · [W10 逐点结果](../../artifacts/verification/20261212T031448Z_server16_kvm/a1-patched-w10/details.jsonl.gz)

18:37，A1 的独立写层 W100 已归档。100 个平台 ID 各自唯一，唯一 CE 仍为 `39545536`。已核对新旧轮的同源哈希，并确认新轮的 100 个平台 ID 均重新生成。两台 A2 执行来宾已完成初始准入，接着从自己的写层启动计时。[原始事件](../../artifacts/verification/20261212T031448Z_server16_kvm/a1-patched-w100/events.jsonl) · [逐点结果](../../artifacts/verification/20261212T031448Z_server16_kvm/a1-patched-w100/details.jsonl.gz)

A1 的 7,509 个实际执行点均为 AC，单点沙箱 wall 中位数为 13 ms，p95 为 32 ms，最大 59 ms。全批则用时 2,103.543 秒。两个指标的计时范围不同，正式实验需要同时保留提交排队、派发、执行和终态观测的时间数据。[逐点结果](../../artifacts/verification/20261212T031448Z_server16_kvm/a1-patched-w100/details.jsonl.gz) · [评测调度循环](../../nodes/control/python/algoos_control/control_service.py)

原批次的回放和故障证据仍保存在试点宿主 `~/algoos-pilot/results/T{1..6}/`。A2 排空后，短窗协调器完成了 A4/D4 配对、混合 VM 的 planning、网络和 CPU 干预、选窗与恢复。接续日志为 `~/algoos-pilot/logs/rehearsal-20261212.log`，完成标记为 `~/algoos-pilot/results/rehearsal/finished`。以实际归档和复测回执判定阶段状态。

## 短窗演习

| 验收环节 | 现场证据 |
|---|---|
| T3 A4/D4 配对、等窗预热与归档 | 两边的预热段各 3 AC／228 点，开场短窗各 10 AC／760 点。两段分别核对有序来源清单、源码、方言、逐提交判定和点数。A4 两台 eval 完成 403、357 点。D4 四个 daemon 完成 191、192、189、188 点。额外运行 CF991 F，222 点均由特判路径得出 AC。[A4 结果](../../artifacts/verification/20261212T031448Z_server16_kvm/rehearsal-handoff/results/T3/rehearsal-a4/summary.json) · [D4 结果](../../artifacts/verification/20261212T031448Z_server16_kvm/rehearsal-handoff/results/T3/rehearsal-d4/summary.json) · [F 的逐点结果](../../artifacts/verification/20261212T031448Z_server16_kvm/rehearsal-handoff/results/T3/rehearsal-a4/ordinary-and-special.json) |
| T4 混合规格规划与部署 | 四台执行 VM 实配为 **4+2+1+1 vCPU**，A–E 各两份和一份特判共 11 AC。固定、贪心、退火都完成普通题和特判。贪心和退火分别配置编译／评测／特判 **6／2／1** 与 **8／2／1** 槽。同计划重复应用为 `unchanged`，候选启动失败为 `rolled_back`，随后新任务能提交并完成。退火复测的两个小数配额由 Agent 读回为 **1,656,200** 与 **54,600 μs／1 s**。[贪心报告](../../artifacts/verification/20261212T031448Z_server16_kvm/rehearsal-handoff/results/T4/a4-mixed-greedy/planning/runs/20261212T145637Z_planning_ed3202cc/planning_report.md) · [退火报告](../../artifacts/verification/20261212T031448Z_server16_kvm/rehearsal-handoff/results/T4/a4-mixed-anneal/planning/runs/20261212T150503Z_planning_1fd3f9ea/planning_report.md) · [事务回退](../../artifacts/verification/20261212T031448Z_server16_kvm/rehearsal-handoff/results/T4/a4-mixed-greedy/rollback.log) |
| T5 网络和 CPU 干预 | 1 Gbit/s 档正／反向约 970／957 Mbit/s。100 Mbit/s 档复测为 **97.5／96.7 Mbit/s**。每向加 5 ms 后 RTT 增加 **9.95 ms**。两台机器的 CPU 配额降至 50%，单核 SHA-256 基准降至约 49.9% 和 49.8%，另两台基本持平。整形与配额撤销后双桥恢复无整形且 RTT 回到 0.79 ms，各机 CPU 基准恢复到原值的约 99.8%–100.1%。干预下普通题、特判均 AC。[完整网络条件](../../artifacts/verification/20261212T031448Z_server16_kvm/rehearsal-handoff/results/T5/a4-mixed-rehearsal/conditions.json) · [干预中的判题](../../artifacts/verification/20261212T031448Z_server16_kvm/rehearsal-handoff/results/T5/a4-mixed-rehearsal/ordinary-and-special.json) |
| T6 大窗指纹与两平台断点恢复 | 隔离负载机生成的 5,000／10,000 份窗口指纹与离线清单相同，均排除了 GNU C11。A4、D4 各在持久化前 4 个接受回执后停一次，按同一目录续跑。每组最终 **10 个唯一来源、10 个唯一平台 ID、10 AC／760 点**。接受与终态映射一致。[A4 断点事件](../../artifacts/verification/20261212T031448Z_server16_kvm/rehearsal-handoff/results/T6/recover-a4/events.jsonl) · [D4 断点事件](../../artifacts/verification/20261212T031448Z_server16_kvm/rehearsal-handoff/results/T6/recover-d4/events.jsonl) · [窗口核验](../../artifacts/verification/20261212T031448Z_server16_kvm/rehearsal-handoff/results/T6/windows/verified.txt) |

统一回放器测得 A4 和 D4 的开场短窗终态轮询耗时中位数分别为 **19.7 ms、68.9 ms**。两组的逐点导出均在排空后执行，另用 **0.30 秒、0.62 秒**。5,000／10,000 窗的轮询成本由正式轮同一日志记录。[A4 事件](../../artifacts/verification/20261212T031448Z_server16_kvm/rehearsal-handoff/results/T3/rehearsal-a4/events.jsonl) · [D4 事件](../../artifacts/verification/20261212T031448Z_server16_kvm/rehearsal-handoff/results/T3/rehearsal-d4/events.jsonl)

## 已修复的 D1 首启故障

**故障已复现。** 试点脚本通过 SSH 将脚本正文送入 `bash -s`。等待 domserver 初始化的 `docker compose exec -T domserver test -s …` 继承了同一个标准输入。现场最小复现中，探针前后各放一条打印语句，共用输入时只出现 `BEFORE`。给探针加 `</dev/null` 后，`BEFORE` 和 `AFTER` 均出现。原流程因此跳过后面的 SQL 导入，直到负载机调用配置 API 才报缺七种语言。domserver 中的 `bootstrap.sql` 与准备机文件哈希一致，导入标记缺失，库查询也证实 0/7。[现场复现](../../artifacts/verification/20261212T031448Z_server16_kvm/d1-readiness.log)

1. 在试点宿主的 `~/algoos-pilot/continue-domjudge-d1.sh` 已将就绪探针接入 `</dev/null`。后续来宾安装脚本复制到目标后以 `bash 文件名` 执行。SQL 导入显式读取 `"$HOME/bootstrap.sql"`。
2. 在 `p16-domserver` 核对目标数据库、提交数和生成的语言／编译脚本 ID。若与本次快照相同且预定 ID 均空闲，在现有试验库按部署手册执行一次 SQL 事务，保留现有卷。再次运行时先读库，已有部分 ID 就先核对差异。以 **数据库和 API 都列出 7/7 种方言**为验收条件。[SQL 导入步骤](../../domjudge/deployment.md) · [语言生成器](../../domjudge/adapters/languages.py)
3. 从负载机运行 `domjudge.adapters.configure` 建赛、上传编译脚本和六题，再用新的输出路径运行 `--verify-only`。核对六题共 561 点、全点评测、并行判题、关闭人工确认和有效赛窗。启动一个 judge daemon，核实已注册并真实接单。[配置入口](../../domjudge/adapters/configure.py)
4. 运行 D1 功能集、开场 10 份和数据持久性检查。保留来源 ID → 平台 ID、终态和逐点记录。W10 应有 10 个唯一来源、10 个终态、760 个实际点评测。排空后关机再启动 domserver，读取旧提交和源码，再各投一份 C 与 C++。恢复中遇到已有平台 ID 时按 ID 补查，避免重复投递。[功能验收程序](../../tests/scenarios/verify_domjudge.py)

## 其余现场问题与处理

| 遇到的问题 | 本次怎么处理 | 正式机上怎么验 |
|---|---|---|
| 两次实例预检都曾缺少硬件虚拟化能力 | C5ad 来宾看不到 `svm`。换 C7i 后，直到启用嵌套虚拟化并重启，才出现 `vmx` 和 `/dev/kvm`。 | 在批量传盘前跑 `virt-host-validate qemu`，启动一个 KVM 域，实际登录串口与 SSH。 |
| 物料传输中断、跨可用区、盘空间不足 | 旧实例根分区只余约 4.7 GiB，另挂 100 GiB EBS。新实例在另一可用区，断线后续传并校验 1,153 项文件与 Debian DVD。200 GiB 新盘在本次交接时余 142 GiB。 | 登记卷所在区、挂载点和物理可用空间。冻结母盘哈希，记录完整克隆或 qcow2 写层模式。用试点 W100 估首轮所需容量和快照空间，依据正式轮实际占用更新。 |
| 名义内存与内核可见内存有差距 | 32 GiB 规格的主机实际可见 **30.81 GiB**。 | 以 `MemTotal` 核实 80 核机实际预算，算入 QEMU 进程、页缓存与负载机。记录 swap、steal 和内存压力，对两平台采用共同可行的配额。 |
| 离线来宾缺 Docker CLI，编译器与开发机版本不同 | Debian 准备机补装 `docker-cli` 后完成镜像准备。GCC 14.2 的完整 ASan/UBSan CTest **6 过、1 失败**，失败项为 `c23_v1: wrong_standard`。本场七种 C/C++ 方言探针均通过。Python 测试 244 过、54 跳过、10 未选中。 | 在断网来宾实际执行 `docker compose version`、离线载入镜像。两端登记编译器、ISA 和方言参数，复核七组正反探针及历史 CE `39545536`。C23 单列工具链缺陷，保留原始失败日志。 |
| ext4 数据盘标签被截短 | 原标签 `pilot16-algoos-data` 超长，标签校验中止。改为 `pilot16-algoos`，按 UUID 挂载，随后通过重启读回测试。 | 为两个平台分别核对磁盘序列号、UUID、挂载点和服务启动顺序。先挂盘，再启动容器，重启后读旧对象复核。 |
| 第一次抓到的 A4 节点清单只有 control | `nodes.json` 拍得早。随后逐点记录证明两个 eval 均接单，F 的判定来自 special。早期快照不足以验证全部配额。 | 开始计时前等待所有预定实例心跳和准入，保存完整名册、实际 slots、CPU 和内存配额，再做一份普通题及一份特判。D 组同样按实际接单的 daemon 编号核对并发。 |
| DOMjudge 事件全部收齐，按节点导出首轮报列名错误 | 9.0.1 现场库 `judging_run` 的字段是 `start_time`。更正后按原提交 ID 补采，保留单 daemon 的原始计时。 | 上架时用一条已终态提交验证 SQL 的执行点和时间区间，按期望节点数断言实际接单及并发。 |
| A1 只收到 eval 和 special 的心跳 | 共机配置初次生成后归 `root:root` 所有，非 root 的编译 Agent 无法读。节点配置改为 `root:algoos`、`0640`，保持各实例各自的 Unix socket 与 slots。 | 从真实 Agent 用户检查配置可读，观察各角色上线后再投普通题和特判。 |
| A1 快照写层已建，QEMU 无法遍历父目录 | 在 `umask 077` 下隐式创建的 `disks/rounds` 为 `0700 root:root`。显式创建两层目录并设 `0755` 后，libvirt 读取写层并启动 data。写层按原有 `0600` 管理。 | 核对每层目录权限、QEMU 实际用户和存储链。先从独立写层启动 data 并读取旧记录，再放行首个计时轮。 |
| 宿主重启后两个试验网关闭，veth 消失 | 核对原有域磁盘路径后，重新启动两个 libvirt 网络并恢复原 veth 与管理地址，按旧 ID 从 data 查询记录。 | 把恢复隔离网和启动顺序写进宿主恢复流程。检查负载机启动标识，跨重启的旧事件与新计时轮分别保留。 |
| 隔离来宾与宿主时钟存在秒级偏差 | A4 组的 7 台来宾均报告 NTP 未同步，SSH 中点法估出的偏移为 −1.91 至 −1.39 秒。统一回放用负载 VM 的单调时钟计算端到端时延。结束后，以有时间同步的宿主校正 D4 组和负载机。六台的中点偏移估计从 −1.56 至 −0.70 秒收敛到绝对值 ≤8.3 ms，SSH 往返时长随校时表保留。 | 上架时同步来宾，计时前后保留偏移和估计误差。节点间误差无法满足精度时，用各自的同钟时长、事件关联和客户端端到端时间归因。[校时前](../../artifacts/verification/20261212T031448Z_server16_kvm/rehearsal-handoff/results/rehearsal/clock-check/before.tsv) · [校时后](../../artifacts/verification/20261212T031448Z_server16_kvm/rehearsal-handoff/results/rehearsal/clock-check/after.tsv) |
| 混合机规划清单缺三台执行机 | CPU 探测循环内的 SSH 继承宿主机器清单的标准输入。首次留下首台的 OpenSSL 结果，组装清单时报 `KeyError: '10.77.2.1'`。SSH 改接 `</dev/null`，沿用已通过的 T3，重跑 T4。 | 机器清单的每行读入与远程命令的标准输入分开。规划前比对 inventory、CPU 结果与预定域列表的机器数和 ID。 |
| T4 续跑卡在已解包的题包 | 负载机已有题包后，SSH 接收方提前结束，仍开启的 tar 流触发管道失败。先查题包目录，缺失才传输。修正后沿用现有题包，读回四台执行 VM 的 4／2／1／1 核，并提交 11 份校准任务。 | 重试时保留成功的物料，启动传输前检查接收条件。阶段日志同时记录非零退出码。[首次采集失败](../../artifacts/verification/20261212T031448Z_server16_kvm/rehearsal-handoff/results/rehearsal/diagnostics/t4-cpu-stdin/first-failure.log) · [四机清单](../../artifacts/verification/20261212T031448Z_server16_kvm/rehearsal-handoff/results/T4/a4-mixed/machine-measurements.json) |
| 跨机部署的内存预算校验报超额 | control 生成清单时的 MemTotal 比另一次快照启动的实测值恰好多 **4 KiB**。部署在修改任何来宾之前拒绝计划。演习输入为每机扣出 **16 MiB** 重启余量，在贪心和退火中使用同一预算。 | 规划输入的内存预算以部署时的可见内存为上限，预留内核和快照切换差额。按每机实际预算与 cgroup 限额存档。 |
| 部署器进入事务时，控制面健康接口返回 HTTP 500 | `begin` 创建了 `root:root` 状态目录，API 的 `algoos` 用户无法检查暂停标记。把 control 的目录权限改为 `root:algoos 0710`，让 API 可检查标记。部署状态文件仍由 root 以 `0600` 写入。安装脚本先建目录，现有来宾的 `/healthz` 已恢复 200。 | 上架检查访问状态目录前后的健康接口，并验暂停期间创建提交返回 503、恢复后可以提交。[健康接口前后状态](../../artifacts/verification/20261212T031448Z_server16_kvm/rehearsal-handoff/results/rehearsal/diagnostics/t4-gate-permissions/after.txt) · [目标部署器](../../deploy/scripts/role_deployment.py) · [控制端安装](../../deploy/scripts/install_node.sh) |
| 退火部署在启用 Agent 时回退 | systemd 257 拒绝配置中的 `165.625%`、`5.4687%`，内核 `cpu.max` 变成 `max`。按 systemd 可表示的两位小数向下量化，重新计算部署版指标。首次异常事务恢复旧配置，修复后按相同退火输入部署成功并完成判题。 | 用真实退火输出构建 slice 并查内核 `cpu.max`，同时存求解建议与实际部署值。[配额转换](../../nodes/workers/public/python/algoos_nodes/resource_runtime.py) · [systemd 失败日志](../../artifacts/verification/20261212T031448Z_server16_kvm/rehearsal-handoff/results/rehearsal/diagnostics/t4-quota-precision/systemd-rejections.log) |
| 三秒带宽探针汇总偏高 | 四条 TCP 流各自计时，首轮正向汇总为 112.2 Mbit/s，超过原先容差。保留原报表，复测用 10 秒测量窗口并省去前 2 秒，得到正／反向 97.5／96.7 Mbit/s。 | 用较长稳定窗口，保存每流计数、方向、持续时间和整形计数，逐轮核对影响业务的实际带宽。[首次测量](../../artifacts/verification/20261212T031448Z_server16_kvm/rehearsal-handoff/results/rehearsal/diagnostics/t5-short-bandwidth/conditions.json) |
| A1 双槽评测出现低 CPU、整段 wall 到限的 TLE | 保留异常轮，核查原 Runner 的多线程 `clone` 后启动逻辑。修补将 seccomp 过滤器编译和 tmpfs 参数分配移到父进程，PID 命名空间中以 `_Fork()` 启动判题程序。来宾含 PID/mount namespace、cgroup 与 seccomp 的 ASan/UBSan 并发回归通过，W10 和 W100 均复测。 | 用至少两个并发槽先跑真实 W10。比较单点 CPU、wall、超时原因及源码 ID，再开始吞吐实验。 |

[两次主机预检与后续部署](server_pilot_16vcpu.md) · [来宾测试日志](../../artifacts/verification/20261212T031448Z_server16_kvm/guest-validation.log) · [A4 启动时的节点清单](../../artifacts/verification/20261212T031448Z_server16_kvm/a4/nodes.json)

## 从演习交接到 80 核正式轮

| 顺序 | 操作 | 归档和判断 |
|---|---|---|
| ① 完成 16 核交接 | 按短窗清单逐项复核。移交镜像与题包哈希、修补源码、运行配置、双桥、磁盘链、节点和日志。 | 服务与恢复验收在演习完成。任何未复测问题要标明影响的正式组。 |
| ② 上架 80 核 | 宿主预留 8 vCPU / 22 GiB，负载机 4 / 8，两系统业务各 68 / 168。一次只开一个业务组。核对实配内存、NUMA/SMT、CPU 绑定、卷和双桥、服务与槽。 | 以配置、服务与来宾状态作为准入依据，按预先冻结顺序进入正式区组。 |
| ③ 正式采集 | 主对照用 5,000 份，长跑用 10,000 份。发布受限网络、异构规格、扩容和 planning 的各轮参数。每个区组采用相同来源 ID、源码、标准、到达顺序和缓存恢复点。 | 每轮保留客户端事件、服务端完工时间、逐点结果、节点/资源、可见写入与排空。用首个正式区组实测更新机时和空间预算。 |
| ④ 纠错 | 若正式轮暴露配置偏差、数据丢失或观测异常，先保存日志和初态。修正后按原有条件重跑受影响的配对区组。 | 保留失败轮及修复依据，并注明正式统计纳入的轮次。 |

主对照与一轮长跑按总案为 **225,000 次平台提交**，另计扩容、异构和诊断组。5,000／10,000 两窗各只有一份 F，专门的正式负载用于测特判池容量。[80 vCPU 正式矩阵与归档规范](server_experiment_80vcpu.md)

## 正式轮的机时和盘占用输入

- 80 核的两个窗口已用派生归档离线核对，无 GNU C11，首尾 ID、有序 ID 哈希和 C/C++ 方言计数吻合。隔离负载 VM 使用同一归档读回的两份检查文件与工作区副本一致。[5,000 份核对](../../artifacts/verification/20261212T031448Z_server16_kvm/rehearsal-handoff/offline-windows/window5000.json) · [10,000 份核对](../../artifacts/verification/20261212T031448Z_server16_kvm/rehearsal-handoff/offline-windows/window10000.json)
- A1 修补后 W100 的 7,509 个原生沙箱 wall 时间合计 96.488 秒，全批为 2,103.543 秒。正式轮同时保存提交、compile、dispatch、执行和终态观测时间，才能分辨尾部由哪一段形成。A1 的 13 ms 点内中位数与端到端吞吐属于不同测量口径。[A1 逐点原始数据](../../artifacts/verification/20261212T031448Z_server16_kvm/a1-patched-w100/details.jsonl.gz)
- A1、D1 四 daemon、D2、D4 的 W100 在宿主分别增长约 **309、367、656、682 MiB**，对应 data 或 domserver 业务卷净增长约 **25、22、33、36 MiB**。宿主值覆盖写层、采集等开销，业务卷值也包含维护写入。按大小窗放大估算时分别记账，以首批正式轮的高水位校正。[首尾盘占用与校验清单](../../artifacts/verification/20261212T031448Z_server16_kvm/rehearsal-handoff/storage-SHA256SUMS)
- A1 与 A2 的评测点对象缓存命中分别为 7,275／7,509 与 7,104／7,509。同一份源码编译出的二进制跨多个测试点复用，cache_hit 同时检查所需的二进制、输入和标准输出对象。正式分析另计不同来源的源码哈希、编译缓存和文件页缓存。[评测 Agent 的命中逻辑](../../nodes/workers/eval/agent/algoos_eval/agent.py)
- 若每轮预算为四小时，完整 5,000 窗与 10,000 窗分别需要至少约 **24、48 实跑点/秒**的全批有效吞吐。快照恢复、固定预热和导出另计。关键区组优先按机时排序，超时与切换需保留原始记录。[正式选窗与排期](server_experiment_80vcpu.md#3-正式矩阵与排期)

## 原始数据在哪

| 内容 | 16 核试点宿主原始位置 | 仓库副本 |
|---|---|---|
| A4 回放时间、来源与平台 ID | `~/algoos-pilot/results/T1/a4/a4.jsonl` | [回放事件](../../artifacts/verification/20261212T031448Z_server16_kvm/a4/a4.jsonl) |
| A4 全部 760 点、每节点计数、时延 | `~/algoos-pilot/results/T1/a4/w10-results.json` | [逐点 JSON，gzip](../../artifacts/verification/20261212T031448Z_server16_kvm/a4/w10-results.json.gz) |
| 8 个定向用例和六题 561 点 | `~/algoos-pilot/results/T1/a4/functional-a4.json` | [功能结果，gzip](../../artifacts/verification/20261212T031448Z_server16_kvm/a4/functional-a4.json.gz) |
| A4 重启前后结果、源码哈希 | `~/algoos-pilot/results/T1/a4/` | [重启记录](../../artifacts/verification/20261212T031448Z_server16_kvm/a4/persistence-a4.json) · [冷启动及内存用例](../../artifacts/verification/20261212T031448Z_server16_kvm/a4/cold-restart-a4.json) |
| 修补后 A1 的 W100 | `~/algoos-pilot/results/T2/a1/` | [回放摘要](../../artifacts/verification/20261212T031448Z_server16_kvm/a1-patched-w100/summary.json) · [拓扑 XML](../../artifacts/verification/20261212T031448Z_server16_kvm/a1-patched-w100/topology/p16-a1-01.xml) |
| A2 W100 的回放和对账 | `~/algoos-pilot/results/T2/a2/` | [摘要](../../artifacts/verification/20261212T031448Z_server16_kvm/rehearsal-handoff/results/T2/a2/summary.json) · [原始事件](../../artifacts/verification/20261212T031448Z_server16_kvm/rehearsal-handoff/results/T2/a2/events.jsonl) · [SHA-256](../../artifacts/verification/20261212T031448Z_server16_kvm/rehearsal-handoff/a2-SHA256SUMS) |
| D1 安装过程和失败位置 | `~/algoos-pilot/logs/domjudge-d1.log`、`~/algoos-pilot/results/T1/d1/` | [虚拟机状态、只读库查询与最小复现](../../artifacts/verification/20261212T031448Z_server16_kvm/d1-readiness.log) |
| D1 恢复后的数据 | `~/algoos-pilot/results/T1/d1/` | [功能集](../../artifacts/verification/20261212T031448Z_server16_kvm/d1/functional/summary.json) · [W10 事件](../../artifacts/verification/20261212T031448Z_server16_kvm/d1/replay10/events.jsonl) · [源码读回哈希](../../artifacts/verification/20261212T031448Z_server16_kvm/d1/persistence-source-after.tsv) |
| D1 单 daemon 的 W100 | `~/algoos-pilot/results/T2/d1-single/` | [回放摘要](../../artifacts/verification/20261212T031448Z_server16_kvm/d1-single-w100/summary.json) · [逐提交事件](../../artifacts/verification/20261212T031448Z_server16_kvm/d1-single-w100/events.jsonl) |
| D1 同机四 daemon 的 W100 | `~/algoos-pilot/results/T2/d1/` | [回放摘要](../../artifacts/verification/20261212T031448Z_server16_kvm/d1-four-w100/summary.json) · [逐进程接单与并发](../../artifacts/verification/20261212T031448Z_server16_kvm/d1-four-w100/daemon-summary.json) |
| D2 与 D4 的 W100 | `~/algoos-pilot/results/T2/d2/`、`~/algoos-pilot/results/T2/d4/` | [D2 回放](../../artifacts/verification/20261212T031448Z_server16_kvm/d2-w100/summary.json) · [D4 回放](../../artifacts/verification/20261212T031448Z_server16_kvm/d4-w100/summary.json) |
| 短窗和最终 VM 状态 | `~/algoos-pilot/results/T{3..6}/`、`~/algoos-pilot/results/rehearsal/` | [最终 VM 状态](../../artifacts/verification/20261212T031448Z_server16_kvm/rehearsal-handoff/results/rehearsal/final-vm-state.txt) · [T6 与最终证据哈希](../../artifacts/verification/20261212T031448Z_server16_kvm/rehearsal-handoff/t6-final-SHA256SUMS) · [完整演习日志](../../artifacts/verification/20261212T031448Z_server16_kvm/rehearsal-handoff/logs/rehearsal-20261212.log) |

表中 `~` 指宿主用户 `ubuntu` 的家目录。结束时负载 VM、domserver 和四台 D4 judgehost 运行，AlgoOS 组和模板关机。两份 gzip 解压后与服务器原始 JSON 字节相同。W10 原文件 SHA-256 为 `63dfe6b41d73859844a38bf215bdb25dc03f68ec7d23e962e447f42c63c0fe97`，功能集为 `d00a2f04a0f93df572a080684202e97ce6a2008088e7cc906a7b0836621b6d07`。


## 12月13日W100性能只读排查

基于 `Maybe-Final / 2413d3c` 和已归档W100。本次只分析文件与代码，未连接云服务器、启动服务或修改运行参数。执行者为AI；[复核脚本](../../artifacts/verification/20261213_w100_performance_review/analyze.py)与[机器结果](../../artifacts/verification/20261213_w100_performance_review/analysis.json)记录数据哈希及合成检查范围。

### 数据先核对

- 六组有序来源清单相同，接受的来源／源码哈希／方言相同，均100个终态、99 AC/1 CE、7,509点。并发POST中同一due时间的事件顺序可互换，原始事件仍保留。
- A1/D1四daemon全批耗时比 **5.656**，A2/D2为 **5.271**。两系统业务总预算相同；AlgoOS只有2个eval槽，DOMjudge为4个daemon。W100为99份A、1份B，special池在该窗口无F题任务。
- A1点内wall中位数13 ms、p95为32 ms，合计96.488 s；整批2,103.543 s。wall计时在cgroup准备之后开始，Agent文件准备、控制面流转及部分本地资源准备不在其内，需各自计时。并行点的时间和不能直接从整批时间扣除。
- A1终态观察相对服务端finalized_at的最大延迟约1.35 s，1 s客户端轮询解释不了数百至上千秒的差距。A1对象缓存命中96.9%，命中仍有哈希校验和任务快照；它与CPU缓存、编译缓存分别统计。

### 已确认的代码行为与待测影响

| 位置 | 已核实的行为 | 应补的测量与优先动作 |
| --- | --- | --- |
| [control循环](../../nodes/control/python/algoos_control/control_service.py) | 每轮dispatch结束固定sleep(0.3)，outbox轮询另sleep(0.1或0.3)。 | 先记录READY→派发→发布→Agent收到的时间。以事件唤醒／合并派发作单变量候选，保持槽位核算、背压与重试语义。 |
| [scheduler](../../nodes/control/python/algoos_control/scheduler.py) | 无空槽或填满后，仍遍历后续提交、读编译结果／题目／全部点；提交行锁保持到事务结束。真实函数加内存数据库替身复现：64份×76点时，派0或2点均执行194次SELECT，读回4,864行点记录。 | 这是合成查询计数，尚无云端耗时归因。优先检查无容量提前返回／填满即结束、缩小锁范围，测SQL次数、事务时长与锁等待。 |
| [outbox](../../nodes/control/python/algoos_control/outbox.py)与[Database](../../nodes/data/python/algoos_data/database.py) | 逐条等待JetStream确认，逐条同步事务更新；每个事务新建并关闭连接，且数据库调用直接运行在async发布循环内。 | 记录建连、查询、发布确认耗时及事件循环延迟；分别评估连接复用、异步／线程移出和批量确认。保留幂等发布。 |
| [结果消费](../../nodes/control/python/algoos_control/control_service.py)与[聚合](../../nodes/control/python/algoos_control/aggregator.py) | 结果逐条处理；每点独立事务，重读提交全部点并更新提交状态。与scheduler访问同一提交行。 | 记录结果到达→持久化、事务／锁等待时间；再评估批量聚合或减少重复读取。 |
| [Agent](../../nodes/workers/public/python/algoos_nodes/agent_base.py)、[缓存](../../nodes/workers/public/python/algoos_nodes/cache.py)及[沙箱](../../nodes/workers/public/cpp/src/sandbox/sandbox.cpp) | 容量随2 s心跳更新；每点读取校验对象并制作快照；本地cgroup准备在wall计时前。 | 增加Agent、RPC、沙箱准备／回收计时；检查有积压时的空槽时间。心跳反映存活与容量的职责需结合在途任务一同核对。 |

目前证据把优先排查方向指向短任务下的派发、数据库／消息开销及资源配置，尚不能给各段分摊5.66倍，也尚未排除沙箱计时外的资源准备开销。planning离线预测和已修复的旧futex异常，分别按其实际运行阶段分析。

### 下一轮最小定位批次

1. 冻结同一W100、总预算、槽位、语言标准、缓存初态和到达轨迹；用同一时钟记录各阶段耗时，跨机用关联ID和校时结果对齐。先原样复跑，保存CPU、磁盘、网络、空槽、SQL和锁等待采样。
2. 按测得长段，依次只改变派发策略／扫描范围、数据库连接与发布路径、结果处理方式；每次完整核对来源、判定、点数、去重和恢复，再比较整批与p95。批量化与事件唤醒需保留容量预留及失败重投。
3. 并发配置另设独立对照：在相同总资源内比较2／4个eval槽，同时记录compile/special配额。DOMjudge主对照仍保留4个daemon，增加并发配置说明。单变量结果取得后再决定大窗排期。

复算命令（已安装项目Python依赖的环境，从仓库根目录运行）：

```bash
python artifacts/verification/20261213_w100_performance_review/analyze.py . /tmp/w100-review.json
```

脚本读归档并导入 scheduler，数据库全部为内存替身。该脚本断言对应原排查基线 `2413d3c`，请在对应代码版本执行。它验证资料一致性和代码路径。

### 12 月 13 日优化后续

本机对照使用原 W100 前六份 CF991A 源码和 76 个正式点，双槽下首份入库至末份终态中位耗时由 23.730 秒降至 4.472 秒。每版三轮，均为 6 AC。样本数、到达方式、硬件和计时边界与上述云端数据不同。原 A1／D1 比值继续保留，后续以同环境、同窗口的正式对照为准。[改动与实验设计](../../性能改进进度.md) · [新旧版本原始数据](../../artifacts/verification/20261213_worker_performance/cf991/)
