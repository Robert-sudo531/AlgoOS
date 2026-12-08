# 职责规划输入输出契约

## 当前规则与完成状态（2026-12-06）

2026-12-07 R1补充：普通入口先由deploy.offline.plan_roles按版本化默认策略自动补全／规范化并有界恢复，再交给原C++严格检查与求解；不接AI服务。有效值和合法0保留，原始输入／补全输入、字段处理及双哈希留痕，plan绑定补全后的原始字节。缺失机器容量与推定职责为规划假设，后续部署由R2自动核验；最终无法合理恢复时才输出明确诊断。低层inspect／roles-greedy／roles-anneal保持原严格语义。

2026-12-08 R2已实现：统一入口deploy.offline.run_planning输出planning_report.md与同源JSON；目标配置完成一次后自动核验资源、重算、生成配置及切换／回退，无每轮人工审批。配置指纹相同且健康则不重启；control读取实际实例名册，不解析报告。plan绑定本轮最终补全／核验输入，内核配额规范化后重新评价；原始输入及处理依据保留。本机真实闭环已通过，真实SSH／六机迁移待验收。命令与边界见[当前用法](README.md)，下文分期记录保留历史。

planning在部署前读取机器资源和题目／负载特征，以职责贪心或模拟退火输出`deployment_plan.json`（v2）：机器职责组合、执行实例、CPU／RAM／槽位／缓存配额与预测。control/data位置固定；control按实际准入实例运行cache_aware，compile／special保留共享消费者。新流程不输出逐测试点首选位置或预热清单。

P1–P5的离线与本机接入／恢复已验收；P6提交前说明已整理，Git交审待安排。六机迁移、跨机校准、生产隔离与完整故障矩阵仍待完成。当前命令见[用法](README.md)，具体状态见[改造进度](../规划模块改造进度.md)。

`roles`读取control名册，`dynamic`提供普通在线运行；两者固定cache_aware。旧位置表和其他在线策略仅在显式`legacy`模式启用。`ready`表示离线约束和预测评价通过，激活还需运行包、名册及目标主机核验。

## 契约与分期记录（原文保留）

下文P1–P4的“本次／待开始”等文字记录对应批次，字段约束继续沿用；最新完成状态与命令入口见上节。

P1，2026-12-05，基线 `Maybe-Final / 87a41d1`。用户已确认：**control/data固定；只搜索compile、eval、special的职责组合；运行时默认沿用control已有的cache_aware贪心。**

P1已完成契约与合成样例；P2新增C++ `inspect --input <v2输入> [--plan <候选方案>]`，完成读入和资源语义检查。P3.1已实现给定职责方案的统一评估；P3.2职责贪心、P3.3模拟退火与合成对照已完成；P4.1配置转换、P4.2运行包与隔离资源验证已完成；P4.3业务激活与control接入仍待开始。旧`greedy/anneal`与`ALGOOS_PLACEMENT_PLAN`继续使用旧任务位置表，不能接收v2文件。

## 1. 职责和身份

| 对象 | 含义 |
| --- | --- |
| machine_id | 一台资源独立核算的目标机器。本轮部署例以VM为边界，CPU、内存和网络由该机所有职责共享。宿主与其VM的资源不重复计数。 |
| fixed_roles | 已经指定在本机的control/data职责，planning不迁移、不增加副本；它们与操作系统的开销计入本机预留资源。 |
| allowed_roles | 本机允许规划的执行职责集合，仅compile/eval/special；空数组表示只保留固定服务。 |
| node_id | 一个单角色Agent＋Worker执行实例。多职责共机通过不同实例表示，各有独立ID、Socket和工作目录。 |

固定服务的位置与执行角色的搜索分开。默认样例不在control/data机器上新增执行角色；若输入明确给这些机器非空allowed_roles，仍须扣除预留后再规划。

planning输出机器职责及资源预算，部署层把machine_id映射到inventory中的主机／地址并创建实例。具体提交与测试点由control和现有队列消费机制在运行时分配。

## 2. 文件和版本

| 用途 | 文件／标识 |
| --- | --- |
| 输入格式 | [role_input_v2.schema.json](schemas/role_input_v2.schema.json)，`kind=role_planning_input`、`version=2` |
| 输出格式 | [role_output_v2.schema.json](schemas/role_output_v2.schema.json)，`kind=role_deployment_plan`、`version=2` |
| 后续输出文件名 | `deployment_plan.json`，由P3算法生成；本次没有生成可部署方案。 |
| 旧格式 | 现有无版本输入、version=1的任务分配输出和TSV继续留作旧模式对照，暂不改动。 |

