# Ubuntu 本地实验与汇报材料归档

本目录保存旧开发副本中尚未进入主工作分支的补充材料。目录名沿用原工作区，内容包括本机性能排查、DOMjudge 适配、80 vCPU 首轮部署和早期验证记录。已归档且字节一致的证据复用仓库现有副本。含凭据的原件留在各自的工作环境。

- 80 vCPU 正式回放所用输入快照见 [work/server80/inputs](../../../work/server80/inputs/)；在输入目录执行 `sha256sum -c SHA256SUMS` 可核对点文件、题包、语言包和负载。
- 80 vCPU 原始输出另见 [原始数据清单](../../experiments/20261214_server80/raw_archive_manifest.json)。微信群保留了全量压缩包。仓库已按清单验证 96 个原始文件的大小与 SHA-256，文件位于各自的 `rounds/` 子目录。
- 实训报告、汇报视频、图和讲稿分别见 [汇报目录](../../../docs/archive/coursework/) 与 [报告模板目录](../../../docs/reports/templates/)。
- Debian 安装介质与容器镜像可向上游获取。使用 Debian 13.8.0 amd64 DVD-1 时按 [Debian 安装介质校验指南](https://www.debian.org/CD/verify) 验证镜像。DOMjudge 镜像按 [部署文档](../../../domjudge/deployment.md) 获取，MinIO 的确切镜像引用见 [Compose 配置](../../../deploy/compose/docker-compose.yml)。

## 80 vCPU 镜像版本

以下摘要来自当时使用的本机 OCI 镜像包，可用于按对应版本和 linux/amd64 架构重新获取镜像。

| 镜像 | 镜像索引摘要 |
| --- | --- |
| docker.io/library/postgres:17-alpine | `sha256:f9cf3e1f0066f0eb0c48707d864f0ac5941e9ff454a072077d97a4d278d07d73` |
| docker.io/library/redis:7.4-alpine | `sha256:7f7d30b7fdd09467bac58198a1f166dd69789d348d4fe859cccb20e0cf287fbe` |
| docker.io/library/nats:2.11-alpine | `sha256:e4bf19f15fd3218814a4e3c9e0064e1334bd8aa20d5984b9f1a0afd084f8cc00` |
| cgr.dev/chainguard/minio | `sha256:9158c67aa441627c366442e84656f689e16bec4809851ec64318561a365b69e4` |
| docker.io/library/mariadb:11.4 | `sha256:221c31c85c2243416cd7067326bc803694243bcf1d1edd3e655bee3e3124a476` |
| docker.io/domjudge/domserver:9.0.1 | `sha256:b65e46ee2a6aa68a39a23cdf59a445c074357ddfe819f1a9ecf18c50213becb9` |
| docker.io/domjudge/judgehost:9.0.1 | `sha256:fdb4b7ff14baf387b2311c38c9955ec1507a8fcd1762a8548a0b108893d4523e` |
