# DOMjudge 对照 VM

在 KVM 上用 Debian 13 + 官方 Docker 镜像部署 DOMjudge 9.0.1，作为 AlgoOS 的成熟系统对照。完整背景、验证边界和实测结果见 [docs/operations/domjudge_vm.md](../../docs/operations/domjudge_vm.md)。

## 文件

- `debian-preseed.cfg`：Debian 13 自动安装模板；使用前替换密码与 SSH 公钥占位符。
- `create-vm.sh`：从 Debian DVD 提取稳定内核/initrd、注入 preseed、创建 `domjudge-vm`。
- `switch-to-disk-boot.sh`：安装完成关机后，删除安装器内核/initrd，改为硬盘启动。
- `docker-compose.yml`：MariaDB + domserver + judgehost，版本固定为 9.0.1。
- `.env.example`：Compose 凭据模板，复制为 `.env` 后填写。

## 快速步骤

```bash
# 1. 准备 preseed（替换占位符，不要提交真实密码/私钥）
#    关键项：apt-cdrom-setup 的 set-next=false、user-default-groups 含 sudo、
#    grub-installer/bootdev=/dev/vda、debian-installer/exit/poweroff=true
cp deploy/domjudge/debian-preseed.cfg /tmp/domjudge-preseed.cfg
# 编辑 /tmp/domjudge-preseed.cfg

# 2. 创建 VM（宿主上执行）
sudo bash deploy/domjudge/create-vm.sh \
  --iso /path/to/debian-13.8.0-amd64-DVD-1.iso \
  --preseed /tmp/domjudge-preseed.cfg

# 3. 等安装器装完并自动关机，然后切换到硬盘启动
virsh domstate domjudge-vm          # 应为 shut off
sudo bash deploy/domjudge/switch-to-disk-boot.sh domjudge-vm
virsh net-dhcp-leases default       # 取得 VM IP
ssh -i <lab-key> domjudge@<VM_IP>

# 4. VM 内安装 Docker（需要网络或离线介质）
sudo sed -i '/^deb cdrom:/d' /etc/apt/sources.list
sudo apt-get update
sudo apt-get install -y docker.io docker-compose
sudo systemctl enable --now docker
sudo usermod -aG docker domjudge

# 5. 启动 MariaDB + domserver，读取 judgehost 密码，再启动 judgehost
mkdir -p ~/domjudge && cd ~/domjudge
cp /path/to/docker-compose.yml .
cp /path/to/.env.example .env
# 填写 MYSQL_ROOT_PASSWORD、MYSQL_PASSWORD
docker compose up -d mariadb domserver
docker exec domjudge-domserver-1 \
  cat /opt/domjudge/domserver/etc/restapi.secret
# 把最后一列密码填入 .env 的 JUDGEDAEMON_PASSWORD
docker compose up -d judgehost

# 6. 健康检查
docker compose ps
docker compose logs --tail=50 judgehost
curl -I http://127.0.0.1:12345/
```

## 注意

- 只使用 REST API/DB/judgehost，不使用 Web 提交页或榜单。
- `apt-setup/another` 不是真实 preseed 键；跳过“Scan extra installation media?”必须用 `d-i apt-cdrom-setup apt-setup/cdrom/set-next boolean false`。
- `restapi.secret`、`initial_admin_password.secret` 和 `.env` 留在 VM 内，不要提交。
- 与 AlgoOS 对照时使用同一台/同规格 VM、同一题包、同一编译参数、同一时限与 validator，顺序运行。
- 当前状态、实测结果和待补项以 [部署文档](../../docs/operations/domjudge_vm.md) 为准。