格式Schema使用JSON Schema 2020-12。v2仅是planning文件版本，不修改跨节点消息的ver=1。Schema约束结构、类型、枚举与状态组合；ID引用、资源加和、题目覆盖和可行性等跨字段规则在P2落实。Schema校验通过不等于算法、部署或语义检查通过。读入须拒绝重复键、NaN和Infinity，相关运行时解析在P2实现。

## 3. 输入

所有样例明确使用`null`表示未知，避免用0或极大值替代缺失信息。

| 字段 | 单位／用途 |
| --- | --- |
| machines[].cpu_cores | 正整数核数／vCPU数，未知为null。 |
| cpu_score | 相对参考单核的算力倍率，正数；未知为null，不能直接由主频线性推断。 |
| reference_cpu | 顶层的参考CPU／校准说明；cpu_score和各题costs.cpu_ms使用同一参考。不清楚基准时写null并列入估计说明。 |
| memory_bytes | 整机RAM总量，bytes，未知为null。 |
| cache_bytes | 可规划的磁盘对象缓存空间，bytes，与进程RAM分开核算；不包含data的业务持久卷。 |
| network.bandwidth_mbps | 有效可用带宽，十进制Mbit/s；本轮按机器共享链路建模，不给每个角色各复制一份满带宽。 |
| network.rtt_ms | 往返延迟，ms；与带宽分别记录。 |
| reserved_resources | 操作系统及固定服务预留的CPU核份额、RAM bytes；从整机容量中扣除，未知也写null。 |
| problems[] | 已提供概况的题目；problem_id是题目身份，不是某次提交或测试点任务。 |
| workload.problem_count | 规划场景的题目总数；完整信息时等于problems长度。未知或题目概况不足时显式补估计／列缺项，不默认缺失题目成本为0。 |
| test_case_count、expected_submissions | 每题测试点数量、预期提交数量；不是必须提前知道的真实提交事件。 |
| size_parameters | n、m等规模参数；输入／输出字节数由input_bytes_per_case、output_bytes_per_case另行表示。 |
| time_complexity、space_complexity | 复杂度描述文本；记录用途与估计依据，不执行任意表达式，也不直接当成毫秒或bytes。 |
| limits | 题目时限与内存上限，ms和bytes，分别保留；上限不是实际耗时／内存估计。 |
| costs.compile | 每份提交的编译CPU时间、峰值RAM估计及source来源说明。 |
| costs.eval | 每测试点的参考CPU时间、峰值RAM估计及source；用于估计运行成本。 |
| costs.special | 每个需checker的测试点的额外检查成本；普通题为null表示不适用，特判题提供对象，未知值写在对象内。 |
| workload.arrival_pattern、window_ms | batch表示集中到达，window_ms=null表示不适用；uniform表示窗口内到达；正数表示窗口长度，null表示尚缺该信息；unknown表示缺少到达信息。 |
| workload.cache_state | cold表示本轮仿真从空的应用对象缓存开始；unknown表示未提供缓存初态，需要显式假设／补充。宿主与来宾页缓存另在真实实验记录。 |
| runtime_policy | 首轮固定为cache_aware，与用户确认的control默认贪心一致。 |

CPU时间单位ms，容量单位bytes。带宽不使用含糊的MB/s。cpu_ms=0只表示实际记录到的零值／测量分辨率，未知必须为null；后续估计器如需最小服务时间，应显式记录归一化规则。

### 不完全信息处理

1. 决定能否部署的CPU／RAM总量、预留资源等硬信息不足，输出`needs_information`并给出缺失字段；不得假定无限资源。
2. 算力、带宽、题目成本等性能信息不足时，可使用保守值或多场景估计，记录字段路径、采用值和依据。信息不足以评价时仍输出`needs_information`。
3. `null`不是0；普通题没有special成本、batch没有到达窗口是上述两种明确的“不适用”例外。
4. 信息相互矛盾时作为输入错误处理；资源已知但找不到满足约束的职责方案时，才使用`infeasible`。

## 4. 输出

输出不含旧式逐任务`assignments`。算法与部署关心的是下面这些内容：

