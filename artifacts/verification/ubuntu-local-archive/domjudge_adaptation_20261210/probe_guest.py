import json
import os
import shutil
import socket
import subprocess
from pathlib import Path

result = {"hostname": socket.gethostname(), "uid": os.getuid(), "cpu_count": os.cpu_count(),
          "os_release": Path("/etc/os-release").read_text(),
          "tools": {x: shutil.which(x) for x in ("docker", "curl", "g++", "gcc", "ip", "systemctl")},
          "disk": list(shutil.disk_usage("/"))}
result["addresses"] = subprocess.run(["ip", "-j", "address"], capture_output=True, text=True).stdout
result["docker_installed"] = Path("/var/lib/docker").exists()
print(json.dumps(result, ensure_ascii=False, indent=2))
