import json
import subprocess
from pathlib import Path

image="domjudge/judgehost:9.0.1"
container="dj-worker-judgehost-1"
volume="dj-worker_judgehost-state"
script=r'''
import os,pwd,json
from pathlib import Path
user=pwd.getpwnam("domjudge")
root=Path("/target")
before={str(p.relative_to(root)):(p.lstat().st_uid,p.lstat().st_gid,oct(p.lstat().st_mode & 511))
        for p in (root,root/"judgehost-0",root/"judgehost-0/endpoint-default") if p.exists()}
for folder,dirs,files in os.walk(root,followlinks=False):
    os.chown(folder,user.pw_uid,user.pw_gid,follow_symlinks=False)
    for name in dirs+files:
        os.chown(os.path.join(folder,name),user.pw_uid,user.pw_gid,follow_symlinks=False)
print(json.dumps({"before":before,"target_uid":user.pw_uid,"target_gid":user.pw_gid,
                  "content_changes":False}))
'''
subprocess.run(["docker","stop",container],check=True,stdout=subprocess.DEVNULL)
result=subprocess.run(["docker","run","--rm","--pull=never","--network","none","--user","root",
    "--entrypoint","python3","-v",volume+":/target",image,"-c",script],capture_output=True,text=True,check=True)
Path("/var/lib/domjudge/ownership-repair.json").write_text(result.stdout)
subprocess.run(["systemctl","restart","domjudge-compose.service"],check=True)
print(result.stdout)
