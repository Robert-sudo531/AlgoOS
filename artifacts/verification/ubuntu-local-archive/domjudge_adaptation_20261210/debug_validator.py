import subprocess
base="/opt/domjudge/judgehost/judgings/judgehost-0/endpoint-default/executable/compare/49/125551accda94e63e17d1980239f8b1f"
script="import os,json; from pathlib import Path; p=Path("+repr(base)+"); print([(x.name,oct(x.stat().st_mode & 511),x.stat().st_size) for x in p.iterdir()]); print('\\n'.join(x.name+': '+x.read_text(errors='replace')[-2000:] for x in p.iterdir() if x.is_file() and x.name.endswith(('.out','.err','.log'))))"
result=subprocess.run(["docker","exec","dj-worker-judgehost-1","python3","-c",script],capture_output=True,text=True)
print(result.stdout,result.stderr)
