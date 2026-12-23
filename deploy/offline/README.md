# Debian 离线 KVM 部署手册

> 2026-12-06：本手册的单角色模板、配置盘与六机记录保留为部署基线。当前多职责接入先生成v2职责方案、逐机运行包与control名册，再使用install_role_runtime入口；命令和新旧消费者切换顺序见[planning用法](../../planning/README.md)。新职责方案尚未迁入六机，现有克隆流程不自动完成此次切换。

整套集群只安装一次 Debian。先装通用机 `initial`，由它分别制作五种关机角色模板，再由模板复制正式节点。宿主负责虚拟化、磁盘、只读介质、网桥与串口。数据服务、API、编译、评测、特判和实验回放全部在来宾中运行。以下命令供部署时执行，宿主示例使用有权连接 `qemu:///system` 的账号。

## 1. 确定实例和资源预算

| 从 initial 派生的模板 | 正式域 | 静态 IPv4（均为 /16） | 每实例 vCPU / 内存 | 模板专有内容 |
|---|---|---|---|---|
| control-v1 | control | 10.77.0.10 | 2 / 3 GiB | API、控制面、数据库迁移、规划器、回放器、编译题目 checker 用的 g++ |
| data-v1 | data | 10.77.0.20 | 2 / 6 GiB | 容器引擎、Compose、四个服务镜像 |
| compile-v1 | compile-01 | 10.77.1.1 | 2 / 3 GiB | 编译 Agent、Worker、支持所选 C/C++ 标准的 gcc、g++ 及头文件 |
| eval-v1 | eval-01、eval-02 | 10.77.2.1、10.77.2.2 | 各 2 / 3 GiB | 评测 Agent、Worker、沙箱及选手程序运行库 |
| special-v1 | special-01 | 10.77.3.1 | 1 / 2 GiB | 特判 Agent、Worker、checker 运行环境 |

六台正式机合计 **11 vCPU、20 GiB 来宾内存**。制作完成的 initial 和角色模板保持关机。磁盘预算另计基础盘、五块模板盘、实例系统盘、data 数据盘、备份和运行时写入。40 GiB 是单块初始系统盘的虚拟容量，qcow2 的实际占用随写入增长。模板版本、固件、镜像哈希、实例资源和 slots 记入实验清单。[节点表](../inventory/nodes.example.yaml)

## 2. 安装通用机 initial

### 2.1 用宿主 VNC 安装

首次安装通过 QEMU 提供的虚拟显示器和键盘完成。即使 Debian 尚未安装，管理员也能从该显示器看到 UEFI 和 DVD 菜单。来宾可以全程没有网卡。管理员在服务器本机使用 VNC 客户端，或从工作站通过 SSH 隧道连接**宿主机**的回环地址。[libvirt 图形设备说明](https://libvirt.org/formatdomain.html#graphical-framebuffers)

以下为重新建机时使用的命令，前提是域名和磁盘路径均可用。当前已有同名域，若要并存试装，可同时更换域名与磁盘文件名。先确认宿主可用本地 VNC 客户端或允许 SSH 本地端口转发。

```bash
iso=/home/AlgoOS/assets/os/debian-13.8.0-amd64-DVD-1.iso
virt-install --connect qemu:///system --name initial \
  --virt-type kvm --machine q35 --cpu host-passthrough \
  --memory 2048 --vcpus 1 --os-variant debian13 \
  --disk path=/var/lib/libvirt/images/initial.qcow2,size=10,format=qcow2,bus=virtio \
  --cdrom "$iso" --boot uefi --network none \
  --graphics vnc,listen=127.0.0.1 --video vga \
  --console pty,target_type=serial --noautoconsole

virsh -c qemu:///system vncdisplay initial
```

另开一个宿主终端查询显示号。假设结果为 `127.0.0.1:2`，对应宿主 TCP 端口 5902（5900 加显示号）。宿主有桌面时，直接用 TigerVNC 的 `vncviewer 127.0.0.1::5902`。宿主只有 SSH 时，在有图形界面的工作站执行下面两条命令，隧道和查看器各用一个终端。将 `HOST_USER@HOST` 换成宿主登录地址，5902 按实际显示号换算。

```bash
ssh -N -L 127.0.0.1:15900:127.0.0.1:5902 HOST_USER@HOST
vncviewer 127.0.0.1::15900
```

从 DVD 菜单选择 Install，在虚拟屏幕完成最小系统安装、创建可登录账号，跳过网络镜像。保留 EFI 系统分区，为后续独立 NVRAM 克隆启用 GRUB 的 EFI 可移动介质路径安装选项。安装结束后从系统盘启动，回到 VNC 登录 Debian，确认 `/sys/firmware/efi` 与 `/boot/efi/EFI/BOOT/BOOTX64.EFI`。把实际机型、loader 和 Secure Boot 状态记入模板清单。

### 2.2 在 VNC 中启用串口，再从宿主验证

在 **VNC 中的 Debian 管理员 shell** 执行：

```bash
systemctl enable --now serial-getty@ttyS0.service
systemctl is-active serial-getty@ttyS0.service
```

保持 VNC 可用。在**宿主终端**执行 `virsh -c qemu:///system console initial`，按回车，看到 `login:` 后用安装时创建的账号登录，用 `tty` 确认为 `/dev/ttyS0`。按 Ctrl+] 退出。仅出现 `Connected to domain` 代表宿主已接入虚拟串口，还需看到提示并完成账号登录。

