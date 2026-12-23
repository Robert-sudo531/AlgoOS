"""Install only reviewed R2 files after checking the destination baseline."""
import hashlib
import json
import shutil
import subprocess
from pathlib import Path

task = Path(__file__).parent
stage = task / "stage"
root = Path("/media/robert/WindowsD/active/2026-27_autumn_courses/innovation_training_report")
evidence = Path("artifacts/verification/20261208T010811Z_automatic_planning")
paths = json.loads((task / "install_paths.json").read_text())
base = json.loads((task / "base_hashes.json").read_text())
tested = json.loads((stage / evidence / "source_hashes.json").read_text())


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None


branch = subprocess.check_output(["git", "branch", "--show-current"], cwd=root, text=True).strip()
commit = subprocess.check_output(["git", "rev-parse", "--short=7", "HEAD"], cwd=root, text=True).strip()
assert branch == "Maybe-Final" and commit == "626033d", (branch, commit)
assert not (root / evidence).exists(), "Destination evidence directory already exists"
conflicts = [name for name, expected in base.items() if sha(root / name) != expected]
assert not conflicts, ("Destination changed since baseline", conflicts)
for name in paths:
    assert sha(stage / name) == tested[name], ("Staged file changed after checks", name)
    assert name in base or not (root / name).exists(), ("Unexpected existing file", name)

personal = [
    "docs/archive/coursework/tasks/system/report/system_report_writing_guide.md",
    "docs/archive/coursework/tasks/system/report/报告提纲lhy.md",
]
protected = {name: sha(root / name) for name in personal}
backup = task / "preinstall_backup"
backup.mkdir()
for name in paths:
    if (root / name).is_file():
        target = backup / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(root / name, target)
(backup / "installation.json").write_text(json.dumps({
    "branch": branch, "commit": commit, "paths": paths,
    "personal_report_sha256": protected,
}, ensure_ascii=False, indent=2) + "\n")
for name in paths:
    target = root / name
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(target.name + ".r2-install")
    assert not temporary.exists()
    shutil.copy2(stage / name, temporary)
    temporary.replace(target)
shutil.copytree(stage / evidence, root / evidence)
assert all(sha(root / name) == expected for name, expected in tested.items())
assert all(sha(root / name) == expected for name, expected in protected.items())
(root / evidence / "installation.json").write_text(json.dumps({
    "status": "PASSED", "destination": str(root), "branch": branch, "base_commit": commit,
    "installed_files": len(paths), "file_hashes_match_verified_stage": True,
    "personal_report_files_unchanged": True, "git_mutation": False,
}, ensure_ascii=False, indent=2) + "\n")
print(f"Installed {len(paths)} R2 source/document files and evidence into {root}; personal reports preserved.")
