import json
import os
import socket
import subprocess
from datetime import UTC, datetime
from pathlib import Path

role = socket.gethostname()
assert os.getuid() == 0 and role in {"domserver", "judgehost"}
server = role == "domserver"
container = "dj-baseline-domserver-1" if server else "dj-worker-judgehost-1"
volume = "dj-baseline_domserver-config" if server else "dj-worker_judgehost-state"
source = "/opt/domjudge/domserver/etc" if server else "/opt/domjudge/judgehost/judgings"
image = "domjudge/domserver:9.0.1" if server else "domjudge/judgehost:9.0.1"
backup = Path("/var/lib/domjudge/backups") / (datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + "_" + role)
backup.mkdir(mode=0o700, parents=True)
log = (backup / "migration.log").open("w")


def run(command):
    subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, check=True, timeout=240)


run(["docker", "stop", container])
run(["docker", "cp", "-a", container + ":" + source, str(backup / "preserved")])
exists = subprocess.run(["docker", "volume", "inspect", volume], stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL).returncode == 0
assert not exists, "A target volume already exists; inspect preserved data before resuming"
run(["docker", "volume", "create", volume])
run(["docker", "run", "--rm", "--pull=never", "--network", "none", "--entrypoint", "/bin/sh",
     "-v", volume + ":/target", "-v", str(backup / "preserved") + ":/source:ro", image,
     "-c", "cp -a /source/. /target/"])
root = Path("/etc/domjudge")
yaml = root / ("server.yml" if server else "judgehost.yml")
(backup / yaml.name).write_bytes(yaml.read_bytes())
yaml.write_text(SERVER if server else WORKER)
link = root / "compose.yml"
assert not link.exists() and not link.is_symlink()
link.symlink_to(yaml.name)
environment = root / "node.env"
(backup / "node.env").write_bytes(environment.read_bytes())
(backup / "node.env").chmod(0o600)
extra = {"DJ_READY_TIMEOUT": "180"}
if server:
    extra.update(DJ_BIND_IP="192.168.122.168", DJ_READY_URL="http://192.168.122.168:12345/")
else:
    extra["DJ_WAIT_URL"] = "http://192.168.122.168:12345/"
environment.write_text(environment.read_text().rstrip() + "\n" + "\n".join(k+"="+v for k,v in extra.items())+"\n")
environment.chmod(0o600)
(root / "wait_ready.py").write_text(WAITER)
unit = Path("/etc/systemd/system/domjudge-compose.service")
assert not unit.exists()
unit.write_text(UNIT)
run(["systemctl", "daemon-reload"])
run(["systemctl", "enable", "--now", "domjudge-compose.service"])
log.close()
print(json.dumps({"role": role, "backup": str(backup), "persistent_volume": volume,
                  "systemd_active": subprocess.check_output(["systemctl", "is-active", "domjudge-compose.service"],
                                                            text=True).strip()}))
