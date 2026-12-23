import copy
import hashlib
import json
import re
import shutil
import sys
from pathlib import Path

task = Path(__file__).parent
stage = task / "stage"
evidence = stage / "artifacts/verification/20261208T010811Z_automatic_planning"
sys.path.insert(0, str(stage))
from deploy.offline.planning_report import report

receipt = json.loads((evidence / "successful_retry.json").read_text())
run = Path(receipt["output"])
document = copy.deepcopy(json.loads((run / "planning_report.json").read_text()))
# Preserve original live receipts. Only the derived sample adopts the final renderer
# and fills the comparison column from its saved native search JSON.
matching = sorted(
    path.parent
    for path in (run / "planning").glob("*/deployment_plan.json")
    if json.loads(path.read_text())["input_sha256"] == document["plan"]["input_sha256"]
)
assert matching
document["comparisons"] = []
for path in sorted((matching[-1] / "search_reports").glob("*.json")):
    candidate = json.loads(path.read_text())
    document["comparisons"].append({
        "name": path.stem, "status": candidate.get("status"),
        "estimated_metrics": candidate.get("estimated_metrics") or candidate.get("anneal_metrics"),
    })
document["sample_source"] = str(run.relative_to(evidence) / "planning_report.json")
document["sample_note"] = "Derived presentation from saved live receipt/search reports; no new deployment executed."
preview = task / "report_preview"
preview.mkdir(exist_ok=True)
attachments = ("input.original.json", "input.completed.json", "deployment_plan.json", "deployment_events.json")
for name in attachments:
    if (run / name).is_file():
        shutil.copy2(run / name, preview / name)
report(preview, document)
text = (preview / "planning_report.md").read_text()
for name in attachments:
    text = text.replace(f"]({name})", f"]({run.relative_to(evidence)}/{name})")
text = text.replace("](planning_report.json)", "](sample_planning_report.json)")
text += "\n样例说明：基于本批实际成功切换的原始回执与搜索记录，按最终报告格式重新呈现；原始证据保留在runs目录。\n"
(evidence / "sample_planning_report.md").write_text(text)
shutil.copy2(preview / "planning_report.json", evidence / "sample_planning_report.json")
for src, name in (
    ("python-final.txt", "python_regression.txt"),
    ("ctest-final.txt", "ctest.txt"),
    ("ruff-final.txt", "ruff.txt"),
    ("report-tests.txt", "report_tests.txt"),
):
    shutil.copy2(task / src, evidence / name)

paths = json.loads((task / "install_paths.json").read_text())
hashes = {name: hashlib.sha256((stage / name).read_bytes()).hexdigest() for name in paths}
(evidence / "source_hashes.json").write_text(json.dumps(hashes, ensure_ascii=False, indent=2) + "\n")
base = json.loads((task / "base_hashes.json").read_text())
(evidence / "source_changes.json").write_text(json.dumps({
    "base_branch": "Maybe-Final", "base_commit": "626033d",
    "files": [{"path": name, "previous_sha256": base.get(name), "sha256": hashes[name]} for name in paths],
    "personal_report_files": "Preserved; excluded from this installation.",
}, ensure_ascii=False, indent=2) + "\n")

# Ensure only role/config env files appear in public evidence, not shared credentials.
secret_keys = re.compile(r"(?:PASSWORD|SECRET|TOKEN|ACCESS_KEY)", re.I)
suspects = []
for file in evidence.rglob("*.env"):
    for line in file.read_text().splitlines():
        key, separator, value = line.partition("=")
        if separator and secret_keys.search(key) and value.strip():
            suspects.append(str(file.relative_to(evidence)) + ":" + key)
assert not suspects, suspects

manifest = json.loads((evidence / "manifest.json").read_text())
manifest.update({
    "base_branch": "Maybe-Final", "base_commit": "626033d",
    "source_hashes": "source_hashes.json", "source_changes": "source_changes.json",
    "python_regression": {"passed": 280, "skipped": 1, "integration_deselected": 10,
                          "warning": "third-party Starlette TestClient httpx deprecation", "log": "python_regression.txt"},
    "native_ctest": {"passed": 7, "failed": 0, "log": "ctest.txt"},
    "ruff": {"status": "PASSED", "log": "ruff.txt"},
    "final_report_checks": {"status": "PASSED", "log": "report_tests.txt"},
    "synthetic_scope": ["two-target transaction order, rollback, lost commit response and pending recovery",
                        "API submission-inflight concurrency and target drain counter"],
    "post_live_changes": ["Markdown summary/format and saved anneal comparison metric extraction",
                          "report metadata: operational normalization audit and rollback signatures",
                          "one-time configuration example and existing documentation"],
    "sample_report": "sample_planning_report.md", "sample_json": "sample_planning_report.json",
    "cleanup": "cleanup.json",
    "command_context": {
        "workspace": str(stage), "build_dir": str(task / "build"),
        "live_scenario": "python tests/scenarios/verify_automatic_planning.py --build-dir <build> --output <evidence> --actor AI",
        "cached_images": {"ALGOOS_PG_IMAGE": "postgres:17-alpine", "ALGOOS_REDIS_IMAGE": "redis:7.4-alpine",
                          "ALGOOS_NATS_IMAGE": "nats:2.11-alpine", "minio": manifest["minio_image"]},
        "python": "/media/robert/WindowsD/active/2026-27_autumn_courses/innovation_training/.venv/bin/python",
        "note": "Dependencies reused; project imports point to the staged new source, not the dependency checkout.",
    },
})
manifest["binaries"] = {
    str(path.relative_to(task / "build")): hashlib.sha256(path.read_bytes()).hexdigest()
    for path in [task / "build/planning/algoos-plan", *[task / "build/cpp" / ("algoos-" + r) for r in ("compile", "eval", "special")]]
}
(evidence / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
print("Prepared sample, test records and guarded source inventory")