| 字段 | 用途 |
| --- | --- |
| kind、version | 区别于旧逐测试点位置表，防止误加载。 |
| input_sha256 | 原始UTF-8输入文件字节的SHA-256，带`sha256:`前缀；与原输入快照一起保存，不能混用重新排版后的文件哈希。 |
| algorithm、variant、seed、iterations | 算法、贪心准则或变体名、随机种子与预算，记录实际采用值。 |
| runtime_policy | 本轮统一的运行时仿真／control默认策略。 |
| machines[].fixed_roles | 原样保持输入中的固定职责与所在机器。 |
| machines[].allocations[] | 执行实例的role、node_id、CPU份额、RAM、slots及磁盘缓存预算。 |
| estimated_metrics | 预测完工时间、预测下载量，单位ms和bytes；未评估时为null。预测与真实运行结果分别记录。 |
| assumptions、missing_fields、diagnostics | 估计依据、缺失项、不可行原因或补充信息。路径用`/machines/…`等形式定位原输入。 |
| example_only | 手工参考示例为true；真实求解输出为false。 |

### 状态和资源约束

- `draft`：未完成完整语义和评价检查的草案；P1手工输出示例使用此状态。
- `ready`：硬信息齐全、资源／职责约束和预测评价已完成，且example_only=false、missing_fields为空；P4部署入口仍需核对原输入与实际环境。
- `needs_information`：缺少完成规划所需的信息，missing_fields至少一项；不交给部署执行。
- `infeasible`：输入已知且合法，但约束下没有可行职责配置，diagnostics说明原因；不交给部署执行。

P2必须实现的语义检查：机器／题目／实例ID唯一；输出machine_id能对应输入；首轮control/data各有一个固定位置，输出fixed_roles与输入一致；执行role属于该机allowed_roles；node_id角色前缀一致；所需编译和评测职责有覆盖，存在预期特判负载时覆盖special。题目数、负载与成本单位一致。

每机`预留CPU＋各实例CPU份额 ≤ 整机CPU`，`预留RAM＋各实例RAM预算 ≤ 整机RAM`；实例磁盘缓存之和不超过该机cache_bytes。slots是并发上限，不能当作CPU核数：例如1.5核预算可以设置2槽，但模拟与实际配置都须考虑两槽共享这1.5核。网络同样按整机共享，固定服务占用需要在带宽估计／假设中说明；固定data节点的共享带宽也不能为每个Worker复制一份。实际限速和配额下发在P4验收。

部署时须携带原输入快照，校验input_sha256，并在P2/P4完成资源加和与职责引用等语义检查；仅有输出文件或Schema通过都不足以自动部署。

## 5. 运行时规则与兼容

本轮以现有cache_aware为默认：control先筛选存活且有空槽的实例，再在当前可调度集合中依据预计服务时间、缓存惩罚和负载做贪心选择，平局按既有顺序和ID处理。compile/special保留当前共享消费者路径。

离线仿真的“节点如何选”与control规则对齐，仿真实际推进的耗时可来自题目成本／网络模型。不要把更准确的离线运行成本直接偷换成control已经获得的实时估计；具体对齐与校准在P3/P4验证。现有策略库暂不删除，本轮仅确定默认。

新文件由部署层消费，control依据实际注册的角色和容量工作。P4需收口`ALGOOS_PLACEMENT_PLAN`与旧位置优先逻辑；P1不改这些运行入口，也不把v2JSON直接塞入旧reader。P1参考输出不得部署；旧六机计划派单记录作为旧模式回归基线保留。

## 6. 三个输入样例与参考输出

**全部数值是P1合成示例，未采集实际机器性能，也未运行新规划算法。**

| 文件 | 要说明的内容 | 后续预期 |
| --- | --- | --- |
| [role_input_complete.json](examples/role_input_complete.json) | 固定control/data，四台执行机器、两题；机器容量、成本与负载信息齐全。 | P2/P3可据此求解，不预设某个最优方案或代价。 |
| [role_input_partial.json](examples/role_input_partial.json) | 一台候选机器内存未知，另有算力、带宽、测试点数和运行成本缺项。 | 正式求解应返回needs_information并列缺项，不当作零成本或无限内存。 |
| [role_input_multi_role.json](examples/role_input_multi_role.json) | 三种所需执行职责只有两台候选机器，必须允许至少一台多职责。 | 所有职责覆盖且共享预算成立。 |
| [role_output_reference.json](examples/role_output_reference.json) | 手工展示一机compile＋eval、另一机eval＋special；有预算，无预测性能。 | example_only=true、status=draft，仅供看格式；不是算法产物。 |

