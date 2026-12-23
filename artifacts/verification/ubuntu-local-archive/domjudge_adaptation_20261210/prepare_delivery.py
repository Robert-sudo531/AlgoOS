import hashlib
import json
import shutil
from datetime import UTC, datetime
from pathlib import Path

task=Path(__file__).parent
stage=task/"stage"
root=Path("/media/robert/WindowsD/active/2026-27_autumn_courses/innovation_training_report")
destination=Path((task/"evidence_destination.txt").read_text().strip())
proof=task/"evidence"

for name,action,identity in (("rejudging-apply.json","apply_rejudging",1),
        ("f-rejudging-apply.json","apply_rejudging",2),
        ("volume-recovery-rejudging.json","restart_same_submission",42)):
    path=proof/name
    original=json.loads(path.read_text())
    (task/"private"/(name+".original")).write_text(json.dumps(original,indent=2)+"\n")
    value={"action":action,"id":identity,"http_status":original["resolve_status"],
           "raw_response":original["resolve_response"]}
    path.write_text(json.dumps(value,indent=2)+"\n")

ownership=next(json.loads(line) for line in (task/"private/ownership-repair.txt").read_text().splitlines()
               if line.startswith("{"))
(proof/"ownership-repair.json").write_text(json.dumps(ownership,indent=2)+"\n")
(proof/"reboot-initial-failure.json").write_text(json.dumps({
    "status":"FAILED_THEN_REPAIRED","failure":"Docker bind to guest IP before DHCP address readiness",
    "docker_error":"bind: cannot assign requested address", "database_content_preserved":True,
    "resolution":"network readiness + systemd compose unit; persisted config and job state; correct volume UID/GID",
    "final_checks":["final-reboot-readiness.json","final-cold-boot-submission.json"],
},indent=2)+"\n")

assets=root/"assets/contests"
before=json.loads((task/"assets-preservation-before.json").read_text())
for name,expected in before.items():
    file=assets/name
    assert file.is_file() and file.stat().st_size==expected["bytes"],name
    with file.open("rb") as source:
        assert hashlib.file_digest(source,"sha256").hexdigest()==expected["sha256"],name
(proof/"assets-preservation.json").write_text(json.dumps({"status":"PASSED","files_checked":len(before),
    "all_original_files_present":True,"all_original_bytes_unchanged":True,"files":before},indent=2)+"\n")

images=[]
for role in ("server","worker"):
    data=json.loads((task/"private"/(role+"-images.json")).read_text())
    images.append({"role":role,"archive":data["archive"],"archive_sha256":data["archive_sha256"],
        "archive_bytes":data["archive_bytes"],"images":[{key:value.get(key) for key in (
            "Id","RepoTags","RepoDigests","Architecture","Os","Size")} for value in data["images"]]})
(proof/"images.json").write_text(json.dumps(images,indent=2)+"\n")
for src,dst in (("adapters-tests.txt","adapter-tests.txt"),("python-regression.txt","python-regression.txt"),
                ("python-regression-incomplete.txt","staging-collection-incomplete.txt"),
                ("upstream-verification.json","upstream-verification.json")):
    shutil.copy2(task/src,proof/dst)
shutil.copy2(task/"packages_verified/manifest.json",proof/"problem-packages.json")
shutil.copy2(task/"languages_final/manifest.json",proof/"compiler-bundles.json")

base=json.loads((task/"base_hashes.json").read_text())
paths=[]
for folder in ("domjudge","tests"):
    for file in (stage/folder).rglob("*"):
        if not file.is_file() or "__pycache__" in file.parts: continue
        name=str(file.relative_to(stage))
        if name not in base or hashlib.sha256(file.read_bytes()).hexdigest()!=base[name]: paths.append(name)
paths=sorted(paths)
(task/"install_paths.json").write_text(json.dumps(paths,indent=2)+"\n")
hashes={name:hashlib.sha256((stage/name).read_bytes()).hexdigest() for name in paths}
(proof/"source-hashes.json").write_text(json.dumps(hashes,indent=2)+"\n")
manifest={"kind":"domjudge_deployment_verification","version":1,"status":"PASSED_FOR_N1_DEPLOYMENT",
    "base_branch":"Maybe-Final","base_commit":"bbb425c","executed_by":"AI",
    "created_at":datetime.now(UTC).isoformat(),"data_source":"cluster","cluster_type":"real_libvirt_kvm",
    "primary_deliverable":"domjudge/deployment.md","architecture":"one domserver + N judgehosts",
    "tested_judgehosts":1,"nodes":[{"name":"domserver","address":"192.168.122.168"},
                                   {"name":"judgehost","address":"192.168.122.252"}],
    "upstream":{"version":"9.0.1","archive_sha256":"3d46b31c296581833ac9f8e9b249d929fc28710e834b1cec68723791a2dceb97",
                "verified_regular_files":19336,"modified":False,"full_archive_kept_for_clone":True},
    "functional":{"submissions":31,"expected_verdict_checks_passed":30,"memory_observations":1,
        "memory_native_verdict":"RTE","memory_unified_verdict":"RE","summary":"functional/summary.json",
        "cf991_archive_examples":"A-F one accepted original submission each; 561 official case executions",
        "dialect_probes":"7 positive AC and 7 negative CE"},
    "replay":{"submitted":10,"terminal":10,"verdicts":{"AC":10},"actual_runs":760,
        "resume_no_duplicate":True,"read_only_export_passed":True,"formal_pair_completed":False},
    "persistent_data":{"official_cases":561,"backend_hashes_equal_original":True,
        "old_41_verdicts_preserved":True,"vm_reboot_recovered":True,"fresh_post_reboot_ac_cases":2},
    "python_tests":{"passed":297,"skipped":1,"legacy_integration_deselected":10,
        "new_adapter_tests":17,"warning":"third-party Starlette TestClient httpx deprecation"},
    "source_hashes":"source-hashes.json","images":"images.json","assets":"assets-preservation.json",
    "runtime_snapshots":["domserver-runtime.json","judgehost-runtime.json"],
    "not_run":["N>1 actual expansion","matched AlgoOS/DOMjudge formal performance pairs",
        "complete memory/OOM and compiler/limit equivalence matrix","Git commit/push/merge"],
    "notes":["Original materials and failed/recovery histories retained.",
        "Initial staging test collection lacked deploy modules; corrected staging rerun passed 297 tests.",
        "A direct probe of guessed /chroot path failed; actual language standards were verified by real compiler probes.",
        "Compiler flags follow AlgoOS profiles; compile/resource limits still need counterpart calibration."],
}
(proof/"manifest.json").write_text(json.dumps(manifest,indent=2)+"\n")
target=stage/destination
target.parent.mkdir(parents=True,exist_ok=True)
assert not target.exists()
shutil.copytree(proof,target)
print("Prepared",len(paths),"formal files and evidence; protected",len(before),"unchanged source-material files")
