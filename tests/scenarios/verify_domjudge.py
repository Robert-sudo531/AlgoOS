"""Verify a DOMjudge functional baseline without changing source corpora."""
# ruff: noqa: E402, E501 -- CLI source bootstrap and immutable C/C++ fixture bytes.

import argparse
import asyncio
import hashlib
import json
import sys
import time
from pathlib import Path
from zipfile import ZipFile

import httpx

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from domjudge.adapters.export_results import collect, endpoint
from domjudge.adapters.package_cf991 import validator_files, write_zip

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--api", required=True)
parser.add_argument("--contest", required=True)
parser.add_argument("--credentials-file", type=Path, required=True)
parser.add_argument("--sources", type=Path, default=ROOT / "assets/contests/codeforces991/sources.zip")
parser.add_argument("--output", type=Path, required=True)
parser.add_argument("--resume", action="store_true")
parser.add_argument("--actor", required=True)
args = parser.parse_args()
if not args.sources.is_file():
    raise FileNotFoundError(args.sources)
if args.output.exists() and not args.resume:
    raise FileExistsError(args.output)
args.output.mkdir(parents=True, exist_ok=True)
access = json.loads(args.credentials_file.read_text())
proof = args.output
contest = args.contest
base = args.api
state_file = proof / "submission-state.json"
state = json.loads(state_file.read_text()) if state_file.exists() else {}
task = proof
binding = {
    "api": base.rstrip("/"),
    "contest": contest,
    "source_archive_sha256": hashlib.sha256(args.sources.read_bytes()).hexdigest(),
}
manifest_path = proof / "manifest.json"
if manifest_path.exists():
    recorded = json.loads(manifest_path.read_text())
    if any(recorded.get(k) != v for k, v in binding.items()):
        raise ValueError("resume requires the same API, contest and source archive")
else:
    manifest_path.write_text(
        json.dumps(binding | {"executed_by": args.actor, "data_source": "cluster"}, indent=2) + "\n"
    )


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")