P1历史验证只检查Schema、样例格式、身份与预算。P2通过`inspect`读取这些样例并构建／测试C++模型，仍未运行新求解器、control或VM。

进度与证据统一见根目录[规划模块改造进度](../规划模块改造进度.md)。

## 7. P2模型实现（2026-12-05）

`role_model.hpp/.cpp`保存机器、题目概况、未知值及多职责候选方案。`inspect`输出检查报告，不生成职责方案；`model_ready`只表示模型信息满足下一阶段的评估需要。

- **负载：**编译次数＝预期提交数；评测次数＝提交数×测试点数；特判题额外计入同数量checker操作。参考CPU工作量＝次数×相应cost，峰值RAM按角色取最大值。复杂度文本保留作依据，不解析为可执行表达式；时限和内存上限保留，与实际cost分开。
- **未知：**关键容量、预留、成本、负载或性能信息不足时列出字段，不自动用时限代替耗时。缓存容量未知时仅显式采用零缓存场景；初态未知时明确采用冷应用缓存；记录为0ms的cost按1参考核ms建模并列入assumptions，原始输入不变。候选方案要求正缓存而物理容量未知时仍需补信息。
- **整机共享：**CPU／RAM先扣系统与固定服务预留，再检查各角色预算之和；每实例RAM/slots必须容纳该角色的峰值估计。槽位数与CPU份额独立。只检查每种角色至少能在某机放下一槽，完整组合的可行性搜索留到P3。
- **网络：**`NetworkCalendar`按machine_id核算，访问data时同时占用执行机与data机的链路日历。当前采用保守的串行传输模型，有效带宽取两端较小值，固定服务流量应已扣入有效带宽；不提供真实网络限速。完整任务／缓存仿真与误差校准留到P3/P4。
- **规模统计：**`logical_io_bytes`仅为测试次数×每点输入输出字节数，不含源码、编译产物和checker，也未模拟缓存命中；不能当成预计S3下载量或真实网络流量。
- **格式：**最多16MiB JSON、4096台机器、100000份题目概况；计数字段不超过有符号64位整数范围，计算加乘检查溢出；浮点必须有限。拒绝重复键、非法UTF-8、NUL、尾随载荷、未知字段和错误类型。跨字段约束由C++检查，Schema用于结构校验。

`inspect`返回0／2／1，分别对应`model_ready`／`needs_information`／错误输入或已知约束不满足。检查报告标识为`role_model_inspection`，不沿用部署输出Schema；它始终`deployment_ready=false`。传入`--plan`时，检查原始输入哈希、固定位置、允许职责、实例身份、资源加和与覆盖；手工示例只标为`reference_only`，其预测指标仍未验证。

## 8. P3.1统一评估器（2026-12-05）

`evaluate --input <输入> --plan <候选方案> [--trace]`固定职责和配额，模拟一轮负载，主评价目标是最小预测完工时间。此入口不构造／优化方案，预测报告与部署输出分开。

### 补充对象体积

`problems[].artifacts`为可选对象；缺省或null表示尚无体积概况。存在时，以下字段全部保留，未知值写null：

| 字段 | 含义 |
| --- | --- |
| source_bytes | 每份源码的bytes，正整数；本轮每份合成提交均视为不同源码。 |
| binary_bytes | 每份编译产物的bytes，正整数；同一提交内各测试点复用，不默认跨提交命中。 |
| answer_bytes_per_case | 每测试点标准答案的bytes，非负整数；与程序输出大小分开。 |
| checker_bytes | checker的bytes，正整数；普通题为null，特判题未知时也可为null并列缺项。 |
| source | 测量或估计依据，非空字符串。 |

`input_bytes_per_case`继续表示程序输入，`output_bytes_per_case`在评估器中表示程序生成的输出；普通题本地比对，特判题还需上传该输出供checker下载。活跃负载缺少必要体积时返回`needs_information`，不虚构源代码、二进制或答案大小。旧样例和P2检查保持兼容。新[评估输入](examples/role_input_evaluation.json)和[手工候选](examples/role_candidate_evaluation.json)均为合成场景。

### 共用评价规则