从来宾正常重启一次，再经串口完成同样的登录。两次均成功才封装 initial 并使用后文的纯串口角色模板。若重启后没有提示，从仍保留的 VNC 检查 `systemctl status serial-getty@ttyS0` 和 `journalctl -b -u serial-getty@ttyS0`。VNC 的自动分配端口可能在域重新启动后变化，重新查询显示号即可。

DVD-1 提供基础系统。另在匹配的 Debian amd64 准备环境制作只读项目盘，包含本地 APT 仓库和依赖、cloud-init、目标 Python、uv、锁定的 wheels、编译器与运行库、五种角色 release、容器镜像归档和校验清单。正式题包、选手源码及回放轨迹可单列数据介质。签名及 DVD 盘内包核对见[介质清单](../../docs/design/debian_offline_worker_pools.md#5-用-debian-dvd-从零离线安装)。

在 initial 装好共用工具、串口配置和 NoCloud 本地数据源。保持可恢复的串口管理员登录。角色服务的 `algoos` 系统账号与人的登录账号独立。若要求用户名与机器名相同，在正式实例首启后通过控制台创建同名人员账号并设置凭据；现有 Worker seed 只设置主机名和服务配置。

## 3. 由 initial 制作五类角色模板

1. 在 initial 内清理临时挂载和实例身份。使用已安装版本的 `cloud-init clean --logs --machine-id`，清除旧 SSH 主机密钥前先确认首启会重新生成。正常关机，核对域为 `shut off`，记录基础盘哈希。以后从关机基础盘派生。
2. 在 libvirt 可读写的存储目录下建立 `templates/`、`instances/`、`seeds/`。每种角色各做一次完整复制。以下以 eval 为例，目标路径须全新，光驱需要使用实际制好的角色项目盘。

   ```bash
   root=/var/lib/libvirt/images/algoos
   qemu-img convert -O qcow2 /var/lib/libvirt/images/initial.qcow2 "$root/templates/eval-v1.qcow2"
   virt-install --connect qemu:///system --name tpl-eval-v1 --import \
     --virt-type kvm --machine q35 --boot uefi --cpu host-passthrough \
     --memory 3072 --vcpus 2 --os-variant debian13 \
     --disk "path=$root/templates/eval-v1.qcow2,format=qcow2,bus=virtio" \
     --disk "path=$root/media/eval-release.iso,device=cdrom,readonly=on" \
     --network none --graphics none --console pty,target_type=serial
   ```

3. 在角色模板挂载项目盘，从 release 根执行 `sha256sum -c SHA256SUMS`，将其中 `algoos/` 安装到 `/opt/algoos/`。control 和三个 Worker 角色在来宾内创建 `algoos` 服务账号，以 uv 创建 `/opt/algoos/.venv`，从本地 wheelhouse 安装锁定依赖和项目 wheel。示例模板运行 `bash /opt/algoos/deploy/scripts/install_node.sh --install-only eval`；其他角色对应替换为 control、compile、special。data 模板从项目盘安装引擎、Compose 并用 `docker load` 导入镜像，数据卷在正式实例上创建。[角色发布包组装工具](stage_release.py)
4. 每个模板检查串口、角色程序及运行库。清理 cloud-init 首启状态、machine-id、旧 SSH host key、临时节点配置、凭据和 work/cache，确认无已启用的实例业务单元，然后正常关机。记录角色盘 SHA-256、release 和固件信息，将关机盘作为只读克隆来源。先用一块子盘和独立 NVRAM 实际启动一次，确认能找到 EFI 引导器、生成新身份并登入，再继续批量复制。更新时创建新版本母盘，保留仍有 overlay 引用的旧版本。

## 4. 建立内网并启动 data、control

宿主首次创建网络时执行以下命令。若已有同名网络，先用 `net-dumpxml algoos-lab` 核对定义，再按当前状态启动。

```bash
virsh -c qemu:///system net-define deploy/offline/network.xml
virsh -c qemu:///system net-start algoos-lab
virsh -c qemu:///system net-autostart algoos-lab
virsh -c qemu:///system net-info algoos-lab
```

`algoos-lab` 是 libvirt 网络名，`virbr-alab` 是宿主二层桥。正式域各接一张 `--network network=algoos-lab,model=virtio` 网卡，静态配置表中地址，无 DHCP、网关和公网 DNS。eval 发往 data 的帧经 virtio 网卡、宿主 tap、网桥、data 的 tap 到达 data 来宾。管理走串口，节点配置使用私网 IP 或来宾的静态 hosts 表。[网络定义](network.xml)

先建立 data，再建立 control。分别用 `qemu-img convert -O qcow2` 将关机角色盘复制为 `instances/data.qcow2`、`instances/control.qcow2`，按第 3 节导入命令使用正式域名、对应资源、实例盘和私网。移除模板示例中的 release 光驱，data 另挂一块新 virtio 数据盘。两台通过串口配置 hostname、静态地址和各自凭据。先用 `ip -br link` 和域 MAC 确认实际 virtio 接口，再配置静态地址。data 内同时存在 Docker 网桥，按接口顺序取第一张可能会选中 Docker 网桥。Worker 配置盘工具支持三个执行池。

- **data** 将独立数据盘持久挂载到 Docker 卷所在文件系统，记录 UUID，再初始化服务。本轮 12 GiB 数据盘未满足 JetStream 创建 8 GiB 流所需的剩余存储额度，扩至 24 GiB 后恢复。按镜像、PostgreSQL、MinIO 对象和 JetStream 预留共同估算数据盘。若使用 systemd 自动启动 Compose，应在网络和 Docker 就绪后启动，并确保数据盘先挂载。按角色配置填入私有的 `/etc/algoos/data.env`，指定 `ALGOOS_DATA_BIND=10.77.0.20`、已载入的镜像标签及凭据。运行 `docker compose --env-file /etc/algoos/data.env -f /opt/algoos/nodes/data/deploy/compose.yml up -d --pull never`。核对 PostgreSQL、Redis、NATS、MinIO 都在 data 实例内监听授权的私网地址，按客户端来源限制端口。[data 配置](../../nodes/data/deploy/compose.yml)
- **control** 写入 `/etc/algoos/algoos.env`，将 DB、Redis、NATS 和 S3 端点指向 data 私网 IP，配置对应凭据和题包路径。运行 `bash /opt/algoos/deploy/scripts/install_node.sh control`，检查两个 unit、数据库迁移和 API 的 `/healthz`。从 control 的配置环境运行 `/opt/algoos/.venv/bin/algoos doctor`，确认四项服务可达，再导入题包。

## 5. 从同一角色模板复制 Worker

每个 Worker 独占系统盘、域 UUID、NVRAM、MAC、IP、node_id 和一张 NoCloud seed。准备机为每个实例准备私有 env，并生成 ISO 与配套 JSON。下面两次制盘分别使用各自凭据，产物安全转交到宿主的 `seeds/`。

```bash
for i in 1 2; do
  printf -v node 'eval-%02d' "$i"
  uv run python deploy/offline/make_seed.py eval "$i" --slots 2 \
    --instance-id "$node-v1-001" --env "/private/$node.env" --output "$node-seed.iso"
done
bash deploy/offline/clone-workers.sh eval 2 full
```

最后一行在宿主仓库根目录执行，只预览名称、地址和路径。数量 2 表示目标编号 01 至 02。**当前批量脚本的实际导入命令未传入 `--machine q35 --boot uefi`。按本手册制作的 UEFI 模板，应使用下面的显式导入命令。** 以下宿主示例为单台 eval-01，假定域名与磁盘路径均空闲、网络已启动，两个 seed 文件已交付。只对全新目标执行复制。

```bash
set -e
root=/var/lib/libvirt/images/algoos
node=eval-01
mac=52:54:00:77:02:01
disk="$root/instances/$node.qcow2"
seed="$root/seeds/$node-seed.iso"
slots=$(python3 deploy/offline/verify_clone.py "$node" "$mac" 10.77.2.1/16 "$seed" "$disk")
test ! -e "$disk"
qemu-img convert -O qcow2 "$root/templates/eval-v1.qcow2" "$disk"
virt-install --connect qemu:///system --name "$node" --import \
  --virt-type kvm --machine q35 --boot uefi --cpu host-passthrough \
  --vcpus "$slots" --memory 3072 --os-variant debian13 \
  --disk "path=$disk,format=qcow2,bus=virtio" \
  --disk "path=$seed,device=cdrom,readonly=on" \
  --network "network=algoos-lab,model=virtio,mac=$mac" \
  --graphics none --console pty,target_type=serial --noautoconsole
```

第二台改为 `eval-02`、`10.77.2.2/16`、`52:54:00:77:02:02`。compile 和 special 的角色字节分别为 01、03。特殊池首台按清单给 1 slot、2048 MiB。seed 首启写入节点 JSON 和 env，安装器按同一 slots 启动原生 Worker 与 Agent。每台通过串口检查 `cloud-init status --wait`、`ip -br addr`、IPv4/IPv6 默认路由、两个 unit 和节点 ID，再从 control 确认心跳。

扩到 4、8 台时，先让批量脚本的导入和已有域校验对齐上述机型、固件和独立 NVRAM，再使用其 `--apply` 路径。每轮先试一台，随后每批 2～4 台并等待心跳；中断留下的盘先核对归属再恢复。正式性能比较统一采用 full 完整盘。演示可将建盘步骤换为 `qemu-img create -f qcow2 -F qcow2 -b "$root/templates/eval-v1.qcow2" "$disk"`，每台各自写 overlay，母盘路径和内容必须稳定。两种方式均记录缓存预热条件。

## 6. 集群交付与实验验收

1. 在宿主导出网络和六个域的 XML，核对一域一业务网卡、不同的系统盘与 NVRAM；在各来宾核对地址、machine-id 和路由。模板全部关机后，六台业务机应可独立重启。
2. 从 control 提交一份指定标准的 C 程序、一份 C++ 程序和一份特判题。记录 file_id，查终态、编译节点、执行测试点的节点和特判结果。确认 data 中有对应数据库记录与源码对象，重启 data 后再查同一 file_id。确认 eval-01、eval-02 各实际执行过任务。
3. 固定 VM 数量、vCPU、slots、磁盘模式、题包、C/C++ 标准及同一真实提交轨迹，再比较在线调度和贪心／退火离线规划。记录两台 eval 的实际吞吐、节点间带宽与延迟作为规划输入。DOMjudge 对照使用相同宿主上的等额来宾资源，分轮运行；分别归档资源、冷／热缓存条件、吞吐、排队时间和判定差异。[实验矩阵与比赛数据](../../docs/design/debian_offline_worker_pools.md#7-用真实提交验收架构扩容和规划)

以离线首启、重启持久性、跨机提交和运行记录作为新六机方案的验收依据。历史四机部署及本地集成测试分别保留原有结论。
