import json
import os
import socket
import subprocess
from pathlib import Path

assert os.getuid() == 0
assert socket.gethostname() in {"judgehost", "domserver"}
for file in [Path("/etc/apt/sources.list"), *Path("/etc/apt/sources.list.d").glob("*.list")]:
    if file.is_file() and "cdrom:" in file.read_text():
        previous = file.with_name(file.name + ".algoos-before")
        if not previous.exists():
            previous.write_bytes(file.read_bytes())
        file.write_text("\n".join("# " + line if "cdrom:" in line and not line.lstrip().startswith("#") else line
                                  for line in file.read_text().splitlines()) + "\n")
sources = Path("/etc/apt/sources.list.d/algoos-domjudge.sources")
sources.write_text("Types: deb\nURIs: http://deb.debian.org/debian\nSuites: trixie trixie-updates\nComponents: main\nSigned-By: /usr/share/keyrings/debian-archive-keyring.gpg\n\nTypes: deb\nURIs: http://security.debian.org/debian-security\nSuites: trixie-security\nComponents: main\nSigned-By: /usr/share/keyrings/debian-archive-keyring.gpg\n")
log = Path("/var/log/algoos-domjudge-bootstrap.log")
env = os.environ.copy()
env["DEBIAN_FRONTEND"] = "noninteractive"
commands = [
    ["apt-get", "update", "-o", "Acquire::Retries=2", "-o", "Acquire::http::Timeout=20"],
    ["apt-get", "install", "-y", "docker.io", "docker-compose", "ca-certificates", "curl", "sudo"],
    ["systemctl", "enable", "--now", "docker"],
]
with log.open("a") as out:
    for command in commands:
        result = subprocess.run(command, env=env, stdout=out, stderr=subprocess.STDOUT, timeout=420)
        if result.returncode:
            print(log.read_text()[-3000:])
            raise SystemExit(result.returncode)
        print("Completed:", command[0:2], flush=True)
user = "domserver" if socket.gethostname() == "domserver" else "hostjudge"
subprocess.run(["usermod", "-aG", "docker,sudo", user], check=True)
version = subprocess.check_output(["docker", "--version"], text=True).strip()
compose = subprocess.check_output(["docker", "compose", "version"], text=True).strip()
print(json.dumps({"hostname": socket.gethostname(), "docker": version, "compose": compose}))