- **负载与依赖：**按题目ID轮转生成预期数量的合成提交；batch同刻到达，uniform从0到window_ms等间隔到达（只有一份时为0）。一份编译成功并上传产物后才开放评测；需特判时，运行并上传输出后才开放checker。当前场景为成功编译、所有点均运行，不模拟CE、短路或失败重试。
- **CPU与内存：**单个计算任务最多占一核；同实例活跃计算任务按`cpu_score × min(1, CPU份额/活跃计算数)`分摊，任务进入／退出时重算。不同角色使用各自配额，不借用闲置份额。下载、计算和上传均占槽；RAM按每槽峰值保守预留，并先通过P2整机资源检查。
- **调度：**eval按提交入队顺序逐份处理，内部复用与现有`policies.assign(cache_aware)`相同的评分及平局规则：时限＋500ms的派发估计、缓存未命中400ms惩罚、当前节点负载；不以cost替换control估计。假设心跳即时可见，每个已运行槽按Agent现有1500ms计负载，单轮派发再加任务估计。compile／special使用共享消费者，仿真约定FCFS与空闲节点ID顺序，不据此修改真实队列。
- **网络与对象：**源码下载和产物上传；eval下载产物、输入、答案；特判额外上传程序输出，checker下载输入、程序输出、答案和checker。各次非空对象传输按两端较小有效带宽＋一次RTT计时，共享执行机与data的串行链路日历，上传也计入竞争。角色与data共机时计本地对象字节、不占NIC；磁盘、消息、数据库、心跳与启动延迟未纳入预测。
- **缓存：**每实例使用自己的预算，多个实例共机时预算总和受整机限制；同题同点输入／答案、同题checker可复用，bin仅同一提交复用。遵循现有LocalCache按写入时间淘汰的规则，读取不刷新顺序；并发未命中允许重复下载。不假定共享目录或跨提交内容相同，也不虚构bundle缓存。
- **边界：**默认最多展开20000个操作、5000000次派发候选比较；超限返回`model_limit`，不抽样、不保留部分预测。保守串行网络、单线程和理想心跳等假设随报告保存，后续需用真实实验校准。

### 报告与验收

输出`kind=role_plan_evaluation`，主指标`estimated_makespan_ms`；另报`estimated_download_bytes`、`estimated_upload_bytes`及`local_object_bytes`。这与P2的逻辑输入输出规模统计不同。报告保留原输入哈希、排序后的职责／配额快照及其`configuration_sha256`、估计依据；手工候选仍是`reference_only`。默认不输出合成任务位置，开启`--trace`才生成调试时间线；始终`deployment_ready=false`。

退出码0表示`evaluated`，2表示`needs_information`，1表示输入错误、已知资源不足或模型规模超限；未完成评价时`estimated_metrics=null`。手算场景、资源与依赖不变量、缓存行为、相同输入重复运行及与Python运行时策略的快照对照在本批验证；P3.2／P3.3继续等待安排。

## 9. P3.2职责贪心（2026-12-05）

`roles-greedy --input <v2输入> [--variant best] [--budget 32] [--report <比较记录>]`构造机器职责组合和配额，调用P3.1同一个评估器比较，输出第4节的v2职责方案。旧逐任务贪心入口保持原状。

| 构造准则 | 初始职责顺序和机器排序 |
| --- | --- |
| balanced | 优先放置可选机器少的职责，再考虑工作量；机器按CPU服务量与网络代价之和排序。 |
| compute_first | 优先CPU工作量较大的职责，机器按可用CPU×相对算力排序。 |
| network_first | 优先传输量较大的职责，机器按预估链路时间与RTT排序。 |

上述排序使用粗估代价，仅用于构造和安排待评价候选的顺序；最终预测统一来自P3.1。计算主目标为完工时间，平局依次按下载量、配置指纹和固定变体顺序处理。不同准则可得同一方案。

