# 12 月 13 日 F16–F18 暂停交接

**先看这里。按用户要求暂停。F16–F18 的代码和验证结果还在 Ubuntu 的独立工作副本，尚未写回主项目。不要直接推送当前仓库来交付这三项。**

## 从哪里接手

- 主项目为 `/media/robert/WindowsD/active/2026-27_autumn_courses/innovation_training_report`，分支 Maybe-Final，开始时 HEAD 为 f4c2c5d，工作区还有 F9–F14 未提交改动。保留这些改动、历史记录、assets/contests 和 domjudge。
- 本轮工作目录为 `/media/robert/WindowsD/active/2026-27_autumn_courses/innovation_training/work/f1618`。下文路径相对这个目录。**project/ 是本轮源码，base.json 是开工时文件哈希**。本地 work 不随 Git 同步，换机器前另行带走本轮改动与证据。project/build 指向前一轮 f912 的构建，assets 和旧试点资料也是链接，不能整目录覆盖主仓库。
- 新改动集中于 project/nodes/control/python/algoos_control/{scheduler,control_service}.py、nodes/workers/public/python/{algoos_config/config,algoos_nodes/agent_base}.py、nodes/workers/eval/agent/algoos_eval/agent.py。还有 tests/python/ 下两份 test_control_performance.py（含 integration 子目录）、tests/scenarios/measure_prefetch.py 和 tests/fixtures/submissions/cf991/ 下 A–E 五份参考程序。
- 先核对 git status 和 base.json。主仓库若已更新，逐文件合并。不要搬旧 f912 或更早的 F5–F7 副本。Git 提交、推送及云端部署均未做。

## 改了什么

| 项目 | 独立副本现状 |
|---|---|
| F17 预取 | 普通 all_cases、cache_aware 每槽默认额外预留 1 点，优先填空槽。真实并发仍受 Agent 信号量约束。等待、执行和待回传均计入有界在途窗口，长任务续期。短路、特判、旧位置计划保留原窗口。 |
| F16 批量 | 同提交同节点最多 8 点成组写 outbox 和预留状态。消息按点独立发布、确认和重投。未合并为网络大包。 |
| F18 回传 | 普通题先释放执行槽与任务快照，原协程再异步发布。发布成功才确认原任务，失败请求重投。control 持久化后确认结果。 |

开关按 ALGOOS_EVAL_PREFETCH、ALGOOS_EVAL_BATCH、ALGOOS_ASYNC_RESULTS 顺序，关闭为 0/1/0，开启为 1/8/1。两组共享有界消费与续期机制。无新迁移。F19、F20 未开始。

## 已完成的验证

- unit.txt 为 Python 318 通过、1 跳过，real.txt 为选跑 20 项集成通过，Ruff 通过。覆盖双调度器容量、异步发布失败、短路取消、特判、重启和重投。C++ 没改，沿用已核对源码的 Release 构建。
- mixed/summary.json 和 mixed.log 是主证据。双槽、同机独立服务，每轮新建存储，关闭逐点追踪。五份可信参考程序跑 CF991 A–E 官方 76/61/69/72/61 点，每轮 339 个唯一判定，全部 AC。四轮依次关闭、开启、开启、关闭，数据库首提交到末终态为 10.590、6.011、6.033、10.554 秒。中位数 10.572 → 6.022 秒，下降约 43%。每种设置仅两轮，属于本机集中提交结果。
- old1/ 和 new1/ 为早期 A+B 诊断，6×76 点，11.624 → 6.998 秒。后续还调整过候选 SQL，仅作定位参考。
- fulltest.log 记录完整沙箱预检失败。用户 systemd 命名空间映射被拒，临时启动改动已撤回。未运行历史选手源码。上述本机实验启用 cgroup，未启用 namespace 和 seccomp。与真实云端 W100、DOMjudge 的差距仍须复测。

## 暂停位置与恢复顺序

1. 用户要求尽量接近真实环境。间隔组在首轮关闭优化时按要求中断，paced/ 和 paced.log 保留，不纳入结论。恢复时先确认是否仍需继续，选择全新输出目录。间隔组仅借用 W100 的 0、13、19、26、30 秒发送时刻，程序仍是 A–E 参考解。
2. 从 project/ 执行下方命令。需要本机 Docker、用户级 systemd 和已有镜像。以下只作交接，暂停期间不运行。

```bash
export ALGOOS_PG_IMAGE=postgres:17-alpine
export ALGOOS_REDIS_IMAGE=redis:7.4-alpine
export ALGOOS_NATS_IMAGE=nats:2.11-alpine
export ALGOOS_TEST_NATIVE_BUILD="$PWD/build/cpp"
export PYTHONPATH=.:tests/support:nodes/control/python:nodes/data/python:nodes/workers/public/python
../../../.venv/bin/python -m tests.scenarios.measure_prefetch --planner build/planning/algoos-plan --pairs 1 --paced --output ../paced-resume
```

3. 比较整批耗时和单份周转时间，核对各轮源码哈希、点数、判定、实际到达时间。将历史提交、更多题型、完整隔离、跨机和新窗口留给具备相应条件的环境。不能根据本机数据推算已经超过 DOMjudge。
4. notes.md、finish.py、deliver.py 都是未执行草稿。**不要直接运行**。finish.py 仍按旧的 paced 路径读取且预设测试完成，需先核实新结果、修改路径和记录。核对待写回文件清单、旧改动及证据后再更新主项目的性能改进进度、progress 和 implementation_status。最后做 git diff --check。未经用户安排不提交、不推送。
