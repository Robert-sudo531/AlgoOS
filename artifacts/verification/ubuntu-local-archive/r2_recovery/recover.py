from pathlib import Path
import hashlib,json,shlex,shutil,subprocess
from urllib.parse import urlparse,unquote

TASK=Path(__file__).parent
ROOT=Path('/media/robert/WindowsD/active/2026-27_autumn_courses/innovation_training_report')
STAGE=TASK/'stage'
LOG=Path('/home/robert/.codex/sessions/2026/11/13/rollout-2026-11-13T23-04-49-01a11e46-58d2-7e53-b24c-2f41d5b0bdce_01a1d570-9a76-7293-9e7d-a7e91b174097.jsonl')
OLD='/tmp/algoos_r2/stage'
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
base={}
if STAGE.exists():
 number=1
 while (TASK/f'stage_partial_{number}').exists():number+=1
 STAGE.rename(TASK/f'stage_partial_{number}')
STAGE.mkdir()
for folder in ('nodes','planning','deploy','tests','protocol','experiments'):
 shutil.copytree(ROOT/folder,STAGE/folder,ignore=shutil.ignore_patterns('__pycache__','*.pyc','build','work','.venv','.pytest_cache','.ruff_cache'))
 for p in (STAGE/folder).rglob('*'):
  if p.is_file():base[str(p.relative_to(STAGE))]=sha(p)
for name in ('CMakeLists.txt','pyproject.toml','README.md','规划模块改造进度.md','docs/development/file_structure.md','docs/status/handoff.md'):
 p=STAGE/name;p.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(ROOT/name,p);base[name]=sha(p)
(TASK/'base_hashes.json').write_text(json.dumps(base,ensure_ascii=False,indent=2)+'\n')
events=[]
for no,line in enumerate(LOG.open()):
 if OLD not in line:continue
 try:record=json.loads(line)
 except ValueError:continue
 payload=record.get('payload',{})
 if payload.get('type')!='item_completed':continue
 item=payload.get('item',{})
 if item.get('type')=='FileChange':
  if item.get('status')!='completed':continue
  for old_name,change in item.get('changes',{}).items():
   if not old_name.startswith(OLD+'/'):continue
   name=old_name[len(OLD)+1:]
   target=STAGE/name
   kind=change['type']
   if kind=='add':
    if target.exists():raise RuntimeError(f'recovery duplicate add {no}: {name}')
    target.parent.mkdir(parents=True,exist_ok=True);target.write_text(change['content'])
   elif kind=='update':
    diff=change['unified_diff']
    patch='--- '+str(target)+'\n+++ '+str(target)+'\n'+diff
    if not patch.endswith('\n'):patch+='\n'
    run=subprocess.run(['patch','--batch','--forward','--fuzz=0','--reject-file='+str(TASK/'rejected.patch'),str(target)],input=patch,capture_output=True,text=True)
    if run.returncode:
     (TASK/'failed_diff.txt').write_text(patch)
     raise RuntimeError(f'recovery patch {no}: {name}: {run.stdout} {run.stderr}')
   else:raise RuntimeError(f'Unexpected recovery mutation {kind}')
   events.append({'line':no,'kind':kind,'path':name})
 elif item.get('type')=='CommandExecution':
  if item.get('exit_code') not in (0,1):continue
  command=item.get('command',[])
  if not (len(command)>=3 and command[:2]==['/bin/bash','-c']):continue
  try:args=shlex.split(command[2])
  except ValueError:continue
  if not (len(args)>4 and args[1:3]==['-m','ruff'] and args[3] in {'format','check'}):continue
  if args[3]=='check' and '--fix' not in args:continue
  if any(x in command[2] for x in ('&&',';','|','>','$','`')):raise RuntimeError('unexpected formatter shell operators')
  cwd=unquote(urlparse(item.get('cwd','')).path)
  if not cwd.startswith(OLD):continue
  cwd=str(STAGE)+cwd[len(OLD):]
  args=[a.replace(OLD,str(STAGE)) for a in args]
  run=subprocess.run(args,cwd=cwd,capture_output=True,text=True)
  events.append({'line':no,'kind':'formatter','command':args,'exit_code':run.returncode})
(TASK/'recovery_log.json').write_text(json.dumps(events,ensure_ascii=False,indent=2)+'\n')
print(json.dumps({'recovered_mutations':len(events),'stage':str(STAGE),'source_files':len(list(STAGE.rglob('*.py')))},ensure_ascii=False))