- **先覆盖职责：**每个必要角色先保留一个可容纳峰值RAM的槽位，按准则贪心尝试机器；资源冲突时有界回溯。control/data保持固定，只有allowed_roles中的compile/eval/special参与构造；输入显式允许时可与固定服务共机。每机每种角色至多一个执行实例，ID使用角色＋排序后的机器序号，适配长machine_id。
- **再分配配额：**初始CPU取`min(0.5, 本机可用CPU/必要角色数)`；每次给CPU积压估计最大的本机职责追加最多0.5核，需要新槽时同时预留一槽峰值RAM。实例至多1024槽且不超过本轮该角色操作数，单槽不分配超过一核的无效预算。余量不足时保留已可行预算，不把不足0.5核的机器误判为无解。
- **磁盘缓存：**compile当前直接读取对象，不分LocalCache预算；同机eval/special按估计工作集权重分享磁盘缓存。缓存容量未知时使用P2声明的零缓存场景。角色RAM和缓存仍独立核算，CPU／RAM／缓存总和均受整机预留后的上限约束。
- **有界改进：**在现有机器上贪心尝试增加／删除一个执行职责；删除时保持全局角色覆盖，修改的机器重新分配配额。按粗估分数安排候选，再逐一调用统一评估器，保留已评价的最佳改进。默认每变体32次评价、4096个初始放置尝试、4轮改进；不含随机退火。`iterations`是所有变体的总实际评价次数，参数和评价器上限写入assumptions。
- **信息和停止状态：**共用P3.1的信息检查，缺失关键资源、成本或对象大小时直接needs_information；提交量未知时保持负载未知，只有已知正提交量带来的角色可用于断言必需职责无法放置。操作规模或评价器比较上限触发model_limit；初始放置预算耗尽为search_limit；二者输出draft与空预测。只有初步必要条件已不满足，或完整最小一槽覆盖检查证实RAM／允许职责无解时，输出infeasible。已有可完整评价的方案达到贪心预算后仍可输出ready，并记录停止原因。
- **输出与复核：**方案为example_only=false、algorithm=greedy、seed=0；包含固定服务、角色／配额、原输入哈希、预测指标和假设，不包含逐任务assignments。ready供后续P4接入，当前未执行部署；比较文件记录已尝试变体及预测，可将方案重新交给inspect和evaluate核对。保留原输入快照，预测与真实实验分开记录。

本阶段完成P3.2。P3.3继续在后续安排中实现模拟退火与统一对照验收。

## 10. P3.3模拟退火与验收（2026-12-06）

`roles-anneal`使用P3.2的贪心方案作为起点，统一调用P3.1评价。目标继续为预测完工时间，最终最佳方案的平局按下载量、配置指纹处理。搜索只改变职责和配额，control继续在运行时派发真实任务。

### 邻域与资源

| 变化 | 规则 |
| --- | --- |
| 增加／删除职责 | 仅处理有已知正负载、且机器允许的角色；删除保留全局覆盖。增加时目标机先采用一槽峰值RAM和均分CPU，后续再调整。 |
| 跨机迁移 | 原子移除源实例并在允许的目标机建立实例；目标机按最小一槽配置重新分配，各机预算分别校验。固定control/data位置不变。 |
| CPU配额 | 每次最多调整min(0.5核, 本机可用CPU/8)，使用空闲额度或同机角色间转移。邻域下界为min(0.125核, 可用CPU/(16×本机执行角色数))；CPU不超过槽位数。 |
| 槽位与RAM | 增减一槽并同步增减该角色峰值RAM预留；至少一槽、最多1024槽及该角色操作数，减槽时相应收紧CPU预算。 |
| 磁盘缓存 | eval/special从空闲额度或同机另一缓存角色调整，步长max(1 byte, 本机缓存容量/8)；compile保持直接读取路径。 |

每机每角色仍至多一个实例。新增／迁移目标机重置为一槽时，保留原实例的缓存额度，新实例从零缓存预算开始。所有候选都重新经过P2的身份、职责覆盖、整机CPU／RAM／缓存检查；无变化或违规提案不进入仿真。每轮最多尝试16次生成，所有失败和评价次数均有计数。

### 接受、预算与复现

- 初始温度为max(1ms, 贪心预测完工时间×0.1)，几何降温至初温的0.001倍。较优或同完工时间方案直接接受；较差方案按exp((当前代价−候选代价)/温度)接受。探索中的当前方案可变差，最终输出始终包含贪心起点在内的最佳方案。
- 默认seed=7、退火200轮；CLI支持`--seed`、`--iterations 0..5000`、`--greedy-budget 1..512`、`--greedy-variant`。随机整数流使用mt19937_64与明确的索引／概率取样，同一构建、输入与参数可复现；输入、配置和搜索轨迹分别记录SHA-256。
- 输出iterations为实际提案轮数；比较记录分列requested_iterations、actual_iterations、greedy_evaluations和anneal_evaluations。贪心起点开销与追加搜索开销分别记录。零轮保持起点，零负载跳过搜索；没有可完整评价的起点时保留needs_information／infeasible／draft状态，不虚构退火结果。
- 模型规模、派发比较上限与数值不可评估的候选计入拒绝记录，已验证的最佳方案继续保留。没有完整预测的候选不会被接受。

