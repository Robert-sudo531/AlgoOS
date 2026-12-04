# Codeforces Round 996 (Div. 2) 数据归档

比赛 ID 为 `2055`，北京时间 2025 年 1 月 12 日 22:35 开赛，次日 00:35 结束。此目录包含六道题的题面、题解、样例、可取得的原评测测试点、正式提交记录和部分源码。[官方比赛](https://codeforces.com/contest/2055) · [比赛公告](https://codeforces.com/blog/entry/138203) · [官方题解](https://codeforces.com/blog/entry/138343)

## 题目与评测数据

| 题号 | 题目 | 题面样例文件对 | Open R1 收录的官方测试文件对 | 输入不同于题面样例的官方测试数 | Open R1 估计的官方总点数 |
|---|---|---:|---:|---:|---:|
| A | Two Frogs | 1 | 1 | 0 | 4 |
| B | Crafting | 1 | 1 | 0 | 21 |
| C | The Trail | 1 | 1 | 0 | 21 |
| D | Scarecrow | 1 | 2 | 1 | 31 |
| E | Haystacks | 1 | 1 | 0 | 115 |
| F | Cosmic Divide | 1 | 1 | 0 | 82 |
| 合计 | | 6 | 7 | 1 | 274 |

每道题目录中的 `samples/` 对应题面样例。按空白分隔符比较输入，`official_tests_partial/` 的 7 个文件对中有 6 个沿用了这六道题的公开样例输入。C 的样例输出与评测记录里的输出不同，该题允许多个合法解。D 的 `02.in` 是这批数据中唯一超出题面样例的官方评测输入。目录中的编号是导出顺序，Open R1 的 `official_tests` 列没有提供原编号。[原始字段定义](https://huggingface.co/datasets/open-r1/codeforces#data-fields)

题面、题解、样例及评测片段来自 Open R1 的固定版本，详见 [problems.json](problems.json)。估计点数来自数据集的 `testset_size`，不同版本的评测记录可能有差异。例如本次 API 快照中 B 题正式通过提交的过点数为 10，Open R1 的估计值为 21。六道题的完整性标记均为 false，当前没有取得完整官方测试文件或原版特判程序。[题目数据下载](https://huggingface.co/datasets/open-r1/codeforces/resolve/fbe3f6e903ee854eec2e69e9d96d0306cde59baf/data/test-00000-of-00001.parquet?download=true)

## 正式参赛提交与源码

[submissions.jsonl.gz](submissions.jsonl.gz) 保存 **78,486 条 C/C++** 公开 API 记录（原始全语言快照为 89,150 条）。筛选条件为 `author.participantType == CONTESTANT`，提交时间范围为 `[1736692500, 1736699700)`（Unix 秒）。采集使用重叠分页，检查末页之后返回空结果，再按提交 ID 去重。文件按创建时间、提交 ID 从小到大排列，判定是 2026 年 12 月 3 日采集时的 API 快照。JSON 中保留语言、题号、判定和通过点数。解压后每行一条记录。[提交列表](https://codeforces.com/contest/2055/status) · [API 说明](https://codeforces.com/apiHelp/methods#contest.status)

[源码与索引压缩包](reference_sources.zip) 关联了 **18 份 C++ 源码**，A–F 各有 3 份。将 Open R1 默认配置的 36 个分片与正式提交 ID 对账，其中 **6 份**属于这条正式比赛轨迹，分布在 A、B、C、D。其余 12 份仍可作为同场题目的参考源码，包含赛后提交或未计入正式参赛轨迹的提交。根据原始 `submission_id` 可以定位比赛的相应提交页。源码索引保留了比赛轨迹匹配标记和文件 SHA-256。[源码所在数据分片](https://huggingface.co/datasets/open-r1/codeforces-submissions/resolve/07e7bf31f284b0e90e02dfc7ab675d5821e1c068/data/train-00035-of-00036.parquet?download=true)

## 完整数据的获取入口

- **原评测机完整测试与 checker**需要对应版本的 A–F 题包。未找到这场比赛的可验证公开下载地址。可联系出题人 awang11 获取授权的 Polygon 题包，并确认采用赛时版本还是赛后重测版本。[出题人主页](https://codeforces.com/profile/awang11) · [比赛公告](https://codeforces.com/blog/entry/138203) · [Polygon 下载权限说明](https://codeforces.github.io/polygon-misc/API#how-to-download-a-problem-or-contest)
- **其他选手源码**可以在有权查看时逐条从正式列表进入提交页面。匿名下载测试的示例页面返回 HTTP 403。批量导出可请比赛方用管理权限调用 `contest.status` 的 `asManager=true&includeSources=true`。[实际提交页示例](https://codeforces.com/contest/2055/submission/300650768) · [官方导出参数](https://codeforces.com/apiHelp/methods#contest.status)
- Open R1 另提供该场约 499 MB 的生成测试文件。用它可以补充测试负载。原评测测试的覆盖率仍以本文上表为准。[生成测试下载](https://huggingface.co/datasets/open-r1/codeforces/resolve/fbe3f6e903ee854eec2e69e9d96d0306cde59baf/generated_tests/test_cases_2055.parquet?download=true)

工作区中的原始测试片段已收入 `problems.zip`，参考源码与 `sources/index.json` 已收入 `reference_sources.zip`。题面、题解 Markdown 和来源索引继续保留。
