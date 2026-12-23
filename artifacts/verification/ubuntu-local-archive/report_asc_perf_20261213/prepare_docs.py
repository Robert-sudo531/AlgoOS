"""Stage additive documentation updates; copying into the report repo is separate."""
import hashlib
import json
from pathlib import Path

repo = Path('/media/robert/WindowsD/active/2026-27_autumn_courses/innovation_training_report')
stage = Path(__file__).parent
report = 'docs/archive/coursework/tasks/system/report/'
root = '../../../../../../'
changes = {}

def load(relative):
    text = (repo / relative).read_text()
    changes[relative] = {'before_sha256': hashlib.sha256(text.encode()).hexdigest()}
    return text

def save(relative, text):
    target = stage / 'files' / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text)
    changes[relative]['after_sha256'] = hashlib.sha256(text.encode()).hexdigest()

guide_name = report + 'system_report_writing_guide.md'
guide = load(guide_name)
guide = guide.replace('# AlgoOS 系统实现报告选题与写作准备\n', '''# AlgoOS 系统实现报告选题与写作准备

> 2026-12-13更新：当前方案看第10节及个人提纲。仓库基线为 `Maybe-Final / 2413d3c`；12月12日云端试点基线为 `6170d7a` 加现场修补，证据中保留各次版本。报告增加“项目对未来ASC备赛的启示”，技术主线仍为系统设计与实现。以下12月5–8日内容保留为当时记录。
''', 1)
guide += '''

## 10. 云端试点与ASC备赛视角的写作调整（2026-12-13）

### 报告沿哪条主线写

标题沿用第1节。正文按“需求与架构 → 关键实现 → 云端验证及性能问题 → 对未来ASC备赛的启示”展开。个人提纲第4节仍是主体；第5节补真实数据；第6节用约600–900字讨论能力迁移，个人实训体会可再简写一段。

ASC部分采用“项目中的具体问题与证据 → 我对CS149知识点的理解 → 今后备赛会怎样操作”的顺序。本人参与、团队排障和AI辅助按实际来源交代；学习联系由本人结合正在完成的作业解释。

### 当前验证材料怎样更新

以[16核试点复盘](../../../../../../docs/operations/server_pilot_16vcpu_retrospective.md)为入口，原始数据沿其中链接查阅。

| 已有材料 | 正文可以写什么 | 仍待补什么 |
| --- | --- | --- |
| 16 vCPU / 32 GiB云宿主上的隔离KVM试点 | 全部业务和回放位于来宾；两系统每组业务预算13 vCPU / 24 GiB。提交、编译、普通／特判、持久性与断点续跑已有实机记录。 | 80 vCPU的5,000／10,000份正式窗口和配对重复统计。当前仓库只有窗口核验及方案。 |
| 混合规格4+2+1+1 vCPU的planning落地 | 固定、贪心、退火均完成普通／特判；校准集11 AC；重复应用unchanged、失败候选rolled_back，随后继续判题。 | 同负载下预测误差、规划成本及吞吐收益的正式比较。 |
| 现场沙箱并发修补 | 旧轮低CPU却墙钟超时，捕获futex等待；修补后Debian来宾开启PID命名空间、seccomp及cgroup，双线程128/128次ASan/UBSan检查通过，干净A1 W100重跑完成。 | 将该故障分析与当前通过轮分开，继续补完整隔离／故障矩阵。 |
| 网络／CPU受控干预 | 100 Mbit/s档实测97.5／96.7 Mbit/s；每向加5 ms后RTT增加9.95 ms；两机50% CPU配额下基准约为原值49.9%／49.8%。 | 干预条件下同负载的吞吐与尾延迟差值及重复轮次。 |

第8、9节的“真实SSH多机待测”等条目保留历史日期，当前已有上述云端试点证据。完整性能与故障矩阵仍按待补项写。

### 性能结果怎样呈现

W100六组均为100个接受、100个终态、99 AC和1 CE，完成7,509点；有序来源清单、接受源码哈希和方言已重新核对。负载含99份A题、1份B题。下表是一次试点观测，整批耗时从首次发送到观察到末条终态。

| 组合 | 普通评测并发配置 | 全批秒数 | 实跑点/秒 |
| --- | --- | ---: | ---: |
| AlgoOS A1，单执行VM三池 | compile/eval/special为1/2/1槽 | 2,103.543 | 3.570 |
| AlgoOS A2，两台执行VM | eval合计2槽 | 2,007.335 | 3.741 |
| DOMjudge D1，单daemon | 1个daemon | 1,580.354 | 4.751 |
| DOMjudge D1，同机四daemon | 4个daemon | 371.906 | 20.191 |
| DOMjudge D2，两机各两daemon | 4个daemon | 380.831 | 19.717 |
| DOMjudge D4，四机各一daemon | 4个daemon | 405.714 | 18.508 |

本轮A1/D1四daemon、A2/D2的耗时比分别为5.66、5.27。总预算相同，活跃评测并发和角色使用方式有差别，需同时列出。正式分析接着解释派发等待、数据库／消息路径、资源准备与执行各占多少；当前归档缺少逐点完整阶段时间，先列待验证原因。数据复核与代码诊断见[12月13日只读排查](../../../../../../docs/operations/server_pilot_16vcpu_retrospective.md#12月13日w100性能只读排查)。

### 选哪些具体环节联系CS149与未来ASC

| 项目事实／方法 | 可解释的CS149知识点 | 对我未来ASC备赛的具体启示 |
| --- | --- | --- |
| A1单点沙箱wall中位数13 ms、p95为32 ms，全批2,103.543 s；control每轮派发后等待300 ms。 | ASST2的任务执行库：任务越短，创建、唤醒、派发与同步开销越需关注。分布式消息链路提供了另一种任务管理开销案例。 | 先划分提交／准备／执行／回收计时，再决定是否改批大小、通知方式或复用资源；为不同任务粒度分别测量吞吐。 |
| 同一D1配置单／四daemon的点吞吐约4.751／20.191；AlgoOS本轮仅2个eval槽。 | ASST1的并行加速、负载划分和热点定位：机器核数、允许并发和真正运行的任务数要分别观察。 | 固定工作量与资源预算，记录实际并发、利用率和整批时间，再做扩展性曲线。速度比目前来自单次观测。 |
| A1对象命中7,275/7,509，约96.9%，吞吐仍为3.570点/秒；缓存命中后仍校验哈希并制作任务快照。 | 数据局部性与数据移动成本。这里统计二进制／输入／答案对象缓存，CPU缓存需另用硬件指标观察。 | 将下载、校验、复制和计算分别测量；未来分析CPU/GPU程序时同时看准备、搬运和计算。 |
| T5用带宽、RTT和CPU配额干预，并测量实际变化、撤销后复核。 | ASST1的测量—假设—修改—复测方法；用受控干预区分计算、通信及等待的影响。 | 为候选瓶颈设计单变量实验，记录实配资源与原始数据，优化后同时复核正确性。 |

参考[CS149 ASST1](https://github.com/stanford-cs149/asst1)的Mandelbrot并行与性能热点分析、[ASST2](https://github.com/stanford-cs149/asst2)的线程池／任务图。ASST3–4按本人使用的课程版本和实际作业经历补充。当前优先用能讲清的2–3个案例，保留项目数据与后续备赛行动。

### 可参考的讨论段落

> 这个项目让我在准备ASC时更重视任务执行之外的成本。12月12日试点中，A1的7,509个点均为AC，单点沙箱wall中位数只有13毫秒，整批回放却用了2,103.543秒。随后阅读代码时，我注意到控制端每轮派发后固定等待300毫秒，数据库和消息收发也参与了每个测试点的流转。这给CS149 ASST2中“短任务容易受管理开销影响”的问题提供了一个实际案例。今后备赛分析并行程序，我会同时记录准备、派发、执行和回收时间，先定位长路径，再选择优化对象。
>
> 对照实验还提醒我区分核数和有效并发。同一D1配置下，单daemon和四daemon的点吞吐分别约4.75和20.19；AlgoOS本轮则只设置了两个eval槽。比较结果时，需要把实际并发和任务划分一同交代。结合ASST1的性能分析练习，我计划在后续备赛中固定工作量，改变并发规模，记录吞吐、尾延迟和资源利用率，再讨论扩展性及其限制。

### 接下来怎样动笔

先补第5节的环境表、W100表和一个故障案例，再写第6节的2–3个知识迁移案例；最后更新摘要与个人体会。规划功能验收、合成预测、真实吞吐分别引用各自证据。80核正式数据到达后补同一张表及误差分析，原始记录继续集中存于artifacts/verification。
'''
save(guide_name, guide)