### 文件与验收范围

标准输出仍为v2职责方案，algorithm=anneal、variant=role_sa，Schema不增加逐任务位置字段。`--report`写贪心起点与退火结果的比较；`--trace`配合report记录每轮变化、温度、接受概率采样和best变化，不影响搜索。方案可重新交给inspect和evaluate独立核对。

本批验收包含六类邻域、Metropolis接受与降温、固定seed复现、零轮／零负载、缺失／无解／模型上限、Schema和独立复算。三个合成场景×三个seed的九次对照保存原始输入、方案、参数与CSV，五次预测改善、四次持平；结果见[验收证据](../artifacts/verification/20261206T013805Z_planning_anneal/manifest.json)。CLI耗时单独计量，包含启动、贪心初始化、退火及序列化；真实执行与性能／故障验证仍在P4/P5推进。

## 11. P4.1方案到配置预览（2026-12-06）

准备机入口为`python deploy/offline/render_role_config.py`，接收原始input、ready plan、物理machine inventory、已构建planner和全新output目录。转换器不依赖运行中的数据服务；P4.2、P4.3继续完成启动、限额和在线派发。

- **方案核验：**严格读取UTF-8 JSON，拒绝重复键、NUL、非有限数值和错误类型；校验v2 Schema及非示例ready状态。原始输入字节哈希必须一致，再由同一C++规划器做资源检查和完整复算，预测完工时间／下载量应可重现。读取期间源文件或规划器变化时拒绝输出。
- **机器映射：**inventory为`kind=role_machine_inventory, version=2`，Schema与样例见`deploy/inventory/`。machine_id集合须与输入完全一致，目标host不能重复（IP／DNS大小写等规范化后核对）；每机声明CPU、RAM、磁盘缓存和capacity_source。容量至少覆盖原模型包络，预留＋执行预算再次核算。P4.1按声明验证，实际探测在后续完成。
- **固定与多实例：**control/data仅保留原固定位置记录。compile/eval/special每实例保留规划给出的node_id、slots及cache_bytes；Socket、工作、缓存和槽位环境文件各自独立。零缓存保留为0，不改回默认4GiB。本批验收用当前NodeConfig读取复核生成配置。
- **配额接口：**CPU／RAM／缓存预算记录于逐实例resources文件，scope=agent_worker_children，目标为Agent、Worker及其子进程的整体预算，enforcement_status=not_applied。P4.2将落实实际约束、服务开销及零／小缓存的临时取用路径。

