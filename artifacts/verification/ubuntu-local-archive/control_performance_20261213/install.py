"""Install only verified files; preserve existing records and unrelated work."""
import hashlib
import json
import os
import shutil
import subprocess
from pathlib import Path

task = Path(__file__).parent
stage = task / 'project'
repo = Path('/media/robert/WindowsD/active/2026-27_autumn_courses/innovation_training_report')
paths = json.loads((task / 'install_paths.json').read_text())
baseline = json.loads((task / 'baseline.json').read_text())
evidence = Path('artifacts/verification/20261213_control_performance')
hashes = json.loads((stage / evidence / 'source_hashes.json').read_text())

def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None

environment = dict(os.environ, GIT_OPTIONAL_LOCKS='0')
head = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=repo, env=environment, text=True).strip()
branch = subprocess.check_output(['git', 'branch', '--show-current'], cwd=repo, env=environment, text=True).strip()
assert head == '2413d3c871dbf9b419f986f269734d496ca2b6c4' and branch == 'Maybe-Final'
assert not (repo / evidence).exists()
for relative in paths:
    assert not relative.startswith(('assets/', 'domjudge/', '.git/'))
    assert digest(stage / relative) == hashes[relative], ('staged file changed after validation', relative)
    assert digest(repo / relative) == baseline.get(relative), ('destination changed since snapshot', relative)
    assert not (repo / relative).is_symlink()
    assert not (repo / relative).with_name(Path(relative).name + '.perf-install').exists()

personal = [
    'docs/archive/coursework/tasks/system/report/system_report_writing_guide.md',
    'docs/archive/coursework/tasks/system/report/报告提纲lhy.md',
    'docs/operations/server_pilot_16vcpu_retrospective.md',
]
protected = {relative: digest(repo / relative) for relative in personal}
backup = task / 'preinstall-backup'
backup.mkdir()
for relative in paths:
    source = repo / relative
    if source.is_file():
        target = backup / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
(backup / 'baseline.json').write_text(json.dumps({r: baseline.get(r) for r in paths}, ensure_ascii=False, indent=2)+'\n')

for relative in paths:
    target = repo / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(target.name + '.perf-install')
    shutil.copy2(stage / relative, temporary)
    temporary.replace(target)
shutil.copytree(stage / evidence, repo / evidence)
assert all(digest(repo / relative) == expected for relative, expected in hashes.items())
assert all(digest(repo / relative) == expected for relative, expected in protected.items())
(repo / evidence / 'installation.json').write_text(json.dumps({
    'status': 'PASSED', 'installed_files': len(paths), 'branch': branch, 'base_commit': head,
    'verified_source_hashes_match': True, 'personal_report_and_old_retrospective_preserved': True,
    'protected_asset_and_domjudge_paths_excluded': True, 'git_mutation': False,
}, ensure_ascii=False, indent=2)+'\n')
print(f'Installed {len(paths)} verified source/config/record files and evidence into {repo}.')