outline_name = report + '报告提纲lhy.md'
outline = load(outline_name)
first_end = outline.index('\n')
outline = outline[:first_end+1] + '''
> 2026-12-13更新：当前仓库基线 `Maybe-Final / 2413d3c`。写作依据看[指南第10节](system_report_writing_guide.md#10-云端试点与asc备赛视角的写作调整2026-12-13)；第5节补云端数据，第6节补项目对未来ASC备赛的启示。下方旧基线与待测记录按原日期保留。
''' + outline[first_end+1:]
outline = outline.replace('- **体会与建议**：从Linux、进程与权限、异步任务、日志和团队协作中选具体收获。此部分待作者据实际经历写入。', '''- **体会与建议**：从Linux、进程与权限、异步任务、日志和团队协作中选具体收获。此部分待作者据实际经历写入。
- **12月13日补充**：用本人能解释的数据说明项目怎样帮助CS149学习、怎样服务未来ASC备赛；具体论证放第6节，个人体会简述收获。团队运行／AI排查与本人操作分别交代。''', 1)
outline = outline.replace('摘要依次写资源受限问题、系统实现方法、已完成的离线／本机验证和后续实机实验。关键词可选：分布式评测、职责规划、在线调度、资源配额、故障恢复。', '''摘要依次写资源受限问题、系统实现方法、已完成的离线／本机验证和后续实机实验。关键词可选：分布式评测、职责规划、在线调度、资源配额、故障恢复。

**当前补充**：验证范围已扩展到12月12日云端KVM试点，摘要据第5节回填实际结果，交代性能差距和待优化路径；结尾可简提对并行性能分析与ASC备赛的启示。''', 1)
outline = outline.replace('### 6. 讨论与后续实验（保留表位）', '''- **12月12日云端试点（当前材料）**：新增16 vCPU/32 GiB宿主、KVM资源配置、业务13 vCPU/24 GiB及独立回放环境。planning远程落地、重复应用／回退、普通／特判、持久性和断点恢复按[试点复盘](../../../../../../docs/operations/server_pilot_16vcpu_retrospective.md)引用。
- **W100真实对照**：用指南第10节的六组数据表；各100个终态、99 AC/1 CE、7,509点。A1/D1四daemon耗时比5.66，A2/D2为5.27；同时注明AlgoOS两eval槽与DOMjudge四daemon。讨论性能原因时区分代码事实、合成检查和云端阶段实测。
- **并发故障案例**：旧轮低CPU、wall超时与futex等待 → 启动路径修补 → Debian全隔离128/128并发检查 → 干净W100复跑。旧失败轮和通过轮分列，单点计时与端到端指标分别说明。

### 6. 讨论与后续实验（保留表位）

**6.1 本项目对未来ASC备赛的启示（当前新增，约600–900字）**

按“项目证据 → CS149中的理解 → 今后备赛的操作”选2–3例展开，具体数字和段落参考指南第10节：

1. **任务粒度与执行框架**：13 ms单点、300 ms派发轮询和2,103.543 s整批耗时，联系ASST2任务库的管理成本；后续先测各阶段，再比较批处理、唤醒和复用方案。计时范围不同，不用相减推算精确开销占比。
2. **有效并发与扩展性**：D1单／四daemon吞吐约4.75／20.19点/秒，结合AlgoOS两eval槽，联系ASST1的负载划分与性能分析；后续做固定工作量的并发曲线，记录利用率与尾延迟。
3. **数据局部性与可验证的瓶颈**：A1对象缓存命中约96.9%仍慢，结合T5带宽／RTT／CPU干预，讨论为何要分开测搬运、计算与等待；后续用单变量实验验证候选原因。

ASST编号按本人使用的版本引用；GPU、SIMD、MPI等内容如有本人后续实践，再接具体数据。个人经历使用本人能说明的操作和判断。

**6.2 后续实验当前状态（2026-12-13）**

| 项目 | 当前已有证据 | 后续补入 |
| --- | --- | --- |
| 新职责远程部署及恢复 | 云端隔离KVM、4+2+1+1核混合规格；重复应用、失败回退及后续判题通过。 | 按正式环境记录实际拓扑；继续完成大窗及重复组。 |
| 性能定位与算法评估 | W100与短窗、合成预测已有；只读排查确认派发轮询、多余SQL及逐消息连接机制。 | 完整阶段计时、单变量消融、预测校准及固定预算的贪心／退火实测。 |
| 隔离与故障矩阵 | Debian并发启动验证启用namespace/seccomp/cgroup，持久性与断点续跑已有。 | 完整OOM、服务故障及隔离矩阵逐项补证据。 |
| 80 vCPU正式对照 | 5,000／10,000份窗口已离线核验，正式方案已归档。 | 实跑数据、配对重复、离散程度及误差分析。 |

**下表为12月8日待测记录，原文保留；当前完成范围以上表为准。**''', 1)
outline = outline.replace('概括系统实现、规划与控制面接入和当前验证结果；个人收获与团队成果分别陈述；后续工作承接第6节。', '''概括系统实现、规划与控制面接入和当前验证结果；个人收获与团队成果分别陈述；后续工作承接第6节。

**当前补充**：总结云端试点的实际能力与性能问题，并以一两句话说明“分阶段测量、有效并发、受控实验”会怎样用于后续ASC准备。''', 1)
outline = outline.replace('## 图表准备\n', '''## 图表准备

**12月13日补充**：增加表4“W100六组实测对照”；图5可画“准备—派发—执行—回收”计时边界及待测位置。资源并发配置写进表头；完整阶段占比取得后再画堆叠耗时图。ASC启示用第6.1节的事实／理解／后续行动对应表即可。
''', 1)
save(outline_name, outline)

retro_name = 'docs/operations/server_pilot_16vcpu_retrospective.md'
retro = load(retro_name)
retro += '''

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

脚本读归档、导入当前scheduler，数据库全部为内存替身；输出路径由调用者指定。它验证资料一致性和代码路径，不进行云端性能实验。
'''
save(retro_name, retro)
(stage / 'changes.json').write_text(json.dumps(changes, ensure_ascii=False, indent=2) + '\n')
print('\n'.join(changes))