| 预览包内容 | 用途 |
| --- | --- |
| manifest.json | source哈希、规划器指纹、文件哈希、机器／实例数和后续步骤；status=preview、activation_ready=false。 |
| sources/*.json | 原始输入、方案和机器映射的字节快照。 |
| validation/*.json | C++ inspect与evaluate的结果。 |
| machines/<machine_id>/machine.json | host、固定职责、声明容量、预留和执行预算汇总。 |
| machines/<machine_id>/nodes/<node_id>.json | 兼容现有Agent的NodeConfig。 |
| machines/<machine_id>/instances/<node_id>.env | 独立ALGOOS_WORKERS槽位值；目标为/etc/algoos/instances/。 |
| machines/<machine_id>/resources/<node_id>.json | CPU／RAM／slots／cache预算与服务组意图，供P4.2消费。 |

全部校验通过后才创建输出目录，已有目录或符号链接不会覆盖。manifest最后写入，缺少完成manifest的半成包不得用于后续安装。P4.1不生成服务启动动作；旧安装器、NoCloud seed和control逻辑保持原状。转换器不读取公共环境凭据，运行时仍引用现有`/etc/algoos/algoos.env`。

## 12. P4.2运行包、共享限额与文件生命周期（2026-12-06）

准备机`python -m deploy.offline.prepare_role_runtime`复核整个P4.1预览包，再按machine_id生成单机运行包。显式policy示例及Schema位于deploy/inventory/role_runtime_policy.*；旧NoCloud模板与配置兼容保留。运行包的例子标记来自inventory或policy，示例包只供审查和暂存。

- **服务开销：**policy逐机声明outside_instances_memory_bytes、instance_overhead_memory_bytes、staging_max_bytes_per_job与disk_reserve_bytes及依据。所有实例服务开销＋外部余量须落在原input reserve内；组RAM＝角色预算＋服务开销，剩余reserve留给OS和固定服务。Agent的CPU开销共享角色quota，不额外增加核数。示例64MiB服务开销是合成策略，实际值需测量。
- **systemd：**每实例使用唯一的十六进制slice名，CPUQuota、MemoryMax和MemorySwapMax绑定在共同父slice上；Agent、Worker及其子进程共同受限。配置按实例ID命名，避免hostname推导和全局node-slots.env覆盖。Agent先ping等就绪，线程／槽位取同一配置。
- **委派边界：**eval／special Worker先移至自己服务下的supervisor叶，再启用cpu/memory/pids，任务组位于同服务jobs下；不把任务移动到全局无限额组。special新增--cgroup-root；三个Worker提供只读--runtime-api-version，拒绝陈旧二进制。CPU按微秒向下取整，低于可表示的0.001核拒绝；组RAM需按页对齐。
- **文件取用：**LocalCache.job建立按任务计量的工作副本；cache=0或对象大于持久配额时仍可取用，持久缓存可独立淘汰。快照与原缓存不共享可写inode，原生调用使用期间持有快照及暂存槽。线程中的晚到下载不能重建已关闭任务目录；Agent受控取消会排空正在使用文件的处理流程。清理覆盖正常、异常和受控取消，强杀残留在P5恢复验收中核对，不在启动时盲删。
- **应用入口：**install_role_runtime.py默认只检查，--stage-root只展开到独立文件树；--apply需目标VM root、非示例包和实时容量检查，并拒绝不同的既有文件及其他活跃实例。--activate额外启动／读回内核配额／ping／启用服务；失败只停止本次新启动的单元。新入口也可由install_node.sh --runtime-package调用。P4.3确认control模式后再迁移和激活业务节点。

实现依据：[systemd资源控制](https://www.freedesktop.org/software/systemd/man/257/systemd.resource-control.html)、[Linux cgroup v2](https://docs.kernel.org/admin-guide/cgroup-v2.html)。本批使用独立用户slice实测共享CPU／RAM、Worker委派子树和子进程OOM，并验证零／小缓存可用；未运行业务提交或修改control。证据见[本批记录](../artifacts/verification/20261206T074357Z_role_runtime/manifest.json)。P4.3与P5/P6继续保留待开始。

## 13. P4.3实例准入与在线派发（2026-12-06）

- **模式边界：**ALGOOS_PLANNING_MODE为dynamic（默认）、roles或legacy。前两者固定cache_aware且禁止ALGOOS_PLACEMENT_PLAN；roles必须给出ALGOOS_ROLE_MANIFEST。旧位置表和其他在线策略仅在显式legacy启用，职责名册不得混用。
- **名册：**prepare_role_control.py从P4.1预览与全部P4.3运行包生成kind=control_role_roster、version=1。复核ready方案、源哈希及完整实例覆盖，保存input／plan／configuration指纹。名册只有实例与容量，没有逐提交／测试点assignments；control_node_id须与实际control配置一致。
- **准入：**每实例记录node_id、role、machine_id、slots_total、runtime_api、profile_sha256、cpu_quota_us、cpu_period_us、memory_max_bytes；runtime_api和registration_api当前均为1。NodeConfig成对携带machine_id／resource_profile。Agent启动核对配置、服务／slice归属及内核限额，心跳携带实测资源身份；control逐字段匹配名册与槽位。已注册实例不符时标为DEAD并保存admission_error；有效心跳可恢复准入，调度时再次匹配名册。
- **结果来源：**结果携带runtime_identity。普通结果为eval身份，编译结果为compile身份；特判转发另保留special_runtime_identity，fallback核对special来源。control校验后进入既有持久化与去重路径。身份记录是部署一致性检查，消息访问控制仍由既有基础服务配置承担。
- **运行时：**eval沿用cache_aware，选择实际存活、匹配容量的实例；派发记录role_roster_sha256及effective_strategy。compile／special仍共享消费者。本轮不加入其他在线研究策略，不消费旧首选位置字段。
- **验证范围：**真实本机隔离数据服务、4个Agent／C++ Worker、共享及逐任务cgroup；普通AC、CE、特判AC／WA与容量撤销／恢复通过。可信样例关闭namespace／seccomp；观察到的tmpfs挂载问题已修正为跟随namespace开关。真实六机迁移、恢复矩阵和性能校准仍待做。命令见[planning说明](README.md)，原始记录见[验收manifest](../artifacts/verification/20261206T090356Z_role_flow/manifest.json)。
