# Debian KVM 六机集群实测

2026-12-05，使用用户已配置的 Debian 13.8.0 `initial`。串口实际登录成功，EFI 回退引导文件存在。关机后复制五个角色模板，所有模板从只读项目盘安装。Debian 来宾的 GCC 14.2、Python 3.13、CMake 3.31 用于构建与本次联调。联网取包在独立的 `algoos-prep` 中进行，正式节点只有一张接入 `algoos-lab` 的 virtio 网卡。四项服务镜像由已有缓存导出，以离线文件导入 data。

| 域 | 地址 | vCPU | MiB |
|---|---|---:|---:|
| control | 10.77.0.10 | 1 | 1024 |
| data | 10.77.0.20 | 1 | 2048 |
| compile-01 | 10.77.1.1 | 1 | 1024 |
| eval-01 | 10.77.2.1 | 1 | 1024 |
| eval-02 | 10.77.2.2 | 1 | 1024 |
| special-01 | 10.77.3.1 | 1 | 768 |

正式实例使用完整 qcow2 克隆，Worker 各 1 槽。data 的 `/var/lib/docker` 位于独立的 24 GiB ext4 数据盘。发布盘 SHA-256 为 `d3fe81f420b38cc54cbb80e8428bca2713ab929f818dc69d143f7f08a67d39bb`。基础机和五个角色模板均已关机。

## 跨机用例

控制面能访问独立 data 来宾的 PostgreSQL、MinIO、NATS 和 Redis。4 个 Worker 均配置了独立地址并注册心跳。普通测试点的结果记录了两台 eval 的不同 node_id，特判测试点记录了 `source=special`。普通用例在来宾使用 cgroup 采集内存指标。

| 用例 | 实际判定 | file_id |
|---|---|---|
| C17 正确 | AC | `15c073c1-93d5-471e-85fa-8ccba6905372` |
| C++17 正确 | AC | `617b92e4-7e7e-4d9d-9fb4-6739b3ca10ee` |
| C++17 错误答案 | WA | `01e08222-e13b-4e94-bfbd-61724220d907` |
| C++17 编译错误 | CE | `e71fff89-a10d-4bd3-b962-831a95a79b60` |
| 特判通过 | AC | `dd6930ae-f8a6-410b-8fb6-b220045328b6` |
| 特判拒绝 | WA | `9f5fe0f0-be4f-4420-827b-a1c746064910` |

## 部署中修复的故障

- data 同时有 QEMU 网卡与 Docker 网桥。静态地址起初写入 docker0，移到对应域 MAC 的 enp1s0 后恢复跨机连通。
- 12 GiB 持久盘上的剩余存储不足以创建配置为 8 GiB 的 JetStream 流。扩到 24 GiB 并重新启动 NATS 后，控制面和 Worker 恢复消费。
- control 导入特判题时会现场编译 checker。用离线 APT 仓库补装 g++，完成普通题和特判题导入。
- Debian GCC 14.2 的 C23 配置测试失败，core 和 planner 测试通过。宿主 GCC 16.2.1 下，ASan/UBSan 的 3 项 CTest 全部通过。来宾的 C23 判题仍需符合要求的工具链验证。

## data 重启验证

data 于 16:20:19（北京时间）重新启动。四个容器随 systemd 单元启动，`/var/lib/docker` 重新挂到 `/dev/vdb`。control 查询重启前 C17 提交 `15c073c1-93d5-471e-85fa-8ccba6905372` 仍为 AC，并从 MinIO 取回 140 字节源码，其 SHA-256 与数据库记录 `f7c7efae33478d28e656d538fd449a30cdd674b3b8cf7417d0c504f820852905` 一致。

## Codeforces 991 回放

已导入 6 题及归档的 561 个正式测试点。使用首批 100 条赛时归档提交、100 倍到达速度、8 个并发 HTTP 请求、`cache_aware` 策略和 `all_cases` 模式。回放器在 230 秒的队列排空窗口结束时记录 13 条终态，剩余 87 条已接收任务继续执行。按原 file_id 查询数据库收集终态，避免重复投递。

100 条均到达终态，99 AC、1 CE。两台评测机分别完成 3,729 和 3,780 个测试点。首条接收至末条结束为 1,527.601 秒，提交到终态的中位数为 812.330 秒。该指标对应本次 100 倍加速的集中到达与单槽评测机配置。

该窗口内的 100 条在来源归档中均为 OK，均为 C++。原提交 `39545536` 在来宾 GCC 14.2 下报 `target specific option mismatch`，源码使用了 `#pragma GCC target`。其余 99 条与归档判定一致。C17 的链路验证来自前面的独立用例。[原始回放事件](replay-100.jsonl) · [最终逐条结果](replay-100-terminal.jsonl) · [汇总](replay-100-summary.json)

## 贪心和退火的实际派单

待 100 条回放排空后，用两台单槽 eval 和两个 `a_plus_b` 测试点生成计划。使用相同的估计输入，退火固定 seed 7 和 1,000 次迭代，带宽与 RTT 使用示例参数。两个计划分别载入 control，各提交一次 C++17 程序。两个计划都把点 01 派给 eval-02、点 02 派给 eval-01。两份提交均为 AC，四条结果均保留对应 plan_id，均无回退。样本用于验证计划生效。贪心与退火的性能比较、在线策略对照及 DOMjudge 同配置对照仍待执行。[派单记录](plan-smoke.json)
