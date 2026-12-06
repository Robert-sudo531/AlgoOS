# 控制节点

当前新职责流程：planning在部署前确定实例职责与配额；control在运行时使用cache_aware派发。先读[模式选择](python/algoos_control/deployment_mode.py)和[实例准入](python/algoos_control/role_binding.py)，再按下表跟踪任务链路。旧位置计划和其他在线策略仅在显式legacy模式启用。[完整配置与复现](../../planning/README.md)

| 阅读顺序 | 文件 | 职责 |
|---|---|---|
| 1 | [API](python/algoos_api/app.py) | 接收 HTTP 提交、验证身份、返回 file_id |
| 2 | [提交入口](python/algoos_control/submissions.py) | 源码哈希、对象写入、提交记录与编译任务事务 |
| 3 | [outbox](python/algoos_control/outbox.py) | 持久化待发事件、提交后发布到 NATS |
| 4 | [编译结果](python/algoos_control/compile_flow.py) | 保存编译结果，创建待执行测试点 |
| 5 | [调度](python/algoos_control/scheduler.py) | 选择评测节点并写入派单与 outbox |
| 6 | [聚合](python/algoos_control/aggregator.py) | 按消息与测试点身份归并结果 |
| 7 | [状态机](python/algoos_control/submission_state.py) | 更新提交状态、最终 verdict 和完成时间 |

python 下同时保留 algoos_cli、algoos_web 与 algoos_algorithms。systemd 下的两个单元启动 API 和控制循环。

完整的提交请求、数据表、对象位置和失败边界见[一次提交的完整生命周期](../../docs/design/implementation_logic.md#2-一次提交的完整生命周期)。
