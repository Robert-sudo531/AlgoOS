from pathlib import Path

task = Path(__file__).parent
stage = task / "stage"
evidence = (task / "evidence_destination.txt").read_text().strip()
document = r'''# DOMjudge 部署方案：domserver + N 个 judgehost

更新：2026-12-11。采用 DOMjudge 9.0.1 官方镜像和官方调度。本文用于安装、扩容、验收和交接；配置与命令来自本次实际部署。**拓扑支持一个 domserver 连接多个 judgehost；当前实测 N=1，新增节点按第7节操作。**

## 1. 部署结构和当前实例

```mermaid
flowchart LR
    U[浏览器 / 回放客户端] --> S[domserver · Web/API]
    S --> DB[(MariaDB · 持久卷)]
    J1[judgehost · 当前第1台] -->|取任务 / 回传结果| S
    J2[judgehost-02 ... judgehost-N] -->|取任务 / 回传结果| S
```

| 角色 | 当前虚拟机名 / 系统主机名 / 登录名 | 当前地址 | 当前资源与进程 |
| --- | --- | --- | --- |
| domserver | 均为 `domserver` | `192.168.122.168` | Debian 13.8，2 vCPU / 4 GiB；MariaDB、Web/API |
| judgehost | 均为 `judgehost` | `192.168.122.252` | Debian 13.8，2 vCPU / 4 GiB；1个judgedaemon绑定CPU 0 |
| 后续judgehost | 每台使用自己的同名主机名、登录名，如 `judgehost-02` | 每台独立地址 | CPU、内存与判题进程数逐台登记 |

当前 Web 地址为 `http://192.168.122.168:12345/`，已配置同名 Web 管理员 `domserver`，密码使用实验中私下约定的值。数据库和判题服务凭据在来宾内的私有文件中管理。虚拟机登录用户与容器内部的 `domjudge`、MariaDB 用户分开管理，容器内用户保留官方设置。

版本：MariaDB 11.4、domserver/judgehost 9.0.1；当前来宾 Docker 26.1.5、Compose 2.26.1。镜像ID、digest、实际启动参数见[本批清单](../__EVIDENCE__/manifest.json)。执行并发按实际judgedaemon和CPU绑定统计，不能只按VM的vCPU总数统计。

## 2. 文件、源码和介质

| 材料 | 保存与使用方式 |
| --- | --- |
| `domjudge/upstream/domjudge-9.0.1.tar.gz`、官方校验文件 | 完整官方发行包保留，并设置了仅针对该文件的Git跟踪例外，方便提交后clone复原。 |
| `domjudge/upstream/domjudge-9.0.1/` | 原样展开源码，包含上游许可证、依赖和测试文件；本机展开目录不入Git。 |
| `assets/contests/` | 全部原材料保留，只读使用；转换器不覆盖或删除题包、源码、题面及元数据。新clone需按[资料索引](../assets/contests/codeforces_archives.md)准备已有忽略规则排除的原始压缩包。 |
| `domjudge/compose/`、`deploy/`、`adapters/` | 节点配置、启动单元和数据适配工具随源码提交。 |
| 镜像离线包、私有凭据、VM磁盘和运行数据 | 单独保留在工作目录、来宾及持久卷；部署介质另行复制，不放入Git。 |

**准备机：在仓库根目录运行。**

```bash
python3 domjudge/fetch_upstream.py
python3 domjudge/fetch_upstream.py --verify
```

发行包SHA-256为 `3d46b31c296581833ac9f8e9b249d929fc28710e834b1cec68723791a2dceb97`。脚本核验完整包及19,336个普通源码文件；其他目录和链接按原发行包保留。NTFS无法表示上游的特殊测试文件名时，脚本在Linux文件系统中展开，再建立本机目录链接；新clone在Linux/WSL重新运行即可。

**联网准备机：准备固定版本镜像。** 下列命令可整块运行，离线包写入已被Git忽略的work目录。

```bash
mkdir -p work/domjudge/images
docker pull --platform linux/amd64 mariadb:11.4
docker pull --platform linux/amd64 domjudge/domserver:9.0.1
docker pull --platform linux/amd64 domjudge/judgehost:9.0.1
docker save -o work/domjudge/images/server.tar mariadb:11.4 domjudge/domserver:9.0.1
docker save -o work/domjudge/images/judgehost.tar domjudge/judgehost:9.0.1
sha256sum work/domjudge/images/*.tar
```

记录实际镜像digest并与本轮清单核对。将server包复制给domserver，将judgehost包复制给每台判题机；在各自来宾内执行 `sudo docker load -i <离线包路径>`。新构建的同名tag应单独登记和验证。

## 3. 来宾准备

先准备一台domserver和至少一台judgehost，保证HTTP可达、地址不冲突，管理员能够操作Docker和cgroup v2。当前两台已经准备完毕；重用当前环境从第4节的检查命令开始。

新机器建议从干净模板冷克隆。先正常关闭源VM，再用 `virt-clone` 创建不同的域名、UUID、MAC和独立磁盘；目标名称和磁盘已存在时先核对，保留原盘。克隆后先单独启动新机，在其root控制台完成：

1. 设置独立主机名、同名登录账号和家目录；改登录名时保留原UID与文件。原用户的会话退出后再改名，同步 `/etc/hosts`。
2. 备份并重新生成machine-id和SSH主机密钥，避免复制原机身份。确认新旧MAC不同，再同时启动。
3. 通过DHCP保留或经核对的静态配置固定地址。当前两台地址已按MAC保留。

**各Debian 13来宾的管理员shell：**

```bash
apt-get update
apt-get install -y docker.io docker-compose ca-certificates curl sudo
systemctl enable --now docker
docker version
docker compose version
stat -fc %T /sys/fs/cgroup
```

最后一条应显示cgroup v2文件系统。将该机的同名登录用户加入docker/sudo组后重新登录。若APT只配置了安装光盘源，先备份原配置，停用失效的cdrom条目，配置对应Debian版本的官方签名软件源，再安装依赖。

## 4. 安装节点配置

将下列文件复制到对应来宾。各节点均使用 `/etc/domjudge/`，凭据文件权限为0600。

| 来宾 | 项目中的文件 | 来宾内位置 |
| --- | --- | --- |
| domserver | [compose/server.yml](compose/server.yml) | `/etc/domjudge/server.yml` |
| 每台judgehost | [compose/judgehost.yml](compose/judgehost.yml) | `/etc/domjudge/judgehost.yml` |
| 所有节点 | [deploy/wait_ready.py](deploy/wait_ready.py) | `/etc/domjudge/wait_ready.py` |
| 所有节点 | [deploy/domjudge-compose.service](deploy/domjudge-compose.service) | `/etc/systemd/system/domjudge-compose.service` |

在每台来宾的 `/etc/domjudge/compose.yml` 建立链接，指向该机的server.yml或judgehost.yml。以下是node.env模板，尖括号处由管理员填写；已有私有文件继续保留使用。

**domserver 的 node.env：**

```dotenv
DJ_CONTROL_IP=<domserver实际地址>
MYSQL_PASSWORD=<数据库应用密码>
MYSQL_ROOT_PASSWORD=<数据库管理密码>
DJ_BIND_IP=<与DJ_CONTROL_IP相同的本机地址>
DJ_READY_URL=http://<domserver实际地址>:12345/
DJ_READY_TIMEOUT=180
```

**每台 judgehost 的 node.env：**

```dotenv
DJ_CONTROL_IP=<domserver实际地址>
DJ_JUDGEHOST_NAME=<本节点唯一主机名>
DJ_CPU=<本机在线CPU编号>
JUDGEDAEMON_USERNAME=<具备judgehost角色的API账号>
JUDGEDAEMON_PASSWORD=<该API账号密码>
DJ_WAIT_URL=http://<domserver实际地址>:12345/
DJ_READY_TIMEOUT=180
```

当前第一台的DJ_JUDGEHOST_NAME和API账号均为 `judgehost`，DJ_CPU为0，注册名为 `judgehost-0`。其他机器可以各用自己的CPU 0；节点身份由唯一主机名与daemon编号共同确定。先在Jury创建/核对判题服务账号，再把对应凭据写入该节点的私有env。

**新判题卷首次使用或从备份迁入时：在该judgehost管理员shell执行一次。** 先确认没有在途任务；已有数据先备份。此操作只调整卷内属主，不改文件内容。

```bash
cd /etc/domjudge
docker compose --env-file node.env -f compose.yml run --rm --no-deps --user root --entrypoint sh judgehost -c \
  'chown -hR domjudge:domjudge /opt/domjudge/judgehost/judgings'
```

容器内domjudge的UID由镜像解析，不能直接使用VM登录用户的UID。本次分别是1001和1000。

## 5. 启动、登录和重启

**先在domserver执行，再在每台judgehost执行：**

```bash
cd /etc/domjudge
chmod 600 node.env
docker compose --env-file node.env -f compose.yml config --quiet
systemctl daemon-reload
systemctl enable --now domjudge-compose.service
systemctl status domjudge-compose.service --no-pager
docker compose --env-file node.env -f compose.yml ps
```

启动单元等待网络就绪：domserver等本机绑定地址出现，再启动MariaDB/Web并检查页面；judgehost等服务器可访问再启动。日常重启用 `systemctl restart domjudge-compose.service`，停止用 `systemctl stop domjudge-compose.service`，保留容器卷和数据。

首次新部署的默认Web账号为admin，可在domserver容器内读取 `etc/initial_admin_password.secret`。本次另建了同名管理员domserver。已有数据库重建容器后，初始密码文件不一定反映数据库中的当前密码；需要时使用官方 `dj_console domjudge:reset-user-password` 重置指定账号。

在Jury中检查：真实judgehost已启用且持续报到；默认禁用的example节点不计入实际节点数。创建独立实验比赛，赛窗覆盖投递、排空和检查；提交账号关联队伍，只读采集账号授予api_reader。全点评测使用 `lazy_eval_results=2`，开启 `enable_parallel_judging`，关闭 `verification_required`。

MariaDB数据、domserver配置、judgehost工作数据分别位于命名持久卷中。迁移旧容器时先备份配置/工作目录，再迁入卷并核对权限；本次旧目录备份保留于来宾 `/var/lib/domjudge/backups/`。不要用清空卷或重新初始化数据库来代替故障定位。

## 6. 题包、语言与部署验收

仅需检查基础安装时，可先用示例题提交一份正确、一份错误程序。进行本项目CF991验收时，在**准备机仓库根目录**生成资料，原始assets保持只读：

```bash
uv run python -m domjudge.adapters.package_cf991 assets/contests/codeforces991 --output work/domjudge/packages
uv run python -m domjudge.adapters.languages --output work/domjudge/languages
```

生成器复用AlgoOS完整性检查，A–F分别为76、61、69、72、61、222点。普通比较器复用项目代码，F复用原checker并适配42/43退出码。语言目录含七种独立方言的脚本和bootstrap.sql；仅对新实验库执行一次该SQL，再上传编译脚本，避免与已有ID冲突。

将生成的语言目录复制到domserver后，管理员可用下列方式导入初始语言行和三个实验配置项：

```bash
cd /etc/domjudge
docker compose --env-file node.env -f compose.yml exec -T mariadb sh -c \
  'exec mariadb --user=root --password="$MARIADB_ROOT_PASSWORD" domjudge' < /path/to/languages/bootstrap.sql
```

准备私有 `work/domjudge/access.json`，初始包含admin_user和admin_password。首次空实验库用下面的配置入口建立比赛、关联提交/采集账号并导入六题；已有本次环境使用 `--verify-only` 检查，保留原题包与记录。比赛过期时先在Jury核对和调整赛窗，后续正式轮按独立目录保存记录。

```bash
uv run python -m domjudge.adapters.configure --api http://<domserver地址>:12345 \
  --contest <实验比赛ID> --packages work/domjudge/packages --languages work/domjudge/languages \
  --credentials-file work/domjudge/access.json --output work/domjudge/setup-check.json
```

完整小批验证（生成新的结果目录；中断后用原目录加 `--resume`）：

```bash
uv run python tests/scenarios/verify_domjudge.py --api http://<domserver地址>:12345 \
  --contest <实验比赛ID> --credentials-file work/domjudge/access.json \
  --output work/domjudge/verify --actor "$USER"
```

回放入口为 `python -m domjudge.adapters.replay`，结果导出为 `python -m domjudge.adapters.export_results`，各自 `--help` 列出参数。回放默认10份预演、8个在途请求；提交/采集凭据从DOMJUDGE_SUBMIT_USER/PASSWORD、DOMJUDGE_READER_USER/PASSWORD环境变量读取。日志保留源码哈希、平台ID和逐点结果；发送结果不明时停止自动补投，先对账，避免重复提交。

部署通过应同时满足：Web可登录、每个预期节点持续报到并实际接单、判定符合预期、重启后旧提交可查询且新提交可完成。节点参与情况按实际运行记录核对，不能只数注册条目。

## 7. 增加judgehost节点

1. 从干净模板或已停机的判题VM冷克隆新机，保留原盘；设置新的域名、UUID、MAC、machine-id和SSH主机密钥。系统主机名与登录名按约定同名，例如judgehost-02。
2. 登记新机IP、vCPU、内存、实际CPU编号和预期daemon数。不同VM可各用CPU 0；同一VM多个daemon则需要不同编号和CPU配置。不要直接复制多个同名、同daemon编号的容器。
3. 导入同版本judgehost镜像，复制同一worker模板、wait_ready和启动单元；填写本机私有env。必要时创建同名的DOMjudge判题服务账号。**domserver及数据库保持原实例。**
4. 初始化/核对判题卷权限，启动domjudge-compose.service。在Jury启用新节点，确认独立名称和最近报到时间。
5. 投递足够的多点任务，在只读数据库统计中确认每个预期节点都有实际完成的run；再验证新增节点重启后的恢复。旧节点和历史记录继续保留。

DOMjudge 9.0.1的API逐点结果不包含节点名时，可在domserver管理员shell中执行经本批验证的只读查询；替换比赛ID后使用：

```sql
SELECT h.hostname, COUNT(*) AS completed_valid_runs
FROM judging_run r
JOIN judgetask t ON t.judgetaskid = r.judgetaskid
JOIN judgehost h ON h.judgehostid = t.judgehostid
JOIN judging j ON j.judgingid = r.judgingid
JOIN submission s ON s.submitid = j.submitid
JOIN contest c ON c.cid = s.cid
WHERE c.externalid = '<实验比赛ID>' AND j.valid = 1 AND r.endtime IS NOT NULL
GROUP BY h.hostname;
```

当前N=1返回judgehost-0的实际接单统计。N>1的扩容与逐节点接单证据在第一次实际扩容后补入同类清单。正式性能比较再冻结总CPU/RAM、有效daemon数、工具链、客户端位置和缓存初态，按[实验手册](benchmark.md)执行。

## 8. 本次解决的问题与保留待办

| 现象 | 处理 |
| --- | --- |
| 原始源码在NTFS解压遇到非法测试文件名 | 保留完整发行包，Linux文件系统原样展开，本机链接由脚本重建。 |
| APT只剩安装光盘源 | 备份原文件，配置对应Debian版本的官方签名源。 |
| 初始化题目时MySQL server has gone away | MariaDB固定max_allowed_packet=512M，数据卷保留。 |
| 编译脚本build不是可执行文件 | ZIP显式保存Unix执行位，覆盖根目录build/run。 |
| F特判build对只读run执行chmod失败 | build先生成自己的包装脚本，再设置执行位；源码与参考答案保留。 |
| VM开机后Web容器Exited(128)，地址尚未分配 | systemd等待绑定地址和服务依赖，再启动Compose。 |
| 工作卷迁移后mkdir/chmod权限不足 | 备份后按镜像内domjudge用户修正卷内UID/GID，保持文件内容不变。 |

本批真实验收：31份功能提交中30项预期结果通过，另保留1项内存分配边界观察（原生RTE/统一RE）；七种方言正反探针通过，CF991六题各一份归档AC。10份源码回放全部AC、760个实际点，客户端恢复未重复投递。数据库内561点的SHA-256与原材料一致。__REBOOT_STATUS__

后续保留：N>1扩容实测、进一步区分内存分配失败与真实OOM、编译/内存/输出边界在两系统间的等价核对，以及正式100/300轨迹和配对重复实验。当前验证用于形成部署方案。

证据集中在[本批目录](../__EVIDENCE__/manifest.json)。旧WSL/三机原稿和六机实验设想继续保留；当前执行入口统一看本文。官方参考：[domserver安装](https://www.domjudge.org/docs/manual/9.0/install-domserver.html)、[judgehost安装](https://www.domjudge.org/docs/manual/9.0/install-judgehost.html)、[题包格式](https://www.domjudge.org/docs/manual/9.0/problem-format.html)；版本参数以本地9.0.1发行包及本批清单为准。
'''
document = document.replace("__EVIDENCE__", evidence)
(stage / "domjudge/deployment.md").write_text(document)

