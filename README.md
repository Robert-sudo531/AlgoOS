# DOMjudge 与 AlgoOS 对照部署方案

这个分支是从 [AlgoOS 主仓库](https://github.com/Robert-sudo531/AlgoOS) 抽出的独立部署方案，只保留两套后端评测系统的单 VM Docker 部署资产、验证记录和运维文档。

## 内容

| 目录 | 内容 |
| --- | --- |
| [deploy/domjudge](deploy/domjudge) | Debian 13 KVM + 官方 Docker 镜像部署 DOMjudge 9.0.1：preseed、建 VM、切硬盘启动、Compose |
| [docs/operations/domjudge_vm.md](docs/operations/domjudge_vm.md) | DOMjudge 完整部署步骤、实测环境、AC/CE 结果和故障处理 |
| [deploy/algoos-vm](deploy/algoos-vm) | AlgoOS 单 VM Docker Compose 栈：GCC 16 镜像、API/control/compile/eval/special |
| [docs/operations/algoos_vm.md](docs/operations/algoos_vm.md) | AlgoOS 容器化部署、节点注册、AC/CE/特判验证和与 DOMjudge 的切换方式 |

## 已验证结果

两套系统都在同一台 Debian 13.8 KVM VM（4 vCPU / 6 GiB / 40 GiB）上顺序部署和验证：

| 系统 | 版本 | 验证 |
| --- | --- | --- |
| DOMjudge | 9.0.1（domserver + judgehost + MariaDB 11.4） | domserver healthy，judgehost 注册，`hello` 题 AC / CE |
| AlgoOS | `algoos-node:local`（GCC 16 + Python 3.13） | 4 节点 ALIVE，`a_plus_b` AC / CE，`special_pair` 特判 AC |

## 快速入口

- DOMjudge：[deploy/domjudge/README.md](deploy/domjudge/README.md)
- AlgoOS：[deploy/algoos-vm/README.md](deploy/algoos-vm/README.md)
- 两套栈的顺序切换命令见 [AlgoOS 文档第 7 节](docs/operations/algoos_vm.md)。

## 说明

- 本分支采用 orphan 提交，不包含 AlgoOS 主仓库的完整源码和其他历史。
- 真实密码、SSH 私钥、`.env` 和 `restapi.secret` 不在仓库内；模板中的凭据均为占位符或本地实验默认值。
- 镜像中的 `-march=native` 只在同一台 VM 构建和运行，不要跨 CPU 搬运。
