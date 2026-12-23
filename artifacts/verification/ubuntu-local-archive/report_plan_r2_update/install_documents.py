import hashlib
import json
import shutil
import subprocess
from pathlib import Path

task = Path(__file__).parent
root = Path("/media/robert/WindowsD/active/2026-27_autumn_courses/innovation_training_report")
base = json.loads((task / "base_hashes.json").read_text())
for name, expected in base.items():
    assert hashlib.sha256((root / name).read_bytes()).hexdigest() == expected, ("Concurrent change", name)
for name in base:
    source = task / Path(name).name
    target = root / name
    pending = target.with_name(target.name + ".writing-update")
    assert not pending.exists()
    shutil.copy2(source, pending)
    pending.replace(target)
subprocess.run(["git", "diff", "--check", "--", *base], cwd=root, check=True)
for name in base:
    assert (root / name).read_bytes() == (task / Path(name).name).read_bytes()
print("Updated the two existing report documents; original content retained; diff check passed. No Git writes performed.")