readme = stage / "domjudge/README.md"
text = readme.read_text().replace("# DOMjudge 对照组\n", "# DOMjudge 对照组\n\n"
    "> 2026-12-11更新：当前以形成可复现的部署方案为主，入口见[domserver + N个judgehost部署指南](deployment.md)。N=1已完成实际部署和功能验证，N>1按指南扩容后补验收；下方历史记录保留。\n", 1)
text += "\n## 当前交付入口（2026-12-11）\n\n- 先读[部署指南](deployment.md)：节点准备、源码/镜像、私有配置、自启动、扩容、检查与实际排障。\n- [完整官方源码](upstream/README.md)保留发行包和校验值，clone后运行fetch_upstream.py恢复展开目录。\n- 适配器位于adapters/；完整小批入口为tests/scenarios/verify_domjudge.py。原始assets/contests只读使用，所有材料保留。\n- [本批证据](../" + evidence + "/manifest.json)记录真实执行结果。正式跨系统配对实验继续按benchmark.md安排。\n"
readme.write_text(text)

plan = stage / "domjudge/configuration-plan.md"
text = plan.read_text().replace("# DOMjudge 9.0.1 对照组配置与代码适配方案\n", "# DOMjudge 9.0.1 对照组配置与代码适配方案\n\n"
    "> 2026-12-11执行更新：本次主要产出为[通用部署指南](deployment.md)，按1个domserver + N个judgehost组织，当前实测N=1。原六机对照设想与待实施原文保留；当前进度见文末。\n", 1)
text += "\n## 2026-12-11 实施记录\n\n| 项目 | 实际状态 |\n| --- | --- |\n| 固定官方9.0.1源码与介质 | 完整发行包、官方校验值、原样源码已保留；提供clone恢复脚本。 |\n| 部署与自启动方案 | domserver + N个judgehost模板与启动单元已整理，N=1实际部署；后续按独立主机名、IP与daemon编号扩容。 |\n| CF991与语言适配 | 六题561点逐字节核对并导入；普通/F校验器、七种方言配置已实现并验证。 |\n| 回放与导出工具 | 已实现，10份实际回放/760点通过；重启客户端不重复提交、只读导出通过。 |\n| 部署Markdown | 已整理实际步骤、数据保留、扩容、验收与已解决问题，详见deployment.md。 |\n| 后续 | N>1实际扩容、资源/工具链等价核对、完整边界矩阵及正式配对重复实验保留待做。 |\n\n原材料和历史记录保留，未提交或推送Git。本次只按实际结果登记，源码内核与官方调度未修改。\n"
plan.write_text(text)
print("Wrote primary N-judgehost deployment guide and concise updates in existing entry documents")
