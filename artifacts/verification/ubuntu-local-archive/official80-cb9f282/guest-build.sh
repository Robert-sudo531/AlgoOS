#!/bin/bash
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
printf '%s\n' 'deb https://mirrors.tuna.tsinghua.edu.cn/debian trixie main' > /etc/apt/sources.list
apt-get -o Acquire::Retries=3 update
apt-get install -y --no-install-recommends build-essential cmake ninja-build pkg-config libjson-c-dev libseccomp-dev python3-venv docker.io docker-compose curl rsync chrony iproute2 unzip cloud-init gcc g++
mkdir -p /opt/algoos /opt/preparation
tar -xzf /root/source-cb9f282.tar.gz -C /opt/algoos
python3 -m venv /opt/preparation
/opt/preparation/bin/pip install --disable-pip-version-check -i https://pypi.tuna.tsinghua.edu.cn/simple uv
install -m 0755 /opt/preparation/bin/uv /usr/local/bin/uv
cd /opt/algoos
uv sync --locked --no-dev
.venv/bin/python -c 'import algoos_control.adaptive, nats; from algoos_config import Settings; assert (Settings().migrations_dir / "006_dispatch_notifications.sql").is_file()'
uv build --wheel
unzip -l dist/*.whl | grep algoos_control/adaptive.py
cmake -S . -B build -G Ninja -DCMAKE_BUILD_TYPE=Release
cmake --build build -j 8
ctest --test-dir build --output-on-failure
getent passwd algoos >/dev/null || useradd -r -m -s /usr/sbin/nologin algoos
dpkg-query -W > /opt/preparation/packages.tsv
gcc --version > /opt/preparation/toolchain.txt
python3 --version >> /opt/preparation/toolchain.txt
systemctl disable --now docker.service docker.socket
touch /opt/preparation/complete
# Clones use a distinct NoCloud seed and receive new SSH host keys.
printf '%s\n' 'datasource_list: [ NoCloud ]' > /etc/cloud/cloud.cfg.d/90-algoos.cfg
if test -f /etc/network/interfaces.d/prep; then mv /etc/network/interfaces.d/prep /root/prep-network.saved; fi
cloud-init clean --logs --machine-id
