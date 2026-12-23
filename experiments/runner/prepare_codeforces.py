"""Verify and convert a reviewed Codeforces contest into AlgoOS problem packages."""

import argparse
import hashlib
import json
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from algoos_control.problem import load_problem


def prepare(contest_dir: Path, output: Path, modes: dict[str, str]) -> None:
    archive_path = contest_dir / "problems.zip"
    if archive_path.is_file():
        with TemporaryDirectory(prefix="algoos-contest-") as directory:
            expanded = Path(directory) / contest_dir.name
            expanded.mkdir()
            with ZipFile(archive_path) as archive:
                for entry in archive.infolist():
                    target = (expanded / entry.filename).resolve()
                    if (
                        not target.is_relative_to(expanded.resolve())
                        or entry.external_attr >> 16 & 0o170000 == 0o120000
                    ):
                        raise ValueError("unsafe archive member")
                archive.extractall(expanded)
            _prepare_expanded(expanded, output, modes)
        return
    _prepare_expanded(contest_dir, output, modes)


def _prepare_expanded(contest_dir: Path, output: Path, modes: dict[str, str]) -> None:
    contest = contest_dir.name.removeprefix("codeforces")
    if not contest.isdigit():
        raise ValueError("contest directory must be named codeforces<ID>")
    if output.exists():
        raise FileExistsError(output)
    # Validate every input before writing the destination.
    configurations = []
    for index, mode in modes.items():
        if len(index) != 1 or not index.isalpha():
            raise ValueError("invalid problem index")
        base = contest_dir / index
        metadata = json.loads((base / "problem.json").read_text())
        tests = metadata["official_tests"]
        if not metadata.get("official_tests_complete") or len(tests) != metadata["testset_size"]:
            raise ValueError(f"{index}: incomplete official tests")
        if mode not in {"common", "cf991f"} or (mode == "cf991f" and (contest, index) != ("991", "F")):
            raise ValueError(f"{index}: unreviewed checker {mode}")
        for test in tests:
            for kind in ("input", "output"):
                item = test[kind]
                path = base / "official_tests" / item["file"]
                if path.parent.resolve() != (base / "official_tests").resolve():
                    raise ValueError("invalid test path")
                payload = path.read_bytes()
                if len(payload) != item["bytes"] or hashlib.sha256(payload).hexdigest() != item["sha256"]:
                    raise ValueError(f"hash mismatch: {path}")
        configurations.append((index, mode, metadata))
    output.mkdir(parents=True)
    try:
        for index, mode, metadata in configurations:
            destination = output / f"cf{contest}{index}"
            shutil.copytree(contest_dir / index / "official_tests", destination / "tests")
            config = {
                "problem_id": destination.name,
                "title": metadata["title"],
                "time_limit_ms": round(metadata["time_limit_seconds"] * 1000),
                "memory_limit_mib": int(metadata["memory_limit_mb"]),
                "compare_mode": "common" if mode == "common" else "special",
                "judge_mode": "normal" if mode == "common" else "special",
                "tests": [
                    {
                        "case_id": f"{test['export_index']:03d}",
                        "input": "tests/" + test["input"]["file"],
                        "output": "tests/" + test["output"]["file"],
                    }
                    for test in metadata["official_tests"]
                ],
            }
            if mode == "cf991f":
                shutil.copyfile(Path(__file__).parents[1] / "checkers" / "cf991f.cpp", destination / "checker.cpp")
                config["checker"] = "checker.cpp"
            config_path = destination / "problem.json"
            config_path.write_text(json.dumps(config, ensure_ascii=False, indent=2) + "\n")
            load_problem(config_path)
        (output / "import-manifest.json").write_text(
            json.dumps(
                {
                    "contest": contest,
                    "modes": modes,
                    "problem_metadata_sha256": {
                        index: hashlib.sha256((contest_dir / index / "problem.json").read_bytes()).hexdigest()
                        for index in modes
                    },
                },
                indent=2,
            )
            + "\n"
        )
    except Exception:
        shutil.rmtree(output)
        raise


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("contest_dir", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--modes", type=Path, help='reviewed JSON mapping, e.g. {"A":"common"}')
    args = parser.parse_args()
    if args.modes:
        modes = json.loads(args.modes.read_text())
    elif args.contest_dir.name == "codeforces991":
        modes = {**dict.fromkeys("ABCDE", "common"), "F": "cf991f"}
    else:
        parser.error("provide --modes after reviewing each problem's output semantics")
    prepare(args.contest_dir, args.output, modes)


if __name__ == "__main__":
    main()
