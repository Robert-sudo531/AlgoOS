import grp
import hashlib
import json
import os
import platform
import pwd
import shutil
import socket
import subprocess
from pathlib import Path

role=socket.gethostname()
assert role in {"domserver","judgehost"}
user=pwd.getpwuid(1000)
containers=[]
ids=subprocess.check_output(["docker","ps","-aq"],text=True).split()
for identity in ids:
    value=json.loads(subprocess.check_output(["docker","inspect",identity],text=True))[0]
    containers.append({"name":value["Name"],"image":value["Config"]["Image"],"image_id":value["Image"],
        "hostname":value["Config"]["Hostname"],"status":value["State"]["Status"],
        "started_at":value["State"]["StartedAt"],"restart_policy":value["HostConfig"]["RestartPolicy"]["Name"],
        "cpuset":value["HostConfig"]["CpusetCpus"],"privileged":value["HostConfig"]["Privileged"],
        "cgroupns":value["HostConfig"]["CgroupnsMode"],
        "volumes":[{"type":m["Type"],"destination":m["Destination"],"name":m.get("Name")} for m in value["Mounts"]]})
result={"hostname":role,"login":user.pw_name,"uid":user.pw_uid,"home":user.pw_dir,
        "kernel":platform.release(),"os_release":Path("/etc/os-release").read_text(),"cpu_count":os.cpu_count(),
        "machine_id_sha256":hashlib.sha256(Path("/etc/machine-id").read_bytes()).hexdigest(),
        "boot_id_sha256":hashlib.sha256(Path("/proc/sys/kernel/random/boot_id").read_bytes()).hexdigest(),
        "boot_uptime_seconds":float(Path("/proc/uptime").read_text().split()[0]),
        "groups":[g.gr_name for g in grp.getgrall() if user.pw_name in g.gr_mem],
        "docker":subprocess.check_output(["docker","--version"],text=True).strip(),
        "compose":subprocess.check_output(["docker","compose","version"],text=True).strip(),
        "unit_active":subprocess.check_output(["systemctl","is-active","domjudge-compose.service"],text=True).strip(),
        "unit_enabled":subprocess.check_output(["systemctl","is-enabled","domjudge-compose.service"],text=True).strip(),
        "cgroup_version":subprocess.check_output(["docker","info","--format","{{.CgroupVersion}}"],text=True).strip(),
        "containers":containers}
if role=="judgehost":
    command=["docker","exec","dj-worker-judgehost-1","chroot","/chroot","/usr/bin/g++","--version"]
    version=subprocess.run(command,capture_output=True,text=True)
    result["chroot_compiler_probe"]={"exit_code":version.returncode,"stdout":version.stdout[:1000],"stderr":version.stderr[:500]}
print(json.dumps(result))
