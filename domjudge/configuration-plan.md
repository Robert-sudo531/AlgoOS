# DOMjudge 9.0.1 对照组配置与代码适配方案

> 2026-12-11执行更新：本次主要产出为[通用部署指南](deployment.md)，按1个domserver + N个judgehost组织，当前实测N=1。原六机对照设想与待实施原文保留；当前进度见文末。

**第一轮采用官方 9.0.1 和官方判题调度。** 通过比赛配置与编译脚本对齐语言和运行条件，通过题包、校验器和 HTTP 客户端适配 CF991。这样能回答“同一批 C/C++ 提交、相同机器预算下，两套平台实际花了多少时间和资源”。AlgoOS 自身的贪心、模拟退火与在线调度另开轮次。本文是待实施方案，多机部署和配对测试按[实验手册](benchmark.md)执行。

## 1. 源码、运行版本和实验改动放在哪里

| 位置 | 用途 |
|---|---|
| [官方源码](upstream/domjudge-9.0.1/) | 按发行包原有目录展开。`judge/` 可读评测机实现，`webapp/src/` 可读提交、派发与结果接口，`sql/` 可查数据库初始化资料。 |
| [官方发行包](upstream/domjudge-9.0.1.tar.gz) · [官方校验值](upstream/domjudge-9.0.1.tar.gz.sha256sum) | 在 `domjudge/upstream/` 运行 `sha256sum -c domjudge-9.0.1.tar.gz.sha256sum` 可以复核离线副本。保留上游许可证与第三方依赖声明。[发行目录](https://www.domjudge.org/releases/) |
| [现有 Compose](compose/) | 固定 domserver 和 judgehost 为 9.0.1、MariaDB 为 11.4。来宾实际运行 OCI 镜像。部署时另外准备镜像离线包，并记录镜像 ID、digest 以及来宾与判题 chroot 内的工具链。修改本地源码后，运行中的镜像仍需重新构建、导入和切换。 |
| `domjudge/adapters/`（拟建） | 本项目维护的题包转换、语言与 ID 映射、validator、回放与导出工具。在此引用主项目共享语料和算法，避免引入第二套题库。 |

## 2. 先用配置建立可比较的基线

| 对齐项 | 实施决定 | 每轮验收证据 |
|---|---|---|
| 机器与资源 | 复用同一组 Debian 来宾及隔离网桥。control 运行 domserver，data 运行持久化 MariaDB，四台执行 VM 各运行一个 judgehost。两个系统分时执行，执行侧合计 4 vCPU、3,840 MiB。回放机位置和配额固定。 | VM 配额、CPU 绑定、chroot 内编译器、四个不同 judgehost 的报到与接单记录。若任一来宾容量需要上调，两端按新预算重跑。 |
| 比赛和权限 | 建立独立实验 contest，赛窗覆盖发送、排空和校验。创建已关联队伍的提交账号、独立的 API 只读采集账号。记录比赛 ID、题目与语言的外部 ID。每轮从导入完毕且无在途提交的基线开始。 | 从回放 VM 实际提交一个普通题；提交账号得到 ID，采集账号能看到该 ID 的判定和逐点记录。data 重启后仍能查到同一条记录。 |
| 全点评测与并行 | AlgoOS 选 `all_cases`。DOMjudge 选 Full judging（`lazy_eval_results=2`），核对题目级覆盖项，主轮开启 `enable_parallel_judging`；将 `verification_required` 设为关闭，避免人工确认时间进入延迟。以后若比较短路或关闭跨机并行，另存配置和轮次。 | 用“首点 WA、后面仍有点”的测试核对两端实际执行数。用 CE 确认两端均无程序运行点。归档实际生效配置。 |
| 限制与缓存 | 对齐题目的 CPU 时限、内存、输出上限、编译限制及语言时间系数。分别记录墙钟超时、内存计量方式、运行隔离与输出截断行为。冷、热缓存各建一组，热组使用相同预热提交。 | 正常、超时、超内存、超输出用例的原生结果和逐点计量；冷/热快照、内核与缓存条件。边界语义有差异时在该指标旁说明。 |

**语言标准需按提交选择。** 在 Jury 的执行脚本与语言配置里，为进入样本的每个 profile 建立可区分的 language ID，并绑定对应的编译 executable。开场和中段窗口先实现 `gnucpp98/11/14/17`、`cpp17` 和 `gnuc99`；功能组补 `c17` 等所选标准。根据主项目 profile 生成固定参数，保留 `gcc` 与 `g++`、`-std=c++17` 与 `-std=gnu++17` 的区别。用 chroot 内的实际命令核对优化、静态链接、架构、位宽、标准库和 GCC 版本，保存一份成功及一份应失败的方言探针。原标签含糊或为 MS C++ 时沿用两边相同的显式兼容映射，并单独计数。C23 进入正式轮前应在两端通过标准探针；历史提交 `39545536` 保留原字节和实际 CE。[主项目编译 profile](../protocol/policy_v1.json) · [历史方言映射](../experiments/profiles/cf991_dialects.json) · [已有工具链差异](../artifacts/verification/20261205_kvm_cluster/README.md)

## 3. 需要编写的实验代码

| 拟交付件 | 输入与输出 | 验收 |
|---|---|---|
| `adapters/package_cf991.py` | 读取同一 `problems.zip` 和题目元数据，复用主项目的完整性检查，生成 A–F 六个 DOMjudge zip 及逐点 SHA-256 清单。保留编号，将正式输入/答案放入 `data/secret/NNN.in`、`NNN.ans`。题包写入 external ID、题目时限（秒）、内存限制和 validator 配置。 | 从空比赛导入一次，回读实际生效的配置和点数。A–F 分别 76、61、69、72、61、222 点，逐点输入、答案与 AlgoOS 一致。公开样例不重复计入正式评测。先恢复空基线再重复导入，避免新增重复测试点。[AlgoOS 转换器](../experiments/runner/prepare_codeforces.py) |
| `adapters/validators/` | A–E 使用与 AlgoOS 相同的普通比较规则，对两侧输出统一换行、去行尾空格和制表符、去末尾空行，同时保留行内空格差别。F 复用现有 C++ checker，适配 DOMjudge 的输入文件、参考答案、选手输出标准输入和反馈目录。将 checker 的 0/1 映射为 validator 的 42/43，checker 自身错误单独上报。 | 两端运行相同的成对用例，包含内部空白、输出过量、两种等价最优表达式、非法表达式和损坏的参考答案。核对 AC/WA 和设施错误均能区分。[普通比较器](../nodes/workers/public/cpp/src/runner/comparator.cpp) · [F 判题逻辑](../experiments/checkers/cf991f.cpp) |
| `adapters/replay.py` | 复用已有的 `prepare_window` 选取和校验源码。按原相对到达时间，以相同速度和并发上限投递固定轨迹。向 `POST /api/v4/contests/{cid}/submissions` 发送 multipart 的 `problem_id`、`language_id` 和 `code` 文件，保留原始源码字节。将返回的 ID 与原比赛 ID、哈希、方言、计划/实际发送及接受时刻落盘。 | 极小批次验证提交、重启客户端后继续查已收 ID。POST 响应丢失时先对账，只有确认未接收的记录进入补投。超时、重复和未知状态单列。[选窗与 AlgoOS 回放](../experiments/runner/replay_codeforces.py) · [提交接口](upstream/domjudge-9.0.1/webapp/src/Controller/API/SubmissionController.php) |
| `adapters/export_results.py` | 比赛路径下按 `judgements?submission_id=…` 获取有效判定，按 `runs?judging_id=…` 采集已完成的测试点。普通队伍用于提交，逐点采集使用具备 `ROLE_API_READER` 的账号。保留平台 ID、judgement ID、原生 verdict、统一 verdict、时间、点数和来宾标识的来源。 | 主轮禁用人工重判操作；若发生重判，保留尝试历史，按最终有效 judgement 归并。一份提交只计一次终态，CE 可以没有 run。用 API 与只读导出交叉核对。客户端观察周转与服务端耗时分别计量。[判定接口](upstream/domjudge-9.0.1/webapp/src/Controller/API/JudgementController.php) · [逐点接口](upstream/domjudge-9.0.1/webapp/src/Controller/API/RunController.php) |

## 4. 上游代码改动的触发条件

先做一次 10 份左右的预演，检查现有 API、Jury 导出、judgehost 日志及只读数据库字段能否还原“何时接收、何时开始、何时结束、哪台机器执行、实际跑了多少点”。端到端延迟用同一回放来宾的单调时钟；节点 CPU、内存和网络用来宾采集器。若某个分阶段指标缺失，先在表中写明缺测，并记录需要增加的字段及用途。

确需更细的编译或调度计时，再在独立工作副本制作最小观测补丁，保留原版和有补丁两套镜像。以提交、judgement、run 和主机标识关联事件；同进程内记录单调时间差，另记 UTC 供对账。记录补丁、构建命令、基础镜像与结果镜像 digest。在同一小轨迹上分别开关观测，核对 verdict、点数和计时开销。**官方镜像的数据作为跨平台主结果，带观测补丁的数据用于解释阶段开销。** 调整判题算法、评分或工作分配会形成另一项实验，应独立编号。

## 5. 实施顺序与完成标准

1. **预置并冻结环境。** 在联网准备机导出镜像与依赖，在离线来宾上验证冷启动、各 judgehost 的真实编译/判题及数据库持久化。保留批准比较的 GCC profile 和逐机额度。
2. **先做判定等价验收。** 导入六题并逐点核对，跑 C/C++ 的 AC、WA、CE、RE、TLE、输出/内存边界以及 F 的正反例。原生 verdict、统一 verdict、不同原因分列。无法解释的差异先定位再计入正式比较。
3. **做两组可复现回放。** 冻结开场 100 份（100 倍到达，8 个在途请求）和中段 300 份（原速，8 个在途请求）。每个性能配置同一缓存状态做 5 对交替重复。两个窗口分别记录选定、发送、接受、终态、唯一 ID 和实际执行点数。两端都执行完并核对数量，再计算吞吐、周转 p50/p95、整批排空、资源峰值和跨机流量。
4. **交付证据。** 写入同一轮次的 `artifacts/experiments/<UTC>_algoos_vs_domjudge/<pair>/<system>/`。至少保留配置及镜像清单、编译脚本与 validator 哈希、题包和源码哈希、固定 trace、客户端事件、逐判定/逐点结果、系统监控和差异说明。相同输入可重算汇总即通过；下一阶段再固定负载研究 AlgoOS 预部署和在线策略。[轨迹 ID、资源预算与归档口径](benchmark.md)

## 2026-12-11 实施记录

| 项目 | 实际状态 |
| --- | --- |
| 固定官方9.0.1源码与介质 | 完整发行包、官方校验值、原样源码已保留；提供clone恢复脚本。 |
| 部署与自启动方案 | domserver + N个judgehost模板与启动单元已整理，N=1实际部署；后续按独立主机名、IP与daemon编号扩容。 |
| CF991与语言适配 | 六题561点逐字节核对并导入；普通/F校验器、七种方言配置已实现并验证。 |
| 回放与导出工具 | 已实现，10份实际回放/760点通过；重启客户端不重复提交、只读导出通过。 |
| 部署Markdown | 已整理实际步骤、数据保留、扩容、验收与已解决问题，详见deployment.md。 |
| 后续 | N>1实际扩容、资源/工具链等价核对、完整边界矩阵及正式配对重复实验保留待做。 |

原材料和历史记录保留，未提交或推送Git。本次只按实际结果登记，源码内核与官方调度未修改。
