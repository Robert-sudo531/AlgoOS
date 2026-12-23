# DOMjudge 对照组

> 2026-12-11更新：当前以形成可复现的部署方案为主，入口见[domserver + N个judgehost部署指南](deployment.md)。N=1已完成实际部署和功能验证，N>1按指南扩容后补验收；下方历史记录保留。

本目录保存 DOMjudge 9.0.1 对照组的部署文件和实验记录。正式实验拟在同一台宿主机的 Debian KVM 来宾中轮流运行两套系统，比较相同资源预算、相同 C/C++ 提交轨迹下的判定、吞吐和尾延迟。**截至 2026-12-10，已有 DOMjudge 单机功能记录、AlgoOS 六机回放记录，跨系统配对性能数据待采集。**

| 想了解什么 | 从哪里看 |
|---|---|
| 两端共用的测试材料 | [CF991 题包与源码索引](../assets/contests/codeforces_archives.md) · [C/C++ 功能用例](../tests/fixtures/submissions/) |
| 下一轮如何部署、选哪批提交、如何验收和统计 | [Debian 六机部署与实验方案](benchmark.md) |
| 数据库、Web/API、评测进程分别部署在哪里 | [data 模板](compose/data.yml) · [control 模板](compose/control.yml) · [judgehost 模板](compose/judgehost.yml) |
| 原方案提出了哪些实验、历史上做到了哪一步 | [实验设计原稿](docs/project/experiment_plan_domjudge.md) · [单机部署与两次判定记录](docs/ops/domjudge.md) |
| 如何复查早期 Ubuntu 三机环境 | [WSL2/KVM 原稿及同目录脚本](deploy/experiment/wsl-kvm/README.md) · [VM 内部署原稿](deploy/experiment/domjudge/README.md) · [原批量部署脚本](deploy/experiment/domjudge/deploy-all.sh) |

## 原方案与证据

| 阶段 | 原稿记载 | 可以据此确认什么 |
|---|---|---|
| WSL 单机 | Ubuntu 内用 Docker 启动 MariaDB 11.4、domserver 和一个 judgehost，Web 端口 12345。Demo contest 的 Hello World 收到两份 C++ 提交，记录为 `correct`（0.002 s）和 `wrong-answer` | 有单机提交、判定的文字记录。0.002 s 是单条判定记录中的时间，用于功能示例 |
| WSL2 内嵌 KVM | 原稿记载已建 3 台 Ubuntu 24.04 VM，各 4 vCPU / 4 GiB。control 的地址为 192.168.122.100，兼放 MariaDB 和 domserver，两个 eval 的地址尾号为 101、102，规划各运行一个 judgehost。旧 AlgoOS 原型用 NFS 共享提交目录 | 有 VM 拓扑、建机/启停脚本、Compose 和注册检查。所给检出中缺少两台 judgehost 的实际接单明细、成对回放 CSV 和正式统计 |
| 原设计的实验矩阵 | E0 判定一致性、E1 单提交延迟、E2 并发扩展、E3 突发排空、E4 混合负载、E5 开销分解、E6 稳定性。E7 至 E10 研究 AlgoOS 节点扩展、在线调度、缓存和故障恢复。原稿建议先做 E0，再按冷/热缓存、固定轨迹和多轮重复测性能 | 这是研究设计和排期。原稿中的 8 道合成题、150 至 1,000 份不同规模的语料及目标图表均应按实际执行情况登记 |
| 主项目现有参照 | 12 月 5 日 AlgoOS 的 Debian 六机已完成 CF991 首批 100 份回放。12 月 8 日新版职责规划完成本机验收，六机迁移仍待执行 | 六机旧基线可复核工具链和回放流程。新版规划和 DOMjudge 的同条件复跑需另行归档。[六机记录](../artifacts/verification/20261205_kvm_cluster/README.md) · [规划验收](../planning/README.md) |

## 历史文件来源

`deploy/experiment/` 和 `docs/` 下的 11 个文件来自 2026-11-16 的对照组提交，沿用原有目录层级。两份专题文档中引用旧项目的链接指向该版本，单机手册的示例口令已隐去。[来源提交](https://github.com/Robert-sudo531/AlgoOS/commit/306620a3c19aee18cec029e9bde78d11b02cbb5c)

## 当前交付入口（2026-12-11）

- 先读[部署指南](deployment.md)：节点准备、源码/镜像、私有配置、自启动、扩容、检查与实际排障。
- [完整官方源码](upstream/README.md)保留发行包和校验值，clone后运行fetch_upstream.py恢复展开目录。
- 适配器位于adapters/；完整小批入口为tests/scenarios/verify_domjudge.py。原始assets/contests只读使用，所有材料保留。
- [本批证据](../artifacts/verification/20261211T061243Z_domjudge_deployment/manifest.json)记录真实执行结果。正式跨系统配对实验继续按benchmark.md安排。
