# DOMjudge 对照虚拟机部署（Debian 13 / KVM）

> 日期：2026-12-04  
> 目标：在 KVM 虚拟机上按 DOMjudge 官方 Docker 方式部署 9.0.1，作为 AlgoOS 的成熟工程对照。  
> 状态：已完成一次可复现部署；AC/CE 判定通过。实测环境与结果见第 7 节。  
> 关系：AlgoOS 的 Debian 离线路径见 [AlgoOS 集群部署](https://github.com/Robert-sudo531/AlgoOS/blob/Maybe-Final/docs/operations/cluster_deployment.md) 与 [AlgoOS Debian 离线部署](https://github.com/Robert-sudo531/AlgoOS/blob/Maybe-Final/deploy/offline/README.md)；本文件只覆盖 DOMjudge 对照 VM。

---

## 1. 目标与边界

- 用 **同一台宿主、同一套虚拟硬件配额**部署 DOMjudge；AlgoOS 与 DOMjudge 顺序运行，不并行。
- DOMjudge 只使用 **后端**：`domserver` 的 REST API + MariaDB + `judgehost`；不使用 Web 提交页、榜单或队伍页面。
- DOMjudge 版本固定为 **9.0.1**；MariaDB 固定为 **11.4**；镜像 digest 写入实验环境清单。
- 本文件不比较判题正确性；只用于和 AlgoOS 对照端到端时间、吞吐和尾延迟。题包、编译器、时限、validator 和槽位数需要另外对齐。

## 2. 虚拟机规格与网络

| 项 | 值 |
| --- | --- |
| VM 名称 | `domjudge-vm` |
| vCPU / 内存 | 4 vCPU / 6 GiB |
| 磁盘 | 40 GiB qcow2 |
| 网络 | libvirt `default`，virtio，DHCP |
| Web/API 端口 | VM 内 `12345` → domserver 容器 `80` |
| 安装介质 | `debian-13.8.0-amd64-DVD-1.iso` |
| 登录 | 用户 `domjudge`，SSH 公钥；密码仅本地实验使用 |
| 实测地址 | `192.168.122.88`（本次 DHCP 租约，重新部署会变化） |

> 正式实验应把 AlgoOS 和 DOMjudge 放在**相同规格**的 VM 上，并记录 CPU 模型、内核、Docker 版本、镜像 digest 和磁盘缓存模式。

## 3. VM 安装

### 3.1 为什么不用 `virt-install --location`

`virt-install --location <dvd.iso>` 会把内核/initrd 解到 `/var/lib/libvirt/boot`，启动后删除临时文件；在 WSL 的 libvirt/QEMU 上实测会退回 SeaBIOS，安装器不启动。当前采用：

1. 从 ISO 提取稳定的 `vmlinuz` 和 `initrd.gz`；
2. 把 preseed 注入 initrd；
3. 用 `--boot kernel=...,initrd=...,kernel_args=...` 直接内核启动，同时把 ISO 作为 CD-ROM 挂载。

脚本见 [deploy/domjudge/create-vm.sh](../../deploy/domjudge/create-vm.sh)。preseed 模板见 [deploy/domjudge/debian-preseed.cfg](../../deploy/domjudge/debian-preseed.cfg)。

### 3.2 preseed 关键项

模板中的以下占位符必须替换，不要提交真实密码或私钥：

- `__ROOT_PASSWORD__`
- `__USER_PASSWORD__`
- `__SSH_PUBLIC_KEY__`

本次实际部署中被证明必需的键：

| 键 | 值 | 作用 |
| --- | --- | --- |
| `apt-cdrom-setup apt-setup/cdrom/set-first` | `true` | 扫描 DVD 作为软件源 |
| `apt-cdrom-setup apt-setup/cdrom/set-next` | `false` | **跳过“Scan extra installation media?”** |
| `apt-cdrom-setup apt-setup/cdrom/set-failed` | `false` | 扫描失败时不进入交互 |
| `passwd/user-default-groups` | `audio cdrom video sudo` | 把 `domjudge` 加入 `sudo` 组 |
| `grub-installer/bootdev` | `/dev/vda` | 无人值守安装 GRUB，避免“Configuring grub-pc”交互 |
| `debian-installer/exit/poweroff` | `true` | 安装完成后关机，便于切换到硬盘启动 |
| `pkgsel/run_tasksel` | `false` | 跳过 tasksel 交互 |
| `pkgsel/include` | `openssh-server sudo curl ca-certificates gnupg` | 首启即可 SSH 和装 Docker |

注意：`apt-setup/another` **不是真实模板**，写了也不会跳过“Scan extra installation media?”。必须使用 `apt-cdrom-setup` 作为 owner 前缀，见上表。

安装完成后 preseed 会让 VM 关机；用下面的脚本删除域定义中的安装器内核/initrd，再按硬盘启动：

```bash
sudo bash deploy/domjudge/switch-to-disk-boot.sh domjudge-vm
```

如果安装器仍然重启进入自身，说明域定义里还保留着 `<kernel>`/`<initrd>`；`switch-to-disk-boot.sh` 会删除它们，只保留 `<boot dev='hd'/>`。

> 本次实际安装时模板还没有 `exit/poweroff`，安装器重启时用一个串口看门狗执行了“销毁 + 按硬盘启动”；模板现在改为自动关机，`switch-to-disk-boot.sh` 是等价的显式步骤。首次运行时 `domjudge` 也还没有 sudo 组，后来在 root 下补了 `usermod -aG sudo domjudge`；模板已加入 `user-default-groups`。

### 3.3 创建 VM

```bash
sudo bash deploy/domjudge/create-vm.sh \
  --iso /path/to/debian-13.8.0-amd64-DVD-1.iso \
  --preseed /path/to/debian-preseed.cfg \
  --name domjudge-vm \
  --memory 6144 --vcpus 4 --disk 40G
```

脚本会：

1. `qemu-img create` 创建 40G 磁盘；
2. `isoinfo` 提取 `/install.amd/vmlinuz` 与 `/install.amd/initrd.gz`；
3. `cpio`/`gzip` 重新打包 initrd，加入 `/preseed.cfg`；
4. `virt-install` 直接内核启动，挂载 DVD 作为安装源；
5. 等待 DHCP 租约与 SSH。

### 3.4 安装后的检查

```bash
virsh list --all
virsh net-dhcp-leases default
ssh -i <lab-key> domjudge@<VM_IP> 'hostname; cat /etc/debian_version; uname -r'
```

Debian 13 的安装完全在来宾内完成；宿主只负责 KVM/QEMU、libvirt 和虚拟磁盘。

## 4. Debian 基础环境

在 VM 内执行：

```bash
sudo apt-get update
sudo apt-get install -y docker.io docker-compose
sudo systemctl enable --now docker
sudo usermod -aG docker domjudge
```

Debian 安装器写入的 `/etc/apt/sources.list` 仍包含 `deb cdrom:`，会让 `apt-get update` 报 `does not have a Release file`。安装 Docker 前删除该行：

```bash
sudo sed -i '/^deb cdrom:/d' /etc/apt/sources.list
```

配置 Docker 镜像加速（国内网络，可选；本次直连 Docker Hub 也可用）：

```bash
sudo mkdir -p /etc/docker
sudo tee /etc/docker/daemon.json >/dev/null <<'JSON'
{
  "registry-mirrors": [
    "https://docker.1ms.run",
    "https://docker.m.daocloud.io",
    "https://docker.xuanyuan.me"
  ]
}
JSON
sudo systemctl restart docker
docker run --rm hello-world
```

本次实测版本：Docker `26.1.5+dfsg1`，Docker Compose `2.26.1-4`。

> Debian DVD-1 本身没有 `docker.io`；如果 VM 不能访问外网，需要按[离线部署说明](https://github.com/Robert-sudo531/AlgoOS/blob/Maybe-Final/deploy/offline/README.md)准备项目盘或离线镜像归档。

## 5. DOMjudge 官方 Docker 部署

DOMjudge 官方说明使用 `domjudge/domserver`、`domjudge/judgehost` 和 MariaDB；本项目用 Compose 复现同一拓扑，版本固定为 9.0.1。

### 5.1 Compose

见 [deploy/domjudge/docker-compose.yml](../../deploy/domjudge/docker-compose.yml)。三个服务：

- `mariadb`：数据库，数据卷 `mariadb-data`；
- `domserver`：API/Web，端口 `12345:80`；
- `judgehost`：`privileged: true`、`cgroup: host`、挂载 `/sys/fs/cgroup`。

`judgehost` 使用 `DOMSERVER_BASEURL=http://domserver/`，与 domserver 在同一条 Compose 网络，不走宿主机端口。`cgroup: host` 等价于官方的 `--cgroupns=host`。

### 5.2 启动顺序

```bash
cd ~/domjudge
cp /path/to/deploy/domjudge/docker-compose.yml .
cp /path/to/deploy/domjudge/.env.example .env
# 填写 MYSQL_ROOT_PASSWORD、MYSQL_PASSWORD；JUDGEDAEMON_PASSWORD 先留空
docker compose up -d mariadb domserver

# 等待 domserver 初始化，读取 judgehost 密码
docker exec domjudge-domserver-1 cat /opt/domjudge/domserver/etc/restapi.secret
# 把输出中的密码写入 .env 的 JUDGEDAEMON_PASSWORD
docker compose up -d judgehost
```

`restapi.secret` 的格式是 `<ID> <API url> <user> <password>`；给 judgehost 用的是最后一列密码。管理员初始密码在：

```bash
docker exec domjudge-domserver-1 cat /opt/domjudge/domserver/etc/initial_admin_password.secret
```

这两个文件和 `.env` 都不要提交。

### 5.3 健康检查

```bash
docker compose ps
docker compose logs --tail=50 judgehost
curl -I http://127.0.0.1:12345/
```

本次实测：

- `domserver` 状态 `Up (healthy)`，`curl -I` 返回 `HTTP 302`（跳转登录页）；
- `judgehost` 日志出现 `Judge started on domjudge-judgehost-0 [DOMjudge/9.0.1]`、`Registering judgehost on endpoint default`、`No submissions in queue`。

### 5.4 初始账号

- 管理员 `admin`，初始密码在 `initial_admin_password.secret`。
- `judgehost` 用户密码来自 `restapi.secret`。
- 用 `domjudge:reset-user-password` 修改演示账号密码，不要使用默认值：

```bash
docker exec domjudge-domserver-1 \
  /opt/domjudge/domserver/webapp/bin/console domjudge:reset-user-password demo <new-password>
```

## 6. 与 AlgoOS 对照的最小验证

本次使用 DOMjudge 自带的 demo contest（短名 `demo`）和题目 `hello`（输出 `Hello world!`），只走 REST API，不用 Web 页面。

1. 用同一道题、同一份 AC 源码，在 DOMjudge 和 AlgoOS 各提交一次；确认两边都返回 AC。
2. 用编译错误源码确认 DOMjudge 返回 CE；与 AlgoOS 的 CE 分支对应。
3. 记录端到端时间（提交 → 最终判定）和纯评测时间（judging start/end）。
4. 记录 DOMjudge 版本、镜像 digest、MariaDB 版本、judgehost 数量、CPU/内存配额、编译器与编译参数、时限、validator。
5. 正式对照时，AlgoOS 和 DOMjudge 使用同一 VM 规格、同一题包、同一提交轨迹、同一槽位数，顺序运行；每配置至少 3 次重复，报告 p50/p95 和方差。

提交示例（队名 `demo`，密码用刚重置的值）：

```bash
curl -u demo:<password> \
  -F problem_id=hello -F language_id=cpp -F code=@ac.cpp \
  http://127.0.0.1:12345/api/v4/contests/demo/submissions

curl -u admin:<admin-password> \
  http://127.0.0.1:12345/api/v4/contests/demo/judgements
```

本次实测判定：

| 提交 | 代码 | 判定 | judging start → end | max run time |
| --- | --- | --- | --- | --- |
| 1 | 输出 `Hello world!` | `AC` | 18:41:50.851 → 18:41:54.363 | 0.003 s |
| 2 | 故意语法错误 | `CE` | 18:41:54.353 → 18:41:55.511 | — |

## 7. 本次记录

| 项 | 结果 |
| --- | --- |
| Debian 13 DVD 启动与 preseed | 已完成。修正 `apt-cdrom-setup` owner 前缀、`user-default-groups`、`grub-installer/bootdev` 后无人值守；本次首次运行还手动回答了 extra media 与 GRUB 设备两个对话框 |
| VM 获取 DHCP 与 SSH | 已完成。`192.168.122.88`，SSH 公钥登录 |
| Docker 安装与镜像加速 | 已完成。Docker `26.1.5+dfsg1`，Compose `2.26.1-4` |
| domserver 健康 | 已完成。`Up (healthy)`，HTTP 302 |
| judgehost 注册 | 已完成。`Judge started`，`No submissions in queue` |
| AC / CE 最小验证 | 已完成。submission 1 = `AC`，submission 2 = `CE` |
| 环境清单（CPU/内核/Docker/镜像 digest） | 已完成，见下表 |

环境清单：

| 项 | 值 |
| --- | --- |
| Guest OS | Debian 13.8 (trixie) |
| Kernel | `6.12.117+deb13-amd64` |
| vCPU / RAM / Disk | 4 / 6 GiB / 40 GiB |
| Docker | `26.1.5+dfsg1` |
| Docker Compose | `2.26.1-4` |
| domserver | `domjudge/domserver:9.0.1` @ `sha256:c238d249a4b8e2fe7e9e71c81f59c432a9f609bc2f14d24d34195a1790f5b41d` |
| judgehost | `domjudge/judgehost:9.0.1` @ `sha256:07700d1ed8173b89fa8049e334ff8d46d12b6c0b42b7e5104b77434c74e55707` |
| MariaDB | `mariadb:11.4` @ `sha256:221c31c85c2243416cd7067326bc803694243bcf1d1edd3e655bee3e3124a476` |

> digest 是本次拉取时的 `RepoDigest`；正式实验要在 manifest 中固定这些值，避免镜像漂移。

## 8. 常见问题

| 现象 | 处理 |
| --- | --- |
| VM 停在 SeaBIOS / `Booting from ROM` | 不要用 `--location` 的临时内核；用本文件的稳定内核/initrd 方案 |
| 安装器停在“Scan extra installation media?” | 用 `d-i apt-cdrom-setup apt-setup/cdrom/set-next boolean false`；`apt-setup/another` 不是真实键 |
| 安装器停在“Configuring grub-pc” | 加 `d-i grub-installer/bootdev string /dev/vda` |
| 安装完成重启又进入安装器 | 域定义里仍有 `<kernel>`/`<initrd>`；关机后运行 `switch-to-disk-boot.sh` |
| `domjudge is not in the sudoers file` | preseed 加 `d-i passwd/user-default-groups string audio cdrom video sudo`，或 root 下 `usermod -aG sudo domjudge` |
| `apt-get update` 报 `cdrom ... does not have a Release file` | 删除 `/etc/apt/sources.list` 中的 `deb cdrom:` 行 |
| 串口无输出但 VGA 停在 BIOS | 内核参数用了 `console=ttyS0`；从宿主 `/dev/pts` 读串口，或用 VNC 截图 |
| 安装后 SSH 不通 | 确认 `openssh-server` 已安装、SSH 公钥已写入、DHCP 租约是新系统的 IP |
| Docker 拉取超时 | 配置 `/etc/docker/daemon.json` 镜像；或按离线部署导入镜像归档 |
| judgehost 注册失败 | 检查 `DOMSERVER_BASEURL`、`JUDGEDAEMON_PASSWORD`、同一条 Compose 网络、cgroup 挂载 |
| `docker compose` 不存在 | Debian 源可能只提供 `docker-compose`；确认版本，必要时安装 Docker 官方 Compose 插件 |

## 9. 相关文件

- [deploy/domjudge/README.md](../../deploy/domjudge/README.md)
- [deploy/domjudge/create-vm.sh](../../deploy/domjudge/create-vm.sh)
- [deploy/domjudge/switch-to-disk-boot.sh](../../deploy/domjudge/switch-to-disk-boot.sh)
- [deploy/domjudge/debian-preseed.cfg](../../deploy/domjudge/debian-preseed.cfg)
- [deploy/domjudge/docker-compose.yml](../../deploy/domjudge/docker-compose.yml)
- [AlgoOS 集群部署](https://github.com/Robert-sudo531/AlgoOS/blob/Maybe-Final/docs/operations/cluster_deployment.md)
- [AlgoOS Debian 离线部署](https://github.com/Robert-sudo531/AlgoOS/blob/Maybe-Final/deploy/offline/README.md)
