"""Assemble a role release from existing wheels and binaries without network access."""

import argparse
import hashlib
import json
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--role", choices=["compile", "eval", "special", "control", "data"], required=True)
    parser.add_argument("--wheel", type=Path, help="required for control and worker roles")
    parser.add_argument("--build", type=Path, default=Path("build/cpp"), help="native Worker output directory")
    parser.add_argument("--planner", type=Path, help="algoos-plan binary for control")
    parser.add_argument("--dependencies", type=Path, help="prepared offline media tree, e.g. apt/, wheels/, images/")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    project = Path(__file__).resolve().parents[2]
    if args.output.exists():
        parser.error("output already exists")
    if args.role != "data":
        if not args.wheel or not args.wheel.is_file():
            parser.error("supply a built project wheel")
        with ZipFile(args.wheel) as wheel:
            if wheel.testzip() is not None:
                parser.error("wheel is corrupt")
    if args.role == "control" and (not args.planner or not args.planner.is_file()):
        parser.error("control requires --planner")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=args.output.parent) as temp:
        release = Path(temp) / "release"
        app = release / "algoos"
        app.mkdir(parents=True)

        def copy(source: Path, relative: str) -> None:
            target = app / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            if source.is_dir():
                shutil.copytree(source, target, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
            else:
                shutil.copy2(source, target)

        if args.role == "data":
            copy(project / "nodes/data/deploy", "nodes/data/deploy")
        else:
            copy(args.wheel, "wheelhouse/" + args.wheel.name)
            copy(project / "protocol/policy_v1.json", "protocol/policy_v1.json")
            copy(project / "deploy/scripts/install_node.sh", "deploy/scripts/install_node.sh")
            copy(project / "deploy/scripts/run_role_worker.py", "deploy/scripts/run_role_worker.py")
            copy(project / "deploy/scripts/install_role_runtime.py", "deploy/scripts/install_role_runtime.py")
            copy(project / "deploy/scripts/role_deployment.py", "deploy/scripts/role_deployment.py")
            if args.role == "control":
                copy(args.planner, "build/planning/algoos-plan")
                copy(project / "nodes/control/systemd", "nodes/control/systemd")
                copy(project / "nodes/data/migrations", "nodes/data/migrations")
                copy(project / "experiments", "experiments")
            else:
                copy(args.build / ("algoos-" + args.role), "build/cpp/algoos-" + args.role)
                copy(project / "nodes" / "workers" / args.role / "systemd", "nodes/workers/" + args.role + "/systemd")
        if args.dependencies:
            shutil.copytree(args.dependencies, release / "dependencies")
        (release / "release.json").write_text(
            json.dumps(
                {
                    "role": args.role,
                    "dependency_media_supplied": args.dependencies is not None,
                    "layout": "install algoos/ at /opt/algoos, install the project wheel in its uv-managed venv",
                    "dependency_validation": (
                        "verify APT closure, Python ABI, runtime libraries and local images in an empty offline VM"
                    ),
                },
                indent=2,
            )
            + "\n"
        )
        lines = []
        for path in sorted(release.rglob("*")):
            if path.is_file():
                lines.append(hashlib.sha256(path.read_bytes()).hexdigest() + "  " + str(path.relative_to(release)))
        (release / "SHA256SUMS").write_text("\n".join(lines) + "\n")
        release.rename(args.output)


if __name__ == "__main__":
    main()
