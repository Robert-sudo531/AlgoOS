from pathlib import Path
import hashlib,json,shutil
task=Path(__file__).resolve().parent
s=task/'project'
root=Path('/media/robert/WindowsD/active/2026-27_autumn_courses/innovation_training_report')
base=json.loads((task/'base.json').read_text())
e=Path('artifacts/verification/20261213_prefetch')
files=json.loads((s/e/'manifest.json').read_text())['files']
def sha(p):
 return hashlib.sha256(p.read_bytes()).hexdigest() if p.exists() else None
assert not (root/e).exists()
for name,h in files.items():
 assert name.startswith(('nodes/','tests/','docs/','性能改进进度.md'))
 assert not Path(name).is_absolute() and '..' not in Path(name).parts
 assert sha(root/name)==base.get(name),name
 assert sha(s/name)==h,name
for name in files:
 dst=root/name
 if dst.exists():
  backup=task/'backup'/name
  backup.parent.mkdir(parents=True,exist_ok=True)
  shutil.copy2(dst,backup)
 dst.parent.mkdir(parents=True,exist_ok=True)
 shutil.copyfile(s/name,dst)
shutil.copytree(s/e,root/e)
assert all(sha(root/name)==h for name,h in files.items())
print(len(files),'verified')
