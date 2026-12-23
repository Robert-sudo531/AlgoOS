"""Schedule account normalization after the SSH login has closed."""
import json
import socket
import subprocess
from pathlib import Path

target = socket.gethostname()
assert target in {"judgehost", "domserver"}
program = r'''
import grp,json,pwd,shutil,subprocess,socket
from pathlib import Path
target = socket.gethostname()
assert target in {"judgehost", "domserver"}
original = pwd.getpwnam("hostjudge")
assert original.pw_uid == 1000
backup = Path("/root/algoos-account-before")
backup.mkdir(mode=0o700)
for name in ("passwd", "shadow", "group", "gshadow"):
    shutil.copy2(Path("/etc") / name, backup / name)
for user in ("hostjudge", target):
    subprocess.run(["loginctl", "terminate-user", user], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
if target == "domserver":
    fresh = pwd.getpwnam("domserver")
    assert fresh.pw_uid == 1001
    subprocess.run(["userdel", "domserver"], check=True)
    if Path(fresh.pw_dir).exists():
        shutil.move(fresh.pw_dir, backup / "new-account-home")
    try:
        grp.getgrnam("domserver")
    except KeyError:
        pass
    else:
        subprocess.run(["groupdel", "domserver"], check=True)
subprocess.run(["usermod", "-l", target, "-d", "/home/"+target, "-m", "-c", target, "hostjudge"], check=True)
subprocess.run(["groupmod", "-n", target, "hostjudge"], check=True)
subprocess.run(["usermod", "-aG", "docker,sudo", target], check=True)
result = {"hostname": target, "login": pwd.getpwuid(1000).pw_name, "uid": 1000,
          "home": pwd.getpwuid(1000).pw_dir, "backup": str(backup)}
folder = Path("/var/lib/algoos-domjudge")
folder.mkdir(parents=True,exist_ok=True)
(folder / "identity.json").write_text(json.dumps(result)+"\n")
'''
path = Path("/root/algoos-normalize-accounts.py")
path.write_text(program)
path.chmod(0o700)
subprocess.run(["systemd-run", "--unit=algoos-normalize-accounts", "--on-active=4s", "--collect",
                "/usr/bin/python3", str(path)], check=True)
print(json.dumps({"scheduled": target}))
