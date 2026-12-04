# Codeforces 单场比赛数据获取方案

**仅凭 2026 年 9 月的 CFDataDump 和 Codeforces 公开 API，做不到拿全一场比赛原评测机使用的所有测试点。** 数据包保存选手的提交记录。公开 API 提供提交时间、题号、判定、通过点数等信息，没有下载完整系统测试的接口。如果完整测试是选场条件，先确认出题方或主办方能提供对应版本的完整题包，再安排抓取和回放。以下用 2260 演示流程，该场完整官方测试及全量选手源码的可获得性均未确认。[数据包采集程序](https://github.com/greatericontop/CFDataDump/blob/main/submission_history.py) · [官方 API 方法](https://codeforces.com/apiHelp/methods) · [官方对象定义](https://codeforces.com/apiHelp/objects)

## 2025 年以前的比赛能从 Open R1 拿到什么

`open-r1/codeforces` 默认配置的训练集有 9,556 条题目记录，测试集有 468 条，合计 10,024 条。测试集包含 2024 年末和 2025 年初的题。数据卡按题标记系统测试的完整性，没有承诺逐场收齐 2025 年前所有题目和测试点。[固定版本数据卡](https://huggingface.co/datasets/open-r1/codeforces/blob/fbe3f6e903ee854eec2e69e9d96d0306cde59baf/README.md)

- `examples` 保存题面样例。`official_tests` 保存发布者从 CF 取得的、内容未被截断的官方测试。只有 `official_tests_complete == true` 才表示发布者认为该题的官方测试收齐。`testset_size` 是从通过提交的过点数推得的总数。约 110 GB 的 `generated_tests` 是另行生成的用例，不能据此补算原赛测试的覆盖率。多解题的 `generated_checker` 也是重建的判题器。[测试字段和生成方法](https://huggingface.co/datasets/open-r1/codeforces#data-fields)
- 如果要从这里选一场老比赛，用 CF 官方题单列出该场全部题号，再到默认配置的 train、test 两个分割中按题号匹配，包括 Div. 1 和 Div. 2 共享题的 `aliases`。逐题核对完整标记为真且 `len(official_tests) == testset_size > 0`。所有题都满足时，才列为“Open R1 标记全题测试完整”的候选。若实验还要求复原某次重测使用的版本或官方特判，另查当时的题包。[题号别名、测试规模和完整性定义](https://huggingface.co/datasets/open-r1/codeforces#data-fields)
- 原始选手代码另存于 `open-r1/codeforces-submissions`。其默认集汇集多个来源的 12,591,518 条提交，涉及 9,906 道题。要判断某场参赛提交的源码是否收齐，需用该场官方提交 ID 集合逐项对账。[提交集数据卡](https://huggingface.co/datasets/open-r1/codeforces-submissions)

### 有完整官方测试点的旧场次

扫描固定版本默认配置的 12 个分片，共 10,024 条题目记录。对下表的比赛逐题核对了官方题单、`official_tests_complete` 和 Parquet 中实际读出的测试对数。表中点数均等于各题的 `testset_size` 之和。[数据字段定义](https://huggingface.co/datasets/open-r1/codeforces#data-fields) · [官方题目索引接口](https://codeforces.com/apiHelp/methods#problemset.problems)

| 开赛日（北京时间） | 比赛 | 题数 | 官方测试点 |
|---|---|---:|---:|
| 2018-06-23 | [Round 491 (Div. 2)，991](https://codeforces.com/blog/entry/60139) | 6 | 561 |
| 2014-10-16 | [Round 273 (Div. 2)，478](https://codeforces.com/blog/entry/14282) | 5 | 169 |
| 2012-01-12 | [Round 102 (Div. 2)，143](https://codeforces.com/contest/143) | 5 | 436 |
| 2011-07-22 | [Beta Round 78 (Div. 1 Only)，98](https://codeforces.com/contest/98) | 5 | 600 |
| 2011-06-30 | [Beta Round 76 (Div. 2 Only)，94](https://codeforces.com/contest/94) | 5 | 662 |

Round 491 的 A–F 题分别有 76、61、69、72、61、222 个测试点。抽取官方接口返回的最近 800 条公开提交，六题都找到了通过记录，其过点数与 Parquet 逐题相符。该场最大单点输入为 206 字节，可用于评测派单、并发和队列，研究大输入传输时需考虑这个规模。991 和 478 都可从同一个 Parquet 分片提取。旧场次筛选只核对了测试点和题单，正式参赛源码的覆盖率需按另一个库的提交 ID 核对。[Round 491 官方提交接口](https://codeforces.com/api/contest.status?contestId=991&from=1&count=800) · [991 和 478 的 Parquet 分片](https://huggingface.co/datasets/open-r1/codeforces/resolve/fbe3f6e903ee854eec2e69e9d96d0306cde59baf/data/train-00005-of-00011.parquet?download=true)

### 2025 年场次实测覆盖

读取固定版本 `fbe3f6e903ee854eec2e69e9d96d0306cde59baf` 默认配置的 12 个 Parquet 分片，核对 10,024 条题目记录。2025 年的 81 条原始题目记录都在 `test` 分割，开赛日期从 1 月 4 日到 2 月 11 日。纳入共享题别名后，对应 11 个比赛 ID、85 个比赛题位。比赛名称和日期取自 Codeforces 官方比赛索引，题数按官方题目索引核对，Round 1004 Div. 2 的共享题直接用比赛页面核对。[数据分片](https://huggingface.co/datasets/open-r1/codeforces/tree/main/data) · [Codeforces 官方 API](https://codeforces.com/apiHelp/methods) · [Round 1004 Div. 2 题单](https://codeforces.com/contest/2067)

| 开赛日（北京时间） | 比赛 | ID | 已收录题数 / 官方题数 | 官方测试标记完整的题数 | 已收录官方测试点 / 数据集估计总点数 |
|---|---|---:|---:|---:|---:|
| 2025-01-04 | [Hello 2025](https://codeforces.com/contest/2057) | 2057 | 9/9 | 0 | 13/221 |
| 2025-01-12 | [Codeforces Round 996 (Div. 2)](https://codeforces.com/contest/2055) | 2055 | 6/6 | 0 | 7/274 |
| 2025-01-17 | [Codeforces Round 997 (Div. 2)](https://codeforces.com/contest/2056) | 2056 | 7/7 | 1 | 49/144 |
| 2025-01-19 | [Codeforces Round 998 (Div. 3)](https://codeforces.com/contest/2060) | 2060 | 7/7 | 0 | 13/119 |
| 2025-01-20 | [IAEPC Preliminary Contest (Round 999, Div. 1 + Div. 2)](https://codeforces.com/contest/2061) | 2061 | 11/11 | 0 | 39/455 |
| 2025-01-22 | [Codeforces Round 1000 (Div. 2)](https://codeforces.com/contest/2063) | 2063 | 7/7 | 0 | 9/173 |
| 2025-01-26 | [Ethflow Round 1 (Round 1001, Div. 1 + Div. 2)](https://codeforces.com/contest/2062) | 2062 | 9/9 | 0 | 56/266 |
| 2025-02-02 | [Codeforces Round 1002 (Div. 2)](https://codeforces.com/contest/2059) | 2059 | 6/6 | 0 | 13/148 |
| 2025-02-09 | [Codeforces Round 1003 (Div. 4)](https://codeforces.com/contest/2065) | 2065 | 9/9 | 0 | 15/93 |
| 2025-02-11 | [Codeforces Round 1004 (Div. 1)](https://codeforces.com/contest/2066) | 2066 | 7/7 | 0 | 10/418 |
| 2025-02-11 | [Codeforces Round 1004 (Div. 2)](https://codeforces.com/contest/2067) | 2067 | 7/7 | 0 | 10/200 |

11 场的题目都收齐了。按数据集的完整性标记，仅 2056 C（Palindromic Subsequences）收齐，实际读取到 12 个官方测试点，与该题 `testset_size` 一致。按 81 条原始记录计，库中有 228 个官方测试点，对应估计的 2,340 点。Round 1004 的两个组别各自计入共享题，因此汇总时按原始记录去重。点数只统计 `official_tests`，本次未对账选手源码。[测试点字段定义](https://huggingface.co/datasets/open-r1/codeforces#data-fields) · [2056 C 官方题面](https://codeforces.com/contest/2056/problem/C)

## 选场时间与候选

作者于 **2026 年 9 月 25–30 日**采集数据，主要面向此前约半年的活跃参赛者，每人只取最近 100 次提交。提交压缩包约 658 MB，解压约 4.8 GB。“半年”描述的是用户选择范围，每一场的覆盖率都要单独计算。优先从采集开始前已结束、日期较近的比赛中选。下表列出 **9 月 5–13 日**的五个候选场次，按开赛日排列。[数据包说明及下载入口](https://github.com/greatericontop/CFDataDump) · [发布者原帖](https://codeforces.com/blog/entry/157564)

| 开赛日（2026 年） | 可选比赛 | 选场时注意 |
|---|---|---|
| 9 月 5 日 | Codeforces Round 1119 (Div. 3) | 可用来研究 Div. 3 场景。[比赛目录](https://codeforces.com/contests) |
| 9 月 8 日 | Educational Codeforces Round 194 (Div. 2)，ID 2260 | A–G 共七题，公告说明赛后有 12 小时开放 hack。[题目清单](https://codeforces.com/contest/2260) · [比赛公告](https://codeforces.com/blog/entry/156495) |
| 9 月 12 日 | Codeforces Round 1120 (Div. 1) | 与同日 Div. 2 分开选取和统计。[比赛目录](https://codeforces.com/contests) |
| 9 月 12 日 | Codeforces Round 1120 (Div. 2) | 确定 division 后按其 contestId 筛选。[比赛目录](https://codeforces.com/contests) |
| 9 月 13 日 | Codeforces Round 1121 (Div. 2)，ID 2264 | 同一窗口内另一场独立 Div. 2。[比赛页面](https://codeforces.com/contests/2264) |

## 示例：Educational Codeforces Round 194（2260）

| 所需资料 | 获取方式 | 验收依据 |
|---|---|---|
| 七道题的题面与全部公开样例 | 从比赛目录逐题保存题面、时限、内存限制和每组 Sample Input/Output。按原样保留换行和空行 | A–G 每题的样例组数与题面逐项一致。[比赛题目](https://codeforces.com/contest/2260) |
| 原评测机实际使用的全部测试 | 优先找发布者提供的该场最终系统测试归档，或取得出题方授权的 Polygon 导出包及赛后增补清单。核实版本覆盖实际纳入系统测试的 hack 和重测变更。如果要回放赛时的评测负载，还要取得当时的测试集、执行顺序和停止规则 | 按出题方清单核对每题的测试组、点数、输入和对应答案或官方判题器，记录版本及文件哈希。若只给生成器，需能按原版本、参数和种子重建，并与官方清单核实。缺少可核实的全量来源，该场标注“完整系统测试未取得” |
| 正式参赛者的逐笔提交记录 | 读取 CFDataDump 的提交压缩包，离线过滤。需要证明全量时，用同一场的官方比赛提交列表对账 | 保留 AC、WA、TLE、CE 等所有判定和同一人的重交。按 submission ID 给出预制包命中数、缺失数、补齐后总数。[提交列表接口](https://codeforces.com/apiHelp/methods#contest.status) |
| 每次提交的原始源码 | 寻找按 submission ID 关联的已授权源码归档，或由有权限的比赛管理者导出。官方接口的 `includeSources` 需管理权限及 `asManager` | 每条代码与原提交 ID 对应，保留原始字节和语言。分别报告“有元数据”和“有源码”的分母及比例。未取得的源码记录为缺失。[官方接口权限](https://codeforces.com/apiHelp/methods#contest.status) |

比赛页上可见的测试片段、判题日志中的失败点、`passedTestCount` 和通过代码都无法证明隐藏测试已收齐。自行给文件计算 SHA-256 可以验证后续拷贝是否一致；要验证**原评测数据的完整性**，还需出题方确认这些文件对应哪一版完整测试。如果只有最终版题包，可以研究最终版重判负载；恢复某次提交在比赛当天实际经过哪些点，还取决于当时的版本和判题过程。[官方提交数据字段](https://codeforces.com/apiHelp/objects#Submission)

### 怎样离线提取并补齐 2260 的提交记录

1. 从作者 README 的下载入口取 submissions 压缩包，记录下载来源、采集日期、文件大小和 SHA-256。流式遍历各用户 JSON 的 `result`，选 `contestId == 2260`。排除无效响应并记录数量。[数据包入口](https://github.com/greatericontop/CFDataDump) · [包内 JSON 的写入方式](https://github.com/greatericontop/CFDataDump/blob/main/submission_history.py)
2. 以官方开赛时间及赛长为准，取 `author.participantType == CONTESTANT` 且 `start <= creationTimeSeconds < end` 的记录。本例官方赛程为北京时间 **9 月 8 日 22:35 至 9 月 9 日 00:35**。赛后开放 hack 属于另一阶段。按 submission ID 去重，按提交时刻、ID 排序，保留秒级精度，同秒提交共用同一回放时刻。[官方赛程](https://codeforces.com/contests/2260?mobile=false) · [比赛公告](https://codeforces.com/blog/entry/156495)
3. 若要整场全量，串行分页读取 `contest.status?contestId=2260&from=1&count=1000`，保存每页原始响应。接口按 ID 降序返回，覆盖至赛前记录或结果耗尽；分页期间有新练习提交时，按 ID 去重并复核相邻页边界。对官方记录使用同一时间与参赛身份条件。比较两个 ID 集合，保留仅在一侧出现的记录供核查，以核对时官方可见记录为基准补齐。若只用预制包或 API 核对中断，覆盖率记为未知。请求间隔至少两秒，限流时退避并从检查点恢复。[比赛提交接口](https://codeforces.com/apiHelp/methods#contest.status) · [官方频率限制](https://codeforces.com/apiHelp)
4. 保存每条的 `id, contestId, creationTimeSeconds, problem.index, participantType, programmingLanguage, verdict, testset, passedTestCount` 以及到开赛的相对时间和数据来源。保留历史快照与当前 API 返回的判定差异。先统计全语言提交，再派生 C++ 子集，公布两者条数。每位选手提交的相同源码仍对应独立事件。

### 哪些资料到手后，可以做哪项实验

- 只有提交记录时，可以恢复赛中每秒到达量、各题热度、重交间隔与峰值时间窗，驱动调度仿真。CF 的 `timeConsumedMillis` 表示单测试的最大执行时间；整次提交的编译时间、总服务时间和原站缓存命中率无法由它推算。[官方字段说明](https://codeforces.com/apiHelp/objects#Submission)
- 同场完整题包和可用源码到手后，可以把同一轨迹交给 AlgoOS 和 DOMjudge，统一编译参数、判题器、测试顺序、停止规则与缓存初态，测本地吞吐、排队延迟和缓存命中。若仅一部分提交有源码，标明可执行子集的规模及其对题号、时段和判定的覆盖。
- 如果实验要求**原场全部测试点**，而选中的比赛无法提供可核实的题包，就更换候选场次。如果还要求**整场逐提交实跑**，还需核实每笔提交都有对应源码、所需语言工具链和判题环境。
