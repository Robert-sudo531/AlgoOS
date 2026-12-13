# 测试与回归资料

[控制面扩展测试](scenarios/measure_control_scale.py)使用可信 A+B 夹具对比固定预取、自适应预取和多路写库。默认 8 个本地 eval 实例、16 槽，支持 `--adaptive`、`--writers` 和 `--trace`。每轮都会核对判定、结果去重和参与节点，并输出派发及入库批次分布。见[第五轮部署与复跑](../性能改进进度.md#第五轮部署与复跑)。

[短任务性能测量](scenarios/measure_worker.py)可运行重复 A+B 或 CF991A 开场六份真实提交，支持同配额双槽、四槽和本地逐点诊断。运行条件、复测命令和原始记录见[性能改进进度](../性能改进进度.md#复现与验证)。

[W100 本机回放](scenarios/measure_w100.py)按 16 vCPU 试点的原始提交间隔重放 100 份 C++ 源码，要求完整沙箱。默认核对试点判定，`--reference contest` 按比赛归档核对，并保留与试点的差异。参见[第四轮复算与复跑](../性能改进进度.md#第四轮复算与复跑)。

2026-12-06职责规划验收：Python可重复测试位于`tests/python/`；离线入口为`scenarios/verify_role_offline.py`，本机恢复入口为`scenarios/verify_role_recovery.py`。依赖、命令和证据口径统一见[planning说明](../planning/README.md)。恢复验收使用独立Docker服务和随机用户systemd实例，结束时只清理本批资源。

| 目录 | 内容 |
|---|---|
| `nodes/control/python/` | Python 单元、契约与真实跨进程集成测试 |
| `native/` | 公共 C++ 内核和沙箱测试 |
| `fixtures/submissions/` | C/C++ 的 AC、CE、WA、超时、崩溃、内存和特判回归提交 |
| `fixtures/problems/` | 功能与缓存实验所需的题包，包括大输入回归题 lazy_gold |
| `scenarios/` | 特判链路、节点恢复和重复消息的可执行验收脚本 |

编译器 profile 的原生测试归属于 `nodes/workers/compile/cpp/`，离线规划测试归属于 `planning/`。比赛正式实验资料位于 `assets/contests/`。

```bash
uv run pytest -v
uv run pytest -v -m integration tests/python/integration
uv run python tests/scenarios/verify_special_flow.py
cmake -S . -B build -DALGOOS_SANITIZE=ON
cmake --build build --parallel "$(nproc --ignore=4)"
ctest --test-dir build --output-on-failure
```

跨进程资源判定使用独立的 Release Worker 构建，可通过 `ALGOOS_TEST_NATIVE_BUILD` 指向该构建的 Worker 目录。ASan/UBSan 的公共内核与编译配置测试使用独立构建目录。实验和验收记录进入 `artifacts/`。
