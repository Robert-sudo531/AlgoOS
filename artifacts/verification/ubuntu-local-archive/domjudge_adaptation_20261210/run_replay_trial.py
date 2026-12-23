import json
import os
import subprocess
from pathlib import Path

task = Path(__file__).parent.resolve()
access = json.loads((task / "private/access.json").read_text())
environment = os.environ.copy()
environment["PYTHONDONTWRITEBYTECODE"] = "1"
for kind, prefix in (("submit", "DOMJUDGE_SUBMIT"), ("reader", "DOMJUDGE_READER")):
    environment[prefix + "_USER"] = access[kind + "_user"]
    environment[prefix + "_PASSWORD"] = access[kind + "_password"]
python = "/media/robert/WindowsD/active/2026-27_autumn_courses/innovation_training/.venv/bin/python"
source = "/media/robert/WindowsD/active/2026-27_autumn_courses/innovation_training_report/assets/contests/codeforces991/sources.zip"
command = [python, "-m", "domjudge.adapters.replay", source, "--api", "http://192.168.122.168:12345",
           "--contest", access["contest"], "--output", str(task / "evidence/replay10"),
           "--count", "10", "--speed", "100", "--concurrency", "8", "--timeout", "600"]
subprocess.run(command, cwd=task / "stage", env=environment, check=True)
events = task / "evidence/replay10/events.jsonl"
before = events.read_bytes()
subprocess.run(command + ["--resume"], cwd=task / "stage", env=environment, check=True)
assert events.read_bytes() == before, "completed trace resume should not post anything"
rows = list(map(json.loads, before.splitlines()))
identities = [e["platform_id"] for e in rows if e["event"] == "accepted"]
path = task / "evidence/replay10-platform-ids.json"
path.write_text(json.dumps(identities) + "\n")
subprocess.run([python, "-m", "domjudge.adapters.export_results", "--api", "http://192.168.122.168:12345",
               "--contest", access["contest"], "--ids", str(path), "--output", str(task / "evidence/exported-results.json")],
               cwd=task / "stage", env=environment, check=True)
(task / "evidence/replay-resume-check.json").write_text(json.dumps({"status":"PASSED", "event_journal_unchanged":True,
    "accepted_ids":len(identities),"unique_platform_ids":len(set(identities)),"readonly_export":"exported-results.json"},indent=2)+"\n")
print("Real ten-submission preview, no-repost resume and read-only export passed")
