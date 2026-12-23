"""Freeze compiler wrappers from the shared AlgoOS profiles."""

from __future__ import annotations

import argparse
import json
import shlex
from pathlib import Path

from .common import ROOT, save, sha
from .package_cf991 import write_zip

DEFAULTS = ("gnucpp98", "gnucpp11", "gnucpp14", "gnucpp17", "cpp17", "gnuc99", "c17")


def generate(output, languages=DEFAULTS):
    output = Path(output)
    output.mkdir(parents=True, exist_ok=False)
    policy = json.loads((ROOT / "protocol/policy_v1.json").read_text())
    profiles = {value["language"]: value for value in policy["compiler_profiles"].values()}
    rows = []
    for language in languages:
        profile = profiles[language]
        if profile["compiler"] not in {"gcc", "g++"}:
            raise ValueError("only reviewed C/C++ profiles are supported")
        command = shlex.join([profile["compiler"], *profile["flags"]])
        wrapper = (
            "#!/bin/sh\nset -eu\nDEST=$1\nshift\nMEMLIMIT=$1\nshift\nexec " + command + ' -o "$DEST" "$@"\n'
        ).encode()
        path = output / (language + ".zip")
        write_zip(path, {"build": b"#!/bin/sh\nexit 0\n", "run": wrapper})
        rows.append(
            {
                "language": language,
                "internal_id": "a_" + language,
                "executable_id": "ac_" + language,
                "compiler": profile["compiler"],
                "flags": profile["flags"],
                "reference_algoos_limits": profile["limits"],
                "archive": path.name,
                "sha256": sha(path.read_bytes()),
            }
        )
    sql = [
        "-- Run once in a fresh DOMjudge 9.0.1 experiment database. Existing IDs cause rollback.",
        "START TRANSACTION;",
    ]
    for row in rows:
        language = row["language"]
        executable = row["executable_id"]
        extension = "c" if row["compiler"] == "gcc" else "cpp"
        sql.extend(
            [
                "INSERT INTO immutable_executable(hash) VALUES(NULL);",
                "SET @immutable=LAST_INSERT_ID();",
                f"INSERT INTO executable(execid,description,type,immutable_execid) "
                f"VALUES('{executable}','AlgoOS {language}','compile',@immutable);",
                "INSERT INTO language(langid,externalid,name,extensions,"
                "allow_submit,allow_judge,time_factor,compile_script) "
                f"VALUES('{row['internal_id']}','{language}','AlgoOS {language}',"
                f"'[\"{extension}\"]',1,1,1,'{executable}');",
            ]
        )
    sql.extend(
        [
            "INSERT INTO configuration(name,value) VALUES('lazy_eval_results','2'),"
            "('enable_parallel_judging','true'),('verification_required','false') "
            "ON DUPLICATE KEY UPDATE value=VALUES(value);",
            "COMMIT;",
        ]
    )
    (output / "bootstrap.sql").write_text("\n".join(sql) + "\n")
    save(
        output / "manifest.json",
        {
            "kind": "domjudge_compiler_profiles",
            "version": 1,
            "profiles": rows,
            "note": "Flags frozen; compare the actual compiler/ISA/libc inside each judge chroot before formal pairs.",
        },
    )
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    rows = generate(args.output)
    print(f"Generated {len(rows)} distinct compiler wrappers in {args.output}")


if __name__ == "__main__":
    main()
