import base64
import os
import subprocess
from pathlib import Path
from zipfile import ZipFile

import httpx
import pytest

from domjudge.adapters.common import ROOT, sha
from domjudge.adapters.export_results import assemble, final_judgement
from domjudge.adapters.package_cf991 import package, validator_files, write_zip
from domjudge.adapters.replay import replay


@pytest.fixture(scope="module")
def validators(tmp_path_factory):
    directory = tmp_path_factory.mktemp("domjudge-validator")
    binaries = {}
    for index in ("A", "F"):
        build = directory / index
        build.mkdir()
        for name, payload in validator_files(index).items():
            file = build / Path(name).name
            file.write_bytes(payload)
            if file.name == "build":
                file.chmod(0o755)
        result = subprocess.run(["sh", "build"], cwd=build, capture_output=True, text=True)
        assert result.returncode == 0, result.stderr
        binaries[index] = build / "run"
    return binaries


@pytest.mark.parametrize(
    ("actual", "expected", "code"),
    [
        (b"3\n", b"3\n", 42),
        (b"3 \t\r\n\r\n", b"3\n", 42),
        (b"1  2\n", b"1 2\n", 43),
        (b"\n3", b"3\n", 43),
        (b"", b"\n", 42),
        (b"3\nextra", b"3\n", 43),
    ],
)
def test_common_validator_uses_shared_semantics(validators, tmp_path, actual, expected, code):
    source, answer = tmp_path / "in", tmp_path / "ans"
    source.write_bytes(b"1 2\n")
    answer.write_bytes(expected)
    result = subprocess.run([validators["A"], source, answer, tmp_path], input=actual, cwd=tmp_path)
    assert result.returncode == code


@pytest.mark.parametrize(
    ("actual", "answer", "code"),
    [
        (b"2^8\n", b"2^8\n", 42),
        (b"4^4\n", b"2^8\n", 42),
        (b"3^5\n", b"2^8\n", 43),
        (b"2^8 extra\n", b"2^8\n", 43),
        (b"2^8\n", b"2^9\n", 1),
        (b"2^8\n", b"broken\n", 1),
    ],
)
def test_f_wrapper_maps_status_and_runs_outside_build_dir(validators, tmp_path, actual, answer, code):
    source, expected = tmp_path / "in", tmp_path / "ans"
    source.write_bytes(b"256\n")
    expected.write_bytes(answer)
    result = subprocess.run([validators["F"], source, expected, tmp_path], input=actual, cwd=tmp_path)
    assert result.returncode == code


def test_language_zip_preserves_posix_modes_at_archive_root(tmp_path):
    file = tmp_path / "compiler.zip"
    write_zip(file, {"build": b"#!/bin/sh\nexit 0\n", "run": b"#!/bin/sh\nexit 0\n"})
    with ZipFile(file) as archive:
        for name in ("build", "run"):
            member = archive.getinfo(name)
            assert member.create_system == 3 and member.external_attr >> 16 & 0o111 == 0o111


def test_cf991_packages_are_deterministic_and_preserve_official_bytes(tmp_path):
    corpus = Path(os.environ.get("ALGOOS_CF991_DIR", ROOT / "assets/contests/codeforces991"))
    if not (corpus / "problems.zip").exists():
        pytest.skip("CF991 archives are external local data")
    first = package(corpus, tmp_path / "first")
    second = package(corpus, tmp_path / "second")
    assert first == second
    assert [row["official_cases"] for row in first["problems"]] == [76, 61, 69, 72, 61, 222]
    with ZipFile(corpus / "problems.zip") as original:
        for problem in first["problems"]:
            with ZipFile(tmp_path / "first" / problem["package"]) as converted:
                for case in problem["tests"]:
                    for kind in ("input", "output"):
                        item = case[kind]
                        payload = converted.read(item["path"])
                        suffix = "in" if kind == "input" else "ans"
                        assert payload == original.read(f"{problem['index']}/official_tests/{case['test_id']}.{suffix}")
                        assert sha(payload) == item["sha256"]
    with pytest.raises(FileExistsError):
        package(corpus, tmp_path / "first")


def test_export_keeps_raw_output_limit_and_missing_metrics():
    row = {"id": "9", "end_time": "2026-12-10T00:00:00Z", "judgement_type_id": "OLE"}
    result = assemble("5", [row], [{"id": "7", "judgement_id": "9", "ordinal": 1}])
    assert result["verdict"] == "WA" and result["native_verdict"] == "OLE"
    assert result["reason"] == "OUTPUT_LIMIT" and result["actual_runs"] == 1
    assert result["mem_bytes"] is None and result["node_id"] is None
    with pytest.raises(ValueError, match="multiple"):
        final_judgement([row, row | {"id": "10"}])
    assert final_judgement([row | {"valid": False}]) is None
    with pytest.raises(ValueError, match="CE"):
        assemble("5", [row | {"judgement_type_id": "CE"}], [{"id": "7"}])


def trace():
    source = b"int main(){return 0;}\r\n"
    return [
        {
            "submission_id": "123",
            "path": "submissions/A/123.cpp",
            "target_problem": "A",
            "creationTimeSeconds": 10,
            "programmingLanguage": "GNU C++17",
            "language": "gnucpp17",
            "source_base64": base64.b64encode(source).decode(),
            "source_hash": "sha256:" + sha(source),
        }
    ]


@pytest.mark.asyncio
async def test_resume_polls_known_ids_without_reposting(tmp_path):
    posts = []
    rows = trace()

    async def handle(request):
        if request.method == "POST":
            body = await request.aread()
            assert base64.b64decode(rows[0]["source_base64"]) in body
            posts.append(body)
            return httpx.Response(200, json={"id": "99"})
        if request.url.path.endswith("judgements"):
            return httpx.Response(200, json=[{"id": "5", "judgement_type_id": "AC", "end_time": "end"}])
        return httpx.Response(200, json=[{"id": "7", "judgement_id": "5"}])

    async with httpx.AsyncClient(base_url="http://test", transport=httpx.MockTransport(handle)) as client:
        first = await replay(client, client, rows, tmp_path / "run", contest="test")
        second = await replay(client, client, rows, tmp_path / "run", contest="test", resume=True)
        assert first == second and first["terminal"] == 1 and len(posts) == 1
        with pytest.raises(ValueError, match="identical"):
            await replay(client, client, rows, tmp_path / "run", contest="changed", resume=True)


@pytest.mark.asyncio
async def test_lost_post_response_is_not_automatically_retried(tmp_path):
    posts = []

    def handle(request):
        posts.append(1)
        raise httpx.ReadTimeout("server may already have accepted", request=request)

    async with httpx.AsyncClient(base_url="http://test", transport=httpx.MockTransport(handle)) as client:
        with pytest.raises(RuntimeError, match="unresolved"):
            await replay(client, client, trace(), tmp_path / "run", contest="test")
        with pytest.raises(RuntimeError, match="reconciliation"):
            await replay(client, client, trace(), tmp_path / "run", contest="test", resume=True)
    assert len(posts) == 1
