import hashlib
import importlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import unquote

task = Path(__file__).parent
root = Path("/media/robert/WindowsD/active/2026-27_autumn_courses/innovation_training_report")
evidence = root / "artifacts/verification/20261208T010811Z_automatic_planning"
paths = json.loads((task / "install_paths.json").read_text())
sys.dont_write_bytecode = True
sys.path[:0] = [str(root), *[str(root / path) for path in (
    "nodes/control/python", "nodes/data/python", "nodes/workers/public/python",
    "nodes/workers/compile/agent", "nodes/workers/eval/agent", "nodes/workers/special/agent",
)]]
imports = {}
for name in ("deploy.offline.run_planning", "deploy.offline.automatic_deployment",
             "deploy.offline.planning_report", "algoos_api.app", "algoos_config.config"):
    path = Path(importlib.import_module(name).__file__).resolve()
    assert path.is_relative_to(root), (name, path)
    imports[name] = str(path)
env = os.environ.copy()
env.update({
    "PYTHONDONTWRITEBYTECODE": "1",
    "ALGOOS_PLANNER_BINARY": str(task / "build/planning/algoos-plan"),
    "ALGOOS_WORKER_BIN_DIR": str(task / "build/cpp"),
    "ALGOOS_TEST_NATIVE_BUILD": str(task / "build/cpp"),
    "GIT_OPTIONAL_LOCKS": "0",
})
commands = {
    "installed_python_regression.txt": [sys.executable, "-m", "pytest", "-q", "-rs", "tests/python",
                                        "-o", "cache_dir=" + str(task / "installed-pytest-cache")],
    "installed_ruff.txt": [sys.executable, "-m", "ruff", "check", *[p for p in paths if p.endswith(".py")]],
    "installed_diff_check.txt": ["git", "diff", "--check", "--", *paths],
}
results = {}
for log, command in commands.items():
    result = subprocess.run(command, cwd=root, env=env, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    (evidence / log).write_text(result.stdout)
    assert result.returncode == 0, (log, result.stdout[-2500:])
    results[log] = {"exit_code": result.returncode, "command": command}

def links(text):
    return set(re.findall(r"\]\(([^)]+)\)", text))

checked = 0
for name in [p for p in paths if p.endswith(".md")]:
    file = root / name
    backup = task / "preinstall_backup" / name
    old = backup.read_text() if backup.is_file() else ""
    text = file.read_text()
    assert all(line.rstrip() == line for line in text.splitlines()), name
    for target in links(text) - links(old):
        target = unquote(target.split("#")[0].split("?")[0].strip("<>"))
        if not target or "://" in target or target.startswith("mailto:"):
            continue
        assert (file.parent / target).exists(), (name, target)
        checked += 1

hashes = json.loads((evidence / "source_hashes.json").read_text())
assert all(hashlib.sha256((root / name).read_bytes()).hexdigest() == expected for name, expected in hashes.items())
before = json.loads((task / "preinstall_backup/installation.json").read_text())
assert all(hashlib.sha256((root / name).read_bytes()).hexdigest() == expected
           for name, expected in before["personal_report_sha256"].items())
check = {"status": "PASSED", "actual_imports": imports, "commands": results,
         "new_local_document_links_checked": checked, "source_hashes_match": True,
         "personal_report_files_unchanged": True}
(evidence / "installed_verification.json").write_text(json.dumps(check, ensure_ascii=False, indent=2) + "\n")
manifest = json.loads((evidence / "manifest.json").read_text())
manifest["installation"] = "installation.json"
manifest["installed_verification"] = "installed_verification.json"
(evidence / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
print("Installed-source checks passed; module imports, 280-test regression, Ruff, new document links and personal reports verified.")
