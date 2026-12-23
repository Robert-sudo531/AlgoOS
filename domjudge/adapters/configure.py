"""Initialize a fresh experiment contest, or verify an existing baseline."""

from __future__ import annotations

import argparse
import json
import re
import secrets
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx

from .common import save, sha
from .package_cf991 import COUNTS


def configure(api, contest, packages, languages, credentials_file, *, verify_only=False):
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", contest):
        raise ValueError("invalid experiment contest ID")
    credentials_file = Path(credentials_file)
    access = json.loads(credentials_file.read_text())
    expected = {"cf991" + key: count for key, count in COUNTS.items()}
    metadata = json.loads((Path(languages) / "manifest.json").read_text())
    with httpx.Client(
        base_url=api, trust_env=False, timeout=120, auth=(access["admin_user"], access["admin_password"])
    ) as client:

        def call(method, path, **kwargs):
            response = client.request(method, "/api/v4/" + path, **kwargs)
            response.raise_for_status()
            return response.json() if response.content else None

        known = {row["id"] for row in call("GET", "languages")}
        required = {row["language"] for row in metadata["profiles"]}
        if not required <= known:
            raise ValueError(
                "install generated bootstrap.sql in a fresh experiment database first: " + str(sorted(required - known))
            )
        flags = call("GET", "config")
        for key, value in {
            "lazy_eval_results": 2,
            "enable_parallel_judging": True,
            "verification_required": False,
        }.items():
            if flags.get(key) != value:
                raise ValueError("baseline configuration differs: " + key)
        if not verify_only:
            access.setdefault("submit_user", "domserver-submit")
            access.setdefault("submit_password", secrets.token_urlsafe(24))
            access.setdefault("reader_user", "domserver-reader")
            access.setdefault("reader_password", secrets.token_urlsafe(24))
            access["contest"] = contest
            save(credentials_file, access)
            credentials_file.chmod(0o600)
            contests = {row["id"] for row in call("GET", "contests")}
            if contest not in contests:
                data = {
                    "id": contest,
                    "name": "CF991 baseline",
                    "duration": "24:00:00",
                    "public": True,
                    "start_time": (datetime.now(UTC) - timedelta(minutes=1)).strftime("%Y-%m-%dT%H:%M:%S%z"),
                }
                call("POST", "contests", files={"json": ("contest.json", json.dumps(data), "application/json")})
            for profile in metadata["profiles"]:
                file = Path(languages) / profile["archive"]
                if sha(file.read_bytes()) != profile["sha256"]:
                    raise ValueError("compiler archive hash mismatch")
                call(
                    "POST",
                    "languages/" + profile["internal_id"] + "/executable",
                    files={"executable": (file.name, file.read_bytes(), "application/zip")},
                )
            teams = {row["id"] for row in call("GET", "teams")}
            if "cf991-baseline" not in teams:
                call(
                    "POST",
                    "users/teams",
                    files={
                        "json": (
                            "teams.json",
                            json.dumps([{"id": "cf991-baseline", "name": "CF991 baseline"}]),
                            "application/json",
                        )
                    },
                )
            users = {row["username"] for row in call("GET", "users")}
            for kind, roles in (("submit", ["team"]), ("reader", ["api_reader"])):
                if access[kind + "_user"] not in users:
                    call(
                        "POST",
                        "users",
                        json={
                            "username": access[kind + "_user"],
                            "name": access[kind + "_user"],
                            "password": access[kind + "_password"],
                            "roles": roles,
                            "enabled": True,
                            "email": None,
                            "ip": None,
                            "team_id": "cf991-baseline" if kind == "submit" else None,
                        },
                    )
            present = {row["id"]: row["test_data_count"] for row in call("GET", "contests/" + contest + "/problems")}
            for problem in json.loads((Path(packages) / "manifest.json").read_text())["problems"]:
                if problem["external_id"] in present:
                    if present[problem["external_id"]] != problem["official_cases"]:
                        raise ValueError("existing problem case count differs; restore a clean baseline")
                    continue
                file = Path(packages) / problem["package"]
                if sha(file.read_bytes()) != problem["sha256"]:
                    raise ValueError("problem archive hash mismatch")
                call(
                    "POST",
                    "contests/" + contest + "/problems",
                    files={"zip": (file.name, file.read_bytes(), "application/zip")},
                )
        problems = call("GET", "contests/" + contest + "/problems")
        actual = {row["id"]: row["test_data_count"] for row in problems if row["id"] in expected}
        if actual != expected:
            raise ValueError("CF991 official test counts differ")
        return {
            "contest": contest,
            "official_counts": actual,
            "configuration": {
                k: flags[k] for k in ("lazy_eval_results", "enable_parallel_judging", "verification_required")
            },
            "judgehosts": call("GET", "judgehosts"),
            "verify_only": verify_only,
            "note": "Existing packages are not blindly reimported. Verify frozen bytes before formal rounds.",
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api", required=True)
    parser.add_argument("--contest", required=True)
    parser.add_argument("--packages", type=Path, required=True)
    parser.add_argument("--languages", type=Path, required=True)
    parser.add_argument("--credentials-file", type=Path, required=True, help="private JSON, outside tracked files")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--verify-only", action="store_true")
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError(args.output)
    result = configure(
        args.api, args.contest, args.packages, args.languages, args.credentials_file, verify_only=args.verify_only
    )
    save(args.output, result)
    print("CF991 baseline verified: 561 official cases")


if __name__ == "__main__":
    main()
