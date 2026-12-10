# Debian KVM 上的 AlgoOS × DOMjudge 对照实验

**研究问题**是在固定总 CPU、内存和网络条件后，AlgoOS 将编译、按点评测、特判分池并跨机派发，会怎样改变整场提交的完工时间、尾延迟和传输开销。DOMjudge 提供完整比赛平台的工程基线。比较平台时先固定 AlgoOS 的职责配额和运行时策略，再用相同负载单独测贪心、退火及在线策略，才能判断差异来自哪一步。

## 1. 同一套来宾，按轮切换

以下规格取自 12 月 5 日的实测清单。正式轮开始时重新导出 VM XML、vCPU 绑定、CPU 型号、内存、磁盘和网卡配置，以实机值填写每轮清单。使用现有 `initial` 模板及 `algoos-lab` 隔离网络，跨来宾的流量经过 `virbr-alab`。宿主仅提供 KVM、虚拟磁盘和网桥。回放器、监控和数据服务也在来宾内运行。[六机规格与历史结果](../artifacts/verification/20261205_kvm_cluster/README.md) · [网桥定义](../deploy/offline/network.xml) · [离线克隆流程](../deploy/offline/README.md)

| 来宾及私网地址 | 历史规格（vCPU / MiB） | AlgoOS 基线轮 | DOMjudge 正式轮 |
|---|---:|---|---|
| control · 10.77.0.10 | 1 / 1,024 | API、调度、聚合 | domserver，Web/API 端口 12345 |
| data · 10.77.0.20 | 1 / 2,048 | PostgreSQL、NATS、MinIO、Redis | MariaDB 11.4，独立持久卷，内网端口 3306 |
| compile-01 · 10.77.1.1 | 1 / 1,024 | 编译，1 槽 | 1 个 judgehost |
| eval-01、eval-02 · 10.77.2.1、10.77.2.2 | 各 1 / 1,024 | 普通评测，各 1 槽 | 各 1 个 judgehost |
| special-01 · 10.77.3.1 | 1 / 768 | 特判，1 槽 | 1 个 judgehost |

两组各有 **4 vCPU、3,840 MiB 的执行侧预算**，另有等额的 control/data。DOMjudge 的每个 judgehost 可以承担编译和判题，AlgoOS 池的槽数描述各阶段并发。两种系统都可以使用完整执行预算，报告逐池/逐机的利用率，包括空闲的特判核。两台 eval 上各放一个 judgehost 适合先验证跨机接单；若用这个配置出吞吐数据，应列为“两台执行机”实验。四机正式组须先确认四台的编译和满载内存均能通过；若需扩大 768 MiB 等预算，给两组相同来宾作相同调整并重新实测。

建议另从模板建立一台固定配额的回放来宾，两组共用，同网且不参与判题。若只能使用现有六台，将回放器固定在 control，记录客户端 CPU、内存以及计划发送到实际发送的延迟。每对轮次使用同一种方式。正式轮使用独立实验克隆或可恢复的基线快照，按 A/B 顺序切换，避免服务争抢和历史数据串入下一轮。

## 2. DOMjudge 离线部署与验收

