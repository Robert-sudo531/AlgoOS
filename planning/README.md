# 独立离线规划器

在 control VM 或准备环境构建。

```bash
cmake -S planning -B build/plan -DALGOOS_SANITIZE=ON
cmake --build build/plan --parallel "$(nproc --ignore=4)"
ctest --test-dir build/plan --output-on-failure
build/plan/algoos-plan greedy < planning/example.txt > plan.tsv
build/plan/algoos-plan anneal --seed 7 --iterations 1000 --input planning/example.json --json > plan.json
```

依赖 C++23、CMake 和 json-c。输入文本时先输入机器数，然后逐台输入名称、槽位、相对算力、有效带宽 Mbit/s、RTT ms；再输入任务数以及逐任务的题目 ID、测试点 ID、参考 CPU ms 和传输字节。文本入口针对固定评测池。

JSON 入口支持 compile/eval/special 角色、总内存、缓存容量与已有对象、任务到达时刻、按对象字节计的下载、任务依赖和来源源码哈希。所有时间用 ms，所有容量用 bytes。内存采用每槽预留 `总内存/slots` 的保守约束。相同对象 ID 的大小必须一致。题目 CPU 估计可以由规模与复杂度模型计算，再以同一参考机的校准耗时填入，单纯使用时限会降低预测质量。

`model.cpp` 检查容量、角色和 DAG，按拓扑与较长任务优先排列。`solver.cpp` 试算兼容机器的槽位、下载和 LRU 缓存。单节点下载串行占用该节点的实测带宽，计算可在其他槽并行。对象缓存状态按该节点的预测取用顺序更新，任务槽位在下载期间也被保留。各节点带宽按独立校准速率建模，共享 data 的总带宽、磁盘竞争和输出上传另在真实 VM 实验中测量。

贪心选择预测完成最早的节点。退火使用同一贪心初解，在相同约束内随机改变节点，以指数接受概率探索并保留最优解。参数固定时可复现。机器可以填 `"role":"auto","allowed_roles":["compile","eval"]`，程序枚举最多 4096 种可行池配置，按贪心 makespan 选择角色，再对这个配置运行任务退火。输出的 `machines` 是下一轮角色部署建议，部署人员核对资源总额后选择对应模板。回放期间固定各 VM 的角色。

JSON 输出同时保存输入快照、算法、seed、迭代预算、预测完工时间、下载量、节点角色和各任务的时刻。传入任务含源码哈希或不同执行角色时建议保留 JSON 输出。设置 control 服务的 `ALGOOS_PLACEMENT_PLAN=/etc/algoos/plan.json`，重启服务后读入一个不可变计划。评测首选位置按 `(problem_id,test_id,source_hash)` 匹配，未给源码哈希时同题同点复用位置。节点失联或无空槽时使用在线策略，并在消息与结果中记录 `plan_id`、`planned_node` 和 `plan_fallback_reason`。

当前实际执行接入在 eval 调度。compile/special 的 VM 数和槽位可按输出配置，逐任务分配仍通过共享消费者执行。固定批量任务的计划与比赛现场的在线策略分别报告，实验应列出规划/预热成本和计划实际兑现率。