async def execute():
    async with httpx.AsyncClient(
        base_url=base, trust_env=False, timeout=60, auth=(access["admin_user"], access["admin_password"])
    ) as admin:
        response = await admin.get(endpoint(contest, "problems"))
        response.raise_for_status()
        before = {p["id"]: p["test_data_count"] for p in response.json()}
        if "smoke_ab" not in before:
            package = task / "smoke_ab.zip"
            if not package.exists():
                entries = {
                    "problem.yaml": b'{"name":"A+B functional fixture","validation":"custom","limits":{"memory":256,"output":64}}\n',
                    "domjudge-problem.ini": b"externalid = smoke_ab\nshort-name = Z\ntimelimit = 1\n",
                    "data/secret/001.in": b"1 2\n",
                    "data/secret/001.ans": b"3\n",
                    "data/secret/002.in": b"-7 2\n",
                    "data/secret/002.ans": b"-5\n",
                }
                entries.update(validator_files("A"))
                write_zip(package, entries)
            response = await admin.post(
                endpoint(contest, "problems"), files={"zip": (package.name, package.read_bytes(), "application/zip")}
            )
            response.raise_for_status()
        response = await admin.get("/api/v4/config")
        response.raise_for_status()
        fixtures = [
            ("smoke_f", "Y", b"256\n", b"2^8\n", "F", 256, 64),
            ("smoke_output", "X", b"0\n", b"0\n", "A", 256, 1),
            ("smoke_memory", "W", b"0\n", b"0\n", "A", 32, 64),
        ]
        for identity, label, source, answer, mode, memory, output in fixtures:
            if identity in before:
                continue
            path = proof / (identity + ".zip")
            if not path.exists():
                entries = {
                    "problem.yaml": (
                        json.dumps(
                            {"name": identity, "validation": "custom", "limits": {"memory": memory, "output": output}}
                        )
                        + "\n"
                    ).encode(),
                    "domjudge-problem.ini": f"externalid = {identity}\nshort-name = {label}\ntimelimit = 1\n".encode(),
                    "data/secret/001.in": source,
                    "data/secret/001.ans": answer,
                }
                entries.update(validator_files(mode))
                write_zip(path, entries)
            uploaded = await admin.post(
                endpoint(contest, "problems"), files={"zip": (path.name, path.read_bytes(), "application/zip")}
            )
            uploaded.raise_for_status()
        cfg = response.json()
        save(
            proof / "effective-config.json",
            {k: cfg[k] for k in ("lazy_eval_results", "enable_parallel_judging", "verification_required")},
        )
        assert cfg["lazy_eval_results"] == 2 and cfg["verification_required"] is False
    cpp = b'#include <iostream>\nint main(){long long a,b;if(!(std::cin>>a>>b))return 1;std::cout<<a+b<<"\\n";return 0;}\n'
    c = b'#include <stdio.h>\nint main(void){long long a,b;if(scanf("%lld%lld",&a,&b)!=2)return 1;printf("%lld\\n",a+b);return 0;}\n'
    cases = [
        ("cpp_ac", "smoke_ab", "cpp17", cpp, "AC", 2),
        ("c_ac", "smoke_ab", "c17", c, "AC", 2),
        ("wa", "smoke_ab", "cpp17", cpp.replace(b"a+b", b"a-b"), "WA", 2),
        ("ce", "smoke_ab", "cpp17", b"int main(){ return 0 }\n", "CE", 0),
        ("re", "smoke_ab", "cpp17", cpp.replace(b"return 0;", b"return 7;"), "RE", 2),
        ("tle", "smoke_ab", "cpp17", b"int main(){volatile unsigned long long x=0;for(;;)++x;}\n", "TLE", 2),
        ("f_power_two", "smoke_f", "cpp17", b'#include <iostream>\nint main(){std::cout<<"2^8\\n";}\n', "AC", 1),
        ("f_power_four", "smoke_f", "cpp17", b'#include <iostream>\nint main(){std::cout<<"4^4\\n";}\n', "AC", 1),
        ("f_invalid", "smoke_f", "cpp17", b'#include <iostream>\nint main(){std::cout<<"3^5\\n";}\n', "WA", 1),
        (
            "output_limit",
            "smoke_output",
            "cpp17",
            b"#include <iostream>\n#include <string>\nint main(){std::cout<<std::string(2*1024*1024,'x');}\n",
            "WA",
            1,
        ),
        (
            "memory_boundary",
            "smoke_memory",
            "c17",
            b"#include <stdlib.h>\nint main(void){for(;;){volatile char*p=malloc(1048576);if(!p)return 7;for(int i=0;i<1048576;i+=4096)p[i]=1;}}\n",
            None,
            1,
        ),
    ]
    versions = {
        "gnucpp98": 199711,
        "gnucpp11": 201103,
        "gnucpp14": 201402,
        "gnucpp17": 201703,
        "cpp17": 201703,
        "gnuc99": 199901,
        "c17": 201710,
    }
    for language, version in versions.items():
        macro = "__cplusplus" if "cpp" in language else "__STDC_VERSION__"
        ansi = "ifdef" if language.startswith("gnu") else "ifndef"
        body = cpp if "cpp" in language else c
        prefix = f"#if {macro} != {version}L\n#error incorrect_standard\n#endif\n#{ansi} __STRICT_ANSI__\n#error incorrect_dialect\n#endif\n".encode()
        cases.append(("dialect_" + language, "smoke_ab", language, prefix + body, "AC", 2))
        cases.append(("reject_" + language, "smoke_ab", language, prefix.replace(b" != ", b" == ") + body, "CE", 0))
    corpus = args.sources
    with ZipFile(corpus) as archive:
        rows = list(map(json.loads, archive.read("submissions.jsonl").splitlines()))
        for identity, index, language, count in (("39545154", "A", "gnucpp17", 76), ("39576800", "F", "gnucpp14", 222)):
            row = next(r for r in rows if str(r["submission_id"]) == identity)
            cases.append(("cf" + identity, "cf991" + index, language, archive.read(row["path"]), "AC", count))
        for index, count in (("B", 61), ("C", 69), ("D", 72), ("E", 61)):
            row = next(
                r
                for r in rows
                if r["target_problem"] == index
                and r["in_contest_time_window"]
                and r.get("language") == "gnucpp17"
                and b"#pragma GCC target" not in archive.read(r["path"])
            )
            cases.append(
                (
                    "cf" + str(row["submission_id"]),
                    "cf991" + index,
                    row["language"],
                    archive.read(row["path"]),
                    "AC",
                    count,
                )
            )
    async with (
        httpx.AsyncClient(
            base_url=base, trust_env=False, timeout=30, auth=(access["submit_user"], access["submit_password"])
        ) as submit,
        httpx.AsyncClient(
            base_url=base, trust_env=False, timeout=30, auth=(access["reader_user"], access["reader_password"])
        ) as reader,
    ):
        results = []
        for name, problem, language, source, expected, count in cases:
            if name not in state:
                state[name] = {"platform_id": None, "source_sha256": hashlib.sha256(source).hexdigest()}
                save(state_file, state)
                response = await submit.post(
                    endpoint(contest, "submissions"),
                    data={"problem_id": problem, "language_id": language},
                    files={"code": (name + (".c" if language in {"c17", "gnuc99"} else ".cpp"), source, "text/plain")},
                )
                if response.is_error:
                    raise RuntimeError(f"submit {name}: {response.status_code} {response.text[:800]}")
                state[name] = {
                    "platform_id": response.json()["id"],
                    "source_sha256": hashlib.sha256(source).hexdigest(),
                }
                save(state_file, state)
                print("Submitted", name, state[name]["platform_id"], flush=True)
            assert state[name]["source_sha256"] == hashlib.sha256(source).hexdigest()
            if state[name]["platform_id"] is None:
                raise RuntimeError("POST outcome unresolved; reconcile the saved intent before retrying")
            deadline = time.monotonic() + 240
            while True:
                result = await collect(reader, contest, state[name]["platform_id"])
                if result is not None:
                    break
                if time.monotonic() > deadline:
                    raise TimeoutError(f"{name}: judgement pending")
                await asyncio.sleep(0.5)
            save(proof / ("result_" + name + ".json"), result)
            assert result["actual_runs"] == count, (name, result["actual_runs"])
            if expected is not None:
                assert result["verdict"] == expected, (name, result["verdict"])
            if name == "output_limit":
                assert result["native_verdict"] == "OLE", result["native_verdict"]
            results.append(
                {
                    "case": name,
                    "expected": expected,
                    "actual": result["verdict"],
                    "runs": count,
                    "platform_id": state[name]["platform_id"],
                    "source_sha256": state[name]["source_sha256"],
                }
            )
            save(proof / "functional-results.json", results)
            print("PASSED" if expected is not None else "OBSERVED", name, result["verdict"], count, flush=True)
    save(
        proof / "summary.json",
        {
            "expected_verdict_checks_passed": sum(row["expected"] is not None for row in results),
            "boundary_observations": sum(row["expected"] is None for row in results),
            "submissions": len(results),
            "formal_pair_completed": False,
        },
    )
    print(
        "DOMjudge functional baseline passed; memory boundary remains a native observation until counterpart testing",
        flush=True,
    )


asyncio.run(execute())
