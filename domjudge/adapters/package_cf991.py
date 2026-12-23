"""Convert the reviewed CF991 archive using AlgoOS' existing integrity checks."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from .common import ROOT, project_imports, save, sha

COUNTS = dict(zip("ABCDEF", (76, 61, 69, 72, 61, 222), strict=True))
COMMON_BUILD = """#!/bin/sh
set -eu
mkdir -p algoos/runner
cp comparator.hpp algoos/runner/comparator.hpp
g++ -std=c++17 -O2 -pipe -I. common.cpp comparator.cpp -o run
"""
F_BUILD = """#!/bin/sh
set -eu
g++ -std=c++17 -O2 -pipe cf991f.cpp -o checker
cp wrapper.sh run
chmod +x run
"""
F_RUN = """#!/bin/sh
set -u
[ "$#" -ge 3 ] || exit 1
output="$3/contestant.out"
cat > "$output" || exit 1
scriptdir=$(dirname "$0")
"$scriptdir/checker" "$1" "$output" "$2"
result=$?
rm -f "$output"
case "$result" in
  0) exit 42 ;;
  1) exit 43 ;;
  *) exit 1 ;;
esac
"""


def validator_files(index):
    base = "output_validators/algoos/"
    if index == "F":
        return {
            base + "cf991f.cpp": (ROOT / "experiments/checkers/cf991f.cpp").read_bytes(),
            base + "build": F_BUILD.encode(),
            base + "wrapper.sh": F_RUN.encode(),
        }
    source = ROOT / "nodes/workers/public/cpp"
    return {
        base + "common.cpp": (Path(__file__).parent / "validators/common.cpp").read_bytes(),
        base + "comparator.cpp": (source / "src/runner/comparator.cpp").read_bytes(),
        base + "comparator.hpp": (source / "include/algoos/runner/comparator.hpp").read_bytes(),
        base + "build": COMMON_BUILD.encode(),
    }


def write_zip(path, entries):
    with ZipFile(path, "x", compression=ZIP_DEFLATED) as archive:
        for name, payload in sorted(entries.items()):
            item = ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            item.compress_type = ZIP_DEFLATED
            item.create_system = 3
            item.external_attr = (0o100755 if Path(name).name in {"build", "run"} else 0o100644) << 16
            archive.writestr(item, payload)


def package(contest_dir, output, *, output_mib=64):
    project_imports()
    from experiments.runner.prepare_codeforces import prepare

    contest_dir, output = Path(contest_dir), Path(output)
    if contest_dir.name != "codeforces991":
        raise ValueError("use the reviewed codeforces991 archive")
    if output.exists():
        raise FileExistsError(output)
    if type(output_mib) is not int or not 1 <= output_mib <= 256:
        raise ValueError("output_mib must be within 1..256")
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="domjudge-package-", dir=output.parent) as temp:
        temp = Path(temp)
        prepared = temp / "algoos"
        prepare(contest_dir, prepared, {**dict.fromkeys("ABCDE", "common"), "F": "cf991f"})
        result = temp / "result"
        result.mkdir()
        manifest = {
            "kind": "domjudge_cf991_packages",
            "version": 1,
            "domjudge": "9.0.1",
            "input_archive_sha256": sha((contest_dir / "problems.zip").read_bytes()),
            "output_limit_mib": output_mib,
            "samples_in_official_count": False,
            "problems": [],
        }
        for index, count in COUNTS.items():
            base = prepared / ("cf991" + index)
            config = json.loads((base / "problem.json").read_text())
            if len(config["tests"]) != count:
                raise ValueError(f"{index}: expected {count} official test cases")
            yaml = {
                "name": config["title"],
                "validation": "custom",
                "limits": {"memory": config["memory_limit_mib"], "output": output_mib},
            }
            entries = {
                "problem.yaml": (json.dumps(yaml, ensure_ascii=False, indent=2) + "\n").encode(),
                "domjudge-problem.ini": (
                    f"externalid = cf991{index}\nshort-name = {index}\ntimelimit = {config['time_limit_ms'] / 1000:g}\n"
                ).encode(),
            }
            entries.update(validator_files(index))
            cases = []
            for case in config["tests"]:
                number = case["case_id"]
                row = {"test_id": number}
                for kind, suffix in (("input", "in"), ("output", "ans")):
                    data = (base / case[kind]).read_bytes()
                    name = f"data/secret/{number}.{suffix}"
                    entries[name] = data
                    row[kind] = {"path": name, "sha256": sha(data), "bytes": len(data)}
                cases.append(row)
            zip_path = result / (index + ".zip")
            write_zip(zip_path, entries)
            manifest["problems"].append(
                {
                    "index": index,
                    "external_id": "cf991" + index,
                    "time_limit_seconds": config["time_limit_ms"] / 1000,
                    "memory_mib": config["memory_limit_mib"],
                    "official_cases": count,
                    "package": zip_path.name,
                    "sha256": sha(zip_path.read_bytes()),
                    "tests": cases,
                    "validator_sha256": {
                        name: sha(data) for name, data in entries.items() if name.startswith("output_")
                    },
                }
            )
        save(result / "manifest.json", manifest)
        os.rename(result, output)
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("contest_dir", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--output-mib", type=int, default=64)
    args = parser.parse_args()
    data = package(args.contest_dir, args.output, output_mib=args.output_mib)
    print(f"CF991 A-F: {sum(p['official_cases'] for p in data['problems'])} official test cases; {args.output}")


if __name__ == "__main__":
    main()
