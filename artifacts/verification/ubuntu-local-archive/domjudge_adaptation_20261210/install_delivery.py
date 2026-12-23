"""Guarded installation of the reviewed DOMjudge guide, tools and evidence."""
import hashlib
import json
import shutil
import subprocess
from pathlib import Path

task=Path(__file__).parent.resolve()
stage=task/"stage"
root=Path("/media/robert/WindowsD/active/2026-27_autumn_courses/innovation_training_report")
evidence=Path((task/"evidence_destination.txt").read_text().strip())
paths=json.loads((task/"install_paths.json").read_text())
base=json.loads((task/"base_hashes.json").read_text())
sha=lambda p: hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else None
assert subprocess.check_output(["git","branch","--show-current"],cwd=root,text=True).strip()=="Maybe-Final"
assert subprocess.check_output(["git","rev-parse","--short=7","HEAD"],cwd=root,text=True).strip()=="bbb425c"
for name in paths:
    assert name.startswith("domjudge/") or name in {"tests/python/test_domjudge_adapters.py","tests/scenarios/verify_domjudge.py"}
    target=root/name
    assert target.resolve().is_relative_to(root.resolve()),name
    if name in base:
        assert sha(target)==base[name],("Concurrent user edit",name)
    elif target.exists():
        assert sha(target)==sha(stage/name),("Unexpected existing file",name)
assert not (root/evidence).exists()
archive=root/"domjudge/upstream/domjudge-9.0.1.tar.gz"
assert sha(archive)=="3d46b31c296581833ac9f8e9b249d929fc28710e834b1cec68723791a2dceb97"

hashes={name:sha(stage/name) for name in paths}
proof=task/"evidence"
(proof/"source-hashes.json").write_text(json.dumps(hashes,indent=2)+"\n")
shutil.copy2(task/"ruff-final.txt",proof/"ruff.txt")
manifest=json.loads((proof/"manifest.json").read_text())
manifest["ruff"]={"status":"PASSED","log":"ruff.txt"}
manifest["post_reboot_acceptance"]=["post-reboot-submission.json","final-cold-boot-submission.json"]
manifest["source_files"]=paths
(proof/"manifest.json").write_text(json.dumps(manifest,indent=2)+"\n")
# Retain previous artifact versions; copy the final machine receipts into staging.
for file in proof.rglob("*"):
    if file.is_file():
        target=stage/evidence/file.relative_to(proof)
        target.parent.mkdir(parents=True,exist_ok=True)
        shutil.copy2(file,target)
backup=task/"preinstall_backup"
backup.mkdir()
for name in paths:
    target=root/name
    if target.exists():
        saved=backup/name
        saved.parent.mkdir(parents=True,exist_ok=True)
        shutil.copy2(target,saved)
    target.parent.mkdir(parents=True,exist_ok=True)
    temporary=target.with_name(target.name+".domjudge-install")
    assert not temporary.exists()
    shutil.copy2(stage/name,temporary)
    temporary.replace(target)
shutil.copytree(stage/evidence,root/evidence)
private=root/"work/domjudge/access.json"
private.parent.mkdir(parents=True,exist_ok=True)
if private.exists():
    assert private.read_bytes()==(task/"private/access.json").read_bytes()
else:
    shutil.copy2(task/"private/access.json",private)
private.chmod(0o600)
assert all(sha(root/name)==digest for name,digest in hashes.items())
assets=json.loads((task/"assets-preservation-before.json").read_text())
assert all(sha(root/"assets/contests"/name)==row["sha256"] for name,row in assets.items())
record={"status":"PASSED","destination":str(root),"source_files":len(paths),
        "all_source_hashes_match":True,"assets_unchanged":len(assets),
        "official_archive_preserved":True,"private_access_location":"work/domjudge/access.json (ignored)",
        "git_mutation":False}
(root/evidence/"installation.json").write_text(json.dumps(record,indent=2)+"\n")
print("Installed",len(paths),"reviewed files, deployment guide and evidence into",root)