1. **备齐介质。** 在能联网的准备来宾收集 Debian 对应的 Docker Engine、Compose 插件和依赖，准备 amd64 的 `mariadb:11.4`、`domjudge/domserver:9.0.1`、`domjudge/judgehost:9.0.1`。记录上游镜像 digest、镜像 ID、导出包 SHA-256 和软件包版本。通过只读发布盘导入需要它的来宾，检验文件哈希和 `docker image inspect` 的 ID。用正式断网配置预演一次冷启动、编译及判题，纳入所需 chroot 和工具链资源。[官方镜像参数](https://hub.docker.com/r/domjudge/domserver/) · [Judgehost 安装条件](https://www.domjudge.org/docs/manual/9.0/install-judgehost.html)
2. **先启动 data。** 把 [data.yml](compose/data.yml) 放入 data 的 `/etc/domjudge/`，确认 Docker 数据目录位于已挂载的独立数据盘，给本实验单独留出卷空间。在该机私有 `/etc/domjudge/node.env` 中设置随机的 `MYSQL_PASSWORD` 和 `MYSQL_ROOT_PASSWORD`，文件权限 0600。模板只在 data 的内网地址发布数据库服务，入站来源限定为 control；用 `docker compose ps` 确认 MariaDB 健康。
3. **再启动 control。** 放入 [control.yml](compose/control.yml)，通过私有 env 提供同一对数据库凭据。默认 `MYSQL_HOST=10.77.0.20`；库和 Web 分属两台 VM。确认 control 到 data 的实际源地址与 MariaDB 初始化授权一致。用回放机访问 `http://10.77.0.10:12345/`，确认 API、比赛和提交权限，在 control 私下取得 judgehost 凭据。创建实验比赛及提交账号。
4. **逐台启动 judgehost。** 放入 [judgehost.yml](compose/judgehost.yml)，本机私有 env 中设置 `JUDGEDAEMON_PASSWORD` 和全局唯一的 `DJ_JUDGEHOST_NAME`（例如 `dj-eval-01`）。每个单核来宾内 `DJ_CPU=0`，多机可各用自己的 CPU 0。核查来宾 cgroup v2、判题进程实际 CPU 亲和性和运行时内存限制。四个名字都应在 Jury 启用、持续报到；给足并发任务并导出每台实际完成的 judging/run ID。
5. **保留可复现的起点。** 导入固定题包和 C/C++ 语言配置后，分别验证普通 AC、WA、CE、特判接受及拒绝；补测每一种要进入统计的语言方言。重启 data，复查同一 submission ID 及判定、题包可读性。保存无待评提交的基线快照、脱敏配置、容器/数据库健康记录和判定明细。恢复基线时保留原实例的数据盘与既有实验归档。

以下是 **data 来宾内** 的使用示例。control 与各 judgehost 使用相同目录及各自的 YAML 和 env。凭据只在来宾运行目录中填写。检查 Compose 时使用静默校验，避免把展开后的密码写入归档。

```bash
cd /etc/domjudge
docker compose --env-file node.env -f data.yml config --quiet
docker compose --env-file node.env -f data.yml up -d --pull never
docker compose --env-file node.env -f data.yml ps
```

## 3. 固定题目、语言和到达时间

- **正式题包选 CF991。** A–F 分别为 76、61、69、72、61、222 个归档正式测试点，共 561 点。两套包从同一份 `problems.zip` 转换。AlgoOS 已有转换入口；DOMjudge 按题生成可导入的 zip，保留测试顺序，将正式输入和答案按同一编号放入 `data/secret/*.in`、`*.ans`。题面样例单独展示，导入后核对两边实际计分点数和逐文件哈希，避免公开样例重复计数。导出每题实际生效的 CPU 时限、wall 上限、内存和输出上限。[题包清单](../assets/contests/codeforces991/problems.json) · [AlgoOS 转换器](../experiments/runner/prepare_codeforces.py) · [DOMjudge 题包规范](https://www.domjudge.org/docs/manual/9.0/problem-format.html)
- **验证同一种答案判定。** A–E 以当前 AlgoOS 普通比较器为准，用空白、换行、额外输出等边界样例核对 DOMjudge validator。F 是多解题，复用现有 C++ checker 的判定逻辑，适配 DOMjudge 的参数、选手输出和退出状态，验证两份不同合法答案及非法答案。AlgoOS 使用 `all_cases`；DOMjudge 明确设置 `lazy_eval_results=2`（Full judging），并记录 `enable_parallel_judging` 的值，主对照启用跨机并行。提交首点即 WA 的多点用例，核对两边实际执行点数。[普通比较器](../nodes/workers/public/cpp/src/runner/comparator.cpp) · [CF991F checker](../experiments/checkers/cf991f.cpp) · [DOMjudge 9.0 配置表](https://www.domjudge.org/docs/manual/9.0/configuration-reference.html)
- **源码保留原始字节和语言标准。** 对每条记录保存来源 ID、源码 SHA-256、原语言标签、本地方言、两端 language ID 和实际编译命令。逐项对齐 GCC/G++ 版本、CPU 特性、位宽、`-std=`、优化等级及静态链接。GNU 与 ISO 方言分别匹配；旧标签和 MS C++ 的兼容映射单列。仅在两边支持的 C/C++ 配置上做正式比较，保留不兼容记录和分母。现有来宾 GCC 14.2 的 C23 验证和来源提交 `39545536` 的目标选项均有已知差异。[兼容映射](../experiments/profiles/cf991_dialects.json) · [历史逐条差异](../artifacts/verification/20261205_kvm_cluster/replay-100-summary.json)

CF991 源码包收录同场 C/C++ 源码 10,583 份，其中 10,582 份落在比赛时间窗内，归档判定全部为 OK，F 仅两份。按创建时间、数值 submission ID 排序后冻结以下窗口。它们适合复现实机负载，正确性另用有明确预期的失败和边界样例覆盖。[源码分布](../assets/contests/codeforces991/sources.json) · [原回放事件和 ID](../artifacts/verification/20261205_kvm_cluster/replay-100.jsonl)

| 轨迹 | 选取规则 | 实际组成与用途 |
|---|---|---|
| 开场 100 份 | `offset=0, count=100`，首末 ID 39545154、39545750 | 99 份 A、1 份 B，全 C++。100 个 ID 和源码哈希均与历史回放一致。复现条件为到达加速 100 倍、HTTP 在途请求上限 8 |
| 比赛中段 300 份 | 时间窗居中的连续 300 份，`offset=5141, count=300`，首末 ID 39558398、39559137 | 56 份 A、150 份 B、76 份 C、18 份 D，含 3 份 GNU C，原始跨度 131 秒。作为多题吞吐主对照，保留原相对到达时间 |
| 正确性与特判 | 固定 C/C++ 功能用例和已审阅的 E、F 提交，单独列来源、预期和方言 | 补齐两个时间窗没有覆盖的判定、题型和语言。若人为改变到达或类别比例，标为合成/分层负载 |

本次工作区的题包 SHA-256 为 `11a87e01f33eea9bf6c5a4f3e82d8f9fffcd1f72d8e1f75fc52f867930fdc82c`，源码包为 `fa2465cb9bf5a2ce942a3e2ea4a232866e438288193e7839170a554015483d8a`。大文件在本地 `assets/contests/codeforces991/{problems,sources}.zip`，新检出可按仓库资料索引准备。[归档说明](../assets/contests/codeforces_archives.md)

## 4. 回放接口与实验次序

把两端适配器接到同一份冻结轨迹。AlgoOS 已有 `prepare_window` 及 HTTP 回放器，经 `POST /api/v1/submissions` 得到 `file_id`。DOMjudge 适配器待接入，通过比赛的 `POST /api/v4/contests/{cid}/submissions` 投递源文件、题目及语言 ID，按返回 ID 从该比赛的 `judgements` 收集最终有效判定，处理重判、未完成或待人工确认状态。请求字段及授权按所装 9.0.1 的 `/api` 核对。两端都保存“来源 ID → 平台 ID → 最终判定”。回放机以单调时钟记录计划发送、实际发送、接受、观察终态时刻，保持等价的轮询精度。超时先按已接收 ID 补采，发送结果不明的提交单列对账，避免重复提交。[当前 AlgoOS 回放器](../experiments/runner/replay_codeforces.py)

| 顺序 | 负载及配置 | 准入或产出 |
|---|---|---|
| E0 功能与判定 | 单 judgehost 验证后扩到四机。固定普通及特判用例，覆盖 C 和 C++、AC/WA/CE/RE/TLE、输出和内存边界；每类有确定预期 | 检查全部提交终态、逐点计数、各节点接单和原生 verdict 映射，保留差异明细。预期差异先解释并单列，未解释的差异修复后重跑 |
| E1 单提交 | 同批预选用例逐份提交，上一份到终态再发下一份。两组固定完整拓扑和并行设置，各做冷、热轮 | 无提交间排队的端到端 p50/p95，另报编译、点运行、特判时间 |
| E2 / E3 主对照 | E2 用居中 300 份、原速、相同请求并发上限 8；E3 用开场 100 份、100 倍、上限 8。两端使用第 1 节同额资源 | 整批完工时间、提交/秒、p50/p95、实际执行点数、节点 CPU 和网卡字节。100 倍仍保留到达间隔；全在同一时刻到达应另标为合成突发 |
| E4–E6 扩展 | 混合判定、分阶段开销、长时间稳定性分开跑。混合组固定样本和类别，长跑预定提交数及持续时间 | 分类别延迟、判定差异、资源峰值、失败/重试率和漂移 |
| AlgoOS 内部对照 | 运行时固定 `cache_aware`，对同一资源清单和负载分别生成贪心、退火方案，落地后重放。在另一组固定配额，用支持策略切换的显式 legacy 模式对比在线堆调度 | 归档规划输入、seed、预算、部署方案、实际配额和实测指标；分开列离线预测、策略变化与跨系统结果。[规划入口](../planning/README.md) · [在线策略清单](../protocol/policy_v1.json) |

每个性能配置先跑一对试验核准容量和排空时长，再对同一硬件、窗口、缓存状态做 **5 对正式重复**，每对交替 A→B 或 B→A。冷轮恢复已导入题包且尚未判题的同一基线；热轮在该基线上以相同的 20 份非计时提交预热并等到排空。记录应用缓存和来宾页缓存状态、宿主磁盘缓存控制范围。预热数据不计入完成数。历史开场回放曾在 230 秒时只观察到 13 份终态，最终 100 份全部排空耗时约 1,528 秒，正式轮应为排空留足时间。

## 5. 每轮收什么，什么时候可以下结论

每轮同时记录两种时间。客户端周转按“观察终态 − 实际发送”逐份计算；整批吞吐按“完成数 ÷（最后观察终态 − 首次实际发送）”计算。另报服务端接收至完成、排队、编译和测试点运行时间；同一时间差取自同一时钟域。DOMjudge 以最终有效 judgement 和逐点 run 为准。阶段时间无法取得时记为缺测。原生 verdict 与统一映射同时保留，区分未接受、编译失败、判题设施失败和超时未排空。逐轮报告中位数、p95 和样本数，小样本的 p99 标为探索值。对 5 对配对轮分别算吞吐比、p95 差，再报中位数和四分位区间。

结果约定放入 `artifacts/experiments/<UTC>_algoos_vs_domjudge/<pair>/<system>/`。每轮保存 `manifest.json`（系统、版本、镜像 ID、有效资源/缓存配置、轮次顺序、时钟、语料和轨迹哈希）、冻结轨迹、客户端事件、逐提交与逐点结果、节点指标及异常说明。每对另存判定差异和汇总。核对“预定、发送、接受、终态、唯一来源 ID”五个计数，并检查两端实际执行的点数和程序版本。保留失败与不完整轮，注明原因和补跑编号。[项目实验归档约定](../experiments/README.md)

**当前待交付**的是 DOMjudge 题包转换及 F 的 validator 适配、C/C++ 方言配置、DOMjudge 回放/终态导出、Debian 多机注册与持久化证据，以及两端配对重复的逐条结果。已有的 99 AC / 1 CE、7,509 个执行点和 1,527.601 秒属于 12 月 5 日 AlgoOS 单侧的特定轨迹；正式结论应使用上述同条件复跑。[历史原始汇总](../artifacts/verification/20261205_kvm_cluster/replay-100-summary.json)
