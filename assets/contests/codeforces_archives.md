# Codeforces 五场比赛的题包与选手源码

各场的题包和源码可以独立下载。五场合计 26 道题、76 组公开样例、2,428 个官方测试点。题包来自 Open R1 的 `fbe3f6e903ee854eec2e69e9d96d0306cde59baf` 版本，源码来自 `open-r1/codeforces-submissions` 的默认配置，固定版本为 `07e7bf31f284b0e90e02dfc7ab675d5821e1c068`。[题库数据卡](https://huggingface.co/datasets/open-r1/codeforces) · [提交数据卡](https://huggingface.co/datasets/open-r1/codeforces-submissions)

| 比赛 | 题数 | 官方测试点 | 同场源码 | 共享题的另一组别源码 | 下载 |
|---|---:|---:|---:|---:|---|
| Round 491 Div. 2（991） | 6 | 561 | 10,583 | 0 | [题包](codeforces991/problems.zip) · [源码包](codeforces991/sources.zip) |
| Round 273 Div. 2（478） | 5 | 169 | 5,529 | 0 | [题包](codeforces478/problems.zip) · [源码包](codeforces478/sources.zip) |
| Round 102 Div. 2（143） | 5 | 436 | 1,955 | 634 | [题包](codeforces143/problems.zip) · [源码包](codeforces143/sources.zip) |
| Beta Round 78 Div. 1（98） | 5 | 600 | 318 | 0 | [题包](codeforces98/problems.zip) · [源码包](codeforces98/sources.zip) |
| Beta Round 76 Div. 2（94） | 5 | 662 | 1,297 | 386 | [题包](codeforces94/problems.zip) · [源码包](codeforces94/sources.zip) |

## 题包

题包压缩文件内部每题目录包含 `statement.md`、题面样例 `samples/`、完整官方评测输入输出 `official_tests/`、记录时限和文件哈希的 `problem.json`。来源收录了题解时，目录还会有 `editorial.md`。共享题保留该场的题号，`open_r1_problem_id` 记录实际取数的题目 ID。

测试文件的编号按 Open R1 数组顺序生成。对多解题，`open_r1_generated_checker.txt` 是发布者重建的判题器。将这类题导入 AlgoOS 或 DOMjudge 时，仍需核对判定语义和 checker 接口。所有题的官方测试完整标记为真，文件对数与 `testset_size` 一致。[Open R1 字段定义](https://huggingface.co/datasets/open-r1/codeforces#data-fields)

## 选手源码

压缩包中的 `submissions.jsonl` 将原 submission ID、比赛 ID、题号、语言、判定和时间关联到源码路径。同场源码放在 `sources/`，共享题的另一组别源码放在 `shared_division/`。143 与 142 共享三道题，94 与 93 共享三道题，归档时按目标场次的 C–E 题号入库。

每条记录的 `language` 为本地 GNU 方言 profile；原标签未注明标准或属于 MS C++ 时该值为 null，仅在显式选择兼容标准后回放。原始编译器版本和位宽保留在 programmingLanguage 中。源码包保留了 Open R1 默认配置中匹配到的 C/C++ 源码记录，包括失败提交。`in_contest_time_window` 仅根据创建时间计算。该数据集的提交记录缺少参赛身份字段，无法单凭时间确定正式参赛，也无法证明覆盖 Codeforces 上的每次提交。每场目录的 `sources.json` 记录按题目、语言和判定的计数。[提交库字段](https://huggingface.co/datasets/open-r1/codeforces-submissions)

工作区只保留压缩数据、来源索引和 Markdown。题包转换会自动在临时目录解包 `problems.zip`，源代码回放直接读取 `sources.zip`。
